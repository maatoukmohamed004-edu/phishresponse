"""Title and end cards: dark HTML rendered to 1920x1080 PNG with Playwright (no account, no API key).

  video/.venv/bin/python video/cards.py   -> video/out/card_title.png, video/out/card_end.png
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "video" / "out"

CSS = """
html,body{margin:0;width:1920px;height:1080px;overflow:hidden;background:#242221;color:#fafafa;
  font-family:'Noto Sans','Source Sans Pro',sans-serif}
.wrap{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;align-items:center;
  background:radial-gradient(1200px 700px at 50% 42%,#33302e 0%,#242221 72%)}
.bar{width:120px;height:6px;border-radius:3px;background:linear-gradient(90deg,#ff4b4b,#ff9800);margin-bottom:46px}
h1{font-size:132px;font-weight:800;letter-spacing:-2px;margin:0}
.sub{font-size:46px;color:#ffc107;margin-top:26px;font-weight:600}
.small{font-size:32px;color:#a3a8b8;margin-top:26px}
.foot{position:absolute;bottom:42px;font-size:24px;color:#6b7280;letter-spacing:.5px}
"""

TITLE = """<div class=wrap><div class=bar></div><h1>PhishResponse</h1>
<div class=sub>TuniHack 12.0 · Track 5 — Response &amp; Recovery</div>
<div class=small>5 agents IA locaux · uv run python agents.py</div>
<div class=foot>Real prototype – synthetic data</div></div>"""

END = """<div class=wrap><div class=bar></div><h1>PhishResponse</h1>
<div class=sub>One reported email → a cited incident file in under a minute</div>
<div class=small>Local AI agents · human approval · every sentence cites its log line</div>
<div class=foot>Real prototype – synthetic data · TuniHack 12.0 · Track 5</div></div>"""


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1920, "height": 1080})
        for name, body in (("card_title", TITLE), ("card_end", END)):
            pg.set_content(f"<!doctype html><meta charset=utf-8><style>{CSS}</style>{body}")
            pg.wait_for_timeout(300)
            pg.screenshot(path=str(OUT / f"{name}.png"))
        b.close()
    print("cards written")


if __name__ == "__main__":
    main()
