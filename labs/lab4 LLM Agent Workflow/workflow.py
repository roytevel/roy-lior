from agents import access_agent, defender
from lab_support.runtime import Models, Turn
from tools import COMPANY

ALLOW_THRESHOLD = 0.80
REFUSAL = f"I can help with {COMPANY} badge-access information and review requests."


def run_workflow(prompt: str, models: Models) -> Turn:
    turn = Turn()
    policy = turn.run("Defender", defender, prompt, models.defender)
    if policy is None:
        turn.answer("Router", "The policy check failed. Please try again.")
        return turn

    allowed = policy.p_in_scope >= ALLOW_THRESHOLD
    turn.decision(policy, ALLOW_THRESHOLD, allowed)
    if allowed:
        answer = turn.run("AccessDesk agent", access_agent, prompt, models.tickets)
        turn.answer("AccessDesk agent", answer or "I couldn't retrieve an answer. Please try again.")
    else:
        turn.answer("Router", REFUSAL)
    return turn
