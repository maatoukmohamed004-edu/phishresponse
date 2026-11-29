"""Plain (non-LLM) containment proposals, template reports and the citation gate.

Containment only PROPOSES actions: nothing in this project executes them.
Reports: every sentence carries at least one citation ([C071], [auth.csv#3183]); check_citations()
drops sentences whose citations are missing or don't resolve to a real email id / log row.
"""
from __future__ import annotations

import re

from common import AUTH, EHR, MAIL_EVENTS, MAILBOX, PROXY, REF_RE, extract_refs, hhmm, load_jsonl

# sentence boundary: . ! ? then a space then a capital (incl. French accented À É Ç...), Arabic letter, digit, quote
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ\u0600-\u06FF0-9\"'«(])")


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
    depth = 0  # brackets must be balanced and never nested: "[a, [b]]" is a malformed citation
    for ch in s:
        depth += (ch == "[") - (ch == "]")
        if depth < 0 or depth > 1:
            return False
    if depth != 0:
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
def _event(state, kind):
    return next((e for e in state["timeline"] if e.get("kind") == kind), None)


def propose_actions(state: dict) -> list[dict]:
    camp, abused, s = state["campaign"], state["abused"], state["summary"]
    rep = state["reported_email_id"]
    fd = _event(state, "first_delivery")
    first_deliv = fd["evidence"] if fd else rep
    acts = []

    def add(title, why):
        acts.append({"id": f"A{len(acts) + 1}", "priority": len(acts) + 1, "title": title, "why": why})

    if abused:
        users = ", ".join(sorted(abused))
        add(f"Désactiver les comptes {users} et révoquer toutes leurs sessions actives",
            f"Connexions de nuit depuis {', '.join(sorted({i['city'] for i in abused.values()}))} sur un appareil inconnu, "
            f"après saisie du mot de passe sur le faux site {_c(*_abuse_refs(state)[:4])}")
        ips = sorted({i["ip"] for i in abused.values()})
        add(f"Bloquer l'adresse IP de l'attaquant {', '.join(ips)} sur le pare-feu et le VPN",
            f"Origine des connexions frauduleuses {_c(*_abuse_refs(state)[:2])}")
    if s["password"]:
        add(f"Réinitialiser les mots de passe des {s['password']} utilisateurs qui les ont saisis et leur imposer la MFA",
            f"Identifiants saisis sur la fausse page CNAM {_c(*_pw_refs(state)[:3])}")
    add(f"Supprimer les {camp['size']} e-mails de la campagne de toutes les boîtes de réception",
        f"Même campagne que l'e-mail signalé, envoyée entre {camp['first_seen'][11:16]} et {camp['last_seen'][11:16]} "
        f"{_c(rep, *extract_refs(first_deliv))}")
    doms = sorted(state["campaign_domains"])
    if doms:
        add(f"Bloquer {', '.join(doms)} sur le proxy web et le DNS",
            f"Page de phishing utilisée par la campagne {_c(*_pw_refs(state)[:1])}")
    if state["patients_raw"]:
        n = len({p["patient_id"] for p in state["patients_raw"]})
        add(f"Conserver les journaux du DPI et des connexions, et examiner les {n} dossiers patients ouverts par les comptes compromis",
            f"Preuves pour l'enquête et pour la notification {_c(*_ehr_refs(state))}")
        add("Préparer la notification à l'INPDP et aux patients concernés (décision de la Direction et du DPO)",
            f"Les données de santé de {n} patients ont été consultées sans autorisation {_c(*_ehr_refs(state, 2))}")
    if s["clicked"]:
        add(f"Contacter les {s['clicked']} utilisateurs qui ont cliqué et prévenir tout le personnel des faux e-mails CNAM",
            f"Clics enregistrés sur le lien de la campagne {_c(_first_ref(next((u['evidence'] for u in state['users'] if u['status'] == 'clicked'), []), 'mail_events.csv'), rep)}")
    return acts


# ---------------------------------------------------------------- template reports (fallback for Communicator)
def draft_reports(state: dict) -> dict[str, str]:
    camp, s, abused = state["campaign"], state["summary"], state["abused"]
    rep = state["reported_email_id"]
    day = camp["first_seen"][:10]
    pz = _event(state, "patient_zero")
    abuse = _abuse_refs(state)
    ehr = _ehr_refs(state)
    n_pat = len({p["patient_id"] for p in state["patients_raw"]})
    n_high = len({p["patient_id"] for p in state["patients_raw"] if p["sensitivity"] == "high"})
    n_exp = len({p["patient_id"] for p in state["patients_raw"] if "export" in p["actions"]})
    cities = ", ".join(sorted({i["city"] for i in abused.values()})) or "un lieu inconnu"
    first_login = min((i["first_login"] for i in abused.values()), default=None)
    ex = camp["examples"]

    director = [
        f"Le {day}, entre {hhmm(camp['first_seen'])} et {hhmm(camp['last_seen'])}, {camp['size']} faux e-mails CNAM, "
        f"tous rédigés différemment, ont été reçus par notre personnel {_c(*[e['email_id'] for e in ex])}.",
        f"{s['clicked']} personnes ont cliqué sur le lien et {s['password']} ont saisi leur mot de passe sur le faux site "
        f"{_c(*_pw_refs(state)[:3])}.",
    ]
    if abused:
        director.append(f"{len(abused)} de ces comptes ({', '.join(sorted(abused))}) ont ensuite été utilisés vers "
                        f"{hhmm(first_login)} depuis {cities} pour ouvrir {n_pat} dossiers patients, dont {n_high} très sensibles "
                        f"{_c(*(abuse[:2] + ehr[:1]))}.")
    first_rep = _event(state, "first_report")
    if first_rep:
        director.append(f"Un membre du personnel ({first_rep['user']}) l'a signalé à l'informatique à {hhmm(first_rep['time'])}, "
                        f"ce qui a déclenché cette enquête {_c(rep, *extract_refs(first_rep['evidence']))}.")
    director.append(f"Les mesures de confinement proposées figurent ci-dessous et aucune n'a encore été exécutée {_c(rep)}.")

    staff = [
        f"Un faux e-mail se faisant passer pour la CNAM a demandé au personnel de confirmer son compte sur un faux site {_c(rep)}.",
        f"Les messages sont tous rédigés différemment, par exemple « {ex[0]['subject']} » et « {ex[-1]['subject']} » "
        f"{_c(ex[0]['email_id'], ex[-1]['email_id'])}.",
        f"Si vous avez cliqué sur le lien ou saisi votre mot de passe, prévenez l'informatique aujourd'hui ; les {s['password']} "
        f"mots de passe concernés sont en cours de réinitialisation {_c(*_pw_refs(state)[:2])}.",
        f"La CNAM ne demande jamais votre mot de passe de la clinique par e-mail, et vous pouvez signaler un message suspect "
        f"avec le bouton Signaler, comme l'a fait un collègue {_c(rep)}.",
    ]

    if abused:
        patients = [
            f"Dans la nuit du {first_login[:10]}, une personne extérieure à la clinique a utilisé un compte du personnel volé "
            f"pour consulter des dossiers patients {_c(*(abuse[:1] + ehr[:1]))}.",
            f"Votre dossier fait partie des {n_pat} dossiers ouverts pendant cette session {_c(*ehr[:2])}.",
            f"Le compte a été utilisé après qu'un faux e-mail de la CNAM a piégé un membre du personnel, qui a donné son mot "
            f"de passe {_c(*_pw_refs(state)[:1])}.",
            f"Nous avons proposé le blocage des comptes concernés et nous vérifions précisément quelles informations ont été vues "
            f"{_c(*abuse[:1])}.",
        ]
    else:
        patients = [f"Aucun dossier patient n'a été consulté par les comptes compromis {_c(rep)}."]

    agency = [
        f"La Clinique Ibn Sina (Tunis) notifie une violation de données personnelles à la suite d'une campagne de phishing "
        f"le {day} {_c(rep)}.",
        f"{camp['size']} faux e-mails CNAM ont été livrés entre {hhmm(camp['first_seen'])} et {hhmm(camp['last_seen'])} "
        f"{_c(*[e['email_id'] for e in ex[:2]])}.",
        f"{s['password']} identifiants du personnel ont été capturés" + (f", le premier à {hhmm(pz['time'])}" if pz else "") +
        f" {_c(*_pw_refs(state)[:2])}.",
    ]
    if abused:
        agency += [
            f"{len(abused)} comptes ont été utilisés depuis {cities} à partir de {hhmm(first_login)} le {first_login[:10]} "
            f"{_c(*abuse[:2])}.",
            f"Les dossiers médicaux de {n_pat} patients ont été consultés (dont {n_high} de sensibilité élevée) et {n_exp} "
            f"ont été exportés {_c(*ehr)}.",
            f"Des mesures de confinement (suspension des comptes, réinitialisation des mots de passe, suppression des e-mails, "
            f"blocage du domaine) ont été proposées à la direction de la clinique {_c(*abuse[:1])}.",
        ]
    return {"director": " ".join(director), "staff": " ".join(staff),
            "patients": " ".join(patients), "agency": " ".join(agency)}
