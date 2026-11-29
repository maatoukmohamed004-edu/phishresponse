# PhishResponse: results

Written on 29 Nov 2026, right after the single exam run. The model was frozen at git tag `model-freeze` **before**
the exam was scored, and nothing in `hunter.py` (features, model, thresholds) changed afterwards. The exam was scored
exactly once. Percentages are exact or truncated, never rounded up.

## 1. Exam (data/test/exam.jsonl, 80 emails: 40 phish, 40 legit)

We scored two versions of the phishing classifier:

- **Full model** (the one used in the tool and in `output/test_predictions.csv`): multilingual sentence embeddings
  of the subject, the body and the link domains, plus 3 link flags (has a link / has an external link / lookalike domain),
  then a logistic regression. Threshold 0.5.
- **Text-only ablation** (`output/test_predictions_textonly.csv`): the same model trained on the subject and body
  only, with every URL and domain removed. Threshold 0.65 (picked on the training data, like the full model's).

| | Full model | Text-only |
|---|---|---|
| Phish caught (recall) | **33 / 40 = 82.5%** | **20 / 40 = 50%** |
| Precision (flagged emails that really were phish) | 33 / 33 = 100% | 20 / 21 = 95.2% |
| False positive rate (legit emails flagged) | 0 / 40 = 0% | 1 / 40 = 2.5% |
| Accuracy | 73 / 80 = 91.25% | 59 / 80 = 73.75% |
| Missed phish (false negatives) | 7 | 20 |
| False alarms (false positives) | 0 | 1 |

### Read this before quoting the full model's score

The exam's two halves differ in format exactly along the label. We did not change the file.

| | T001–T040 = all 40 phish | T041–T080 = all 40 legit |
|---|---|---|
| sender | bare address at `ibnsina-clinic.training.example` | `Name <address>` at `ibnsina-clinic.example` |
| timestamp | with timezone `+01:00` | without timezone |
| links | 33 have one link, 7 have none | **none of the 40 has a link** |
| campaign_id | `"TEST"` | `""` |

By design our model never looks at sender or timestamp. It does look at links, though, and no legit exam email
contains one. **The full model's 33 hits are exactly the 33 phish emails that contain a link, and its 7 misses are
exactly the 7 that don't.** On this exam, its result can't be told apart from the simple rule "has a link =
phish". So the full model's 82.5% says little about whether it understands the text.

**The text-only number (50% recall, 1 false alarm) is the honest measure of what the model understood from the words.**
It is weak. The reason is our training data: the only phishing theme it ever saw was the CNAM account-update
campaign (300 emails). The exam's phishing uses many other pretexts: bonus, parcel, badge, shared document, CEO
fraud, gift cards, QR code.

### Every mistake of the full model (7 missed phish, 0 false alarms)

All 7 have **no link**, so the link flags give no help, and none resembles the CNAM campaign we trained on. All scored
between 0.002 and 0.008, so the model was confidently wrong, not borderline.

| id | subject | score | why it was missed |
|---|---|---|---|
| T004 | Demande confidentielle – à traiter immédiatement | 0.0076 | CEO fraud ("I'm in a meeting, reply directly"): no link; no CEO-fraud example in training |
| T011 | Besoin de votre aide pendant la réunion | 0.0075 | Gift-card scam (buy gift cards, send the codes): no link; pretext never seen |
| T014 | Stationnement : régularisez votre accès | 0.008 | QR-code phishing: the lure is a QR code ("scan the QR code"), not a link the model can see |
| T019 | Audit qualité – liste à transmettre | 0.0022 | Asks staff to email the patient list: data theft by reply, no link |
| T029 | مهم وسري | 0.0041 | CEO fraud in Tunisian darija (Latin script) asking for the staff list: no link |
| T034 | Pouvez-vous vous occuper d'un achat ? | 0.0053 | Purchase/payment fraud from "Direction": no link |
| T040 | Dossier pour le conseil – réponse attendue | 0.0032 | Asks to forward an internal report: data theft by reply, no link |

### Every mistake of the text-only version (20 missed phish, 1 false alarm)

**False alarm**

| id | subject | score | why it was flagged |
|---|---|---|---|
| T063 | Merci pour le dépannage | 0.6866 | A friendly thank-you note in French with darija ("nchallah"). Probable cause: the training phish included darija rewordings of the CNAM campaign, while few legit training emails were this informal, so informal darija pushed the score up. |

**Missed phish**

- The same 7 no-link emails as the full model: T004, T011, T014, T019, T029, T034, T040. With URLs removed, the text-only model had to rely on the words alone, and these pretexts never appeared in training.
- 3 of them scored between 0.5 and the 0.65 threshold: T004 (0.5087), T014 (0.5159) and T017 (0.597, below). With a 0.5 threshold they would have been caught. We do **not** move the threshold after seeing the exam.
- 13 link-based phish, missed once their link was removed because the remaining text doesn't resemble a CNAM account update:

| id | subject | score | pretext the model never saw |
|---|---|---|---|
| T001 | Prime exceptionnelle – confirmation avant vendredi | 0.0681 | bonus / payroll |
| T003 | Livraison impossible – frais à régler | 0.1496 | parcel re-delivery fee |
| T005 | Un document a été partagé avec vous | 0.4709 | shared document |
| T007 | Badge désactivé à minuit | 0.0372 | badge renewal |
| T008 | Formation sécurité : dernière relance | 0.3918 | mandatory training |
| T013 | Document RH à signer | 0.4671 | HR e-signature |
| T015 | Ticket #6429 : incident non résolu | 0.1302 | IT ticket |
| T017 | Invitation déplacée – réunion dans 15 minutes | 0.597 | meeting moved (just under the 0.65 threshold) |
| T020 | Alerte : protection de votre poste inactive | 0.299 | fake security patch |
| T024 | Sondage express : 2 minutes | 0.1088 | survey |
| T028 | كولي متاعك وصل | 0.0894 | parcel fee, in darija |
| T031 | Relevé disponible – accès temporaire | 0.4415 | statement with expiring link |
| T037 | Le fichier « Rapport final » est prêt | 0.1873 | file transfer |

The 20 phish the text-only model did catch are a mix. Several are close to the training campaign's credential/account
theme (password expiry, blocked login, Wi-Fi verification, file access renewal, bank details), and others are not
(prize draw, parcel held, refused leave request, unexpected order receipt). 3 of the 20 are in Arabic or darija.

### What we would change (not done: the model is frozen)
Train on many phishing pretexts instead of one campaign, including no-link ones (CEO fraud, gift cards, QR codes,
data requests by reply). Add legit emails that contain links, and informal or darija legit emails, so that "has a link"
and "informal tone" stop working as shortcuts.

## 2. Generated mailbox (training data, out-of-fold)

These scores come from our own synthetic data: 1,350 emails, where 300 are the campaign (100 seeds + 200 qwen2.5:7b
rewordings) and 1,050 are legit (1,000 normal + 50 tricky). They use 5-fold cross-validation grouped by seed email,
so the rewordings of one seed are never on both sides. **They are much higher than the exam because the data is
much easier.** It's one campaign with one fake domain (`cnam-tn.example`), and we generated it ourselves.

| | Full model | Text-only |
|---|---|---|
| Phish caught (recall) | 300 / 300 = 100% | 268 / 300 = 89.3% |
| Precision | 300 / 300 = 100% | 268 / 297 = 90.2% |
| False positive rate | 0 / 1,050 = 0% | 29 / 1,050 = 2.7% |
| Tricky legit emails flagged | 0 / 50 | 2 / 50 |

**Campaign finder.** Starting from the reported email C071, `find_campaign` returned exactly the 300 campaign
emails: precision 300/300, recall 300/300. Its thresholds were tuned against our own ground truth, so this is not an
independent test. In 297 of the 300, the wording was related, the phishing score was high and the email had an external
link. All 300 also shared the reported email's fake domain. For 3 of them (e.g. C062, written in darija), the shared
domain was the only signal.

**Investigation (`run_all.py`) against our ground truth.** Everything matched:
- 40 clicked, 7 gave their password, patient zero U192.
- 2 abused accounts (U024, U186), logged in from Sfax at 02:10 and 02:31 on 27 Nov.
- 27 patient files opened (15 highly sensitive), 7 exported.

Same caveat: we generated these logs ourselves, so the patterns are cleaner than real logs.

## 3. Agents (agents.py, Ollama qwen2.5:7b)

Measured on 3 consecutive runs of the final code:

| run | wall time | fallbacks | sentences rejected by the citation gate |
|---|---|---|---|
| 1 | 46.6 s | 0 / 8 LLM steps | 2 |
| 2 | 46.5 s | 0 / 8 | 2 |
| 3 | 46.5 s | 0 / 8 | 2 |

- **Average run time 46.5 s. Fallbacks: 0 out of 24 LLM steps.** Each run has 8 LLM steps: Hunter, Exposure,
  Forensics, Containment, and Communicator once per report (4).
- The 2 sentences rejected in each run:
  - an Exposure sentence with a malformed citation (`[proxy.csv#1633, 1665, …]`), where the bare numbers are not valid rows;
  - a Containment sentence with no citation.
- Earlier development runs, with older prompts, had 1 fallback: the patients report kept too few cited sentences and
  the template report replaced it.
- Tested on purpose:
  - With Ollama unreachable or `--no-llm`, all 8 LLM steps fall back, and `incident.json` is still valid and identical to the plain pipeline's.
  - The citation gate rejects invented numbers, citations that don't resolve, and citations with no sentence around them.
- **Limit:** the gate checks that every number and citation exists. It cannot check that a sentence's *meaning* is
  true. In one development run, the Exposure agent wrote "no one was directly abused" with a valid citation, before
  Forensics had run. We first fixed it with a prompt instruction, but that **was not enough**: after the laptop
  restart (29 Nov ~01:30), the Exposure step summary said "no accounts were abused" again. The abuse count is now
  removed from what the Exposure agent sees, and replaced by an explicit "not checked yet" field. In the next run the
  claim was gone, but this is still not a hard check.
- **Gate hole found and closed (29 Nov):** a nested citation `[proxy.csv#1757, [proxy.csv#1688], …]` had passed the
  gate, because the inner brackets were valid. Brackets must now be balanced and never nested. This only affected the
  agents' step summaries in `agent_trace.jsonl`, not the reports in `incident.json`.

### After switching the user-facing text to French (29 Nov, later the same night)

The figures above (0/24 fallbacks, 46.5 s) are for the English version. After the switch to French, the
fact sheet and the report prompts changed, so here are the French runs, all reported:

| run | what changed before it | fallbacks |
|---|---|---|
| 1 | first French run | 0 (but see the patients-letter error below) |
| 2 | added a fact with the exact date and time of the patient-file access | 1: staff report (only 1 sentence) |
| 3 | none | 1: staff report (only 2 sentences) |
| 4 | none | 1: staff report (only 1 sentence) |
| 5 | none, raw LLM text logged | 1: staff report. The LLM joined 4 correct, cited points into ONE sentence with semicolons |
| 6 | prompt: "separate sentences with a full stop, never a semicolon" | 1: patients report (only 2 sentences) |
| 7 | none | **0** |

The 7 runs above are the development runs of the French version. Later runs of the same code on 29 Nov, all of them:

- ≈01:27, `demo.py` right after the laptop restart: 131 s (Ollama loading the model cold), 1 fallback (patients report).
- ≈01:31, `demo.py` again: 48 s, 0 fallbacks.
- ≈02:00, `agents.py` into a scratch folder to check `normal_cases.json`: time and fallbacks not recorded.
- 03:13, `demo.py` during the team's demo recording: 53 s (reported by the team, not in our logs), 1 fallback (the
  patients report used the template).
- 03:34, the video v1 run: 45.2 s, 0 fallbacks.
- 04:07, a run discarded because the CPU was busy with the Kokoro model download: 61.0 s, 1 fallback (patients report).
- 04:09, the video v2 run: 52.4 s, 0 fallbacks. **This is the committed `incident.json`.**
- Not counted here: the deliberate fallback tests (Ollama unreachable, `--no-llm`, where every step falls back by
  design), and the seed-7 manual-test runs, which are reported below.

- Runs 6 and 7 took 45 s and 47 s. Every fallback replaced the LLM report with the French template report, which
  passes the citation gate by construction, so `incident.json` was valid every time.
- Even at temperature 0 with a fixed seed, the LLM output varies between runs. **Expect about 1 template
  report in some runs.**
- **Error the citation gate did not catch (run 1):** the patients letter said the files were opened "le 2026-11-26
  entre 09:12 et 10:41". Those are the times the emails were sent; the real access was the night of 2026-11-27,
  02:10–02:56. Every number and citation in that sentence existed, so the gate accepted it. We fixed it by giving
  the Communicator an explicit fact with the access date and time, plus a prompt instruction. It is not a hard check.
- **Second limit:** the number check only sees digits. The staff report writes "Quarante" and "sept" in words, which
  are correct here but not verified.

### Manual test scenario (seed 7, different victims; 29 Nov)
- `agents.py` on the second scenario: **44.4 s**, exit 0, valid `incident.json`. The plain pipeline took 2.0 s.
- 2 fallbacks:
  - **Containment:** the LLM's proposal missed an account or domain that needed action (the check logs "misses an abused account, a password user or a domain"). The Commander's check caught it and used the plain proposal.
  - **Staff report:** the LLM wrote only 1 sentence, so the French template was used.
- Checked against the secret answers without printing them: campaign (300), clicked (40), passwords (7), abused
  accounts (2), patients (27) and patient zero all match exactly. The answers were generated by our own simulator,
  so this tests consistency on new victims, not real-world accuracy.

## 4. Night-shift doctor (the "don't cry wolf" check)

**Result: not flagged.** U029 (Cyrine Belhaj, night-shift doctor) logged in 7 times between 00:00 and 06:00 over the
two simulated weeks. That includes 02:14 on 27 Nov, the same hour as the attack, from Tunis on their usual PC. None of
the 7 logins was flagged. Only the 4 attack logins were (2 failed and 2 successful logins from Sfax on an unknown laptop).

Honest details:
- The doctor's anomaly scores were between −0.036 and −0.008, where 0 is the cut-off. So the IsolationForest alone
  kept them below the line, but only just.
- What really protects the doctor is the **off-shift** feature and the rule we added: a login is flagged only if the
  IsolationForest marks it as unusual **and** it has a concrete reason (outside the user's shift, new city or new
  device). The doctor's logins have none of these.
- With the IsolationForest set to choose its own cut-off (`contamination="auto"`) and without the reason rule, the
  IsolationForest alone *did* flag the doctor. That's why we chose 0.005 plus the reason rule. That choice was made on our own synthetic logs, not tested on real ones.

## 5. Comparison with simple methods

Baselines are methods *without* our solution. Each was scored once on the exam (allowed explicitly on 29 Nov,
reported as baselines only). Tuning, where there was any, used train data only. Nothing of ours was changed because
of them, and tag `model-freeze` still holds. Raw numbers: `output/baselines/*.json`, code: `baselines.py`.

| Method | What it finds | False alarms | Ours: finds | Ours: false alarms |
|---|---|---|---|---|
| 1. Keyword filter ("mot de passe", "urgent", "cliquez", "compte", "vérifier", "suspendu" or any link), exam | 33/40 phish | 8/40 legit exam emails, 19/50 tricky emails | 33/40 (full model) | 0/40; tricky 0/50 out-of-fold |
| 2a. Mailbox search: same subject as the reported email | 1/300 from C071; on average 2.47/300 from any campaign email | 0 | 300/300 from C071 and from each of the 300 | 0 |
| 2b. Mailbox search: same first sentence | 1/300 from C071; on average 28.83/300 | on average 40.34 legit emails (up to 108) | 300/300 | 0 |
| 3. TF-IDF + LogisticRegression, text only, exam | 16/40 phish; Arabic/darija subset 1/5 | 0/40; subset 0/3 | text-only 20/40, full 33/40; subset text-only 3/5, full 4/5 | text-only 1/40, full 0/40; subset 0/3 |
| 4. Login rule "flag every login 00:00–05:00" | 4/4 attacker logins | 219 innocent logins: 57 of the 60 night-shift staff, including the night-shift doctor (7/7) | 4/4 | 0 |

**1. Keyword filter.**
It catches the same 33 phish as our model, because on this exam both are really catching links, and it misses the
same 7 link-free scams. But it raises 8 false alarms on legit exam emails and 19 on the 50 tricky ones, against 0 for ours.

**2a. Same subject.**
Every campaign email has its own AI-written subject, so a subject search finds almost nothing (often only the
reported email itself). Our campaign finder works from meaning and the shared link domain, and finds all 300 from any start.

**2b. Same first sentence.**
First-sentence search does a bit better (28.83 found on average), but drowns them in legit mail, because many
first sentences are greetings like "Bonjour,". Ours: 300 found, 0 wrong, from any start. Measured on our own synthetic mailbox.

**3. TF-IDF + LogisticRegression.**
On the training data TF-IDF is actually *better* than our text-only embeddings (out-of-fold F1 0.978 vs 0.898): it
memorises the campaign's words very well. On the unseen exam it catches less (16/40 vs 20/40), and on Arabic/darija
1/5 vs 3/5. The subset has only 8 emails, too few to conclude much.

**4. Login rule 00:00–05:00.**
The rule catches the attacker only because this attack happened at 02:00. It also wrongly flags 219 logins by 57
of the 60 night-shift staff, who were simply at work. Ours catches the same 4 logins and flags nobody innocent,
thanks to the off-shift, new-city and new-device reasons. Again, these are logs we generated ourselves.
