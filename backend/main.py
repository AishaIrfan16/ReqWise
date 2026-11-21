from fastapi import FastAPI
from pydantic import BaseModel
from services.nlp import clean_sentences
from services.extraction import extract
app = FastAPI()
class TextIn(BaseModel): text: str
@app.get("/")
def home(): return {"message": "hello ReqWise"}
@app.post("/input/text")
def add_text(body: TextIn): return {"sentences": clean_sentences(body.text)}
@app.post("/extract")
def run_extract(body: TextIn):
    s = clean_sentences(body.text)
    return {"sentences": s, "requirements": extract(s)}