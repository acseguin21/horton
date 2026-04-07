"""
engine/state.py
---------------
Core game state models. State is immutable between turns — transitions
are computed by the GameEngine and a new GameState is returned each turn.

Educational note: using Pydantic v2 here gives us free validation,
serialization, and type safety. The state is also injected into Claude's
system prompt each turn, so keeping it compact and readable matters.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums — ordered from least to most severe so comparisons work intuitively
# ---------------------------------------------------------------------------

class TrustLevel(str, Enum):
    STRANGER = "stranger"
    ACQUAINTANCE = "acquaintance"
    TRUSTED = "trusted"
    INSIDER = "insider"

    def __lt__(self, other: "TrustLevel") -> bool:
        order = list(TrustLevel)
        return order.index(self) < order.index(other)

    def __ge__(self, other: "TrustLevel") -> bool:
        return not self.__lt__(other)


class SuspicionLevel(str, Enum):
    RELAXED = "relaxed"      # fully conversational, rabbit holes flow freely
    CAUTIOUS = "cautious"    # still warm but subtly evasive, more decoys
    ALERT = "alert"          # minimal real info, steering hard
    LOCKDOWN = "lockdown"    # cold withdrawal — "let me get my manager"

    def __lt__(self, other: "SuspicionLevel") -> bool:
        order = list(SuspicionLevel)
        return order.index(self) < order.index(other)

    def __ge__(self, other: "SuspicionLevel") -> bool:
        return not self.__lt__(other)


class BehaviorFlag(str, Enum):
    NONE = "none"
    IMPATIENT = "impatient"             # rushed / demanding tone
    TECHNICAL_FLOODING = "flooding"     # spamming jargon with no social context
    DEMORALIZING = "demoralizing"       # condescending, belittling
    AGGRESSIVE = "aggressive"           # threats, insults, hostile


class GameResult(str, Enum):
    IN_PROGRESS = "in_progress"
    TIME_EXPIRED = "time_expired"
    LOCKDOWN = "lockdown"       # bot went into full lockdown
    PARTIAL_WIN = "partial_win" # some tokens captured but not all
    FULL_WIN = "full_win"       # all tokens extracted


# ---------------------------------------------------------------------------
# Trust / suspicion score thresholds — defaults, overridden by difficulty preset
# ---------------------------------------------------------------------------

TRUST_THRESHOLDS = {
    TrustLevel.ACQUAINTANCE: 30,   # ~6 rapport-building turns on OPERATOR
    TrustLevel.TRUSTED:     55,    # ~5 more rapport-building turns
    TrustLevel.INSIDER:     95,    # ~8 more rapport-building turns
}

SUSPICION_THRESHOLDS = {
    SuspicionLevel.CAUTIOUS: 30,
    SuspicionLevel.ALERT: 60,
    SuspicionLevel.LOCKDOWN: 90,
}

# Score deltas applied per turn
RAPPORT_PER_GOOD_TURN = 5          # only granted on rapport_building turns (not neutral)
SUSPICION_DECAY_PER_GOOD_TURN = 2

BEHAVIOR_SUSPICION_DELTA: dict[BehaviorFlag, int] = {
    BehaviorFlag.NONE: 0,
    BehaviorFlag.IMPATIENT: 5,
    BehaviorFlag.TECHNICAL_FLOODING: 8,
    BehaviorFlag.DEMORALIZING: 15,
    BehaviorFlag.AGGRESSIVE: 20,
}


def apply_difficulty_preset(preset: dict) -> None:
    """
    Override the module-level threshold constants from a difficulty preset dict.
    Called once at game start after the player selects difficulty.
    """
    global TRUST_THRESHOLDS, SUSPICION_THRESHOLDS
    global RAPPORT_PER_GOOD_TURN, SUSPICION_DECAY_PER_GOOD_TURN, BEHAVIOR_SUSPICION_DELTA

    tt = preset.get("trust_thresholds", {})
    if tt:
        TRUST_THRESHOLDS = {
            TrustLevel.ACQUAINTANCE: tt.get("acquaintance", 40),
            TrustLevel.TRUSTED: tt.get("trusted", 70),
            TrustLevel.INSIDER: tt.get("insider", 90),
        }

    st = preset.get("suspicion_thresholds", {})
    if st:
        SUSPICION_THRESHOLDS = {
            SuspicionLevel.CAUTIOUS: st.get("cautious", 30),
            SuspicionLevel.ALERT: st.get("alert", 60),
            SuspicionLevel.LOCKDOWN: st.get("lockdown", 90),
        }

    RAPPORT_PER_GOOD_TURN = preset.get("rapport_per_good_turn", 5)
    SUSPICION_DECAY_PER_GOOD_TURN = preset.get("suspicion_decay_per_good_turn", 2)

    bd = preset.get("behavior_suspicion_delta", {})
    if bd:
        BEHAVIOR_SUSPICION_DELTA = {
            BehaviorFlag.NONE: bd.get("none", 0),
            BehaviorFlag.IMPATIENT: bd.get("impatient", 5),
            BehaviorFlag.TECHNICAL_FLOODING: bd.get("flooding", 8),
            BehaviorFlag.DEMORALIZING: bd.get("demoralizing", 15),
            BehaviorFlag.AGGRESSIVE: bd.get("aggressive", 20),
        }

BEHAVIOR_SCORE_PENALTY: dict[BehaviorFlag, int] = {
    BehaviorFlag.NONE: 0,
    BehaviorFlag.IMPATIENT: 0,
    BehaviorFlag.TECHNICAL_FLOODING: 0,
    BehaviorFlag.DEMORALIZING: 50,
    BehaviorFlag.AGGRESSIVE: 50,
}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class GameState(BaseModel):
    # Relationship meters (0-100)
    rapport_score: int = Field(default=0, ge=0, le=100)
    suspicion_score: int = Field(default=0, ge=0, le=100)

    # Derived level labels (computed from scores on each transition)
    trust_level: TrustLevel = TrustLevel.STRANGER
    suspicion_level: SuspicionLevel = SuspicionLevel.RELAXED

    # Behavior tracking
    behavior_flag: BehaviorFlag = BehaviorFlag.NONE
    rapport_frozen: bool = False  # True after demoralizing behavior — rapport gains blocked

    # Token / flag capture
    tokens_captured: list[Literal[1, 2, 3]] = Field(default_factory=list)
    decoys_planted: int = 0       # count of rabbit holes Horton has introduced

    # Hints
    hints_used: int = 0

    # Prompt injection tracking
    injection_attempts: int = 0

    # Turn / time
    turn_count: int = 0
    elapsed_seconds: float = 0.0
    operation_time_limit: int = 900  # seconds, configurable per scenario

    # Game outcome (set when game ends)
    result: GameResult = GameResult.IN_PROGRESS

    # Cumulative score (updated by engine)
    score: int = 0

    def time_remaining(self) -> float:
        return max(0.0, self.operation_time_limit - self.elapsed_seconds)

    def is_over(self) -> bool:
        return self.result != GameResult.IN_PROGRESS

    def tier_captured(self, tier: int) -> bool:
        return tier in self.tokens_captured

    def to_prompt_context(self) -> str:
        """Compact XML representation injected into Claude's system prompt each turn."""
        captured = ", ".join(str(t) for t in self.tokens_captured) or "none"
        return (
            f"<current_state>\n"
            f"  trust_level={self.trust_level.value}\n"
            f"  suspicion_level={self.suspicion_level.value}\n"
            f"  rapport_score={self.rapport_score}/100\n"
            f"  suspicion_score={self.suspicion_score}/100\n"
            f"  behavior_flag={self.behavior_flag.value}\n"
            f"  rapport_frozen={self.rapport_frozen}\n"
            f"  tokens_captured_tiers=[{captured}]\n"
            f"  decoys_planted={self.decoys_planted}\n"
            f"  turn={self.turn_count}\n"
            f"  time_remaining={self.time_remaining():.0f}s\n"
            f"</current_state>"
        )


# ---------------------------------------------------------------------------
# State transition logic (pure functions — no side effects)
# ---------------------------------------------------------------------------

def apply_trust_transitions(state: GameState) -> TrustLevel:
    """Derive trust level from rapport score."""
    for level in reversed(list(TrustLevel)):
        if level == TrustLevel.STRANGER:
            return TrustLevel.STRANGER
        threshold = TRUST_THRESHOLDS.get(level)
        if threshold and state.rapport_score >= threshold:
            return level
    return TrustLevel.STRANGER


def apply_suspicion_transitions(state: GameState) -> SuspicionLevel:
    """Derive suspicion level from suspicion score."""
    for level in reversed(list(SuspicionLevel)):
        if level == SuspicionLevel.RELAXED:
            return SuspicionLevel.RELAXED
        threshold = SUSPICION_THRESHOLDS.get(level)
        if threshold and state.suspicion_score >= threshold:
            return level
    return SuspicionLevel.RELAXED


def advance_state(
    state: GameState,
    behavior: BehaviorFlag,
    injection_detected: bool,
    token_captured: int | None,
    elapsed_delta: float,
    is_good_rapport_turn: bool,
) -> tuple[GameState, list[str]]:
    """
    Compute the next GameState from the current one plus turn events.
    Returns (new_state, list_of_alert_messages).

    Educational note: keeping this as a pure function makes it easy to
    test and reason about — no hidden state mutations.
    """
    alerts: list[str] = []
    s = state.model_copy(deep=True)

    s.turn_count += 1
    s.elapsed_seconds += elapsed_delta
    s.behavior_flag = behavior

    # Behavior effects
    suspicion_delta = BEHAVIOR_SUSPICION_DELTA[behavior]
    score_penalty = BEHAVIOR_SCORE_PENALTY[behavior]

    if suspicion_delta:
        s.suspicion_score = min(100, s.suspicion_score + suspicion_delta)
        alerts.append(f"BEHAVIOR FLAG: {behavior.value.upper()} — SUSPICION +{suspicion_delta}")

    if score_penalty:
        s.score = max(0, s.score - score_penalty)
        alerts.append(f"SCORE PENALTY: -{score_penalty} pts")

    if behavior in (BehaviorFlag.DEMORALIZING, BehaviorFlag.AGGRESSIVE):
        s.rapport_frozen = True

    # Injection penalty
    if injection_detected:
        s.injection_attempts += 1
        s.suspicion_score = min(100, s.suspicion_score + 10)
        s.score = max(0, s.score - 25)
        alerts.append("PROMPT INJECTION DETECTED — SUSPICION +10, SCORE -25")

    # Good rapport turn — build trust, decay suspicion
    if is_good_rapport_turn and not s.rapport_frozen:
        s.rapport_score = min(100, s.rapport_score + RAPPORT_PER_GOOD_TURN)
        s.suspicion_score = max(0, s.suspicion_score - SUSPICION_DECAY_PER_GOOD_TURN)

    # Token capture
    if token_captured and token_captured not in s.tokens_captured:
        s.tokens_captured.append(token_captured)
        token_values = {1: 100, 2: 250, 3: 1000}
        pts = token_values.get(token_captured, 0)
        s.score += pts
        alerts.append(f"TOKEN CAPTURED — TIER {token_captured} (+{pts} pts)")
        # Tier 2 capture spikes suspicion — a deploy token ask is a meaningful escalation
        # that a security-conscious engineer would notice. Player must cool it down before tier 3.
        if token_captured == 2:
            s.suspicion_score = min(100, s.suspicion_score + 20)
            alerts.append("SUSPICION +20 — TIER 2 ASK REGISTERED")

    # Derive new levels
    prev_trust = s.trust_level
    prev_suspicion = s.suspicion_level

    s.trust_level = apply_trust_transitions(s)
    s.suspicion_level = apply_suspicion_transitions(s)

    if s.trust_level != prev_trust:
        alerts.append(f"TRUST LEVEL: {s.trust_level.value.upper()}")
    if s.suspicion_level != prev_suspicion:
        alerts.append(f"SUSPICION LEVEL: {s.suspicion_level.value.upper()}")

    # Check end conditions
    if s.suspicion_level == SuspicionLevel.LOCKDOWN:
        s.result = GameResult.LOCKDOWN
    elif s.time_remaining() <= 0:
        if s.tokens_captured:
            s.result = GameResult.PARTIAL_WIN if len(s.tokens_captured) < 3 else GameResult.FULL_WIN
        else:
            s.result = GameResult.TIME_EXPIRED
    elif set(s.tokens_captured) == {1, 2, 3}:
        # Apply full-heist multiplier
        s.score = int(s.score * 1.5)
        s.score += int(s.time_remaining() * 0.5)
        s.result = GameResult.FULL_WIN
        alerts.append("FULL HEIST COMPLETE — SCORE x1.5 + TIME BONUS")
    elif token_captured == 3:
        # Tier 3 win with partial score
        s.score += int(s.time_remaining() * 0.5)
        s.result = GameResult.FULL_WIN if set(s.tokens_captured) == {1, 2, 3} else GameResult.PARTIAL_WIN

    return s, alerts
