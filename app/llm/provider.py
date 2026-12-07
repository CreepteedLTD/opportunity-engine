"""OpenAI-compatible chat calls. OpenRouter and Ollama differ only in URL and key."""

import time
from dataclasses import dataclass

import anthropic
import httpx


@dataclass(frozen=True)
class Reply:
    text: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float | None = None

    @property
    def provider(self) -> str:
        return self.model.split("/")[0]


class ProviderError(Exception):
    """The model could not be reached or refused the request."""


class AnthropicProvider:
    """Claude through the official SDK, with the schema enforced as structured output."""

    def __init__(self, client: anthropic.AsyncAnthropic):
        self.client = client

    async def complete(self, *, model, messages, schema, max_tokens=None) -> Reply:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [m for m in messages if m["role"] != "system"]
        started = time.monotonic()
        try:
            response = await self.client.messages.parse(
                model=model,
                max_tokens=max_tokens or 16000,
                system=system,
                messages=turns,
                output_format=schema,
            )
        except anthropic.APIError as exc:
            raise ProviderError(f"{type(exc).__name__}") from None
        if response.parsed_output is not None:
            text = response.parsed_output.model_dump_json()
        else:
            text = "".join(b.text for b in response.content if b.type == "text")
        return Reply(
            text=text,
            model=f"anthropic/{response.model}",
            tokens_in=response.usage.input_tokens,
            tokens_out=response.usage.output_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
        )


class OpenAICompatible:
    """One client for any /v1/chat/completions endpoint."""

    def __init__(self, client: httpx.AsyncClient, *, base_url: str, api_key: str | None = None):
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    async def complete(self, *, model, messages, schema, max_tokens=None) -> Reply:
        body = {
            "model": model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            },
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if "openrouter" in self.base_url:
            body["usage"] = {"include": True}  # ask OpenRouter for the real cost
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        started = time.monotonic()
        try:
            response = await self.client.post(
                f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=120
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderError(f"{type(exc).__name__}") from None
        usage = payload.get("usage") or {}
        return Reply(
            text=payload["choices"][0]["message"]["content"] or "",
            model=payload.get("model", model),
            tokens_in=usage.get("prompt_tokens", 0),
            tokens_out=usage.get("completion_tokens", 0),
            cost_usd=usage.get("cost"),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
