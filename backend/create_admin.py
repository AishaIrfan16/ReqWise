import sys
from getpass import getpass
from sqlalchemy import select
from db import SessionLocal, init_db
from models import User
from auth import hash_password

init_db()
name = input("Admin name: ").strip()
email = input("Admin email: ").strip().lower()
password = getpass("Admin password (min 8 chars): ")
if len(password) < 8:
    sys.exit("Password too short")
with SessionLocal() as db:
    if db.scalar(select(User).where(User.email == email)):
        sys.exit("That email already exists")
    db.add(User(name=name, email=email, password_hash=hash_password(password), role="admin", status="approved"))
    db.commit()
print("Admin created. You can log in now.")