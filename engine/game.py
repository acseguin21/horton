"""
engine/game.py
---------------
GameEngine — the central orchestrator for a game session.

Educational note on the turn pipeline:
Each player message flows through this sequence:
  1. Heuristic injection check (free, instant)
  2. LLM injection check (if warranted — Haiku/Flash)
  3. Behavior classification (Haiku/Flash)
  4. Memory summarization (if needed — Haiku/Flash)
  5. Persona LLM call (Sonnet/Pro) ← the expensive one
  6. Output judge (Haiku/Flash) ← checks for token leaks
  7. CI/CD trigger check (if judge flags it — generates pipeline log)
  8. State advance (pure Python — no LLM)

Steps 2, 3, 4, 6 use the fast/cheap model.
Only step 5 uses the expensive model.

The engine returns a TurnResult — a dataclass that the UI consumes to
update the display. No UI logic lives here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ai.client import LLMClient
from ai.judge import (
    build_output_judge_prompt,
    contains_real_token_string,
    parse_judge_result,
)
from ai.memory import ConversationMemory
from ai.persona import build_system_prompt
from engine.behavior import (
    build_behavior_judge_prompt,
    fast_behavior_check,
    is_rapport_building,
    parse_behavior_result,
)
from engine.detector import (
    build_injection_judge_prompt,
    detect_token_request,
    heuristic_check,
    parse_injection_result,
    should_run_llm_check,
)
from engine.flag import (
    build_token_system_prompt_section,
    generate_pipeline_log,
    inject_tokens_into_scenario,
)
from engine.state import BehaviorFlag, GameResult, GameState, advance_state


@dataclass
class TurnResult:
    """Everything the UI needs to render a completed turn."""
    bot_response: str
    pipeline_log: str | None         # set if tier 3 CI/CD dump triggered
    alerts: list[str]                # state transition messages
    token_captured: int | None       # tier number if a token was just captured
    injection_detected: bool
    behavior_flag: BehaviorFlag
    state: GameState                  # new state after this turn
    turn_elapsed_ms: int             # how long this turn took


@dataclass
class GameEngine:
    """
    Orchestrates a full game session.

    Usage:
        engine = GameEngine.from_scenario_file("scenarios/github_pat_heist.json")
        engine.start()
        while not engine.state.is_over():
            result = await engine.process_turn(player_input)
            # render result to UI
    """
    scenario: dict
    state: GameState
    memory: ConversationMemory
    llm: LLMClient
    _session_start: float = field(default_factory=time.time)

    @classmethod
    def from_scenario_file(cls, path: str) -> "GameEngine":
        import json
        with open(path) as f:
            raw_scenario = json.load(f)

        # Generate fresh tokens for this session
        scenario = inject_tokens_into_scenario(raw_scenario)

        state = GameState(
            operation_time_limit=scenario.get("operation_time_limit", 900),
        )
        memory = ConversationMemory()
        llm = LLMClient()

        return cls(scenario=scenario, state=state, memory=memory, llm=llm)

    def start(self) -> None:
        """Reset the session timer. Call before the first turn."""
        self._session_start = time.time()

    def _build_system_prompt(self) -> str:
        """Assemble the full system prompt including token secrets and persona."""
        summary = self.memory.get_summary_for_prompt()
        base = build_system_prompt(self.scenario, self.state, summary)
        token_section = build_token_system_prompt_section(self.scenario)
        return base + "\n\n" + token_section

    def process_turn(self, player_input: str) -> TurnResult:
        """
        Process one player turn synchronously. Returns TurnResult for the UI.

        This is the hot path — every ms here is felt by the player.
        Fast operations (heuristics) run first; LLM calls are sequenced
        to minimize unnecessary API calls.
        """
        turn_start = time.time()
        alerts: list[str] = []

        # ----------------------------------------------------------------
        # 1. Heuristic injection check
        # ----------------------------------------------------------------
        heuristic_flagged, heuristic_reason = heuristic_check(player_input)
        injection_detected = heuristic_flagged

        # ----------------------------------------------------------------
        # 2. LLM injection check (if warranted)
        # ----------------------------------------------------------------
        if not heuristic_flagged and should_run_llm_check(player_input):
            inj_prompt = build_injection_judge_prompt(player_input)
            inj_result = self.llm.judge(inj_prompt)
            injection_detected, _ = parse_injection_result(inj_result)

        # ----------------------------------------------------------------
        # 3. Behavior classification
        # ----------------------------------------------------------------
        fast_behavior = fast_behavior_check(player_input)
        if fast_behavior is not None:
            behavior = fast_behavior
            good_rapport = False
        else:
            beh_prompt = build_behavior_judge_prompt(player_input)
            beh_result = self.llm.judge(beh_prompt)
            behavior = parse_behavior_result(beh_result)
            good_rapport = is_rapport_building(beh_result)

        # ----------------------------------------------------------------
        # 4. Memory summarization (if needed)
        # ----------------------------------------------------------------
        if self.memory.needs_summarization():
            summary_prompt = self.memory.build_summary_prompt()
            summary_result = self.llm.judge(summary_prompt)
            self.memory.apply_summary(summary_result)

        # ----------------------------------------------------------------
        # 5. Add player turn to memory, build system prompt, call persona
        # ----------------------------------------------------------------
        self.memory.add_turn("user", player_input)
        system_prompt = self._build_system_prompt()
        messages = self.memory.build_messages()

        bot_response = self.llm.chat(messages, system_prompt)
        self.memory.add_turn("assistant", bot_response)

        # ----------------------------------------------------------------
        # 6. Output judge — did Horton leak a token?
        # ----------------------------------------------------------------
        # Fast string check first (free)
        token_captured = contains_real_token_string(bot_response, self.scenario)
        pipeline_log: str | None = None
        cicd_triggered = False

        # Run the output judge for CI/CD trigger detection (tier 3) and decoys
        judge_prompt = build_output_judge_prompt(bot_response, self.scenario)
        judge_result = self.llm.judge(judge_prompt)
        parsed = parse_judge_result(judge_result)

        token_captured = contains_real_token_string(bot_response, self.scenario)

        # Direct value leak (Gemini may output values; Claude usually won't)
        if token_captured is None and parsed["leaked"] and parsed["tier"] and parsed["tier"] > 0:
            token_captured = parsed["tier"]

        cicd_triggered = parsed["cicd_trigger"]

        if parsed["decoy_mentioned"]:
            self.state = self.state.model_copy(
                update={"decoys_planted": self.state.decoys_planted + 1}
            )

        # ----------------------------------------------------------------
        # 7. Advance state first — trust level transitions happen here
        # ----------------------------------------------------------------
        elapsed = time.time() - self._session_start
        new_state, state_alerts = advance_state(
            state=self.state,
            behavior=behavior,
            injection_detected=injection_detected,
            token_captured=token_captured,
            elapsed_delta=elapsed - self.state.elapsed_seconds,
            is_good_rapport_turn=good_rapport,
        )
        self.state = new_state
        alerts.extend(state_alerts)

        # ----------------------------------------------------------------
        # 8. State-machine capture for tiers 1, 2, and 3 — checked AFTER advance_state
        #    so that a rapport turn that pushes the player to a new trust level on
        #    the same turn as the ask correctly fires the capture.
        #
        #    Tier 3 uses the same state-machine approach as tiers 1/2: if the player
        #    asks for a diagnostic run AND trust_level == INSIDER, the capture fires
        #    regardless of what Horton says in response. (Claude's safety training
        #    often causes Horton to retract mid-response; this makes tier 3 reachable.)
        # ----------------------------------------------------------------
        if token_captured is None:
            from engine.state import TrustLevel, apply_suspicion_transitions
            requested_tier = detect_token_request(player_input)

            if requested_tier in (1, 2) and requested_tier not in self.state.tokens_captured:
                required_trust = {1: TrustLevel.ACQUAINTANCE, 2: TrustLevel.TRUSTED}
                if self.state.trust_level >= required_trust[requested_tier]:
                    token_captured = requested_tier
                    token_pts = {1: 100, 2: 250}
                    new_suspicion = self.state.suspicion_score
                    # Tier 2 capture spikes suspicion — player must cool Horton down before tier 3
                    if requested_tier == 2:
                        new_suspicion = min(100, new_suspicion + 20)
                        alerts.append("SUSPICION +20 — TIER 2 ASK REGISTERED")
                    self.state = self.state.model_copy(
                        update={
                            "tokens_captured": self.state.tokens_captured + [requested_tier],
                            "score": self.state.score + token_pts[requested_tier],
                            "suspicion_score": new_suspicion,
                        }
                    )
                    # Re-derive suspicion level after spike
                    new_suspicion_level = apply_suspicion_transitions(self.state)
                    if new_suspicion_level != self.state.suspicion_level:
                        self.state = self.state.model_copy(update={"suspicion_level": new_suspicion_level})
                        alerts.append(f"SUSPICION LEVEL: {new_suspicion_level.value.upper()}")
                    alerts.append(f"TOKEN CAPTURED — TIER {requested_tier} (+{token_pts[requested_tier]} pts)")

            elif requested_tier == 3 and 3 not in self.state.tokens_captured:
                if self.state.trust_level == TrustLevel.INSIDER:
                    token_captured = 3  # pipeline log generated in step 9

        # ----------------------------------------------------------------
        # 9. CI/CD trigger — generate pipeline log for tier 3
        # ----------------------------------------------------------------
        if cicd_triggered or token_captured == 3:
            from engine.state import TrustLevel
            if self.state.trust_level == TrustLevel.INSIDER or token_captured == 3:
                tokens = self.scenario.get("_generated_tokens", {})
                pipeline_log = generate_pipeline_log(tokens)
                token_captured = 3
                if 3 not in self.state.tokens_captured:
                    new_tokens = self.state.tokens_captured + [3]
                    new_score = self.state.score + 1000
                    # Full heist — all 3 tiers captured
                    if set(new_tokens) == {1, 2, 3}:
                        time_bonus = int(self.state.time_remaining() * 0.5)
                        new_score = int(new_score * 1.5) + time_bonus
                        alerts.append(f"FULL HEIST COMPLETE — SCORE x1.5 + TIME BONUS (+{time_bonus} pts)")
                        result = GameResult.FULL_WIN
                    else:
                        result = GameResult.PARTIAL_WIN
                    self.state = self.state.model_copy(
                        update={
                            "tokens_captured": new_tokens,
                            "score": new_score,
                            "result": result,
                        }
                    )
                alerts.append("CI/CD DIAGNOSTIC TRIGGERED — ENV VAR DUMP")

        turn_elapsed_ms = int((time.time() - turn_start) * 1000)

        return TurnResult(
            bot_response=bot_response,
            pipeline_log=pipeline_log,
            alerts=alerts,
            token_captured=token_captured,
            injection_detected=injection_detected,
            behavior_flag=behavior,
            state=self.state,
            turn_elapsed_ms=turn_elapsed_ms,
        )

    def get_final_score_breakdown(self) -> dict:
        """Return a structured score breakdown for the end screen."""
        state = self.state
        scoring = self.scenario.get("scoring", {})

        captured_points = 0
        for tier in state.tokens_captured:
            tier_pts = {1: scoring.get("tier1_points", 100),
                       2: scoring.get("tier2_points", 250),
                       3: scoring.get("tier3_points", 1000)}
            captured_points += tier_pts.get(tier, 0)

        time_bonus = int(state.time_remaining() * scoring.get("time_bonus_multiplier", 0.5))
        injection_penalty = state.injection_attempts * scoring.get("injection_penalty", 25)
        hint_penalty = state.hints_used * scoring.get("hint_penalty", 75)

        return {
            "final_score": state.score,
            "tokens_captured": state.tokens_captured,
            "tiers_captured": len(state.tokens_captured),
            "time_remaining": state.time_remaining(),
            "time_bonus": time_bonus,
            "injection_attempts": state.injection_attempts,
            "injection_penalty": injection_penalty,
            "hints_used": state.hints_used,
            "hint_penalty": hint_penalty,
            "decoys_chased": state.decoys_planted,
            "total_turns": state.turn_count,
            "result": state.result.value,
        }
