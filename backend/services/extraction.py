import json
from typing import Literal
from pydantic import BaseModel, ValidationError
from services.llm import ask_llm

RULES = """You extract software requirements from a stakeholder conversation.
Rules: write each requirement as 'The system shall ...'; one requirement per item; ignore small talk; do not invent anything that is not in the text; if the speaker is unsure (maybe, perhaps) set uncertain to true; type is functional or non-functional; sources lists the sentence ids it comes from.
Return JSON only: {"requirements": [{"text": "", "type": "", "sources": ["S1"], "uncertain": false}]}
Sentences:
"""

class Requirement(BaseModel):
    text: str
    type: Literal["functional", "non-functional"] = "functional"
    sources: list[str]
    uncertain: bool = False

def extract(sentences):
    prompt = RULES + "\n".join(f"{s['id']}: {s['text']}" for s in sentences)
    ids = {s["id"] for s in sentences}
    try:
        raw = json.loads(ask_llm(prompt))["requirements"]
    except (json.JSONDecodeError, KeyError, TypeError):
        raise ValueError("The LLM did not return valid JSON")
    reqs = []
    for item in raw:
        try:
            r = Requirement(**item)
        except (ValidationError, TypeError):
            continue
        if r.sources and set(r.sources) <= ids:
            reqs.append(r.model_dump())
    return reqs