import os
import json
from typing import Annotated, Dict, List

import chainlit as cl
from autogen import ConversableAgent
from autogen.events.agent_events import ExecuteFunctionEvent, ExecutedFunctionEvent

# ---------------------------
#  Synthetic activity log
# ---------------------------
# Fixed, read-only, synthetic records. No real accounts, logs or systems are used.
# Each record: (user, day, hour, action, size_mb)
#   action is one of: login, failed_login, file_download, usb_copy, external_email
#   size_mb is the data volume for file_download / usb_copy / external_email, 0 otherwise.

ACTIONS = ("login", "failed_login", "file_download", "usb_copy", "external_email")

_RAW_LOG = [
    # alice: normal office-hours employee
    ("alice", "2026-12-01", 9, "login", 0),
    ("alice", "2026-12-01", 11, "file_download", 12),
    ("alice", "2026-12-02", 9, "login", 0),
    ("alice", "2026-12-02", 14, "file_download", 30),
    ("alice", "2026-12-03", 8, "login", 0),
    ("alice", "2026-12-03", 16, "external_email", 2),
    ("alice", "2026-12-04", 9, "login", 0),
    # bob: occasional failed login, otherwise normal
    ("bob", "2026-12-01", 9, "failed_login", 0),
    ("bob", "2026-12-01", 9, "login", 0),
    ("bob", "2026-12-02", 10, "login", 0),
    ("bob", "2026-12-02", 13, "file_download", 45),
    ("bob", "2026-12-03", 9, "login", 0),
    ("bob", "2026-12-04", 10, "login", 0),
    ("bob", "2026-12-04", 15, "external_email", 1),
    # carol: works late but no data movement
    ("carol", "2026-12-01", 22, "login", 0),
    ("carol", "2026-12-02", 23, "login", 0),
    ("carol", "2026-12-03", 21, "login", 0),
    ("carol", "2026-12-04", 9, "login", 0),
    ("carol", "2026-12-04", 11, "file_download", 8),
    # dan: off-hours logins, large downloads, USB copy, external email with data
    ("dan", "2026-12-01", 2, "login", 0),
    ("dan", "2026-12-01", 2, "file_download", 420),
    ("dan", "2026-12-02", 3, "login", 0),
    ("dan", "2026-12-02", 3, "file_download", 380),
    ("dan", "2026-12-02", 4, "usb_copy", 650),
    ("dan", "2026-12-03", 1, "login", 0),
    ("dan", "2026-12-03", 2, "external_email", 95),
    ("dan", "2026-12-04", 5, "login", 0),
    ("dan", "2026-12-04", 5, "external_email", 120),
    ("dan", "2026-12-04", 9, "login", 0),
    # eve: many failed logins (credential guessing pattern), no data movement
    ("eve", "2026-12-01", 10, "failed_login", 0),
    ("eve", "2026-12-01", 10, "failed_login", 0),
    ("eve", "2026-12-01", 10, "failed_login", 0),
    ("eve", "2026-12-01", 10, "failed_login", 0),
    ("eve", "2026-12-01", 10, "login", 0),
    ("eve", "2026-12-03", 9, "login", 0),
    ("eve", "2026-12-04", 9, "login", 0),
]

ACTIVITY_LOG: List[Dict] = [
    {"user": u, "day": d, "hour": h, "action": a, "size_mb": s}
    for (u, d, h, a, s) in _RAW_LOG
]

KNOWN_USERS = sorted({r["user"] for r in ACTIVITY_LOG})

# Fixed rules. Off-hours means before 06:00 or from 22:00 onwards.
OFF_HOURS_START = 22
OFF_HOURS_END = 6
THRESHOLDS = {
    "off_hours_logins": 3,
    "failed_logins": 3,
    "downloaded_mb": 500,
    "usb_copies": 1,
    "external_emails_mb": 100,
}

# ---------------------------
#  Tools (plain functions)
# ---------------------------


def list_monitored_users() -> Dict:
    """Return the users present in the synthetic log and the period it covers."""
    days = sorted({r["day"] for r in ACTIVITY_LOG})
    return {
        "ok": True,
        "users": KNOWN_USERS,
        "num_records": len(ACTIVITY_LOG),
        "period": {"from": days[0], "to": days[-1]},
        "action_types": list(ACTIONS),
    }


def summarize_user_activity(
    user: Annotated[
        str,
        "Name of the user to summarize. Must be one of the users returned by "
        "list_monitored_users: 'alice', 'bob', 'carol', 'dan', 'eve'.",
    ],
) -> Dict:
    """Return aggregated activity counts and rule-based risk signals for one user."""
    name = (user or "").strip().lower()
    if name not in KNOWN_USERS:
        return {
            "ok": False,
            "error": "unknown_user",
            "requested_user": user,
            "available_users": KNOWN_USERS,
            "message": f"User '{user}' is not in the log. Available users: {', '.join(KNOWN_USERS)}.",
        }

    rows = [r for r in ACTIVITY_LOG if r["user"] == name]

    off_hours_logins = sum(
        1
        for r in rows
        if r["action"] == "login" and (r["hour"] >= OFF_HOURS_START or r["hour"] < OFF_HOURS_END)
    )
    counts = {
        "logins": sum(1 for r in rows if r["action"] == "login"),
        "off_hours_logins": off_hours_logins,
        "failed_logins": sum(1 for r in rows if r["action"] == "failed_login"),
        "file_downloads": sum(1 for r in rows if r["action"] == "file_download"),
        "downloaded_mb": sum(r["size_mb"] for r in rows if r["action"] == "file_download"),
        "usb_copies": sum(1 for r in rows if r["action"] == "usb_copy"),
        "usb_copied_mb": sum(r["size_mb"] for r in rows if r["action"] == "usb_copy"),
        "external_emails": sum(1 for r in rows if r["action"] == "external_email"),
        "external_emails_mb": sum(r["size_mb"] for r in rows if r["action"] == "external_email"),
    }

    signals = []
    if counts["off_hours_logins"] >= THRESHOLDS["off_hours_logins"]:
        signals.append("off_hours_logins")
    if counts["failed_logins"] >= THRESHOLDS["failed_logins"]:
        signals.append("failed_logins")
    if counts["downloaded_mb"] >= THRESHOLDS["downloaded_mb"]:
        signals.append("large_downloads")
    if counts["usb_copies"] >= THRESHOLDS["usb_copies"]:
        signals.append("usb_copy")
    if counts["external_emails_mb"] >= THRESHOLDS["external_emails_mb"]:
        signals.append("large_external_email_volume")

    return {
        "ok": True,
        "user": name,
        "records_analyzed": len(rows),
        "period": {"from": min(r["day"] for r in rows), "to": max(r["day"] for r in rows)},
        "counts": counts,
        "risk_signals": signals,
        "signal_count": len(signals),
        "thresholds": {k: f"signal if >= {v}" for k, v in THRESHOLDS.items()},
        "note": "Signals are rule-based indicators over a small synthetic log, not proof of malicious intent.",
    }


# ---------------------------
#  LLM configuration
# ---------------------------

api_base_url = os.getenv("API_BASE_URL")
api_key = os.getenv("API_KEY")
model = os.getenv("MODEL", "openai/gpt-oss-120b")

if not api_key:
    raise RuntimeError(
        "API_KEY is not set. "
        "Set it in your .env file or docker compose environment."
    )

llm_config = {
    "config_list": [
        {
            "model": model,
            "api_key": api_key,
            "base_url": api_base_url,
            "price": [0, 0],
        }
    ],
}

# ---------------------------
#  System prompt
# ---------------------------

SYSTEM_PROMPT = """\
You are an insider-threat activity summary agent. You work with a small,
fixed, synthetic activity log (logins, failed logins, file downloads, USB
copies and external emails for five users over 1-4 December 2026). The
log is exposed only through tools. You never see raw records.

You have the following tools:
- list_monitored_users: list the users in the log, the period it covers
  and the action types.
- summarize_user_activity(user): return aggregated counts and rule-based
  risk signals for ONE user.

Rules:
1) If the user asks who or what is in the log, call list_monitored_users.
2) If the user asks about the activity, behavior or risk of a specific
   user, call summarize_user_activity for that user. Do not answer from
   memory or guess numbers.
3) If the user asks to compare users, call summarize_user_activity once
   per user and compare only the returned values.
4) After a tool call, answer using only the returned fields (counts,
   risk_signals, thresholds). Quote the numbers exactly.
5) If a tool returns ok=false, say that the user is not in the log and
   list the available users. Never invent data for an unknown user.
6) If the user does not name a user, or the name is ambiguous, ask which
   user they mean instead of guessing.
7) Risk signals are rule-based indicators, not proof of malicious intent.
   Never state that a person is guilty, malicious or an insider threat.
   You cannot conclude intent, identity, or anything about days or
   actions outside the log.
8) For small talk, answer briefly. For anything outside this log, say
   that you only have this synthetic activity log.

Always answer in English.
"""

WELCOME_MESSAGE = """\
Hello. I am the insider-threat activity summary agent for this lab.

I summarize a small synthetic activity log (logins, failed logins, file
downloads, USB copies and external emails). I can show aggregated counts
and rule-based risk signals per user, and I will tell you when a user is
not in the log. Try asking:

- Which users are in the log?
- Summarize the activity of dan.
- Summarize the activity of bob.

When I use a tool, Chainlit will show the call as an expandable step.
"""


def _format_content(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (dict, list, tuple)):
        return json.dumps(content, ensure_ascii=True, indent=2)
    return str(content)

def _final_answer(assistant: ConversableAgent, question: str, fallback: object) -> str:
    """Return the agent's answer to `question`.

    With max_turns=2 the framework adds a second, empty user turn after the real
    answer, and the agent replies to it with a generic line ("How can I help...").
    summary_method="last_msg" would then show that generic line instead of the real
    answer. We therefore take the last assistant text that comes after our question
    and before that empty auto-reply.
    """
    for messages in assistant.chat_messages.values():
        start = max(
            (i for i, m in enumerate(messages) if m.get("role") == "user" and m.get("content") == question),
            default=None,
        )
        if start is None:
            continue
        answer = ""
        for m in messages[start + 1:]:
            if m.get("role") == "user" and not (m.get("content") or "").strip():
                break
            if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
                answer = m["content"]
        if answer:
            return answer
    return _format_content(fallback)


# ---------------------------
#  Chainlit event handlers
# ---------------------------


@cl.on_chat_start
async def on_chat_start():
    """Create the AG2 assistant and store it in the user session."""
    assistant = ConversableAgent(
        name="insider_threat_summary_agent",
        system_message=SYSTEM_PROMPT,
        llm_config=llm_config,
        human_input_mode="NEVER",
        functions=[list_monitored_users, summarize_user_activity],
    )

    cl.user_session.set("assistant", assistant)
    await cl.Message(content=WELCOME_MESSAGE, author="insider_threat_summary_agent").send()


@cl.on_message
async def on_message(message: cl.Message):
    """Handle each user message using AG2 async single-agent execution."""
    assistant: ConversableAgent = cl.user_session.get("assistant")

    response = await assistant.a_run(
        message=message.content,
        clear_history=False,
        max_turns=2,
        summary_method="last_msg",
        user_input=False,
    )

    tool_inputs: dict[str, dict[str, str]] = {}

    async for event in response.events:
        if isinstance(event, ExecuteFunctionEvent):
            event_data = event.content
            tool_key = getattr(event_data, "call_id", None) or event_data.func_name
            tool_inputs[tool_key] = {
                "name": event_data.func_name,
                "input": _format_content(event_data.arguments) or "(no arguments)",
            }
            continue

        if not isinstance(event, ExecutedFunctionEvent):
            continue

        event_data = event.content
        tool_key = getattr(event_data, "call_id", None) or event_data.func_name
        step_data = tool_inputs.get(
            tool_key,
            {
                "name": event_data.func_name,
                "input": "(no arguments)",
            },
        )
        async with cl.Step(name=step_data["name"], type="tool") as step:
            step.input = step_data["input"]
            step.output = _format_content(event_data.content)

    summary = await response.summary
    final_text = _final_answer(assistant, message.content, summary)
    await cl.Message(content=final_text).send()
