"""Plain end-to-end pipeline (no LLM): logs -> output/incident.json. The safety net for the demo.

uv run python run_all.py [--email C071]

It never scores the real exam (that is `hunter.py --exam`, once, at the freeze).
"""
from __future__ import annotations

import argparse
import sys
import time

import exposure
import forensics
import hunter
import normal_cases
import response
from common import (GENERATED_DIR, GROUND_TRUTH, INCIDENT, rel, MAIL_EVENTS, ROOT, load_json, load_log, save_json,
                    validate_incident)


def first_reported_email() -> str:
    me = load_log(MAIL_EVENTS)
    r = me[me.event == "reported"].sort_values(["dt", "row"])
    if r.empty:
        raise SystemExit("no 'reported' event in mail_events.csv: pass --email")
    return r.iloc[0].email_id


def investigate(reported_email_id: str | None = None) -> dict:
    """Run every plain step and return the full investigation state (superset of incident.json)."""
    rep = reported_email_id or first_reported_email()
    campaign = hunter.find_campaign(rep)
    ids = campaign["email_ids"]
    facts = exposure.exposure_facts(ids)
    pw = exposure.password_users(ids)
    abused = forensics.abused_accounts(pw)
    pe = forensics.patient_evidence(abused)
    users = exposure.user_status(ids, {u: info["evidence"] + pe.get(u, []) for u, info in abused.items()})
    patients_raw = forensics.patients_accessed(abused)
    state = {
        "reported_email_id": rep, "campaign": campaign, "campaign_domains": exposure.campaign_domains(ids),
        "facts": facts, "abused": abused, "users": users, "summary": exposure.summary(users),
        "patients_raw": patients_raw, "timeline": forensics.timeline(campaign, facts, abused),
    }
    state["actions"] = response.propose_actions(state)
    state["reports"] = response.draft_reports(state)
    return state


def to_incident(state: dict) -> dict:
    """Exactly the handshake shape from CLAUDE.md."""
    c = state["campaign"]
    return validate_incident({
        "reported_email_id": state["reported_email_id"],
        "campaign": {k: c[k] for k in ("size", "first_seen", "last_seen", "email_ids", "examples")},
        "users": state["users"],
        "timeline": [{k: t[k] for k in ("time", "event", "evidence")} for t in state["timeline"]],
        "patients_accessed": [{k: p[k] for k in ("patient_id", "sensitivity", "by_user", "time")}
                              for p in state["patients_raw"]],
        "actions": state["actions"],
        "reports": state["reports"],
    })


def check_against_truth(state: dict) -> bool:
    """Self-check vs data/ground_truth.json (synthetic train data, not the exam)."""
    if not GROUND_TRUTH.exists():
        return True
    gt = load_json(GROUND_TRUTH)
    got = {
        "campaign_email_ids": set(state["campaign"]["email_ids"]),
        "clicked_users": {u["user_id"] for u in state["users"] if u["status"] != "received"},
        "password_users": {u["user_id"] for u in state["users"] if u["status"] in ("password", "abused")},
        "abused_users": set(state["abused"]),
        "accessed_patients": {p["patient_id"] for p in state["patients_raw"]},
    }
    pz = next((e["user"] for e in state["timeline"] if e.get("kind") == "patient_zero"), None)
    ok = True
    for k, v in got.items():
        t = set(gt[k])
        match = v == t
        ok &= match
        print(f"  {'OK ' if match else 'BAD'} {k}: found {len(v)}, truth {len(t)}"
              + ("" if match else f" (missing {sorted(t - v)[:5]}, extra {sorted(v - t)[:5]})"))
    print(f"  {'OK ' if pz == gt['patient_zero'] else 'BAD'} patient_zero: {pz} (truth {gt['patient_zero']})")
    ok &= pz == gt["patient_zero"]
    meta_p = GENERATED_DIR / "sim_meta.json"
    if meta_p.exists():
        doc = load_json(meta_p)["demo_night_doctor"]
        a = forensics.login_anomalies()
        night = a[(a.user_id == doc) & (a.dt.dt.hour < 6)]
        clean = not night.flagged.any()
        ok &= clean
        print(f"  {'OK ' if clean else 'BAD'} night-shift doctor {doc}: {len(night)} logins at 00-06h, "
              f"{int(night.flagged.sum())} flagged (scores {night.score.round(3).tolist()})")
    flagged = forensics.flagged_logins()
    print(f"  flagged logins: {len(flagged)} -> {sorted(set(flagged.user_id))}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", help="reported email_id (default: first 'reported' event in mail_events.csv)")
    args = ap.parse_args()
    t0 = time.time()
    state = investigate(args.email)
    incident = to_incident(state)
    rejected = {k: response.check_citations(v)[1] for k, v in incident["reports"].items()}
    save_json(INCIDENT, incident)
    normal_cases.write(state)  # output/normal_cases.json (no LLM)
    s = state["summary"]
    print(f"incident for {state['reported_email_id']}: campaign {state['campaign']['size']}, "
          f"received {s['received']}, clicked {s['clicked']}, password {s['password']}, abused {s['abused']}, "
          f"patients {len(incident['patients_accessed'])}, timeline {len(incident['timeline'])}, "
          f"actions {len(incident['actions'])} -> {rel(INCIDENT)} ({time.time() - t0:.1f}s)")
    bad = {k: v for k, v in rejected.items() if v}
    if bad:
        print("  ! uncited/unresolvable sentences in template reports:", bad)
    ok = check_against_truth(state)
    sys.exit(0 if ok and not bad else 1)


if __name__ == "__main__":
    main()
