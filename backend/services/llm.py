import os, time, httpx
from dotenv import load_dotenv
load_dotenv()

def ask_llm(prompt):
    key, model = os.getenv("GEMINI_API_KEY"), os.getenv("GEMINI_MODEL")
    if not key or not model:
        raise RuntimeError("GEMINI_API_KEY and GEMINI_MODEL must be set in backend/.env")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    for _ in range(3):
        r = httpx.post(url, json=body, headers={"x-goog-api-key": key}, timeout=60)
        if r.status_code not in (429, 503): break
        time.sleep(15)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


EMBED_MODEL = "gemini-embedding-001"
EMBED_DIM = 768

def embed(texts):
    """Return one 768-number vector per text (used by pgvector for duplicate detection)."""
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY must be set in backend/.env")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{EMBED_MODEL}:batchEmbedContents"
    body = {"requests": [{"model": f"models/{EMBED_MODEL}", "content": {"parts": [{"text": t}]}} for t in texts]}
    r = httpx.post(url, json=body, headers={"x-goog-api-key": key}, timeout=60)
    r.raise_for_status()
    vectors = []
    for e in r.json()["embeddings"]:
        v = e["values"][:EMBED_DIM]  # the model supports shortening; re-normalise after cutting
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        vectors.append([x / norm for x in v])
    return vectors