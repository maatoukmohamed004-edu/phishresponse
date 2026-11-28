"""Step 2: phishing classifier + campaign finder (CPU only, no Ollama).

- embed(): paraphrase-multilingual-MiniLM-L12-v2, normalized, cached in data/cache/embeddings.npz
- train(): LogisticRegression on split=train rows of the mailbox ONLY. The threshold is picked from
  out-of-fold scores (StratifiedGroupKFold grouped by seed_id, so rewordings of one seed never
  sit on both sides).
- find_campaign(email_id): emails similar to the reported one, combined with the phish score
  and a shared-URL-domain bonus.
- predict_exam(): scores data/test/exam.jsonl -> output/test_predictions.csv. This is the only place the exam is read.

uv run python hunter.py          # train, tune, practice exam only
uv run python hunter.py --exam   # ONCE at the freeze: score data/test/exam.jsonl
"""
from __future__ import annotations

import csv
import hashlib
import re
import sys
from functools import lru_cache
from urllib.parse import urlparse

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score
from sklearn.model_selection import StratifiedGroupKFold

from common import (CACHE_DIR, EMB_CACHE, EXAM, GENERATED_DIR, GROUND_TRUTH, MAILBOX, PREDICTIONS, ROOT, SEED,
                    load_json, load_jsonl, save_json)

EMB_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
PARAMS = CACHE_DIR / "hunter_params.json"
INTERNAL = "ibnsina-clinic.example"
OFFICIAL = {"cnam.example", "www.cnam.example"}  # official external sites (lookalikes of these are suspicious)
BRANDS = ("cnam", "ibnsina", "ibn-sina", "chifa", "labes")
FLAG_W = 0.5  # weight of the 3 link flags next to the 384-d unit-norm embedding
DEFAULT_PARAMS = {"threshold": 0.5, "tau_high": 0.80, "tau_low": 0.55, "domain_bonus": 0.10}


# ---------------------------------------------------------------- text + embeddings
def domains(e: dict) -> list[str]:
    out = []
    for u in e.get("urls") or []:
        host = urlparse(u).netloc.lower()
        if host:
            out.append(host)
    return out


def is_external(d: str) -> bool:
    return not (d == INTERNAL or d.endswith("." + INTERNAL))


def link_flags(e: dict) -> list[float]:
    """[has link, has external link, lookalike domain (brand name on a non-official domain)]"""
    ds = domains(e)
    ext = [d for d in ds if is_external(d)]
    look = any(b in d for d in ext for b in BRANDS if d not in OFFICIAL)
    return [float(bool(ds)), float(bool(ext)), float(look)]


MODES = ("full", "text_only")  # full = text + URL domains + link flags; text_only = ablation, no links at all
URL_RE = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w-]+(?:\.[\w-]+)*\.example\b\S*", re.I)


def features(emails: list[dict], X: np.ndarray, mode: str = "full") -> np.ndarray:
    if mode == "text_only":
        return X
    return np.hstack([X, FLAG_W * np.array([link_flags(e) for e in emails])])


def text_of(e: dict, mode: str = "full") -> str:
    # Features: subject, body, URL domains ONLY. Never sender or timestamp: their format differs
    # between the data files (e.g. "+01:00" only in emails_normal), so they would leak the label.
    if mode == "text_only":  # ablation: every URL / domain removed from subject and body
        return f"{URL_RE.sub(' ', e.get('subject') or '')}\n{URL_RE.sub(' ', e.get('body') or '')}"
    return f"{e.get('subject', '')}\n{e.get('body', '')}\n{' '.join(domains(e))}"


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMB_MODEL, device="cpu")


_emb_cache: dict[str, np.ndarray] | None = None


def _load_emb_cache() -> dict[str, np.ndarray]:
    global _emb_cache
    if _emb_cache is None:
        _emb_cache = {}
        if EMB_CACHE.exists():
            z = np.load(EMB_CACHE)
            _emb_cache = dict(zip(z["keys"].tolist(), z["vecs"]))
    return _emb_cache


def embed(texts: list[str]) -> np.ndarray:
    """Normalized embeddings, cached by sha1(model + text)."""
    cache = _load_emb_cache()
    keys = [hashlib.sha1(f"{EMB_MODEL}|{t}".encode()).hexdigest() for t in texts]
    todo = sorted({k: t for k, t in zip(keys, texts) if k not in cache}.items())
    if todo:
        print(f"  embedding {len(todo)} new texts on CPU...", file=sys.stderr, flush=True)
        vecs = _model().encode([t for _, t in todo], batch_size=64, normalize_embeddings=True,
                               show_progress_bar=False)
        cache.update({k: v.astype(np.float32) for (k, _), v in zip(todo, vecs)})
        EMB_CACHE.parent.mkdir(parents=True, exist_ok=True)
        np.savez(EMB_CACHE, keys=np.array(list(cache)), vecs=np.stack(list(cache.values())))
    return np.stack([cache[k] for k in keys])


# ---------------------------------------------------------------- mailbox + model
@lru_cache(maxsize=1)
def mailbox() -> tuple[list[dict], np.ndarray]:
    emails = load_jsonl(MAILBOX)
    if not emails:
        raise SystemExit(f"{MAILBOX} is empty: run generate_logs.py first")
    return emails, embed([text_of(e) for e in emails])


@lru_cache(maxsize=2)
def _X(mode: str = "full") -> np.ndarray:
    emails, X = mailbox()
    return X if mode == "full" else embed([text_of(e, mode) for e in emails])


def params() -> dict:
    return {**DEFAULT_PARAMS, **(load_json(PARAMS) if PARAMS.exists() else {})}


@lru_cache(maxsize=2)
def train(mode: str = "full") -> tuple[LogisticRegression, dict]:
    """Fit on split=train only. Returns (classifier, metrics incl. out-of-fold threshold)."""
    emails, _ = mailbox()
    idx = [i for i, e in enumerate(emails) if e.get("split") == "train"]
    X = features(emails, _X(mode), mode)
    X, y = X[idx], np.array([emails[i]["label"] == "phish" for i in idx], dtype=int)
    groups = np.array([emails[i].get("seed_id") or emails[i]["email_id"] for i in idx])
    make = lambda: LogisticRegression(C=4.0, class_weight="balanced", max_iter=2000, random_state=SEED)

    oof = np.zeros(len(y))
    n_splits = min(5, len(set(groups[y == 1])), len(set(groups[y == 0])))
    for tr, va in StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=SEED).split(X, y, groups):
        oof[va] = make().fit(X[tr], y[tr]).predict_proba(X[va])[:, 1]
    grid = np.round(np.arange(0.2, 0.91, 0.05), 2)
    f1s = [f1_score(y, oof >= t) for t in grid]
    best = max(f1s)  # ties -> the threshold closest to 0.5 (most neutral for unseen exam emails)
    thr = float(min((t for t, f in zip(grid, f1s) if f >= best - 1e-9), key=lambda t: abs(t - 0.5)))
    pred = oof >= thr
    metrics = {"mode": mode, "n_train": int(len(y)), "n_phish": int(y.sum()), "cv_folds": n_splits, "threshold": thr,
               "oof_precision": round(precision_score(y, pred), 4), "oof_recall": round(recall_score(y, pred), 4),
               "oof_f1": round(f1_score(y, pred), 4)}
    tricky = np.array([emails[i]["email_id"].startswith("R") and emails[i]["label"] == "legit" for i in idx])
    if tricky.any():
        metrics["oof_tricky_fp_rate"] = round(float(pred[tricky].mean()), 4)
    return make().fit(X, y), metrics


def score(emails: list[dict], mode: str = "full") -> np.ndarray:
    """P(phish) for arbitrary emails."""
    clf, _ = train(mode)
    return clf.predict_proba(features(emails, embed([text_of(e, mode) for e in emails]), mode))[:, 1]


@lru_cache(maxsize=2)
def _mailbox_scores(mode: str = "full") -> np.ndarray:
    clf, _ = train(mode)
    emails, _ = mailbox()
    return clf.predict_proba(features(emails, _X(mode), mode))[:, 1]


# ---------------------------------------------------------------- campaign finder
SIGNALS = {
    "similar_text": "wording very close to the reported email (cosine >= tau_high)",
    "similar_phishy_link": "related wording + phishing score above threshold + external link",
    "same_domain_phishy": "links to the same external domain as the reported email + phishing score above threshold",
}


def _signals(q: int, p: dict) -> dict[str, np.ndarray]:
    """Boolean arrays (one per signal) over the mailbox, plus raw sims and scores."""
    emails, X = mailbox()
    sims = X @ X[q]
    s = _mailbox_scores()
    qdom = {d for d in domains(emails[q]) if is_external(d)}
    shared = np.array([bool(qdom & set(domains(e))) for e in emails])
    has_ext = np.array([link_flags(e)[1] > 0 for e in emails])
    adj = sims + p["domain_bonus"] * shared
    phishy = s >= p["threshold"]
    # same campaign = very similar text, OR similar + phishy + lures to an external link,
    # OR phishy and pointing at the same external domain as the reported email
    return {"similar_text": adj >= p["tau_high"],
            "similar_phishy_link": (adj >= p["tau_low"]) & phishy & has_ext,
            "same_domain_phishy": shared & phishy,
            "_sim": sims, "_score": s}


def _members(q: int, p: dict) -> np.ndarray:
    sig = _signals(q, p)
    mask = sig["similar_text"] | sig["similar_phishy_link"] | sig["same_domain_phishy"]
    mask[q] = True
    return mask


def _snippet(body: str, n: int = 160) -> str:
    lines = [l.strip() for l in body.split("\n") if l.strip()]
    if lines and re.match(r"^(Bonjour|Bonsoir|Madame|Chers?|Salut|Hello|Dear|مرحب)", lines[0]):
        lines = lines[1:]
    s = " ".join(lines)
    return s[:n].rstrip() + ("…" if len(s) > n else "")


def find_campaign(email_id: str) -> dict:
    """All delivered emails that belong to the same campaign as `email_id` (handshake 'campaign' shape)."""
    emails, X = mailbox()
    pos = {e["email_id"]: i for i, e in enumerate(emails)}
    if email_id not in pos:
        raise KeyError(f"unknown email_id {email_id}")
    q = pos[email_id]
    p = params()
    sig = _signals(q, p)
    idx = np.flatnonzero(_members(q, p))
    idx = sorted(idx, key=lambda i: (emails[i]["timestamp"], emails[i]["email_id"]))
    sims = X[idx] @ X[q]
    # examples: the reported email + the two least similar members (shows how differently worded they are)
    far, seen = [], {emails[q].get("seed_id")}
    for j in np.argsort(sims):
        i = idx[j]
        if i != q and emails[i].get("seed_id") not in seen and len(far) < 2:
            far.append(i)
            seen.add(emails[i].get("seed_id"))
    examples = [{"email_id": emails[i]["email_id"], "subject": emails[i]["subject"],
                 "snippet": _snippet(emails[i]["body"])} for i in [q] + far]
    names = list(SIGNALS)
    member_set = set(int(i) for i in idx)
    per_email = {emails[i]["email_id"]: [n for n in names if sig[n][i]] or ["reported email"] for i in idx}
    signals = {
        "rule": "member if ANY signal matches",
        "definitions": SIGNALS,
        "params": {k: p[k] for k in ("threshold", "tau_high", "tau_low", "domain_bonus")},
        "query_domains": sorted(d for d in domains(emails[q]) if is_external(d)),
        "counts": {n: int(sum(n in v for v in per_email.values())) for n in names},
        "only_one_signal": {n: int(sum(v == [n] for v in per_email.values())) for n in names},
        "per_email": per_email,
        "near_misses": [  # closest non-members, to show where the boundary is
            {"email_id": emails[i]["email_id"], "similarity": round(float(sig["_sim"][i]), 3),
             "phish_score": round(float(sig["_score"][i]), 3)}
            for i in np.argsort(-sig["_sim"]) if i not in member_set][:3],
    }
    return {"size": len(idx), "first_seen": emails[idx[0]]["timestamp"], "last_seen": emails[idx[-1]]["timestamp"],
            "email_ids": [emails[i]["email_id"] for i in idx], "examples": examples, "signals": signals}


def tune(gt_ids: set[str], n_queries: int = 15) -> dict:
    """Pick tau_high/tau_low on the generated (train) mailbox vs ground truth, averaged over several
    query emails so the thresholds don't depend on which email gets reported."""
    emails, _ = mailbox()
    _, m = train()
    camp = [i for i, e in enumerate(emails) if e["email_id"] in gt_ids]
    rng = np.random.default_rng(SEED)
    queries = rng.choice(camp, size=min(n_queries, len(camp)), replace=False)
    truth = np.array([e["email_id"] in gt_ids for e in emails])
    best = (-1, None)
    for th in np.arange(0.70, 0.96, 0.025):
        for tl in np.arange(0.30, 0.71, 0.05):
            if tl >= th:
                continue
            p = {**DEFAULT_PARAMS, "threshold": m["threshold"], "tau_high": float(th), "tau_low": float(tl)}
            f = np.mean([f1_score(truth, _members(q, p)) for q in queries])
            if f > best[0] + 1e-9:
                best = (f, p)
    p = {k: round(v, 3) if isinstance(v, float) else v for k, v in best[1].items()}
    p["tune_mean_f1"] = round(float(best[0]), 4)
    save_json(PARAMS, p)
    return p


# ---------------------------------------------------------------- exam
def predict_exam(path=EXAM, out=PREDICTIONS, mode: str = "full") -> int:
    exam = load_jsonl(path)
    train_ids = {e["email_id"] for e in mailbox()[0]}
    assert not train_ids & {e["email_id"] for e in exam}, "exam ids overlap the training mailbox"
    s = score(exam, mode)
    thr = params()["threshold"] if mode == "full" else train(mode)[1]["threshold"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["email_id", "predicted_label", "score"])
        for e, p in zip(exam, s):
            w.writerow([e["email_id"], "phish" if p >= thr else "legit", round(float(p), 4)])
    return len(exam)


def _accuracy(path, preds_csv) -> str:
    lab = {e["email_id"]: e["label"] for e in load_jsonl(path)}
    with open(preds_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    ok = sum(lab.get(r["email_id"]) == r["predicted_label"] for r in rows)
    return f"{ok}/{len(rows)}"


def main():
    results = {mode: train(mode)[1] for mode in MODES}
    print("classifier, out-of-fold, grouped by seed (train split only):")
    for mode, m in results.items():
        print(f"  {mode:9s}  F1 {m['oof_f1']:.3f}  precision {m['oof_precision']:.3f}  recall {m['oof_recall']:.3f}  "
              f"tricky FP rate {m.get('oof_tricky_fp_rate', 0):.3f}  threshold {m['threshold']}")
    p = {**params(), "threshold": results["full"]["threshold"]}
    save_json(PARAMS, p)
    if GROUND_TRUTH.exists():
        gt = set(load_json(GROUND_TRUTH)["campaign_email_ids"])
        p = tune(gt)
        print("campaign finder params:", p)
        meta_path = GENERATED_DIR / "sim_meta.json"
        rep = load_json(meta_path)["reported_email_id"] if meta_path.exists() else sorted(gt)[0]
        c = find_campaign(rep)
        found = set(c["email_ids"])
        tp = len(found & gt)
        print(f"find_campaign({rep}): size {c['size']} (truth {len(gt)}), precision {tp / len(found):.3f}, "
              f"recall {tp / len(gt):.3f}, {c['first_seen']} -> {c['last_seen']}")
        print(f"  signals matched (members can match several): {c['signals']['counts']}; "
              f"matched by ONLY that signal: {c['signals']['only_one_signal']}")
        print(f"  near misses: {c['signals']['near_misses']}")
        for ex in c["examples"]:
            print(f"   {ex['email_id']} {c['signals']['per_email'][ex['email_id']]}: {ex['subject']} | {ex['snippet'][:70]}")
    if "--exam" in sys.argv:
        # The real exam is scored ONCE, at the freeze, on explicit request. Never tune on it.
        n = predict_exam()
        predict_exam(out=PREDICTIONS.with_name("test_predictions_textonly.csv"), mode="text_only")
        print(f"exam: {n} predictions -> {PREDICTIONS.relative_to(ROOT)} (+ text_only ablation file)")
        return
    practice = ROOT / "data" / "practice" / "test" / "exam.jsonl"
    for mode in MODES:
        out = PREDICTIONS.with_name("test_predictions_practice.csv" if mode == "full"
                                    else "test_predictions_practice_textonly.csv")
        predict_exam(practice, out, mode)
        print(f"practice exam [{mode}]: accuracy {_accuracy(practice, out)} -> {out.relative_to(ROOT)}")
    print("Real exam NOT scored (run 'hunter.py --exam' once, at the freeze).")


if __name__ == "__main__":
    main()
