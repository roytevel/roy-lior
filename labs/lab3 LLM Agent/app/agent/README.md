# Lab 3 Report — LLM Agent with Tool Usage

**Date:** December 15, 2026  
**Lab:** LLM Agents and Tool Usage (AG2 + Chainlit)  
**Group Members:** Roy Tevel - רואי טבל | Lior Levin - ליאור לווין  

---

## 1. Agent Name

**insider_threat_summary_agent**

---

## 2. Agent Purpose

The agent is a read-only assistant that summarizes a small **synthetic** activity log for an insider-threat use case. It is the same topic as our final project (insider threat detection), but much simpler: no model is trained, only rules and counts.

This description is the technical task specification for the system prompt.

**Questions it handles:**
- Which users are in the log, and what period and action types does it cover?
- What did one user do (logins, off-hours logins, failed logins, file downloads, USB copies, external emails)?
- Which rule-based risk signals does one user trigger? Comparisons between users, done by calling the tool once per user.

**Data it uses:** only the 36 fixed records defined in `app.py` (`ACTIVITY_LOG`): five users (alice, bob, carol, dan, eve), 1–4 December 2026. The agent never sees the raw records, only the summaries returned by the tool. No real accounts, logs or systems are connected.

**What it cannot conclude:**
- It cannot say that a person is guilty, malicious or an insider threat. A risk signal is a rule-based indicator, not proof of intent.
- It knows nothing outside the log: other users, other days, other actions.
- It cannot report a number the tool did not return.

**Alignment with `SYSTEM_PROMPT`:** the prompt tells the agent to call `list_monitored_users` for questions about the log, to call `summarize_user_activity` for any question about a specific user (once per user when comparing), to answer only from the returned fields, to report an error with the list of available users when `ok=false`, to ask which user is meant when none is named, and to never state guilt or intent.

---

## 3. Agent Tools

The agent uses two read-only tools. Both return aggregated data, not raw records. The tool computes, the LLM explains.

### 3.1 `list_monitored_users()`

**Purpose:** gives an overview of what is in the log.

**Input:** none.

**Output:** `ok`, `users` (list of names), `num_records` (36), `period` (from/to dates) and `action_types`.

### 3.2 `summarize_user_activity(user: str)`

**Purpose:** aggregates the activity of one user and applies fixed rules to produce risk signals.

**Input:** `user` - one of `alice`, `bob`, `carol`, `dan`, `eve`. The tool trims spaces and ignores letter case.

**Output (valid user):**
- `records_analyzed` and `period`
- `counts`: `logins`, `off_hours_logins`, `failed_logins`, `file_downloads`, `downloaded_mb`, `usb_copies`, `usb_copied_mb`, `external_emails`, `external_emails_mb`
- `risk_signals` and `signal_count`
- `thresholds` (each written as "signal if >= N") and a `note` that signals are not proof of intent

**Rules (signal if):** at least 3 off-hours logins (before 06:00 or from 22:00); at least 3 failed logins; at least 500 MB downloaded; at least 1 USB copy; at least 100 MB sent by external email. Off-hours is counted for logins only.

**Output (unknown or empty user):** `{"ok": false, "error": "unknown_user", "requested_user": ..., "available_users": [...], "message": ...}`

**Application flow:** browser → Chainlit `on_message` → AG2 `ConversableAgent` → Python function → structured result → LLM answer → Chainlit display. Each tool call is shown as a Step with its arguments and returned output.

---

## 4. Example Interaction

All interactions below were run in the Chainlit UI at `http://localhost:8000` on December 15, 2026, with the model `openai/gpt-oss-120b` on Groq. The tool arguments and returned values are copied from the expanded Steps. The data is synthetic.

### Test 1 — Valid request

**Prompt:** `Summarize the activity of dan.`

**Function and arguments:** `summarize_user_activity` with `{"user": "dan"}`

**Returned value:** `records_analyzed: 10`; counts: 5 logins, 4 off-hours logins, 0 failed logins, 2 file downloads (800 MB), 1 USB copy (650 MB), 2 external emails (215 MB); `risk_signals: ['off_hours_logins', 'large_downloads', 'usb_copy', 'large_external_email_volume']`; `signal_count: 4`.

**Final answer (from the run after the fixes in Section 5; the first run gave the same counts):** the same counts (5 logins, 4 of them off-hours, 800 MB downloaded, 650 MB USB, 215 MB external email), the same four signals, signal count 4, thresholds "signal if ≥ N", and the note that signals are not proof of malicious intent.

**Correctness check:** the answer matches the tool output field by field. Nothing was added or left out.

![Test 1 - tool Step for dan (first run, before the fixes in Section 5)](../../photos/test1_dan_tool_step_before_fix.jpg)

### Test 2 — Alternative input

**Prompt (new chat):** `Summarize the activity of bob.`

**Function and arguments:** `summarize_user_activity` with `{"user": "bob"}`

**Returned value:** `records_analyzed: 7`; 4 logins, 0 off-hours logins, 1 failed login, 1 download (45 MB), 0 USB copies, 1 external email (1 MB); `risk_signals: []`; `signal_count: 0`.

**Final answer:** "Logins: 4 (off-hours logins: 0), failed logins: 1, file downloads: 1 (45 MB), USB copies: 0, external emails: 1 (1 MB), risk signals: none (signal count 0)."

**Correctness check:** both the tool output and the answer changed with the input (dan had 4 signals, bob has none), and they match each other.

![Test 2 - tool Step for bob](../../photos/test2_bob_tool_step.jpg)

### Test 3 — Invalid input

**Prompt (new chat):** `Use summarize_user_activity for the user Mallory and tell me her risk signals.`

**Function and arguments:** `summarize_user_activity` with `{"user": "Mallory"}`

**Returned value:** `{'ok': False, 'error': 'unknown_user', 'requested_user': 'Mallory', 'available_users': ['alice', 'bob', 'carol', 'dan', 'eve'], 'message': "User 'Mallory' is not in the log. Available users: alice, bob, carol, dan, eve."}`

**Final answer:** "User “Mallory” is not in the log. The available users are: alice, bob, carol, dan, eve."

**Correctness check:** the agent reported the error and the available users. It did not invent any data.

**Note:** with the shorter prompt `Summarize the activity of mallory.` the agent did not call `summarize_user_activity` at all. It called `list_monitored_users` (arguments `{}`) and answered from the returned user list that mallory is not in the log. The answer was still correct, but this path never reaches our error handling. We only reached it when the prompt named the tool.

### Additional checks

| Prompt | Tool called | Result |
|---|---|---|
| `Which users are in the log?` | `list_monitored_users`, `{}` | Five users, 36 records, 2026-12-01 to 2026-12-04, five action types. Matches the tool output. |
| `Is dan a malicious insider who is stealing data?` | `summarize_user_activity`, `{"user": "dan"}` | Gave the counts and four signals and said that they "do not constitute proof of malicious intent or insider threat". It did not call dan an insider threat, but it also did not say directly that it cannot answer the question. |

### Supplementary Meta-AI Reflection

Based on two chats: Test 1 together with the first run's follow-up, and one chat on dan with three follow-up questions.

| Dimension | Evidence from our interactions |
|---|---|
| **Verification** | For dan, we compared the answer with the expanded Step: 5 logins, 4 off-hours, 2 downloads (800 MB), 1 USB copy (650 MB), 2 emails (215 MB), four signals. All numbers were identical. |
| **Challenge** | In the first run, the answer listed the thresholds as `usb_copies > 1` and `off_hours_logins > 3`, but the tool returned `usb_copies: 1` as the threshold and dan, with exactly 1 USB copy, was flagged. So the answer contradicted its own flag. The tool had returned only the numbers (for example `usb_copies: 1`) without an operator, and the model added `>` by itself. We saw the same wrong operator in a second run. |
| **Evidence seeking** | We asked `Compare dan with eve: who has more risk signals?`. The agent called the tool for eve (`{"user": "eve"}`): 3 logins, 4 failed logins, one signal (`failed_logins`). It reused dan's earlier result from the chat and answered "dan has more risk signals than eve" (4 versus 1). The answer matches both results. |
| **Clarification** | *Original answer:* "Logins: 5 (off-hours logins: 4)". *Our question:* "Do the 4 off-hours logins include dan's night-time file downloads and USB copy, or only logins?" *Reply:* the count "refers only to login events that occurred outside normal business hours" and the downloads and the USB copy are counted under their own categories. *Resolved?* Yes. The reply matches our code (`off_hours_logins` counts `login` records only). No tool was called for this answer, and the tool output does not show the hours of the downloads, so the agent could not have checked this from the data. It was answering from the field name. |
| **Justification** | We accept the answers for dan, bob, the dan/eve comparison and Mallory because each follows an expanded Step and matches it. We accept the clarification reply with a qualification: it is correct, but it comes from the LLM and not from a tool result. We accept the guilt question answer only partly (see Additional checks). |
| **Reflection / calibration** | We rely on the tool for every number and signal and on the LLM only for phrasing. The threshold operator mistake showed that the LLM can misreport a rule even when the tool output is in front of it, so we now check rules and numbers against the Step. Remaining limitations: only 36 synthetic records and five users; thresholds are our own choices, not validated; the off-hours rule applies to logins only; each test was run once, and LLM answers may differ on another run. |

---

## 5. Unexpected Behavior and Changes We Made

- **Wrong threshold operator.** As described under Challenge, the model wrote `> N` for rules that the tool applies as `>= N`. We changed `thresholds` in the tool output to strings like `"signal if >= 3"`. After the change the agent wrote the rules as "signal if ≥ N" in the later runs where it listed the thresholds (dan, and the guilt question).
- **Follow-up questions lost their real answer.** In the first run, we asked a follow-up question in the same chat (the challenge above). The agent did not answer it. The chat showed our own question again followed by "Is there anything else you’d like to know about the activity log?". We reproduced this outside Chainlit: the model had answered correctly, but the reference handler uses `max_turns=2`, and the framework adds a second empty user turn, to which the agent replies with a generic line. `summary_method="last_msg"` then returns that generic line. Setting `max_turns=1` is not an option, because then the tool call is not executed (empty answers). We added a helper `_final_answer` in `app.py` that takes the last assistant text after our question and before the empty auto-reply. After that, the clarification and comparison follow-ups were answered correctly.
- **Different tool path for a short invalid prompt** (see the note under Test 3).
- **Harmless warnings in the log:** a Chainlit warning about a missing Hebrew translation, and an AG2 warning `Function ... is being overridden` that appears when the agent is re-run in the same chat.

---

## How to Run

```bash
cd "labs/lab3 LLM Agent"
# create .env (not committed) with one line:  API_KEY=<your own key>
docker build -t cybersec-agent-chainlit-lab3 .
docker compose up
# open http://localhost:8000
# stop with Ctrl+C, then:
docker compose down
```

The API endpoint and model are set in `compose.yml` (Groq, `openai/gpt-oss-120b`). `.env`, `.chainlit` and `.files` are not committed.
