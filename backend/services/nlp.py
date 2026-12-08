import re, spacy
nlp = spacy.load("en_core_web_sm")
def clean_sentences(text):
    text = re.sub(r"\b(um+|uh+|erm|you know)\b,?\s*", "", text, flags=re.I)
    return [{"id": f"S{i}", "text": s.text.strip()} for i, s in enumerate(nlp(text).sents, 1) if s.text.strip()]
