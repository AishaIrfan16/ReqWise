import os, time, httpx
from dotenv import load_dotenv
load_dotenv()
def ask_llm(prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{os.getenv('GEMINI_MODEL')}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    for _ in range(3):
        r = httpx.post(url, json=body, headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY")}, timeout=60)
        if r.status_code not in (429, 503): break
        time.sleep(15)
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]