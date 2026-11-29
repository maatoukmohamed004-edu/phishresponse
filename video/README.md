# Demo video (v2: real-screen capture, dark theme, Kokoro voice)

Everything shown is the real prototype: a genuine `agents.py` run (only sped up ×4, labelled) and the live
Streamlit app on the real screen. Narration numbers are read from this run's `output/` files and asserted.

```
video/setup_tools.sh                                   # once: Playwright+Chromium, Kokoro-82M (onnx) + voices, faster-whisper, agg
video/.venv/bin/python video/record_terminal.py video/out/agents.cast    # GENUINE run, 140 cols, `| fold -s` (rewrites output/)
video/bin/agg --font-family "Noto Sans Mono" --font-size 22 --line-height 1.35 --theme monokai --idle-time-limit 1000 \
    --last-frame-duration 1 --fps-cap 30 video/out/agents.cast video/out/agents.gif
video/.venv/bin/python video/narration.py              # Kokoro af_heart, speed 0.95; numbers checked against output/
video/.venv/bin/python video/voice_test.py             # (optional) how the voice / name spellings were chosen
uv run streamlit run app.py --server.port 8502 &       # FRESH server after the run (app caches incident.json); dark theme from .streamlit/config.toml
video/.venv/bin/python video/record_screen.py          # kiosk Chromium on Hyprland workspace 6, CDP-driven, wf-recorder
video/.venv/bin/python video/cards.py                  # title / end cards (HTML -> PNG)
video/.venv/bin/python video/assemble.py               # -> video/out/phishresponse_demo.mp4 (+ silent, .srt, teleprompter, frames/)
```

- `record_screen.py` changes for the recording only, and restores in `finally`: monitor scale 1.5 -> 1.25 (Chromium
  then renders 1:1 at 1536 CSS px, sharp, full frame), OS cursor hidden (an injected cursor dot is shown), Noctalia
  Do-Not-Disturb on, workspace 6. Hyprland 0.57 uses a Lua API: `hyprctl eval 'hl.…'` (`keyword` no longer applies).
  The screen is kept awake with `systemd-inhibit` around `wf-recorder` (1920x1080, 30 fps, x264 crf 18).
- Injected into the page only: cursor dot, highlight boxes, smooth scrolling of `stMain`, a 10 px sync marker (covered
  in the edit), and hiding Streamlit's toolbar / "skills" pop-up. The app's content is not changed.
- Voice: Kokoro af_heart (lowest word error rate when transcribed back by faster-whisper, vs am_michael and bm_george).
  "Sfax" was read "ESS-fax", so its phonemes are corrected to "sfæks" in the TTS only; subtitles keep the real spelling.
- Edit: 0.5 s crossfades, footer "Real prototype – synthetic data", Ken Burns push-in (1.12x) on the 300 metric, the
  red rows and the U029 row (each zoom ends before the next highlight), voice placed at the scene starts measured
  from the sync marker. Cards are HTML rendered with Playwright (no Remotion: Node was available but not needed).
