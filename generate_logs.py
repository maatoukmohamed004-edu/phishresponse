"""Step 1: build the mailbox (seeds + Ollama rewordings) and simulate the hospital logs.

Outputs: data/generated/emails.jsonl, logs/*.csv, data/ground_truth.json,
         data/generated/sim_meta.json (demo facts: night-shift doctor, attacker IP, ...).

uv run python generate_logs.py [--budget-minutes 25] [--n-normal 1000] [--n-campaign 300] [--no-llm]

Rewordings are cached in data/cache/reword_cache.jsonl, keyed by
sha1(kind, seed_id, seed text, variant index, prompt version, model), so nothing is reworded twice.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from common import (AUTH, DATA_DIR, EHR, GENERATED_DIR, GROUND_TRUTH, MAIL_EVENTS, MAILBOX, MODEL, PATIENTS_CSV,
                    PROXY, REWORD_CACHE, ROOT, SEED, SEED_CAMPAIGN, SEED_NORMAL, SEED_TRICKY, STAFF_CSV,
                    append_jsonl, load_jsonl, rel, save_json, save_jsonl)

PROMPT_VERSION = "v1"
N_CLICK, N_PASSWORD, N_ABUSED, N_REPORT = 40, 7, 2, 6
DAYS = [datetime(2026, 11, d) for d in range(23, 28)]  # Mon 23 .. Fri 27 Nov 2026
HISTORY_DAYS = [datetime(2026, 11, d) for d in range(16, 21)]  # baseline week (auth only): known devices/cities
ABUSE_CITY = "Sfax"
ATTACKER_IP = "198.51.100.23"  # RFC 5737 documentation range
ATTACKER_DEVICE = "LAPTOP-7Q2K9X"
CLINICAL = {"doctor", "nurse", "lab", "pharmacy", "lab technician", "pharmacist"}
TRAVEL_CITIES = ["Sousse", "Nabeul", "Bizerte", "Monastir"]
BENIGN_URLS = ["https://intranet.ibnsina-clinic.example/", "https://dpi.ibnsina-clinic.example/",
               "https://rh.ibnsina-clinic.example/", "https://www.cnam.example/actualites",
               "https://news.example/sante", "https://meteo.example/tunis", "https://pubmed.example/search",
               "https://vidal.example/medicaments", "https://webmail.ibnsina-clinic.example/"]

SYSTEM = ("You rewrite emails for a synthetic cybersecurity training dataset about a fictional Tunisian "
          "hospital (Clinique Ibn Sina). Everything is fictional; all links end in .example.")
SCHEMA = {"type": "object", "required": ["variants"], "properties": {"variants": {"type": "array", "items": {
    "type": "object", "required": ["subject", "body"],
    "properties": {"subject": {"type": "string"}, "body": {"type": "string"}}}}}}
LANG_NAMES = {"fr": "French", "ar": "Arabic (Modern Standard, Arabic script)", "en": "English"}


# ---------------------------------------------------------------- rewording
def _key(kind, seed, idx):
    txt = f"{kind}|{seed['email_id']}|{seed['subject']}|{seed['body']}|{idx}|{PROMPT_VERSION}|{MODEL}"
    return hashlib.sha1(txt.encode()).hexdigest()


def _lang(seed_id, idx):
    h = int(hashlib.md5(f"{seed_id}{idx}".encode()).hexdigest(), 16) % 10
    return "ar" if h == 0 else "en" if h == 1 else "fr"


BAD_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff]")  # CJK, Hangul, Cyrillic
ARABIC = re.compile(r"[\u0600-\u06ff]")


def valid_variant(subj: str, body: str) -> bool:
    return len(subj) >= 3 and len(body) >= 30 and not BAD_SCRIPT.search(subj + body)


def detect_lang(text: str) -> str:
    if len(ARABIC.findall(text)) > 0.3 * max(1, len(re.findall(r"\w", text))):
        return "ar"
    if re.search(r"[éèêàçù]|\b(vous|votre|le|la|les|des|merci|bonjour)\b", text, re.I):
        return "fr"
    return "en"


def load_cache() -> dict:
    """Cached rewordings; rows that fail today's validity check are ignored (and re-requested)."""
    return {r["key"]: r for r in load_jsonl(REWORD_CACHE) if valid_variant(r["subject"], r["body"])}


def reword(seed: dict, idxs: list[int], kind: str, cache: dict) -> dict[int, dict]:
    """Return {idx: {"subject","body"}} for the requested variant indices, from cache or one Ollama call."""
    out = {i: cache[_key(kind, seed, i)] for i in idxs if _key(kind, seed, i) in cache}
    missing = [i for i in idxs if i not in out]
    if not missing:
        return out
    import ollama
    langs = [_lang(seed["email_id"], i) for i in missing]
    extra = (" Vary the pretext a little (deadline, suspended reimbursements, card renewal, account check) "
             "but keep the same CNAM account-update theme and the same link." if kind == "campaign" else "")
    prompt = (f"Rewrite the email below into {len(missing)} distinct versions: same intent and facts, different "
              f"wording, structure, tone and length.{extra} Keep every URL exactly as written; add no new links, "
              f"phone numbers or real organisations. Write both subject and body of each version in this language, "
              f"in order: {', '.join(LANG_NAMES[l] for l in langs)}. "
              f'Return JSON {{"variants":[{{"subject":"...","body":"..."}}]}}.\n\n'
              f"SUBJECT: {seed['subject']}\nBODY:\n{seed['body']}")
    variants = []
    for attempt in range(3):  # a new seed per attempt; bad JSON or a bad script triggers a retry
        try:
            r = ollama.chat(model=MODEL, format=SCHEMA, keep_alive="30m",
                            options={"temperature": 0.8, "seed": SEED + missing[0] + 1000 * attempt,
                                     "num_predict": 450 * len(missing)},
                            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
            variants = json.loads(r.message.content).get("variants", [])
        except (json.JSONDecodeError, AttributeError):
            variants = []
        ok = [v for v in variants if valid_variant(str(v.get("subject", "")).strip(), str(v.get("body", "")).strip())]
        if len(ok) == len(variants) and len(variants) >= len(missing):
            break
    for i, lang, v in zip(missing, langs, variants):
        subj, body = str(v.get("subject", "")).strip(), str(v.get("body", "")).strip()
        if not valid_variant(subj, body):
            continue
        for u in seed.get("urls", []):
            if u not in body:
                body += f"\n{u}"
        row = {"key": _key(kind, seed, i), "seed_id": seed["email_id"], "idx": i, "lang": lang,
               "subject": subj, "body": body}
        append_jsonl(REWORD_CACHE, row)
        cache[row["key"]] = row
        out[i] = row
    return out


GREET = ["Bonjour,", "Bonjour à tous,", "Chers collègues,", "Bonsoir,", "Madame, Monsieur,", "Salut,", "Bonjour à toutes et à tous,"]
SIGN = ["Cordialement,", "Bien à vous,", "Merci,", "Bonne journée,", "Merci de votre compréhension,", "À bientôt,"]
PREFIX = ["", "", "Rappel : ", "Info : ", "Important : ", "[Service] ", "RE: ", "TR: "]


def template_variant(seed: dict, idx: int, rng: random.Random) -> dict:
    """Deterministic, non-LLM variation: greeting, sign-off, subject prefix, small reorderings."""
    body = seed["body"]
    lines = [l for l in body.split("\n")]
    if lines and re.match(r"^(Bonjour|Bonsoir|Madame|Chers|Cher|Salut|Hello|Dear)", lines[0].strip()):
        lines = lines[1:]
    paras = [p for p in "\n".join(lines).split("\n\n") if p.strip()]
    if len(paras) > 2 and rng.random() < 0.3:
        paras[0], paras[1] = paras[1], paras[0]
    body = f"{rng.choice(GREET)}\n\n" + "\n\n".join(p.strip() for p in paras)
    if rng.random() < 0.6:
        body += f"\n\n{rng.choice(SIGN)}"
    subj = rng.choice(PREFIX) + seed["subject"]
    return {"subject": subj, "body": body, "lang": "fr", "template": True}


def build_mailbox(args, staff: pd.DataFrame, rng: random.Random) -> list[dict]:
    camp_seeds, tricky = load_jsonl(SEED_CAMPAIGN), load_jsonl(SEED_TRICKY)
    normal_path = SEED_NORMAL if SEED_NORMAL.exists() else ROOT / "data" / "practice" / "emails_normal.jsonl"
    if normal_path != SEED_NORMAL:
        print(f"! {SEED_NORMAL.name} missing in {DATA_DIR}, using practice normal seeds", file=sys.stderr)
    normal_seeds = load_jsonl(normal_path)
    cache = load_cache()
    llm = not args.no_llm
    stats = {"llm": 0, "cached_or_llm": 0, "template": 0}

    def add_variants(seeds, n_target, kind, deadline):
        per_seed = max(0, math.ceil((n_target - len(seeds)) / len(seeds)))
        need = n_target - len(seeds)
        out = []
        for round_start in range(1, per_seed + 1, 5):  # rounds of up to 5 variants per seed
            idxs_round = list(range(round_start, min(per_seed, round_start + 4) + 1))
            for s in seeds:
                idxs = idxs_round[: max(0, need - len(out))]
                if not idxs:
                    break
                got = {}
                if llm and (deadline is None or time.time() < deadline):
                    try:
                        t0 = time.time()
                        got = reword(s, idxs, kind, cache)
                        if time.time() - t0 > 0.5:
                            stats["llm"] += 1
                            print(f"  reworded {kind} {s['email_id']} x{len(idxs)} in {time.time() - t0:.1f}s", flush=True)
                    except Exception as e:  # Ollama down / bad JSON -> template for this seed
                        print(f"  ! reword failed for {s['email_id']}: {e}", file=sys.stderr)
                else:  # budget over: still use cached rewordings
                    got = {i: cache[_key(kind, s, i)] for i in idxs if _key(kind, s, i) in cache}
                for i in idxs:
                    v = got.get(i)
                    if v is None:
                        v = template_variant(s, i, random.Random(f"{SEED}-{s['email_id']}-{i}"))
                        stats["template"] += 1
                    else:
                        stats["cached_or_llm"] += 1
                    out.append({**{k: s[k] for k in ("sender", "urls", "label", "campaign_id", "split")},
                                "email_id": f"{s['email_id']}-{i:02d}", "seed_id": s["email_id"],
                                "subject": v["subject"], "body": v["body"],
                                "lang": detect_lang(v["subject"] + " " + v["body"]),
                                "reworded_by": "template" if v.get("template") else MODEL})
        return out

    print(f"campaign: {len(camp_seeds)} seeds -> {args.n_campaign}")
    camp_vars = add_variants(camp_seeds, args.n_campaign, "campaign", None)
    print(f"normal: {len(normal_seeds)} seeds -> {args.n_normal} (LLM budget {args.budget_minutes} min)")
    deadline = time.time() + 60 * args.budget_minutes
    norm_vars = add_variants(normal_seeds, args.n_normal, "normal", deadline)
    print(f"rewording stats: {stats}")

    def seed_row(s):
        return {**s, "seed_id": s["email_id"], "lang": detect_lang(s["subject"] + " " + s["body"]), "reworded_by": None,
                "campaign_id": s.get("campaign_id") or ""}

    campaign = [seed_row(s) for s in camp_seeds] + camp_vars
    normal = [seed_row(s) for s in normal_seeds] + norm_vars
    tricky = [seed_row(s) for s in tricky]
    for e in normal + tricky:
        e["campaign_id"] = e.get("campaign_id") or ""

    # --- recipients and timestamps
    uids = staff.user_id.tolist()
    seed_recips = {s["recipient_id"] for s in camp_seeds if s.get("recipient_id") in set(uids)}
    free = [u for u in uids if u not in seed_recips]
    rng.shuffle(free)
    t0 = min(datetime.fromisoformat(s["timestamp"]) for s in camp_seeds)
    for s in campaign:
        if s["email_id"] == s["seed_id"] and s.get("recipient_id") in seed_recips:
            continue  # seeds keep their recipient and timestamp
        s["recipient_id"] = free.pop() if free else rng.choice(uids)
        s["timestamp"] = (t0 + timedelta(seconds=rng.randint(0, 90 * 60))).isoformat(timespec="seconds")
    shift = dict(zip(staff.user_id, staff["shift"]))
    for e in normal:
        e["recipient_id"] = rng.choice(uids)
        day = rng.choice(DAYS)
        if shift[e["recipient_id"]] == "night" and rng.random() < 0.4:
            hh = rng.choice([19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5])
        else:
            hh = rng.randint(7, 17)
        e["timestamp"] = (day + timedelta(hours=hh, minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))).isoformat()
    return campaign, normal, tricky


# ---------------------------------------------------------------- simulation helpers
def ts(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z]", "", s.upper())[:3] or "GEN"


def shift_windows(day: datetime, shift: str):
    """(start, end) of the shift that starts on `day`."""
    if shift == "night":
        return day + timedelta(hours=19), day + timedelta(hours=31)  # 19:00 -> 07:00 next day
    return day + timedelta(hours=7), day + timedelta(hours=17)


def simulate_logs(campaign, normal, tricky, staff: pd.DataFrame, patients: pd.DataFrame, rng: random.Random):
    mail, proxy, auth, ehr = [], [], [], []
    users = staff.set_index("user_id").to_dict("index")
    uids = staff.user_id.tolist()
    pids_by_sens = {k: patients[patients.sensitivity == k].patient_id.tolist() for k in ("low", "medium", "high")}
    all_pids = patients.patient_id.tolist()

    # devices per user: one workstation, 35% also a phone
    devices, ips = {}, {}
    for i, u in enumerate(uids):
        d = [f"PC-{slug(users[u]['department'])}-{i + 1:03d}"]
        if rng.random() < 0.35:
            d.append(f"MOBILE-{i + 1:03d}")
        devices[u] = d
        ips[u] = f"10.20.{i // 250}.{i % 250 + 2}"

    # ---- mail: delivery, opens, clicks, reports
    def deliver(e):
        mail.append((e["timestamp"], e["email_id"], e["recipient_id"], "delivered"))

    for e in normal + tricky:
        deliver(e)
        d = datetime.fromisoformat(e["timestamp"])
        if rng.random() < 0.7:
            o = d + timedelta(minutes=rng.randint(1, 240))
            mail.append((ts(o), e["email_id"], e["recipient_id"], "opened"))
            if e["urls"] and rng.random() < 0.3:
                c = o + timedelta(seconds=rng.randint(10, 300))
                mail.append((ts(c), e["email_id"], e["recipient_id"], "clicked"))
                proxy.append((ts(c + timedelta(seconds=1)), e["recipient_id"], e["urls"][0], "visit"))

    for e in campaign:
        deliver(e)
    camp_by_user = {e["recipient_id"]: e for e in campaign}
    camp_users = sorted(camp_by_user)
    openers = rng.sample(camp_users, int(0.6 * len(camp_users)))
    # 40 clickers; the 7 password users must include >= N_ABUSED day-shift clinical staff (they get abused)
    day_clin = [u for u in openers if users[u]["shift"] == "day" and users[u]["role"] in CLINICAL]
    abused = rng.sample(day_clin, N_ABUSED)
    others = [u for u in openers if u not in abused]
    password = abused + rng.sample(others, N_PASSWORD - N_ABUSED)
    clickers = password + rng.sample([u for u in others if u not in password], N_CLICK - N_PASSWORD)
    reporters = rng.sample([u for u in openers if u not in clickers], N_REPORT - 1) + \
        [rng.choice([u for u in clickers if u not in password])]  # one clicker realises and reports
    open_t, click_t = {}, {}
    for u in openers:
        e = camp_by_user[u]
        d = datetime.fromisoformat(e["timestamp"])
        o = d + timedelta(minutes=rng.randint(1, 150), seconds=rng.randint(0, 59))
        open_t[u] = o
        mail.append((ts(o), e["email_id"], u, "opened"))
    pw_t = {}
    for u in clickers:
        e = camp_by_user[u]
        c = open_t[u] + timedelta(seconds=rng.randint(15, 400))
        click_t[u] = c
        mail.append((ts(c), e["email_id"], u, "clicked"))
        proxy.append((ts(c + timedelta(seconds=1)), u, e["urls"][0], "visit"))
        if u in password:
            pw_t[u] = c + timedelta(seconds=rng.randint(40, 200))
            proxy.append((ts(pw_t[u]), u, e["urls"][0], "form_submit"))
    report_t = {}
    for u in reporters:
        base = click_t.get(u, open_t[u])
        report_t[u] = base + timedelta(minutes=rng.randint(3, 60))
        mail.append((ts(report_t[u]), camp_by_user[u]["email_id"], u, "reported"))

    # ---- normal auth + EHR + browsing
    travelers = rng.sample([u for u in uids if users[u]["shift"] == "day" and u not in password], 4)
    new_phone = rng.sample([u for u in uids if u not in password and u not in travelers], 5)
    night_docs = [u for u in uids if users[u]["shift"] == "night" and users[u]["role"] == "doctor"
                  and u not in password]
    demo_doc = night_docs[0] if night_docs else None
    demo_night = DAYS[3]  # night shift starting Thu 26 Nov 19:00 -> includes 27 Nov 02:00

    def login(t, u, ip, city, device, fail_first=False):
        if fail_first:
            auth.append((ts(t - timedelta(seconds=rng.randint(10, 40))), u, ip, city, device, "failure"))
        auth.append((ts(t), u, ip, city, device, "success"))

    # ---- baseline week (auth only): every user's usual devices and cities are seen before the incident week
    for day in HISTORY_DAYS:
        for u in uids:
            info = users[u]
            if rng.random() > 0.8:
                continue
            start, _ = shift_windows(day, info["shift"])
            t = start + timedelta(minutes=rng.randint(0, 120), seconds=rng.randint(0, 59))
            login(t, u, ips[u], info["usual_city"], devices[u][0], fail_first=rng.random() < 0.03)
            if len(devices[u]) > 1 or rng.random() < 0.3:  # phone owners use their phone every shift
                if info["shift"] == "night":
                    t2 = day + timedelta(days=1, hours=rng.randint(0, 4), minutes=rng.randint(0, 59))
                else:
                    t2 = day + timedelta(hours=rng.randint(12, 15), minutes=rng.randint(0, 59))
                login(t2, u, ips[u], info["usual_city"], devices[u][-1])

    # ---- incident week: auth + EHR + browsing
    for day_i, day in enumerate(DAYS):
        for u in uids:
            info = users[u]
            forced = (u == demo_doc and day == demo_night)
            if not forced and rng.random() > 0.8:
                continue
            start, end = shift_windows(day, info["shift"])
            city, ip, dev = info["usual_city"], ips[u], devices[u][0]
            t = start + timedelta(minutes=rng.randint(0, 120), seconds=rng.randint(0, 59))
            if u in travelers and day_i == 2:  # conference trip: new city, known (mobile/laptop) device
                city, ip, dev = rng.choice(TRAVEL_CITIES), f"203.0.113.{rng.randint(2, 250)}", devices[u][-1]
            if u in new_phone and day_i == 3:  # bought a new phone: new device, usual city, normal hour
                dev = f"MOBILE-NEW-{u}"
            login(t, u, ip, city, dev, fail_first=rng.random() < 0.03)
            session_points = [t]
            if rng.random() < 0.3 or forced:  # second login mid-shift
                if forced:
                    t2 = day + timedelta(days=1, hours=2, minutes=rng.randint(5, 20), seconds=rng.randint(0, 59))
                elif info["shift"] == "night":
                    t2 = day + timedelta(days=1, hours=rng.randint(0, 4), minutes=rng.randint(0, 59))
                else:
                    t2 = day + timedelta(hours=rng.randint(12, 15), minutes=rng.randint(0, 59))
                login(t2, u, ip, city, devices[u][rng.randrange(len(devices[u]))] if not forced else devices[u][0])
                session_points.append(t2)
            # browsing noise
            for _ in range(rng.randint(0, 4)):
                bt = start + timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))
                proxy.append((ts(bt), u, rng.choice(BENIGN_URLS), "visit"))
            # EHR work for clinical staff
            if info["role"] in CLINICAL:
                n = rng.randint(2, 8) + (2 if forced else 0)
                for k in range(n):
                    if forced and k >= n - 3:  # the demo doctor opens files right after the 02:xx login
                        at = session_points[-1] + timedelta(minutes=rng.randint(1, 25))
                    else:
                        at = t + timedelta(seconds=rng.randint(60, int((end - t).total_seconds()) - 60))
                    act = "export" if (info["role"] == "doctor" and rng.random() < 0.03) else "view"
                    ehr.append((ts(at), u, rng.choice(all_pids), act))

    # ---- attack: night after the campaign, ~02:00, from another city on a new device
    accessed = set()
    attack_start = DAYS[4] + timedelta(hours=2, minutes=rng.randint(0, 10))
    attack_info = []
    t = attack_start
    for u in abused:
        login(t, u, ATTACKER_IP, ABUSE_CITY, ATTACKER_DEVICE, fail_first=True)
        attack_info.append({"user_id": u, "login": ts(t)})
        at = t
        k = rng.randint(10, 20)
        chosen = rng.sample(pids_by_sens["high"], int(k * 0.6)) + \
            rng.sample(pids_by_sens["medium"] + pids_by_sens["low"], k - int(k * 0.6))
        rng.shuffle(chosen)
        for i, p in enumerate(chosen):
            at += timedelta(seconds=rng.randint(30, 150))
            ehr.append((ts(at), u, p, "view"))
            accessed.add(p)
            if i % 4 == 0:
                ehr.append((ts(at + timedelta(seconds=rng.randint(5, 20))), u, p, "export"))
        t = at + timedelta(minutes=rng.randint(3, 8))

    def write(path, header, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(rows, key=lambda r: (r[0], r[1:]))
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        return len(rows)

    counts = {
        "mail_events": write(MAIL_EVENTS, ["timestamp", "email_id", "user_id", "event"], mail),
        "proxy": write(PROXY, ["timestamp", "user_id", "url", "action"], proxy),
        "auth": write(AUTH, ["timestamp", "user_id", "ip", "city", "device", "result"], auth),
        "ehr_access": write(EHR, ["timestamp", "user_id", "patient_id", "action"], ehr),
    }
    patient_zero = min(pw_t, key=pw_t.get)
    gt = {
        "campaign_email_ids": sorted(e["email_id"] for e in campaign),
        "clicked_users": sorted(clickers),
        "password_users": sorted(password),
        "abused_users": sorted(abused),
        "accessed_patients": sorted(accessed),
        "patient_zero": patient_zero,
    }
    first_report = min(report_t, key=report_t.get)
    meta = {
        "data_dir": rel(DATA_DIR),
        "reported_email_id": camp_by_user[first_report]["email_id"],
        "first_reporter": first_report, "first_report_time": ts(report_t[first_report]),
        "demo_night_doctor": demo_doc,
        "demo_night_doctor_name": users[demo_doc]["name"] if demo_doc else None,
        "attacker_ip": ATTACKER_IP, "attacker_city": ABUSE_CITY, "attacker_device": ATTACKER_DEVICE,
        "attack_logins": attack_info, "travelers": travelers, "new_phone_users": new_phone,
        "log_rows": counts,
    }
    return gt, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget-minutes", type=float, default=25)
    ap.add_argument("--n-normal", type=int, default=1000)
    ap.add_argument("--n-campaign", type=int, default=300)
    ap.add_argument("--no-llm", action="store_true",
                    help="never call Ollama: cached rewordings, templates for the rest (cache is not modified)")
    ap.add_argument("--seed", type=int, default=SEED, help="simulation seed (who receives, clicks, is abused...)")
    ap.add_argument("--answers", help="write ground truth + scenario facts to this ONE file (no ground_truth.json / sim_meta.json)")
    ap.add_argument("--quiet", action="store_true", help="print counts only, never ids (for secret scenarios)")
    args = ap.parse_args()

    print(f"inputs from {DATA_DIR}")
    staff, patients = pd.read_csv(STAFF_CSV), pd.read_csv(PATIENTS_CSV)
    rng = random.Random(args.seed)
    campaign, normal, tricky = build_mailbox(args, staff, rng)
    mailbox = sorted(campaign + normal + tricky, key=lambda e: (e["timestamp"], e["email_id"]))
    save_jsonl(MAILBOX, mailbox)
    gt, meta = simulate_logs(campaign, normal, tricky, staff, patients, random.Random(args.seed + 1))
    meta["sim_seed"] = args.seed
    if args.answers:
        save_json(ROOT / args.answers, {"ground_truth": gt, "scenario": meta})
    else:
        save_json(GROUND_TRUTH, gt)
        save_json(GENERATED_DIR / "sim_meta.json", meta)
    if args.quiet:
        print(f"mailbox: {len(campaign)} campaign, {len(normal)} normal, {len(tricky)} tricky; logs: {meta['log_rows']}; "
              f"counts: { {k: len(v) for k, v in gt.items() if isinstance(v, list)} }")
        return
    print(f"mailbox: {len(campaign)} campaign, {len(normal)} normal, {len(tricky)} tricky -> {rel(MAILBOX)}")
    print("logs:", meta["log_rows"])
    print({k: (len(v) if isinstance(v, list) else v) for k, v in gt.items()})
    print(f"reported email: {meta['reported_email_id']} by {meta['first_reporter']} at {meta['first_report_time']}")
    print(f"demo night-shift doctor: {meta['demo_night_doctor']} ({meta['demo_night_doctor_name']})")


if __name__ == "__main__":
    main()
