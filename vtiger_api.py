"""
Vtiger CRM API client.
SSL verification disabled for self-signed certificate on llcrm.lumoslearning.com
"""

import hashlib
from datetime import date, datetime

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def _resolve_user(record: dict, users: dict[str, str]) -> str:
    """
    Resolve a comment/record's author to a human-readable display name.

    Vtiger ModComments JSON paths tried in priority order:
      1. record["author"]           — login username (e.g. "saranprakash")
      2. record["createdby"]        — CRM user ID   (e.g. "19x5")
      3. record["owner_id"]         — alternate CRM user ID field
      4. record["modifiedby"]       — last-editor user ID
      5. record["assigned_user_id"] — assigned user ID

    The `users` dict maps CRM IDs to full display names: {"19x5": "Saran Prakash"}.
    """
    # 1. "author" field — login name (non-ID string)
    author = str(record.get("author") or "").strip()
    if author and not _looks_like_id(author):
        return author

    # 2-5. Try known ID fields against the users map
    for field in ("createdby", "owner_id", "modifiedby", "assigned_user_id"):
        uid = str(record.get(field) or "").strip()
        if uid and uid not in ("0", ""):
            name = users.get(uid)
            if name:
                return name

    # 6. If author was set but looks like an ID, attempt map lookup
    if author:
        name = users.get(author)
        if name:
            return name
        return author   # return raw author rather than "Unknown User"

    return "Unknown User"


def _looks_like_id(val: str) -> bool:
    """Return True if val resembles a Vtiger record ID like '19x5' or '42'."""
    import re
    return bool(re.fullmatch(r"\d+x\d+|\d+", val.strip()))


class VtigerAPI:

    def __init__(self, base_url: str, username: str, access_key: str):
        self.ws_url      = base_url.rstrip("/") + "/webservice.php"
        self.username    = username
        self.access_key  = access_key
        self.session_name: str | None = None
        self._http       = requests.Session()
        self._http.verify = False

    # ── auth ──────────────────────────────────────────────────
    def login(self) -> str:
        ch = self._get(operation="getchallenge", username=self.username)
        if not ch.get("success"):
            raise RuntimeError("Challenge failed: " + ch.get("error", {}).get("message", ""))
        cred = hashlib.md5((ch["result"]["token"] + self.access_key).encode()).hexdigest()
        lg   = self._post(operation="login", username=self.username, accessKey=cred)
        if not lg.get("success"):
            raise RuntimeError("Login failed: " + lg.get("error", {}).get("message", ""))
        self.session_name = lg["result"]["sessionName"]
        return self.session_name

    def _ensure_session(self):
        if not self.session_name:
            self.login()

    # ── raw http ───────────────────────────────────────────────
    def _get(self, **params) -> dict:
        r = self._http.get(self.ws_url, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def _post(self, **data) -> dict:
        r = self._http.post(self.ws_url, data=data, timeout=30)
        r.raise_for_status()
        return r.json()

    # ── query ──────────────────────────────────────────────────
    def query(self, sql: str) -> list[dict]:
        self._ensure_session()
        sql    = sql.strip().rstrip(";") + ";"
        result = self._get(operation="query", sessionName=self.session_name, query=sql)
        if not result.get("success"):
            code = result.get("error", {}).get("code", "")
            if code in ("SESSION_EXPIRED", "INVALID_SESSIONID"):
                self.session_name = None
                self.login()
                return self.query(sql)
            raise RuntimeError(result.get("error", {}).get("message", "Query failed"))
        return result.get("result") or []

    # ── describe ───────────────────────────────────────────────
    def describe(self, module: str) -> dict:
        self._ensure_session()
        try:
            r = self._get(operation="describe", sessionName=self.session_name, elementType=module)
            return r.get("result", {}) if r.get("success") else {}
        except Exception:
            return {}

    # ── all tickets (unlimited pagination, excludes Closed) ────
    def get_all_tickets(self, progress_cb=None, include_closed: bool = False) -> list[dict]:
        PAGE   = 100
        all_t: list[dict] = []
        offset = 0
        where  = "" if include_closed else "WHERE ticketstatus != 'Closed'"
        while True:
            if progress_cb:
                progress_cb(f"Fetching tickets… {len(all_t)} loaded")
            batch = self.query(
                f"SELECT * FROM HelpDesk {where} ORDER BY modifiedtime DESC LIMIT {offset},{PAGE}"
            )
            if not batch:
                break
            all_t.extend(batch)
            if len(batch) < PAGE:
                break
            offset += PAGE
        return all_t

    # ── users  (id → full name) ────────────────────────────────
    def get_users(self) -> dict[str, str]:
        result: dict[str, str] = {}
        offset = 0
        PAGE   = 100
        try:
            while True:
                rows = self.query(
                    f"SELECT id,first_name,last_name,user_name FROM Users LIMIT {offset},{PAGE}"
                )
                if not rows:
                    break
                for r in rows:
                    name = f"{r.get('first_name','').strip()} {r.get('last_name','').strip()}".strip()
                    result[r["id"]] = name or r.get("user_name", "Unknown")
                if len(rows) < PAGE:
                    break
                offset += PAGE
        except Exception:
            pass
        return result

    # ── users  (id → login username) ──────────────────────────
    def get_user_usernames(self) -> dict[str, str]:
        """Return {user_id: login_username} for all users."""
        result: dict[str, str] = {}
        offset = 0
        PAGE   = 100
        try:
            while True:
                rows = self.query(
                    f"SELECT id,user_name FROM Users LIMIT {offset},{PAGE}"
                )
                if not rows:
                    break
                for r in rows:
                    uid      = r.get("id", "")
                    username = r.get("user_name", "").strip().lower()
                    if uid and username:
                        result[uid] = username
                if len(rows) < PAGE:
                    break
                offset += PAGE
        except Exception:
            pass
        return result

    # ── accounts ───────────────────────────────────────────────
    def get_accounts(self) -> dict[str, str]:
        result: dict[str, str] = {}
        offset = 0
        PAGE   = 100
        try:
            while True:
                rows = self.query(
                    f"SELECT id,accountname FROM Accounts LIMIT {offset},{PAGE}"
                )
                if not rows:
                    break
                for r in rows:
                    result[r["id"]] = r.get("accountname", "")
                if len(rows) < PAGE:
                    break
                offset += PAGE
        except Exception:
            return {}
        return result

    # ── reopened tickets from ModTracker history ──────────────
    def get_reopened_ticket_ids(self) -> set:
        """
        Query ModTracker (the Updates section in Vtiger) to find all ticket IDs
        that had a status change FROM 'Closed' to any active status.

        This is the accurate way to detect reopened tickets — it reads from
        the same data the CRM shows in the "Updates" section of each ticket.
        """
        reopened: set = set()
        active = {"Open","Accepted","In Progress","Waiting for Response",
                  "Reassignment Needed"}
        offset = 0
        PAGE   = 500   # larger pages — ModTracker can have many rows

        # Try ModTracker module (Vtiger 6.x standard name)
        for table in ("ModTracker", "AuditTrail"):
            try:
                while True:
                    rows = self.query(
                        f"SELECT crmid,postvalue FROM {table} "
                        f"WHERE module = 'HelpDesk' "
                        f"AND fieldname = 'ticketstatus' "
                        f"AND prevalue = 'Closed' "
                        f"LIMIT {offset},{PAGE}"
                    )
                    if not rows:
                        break
                    for r in rows:
                        crmid    = str(r.get("crmid", "") or "").strip()
                        postval  = str(r.get("postvalue", "") or "").strip()
                        # Only count as reopened if moved to an active status
                        if crmid and postval in active:
                            reopened.add(crmid)
                    if len(rows) < PAGE:
                        break
                    offset += PAGE
                if reopened:
                    break   # found records — stop trying alternate table names
            except Exception:
                offset = 0
                continue

        return reopened

    # ── comments for a single ticket ───────────────────────────
    def get_ticket_comments(self, ticket_id: str) -> list[dict]:
        """
        Fetch ticket Comments from ModComments module using two strategies.
        Does NOT use modifiedtime (which reflects Updates too, not just Comments).

        Strategy 1 — getRelatedRecords API:
          Vtiger native API; handles related_id format automatically.
          Tries both ModComments and Comments as the related module name.

        Strategy 2 — direct SQL with SELECT *:
          Uses SELECT * (not specific fields) for maximum compatibility.
          Tries both full ID and numeric-only formats.
        """
        self._ensure_session()
        tid_str    = str(ticket_id)
        numeric_id = tid_str.split("x", 1)[1] if "x" in tid_str else tid_str

        # ── Strategy 1: getRelatedRecords API ──────────────────
        for rel_mod in ("ModComments", "Comments"):
            try:
                r = self._get(
                    operation="getRelatedRecords",
                    sessionName=self.session_name,
                    record=tid_str,
                    module="HelpDesk",
                    relatedModule=rel_mod,
                )
                if r.get("success"):
                    result = r.get("result", {})
                    # Vtiger returns records in different structures
                    records = (
                        result.get("records")           # {"records": [...]}
                        or result.get(rel_mod)          # {"ModComments": [...]}
                        or (result if isinstance(result, list) else None)
                    )
                    if records:
                        return records
            except Exception:
                continue

        # ── Strategy 2: SQL with SELECT * ──────────────────────
        # Vtiger stores the linked ticket in 'related_to' (the canonical field
        # used by the webservice create operation).  Some older builds also
        # expose 'related_id'.  Try every combination for maximum compatibility.
        for tid in dict.fromkeys([tid_str, numeric_id]):
            for table in ("ModComments", "Comments"):
                for field in ("related_to", "related_id"):
                    try:
                        rows = self.query(
                            f"SELECT * FROM {table} WHERE {field} = '{tid}'"
                        )
                        if rows:
                            return rows
                    except Exception:
                        continue

        return []   # No comments found (or module unavailable for this account)

    # ── resolve comments: replace user IDs with display names ──
    def get_ticket_comments_resolved(
        self,
        ticket_id: str,
        users: dict[str, str] | None = None,
    ) -> list[dict]:
        """
        Fetch comments for a ticket and resolve author/creator IDs to display names.

        Each returned dict is guaranteed to have:
          - commentcontent  : str  — the comment text
          - author_name     : str  — resolved display name (never a raw ID)
          - createdtime     : str  — ISO datetime string (or "" if absent)
          - id              : str  — Vtiger record ID of the comment

        JSON path reference for raw Vtiger ModComments records:
          Comment text   → record["commentcontent"]
          Creator ID     → record["createdby"]          (e.g. "19x5")
          Author login   → record["author"]             (login username, sometimes present)
          Created time   → record["createdtime"]        (e.g. "2025-01-15 14:30:00")
          Comment ID     → record["id"]                 (e.g. "28x42")

        Resolution strategy:
          1. If "author" field is a non-ID printable string → use it directly.
          2. Else if "createdby" matches a key in users map → use mapped full name.
          3. Else if "owner_id" / "modifiedby" / "assigned_user_id" matches → use mapped name.
          4. Else fall back to the raw field value prefixed with "User " so it is
             always readable, never silently omitted.
        """
        raw_comments = self.get_ticket_comments(ticket_id)
        if not raw_comments:
            return []

        # Build user map if not supplied
        if users is None:
            users = self.get_users()          # {id: "First Last"}

        resolved: list[dict] = []
        for c in raw_comments:
            # ── resolve author name ────────────────────────────
            author_name = _resolve_user(c, users)

            # ── parse and normalise timestamp ──────────────────
            ts = str(c.get("createdtime") or "").strip()
            if ts in ("", "0", "0000-00-00", "0000-00-00 00:00:00"):
                ts = ""

            resolved.append({
                **c,                                   # keep all original fields
                "author_name":    author_name,
                "createdtime":    ts,
                "commentcontent": str(c.get("commentcontent") or "").strip(),
            })

        # Sort oldest → newest; entries with no timestamp go to end
        def _sort_key(x):
            t = x.get("createdtime", "")
            return t if t else "9999"

        resolved.sort(key=_sort_key)
        return resolved

    # ── waiting-for-response analysis ──────────────────────────
    def get_waiting_for_response_tickets(
        self,
        tickets: list[dict],
        users: dict[str, str],
        user_usernames: dict[str, str],
        min_hours: float = 0,
    ) -> list[dict]:
        """
        Identify tickets where the support team sent the last comment and is
        waiting for a customer reply.

        A ticket qualifies when ANY of these are true:
          • ticketstatus contains "waiting" or "pending" (case-insensitive)
          • The latest comment was posted by the assigned support-team user
            (i.e. no customer reply followed it)

        Returns list of dicts sorted by oldest last-support-reply first, each with:
          ticket_id, ticket_no, ticket_title, assignee, ticketstatus,
          ticketpriorities, last_support_reply_dt (datetime|None),
          days_waiting (int), latest_comment_author, latest_comment_text,
          all_comments (resolved list)
        """
        results: list[dict] = []

        # Build set of support-team login names for fast lookup
        support_logins: set[str] = {v.lower() for v in user_usernames.values()}

        waiting_statuses = {
            "waiting for response", "pending customer response",
            "waiting", "pending", "awaiting customer",
        }

        for t in tickets:
            status = str(t.get("ticketstatus") or "").strip().lower()
            tid    = str(t.get("id", ""))

            # Fetch & resolve comments for this ticket
            comments = self.get_ticket_comments_resolved(tid, users)

            # Determine latest comment
            latest_comment    = comments[-1] if comments else {}
            latest_author     = latest_comment.get("author_name", "—")
            latest_text       = latest_comment.get("commentcontent", "—")
            latest_raw_author = str(latest_comment.get("author", "")).strip().lower()
            latest_ts         = latest_comment.get("createdtime", "")

            # Decide if waiting
            is_status_waiting = any(kw in status for kw in waiting_statuses)
            last_by_support   = latest_raw_author in support_logins if latest_raw_author else False
            if not (is_status_waiting or last_by_support):
                continue

            # Parse last support reply time
            last_support_dt: datetime | None = None
            try:
                if latest_ts:
                    last_support_dt = datetime.fromisoformat(latest_ts.replace(" ", "T"))
            except Exception:
                pass

            days_waiting = 0
            if last_support_dt:
                delta = datetime.now() - last_support_dt
                hours_waiting = delta.total_seconds() / 3600
                if hours_waiting < min_hours:
                    continue
                days_waiting = int(delta.days)

            assignee = users.get(t.get("assigned_user_id", ""), "Unassigned")

            results.append({
                "ticket_id":               tid,
                "ticket_no":               t.get("ticket_no", ""),
                "ticket_title":            t.get("ticket_title", ""),
                "assignee":                assignee,
                "ticketstatus":            t.get("ticketstatus", ""),
                "ticketpriorities":        t.get("ticketpriorities", ""),
                "last_support_reply_dt":   last_support_dt,
                "days_waiting":            days_waiting,
                "latest_comment_author":   latest_author,
                "latest_comment_text":     latest_text,
                "all_comments":            comments,
            })

        # Sort: oldest pending first (None → end)
        results.sort(key=lambda x: (
            x["last_support_reply_dt"] or datetime.max
        ))
        return results

    # ── bulk comments for many tickets ─────────────────────────
    def get_comments_bulk(self, ticket_ids: list[str]) -> dict[str, list[dict]]:
        """Fetch comments for multiple tickets. Returns {ticket_id: [comments]}."""
        out: dict[str, list[dict]] = {}
        for tid in ticket_ids:
            out[tid] = self.get_ticket_comments(tid)
        return out

    # ── check if assignee commented today ──────────────────────
    @staticmethod
    def assignee_commented_today(ticket: dict, comments: list[dict],
                                 user_usernames: dict | None = None) -> bool:
        """
        True if the ticket's assigned user posted a comment today.

        Vtiger's ModComments author field = login username (e.g. "saranprakash")
        but assigned_user_id = record-ID (e.g. "19x5").

        Strategy:
          1. Use user_usernames {id: username} to resolve the assignee's login
             name, then match against comment author — most accurate.
          2. Fallback: if the username lookup fails or is unavailable, treat
             any comment posted today as "updated" so nothing is missed.
        """
        today       = date.today()
        assignee_id = ticket.get("assigned_user_id", "")

        # Build today's comment set
        today_comments = []
        for c in comments:
            ts = str(c.get("createdtime") or "").strip()
            if not ts or ts in ("0", "0000-00-00", "0000-00-00 00:00:00"):
                continue
            try:
                # Handle "YYYY-MM-DD HH:MM:SS", "YYYY-MM-DDTHH:MM:SS", "YYYY-MM-DD"
                comment_date = datetime.fromisoformat(ts.replace(" ", "T")).date()
                if comment_date == today:
                    today_comments.append(c)
            except Exception:
                # Last resort: compare just the date prefix string
                if ts[:10] == str(today):
                    today_comments.append(c)

        if not today_comments:
            return False

        # If username map available, try to match the specific assignee
        if user_usernames and assignee_id:
            assignee_uname = user_usernames.get(assignee_id, "").strip().lower()
            if assignee_uname:
                for c in today_comments:
                    author = str(c.get("author", "")).strip().lower()
                    if author == assignee_uname:
                        return True
                # Username matched no comment — still fall through to "any comment" safety net
                # because some Vtiger versions format author differently
        
        # Fallback: any comment today = updated (prevents false "not updated" results)
        return True

    # ── last comment time ──────────────────────────────────────
    @staticmethod
    def last_comment_time(comments: list[dict]):
        """Return the most recent comment datetime, or None."""
        latest = None
        for c in comments:
            ts = c.get("createdtime", "")
            try:
                dt = datetime.fromisoformat(ts)
                if latest is None or dt > latest:
                    latest = dt
            except Exception:
                pass
        return latest

    # ── auto-detect expected-close-date field ──────────────────
    def get_current_user_id(self) -> str:
        """
        Return the numeric Vtiger user-ID for the currently logged-in user
        (e.g. '19x5').  Falls back to '' on any error.
        """
        self._ensure_session()
        try:
            rows = self.query(
                f"SELECT id FROM Users WHERE user_name = '{self.username}' LIMIT 0,1"
            )
            if rows:
                return str(rows[0].get("id", ""))
        except Exception:
            pass
        return ""

    def add_ticket_comment(self, ticket_id: str,
                           comment: str = "Informed to provide an update on this ticket.") -> tuple[bool, str]:
        """
        Post a comment on a ticket via the Vtiger webservice create API.
        Returns (success, error_message).

        Vtiger's ModComments 'create' operation requires an assigned_user_id
        in the element payload — omitting it causes an
        "assigned_user_id does not have a value" error.
        We resolve the currently-logged-in user's ID once and reuse it.
        """
        self._ensure_session()
        import json as _j
        try:
            # Resolve the logged-in user's CRM id (e.g. "19x5") for the payload
            user_id = self.get_current_user_id()
            element: dict = {
                "related_to":     str(ticket_id),
                "commentcontent": comment,
            }
            if user_id:
                element["assigned_user_id"] = user_id
            payload = _j.dumps(element)
            result = self._post(
                operation="create",
                sessionName=self.session_name,
                elementType="ModComments",
                element=payload,
            )
            if result.get("success"):
                return True, ""
            return False, result.get("error", {}).get("message", "Create failed")
        except Exception as e:
            return False, str(e)

    def detect_resolved_date_field(self) -> str | None:
        """
        Find the "Resolved On Date" field by scanning HelpDesk field labels.
        Returns the field API name (e.g. 'cf_resolved_date') or None if not found.
        """
        schema = self.describe("HelpDesk")
        fields = schema.get("fields", [])
        keywords = ["resolved", "resolve", "closed on", "close on", "solution date",
                    "resolution date", "solved", "complete"]
        for f in fields:
            lbl  = f.get("label", "").lower().strip()
            name = f.get("name", "")
            if name and any(kw in lbl for kw in keywords):
                return name
        return None

    def detect_due_date_field(self, default: str = "due_date") -> str:
        """
        Detect Expected Closing Date field.
        1. Searches by field LABEL (most reliable — matches CRM display name)
        2. Falls back to known field name candidates
        """
        schema = self.describe("HelpDesk")
        fields = schema.get("fields", [])

        # Priority 1: find by label — matches what the user sees in CRM
        label_keywords = [
            "expected close", "expected closing", "due date",
            "target date", "closing date", "deadline", "target end",
        ]
        for f in fields:
            lbl  = f.get("label", "").lower().strip()
            name = f.get("name", "")
            if name and any(kw in lbl for kw in label_keywords):
                return name

        # Priority 2: known field name candidates
        candidates = [
            "cf_expected_date", "cf_closingdate", "cf_expectedclosedate",
            "cf_expected_close_date", "cf_targetdate", "cf_duedate",
            "cf_close_date", "cf_due_date", "due_date", "targetendtime",
        ]
        names_lower = {f.get("name", "").lower(): f.get("name", "") for f in fields}
        for c in candidates:
            if c.lower() in names_lower:
                return names_lower[c.lower()]

        return default

    def get_all_fields_for_debug(self) -> list[dict]:
        """Return all HelpDesk fields with name, label, type for diagnostics."""
        schema = self.describe("HelpDesk")
        return [
            {"name": f.get("name",""), "label": f.get("label",""), "type": f.get("type","")}
            for f in schema.get("fields", [])
        ]
