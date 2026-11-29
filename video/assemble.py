"""Assemble the final demo video: terminal clip (real run, x4) + live browser recording + narration.

Inputs (video/out/): agents.gif (agg render of the real run), browser.webm (record_browser.py),
segments.json + audio/*.wav (narration.py).
Scene starts in the browser video are read from the sync marker (top-left square, one colour per scene),
so the voice lines up with what is on screen; the marker is then covered with a white box.
Output: video/out/phishresponse_demo.mp4 (1920x1080, 30 fps, H.264 + AAC), checked with ffprobe (< 175 s).

  video/.venv/bin/python video/assemble.py
"""
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out"
FONT_B = "/usr/share/fonts/noto/NotoSans-Bold.ttf"
FONT_R = "/usr/share/fonts/noto/NotoSans-Regular.ttf"
FPS, PAD, TITLE_S, SPEED = 30, 0.6, 3.0, 4
BG = "0x272822"  # agg monokai background
SYNC = {"S2": (255, 0, 0), "S3": (0, 255, 0), "S4": (0, 0, 255), "S5": (255, 255, 0), "S6": (255, 0, 255),
        "S7": (0, 255, 255), "S8": (255, 128, 0), "END": (128, 128, 128)}
MAX_S = 175.0


def sh(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def duration(path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def scene_starts(webm: Path) -> dict:
    """First time (s) each sync colour appears in the top-left corner of the browser video."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(webm), "-vf", f"fps={FPS},crop=6:6:3:3,scale=1:1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
    px = np.frombuffer(r.stdout, np.uint8).reshape(-1, 3).astype(int)
    found = {}
    for i, c in enumerate(px):
        name, dist = min(((k, sum((c - np.array(v)) ** 2)) for k, v in SYNC.items()), key=lambda x: x[1])
        if dist < 60 ** 2 and name not in found:
            found[name] = i / FPS
    missing = [k for k in SYNC if k not in found]
    if missing:
        raise SystemExit(f"sync marker not found for {missing}")
    return found


def text_file(name, text):
    p = OUT / f"txt_{name}.txt"
    p.write_text(text, encoding="utf-8")
    return str(p)


def main():
    segs = {s["id"]: s for s in json.loads((OUT / "segments.json").read_text())["segments"]}
    # ---------------- terminal part: real run x4, then hold the final (real) frame under the S1 voice
    t_s1 = segs["S0"]["duration"] + PAD
    term_len = t_s1 + segs["S1"]["duration"] + PAD
    gif_len = duration(OUT / "agents.gif")
    sped = gif_len / SPEED
    hold = max(0.0, term_len - sped)
    label = text_file("label", "Exécution réelle, accélérée ×4")
    t1 = text_file("t1", "PhishResponse")
    t2 = text_file("t2", "TuniHack 12.0  ·  Track 5 — Response & Recovery")
    t3 = text_file("t3", "5 agents IA locaux · uv run python agents.py")
    vf = (f"setpts=PTS/{SPEED},fps={FPS},scale=-2:1060:flags=lanczos,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color={BG},"
          f"tpad=stop_mode=clone:stop_duration={hold:.3f},"
          f"drawbox=x=1430:y=24:w=466:h=58:color=0xe53935@0.92:t=fill,"
          f"drawtext=fontfile={FONT_B}:textfile={label}:x=1446:y=36:fontsize=30:fontcolor=white,"
          f"drawbox=x=0:y=0:w=1920:h=1080:color=black@0.72:t=fill:enable='lt(t,{TITLE_S})',"
          f"drawtext=fontfile={FONT_B}:textfile={t1}:x=(w-tw)/2:y=380:fontsize=120:fontcolor=white:enable='lt(t,{TITLE_S})',"
          f"drawtext=fontfile={FONT_R}:textfile={t2}:x=(w-tw)/2:y=540:fontsize=48:fontcolor=0xffc107:enable='lt(t,{TITLE_S})',"
          f"drawtext=fontfile={FONT_R}:textfile={t3}:x=(w-tw)/2:y=620:fontsize=34:fontcolor=0xdddddd:enable='lt(t,{TITLE_S})',"
          f"trim=duration={term_len:.3f},format=yuv420p")
    sh("ffmpeg", "-y", "-i", str(OUT / "agents.gif"), "-vf", vf, "-an", "-c:v", "libx264", "-preset", "medium",
       "-crf", "18", "-r", str(FPS), str(OUT / "part_terminal.mp4"))

    # ---------------- browser part: from the S2 marker to the END marker
    st = scene_starts(OUT / "browser.webm")
    b0, b1 = st["S2"], st["END"]
    sh("ffmpeg", "-y", "-ss", f"{b0:.3f}", "-to", f"{b1:.3f}", "-i", str(OUT / "browser.webm"),
       "-vf", f"fps={FPS},scale=1920:1080,drawbox=x=0:y=0:w=24:h=24:color=white:t=fill,format=yuv420p",
       "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18", str(OUT / "part_browser.mp4"))
    browser_len = duration(OUT / "part_browser.mp4")

    # ---------------- narration track: each WAV at its scene start
    offsets = {"S0": 0.0, "S1": t_s1}
    offsets.update({k: term_len + (st[k] - b0) for k in ("S2", "S3", "S4", "S5", "S6", "S7", "S8")})
    total = term_len + browser_len
    with wave.open(segs["S0"]["wav"]) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
    track = np.zeros(int((total + 1) * sr), np.int16)
    for k, off in offsets.items():
        with wave.open(segs[k]["wav"]) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        i = int(off * sr)
        track[i:i + len(a)] = a[: len(track) - i]
    with wave.open(str(OUT / "narration.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes(track[: int(total * sr)].tobytes())

    # ---------------- final: concat + audio, H.264/AAC, 1920x1080, 30 fps
    (OUT / "concat.txt").write_text(f"file '{OUT / 'part_terminal.mp4'}'\nfile '{OUT / 'part_browser.mp4'}'\n")
    final = OUT / "phishresponse_demo.mp4"
    sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(OUT / "concat.txt"), "-i", str(OUT / "narration.wav"),
       "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
       "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", str(final))
    d = duration(final)
    info = {"terminal_s": round(term_len, 2), "terminal_real_run_s": round(gif_len, 2), "terminal_sped_s": round(sped, 2),
            "terminal_hold_last_frame_s": round(hold, 2), "browser_s": round(browser_len, 2),
            "voice_offsets_s": {k: round(v, 2) for k, v in offsets.items()}, "final_s": round(d, 2)}
    (OUT / "assembly.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))
    assert d < MAX_S, f"video is {d:.1f} s, limit {MAX_S}"


if __name__ == "__main__":
    main()
