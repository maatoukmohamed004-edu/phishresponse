# PhishResponse — TuniHack 12.0, Track 5 (Response & Recovery)

Fictional hospital "Clinique Ibn Sina" (Tunis, 300 staff) was hit by a CONFIRMED AI-written
phishing campaign (fake CNAM account update, ~300 differently worded emails, 40 clicks,
7 password submissions, 2 accounts abused at ~2 a.m. from another city to open patient files).
Our tool = local AI agents that investigate and help one IT person recover fast.

## Team & split
- Med (this repo's engine): data generator, ML models, agents → writes output/ handshake files.
- Yassine: app.py (Streamlit screen), built against the handshake files below. Scoring is done by
  hunter.py --exam (exam, once), run_all.py (self-check vs ground truth) and baselines.py.
- Sadok, Rahma: data files below (arrive during the night). Until then use small practice
  files in the SAME format.

## Data files (exact names and fields)
- data/staff.csv: user_id,name,role,department,email,shift,usual_city  (U001–U300; shift day|night)
- data/patients.csv: patient_id,name,birthdate,sensitivity  (P001–P300; low|medium|high)
- data/emails_normal.jsonl (N…), data/emails_campaign.jsonl (C…), data/emails_tricky.jsonl (R…)
- data/test/exam.jsonl (T001–T080, split=test) — SECRET: never train or tune on it.
  JSONL fields: email_id, timestamp, sender, recipient_id, subject, body, urls (list),
  label (phish|legit), campaign_id, split (train|test)
- Generated: logs/mail_events.csv (timestamp,email_id,user_id,event: delivered|opened|clicked|reported),
  logs/proxy.csv (timestamp,user_id,url,action: visit|form_submit),
  logs/auth.csv (timestamp,user_id,ip,city,device,result),
  logs/ehr_access.csv (timestamp,user_id,patient_id,action: view|export),
  data/ground_truth.json (campaign_email_ids, clicked_users, password_users, abused_users,
  accessed_patients, patient_zero)

## Handshake files (Yassine depends on this exact shape)
output/incident.json:
{ "reported_email_id": str,
  "campaign": {"size": int, "first_seen": str, "last_seen": str, "email_ids": [str],
               "examples": [{"email_id","subject","snippet"}]},
  "users": [{"user_id","name","role","status": received|clicked|password|abused,
             "risk": low|medium|high|very high, "evidence": [str]}],
  "timeline": [{"time","event","evidence"}],
  "patients_accessed": [{"patient_id","sensitivity","by_user","time"}],
  "actions": [{"id","priority","title","why"}],
  "reports": {"director","staff","patients","agency"} }
output/test_predictions.csv: email_id,predicted_label,score  (one row per exam email)

## Pipeline
1. generate_logs.py — reword seed emails with Ollama to ~300 campaign + ~2,000 normal
   (keep seed_id), simulate logs + ground_truth.json, include normal noise (night shifts).
2. hunter.py — paraphrase-multilingual-MiniLM-L12-v2 embeddings + logistic regression
   (train split only); find_campaign(email_id); write test_predictions.csv.
3. exposure.py, forensics.py — status/risk per user; IsolationForest on logins
   (hour, new city, new device); timeline; patients accessed.
4. agents.py — Ollama qwen2.5:7b tool calling: Commander, Hunter, Exposure, Forensics,
   Containment (proposes only, NEVER executes), Communicator (every sentence cites an
   email_id or log row; reject uncited sentences). Fixed-order fallback if an agent fails.
   Writes output/incident.json.

## Rules
- Defensive only. Fictional/synthetic data only. All links end in .example.
- Every external model/dataset/API goes in SOURCES.md.
- Build only the demo path. Plain functions first, agents on top.
- Run: uv run streamlit run app.py
