from faster_whisper import WhisperModel
_model = None
def transcribe(path):
    global _model
    if _model is None: _model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, _ = _model.transcribe(path, vad_filter=True)
    return [{"id": f"S{i}", "start": round(s.start, 1), "end": round(s.end, 1), "text": s.text.strip()} for i, s in enumerate(segments, 1)]