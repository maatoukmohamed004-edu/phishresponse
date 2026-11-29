"""Shared paths, I/O helpers, citation format and the incident.json schema check.

Input switch: inputs (staff, patients, seed emails, exam) are read from DATA_DIR.
  - PHISH_DATA env var wins (e.g. PHISH_DATA=data/practice).
  - Otherwise: data/ if the real data/staff.csv exists, else data/practice/.
Generated files always go to the canonical paths (logs/, data/ground_truth.json, output/).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

SEED = 42
MODEL = "qwen2.5:7b"

ROOT = Path(__file__).resolve().parent


def _data_dir() -> Path:
    env = os.environ.get("PHISH_DATA")
    if env:
        return (ROOT / env).resolve()
    if (ROOT / "data" / "staff.csv").exists():
        return ROOT / "data"
    return ROOT / "data" / "practice"


DATA_DIR = _data_dir()
STAFF_CSV = DATA_DIR / "staff.csv"
PATIENTS_CSV = DATA_DIR / "patients.csv"
SEED_NORMAL = DATA_DIR / "emails_normal.jsonl"
SEED_CAMPAIGN = DATA_DIR / "emails_campaign.jsonl"
SEED_TRICKY = DATA_DIR / "emails_tricky.jsonl"
EXAM = DATA_DIR / "test" / "exam.jsonl"  # SECRET: only hunter.predict_exam() may read it

# Optional overrides for a separate scenario (e.g. the manual test); defaults are the main paths.
GENERATED_DIR = ROOT / os.environ.get("PHISH_GENERATED", "data/generated")
MAILBOX = GENERATED_DIR / "emails.jsonl"
CACHE_DIR = ROOT / "data" / "cache"
REWORD_CACHE = CACHE_DIR / "reword_cache.jsonl"
EMB_CACHE = CACHE_DIR / "embeddings.npz"
# ground truth for self-checks: follows PHISH_GENERATED for a separate scenario (absent there -> self-check skipped,
# so a secret answers file is never read by the pipeline)
GROUND_TRUTH = ROOT / os.environ.get(
    "PHISH_GT", f"{os.environ['PHISH_GENERATED']}/ground_truth.json" if os.environ.get("PHISH_GENERATED")
    else "data/ground_truth.json")

LOGS_DIR = ROOT / os.environ.get("PHISH_LOGS", "logs")
MAIL_EVENTS = LOGS_DIR / "mail_events.csv"
PROXY = LOGS_DIR / "proxy.csv"
AUTH = LOGS_DIR / "auth.csv"
EHR = LOGS_DIR / "ehr_access.csv"

OUTPUT_DIR = ROOT / os.environ.get("PHISH_OUTPUT", "output")
INCIDENT = OUTPUT_DIR / "incident.json"
PREDICTIONS = OUTPUT_DIR / "test_predictions.csv"
AGENT_TRACE = OUTPUT_DIR / "agent_trace.jsonl"

LOG_FILES = ("mail_events.csv", "proxy.csv", "auth.csv", "ehr_access.csv")


# ---------------------------------------------------------------- I/O
def load_jsonl(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_jsonl(path: Path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def append_jsonl(path: Path, row: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()


def save_json(path: Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- citations
# Log row citation: "auth.csv#17" = data row 17 of logs/auth.csv (1-based, header excluded).
# Email citation: the bare email_id, e.g. "C003-07", "N0012", "R002".
# In report text, citations sit in square brackets; several may share a bracket: [C003-07, auth.csv#17]
EMAIL_REF = r"[CNRT][A-Za-z0-9_-]*\d"
LOG_REF = r"(?:mail_events|proxy|auth|ehr_access)\.csv#\d+"
REF_RE = re.compile(rf"^(?:{LOG_REF}|{EMAIL_REF})$")
BRACKET_RE = re.compile(r"\[([^\[\]]+)\]")


def cite_row(log_file: str, row: int) -> str:
    """row is the 1-based data row (pandas index + 1 for logs sorted and written by us)."""
    return f"{log_file}#{row}"


def extract_refs(text: str) -> list[str]:
    refs = []
    for inner in BRACKET_RE.findall(text):
        for tok in inner.split(","):
            tok = tok.strip()
            if REF_RE.match(tok):
                refs.append(tok)
    return refs


# ---------------------------------------------------------------- schema
STATUSES = ("received", "clicked", "password", "abused")
RISKS = ("low", "medium", "high", "very high")
REPORT_KEYS = ("director", "staff", "patients", "agency")


def _keys(obj, keys, where):
    assert isinstance(obj, dict), f"{where}: expected object"
    missing = [k for k in keys if k not in obj]
    assert not missing, f"{where}: missing keys {missing}"


def validate_incident(d: dict) -> dict:
    """Assert the exact handshake shape from CLAUDE.md. Returns d for chaining."""
    _keys(d, ("reported_email_id", "campaign", "users", "timeline",
              "patients_accessed", "actions", "reports"), "incident")
    assert isinstance(d["reported_email_id"], str)
    c = d["campaign"]
    _keys(c, ("size", "first_seen", "last_seen", "email_ids", "examples"), "campaign")
    assert isinstance(c["size"], int) and c["size"] == len(c["email_ids"]), "campaign.size != len(email_ids)"
    for e in c["examples"]:
        _keys(e, ("email_id", "subject", "snippet"), "campaign.examples[]")
    for u in d["users"]:
        _keys(u, ("user_id", "name", "role", "status", "risk", "evidence"), "users[]")
        assert u["status"] in STATUSES, f"bad status {u['status']}"
        assert u["risk"] in RISKS, f"bad risk {u['risk']}"
        assert isinstance(u["evidence"], list) and all(isinstance(x, str) for x in u["evidence"])
    for t in d["timeline"]:
        _keys(t, ("time", "event", "evidence"), "timeline[]")
    for p in d["patients_accessed"]:
        _keys(p, ("patient_id", "sensitivity", "by_user", "time"), "patients_accessed[]")
    for a in d["actions"]:
        _keys(a, ("id", "priority", "title", "why"), "actions[]")
    _keys(d["reports"], REPORT_KEYS, "reports")
    assert all(isinstance(d["reports"][k], str) for k in REPORT_KEYS)
    return d


# ---------------------------------------------------------------- logs
CLINICAL_ROLES = {"doctor", "nurse", "lab", "pharmacy", "lab technician", "pharmacist"}


def load_log(path: Path):
    """Log as a DataFrame with a 'row' column = the citable 1-based data row, and 'dt' = parsed timestamp."""
    import pandas as pd
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df.insert(0, "row", range(1, len(df) + 1))
    df["dt"] = pd.to_datetime(df["timestamp"])
    return df


def load_staff():
    import pandas as pd
    return pd.read_csv(STAFF_CSV, dtype=str, keep_default_na=False)


def load_patients():
    import pandas as pd
    return pd.read_csv(PATIENTS_CSV, dtype=str, keep_default_na=False)


def hhmm(ts: str) -> str:
    return ts[11:16]


def rel(p) -> str:
    """Path for printing: relative to the repo when inside it, absolute otherwise (e.g. a scratch output folder)."""
    p = Path(p).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)
