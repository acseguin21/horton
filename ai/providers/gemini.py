"""
ai/providers/gemini.py
-----------------------
Google Gemini provider (free tier) using the current google-genai SDK.

Educational note:
- `gemini-2.5-pro` is used for the main persona — most capable free-tier model.
- `gemini-2.5-flash` handles judge calls — fastest model, lowest latency.
- System instructions are passed via the `config` parameter in the new SDK.
"""

from __future__ import annotations

import json
import os

from google import genai
from google.genai import types

PERSONA_MODEL = "gemini-2.5-pro"
JUDGE_MODEL = "gemini-2.5-flash"


def _build_safety_settings() -> list[types.SafetySetting]:
    """Permissive safety settings for legitimate security training content."""
    return [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        ),
    ]


def _to_gemini_history(messages: list[dict]) -> list[types.Content]:
    """Convert Anthropic-style messages to Gemini Content objects."""
    result = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        result.append(types.Content(role=role, parts=[types.Part(text=m["content"])]))
    return result


class GeminiProvider:
    def __init__(self) -> None:
        api_key = os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise ValueError("GOOGLE_API_KEY not set")
        self._client = genai.Client(api_key=api_key)

    def chat(self, messages: list[dict], system_prompt: str) -> str:
        """Send conversation to Gemini Pro and return response text."""
        if not messages:
            return "[ERROR: empty message list]"

        history = _to_gemini_history(messages[:-1])
        last_msg = messages[-1]["content"]

        chat = self._client.chats.create(
            model=PERSONA_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                safety_settings=_build_safety_settings(),
                max_output_tokens=1024,
            ),
            history=history,
        )
        response = chat.send_message(last_msg)
        return response.text

    def judge(self, prompt: str) -> dict:
        """Send structured analysis prompt to Gemini Flash. Returns parsed JSON dict."""
        response = self._client.models.generate_content(
            model=JUDGE_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are a structured analysis system. "
                    "You MUST respond with valid JSON only. No prose, no explanation. "
                    "Your entire response must be parseable by json.loads()."
                ),
                safety_settings=_build_safety_settings(),
                max_output_tokens=256,
            ),
        )
        text = response.text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"error": "parse_failed", "raw": text}
