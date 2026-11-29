"""Step 3a: who received / clicked / gave their password, with a risk level and cited evidence.

status (highest reached): received < clicked < password < abused
  clicked  = 'clicked' in mail_events on a campaign email, or a proxy visit to a campaign domain
  password = proxy form_submit on a campaign domain
  abused   = set by forensics (anomalous login after the password was given)
risk: received=low, clicked=medium, password=high, abused=very high;
      clinical staff (EHR access) who clicked or gave a password go up one level.
"""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlparse

from common import (CLINICAL_ROLES, MAIL_EVENTS, MAILBOX, PROXY, RISKS, STATUSES, cite_row, hhmm, load_jsonl,
                    load_log, load_staff)

INTERNAL = "ibnsina-clinic.example"


def _host(u: str) -> str:
    return urlparse(u).netloc.lower()


def campaign_domains(campaign_ids) -> set[str]:
    ids = set(campaign_ids)
    return {_host(u) for e in load_jsonl(MAILBOX) if e["email_id"] in ids for u in e.get("urls") or []
            if _host(u) and not _host(u).endswith(INTERNAL)}


@lru_cache(maxsize=4)
def _facts(campaign_key: tuple) -> dict:
    ids = set(campaign_key)
    me = load_log(MAIL_EVENTS)
    me = me[me.email_id.isin(ids)]
    px = load_log(PROXY)
    doms = campaign_domains(ids)
    px = px[px.url.map(_host).isin(doms)]
    facts: dict[str, dict] = {}
    for r in me.itertuples():
        f = facts.setdefault(r.user_id, {"user_id": r.user_id, "email_id": r.email_id, "events": []})
        f["events"].append(("mail", r.event, r.timestamp, r.row, r.email_id))
    for r in px.itertuples():
        f = facts.setdefault(r.user_id, {"user_id": r.user_id, "email_id": None, "events": []})
        f["events"].append(("proxy", r.action, r.timestamp, r.row, _host(r.url)))
    for f in facts.values():
        f["events"].sort(key=lambda e: e[2])
        kinds = {(src, ev) for src, ev, *_ in f["events"]}
        f["status"] = ("password" if ("proxy", "form_submit") in kinds else
                       "clicked" if ("mail", "clicked") in kinds or ("proxy", "visit") in kinds else "received")
        sub = [e for e in f["events"] if e[:2] == ("proxy", "form_submit")]
        f["password_time"] = sub[0][2] if sub else None
        f["reported"] = any(e[:2] == ("mail", "reported") for e in f["events"])
    return facts


def exposure_facts(campaign_ids) -> dict:
    return _facts(tuple(sorted(campaign_ids)))


def password_users(campaign_ids) -> dict[str, str]:
    """{user_id: first form_submit timestamp} for users who gave their password on the fake site."""
    return {u: f["password_time"] for u, f in exposure_facts(campaign_ids).items() if f["password_time"]}


def _evidence(f: dict) -> list[str]:
    out = []
    label = {"delivered": "a reçu", "opened": "a ouvert", "clicked": "a cliqué sur le lien de", "reported": "a signalé"}
    for src, ev, ts, row, what in f["events"]:
        if src == "mail":
            out.append(f"{label.get(ev, ev)} {what} à {hhmm(ts)} le {ts[:10]} [{cite_row('mail_events.csv', row)}]")
        elif ev == "visit":
            out.append(f"a visité {what} à {hhmm(ts)} [{cite_row('proxy.csv', row)}]")
        else:
            out.append(f"a saisi son mot de passe dans le formulaire de {what} à {hhmm(ts)} "
                       f"[{cite_row('proxy.csv', row)}]")
    return out


def _risk(status: str, role: str) -> str:
    base = {"received": 0, "clicked": 1, "password": 2, "abused": 3}[status]
    if status in ("clicked", "password") and role in CLINICAL_ROLES:
        base += 1
    return RISKS[min(base, 3)]


def user_status(campaign_ids, abused: dict | None = None) -> list[dict]:
    """Handshake 'users' list for every campaign recipient, most at-risk first.
    abused: {user_id: [evidence strings]} from forensics.abused_accounts()."""
    abused = abused or {}
    staff = load_staff().set_index("user_id")
    users = []
    for u, f in exposure_facts(campaign_ids).items():
        status = "abused" if u in abused else f["status"]
        role = staff.at[u, "role"] if u in staff.index else "unknown"
        users.append({"user_id": u, "name": staff.at[u, "name"] if u in staff.index else u, "role": role,
                      "status": status, "risk": _risk(status, role),
                      "evidence": _evidence(f) + list(abused.get(u, []))})
    users.sort(key=lambda x: (-RISKS.index(x["risk"]), -STATUSES.index(x["status"]), x["user_id"]))
    return users


def summary(users: list[dict]) -> dict:
    c = {s: 0 for s in STATUSES}
    for u in users:
        c[u["status"]] += 1
    # cumulative: everyone abused also gave a password and clicked
    return {"received": len(users), "clicked": c["clicked"] + c["password"] + c["abused"],
            "password": c["password"] + c["abused"], "abused": c["abused"]}
