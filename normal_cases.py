"""output/normal_cases.json: what the tool did NOT flag, and why (the "don't cry wolf" view for the UI).

Written by run_all.py and agents.py from the same investigation state, no LLM, so both give the same content.
- night_logins: every login of the attack night between 00:00 and 05:00, with its anomaly score and a verdict.
- near_miss_emails: the 3 non-campaign emails closest to the reported one (find_campaign signals).
Read-only use of forensics / hunter results; nothing here changes their logic.
"""
from __future__ import annotations

import forensics
from common import OUTPUT_DIR, load_staff, save_json

NORMAL_CASES = OUTPUT_DIR / "normal_cases.json"
DEFAULT_NIGHT = "2026-11-27"
NORMAL = "Normal : horaire de nuit habituel, ville et appareil connus"


def _verdict(r) -> str:
    if r.flagged:
        return "Suspect : " + ", ".join(r.reasons)
    if r.off_shift or r.new_city or r.new_device or r.reasons:
        # safeguard: never claim "known city and device" when it isn't true (does not happen in the current data)
        return "Non signalé : " + ", ".join(r.reasons) + " (pas assez inhabituel pour être signalé)"
    return NORMAL


def build(state: dict) -> dict:
    abused = state["abused"]
    # the attack night (date of the first abusive login); 2026-11-27 when no account was abused
    night = min((i["first_login"] for i in abused.values()), default=DEFAULT_NIGHT + "T00:00:00")[:10]
    a = forensics.login_anomalies()
    n = a[(a.timestamp >= f"{night}T00:00") & (a.timestamp < f"{night}T05:00")].sort_values(["timestamp", "row"])
    staff = load_staff().set_index("user_id")
    attack_rows = {row for i in abused.values() for row in i["logins"]}
    logins = []
    for r in n.itertuples():
        info = staff.loc[r.user_id] if r.user_id in staff.index else {}
        logins.append({
            "time": r.timestamp, "user_id": r.user_id, "name": info.get("name", ""), "role": info.get("role", ""),
            "shift": info.get("shift", ""), "city": r.city, "device": r.device, "result": r.result,
            "anomaly_score": round(float(r.score), 4), "if_outlier": bool(r.if_outlier),
            "reasons": list(r.reasons), "flagged": bool(r.flagged), "verdict": _verdict(r),
            "evidence": f"auth.csv#{r.row}",
        })
    flagged = [x for x in logins if x["flagged"]]
    near = []
    sig = state["campaign"].get("signals", {})
    subjects = {}
    if sig.get("near_misses"):
        import hunter
        subjects = {e["email_id"]: e["subject"] for e in hunter.mailbox()[0]}
    for m in sig.get("near_misses", [])[:3]:
        near.append({"email_id": m["email_id"], "subject": subjects.get(m["email_id"], ""),
                     "similarity": m["similarity"], "phish_score": m["phish_score"], "verdict": "Pas dans la campagne"})
    return {
        "night_logins": logins,
        "summary": {"night_logins": len(logins), "flagged": len(flagged),
                    "innocent_flagged": sum(int(x["evidence"].split("#")[1]) not in attack_rows for x in flagged)},
        "near_miss_emails": near,
    }


def write(state: dict) -> dict:
    d = build(state)
    save_json(NORMAL_CASES, d)
    return d
