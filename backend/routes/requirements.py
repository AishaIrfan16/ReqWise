from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from auth import current_user, require_roles
from db import get_db
from models import User, Requirement, RequirementVersion, Review
from services import llm

router = APIRouter(prefix="/requirements")
EDITORS = ("requirements_engineer", "admin")
CREATORS = ("requirements_engineer", "stakeholder", "admin")

class Source(BaseModel):
    id: str
    text: str = ""

class RequirementIn(BaseModel):
    text: str = Field(min_length=3)
    type: Literal["functional", "non-functional"] = "functional"
    uncertain: bool = False
    sources: list[Source] = []

class SaveIn(BaseModel):
    requirements: list[RequirementIn] = Field(min_length=1)

class EditIn(BaseModel):
    text: str = Field(min_length=3)
    type: Literal["functional", "non-functional"]

class ReviewIn(BaseModel):
    decision: Literal["approved", "rejected", "changes_requested"]
    comment: str = ""

def req_out(r, full=False):
    out = {"id": r.id, "text": r.text, "type": r.type, "uncertain": r.uncertain, "status": r.status,
           "version": r.version, "sources": r.sources, "created_by": r.created_by,
           "created_at": r.created_at, "updated_at": r.updated_at,
           "issues": r.issues or [], "checked_at": r.checked_at,
           "open_questions": sum(1 for c in r.clarifications if not c.answer)}
    if full:
        out["versions"] = [{"version": v.version, "text": v.text, "type": v.type, "changed_by": v.changed_by,
                            "changed_at": v.changed_at} for v in r.versions]
        out["reviews"] = [{"version": v.version, "decision": v.decision, "comment": v.comment,
                           "reviewer_id": v.reviewer_id, "reviewed_at": v.reviewed_at} for v in r.reviews]
        out["clarifications"] = [{"id": c.id, "question": c.question, "answer": c.answer,
                                  "answered_at": c.answered_at} for c in r.clarifications]
    return out

def add_embeddings(reqs):
    """Fill the pgvector column. If the embedding API fails, the requirement is still saved."""
    try:
        for r, v in zip(reqs, llm.embed([r.text for r in reqs])):
            r.embedding = v
    except Exception as e:
        print("Embedding skipped:", e)

def get_req(db, req_id):
    r = db.get(Requirement, req_id)
    if not r:
        raise HTTPException(404, "Requirement not found")
    return r

@router.post("", status_code=201)
def save_requirements(body: SaveIn, db: Session = Depends(get_db), user: User = Depends(require_roles(*CREATORS))):
    saved = []
    for item in body.requirements:
        r = Requirement(text=item.text, type=item.type, uncertain=item.uncertain,
                        sources=[s.model_dump() for s in item.sources], created_by=user.id)
        r.versions.append(RequirementVersion(version=1, text=item.text, type=item.type, changed_by=user.id))
        db.add(r)
        saved.append(r)
    add_embeddings(saved)
    db.commit()
    return [req_out(r) for r in saved]

@router.get("")
def list_requirements(status: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = select(Requirement).order_by(Requirement.id.desc())
    if user.role == "architecture_engineer":
        q = q.where(Requirement.status == "approved")
    elif user.role == "stakeholder":
        q = q.where(Requirement.created_by == user.id)
    if status:
        q = q.where(Requirement.status == status)
    return [req_out(r) for r in db.scalars(q)]

@router.get("/{req_id}")
def get_requirement(req_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    r = get_req(db, req_id)
    if user.role == "stakeholder" and r.created_by != user.id:
        raise HTTPException(403, "Not your requirement")
    if user.role == "architecture_engineer" and r.status != "approved":
        raise HTTPException(403, "Only approved requirements are visible to you")
    return req_out(r, full=True)

@router.get("/{req_id}/similar")
def similar_requirements(req_id: int, db: Session = Depends(get_db), _=Depends(require_roles(*EDITORS))):
    """pgvector search: the 5 closest requirements, a first step towards duplicate detection."""
    r = get_req(db, req_id)
    if r.embedding is None:
        return []
    dist = Requirement.embedding.cosine_distance(r.embedding)
    rows = db.execute(select(Requirement, dist.label("d")).where(Requirement.id != r.id, Requirement.embedding.is_not(None))
                      .order_by(dist).limit(5)).all()
    return [{**req_out(x), "similarity": round(1 - d, 3)} for x, d in rows]

@router.put("/{req_id}")
def edit_requirement(req_id: int, body: EditIn, db: Session = Depends(get_db), user: User = Depends(require_roles(*EDITORS))):
    r = get_req(db, req_id)
    if r.status not in ("draft", "changes_requested"):
        raise HTTPException(409, f"A requirement that is '{r.status}' cannot be edited")
    r.text, r.type, r.version, r.status = body.text, body.type, r.version + 1, "draft"
    r.issues, r.checked_at = [], None  # the old quality check no longer applies
    r.versions.append(RequirementVersion(version=r.version, text=body.text, type=body.type, changed_by=user.id))
    add_embeddings([r])
    db.commit()
    return req_out(r, full=True)

@router.post("/{req_id}/submit")
def submit_for_review(req_id: int, db: Session = Depends(get_db), _=Depends(require_roles(*EDITORS))):
    r = get_req(db, req_id)
    if r.status not in ("draft", "changes_requested"):
        raise HTTPException(409, f"A requirement that is '{r.status}' cannot be submitted")
    r.status = "under_review"
    db.commit()
    return req_out(r)

@router.post("/{req_id}/review")
def review_requirement(req_id: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(require_roles(*EDITORS))):
    r = get_req(db, req_id)
    if r.status != "under_review":
        raise HTTPException(409, "Only requirements under review can be reviewed")
    r.status = body.decision
    r.reviews.append(Review(version=r.version, reviewer_id=user.id, decision=body.decision, comment=body.comment))
    db.commit()
    return req_out(r, full=True)