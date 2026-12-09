import json, os
import pytest
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from services.quality import rule_check

# ---- rule checks (no database or AI needed) ----

def kinds(text, t="functional"):
    return {i["kind"] for i in rule_check(text, t)}

def test_vague_words_are_flagged():
    assert "ambiguous" in kinds("The system shall be fast and user-friendly.")

def test_measurable_requirement_is_clean():
    assert kinds("The page shall load within 3 seconds.", "non-functional") == set()

def test_non_functional_without_number():
    assert "missing_info" in kinds("The system shall be secure for all users.", "non-functional")

def test_uncertain_words():
    assert "ambiguous" in kinds("Maybe the system could add a dark mode.")

def test_two_actions_in_one_requirement():
    assert "compound" in kinds("The system shall let users register and send them a welcome email.")

def test_unclear_pronoun():
    assert "ambiguous" in kinds("It shall be stored in the database every night.")

# ---- full quality check through the API (needs TEST_DATABASE_URL) ----

load_dotenv()
TEST_DB = os.getenv("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

@pytest.fixture(scope="module")
def client():
    from main import app
    from db import Base, get_db
    from models import User
    from auth import hash_password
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
def fake_ai(monkeypatch):
    from services import llm, quality
    def fake_embed(texts):  # "log in" and "sign in" texts point the same way
        return [[1.0, 0.0] + [0.0] * 766 if ("log in" in t or "sign in" in t) else [0.0, 1.0] + [0.0] * 766 for t in texts]
    def fake_llm(prompt):
        return json.dumps({
            "requirements": [{"id": 3, "issues": [{"kind": "ambiguous", "severity": "high", "message": "What does fast mean?"}],
                              "questions": ["How many seconds is fast enough?"]}],
            "pairs": [{"a": 1, "b": 2, "relation": "duplicate", "reason": "Both describe logging in."}],
            "missing": ["The system shall let users reset their password."]})
    monkeypatch.setattr(llm, "embed", fake_embed)
    monkeypatch.setattr(quality, "ask_llm", fake_llm)

@needs_db
def test_quality_check_and_clarification(client):
    r = client.post("/auth/login", json={"email": "admin@test.com", "password": "adminpass"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    client.post("/requirements", headers=h, json={"requirements": [
        {"text": "The system shall let users log in with email."},
        {"text": "The system shall let users sign in with email."},
        {"text": "The system shall be fast.", "type": "non-functional"},
    ]})
    out = client.post("/quality/check", headers=h, json={}).json()
    assert out["checked"] == 3 and out["llm_used"]
    assert out["missing"] == ["The system shall let users reset their password."]

    r1 = client.get("/requirements/1", headers=h).json()
    assert any(i["kind"] == "duplicate" and i["related_id"] == 2 for i in r1["issues"])

    r3 = client.get("/requirements/3", headers=h).json()
    assert {i["kind"] for i in r3["issues"]} >= {"ambiguous", "missing_info"}
    assert r3["open_questions"] == 1
    cid = r3["clarifications"][0]["id"]
    ans = client.post(f"/quality/clarifications/{cid}/answer", headers=h, json={"answer": "Under 2 seconds."}).json()
    assert ans["answer"] == "Under 2 seconds."
    assert client.get("/requirements/3", headers=h).json()["open_questions"] == 0

    # editing clears the old quality result
    edited = client.put("/requirements/3", headers=h, json={"text": "Pages shall load within 2 seconds.", "type": "non-functional"}).json()
    assert edited["issues"] == []