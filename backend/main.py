import os, tempfile
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from services.nlp import clean_sentences
from services.extraction import extract
from services.speech import transcribe
from services.documents import read_document
from db import init_db
from routes import users, requirements, quality
from auth import require_roles

CAN_CAPTURE = Depends(require_roles("requirements_engineer", "stakeholder", "admin"))

@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(lifespan=lifespan)
app.include_router(users.router)
app.include_router(requirements.router)
app.include_router(quality.router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
AUDIO_TYPES = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".mp4"}

class TextIn(BaseModel): text: str

@app.get("/")
def home(): return {"message": "hello ReqWise"}

@app.post("/input/text", dependencies=[CAN_CAPTURE])
def add_text(body: TextIn): return {"sentences": clean_sentences(body.text)}

@app.post("/input/audio", dependencies=[CAN_CAPTURE])
def add_audio(file: UploadFile):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in AUDIO_TYPES:
        raise HTTPException(400, "Unsupported audio type")
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(file.file.read())
    try:
        segments = transcribe(tmp.name)
    except Exception as e:
        raise HTTPException(400, f"Could not transcribe audio: {e}")
    finally:
        os.remove(tmp.name)
    return {"text": " ".join(s["text"] for s in segments), "segments": segments}

@app.post("/input/document", dependencies=[CAN_CAPTURE])
def add_document(file: UploadFile):
    try:
        text = read_document(file.filename or "", file.file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "Could not read this file")
    return {"text": text}

@app.post("/extract", dependencies=[CAN_CAPTURE])
def run_extract(body: TextIn):
    s = clean_sentences(body.text)
    if not s:
        raise HTTPException(400, "No text to extract from")
    try:
        return {"sentences": s, "requirements": extract(s)}
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    except Exception as e:
        raise HTTPException(502, f"Extraction failed ({type(e).__name__}). Please try again.")