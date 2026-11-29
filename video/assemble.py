"""Assemble demo video v2: title card -> real agents run (x4) -> real-screen app recording -> end card.

Inputs (video/out/): card_title.png, card_end.png (cards.py), agents.gif (agg render of the genuine run),
screen.mkv + scenes.json (record_screen.py), segments.json + audio/*.wav (narration.py).
- Scene starts in screen.mkv are read from the sync marker (top-left square); the voice is placed there.
- 0.5 s crossfades, quiet footer, x4 label on the terminal, Ken Burns push-in (max 1.15x) on 3 key moments.
Outputs: phishresponse_demo.mp4 (< 175 s), phishresponse_demo_silent.mp4, narration.srt, teleprompter.txt, frames/.

  video/.venv/bin/python video/assemble.py [--no-kenburns]
"""
import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out"
FONT_B = "/usr/share/fonts/noto/NotoSans-Bold.ttf"
FONT_R = "/usr/share/fonts/noto/NotoSans-Regular.ttf"
FPS, PAD, XF, SPEED, MAX_S = 30, 0.6, 0.5, 4, 175.0
TERM_BG, APP_BG = "0x272822", "0x242221"
CSS_TO_PX = 1.25  # recording: 1536 CSS px -> 1920 device px
SYNC = {"S2": (255, 0, 0), "S3": (0, 255, 0), "S4": (0, 0, 255), "S5": (255, 255, 0), "S6": (255, 0, 255),
        "S7": (0, 255, 255), "S8": (255, 128, 0), "END": (128, 128, 128)}
KEN_BURNS = [("S2", "the tool finds"), ("S3", "two accounts"), ("S7", "Doctor")]  # 300 metric, red rows, U029 row
KB_ZOOM, KB_LEN, KB_RAMP = 1.12, 3.4, 0.7


def sh(*args):
    r = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode:
        raise SystemExit(f"ffmpeg failed: {' '.join(args)[:300]}\n{r.stderr[-1500:]}")


def duration(path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def scene_starts(video: Path) -> dict:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps={FPS},crop=6:6:3:3,scale=1:1",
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


def tf(name, text):
    p = OUT / f"txt_{name}.txt"
    p.write_text(text, encoding="utf-8")
    return str(p)


def footer(txt):
    return (f"drawtext=fontfile={FONT_R}:textfile={txt}:x=w-tw-34:y=h-th-26:fontsize=22:fontcolor=white@0.6:"
            f"box=1:boxcolor=black@0.35:boxborderw=8")


def smooth(a, b, r):
    r = min(r, (b - a) / 2)
    u = f"clip(min((it-{a:.3f})/{r:.3f},({b:.3f}-it)/{r:.3f}),0,1)"
    return f"({u})*({u})*(3-2*({u}))"


def kenburns_filter(windows, up=1.5):
    """zoompan on a 1.5x upscaled input (less jitter); windows = [(a, b, cx, cy)] in clip seconds / device px."""
    zsum = "+".join(smooth(a, b, KB_RAMP) for a, b, _, _ in windows)
    z = f"1+{KB_ZOOM - 1:.3f}*({zsum})"
    cx, cy = "iw/2", "ih/2"
    for a, b, x, y in reversed(windows):
        cx = f"if(between(it,{a:.3f},{b:.3f}),{x * up:.1f},{cx})"
        cy = f"if(between(it,{a:.3f},{b:.3f}),{y * up:.1f},{cy})"
    return (f"scale={int(1920 * up)}:{int(1080 * up)}:flags=lanczos,"
            f"zoompan=z='{z}':x='clip(({cx})-iw/zoom/2,0,iw-iw/zoom)':y='clip(({cy})-ih/zoom/2,0,ih-ih/zoom)'"
            f":d=1:s=1920x1080:fps={FPS}")


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def chunks(text, limit=84):
    out = []
    for sent in re.split(r"(?<=[.!?:])\s+", text.strip()):
        cur = ""
        for w in sent.split():
            if len(cur) + len(w) + 1 > limit and cur:
                out.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        if cur:
            out.append(cur)
    return out


def two_lines(s, width=42):
    if len(s) <= width:
        return s
    cut = s.rfind(" ", 0, len(s) // 2 + 8)
    return s[:cut] + "\n" + s[cut + 1:] if cut > 0 else s


def enc(*extra):
    return ["-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", *extra]


def main():
    kb = "--no-kenburns" not in sys.argv
    segs = {s["id"]: s for s in json.loads((OUT / "segments.json").read_text())["segments"]}
    sc = json.loads((OUT / "scenes.json").read_text())
    foot = tf("footer", "Real prototype – synthetic data")
    label = tf("label", "Exécution réelle, accélérée ×4")

    # ---- timeline
    d_title = 0.4 + segs["S0"]["duration"] + 0.5 + XF
    t_term = d_title - XF
    d_term = XF + 0.1 + segs["S1"]["duration"] + PAD
    st = scene_starts(OUT / "screen.mkv")
    c0 = st["S2"] - (XF + 0.1)
    d_end = 3.6
    voice = {"S0": 0.4, "S1": t_term + XF + 0.1}

    # ---- clips
    sh("ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-t", f"{d_title:.3f}", "-i", str(OUT / "card_title.png"),
       "-vf", f"zoompan=z='1+0.025*on/{d_title * FPS:.0f}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1920x1080:fps={FPS},"
              f"fade=t=in:st=0:d=0.6", *enc(), str(OUT / "c1_title.mp4"))
    gif_len = duration(OUT / "agents.gif")
    hold = max(0.0, d_term - gif_len / SPEED)
    sh("ffmpeg", "-y", "-i", str(OUT / "agents.gif"), "-vf",
       f"setpts=PTS/{SPEED},fps={FPS},tpad=stop_mode=clone:stop_duration={hold + 0.5:.3f},"
       f"scale=1880:-2:flags=lanczos,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color={TERM_BG},"
       f"drawbox=x=1404:y=22:w=486:h=56:color=0xe53935@0.92:t=fill,"
       f"drawtext=fontfile={FONT_B}:textfile={label}:x=1420:y=33:fontsize=30:fontcolor=white,{footer(foot)},"
       f"trim=duration={d_term:.3f}", *enc(), str(OUT / "c2_term.mp4"))
    windows = []
    if kb:
        start_of = {s["id"]: s["start"] for s in sc["scenes"]}
        for scene, cue in KEN_BURNS:
            box = next((b for b in sc["boxes"] if b["scene"] == scene and b["cue"] == cue), None)
            if box:
                clip_t = lambda bx: st[scene] - c0 + (bx["t"] - start_of[scene])
                a = clip_t(box) - 0.2
                # end the zoom before the next highlight of the same scene (so no box is cut by the zoom)
                nxt = [clip_t(b) for b in sc["boxes"] if b["scene"] == scene and b["t"] > box["t"] + 0.05]
                end = min([a + KB_LEN] + [t - 0.15 for t in nxt])
                windows.append((a, end, (box["x"] + box["w"] / 2) * CSS_TO_PX, (box["y"] + box["h"] / 2) * CSS_TO_PX))
    vf = (f"trim=start={c0:.3f}:end={st['END']:.3f},setpts=PTS-STARTPTS,fps={FPS},"
          f"drawbox=x=0:y=0:w=20:h=20:color={APP_BG}:t=fill,")
    if windows:
        vf += kenburns_filter(windows) + ","
    vf += footer(foot)
    sh("ffmpeg", "-y", "-i", str(OUT / "screen.mkv"), "-vf", vf, *enc("-an"), str(OUT / "c3_screen.mp4"))
    d_screen = duration(OUT / "c3_screen.mp4")
    sh("ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-t", f"{d_end:.3f}", "-i", str(OUT / "card_end.png"),
       "-vf", f"fade=t=out:st={d_end - 0.9:.3f}:d=0.9", *enc(), str(OUT / "c4_end.mp4"))

    # ---- crossfades
    d_term_real = duration(OUT / "c2_term.mp4")
    o1 = duration(OUT / "c1_title.mp4") - XF
    o2 = o1 + d_term_real - XF
    o3 = o2 + d_screen - XF
    voice["S1"] = o1 + XF + 0.1
    voice.update({k: o2 + (st[k] - c0) for k in ("S2", "S3", "S4", "S5", "S6", "S7", "S8")})
    sh("ffmpeg", "-y", "-i", str(OUT / "c1_title.mp4"), "-i", str(OUT / "c2_term.mp4"), "-i", str(OUT / "c3_screen.mp4"),
       "-i", str(OUT / "c4_end.mp4"), "-filter_complex",
       f"[0][1]xfade=transition=fade:duration={XF}:offset={o1:.3f}[a];"
       f"[a][2]xfade=transition=fade:duration={XF}:offset={o2:.3f}[b];"
       f"[b][3]xfade=transition=fade:duration={XF}:offset={o3:.3f}[v]",
       "-map", "[v]", "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-movflags", "+faststart", str(OUT / "phishresponse_demo_silent.mp4"))
    total = duration(OUT / "phishresponse_demo_silent.mp4")

    # ---- narration track (each voice line at its measured scene start)
    with wave.open(segs["S0"]["wav"]) as w:
        sr = w.getframerate()
    track = np.zeros(int((total + 1) * sr), np.int16)
    for k, off in voice.items():
        with wave.open(segs[k]["wav"]) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        i = int(off * sr)
        track[i:i + len(a)] = a[: max(0, len(track) - i)]
    with wave.open(str(OUT / "narration.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes(track[: int(total * sr)].tobytes())
    final = OUT / "phishresponse_demo.mp4"
    sh("ffmpeg", "-y", "-i", str(OUT / "phishresponse_demo_silent.mp4"), "-i", str(OUT / "narration.wav"),
       "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", str(final))
    d = duration(final)

    # ---- subtitles + teleprompter (real spelling, real timings)
    srt, n = [], 1
    tele = ["PhishResponse demo – narration per scene (start in the final video, voice duration)\n"]
    for k in ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"):
        s, t0, dur = segs[k], voice[k], segs[k]["duration"]
        tele.append(f"[{k}] start {int(t0 // 60)}:{t0 % 60:05.2f}   duration {dur:.1f} s\n{s['text']}\n")
        parts = chunks(s["text"])
        tot = sum(len(p) for p in parts)
        t = t0
        for p in parts:
            dt = dur * len(p) / tot
            srt.append(f"{n}\n{srt_time(t)} --> {srt_time(t + dt - 0.05)}\n{two_lines(p)}\n")
            n, t = n + 1, t + dt
    (OUT / "narration.srt").write_text("\n".join(srt), encoding="utf-8")
    (OUT / "teleprompter.txt").write_text("\n".join(tele), encoding="utf-8")

    # ---- frames every 10 s
    fr = OUT / "frames"
    shutil.rmtree(fr, ignore_errors=True)
    fr.mkdir()
    sh("ffmpeg", "-y", "-i", str(final), "-vf", "fps=1/10", str(fr / "frame_%03d.png"))

    info = {"final_s": round(d, 2), "title_s": round(o1 + XF, 2), "terminal_s": round(d_term_real, 2),
            "terminal_real_run_s": round(gif_len, 2), "screen_s": round(d_screen, 2), "end_s": d_end,
            "kenburns_windows_in_screen_clip": [[round(a, 2), round(b, 2)] for a, b, _, _ in windows],
            "voice_offsets_s": {k: round(v, 2) for k, v in voice.items()}}
    (OUT / "assembly.json").write_text(json.dumps(info, indent=1))
    print(json.dumps(info, indent=1))
    assert d < MAX_S, f"video is {d:.1f} s, limit {MAX_S}"


if __name__ == "__main__":
    main()
