from __future__ import annotations

import logging
import os
from threading import Lock
from typing import Any

from meerax.llm.base import LLMProvider, LLMResponse, encode_image

logger = logging.getLogger(__name__)


class ClaudeProvider(LLMProvider):
    """Anthropic Claude backend.

    Requires ANTHROPIC_API_KEY env var or explicit api_key argument.
    """

    DEFAULT_MODEL = "claude-sonnet-4-6"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 2048,
    ) -> None:
        try:
            import anthropic
        except ImportError as exc:
            raise ImportError("Install anthropic: pip install anthropic") from exc
        self._client = anthropic.Anthropic(api_key=api_key or os.environ["ANTHROPIC_API_KEY"])
        self._model = model
        self._max_tokens = max_tokens
        self._sampling_log_lock = Lock()
        self._logged_default_sampling = False

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        images: list[bytes] | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        content: str | list[dict[str, Any]]
        if images:
            blocks: list[dict[str, Any]] = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": encode_image(img)},
                }
                for img in images
            ]
            blocks.append({"type": "text", "text": prompt})
            content = blocks
        else:
            content = prompt
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        return self.chat(messages, system=system, **kwargs)

    def chat(
        self,
        messages: list[dict[str, Any]],
        system: str | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        params: dict[str, Any] = {
            "model": kwargs.get("model", self._model),
            "max_tokens": kwargs.get("max_tokens", self._max_tokens),
            "messages": messages,
        }
        if system:
            params["system"] = system
        if "temperature" in kwargs:
            with self._sampling_log_lock:
                should_log = not self._logged_default_sampling
                self._logged_default_sampling = True
            if should_log:
                logger.debug(
                    "Ignoring temperature because Claude uses default sampling on the current Anthropic API version."
                )
        response = self._client.messages.create(**params)
        return LLMResponse(
            content=response.content[0].text,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
