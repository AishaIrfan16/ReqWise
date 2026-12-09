"""Requirement quality detection: spaCy rules + LLM checks + pgvector duplicate/conflict search."""
import json
from services.nlp import nlp
from services.llm import ask_llm

VAGUE = {"fast", "quick", "quickly", "easy", "easily", "simple", "intuitive",
         "efficient", "efficiently", "flexible", "robust", "adequate", "appropriate", "reasonable", "several",
         "some", "many", "few", "various", "etc", "normally", "usually", "approximately", "seamless",
         "seamlessly", "modern", "good", "better", "best", "large", "small", "minimal", "optimal", "nice"}
VAGUE_PHRASES = ["user-friendly", "user friendly", "as soon as possible", "if possible", "as needed", "and/or", "state of the art", "tbd"]
WEAK = {"maybe", "might", "could", "possibly", "perhaps", "optionally"}
PRONOUNS = {"it", "this", "that", "they", "them", "these", "those"}


def issue(kind, severity, message, related_id=None):
    return {"kind": kind, "severity": severity, "message": message, "related_id": related_id, "source": "rule"}


def rule_check(text, req_type="functional"):
    """Fast checks that need no AI. Returns a list of issues."""
    doc = nlp(text)
    low = text.lower()
    out = []
    vague = sorted({t.text.lower() for t in doc if t.text.lower() in VAGUE} |
                   {p for p in VAGUE_PHRASES if p in low})
    if vague:
        out.append(issue("ambiguous", "high", f"Vague wording: {', '.join(vague)}. Replace with something measurable."))
    weak = sorted({t.text.lower() for t in doc if t.text.lower() in WEAK})
    if weak:
        out.append(issue("ambiguous", "medium", f"Uncertain wording: {', '.join(weak)}. Confirm whether this is really required."))
    if any(t.text.lower() in PRONOUNS and t.dep_ in ("nsubj", "nsubjpass") for t in doc):
        out.append(issue("ambiguous", "medium", "Unclear reference (it/this/they). Name the thing directly."))
    if req_type == "non-functional" and not any(t.like_num for t in doc):
        out.append(issue("missing_info", "high", "Non-functional requirement without a measurable value (number, time, percentage)."))
    verbs = [t for t in doc if t.pos_ in ("VERB", "AUX") and t.dep_ == "conj" and t.head.pos_ in ("VERB", "AUX")]
    if verbs:
        out.append(issue("compound", "low", "Contains more than one action. Consider splitting it into separate requirements."))
    if len([t for t in doc if not t.is_punct]) < 5:
        out.append(issue("missing_info", "medium", "Very short requirement. It may be missing details."))
    return out


PROMPT = """You are a requirements quality analyst. Check the software requirements below.
For each requirement, list real problems only:
- "ambiguous": wording that different readers could understand differently
- "missing_info": important details that are missing (who, what data, limits, error cases)
and write 1 to 2 short clarification questions to ask the stakeholder, only when something is unclear.
For each candidate pair, decide if the two requirements are a "duplicate" (same meaning), a "conflict" (cannot both be true) or "none".
Finally list up to 5 important requirements that seem to be missing from the whole set, each written as "The system shall ...".
Do not invent problems. Return JSON only:
{"requirements": [{"id": 1, "issues": [{"kind": "ambiguous", "severity": "high", "message": ""}], "questions": [""]}],
 "pairs": [{"a": 1, "b": 2, "relation": "duplicate", "reason": ""}],
 "missing": ["The system shall ..."]}
Requirements:
%s
Candidate pairs:
%s
"""


def llm_check(reqs, pairs):
    """One LLM call for the whole batch. reqs: [{"id", "text"}], pairs: [(a, b, similarity)]."""
    req_lines = "\n".join(f"{r['id']}: {r['text']}" for r in reqs)
    pair_lines = "\n".join(f"{a} and {b}" for a, b, _ in pairs) or "none"
    data = json.loads(ask_llm(PROMPT % (req_lines, pair_lines)))
    ids = {r["id"] for r in reqs}
    per_req = {}
    for item in data.get("requirements", []):
        if item.get("id") not in ids:
            continue
        issues = [{"kind": i.get("kind", "ambiguous"), "severity": i.get("severity", "medium"),
                   "message": str(i.get("message", "")), "related_id": None, "source": "llm"}
                  for i in item.get("issues", []) if i.get("message") and i.get("kind") in ("ambiguous", "missing_info")]
        questions = [str(q) for q in item.get("questions", []) if q][:2]
        per_req[item["id"]] = {"issues": issues, "questions": questions}
    relations = [p for p in data.get("pairs", []) if p.get("relation") in ("duplicate", "conflict")]
    missing = [str(m) for m in data.get("missing", []) if m][:5]
    return per_req, relations, missing