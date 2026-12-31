import os
import re
import time

import httpx

MAX_TEXT_CHARS = 12000

PROVIDERS = {
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
        "fallback_models": [],
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "default_model": "openai/gpt-oss-120b",
        # Separate rate-limit pool: when the primary is throttled (429) or retired
        # (404), the same request is retried on the backup model instead of failing.
        "fallback_models": ["openai/gpt-oss-20b"],
    },
}


def get_llm_config():
    """Resolve LLM settings from env vars. Generic LLM_* vars win over provider-specific ones."""
    key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL")
    model = os.getenv("LLM_MODEL")
    if key and base_url:
        return {"base_url": base_url.rstrip("/"), "key": key, "model": model or "gpt-4o-mini"}
    for provider in PROVIDERS.values():
        provider_key = os.getenv(provider["key_env"])
        if provider_key:
            return {
                "base_url": provider["base_url"],
                "key": provider_key,
                "model": model or provider["default_model"],
            }
    return None


def _model_chain(config: dict) -> list[str]:
    """Primary model first, then provider fallbacks (separate rate-limit pools)."""
    chain = [config["model"]]
    for provider in PROVIDERS.values():
        if provider["base_url"] == config["base_url"]:
            for model in provider.get("fallback_models", []):
                if model not in chain:
                    chain.append(model)
    return chain


def _retry_wait(response: httpx.Response) -> float:
    """Honour provider rate-limit hints when present (capped to keep the pipeline responsive)."""
    for header in ("retry-after", "x-ratelimit-reset-tokens"):
        value = response.headers.get(header)
        if value:
            try:
                return min(max(float(value), 1.0), 15.0)
            except ValueError:
                continue
    return 3.0


def chat(
    messages: list[dict],
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    response_format: dict | None = None,
) -> str | None:
    """Send a chat completion request to the configured LLM, or None if unconfigured.

    Throttling (429) and server errors (5xx) are retried once per model with a short
    pause, then the request falls through to backup models. A missing model (404,
    e.g. a retired deployment) skips straight to the backup. A 200 response with empty
    content (reasoning models can exhaust the token budget on reasoning) is treated as
    a soft failure and retried. The last error is raised so callers can record it
    instead of failing silently.

    `reasoning_effort="low"` keeps gpt-oss-style reasoning models from spending the whole
    output budget on hidden reasoning tokens and returning null content.
    """
    config = get_llm_config()
    if config is None:
        return None
    last_response = None
    for model in _model_chain(config):
        for attempt in range(2):
            payload: dict = {"model": model, "messages": messages, "temperature": 0.3}
            if max_tokens:
                payload["max_tokens"] = max_tokens
            if reasoning_effort:
                payload["reasoning_effort"] = reasoning_effort
            if response_format:
                payload["response_format"] = response_format
            response = httpx.post(
                f"{config['base_url']}/chat/completions",
                headers={"Authorization": f"Bearer {config['key']}"},
                json=payload,
                timeout=90.0,
            )
            last_response = response
            if response.status_code in (429, 500, 502, 503, 404):
                if attempt == 0 and response.status_code != 404:
                    time.sleep(_retry_wait(response))
                    continue
                break
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            if content and content.strip():
                return content
            # 200 with empty/null content (e.g. reasoning-only gpt-oss responses): treat as a
            # soft failure so the loop retries and eventually falls through to the backup model.
    if last_response is not None:
        last_response.raise_for_status()
    return None


def _fallback_summary(text: str, question: str | None, max_sentences: int = 5) -> str:
    """Deterministic extractive summary used when no LLM key is configured."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 30]
    if not sentences:
        return text[:1000]
    words = re.findall(r"[a-zA-Z']+", text.lower())
    freq: dict[str, int] = {}
    for word in words:
        if len(word) > 3:
            freq[word] = freq.get(word, 0) + 1
    top = sorted(freq, key=freq.get, reverse=True)[:30]
    query_terms = set()
    if question:
        query_terms = {w.lower() for w in re.findall(r"[a-zA-Z']+", question) if len(w) > 3}
    scored = []
    for i, sentence in enumerate(sentences):
        terms = {w.lower() for w in re.findall(r"[a-zA-Z']+", sentence.lower())}
        score = sum(freq.get(t, 0) for t in terms) + 20 * len(terms & query_terms)
        scored.append((score, -i, sentence))
    scored.sort(reverse=True)
    picked = sorted(scored[:max_sentences], key=lambda item: -item[1])
    return " ".join(sentence for _, _, sentence in picked)


def analyze(text: str, question: str | None = None) -> dict:
    """Summarize/analyze extracted text. Uses a configured LLM when available, otherwise falls back."""
    text = text[:MAX_TEXT_CHARS]
    system_prompt = (
        "You are a research assistant. Summarize the provided text clearly and factually. "
        "If the user asks a question, answer it based on the text and note if the text does not cover it."
    )
    user_prompt = f"Text:\n{text}"
    if question:
        user_prompt += f"\n\nQuestion: {question}"
    try:
        answer = chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
        )
    except httpx.HTTPError:
        answer = None
    if answer:
        return {"source": "llm", "summary": answer}
    return {"source": "fallback", "summary": _fallback_summary(text, question)}