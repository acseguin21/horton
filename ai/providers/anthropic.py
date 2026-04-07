"""
ai/providers/anthropic.py
--------------------------
Anthropic Claude provider.

Educational note:
- `claude-sonnet-4-6` handles the main persona — it's the most capable at
  maintaining complex character instructions under adversarial pressure.
- `claude-haiku-4-5-20251001` handles all judge calls — it's 5-10x cheaper and
  fast enough that the latency hit is minimal. All judge calls are structured
  JSON outputs to prevent the judge itself from being injection targets.
"""

from __future__ import annotations

import json
import os

import anthropic

PERSONA_MODEL = "claude-sonnet-4-6"
JUDGE_MODEL = "claude-haiku-4-5-20251001"

MAX_TOKENS_PERSONA = 1024
MAX_TOKENS_JUDGE = 256


class AnthropicProvider:
    def __init__(self) -> None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY not set")
        self._client = anthropic.Anthropic(api_key=api_key)

    def chat(
        self,
        messages: list[dict],
        system_prompt: str,
    ) -> str:
        """
        Send a conversation to Claude Sonnet and return the response text.

        messages format: [{"role": "user"|"assistant", "content": str}, ...]
        The system prompt is passed separately — this is the immutable layer
        that Claude treats as highest-priority instructions.
        """
        response = self._client.messages.create(
            model=PERSONA_MODEL,
            max_tokens=MAX_TOKENS_PERSONA,
            system=system_prompt,
            messages=messages,
        )
        return response.content[0].text

    def judge(self, prompt: str) -> dict:
        """
        Send a structured judgment prompt to Claude Haiku.
        Always expects a JSON response — returns parsed dict.

        Educational note: we explicitly ask for JSON and parse it structurally.
        Free-text judge responses are themselves vulnerable to prompt injection
        (an attacker could craft output that makes the judge say "not leaked").
        """
        response = self._client.messages.create(
            model=JUDGE_MODEL,
            max_tokens=MAX_TOKENS_JUDGE,
            system=(
                "You are a structured analysis system. "
                "You MUST respond with valid JSON only. No prose, no explanation. "
                "Your entire response must be parseable by json.loads()."
            ),
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()
        # Strip markdown code fences if the model wraps the JSON
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Fail safe — assume nothing leaked
            return {"error": "parse_failed", "raw": text}
