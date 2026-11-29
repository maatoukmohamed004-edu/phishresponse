"""Record the LIVE Streamlit app with Playwright (Chromium), scene by scene, timed to the narration.

Needs: the app running on http://localhost:8501 and video/out/segments.json (from narration.py).
Viewport 1536x864 at device scale 1.25 -> the page is rendered at 1920x1080 (a 125% zoom look).
Injected only: a visible cursor dot, highlight boxes, smooth scrolling of the Streamlit container, and hiding of
Streamlit's own "skills" pop-up. Nothing in the app's content is changed.
Writes video/out/browser.webm and video/out/scenes.json (start/end of each scene in video time).

  video/.venv/bin/python video/record_browser.py
"""
import json
import shutil
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "video" / "out"
URL = "http://localhost:8502"  # own fresh server: 8501 was an older server with stale cached data
PAD = 0.6
# sync marker colours (top-left 10 px square, covered by a white box in the final edit): one per scene, then END
SYNC = {"S2": "#ff0000", "S3": "#00ff00", "S4": "#0000ff", "S5": "#ffff00", "S6": "#ff00ff", "S7": "#00ffff",
        "S8": "#ff8000", "END": "#808080"}
EXAMPLES = [e["subject"] for e in json.loads((ROOT / "output" / "incident.json").read_text())["campaign"]["examples"]]

INIT_JS = r"""
(() => {
  const css = `[data-testid="stSkillsNudge"]{display:none!important} [data-testid="stToolbar"]{visibility:hidden!important}
    #__sync{position:fixed;left:0;top:0;width:10px;height:10px;background:#000;z-index:2147483647;pointer-events:none}
    #__cur{position:fixed;left:-50px;top:-50px;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;
      background:rgba(230,57,53,.55);border:3px solid #fff;box-shadow:0 0 0 2px rgba(230,57,53,.9),0 2px 10px rgba(0,0,0,.35);
      z-index:2147483647;pointer-events:none;transition:transform .15s}
    #__cur.down{transform:scale(.7)}
    .__hl{position:fixed;border:4px solid #ff9800;border-radius:10px;background:rgba(255,193,7,.13);
      box-shadow:0 0 0 6px rgba(255,152,0,.25),0 0 28px rgba(255,152,0,.55);z-index:2147483646;pointer-events:none;
      opacity:0;transition:opacity .35s ease}`;
  const add = () => {
    if (document.getElementById('__cur')) return;
    const s = document.createElement('style'); s.textContent = css; document.head.appendChild(s);
    const c = document.createElement('div'); c.id = '__cur'; document.body.appendChild(c);
    const k = document.createElement('div'); k.id = '__sync'; document.body.appendChild(k);
    addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', () => c.classList.add('down'), true);
    addEventListener('mouseup', () => c.classList.remove('down'), true);
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', add); else add();
  window.__main = () => document.querySelector('[data-testid="stMain"]') || document.querySelector('section.main');
  window.__scrollTo = (y, ms) => new Promise(res => {
    const m = __main(); const y0 = m.scrollTop; const y1 = Math.max(0, Math.min(y, m.scrollHeight - m.clientHeight));
    const t0 = performance.now(); const ease = t => t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3) / 2;
    const step = now => { const t = Math.min(1, (now - t0) / ms); m.scrollTop = y0 + (y1 - y0) * ease(t);
      if (t < 1) requestAnimationFrame(step); else res(); };
    requestAnimationFrame(step); });
  window.__docY = el => { const m = __main(); return el.getBoundingClientRect().top - m.getBoundingClientRect().top + m.scrollTop; };
  window.__hlBox = (x, y, w, h) => { const d = document.createElement('div'); d.className = '__hl';
    Object.assign(d.style, {left: (x - 8) + 'px', top: (y - 8) + 'px', width: (w + 16) + 'px', height: (h + 16) + 'px'});
    document.body.appendChild(d); requestAnimationFrame(() => d.style.opacity = 1); };
  window.__sync = col => { const k = document.getElementById('__sync'); if (k) k.style.background = col; };
  window.__hlClear = () => document.querySelectorAll('.__hl').forEach(d => { d.style.opacity = 0; setTimeout(() => d.remove(), 400); });
})();
"""


class Rec:
    def __init__(self, page, t0):
        self.p, self.t0, self.cur = page, t0, (760, 430)
        self.failures, self.boxes, self.where = [], [], (None, None)

    def now(self):
        return time.monotonic() - self.t0

    # ---- primitives
    def scroll_to_y(self, y, ms=1100):
        self.p.evaluate(f"() => __scrollTo({y}, {ms})")
        self.p.wait_for_timeout(120)

    def scroll_to(self, loc, offset=70, ms=1100):
        y = loc.evaluate("el => __docY(el)")
        self.scroll_to_y(y - offset, ms)

    def glide(self, x, y, ms=650):
        x0, y0 = self.cur
        n = max(8, int(ms / 16))
        for i in range(1, n + 1):
            t = i / n
            e = 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2
            self.p.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            self.p.wait_for_timeout(16)
        self.cur = (x, y)

    def clear(self):
        self.p.evaluate("() => __hlClear()")

    def box(self, x, y, w, h, point=True):
        self.clear()
        if point:
            self.glide(x + min(w * 0.5, 160), y + h * 0.5)
        self.p.evaluate(f"() => __hlBox({x}, {y}, {w}, {h})")
        self.boxes.append({"scene": self.where[0], "cue": self.where[1], "t": round(self.now(), 3),
                           "x": x, "y": y, "w": w, "h": h})

    def hl(self, *locs, point=True):
        bbs = [l.bounding_box() for l in locs]
        bbs = [b for b in bbs if b]
        if not bbs:
            raise RuntimeError("nothing to highlight")
        x0, y0 = min(b["x"] for b in bbs), min(b["y"] for b in bbs)
        x1, y1 = max(b["x"] + b["width"] for b in bbs), max(b["y"] + b["height"] for b in bbs)
        self.box(x0, y0, x1 - x0, y1 - y0, point)

    def df_rows(self, df, first, n, col_x0=None, col_x1=None):
        """Highlight data rows of a canvas dataframe (header ~36 px, rows 35 px)."""
        b = df.bounding_box()
        x = b["x"] + (col_x0 or 0)
        w = (col_x1 or b["width"]) - (col_x0 or 0)
        self.box(x, b["y"] + 36 + 35 * first, w, 35 * n)

    def df_col(self, df, col_x0, col_x1, rows=10):
        b = df.bounding_box()
        self.box(b["x"] + col_x0, b["y"], col_x1 - col_x0, min(b["height"], 36 + 35 * rows))


def heading(page, text):
    return page.locator(f"xpath=//*[self::h1 or self::h2 or self::h3][contains(normalize-space(.), \"{text}\")]").first


def df_after(page, text):
    return page.locator(f"xpath=//*[self::h2 or self::h3][contains(normalize-space(.), \"{text}\")]"
                        f"/following::*[@data-testid='stDataFrame'][1]").first


def run_scene(r, seg, actions, log):
    """actions: list of (phrase or fraction, fn). Each fn runs when its phrase is about to be spoken."""
    text, dur = seg["text"], seg["duration"]
    r.p.evaluate(f"() => __sync('{SYNC[seg['id']]}')")
    start = r.now()
    for cue, fn in actions:
        frac = cue if isinstance(cue, float) else max(0.0, text.find(cue) / len(text))
        wait = start + frac * dur - r.now()
        if wait > 0:
            r.p.wait_for_timeout(int(wait * 1000))
        r.where = (seg["id"], cue if isinstance(cue, str) else f"{cue:.2f}")
        try:
            fn()
        except Exception as e:  # keep recording; screenshot for debugging
            shot = OUT / f"fail_{seg['id']}_{len(r.failures)}.png"
            r.p.screenshot(path=str(shot))
            r.failures.append(f"{seg['id']} @ {cue!r}: {type(e).__name__}: {str(e)[:160]} -> {shot.name}")
    rest = start + dur + PAD - r.now()
    if rest > 0:
        r.p.wait_for_timeout(int(rest * 1000))
    log.append({"id": seg["id"], "start": round(start, 3), "end": round(r.now(), 3), "duration_voice": dur})
    print(f"  {seg['id']}: {start:6.2f} -> {r.now():6.2f} s")


def run_scenes(page, r, segs):
    """All scenes S2..S8 on an already loaded page (headless or real screen). Returns the scene log."""
    log = []

    # S2 (with the browser's top scene S1 at its start): reported email, metric 300, examples
    run_scene(r, segs["S2"], [
        (0.02, lambda: r.hl(heading(page, "Email signalé"), page.get_by_text("Sujet :").first)),
        ("the tool finds", lambda: (r.clear(), r.scroll_to(heading(page, "Étape 1")),
                                    r.hl(page.get_by_test_id("stMetric").filter(has_text="Emails dans la campagne")))),
        ("Look at the examples", lambda: r.hl(heading(page, "Exemples d'emails"), page.locator(
            f"xpath=//strong[normalize-space(.)=\"{EXAMPLES[-1]}\"]/ancestor::*[@data-testid='stVerticalBlock'][1]").first)),
    ], log)

    people = df_after(page, "Personnes à risque")
    # S3: red rows U024/U186 -> patient files -> evidence column
    run_scene(r, segs["S3"], [
        (0.0, lambda: (r.clear(), r.scroll_to(heading(page, "Étape 2")))),
        ("two accounts", lambda: r.df_rows(people, 0, 2)),
        ("Twenty-seven", lambda: (r.clear(), r.scroll_to(heading(page, "Dossiers patients")),
                                  r.hl(page.get_by_test_id("stMetric").filter(has_text="sensibilité"),
                                       df_after(page, "Dossiers patients consultés")))),
        ("Every line", lambda: (r.clear(), r.scroll_to(heading(page, "Étape 2")), r.df_col(people, 798, 1376, rows=6))),
    ], log)

    # S4: hover the 02:10 point of the timeline
    def hover_point():
        pts = page.locator(".scatterlayer .points path")
        b = pts.nth(12).bounding_box()
        r.glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=900)
        page.mouse.move(b["x"] + b["width"] / 2 + 0.5, b["y"] + b["height"] / 2)
    run_scene(r, segs["S4"], [
        (0.0, lambda: (r.clear(), r.scroll_to(heading(page, "Étape 3"), offset=40))),
        (0.12, hover_point),
    ], log)

    # S5: approve priority 1
    def approve():
        btn = page.get_by_role("button", name="Approuver").first
        b = btn.bounding_box()
        r.glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        btn.click()
        ok = page.get_by_text("Approuvé par Youssef").first
        ok.wait_for(timeout=8000)
        r.hl(ok, point=False)
    run_scene(r, segs["S5"], [
        (0.0, lambda: (r.glide(760, 430, 300), r.clear(), r.scroll_to(heading(page, "Étape 4")),
                       r.hl(page.get_by_text("Priorité 1").first))),
        ("approves", approve),
    ], log)

    # S6: reports, Patients tab, a grey citation
    def patients_tab():
        tab = page.get_by_role("tab", name="Patients")
        b = tab.bounding_box()
        r.glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        tab.click()
        page.wait_for_timeout(400)
    run_scene(r, segs["S6"], [
        (0.0, lambda: (r.clear(), r.scroll_to(heading(page, "Étape 5")))),
        ("the patients", patients_tab),
        ("A sentence without", lambda: r.hl(page.locator("span[style*='158, 158, 158'] >> visible=true").first)),
    ], log)

    # S7: normal case
    night = df_after(page, "Cas normal")
    def near_miss():
        exp = page.get_by_text("Emails proches mais PAS dans la campagne").first
        r.clear()
        r.scroll_to(exp, offset=330)
        b = exp.bounding_box()
        r.glide(b["x"] + 120, b["y"] + b["height"] / 2)
        exp.click()
        page.wait_for_timeout(700)
        df = page.locator("xpath=//*[contains(normalize-space(.), 'Emails proches mais PAS dans la campagne')]"
                          "/following::*[@data-testid='stDataFrame'][1]").first
        r.df_rows(df, 0, 1)
    run_scene(r, segs["S7"], [
        (0.0, lambda: (r.clear(), r.scroll_to(heading(page, "Cas normal")))),
        ("Doctor", lambda: r.df_rows(night, 8, 1)),
        ("Twenty-one", lambda: r.hl(page.get_by_test_id("stMetric").filter(has_text="Connexions de nuit"),
                                    page.get_by_test_id("stMetric").filter(has_text="Innocents signalés"))),
        ("And this real", near_miss),
    ], log)

    # S8: transparency, slow scroll through the agent cards
    def open_reasoning():
        exp = page.get_by_text("Voir le raisonnement des agents").first
        r.clear()
        r.scroll_to(heading(page, "Transparence"))
        b = exp.bounding_box()
        r.glide(b["x"] + 140, b["y"] + b["height"] / 2)
        exp.click()
        page.wait_for_timeout(800)
    def slow_scroll():
        m = page.evaluate("() => { const m = __main(); return [m.scrollTop, m.scrollHeight - m.clientHeight]; }")
        badge = page.get_by_text("plan B").first
        if badge.count() and badge.is_visible():
            r.scroll_to(badge, offset=300, ms=1500)
            r.hl(badge)
        else:
            remaining = max(1500, int((segs["S8"]["duration"] * 0.55) * 1000))
            r.scroll_to_y(m[1], ms=remaining)
            page.wait_for_timeout(remaining)
    run_scene(r, segs["S8"], [
        (0.0, open_reasoning),
        (0.12, slow_scroll),
    ], log)

    return log


def main():
    segs = {s["id"]: s for s in json.loads((OUT / "segments.json").read_text())["segments"]}
    vid_dir = OUT / "pw_video"
    shutil.rmtree(vid_dir, ignore_errors=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1536, "height": 864}, device_scale_factor=1.25,
                                  record_video_dir=str(vid_dir), record_video_size={"width": 1920, "height": 1080})
        ctx.add_init_script(INIT_JS)
        page = ctx.new_page()
        r = Rec(page, time.monotonic())
        page.goto(URL, wait_until="networkidle")
        page.get_by_text("Transparence").first.wait_for(timeout=60000)
        page.wait_for_timeout(2500)
        page.evaluate("() => __main().scrollTop = 0")
        page.mouse.move(*r.cur)
        page.wait_for_timeout(800)
        log = run_scenes(page, r, segs)
        page.evaluate(f"() => __sync('{SYNC['END']}')")
        page.wait_for_timeout(1000)
        video_path = page.video.path()
        ctx.close()
        browser.close()
    shutil.copy(video_path, OUT / "browser.webm")
    (OUT / "scenes.json").write_text(json.dumps({"scenes": log, "failures": r.failures, "boxes": r.boxes}, indent=1))
    print("failures:", r.failures or "none")


if __name__ == "__main__":
    main()
