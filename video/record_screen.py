"""Record the REAL screen: kiosk Chromium on an empty Hyprland workspace, driven over CDP, captured by wf-recorder.

- Fresh Streamlit server expected on http://localhost:8502 (start it AFTER the agents run: app.py caches incident.json).
- For the recording only: monitor scale 1.25 (Chromium renders 1:1 at a 1536 px CSS width -> sharp text, app fills
  the whole 1920x1080 frame), OS cursor hidden (an injected cursor dot is shown instead), empty workspace 6.
  Everything is restored in `finally` (scale, cursor, workspace, browser).
- Screen kept awake with systemd-inhibit around wf-recorder. No notification daemon runs on this machine.
Writes video/out/screen.mkv (1920x1080, 30 fps, x264 crf 18) and video/out/scenes.json.

  video/.venv/bin/python video/record_screen.py
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_browser as RB  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out"
CHROME = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux/chrome"))[-1]
WORKSPACE, REC_SCALE, CDP = "6", 1.25, 9222


def lua(code):  # Hyprland 0.57 uses a Lua API (`hyprctl keyword/dispatch` no longer apply)
    out = subprocess.run(["hyprctl", "eval", code], capture_output=True, text=True).stdout.strip()
    if out != "ok":
        raise RuntimeError(f"hyprctl eval failed: {code} -> {out}")


def dnd(state=None):
    if state is None:
        return subprocess.run(["noctalia", "msg", "notification-dnd-status"], capture_output=True, text=True).stdout.strip()
    subprocess.run(["noctalia", "msg", "notification-dnd-set", state], capture_output=True)


def hypr(*args, j=False):
    r = subprocess.run(["hyprctl", *(["-j"] if j else []), *args], capture_output=True, text=True, check=True)
    return json.loads(r.stdout) if j else r.stdout.strip()


def main():
    segs = {s["id"]: s for s in json.loads((OUT / "segments.json").read_text())["segments"]}
    mon = [m for m in hypr("monitors", j=True) if m["focused"]][0]
    ws0 = hypr("activeworkspace", j=True)["id"]
    cur_inv0 = bool(hypr("getoption", "cursor:invisible", j=True).get("bool", False))
    dnd0 = dnd()
    mon_set = lambda scale: lua(f'hl.monitor({{output = "{mon["name"]}", mode = "{mon["width"]}x{mon["height"]}@'
                                f'{round(mon["refreshRate"])}", position = "{mon["x"]}x{mon["y"]}", scale = "{scale}"}})')
    profile = OUT / "chrome-profile"
    shutil.rmtree(profile, ignore_errors=True)
    chrome = rec = None
    try:
        dnd("on")
        mon_set(REC_SCALE)
        lua("hl.config({cursor = {invisible = true}})")
        lua(f"hl.dispatch(hl.dsp.focus({{workspace = {WORKSPACE}}}))")
        time.sleep(1.0)
        chrome = subprocess.Popen([str(CHROME), "--kiosk", "--ozone-platform=wayland", f"--remote-debugging-port={CDP}",
                                   f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                                   "--disable-features=Translate", "--password-store=basic", "--hide-scrollbars",
                                   RB.URL], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        with sync_playwright() as pw:
            for _ in range(60):
                try:
                    browser = pw.chromium.connect_over_cdp(f"http://localhost:{CDP}")
                    break
                except Exception:
                    time.sleep(0.5)
            ctx = browser.contexts[0]
            ctx.add_init_script(RB.INIT_JS)
            page = ctx.pages[0]
            page.reload(wait_until="networkidle")
            page.get_by_text("Transparence").first.wait_for(timeout=60000)
            page.wait_for_timeout(2500)
            vp = page.evaluate("() => [innerWidth, innerHeight, devicePixelRatio]")
            print("viewport CSS px + DPR:", vp)
            page.evaluate("() => { __main().scrollTop = 0; __sync('#000000'); }")
            r = RB.Rec(page, 0)
            page.mouse.move(*r.cur)
            page.wait_for_timeout(1200)
            rec = subprocess.Popen(["systemd-inhibit", "--what=idle:sleep:handle-lid-switch", "--why=demo recording",
                                    "wf-recorder", "-o", mon["name"], "-f", str(OUT / "screen.mkv"), "-y",
                                    "-c", "libx264", "-p", "crf=18", "-p", "preset=veryfast", "-r", "30", "-x", "yuv420p"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(2.0)
            r.t0 = time.monotonic()
            log = RB.run_scenes(page, r, segs)
            page.evaluate(f"() => __sync('{RB.SYNC['END']}')")
            page.wait_for_timeout(1500)
            os.killpg(rec.pid, signal.SIGINT)
            rec.wait(timeout=30)
            rec = None
            (OUT / "scenes.json").write_text(json.dumps({"viewport": vp, "scenes": log, "failures": r.failures,
                                                         "boxes": r.boxes}, indent=1))
            print("failures:", r.failures or "none")
            browser.close()
    finally:
        if rec:
            os.killpg(rec.pid, signal.SIGINT)
        if chrome:
            try:
                os.killpg(chrome.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        lua(f'hl.monitor({{output = "{mon["name"]}", mode = "preferred", position = "auto", scale = "auto"}})')  # as in config
        time.sleep(1.0)
        if abs([m for m in hypr("monitors", j=True) if m["name"] == mon["name"]][0]["scale"] - mon["scale"]) > 1e-3:
            mon_set(mon["scale"])
        lua(f"hl.config({{cursor = {{invisible = {'true' if cur_inv0 else 'false'}}}}})")
        lua(f"hl.dispatch(hl.dsp.focus({{workspace = {ws0}}}))")
        dnd(dnd0 if dnd0 in ("on", "off") else "off")
        now = [m for m in hypr("monitors", j=True) if m["name"] == mon["name"]][0]
        print("restored: scale", now["scale"], "| workspace", hypr("activeworkspace", j=True)["id"], "| dnd", dnd(),
              "| cursor invisible", hypr("getoption", "cursor:invisible", j=True).get("bool"))


if __name__ == "__main__":
    main()
