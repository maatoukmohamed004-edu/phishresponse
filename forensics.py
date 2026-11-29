"""Step 3b: login anomalies, abused accounts, patients accessed, incident timeline.

IsolationForest on every login with features
  hour_sin, hour_cos  - time of day
  new_city            - city never seen before in this user's successful logins (usual_city counts as seen)
  new_device          - device never seen before in this user's successful logins (the first
                        WARMUP successful logins of each user are the baseline)
  off_shift           - login outside the user's shift (day 06-19h, night 18-09h)
off_shift is what keeps a night-shift doctor at 02:00 from being flagged: the hour alone is unusual,
but it is their shift, from their city, on their device.
"""
from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from common import AUTH, EHR, MAIL_EVENTS, SEED, cite_row, hhmm, load_log, load_patients, load_staff

FEATURES = ["hour_sin", "hour_cos", "new_city", "new_device", "off_shift"]
SESSION_HOURS = 3
WARMUP = 3  # successful logins per user before a device can count as "new"  # EHR rows by an abused account up to 3 h after the anomalous login


def on_shift(hour: int, shift: str) -> bool:
    return (18 <= hour or hour < 9) if shift == "night" else (6 <= hour < 19)


@lru_cache(maxsize=1)
def login_features() -> pd.DataFrame:
    a = load_log(AUTH).sort_values(["dt", "row"])
    staff = load_staff().set_index("user_id")
    seen_city, seen_dev, n_ok = {}, {}, {}
    new_city, new_dev, off = [], [], []
    for r in a.itertuples():
        info = staff.loc[r.user_id] if r.user_id in staff.index else None
        cities = seen_city.setdefault(r.user_id, {info["usual_city"]} if info is not None else set())
        devs = seen_dev.setdefault(r.user_id, set())
        new_city.append(int(r.city not in cities))
        new_dev.append(int(n_ok.get(r.user_id, 0) >= WARMUP and r.device not in devs))
        off.append(int(info is not None and not on_shift(r.dt.hour, info["shift"])))
        if r.result == "success":  # only successful logins build the user's history
            cities.add(r.city)
            devs.add(r.device)
            n_ok[r.user_id] = n_ok.get(r.user_id, 0) + 1
    a["new_city"], a["new_device"], a["off_shift"] = new_city, new_dev, off
    h = a.dt.dt.hour + a.dt.dt.minute / 60
    a["hour_sin"], a["hour_cos"] = np.sin(2 * np.pi * h / 24), np.cos(2 * np.pi * h / 24)
    return a.sort_values("row").reset_index(drop=True)


def _reasons(r) -> list[str]:
    out = []
    if r.off_shift:
        out.append(f"hors horaire de travail ({hhmm(r.timestamp)})")
    if r.new_city:
        out.append(f"nouvelle ville {r.city}")
    if r.new_device:
        out.append(f"nouvel appareil {r.device}")
    if r.result == "failure":
        out.append("tentative échouée")
    return out


@lru_cache(maxsize=4)
def login_anomalies(contamination: float = 0.005) -> pd.DataFrame:
    """All logins with an anomaly score.
    flagged = IsolationForest outlier AND at least one concrete reason (off-shift / new city / new device):
    the model ranks, the reasons explain. A rare hour alone (e.g. a night nurse at 00:05) is never enough."""
    a = login_features().copy()
    X = a[FEATURES].to_numpy(dtype=float)
    iso = IsolationForest(n_estimators=300, contamination=contamination, random_state=SEED).fit(X)
    a["score"] = -iso.decision_function(X)  # higher = more anomalous
    a["if_outlier"] = iso.predict(X) == -1
    a["has_reason"] = (a.off_shift + a.new_city + a.new_device) > 0
    a["flagged"] = a.if_outlier & a.has_reason
    a["reasons"] = [_reasons(r) for r in a.itertuples()]
    return a


def flagged_logins() -> pd.DataFrame:
    a = login_anomalies()
    return a[a.flagged].sort_values("score", ascending=False)


def abused_accounts(password_times: dict[str, str]) -> dict[str, dict]:
    """Accounts with a flagged *successful* login after the user gave their password on the fake site.
    Returns {user_id: {"logins": [rows], "first_login": ts, "ip", "city", "device", "evidence": [str]}}."""
    a = login_anomalies()
    out = {}
    for u, pw_ts in password_times.items():
        f = a[(a.user_id == u) & a.flagged & (a.dt > pd.Timestamp(pw_ts))]
        ok = f[f.result == "success"]
        if ok.empty:
            continue
        first = ok.iloc[0]
        rows = f.row.tolist()
        same_ip = sorted(set(a[(a.ip == first.ip) & (a.user_id != u)].user_id))
        ev = [f"connexion {'échouée' if r.result == 'failure' else 'réussie'} à {hhmm(r.timestamp)} le {r.timestamp[:10]} "
              f"depuis {r.city} ({r.ip}, {r.device}) : {', '.join(r.reasons)} [{cite_row('auth.csv', r.row)}]"
              for r in f.itertuples()]
        if same_ip:
            ev.append(f"même adresse IP {first.ip} utilisée aussi sur le(s) compte(s) {', '.join(same_ip)} "
                      f"[{', '.join(cite_row('auth.csv', x) for x in a[(a.ip == first.ip) & (a.user_id != u)].row)}]")
        out[u] = {"logins": rows, "first_login": first.timestamp, "ip": first.ip, "city": first.city,
                  "device": first.device, "evidence": ev, "password_time": pw_ts}
    return out


def ehr_rows_of(abused: dict[str, dict]) -> pd.DataFrame:
    e = load_log(EHR)
    parts = []
    for u, info in abused.items():
        t0 = pd.Timestamp(info["first_login"]) - timedelta(minutes=5)
        parts.append(e[(e.user_id == u) & (e.dt >= t0) & (e.dt <= t0 + timedelta(hours=SESSION_HOURS))])
    return pd.concat(parts) if parts else e.iloc[:0]


def patients_accessed(abused: dict[str, dict]) -> list[dict]:
    """Handshake 'patients_accessed': one entry per (patient, user), first access time, high sensitivity first."""
    rows = ehr_rows_of(abused)
    sens = load_patients().set_index("patient_id")["sensitivity"].to_dict()
    out = []
    for (u, p), g in rows.groupby(["user_id", "patient_id"]):
        g = g.sort_values("dt")
        out.append({"patient_id": p, "sensitivity": sens.get(p, "unknown"), "by_user": u,
                    "time": g.iloc[0].timestamp, "actions": sorted(set(g.action)),
                    "rows": g.row.tolist()})
    order = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda x: (order.get(x["sensitivity"], 3), x["time"]))
    return out


def patient_evidence(abused: dict[str, dict]) -> dict[str, list[str]]:
    """Per abused user: what they did in the EHR (for the users[].evidence list)."""
    rows = ehr_rows_of(abused)
    ev = {}
    for u, g in rows.groupby("user_id"):
        g = g.sort_values("dt")
        views, exports = g[g.action == "view"], g[g.action == "export"]
        ev[u] = [f"a ouvert {views.patient_id.nunique()} dossiers patients entre {hhmm(g.iloc[0].timestamp)} et "
                 f"{hhmm(g.iloc[-1].timestamp)} [{cite_row('ehr_access.csv', g.iloc[0].row)}, "
                 f"{cite_row('ehr_access.csv', g.iloc[-1].row)}]"]
        if len(exports):
            ev[u].append(f"a exporté {exports.patient_id.nunique()} dossiers patients "
                         f"[{', '.join(cite_row('ehr_access.csv', r) for r in exports.row[:5])}]")
    return ev


def timeline(campaign: dict, facts: dict, abused: dict[str, dict]) -> list[dict]:
    """Handshake 'timeline': key events in time order, each with a citation.
    Internal keys 'kind' and 'user' are for code only; run_all.to_incident() strips them."""
    me = load_log(MAIL_EVENTS)
    camp = me[me.email_id.isin(set(campaign["email_ids"]))]
    ev = []

    def add(ts, event, evidence, kind, user=None):
        ev.append({"time": ts, "event": event, "evidence": evidence, "kind": kind, "user": user})

    d = camp[camp.event == "delivered"].sort_values("dt")
    if len(d):
        f, l = d.iloc[0], d.iloc[-1]
        add(f.timestamp, f"Premier e-mail de la campagne livré ({f.email_id} à {f.user_id})",
            f"{f.email_id} [{cite_row('mail_events.csv', f.row)}]", "first_delivery", f.user_id)
        add(l.timestamp, f"Dernier des {len(d)} e-mails de la campagne livré",
            f"{l.email_id} [{cite_row('mail_events.csv', l.row)}]", "last_delivery", l.user_id)
    c = camp[camp.event == "clicked"].sort_values("dt")
    if len(c):
        f = c.iloc[0]
        add(f.timestamp, f"Premier clic sur le faux lien ({f.user_id})",
            f"{f.email_id} [{cite_row('mail_events.csv', f.row)}]", "first_click", f.user_id)
    subs = sorted((info["password_time"], u) for u, info in facts.items() if info.get("password_time"))
    for i, (ts, u) in enumerate(subs):
        row = next(e[3] for e in facts[u]["events"] if e[:2] == ("proxy", "form_submit"))
        add(ts, f"{u} a saisi son mot de passe sur le faux site" + (" (patient zéro)" if i == 0 else ""),
            f"[{cite_row('proxy.csv', row)}]", "patient_zero" if i == 0 else "password", u)
    r = camp[camp.event == "reported"].sort_values("dt")
    if len(r):
        f = r.iloc[0]
        add(f.timestamp, f"{f.user_id} signale l'e-mail à l'informatique ({len(r)} signalements au total)",
            f"{f.email_id} [{cite_row('mail_events.csv', f.row)}]", "first_report", f.user_id)
    auth = login_anomalies().set_index("row")
    ehr = ehr_rows_of(abused)
    for u, info in abused.items():
        for row in info["logins"]:
            x = auth.loc[row]
            add(x.timestamp, f"Connexion {'échouée' if x.result == 'failure' else 'réussie'} au compte {u} depuis "
                f"{x.city} sur {x.device} ({', '.join(x.reasons)})", f"[{cite_row('auth.csv', row)}]",
                "abuse_login", u)
        g = ehr[ehr.user_id == u].sort_values("dt")
        if len(g):
            add(g.iloc[0].timestamp, f"Le compte {u} commence à ouvrir des dossiers patients "
                f"({g.patient_id.nunique()} patients)", f"[{cite_row('ehr_access.csv', g.iloc[0].row)}]", "ehr_access", u)
            x = g[g.action == "export"]
            if len(x):
                add(x.iloc[0].timestamp, f"Le compte {u} exporte des dossiers patients ({x.patient_id.nunique()} exports)",
                    f"[{cite_row('ehr_access.csv', x.iloc[0].row)}]", "ehr_export", u)
    ev.sort(key=lambda e: e["time"])
    return ev
