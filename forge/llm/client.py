"""Thin Anthropic client wrapper. (Spec §17)

Every LLM call goes through one place: model selection, token accounting, JSON
parsing, and a small repair retry when the model emits trailing prose. Manager
reasoning uses ``settings.manager_model``; workers use ``settings.worker_model``.

The ``anthropic`` import is lazy so the rest of the package (and the whole
deterministic test suite) imports cleanly without an API key or the SDK present.
"""

from __future__ import annotations

import json

from forge.config import settings
from forge.logging import get_logger

log = get_logger(__name__)


def _extract_json(text: str) -> dict:
    """Pull a JSON object out of a model response, tolerating code fences."""
    clean = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        # Fall back to the outermost {...} span if the model added prose.
        start, end = clean.find("{"), clean.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(clean[start : end + 1])
        raise


class LLMClient:
    def __init__(self, api_key: str | None = None):
        from anthropic import AsyncAnthropic  # lazy: keep import optional

        self._c = AsyncAnthropic(api_key=api_key or settings.anthropic_api_key)

    async def complete_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        max_tokens: int = 4096,
        repair_attempts: int = 1,
    ) -> tuple[dict, int]:
        """Call the model and return (parsed_json, tokens_used).

        Retries once on a JSON parse failure, asking the model to fix its output.
        """
        messages: list[dict[str, str]] = [{"role": "user", "content": user}]
        total_tokens = 0

        for attempt in range(repair_attempts + 1):
            msg = await self._c.messages.create(
                model=model,
                system=system,
                max_tokens=max_tokens,
                messages=messages,  # type: ignore[arg-type]
            )
            text = "".join(
                getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text"
            )
            total_tokens += msg.usage.input_tokens + msg.usage.output_tokens
            try:
                return _extract_json(text), total_tokens
            except json.JSONDecodeError:
                if attempt >= repair_attempts:
                    log.error("llm.json_parse_failed", model=model, raw=text[:500])
                    raise
                log.warning("llm.json_repair", model=model, attempt=attempt)
                messages.append({"role": "assistant", "content": text})
                messages.append(
                    {
                        "role": "user",
                        "content": "That was not valid JSON. Reply with ONLY the JSON "
                        "object, no prose and no markdown fences.",
                    }
                )

        raise RuntimeError("unreachable")  # pragma: no cover
