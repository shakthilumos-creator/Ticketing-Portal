"""
Lumos Learning – Ticketing Portal
Run:  streamlit run app.py
"""

import urllib.parse
import threading
import time
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText
from datetime import datetime, date, timezone, timedelta

# ─────────────────────────────────────────────────────────────
#  TIMEZONE — Vtiger API returns timestamps in UTC. The Lumos
#  team is India-based, so we display IST (UTC+5:30). Change
#  DISPLAY_TZ if your team is in a different timezone.
# ─────────────────────────────────────────────────────────────
DISPLAY_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")


def _to_local(dt):
    """Convert a datetime (naive=assumed UTC) to the configured DISPLAY_TZ.

    Safe to call on None — returns None. Already-aware datetimes are
    converted, not re-stamped.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(DISPLAY_TZ)

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from email_map    import load_email_map, lookup_email
from vtiger_api   import VtigerAPI
from ai_assistant import generate_overdue_reminder, generate_comment_reminder, is_configured as ai_configured

# ─────────────────────────────────────────────────────────────
#  PERSISTENT CONFIG  (saved to config.json)
# ─────────────────────────────────────────────────────────────
import json, os as _os

_CONFIG_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "config.json")

def _load_config_file() -> dict:
    if _os.path.exists(_CONFIG_FILE):
        try:
            return json.loads(open(_CONFIG_FILE).read())
        except Exception:
            pass
    return {}

def _save_config_file(data: dict):
    try:
        existing = _load_config_file()
        existing.update(data)
        open(_CONFIG_FILE, "w").write(json.dumps(existing, indent=2))
    except Exception:
        pass

_saved_cfg = _load_config_file()

# ─────────────────────────────────────────────────────────────
#  CONFIG  — edit here or use the sidebar Settings panel
# ─────────────────────────────────────────────────────────────
CFG = {
    "vtiger_url":           "https://llcrm.lumoslearning.com",
    "username":             "shakthi.lumos",
    "access_key":           "fBHHkxfXiLiOnnaY",
    "cache_ttl":            1800,          # 30-minute data cache
    "reminder_interval_hr": 2,             # hours between auto comment checks
    "anthropic_api_key":   _saved_cfg.get("anthropic_api_key", "sk-ant-YOUR_KEY_HERE"),
    # SMTP — fill in config.json or sidebar Settings to enable direct bulk send
    "smtp_host":    _saved_cfg.get("smtp_host", "smtp.gmail.com"),
    "smtp_port":    int(_saved_cfg.get("smtp_port", 587)),
    "smtp_user":    _saved_cfg.get("smtp_user", ""),
    "smtp_pass":    _saved_cfg.get("smtp_pass", ""),
    "smtp_from":    _saved_cfg.get("smtp_from", ""),
}

PRIORITY_ORDER  = ["Urgent", "High", "Normal", "Low"]
PRIORITY_COLORS = {"Urgent":"#ef4444","High":"#f97316","Normal":"#3b82f6","Low":"#22c55e"}

STATUS_ORDER = [
    "Open","Accepted","In Progress","Wait For Response",
    "Reassignment Needed","Assigned for Closure",
]

AUDIENCE_GROUPS = [
    "School","Admin","Teacher","Parent",
    "Student","Internal Team","Library","Others",
]

# ─────────────────────────────────────────────────────────────
#  PAGE CONFIG
# ─────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Lumos Learning · Ticketing Portal",
    page_icon="🐾", layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
/* ═══ GLOBAL ═══════════════════════════════════════════════ */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html,body,[data-testid="stAppViewContainer"]{font-family:'Inter',sans-serif}
[data-testid="stAppViewContainer"]{background:linear-gradient(135deg,#f0f4ff 0%,#fafbff 50%,#f4f0ff 100%)}
[data-testid="stHeader"]{background:transparent}

/* ═══ SIDEBAR ═══════════════════════════════════════════════ */
[data-testid="stSidebar"]{
  background:linear-gradient(180deg,#0f172a 0%,#1e1b4b 60%,#0f172a 100%) !important;
  border-right:1px solid rgba(255,255,255,.08);
}
[data-testid="stSidebar"] *{color:#e2e8f0 !important}
[data-testid="stSidebar"] hr{border-color:rgba(255,255,255,.12)}
[data-testid="stSidebar"] .stButton>button{
  background:rgba(255,255,255,.08) !important;
  border:1px solid rgba(255,255,255,.15) !important;
  color:#e2e8f0 !important;
  border-radius:8px !important;
  transition:all .2s;
}
[data-testid="stSidebar"] .stButton>button:hover{
  background:rgba(99,102,241,.3) !important;
  border-color:rgba(99,102,241,.6) !important;
}

/* ═══ MAIN CONTENT ══════════════════════════════════════════ */
[data-testid="stMainBlockContainer"]{padding:1.5rem 2rem}
h1{background:linear-gradient(135deg,#1e3a8a,#6366f1);
   -webkit-background-clip:text;-webkit-text-fill-color:transparent;
   font-weight:800;letter-spacing:-0.5px}
h2,h3{color:#1e3a8a;font-weight:700}

/* ═══ PRIORITY CARDS ════════════════════════════════════════ */
.pri-card{
  background:white;border-radius:16px;padding:20px 14px 16px;
  border-top:4px solid #ccc;
  box-shadow:0 4px 20px rgba(0,0,0,.06),0 1px 4px rgba(0,0,0,.04);
  text-align:center;transition:transform .2s,box-shadow .2s;
  position:relative;overflow:hidden;
}
.pri-card::before{content:'';position:absolute;top:0;left:0;right:0;height:4px;border-radius:4px 4px 0 0}
.pri-card:hover{transform:translateY(-3px);box-shadow:0 8px 28px rgba(0,0,0,.1)}
.pri-card .num{font-size:2.4rem;font-weight:800;line-height:1;letter-spacing:-1px}
.pri-card .lbl{font-size:11px;font-weight:700;color:#64748b;
  text-transform:uppercase;letter-spacing:.8px;margin-top:6px}

.pri-U{border-top-color:#ef4444;background:linear-gradient(135deg,#fff 60%,#fee2e2 100%)}
.pri-U .num{background:linear-gradient(135deg,#ef4444,#dc2626);-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.pri-H{border-top-color:#f97316;background:linear-gradient(135deg,#fff 60%,#fff7ed 100%)}
.pri-H .num{background:linear-gradient(135deg,#f97316,#ea580c);-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.pri-N{border-top-color:#3b82f6;background:linear-gradient(135deg,#fff 60%,#eff6ff 100%)}
.pri-N .num{background:linear-gradient(135deg,#3b82f6,#2563eb);-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.pri-L{border-top-color:#22c55e;background:linear-gradient(135deg,#fff 60%,#f0fdf4 100%)}
.pri-L .num{background:linear-gradient(135deg,#22c55e,#16a34a);-webkit-background-clip:text;-webkit-text-fill-color:transparent}

/* ═══ AUDIENCE CARDS ════════════════════════════════════════ */
.aud-card{
  background:linear-gradient(135deg,#fff 60%,#eef2ff 100%);
  border-radius:14px;padding:16px 10px;
  box-shadow:0 4px 16px rgba(99,102,241,.1),0 1px 4px rgba(0,0,0,.04);
  text-align:center;border-top:3px solid #6366f1;
  transition:transform .2s,box-shadow .2s;
}
.aud-card:hover{transform:translateY(-2px);box-shadow:0 8px 24px rgba(99,102,241,.18)}
.aud-card .num{font-size:2rem;font-weight:800;
  background:linear-gradient(135deg,#6366f1,#8b5cf6);
  -webkit-background-clip:text;-webkit-text-fill-color:transparent;line-height:1}
.aud-card .lbl{font-size:11px;font-weight:700;color:#6366f1;
  text-transform:uppercase;letter-spacing:.5px;margin-top:5px}

/* ═══ BUTTON CARD RESET ═════════════════════════════════════ */
div[data-testid="stButton"]>button{
  width:100%;background:transparent;border:none;padding:0;margin:0;cursor:pointer
}
div[data-testid="stButton"]>button:hover{background:transparent;opacity:.8}
div[data-testid="stButton"]>button:focus{box-shadow:none !important}

/* ═══ EMAIL LINKS ═══════════════════════════════════════════ */
a.em-btn{
  display:inline-flex;align-items:center;gap:5px;
  padding:8px 16px;border-radius:8px;
  background:linear-gradient(135deg,#3b82f6,#6366f1);
  color:#fff !important;font-size:13px;font-weight:600;
  text-decoration:none;margin:2px 4px;
  box-shadow:0 2px 8px rgba(59,130,246,.3);
  transition:all .2s;
}
a.em-btn:hover{box-shadow:0 4px 12px rgba(59,130,246,.4);transform:translateY(-1px)}
a.bcc-btn{
  display:inline-flex;align-items:center;gap:5px;
  padding:8px 16px;border-radius:8px;
  background:transparent;color:#3b82f6 !important;font-size:13px;font-weight:600;
  text-decoration:none;border:1.5px solid #3b82f6;margin:2px 4px;
  transition:all .2s;
}
a.bcc-btn:hover{background:#eff6ff;transform:translateY(-1px)}

/* ═══ FILTER BANNER ═════════════════════════════════════════ */
.filter-banner{
  background:linear-gradient(135deg,#eff6ff,#eef2ff);
  border:1px solid #bfdbfe;border-radius:12px;
  padding:12px 18px;font-size:13px;color:#1e40af;margin-bottom:16px;
  box-shadow:0 2px 8px rgba(59,130,246,.08);
}

/* ═══ BADGES ════════════════════════════════════════════════ */
.gchat-badge{background:linear-gradient(135deg,#d1fae5,#e0fce7);
  border:1px solid #6ee7b7;border-radius:20px;
  padding:4px 12px;font-size:12px;color:#065f46;font-weight:600}
.email-badge{background:linear-gradient(135deg,#dbeafe,#e0e7ff);
  border:1px solid #93c5fd;border-radius:20px;
  padding:4px 12px;font-size:12px;color:#1e40af;font-weight:600}

/* ═══ DATAFRAME POLISH ══════════════════════════════════════ */
[data-testid="stDataFrame"]{
  border-radius:12px;overflow:hidden;
  box-shadow:0 2px 12px rgba(0,0,0,.06);
}

/* ═══ EXPANDER POLISH ═══════════════════════════════════════ */
[data-testid="stExpander"]{
  border-radius:12px !important;
  border:1px solid rgba(99,102,241,.15) !important;
  box-shadow:0 2px 8px rgba(0,0,0,.04) !important;
}

/* ═══ METRIC CARDS ══════════════════════════════════════════ */
[data-testid="stMetric"]{
  background:white;border-radius:12px;padding:16px;
  box-shadow:0 2px 12px rgba(0,0,0,.06);
  border-left:4px solid #6366f1;
}
[data-testid="stMetricValue"]{font-weight:800;color:#1e3a8a}
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────
#  SESSION STATE
# ─────────────────────────────────────────────────────────────
_ss_defaults = {
    "pri_filter": None, "aud_filter": None, "status_filter": None,
    "ov_checked": [], "rem_checked": [],
    "last_comment_check": None,
    "comment_check_results": {},   # {ticket_id: bool}  True=commented today
}
for k, v in _ss_defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ─────────────────────────────────────────────────────────────
#  AUDIENCE DETECTION
# ─────────────────────────────────────────────────────────────
_AUD_KEYWORDS = {
    "School":        ["school","campus","institute"],
    "Admin":         ["admin","administration","staff"],
    "Teacher":       ["teacher","faculty","instructor","tutor"],
    "Parent":        ["parent","guardian"],
    "Student":       ["student","pupil","learner"],
    "Internal Team": ["internal","team","department","lumos"],
    "Library":       ["library","librarian"],
}

def detect_audience(row) -> str:
    # 1. Check ticketcategories
    cat = str(row.get("ticketcategories") or "").strip().lower()
    for grp in AUDIENCE_GROUPS[:-1]:
        if grp.lower() in cat:
            return grp
    # 2. Scan description + solution for keywords
    text = " ".join([
        str(row.get("description") or ""),
        str(row.get("solution")    or ""),
    ]).lower()
    for grp, kws in _AUD_KEYWORDS.items():
        if any(kw in text for kw in kws):
            return grp
    return "Others"



# ─────────────────────────────────────────────────────────────
#  ROBUST DATE PARSING
# ─────────────────────────────────────────────────────────────
_DATE_FORMATS = [
    "%Y-%m-%d", "%m-%d-%Y", "%d-%m-%Y",
    "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S", "%m-%d-%Y %H:%M:%S",
    "%d-%b-%Y", "%b %d %Y", "%d %b %Y",
]

def parse_date_robust(val):
    """Try every known format; return pd.NaT if nothing works."""
    if not val:
        return pd.NaT
    s = str(val).strip()
    if s in ("", "None", "nan", "0", "0000-00-00", "00-00-0000"):
        return pd.NaT
    for fmt in _DATE_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(s[:10], fmt[:10] if len(fmt) <= 10 else fmt))
        except Exception:
            pass
    try:
        return pd.Timestamp(pd.to_datetime(s, dayfirst=False))
    except Exception:
        pass
    try:
        return pd.Timestamp(pd.to_datetime(s, dayfirst=True))
    except Exception:
        return pd.NaT


_SKIP_COLS = {
    "id", "ticket_no", "assigned_user_id", "smownerid", "smcreatorid",
    "modifiedby", "groupid", "contact_id", "parent_id", "product_id",
}

# Keywords that suggest a field is about expected/closing dates
_DUE_KEYWORDS = ["expected", "close", "closing", "due", "target", "deadline", "finish"]

def find_best_due_field(df: "pd.DataFrame", schema_guess: str) -> tuple[str, int]:
    """
    Find the Expected Closing Date field.
    Strategy: (1) use schema guess if valid, (2) prefer cf_ fields whose NAME
    contains due/close/expected keywords, (3) fall back to most-dates column.
    """
    SKIP_KNOWN = {"modifiedtime", "createdtime", "closedtime",
                  "date_entered", "received_date_str"} | _SKIP_COLS

    def count_dates(col):
        vals = df[col].dropna().astype(str).head(30)
        return sum(1 for v in vals if parse_date_robust(v) is not pd.NaT)

    def name_score(col: str) -> int:
        """Higher = more likely to be the closing date field."""
        c = col.lower()
        if any(kw in c for kw in _DUE_KEYWORDS):
            return 2
        if c.startswith("cf_"):
            return 1
        return 0

    # 1. Schema guess (from Vtiger describe API) — most reliable
    if schema_guess in df.columns and schema_guess not in SKIP_KNOWN:
        n = count_dates(schema_guess)
        if n > 0:
            return schema_guess, n

    # 2. Scan cf_ columns first, then others
    all_cols = [c for c in df.columns if c not in SKIP_KNOWN]
    candidates = []
    for col in all_cols:
        n = count_dates(col)
        if n >= 1:
            candidates.append((col, n, name_score(col)))

    if candidates:
        # Sort: highest name_score first, then most dates
        candidates.sort(key=lambda x: (-x[2], -x[1]))
        return candidates[0][0], candidates[0][1]

    return schema_guess, 0


# ─────────────────────────────────────────────────────────────
#  DATA LOADING  (cached 30 min)
# ─────────────────────────────────────────────────────────────
@st.cache_data(ttl=CFG["cache_ttl"], show_spinner=False)
def load_data() -> dict:
    api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
    api.login()

    due_field  = api.detect_due_date_field()
    status_msg = st.empty()

    def cb(msg):
        status_msg.info(f"⏳ {msg}")

    # Fetch ALL tickets including Closed for complete dashboard counts
    tickets  = api.get_all_tickets(progress_cb=cb, include_closed=False)

    # ── Supplemental fetch: "Wait For Response" tickets ────────────────
    # Vtiger's VTQL parser rejects parentheses in WHERE clauses (raises
    # "Unexpected PARENOPEN"). The combined OR-of-statuses query used by
    # api.get_all_tickets therefore drops certain statuses on some Vtiger
    # builds — most notably "Wait For Response". We work around this by
    # issuing an explicit, paren-free query for that exact status and
    # merging any tickets that get_all_tickets missed.
    cb("Fetching Wait For Response tickets…")
    try:
        _existing_ids = {str(t.get("id", "")).strip() for t in tickets}
        _wfr_offset = 0
        _WFR_PAGE   = 100
        while True:
            _wfr_rows = api.query(
                f"SELECT * FROM HelpDesk "
                f"WHERE ticketstatus = 'Wait For Response' "
                f"ORDER BY modifiedtime DESC LIMIT {_wfr_offset},{_WFR_PAGE}"
            )
            if not _wfr_rows:
                break
            for _r in _wfr_rows:
                _rid = str(_r.get("id", "")).strip()
                if _rid and _rid not in _existing_ids:
                    tickets.append(_r)
                    _existing_ids.add(_rid)
            if len(_wfr_rows) < _WFR_PAGE:
                break
            _wfr_offset += _WFR_PAGE
    except Exception:
        # Non-fatal: if the supplemental fetch fails we still have whatever
        # get_all_tickets returned. We deliberately don't surface a warning
        # to the user since this is a best-effort top-up.
        pass

    cb("Fetching users…")
    users          = api.get_users()
    user_usernames = api.get_user_usernames()   # {user_id: login_username}
    cb("Fetching accounts…")
    accounts = api.get_accounts()
    cb("Loading email map from Google Sheets…")
    email_map, email_source = load_email_map()

    status_msg.success(f"✅ {len(tickets)} tickets loaded")
    time.sleep(0.8)
    status_msg.empty()

    df = pd.DataFrame(tickets)
    if df.empty:
        return {"df": df, "due_field": due_field,
                "email_map": email_map, "email_source": email_source,
                "loaded_at": datetime.now()}

    df["assignee"] = (
        df.get("assigned_user_id", pd.Series(dtype=str))
        .map(users).fillna("Unassigned")
    )
    # Build clickable CRM URLs — encode ticket_no so LinkColumn can display it
    _base = CFG["vtiger_url"].rstrip("/")
    def _ticket_url(row):
        num = str(row["id"]).split("x")[-1] if "x" in str(row["id"]) else str(row["id"])
        tno = str(row.get("ticket_no", "")).strip()
        return f"{_base}/index.php?module=HelpDesk&view=Detail&record={num}#label={tno}"
    df["ticket_url"] = df.apply(_ticket_url, axis=1)
    df["audience_group"] = df.apply(detect_audience, axis=1)
    df["email"]          = df["assignee"].apply(lambda n: lookup_email(n, email_map) or "—")

    df["ticketpriorities"] = df.get("ticketpriorities", pd.Series(dtype=str)).fillna("Normal")
    df["ticketstatus"]     = df.get("ticketstatus",     pd.Series(dtype=str)).fillna("Open")

    # Auto-scan to find the field that actually has date data
    # Apply manual override if set in config
    _override = _load_config_file().get("due_field_override", "").strip()
    if _override and _override in df.columns:
        due_field = _override
    else:
        due_field, _due_count = find_best_due_field(df, due_field)

    raw_due = df.get(due_field, pd.Series(dtype=str))
    df["due_date_val"] = raw_due.apply(parse_date_robust)
    df["modifiedtime"] = pd.to_datetime(
        df.get("modifiedtime", pd.Series(dtype=str)), errors="coerce"
    )
    
    # Add received_date from createdtime
    df["createdtime"] = pd.to_datetime(
        df.get("createdtime", pd.Series(dtype=str)), errors="coerce"
    )
    df["received_date_str"] = df["createdtime"].apply(
        lambda t: t.strftime("%m-%d-%Y") if pd.notna(t) else "—"
    )

    today = pd.Timestamp(date.today())
    df["is_overdue"]        = (
        df["due_date_val"].notna() &
        (df["due_date_val"] < today) &
        (df["ticketstatus"] != "Closed")
    )
    df["days_overdue"]      = df.apply(
        lambda r: max(0, (today - r["due_date_val"]).days) if pd.notna(r["due_date_val"]) else 0, axis=1
    )
    # Track comment count from Vtiger (increases when Comments are added)
    df["noofcomments"] = pd.to_numeric(
        df.get("noofcomments", pd.Series(dtype=str)), errors="coerce"
    ).fillna(0).astype(int)

    df["updated_today"]     = df["modifiedtime"].apply(
        lambda t: t.date() >= date.today() if pd.notna(t) else False
    )
    df["days_since_update"] = df["modifiedtime"].apply(
        lambda t: (date.today() - t.date()).days if pd.notna(t) else 999
    )

    # ── Detect reopened tickets: Condition 1 OR Condition 2 ──────
    _ACTIVE_STATUSES = {"Open","Accepted","In Progress","Wait For Response",
                        "Reassignment Needed"}

    _EMPTY_DATE_VALS = {"", "0", "None", "nan", "0000-00-00", "0000-00-00 00:00:00",
                        "00-00-0000", "01-01-1970", "1970-01-01", "1970-01-01 00:00:00"}

    def _has_date_val(val):
        if val is None or (isinstance(val, float) and val != val):
            return False
        return str(val).strip() not in _EMPTY_DATE_VALS

    # ── Condition 1: ModTracker history ─────────────────────────
    cb("Checking ticket reopen history…")
    reopened_ids = api.get_reopened_ticket_ids()
    cond1_history = df["id"].isin(reopened_ids) if reopened_ids else pd.Series(False, index=df.index)

    # ── Condition 2: "Resolved On Date" via describe API then fallback scan ──
    # Step A: ask describe API for the exact "Resolved On Date" field
    _resolved_field = api.detect_resolved_date_field()   # e.g. 'cf_resolved_date'

    # Step B: fall back to scanning candidate names and ALL cf_ columns
    if not _resolved_field or _resolved_field not in df.columns:
        _candidates = [
            "closedtime", "resolveddate", "cf_resolveddate", "cf_resolved_date",
            "cf_closingdate", "resolution_date", "cf_resolution_date",
            "date_resolved", "cf_date_resolved", "cf_closed_date",
        ] + [c for c in df.columns if c.startswith("cf_")]   # all cf_ fields last

        for _f in dict.fromkeys(_candidates):   # preserve order, deduplicate
            if _f in df.columns and df[_f].apply(_has_date_val).any():
                _resolved_field = _f
                break

    # Step C: build condition 2 mask
    cond2_resolved = (
        df[_resolved_field].apply(_has_date_val)
        if _resolved_field and _resolved_field in df.columns
        else pd.Series(False, index=df.index)
    )

    # Store for display
    _rfield_display = _resolved_field or "closedtime"
    raw_closedtime = df.get(_rfield_display, pd.Series([""] * len(df), index=df.index))
    df["closedtime_str"] = raw_closedtime.apply(
        lambda t: parse_date_robust(t).strftime("%m-%d-%Y") if _has_date_val(t) else "—"
    )
    # Store detected field name for the debug panel
    _reopen_debug = {
        "resolved_field":   _resolved_field or "(none found)",
        "modtracker_count": len(reopened_ids),
        "resolved_count":   int(cond2_resolved.sum()),
    }

    # ── COMBINED: Condition 1 OR Condition 2, AND currently active ──
    df["is_reopened"] = (
        (cond1_history | cond2_resolved) &
        df["ticketstatus"].isin(_ACTIVE_STATUSES)
    )
    # Due date formatted as mm-dd-yyyy for display
    df["due_date_str"] = df["due_date_val"].apply(
        lambda t: t.strftime("%m-%d-%Y") if pd.notna(t) else "—"
    )

    return {
        "df": df, "due_field": due_field,
        "email_map": email_map, "email_source": email_source,
        "user_usernames": user_usernames,
        "users":          users,            # {user_id: display_name} — for comment author lookup
        "reopen_debug": _reopen_debug,
        "loaded_at": datetime.now(),
    }


# ─────────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────────
def fmt_date(ts, fmt="%m-%d-%Y") -> str:
    if pd.isna(ts): return "—"
    try:    return pd.Timestamp(ts).strftime(fmt)
    except: return "—"

def mailto(to, subj, body, label="📧 Send", cls="em-btn"):
    h = (f"mailto:{urllib.parse.quote(to)}"
         f"?subject={urllib.parse.quote(subj)}"
         f"&body={urllib.parse.quote(body)}")
    return f'<a class="{cls}" href="{h}" target="_blank">{label}</a>'

def bcc_all(emails, subj, body, label="📧 BCC All"):
    # Prepend "Good morning manager" greeting; To field is intentionally left
    # blank so the sender can enter the manager's address manually.
    greeting = "Good morning manager,\n\n"
    if not body.startswith(greeting):
        body = greeting + body
    # Use Gmail compose URL so the draft opens directly in Gmail (browser).
    # To is left blank — user fills it in. BCC is pre-populated.
    h = (
        "https://mail.google.com/mail/?view=cm"
        f"&bcc={urllib.parse.quote(','.join(emails))}"
        f"&su={urllib.parse.quote(subj)}"
        f"&body={urllib.parse.quote(body)}"
    )
    return f'<a class="bcc-btn" href="{h}" target="_blank">{label}</a>'

def open_mailto_js(em, subj, body):
    h = (f"mailto:{urllib.parse.quote(em)}"
         f"?subject={urllib.parse.quote(subj)}"
         f"&body={urllib.parse.quote(body)}")
    return f'window.open("{h}");'

def open_crm_url(ticket_id: str, ticket_no: str = "") -> str:
    """Build a direct Vtiger CRM URL for a ticket (uses the existing logged-in session)."""
    base    = CFG["vtiger_url"].rstrip("/")
    num     = str(ticket_id).split("x")[-1] if "x" in str(ticket_id) else str(ticket_id)
    label   = f"#label={ticket_no}" if ticket_no else ""
    return f"{base}/index.php?module=HelpDesk&view=Detail&record={num}{label}"

def open_crm_tickets_js(rows_iter) -> str:
    """
    Return a JS snippet that opens each ticket in a new browser tab,
    staggered by 600 ms so pop-up blockers are not triggered.
    rows_iter: iterable of dicts with keys 'id' and optionally 'ticket_no'
    """
    parts = []
    for i, row in enumerate(rows_iter):
        url = open_crm_url(str(row.get("id", "")), str(row.get("ticket_no", "")))
        parts.append(f'setTimeout(function(){{window.open("{url}","_blank");}},{i*600});')
    return "\n".join(parts)


def overdue_email_body(name, rows_df):
    lines = [f"Dear {name},\n\nThe following ticket(s) are past their expected closing date:\n"]
    for _, r in rows_df.iterrows():
        lines.append(
            f"  • [{r.get('ticket_no','')}] {r.get('ticket_title','')} — Assigned to: {r.get('assignee','')}\n"
            f"    Priority: {r.get('ticketpriorities','')} | Status: {r.get('ticketstatus','')}\n"
            f"    Expected Close: {r.get('due_date_str','—')} ({r.get('days_overdue',0)} days overdue)\n"
        )
    lines.append("\nPlease update the ticket at the earliest.\n\nRegards,\nLumos Learning Support Team")
    return "\n".join(lines)

def reminder_email_body(name, rows_df):
    lines = [f"Dear {name},\n\nPlease add a comment update to the following ticket(s) today:\n"]
    for _, r in rows_df.iterrows():
        lines.append(
            f"  • [{r.get('ticket_no','')}] {r.get('ticket_title','')}\n"
            f"    Priority: {r['ticketpriorities']} | Status: {r['ticketstatus']}\n"
        )
    lines.append(
        "\nPlease add a comment in the ticket's Comments section today.\n"
        "Reminders will continue every 2 hours until a comment is posted.\n"
        "\nRegards,\nLumos Learning Support Team"
    )
    return "\n".join(lines)

def _safe_int(val):
    """Safely convert noofcomments (possibly NaN/None) to int."""
    try:
        v = float(str(val)) if val is not None else 0.0
        return 0 if (v != v) else int(v)   # nan check: v != v is True only for nan
    except Exception:
        return 0


def _assignee_commented_today(api, ticket_dict: dict, user_usernames: dict,
                              baseline_map: dict | None = None) -> bool:
    """Return True ONLY if the ticket assignee themselves posted a comment today.

    Strict attribution: we use only the ModComments API, which returns each
    comment's author. A noofcomments-delta heuristic is deliberately NOT used
    here because it would also fire on comments from customers, managers, or
    any other team member — we need to confirm the comment was made by the
    assigned user (e.g. if a ticket is assigned to "Krupa A", "Krupa A" must
    be the one who posted today's comment).

    The `baseline_map` parameter is accepted for backward compatibility but
    intentionally unused — strict attribution requires the API check.

    Any API failure is treated as "no update" so we err on the side of
    sending the reminder.
    """
    tid = str(ticket_dict.get("id", "")).strip()
    if not tid:
        return False

    # ModComments API — verifies BOTH that a comment was posted today AND
    # that the commenter is the assigned user. Auto-comments posted by
    # this portal (reminder/escalation logs) are stripped first, otherwise
    # sending a reminder would falsely mark the ticket as "updated".
    try:
        comments = api.get_ticket_comments(tid)
        comments = _filter_out_auto_reminders(comments)
        return bool(VtigerAPI.assignee_commented_today(
            ticket_dict, comments, user_usernames,
        ))
    except Exception:
        return False


# Substrings that identify *portal-generated* automatic comments — the log
# entries this app posts back into Vtiger whenever a reminder or escalation
# is sent (e.g. "Informed Krupa A to provide an update on this ticket.").
#
# These must be stripped before running the assignee-commented check,
# otherwise sending a reminder would itself flag the ticket as "updated".
# If you add a new auto-comment template anywhere in this file, add a
# matching marker substring here.
_AUTO_REMINDER_MARKERS = (
    "to provide an update on this ticket",
    "Escalated the ticket to their manager as there are no updates",
)


def _is_auto_reminder_comment(text: str) -> bool:
    """True if the comment text was posted by the portal itself, not a human."""
    if not text:
        return False
    t = str(text).strip()
    return any(m in t for m in _AUTO_REMINDER_MARKERS)


def _filter_out_auto_reminders(comments: list) -> list:
    """Return the comments list with portal-generated reminder/escalation logs removed."""
    if not comments:
        return []
    out = []
    for c in comments:
        text, _aid, _dt = _extract_comment_fields(c)
        if not _is_auto_reminder_comment(text):
            out.append(c)
    return out


def _extract_comment_fields(c: dict) -> tuple[str, str, "datetime | None"]:
    """Pull (text, author_id, dt) from a Vtiger ModComments dict.

    Vtiger field naming varies between builds — try several common keys
    so the helper works across most installations without crashing.
    """
    if not isinstance(c, dict):
        return ("", "", None)

    text = (
        c.get("commentcontent")
        or c.get("comments")
        or c.get("comment")
        or ""
    )
    text = str(text).strip()

    author_id = (
        c.get("assigned_user_id")
        or c.get("userid")
        or c.get("creator")
        or c.get("smcreatorid")
        or ""
    )
    author_id = str(author_id).strip()

    raw_dt = c.get("createdtime") or c.get("modifiedtime") or ""
    dt = None
    if raw_dt:
        try:
            dt = datetime.fromisoformat(str(raw_dt).replace(" ", "T"))
        except Exception:
            dt = None

    return (text, author_id, dt)


def _resolve_author(author_id: str, users_map: dict, user_usernames: dict) -> str:
    """Map a Vtiger user id to a human-readable name with safe fallbacks."""
    if not author_id:
        return "Unknown"
    return (
        users_map.get(author_id)
        or user_usernames.get(author_id)
        or author_id   # last-resort fallback: show the raw id
    )


def _format_latest_comment(comments: list, users_map: dict,
                           user_usernames: dict, max_chars: int = 120) -> str:
    """Build "<Author>: <first max_chars of text>" for the most recent comment.

    Returns "No comments yet" if the list is empty / unparseable.
    Used as a single compact column in the Daily Reminders table.
    """
    if not comments:
        return "No comments yet"

    # Find the most recent comment by createdtime
    parsed = []
    for c in comments:
        text, aid, dt = _extract_comment_fields(c)
        parsed.append((dt, text, aid))
    parsed.sort(key=lambda t: t[0] or datetime.min, reverse=True)

    dt, text, aid = parsed[0]
    if not text and not aid:
        return "No comments yet"

    author = _resolve_author(aid, users_map, user_usernames)
    preview = text.replace("\n", " ").replace("\r", " ")
    if len(preview) > max_chars:
        preview = preview[:max_chars].rstrip() + "…"
    return f"{author}: {preview}" if preview else f"{author}: (empty comment)"


def show_ticket_table(sub: pd.DataFrame, extra_cols: list | None = None, editable_email: bool = False):
    if sub.empty:
        st.info("No tickets found.")
        return
    base = ["ticket_no","ticket_title","assignee","email","ticketpriorities",
            "ticketstatus","due_date_str","description"]
    cols = [c for c in base + (extra_cols or []) if c in sub.columns]
    out  = sub[cols].copy()

    # Replace ticket_no values with ticket_url so Ticket # becomes a link
    if "ticket_url" in sub.columns:
        out["ticket_no"] = sub["ticket_url"].values

    rename = {
        "ticket_no":"Ticket #","ticket_title":"Title","assignee":"Assignee",
        "email":"Email","ticketpriorities":"Priority","ticketstatus":"Status",
        "due_date_str":"Expected Close","description":"Description",
        "days_overdue":"Days Overdue","last_comment_str":"Last Comment",
        "last_comment_preview":"Latest Comment",
    }
    out_renamed = out.rename(columns=rename)

    col_cfg = {
        "Ticket #": st.column_config.LinkColumn(
            "Ticket #", display_text=r"#label=(.+)$", width="small"
        )
    }

    if editable_email:
        edited = st.data_editor(
            out_renamed, use_container_width=True, hide_index=True,
            column_config=col_cfg,
            disabled=[c for c in out_renamed.columns if c not in ("Email",)],
            key=f"ticket_table_{id(sub)}"
        )
        for idx, row in edited.iterrows():
            if "Email" in row and idx < len(sub):
                sub.iloc[idx, sub.columns.get_loc("email")] = row["Email"]
    else:
        st.dataframe(out_renamed, use_container_width=True, hide_index=True,
                     column_config=col_cfg)

def group_by_email(sub: pd.DataFrame):
    groups: dict = {}
    no_email: list = []
    for _, row in sub.iterrows():
        nm, em = row["assignee"], row["email"]
        if em and em != "—":
            if em not in groups:
                groups[em] = {"name": nm, "rows": []}
            groups[em]["rows"].append(row)
        else:
            no_email.append(nm)
    return groups, no_email


def smtp_configured() -> bool:
    return bool(CFG.get("smtp_user") and CFG.get("smtp_pass"))


def _sanitise_smtp_host(host: str) -> str:
    """
    Guard against smtp_host being set to an email address (a common
    misconfiguration).  If the value contains '@', fall back to smtp.gmail.com.
    """
    if not host or "@" in host:
        return "smtp.gmail.com"
    return host


def send_smtp_email(to: str, subject: str, body: str) -> tuple[bool, str]:
    """Send an email directly via SMTP. Returns (success, error_msg)."""
    try:
        msg              = MIMEMultipart()
        from_addr        = CFG.get("smtp_from") or CFG.get("smtp_user", "")
        msg["From"]      = from_addr
        msg["To"]        = to
        msg["Subject"]   = subject
        msg.attach(MIMEText(body, "plain"))
        with smtplib.SMTP(_sanitise_smtp_host(CFG["smtp_host"]), CFG["smtp_port"], timeout=20) as srv:
            srv.ehlo()
            srv.starttls()
            srv.login(CFG["smtp_user"], CFG["smtp_pass"])
            srv.sendmail(from_addr, to, msg.as_string())
        return True, ""
    except smtplib.SMTPAuthenticationError:
        return False, (
            "Gmail rejected the password (535 BadCredentials). "
            "Gmail requires a 16-character App Password, NOT your regular Gmail password. "
            "Go to: myaccount.google.com → Security → 2-Step Verification → App passwords → "
            "create one for 'Mail / Windows Computer' → paste the 16-char code as App Password in SMTP Settings."
        )
    except Exception as exc:
        return False, str(exc)


# ─────────────────────────────────────────────────────────────
#  SIDEBAR
# ─────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(f"""
    <div style="display:flex;align-items:center;gap:12px;padding:4px 0 12px">
      <div><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="44" height="44"><ellipse cx="32" cy="42" rx="14" ry="12" fill="#60a5fa"/><ellipse cx="14" cy="28" rx="7" ry="9" fill="#60a5fa"/><ellipse cx="24" cy="22" rx="7" ry="9" fill="#60a5fa"/><ellipse cx="40" cy="22" rx="7" ry="9" fill="#60a5fa"/><ellipse cx="50" cy="28" rx="7" ry="9" fill="#60a5fa"/><ellipse cx="32" cy="43" rx="9" ry="7" fill="#93c5fd" opacity="0.5"/></svg></div>
      <div>
        <div style="font-size:15px;font-weight:700;color:#fff;line-height:1.2">Lumos Learning</div>
        <div style="font-size:11px;color:#94a3b8;margin-top:3px">Ticketing Portal</div>
      </div>
    </div>
    """, unsafe_allow_html=True)
    st.divider()
    page = st.radio("Navigate", [
        "📊 Dashboard",
        "🔔 Overdue Alerts",
        "📅 Daily Reminders",
    ], label_visibility="collapsed")
    st.divider()
    if st.button("⚡ Force Refresh", use_container_width=True):
        st.cache_data.clear()
        st.session_state["comment_check_results"] = {}
        st.session_state["last_comment_check"]    = None
        st.rerun()

    st.divider()

    with st.expander("✉️ SMTP Settings (for bulk send)"):
        st.markdown("""
<small>
⚠️ <b>Gmail requires an App Password</b> — your regular password won't work.<br>
<b>How to create one:</b><br>
1. <a href="https://myaccount.google.com/security" target="_blank">myaccount.google.com → Security</a><br>
2. Enable <b>2-Step Verification</b> (if not already on)<br>
3. Search for <b>"App passwords"</b> at the top<br>
4. Select App: <i>Mail</i>, Device: <i>Windows Computer</i> → <b>Generate</b><br>
5. Copy the <b>16-character code</b> and paste it as the App Password below.
</small>
""", unsafe_allow_html=True)
        st.markdown("---")
        _smtp_h  = st.text_input("SMTP Host",     value=CFG["smtp_host"],  key="smtp_host_in")
        _smtp_p  = st.number_input("SMTP Port",   value=CFG["smtp_port"],  key="smtp_port_in", step=1)
        _smtp_u  = st.text_input("Gmail / User",  value=CFG["smtp_user"],  key="smtp_user_in")
        _smtp_pw = st.text_input("App Password (16 chars)",  value=CFG["smtp_pass"],  key="smtp_pass_in",  type="password")
        _smtp_fr = st.text_input("From Address",  value=CFG["smtp_from"],  key="smtp_from_in",
                                  placeholder="Lumos Learning Support <you@gmail.com>")
        _test_to = st.text_input("Test recipient email", placeholder="you@gmail.com", key="smtp_test_to")
        _col_save, _col_test = st.columns(2)
        if _col_save.button("💾 Save SMTP", use_container_width=True, key="save_smtp"):
            _smtp_h_clean = _sanitise_smtp_host(_smtp_h)
            _save_config_file({
                "smtp_host": _smtp_h_clean, "smtp_port": int(_smtp_p),
                "smtp_user": _smtp_u, "smtp_pass": _smtp_pw, "smtp_from": _smtp_fr,
            })
            CFG["smtp_host"] = _smtp_h_clean
            CFG["smtp_port"] = int(_smtp_p)
            CFG["smtp_user"] = _smtp_u
            CFG["smtp_pass"] = _smtp_pw
            CFG["smtp_from"] = _smtp_fr
            st.success("SMTP settings saved.")

        if _col_test.button("📨 Send Test Email", use_container_width=True, key="test_smtp"):
            # Use the sidebar inputs directly (may not be saved yet)
            _test_cfg_orig = {k: CFG[k] for k in ("smtp_host","smtp_port","smtp_user","smtp_pass","smtp_from")}
            CFG["smtp_host"] = _sanitise_smtp_host(_smtp_h)
            CFG["smtp_port"] = int(_smtp_p)
            CFG["smtp_user"] = _smtp_u
            CFG["smtp_pass"] = _smtp_pw
            CFG["smtp_from"] = _smtp_fr or _smtp_u
            _test_target = _test_to.strip() if _test_to and "@" in _test_to else _smtp_u
            if not _test_target:
                st.warning("Enter a test recipient email above.")
            else:
                _ok_t, _err_t = send_smtp_email(
                    _test_target,
                    "✅ Lumos Portal — SMTP Test",
                    "This is a test email from the Lumos Learning Ticketing Portal.\n\nSMTP is working correctly!",
                )
                if _ok_t:
                    st.success(f"✅ Test email sent to {_test_target}. Check your inbox!")
                else:
                    st.error(f"❌ Test failed: {_err_t}")
            # Restore original CFG values (user hasn't clicked Save yet)
            CFG.update(_test_cfg_orig)



# ─────────────────────────────────────────────────────────────
#  LOAD DATA
# ─────────────────────────────────────────────────────────────
try:
    with st.spinner("Loading from Vtiger CRM…"):
        data         = load_data()
        df             = data["df"]
        due_field      = data["due_field"]
        email_source   = data.get("email_source", "unknown")
        user_usernames = data.get("user_usernames", {})
        users_map      = data.get("users", {})   # {user_id: display_name}
        _reopen_debug  = data.get("reopen_debug", {})
        loaded_at      = data["loaded_at"]
except Exception as e:
    st.error(f"**Connection Error:** {e}")
    st.stop()

if df.empty:
    st.warning("No tickets returned from Vtiger CRM.")
    st.stop()




# ═════════════════════════════════════════════════════════════
#  PAGE 1 ─ DASHBOARD
# ═════════════════════════════════════════════════════════════
if page == "📊 Dashboard":
    st.title("📊 Dashboard")

    pri_counts    = df["ticketpriorities"].value_counts()
    status_counts = df["ticketstatus"].value_counts()
    aud_counts    = df["audience_group"].value_counts()

    # ── PRIORITY CARDS ───────────────────────────────────────
    st.subheader("Tickets by Priority")
    st.caption("Click **View** to see tickets for that priority ↓")
    css_map = {"Urgent":"pri-U","High":"pri-H","Normal":"pri-N","Low":"pri-L"}
    p_cols  = st.columns(4)
    for i, pri in enumerate(PRIORITY_ORDER):
        cnt = int(pri_counts.get(pri, 0))
        with p_cols[i]:
            st.markdown(
                f'<div class="pri-card {css_map[pri]}">'
                f'<div class="num">{cnt}</div><div class="lbl">{pri}</div></div>',
                unsafe_allow_html=True,
            )
            if st.button("View", key=f"p_{pri}", use_container_width=True):
                st.session_state.pri_filter    = None if st.session_state.pri_filter == pri else pri
                st.session_state.aud_filter    = None
                st.session_state.status_filter = None

    if st.session_state.pri_filter:
        sel      = st.session_state.pri_filter
        filtered = df[df["ticketpriorities"] == sel]
        st.markdown(
            f'<div class="filter-banner">🔍 <b>{sel} Priority</b> — '
            f'{len(filtered)} ticket(s) &nbsp; <small>(click same button to close)</small></div>',
            unsafe_allow_html=True)
        show_ticket_table(filtered, editable_email=True)

    st.divider()

    # ── STATUS CARDS ─────────────────────────────────────────
    st.subheader("Tickets by Status")
    s_cols = st.columns(len(STATUS_ORDER))
    for i, st_val in enumerate(STATUS_ORDER):
        cnt = int(status_counts.get(st_val, 0))
        with s_cols[i]:
            st.metric(st_val, cnt)
            if st.button("View", key=f"s_{st_val}", use_container_width=True):
                st.session_state.status_filter = None if st.session_state.status_filter == st_val else st_val
                st.session_state.pri_filter    = None
                st.session_state.aud_filter    = None

    if st.session_state.status_filter:
        sel      = st.session_state.status_filter
        filtered = df[df["ticketstatus"] == sel]
        st.markdown(
            f'<div class="filter-banner">🔍 Status: <b>{sel}</b> — {len(filtered)} ticket(s)</div>',
            unsafe_allow_html=True)
        show_ticket_table(filtered, editable_email=True)

    st.divider()

    # ── AUDIENCE TILES ───────────────────────────────────────
    st.subheader("🏢 Tickets by Audience")
    st.caption("Click **View** to see tickets for that audience group ↓")
    rows_4 = [AUDIENCE_GROUPS[i:i+4] for i in range(0, len(AUDIENCE_GROUPS), 4)]
    for row in rows_4:
        a_cols = st.columns(4)
        for j, grp in enumerate(row):
            cnt = int(aud_counts.get(grp, 0))
            with a_cols[j]:
                st.markdown(
                    f'<div class="aud-card">'
                    f'<div class="num">{cnt}</div><div class="lbl">{grp}</div></div>',
                    unsafe_allow_html=True)
                if st.button("View", key=f"a_{grp}", use_container_width=True):
                    st.session_state.aud_filter    = None if st.session_state.aud_filter == grp else grp
                    st.session_state.pri_filter    = None
                    st.session_state.status_filter = None

    if st.session_state.aud_filter:
        sel      = st.session_state.aud_filter
        filtered = df[df["audience_group"] == sel]
        st.markdown(
            f'<div class="filter-banner">🔍 Audience: <b>{sel}</b> — {len(filtered)} ticket(s)</div>',
            unsafe_allow_html=True)
        show_ticket_table(filtered, editable_email=True)

    st.divider()
    _dash_col1, _dash_col2 = st.columns([1, 1])

    with _dash_col1:
        c1,c2,c3 = st.columns(3)
        c1.metric("Total Tickets", len(df))
        c2.metric("Overdue", int(df["is_overdue"].sum()))
        c3.metric("Total Open", len(df))

        with st.expander("🔧 Field & Email Detection"):
            has_due   = df["due_date_val"].notna().any()
            n_parsed  = int(df["due_date_val"].notna().sum())
            n_overdue = int(df["is_overdue"].sum())
            if has_due:
                st.success(f"✅ Due-date field: `{due_field}` — {n_parsed} dates parsed, {n_overdue} overdue")
                # Show sample raw vs parsed values
                sample_df = df[df["due_date_val"].notna()][
                    [due_field, "due_date_val", "is_overdue"]
                ].head(5).copy()
                sample_df["due_date_val"] = sample_df["due_date_val"].apply(
                    lambda t: t.strftime("%m-%d-%Y") if pd.notna(t) else "—"
                )
                sample_df = sample_df.rename(columns={
                    due_field: "Raw value from Vtiger",
                    "due_date_val": "Parsed date",
                    "is_overdue": "Overdue?",
                })
                st.dataframe(sample_df, width='stretch', hide_index=True)
            else:
                st.error(
                    f"❌ No dates found in field `{due_field}`. "
                    "Overdue detection is inactive."
                )
                # Show all columns with sample values so user can identify the right field
                st.write("**Columns in ticket data (first non-null value):**")
                col_samples = {
                    col: str(df[col].dropna().iloc[0])[:40]
                    for col in df.columns
                    if df[col].notna().any() and col not in ("description","solution","id")
                }
                st.json(col_samples)
            matched   = (df["email"] != "—").sum()
            unmatched = (df["email"] == "—").sum()
            st.write(f"Email map: **{matched}** matched · **{unmatched}** unmatched")
            if unmatched:
                names = df[df["email"] == "—"]["assignee"].unique().tolist()[:15]
                st.write("Unmatched: " + ", ".join(f"`{n}`" for n in names))

    # ── REOPENED TICKETS — second column ─────────────────────
    with _dash_col2:
        _reopened_df = df[df.get("is_reopened", pd.Series(False, index=df.index))].copy().reset_index(drop=True) if "is_reopened" in df.columns else pd.DataFrame()
        n_reopened = len(_reopened_df)

        st.markdown(
            f"""<div style="background:linear-gradient(135deg,#fff 60%,#fdf4ff 100%);
                 border-left:4px solid #a855f7;border-radius:10px;
                 padding:14px 18px;margin-bottom:12px;
                 box-shadow:0 2px 10px rgba(168,85,247,.1)">
              <span style="font-size:16px;font-weight:800;color:#7e22ce">
                🔄 Reopened Tickets — {n_reopened}
              </span>
              <div style="font-size:12px;color:#9333ea;margin-top:3px">
                Tickets previously <strong>Closed</strong> and moved back to an active status
                (Open / Accepted / In Progress / Wait For Response / Reassignment Needed).
              </div>
            </div>""",
            unsafe_allow_html=True,
        )

        if _reopened_df.empty:
            st.info("✅ No reopened tickets at this time.")
        else:
            _icons = {"Urgent":"🔴","High":"🟠","Normal":"🔵","Low":"🟢"}
            for _pri in PRIORITY_ORDER:
                _grp = _reopened_df[_reopened_df["ticketpriorities"] == _pri].copy().reset_index(drop=True)
                if _grp.empty: continue
                with st.expander(f"{_icons.get(_pri,'⚪')} {_pri} ({len(_grp)})",
                                 expanded=_pri in ("Urgent","High")):
                    _cols = [c for c in ["ticket_no","ticket_title","assignee","email",
                                         "ticketpriorities","ticketstatus","closedtime_str",
                                         "due_date_str"] if c in _grp.columns]
                    _out = _grp[_cols].copy()
                    if "ticket_url" in _grp.columns:
                        _out["ticket_no"] = _grp["ticket_url"].values
                    _out = _out.rename(columns={
                        "ticket_no":"Ticket #","ticket_title":"Title","assignee":"Assignee",
                        "email":"Email","ticketpriorities":"Priority","ticketstatus":"Current Status",
                        "closedtime_str":"Previously Closed On","due_date_str":"Expected Close",
                    })
                    st.dataframe(_out, use_container_width=True, hide_index=True,
                                 column_config={"Ticket #": st.column_config.LinkColumn(
                                     "Ticket #", display_text=r"#label=(.+)$", width="small")})

# ═════════════════════════════════════════════════════════════
#  PAGE 3 ─ OVERDUE ALERTS
# ═════════════════════════════════════════════════════════════
elif page == "🔔 Overdue Alerts":
    st.title("🔔 Overdue Alerts")


    # ── Due-date field diagnostic (visible, with manual override) ──────
    n_with_date = int(df["due_date_val"].notna().sum())
    n_overdue   = int(df["is_overdue"].sum())

    # Field override — hidden in a collapsed settings expander
    with st.expander("⚙️ Field Settings", expanded=(n_with_date == 0)):
        if n_with_date == 0:
            st.error(f"❌ No dates found in field `{due_field}`. Enter the correct Vtiger field name below.")
        col_a, col_b = st.columns([3,1])
        field_input = col_a.text_input(
            "Expected Closing Date field name override",
            value=_load_config_file().get("due_field_override",""),
            placeholder="e.g. cf_expected_date",
            key="ov_field_input",
        )
        if col_b.button("💾 Save & Reload", use_container_width=True, key="ov_save_field"):
            _save_config_file({"due_field_override": field_input.strip()})
            st.cache_data.clear()
            st.rerun()

    diag_cols = st.columns(4)
    diag_cols[0].metric("Total Tickets", len(df))
    diag_cols[1].metric("Have Due Date", n_with_date)
    diag_cols[2].metric("Overdue",       n_overdue)
    diag_cols[3].metric("No Date Set",   len(df) - n_with_date)

    if n_with_date == 0:
        st.error("❌ No Expected Closing Dates found. Use the expander above to set the correct field.")
        st.stop()

    overdue = df[df["is_overdue"]].copy().reset_index(drop=True)

    if overdue.empty:
        st.warning(
            f"⚠️ No overdue tickets found. {n_with_date} ticket(s) have a due date set, "
            "but none are earlier than today's date. "
            f"Using field: `{due_field}`"
        )
        # Show sample of due dates so user can verify they look correct
        with st.expander("🔍 Show sample due dates from your tickets"):
            sample = df[df["due_date_val"].notna()][
                ["ticket_no","ticket_title","ticketstatus","due_date_str","due_date_val"]
            ].head(10).copy()
            sample["due_date_val"] = sample["due_date_val"].apply(
                lambda t: t.strftime("%m-%d-%Y") if pd.notna(t) else "—"
            )
            st.dataframe(sample.rename(columns={
                "ticket_no":"Ticket #","ticket_title":"Title","ticketstatus":"Status",
                "due_date_str":"Expected Close (display)","due_date_val":"Parsed Date",
            }), use_container_width=True, hide_index=True)
        st.stop()

    # ── Notification routing explanation ─────────────────────
    col_a, col_b = st.columns(2)
    col_a.markdown(
        '<span class="email-badge">📧 Email → Urgent & High priority</span>',
        unsafe_allow_html=True)
    col_b.markdown(
        '<span class="email-badge">📧 Email → Normal & Low priority</span>',
        unsafe_allow_html=True)
    st.markdown("")

    # ── Priority-based tabs ───────────────────────────────────
    tab_uh, tab_nl = st.tabs(["🔴🟠 Urgent & High (Email)", "🔵🟢 Normal & Low (Email)"])

    def overdue_ui(subset: pd.DataFrame, send_mode: str, tab_key: str):
        """Reusable UI for selecting and notifying overdue ticket holders."""
        if subset.empty:
            st.info("No overdue tickets in this group.")
            return

        subset = subset.copy().reset_index(drop=True)   # ensure clean 0-based index

        st.info(f"**{len(subset)} ticket(s).** Select rows and send email notifications below.")

        # ── Build display table ───────────────────────────────
        disp_cols = [c for c in ["ticket_no","ticket_title","assignee","email",
                                 "ticketpriorities","ticketstatus","due_date_str","days_overdue"]
                     if c in subset.columns]
        disp = subset[disp_cols].copy()

        # Replace ticket_no with ticket_url so Ticket # column is a clickable link
        if "ticket_url" in subset.columns:
            disp["ticket_no"] = subset["ticket_url"].values

        disp = disp.rename(columns={
            "ticket_no":"Ticket #","ticket_title":"Title","assignee":"Assignee",
            "email":"Email","ticketpriorities":"Priority","ticketstatus":"Status",
            "due_date_str":"Expected Close","days_overdue":"Days Overdue",
        })
        disp.insert(0, "✅ Select", True)

        # Select All / Deselect All
        sc, dc, _ = st.columns([1,1,5])
        sel_all = sc.button("☑ Select All",   key=f"sa_{tab_key}")
        des_all = dc.button("☐ Deselect All", key=f"da_{tab_key}")

        ck_key = f"ov_ck_{tab_key}"
        if ck_key not in st.session_state or len(st.session_state[ck_key]) != len(disp):
            st.session_state[ck_key] = [True] * len(disp)
        if sel_all: st.session_state[ck_key] = [True]  * len(disp)
        if des_all: st.session_state[ck_key] = [False] * len(disp)
        disp["✅ Select"] = st.session_state[ck_key]

        # ── Editable table ────────────────────────────────────
        _col_cfg = {
            "✅ Select": st.column_config.CheckboxColumn("Select", default=True, width="small"),
            "Ticket #":  st.column_config.LinkColumn("Ticket #", display_text=r"#label=(.+)$", width="small"),
        }
        edited = st.data_editor(
            disp, use_container_width=True, hide_index=True,
            column_config=_col_cfg,
            disabled=[c for c in disp.columns if c not in ("✅ Select", "Email")],
            key=f"ed_{tab_key}",
        )
        st.session_state[ck_key] = edited["✅ Select"].tolist()

        # ── Build sel_df from the *edited* dataframe directly ─
        # This guarantees any in-table email edits are honoured.
        sel_edited = edited[edited["✅ Select"]].copy()
        st.caption(f"{len(sel_edited)} of {len(subset)} selected")

        if sel_edited.empty:
            return

        # Reconstruct a working sel_df using edited values (incl. edited emails)
        sel_df = sel_edited.rename(columns={
            "Ticket #":"ticket_no","Title":"ticket_title","Assignee":"assignee",
            "Email":"email","Priority":"ticketpriorities","Status":"ticketstatus",
            "Expected Close":"due_date_str","Days Overdue":"days_overdue",
        })
        # Inject ticket IDs from the original subset (needed for API comment posting)
        if "id" in subset.columns:
            sel_df["id"] = subset.loc[sel_edited.index, "id"].values

        st.divider()

        # ── Shared email-sending UI ───────────────────────────
        st.subheader("📧 Email Notifications")
        groups, no_email = group_by_email(sel_df)

        # ── Manual email entry for missing addresses ─────────
        if no_email:
            st.warning(
                f"⚠️ Email not found automatically for: **{', '.join(set(no_email))}**  \n"
                "Enter email addresses below to include them in notifications."
            )
            manual_emails: dict[str, str] = {}
            for nm in sorted(set(no_email)):
                key = f"manual_email_{nm.replace(' ','_')}"
                val = st.text_input(
                    f"Email for {nm}",
                    placeholder=f"Enter email for {nm}…",
                    key=key,
                )
                if val and "@" in val:
                    manual_emails[nm] = val.strip()
            # Inject manually entered emails back into sel_df
            for idx, row in sel_df.iterrows():
                if row["assignee"] in manual_emails and row["email"] == "—":
                    sel_df.at[idx, "email"] = manual_emails[row["assignee"]]
            # Rebuild groups with updated emails
            groups, no_email = group_by_email(sel_df)

        # ── Skip tickets where the assignee has already commented today ──
        # Per-ticket check uses two signals (matching the Daily Reminders page):
        #   1. noofcomments delta vs start-of-day baseline
        #   2. ModComments API — assignee posted a comment today
        # Tickets where either signal is true are excluded from the email and
        # escalation list. Results are cached in session_state so the user
        # can hit the action buttons without re-running the check.
        _chk_state_key = f"ov_assignee_commented_{tab_key}"
        _chk_btn_col, _chk_info_col = st.columns([2, 5])
        if _chk_btn_col.button(
            "🔍 Check assignee updates",
            key=f"ov_assignee_chk_{tab_key}",
            use_container_width=True,
            help=(
                "For each selected ticket, verify whether the assignee has "
                "already updated the comment today. Tickets with an assignee "
                "update will be excluded from email and escalation actions."
            ),
        ):
            _chk_api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
            _chk_api.login()
            _chk_baseline = st.session_state.get("noofcomments_baseline", {})
            _chk_results: dict[str, bool] = {}
            _chk_prog = st.progress(0, "Checking comment updates…")
            _chk_rows = list(sel_df.iterrows())
            for _ci, (_, _crow) in enumerate(_chk_rows):
                _ctid = str(_crow.get("id", "")).strip()
                if _ctid:
                    _chk_results[_ctid] = _assignee_commented_today(
                        _chk_api, _crow.to_dict(), user_usernames, _chk_baseline,
                    )
                _chk_prog.progress(
                    (_ci + 1) / max(1, len(_chk_rows)),
                    f"Checked {_ci + 1}/{len(_chk_rows)}…",
                )
            _chk_prog.empty()
            st.session_state[_chk_state_key] = _chk_results

        _chk_results = st.session_state.get(_chk_state_key, {})
        if _chk_results:
            _commented_ids = {tid for tid, c in _chk_results.items() if c}
            if _commented_ids:
                _before = len(sel_df)
                sel_df = sel_df[
                    ~sel_df["id"].astype(str).isin(_commented_ids)
                ].copy().reset_index(drop=True)
                _excluded = _before - len(sel_df)
                _chk_info_col.success(
                    f"✅ Excluding {_excluded} ticket(s) — "
                    "assignee has already updated the comment today."
                )
                # Rebuild groups from the filtered list
                groups, no_email = group_by_email(sel_df)
            else:
                _chk_info_col.info(
                    "⚠️ No assignee updates detected — all selected tickets "
                    "will be included in the email reminder list."
                )

        if sel_df.empty or not groups:
            if _chk_results and not sel_df.empty:
                # Edge case: filtered tickets exist but none have valid emails
                st.info(
                    "No recipients with a valid email after filtering. "
                    "Enter emails above to proceed."
                )
            elif _chk_results:
                st.success(
                    "✅ All selected tickets have already been updated by their "
                    "assignees today — no email or escalation needed."
                )
            else:
                st.info("No recipients with a valid email. Enter emails above to proceed.")
            return

        # Recipient summary table
        st.dataframe(pd.DataFrame([
            {"Assignee": info["name"], "Email": em, "Tickets": len(info["rows"])}
            for em, info in groups.items()
        ]), use_container_width=True, hide_index=True)

        all_em  = list(groups.keys())
        subj_b  = "Action Required: Overdue Support Tickets"
        body_b  = (
            "Dear Team,\n\nThe following overdue tickets require immediate attention:\n\n"
            + "\n".join(
                f"  • [{r.get('ticket_no','')}] ({r.get('assignee','Unassigned')})"
                f" — {r.get('ticket_title','')}"
                f" [{r.get('days_overdue',0)} day(s) overdue]"
                for _, r in sel_df.iterrows()
            )
            + "\n\nKindly update and close these tickets at the earliest.\n\nRegards,\nLumos Learning Support"
        )

        # ── BCC All Recipients ────────────────────────────────
        # Collects every valid email from the SELECTED rows only into BCC,
        # leaving the To field empty so the sender can fill in a recipient manually.
        _bcc_all_emails = sorted(set(
            str(em) for em in sel_df["email"].tolist()
            if em and str(em) not in ("—", "nan", "") and "@" in str(em)
        ))
        _bcc_all_subj = "Action Required: Overdue Support Tickets"
        _bcc_all_body = (
            "Good morning manager,\n\nThe following tickets are past their expected closing dates:\n\n"
            + "\n".join(
                f"  • [{r.get('ticket_no','')}] ({r.get('assignee','Unassigned')})"
                f" — {r.get('ticket_title','')}"
                f" [{int(r.get('days_overdue', 0))} day(s) overdue]"
                for _, r in sel_df.iterrows()
            )
            + "\n\nKindly update and close these tickets at the earliest."
            "\n\nRegards,\nLumos Learning Support"
        )
        if _bcc_all_emails:
            _ov_bcc_col, _ov_esc_col = st.columns([1, 1])
            _ov_bcc_col.markdown(
                bcc_all(
                    _bcc_all_emails, _bcc_all_subj, _bcc_all_body,
                    f"📧 BCC All Recipients ({len(_bcc_all_emails)})",
                ),
                unsafe_allow_html=True,
            )
            _ov_bcc_col.caption(
                "Opens a Gmail draft — enter the manager's address in To, "
                "edit the body if needed, then send."
            )
            if _ov_esc_col.button(
                "✅ Mark as Escalated",
                key=f"ov_escalate_{tab_key}",
                use_container_width=True,
                help="Posts an escalation comment on every selected ticket in Vtiger",
            ):
                _esc_api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                _esc_api.login()
                _esc_ok, _esc_fail = 0, 0
                for _, _escrow in sel_df.iterrows():
                    _ok_esc, _ = _esc_api.add_ticket_comment(
                        _escrow.get("id", ""),
                        "Escalated the ticket to their manager as there are no updates.",
                    )
                    if _ok_esc:
                        _esc_ok += 1
                    else:
                        _esc_fail += 1
                if _esc_ok:
                    st.success(
                        f"✅ Escalation comment posted on {_esc_ok} ticket(s)."
                        + (f" ({_esc_fail} failed)" if _esc_fail else "")
                    )
                else:
                    st.error("❌ Could not post escalation comments. Check your Vtiger connection.")
        else:
            st.info("No email addresses found for any listed ticket.")

        st.markdown("&nbsp;", unsafe_allow_html=True)

        # ── Two action buttons ────────────────────────────────
        _act_c1, _act_c2 = st.columns(2)

        if _act_c1.button(
            f"📧 Send emails to individual ({len(groups)})",
            type="primary", use_container_width=True, key=f"sn_bulk_{tab_key}"
        ):
            if not smtp_configured():
                st.error("⚠️ Configure SMTP in sidebar → ✉️ SMTP Settings first.")
            else:
                _sin_api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                _sin_api.login()
                _sin_prog = st.progress(0, "Sending…")
                _sin_ok, _sin_fail = 0, []
                _sin_list = list(groups.items())
                for _si, (_sem, _sinfo) in enumerate(_sin_list):
                    _srdf = pd.DataFrame(_sinfo["rows"])
                    _ss = f"Action Required: {len(_srdf)} Overdue Ticket(s) Assigned to You"
                    _sb = overdue_email_body(_sinfo["name"], _srdf)
                    _ssent, _serr = send_smtp_email(_sem, _ss, _sb)
                    if _ssent:
                        _sin_ok += 1
                        for _, _srow in _srdf.iterrows():
                            _sin_api.add_ticket_comment(
                                _srow.get("id",""),
                                f"Informed {_srow.get('assignee', 'the ticket holder')} to provide an update on this ticket."
                            )
                    else:
                        _sin_fail.append(f"{_sinfo['name']}: {_serr}")
                    _sin_prog.progress((_si+1)/len(_sin_list), f"Sent {_si+1}/{len(_sin_list)}…")
                _sin_prog.empty()
                st.success(f"✅ Sent to {_sin_ok}/{len(groups)} recipient(s) with auto-comment")
                if _sin_fail: st.error("Failed: " + "; ".join(_sin_fail))

        if _act_c2.button(
            "📩 Send a reminder (skip if commented today)",
            use_container_width=True, key=f"sn_remind_{tab_key}",
        ):
            if not smtp_configured():
                st.error("⚠️ Configure SMTP in sidebar → ✉️ SMTP Settings first.")
            else:
                _rapi2 = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                _rapi2.login()
                _skip2, _send2 = [], []
                # Strict attribution: skip a ticket only if THE ASSIGNEE has
                # posted a comment today. We deliberately don't use
                # noofcomments delta or modifiedtime because either can fire
                # on activity from someone other than the assignee (a
                # customer reply, a status change by another team member,
                # etc.) and would wrongly skip a needed reminder.
                for _, _rrow2 in sel_df.iterrows():
                    _tid2 = _rrow2.get("id", "")
                    _ov_commented = _assignee_commented_today(
                        _rapi2, _rrow2.to_dict(), user_usernames,
                    )
                    if _ov_commented:
                        _skip2.append(_rrow2.get("ticket_no", _tid2))
                    else:
                        _send2.append(_rrow2.to_dict())
                if _skip2:
                    st.info(f"✅ Skipped {len(_skip2)} ticket(s) — updated today: {', '.join(_skip2)}")
                if not _send2:
                    st.success("✅ All assignees have updated their tickets today!")
                else:
                    _rgrp2, _ = group_by_email(pd.DataFrame(_send2))
                    _rprog2 = st.progress(0, "Sending reminders…")
                    _rok2, _rfail2 = 0, []
                    _rlist2 = list(_rgrp2.items())
                    for _ri2, (_rem2, _rinfo2) in enumerate(_rlist2):
                        _rrdf2 = pd.DataFrame(_rinfo2["rows"])
                        _rs2 = f"Reminder: {len(_rrdf2)} Overdue Ticket(s) Need Your Update"
                        _rb2 = overdue_email_body(_rinfo2["name"], _rrdf2)
                        _rsent2, _rerr2 = send_smtp_email(_rem2, _rs2, _rb2)
                        if _rsent2:
                            _rok2 += 1
                            for _, _rticket2 in _rrdf2.iterrows():
                                _rapi2.add_ticket_comment(
                                    _rticket2.get("id",""),
                                    f"Informed {_rticket2.get('assignee', 'the ticket holder')} to provide an update on this ticket."
                                )
                        else:
                            _rfail2.append(f"{_rinfo2['name']}: {_rerr2}")
                        _rprog2.progress((_ri2+1)/len(_rlist2), f"Sent {_ri2+1}/{len(_rlist2)}…")
                    _rprog2.empty()
                    st.success(f"✅ Reminders sent to {_rok2}/{len(_rgrp2)} recipient(s)")
                    if _rfail2: st.error("Failures: " + "; ".join(_rfail2))

        st.divider()
        st.markdown("**Send individually:**")
        for em, info in groups.items():
            rows_df = pd.DataFrame(info["rows"])
            subj    = f"Action Required: {len(rows_df)} Overdue Ticket(s)"
            body    = overdue_email_body(info["name"], rows_df)
            c1, c2  = st.columns([5, 1])
            c1.write(f"**{info['name']}** — `{em}` ({len(rows_df)} ticket(s))")
            c2.markdown(mailto(em, subj, body, "📧 Email"), unsafe_allow_html=True)
    # Split overdue by priority
    uh_tickets = overdue[overdue["ticketpriorities"].isin(["Urgent", "High"])]
    nl_tickets = overdue[overdue["ticketpriorities"].isin(["Normal", "Low"])]

    with tab_uh:
        overdue_ui(uh_tickets, send_mode="email", tab_key="uh")
    with tab_nl:
        overdue_ui(nl_tickets, send_mode="email", tab_key="nl")


# ═════════════════════════════════════════════════════════════
#  PAGE 4 ─ DAILY REMINDERS
# ═════════════════════════════════════════════════════════════
elif page == "📅 Daily Reminders":
    st.title("📅 Daily Reminders")

    # ── BIG CHECK BUTTON — always at top ─────────────────────
    now         = datetime.now()
    last_check  = st.session_state.last_comment_check
    hrs_elapsed = (int((now - last_check).total_seconds()) // 3600) if last_check else 999
    interval    = CFG["reminder_interval_hr"]

    if last_check:
        st.caption(
            f"🕐 Last checked: **{last_check.strftime('%d %b %Y %H:%M')}** · "
            f"Auto-checks every {interval}h"
        )
    else:
        st.warning("⚠️ Comments not yet checked. Click the button below to check now.")

    run_check = st.button(
        "🔄 Check Comments Now — fetch latest from Vtiger",
        type="primary", use_container_width=True, key="check_btn_top"
    )
    st.divider()

    # Tickets in scope: Urgent + High, not Closed
    scope = df[
        df["ticketpriorities"].isin(["Urgent", "High"]) &
        (df["ticketstatus"] != "Closed")
    ].copy().reset_index(drop=True)

    should_check = run_check or (hrs_elapsed >= interval)


    # Ensure noofcomments column exists in scope
    if "noofcomments" not in scope.columns:
        scope["noofcomments"] = 0

    # ── Start-of-day noofcomments baseline ───────────────────────────────────────
    # KEY FIX: we keep ONE immutable baseline per day (the count when the page first
    # loaded today).  On subsequent "Check Comments Now" clicks we fetch fresh counts
    # from Vtiger and compare against this morning's baseline — NOT against the last
    # check's counts (which caused "always 0 delta" on repeated checks).
    today_str = str(date.today())
    baseline_date = st.session_state.get("noofcomments_baseline_date", "")
    noofcomments_baseline: dict = st.session_state.get("noofcomments_baseline", {})

    # Reset baseline when a new day starts or it's empty
    if baseline_date != today_str or not noofcomments_baseline:
        noofcomments_baseline = {
            row["id"]: _safe_int(row.get("noofcomments"))
            for _, row in scope.iterrows()
        }
        st.session_state["noofcomments_baseline"]      = noofcomments_baseline
        st.session_state["noofcomments_baseline_date"] = today_str
        # Clear stale results when a new day starts
        if baseline_date and baseline_date != today_str:
            st.session_state.comment_check_results = {}
    else:
        # Top-up: add any tickets that are in scope but missing from the baseline
        # (can happen when new tickets appear after the baseline was first set)
        missing = {
            row["id"]: _safe_int(row.get("noofcomments"))
            for _, row in scope.iterrows()
            if row["id"] not in noofcomments_baseline
        }
        if missing:
            noofcomments_baseline.update(missing)
            st.session_state["noofcomments_baseline"] = noofcomments_baseline

    # ── Comment-specific detection using noofcomments ────────────────────────
    # noofcomments in Vtiger increments ONLY when a comment is added to the
    # Comments section — NOT for status changes, assignments, or any other edit.
    # Strategy:
    #   1. Re-fetch ALL open Urgent/High tickets via SELECT * (same as page load)
    #      to get fresh noofcomments for every ticket in scope.
    #   2. Compare fresh count to the start-of-day baseline.
    #      If fresh > baseline → a comment was posted today.
    #   3. Also try ModComments API as a bonus signal.
    if should_check and not scope.empty:
        api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
        api.login()

        prog = st.progress(0, "Fetching fresh comment counts from Vtiger…")
        ticket_ids   = scope["id"].tolist()
        scope_id_set = set(ticket_ids)

        # ── Step 1: Re-fetch all Urgent/High open tickets to get live noofcomments
        #    Same SELECT * pattern as get_all_tickets — guaranteed to return noofcomments.
        #
        #    NOTE: Vtiger's VTQL parser rejects parentheses in WHERE clauses
        #    (raises: "Syntax Error … token '(' Unexpected PARENOPEN"), so we
        #    cannot combine the two priorities with "OR" inside a single query.
        #    Instead we issue one query per (priority, active-status) pair —
        #    this also guarantees "Wait For Response" tickets are fetched
        #    explicitly rather than relying on "!= 'Closed'", which some
        #    Vtiger builds handle unreliably.
        fresh_noofcomments: dict[str, int] = {}
        prog.progress(0.15, "Re-fetching ticket data for comment counts…")
        PAGE = 100
        _active_statuses = [
            "Open", "Accepted", "In Progress",
            "Wait For Response", "Reassignment Needed",
            "Assigned for Closure",
        ]
        for _priority in ("Urgent", "High"):
            for _status in _active_statuses:
                try:
                    offset = 0
                    while True:
                        rows = api.query(
                            f"SELECT * FROM HelpDesk "
                            f"WHERE ticketstatus = '{_status}' "
                            f"AND ticketpriorities = '{_priority}' "
                            f"ORDER BY modifiedtime DESC LIMIT {offset},{PAGE}"
                        )
                        if not rows:
                            break
                        for r in rows:
                            tid_r = str(r.get("id", "")).strip()
                            if tid_r in scope_id_set:
                                fresh_noofcomments[tid_r] = _safe_int(r.get("noofcomments", 0))
                        if len(rows) < PAGE:
                            break
                        offset += PAGE
                except Exception:
                    # Silently skip any failure for this (priority, status) pair —
                    # the baseline_count fallback still applies for tickets we miss.
                    continue

        prog.progress(0.5, "Comparing comment counts…")

        # ── Step 2: Per-ticket evaluation
        results = {}
        for i, tid in enumerate(ticket_ids):
            ticket = scope[scope["id"] == tid].iloc[0].to_dict()

            # Strict attribution: a ticket counts as "updated" ONLY when the
            # assignee themselves posted a comment today. We rely solely on
            # the ModComments API, which returns each comment's author —
            # the noofcomments delta is shown for diagnostics but is NOT
            # used to mark a ticket as updated, because the count rises for
            # any commenter (customer, manager, other team member).
            baseline_count = noofcomments_baseline.get(tid, 0)
            fresh_count    = fresh_noofcomments.get(tid, baseline_count)
            count_rose     = fresh_count > baseline_count   # diagnostic only

            comments      = api.get_ticket_comments(tid)
            api_found     = bool(comments)
            # Strip portal-generated reminder/escalation log comments before
            # any attribution or "last comment" calculation — including these
            # would make every ticket look "updated" the moment a reminder
            # email is sent.
            real_comments = _filter_out_auto_reminders(comments)
            commented_api = VtigerAPI.assignee_commented_today(
                ticket, real_comments, user_usernames,
            )

            # Only the API check determines "commented today" — count_rose
            # alone is not enough (it doesn't prove who posted the comment).
            commented = commented_api

            last_dt = VtigerAPI.last_comment_time(real_comments)
            results[tid] = {
                "commented_today":   commented,
                "last_comment_dt":   last_dt,
                "comments":          comments,        # full list (auto incl.) for thread view
                "real_comments":     real_comments,   # auto-stripped for preview/attribution
                "comment_count":     len(comments),
                "api_returned_data": api_found,
                "via_count_delta":   count_rose,
                "via_api":           commented_api,
                "noofcomments":      fresh_count,
                "baseline_count":    baseline_count,
            }
            prog.progress(0.5 + 0.5 * (i + 1) / len(ticket_ids),
                          f"Checking {i+1}/{len(ticket_ids)} tickets…")

        prog.empty()
        st.session_state.comment_check_results = results
        st.session_state.last_comment_check    = now
        # Do NOT overwrite baseline — keep today's morning value as reference.

        found_today = sum(1 for r in results.values() if r.get("commented_today"))
        st.success(
            f"✅ Check complete — {found_today} ticket(s) updated today, "
            f"{len(results) - found_today} not yet updated."
        )

        # ── Diagnostic table ──────────────────────────────────────────────────
        with st.expander("🩺 Comment count details (click to diagnose)"):
            diag_rows = []
            for tid, r in results.items():
                row_s = scope[scope["id"] == tid]
                tno   = row_s["ticket_no"].iloc[0] if not row_s.empty else tid
                nm    = row_s["assignee"].iloc[0]  if not row_s.empty else "?"
                how   = []
                if r["via_api"]:
                    how.append("comment API (assignee)")
                if r["via_count_delta"] and not r["via_api"]:
                    how.append(
                        f"count ↑ ({r['baseline_count']}→{r['noofcomments']}) — "
                        "comment from someone else, NOT assignee"
                    )
                if not how:
                    how.append("no new comment detected")
                diag_rows.append({
                    "Ticket":              tno,
                    "Assignee":            nm,
                    "Count (start of day)": r["baseline_count"],
                    "Count (now)":         r["noofcomments"],
                    "New comment?":        "✅ Yes" if r["commented_today"] else "❌ No",
                    "How detected":        " + ".join(how),
                })
            st.dataframe(pd.DataFrame(diag_rows), use_container_width=True, hide_index=True)

    comment_results = st.session_state.comment_check_results

    # Annotate scope with comment data
    def get_commented(tid):
        return comment_results.get(tid, {}).get("commented_today", None)
    def get_last_comment(tid):
        dt = comment_results.get(tid, {}).get("last_comment_dt")
        dt = _to_local(dt)
        return dt.strftime("%d %b %Y %H:%M") if dt else "Never"
    def get_last_comment_preview(tid):
        # Use the auto-filtered list so the preview reflects real human
        # activity, not the portal's own reminder/escalation log entries.
        r = comment_results.get(tid, {})
        comments = r.get("real_comments") or r.get("comments") or []
        # Fallback for older session_state shape (pre-filtering rollout)
        if "real_comments" not in r and comments:
            comments = _filter_out_auto_reminders(comments)
        if not comments:
            return "—"
        return _format_latest_comment(comments, users_map, user_usernames)

    scope["commented_today"]      = scope["id"].apply(get_commented)
    scope["last_comment_str"]     = scope["id"].apply(get_last_comment)
    scope["last_comment_preview"] = scope["id"].apply(get_last_comment_preview)

    if comment_results:
        need_rem  = scope[scope["commented_today"] == False].copy()
        done_today = scope[scope["commented_today"] == True].copy()
        not_checked = scope[scope["commented_today"].isna()].copy()
    else:
        need_rem   = pd.DataFrame()
        done_today = pd.DataFrame()
        not_checked = scope.copy()

    # ── Summary stats ─────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total in Scope",         len(scope))
    c2.metric("🔔 Need Reminder",        len(need_rem))
    c3.metric("✅ Comments Updated",     len(done_today))
    c4.metric("⏳ Not Yet Checked",       len(not_checked))

    st.divider()

    # ── Tickets needing reminder ──────────────────────────────
    if not need_rem.empty:
        st.subheader(f"⚠️ Comments Not Updated — {len(need_rem)}")
        st.caption(
            "These assignees have NOT added a comment in the Comments section today. "
            f"Emails sent every {interval} hours until a comment is posted."
        )

        disp_cols = {
            "ticket_no":"Ticket #","ticket_title":"Title","assignee":"Assignee",
            "email":"Email","ticketpriorities":"Priority","ticketstatus":"Status",
            "due_date_str":"Expected Close","last_comment_str":"Last Comment",
            "last_comment_preview":"Latest Comment",
        }
        show = need_rem[[c for c in disp_cols if c in need_rem.columns]].copy()
        # Make Ticket # a clickable link
        if "ticket_url" in need_rem.columns:
            show["ticket_no"] = need_rem["ticket_url"].values
        show.insert(0, "✅ Select", True)
        show = show.rename(columns=disp_cols)

        _rem_col_cfg = {
            "✅ Select": st.column_config.CheckboxColumn("Select", default=True, width="small"),
            "Ticket #":  st.column_config.LinkColumn("Ticket #", display_text=r"#label=(.+)$", width="small"),
        }

        sc2, dc2, _ = st.columns([1,1,5])
        r_sa = sc2.button("☑ Select All",   key="rem_sa")
        r_da = dc2.button("☐ Deselect All", key="rem_da")

        if "rem_ck" not in st.session_state or len(st.session_state.rem_ck) != len(show):
            st.session_state.rem_ck = [True] * len(show)
        if r_sa: st.session_state.rem_ck = [True]  * len(show)
        if r_da: st.session_state.rem_ck = [False] * len(show)
        show["✅ Select"] = st.session_state.rem_ck

        edited_rem = st.data_editor(
            show, use_container_width=True, hide_index=True,
            column_config=_rem_col_cfg,
            disabled=[c for c in show.columns if c not in ("✅ Select", "Email")],
            key="rem_ed",
        )
        st.session_state.rem_ck = edited_rem["✅ Select"].tolist()

        # Build sel_df directly from the edited table (captures any email edits)
        sel_edited_rem = edited_rem[edited_rem["✅ Select"]].copy()
        sel_df = sel_edited_rem.rename(columns={
            "Ticket #":"ticket_no","Title":"ticket_title","Assignee":"assignee",
            "Email":"email","Priority":"ticketpriorities","Status":"ticketstatus",
            "Expected Close":"due_date_str","Last Comment":"last_comment_str",
            "Latest Comment":"last_comment_preview",
        })
        # Inject ticket IDs for API comment posting
        if "id" in need_rem.columns:
            sel_df["id"] = need_rem.loc[sel_edited_rem.index, "id"].values
        st.caption(f"{len(sel_df)} selected")

        st.divider()
        st.subheader("📧 Send Reminders")

        if not sel_df.empty:
            groups, no_email = group_by_email(sel_df)
            if no_email:
                st.warning(
                    f"⚠️ Email not found for: **{', '.join(set(no_email))}**  \n"
                    "Enter email addresses below to include them in reminders."
                )
                _rem_manual: dict[str, str] = {}
                for _nm in sorted(set(no_email)):
                    _key = f"rem_manual_{_nm.replace(' ','_')}"
                    _val = st.text_input(
                        f"Email for {_nm}",
                        placeholder=f"Enter email for {_nm}…",
                        key=_key,
                    )
                    if _val and "@" in _val:
                        _rem_manual[_nm] = _val.strip()
                for _idx, _row in sel_df.iterrows():
                    if _row["assignee"] in _rem_manual and _row["email"] == "—":
                        sel_df.at[_idx, "email"] = _rem_manual[_row["assignee"]]
                groups, no_email = group_by_email(sel_df)
            if groups:
                st.caption(
                    "📧 Urgent & High priority → individual email to each assignee"
                )
                st.dataframe(pd.DataFrame([
                    {"Assignee": info["name"], "Email": em,
                     "Tickets": len(info["rows"]),
                     "Last Comment": pd.DataFrame(info["rows"])["last_comment_str"].iloc[0]}
                    for em, info in groups.items()
                ]), use_container_width=True, hide_index=True)

                st.markdown("&nbsp;", unsafe_allow_html=True)
                # BCC All Recipients — collects every valid email from the
                # SELECTED rows only into BCC, leaving the To field empty
                # so the sender can fill in a recipient (e.g. a manager).
                _dr_bcc_emails = sorted(set(
                    str(em) for em in sel_df["email"].tolist()
                    if em and str(em) not in ("—", "nan", "") and "@" in str(em)
                ))
                _dr_bcc_subj = "Daily Reminder: Pending Ticket Comment Update"
                _dr_bcc_body = (
                    "Good morning manager,\n\nThe following Urgent/High priority tickets have not "
                    "received a comment update today:\n\n"
                    + "\n".join(
                        f"  • [{r.get('ticket_no','')}] ({r.get('assignee','')})"
                        f" — {r.get('ticket_title','')}"
                        f" | Priority: {r.get('ticketpriorities','')}"
                        for _, r in sel_df.iterrows()
                    )
                    + "\n\nPlease add a status comment in Vtiger today."
                    "\n\nRegards,\nLumos Learning Support"
                )
                if _dr_bcc_emails:
                    _dr_bcc_col, _dr_esc_col = st.columns([1, 1])
                    _dr_bcc_col.markdown(
                        bcc_all(
                            _dr_bcc_emails, _dr_bcc_subj, _dr_bcc_body,
                            f"📧 BCC All Recipients ({len(_dr_bcc_emails)})",
                        ),
                        unsafe_allow_html=True,
                    )
                    _dr_bcc_col.caption(
                        "Opens a Gmail draft — enter the manager's address in To, "
                        "edit the body if needed, then send."
                    )
                    if _dr_esc_col.button(
                        "✅ Mark as Escalated",
                        key="dr_escalate",
                        use_container_width=True,
                        help="Posts an escalation comment on every selected ticket in Vtiger",
                    ):
                        _dr_esc_api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                        _dr_esc_api.login()
                        _dr_esc_ok, _dr_esc_fail = 0, 0
                        for _, _dr_escrow in sel_df.iterrows():
                            _ok_dr_esc, _ = _dr_esc_api.add_ticket_comment(
                                _dr_escrow.get("id", ""),
                                "Escalated the ticket to their manager as there are no updates.",
                            )
                            if _ok_dr_esc:
                                _dr_esc_ok += 1
                            else:
                                _dr_esc_fail += 1
                        if _dr_esc_ok:
                            st.success(
                                f"✅ Escalation comment posted on {_dr_esc_ok} ticket(s)."
                                + (f" ({_dr_esc_fail} failed)" if _dr_esc_fail else "")
                            )
                        else:
                            st.error("❌ Could not post escalation comments. Check your Vtiger connection.")
                else:
                    st.info("No email addresses found for any listed ticket.")

                st.markdown("&nbsp;", unsafe_allow_html=True)
                _dr_act1, _dr_act2 = st.columns(2)
                if _dr_act1.button(
                    f"📧 Send emails to individual ({len(groups)})",
                    type="primary", use_container_width=True, key="dr_send_all"
                ):
                    if not smtp_configured():
                        st.error("⚠️ Configure SMTP in sidebar → ✉️ SMTP Settings first.")
                    else:
                        _dsin_api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                        _dsin_api.login()
                        _dsin_prog = st.progress(0, "Sending…")
                        _dsin_ok, _dsin_fail = 0, []
                        _dsin_list = list(groups.items())
                        for _dsi, (_dsem, _dsinfo) in enumerate(_dsin_list):
                            _dsrdf = pd.DataFrame(_dsinfo["rows"])
                            _dss = "Daily Reminder: Please Add a Comment to Your Ticket(s)"
                            _dsb = reminder_email_body(_dsinfo["name"], _dsrdf)
                            _dssent, _dserr = send_smtp_email(_dsem, _dss, _dsb)
                            if _dssent:
                                _dsin_ok += 1
                                for _, _dsrow in _dsrdf.iterrows():
                                    _dsin_api.add_ticket_comment(
                                        _dsrow.get("id",""),
                                        f"Informed {_dsrow.get('assignee', 'the ticket holder')} to provide an update on this ticket."
                                    )
                            else:
                                _dsin_fail.append(f"{_dsinfo['name']}: {_dserr}")
                            _dsin_prog.progress((_dsi+1)/len(_dsin_list), f"Sent {_dsi+1}/{len(_dsin_list)}…")
                        _dsin_prog.empty()
                        st.success(f"✅ Sent to {_dsin_ok}/{len(groups)} recipient(s) with auto-comment")
                        if _dsin_fail: st.error("Failed: " + "; ".join(_dsin_fail))

                if _dr_act2.button(
                    "📩 Send a reminder (skip if updated today)",
                    use_container_width=True, key="dr_send_remind"
                ):
                    if not smtp_configured():
                        st.error("⚠️ Configure SMTP in sidebar → ✉️ SMTP Settings first.")
                    else:
                        _drapi = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
                        _drapi.login()
                        _drskip, _drsend = [], []
                        # Strict attribution: skip a ticket only if THE ASSIGNEE
                        # has posted a comment today. noofcomments delta and
                        # modifiedtime are NOT used — they can fire on a
                        # comment from anyone (customer, manager, etc.) and
                        # would incorrectly skip reminders for assignees who
                        # haven't updated their own ticket.
                        for _, _drrow in sel_df.iterrows():
                            _drtid = _drrow.get("id","")
                            _dr_commented = _assignee_commented_today(
                                _drapi, _drrow.to_dict(), user_usernames,
                            )
                            if _dr_commented:
                                _drskip.append(_drrow.get("ticket_no",_drtid))
                            else:
                                _drsend.append(_drrow.to_dict())
                        if _drskip:
                            st.info(f"✅ Skipped {len(_drskip)} ticket(s) — updated today: {', '.join(_drskip)}")
                        if not _drsend:
                            st.success("✅ All assignees have updated today!")
                        else:
                            _drgrp, _ = group_by_email(pd.DataFrame(_drsend))
                            _drprog = st.progress(0, "Sending…")
                            _drok, _drfail = 0, []
                            _drlist = list(_drgrp.items())
                            for _dri, (_drem, _drinfo) in enumerate(_drlist):
                                _drrdf = pd.DataFrame(_drinfo["rows"])
                                _drs = "Daily Reminder: Please Add a Comment Today"
                                _drb = reminder_email_body(_drinfo["name"], _drrdf)
                                _drsent2, _drerr2 = send_smtp_email(_drem, _drs, _drb)
                                if _drsent2:
                                    _drok += 1
                                    for _, _drt in _drrdf.iterrows():
                                        _drapi.add_ticket_comment(
                                            _drt.get("id",""),
                                            f"Informed {_drt.get('assignee', 'the ticket holder')} to provide an update on this ticket."
                                        )
                                else:
                                    _drfail.append(f"{_drinfo['name']}: {_drerr2}")
                                _drprog.progress((_dri+1)/len(_drlist), f"Sent {_dri+1}/{len(_drlist)}…")
                            _drprog.empty()
                            st.success(f"✅ Reminders sent to {_drok}/{len(_drgrp)} recipient(s)")
                            if _drfail: st.error("Failures: " + "; ".join(_drfail))

                st.divider()
                st.markdown("**Send individually:**")
                for em, info in groups.items():
                    rows_df = pd.DataFrame(info["rows"])
                    subj    = "Daily Reminder: Please Add a Comment to Your Ticket(s)"
                    body    = reminder_email_body(info["name"], rows_df)
                    c1, c2  = st.columns([5, 1])
                    c1.write(f"**{info['name']}** — `{em}` ({len(rows_df)} ticket(s))")
                    c2.markdown(mailto(em, subj, body, "📧 Email"), unsafe_allow_html=True)


    elif comment_results:
        st.success("✅ All Urgent/High ticket assignees have updated their comments today!")

    # ── Already commented today ───────────────────────────────
    if not done_today.empty:
        with st.expander(f"✅ Comments Updated Today — No Reminder Needed ({len(done_today)})"):
            show_ticket_table(
                done_today,
                extra_cols=["last_comment_str", "last_comment_preview"],
                editable_email=True,
            )

            # ── Full per-ticket comment thread (today only) ────────────
            st.markdown("&nbsp;", unsafe_allow_html=True)
            st.markdown("**💬 Today's comment threads**")
            st.caption(
                "What each assignee actually wrote today — most recent first. "
                "Comments from non-assignees (customer replies, manager notes) are tagged."
            )
            _today_local = datetime.now(DISPLAY_TZ).date()
            for _, _drow in done_today.iterrows():
                _tid = _drow.get("id", "")
                _tno = _drow.get("ticket_no", _tid)
                _ttitle = _drow.get("ticket_title", "")
                _tasg  = _drow.get("assignee", "Unassigned")
                _tcomments = comment_results.get(_tid, {}).get("comments", []) or []

                # Build today's comment list. Auto-comments are KEPT but tagged
                # 🤖, so the team can see when reminders fired without those
                # entries being mistaken for assignee responses.
                _today_lines = []
                _human_count = 0
                for _c in _tcomments:
                    _text, _aid, _dt = _extract_comment_fields(_c)
                    if not _text and not _aid:
                        continue
                    _dt_local = _to_local(_dt)
                    if _dt_local is None or _dt_local.date() != _today_local:
                        continue
                    _author = _resolve_author(_aid, users_map, user_usernames)
                    _is_auto = _is_auto_reminder_comment(_text)
                    _is_assignee = (not _is_auto) and (_author == _tasg)
                    _today_lines.append((_dt_local, _author, _text, _is_assignee, _is_auto))
                    if not _is_auto:
                        _human_count += 1

                _today_lines.sort(
                    key=lambda t: t[0] or datetime.min.replace(tzinfo=DISPLAY_TZ),
                    reverse=True,
                )

                _header = (
                    f"🎫 **{_tno}** — {_ttitle}  ·  Assignee: _{_tasg}_  ·  "
                    f"{_human_count} human comment(s) today"
                )
                with st.expander(_header, expanded=False):
                    if not _today_lines:
                        st.caption("_No comments posted today — flagged as updated based on prior detection._")
                    else:
                        for _dt_local, _author, _text, _is_assignee, _is_auto in _today_lines:
                            if _is_auto:
                                _tag = "🤖 portal auto-reminder"
                            elif _is_assignee:
                                _tag = "✅ assignee"
                            else:
                                _tag = "👤 other"
                            _time = _dt_local.strftime("%H:%M") if _dt_local else "—"
                            st.markdown(
                                f"**[{_time} IST] {_author}**  ·  _{_tag}_"
                            )
                            st.markdown(f"> {_text}")
                            st.markdown("")

    # ── Not yet checked ───────────────────────────────────────
    if not not_checked.empty and not comment_results:
        with st.expander(f"⏳ Not Yet Checked ({len(not_checked)})"):
            st.caption("Click **Check Comments Now** to verify these tickets.")
            show_ticket_table(not_checked, editable_email=True)

    # ── Auto-rerun message ────────────────────────────────────
    if comment_results and hrs_elapsed < interval:
        remaining = (interval - hrs_elapsed) * 60
        st.info(
            f"🕐 Next automatic check in **{interval - hrs_elapsed}h**. "
            f"The portal will re-check comments automatically. "
            f"You can also click **Check Comments Now** at any time."
        )



# ═════════════════════════════════════════════════════════════
#  PAGE 5 ─ AI ASSISTANT (Claude-powered reminders)
# ═════════════════════════════════════════════════════════════
elif page == "🤖 AI Assistant":
    st.title("🤖 AI Assistant — Smart Ticket Reminders")
    st.caption(
        "Claude AI reads each ticket's details and writes a personalised, "
        "context-aware reminder email for every Normal & Low priority assignee."
    )

    # ── API key ───────────────────────────────────────────────
    st.markdown("#### 🔑 Anthropic API Key")
    api_key_saved = _load_config_file().get("anthropic_api_key", "")
    col_key, col_save = st.columns([5, 1])
    api_key_input = col_key.text_input(
        "Anthropic API Key",
        value=api_key_saved,
        type="password",
        placeholder="sk-ant-...",
        label_visibility="collapsed",
    )
    if col_save.button("💾 Save", use_container_width=True, key="save_api_key"):
        _save_config_file({"anthropic_api_key": api_key_input})
        st.success("API key saved.")
        st.rerun()

    anthropic_key = api_key_input or api_key_saved
    if not anthropic_key:
        st.warning(
            "Enter your Anthropic API key above to activate AI reminders. "
            "Get one at https://console.anthropic.com/"
        )
        st.stop()

    st.divider()

    # ── Ticket scope: Normal & Low, open, not closed ──────────
    scope_nl = df[
        df["ticketpriorities"].isin(["Normal", "Low"]) &
        (df["ticketstatus"] != "Closed")
    ].copy().reset_index(drop=True)

    if scope_nl.empty:
        st.info("No open Normal or Low priority tickets found.")
        st.stop()

    # ── Filters ───────────────────────────────────────────────
    st.markdown("#### 🎛️ Filter Tickets")
    fc1, fc2, fc3 = st.columns(3)

    all_assignees = sorted(scope_nl["assignee"].unique().tolist())
    sel_assignees = fc1.multiselect(
        "Assignee", all_assignees, default=[], placeholder="All assignees"
    )
    all_statuses = sorted(scope_nl["ticketstatus"].unique().tolist())
    sel_statuses = fc2.multiselect(
        "Status", all_statuses, default=[], placeholder="All statuses"
    )
    only_overdue = fc3.checkbox("Only overdue tickets", value=False)

    filtered_nl = scope_nl.copy()
    if sel_assignees:
        filtered_nl = filtered_nl[filtered_nl["assignee"].isin(sel_assignees)]
    if sel_statuses:
        filtered_nl = filtered_nl[filtered_nl["ticketstatus"].isin(sel_statuses)]
    if only_overdue:
        filtered_nl = filtered_nl[filtered_nl["is_overdue"]]

    st.caption(f"**{len(filtered_nl)}** ticket(s) in scope across "
               f"**{filtered_nl['assignee'].nunique()}** assignee(s).")

    if filtered_nl.empty:
        st.info("No tickets match the selected filters.")
        st.stop()

    # ── Group by assignee ─────────────────────────────────────
    assignee_groups: dict[str, dict] = {}
    for _, row in filtered_nl.iterrows():
        nm = row["assignee"]
        em = row["email"]
        if nm not in assignee_groups:
            assignee_groups[nm] = {"email": em, "tickets": []}
        assignee_groups[nm]["tickets"].append(row.to_dict())

    st.divider()
    st.markdown("#### 👥 Assignees & Ticket Summary")

    # Let user pick which assignees to include
    sel_names = st.multiselect(
        "Select assignees to remind (default = all)",
        options=list(assignee_groups.keys()),
        default=list(assignee_groups.keys()),
        placeholder="Choose assignees…",
    )

    if not sel_names:
        st.info("Select at least one assignee above.")
        st.stop()

    # Show compact ticket table for selected assignees
    preview_df = filtered_nl[filtered_nl["assignee"].isin(sel_names)].copy()
    st.dataframe(
        preview_df[[c for c in ["ticket_no","ticket_title","assignee","email",
                                "ticketpriorities","ticketstatus","due_date_str"]
                    if c in preview_df.columns]].rename(columns={
            "ticket_no":"Ticket #","ticket_title":"Title","assignee":"Assignee",
            "email":"Email","ticketpriorities":"Priority",
            "ticketstatus":"Status","due_date_str":"Expected Close",
        }),
        use_container_width=True, hide_index=True,
    )

    st.divider()

    # ── AI generation ─────────────────────────────────────────
    st.markdown("#### ✉️ AI-Generated Reminder Emails")

    # Session state for generated emails
    if "ai_emails" not in st.session_state:
        st.session_state.ai_emails = {}   # {assignee_name: {"subject":..,"body":..,"email":..}}

    gen_btn = st.button(
        f"🤖 Generate AI Reminders for {len(sel_names)} Assignee(s)",
        type="primary", use_container_width=True,
    )

    if gen_btn:
        try:
            import anthropic as _anthropic
        except ImportError:
            st.error("Run `pip install anthropic` then restart the portal.")
            st.stop()

        client = _anthropic.Anthropic(api_key=anthropic_key)
        prog   = st.progress(0, "Asking Claude to draft emails…")

        new_emails: dict = {}
        for i, name in enumerate(sel_names):
            info    = assignee_groups[name]
            tickets = info["tickets"]
            em      = info["email"]

            # Build rich ticket context for Claude
            ticket_lines = "\n".join(
                f"  - Ticket {t.get('ticket_no','?')}: \"{t.get('ticket_title','')}\""
                f" | Priority: {t.get('ticketpriorities','')} | Status: {t.get('ticketstatus','')}"
                f" | Expected Close: {t.get('due_date_str','—')}"
                + (f" | {t.get('days_overdue',0)} day(s) overdue" if t.get('is_overdue') else "")
                for t in tickets
            )
            overdue_count = sum(1 for t in tickets if t.get("is_overdue"))
            prompt = f"""You are a professional support team coordinator at Lumos Learning.

Write a concise, friendly, and professional reminder email to {name} about their open support tickets.

Ticket details:
{ticket_lines}

Guidelines:
- Greet the person by first name only
- Mention the total number of tickets briefly
- If any are overdue, flag them clearly but without being harsh
- Encourage a status update or comment in the ticket system
- Keep the tone warm and collegial, not robotic
- End with "Regards, Lumos Learning Support Team"
- Return ONLY the email: first line = subject (no "Subject:" label), then a blank line, then the body
- Do not add any preamble or meta-commentary outside the email itself
"""
            try:
                resp = client.messages.create(
                    model="claude-sonnet-4-20250514",
                    max_tokens=600,
                    messages=[{"role": "user", "content": prompt}],
                )
                raw   = resp.content[0].text.strip()
                parts = raw.split("\n", 1)
                subj  = parts[0].strip()
                body  = parts[1].strip() if len(parts) > 1 else raw

                new_emails[name] = {"subject": subj, "body": body, "email": em}
            except Exception as exc:
                st.error(f"Claude error for {name}: {exc}")
                new_emails[name] = {
                    "subject": f"Reminder: Open Tickets Assigned to You",
                    "body": f"Dear {name},\n\nPlease review and update your open tickets.\n\nRegards,\nLumos Learning Support Team",
                    "email": em,
                }
            prog.progress((i + 1) / len(sel_names), f"Drafted email for {name}…")

        st.session_state.ai_emails = new_emails
        prog.empty()
        st.success(f"✅ Claude drafted {len(new_emails)} email(s). Review and send below.")

    # ── Show + send generated emails ──────────────────────────
    ai_emails = st.session_state.get("ai_emails", {})
    relevant  = {n: v for n, v in ai_emails.items() if n in sel_names}

    if relevant:
        st.markdown("---")
        st.markdown("**Review and send each email. You can edit before sending.**")

        all_send_emails = [(v["email"], v["subject"], v["body"])
                          for v in relevant.values() if v["email"] and v["email"] != "—"]

        # BCC all button
        if all_send_emails:
            bcc_emails = [e for e, _, _ in all_send_emails]
            first_subj = all_send_emails[0][1]
            first_body = all_send_emails[0][2]
            _bcc_greeting = "Good morning manager,\n\n"
            _bcc_body_final = _bcc_greeting + first_body if not first_body.startswith(_bcc_greeting) else first_body
            st.markdown(
                bcc_all(bcc_emails, first_subj, _bcc_body_final,
                        f"📧 BCC All ({len(bcc_emails)} recipients)"),
                unsafe_allow_html=True,
            )
            st.markdown("&nbsp;", unsafe_allow_html=True)

        # Per-assignee expandable editor + send
        for name, info in relevant.items():
            em   = info["email"]
            with st.expander(
                f"{'✅' if em and em != '—' else '⚠️ No email'} "
                f"**{name}**  —  {len(assignee_groups[name]['tickets'])} ticket(s)",
                expanded=True,
            ):
                col_em, _ = st.columns([3, 1])
                em_edited = col_em.text_input(
                    "Recipient email", value=em if em != "—" else "",
                    key=f"ai_em_{name}"
                )
                subj_edited = st.text_input(
                    "Subject", value=info["subject"], key=f"ai_sub_{name}"
                )
                body_edited = st.text_area(
                    "Email body", value=info["body"],
                    height=220, key=f"ai_body_{name}"
                )

                c_send, c_regen = st.columns([2, 1])
                if c_send.button(
                    f"📤 Send to {name}", key=f"ai_send_{name}",
                    type="primary", use_container_width=True,
                    disabled=(not em_edited),
                ):
                    components.html(
                        f"<script>{open_mailto_js(em_edited, subj_edited, body_edited)}</script>",
                        height=0,
                    )
                    st.success(f"✅ Email client opened for {name} ({em_edited})")

                if c_regen.button(
                    "🔄 Regenerate", key=f"ai_regen_{name}",
                    use_container_width=True,
                ):
                    try:
                        import anthropic as _anthropic
                        client2  = _anthropic.Anthropic(api_key=anthropic_key)
                        tickets  = assignee_groups[name]["tickets"]
                        t_lines  = "\n".join(
                            f"  - Ticket {t.get('ticket_no','?')}: \"{t.get('ticket_title','')}\""
                            f" | Priority: {t.get('ticketpriorities','')} | Status: {t.get('ticketstatus','')}"
                            f" | Expected Close: {t.get('due_date_str','—')}"
                            + (f" | {t.get('days_overdue',0)} day(s) overdue" if t.get('is_overdue') else "")
                            for t in tickets
                        )
                        prompt2  = (
                            f"You are a support coordinator at Lumos Learning. Write a fresh, "
                            f"slightly different reminder email to {name} about:\n{t_lines}\n"
                            "Same guidelines as before. First line = subject, blank line, then body."
                        )
                        resp2    = client2.messages.create(
                            model="claude-sonnet-4-20250514",
                            max_tokens=600,
                            messages=[{"role": "user", "content": prompt2}],
                        )
                        raw2     = resp2.content[0].text.strip()
                        parts2   = raw2.split("\n", 1)
                        st.session_state.ai_emails[name]["subject"] = parts2[0].strip()
                        st.session_state.ai_emails[name]["body"]    = parts2[1].strip() if len(parts2) > 1 else raw2
                        st.rerun()
                    except Exception as exc2:
                        st.error(f"Regeneration failed: {exc2}")
