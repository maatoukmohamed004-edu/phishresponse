"""Plain (non-LLM) containment proposals, template reports and the citation gate.

Containment only PROPOSES actions: nothing in this project executes them.
Reports: every sentence carries at least one citation ([C071], [auth.csv#3183]); check_citations()
drops sentences whose citations are missing or don't resolve to a real email id / log row.
"""
from __future__ import annotations

import re

from common import AUTH, EHR, MAIL_EVENTS, MAILBOX, PROXY, REF_RE, extract_refs, hhmm, load_jsonl

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z؀-ۿ0-9\"'«(])")


# ---------------------------------------------------------------- citation gate
def known_refs() -> tuple[set[str], dict[str, int]]:
    ids = {e["email_id"] for e in load_jsonl(MAILBOX)}
    rows = {}
    for p in (MAIL_EVENTS, PROXY, AUTH, EHR):
        with open(p, encoding="utf-8") as f:
            rows[p.name] = sum(1 for _ in f) - 1
    return ids, rows


def ref_exists(ref: str, ids: set[str], rows: dict[str, int]) -> bool:
    if not REF_RE.match(ref):
        return False
    if "#" in ref:
        name, n = ref.split("#")
        return name in rows and 1 <= int(n) <= rows[name]
    return ref in ids


NUM_RE = re.compile(r"(?<![\w#.])\d+(?:[.,]\d+)?(?![\w])")
BRACKET = re.compile(r"\[([^\[\]]+)\]")


def numbers_in(text: str) -> set[str]:
    """Numbers outside citations, normalized ('09' == '9'). Ids like U024 / C071 are not numbers."""
    text = re.sub(r"(\d)T(\d)", r"\1 \2", text)  # ISO timestamps: 2026-11-26T09:12 -> 2026-11-26 09:12
    return {str(int(float(n.replace(",", ".")))) if n.replace(",", ".").replace(".", "", 1).isdigit() else n
            for n in NUM_RE.findall(BRACKET.sub(" ", text))}


def sentence_ok(s: str, ids, rows, allowed_numbers: set[str] | None = None) -> bool:
    brackets = BRACKET.findall(s)
    if not brackets:
        return False
    for inner in brackets:  # EVERY token of every bracket must be a real email id / log row
        if not all(ref_exists(t.strip(), ids, rows) for t in inner.split(",")):
            return False
    if len(re.findall(r"\w+", BRACKET.sub(" ", s))) < 4:  # a bare citation is not a sentence
        return False
    if allowed_numbers is not None and not numbers_in(s) <= allowed_numbers:
        return False  # a number the agent was never given = invented
    return True


def check_citations(text: str, known=None, source: str | None = None) -> tuple[str, list[str]]:
    """Keep only sentences whose citations all resolve (and, if `source` is given, whose numbers all appear
    in it). Returns (kept_text, rejected_sentences)."""
    ids, rows = known or known_refs()
    allowed = numbers_in(source) if source is not None else None
    # citations written after the full stop belong to that sentence: "x [a]. [b]" -> "x [a, b]." ; "x. [b]" -> "x [b]."
    text = re.sub(r"\]\.\s*\[([^\[\]]+)\]", r", \1].", text)
    text = re.sub(r"(?<=[^\]\s])\.\s+\[([^\[\]]+)\](?=\s|$)", r" [\1].", text)
    kept, rejected = [], []
    for para in text.split("\n"):
        out = []
        for s in SENT_SPLIT.split(para.strip()):
            if not s:
                continue
            if sentence_ok(s, ids, rows, allowed):
                out.append(s)
            else:
                rejected.append(s)
        kept.append(" ".join(out))
    return "\n".join(p for p in kept if p).strip(), rejected


# ---------------------------------------------------------------- helpers over the investigation state
def _c(*refs) -> str:
    refs = [r for r in refs if r]
    return f"[{', '.join(refs)}]" if refs else ""


def _first_ref(evidence: list[str], prefix: str) -> str | None:
    for e in evidence:
        for r in extract_refs(e):
            if r.startswith(prefix):
                return r
    return None


def _pw_refs(state) -> list[str]:
    """proxy.csv rows of the form_submit (password) events, in time order."""
    subs = sorted((info["password_time"], next(e[3] for e in info["events"] if e[:2] == ("proxy", "form_submit")))
                  for info in state["facts"].values() if info.get("password_time"))
    return [f"proxy.csv#{row}" for _, row in subs]


def _abuse_refs(state) -> list[str]:
    return [f"auth.csv#{row}" for row in sorted(r for info in state["abused"].values() for r in info["logins"])]


def _ehr_refs(state, n=3) -> list[str]:
    rows = sorted(r for p in state["patients_raw"] for r in p["rows"])
    return [f"ehr_access.csv#{r}" for r in (rows[:1] + rows[-1:] if len(rows) > 1 else rows)][:n]


# ---------------------------------------------------------------- containment (proposals only)
def propose_actions(state: dict) -> list[dict]:
    camp, abused, s = state["campaign"], state["abused"], state["summary"]
    rep = state["reported_email_id"]
    first_deliv = next((e["evidence"] for e in state["timeline"] if e["event"].startswith("First campaign")), rep)
    acts = []

    def add(title, why):
        acts.append({"id": f"A{len(acts) + 1}", "priority": len(acts) + 1, "title": title, "why": why})

    if abused:
        users = ", ".join(sorted(abused))
        add(f"Disable accounts {users} and revoke all their active sessions",
            f"Logged in at night from {', '.join(sorted({i['city'] for i in abused.values()}))} on an unknown device "
            f"after giving their password to the fake site {_c(*_abuse_refs(state)[:4])}")
        ips = sorted({i["ip"] for i in abused.values()})
        add(f"Block attacker IP {', '.join(ips)} at the firewall and VPN", f"Source of the abusive logins {_c(*_abuse_refs(state)[:2])}")
    if s["password"]:
        add(f"Reset the passwords of the {s['password']} users who submitted credentials and enforce MFA for them",
            f"Credentials were typed into the fake CNAM page {_c(*_pw_refs(state)[:3])}")
    add(f"Purge the {camp['size']} campaign emails from every mailbox",
        f"Same campaign as the reported email, delivered {camp['first_seen'][11:16]}-{camp['last_seen'][11:16]} "
        f"{_c(rep, *extract_refs(first_deliv))}")
    doms = sorted(state["campaign_domains"])
    if doms:
        add(f"Block {', '.join(doms)} at the web proxy and DNS",
            f"Phishing landing page used by the campaign {_c(*_pw_refs(state)[:1])}")
    if state["patients_raw"]:
        n = len({p["patient_id"] for p in state["patients_raw"]})
        add(f"Preserve EHR and login logs and review the {n} patient files opened by the abused accounts",
            f"Evidence for the investigation and for notification {_c(*_ehr_refs(state))}")
        add("Prepare the notification to the INPDP and to the affected patients (Director + DPO decision)",
            f"Health data of {n} patients was accessed without authorisation {_c(*_ehr_refs(state, 2))}")
    if s["clicked"]:
        add(f"Contact the {s['clicked']} users who clicked; warn all staff about fake CNAM emails",
            f"Clicks recorded on the campaign link {_c(_first_ref(next((u['evidence'] for u in state['users'] if u['status'] == 'clicked'), []), 'mail_events.csv'), rep)}")
    return acts


# ---------------------------------------------------------------- template reports (fallback for Communicator)
def draft_reports(state: dict) -> dict[str, str]:
    camp, s, abused = state["campaign"], state["summary"], state["abused"]
    rep = state["reported_email_id"]
    day = camp["first_seen"][:10]
    pz = next((e for e in state["timeline"] if "patient zero" in e["event"]), None)
    abuse = _abuse_refs(state)
    ehr = _ehr_refs(state)
    n_pat = len({p["patient_id"] for p in state["patients_raw"]})
    n_high = len({p["patient_id"] for p in state["patients_raw"] if p["sensitivity"] == "high"})
    n_exp = len({p["patient_id"] for p in state["patients_raw"] if "export" in p["actions"]})
    cities = ", ".join(sorted({i["city"] for i in abused.values()})) or "an unknown location"
    first_login = min((i["first_login"] for i in abused.values()), default=None)
    ex = camp["examples"]

    director = [
        f"On {day} between {hhmm(camp['first_seen'])} and {hhmm(camp['last_seen'])}, {camp['size']} differently worded "
        f"fake CNAM emails reached our staff {_c(*[e['email_id'] for e in ex])}.",
        f"{s['clicked']} people clicked the link and {s['password']} typed their password on the fake site {_c(*_pw_refs(state)[:3])}.",
    ]
    if abused:
        director.append(f"{len(abused)} of these accounts ({', '.join(sorted(abused))}) were then used around "
                        f"{hhmm(first_login)} from {cities} to open {n_pat} patient files, {n_high} of them highly sensitive "
                        f"{_c(*(abuse[:2] + ehr[:1]))}.")
    first_rep = next((e for e in state["timeline"] if "reports the email" in e["event"]), None)
    if first_rep:
        director.append(f"A staff member ({first_rep['event'].split()[0]}) reported it to IT at {hhmm(first_rep['time'])}, "
                        f"which started this investigation {_c(rep, *extract_refs(first_rep['evidence']))}.")
    director.append(f"The proposed containment actions are listed below and none has been executed yet {_c(rep)}.")

    staff = [
        f"A fake email pretending to come from the CNAM asked staff to confirm their account on a fake website {_c(rep)}.",
        f"The messages are all worded differently, for example \"{ex[0]['subject']}\" and \"{ex[-1]['subject']}\" "
        f"{_c(ex[0]['email_id'], ex[-1]['email_id'])}.",
        f"If you clicked the link or typed your password, tell IT today; the {s['password']} affected passwords are being reset "
        f"{_c(*_pw_refs(state)[:2])}.",
        f"The CNAM never asks for your clinic password by email, and you can report suspicious messages with the Report button "
        f"as a colleague did {_c(rep)}.",
    ]

    patients = []
    if abused:
        patients = [
            f"On {first_login[:10]} at night, a person outside the clinic used a stolen staff account to view patient files "
            f"{_c(*(abuse[:1] + ehr[:1]))}.",
            f"Your file was among the {n_pat} files opened during that session {_c(*ehr[:2])}.",
            f"The account was used after a fake CNAM email tricked a staff member into giving their password {_c(*_pw_refs(state)[:1])}.",
            f"We have proposed blocking the accounts involved and are reviewing exactly which information was seen {_c(*abuse[:1])}.",
        ]
    else:
        patients = [f"No patient file was accessed by the compromised accounts {_c(rep)}."]

    agency = [
        f"Clinique Ibn Sina (Tunis) reports a personal data breach following a phishing campaign on {day} {_c(rep)}.",
        f"{camp['size']} fake CNAM emails were delivered between {hhmm(camp['first_seen'])} and {hhmm(camp['last_seen'])} "
        f"{_c(*[e['email_id'] for e in ex[:2]])}.",
        f"{s['password']} staff credentials were captured" + (f", first at {hhmm(pz['time'])}" if pz else "") +
        f" {_c(*_pw_refs(state)[:2])}.",
    ]
    if abused:
        agency += [
            f"{len(abused)} accounts were used from {cities} starting at {hhmm(first_login)} on {first_login[:10]} {_c(*abuse[:2])}.",
            f"Health records of {n_pat} patients were viewed ({n_high} of high sensitivity) and {n_exp} were exported "
            f"{_c(*ehr)}.",
            f"Containment measures (account suspension, password resets, email purge, domain blocking) have been proposed "
            f"to the clinic's management {_c(*abuse[:1])}.",
        ]
    return {"director": " ".join(director), "staff": " ".join(staff),
            "patients": " ".join(patients), "agency": " ".join(agency)}
