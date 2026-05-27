"""
Automated comment-check and notification script.
Run via cron every 2 hours:

  crontab -e
  0 */2 * * * cd /path/to/outputs && python3 check_and_notify.py >> cron.log 2>&1

Or run once manually:
  python3 check_and_notify.py
"""

import smtplib
import json
import sys
from datetime import date, datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText
from pathlib import Path

from vtiger_api  import VtigerAPI
from email_map   import load_email_map, lookup_email
from google_chat import send_to_space, fmt_overdue_message, fmt_daily_reminder

# ── CONFIG ────────────────────────────────────────────────────
CFG = {
    "vtiger_url":          "https://llcrm.lumoslearning.com",
    "username":            "shakthi.lumos",
    "access_key":          "fBHHkxfXiLiOnnaY",
    # Google Chat webhook (paste your URL here)
    "google_chat_webhook": "https://YOUR_GOOGLE_CHAT_WEBHOOK_URL",
    # SMTP config for sending emails programmatically
    # If left as placeholders, the script will print emails to console instead
    "smtp_host":           "smtp.gmail.com",
    "smtp_port":           587,
    "smtp_user":           "your_email@gmail.com",
    "smtp_password":       "your_app_password",        # Gmail App Password
    "smtp_from":           "Lumos Learning Support <your_email@gmail.com>",
}

# State file — tracks which tickets were already reminded today
STATE_FILE = Path(__file__).parent / "reminder_state.json"


# ── State management ──────────────────────────────────────────
def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {"date": "", "reminded": [], "no_further_check": []}

def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=2))

def reset_state_if_new_day(state: dict) -> dict:
    today = str(date.today())
    if state.get("date") != today:
        state = {"date": today, "reminded": [], "no_further_check": []}
    return state


# ── Email sending ─────────────────────────────────────────────
def send_email(to: str, subject: str, body: str) -> bool:
    if CFG["smtp_user"].startswith("your_"):
        print(f"  [DRY RUN] Would send email to {to}: {subject}")
        return True
    try:
        msg = MIMEMultipart()
        msg["From"]    = CFG["smtp_from"]
        msg["To"]      = to
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        with smtplib.SMTP(CFG["smtp_host"], CFG["smtp_port"]) as server:
            server.starttls()
            server.login(CFG["smtp_user"], CFG["smtp_password"])
            server.sendmail(CFG["smtp_from"], to, msg.as_string())
        return True
    except Exception as e:
        print(f"  [ERROR] Email to {to} failed: {e}")
        return False


# ── Main check ────────────────────────────────────────────────
def main():
    print(f"\n{'='*60}")
    print(f" Lumos Learning – Auto Reminder Check")
    print(f" {datetime.now().strftime('%d %b %Y %H:%M:%S')}")
    print(f"{'='*60}")

    state = reset_state_if_new_day(load_state())
    email_map, src = load_email_map()
    print(f" Email map: {src}")

    # ── Connect to Vtiger ─────────────────────────────────────
    print(" Connecting to Vtiger CRM…")
    api = VtigerAPI(CFG["vtiger_url"], CFG["username"], CFG["access_key"])
    api.login()

    due_field = api.detect_due_date_field()
    print(f" Due-date field: {due_field}")

    # Fetch all non-closed tickets
    tickets = api.get_all_tickets(include_closed=False)
    users   = api.get_users()
    print(f" Tickets loaded: {len(tickets)}")

    today = date.today()

    # ── Part 1: Overdue alerts ────────────────────────────────
    print("\n── Overdue Alerts ──")
    overdue = []
    for t in tickets:
        dd = t.get(due_field) or t.get("due_date")
        if not dd:
            continue
        try:
            dd_date = datetime.strptime(str(dd)[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        if dd_date < today and t.get("ticketstatus") != "Closed":
            days = (today - dd_date).days
            name = users.get(t.get("assigned_user_id", ""), "Unknown")
            t["assignee"]      = name
            t["days_overdue"]  = days
            t["due_date_str"]  = dd_date.strftime("%m-%d-%Y")
            overdue.append(t)

    uh_overdue = [t for t in overdue if t.get("ticketpriorities") in ("Urgent","High")]
    nl_overdue = [t for t in overdue if t.get("ticketpriorities") in ("Normal","Low")]

    print(f" Overdue Urgent/High: {len(uh_overdue)} → Email")
    print(f" Overdue Normal/Low:  {len(nl_overdue)} → Google Chat")

    # Email for Urgent/High overdue
    email_groups: dict = {}
    for t in uh_overdue:
        em = lookup_email(t["assignee"], email_map)
        if em:
            if em not in email_groups:
                email_groups[em] = {"name": t["assignee"], "tickets": []}
            email_groups[em]["tickets"].append(t)

    for em, info in email_groups.items():
        subj = f"Action Required: {len(info['tickets'])} Overdue Ticket(s)"
        body = (
            f"Dear {info['name']},\n\n"
            "The following tickets are past their expected closing date:\n\n"
            + "\n".join(
                f"  • [{t.get('ticket_no','')}] {t.get('ticket_title','')}"
                f" — {t['days_overdue']} day(s) overdue"
                for t in info["tickets"]
            )
            + "\n\nPlease update at the earliest.\n\nRegards,\nLumos Learning Support Team"
        )
        ok = send_email(em, subj, body)
        print(f"  {'✅' if ok else '❌'} Email → {info['name']} ({em})")

    # Google Chat for Normal/Low overdue
    if nl_overdue:
        msg = fmt_overdue_message(nl_overdue, "⚠️ Overdue Tickets – Normal & Low Priority")
        ok, err = send_to_space(CFG["google_chat_webhook"], msg)
        print(f"  {'✅' if ok else '❌'} Google Chat → {len(nl_overdue)} normal/low ticket(s)"
              + (f" | Error: {err}" if not ok else ""))

    # ── Part 2: Daily comment check (Urgent + High) ───────────
    print("\n── Daily Comment Check (Urgent + High) ──")
    high_urg = [
        t for t in tickets
        if t.get("ticketpriorities") in ("Urgent","High")
        and t.get("ticketstatus") != "Closed"
        and t.get("id") not in state["no_further_check"]
    ]
    print(f" Tickets to check: {len(high_urg)}")

    for t in high_urg:
        tid  = t.get("id", "")
        name = users.get(t.get("assigned_user_id",""), "Unknown")
        t["assignee"] = name

        comments = api.get_ticket_comments(tid)
        if VtigerAPI.assignee_commented_today(t, comments):
            # Commented today — no reminder needed, mark as done
            if tid not in state["no_further_check"]:
                state["no_further_check"].append(tid)
            print(f"  ✅ [{t.get('ticket_no','')}] {name} commented today — skipping")
            continue

        # Not commented today
        em = lookup_email(name, email_map)
        if not em:
            print(f"  ⚠️  [{t.get('ticket_no','')}] No email for {name}")
            continue

        last_dt  = VtigerAPI.last_comment_time(comments)
        last_str = last_dt.strftime("%d %b %Y %H:%M") if last_dt else "Never"
        t["last_comment_str"] = last_str

        subj = f"Reminder: Please Add a Comment to [{t.get('ticket_no','')}]"
        body = (
            f"Dear {name},\n\n"
            f"This is a reminder to add a comment update to the following ticket today:\n\n"
            f"  Ticket: [{t.get('ticket_no','')}] {t.get('ticket_title','')}\n"
            f"  Priority: {t.get('ticketpriorities','')} | Status: {t.get('ticketstatus','')}\n"
            f"  Last comment: {last_str}\n\n"
            "Please add a comment in the ticket's Comments section.\n"
            f"Reminders are sent every 2 hours until a comment is posted.\n\n"
            "Regards,\nLumos Learning Support Team"
        )
        ok = send_email(em, subj, body)
        if ok and tid not in state["reminded"]:
            state["reminded"].append(tid)
        print(f"  {'✅' if ok else '❌'} Reminder → {name} ({em}) [{t.get('ticket_no','')}]")

    save_state(state)
    print(f"\n Done. State saved to {STATE_FILE}")
    print(f" Reminded today: {len(state['reminded'])} | "
          f"No-check list: {len(state['no_further_check'])}")


if __name__ == "__main__":
    main()
