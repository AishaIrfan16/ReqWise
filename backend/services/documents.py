import io, os
from docx import Document
from pypdf import PdfReader

def read_document(filename, data):
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".txt":
        text = data.decode("utf-8-sig", errors="replace")
    elif ext == ".docx":
        doc = Document(io.BytesIO(data))
        lines = [p.text for p in doc.paragraphs]
        lines += [c.text for t in doc.tables for r in t.rows for c in r.cells]
        text = "\n".join(lines)
    elif ext == ".pdf":
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    else:
        raise ValueError("Only .txt, .docx and .pdf files are supported")
    if not text.strip():
        raise ValueError("No readable text found in the file")
    return text.strip()
