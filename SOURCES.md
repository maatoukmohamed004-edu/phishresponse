# SOURCES: external models, tools, APIs and datasets

Project: PhishResponse, TuniHack 12.0 (OSSEC, ENSI), 28-29 November 2026, Track 5 (Response and Recovery).

This file lists everything external that we used, as required by the rules ("Disclosure of tools"). It matches section 6 of the report.

## 1. Datasets

**We used no real or public datasets.** All data is invented (staff, patients, emails, logs). All addresses and links end in `.example`.

| Data                                     | How it was made                                                                                                                                                                                                                  | Made with                                         |
| ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| Staff (300)                              | Invented employees (roles, departments, shifts, usual city)                                                                                                                                                                      | Claude                                            |
| Patients (300)                           | Invented patients generated with Synthea, renamed with invented names, each given a sensitivity level (high, medium, low)                                                                                                        | Synthea, Claude (renaming and sensitivity labels) |
| Normal emails (1,000)                    | 150 seed emails, 321 rewordings by qwen2.5:7b, 529 template variations = 1,000                                                                                                                                                   | Seeds: Claude. Rewording: Ollama `qwen2.5:7b`. Variations: our script |
| Tricky normal emails (50)                | Urgent but harmless emails (real-looking CNAM reminders, password-expiry notices, director memos)                                                                                                                                | Claude                                            |
| Campaign emails (300)                    | The simulated CNAM phishing campaign: 100 seed emails plus 200 rewordings                                                                                                                                                        | Seeds: Claude. Rewordings: Ollama `qwen2.5:7b`    |
| Logs (two simulated weeks)               | Email delivery, clicks, password submissions, logins, patient-file access, plus normal noise                                                                                                                                     | Our own script (`generate_logs.py`)               |
| Exam (80 emails: 40 phishing, 40 normal) | Kept apart from training (`split = test`). Phishing: the team wrote 10 example emails, which ChatGPT expanded into the 40 phishing exam emails. Normal: [CONFIRM: who wrote the 40 normal exam emails, and whether an AI helped] | Team, ChatGPT                                     |

## 2. Pre-trained models

| Model                                                           | Used for                                                                              | Link                                                                               | How we used it                                   |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | ------------------------------------------------ |
| `paraphrase-multilingual-MiniLM-L12-v2` (Sentence-Transformers) | Meaning fingerprints (embeddings) of the subject, body and link domains of each email | https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 | Used as is, not fine-tuned                       |
| `qwen2.5:7b`, run locally with Ollama                           | Rewording seed emails, agent tool calling, writing the 4 reports (in French)          | https://ollama.com/library/qwen2.5                                                 | Our prompts, tool definitions and citation check |

Model weights are downloaded once. After that, the models run locally on the laptop and no hospital data leaves the machine.

## 3. Libraries and tools

| Tool                                               | Used for                                        | Link                                       | Our contribution                                                                                                                                                        |
| -------------------------------------------------- | ----------------------------------------------- | ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ollama                                             | Running the local LLM                           | https://ollama.com                         | Agent code on top (`agents.py`)                                                                                                                                         |
| scikit-learn (LogisticRegression, IsolationForest) | Phishing classifier and login anomaly detection | https://scikit-learn.org                   | Our training data, link features, thresholds chosen on training data, training on `split = train` only, and the rule "unusual **and** has a concrete reason" for logins |
| Synthea                                            | Base for the synthetic patients                 | https://github.com/synthetichealth/synthea | Renaming, sensitivity labels, selection of 300 patients                                                                                                                 |
| Java 17 (Adoptium)                                 | Required to run Synthea                         | https://adoptium.net                       | None                                                                                                                                                                    |
| Streamlit                                          | The screen (`app.py`)                           | https://streamlit.io                       | The 5-step screen, the Approve buttons, the agents' reasoning section                                                                                                   |
| Plotly                                             | The interactive timeline                        | https://plotly.com/python/                 | The timeline chart                                                                                                                                                      |
| pandas                                             | Data handling                                   | https://pandas.pydata.org                  | Data handling                                                                                                                                                           |
| sentence-transformers                              | Runs the embedding model                        | https://www.sbert.net                      | None                                                                                                                                                                    |
| PyTorch (CPU)                                      | Backend for sentence-transformers               | https://pytorch.org                        | None                                                                                                                                                                    |
| uv                                                 | Installs the project                            | https://docs.astral.sh/uv/                 | None                                                                                                                                                                    |
| Python                                             | Everything                                      | https://www.python.org                     | All project code                                                                                                                                                        |

## 4. AI assistants used to build the project

These are not part of the running program. We list them because they helped produce data and code.

| Assistant                             | What it did                                                                                                                                                                                                              | What was ours                                               |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------- |
| Claude (Anthropic), https://claude.ai | Generated seed data (staff list, normal, tricky and campaign seed emails, patient renaming) and helped write code by Claude Code.                                                                                        | Our prompts, review and decisions                           |
| ChatGPT (OpenAI), https://chatgpt.com | Expanded our 10 team-written example phishing emails into the phishing exam emails. We used a different assistant from the one that made the training data, so the exam is not made by the same process as the training. | The 10 example emails, the pretexts, and review by the team |

## 5. APIs

**No external API is called while the program runs.** The LLM and the embedding model run locally.

## 6. How to check

- Section 6 of the report lists the same components.
- Exact versions: uv.lock (with pyproject.toml), and requirements.txt for pip.

## 7. Demo video only (not part of the prototype)

These tools were used only to make the demo video (`video/`). The running program does not use them.

| Tool | Used for | Licence (checked locally) |
| --- | --- | --- |
| Kokoro-82M TTS (`kokoro-onnx`, voice `af_heart`) | Narration voice (synthetic) | not checked |
| Playwright + its Chromium build | Driving the live app (cursor, highlights, scrolling) and rendering the title/end cards | Playwright: Apache-2.0; Chromium: not checked |
| wf-recorder | Recording the real screen | MIT |
| asciicast format (our own pty recorder, `video/record_terminal.py`) + agg | Recording the genuine `agents.py` run and rendering it as video | agg: not checked |
| ffmpeg | Editing, ×4 speed-up, crossfades, encoding | GPL-3.0-only |
| faster-whisper (`base.en`) | Checking the narration's pronunciation and choosing the voice | MIT |
| Piper TTS (`en_US-lessac-medium`) | Voice of the first video version only (v1) | GPL-3.0-or-later |
