"""Baselines: simple methods WITHOUT our solution, for comparison only.

Rules (agreed 29 Nov):
- Each baseline is scored ONCE on the exam. The result file output/baselines/<name>.json acts as the lock: if it
  already holds exam scores, the exam is not scored again.
- Baselines may be tuned on train data only. Nothing here changes hunter.py, its thresholds or our outputs.

uv run python baselines.py keyword   # 1. keyword filter (exam + the 50 tricky emails)
uv run python baselines.py search    # 2. classic mailbox search from the reported email (subject, first sentence)
uv run python baselines.py tfidf     # 3. TF-IDF + LogisticRegression, text-only (exam + Arabic/darija subset)
uv run python baselines.py logins    # 4. login rule "flag every login 00:00-05:00"
"""
from __future__ import annotations

import csv
import json
import re
import sys

from common import EXAM, OUTPUT_DIR, PREDICTIONS, SEED_TRICKY, load_jsonl, save_json

OUT = OUTPUT_DIR / "baselines"


def _lock_exam(name: str) -> dict:
    path = OUT / f"{name}.json"
    if path.exists():
        prev = json.load(open(path, encoding="utf-8"))
        if "exam" in prev:
            sys.exit(f"{path} already holds this baseline's exam scores: the exam is scored once per baseline. "
                     f"Delete the file only if you really want to score it again.")
    return {}


def confusion(labels: list[str], preds: list[str]) -> dict:
    tp = sum(l == "phish" and p == "phish" for l, p in zip(labels, preds))
    fp = sum(l == "legit" and p == "phish" for l, p in zip(labels, preds))
    fn = sum(l == "phish" and p == "legit" for l, p in zip(labels, preds))
    tn = sum(l == "legit" and p == "legit" for l, p in zip(labels, preds))
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "recall": f"{tp}/{tp + fn}", "precision": f"{tp}/{tp + fp}" if tp + fp else "0/0",
            "false_positive_rate": f"{fp}/{fp + tn}", "accuracy": f"{tp + tn}/{len(labels)}"}


def our_exam(path=PREDICTIONS) -> dict[str, str]:
    """Our frozen predictions (already scored once at model-freeze), read-only."""
    with open(path, encoding="utf-8") as f:
        return {r["email_id"]: r["predicted_label"] for r in csv.DictReader(f)}


# ---------------------------------------------------------------- 1. keyword filter
KEYWORDS = ["mot de passe", "urgent", "cliquez", "compte", "vérifier", "suspendu"]


def keyword_flag(e: dict) -> tuple[bool, list[str]]:
    text = f"{e.get('subject', '')}\n{e.get('body', '')}".lower()
    hits = [k for k in KEYWORDS if k in text]
    if e.get("urls") or re.search(r"https?://", text):
        hits.append("link")
    return bool(hits), hits


def run_keyword():
    res = _lock_exam("keyword")
    exam, tricky = load_jsonl(EXAM), load_jsonl(SEED_TRICKY)
    flags = {e["email_id"]: keyword_flag(e) for e in exam + tricky}
    pred = lambda e: "phish" if flags[e["email_id"]][0] else "legit"
    ours = our_exam()
    res["rule"] = f"flag if subject/body contains any of {KEYWORDS} (case-insensitive) or any link"
    res["exam"] = confusion([e["label"] for e in exam], [pred(e) for e in exam])
    res["exam_ours_full_model"] = confusion([e["label"] for e in exam], [ours[e["email_id"]] for e in exam])
    res["exam_errors"] = [{"email_id": e["email_id"], "label": e["label"], "subject": e["subject"],
                           "keyword_hits": flags[e["email_id"]][1]} for e in exam if pred(e) != e["label"]]
    res["exam_flagged_without_link"] = sum(flags[e["email_id"]][0] and not e["urls"] for e in exam)
    res["tricky"] = {"n": len(tricky), "false_alarms": sum(pred(e) == "phish" for e in tricky),
                     "flagged": [{"email_id": e["email_id"], "subject": e["subject"], "keyword_hits": flags[e["email_id"]][1]}
                                 for e in tricky if pred(e) == "phish"]}
    res["tricky_ours"] = ("0/50 false alarms out-of-fold (full model) and 2/50 (text-only): the tricky emails are training "
                          "data for our model, so out-of-fold is the fair number (results.md section 2)")
    save_json(OUT / "keyword.json", res)
    e, t = res["exam"], res["tricky"]
    print(f"keyword filter | exam: recall {e['recall']}, precision {e['precision']}, FPR {e['false_positive_rate']}, "
          f"accuracy {e['accuracy']} | tricky legit flagged: {t['false_alarms']}/{t['n']}")
    o = res["exam_ours_full_model"]
    print(f"ours (full)    | exam: recall {o['recall']}, precision {o['precision']}, FPR {o['false_positive_rate']}")
    from collections import Counter
    print("tricky false alarms by keyword:", Counter(k for f in t["flagged"] for k in f["keyword_hits"]).most_common())
    print("exam errors:", [(x["email_id"], x["label"], x["keyword_hits"]) for x in res["exam_errors"]])


# ---------------------------------------------------------------- 2. classic mailbox search
def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower()).strip(" .!?:;,")


def first_sentence(body: str) -> str:
    """Text up to the first . ! ? or line break (what a person would copy into the search box)."""
    m = re.match(r"\s*([^.!?\n]*[.!?]?)", body or "")
    return _norm(m.group(1) if m else "")


def run_search():
    import numpy as np
    import hunter
    from common import GENERATED_DIR, GROUND_TRUTH, load_json
    emails = hunter.mailbox()[0]
    truth = set(load_json(GROUND_TRUTH)["campaign_email_ids"])
    rep = load_json(GENERATED_DIR / "sim_meta.json")["reported_email_id"]
    subj = [_norm(e["subject"]) for e in emails]
    first = [first_sentence(e["body"]) for e in emails]

    def search(q_idx, keys):
        hits = {emails[i]["email_id"] for i, k in enumerate(keys) if k and k == keys[q_idx]}
        return len(hits & truth), len(hits - truth)

    def ours(q_idx):
        found = set(hunter.find_campaign(emails[q_idx]["email_id"])["email_ids"])
        return len(found & truth), len(found - truth)

    pos = {e["email_id"]: i for i, e in enumerate(emails)}
    queries = [pos[i] for i in sorted(truth)]
    res = {"truth_size": len(truth), "reported_email_id": rep,
           "rule": "exact match (lowercase, spaces collapsed) of the subject, or of the body's first sentence"}
    for name, fn in [("same_subject", lambda q: search(q, subj)), ("same_first_sentence", lambda q: search(q, first)),
                     ("subject_or_first_sentence", lambda q: tuple(map(len, (
                         ({emails[i]['email_id'] for i in range(len(emails)) if subj[i] == subj[q] or (first[i] and first[i] == first[q])} & truth),
                         ({emails[i]['email_id'] for i in range(len(emails)) if subj[i] == subj[q] or (first[i] and first[i] == first[q])} - truth))))),
                     ("ours_find_campaign", ours)]:
        found_rep, false_rep = fn(pos[rep])
        allq = np.array([fn(q) for q in queries])
        res[name] = {"from_reported": {"found": found_rep, "false_matches": false_rep},
                     "from_each_of_300": {"found_mean": round(float(allq[:, 0].mean()), 2), "found_min": int(allq[:, 0].min()),
                                          "found_max": int(allq[:, 0].max()), "false_matches_mean": round(float(allq[:, 1].mean()), 2),
                                          "false_matches_max": int(allq[:, 1].max())}}
        a, b = res[name]["from_reported"], res[name]["from_each_of_300"]
        print(f"{name:26s} from {rep}: {a['found']}/{len(truth)} found, {a['false_matches']} false | from each of the 300: "
              f"found mean {b['found_mean']} (min {b['found_min']}, max {b['found_max']}), false mean {b['false_matches_mean']} (max {b['false_matches_max']})")
    res["reported_subject"], res["reported_first_sentence"] = emails[pos[rep]]["subject"], first[pos[rep]]
    save_json(OUT / "search.json", res)
    print("reported subject:", res["reported_subject"], "| first sentence:", res["reported_first_sentence"])


if __name__ == "__main__":
    cmds = {"keyword": run_keyword, "search": run_search}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(f"usage: baselines.py {'|'.join(cmds)}")
    cmds[sys.argv[1]]()
