# Lab 3: LLM Agents and Tool Usage

Welcome to the Chainlit interface for our Lab 3 agent.

This chat talks to the insider-threat activity summary agent. It is not only generating text: it calls Python functions exposed as tools, and each call is shown in the UI as an expandable step.

Suggested first prompts:

- `Which users are in the log?`
- `Summarize the activity of dan.`
- `Summarize the activity of mallory.`

The agent is implemented in `app/agent/app.py` and documented in `app/agent/README.md`. All data is synthetic.
