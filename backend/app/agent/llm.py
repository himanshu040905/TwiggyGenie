"""Gemini LLM factory configured from environment settings."""

from __future__ import annotations

from langchain_google_genai import ChatGoogleGenerativeAI

from app.core.config import get_settings


class LLMConfigurationError(RuntimeError):
    """Raised when GEMINI_API_KEY is missing for a live agent run."""


def create_gemini_llm() -> ChatGoogleGenerativeAI:
    """Create a Gemini chat model instance from environment settings."""
    settings = get_settings()
    if not settings.gemini_api_key:
        raise LLMConfigurationError(
            "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in backend/.env."
        )

    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=0.0,
    )
