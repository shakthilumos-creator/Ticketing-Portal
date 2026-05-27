"""
Fetches the assignee → email mapping dynamically from Google Sheets.
Falls back to the hardcoded values below if the sheet is unreachable.

Sheet: https://docs.google.com/spreadsheets/d/1-bixtO835Drc_eNhk0aa6ZkHIbrEh4xi92MUJuX7ScA
NOTE: The sheet must be shared as "Anyone with the link can view".
"""

import pandas as pd

# ── Google Sheet config ───────────────────────────────────────────
SHEET_ID  = "1-bixtO835Drc_eNhk0aa6ZkHIbrEh4xi92MUJuX7ScA"
GID       = "0"
CSV_URL   = (
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}"
    f"/export?format=csv&gid={GID}"
)

# ── Hardcoded fallback (used if Google Sheet is unreachable) ──────
FALLBACK_EMAIL_MAP: dict[str, str] = {
    "Sri Shakthi Prathibha S":  "srishakthiprathibhas.lumos@gmail.com",
    "Cheemakurtha Sai Karthik": "saikarthik1.lumos@gmail.com",
    "Nikhil Srinivas":          "nikhilsrinivas.lumos@gmail.com",
    "Sagar B M":                "sagar.lumos@gmail.com",
    "Kushal Raj":               "kushalraj01.lumos@gmail.com",
    "Muthamma A P":             "muthamma.lumos@gmail.com",
    "Kushal Raju":              "kushalr.lumos@gmail.com",
    "Nilay Pandya":             "nilaypandya.lumos@gmail.com",
    "Saran Prakash":            "saranprakash.lumos@gmail.com",
    "Sowmya Rajagopal":         "sowmyar.lumos@gmail.com",
    "Yamini L":                 "yamini.lumos@gmail.com",
    "Sanjana S":                "sanjanas.lumos@gmail.com",
    "Eshwar S":                 "eshwar.lumos@gmail.com",
    "Raghavendra Rao":          "raghavendra@quillpad.org",
    "Pavan V":                  "pavan.lumos@gmail.com",
    "skandesh l":               "skandesh.lumos@gmail.com",
    "Srinidhi S":               "srinidhi.lumos@gmail.com",
    "Aksh B Patel":             "akshbpatel.lumos@gmail.com",
    "Chaitra G":                "chaitra.lumos@gmail.com",
    "Krupa A":                  "krupa.lumos@gmail.com",
    "Deekshitha S":             "deekshitha.lumos@gmail.com",
    "Vagesh Kumar":             "vagesh.lumos@gmail.com",
}


def load_email_map() -> tuple[dict[str, str], str]:
    """
    Download the Google Sheet CSV and return (email_map, source).
    source is either "Google Sheet" or "fallback (sheet unreachable)".

    The sheet is expected to have columns named something like:
        Sl. No | Assignee | Email
    Column names are matched case-insensitively.
    """
    try:
        df = pd.read_csv(CSV_URL, dtype=str)
        df.columns = [c.strip() for c in df.columns]

        # Auto-detect the Assignee and Email columns
        lower = {c.lower(): c for c in df.columns}

        assignee_col = next(
            (lower[k] for k in lower if "assignee" in k or "name" in k or "agent" in k),
            None,
        )
        email_col = next(
            (lower[k] for k in lower if "email" in k or "mail" in k),
            None,
        )

        if not assignee_col or not email_col:
            raise ValueError(
                f"Could not find Assignee/Email columns. "
                f"Columns found: {list(df.columns)}"
            )

        result: dict[str, str] = {}
        for _, row in df.iterrows():
            name  = str(row[assignee_col]).strip()
            email = str(row[email_col]).strip()
            if name and email and name.lower() != "nan" and email.lower() != "nan" and "@" in email:
                result[name] = email

        if not result:
            raise ValueError("Sheet parsed but no valid name/email rows found.")

        return result, f"Google Sheet ({len(result)} entries)"

    except Exception as exc:
        return FALLBACK_EMAIL_MAP, f"fallback — sheet error: {exc}"


def lookup_email(name: str, email_map: dict[str, str] | None = None) -> str | None:
    """
    Return email for an assignee name using exact → partial matching.
    Pass the live `email_map` returned by `load_email_map()`; falls back
    to FALLBACK_EMAIL_MAP if none provided.
    """
    if email_map is None:
        email_map = FALLBACK_EMAIL_MAP
    if not name:
        return None

    name_clean = name.strip().lower()

    # 1. exact (case-insensitive)
    for k, v in email_map.items():
        if k.strip().lower() == name_clean:
            return v

    # 2. first word of sheet name appears in CRM name
    for k, v in email_map.items():
        parts = k.strip().lower().split()
        if parts and parts[0] in name_clean:
            return v

    # 3. first word of CRM name appears in sheet name
    crm_first = name_clean.split()[0] if name_clean.split() else ""
    for k, v in email_map.items():
        if crm_first and crm_first in k.strip().lower():
            return v

    return None
