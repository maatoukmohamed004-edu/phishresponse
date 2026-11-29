# PhishResponse
AI agents that help a hospital respond to and recover from an AI-written phishing campaign — TuniHack 12.0, Track 5

**Team:** Mohamed Sadok Zitouni, Rahma Rekik, Mohamed Maatouk, Yassine Chaabani · TuniHack 12.0 (OSSEC, ENSI), Track 5 Response & Recovery
**Demo video:** https://youtu.be/BaH4YGac41k · **Report:** report/ · **All results and every mistake:** results.md

The scenario: the fictional Clinique Ibn Sina (Tunis, 300 staff) receives ~300 differently worded fake CNAM emails.
40 people click, 7 type their password, and 2 accounts are used at ~2 a.m. from another city to open patient files.
PhishResponse lets **one IT person** go from "a colleague reported this email" to a cited incident file: who is
exposed, what the attacker did, which patients are affected, what to do first, and four ready-to-send reports.
Everything runs locally (Ollama + CPU models). All data is synthetic, and all links end in `.example`.

## Requirements
- Python 3.12
- [uv](https://docs.astral.sh/uv/), then `uv sync` (exact versions in `uv.lock`),
  or without uv: `pip install -r requirements.txt` (installs the CPU build of torch)
- [Ollama](https://ollama.com), then `ollama pull qwen2.5:7b`
  (without Ollama, `demo.py --fast` still runs the full pipeline without the LLM)
- The embedding model `paraphrase-multilingual-MiniLM-L12-v2` (~470 MB, Hugging Face) is only downloaded when new
  emails must be embedded (e.g. `hunter.py` on new data). `data/cache/embeddings.npz` (7.5 MB, committed) already holds
  the embeddings of every email in the repo, so `demo.py --fast` runs offline after cloning (tested with
  `HF_HUB_OFFLINE=1` and an empty Hugging Face cache)
- Tested on: CachyOS Linux, RTX 3050 6 GB (Ollama on GPU), embeddings on CPU

## Quick start (demo)
```
uv sync
uv run python demo.py            # data check -> agents (falls back to the plain pipeline) -> check -> Streamlit UI
uv run python demo.py --backup   # same, with the frozen backup UI (backup/app_backup.py)
uv run python demo.py --fast     # no LLM at all (~3 s)
uv run python demo.py --no-app   # prepare and check only
```
- `demo.py` rebuilds the mailbox and logs from the cache if they're missing (no new LLM calls).
- It runs `agents.py` when Ollama answers, with a 240 s timeout. If Ollama is down, or the agents fail or produce
  an invalid file, it runs `run_all.py` instead.
- It then checks `output/incident.json` against the handshake shape and starts `streamlit run app.py`.
- `backup/app_backup.py` is an exact, frozen copy of Yassine's `app.py` at commit `93f3b55`
  (sha1 `7a9f71b3…`). It's there in case the live UI breaks during the demo. Run it from the repo root: it reads `output/`.
- The agents take **~45–57 s** warm. The first run after a reboot took **131 s**, while Ollama loaded the model.
  Run `demo.py --no-app` once before presenting.

## Architecture
```
 data/*.csv, *.jsonl ──► generate_logs.py ──► data/generated/emails.jsonl (mailbox)
 (staff, patients,          │  Ollama rewording     logs/mail_events.csv  proxy.csv  auth.csv  ehr_access.csv
  seed emails)              │  (cached)              data/ground_truth.json (only for self-checks)
                            ▼
 reported email ──► hunter.py        find_campaign(): embeddings + classifier + shared link domain
                    exposure.py      who received / clicked / gave a password, risk level
                    forensics.py     IsolationForest on logins -> abused accounts, patient files, timeline
                    response.py      containment PROPOSALS, template reports, citation gate
                            │
            run_all.py (plain, ~1 s)   or   agents.py (LLM on top, ~50 s, falls back to the plain functions)
                            ▼
              output/incident.json  (+ output/agent_trace.jsonl)  ──►  app.py (Streamlit, Yassine)
```
Rule of the design: **plain functions do the work, agents sit on top.** Every agent result is checked against the
plain pipeline, so the demo can't be worse than `run_all.py`.

## Files
| File | What it does |
|---|---|
| `common.py` | Paths, data-folder switch (`data/` or `data/practice/`, or `PHISH_DATA=`), citation format, `validate_incident()` (handshake shape) |
| `make_practice.py` | Small practice inputs in the real format (used before the real data arrived) |
| `generate_logs.py` | Builds the mailbox (seeds + qwen2.5:7b rewordings) and simulates two weeks of logs plus the attack |
| `hunter.py` | Phishing classifier and `find_campaign(email_id)`. Frozen at tag `model-freeze` |
| `exposure.py` | Status per recipient (received < clicked < password < abused), risk level, cited evidence |
| `forensics.py` | Login anomaly detection, abused accounts, patient files opened, timeline |
| `response.py` | Containment proposals (never executed), template reports, citation gate |
| `run_all.py` | Plain end-to-end pipeline plus a self-check against `data/ground_truth.json` |
| `agents.py` | Commander + 5 agents on Ollama tool calling, fixed order, with fallback |
| `demo.py` | One-command demo (see above) |
| `app.py` | Streamlit UI (Yassine). `backup/app_backup.py` = frozen copy |
| `HANDOFF.md` | Exact output format and citation conventions for the UI |
| `results.md` | All measured results, including every mistake on the exam |
| `SOURCES.md` | Every external model and library |

## How each step works

### 1. generate_logs.py: data
- **Mailbox:**
  - **Campaign:** each of the 100 campaign seeds gets 2 rewordings from qwen2.5:7b (French, plus some Arabic and
    English) = 300 emails, one per staff member. Rewordings have the id `<seed>-<nn>` and keep `seed_id`.
  - **Normal:** the 150 normal seeds are reworded within a 25-minute Ollama budget, and template variation fills
    the rest, for 1,000 normal emails. The 50 tricky legit emails are kept as they are.
  - **Cache:** every rewording is cached in `data/cache/reword_cache.jsonl`, keyed by seed text, variant, prompt
    version and model, so nothing is reworded twice. Outputs with stray scripts (Chinese, Korean, Cyrillic) are rejected and retried.
- **Logs (fixed seed 42, so reruns give byte-identical files):**
  - Baseline week 16–20 Nov (logins only), then the incident week 23–27 Nov.
  - Campaign Thu 26 Nov from 09:12. Attack Fri 27 Nov from 02:00 from Sfax (IP 198.51.100.23, unknown laptop) on 2
    of the 7 password users. They open and export patient files.
  - Noise:
    - night-shift staff log in between 00:00 and 05:00 from their usual city and device;
    - 4 day staff travel (new city);
    - 5 users get a new phone (new device);
    - normal browsing and EHR work.
  - **Demo moment:** a night-shift doctor (U029 in the current data) logs in at 02:14 on 27 Nov, the same hour as the
    attack, from the usual city and device, and must NOT be flagged.
- `data/ground_truth.json` holds the true answers (`patient_zero` = the first user who typed their password). It is
  only used for self-checks, never by the investigation itself.

### 2. hunter.py: finding the campaign
- **Features:**
  - embeddings from `paraphrase-multilingual-MiniLM-L12-v2` (one model for French, Arabic, darija and English), on the
    subject, body and link domains;
  - 3 link flags: has a link, has an external link, lookalike domain (a brand like `cnam` or `ibnsina` on a non-official
    domain).

  Never sender or timestamp: their format differs between the data files, so they would leak the label.
- **Classifier:** LogisticRegression trained on `split=train` only. The threshold is picked on out-of-fold scores
  (5 folds grouped by seed, so rewordings of one seed never sit on both sides).
- **`find_campaign(email_id)`:** an email joins the campaign if ANY of these signals matches. The result lists which
  signals matched for each email.
  - very similar wording;
  - related wording + high phishing score + external link;
  - same external domain as the reported email + high phishing score.
- **Text-only ablation:** the same pipeline with every URL and domain removed, for honest comparison.
- **Freeze:** the exam (`data/test/exam.jsonl`) was scored **once**, after git tag `model-freeze`, with
  `hunter.py --exam`. Nothing in `hunter.py` changed afterwards.

### 3. exposure.py and forensics.py: who is affected, what the attacker did
- **Status:** highest stage reached, from mail events and proxy logs (visit / form_submit on the campaign domain).
  Clinical staff with EHR access go up one risk level.
- **Login anomalies:**
  - IsolationForest on `hour` (sin/cos), `new_city`, `new_device` and `off_shift`.
  - A login is flagged only if the IsolationForest marks it as unusual **and** it has a concrete reason (outside the
    user's shift, a city never seen, or a device never seen after a 3-login warm-up).
  - A rare hour alone is never enough, which is what keeps the night-shift doctor clean.
- **Abused account:** a flagged successful login *after* the user typed their password on the fake site.
- **Patient files:** EHR rows of an abused account within 3 h of the anomalous login, with sensitivity.
- **Timeline:** every key event, each with a log-row citation.

### 4. response.py and agents.py: actions and reports
- **Containment:** proposes 8 prioritised actions (disable accounts, block IP, reset passwords, purge emails, block
  domain, preserve logs, prepare INPDP notification, contact clickers). No function can execute anything.
- **Agents:** Commander → Hunter → Exposure → Forensics → Containment → Communicator, in a fixed order, on
  qwen2.5:7b. The LLM picks the tool arguments and writes the narration and reports.
- **Fallback:** if a choice is wrong, a call fails or times out, or the result differs from the plain pipeline, the
  plain function is used and `fallback: true` is logged in `output/agent_trace.jsonl`.
- **Citation gate.** Each report sentence is kept only if:
  - every token in its brackets is a real email id or log row (`[C071]`, `[auth.csv#3183]`);
  - brackets are balanced and not nested;
  - it has at least 4 real words;
  - every number in it appears in the facts the agent was given.

  If too few sentences survive, the French template report is used instead.
- **Language:** user-facing text is French. Ids, citations, numbers and JSON keys are unchanged.

## Output format
See `HANDOFF.md`. Short version: `output/incident.json` (campaign, users, timeline, patients_accessed, actions,
reports) and `output/test_predictions.csv` (`email_id,predicted_label,score`, one row per exam email).
Citations: email ids are bare (`C071`), log rows are `<file>#<row>` (1-based data row, header excluded).

## Results (details and every mistake in `results.md`)
- **Exam, full model:** recall 33/40, precision 33/33, 0/40 false alarms. Its 33 hits are exactly the 33 phish emails
  that contain a link, and no legit exam email contains a link, so this number mostly measures "has a link".
- **Exam, text-only:** recall 20/40, precision 20/21, 1/40 false alarm. This is the honest measure of what the model
  understood from the words. It's weak because it was trained on one campaign theme. All 7 link-free scams (CEO fraud,
  gift cards, QR code, data requests) were missed by both versions.
- **Generated mailbox:** `find_campaign` recovers 300/300 campaign emails. `run_all.py` matches the ground truth on
  clicks (40), passwords (7), abused accounts (2), patients (27) and patient zero. This is our own synthetic data, so
  it's an easy world.
- **Night-shift doctor:** 7 logins between 00:00 and 06:00, 0 flagged. Only the 4 attack logins are flagged.
- **Agents:** 0 to 1 template fallback per run, depending on the run.
- **Comparison with simple methods** (results.md section 5): same-subject mailbox search finds 1/300 vs our 300/300;
  keyword filter 8/40 false alarms vs our 0/40; "flag every night login" flags 219 innocent logins (57 of 60
  night-shift staff) vs our 0.
- **Normal case on the attack night** (`output/normal_cases.json`): 21 logins between 00:00 and 05:00, 4 flagged (the
  attacker), 0 innocent.

## Demo video
See `video/README.md`. The video shows the real prototype: a genuine `agents.py` run, sped up ×4 and labelled as such,
then the live Streamlit app recorded on screen. The narration voice is synthetic (Kokoro TTS).

## Known limits
- **Narrow training data:** the classifier saw a single phishing theme (CNAM account update). It misses unseen
  pretexts and link-free scams.
- **Easy logs:** we simulated them ourselves, so the patterns are clean. Thresholds such as `contamination=0.005`
  were chosen on these logs only.
- **The gate checks existence, not truth:** it checks that every citation and number *exists*, not that a sentence
  is *true*. One French patients letter used the email send time as the access time; prompt and facts fixed it, not a
  hard check. Numbers written in words ("sept") are not verified.
- **Small model:** qwen2.5:7b output varies a little between runs even at temperature 0. The fallback covers it.

## Manual test scenario (second attack, secret answers)
A second, independent attack with different victims (simulation seed 7, same staff, patients and email texts),
for testing the tool by hand:
- `data/manual_test/emails.jsonl` + `logs_manual_test/*.csv`: same formats as the main files.
- `data/manual_test/answers_SECRET.json`: the true answers. **Don't open it before testing.** The pipeline never reads it.
- Run the tool on it without touching the main `output/`:
  ```
  PHISH_GENERATED=data/manual_test PHISH_LOGS=logs_manual_test PHISH_OUTPUT=output_manual_test uv run python agents.py
  ```
  This writes `output_manual_test/incident.json` and `agent_trace.jsonl`. These contain the tool's findings, i.e. spoilers.
- Regenerate it (never calls Ollama, prints counts only):
  ```
  PHISH_GENERATED=data/manual_test PHISH_LOGS=logs_manual_test uv run python generate_logs.py --no-llm --seed 7 \
      --answers data/manual_test/answers_SECRET.json --quiet
  ```

## Rebuild everything
```
uv run python generate_logs.py --budget-minutes 0   # mailbox + logs from the cache (25 min of Ollama without the cache)
uv run python hunter.py                             # train + tune on train data, practice exam only
uv run python run_all.py                            # plain pipeline + self-check (exit 1 if anything mismatches)
uv run python agents.py                             # agents on top (~50 s)
```
