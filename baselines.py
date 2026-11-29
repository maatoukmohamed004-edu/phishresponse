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


# ---------------------------------------------------------------- 3. TF-IDF + LogisticRegression (text-only)
DARIJA = {"mta3", "mte3", "mta3ek", "mte3ek", "tawwa", "taw", "barcha", "lezmek", "lazem", "famma", "thama", "3al",
          "chnowa", "ya3tik", "nchallah", "salem", "salam", "wesel", "hne", "hné", "ma3loum", "tkhalles", "mouch",
          "ab3athli", "ena", "ana", "w", "ma", "najemch", "khouya", "lyoum", "el", "yarja3", "ba3d"}


def is_arabic_or_darija(e: dict) -> bool:
    """Arabic script, or Tunisian darija in Latin letters (arabizi digits 3/7/9 inside words, or darija words).
    Decided from the text only, never from the label."""
    t = f"{e.get('subject', '')} {e.get('body', '')}"
    if len(re.findall(r"[\u0600-\u06FF]", t)) >= 3:
        return True
    words = re.findall(r"[a-zà-ÿ0-9'-]+", t.lower())
    arabizi = sum(bool(re.search(r"[a-z][379]|[379][a-z]", w)) for w in words)
    darija = sum(w.strip("'-") in DARIJA for w in words) - sum(w in {"w", "ma", "el", "ana", "ena"} for w in words) // 2
    return arabizi >= 2 or darija >= 3


def run_tfidf():
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score
    from sklearn.model_selection import StratifiedGroupKFold
    from sklearn.pipeline import make_pipeline
    import hunter
    from common import SEED
    res = _lock_exam("tfidf")
    emails = [e for e in hunter.mailbox()[0] if e.get("split") == "train"]
    X = [hunter.text_of(e, "text_only") for e in emails]  # same text-only input as our ablation: URLs/domains removed
    y = np.array([e["label"] == "phish" for e in emails], dtype=int)
    g = np.array([e.get("seed_id") or e["email_id"] for e in emails])
    configs = [(an, ng, C) for an, ng in (("word", (1, 2)), ("char_wb", (2, 5))) for C in (0.5, 2, 8)]

    def make(an, ng, C):
        return make_pipeline(TfidfVectorizer(analyzer=an, ngram_range=ng, sublinear_tf=True, min_df=2),
                             LogisticRegression(C=C, class_weight="balanced", max_iter=3000, random_state=SEED))

    def oof(cfg):
        o = np.zeros(len(y))
        for tr, va in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED).split(X, y, g):
            m = make(*cfg).fit([X[i] for i in tr], y[tr])
            o[va] = m.predict_proba([X[i] for i in va])[:, 1]
        return o

    grid = np.round(np.arange(0.2, 0.91, 0.05), 2)
    tuning = []
    for cfg in configs:  # tuned on TRAIN only (grouped out-of-fold), like our model
        o = oof(cfg)
        f1s = [f1_score(y, o >= t) for t in grid]
        best = max(f1s)
        thr = float(min((t for t, f in zip(grid, f1s) if f >= best - 1e-9), key=lambda t: abs(t - 0.5)))
        p = o >= thr
        tuning.append({"analyzer": cfg[0], "ngram": list(cfg[1]), "C": cfg[2], "threshold": thr, "oof_f1": round(best, 4),
                       "oof": confusion(["phish" if v else "legit" for v in y], ["phish" if v else "legit" for v in p])})
        print(f"  train OOF {cfg}: F1 {best:.4f} at threshold {thr}")
    best_cfg = max(tuning, key=lambda r: r["oof_f1"])
    res["tuning_on_train"] = tuning
    res["chosen"] = {k: best_cfg[k] for k in ("analyzer", "ngram", "C", "threshold", "oof_f1")}
    model = make(best_cfg["analyzer"], tuple(best_cfg["ngram"]), best_cfg["C"]).fit(X, y)

    exam = load_jsonl(EXAM)  # scored ONCE (lock above)
    sc = model.predict_proba([hunter.text_of(e, "text_only") for e in exam])[:, 1]
    pred = ["phish" if v >= best_cfg["threshold"] else "legit" for v in sc]
    labels = [e["label"] for e in exam]
    res["exam"] = confusion(labels, pred)
    res["exam_errors"] = [{"email_id": e["email_id"], "label": e["label"], "subject": e["subject"], "score": round(float(v), 4)}
                          for e, p_, v in zip(exam, pred, sc) if p_ != e["label"]]
    ours_full, ours_txt = our_exam(), our_exam(PREDICTIONS.with_name("test_predictions_textonly.csv"))
    res["exam_ours_full_model"] = confusion(labels, [ours_full[e["email_id"]] for e in exam])
    res["exam_ours_text_only"] = confusion(labels, [ours_txt[e["email_id"]] for e in exam])
    sub = [i for i, e in enumerate(exam) if is_arabic_or_darija(e)]
    res["arabic_darija_subset"] = {
        "rule": "Arabic script (>=3 chars), or >=2 arabizi words (digits 3/7/9 inside words), or >=3 darija words; text only",
        "email_ids": [exam[i]["email_id"] for i in sub],
        "tfidf": confusion([labels[i] for i in sub], [pred[i] for i in sub]),
        "ours_full_model": confusion([labels[i] for i in sub], [ours_full[exam[i]["email_id"]] for i in sub]),
        "ours_text_only": confusion([labels[i] for i in sub], [ours_txt[exam[i]["email_id"]] for i in sub]),
    }
    save_json(OUT / "tfidf.json", res)
    for k in ("exam", "exam_ours_text_only", "exam_ours_full_model"):
        e = res[k]
        print(f"{k:22s} recall {e['recall']}, precision {e['precision']}, FPR {e['false_positive_rate']}, accuracy {e['accuracy']}")
    a = res["arabic_darija_subset"]
    print(f"Arabic/darija subset ({len(sub)} emails: {a['email_ids']}):")
    for k in ("tfidf", "ours_text_only", "ours_full_model"):
        e = a[k]
        print(f"   {k:16s} recall {e['recall']}, FPR {e['false_positive_rate']}, accuracy {e['accuracy']}")
    print("chosen config:", res["chosen"])


# ---------------------------------------------------------------- 4. login rule 00:00-05:00
def run_logins():
    import forensics
    from common import AUTH, GENERATED_DIR, load_json, load_log, load_staff
    meta = load_json(GENERATED_DIR / "sim_meta.json")
    a = load_log(AUTH)
    shift = dict(zip(load_staff().user_id, load_staff()["shift"]))
    attack = a.ip == meta["attacker_ip"]
    night = a.dt.dt.hour < 5  # 00:00-04:59
    ours = forensics.login_anomalies().set_index("row").loc[a.row, "flagged"].to_numpy()
    doc = a.user_id == meta["demo_night_doctor"]
    res = {"rule": "flag every login between 00:00 and 05:00", "logins_total": int(len(a)),
           "attacker_logins": int(attack.sum())}
    for name, flag in (("rule_00_05", night.to_numpy()), ("ours_forensics", ours)):
        innocent = flag & ~attack.to_numpy()
        ns = innocent & (a.user_id.map(shift) == "night").to_numpy()
        res[name] = {"attacker_caught": f"{int((flag & attack.to_numpy()).sum())}/{int(attack.sum())}",
                     "innocent_flagged": int(innocent.sum()),
                     "innocent_flagged_night_shift": int(ns.sum()),
                     "innocent_people_flagged": int(a[innocent].user_id.nunique()),
                     "night_shift_people_flagged": int(a[ns].user_id.nunique()),
                     "demo_night_doctor_flagged": f"{int((flag & doc.to_numpy()).sum())}/{int((doc & night).sum())} of their 00-05h logins"}
        r = res[name]
        print(f"{name:15s} attacker logins caught {r['attacker_caught']} | innocent logins flagged {r['innocent_flagged']} "
              f"({r['innocent_flagged_night_shift']} by night-shift staff) | innocent people {r['innocent_people_flagged']} "
              f"({r['night_shift_people_flagged']} night-shift) | night-shift doctor {r['demo_night_doctor_flagged']}")
    res["night_shift_staff"] = sum(v == "night" for v in shift.values())
    save_json(OUT / "logins.json", res)


if __name__ == "__main__":
    cmds = {"keyword": run_keyword, "search": run_search, "tfidf": run_tfidf, "logins": run_logins}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(f"usage: baselines.py {'|'.join(cmds)}")
    cmds[sys.argv[1]]()
