"""Free-tier model pool (Gemini, plus optional GitHub Models and Groq) with per-model
pacing and automatic fallback.

Every LLM call made by the hardware pipeline (atomization, cluster naming,
reconstruction) goes through :func:`generate`. Requests rotate round-robin over
``MODEL_POOL``; each model is paced below its requests-per-minute limit, put on
cool-down after a 429/503, and dropped for the rest of the run once its daily
quota is spent. When every model is spent the caller gets
``ModelPoolExhaustedError`` and can stop cleanly; rerunning resumes.

Configuration (environment variables, or a ``.env`` file in the working
directory, the repository root, or its parent):

  GEMINI_API_KEY     required; a Google AI Studio key (the backbone of the pool)
  GITHUB_TOKEN       optional; adds GitHub Models (free for GitHub users). Inside GitHub
                     Actions this is the job's own token (needs `permissions: models: read`).
                     GITHUB_MODELS_TOKEN takes precedence if set.
  GROQ_API_KEY       optional; adds Groq's free tier (console.groq.com)
  ALIEN_MODEL_POOL   optional override, e.g.
                     "gemini/gemini-3.5-flash-lite:15,gemini/gemma-4-31b-it:30"
                     (model[:requests-per-minute], comma separated)
"""

import os
import re
import threading
import time
from pathlib import Path

import litellm
from litellm import completion

litellm.suppress_debug_info = True  # the pool reports errors itself


DEFAULT_PROVIDER = "gemini"

# Explicit allowlist. RPM values follow the AI Studio free-tier quota table.
# No model outside this list is ever called (unless ALIEN_MODEL_POOL says so).
_DEFAULT_POOL = [
    # Confirmed working models: tried first.
    {"model": "gemini/gemini-3.5-flash-lite", "rpm": 15},
    {"model": "gemini/gemma-4-31b-it", "rpm": 30},
    {"model": "gemini/gemini-3.6-flash", "rpm": 5},
    {"model": "gemini/gemini-3-flash-preview", "rpm": 5},
    # Additional free-tier fallbacks.
    {"model": "gemini/gemini-3.1-flash-lite", "rpm": 15},
    {"model": "gemini/gemma-4-26b-a4b-it", "rpm": 30},
    {"model": "gemini/gemini-4-hydrogen", "rpm": 5},
    {"model": "gemini/gemini-3.8-flash", "rpm": 5},
]

# Optional free providers, added only when their key is present. Several likely model names
# are listed for each: a name the provider does not serve is disabled after one request.
GITHUB_MODELS_BASE = "https://models.github.ai/inference"
OPTIONAL_MODEL_MAX_FAILURES = 10  # GitHub/Groq models dropped after this many failures with no success
_GITHUB_POOL = [  # free "low" tier: about 150 requests/day and 15/minute per model
    {"model": "github/openai/gpt-4.1-mini", "rpm": 10},
    {"model": "github/openai/gpt-4o-mini", "rpm": 10},
    {"model": "github/openai/gpt-4.1-nano", "rpm": 10},
    {"model": "github/meta/llama-4-scout-17b-16e-instruct", "rpm": 10},
    {"model": "github/mistral-ai/mistral-small-2503", "rpm": 10},
]
_GROQ_POOL = [  # free tier: about 200k tokens/day and 8k tokens/minute per model
    {"model": "groq/openai/gpt-oss-120b", "rpm": 3},
    {"model": "groq/openai/gpt-oss-20b", "rpm": 3},
    {"model": "groq/llama-3.3-70b-versatile", "rpm": 3},
    {"model": "groq/qwen/qwen3-32b", "rpm": 3},
    {"model": "groq/meta-llama/llama-4-scout-17b-16e-instruct", "rpm": 3},
]
_PROVIDER_KEYS = {
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "github": ("GITHUB_MODELS_TOKEN", "GITHUB_TOKEN"),
    "groq": ("GROQ_API_KEY",),
}
# Non-Gemini daily limits are rolling 24-hour windows: retry a spent model after this long.
OTHER_PROVIDER_REST_SECONDS = 3600

RATE_LIMIT_SAFETY_FACTOR = 1.15
RATE_LIMIT_COOLDOWN_SECONDS = 65
SERVER_ERROR_COOLDOWN_SECONDS = 30


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
def _load_dotenv() -> None:
    """Read KEY=VALUE lines from the first .env found; never overrides the environment."""
    here = Path(__file__).resolve().parent.parent  # repository root
    for candidate in (Path.cwd() / ".env", here / ".env", here.parent / ".env"):
        if not candidate.is_file():
            continue
        for line in candidate.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
        return


def _pool_from_env() -> list[dict] | None:
    raw = os.environ.get("ALIEN_MODEL_POOL", "").strip()
    if not raw:
        return None
    pool = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, _, rpm = item.rpartition(":") if item.rsplit(":", 1)[-1].isdigit() else (item, "", "")
        pool.append({"model": name, "rpm": int(rpm) if rpm else 10})
    return pool or None


def _provider_of(model: str) -> str:
    return model.split("/", 1)[0]


def _key_for(provider: str) -> str | None:
    for name in _PROVIDER_KEYS.get(provider, ()):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def _build_pool() -> list[dict]:
    """Gemini always; GitHub Models and Groq interleaved in when their keys are present."""
    extras = [pool for provider, pool in (("github", _GITHUB_POOL), ("groq", _GROQ_POOL)) if _key_for(provider)]
    merged = []
    for i in range(max([len(_DEFAULT_POOL)] + [len(p) for p in extras])):
        for pool in [_DEFAULT_POOL] + extras:
            if i < len(pool):
                merged.append(pool[i])
    return merged


_load_dotenv()
MODEL_POOL = _pool_from_env() or _build_pool()
DEFAULT_MODEL = MODEL_POOL[0]["model"]

_lock = threading.Lock()
_next_model_index = 0
_preferred_model_applied = False
_RPM = {item["model"]: item["rpm"] for item in MODEL_POOL}
_states = {
    item["model"]: {
        "next_request_at": 0.0,
        "cooldown_until": 0.0,
        "exhausted": False,
        "exhausted_until": 0.0,
        "disabled": False,
        "requests": 0,
        "successes": 0,
        "errors": 0,
        "last_error": None,
    }
    for item in MODEL_POOL
}


class ModelPoolExhaustedError(RuntimeError):
    """Every configured model is exhausted or unavailable."""


class ModelPoolTemporaryError(RuntimeError):
    """Every remaining model is temporarily unavailable."""


class MissingAPIKeyError(RuntimeError):
    """GEMINI_API_KEY is not configured."""


def api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise MissingAPIKeyError(
            "GEMINI_API_KEY is not set. Create a free key at "
            "https://aistudio.google.com/apikey and either run\n"
            '  $env:GEMINI_API_KEY = "your-key"      (PowerShell)\n'
            "or put the line GEMINI_API_KEY=your-key in E:\\dataset\\.env"
        )
    return key


def default_model_for(provider):
    if provider != DEFAULT_PROVIDER:
        raise ValueError(f"Unsupported provider: {provider}. Only the Gemini API is enabled.")
    return DEFAULT_MODEL


def allowed_models():
    """Return the explicitly approved model names."""
    return [item["model"] for item in MODEL_POOL]


# ---------------------------------------------------------------------------
# error classification
# ---------------------------------------------------------------------------
def _error_status(exc):
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _error_text(exc):
    parts = [str(exc), str(getattr(exc, "message", "")), str(getattr(exc, "body", ""))]
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            parts.append(response.text)
        except Exception:
            pass
    return " ".join(parts).lower()


def _is_daily_quota_error(exc):
    """Distinguish daily quota exhaustion from per-minute throttling."""
    if _error_status(exc) != 429:
        return False
    message = _error_text(exc)
    indicators = (
        "perday", "per_day", "requestsperday", "requests_per_day", "daily limit",
        "daily quota", "generate_content_free_tier_requests", "free_tier_requests_per_day",
        "per day", "per 86400s", "(rpd)", "(tpd)",
    )
    return any(indicator in message for indicator in indicators)


def _is_model_unavailable_error(exc):
    if _error_status(exc) == 404:
        return True
    message = _error_text(exc)
    indicators = (
        "model not found", "unknown model", "model is not found", "model does not exist",
        "not supported for generatecontent", "not supported by this api", "unsupported model",
        "llm provider not provided",
    )
    return any(indicator in message for indicator in indicators)


def redact(text) -> str:
    """Remove the API key (and anything shaped like one) from text that may be logged."""
    text = str(text)
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GITHUB_MODELS_TOKEN", "GITHUB_TOKEN", "GROQ_API_KEY"):
        value = os.environ.get(name)
        if value and len(value) >= 8:
            text = text.replace(value, "***")
    text = re.sub(r"(key=)[^&\s\"']+", r"\1***", text)
    text = re.sub(r"(AIza[0-9A-Za-z_-]{20,}|gsk_[0-9A-Za-z]{20,}|gh[pousr]_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})", "***", text)
    return re.sub(r"(?i)(bearer\s+)[0-9A-Za-z._-]{16,}", r"\1***", text)


def _is_auth_error(exc):
    if _error_status(exc) in {401, 403}:
        return True
    message = _error_text(exc)
    return "api key not valid" in message or "api_key_invalid" in message


def _is_content_filter_error(exc):
    message = _error_text(exc)
    return any(s in message for s in ("content_filter", "responsibleaipolicyviolation", "content management policy"))


def _is_transient_error(exc):
    status = _error_status(exc)
    if status in {500, 502, 503, 504}:
        return True
    name = type(exc).__name__.lower()
    return any(s in name for s in ("timeout", "connection", "serviceunavailable", "internalserver"))


# ---------------------------------------------------------------------------
# pool bookkeeping
# ---------------------------------------------------------------------------
def _next_quota_reset() -> float:
    """Unix time of the next free-tier daily reset (midnight US Pacific) plus a margin."""
    import datetime

    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/Los_Angeles")
    except Exception:  # no tz database: assume PST
        tz = datetime.timezone(datetime.timedelta(hours=-8))
    now = datetime.datetime.now(tz)
    midnight = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.timestamp() + 300


def _refresh_quotas() -> None:
    """Re-enable models whose daily quota has reset. Call with _lock held."""
    now = time.time()
    for name, state in _states.items():
        if state["exhausted"] and now >= state["exhausted_until"]:
            state["exhausted"] = False
            print(f"  [model pool] {name}: daily quota has reset; using it again", flush=True)


def _active_models():
    with _lock:
        _refresh_quotas()
        return [n for n, s in _states.items() if not s["exhausted"] and not s["disabled"]]


def _reserve_model(excluded):
    """Reserve a request slot for one model, waiting if every candidate is pacing."""
    global _next_model_index
    while True:
        with _lock:
            _refresh_quotas()
            candidates = [
                item["model"] for item in MODEL_POOL
                if item["model"] not in excluded
                and not _states[item["model"]]["exhausted"]
                and not _states[item["model"]]["disabled"]
            ]
            if not candidates:
                return None
            now = time.monotonic()
            ready_times = {
                n: max(_states[n]["next_request_at"], _states[n]["cooldown_until"]) for n in candidates
            }
            ready = [n for n in candidates if ready_times[n] <= now]
            if ready:
                selected = None
                for offset in range(len(MODEL_POOL)):
                    index = (_next_model_index + offset) % len(MODEL_POOL)
                    if MODEL_POOL[index]["model"] in ready:
                        selected = MODEL_POOL[index]["model"]
                        _next_model_index = (index + 1) % len(MODEL_POOL)
                        break
                interval = (60.0 / _RPM[selected]) * RATE_LIMIT_SAFETY_FACTOR
                _states[selected]["next_request_at"] = now + interval
                _states[selected]["requests"] += 1
                return selected
            wait_seconds = min(ready_times.values()) - now
        if wait_seconds > 0:
            time.sleep(min(wait_seconds, 5.0))


def _mark(model, exc, *, exhausted=False, disabled=False, cooldown=0.0, note=""):
    with _lock:
        state = _states[model]
        state["errors"] += 1
        state["last_error"] = redact(exc)[:500]
        if exhausted:
            state["exhausted"] = True
            state["exhausted_until"] = (_next_quota_reset() if _provider_of(model) == "gemini"
                                        else time.time() + OTHER_PROVIDER_REST_SECONDS)
        if disabled:
            state["disabled"] = True
        if cooldown:
            state["cooldown_until"] = time.monotonic() + cooldown
        if (not state["disabled"] and _provider_of(model) != "gemini" and state["successes"] == 0
                and state["errors"] >= OPTIONAL_MODEL_MAX_FAILURES):
            # An optional model that has never answered is broken for this run, not busy.
            state["disabled"] = True
            note = (f"{state['errors']} failures and no success; disabled for this run "
                    f"(last error: {state['last_error'][:200]})")
    if note:
        print(f"  [model pool] {model}: {note}", flush=True)


def _call_args(model: str, gemini_key: str) -> dict:
    """LiteLLM arguments that route one pool model to its provider."""
    source = _provider_of(model)
    if source == "github":  # OpenAI-compatible endpoint
        return {"model": "openai/" + model.split("/", 1)[1], "api_key": _key_for("github"),
                "api_base": GITHUB_MODELS_BASE}
    if source == "groq":
        return {"model": model, "api_key": _key_for("groq")}
    return {"model": model, "api_key": gemini_key}


def model_status():
    """Return a thread-safe copy of runtime model status."""
    with _lock:
        return {model: dict(state) for model, state in _states.items()}


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def generate(messages, provider=DEFAULT_PROVIDER, model=None, return_model=False, **kwargs):
    """Generate with the approved model pool.

    ``model`` selects the preferred starting model once; later requests rotate
    through the pool. With ``return_model=True`` returns ``(response, model)``.
    """
    global _next_model_index, _preferred_model_applied

    if provider != DEFAULT_PROVIDER:
        raise ValueError("Only the free model pool is enabled; no paid or local fallback is permitted.")
    if model is not None and model not in _states:
        raise ValueError(f"Model is not in the approved pool: {model}")
    key = api_key()

    # Several of these models reject temperature through LiteLLM.
    kwargs.pop("temperature", None)
    kwargs.pop("num_retries", None)
    timeout = kwargs.pop("timeout", 180)

    if model is not None:
        with _lock:
            if not _preferred_model_applied:
                _next_model_index = next(i for i, it in enumerate(MODEL_POOL) if it["model"] == model)
                _preferred_model_applied = True

    attempted = set()
    last_errors = []
    while len(attempted) < len(MODEL_POOL):
        selected = _reserve_model(attempted)
        if selected is None:
            break
        attempted.add(selected)
        source = _provider_of(selected)
        call = _call_args(selected, key)
        try:
            response = completion(messages=messages, timeout=timeout, num_retries=0, **call, **kwargs)
            content = response.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty response")
            with _lock:
                _states[selected]["successes"] += 1
            return (response, selected) if return_model else response
        except Exception as exc:  # noqa: BLE001 - classified below
            last_errors.append(f"{selected}: {str(exc)[:300]}")
            if _is_auth_error(exc) and source != "gemini":
                if _error_status(exc) == 401:  # the key itself is refused: drop the whole provider
                    for item in MODEL_POOL:
                        if _provider_of(item["model"]) == source and not _states[item["model"]]["disabled"]:
                            _mark(item["model"], exc, disabled=True)
                    print(f"  [model pool] {source}: key refused; not using {source} models this run", flush=True)
                else:  # 403: no access to this particular model
                    _mark(selected, exc, disabled=True, note="no access to this model; disabled")
                continue
            if _is_auth_error(exc):
                raise MissingAPIKeyError(
                    "Gemini rejected the API key. Check GEMINI_API_KEY and AI Studio access. "
                    f"Gemini said: {redact(_error_text(exc))[:600]}"
                ) from exc
            if _is_daily_quota_error(exc):
                _mark(selected, exc, exhausted=True, note="daily quota spent; resting it until the daily reset")
            elif _error_status(exc) == 429:
                _mark(selected, exc, cooldown=RATE_LIMIT_COOLDOWN_SECONDS,
                      note=f"rate limited; cooling down {RATE_LIMIT_COOLDOWN_SECONDS}s")
            elif _is_model_unavailable_error(exc):
                _mark(selected, exc, disabled=True, note="not available to this key; disabled")
            elif _is_transient_error(exc) or isinstance(exc, ValueError):
                _mark(selected, exc, cooldown=SERVER_ERROR_COOLDOWN_SECONDS,
                      note=f"temporary error ({type(exc).__name__}); cooling down")
            elif _is_content_filter_error(exc):
                continue  # this provider's filter refused the text; another model will take it
            elif source != "gemini":
                # Optional providers never stop the run: an unexpected error just drops the model.
                _mark(selected, exc, disabled=True,
                      note=f"unexpected error ({type(exc).__name__}); disabled")
            else:
                # Malformed requests and unexpected errors are not hidden by switching models.
                raise

    details = ("\nLast errors:\n" + "\n".join(last_errors[-8:])) if last_errors else ""
    if not _active_models():
        raise ModelPoolExhaustedError(
            "Every approved model is exhausted or unavailable for today. "
            "Rerun later (quotas reset daily); completed work is kept." + details
        )
    raise ModelPoolTemporaryError(
        "Every remaining model is temporarily rate-limited or failing; retry after cool-down." + details
    )


def generate_text(prompt: str, **kwargs) -> str:
    """Convenience wrapper: one user message in, response text out."""
    response = generate([{"role": "user", "content": prompt}], **kwargs)
    return response.choices[0].message.content


def smoke_test_models():
    """Send one tiny request to each model so a bad identifier is visible."""
    key = api_key()
    print("=" * 65 + "\nMODEL POOL SMOKE TEST\n" + "=" * 65)
    results = []
    for item in MODEL_POOL:
        name = item["model"]
        try:
            response = completion(**_call_args(name, key), timeout=90, num_retries=0, max_tokens=1024,
                                  messages=[{"role": "user", "content": "Reply with exactly: READY"}])
            text = (response.choices[0].message.content or "").strip()
            if not text:
                raise ValueError("empty response")
            results.append((name, "PASS", text))
        except Exception as exc:  # noqa: BLE001
            results.append((name, "FAIL", str(exc)[:160]))
        print(f"{results[-1][1]:5} {name}  {results[-1][2]}", flush=True)
    passed = sum(r[1] == "PASS" for r in results)
    print(f"\nPassed: {passed}/{len(results)}")
    return results


if __name__ == "__main__":
    smoke_test_models()
