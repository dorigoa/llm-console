"""Ask an engine to write code, and pull the code out of its answer.

Every engine serves the OpenAI-compatible /v1 API (they all answer /v1/models).
This module asks one of them to generate code for a prompt
(/v1/chat/completions, with the model /v1/models lists) and returns the answer
text; app.languages cuts it down to the code and recognizes its language.
"""

from __future__ import annotations

import httpx

# What the engine is told: code only, in one fenced block tagged with its
# language, so the answer is easy to pull out and the tag helps recognition.
SYSTEM_PROMPT = (
    "You are a code generator. Given the user's request, write working code. "
    "Reply with the code only, in a single fenced code block tagged with its "
    "language. No prose before or after the block."
)

# Seconds for a generation: the engine writes the code token by token.
GEN_TIMEOUT = 300.0


class EngineError(Exception):
    """The engine could not generate: it is off, or it answered something that is not a completion."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _first_model(data) -> str | None:
    """The id of the first model in a /v1/models answer, or None."""
    items = data.get("data") if isinstance(data, dict) else None
    if isinstance(items, list) and items and isinstance(items[0], dict):
        return items[0].get("id")
    return None


def _completion_text(data) -> str | None:
    """The text of the first choice in a /v1/chat/completions answer, or None."""
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
    return None


async def generate(client: httpx.AsyncClient, base_url: str, prompt: str) -> str:
    """Ask the engine at base_url to write code for prompt; return its answer text."""
    models = await client.get(f"{base_url}/v1/models")
    if models.status_code != 200:
        raise EngineError(f"The engine did not list its models (HTTP {models.status_code})")
    model = _first_model(models.json())
    if not model:
        raise EngineError("The engine listed no model")
    response = await client.post(
        f"{base_url}/v1/chat/completions",
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "stream": False,
        },
    )
    if response.status_code != 200:
        raise EngineError(f"The engine refused the request (HTTP {response.status_code})")
    text = _completion_text(response.json())
    if text is None:
        raise EngineError("The engine's answer had no text")
    return text
