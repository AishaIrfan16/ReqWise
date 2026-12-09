from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from auth import current_user, require_roles
from db import get_db
from models import User, Requirement, Clarification
from routes.requirements import EDITORS, add_embeddings, req_out
from services import quality

router = APIRouter(prefix="/quality")
OPEN = ("draft", "under_review", "changes_requested")
DUPLICATE_AT = 0.93  # cosine similarity treated as a duplicate even without the LLM
CANDIDATE_AT = 0.80  # pairs above this are sent to the LLM to decide duplicate or conflict

class CheckIn(BaseModel):
    ids: list[int] = []  # empty = check every open requirement

class AnswerIn(BaseModel):
    answer: str = Field(min_length=1)

def similar_pairs(db, reqs):
    """pgvector: for each requirement, find close requirements anywhere in the repository."""
    pairs = {}
    for r in reqs:
        if r.embedding is None:
            continue
        dist = Requirement.embedding.cosine_distance(r.embedding)
        rows = db.execute(select(Requirement.id, dist.label("d"))
                          .where(Requirement.id != r.id, Requirement.status != "rejected", Requirement.embedding.is_not(None))
                          .order_by(dist).limit(3)).all()
        for other_id, d in rows:
            sim = 1 - d
            if sim >= CANDIDATE_AT:
                key = tuple(sorted((r.id, other_id)))
                pairs[key] = max(sim, pairs.get(key, 0))
    return [(a, b, s) for (a, b), s in pairs.items()]

@router.post("/check")
def run_check(body: CheckIn, db: Session = Depends(get_db), _=Depends(require_roles(*EDITORS))):
    q = select(Requirement).where(Requirement.status.in_(OPEN))
    if body.ids:
        q = select(Requirement).where(Requirement.id.in_(body.ids))
    reqs = list(db.scalars(q))
    if not reqs:
        raise HTTPException(400, "No requirements to check")
    add_embeddings([r for r in reqs if r.embedding is None])
    db.flush()

    issues = {r.id: quality.rule_check(r.text, r.type) for r in reqs}
    pairs = similar_pairs(db, reqs)
    texts = {r.id: r.text for r in reqs}
    for a, b, _ in pairs:  # the other side of a pair may be outside this batch
        if a not in texts or b not in texts:
            other = db.get(Requirement, b if a in texts else a)
            texts[other.id] = other.text

    questions, missing, llm_ok = {}, [], True
    try:
        per_req, relations, missing = quality.llm_check([{"id": i, "text": t} for i, t in texts.items()], pairs)
        for rid, found in per_req.items():
            if rid in issues:
                issues[rid] += found["issues"]
                questions[rid] = found["questions"]
        decided = relations
    except Exception as e:
        print("LLM quality check skipped:", e)
        llm_ok = False
        decided = [{"a": a, "b": b, "relation": "duplicate", "reason": f"{round(s * 100)}% similar"}
                   for a, b, s in pairs if s >= DUPLICATE_AT]

    sims = {tuple(sorted((a, b))): s for a, b, s in pairs}
    for p in decided:
        a, b = p.get("a"), p.get("b")
        sim = sims.get(tuple(sorted((a, b))) if a and b else None)
        if sim is None:
            continue  # only accept pairs pgvector actually found
        for me, other in ((a, b), (b, a)):
            if me in issues:
                word = "Possible duplicate of" if p["relation"] == "duplicate" else "Possible conflict with"
                msg = f"{word} REQ-{other} ({round(sim * 100)}% similar). {p.get('reason', '')}".strip()
                issues[me].append({"kind": p["relation"], "severity": "high", "message": msg,
                                   "related_id": other, "source": "pgvector"})

    now = datetime.now(timezone.utc)
    for r in reqs:
        r.issues, r.checked_at = issues[r.id], now
        if r.id in questions:
            for c in [c for c in r.clarifications if not c.answer]:
                r.clarifications.remove(c)  # replace old unanswered questions with fresh ones
            asked = {c.question for c in r.clarifications}
            for text in questions[r.id]:
                if text not in asked:
                    r.clarifications.append(Clarification(question=text))
    db.commit()
    return {"checked": len(reqs), "with_issues": sum(1 for r in reqs if r.issues), "llm_used": llm_ok,
            "missing": missing, "requirements": [req_out(r) for r in reqs]}

@router.post("/clarifications/{cid}/answer")
def answer_question(cid: int, body: AnswerIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Clarification, cid)
    if not c:
        raise HTTPException(404, "Question not found")
    r = db.get(Requirement, c.requirement_id)
    allowed = user.role in EDITORS or (user.role == "stakeholder" and r.created_by == user.id)
    if not allowed:
        raise HTTPException(403, "You cannot answer this question")
    c.answer, c.answered_by, c.answered_at = body.answer, user.id, datetime.now(timezone.utc)
    db.commit()
    return {"id": c.id, "question": c.question, "answer": c.answer, "answered_at": c.answered_at}