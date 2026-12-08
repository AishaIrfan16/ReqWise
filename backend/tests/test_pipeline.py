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
