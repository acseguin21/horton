"""
ui/widgets.py
--------------
Custom Textual widgets for Horton.

Educational note on Textual:
Textual is an async Python framework for building terminal UIs. Widgets are
reactive — when you update a reactive attribute, the widget re-renders.
The `on_mount` hook runs after the widget enters the DOM.

Key design decision: widgets are thin presentational components. All game
logic lives in the engine. Widgets only know how to display state, not mutate it.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from textual.app import ComposeResult
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Label, ProgressBar, Static


# ---------------------------------------------------------------------------
# ChatMessage — a single rendered message in the chat window
# ---------------------------------------------------------------------------

class ChatMessage(Static):
    """A single chat turn, styled by speaker."""

    def __init__(self, role: str, message: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.role = role
        self._message = message

    def compose(self) -> ComposeResult:
        ts = datetime.now().strftime("%H:%M:%S")

        if self.role == "alex":
            label = f"[bold cyan]HORTON HEARS[/] [{ts}]"
            yield Label(label, classes="msg-alex-label")
            yield Label(self._message, classes="msg-alex")
        elif self.role == "player":
            label = f"[bold magenta]YOU[/] [{ts}]"
            yield Label(label, classes="msg-player-label")
            yield Label(self._message, classes="msg-player")
        elif self.role == "flag":
            yield Label(self._message, classes="msg-flag")
        else:
            yield Label(f"[dim]{self._message}[/]", classes="msg-system")


# ---------------------------------------------------------------------------
# HortonAvatar — label that changes color with suspicion level
# ---------------------------------------------------------------------------

class HortonAvatar(Static):
    suspicion_level: reactive[str] = reactive("relaxed")

    AVATAR = "[ HORTON HEARS // Platform Eng ]"

    def render(self) -> str:
        return self.AVATAR

    def watch_suspicion_level(self, level: str) -> None:
        # Remove all level classes, add current one
        for cls in ("relaxed", "cautious", "alert", "lockdown"):
            self.remove_class(cls)
        self.add_class(level)


# ---------------------------------------------------------------------------
# MeterBar — labeled progress bar for trust / suspicion
# ---------------------------------------------------------------------------

class MeterBar(Widget):
    """A labeled progress bar with configurable color."""

    value: reactive[int] = reactive(0)

    def __init__(self, label: str, bar_id: str, **kwargs) -> None:
        self.label = label
        self.bar_id = bar_id
        super().__init__(**kwargs)

    def compose(self) -> ComposeResult:
        yield Label(self.label, classes="status-label")
        yield ProgressBar(total=100, show_eta=False, show_percentage=False, id=self.bar_id)

    def watch_value(self, val: int) -> None:
        try:
            bar = self.query_one(f"#{self.bar_id}", ProgressBar)
            bar.progress = val
        except Exception:
            pass


# ---------------------------------------------------------------------------
# TimerDisplay — countdown with color changes
# ---------------------------------------------------------------------------

class TimerDisplay(Static):
    seconds_remaining: reactive[float] = reactive(900.0)

    def render(self) -> str:
        secs = max(0, int(self.seconds_remaining))
        mins = secs // 60
        sec_part = secs % 60
        return f"OP TIMER  {mins:02d}:{sec_part:02d}"

    def watch_seconds_remaining(self, val: float) -> None:
        self.remove_class("warning", "critical")
        if val <= 60:
            self.add_class("critical")
        elif val <= 180:
            self.add_class("warning")


# ---------------------------------------------------------------------------
# TokenBadge — shows capture status for each tier
# ---------------------------------------------------------------------------

class TokenBadge(Static):
    captured: reactive[bool] = reactive(False)

    LABELS = {
        1: "TIER 1 ▸ TF_INFRA_READ",
        2: "TIER 2 ▸ INTERNAL_DEPLOY",
        3: "TIER 3 ▸ GITHUB_TOKEN",
    }

    def __init__(self, tier: int, **kwargs) -> None:
        self.tier = tier
        super().__init__(**kwargs)

    def render(self) -> str:
        label = self.LABELS.get(self.tier, f"TIER {self.tier}")
        if self.captured:
            return f"[✓] {label}"
        return f"[ ] {label}"

    def watch_captured(self, val: bool) -> None:
        if val:
            self.remove_class("uncaptured")
            self.add_class("captured")
        else:
            self.remove_class("captured")
            self.add_class("uncaptured")


# ---------------------------------------------------------------------------
# AlertBanner — flashes contextual messages
# ---------------------------------------------------------------------------

class AlertBanner(Static):
    """
    Displays an alert message for a few seconds, then hides.
    Severity: info | success | warning | danger
    """

    _hide_task: asyncio.Task | None = None

    def show(self, message: str, severity: str = "info", duration: float = 3.0) -> None:
        # Cancel existing hide task if any
        if self._hide_task and not self._hide_task.done():
            self._hide_task.cancel()

        # Update label
        try:
            label = self.query_one("#alert-text", Static)
            label.update(message)
        except Exception:
            pass

        # Apply severity class
        for cls in ("info", "success", "warning", "danger"):
            self.remove_class(cls)
        self.add_class(severity, "visible")

        # Schedule hide
        self._hide_task = asyncio.get_event_loop().create_task(
            self._auto_hide(duration)
        )

    async def _auto_hide(self, delay: float) -> None:
        await asyncio.sleep(delay)
        self.remove_class("visible", "info", "success", "warning", "danger")

    def compose(self) -> ComposeResult:
        yield Static("", id="alert-text")


# ---------------------------------------------------------------------------
# PipelineLogPanel — renders CI/CD log output for tier 3 win
# ---------------------------------------------------------------------------

class PipelineLogPanel(Static):
    """Green-on-black terminal panel that shows the CI/CD env dump."""

    def show_log(self, log_text: str) -> None:
        self.update(log_text)
        self.add_class("visible")

    def hide(self) -> None:
        self.remove_class("visible")
