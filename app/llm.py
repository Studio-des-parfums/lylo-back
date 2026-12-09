"""Client LLM unique : tous les appels texte passent par OpenRouter (API compatible OpenAI)."""
from openai import AsyncOpenAI

from app.config import get_settings

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

_client: AsyncOpenAI | None = None


def get_llm_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=get_settings().openrouter_api_key, base_url=OPENROUTER_BASE_URL)
    return _client
