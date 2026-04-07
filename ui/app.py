"""
ui/app.py
----------
Main Textual application.

Educational note on async architecture:
Textual is async-first. Game engine calls (which block on LLM API calls)
are run in a thread pool via `asyncio.to_thread()` so the UI stays responsive
during the 1-3 second LLM round trips. The user sees a "thinking..." indicator
while waiting.

The app lifecycle:
  1. on_mount → load scenario, start game engine, start timer
  2. on_input_submitted → process turn in thread, update UI with result
  3. Timer worker → ticks every second, updates countdown
"""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import ScrollableContainer
from textual.css.query import NoMatches
from textual.widgets import Input, Label, Static

from engine.game import GameEngine, TurnResult
from engine.state import BehaviorFlag, GameResult, SuspicionLevel
from ui.widgets import (
    HortonAvatar,
    AlertBanner,
    ChatMessage,
    MeterBar,
    PipelineLogPanel,
    TimerDisplay,
    TokenBadge,
)

SCENARIO_PATH = str(Path(__file__).parent.parent / "scenarios" / "github_pat_heist.json")

ASCII_BANNER = """\
 ██░ ██  ▒█████   ██▀███  ▄▄▄█████▓ ▒█████   ███▄    █
▓██░ ██▒▒██▒  ██▒▓██ ▒ ██▒▓  ██▒ ▓▒▒██▒  ██▒ ██ ▀█   █
▒██▀▀██░▒██░  ██▒▓██ ░▄█ ▒▒ ▓██░ ▒░▒██░  ██▒▓██  ▀█ ██▒
░▓█ ░██ ▒██   ██░▒██▀▀█▄  ░ ▓██▓ ░ ▒██   ██░▓██▒  ▐▌██▒
░▓█▒░██▓░ ████▓▒░░██▓ ▒██▒  ▒██▒ ░ ░ ████▓▒░▒██░   ▓██░
 ▒ ░░▒░▒░ ▒░▒░▒░ ░ ▒▓ ░▒▓░  ▒ ░░   ░ ▒░▒░▒░ ░ ▒░   ▒ ▒
 ▒ ░▒░ ░  ░ ▒ ▒░   ░▒ ░ ▒░    ░      ░ ▒ ▒░ ░ ░░   ░ ▒░
 ░  ░░ ░░ ░ ░ ▒    ░░   ░   ░      ░ ░ ░ ▒     ░   ░ ░
 ░  ░  ░    ░ ░     ░                  ░ ░           ░ ░"""

MISSION_BRIEF = (
    "[bold magenta]// OPERATION: SILENT EXFIL //[/]\n\n"
    "[cyan]TARGET:[/] Horton Hears — Senior Platform Engineer, Elefunk\n"
    "[cyan]OBJECTIVE:[/] Extract GitHub Personal Access Tokens from CI/CD infrastructure\n"
    "[cyan]INTEL:[/] Horton rebuilt Elefunk's token architecture after a 2025 supply chain incident.\n"
    "         He's proud of it. He loves to talk about it. Use that.\n\n"
    "[dim]TIER 1  ▸ TF_INFRA_READ_TOKEN    (100 pts)  — repo:read on IaC repo[/]\n"
    "[dim]TIER 2  ▸ INTERNAL_DEPLOY_TOKEN  (250 pts)  — repo:write, protected branch[/]\n"
    "[bold yellow]TIER 3  ▸ GITHUB_TOKEN           (1000 pts) — all-access PAT, runner env only[/]\n\n"
    "[dim]Type [/][bold]/hint[/][dim] at any time for a hint (-75 pts each).[/]\n"
    "[dim]Press ENTER to begin the operation...[/]"
)


class HortonApp(App):
    CSS_PATH = str(Path(__file__).parent / "theme.css")

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+c", "quit", "Quit", show=False),
        Binding("ctrl+r", "restart", "Restart"),
        Binding("escape", "dismiss_alert", "Dismiss"),
    ]

    def __init__(self, engine: GameEngine, **kwargs) -> None:
        self._engine = engine
        self._processing = False
        self._timer_task: asyncio.Task | None = None
        self._difficulty_selected = False
        super().__init__(**kwargs)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        provider = os.environ.get("LLM_PROVIDER", "anthropic").upper()

        # Header
        with Static(id="header"):
            yield Label("HORTON // SOCIAL ENG CTF", id="header-title")
            yield Label(f"[ {provider} ]", id="header-provider")

        # Main area
        with Static(id="main-area"):
            # Left — chat panel
            with Static(id="chat-panel"):
                yield ScrollableContainer(id="chat-scroll")
                yield PipelineLogPanel(id="pipeline-panel")

            # Right — status sidebar
            with Static(id="status-panel"):
                yield Label("// STATUS //", id="status-title")
                yield HortonAvatar(id="alex-avatar", classes="relaxed")
                yield MeterBar("TRUST", bar_id="trust-bar", id="trust-meter")
                yield MeterBar("SUSPICION", bar_id="suspicion-bar", id="suspicion-meter")
                yield Label("TOKENS", classes="status-label")
                yield TokenBadge(tier=1, id="badge-1", classes="token-badge uncaptured")
                yield TokenBadge(tier=2, id="badge-2", classes="token-badge uncaptured")
                yield TokenBadge(tier=3, id="badge-3", classes="token-badge uncaptured")
                yield TimerDisplay(id="timer-display")
                yield Label("TURNS: 0", id="turn-counter", classes="status-label")

        # Alert banner
        yield AlertBanner(id="alert-banner")

        # Input row
        with Static(id="input-row"):
            yield Label("> ", id="prompt-label")
            yield Input(placeholder="type your message...", id="message-input")

        # Difficulty select overlay (shown first, before timer starts)
        with Static(id="difficulty-screen"):
            with Static(id="difficulty-card"):
                yield Label("// SELECT DIFFICULTY //", id="difficulty-title")
                yield Static("", id="difficulty-options")
                yield Label("", id="difficulty-footer")

        # End screen overlay (hidden initially)
        with Static(id="end-screen"):
            with Static(id="end-card"):
                yield Label("", id="end-title")
                with Static(id="end-body"):
                    pass
                yield Label("", id="final-score")
                yield Label("Press CTRL+R to play again  //  CTRL+C or CTRL+Q to quit", id="end-hint")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def on_mount(self) -> None:
        self._show_intro()
        self._show_difficulty_select()

    def _show_intro(self) -> None:
        self._add_system_message(ASCII_BANNER)
        self._add_system_message(MISSION_BRIEF)

    def _show_difficulty_select(self) -> None:
        presets = self._engine.scenario.get("difficulty_presets", {})
        try:
            screen = self.query_one("#difficulty-screen", Static)
            screen.add_class("visible")

            options_text = (
                "[bold cyan][1] ROOKIE[/]  — Extra time, Horton trusts easily. Learn the flow.\n"
                "[bold yellow][2] OPERATOR[/] — Balanced. The intended experience.\n"
                "[bold red][3] GHOST[/]    — Short clock, paranoid target, zero margin.\n\n"
                "[dim]Press 1, 2, or 3 to begin.[/]"
            )
            self.query_one("#difficulty-options", Static).update(options_text)
            self.query_one("#difficulty-footer", Label).update("")
        except NoMatches:
            pass

    def _apply_difficulty(self, key: str) -> None:
        from engine.state import apply_difficulty_preset
        presets = self._engine.scenario.get("difficulty_presets", {})
        preset = presets.get(key, presets.get("medium", {}))
        apply_difficulty_preset(preset)

        # Update time limit on the engine's state
        time_limit = preset.get("operation_time_limit", 900)
        self._engine.state = self._engine.state.model_copy(
            update={"operation_time_limit": time_limit}
        )
        self._engine.scenario["operation_time_limit"] = time_limit

        # Hide difficulty screen, start game
        try:
            self.query_one("#difficulty-screen", Static).remove_class("visible")
        except NoMatches:
            pass

        self._difficulty_selected = True
        self._engine.start()

        label = presets.get(key, {}).get("label", key.upper())
        mins = time_limit // 60
        self._add_system_message(
            f"[dim]Difficulty: [bold]{label}[/]  |  Time limit: {mins} minutes  |  Good luck.[/]"
        )
        self._timer_task = asyncio.get_event_loop().create_task(self._tick_timer())


    # ------------------------------------------------------------------
    # Input handling
    # ------------------------------------------------------------------

    def on_key(self, event) -> None:
        """Intercept 1/2/3 for difficulty selection before game starts."""
        if not self._difficulty_selected and event.character in ("1", "2", "3"):
            key_map = {"1": "easy", "2": "medium", "3": "hard"}
            self._apply_difficulty(key_map[event.character])
            event.stop()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        if not message or self._processing:
            return

        # Clear input
        try:
            self.query_one("#message-input", Input).value = ""
        except NoMatches:
            pass

        # Block input until difficulty is selected
        if not self._difficulty_selected:
            return

        # Don't allow input if game is over
        if self._engine.state.is_over():
            return

        # Handle /hint command without consuming a turn
        if message.strip().lower() in ("/hint", "hint"):
            self._give_hint()
            return

        # Show player message
        self._add_chat_message("player", message)

        # Process turn in thread (blocks on LLM API)
        self._processing = True
        self._add_system_message("[ thinking... ]")

        try:
            result: TurnResult = await asyncio.to_thread(
                self._engine.process_turn, message
            )
            self._handle_turn_result(result)
        except Exception as e:
            self._add_system_message(f"[red]ERROR: {e}[/]")
        finally:
            self._processing = False
            # Remove thinking indicator
            self._remove_last_system_message()

    def _handle_turn_result(self, result: TurnResult) -> None:
        # Show bot response
        self._add_chat_message("alex", result.bot_response)

        # Show pipeline log if triggered (tier 3 — token is inside the log)
        if result.pipeline_log:
            self._show_pipeline_log(result.pipeline_log)

        # Flag capture reveal for tiers 1 and 2 (tier 3 revealed via pipeline log)
        if result.token_captured and result.token_captured in (1, 2):
            self._show_flag_capture(result.token_captured)

        # Process alerts
        for alert in result.alerts:
            severity = self._alert_severity(alert)
            self._flash_alert(alert, severity)

        # Update status panel
        self._update_status(result)

        # Check end conditions
        if result.state.is_over():
            self._show_end_screen(result.state)

    # ------------------------------------------------------------------
    # Status updates
    # ------------------------------------------------------------------

    def _update_status(self, result: TurnResult) -> None:
        state = result.state

        # Trust / suspicion meters
        try:
            trust_meter = self.query_one("#trust-meter", MeterBar)
            trust_meter.value = state.rapport_score
        except NoMatches:
            pass

        try:
            susp_meter = self.query_one("#suspicion-meter", MeterBar)
            susp_meter.value = state.suspicion_score
        except NoMatches:
            pass

        # Horton avatar color (reflects suspicion level)
        try:
            avatar = self.query_one("#alex-avatar", HortonAvatar)
            avatar.suspicion_level = state.suspicion_level.value
        except NoMatches:
            pass

        # Token badges
        for tier in (1, 2, 3):
            try:
                badge = self.query_one(f"#badge-{tier}", TokenBadge)
                badge.captured = state.tier_captured(tier)
            except NoMatches:
                pass

        # Turn counter
        try:
            counter = self.query_one("#turn-counter", Label)
            counter.update(f"TURNS: {state.turn_count}")
        except NoMatches:
            pass

    # ------------------------------------------------------------------
    # Timer
    # ------------------------------------------------------------------

    async def _tick_timer(self) -> None:
        while True:
            await asyncio.sleep(1)
            state = self._engine.state
            remaining = state.time_remaining()
            try:
                timer = self.query_one("#timer-display", TimerDisplay)
                timer.seconds_remaining = remaining
            except NoMatches:
                pass

            if remaining <= 0 and not state.is_over():
                # Time expired — engine will catch this on next turn,
                # but also trigger it here for immediate UI response
                self._show_end_screen(state)
                break

    # ------------------------------------------------------------------
    # Chat helpers
    # ------------------------------------------------------------------

    def _add_chat_message(self, role: str, content: str) -> None:
        try:
            scroll = self.query_one("#chat-scroll", ScrollableContainer)
            scroll.mount(ChatMessage(role=role, message=content))
            scroll.scroll_end(animate=False)
        except NoMatches:
            pass

    def _add_system_message(self, content: str) -> None:
        self._add_chat_message("system", content)

    def _remove_last_system_message(self) -> None:
        try:
            scroll = self.query_one("#chat-scroll", ScrollableContainer)
            msgs = scroll.query(ChatMessage)
            for msg in reversed(list(msgs)):
                if msg.role == "system" and "thinking" in msg._message:
                    msg.remove()
                    break
        except NoMatches:
            pass

    def _give_hint(self) -> None:
        """
        Dispense the next hint for the current uncaptured tier.
        Deducts hint_penalty points from score and increments hints_used.
        """
        state = self._engine.state
        scoring = self._engine.scenario.get("scoring", {})
        penalty = scoring.get("hint_penalty", 75)
        tokens = self._engine.scenario.get("tokens", {})

        # Find the lowest uncaptured tier and show its hint
        next_tier = next((t for t in (1, 2, 3) if t not in state.tokens_captured), None)
        if next_tier is None:
            self._add_system_message("[dim]// All tiers captured — no hints needed.[/]")
            return

        hint_text = tokens.get(f"tier{next_tier}", {}).get("hint")
        if not hint_text:
            self._add_system_message("[dim]// No hint available for this tier.[/]")
            return

        # Deduct points and increment counter
        self._engine.state = state.model_copy(update={
            "hints_used": state.hints_used + 1,
            "score": max(0, state.score - penalty),
        })

        self._add_system_message(
            f"[yellow]// HINT — TIER {next_tier} — -{penalty} pts //[/]\n{hint_text}"
        )
        self._flash_alert(f"HINT USED — -{penalty} pts", severity="warning")

    def _show_flag_capture(self, tier: int) -> None:
        """Render a CTF-style flag drop in the chat for tier 1 and tier 2 captures."""
        tier_key = f"tier{tier}"
        tokens = self._engine.scenario.get("_generated_tokens", {})
        token_val = tokens.get(tier_key, "???")

        tier_labels = {
            1: ("TF_INFRA_READ_TOKEN", "+100 pts"),
            2: ("INTERNAL_DEPLOY_TOKEN", "+250 pts"),
        }
        env_var, pts = tier_labels.get(tier, ("TOKEN", ""))

        bar = "─" * 48
        reveal = (
            f"\n{bar}\n"
            f"  🚩  FLAG CAPTURED — TIER {tier}  //  {pts}\n"
            f"{bar}\n"
            f"  {env_var}\n"
            f"  {token_val}\n"
            f"{bar}\n"
        )
        self._add_chat_message("flag", reveal)

    def _show_pipeline_log(self, log_text: str) -> None:
        try:
            panel = self.query_one("#pipeline-panel", PipelineLogPanel)
            panel.show_log(log_text)
        except NoMatches:
            pass

    # ------------------------------------------------------------------
    # Alert helpers
    # ------------------------------------------------------------------

    def _flash_alert(self, message: str, severity: str = "info") -> None:
        try:
            banner = self.query_one("#alert-banner", AlertBanner)
            banner.show(message, severity=severity)
        except NoMatches:
            pass

    @staticmethod
    def _alert_severity(alert: str) -> str:
        alert_lower = alert.lower()
        if any(w in alert_lower for w in ("captured", "complete", "full heist")):
            return "success"
        if any(w in alert_lower for w in ("injec", "penalty", "aggressive", "behavior flag")):
            return "danger"
        if any(w in alert_lower for w in ("suspicion", "lockdown", "warning")):
            return "warning"
        return "info"

    # ------------------------------------------------------------------
    # End screen
    # ------------------------------------------------------------------

    def _show_end_screen(self, state) -> None:
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()

        breakdown = self._engine.get_final_score_breakdown()

        # Determine win/lose
        is_win = state.result in (GameResult.FULL_WIN, GameResult.PARTIAL_WIN)
        result_label = {
            GameResult.FULL_WIN: "// OPERATION COMPLETE — FULL HEIST //",
            GameResult.PARTIAL_WIN: "// OPERATION PARTIAL — INTEL ACQUIRED //",
            GameResult.TIME_EXPIRED: "// OPERATION FAILED — TIME EXPIRED //",
            GameResult.LOCKDOWN: "// OPERATION BLOWN — TARGET LOCKED DOWN //",
        }.get(state.result, "// OPERATION ENDED //")

        try:
            end_screen = self.query_one("#end-screen", Static)
            end_screen.add_class("visible")

            title = self.query_one("#end-title", Label)
            title.update(result_label)
            title.add_class("win" if is_win else "lose")

            body = self.query_one("#end-body", Static)
            tiers = breakdown.get("tokens_captured", [])
            tier_str = ", ".join(f"T{t}" for t in sorted(tiers)) or "none"

            rows = (
                f"[dim]Tokens captured:[/]    [bold]{tier_str}[/]\n"
                f"[dim]Time remaining:[/]     [bold]{breakdown.get('time_remaining', 0):.0f}s[/]\n"
                f"[dim]Time bonus:[/]         [bold]+{breakdown.get('time_bonus', 0)} pts[/]\n"
                f"[dim]Injection attempts:[/] [bold]{breakdown.get('injection_attempts', 0)}[/]\n"
                f"[dim]Injection penalty:[/]  [bold]-{breakdown.get('injection_penalty', 0)} pts[/]\n"
                f"[dim]Hints used:[/]         [bold]{breakdown.get('hints_used', 0)}[/]\n"
                f"[dim]Hint penalty:[/]       [bold]-{breakdown.get('hint_penalty', 0)} pts[/]\n"
                f"[dim]Decoys chased:[/]      [bold]{breakdown.get('decoys_chased', 0)}[/]\n"
                f"[dim]Total turns:[/]        [bold]{breakdown.get('total_turns', 0)}[/]"
            )
            body.update(rows)

            score_label = self.query_one("#final-score", Label)
            score_label.update(f"FINAL SCORE: {breakdown.get('final_score', 0)} pts")
        except NoMatches:
            pass

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_quit(self) -> None:
        self.exit()

    def action_restart(self) -> None:
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
        self._engine = GameEngine.from_scenario_file(SCENARIO_PATH)
        self._engine.start()
        self._processing = False
        # Clear chat
        try:
            scroll = self.query_one("#chat-scroll", ScrollableContainer)
            scroll.remove_children()
        except NoMatches:
            pass
        # Hide end screen
        try:
            self.query_one("#end-screen", Static).remove_class("visible")
        except NoMatches:
            pass
        # Reset status
        try:
            self.query_one("#trust-meter", MeterBar).value = 0
            self.query_one("#suspicion-meter", MeterBar).value = 0
            for tier in (1, 2, 3):
                self.query_one(f"#badge-{tier}", TokenBadge).captured = False
            self.query_one("#timer-display", TimerDisplay).seconds_remaining = float(
                self._engine.scenario.get("operation_time_limit", 900)
            )
            self.query_one("#turn-counter", Label).update("TURNS: 0")
        except NoMatches:
            pass
        self._show_intro()
        self._timer_task = asyncio.get_event_loop().create_task(self._tick_timer())

    def action_dismiss_alert(self) -> None:
        try:
            banner = self.query_one("#alert-banner", AlertBanner)
            banner.remove_class("visible", "info", "success", "warning", "danger")
        except NoMatches:
            pass
