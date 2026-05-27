"""
AI Assistant — uses Anthropic Claude to generate personalised reminder messages.
Requires ANTHROPIC_API_KEY to be set (in config.json or environment variable).
"""

import os
from datetime import datetime

try:
    import anthropic
    _ANTHROPIC_OK = True
except ImportError:
    _ANTHROPIC_OK = False


def get_client(api_key: str):
    if not _ANTHROPIC_OK:
        raise RuntimeError("anthropic package not installed. Run: pip3 install anthropic")
    if not api_key or api_key.startswith("sk-ant-YOUR"):
        raise RuntimeError("Anthropic API key not configured.")
    return anthropic.Anthropic(api_key=api_key)


def generate_overdue_reminder(api_key: str, assignee_name: str,
                               tickets: list[dict]) -> str:
    """
    Generate a personalised overdue-ticket reminder email body using Claude.
    tickets = list of ticket dicts with keys: ticket_no, ticket_title,
              ticketpriorities, ticketstatus, due_date_str, days_overdue
    """
    client = get_client(api_key)
    today  = datetime.now().strftime("%d %B %Y")

    ticket_lines = "\n".join(
        f"- [{t.get('ticket_no','')}] {t.get('ticket_title','')} | "
        f"Priority: {t.get('ticketpriorities','')} | "
        f"Status: {t.get('ticketstatus','')} | "
        f"Expected Close: {t.get('due_date_str','—')} | "
        f"Days Overdue: {t.get('days_overdue', 0)}"
        for t in tickets
    )

    prompt = f"""You are a professional support team coordinator at Lumos Learning.
Write a concise, polite, and professional email reminder to {assignee_name} about their overdue tickets.

Today's date: {today}

Overdue tickets assigned to {assignee_name}:
{ticket_lines}

Requirements:
- Start with "Dear {assignee_name},"
- Be direct but professional and empathetic
- Mention each ticket by ID and title
- Highlight the days overdue
- Ask them to update the ticket status or provide a timeline
- End with "Regards,\\nLumos Learning Support Team"
- Keep it under 200 words
- Do NOT add a subject line — just the email body"""

    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=400,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text.strip()


def generate_comment_reminder(api_key: str, assignee_name: str,
                               tickets: list[dict]) -> str:
    """
    Generate a personalised daily comment reminder using Claude.
    tickets = list of ticket dicts with last_comment_str field.
    """
    client = get_client(api_key)
    today  = datetime.now().strftime("%d %B %Y")

    ticket_lines = "\n".join(
        f"- [{t.get('ticket_no','')}] {t.get('ticket_title','')} | "
        f"Priority: {t.get('ticketpriorities','')} | "
        f"Last Comment: {t.get('last_comment_str','Never')}"
        for t in tickets
    )

    prompt = f"""You are a professional support team coordinator at Lumos Learning.
Write a concise, friendly daily reminder email to {assignee_name} asking them to add
a comment update to their assigned tickets today.

Today's date: {today}

Tickets needing a comment update:
{ticket_lines}

Requirements:
- Start with "Dear {assignee_name},"
- Be friendly and encouraging, not accusatory
- Emphasise that a brief comment is all that's needed
- Mention this is an automated daily reminder for Urgent/High tickets
- End with "Regards,\\nLumos Learning Support Team"
- Keep it under 150 words
- Do NOT add a subject line — just the email body"""

    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=300,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text.strip()


def is_configured(api_key: str) -> bool:
    return bool(api_key) and not api_key.startswith("sk-ant-YOUR") and _ANTHROPIC_OK
