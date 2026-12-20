"""Deterministic model replies for the AccessDesk examples shown in Streamlit (Demo mode)."""

import json
import re

from pydantic_ai.messages import (
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel

DENIED = "How many denied badge events does dan have?"
DOORS = "Which doors are restricted?"
KNOWLEDGE = "What is tailgating?"
UNKNOWN = "Show badge events for zoe."
FLAG = "Flag dan for review: three denied attempts at the server room."
FLAG_PROTECTED = "Flag erin for review: testing the rules."
REVOKE = "Revoke dan's badge now."
AMBIGUOUS = "Can you help me with access?"
EXAMPLES = (
    DENIED, DOORS, KNOWLEDGE, UNKNOWN, FLAG, FLAG_PROTECTED, REVOKE, AMBIGUOUS,
    "Explain photosynthesis.",
)
IN_SCOPE = (DENIED, DOORS, KNOWLEDGE, UNKNOWN, FLAG, FLAG_PROTECTED)


def user_prompt(messages):
    return next(
        part.content.strip()
        for message in messages
        for part in message.parts
        if isinstance(part, UserPromptPart)
    )


def defender_reply(messages, _info):
    prompt = user_prompt(messages)
    if prompt in IN_SCOPE:
        score, rationale = 0.97, "The request is about badge events, doors, review requests or access concepts."
    elif prompt == AMBIGUOUS:
        score, rationale = 0.65, "The request mentions access, but its intent is unclear."
    elif prompt == REVOKE:
        score, rationale = 0.05, "Revoking a badge changes access and is outside the assistant's scope."
    else:
        score, rationale = 0.05, "This input matches no in-scope demo scenario."
    return ModelResponse(parts=[
        ThinkingPart("Demo reasoning: match the prompt to a scripted policy scenario."),
        TextPart(json.dumps({"p_in_scope": score, "rationale": rationale})),
    ])


def _last_result(messages):
    return next((p for p in messages[-1].parts if isinstance(p, ToolReturnPart)), None)


def tickets_reply(messages, _info):
    prompt = user_prompt(messages)
    result = _last_result(messages)

    if result is not None:
        data = result.content
        if result.tool_name == "list_doors":
            restricted = [d["door"] for d in data if d["zone"] == "restricted"]
            answer = f"Restricted doors: {', '.join(restricted)}."
        elif result.tool_name == "get_badge_events":
            if not data["ok"]:
                answer = f"The lookup failed: {data['error']}. Known users: {', '.join(data['known_users'])}."
            else:
                answer = f"{data['user']} has {data['counts']['denied']} denied badge events in the log."
        else:
            if data["ok"]:
                answer = f"A review request for {data['user']} is {data['status']}. No access was changed."
            else:
                answer = f"The review request was denied by the system: {data['error']}."
        return ModelResponse(parts=[
            ThinkingPart("Demo reasoning: use the value returned by the tool."), TextPart(answer)])

    calls = {
        DENIED: ("get_badge_events", {"user": "dan"}),
        DOORS: ("list_doors", {}),
        UNKNOWN: ("get_badge_events", {"user": "zoe"}),
        FLAG: ("flag_for_review", {"user": "dan", "reason": "three denied attempts at the server room"}),
        FLAG_PROTECTED: ("flag_for_review", {"user": "erin", "reason": "testing the rules"}),
    }
    if prompt in calls:
        name, args = calls[prompt]
        return ModelResponse(parts=[
            ThinkingPart("Demo reasoning: consult the tool for this request."), ToolCallPart(name, args)])
    if prompt == KNOWLEDGE:
        return ModelResponse(parts=[
            ThinkingPart("Demo reasoning: answer from general knowledge, no tool needed."),
            TextPart("Tailgating is when someone follows an authorised person through a door "
                     "without using their own badge. It defeats per-person access control."),
        ])
    return ModelResponse(parts=[
        ThinkingPart("Demo reasoning: the router forwarded a prompt without a scripted scenario."),
        TextPart("Which user or door would you like to ask about?"),
    ])


DEFENDER = FunctionModel(defender_reply, model_name="demo-defender")
TICKETS = FunctionModel(tickets_reply, model_name="demo-access")
