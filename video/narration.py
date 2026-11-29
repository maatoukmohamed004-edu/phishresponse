"""Narration: one Kokoro-82M TTS WAV per scene (voice af_heart, speed 0.95), text checked against the REAL numbers
of this run. Voice chosen with video/voice_test.py (lowest word error rate when transcribed back).

Reads output/incident.json, output/normal_cases.json, output/agent_trace.jsonl and output/baselines/*.json.
Every number spoken is asserted against these files; if one differs, the build stops instead of saying it.
Writes video/out/audio/S*.wav and video/out/segments.json (text + measured duration).

  video/.venv/bin/python video/narration.py
"""
import json
import wave
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out"
VOICES = ROOT / "video" / "voices"
VOICE, LANG, SPEED = "af_heart", "en-us", 0.95
# pronunciation fixes for the TTS only (subtitles keep the real spelling); checked on Kokoro's phonemes:
# "Sfax" was read as "ESS-fax" -> one syllable "sfæks"
PHONEME_FIX = {"ˈɛsfˈæks": "sfˈæks"}
TTS_TEXT = {"PhishResponse": "Phish Response", "TuniHack": "Tuni Hack"}

WORDS = {1: "one", 2: "two", 4: "four", 7: "seven", 15: "fifteen", 20: "twenty", 21: "twenty-one", 27: "twenty-seven",
         40: "forty", 57: "fifty-seven", 300: "three hundred", 0: "zero"}


def load(p):
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


def facts() -> dict:
    inc = load("output/incident.json")
    nc = load("output/normal_cases.json")
    trace = [json.loads(l) for l in (ROOT / "output/agent_trace.jsonl").read_text(encoding="utf-8").splitlines() if l]
    search, logins = load("output/baselines/search.json"), load("output/baselines/logins.json")
    tfidf = load("output/baselines/tfidf.json")
    users = inc["users"]
    order = ["received", "clicked", "password", "abused"]
    n = lambda s: sum(order.index(u["status"]) >= order.index(s) for u in users)
    abused = [u for u in users if u["status"] == "abused"]
    doc = [x for x in nc["night_logins"] if x["user_id"] == "U029"]
    fb = [r for r in trace if r.get("fallback")]
    commander_done = [r for r in trace if r["agent"] == "Commander" and r.get("args") == {}]
    return {
        "campaign": inc["campaign"]["size"], "clicked": n("clicked"), "password": n("password"), "abused": len(abused),
        "abused_evidence_sfax": all(any("Sfax" in e for e in u["evidence"]) for u in abused),
        "abuse_hours": sorted({e.split(" à ")[1][:2] for u in abused for e in u["evidence"] if e.startswith("connexion réussie")}),
        "patients": len({p["patient_id"] for p in inc["patients_accessed"]}),
        "patients_high": len({p["patient_id"] for p in inc["patients_accessed"] if p["sensitivity"] == "high"}),
        "subject_search_found": search["same_subject"]["from_reported"]["found"],
        "night_logins": nc["summary"]["night_logins"], "flagged": nc["summary"]["flagged"],
        "innocent": nc["summary"]["innocent_flagged"],
        "doc_name": doc[0]["name"] if doc else None, "doc_time": doc[0]["time"][11:16] if doc else None,
        "doc_flagged": doc[0]["flagged"] if doc else None, "doc_shift": doc[0]["shift"] if doc else None,
        "rule_people": logins["rule_00_05"]["night_shift_people_flagged"],
        "near_miss": nc["near_miss_emails"][0] if nc["near_miss_emails"] else None,
        "text_only_recall": tfidf["exam_ours_text_only"]["recall"],
        "fallbacks": [(r["agent"], r["args"].get("report")) for r in fb],
        "run_seconds": commander_done[-1]["duration_s"] if commander_done else None,
        "patients_report_fallback": any(r["agent"] == "Communicator" and r["args"].get("report") == "patients" for r in fb),
    }


def script(f: dict) -> list[dict]:
    # the user's script; each number checked against this run
    assert f["campaign"] == 300 and f["clicked"] == 40 and f["password"] == 7 and f["abused"] == 2, f
    assert f["abused_evidence_sfax"] and f["abuse_hours"] == ["02"], f
    assert f["patients"] == 27 and f["patients_high"] == 15, f
    assert f["subject_search_found"] == 1, f
    assert (f["night_logins"], f["flagged"], f["innocent"]) == (21, 4, 0), f
    assert f["doc_time"] == "02:14" and f["doc_flagged"] is False and f["doc_shift"] == "night", f
    assert f["rule_people"] == 57 and f["text_only_recall"] == "20/40", f
    assert f["run_seconds"] is not None and f["run_seconds"] < 60, f  # "in under a minute"
    assert f["near_miss"]["email_id"] == "R011", f
    first = f["doc_name"].split()[0]
    s6 = ("Ready-to-send letters for the director, the staff, the patients and the data-protection authority. "
          "A sentence without a real citation is deleted.")
    if f["patients_report_fallback"]:
        s6 += " This time, the AI's patient letter failed that check, so the tool used our verified template instead."
    return [
        {"id": "S0", "text": "PhishResponse. TuniHack twelve, track five: response and recovery."},
        {"id": "S1", "text": "Clinique Ibn Sina: three hundred staff, one IT person. An AI-written phishing campaign hit every "
                             "mailbox, and every email is worded differently. One employee reports one email. Five local AI "
                             "agents investigate it, on this laptop, in under a minute. This is a real run, shown four times faster."},
        {"id": "S2", "text": "From that single email, the tool finds all three hundred emails of the campaign. Look at the "
                             "examples: completely different wording. A classic mailbox search on the subject finds only one."},
        {"id": "S3", "text": "Forty people clicked, seven typed their password, and two accounts were used by the attacker from "
                             "Sfax at two a.m. Twenty-seven patient files were opened, fifteen of them highly sensitive. "
                             "Every line shows its proof: a real log row."},
        {"id": "S4", "text": "The timeline is rebuilt from scattered logs. Each event cites its log line."},
        {"id": "S5", "text": "The tool only proposes. The IT person approves each action, and nothing is executed automatically."},
        {"id": "S6", "text": s6},
        {"id": "S7", "text": f"Now the normal case. Doctor {first} logs in at two fourteen, the same hour as the attacker, but it "
                             "is her night shift, her city and her usual computer, so there is no alert. Twenty-one night "
                             "logins, four flagged, zero innocent. A simple rule flagging every night login would accuse "
                             "fifty-seven people. And this real password-expiry email was correctly left out of the campaign."},
        {"id": "S8", "text": "Finally, why it decided: every agent step, its evidence, and any fallback to plain code. Our honest "
                             "limit: on new kinds of scams, the classifier catches only twenty out of forty. Everything runs "
                             "locally, on synthetic data."},
    ]


def main():
    f = facts()
    segs = script(f)
    k = Kokoro(str(VOICES / "kokoro-v1.0.onnx"), str(VOICES / "voices-v1.0.bin"))
    (OUT / "audio").mkdir(parents=True, exist_ok=True)
    for s in segs:
        path = OUT / "audio" / f"{s['id']}.wav"
        tts = s["text"]
        for a, b in TTS_TEXT.items():
            tts = tts.replace(a, b)
        ph = k.tokenizer.phonemize(tts, LANG)
        for a, b in PHONEME_FIX.items():
            ph = ph.replace(a, b)
        audio, sr = k.create(ph, voice=VOICE, speed=SPEED, lang=LANG, is_phonemes=True)
        audio = np.concatenate([np.zeros(int(0.05 * sr), np.float32), audio, np.zeros(int(0.1 * sr), np.float32)])
        sf.write(str(path), audio, sr, subtype="PCM_16")
        s["tts_text"], s["phonemes"] = tts, ph
        s["duration"] = round(len(audio) / sr, 3)
        s["wav"] = str(path)
        print(f"{s['id']}: {s['duration']:5.2f} s  {s['text'][:70]}")
    (OUT / "segments.json").write_text(json.dumps({"facts": f, "segments": segs}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("total voice:", round(sum(s["duration"] for s in segs), 1), "s | fallbacks this run:", f["fallbacks"],
          "| run:", f["run_seconds"], "s")


if __name__ == "__main__":
    main()
