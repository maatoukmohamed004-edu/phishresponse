# Demo video (3-minute jury video)

Everything shown is the real prototype: a genuine `agents.py` run (only sped up ×4, labelled) and the live
Streamlit app recorded by Playwright. The narration's numbers are read from this run's `output/` files and
asserted, so a mismatch stops the build.

```
video/setup_tools.sh                                # once: Playwright + Chromium, Piper + voice, agg (all outside the project env)
video/.venv/bin/python video/record_terminal.py video/out/agents.cast   # REAL run of `uv run python agents.py` (rewrites output/)
video/bin/agg --font-family "Noto Sans Mono" --font-size 26 --theme monokai --idle-time-limit 1000 \
    --last-frame-duration 1 --fps-cap 30 video/out/agents.cast video/out/agents.gif
video/.venv/bin/python video/narration.py           # Piper WAVs, numbers checked against output/
uv run streamlit run app.py --server.headless true --server.port 8502 &   # a FRESH server (st.cache_data!)
video/.venv/bin/python video/record_browser.py      # live app, scenes timed to the voice
video/.venv/bin/python video/assemble.py            # -> video/out/phishresponse_demo.mp4 (checked < 175 s)
```

- The app server must be started **after** the agents run: `app.py` caches `incident.json` (`st.cache_data`), so an
  older server shows old data. Port 8502 was used because 8501 was busy with an older server.
- Injected into the page only: a cursor dot, highlight boxes, smooth scrolling, a 10 px sync marker (covered in the
  edit), and hiding Streamlit's own toolbar / "skills" pop-up. The app's content is not changed.
- The voice is placed at the scene starts measured from the sync marker in the video itself (Playwright's
  timestamps drift by several seconds).
- Tools: Playwright 1.49.1 (Chromium), Piper TTS 1.3.0 with `en_US-lessac-medium`, agg 1.5.0, ffmpeg.
