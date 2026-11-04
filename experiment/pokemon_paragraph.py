"""Small example showing how to call the project's LLM helper."""

import sys
import os
from pathlib import Path

# Add the project root so this also works when run as `python experiment/...py`.
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from helper.llm.call_llm import call_llm


def response_text(response):
    """Get the generated text from the different response types we support."""
    if hasattr(response, "text"):
        return response.text  # Gemini and Cohere responses
    if hasattr(response, "choices"):
        return response.choices[0].message.content  # OpenAI-compatible responses
    return str(response)


if __name__ == "__main__":
    response = call_llm(
        "Write one short paragraph about Pokémon and what makes them fun.",
        use_template=False,
        use_fallback=False,
    )
    print(response_text(response))
