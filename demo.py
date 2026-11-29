"""One command for the live demo.

  uv run python demo.py            # prepare data if needed -> agents (fallback: plain pipeline) -> check -> open the app
  uv run python demo.py --backup   # same, but open the frozen backup UI (backup/app_backup.py)
  uv run python demo.py --no-app   # prepare and check only
  uv run python demo.py --fast     # skip the LLM agents, use the plain pipeline (~2 s)

Steps:
1. If the mailbox or logs are missing, rebuild them from the cache (generate_logs.py --budget-minutes 0: no new LLM calls).
2. If Ollama answers, run agents.py (timeout 240 s). If Ollama is down, agents.py fails, or the result is invalid,
   run run_all.py (plain pipeline, no LLM).
3. Check output/incident.json against the handshake shape and print a short summary.
4. Start Streamlit on app.py (or the backup).
It never scores the exam.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time

from common import (AUTH, EHR, INCIDENT, MAIL_EVENTS, MAILBOX, PROXY, ROOT, load_json, validate_incident)

PY = sys.executable


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def run(args: list[str], timeout: float) -> bool:
    t0 = time.time()
    try:
        r = subprocess.run([PY, *args], cwd=ROOT, timeout=timeout)
        ok = r.returncode == 0
    except subprocess.TimeoutExpired:
        print(f"   ! {args[0]} timed out after {timeout:.0f} s")
        ok = False
    print(f"   {args[0]}: {'OK' if ok else 'FAILED'} ({time.time() - t0:.0f} s)")
    return ok


def ollama_up() -> bool:
    try:
        import ollama
        ollama.Client(timeout=5).list()
        return True
    except Exception:
        return False


def incident_ok() -> bool:
    try:
        validate_incident(load_json(INCIDENT))
        return True
    except Exception as e:
        print(f"   ! incident.json invalid: {e}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backup", action="store_true", help="open backup/app_backup.py instead of app.py")
    ap.add_argument("--no-app", action="store_true", help="do not start Streamlit")
    ap.add_argument("--fast", action="store_true", help="skip the LLM agents (plain pipeline only)")
    args = ap.parse_args()

    step("1/4 data")
    missing = [p.relative_to(ROOT) for p in (MAILBOX, MAIL_EVENTS, PROXY, AUTH, EHR) if not p.exists()]
    if missing:
        print(f"   missing {missing}: rebuilding from cache (no new LLM calls)")
        if not run(["generate_logs.py", "--budget-minutes", "0"], timeout=300):
            sys.exit("cannot build the data: stop")
    else:
        print("   mailbox and logs present")

    step("2/4 investigation")
    done = False
    if args.fast:
        print("   --fast: plain pipeline")
    elif ollama_up():
        print("   Ollama is up: running the agents (Commander -> Hunter -> Exposure -> Forensics -> Containment -> Communicator)")
        done = run(["agents.py"], timeout=240) and incident_ok()
    else:
        print("   Ollama is NOT reachable: plain pipeline instead")
    if not done:
        if not args.fast:
            print("   fallback: run_all.py")
        # run_all exits 1 when its self-check vs ground truth fails, but still writes a valid incident
        run(["run_all.py"], timeout=120)
        if not incident_ok():
            sys.exit("no valid incident.json: stop")

    step("3/4 check")
    d = load_json(INCIDENT)
    order = ("received", "clicked", "password", "abused")  # cumulative: an abused user also clicked and gave a password
    st = {s: sum(order.index(u["status"]) >= i for u in d["users"]) for i, s in enumerate(order)}
    print(f"   reported email {d['reported_email_id']} | campaign {d['campaign']['size']} emails "
          f"{d['campaign']['first_seen'][11:16]}-{d['campaign']['last_seen'][11:16]} | users {st} | "
          f"patients {len(d['patients_accessed'])} | timeline {len(d['timeline'])} | actions {len(d['actions'])}")

    if args.no_app:
        return
    app = "backup/app_backup.py" if args.backup else "app.py"
    step(f"4/4 UI: {app}  (Ctrl+C to stop)")
    subprocess.run([PY, "-m", "streamlit", "run", app], cwd=ROOT)


if __name__ == "__main__":
    main()
