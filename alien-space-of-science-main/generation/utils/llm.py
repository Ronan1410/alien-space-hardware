"""One entry point for generation-stage LLM calls.

``model_name == "pool"`` (the default here) uses the free-tier Gemini model pool
in ``atomization/llm_client.py`` (pacing, fallback, .env key loading). Any other
value is passed to LiteLLM unchanged, e.g. ``gemini/gemini-3.1-pro-preview`` or
``anthropic/claude-opus-4-7`` if you have a paid key for it.
"""

from litellm import completion

POOL = "pool"


def is_pool(model_name: str | None) -> bool:
    return model_name in (None, "", POOL)


def complete(prompt: str, model_name: str | None = POOL):
    """Return a LiteLLM-style response for a single user prompt."""
    messages = [{"role": "user", "content": prompt}]
    if is_pool(model_name):
        from atomization.llm_client import generate

        return generate(messages)
    return completion(model=model_name, messages=messages)


def is_retryable_pool_error(exc: Exception) -> bool:
    from atomization.llm_client import ModelPoolTemporaryError

    return isinstance(exc, (ModelPoolTemporaryError, ValueError))
