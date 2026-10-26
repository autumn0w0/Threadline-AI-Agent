from functools import lru_cache

from openai import OpenAI

from helper.settings import settings


@lru_cache
def get_llm_client() -> OpenAI:
    """Return the configured LLM provider client. Keep calls in pipelines."""
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OpenAI(api_key=settings.openai_api_key)

