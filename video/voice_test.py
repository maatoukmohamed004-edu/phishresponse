"""Pick the Kokoro voice and name spellings WITHOUT listening: synthesise, then transcribe with faster-whisper.

- Voices af_heart, am_michael, bm_george on the name-heavy lines (S1, S3, S7): lowest word error rate wins.
- Names ("Ibn Sina", "Sfax", "Cyrine", "Clinique"): the original spelling vs a phonetic respelling; the variant that the
  recogniser hears closer to the intended name is kept (TTS text only, never the subtitles).
Writes video/out/voice_choice.json.   video/.venv/bin/python video/voice_test.py
"""
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out" / "voicetest"
V = ROOT / "video" / "voices"
VOICES = {"af_heart": "en-us", "am_michael": "en-us", "bm_george": "en-gb"}
NAMES = {"Ibn Sina": ["Ibn Sina", "Ibn Seena"], "Sfax": ["Sfax", "Sfaks"], "Cyrine": ["Cyrine", "Sereen"],
         "Clinique": ["Clinique", "Clee-neek"]}


def norm(t):
    return re.sub(r"[^a-z0-9 ]", " ", t.lower()).split()


def wer(ref, hyp):
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / max(1, len(r))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / "video"))
    from narration import facts, script
    segs = {s["id"]: s["text"] for s in script(facts())}
    k = Kokoro(str(V / "kokoro-v1.0.onnx"), str(V / "voices-v1.0.bin"))
    asr = WhisperModel("base.en", device="cpu", compute_type="int8")
    def hear(p):  # resample to 16 kHz ourselves (avoids the PyAV decoder)
        a, sr = sf.read(p, dtype="float32")
        x = np.interp(np.arange(0, len(a), sr / 16000), np.arange(len(a)), a).astype(np.float32)
        return " ".join(s.text for s in asr.transcribe(x, beam_size=5)[0])
    res = {"voices": {}, "names": {}}
    test = " ".join(segs[i] for i in ("S1", "S3", "S7"))
    for v, lang in VOICES.items():
        a, sr = k.create(test, voice=v, speed=0.95, lang=lang)
        p = OUT / f"{v}.wav"
        sf.write(p, a, sr)
        h = hear(p)
        res["voices"][v] = {"wer": round(wer(test, h), 4), "heard": h}
        print(f"{v:11s} WER {res['voices'][v]['wer']:.3f}")
    best = min(res["voices"], key=lambda v: (res["voices"][v]["wer"], v != "af_heart"))
    res["best_voice"] = best
    for name, variants in NAMES.items():
        scores = {}
        for var in variants:
            sent = f"The attack started at the {var} office today."
            a, sr = k.create(sent, voice=best, speed=0.95, lang=VOICES[best])
            p = OUT / f"name_{re.sub(r'[^a-z]', '', var.lower())}.wav"
            sf.write(p, a, sr)
            h = hear(p)
            m = re.search(r"the (.+?) office", h, re.I)
            got = m.group(1) if m else h
            scores[var] = {"heard": got, "similarity": round(SequenceMatcher(None, name.lower(), got.lower()).ratio(), 3)}
        keep = max(variants, key=lambda x: (scores[x]["similarity"], x == name))
        res["names"][name] = {"use": keep, "tests": scores}
        print(f"{name:9s} -> {keep:10s} {scores}")
    (ROOT / "video" / "out" / "voice_choice.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print("best voice:", best)


if __name__ == "__main__":
    main()
