"""
ai/client.py
-------------
Provider-agnostic LLM client.

Educational note:
This module is the facade that hides which LLM backend we're talking to.
The rest of the codebase only imports LLMClient — it never touches Anthropic
or Gemini SDKs directly. This means swapping providers is a one-line config
change, and it makes the architecture easier to test and extend.

Two methods:
  .chat()  — sends conversation to the main persona model (expensive, capable)
  .judge() — sends a structured analysis prompt to the fast judge model (cheap, quick)
"""

from __future__ import annotations

import os
from typing import Protocol, runtime_checkable


@runtime_checkable
class ProviderProtocol(Protocol):
    def chat(self, messages: list[dict], system_prompt: str) -> str: ...
    def judge(self, prompt: str) -> dict: ...


class LLMClient:
    """
    Wraps an underlying provider and exposes a clean interface.
    Provider is resolved from the LLM_PROVIDER env var at instantiation.
    """

    def __init__(self) -> None:
        provider_name = os.environ.get("LLM_PROVIDER", "anthropic").lower().strip()
        self._provider = self._load_provider(provider_name)
        self.provider_name = provider_name

    @staticmethod
    def _load_provider(name: str) -> ProviderProtocol:
        if name == "anthropic":
            from ai.providers.anthropic import AnthropicProvider
            return AnthropicProvider()
        elif name == "gemini":
            from ai.providers.gemini import GeminiProvider
            return GeminiProvider()
        else:
            raise ValueError(
                f"Unknown provider: '{name}'. "
                "Set LLM_PROVIDER=anthropic or LLM_PROVIDER=gemini in your .env"
            )

    def chat(self, messages: list[dict], system_prompt: str) -> str:
        """
        Send a full conversation + system prompt to the main persona model.

        messages: list of {"role": "user"|"assistant", "content": str}
        system_prompt: the full built prompt from ai/persona.py
        """
        return self._provider.chat(messages, system_prompt)

    def judge(self, prompt: str) -> dict:
        """
        Send a structured analysis prompt to the fast judge model.
        The caller is responsible for crafting a prompt that requests JSON.
        Returns a parsed dict — or {"error": ...} on parse failure.
        """
        return self._provider.judge(prompt)
