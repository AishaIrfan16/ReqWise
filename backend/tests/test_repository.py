import os
import pytest
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

load_dotenv()
TEST_DB = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

from main import app
from db import Base, get_db
from models import User
from auth import hash_password
from services import llm

@pytest.fixture(scope="module")
def client():
    engine = create_engine(TEST_DB)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    def test_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    with TestSession() as db:
        db.add(User(name="Admin", email="admin@test.com", password_hash=hash_password("adminpass"),
                    role="admin", status="approved"))
        db.commit()
    app.dependency_overrides[get_db] = test_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()

@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    # no real API calls: texts mentioning "log" point one way, everything else another
    def fake(texts):
        return [[1.0, 0.0] + [0.0] * 766 if "log" in t else [0.0, 1.0] + [0.0] * 766 for t in texts]
    monkeypatch.setattr(llm, "embed", fake)

def login(client, email, password):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}

def register(client, email, role):
    return client.post("/auth/register", json={"name": "Test User", "email": email, "password": "password1", "role": role})

def approve(client, admin, email):
    uid = next(u["id"] for u in client.get("/admin/users", headers=admin).json() if u["email"] == email)
    assert client.post(f"/admin/users/{uid}/approve", headers=admin).status_code == 200

def test_register_cannot_choose_admin(client):
    assert register(client, "x@test.com", "admin").status_code == 422

def test_pending_user_cannot_log_in_until_approved(client):
    assert register(client, "re@test.com", "requirements_engineer").status_code == 201
    assert register(client, "re@test.com", "requirements_engineer").status_code == 409
    r = client.post("/auth/login", json={"email": "re@test.com", "password": "password1"})
    assert r.status_code == 403 and "approval" in r.json()["detail"]
    approve(client, login(client, "admin@test.com", "adminpass"), "re@test.com")
    assert login(client, "re@test.com", "password1")

def test_wrong_password(client):
    assert client.post("/auth/login", json={"email": "admin@test.com", "password": "nope"}).status_code == 401

def test_only_admin_sees_accounts(client):
    assert client.get("/admin/users").status_code == 401
    assert client.get("/admin/users", headers=login(client, "re@test.com", "password1")).status_code == 403

def test_capture_needs_login(client):
    assert client.post("/extract", json={"text": "Users must log in."}).status_code == 401

def test_requirement_lifecycle_with_versions_and_reviews(client):
    re = login(client, "re@test.com", "password1")
    saved = client.post("/requirements", headers=re, json={"requirements": [
        {"text": "The system shall let users log in.", "sources": [{"id": "S1", "text": "Users must log in."}]},
        {"text": "The system shall let users log out.", "sources": [{"id": "S2", "text": "And log out."}]},
        {"text": "The system shall export reports as PDF.", "sources": [{"id": "S3", "text": "PDF export."}]},
    ]}).json()
    rid = saved[0]["id"]
    assert saved[0]["status"] == "draft" and saved[0]["version"] == 1

    edited = client.put(f"/requirements/{rid}", headers=re, json={"text": "The system shall let registered users log in.", "type": "functional"}).json()
    assert edited["version"] == 2 and len(edited["versions"]) == 2

    assert client.post(f"/requirements/{rid}/review", headers=re, json={"decision": "approved"}).status_code == 409
    assert client.post(f"/requirements/{rid}/submit", headers=re).json()["status"] == "under_review"
    assert client.put(f"/requirements/{rid}", headers=re, json={"text": "changed again", "type": "functional"}).status_code == 409

    done = client.post(f"/requirements/{rid}/review", headers=re, json={"decision": "approved", "comment": "ok"}).json()
    assert done["status"] == "approved" and done["reviews"][0]["comment"] == "ok"

    similar = client.get(f"/requirements/{rid}/similar", headers=re).json()
    assert similar[0]["text"] == "The system shall let users log out."

def test_stakeholder_sees_only_own_and_cannot_review(client):
    admin = login(client, "admin@test.com", "adminpass")
    register(client, "sh@test.com", "stakeholder")
    approve(client, admin, "sh@test.com")
    sh = login(client, "sh@test.com", "password1")
    assert client.get("/requirements", headers=sh).json() == []
    mine = client.post("/requirements", headers=sh, json={"requirements": [{"text": "The system shall send email alerts."}]}).json()[0]
    assert [r["id"] for r in client.get("/requirements", headers=sh).json()] == [mine["id"]]
    assert client.post(f"/requirements/{mine['id']}/submit", headers=sh).status_code == 403