import re, spacy
nlp = spacy.load("en_core_web_sm")
FILLERS = re.compile(r",?\s*\b(?:um+|uh+|erm)\b\s*,?", flags=re.I)

def clean_sentences(text):
    text = FILLERS.sub(" ", text)
    text = re.sub(r"\s+([.,!?])", r"\1", re.sub(r"\s{2,}", " ", text)).strip()
    return [{"id": f"S{i}", "text": s.text.strip()} for i, s in enumerate(nlp(text).sents, 1) if s.text.strip()]