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
import response
import run_all
from common import AGENT_TRACE, INCIDENT, MODEL, ROOT, SEED, extract_refs, save_json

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
               "cite": f"[{response._first_ref([x for x in u['evidence'] if 'submitted' in x], 'proxy.csv')}]"}
              for u in users if u["status"] == "password"]
        return users, {"counts": s, "password_users": pw, "cite_campaign": f"[{args.get('campaign_email_id')}]"}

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
    "director": ("the hospital director. Exactly 5 sentences: what happened and when; how many staff clicked and gave "
                 "passwords; which accounts were abused and from where; how many patient files were opened and exported; "
                 "the first proposed actions (not executed yet)."),
    "staff": ("all hospital staff, simple words. Exactly 4 sentences: a fake CNAM email was sent, with example subjects; "
              "how many colleagues clicked; what to do if you clicked or typed your password (tell IT); a colleague "
              "reported it, keep reporting suspicious emails."),
    "patients": ("an affected patient, calm and plain. Exactly 4 sentences: on which night an outsider used a stolen staff "
                 "account to open patient files; their file was among them (say how many files); how the password was "
                 "stolen (fake CNAM email); what the clinic proposes now."),
    "agency": ("the INPDP (national data protection authority), factual breach notification. Exactly 5 sentences: dates "
               "and size of the campaign; credentials captured; accounts abused, from where and when; patient records "
               "viewed and exported with sensitivity; containment measures proposed."),
}


def fact_sheet(state) -> list[str]:
    c, s, ab = state["campaign"], state["summary"], state["abused"]
    pts = state["patients_raw"]
    ehr = response._ehr_refs(state)
    pw = response._pw_refs(state)
    facts = [
        f"{c['size']} differently worded fake CNAM emails were delivered on {c['first_seen'][:10]} between "
        f"{c['first_seen'][11:16]} and {c['last_seen'][11:16]} [{', '.join(e['email_id'] for e in c['examples'])}]",
        f"Example subjects: " + "; ".join(f"\"{e['subject']}\" [{e['email_id']}]" for e in c["examples"]),
        f"The fake site was {', '.join(sorted(state['campaign_domains']))} [{pw[0] if pw else state['reported_email_id']}]",
        f"{s['clicked']} staff clicked the link and {s['password']} typed their password on the fake site [{', '.join(pw[:3])}]",
    ]
    rep = next((e for e in state["timeline"] if "reports the email" in e["event"]), None)
    if rep:
        facts.append(f"{rep['event']} at {rep['time'][11:16]} [{state['reported_email_id']}, "
                     f"{', '.join(extract_refs(rep['evidence']))}]")
    if ab:
        facts.append(f"{len(ab)} staff accounts were abused by an attacker: {', '.join(sorted(ab))} "
                     f"[{', '.join('auth.csv#' + str(i['logins'][-1]) for i in ab.values())}]")
    for u, i in ab.items():
        facts.append(f"Account {u} was logged into at {i['first_login'][11:16]} on {i['first_login'][:10]} from "
                     f"{i['city']} (IP {i['ip']}, unknown device), outside the user's shift [auth.csv#{i['logins'][-1]}]")
    if pts:
        n = len({p['patient_id'] for p in pts})
        nh = len({p['patient_id'] for p in pts if p['sensitivity'] == 'high'})
        ne = len({p['patient_id'] for p in pts if 'export' in p['actions']})
        facts.append(f"The abused accounts opened {n} patient files ({nh} highly sensitive) and exported {ne} [{', '.join(ehr)}]")
    facts.append(f"Advice for staff: anyone who clicked the link or typed their password must tell IT today; the CNAM "
                 f"never asks for the clinic password by email; use the Report button for suspicious emails "
                 f"[{state['reported_email_id']}]")
    for a in state["actions"][:6]:
        facts.append(f"Proposed (not executed) action {a['priority']}: {a['title']} {a['why'][a['why'].find('['):]}")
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
        try:
            prompt = (f"Write a short report for {audience}\nUse ONLY these facts:\n- " + "\n- ".join(facts) +
                      "\n\nRules: English, plain text, no title, no bullet points. End EVERY sentence with the citation "
                      "in square brackets copied exactly from the fact it uses. Never invent numbers, names or citations.")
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
                  reason=f"{type(e).__name__}: {e}")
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
    n_fb = sum(r["fallback"] for r in TRACE)
    trace("Commander", None, {}, f"incident.json written: {state['summary']}, {len(incident['actions'])} actions, "
          f"{n_fb} fallback step(s)", False, t0)
    with open(AGENT_TRACE, "w", encoding="utf-8") as f:
        for r in TRACE:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"-> {INCIDENT.relative_to(ROOT)}, {AGENT_TRACE.relative_to(ROOT)} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
