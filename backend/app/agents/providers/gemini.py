from __future__ import annotations

from typing import Optional

from app.agents.providers.openai import OpenAIProvider

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class GeminiProvider(OpenAIProvider):
    """Google Gemini via its OpenAI-compatible endpoint.

    Uses Google AI Studio's OpenAI compatibility layer, which supports
    streaming, tool calls (including Gemini thought signatures), and vision.
    """

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = GEMINI_OPENAI_BASE_URL,
        model: Optional[str] = DEFAULT_GEMINI_MODEL,
    ):
        super().__init__(
            api_key=api_key,
            base_url=base_url or GEMINI_OPENAI_BASE_URL,
            model=model or DEFAULT_GEMINI_MODEL,
        )
