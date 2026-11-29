# Handoff for app.py (Yassine)

The engine writes three files to `output/`. Their shape is fixed by CLAUDE.md, and
`common.validate_incident()` checks it on every write.

| File | Status |
|---|---|
| `output/incident.json` | **REAL**, from `agents.py` (LLM-written reports, every sentence cited and checked). `run_all.py` writes the same file with template reports; whichever runs last wins. Reported email C071; abused U024, U186; 27 patients. |
| `output/test_predictions.csv` | **REAL, FINAL**: the full model on the exam, scored once after tag `model-freeze`. `test_predictions_textonly.csv` is the ablation. Results in `results.md`. |
| `output/agent_trace.jsonl` | **REAL**, from `agents.py`. This is an extra file you can show as the agents' steps in the UI. |
| `output/normal_cases.json` | **REAL**, written by `run_all.py` and `agents.py` with identical content (no LLM). What the tool did **not** flag, and why. See below. |

## normal_cases.json (the "don't cry wolf" view)
```
{ "night_logins": [ { "time", "user_id", "name", "role", "shift", "city", "device", "result",
                      "anomaly_score": float, "if_outlier": bool, "reasons": [str], "flagged": bool,
                      "verdict": str, "evidence": "auth.csv#<row>" } ],
  "summary": { "night_logins": int, "flagged": int, "innocent_flagged": int },
  "near_miss_emails": [ { "email_id", "subject", "similarity", "phish_score", "verdict": "Pas dans la campagne" } ] }
```
- `night_logins`: every login of the attack night between 00:00 and 05:00 (2026-11-27), sorted by time. That's 21 now:
  the 4 Sfax attack logins (`flagged: true`) and 17 normal ones, including U029 at 02:14 (`flagged: false`).
- `anomaly_score` comes from the IsolationForest (higher = more unusual). `if_outlier` = the IsolationForest alone
  says unusual. `flagged` = `if_outlier` AND a concrete reason (outside the user's shift, new city, new device), the
  same rule as the investigation.
- `verdict` is `"Normal : horaire de nuit habituel, ville et appareil connus"` or `"Suspect : <reasons>"`.
  Safeguard: a login that is not flagged but still has a reason would get `"Non signalé : <reasons> (pas assez
  inhabituel pour être signalé)"`. This never happens in the current data.
- `summary.innocent_flagged` = flagged logins that are not part of an abused account's session (0 now).
- `near_miss_emails`: the 3 non-campaign emails most similar to the reported email. They're shown to prove the
  campaign finder stops at the right place. Currently R011, R003 and N140-01, all with a phishing score below 0.02.

## Citation format (used in `evidence`, `why` and `reports`)
- **Email:** the bare `email_id`, e.g. `C003-07` (a rewording of campaign seed C003), `N0012`, `R002`.
  Reworded emails have the id `<seed_id>-<nn>`, and the `seed_id` field is kept in the mailbox file.
- **Log row:** `<file>#<row>`, e.g. `auth.csv#17` = data row 17 of `logs/auth.csv`. Rows are 1-based and
  the header is not counted, so `#17` is the 17th line *after* the header, which is `df.iloc[16]` in pandas.
- In free text, citations are inline in square brackets, and several can share a bracket:
  `"Two accounts were used at night from Sfax [auth.csv#1880, auth.csv#1884]."`
- `common.extract_refs(text)` returns the list of refs in a string, in case you want to make them clickable.
- Timeline `evidence` is a short string that contains refs (sometimes bare, sometimes in brackets).
  Use `extract_refs` or show it as it is.

## Language
User-facing text is **French**: actions (`title`, `why`), the 4 reports, timeline `event`, users `evidence`.
Ids, citations, numbers, enums (`status`, `risk`, `sensitivity`) and JSON keys are unchanged. Agent narrations in
`agent_trace.jsonl` (`summary`) are still English.

## Field notes
- `actions[].priority` is an int: 1 = do first. `actions[].id` looks like `"A1"`.
- Times are ISO strings without a timezone (`2026-11-25T02:07:33`), in local hospital time.
- `users[]` lists **every** campaign recipient (300), sorted by risk and then status.
- Demo moment: night-shift doctor **U029** logs in at 02:14 on 27 Nov (same hour as the attack) and is NOT flagged
  (`forensics.login_anomalies()` has per-login scores and reasons if you want to show it).
- Report texts are plain strings and may contain `\n` between paragraphs.
- Containment actions are **proposals only**. Nothing is ever executed.

## agent_trace.jsonl (one JSON object per line)
`{"ts", "agent", "tool", "args", "summary", "fallback", "duration_s"}`, plus optionally
`"rejected_sentences": [str]` (sentences the citation gate threw out: worth showing, it proves the gate works)
and `"reason": str` (why a fallback happened), and `"raw_llm_text": str` (the LLM report that was replaced by
the template).
`summary` is the agent's own narration (cited) or, on fallback, a plain summary.
`agent` is one of Commander, Hunter, Exposure, Forensics, Containment, Communicator.
`fallback: true` means the LLM agent failed and the plain Python function was used instead,
which is worth a small badge in the UI.

## Ground truth (used by the self-checks)
Scoring is done by `hunter.py --exam` (the exam, once), `run_all.py` (self-check against the ground truth)
and `baselines.py`.
`data/ground_truth.json` is generated by `generate_logs.py` with these keys: `campaign_email_ids`, `clicked_users`,
`password_users`, `abused_users`, `accessed_patients`, `patient_zero`
(= the first user who submitted a password).

## Regenerating
```
uv run python generate_logs.py   # logs + ground truth (cached LLM rewording)
uv run python run_all.py         # plain pipeline -> output/incident.json, test_predictions.csv
uv run python agents.py          # same, with the LLM agents on top (falls back automatically)
```
Inputs come from `data/` once the real `data/staff.csv` exists, and from `data/practice/` before that.
Set `PHISH_DATA=...` to force a folder.
