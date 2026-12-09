from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, case
from sqlalchemy.orm import Session
from auth import hash_password, check_password, make_token, current_user, require_roles
from db import get_db
from models import User

router = APIRouter()

class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8)
    role: Literal["requirements_engineer", "architecture_engineer", "stakeholder"]

class LoginIn(BaseModel):
    email: EmailStr
    password: str

def user_out(u):
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "status": u.status,
            "created_at": u.created_at}

@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "This email is already registered")
    db.add(User(name=body.name, email=body.email.lower(), password_hash=hash_password(body.password), role=body.role))
    db.commit()
    return {"message": "Registered. Wait for an admin to approve your account."}

@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not check_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    if user.status == "pending":
        raise HTTPException(403, "Your account is waiting for admin approval")
    if user.status == "rejected":
        raise HTTPException(403, "Your account request was rejected")
    return {"token": make_token(user), "user": user_out(user)}

@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return user_out(user)

@router.get("/admin/users")
def list_users(db: Session = Depends(get_db), _=Depends(require_roles("admin"))):
    pending_first = case((User.status == "pending", 0), else_=1)
    return [user_out(u) for u in db.scalars(select(User).order_by(pending_first, User.id.desc()))]

@router.post("/admin/users/{user_id}/{action}")
def decide_user(user_id: int, action: Literal["approve", "reject"], db: Session = Depends(get_db),
                admin: User = Depends(require_roles("admin"))):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == admin.id:
        raise HTTPException(400, "You cannot change your own account")
    user.status = "approved" if action == "approve" else "rejected"
    db.commit()
    return user_out(user)