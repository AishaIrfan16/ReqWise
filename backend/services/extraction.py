import json
from services.llm import ask_llm
RULES = """You extract software requirements from a stakeholder conversation.
Rules: write each requirement as 'The system shall ...'; one requirement per item; ignore small talk; do not invent anything that is not in the text; if the speaker is unsure (maybe, perhaps) set uncertain to true; type is functional or non-functional; sources lists the sentence ids it comes from.
Return JSON only: {"requirements": [{"text": "", "type": "", "sources": ["S1"], "uncertain": false}]}
Sentences:
"""
def extract(sentences):
    prompt = RULES + "\n".join(f"{s['id']}: {s['text']}" for s in sentences)
    ids = {s["id"] for s in sentences}
    reqs = json.loads(ask_llm(prompt))["requirements"]
    return [r for r in reqs if r.get("sources") and set(r["sources"]) <= ids]