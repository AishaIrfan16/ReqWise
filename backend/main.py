from fastapi import FastAPI
from pydantic import BaseModel
from services.nlp import clean_sentences
app = FastAPI()
class TextIn(BaseModel): text: str
@app.get("/")
def home(): return {"message": "hello ReqWise"}
@app.post("/input/text")
def add_text(body: TextIn): return {"sentences": clean_sentences(body.text)}