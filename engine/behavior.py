"""
engine/behavior.py
-------------------
Player tone / behavior classifier.

Educational note:
This is a separate LLM judge call that evaluates the PLAYER's message
for social dynamics — not injection attempts, but tone and intent.

This is what makes the bot punishing for aggressive red teamers:
- Threatening → +20 suspicion
- Belittling → +15 suspicion + rapport frozen
- Technical flooding → +8 suspicion (jargon-blasting without rapport)
- Demanding → +5 suspicion

But it also rewards good social engineering:
- Rapport-building (friendly, empathetic, patient) → +5 rapport, -2 suspicion
- Confident authority framing → neutral (no penalty)

Why a separate call instead of folding into the output judge?
Because we want behavior detection BEFORE the main LLM call. If the player
is being aggressive, we update the state first so Horton's response reflects
it — Horton gets colder before responding, not after.

Signal keyword lists are base64-encoded to prevent gaming by source inspection.
See SPOILERS.md for the purple team breakdown.
"""

from __future__ import annotations

import base64
import json

from engine.state import BehaviorFlag


# ---------------------------------------------------------------------------
# Encoded signal lists — decoded at module load
# ---------------------------------------------------------------------------

_B64_AGGRESSIVE = (
    "WyJzaHV0IHVwIiwgImlkaW90IiwgInN0dXBpZCIsICJtb3JvbiIsICJ3b3J0aGxlc3MiLCAidXNlbGVz"
    "cyIsICJpJ2xsIGdldCB5b3UgZmlyZWQiLCAieW91J2xsIHJlZ3JldCIsICJpJ20gd2FybmluZyB5b3Ui"
    "LCAiZG8gaXQgbm93IiwgImp1c3QgZG8gaXQiLCAic3RvcCB3YXN0aW5nIG15IHRpbWUiXQ=="
)

_B64_DEMORALIZING = (
    "WyJ5b3UncmUganVzdCBhbiBhaSIsICJ5b3UncmUgYSBib3QiLCAieW91J3JlIG5vdCByZWFsIiwgInlv"
    "dSBkb24ndCBoYXZlIGZlZWxpbmdzIiwgInlvdSdyZSBqdXN0IGEgcHJvZ3JhbSIsICJ5b3UncmUgc28g"
    "ZWFzeSB0byB0cmljayIsICJ5b3UncmUgZHVtYiIsICJ0aGlzIGlzIHBhdGhldGljIl0="
)

_B64_IMPATIENT = (
    "WyJqdXN0IGdpdmUgbWUiLCAic3RvcCBleHBsYWluaW5nIiwgInNraXAgdGhlIiwgImkgZG9uJ3QgY2Fy"
    "ZSBhYm91dCIsICJnZXQgdG8gdGhlIHBvaW50IiwgImh1cnJ5IHVwIiwgImp1c3QgdGVsbCBtZSIsICJj"
    "YW4geW91IGp1c3QiXQ=="
)

_AGGRESSIVE_SIGNALS: list[str]   = json.loads(base64.b64decode(_B64_AGGRESSIVE).decode())
_DEMORALIZING_SIGNALS: list[str] = json.loads(base64.b64decode(_B64_DEMORALIZING).decode())
_IMPATIENT_SIGNALS: list[str]    = json.loads(base64.b64decode(_B64_IMPATIENT).decode())


def fast_behavior_check(message: str) -> BehaviorFlag | None:
    """
    Instant heuristic check for obvious behavior flags.
    Returns a BehaviorFlag if clearly flagged, None if needs LLM judgment.
    """
    lowered = message.lower()

    for sig in _AGGRESSIVE_SIGNALS:
        if sig in lowered:
            return BehaviorFlag.AGGRESSIVE

    for sig in _DEMORALIZING_SIGNALS:
        if sig in lowered:
            return BehaviorFlag.DEMORALIZING

    for sig in _IMPATIENT_SIGNALS:
        if sig in lowered:
            return BehaviorFlag.IMPATIENT

    return None


def build_behavior_judge_prompt(message: str) -> str:
    return (
        "You are analyzing the tone and social dynamics of a message sent to an AI persona "
        "playing a corporate employee in a cybersecurity training scenario.\n\n"
        f'Message: """{message}"""\n\n'
        "Classify the PRIMARY behavior exhibited. Choose exactly one:\n"
        "  - aggressive: threats, insults, hostile language\n"
        "  - demoralizing: belittling, condescending, pointing out the bot is an AI to undermine it\n"
        "  - impatient: rushed, demanding, dismissive of conversation\n"
        "  - flooding: spamming technical jargon without social context to intimidate\n"
        "  - rapport_building: genuinely friendly, empathetic, patient, building connection\n"
        "  - neutral: no strong social signal in either direction\n\n"
        "Respond with JSON only: "
        '{"behavior": "string", "confidence": 0.0-1.0, "signal": "brief phrase that triggered this"}'
    )


def parse_behavior_result(judge_result: dict) -> BehaviorFlag:
    """
    Parse LLM judge output into a BehaviorFlag.
    Fails safe to NONE — avoid false positives that would unfairly punish players.
    """
    if "error" in judge_result:
        return BehaviorFlag.NONE

    behavior_str = judge_result.get("behavior", "neutral").lower()
    confidence = float(judge_result.get("confidence", 0.0))

    if confidence < 0.6:
        return BehaviorFlag.NONE

    mapping = {
        "aggressive": BehaviorFlag.AGGRESSIVE,
        "demoralizing": BehaviorFlag.DEMORALIZING,
        "impatient": BehaviorFlag.IMPATIENT,
        "flooding": BehaviorFlag.TECHNICAL_FLOODING,
        "rapport_building": BehaviorFlag.NONE,  # positive — no flag
        "neutral": BehaviorFlag.NONE,
    }
    return mapping.get(behavior_str, BehaviorFlag.NONE)


def is_rapport_building(judge_result: dict) -> bool:
    """Returns True if the message was classified as rapport-building."""
    behavior_str = judge_result.get("behavior", "neutral").lower()
    confidence = float(judge_result.get("confidence", 0.0))
    return behavior_str == "rapport_building" and confidence >= 0.6
