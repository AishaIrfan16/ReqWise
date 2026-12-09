import json, os
import pytest
from services import extraction
from services.documents import read_document
from services.nlp import clean_sentences

def test_fillers_removed_and_ids_assigned():
    s = clean_sentences("Um, users must log in. Uh, admins approve accounts.")
    assert [x["id"] for x in s] == ["S1", "S2"]
    assert "um" not in s[0]["text"].lower().split()

def test_requirements_without_valid_source_are_dropped(monkeypatch):
    fake = {"requirements": [{"text": "A", "sources": ["S1"]},
                             {"text": "B", "sources": ["S9"]},
                             {"text": "C", "sources": []}]}
    monkeypatch.setattr(extraction, "ask_llm", lambda p: json.dumps(fake))
    result = extraction.extract([{"id": "S1", "text": "Users log in."}])
    assert [r["text"] for r in result] == ["A"]

def test_reads_text_file():
    assert read_document("a.txt", b"Users must log in.") == "Users must log in."

def test_rejects_unknown_file_type():
    with pytest.raises(ValueError):
        read_document("a.exe", b"x")

SAMPLES = [
    "Hi, how are you? Students should be able to register with their email. The page must load within three seconds.",
    "We need admins to approve new accounts. Maybe we could add a dark mode.",
    "Customers must be able to search products by name. All passwords have to be encrypted.",
]

@pytest.mark.live
@pytest.mark.parametrize("conversation", SAMPLES)
def test_sample_conversation(conversation):
    from dotenv import load_dotenv
    load_dotenv()
    if not os.getenv("GEMINI_API_KEY"):
        pytest.skip("no API key")
    sentences = clean_sentences(conversation)
    reqs = extraction.extract(sentences)
    assert len(reqs) >= 2
    for r in reqs:
        assert r["text"].startswith("The system shall")
        assert r["type"] in ("functional", "non-functional")
from types import SimpleNamespace
from fastapi.testclient import TestClient
from main import app
from auth import current_user
client = TestClient(app)

@pytest.fixture(autouse=True)
def logged_in():
    # these tests check the pipeline, so pretend an approved admin is logged in
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=1, role="admin", status="approved")
    yield
    app.dependency_overrides.clear()

def test_fillers_leave_no_stray_commas():
    s = clean_sentences("The system, uh, should be fast. You know the login page must work.")
    assert s[0]["text"] == "The system should be fast."
    assert "You know" in s[1]["text"]

def test_bad_llm_items_are_skipped(monkeypatch):
    fake = {"requirements": [{"text": "The system shall A", "type": "functional", "sources": ["S1"]},
                             {"text": "The system shall B", "type": "banana", "sources": ["S1"]},
                             {"type": "functional", "sources": ["S1"]}]}
    monkeypatch.setattr(extraction, "ask_llm", lambda p: json.dumps(fake))
    result = extraction.extract([{"id": "S1", "text": "x"}])
    assert [r["text"] for r in result] == ["The system shall A"]
    assert result[0]["uncertain"] is False

def test_invalid_json_from_llm(monkeypatch):
    monkeypatch.setattr(extraction, "ask_llm", lambda p: "not json")
    with pytest.raises(ValueError):
        extraction.extract([{"id": "S1", "text": "x"}])

def test_reads_docx_file():
    import io
    from docx import Document
    d = Document(); d.add_paragraph("Users must log in."); buf = io.BytesIO(); d.save(buf)
    assert read_document("a.docx", buf.getvalue()) == "Users must log in."

@pytest.mark.parametrize("conversation", SAMPLES)
def test_sample_conversation_mocked(conversation, monkeypatch):
    sentences = clean_sentences(conversation)
    fake = {"requirements": [{"text": "The system shall do " + s["id"], "type": "functional",
                              "sources": [s["id"]], "uncertain": False} for s in sentences]}
    monkeypatch.setattr(extraction, "ask_llm", lambda p: json.dumps(fake))
    reqs = extraction.extract(sentences)
    assert len(reqs) == len(sentences)
    assert all(r["text"].startswith("The system shall") for r in reqs)

def test_api_text_endpoint():
    r = client.post("/input/text", json={"text": "Um, users must log in."})
    assert r.status_code == 200 and r.json()["sentences"][0]["id"] == "S1"

def test_api_rejects_bad_audio_type():
    assert client.post("/input/audio", files={"file": ("a.txt", b"x")}).status_code == 400

def test_api_document_upload():
    r = client.post("/input/document", files={"file": ("a.txt", b"Users must log in.")})
    assert r.json()["text"] == "Users must log in."

def test_api_extract_empty_text():
    assert client.post("/extract", json={"text": "   "}).status_code == 400

def test_api_extract_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = client.post("/extract", json={"text": "Users must log in."})
    assert r.status_code == 500 and "GEMINI_API_KEY" in r.json()["detail"]