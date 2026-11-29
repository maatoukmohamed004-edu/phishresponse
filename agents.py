"""Step 4: LLM agents (Ollama qwen2.5:7b tool calling) on top of the plain functions.

Commander runs a FIXED order: Hunter -> Exposure -> Forensics -> Containment -> Communicator.
Each agent: the LLM chooses the tool arguments, the plain Python function does the work, the LLM
narrates the result for the IT person. The Commander checks every choice/result against the plain
pipeline; on error, timeout, invalid arguments or an inconsistent result it falls back to the plain
function (fallback=true in output/agent_trace.jsonl).

Containment only PROPOSES actions: no tool can execute anything.
Communicator: every sentence must cite an email_id or a log row; uncited / unresolvable sentences are
rejected; a report with too little left falls back to the template report.

uv run python agents.py [--email C071] [--timeout 90]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

import exposure
import forensics
import hunter
import normal_cases
import response
import run_all
from common import AGENT_TRACE, INCIDENT, MODEL, ROOT, SEED, extract_refs, rel, save_json

TRACE: list[dict] = []


def trace(agent, tool, args, summary, fallback, t0, **extra):
    row = {"ts": datetime.now().isoformat(timespec="seconds"), "agent": agent, "tool": tool, "args": args,
           "summary": summary, "fallback": fallback, "duration_s": round(time.time() - t0, 1), **extra}
    TRACE.append(row)
    print(f"[{agent}] {'FALLBACK ' if fallback else ''}{tool or ''} {json.dumps(args, ensure_ascii=False)[:120]}"
          f"\n    {summary[:300]}", flush=True)


# ---------------------------------------------------------------- LLM plumbing
class LLM:
    def __init__(self, timeout: float):
        import ollama
        self.client = ollama.Client(timeout=timeout)

    def chat(self, messages, tools=None, num_predict=400):
        r = self.client.chat(model=MODEL, messages=messages, tools=tools, keep_alive="30m",
                             options={"temperature": 0, "seed": SEED, "num_predict": num_predict, "num_ctx": 8192})
        return r.message


def tool_schema(name, description, props, required):
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": required}}}


STR_LIST = {"type": "array", "items": {"type": "string"}}

SYSTEM = ("You are {agent}, one agent of a defensive incident-response team at Clinique Ibn Sina (fictional "
          "hospital, Tunis) investigating a confirmed phishing campaign. You help ONE IT person. "
          "Call your tool exactly once with the right arguments, then explain the result in at most 3 short "
          "sentences. Every sentence must end with a citation copied exactly from the tool result, in square "
          "brackets, e.g. [C071] or [auth.csv#3183]. Never invent ids, numbers or citations.")


def run_agent(llm: LLM | None, agent: str, task: str, tool: dict, execute, validate, fallback_args: dict,
              fallback_summary) -> tuple[dict, object]:
    """One agent turn. Returns (args_used, result). execute(args) -> (result, llm_view: dict).
    validate(args, result) -> None if OK, else a reason string (-> fallback)."""
    t0 = time.time()
    name = tool["function"]["name"]
    reason = None
    if llm is not None:
        try:
            msgs = [{"role": "system", "content": SYSTEM.format(agent=agent)}, {"role": "user", "content": task}]
            m = llm.chat(msgs, tools=[tool], num_predict=300)
            calls = [c for c in (m.tool_calls or []) if c.function.name == name]
            if not calls:
                raise ValueError(f"no {name} tool call (got: {(m.content or '')[:80]!r})")
            args = dict(calls[0].function.arguments or {})
            result, view = execute(args)
            reason = validate(args, result)
            if reason is None:
                msgs += [m, {"role": "tool", "content": json.dumps(view, ensure_ascii=False), "tool_name": name}]
                narration = (llm.chat(msgs, num_predict=250).content or "").strip()
                source = task + json.dumps(view, ensure_ascii=False)
                kept, rejected = response.check_citations(narration, source=source)
                summary = kept or fallback_summary(result)
                trace(agent, name, args, summary, False, t0, rejected_sentences=rejected)
                return args, result
        except Exception as e:  # Ollama down, timeout, bad JSON, bad args...
            reason = f"{type(e).__name__}: {e}"
    result, _ = execute(fallback_args)
    trace(agent, name, fallback_args, fallback_summary(result), True, t0, reason=reason or "LLM disabled")
    return fallback_args, result


# ---------------------------------------------------------------- the agents
def commander(reported: str, llm: LLM | None) -> dict:
    t0 = time.time()
    trace("Commander", None, {"reported_email_id": reported},
          f"Investigation started for reported email {reported}; fixed order Hunter -> Exposure -> Forensics -> "
          f"Containment -> Communicator.", False, t0)
    truth = run_all.investigate(reported)  # the plain pipeline = reference for every check

    # 1. Hunter --------------------------------------------------------------------------
    def h_exec(args):
        c = hunter.find_campaign(args["email_id"])
        sig = c["signals"]
        return c, {"campaign_size": c["size"], "first_seen": c["first_seen"], "last_seen": c["last_seen"],
                   "examples": [{**e, "cite": f"[{e['email_id']}]"} for e in c["examples"]],
                   "signals_matched": sig["counts"], "external_domains": sig["query_domains"]}

    _, campaign = run_agent(
        llm, "Hunter", f"Staff reported the suspicious email {reported}. Find every email of the same campaign.",
        tool_schema("find_campaign", "Find all delivered emails belonging to the same phishing campaign as a reported "
                    "email (multilingual embeddings + phishing classifier + shared link domain).",
                    {"email_id": {"type": "string", "description": "id of the reported email, e.g. C071"}},
                    ["email_id"]),
        h_exec,
        lambda a, c: None if a.get("email_id") == reported and set(c["email_ids"]) == set(truth["campaign"]["email_ids"])
        else f"email_id={a.get('email_id')!r} or campaign differs from plain hunter",
        {"email_id": reported},
        lambda c: f"{c['size']} emails in the campaign, {c['first_seen'][11:16]}-{c['last_seen'][11:16]} "
                  f"[{', '.join(e['email_id'] for e in c['examples'])}].")
    ids = campaign["email_ids"]

    # 2. Exposure ------------------------------------------------------------------------
    def e_exec(args):
        users = exposure.user_status(ids)
        s = exposure.summary(users)
        pw = [{"user_id": u["user_id"], "name": u["name"], "role": u["role"],
               "cite": f"[{response._first_ref([x for x in u['evidence'] if 'mot de passe' in x], 'proxy.csv')}]"}
              for u in users if u["status"] == "password"]
        return users, {"counts": {k: v for k, v in s.items() if k != "abused"}, "password_users": pw,
                       "account_abuse": "NOT CHECKED YET: the Forensics agent checks logins next; say nothing about abuse",
                       "cite_campaign": f"[{args.get('campaign_email_id')}]"}

    _, users_pre = run_agent(
        llm, "Exposure", f"The Hunter found a campaign of {campaign['size']} emails (reported email {reported}). "
        "Assess who received it, who clicked and who gave their password. Do NOT conclude anything about account abuse: "
        "the Forensics agent checks logins next.",
        tool_schema("assess_exposure", "Status (received/clicked/password) and risk of every recipient of the campaign.",
                    {"campaign_email_id": {"type": "string", "description": "the reported email id of the campaign"}},
                    ["campaign_email_id"]),
        e_exec,
        lambda a, u: None if a.get("campaign_email_id") == reported else f"campaign_email_id={a.get('campaign_email_id')!r}",
        {"campaign_email_id": reported},
        lambda u: (lambda s: f"{s['received']} received, {s['clicked']} clicked, {s['password']} gave their password.")(
            exposure.summary(u)))
    pw_times = exposure.password_users(ids)

    # 3. Forensics -----------------------------------------------------------------------
    def f_exec(args):
        chosen = [u for u in args.get("user_ids", []) if u in pw_times]
        ab = forensics.abused_accounts({u: pw_times[u] for u in chosen})
        view = {"checked": chosen, "abused": [
            {"user_id": u, "first_login": i["first_login"], "city": i["city"], "ip": i["ip"], "device": i["device"],
             "cite": f"[auth.csv#{i['logins'][-1]}]"} for u, i in ab.items()],
            "patients_opened": len({p["patient_id"] for p in forensics.patients_accessed(ab)})}
        if ab:
            view["cite_patients"] = "[" + ", ".join(response._ehr_refs({"patients_raw": forensics.patients_accessed(ab)})) + "]"
        return ab, view

    _, abused = run_agent(
        llm, "Forensics", "These users gave their password on the fake site: "
        + ", ".join(f"{u} (at {t[11:16]})" for u, t in sorted(pw_times.items()))
        + ". Check their logins for abuse (IsolationForest on hour, new city, new device, off-shift).",
        tool_schema("check_accounts", "Look for anomalous logins after the password was given, and the patient files "
                    "opened by abused accounts.",
                    {"user_ids": {**STR_LIST, "description": "user ids to check"}}, ["user_ids"]),
        f_exec,
        lambda a, ab: None if set(a.get("user_ids", [])) >= set(pw_times) and set(ab) == set(truth["abused"])
        else f"checked {sorted(a.get('user_ids', []))}, expected all of {sorted(pw_times)}",
        {"user_ids": sorted(pw_times)},
        lambda ab: f"{len(ab)} abused account(s): " + ", ".join(
            f"{u} from {i['city']} at {i['first_login'][11:16]} [auth.csv#{i['logins'][-1]}]" for u, i in ab.items()) + ".")

    pe = forensics.patient_evidence(abused)
    users = exposure.user_status(ids, {u: i["evidence"] + pe.get(u, []) for u, i in abused.items()})
    state = {"reported_email_id": reported, "campaign": campaign, "campaign_domains": exposure.campaign_domains(ids),
             "facts": exposure.exposure_facts(ids), "abused": abused, "users": users,
             "summary": exposure.summary(users), "patients_raw": forensics.patients_accessed(abused),
             "timeline": forensics.timeline(campaign, exposure.exposure_facts(ids), abused)}

    # 4. Containment (proposals only) ----------------------------------------------------
    plain_actions = response.propose_actions(state)

    def c_exec(args):
        acts = response.propose_actions(state)  # plain proposals; the LLM's choices are checked against them
        return acts, {"proposed_actions": [{"priority": a["priority"], "title": a["title"], "why": a["why"]} for a in acts],
                      "executed": False, "note": "proposals only, a human decides"}

    _, actions = run_agent(
        llm, "Containment", f"Abused accounts: {sorted(abused)}. Password users: {sorted(pw_times)}. "
        f"Phishing domains: {sorted(state['campaign_domains'])}. Propose containment (you can NOT execute anything).",
        tool_schema("propose_containment", "Draft containment proposals for a human to approve. Executes nothing.",
                    {"disable_accounts": {**STR_LIST, "description": "accounts to disable"},
                     "reset_passwords": {**STR_LIST, "description": "accounts whose password must be reset"},
                     "block_domains": {**STR_LIST, "description": "phishing domains to block"}},
                    ["disable_accounts", "reset_passwords", "block_domains"]),
        c_exec,
        lambda a, _: None if (set(a.get("disable_accounts", [])) >= set(abused)
                              and set(a.get("reset_passwords", [])) >= set(pw_times)
                              and set(a.get("block_domains", [])) >= state["campaign_domains"])
        else "LLM proposal misses an abused account, a password user or a domain",
        {"disable_accounts": sorted(abused), "reset_passwords": sorted(pw_times),
         "block_domains": sorted(state["campaign_domains"])},
        lambda acts: f"{len(acts)} actions proposed, none executed; first: {acts[0]['title']} "
                     f"{acts[0]['why'][acts[0]['why'].find('['):]}" if acts else "no action")
    state["actions"] = actions or plain_actions

    # 5. Communicator --------------------------------------------------------------------
    state["reports"] = communicator(llm, state)
    return state


AUDIENCE = {
    "director": ("le directeur de la clinique. Exactement 5 phrases : ce qui s'est passé et quand ; combien de membres du "
                 "personnel ont cliqué et donné leur mot de passe ; quels comptes ont été compromis et depuis où ; combien "
                 "de dossiers patients ont été ouverts et exportés ; les premières actions proposées (pas encore exécutées)."),
    "staff": ("tout le personnel, en mots simples. Exactement 4 phrases : un faux e-mail CNAM a été envoyé, avec des "
              "exemples d'objets ; combien de collègues ont cliqué ; que faire si vous avez cliqué ou saisi votre mot de "
              "passe (prévenir l'informatique) ; un collègue l'a signalé, continuez à signaler les e-mails suspects."),
    "patients": ("un patient concerné, sur un ton calme et simple. Exactement 4 phrases : quelle nuit (date et heure "
                 "de l'accès frauduleux aux dossiers, PAS l'heure d'envoi des e-mails) une personne extérieure a utilisé un "
                 "compte du personnel volé pour ouvrir des dossiers patients ; son dossier en fait "
                 "partie (dire combien de dossiers) ; comment le mot de passe a été volé (faux e-mail CNAM) ; ce que la "
                 "clinique propose maintenant."),
    "agency": ("l'INPDP (Instance nationale de protection des données personnelles), notification factuelle de violation. "
               "Exactement 5 phrases : dates et taille de la campagne ; identifiants capturés ; comptes compromis, depuis où "
               "et quand ; dossiers patients consultés et exportés avec leur sensibilité ; mesures de confinement proposées."),
}


def fact_sheet(state) -> list[str]:
    c, s, ab = state["campaign"], state["summary"], state["abused"]
    pts = state["patients_raw"]
    ehr = response._ehr_refs(state)
    pw = response._pw_refs(state)
    facts = [
        f"{c['size']} faux e-mails CNAM, tous rédigés différemment, ont été livrés le {c['first_seen'][:10]} entre "
        f"{c['first_seen'][11:16]} et {c['last_seen'][11:16]} [{', '.join(e['email_id'] for e in c['examples'])}]",
        f"Exemples d'objets : " + " ; ".join(f"« {e['subject']} » [{e['email_id']}]" for e in c["examples"]),
        f"Le faux site était {', '.join(sorted(state['campaign_domains']))} [{pw[0] if pw else state['reported_email_id']}]",
        f"{s['clicked']} membres du personnel ont cliqué sur le lien et {s['password']} ont saisi leur mot de passe sur le "
        f"faux site [{', '.join(pw[:3])}]",
    ]
    rep = response._event(state, "first_report")
    if rep:
        facts.append(f"{rep['event']} à {rep['time'][11:16]} [{state['reported_email_id']}, "
                     f"{', '.join(extract_refs(rep['evidence']))}]")
    if ab:
        facts.append(f"{len(ab)} comptes du personnel ont été compromis par un attaquant : {', '.join(sorted(ab))} "
                     f"[{', '.join('auth.csv#' + str(i['logins'][-1]) for i in ab.values())}]")
    for u, i in ab.items():
        facts.append(f"Le compte {u} a été utilisé à {i['first_login'][11:16]} le {i['first_login'][:10]} depuis "
                     f"{i['city']} (IP {i['ip']}, appareil inconnu), en dehors des horaires de l'utilisateur "
                     f"[auth.csv#{i['logins'][-1]}]")
    if pts:
        n = len({p['patient_id'] for p in pts})
        nh = len({p['patient_id'] for p in pts if p['sensitivity'] == 'high'})
        ne = len({p['patient_id'] for p in pts if 'export' in p['actions']})
        facts.append(f"Les comptes compromis ont ouvert {n} dossiers patients (dont {nh} très sensibles) et en ont exporté "
                     f"{ne} [{', '.join(ehr)}]")
        rows = sorted((p['time'], r) for p in pts for r in p['rows'])
        first_login = min(i['first_login'] for i in ab.values())
        facts.append(f"L'accès frauduleux aux dossiers patients a eu lieu dans la nuit du {first_login[:10]}, entre "
                     f"{first_login[11:16]} et {rows[-1][0][11:16]} ; c'est la date et l'heure à donner aux patients "
                     f"[auth.csv#{min(r for i in ab.values() for r in i['logins'])}, {', '.join(ehr)}]")
    facts.append(f"Conseil pour le personnel : toute personne qui a cliqué sur le lien ou saisi son mot de passe doit "
                 f"prévenir l'informatique aujourd'hui ; la CNAM ne demande jamais le mot de passe de la clinique par "
                 f"e-mail ; utilisez le bouton Signaler pour les e-mails suspects [{state['reported_email_id']}]")
    for a in state["actions"][:6]:
        facts.append(f"Action proposée (non exécutée) {a['priority']} : {a['title']} {a['why'][a['why'].find('['):]}")
    return facts


def communicator(llm: LLM | None, state: dict) -> dict:
    templates = response.draft_reports(state)
    known = response.known_refs()
    facts = fact_sheet(state)
    out = {}
    for key, audience in AUDIENCE.items():
        t0 = time.time()
        if llm is None:
            out[key] = templates[key]
            trace("Communicator", None, {"report": key}, "template report (LLM disabled)", True, t0)
            continue
        text = ""
        try:
            prompt = (f"Rédige un court rapport pour {audience}\nUtilise UNIQUEMENT ces faits :\n- " + "\n- ".join(facts) +
                      "\n\nRègles : écris en français, texte simple, sans titre, sans liste à puces. Sépare les phrases par un "
                      "point, jamais par un point-virgule. Termine CHAQUE phrase "
                      "par la citation entre crochets copiée exactement depuis le fait utilisé, par exemple [C071] ou "
                      "[auth.csv#3183]. N'invente jamais de chiffres, de noms ni de citations.")
            text = (llm.chat([{"role": "system", "content": SYSTEM.format(agent="Communicator")},
                              {"role": "user", "content": prompt}], num_predict=450).content or "").strip()
            kept, rejected = response.check_citations(text, known, source="\n".join(facts))
            n_kept = len(response.SENT_SPLIT.split(kept)) if kept else 0
            if n_kept < 3 or len(rejected) > n_kept:
                raise ValueError(f"only {n_kept} cited sentences kept, {len(rejected)} rejected")
            out[key] = kept
            trace("Communicator", None, {"report": key},
                  f"{key} report written: {n_kept} cited sentences kept, {len(rejected)} rejected", False, t0,
                  rejected_sentences=rejected)
        except Exception as e:
            out[key] = templates[key]
            trace("Communicator", None, {"report": key}, f"template {key} report used", True, t0,
                  reason=f"{type(e).__name__}: {e}", raw_llm_text=text)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", help="reported email id (default: first 'reported' event)")
    ap.add_argument("--timeout", type=float, default=90, help="seconds per LLM call")
    ap.add_argument("--no-llm", action="store_true", help="force the fixed-order fallback everywhere")
    args = ap.parse_args()
    t0 = time.time()
    reported = args.email or run_all.first_reported_email()
    llm = None if args.no_llm else LLM(args.timeout)
    try:
        state = commander(reported, llm)
    except Exception as e:  # last resort: the plain pipeline always produces an incident
        print(f"! commander crashed ({type(e).__name__}: {e}); using run_all.investigate", file=sys.stderr)
        state = run_all.investigate(reported)
        trace("Commander", None, {}, "commander crashed; plain pipeline used", True, t0, reason=str(e))
    incident = run_all.to_incident(state)
    save_json(INCIDENT, incident)
    normal_cases.write(state)  # same content as run_all.py (no LLM)
    n_fb = sum(r["fallback"] for r in TRACE)
    trace("Commander", None, {}, f"incident.json written: {state['summary']}, {len(incident['actions'])} actions, "
          f"{n_fb} fallback step(s)", False, t0)
    with open(AGENT_TRACE, "w", encoding="utf-8") as f:
        for r in TRACE:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"-> {rel(INCIDENT)}, {rel(AGENT_TRACE)} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
