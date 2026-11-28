# phishresponse
AI agents that help a hospital respond to and recover from an AI-written phishing campaign — TuniHack 12.0, Track 5

## Engine (Med)
See `HANDOFF.md` for the output format. Pipeline: `generate_logs.py` → `hunter.py` → `exposure.py` / `forensics.py` → `agents.py` (or `run_all.py` without LLM agents).

### generate_logs.py
- Mailbox: campaign seeds + 2 Ollama rewordings each (id `<seed>-<nn>`, `seed_id` kept) = 300, one per staff member;
  normal seeds reworded up to a 25-min Ollama budget, the rest by template variation, ~1,000 total; tricky emails as-is.
  Rewordings are cached in `data/cache/reword_cache.jsonl` (never reworded twice).
- Simulated week Mon 23 – Fri 27 Nov 2026. Campaign Thu 26 Nov from 09:12. Attack Fri 27 Nov ~02:00 from Sfax
  (IP 198.51.100.23, new device) on 2 of the 7 password users, opening/exporting patient files.
- Noise: night-shift staff log in between 00:00 and 05:00 from their usual city and device; 4 day staff travel (new city);
  5 users get a new phone (new device).
- **Demo night-shift doctor**: a night-shift doctor always logs in at ~02:05 on 27 Nov (same hour as the attack)
  from the usual city and device, and must NOT be flagged. Their id is in `data/generated/sim_meta.json`
  (`demo_night_doctor`).
- `patient_zero` in ground_truth = the first user who submitted their password on the fake site.
- Fixed seed (42): same inputs and cache give byte-identical logs.

### agents.py
Commander (fixed order) → Hunter → Exposure → Forensics → Containment → Communicator, on Ollama qwen2.5:7b with tool calling.
The LLM picks the tool arguments and writes the narration and reports; the plain functions do the work. The Commander checks
every argument and result against the plain pipeline and falls back to the plain function on any error, timeout or mismatch.
Containment only proposes actions. Communicator sentences must cite real email ids or log rows, and every number must
appear in the facts the agent was given; other sentences are rejected (logged in `output/agent_trace.jsonl`).
`uv run python agents.py` (~50 s); `--no-llm` forces the full fallback (= `run_all.py`).
