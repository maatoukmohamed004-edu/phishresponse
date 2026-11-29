# PhishResponse: AI agents that help a hospital recover from a phishing attack in minutes

## 1. Team and project title

**Project:** PhishResponse
**Event:** TuniHack 12.0 (OSSEC, ENSI), 28-29 November 2026
**Team:** Mohamed Sadok Zitouni, Rahma Rekik, Mohamed Maatouk, Yassine Chaabani
**GitHub:** https://github.com/maatoukmohamed004-edu/phishresponse
**Video:** https://youtu.be/BaH4YGac41k

## 2. Track selected

Track 5: Response and Recovery (specification book, section 4.5).

## 3. The threat addressed and the parties affected

AI can now write phishing emails in large numbers where every message is worded differently. Filters that look for repeated phrases miss them, and the defender cannot tell at a glance how big the attack is.

Our scenario is a fictional hospital, Clinique Ibn Sina in Tunis, with 300 employees and a single IT person. On a Thursday morning, all staff receive an email that pretends to come from the CNAM and asks them to confirm their account on a fake website. 40 employees click, 7 type their password, and during the night an attacker uses 2 of the stolen accounts, from Sfax, to open 27 patient files (15 of them highly sensitive, 7 exported). The next morning, one nurse finds the email strange and forwards it to the IT person, who has no idea how large the problem is.

**Who is affected:**

- **Employees:** some typed their password and are victims, not culprits.
- **Patients:** their sensitive files were opened by an attacker.
- **The IT person:** alone, with minutes to decide what to isolate, whom to warn and what to say.
- **The hospital:** it has to inform its staff, the patients and the national cybersecurity agency.

All people, emails, patients and logs in this project are invented.

## 4. The objective

Starting from **one reported email**, PhishResponse should help the IT person understand and contain the attack. We set these targets, which are checked in section 7:

1. Find at least 90% of the campaign emails from that single reported email.
2. Wrongly flag fewer than 5% of normal emails, including urgent but harmless ones.
3. Identify the accounts the attacker actually used (target: all of them).
4. Produce a prioritised recovery plan and ready-to-send messages in under 5 minutes, with a human approving every action.

**Targets against results.** Details and caveats are in section 7.

| Target                                                               | Result                                                                                                                       | Met?                                                                                                                                                                                                        |
| -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1. Find at least 90% of the campaign from one reported email         | 300 of 300 found from the reported email C071                                                                                | Yes, but not an independent test: the thresholds were tuned on our own ground truth (7.5)                                                                                                                   |
| 2. Wrongly flag fewer than 5% of normal emails                       | Exam: 0 of 40 (full model), 1 of 40 = 2.5% (text-only). Generated mailbox: 0 of 1,050 (full), 29 of 1,050 = 2.7% (text-only) | Yes, but no normal email in the exam has a link, so the full model's 0% is weak evidence (7.2)                                                                                                              |
| 3. Identify the accounts the attacker used                           | 2 of 2 (U024, U186), plus 7 of 7 password submissions and 40 of 40 clicks                                                    | Yes, on logs we generated ourselves (7.5)                                                                                                                                                                   |
| 4. Plan and messages in under 5 minutes, human approves every action | About 46 seconds for the program run (46.5 s English; 45 s and 47 s in the French runs we timed)                             | Yes for the program run. This does not include the time a person needs to review the messages and approve the actions (7.5). Approving only records the approval on screen; nothing is executed (section 5) |

**Not covered by these targets: new phishing emails the program never saw.** On the 80-email exam the text-only version found 20 of 40 (50%) and the full model 33 of 40 (82.5%, explained by a link shortcut). Both are below 90%. We report this because it is the weakest part of the project (7.2 and 7.4).

## 5. The solution: operating principle and role of AI

Starting from the first reported email, the program answers five questions for the IT person. The investigation is started with a script (`demo.py`) and the screen shows the results:

1. **Is this a big attack?** It finds all emails of the same campaign.
2. **Who is in danger?** It ranks employees from "received only" to "typed a password" to "account abused".
3. **What exactly happened?** It builds a timeline from the logs, including logins at unusual hours and places, and the patient files opened.
4. **What do I do now?** It proposes actions, and each one needs the IT person's explicit approval.
5. **What do I tell people?** It drafts messages for the director, the staff, the patients and the national agency, and every sentence cites the email or log line it comes from.

**Where the AI does real work.**

- **Meaning-based search and classifier:** a multilingual sentence-embedding model turns the subject, the body and the link domains of each email into a "meaning fingerprint", so emails with different wording but the same intent end up close together. We add 3 link flags (has a link, has an external link, lookalike domain), and a logistic regression trained on our own examples separates phishing from normal emails. To find a campaign from one reported email, the program uses the wording, the phishing score and the fake domain shared with the reported email. This works very well on the campaign it was trained on and much less well on new tricks (section 7).
- **Anomaly detection:** an Isolation Forest model scores each login by how unusual it is for that person (hour, new city, new device, outside their shift). A login is flagged only if the model marks it as unusual **and** there is a concrete reason (outside the user's shift, new city or new device). This is why a doctor who works nights is not flagged for logging in at 2 a.m. from the usual PC (section 7.5).
- **Agents:** five agents (Hunter, Exposure, Forensics, Containment, Communicator) running on a local LLM (Ollama, `qwen2.5:7b`). Each agent gets exactly one tool. The AI chooses the tool's arguments and writes at most 3 cited sentences explaining the result. The agents do **not** choose what to investigate or in which order: a plain Python Commander calls them in a fixed order. In the final `incident.json`, only the 4 reports (director, staff, patients, agency) are written by the AI, and everything else is guaranteed to match the plain pipeline. A run has 8 AI steps: the 4 agent steps and the Communicator once for each of the 4 reports.

| Agent        | Role                                                                                                                                                                    |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Commander    | Plain Python code, not an AI. Calls the 5 agents in a fixed order, checks each agent's choice against the plain pipeline, and uses the plain result if anything differs |
| Hunter       | Finds all emails of the campaign                                                                                                                                        |
| Exposure     | Ranks who is in danger and how much, and explains it                                                                                                                    |
| Forensics    | Finds the attacker's logins, builds the timeline, explains it                                                                                                           |
| Containment  | Proposes actions, and never acts alone                                                                                                                                  |
| Communicator | Writes the messages and must cite every fact                                                                                                                            |

**Safety net.** Each step exists first as a plain program that always runs in the same order. The Commander first runs this plain pipeline (`run_all.investigate()`) as a reference, then checks every agent's choice against it. If anything differs, it uses the plain result and marks the step `fallback: true`. In the final French run no fallback was needed, but in 5 of our 7 French runs one report used the template version (section 7.5).

**Human in control.** The program proposes and a human decides. Each proposed action has an Approve button. In this prototype, approving only records the approval on screen: nothing is executed.

**Interface (Streamlit, `app.py`).** The screen only shows results. It reads `output/incident.json` and `output/agent_trace.jsonl`. It does not start the investigation (that runs before, with `demo.py`, from the first reported email), so you cannot paste an email into the screen. It shows:

- **Header:** the id and subject of the reported email (C071).
- **Step 1, Campaign:** the campaign size (300), the date and time of the first and last email, and 3 example emails: the reported one and the 2 most differently worded.
- **Step 2, People at risk:** a table sorted by risk, coloured red, orange, yellow or green, with log citations as evidence. By default it hides people who only received the email, and a checkbox shows all 300. Below it: the number of highly sensitive patient files, and a table of the patient files opened.

  ![Figure 1 – Step 2: people at risk, sorted by risk, each line with its log evidence.](screenshots/03_risques.png)
- **Step 3, Timeline:** an interactive chart (hovering a point shows the event, its time and its evidence) and a table version.
- **Step 4, Actions:** the 8 proposed actions in priority order, under the sentence "Ces actions sont des propositions. Rien n'est exécuté automatiquement." Each has an "Approuver" button that shows "Approuvé par Youssef à HH:MM", using the laptop's clock.

  ![Figure 2 – Step 4: the proposed actions. The first has been approved (it shows who approved it and when), the others wait for approval. Nothing is executed.](screenshots/05_actions_approuvees.png)
- **Step 5, Reports:** 4 tabs (Direction, Personnel, Patients, Agence), with citations in small grey text.
- **Normal case:** a section 'Cas normal – ce que le programme N'A PAS signalé' with 3 numbers (21 logins on the attack night between 00:00 and 05:00, 4 flagged, 0 innocent flagged) and a table of those 21 logins with a ✅ Normal / 🔴 Suspect status, the reason and the log line; the night-shift doctor's 02:14 login is highlighted. An expander shows the 3 emails closest to the campaign that were correctly left out (for example R011 'Votre mot de passe expire demain').

  ![Figure 3 – Normal case: the 21 logins on the attack night, with 4 flagged and 0 innocent ones flagged, including the night-shift doctor's 02:14 login.](screenshots/07_cas_normal.png)
- **Transparency:** a section "Voir le raisonnement des agents" with one card per agent step: the agent, its tool, its summary and its duration. If a step fell back to plain code, the card shows a "plan B (fonction Python)" badge and the reason. It also shows the sentences the citation check rejected.

The interface, actions, timeline events, evidence and reports are in French. The table column names, the risk and status values (for example "very high", "clicked") and the agents' summaries in the Transparency section are still in English.

**Limits of the interface:** approvals are kept only while the page is open (a reload clears them) and are not saved to a file. The name "Youssef" is fixed (there is no login). An approval cannot be undone, and it executes nothing.

## 6. Data, models and tools employed

**All data is synthetic.** No real person, hospital or email address is used; all addresses and links end in `.example`.

| Data                 | Description                                                                                                                                                                                                                                                                                                           |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Staff                | 300 invented employees (roles, departments, shifts, usual city)                                                                                                                                                                                                                                                       |
| Patients             | 300 invented patients, generated with Synthea, renamed with invented names, each given a sensitivity level (high, medium, low).                                                                                                                                                                                       |
| Normal emails        | 1,000 normal clinic emails: 150 seed emails written with Claude, 321 rewordings by a local LLM (qwen2.5:7b), and 529 simple template variations (different greeting, sign-off or subject prefix).                                                                                                                     |
| Tricky normal emails | 50 urgent but harmless emails (real-looking CNAM reminders, password-expiry notices, director memos) that teach the program not to panic                                                                                                                                                                              |
| Campaign emails      | The simulated CNAM phishing campaign: 300 emails, each worded differently (formal, urgent, friendly, very short, Darija). 100 seed emails written with Claude, plus 200 rewordings by a local LLM. In total the generated mailbox has 1,350 emails (300 campaign, 1,050 normal).                                      |
| Logs                 | Generated by a script over two simulated weeks: email delivery, clicks, password submissions, logins and patient-file access, plus normal noise such as night-shift staff logging in at night. The attack in them: 40 clicks, 7 password submissions, 2 abused accounts logging in from Sfax, 27 patient files opened |
| Exam                 | 80 emails kept apart from training: 40 phishing and 40 normal (10 of them tricky). See section 7, including a format problem in the exam (7.2)                                                                                                                                                                        |

**External models, tools and APIs** (also listed in `SOURCES.md` in the repository):

| Component                                                       | Used for                                                                                                            | Our contribution                                                                                                                                                |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `paraphrase-multilingual-MiniLM-L12-v2` (Sentence-Transformers) | Meaning fingerprints of emails                                                                                      | Used as is, not fine-tuned                                                                                                                                      |
| scikit-learn (logistic regression, IsolationForest)             | Phishing classifier, login anomaly detection                                                                        | Our training data, link features, thresholds chosen on training data, training on split=train only, and the "unusual and has a concrete reason" rule for logins |
| Ollama with `qwen2.5:7b`                                        | Rewording seed emails (200 campaign + 321 normal rewordings), agent tool calling, drafting the messages in French   | Our prompts, tool definitions and citation check                                                                                                                |
| Synthea                                                         | Base for the synthetic patients                                                                                     | Renaming, sensitivity labels, 300-patient selection                                                                                                             |
| Claude (Anthropic)                                              | Generating seed data (staff list, normal, tricky and campaign seed emails, patient renaming) and helping write code | Prompts, review and decisions by the team                                                                                                                       |
| ChatGPT (OpenAI)                                                | Expanding the 10 team-written example phishing emails into the phishing exam emails                                 | The 10 example emails, the pretexts, and review by the team                                                                                                     |
| Streamlit, Plotly, pandas, Python                               | Interface and data handling                                                                                         | The screen                                                                                                                                                      |

Everything runs on a laptop, so no hospital data leaves the machine.

## 7. Evidence

### 7.1 Testing methodology and datasets

- **The exam:** 80 emails the program never saw during training: 40 phishing and 40 normal (10 of the normal ones are deliberately tricky: urgent but harmless). They are kept in a separate file (`data/test/exam.jsonl`, `split = test`) and were never used for training.
- **Different tricks from training:** The phishing exam emails use pretexts that are not in the training data (bonus, parcel, badge, shared document, CEO fraud, gift cards, QR code), in varying lengths and a few in Darija. Team members wrote 10 example emails, and a different AI assistant, ChatGPT (not the one used to generate the training data), expanded them into the exam emails. Because an AI wrote part of the final wording, the exam may resemble typical AI-written phishing, so the results may be somewhat optimistic compared with real mail. The 40 normal exam emails were written by our team members with the help of ChatGPT.
- **Tested once:** We froze the model at git tag `model-freeze` before scoring. We scored the exam exactly once, and nothing in `hunter.py` (features, model, thresholds) changed afterwards. Git history shows the order: `hunter.py` last changed on 28 Nov at 23:22 and its thresholds file (`data/cache/hunter_params.json`) at 23:20, the exam was added on 29 Nov at 00:13 (the tag `model-freeze`, created at 00:20, points to that commit), and the single exam run was committed at 00:25 (commit 741b403).
- **Two versions of the classifier:**
  - The **full model** is the one used in the tool. It uses multilingual sentence embeddings of the subject, the body and the link domains, plus 3 link flags (has a link, has an external link, lookalike domain), then a logistic regression with threshold 0.5.
  - The **text-only version** uses only the subject and the body, with every link and domain removed, and threshold 0.65 (chosen on training data, like the full model's). We built it to measure what the model understands from the words alone.
- **Other checks:** We also ran the whole investigation (campaign finder, exposure, forensics, agents) on our generated mailbox and logs and compared it with our own ground truth (section 7.5).

### 7.2 Results on unseen cases

| Measure (80 unseen emails)                           | Full model       | Text-only        |
| ---------------------------------------------------- | ---------------- | ---------------- |
| Phishing caught (recall)                             | 33 / 40 = 82.5%  | 20 / 40 = 50%    |
| Precision (flagged emails that really were phishing) | 33 / 33 = 100%   | 20 / 21 = 95.2%  |
| Normal emails wrongly flagged (false positive rate)  | 0 / 40 = 0%      | 1 / 40 = 2.5%    |
| Accuracy                                             | 73 / 80 = 91.25% | 59 / 80 = 73.75% |
| Phishing missed (false negatives)                    | 7                | 20               |

_Source: `results.md`. Percentages are exact or truncated, never rounded up._

**Why the 33 / 40 is misleading.** The two halves of our exam differ in format exactly along the label:

- All 40 normal emails have **no link**.
- 33 of the 40 phishing emails have one link, and 7 have none.
- Sender and timestamp formats also differ between the halves. Our model never reads those, so they do not affect the results.

The full model's 33 hits are exactly the 33 phishing emails that contain a link, and its 7 misses are exactly the 7 that do not. On this exam, its result cannot be told apart from the simple rule "has a link = phishing". So the 82.5% does not show that the model understands the text. We did not change the exam file. Its 0% false alarms is also weak evidence, because no normal email in the exam contains a link.

**The honest number is the text-only one: 20 of 40 (50%).** It is weak. Our training data contained only one phishing theme (the CNAM account-update campaign, 300 emails), so the model did not recognise the other pretexts. On our own generated mailbox the same text-only version caught 268 of 300 (89.3%), because that data is much easier (one campaign, one fake domain, generated by us).

### 7.3 False positives: legitimate cases flagged

- **Full model:** none (0 of 40). See the warning above: no normal exam email has a link.
- **Text-only version:** one false alarm.
  - **T063, "Merci pour le dépannage"** (score 0.6866). It is a friendly thank-you note in French with some Darija ("nchallah").
  - Likely cause (our best explanation, not proven): the training phishing included informal Darija rewordings of the CNAM campaign, while few normal training emails were that informal. So informal Darija pushed the score up.
- **On our generated mailbox (out-of-fold, 1,050 normal emails):** the full model flagged 0 of 1,050 and 0 of the 50 tricky ones. The text-only version flagged 29 of 1,050 (2.7%), including 2 of the 50 tricky emails.

### 7.4 False negatives: where the solution fails

The full model missed 7 phishing emails. None has a link and none looks like the CNAM campaign we trained on. All scored between 0.002 and 0.008, so the model was confidently wrong, not borderline.

| id   | subject                                          | score  | why it was missed                                                                               |
| ---- | ------------------------------------------------ | ------ | ----------------------------------------------------------------------------------------------- |
| T004 | Demande confidentielle – à traiter immédiatement | 0.0076 | CEO fraud ("I am in a meeting, reply directly"). No link, and no CEO-fraud example in training. |
| T014 | Stationnement : régularisez votre accès          | 0.008  | QR-code phishing. The lure is a QR code ("scan the QR code"), not a link the model can see.     |

The other five are T011 (gift-card scam), T019 and T040 (asking staff to send the patient list or an internal report by reply), T029 (CEO fraud in Darija) and T034 (purchase fraud from "Direction"). All have no link and use a pretext never seen in training.

The text-only version also missed 13 phishing emails that did have links, such as T001 (bonus, score 0.0681) and T003 (parcel fee, score 0.1496). Without the link, their wording does not resemble a CNAM account update. Three more were close to the line (T004 at 0.5087, T014 at 0.5159, T017 at 0.597, all below the 0.65 threshold). We did not move the threshold after seeing the exam.

**What we would change (not done, the model is frozen):** train on many phishing pretexts instead of one campaign, including no-link ones (CEO fraud, gift cards, QR codes, data requests by reply). Add normal emails that contain links, and informal or Darija normal emails, so that "has a link" and "informal tone" stop working as shortcuts.

### 7.5 What worked

These results come from our own generated data and logs, so they are cleaner than real ones would be.

- **Finding the campaign:** starting from one reported email (C071), `find_campaign` returned exactly the 300 campaign emails (300 of 300 found, 0 extra). We tuned its thresholds on our own ground truth, so this is not an independent test. In 297 of the 300 the wording was related, the phishing score was high and the email had an external link. For 3 of them (for example C062, in Darija) the shared fake domain was the only signal.
- **Who was hacked:**
  - It found 2 of 2 abused accounts (U024 and U186), with logins from Sfax at 02:10 and 02:31 on 27 November.
  - It found 7 of 7 password submissions and 40 of 40 clicking users, and identified patient zero (U192).
  - It listed 27 patient files opened (15 highly sensitive), 7 of them exported.
- **A normal night-shift doctor is not flagged:**
  - Doctor U029 logged in 7 times between 00:00 and 06:00 over two simulated weeks, including 02:14 on 27 November (the same hour as the attack), from Tunis on the usual PC. None of the 7 logins was flagged. Only the 4 attack logins were (2 failed and 2 successful, from an unknown laptop in Sfax).
  - This was close: the doctor's anomaly scores were between −0.036 and −0.008, where 0 is the cut-off. What really protects the doctor is a rule that a login is flagged only if the IsolationForest marks it unusual **and** there is a concrete reason (outside the shift, new city or new device). Without that rule, the IsolationForest alone flagged the doctor. We chose this setting on synthetic logs, not on real ones.
  - On the attack night, 21 logins happened between 00:00 and 05:00: only the 4 attack logins were flagged, and the 17 others were not (`output/normal_cases.json`). One of them (U016, 00:02) was marked unusual by the IsolationForest but had no concrete reason, so it was not flagged.
- **Speed and reliability of the agents:** late on 29 November we switched the user-facing text from English to French. The fact sheet and the report prompts changed, so we report both versions.

  **English version (3 consecutive runs of the code before the switch):**

| Run | Wall time | Fallbacks      | Sentences rejected by the citation check |
| --- | --------- | -------------- | ---------------------------------------- |
| 1   | 46.6 s    | 0 / 8 AI steps | 2                                        |
| 2   | 46.5 s    | 0 / 8          | 2                                        |
| 3   | 46.5 s    | 0 / 8          | 2                                        |

- Average run time: 46.5 seconds. Fallbacks: 0 out of 24 AI steps. Earlier development runs, with older prompts, had one fallback.
- The 2 rejected sentences in each run were an Exposure sentence with a malformed citation and a Containment sentence with no citation.

**French version (the final one), all 7 runs reported:**

| Run | What changed before it                                               | Fallbacks                                                                                |
| --- | -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| 1   | first French run                                                     | 0 (but see the date error below)                                                         |
| 2   | added a fact with the exact date and time of the patient-file access | 1: staff report (only 1 sentence kept)                                                   |
| 3   | none                                                                 | 1: staff report (only 2 sentences kept)                                                  |
| 4   | none                                                                 | 1: staff report (only 1 sentence kept)                                                   |
| 5   | none, raw AI text logged                                             | 1: staff report. The AI joined 4 correct, cited points into one sentence with semicolons |
| 6   | prompt: "separate sentences with a full stop, never a semicolon"     | 1: patients report (only 2 sentences kept)                                               |
| 7   | none                                                                 | **0**                                                                                    |

Later runs during the demo and the video: ≈01:27 `demo.py` after a laptop restart (131 s, cold model load, 1 fallback); ≈01:31 `demo.py` (48 s, 0 fallbacks); ≈02:00 a check run (time and fallbacks not recorded); 03:13 `demo.py` during the team's demo recording (53 s as reported by the team, 1 fallback: patients report); 03:34 video v1 run (45.2 s, 0 fallbacks); 04:07 a run discarded because the CPU was busy downloading the voice model (61.0 s, 1 fallback: patients report); 04:09 video v2 run (52.4 s, 0 fallbacks). The committed incident.json is the run shown in the video.

- 5 of the 7 French runs had one fallback, and runs 1 and 7 had none. Runs 6 and 7 took 45 s and 47 s (times for runs 1 to 5 are not in our results). Both are well under our 5-minute target.
- Every fallback replaced the AI report with the French template report, which passes the citation check by construction, so `incident.json` was valid every time.
- Even at temperature 0 with a fixed seed, the AI output varies between runs. **Expect about one template report in some runs.** The tool still works, but that report is then less tailored.
- With Ollama unreachable (or `--no-llm`), all 8 AI steps fall back to the fixed-order program, and `incident.json` is still valid and identical to the plain pipeline's.
- **Second attack scenario:** we generated a second attack with a different random seed and different victims. The agents took 44.4 s on it, and all answers matched the secret answers (300 campaign emails, 40 clicks, 7 passwords, 2 abused accounts, 27 patient files, patient zero). There were 2 fallbacks, and one of them shows the safety check working: the Containment agent's proposal missed an account or domain that needed action (the check logs "misses an abused account, a password user or a domain"), the Commander's check caught it and used the plain proposal. Our own simulator made the answers, so this tests consistency on new victims, not real-world accuracy.
- **Time saved: an estimate, not a measurement.** We did not run the timed manual test (see §9). Our rough estimate for one person with a spreadsheet who already knows which files to open: about 30–45 minutes for the facts alone (filter the mailbox on the fake domain, filter the web proxy for clicks and password submissions, check the later logins of the 7 password users against their usual city, device and shift, list the patient files opened by the 2 abused accounts, and check the other night logins so night-shift staff are not wrongly accused), plus about 1–2 hours to write a cited timeline, the action plan and the 4 messages. That is roughly 1.5 to 3 hours, against about 53 seconds for the tool. Honest caveat: in our scenario all 300 campaign emails link to the same fake domain and no normal email does, so finding the campaign by hand is fast here. Our meaning-based search matters most when an attacker uses different links, which we did not test.

**Limits of the citation check (what it did not catch):**

- **Wrong date, valid citations (French run 1).** The patients letter said the files were opened "le 2026-11-26 entre 09:12 et 10:41". Those are the times the emails were sent. The real access was the night of 2026-11-27, 02:10–02:56. Every number and citation in the sentence existed, so the check accepted it. We fixed it by giving the Communicator an explicit fact with the access date and time, plus a prompt instruction. It is not a hard check.
- **Wrong meaning, valid citation (English development run).** The Exposure agent wrote "no one was directly abused" with a valid citation, before the Forensics step had run. A prompt instruction alone was not enough (the claim came back in a later run), so the Exposure agent no longer sees the abuse count at all.
- **Numbers in words.** The check only sees digits. The staff report writes "Quarante" and "sept" in words. They are correct here but not verified.

### 7.6 Comparison with simple methods

We compared our tool with simple methods that do not use our solution (code: `baselines.py`, raw numbers: `output/baselines/`). The keyword filter and TF-IDF were each scored once on the exam, after `model-freeze`; the mailbox search and the login rule were run on our generated mailbox and logs.

| Simple method                                 | Its result                                                                                                | Ours                                   |
| --------------------------------------------- | --------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| Mailbox search, same subject as C071          | 1 of 300                                                                                                  | 300 of 300, 0 wrong                    |
| Keyword filter, exam                          | 33/40 caught, 8/40 false alarms (19/50 tricky)                                                            | 33/40, 0/40 (0/50 tricky, out-of-fold) |
| TF-IDF + logistic regression, text only, exam | 16/40                                                                                                     | 20/40 (text-only)                      |
| Rule "flag every login 00:00–05:00"           | 4/4 attacker logins, 219 innocent logins flagged (57 of 60 night-shift staff, incl. the night doctor 7/7) | 4/4, 0 innocent                        |

TF-IDF beats our text-only model on our own training data (out-of-fold F1 0.978 vs 0.898) but does worse on the unseen exam (16 vs 20 of 40). The login comparison uses logs we generated ourselves.

## 8. Limitations and responsible-AI considerations

**Limitations**

- **Invented data:** the data and the attack are simulated, so the results may not carry over to real email traffic.
- **Easy generated data:** our results on the generated mailbox (100% recall for the full model) are much higher than on the exam, because it is one campaign with one fake domain that we generated ourselves. The campaign finder's thresholds were tuned on our own ground truth.
- **One training campaign:** the classifier only saw one phishing theme (the CNAM account update). On the exam's new pretexts the text-only version found 20 of 40 (50%). All 7 phishing emails without a link (CEO fraud, gift cards, a QR code, requests to send data by reply) were missed by the full model, with scores of 0.002 to 0.008.
- **Exam format shortcut:** no normal email in the exam has a link, so the full model's 33 of 40 cannot be told apart from "has a link = phishing" (section 7.2). Its 0 false alarms is weak evidence.
- **Small exam:** 80 emails is small, so the percentages are approximate.
- **Darija and informal tone:** results are mixed. The Darija CEO-fraud email T029 was missed by both versions, the Darija parcel email T028 was missed by the text-only version, and an informal normal email with some Darija (T063) was wrongly flagged by the text-only version. The text-only version did catch 3 phishing emails in Arabic or Darija.
- **Links not verified:** the full model uses the link domains and 3 link flags, but the program does not check where a link actually leads, and the link features give no help for phishing without a link or with a QR code.
- **Forensics tested only on our own logs:** the logs and the attacker's pattern come from our script, there are only 2 abused accounts, and the login settings (a cut-off of 0.005 plus the reason rule) were chosen on these same logs. The night-shift doctor's scores were close to the line (−0.036 to −0.008, where 0 is the cut-off).
- **Small local model:** it can make mistakes when using tools, which is why every step also exists as a fixed-order program.
- **Citation check is not a truth check:** it confirms that every cited number and log row exists, but not that a sentence's meaning is true. It accepted a wrong date in a patients letter (section 7.5), and it cannot read numbers written in words. A human must read every message before it is sent.
- **Limited autonomy of the agents:** the agents do not choose what to investigate or in which order. A plain Python Commander runs them in a fixed order, each agent has one tool, and in the final `incident.json` only the 4 reports are written by the AI. Everything else matches the plain pipeline. So the agents explain and write, and the investigation itself is done by the classifier, the login model and plain code.
- **Prototype interface:** the screen only shows results and cannot start an investigation or take a pasted email. Approvals are lost when the page is reloaded, are not saved, cannot be undone, and use a fixed name (no login). Some labels are still in English.
- **Agent output varies:** even with a fixed seed, the local AI's text changes between runs, and in 5 of our 7 French runs one report fell back to the template version (section 7.5).
- **Exam authorship:** the exam emails were expanded by an AI assistant from team-written examples (section 7.1), so they may resemble typical AI-written phishing and may not fully represent a real attacker.

**Responsible AI**

- **Human approval:** the program only proposes, and every action has an Approve button. In this prototype, approving only records the approval on screen and nothing is executed at all.
- **No blame:** an employee who clicked or typed a password is treated as a victim, not as someone to punish. The ranking prioritises help.
- **Evidence for every claim:** each sentence in the messages cites the email or log line it comes from, and sentences without a valid citation are rejected, so invented numbers and missing sources are caught. This does not catch a wrong meaning behind a valid citation (section 7.5), so the messages are drafts that a human reviews before sending.
- **False accusations:** the program did not flag a night-shift doctor logging in at night (7 logins, including 02:14 on the night of the attack), thanks to a rule that a login needs a concrete reason to be flagged. Wrongly flagged cases are reported openly in section 7 (the false alarm T063).
- **Fairness:** informal Darija pushed a normal email's score up (T063), so staff who write that way could be flagged more often, and staff with irregular schedules or who travel could be over-flagged by the login model. In our simulated logs none of the 60 night-shift staff was flagged over two weeks, and on the attack night 17 normal night logins were not flagged, but these are logs we generated ourselves. Because a human approves every action, a wrong flag leads to a question, not a punishment.
- **Privacy:** all data is invented, and the AI runs locally so hospital data never leaves the laptop. Patient files are weighted by their sensitivity. A real deployment would process staff logs and patient data, so it would need a data protection review with the clinic and the national data protection authority first.

## 9. Future work

- Train on many phishing pretexts instead of one campaign, including phishing without a link (CEO fraud, gift cards, QR codes, data requests by reply).
- Add normal emails that contain links, and informal or Darija normal emails, so that "has a link" and "informal tone" stop working as shortcuts.
- Build a larger, more varied exam in which both halves have the same format (links, sender, timestamp), written by people who are not on the team and, ideally, by several authors.
- Check where a link actually leads, and read QR codes, not only the text of the email.
- Add hard checks on the messages (for example, dates and counts compared with the incident facts, and numbers written in words), instead of relying on prompts.
- Give the agents real decisions to make (what to investigate and in which order), measure those decisions and not only the classifier, and make their output more stable between runs.
- Let the IT person paste a reported email into the screen, save approvals to a file behind a login, and execute approved actions (for example deleting the campaign emails) in a controlled way.
- Test the login model on more irregular schedules and on real logs, in read-only mode first.
- Connect to a real email system, test with the IT team of a real clinic, and prepare messages in more languages and formats for staff, patients and authorities.
- Run the timed manual test with the blind test pack we prepared (random email ids, no labels), to replace our time estimate with a measurement.
