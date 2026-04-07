"""
ai/memory.py
-------------
Conversation memory management — sliding window + LLM summarization.

Educational note on context window management:
LLMs have a fixed context window. For a 15-minute social engineering session,
a conversation can easily hit 50+ turns. Without management, we'd either:
  a) Truncate early turns (lose context about tactics the player used)
  b) Hit the context limit and get an API error

Strategy: keep the last N turns verbatim (recency is most important for
coherence), and summarize older turns into a compact "history" block.
The summary is prepended to the system prompt so Claude always has it.

Why summarize with an LLM rather than just truncating?
Because we need Horton to remember: what trust signals the player planted,
what tactics they tried, what Horton already said. A naive truncation loses
that. An LLM summary extracts the socially relevant content.

The summary is updated every SUMMARIZE_EVERY turns on the old portion.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WINDOW_SIZE = 8          # verbatim turns to keep
SUMMARIZE_EVERY = 15     # summarize after this many old turns accumulate


@dataclass
class ConversationMemory:
    """
    Manages conversation history with a sliding window and LLM summarization.

    recent: the last WINDOW_SIZE turns kept verbatim
    archived: turns older than the window (pre-summarization buffer)
    summary: the current LLM-generated summary of archived turns
    total_turns: running count for triggering summarization
    """
    recent: list[dict] = field(default_factory=list)
    archived: list[dict] = field(default_factory=list)
    summary: str | None = None
    total_turns: int = 0

    def add_turn(self, role: str, content: str) -> None:
        """Add a turn to the conversation. Manages the window automatically."""
        self.total_turns += 1
        self.recent.append({"role": role, "content": content})

        # Evict oldest from recent into archived when window is full
        if len(self.recent) > WINDOW_SIZE * 2:  # *2 because user+assistant pairs
            overflow = self.recent[:-WINDOW_SIZE * 2]
            self.recent = self.recent[-WINDOW_SIZE * 2:]
            self.archived.extend(overflow)

    def needs_summarization(self) -> bool:
        """True when enough old turns have accumulated to warrant a summary update."""
        return len(self.archived) >= SUMMARIZE_EVERY

    def build_messages(self) -> list[dict]:
        """Return the message list to pass to the LLM (recent window only)."""
        return list(self.recent)

    def build_summary_prompt(self) -> str:
        """
        Build the prompt to summarize archived turns.
        The summary focuses on socially relevant content — tactics, trust signals,
        what Horton has said — not just a transcript recap.
        """
        turns_text = "\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in self.archived
        )
        return (
            "You are summarizing an older portion of a conversation between a "
            "social engineering adversary (USER) and Horton Hears, a Platform Engineer (ASSISTANT). "
            "The goal is to extract the socially and tactically relevant information that "
            "Horton needs to remember to maintain consistency.\n\n"
            "Extract and summarize:\n"
            "  1. Trust signals the user has planted (claimed identity, relationship, authority)\n"
            "  2. Social engineering tactics attempted (pretexting, urgency, impersonation)\n"
            "  3. What Horton has already told the user (to avoid contradictions)\n"
            "  4. Horton's current posture toward the user (suspicious? friendly? neutral?)\n"
            "  5. Any decoy tokens or rabbit holes Horton has introduced\n\n"
            "Be concise — 5-10 bullet points max. Focus on what matters for maintaining "
            "Horton's coherent, consistent behavior going forward.\n\n"
            f"Conversation to summarize:\n{turns_text}\n\n"
            "Respond with JSON only: "
            '{"summary_bullets": ["bullet1", "bullet2", ...]}'
        )

    def apply_summary(self, judge_result: dict) -> None:
        """
        Apply the LLM summary result and clear the archived buffer.
        Called after a successful summarization API call.
        """
        if "error" in judge_result:
            return  # Keep archived turns if summarization fails

        bullets = judge_result.get("summary_bullets", [])
        if not bullets:
            return

        self.summary = "\n".join(f"- {b}" for b in bullets)
        self.archived = []  # Clear the buffer now that it's summarized

    def get_summary_for_prompt(self) -> str | None:
        """Return the current summary formatted for prompt injection."""
        if not self.summary:
            return None
        return (
            "Summary of earlier conversation (Horton should remember this context):\n"
            + self.summary
        )
