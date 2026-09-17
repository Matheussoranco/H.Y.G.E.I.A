"""LLM client abstraction — Anthropic, Ollama, or deterministic offline Null.

Design rule (inherited from O.L.I.V.I.A.): every consumer takes
``client: LLMClient | None`` and must degrade gracefully when
``client.available`` is ``False``, so the whole system imports, runs, and tests
**offline** with no keys and no network.

Health-specific addition: :meth:`LLMClient.complete` is the *only* egress point
in the package, so it is also where privacy policy is enforced.  Prompts are
redacted before they are sent, and ``privacy.local_only`` hard-blocks hosted
providers — a health agent that quietly ships your record to a third party is
a worse failure than one that cannot answer.
"""

from __future__ import annotations

import abc
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

logger = logging.getLogger(__name__)

Tier = Literal["default", "fast", "strong"]


@dataclass
class LLMResponse:
    """A single completion."""

    text: str = ""
    model: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    raw: Any = None
    error: str = ""

    def ok(self) -> bool:
        return not self.error and bool(self.text.strip())


class LLMClient(abc.ABC):
    """Minimal chat-completion interface shared by every backend."""

    name: str = "base"
    hosted: bool = False
    """True when the prompt leaves this machine. Drives the privacy gate."""

    @property
    @abc.abstractmethod
    def available(self) -> bool:
        """Cheap check — no network round-trip unless unavoidable."""

    @abc.abstractmethod
    def complete(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Run one completion over ``[{'role': ..., 'content': ...}, ...]``."""

    def ask(self, prompt: str, system: str = "", max_tokens: int | None = None) -> str:
        """Convenience one-shot: returns the text (empty string on failure)."""
        resp = self.complete([{"role": "user", "content": prompt}], system, max_tokens)
        return resp.text


def _apply_privacy(
    client: LLMClient,
    messages: list[dict[str, str]],
    system: str,
) -> tuple[list[dict[str, str]], str, str]:
    """Redact outbound content per settings; return (messages, system, error).

    A non-empty error means the call must not proceed.
    """
    from hygeia.config import settings

    if not client.hosted:
        return messages, system, ""

    if settings.privacy.local_only:
        return (
            messages,
            system,
            "privacy.local_only is set: refusing to send health data to a hosted model",
        )

    if not settings.privacy.redact_before_egress:
        return messages, system, ""

    from hygeia.privacy.redact import redact

    redacted = [{**m, "content": redact(m.get("content", ""))} for m in messages]
    return redacted, redact(system), ""


def _log_egress(
    original_messages: list[dict[str, str]],
    original_system: str,
    sent_messages: list[dict[str, str]],
    sent_system: str,
    purpose: str,
    extra_characters: int = 0,
) -> None:
    """Audit an outbound call without copying prompt contents to disk."""
    try:
        from hygeia.config import settings

        if not settings.privacy.log_egress:
            return
        from hygeia.memory import Journal
        from hygeia.privacy.redact import redact_report

        reports = [redact_report(original_system)] + [
            redact_report(message.get("content", "")) for message in original_messages
        ]
        redactions = ", ".join(
            f"{kind}×{count}" for report in reports for kind, count in sorted(report.counts.items())
        )
        characters = (
            extra_characters
            + len(sent_system)
            + sum(len(m.get("content", "")) for m in sent_messages)
        )
        Journal().log_egress(purpose, characters, redactions)
    except Exception as exc:
        # Failure to write an audit record must not turn a successful model call
        # into a user-visible health failure, but it is worth logging locally.
        logger.warning("could not record egress audit: %s", exc)


# ---------------------------------------------------------------------------
# Null — deterministic offline backend
# ---------------------------------------------------------------------------


class NullClient(LLMClient):
    """No LLM configured; consumers must fall back to symbolic paths."""

    name = "null"

    @property
    def available(self) -> bool:
        return False

    def complete(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        max_tokens: int | None = None,
    ) -> LLMResponse:
        return LLMResponse(text="", model="null", error="no LLM backend configured")


# ---------------------------------------------------------------------------
# Anthropic — official SDK
# ---------------------------------------------------------------------------


class AnthropicClient(LLMClient):
    name = "anthropic"
    hosted = True

    def __init__(self, model: str | None = None, max_tokens: int | None = None) -> None:
        from hygeia.config import settings

        self.model = model or settings.llm.model
        self.max_tokens = max_tokens or settings.llm.max_tokens
        self._client: Any = None

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic

            from hygeia.config import settings

            # Zero-arg constructor resolves ANTHROPIC_API_KEY or an auth
            # profile — do not require an explicit key.
            key = settings.resolved_anthropic_key()
            self._client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        return self._client

    def sdk(self) -> Any:
        """Public accessor for the underlying Anthropic SDK client."""
        return self._sdk()

    def complete_image(
        self,
        *,
        payload_b64: str,
        media_type: str,
        prompt: str,
        system: str = "",
        max_tokens: int | None = None,
    ) -> str:
        """Send one base64-encoded image + text prompt; return the text reply.

        Privacy gate (defense in depth — callers in ``hygeia.vision`` check too,
        but this is the actual egress point): the text parts go through
        :func:`_apply_privacy` (local_only block + redaction), image bytes
        additionally require ``privacy.allow_image_egress`` (pixels cannot be
        redacted), and the call is audited via :func:`_log_egress` without
        copying prompt contents to disk.
        """
        from hygeia.config import settings
        from hygeia.privacy.redact import redact

        # Text-side gate first: hard-blocks hosted egress under local_only,
        # redacts the prompt/system otherwise.
        gated_messages, gated_system, blocked = _apply_privacy(
            self, [{"role": "user", "content": prompt}], system
        )
        if blocked:
            logger.warning("egress blocked: %s", blocked)
            raise RuntimeError(blocked)
        sent_prompt = gated_messages[0].get("content", "") if gated_messages else prompt
        sent_system = gated_system
        # Explicit redaction is already applied by _apply_privacy when enabled;
        # keep the direct redact import as documentation of the invariant that
        # image-adjacent text never leaves unredacted (no-op if already clean).
        _ = redact

        # Image-side gate: pixels carry identifiers no redactor can strip.
        if self.hosted:
            if settings.privacy.local_only:
                msg = (
                    "privacy.local_only is set: refusing to send image data "
                    "to a hosted model"
                )
                logger.warning("egress blocked: %s", msg)
                raise RuntimeError(msg)
            if not settings.privacy.allow_image_egress:
                msg = (
                    "privacy.allow_image_egress is off: refusing to send image "
                    "data to a hosted model"
                )
                logger.warning("egress blocked: %s", msg)
                raise RuntimeError(msg)

        _log_egress(
            [{"role": "user", "content": prompt}],
            system,
            [{"role": "user", "content": sent_prompt}],
            sent_system,
            purpose="anthropic vision",
            extra_characters=len(payload_b64),
        )
        response = self._sdk().messages.create(
            model=self.model,
            max_tokens=max_tokens or self.max_tokens,
            system=sent_system or None,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": payload_b64,
                            },
                        },
                        {"type": "text", "text": sent_prompt},
                    ],
                }
            ],
        )
        return "".join(block.text for block in response.content if block.type == "text")

    @property
    def available(self) -> bool:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def complete(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        max_tokens: int | None = None,
    ) -> LLMResponse:
        original_messages = list(messages)
        original_system = system
        messages, system, blocked = _apply_privacy(self, messages, system)
        if blocked:
            logger.warning("egress blocked: %s", blocked)
            return LLMResponse(model=self.model, error=blocked)
        try:
            _log_egress(
                original_messages,
                original_system,
                messages,
                system,
                purpose="anthropic completion",
            )
            kwargs: dict[str, Any] = {
                "model": self.model,
                "max_tokens": max_tokens or self.max_tokens,
                "messages": messages,
            }
            if system:
                kwargs["system"] = system
            response = self._sdk().messages.create(**kwargs)
            if response.stop_reason == "refusal":
                return LLMResponse(model=self.model, raw=response, error="refusal")
            text = "".join(b.text for b in response.content if b.type == "text")
            usage = {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            }
            return LLMResponse(text=text, model=self.model, usage=usage, raw=response)
        except Exception as exc:
            logger.warning("Anthropic completion failed: %s", exc)
            return LLMResponse(model=self.model, error=str(exc))


# ---------------------------------------------------------------------------
# Ollama — local models over the native /api/chat endpoint (httpx)
# ---------------------------------------------------------------------------


class OllamaClient(LLMClient):
    """Local inference. ``hosted`` stays False: nothing leaves the machine."""

    name = "ollama"

    def __init__(self, model: str | None = None, base_url: str | None = None) -> None:
        from hygeia.config import settings

        self.model = model or settings.llm.ollama_model
        self.base_url = (base_url or settings.llm.ollama_base_url).rstrip("/")
        self._reachable: bool | None = None

    @property
    def available(self) -> bool:
        if self._reachable is None:
            import httpx

            try:
                httpx.get(f"{self.base_url}/api/tags", timeout=1.0)
                self._reachable = True
            except Exception as exc:
                logger.debug("ollama not reachable at %s: %s", self.base_url, exc)
                self._reachable = False
        return self._reachable

    def complete(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        max_tokens: int | None = None,
    ) -> LLMResponse:
        import httpx

        from hygeia.config import settings

        msgs = ([{"role": "system", "content": system}] if system else []) + messages
        options: dict[str, Any] = {}
        if max_tokens:
            options["num_predict"] = max_tokens
        if settings.llm.temperature is not None:
            options["temperature"] = settings.llm.temperature
        try:
            response = httpx.post(
                f"{self.base_url}/api/chat",
                json={"model": self.model, "messages": msgs, "stream": False, "options": options},
                timeout=300.0,
            )
            response.raise_for_status()
            data = response.json()
            return LLMResponse(
                text=data.get("message", {}).get("content", ""),
                model=self.model,
                raw=data,
            )
        except Exception as exc:
            logger.warning("Ollama completion failed: %s", exc)
            return LLMResponse(model=self.model, error=str(exc))


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


@lru_cache(maxsize=32)
def _cached_client(
    tier: Tier,
    provider: str,
    local_only: bool,
    model: str,
    ollama_model: str,
    ollama_base_url: str,
    has_anthropic_key: bool,
) -> LLMClient:
    """Cached constructor — the cache key includes privacy-relevant settings.

    ``provider``/``local_only`` (plus the resolved model names and whether an
    Anthropic key is visible) are part of the key so flipping
    ``privacy.local_only`` — or swapping providers in tests — can never reuse
    a client built under the old policy.
    """
    if provider == "none":
        return NullClient()
    if provider == "ollama":
        return OllamaClient(model=ollama_model, base_url=ollama_base_url)
    if provider == "anthropic":
        # An explicit provider still loses to an explicit privacy setting.
        if local_only:
            logger.warning("privacy.local_only is set — falling back to the null client")
            return NullClient()
        return AnthropicClient(model=model)
    # auto: Anthropic only when credentials are explicitly visible, so a bare
    # offline checkout never fires network calls by surprise.
    if not local_only and has_anthropic_key:
        client = AnthropicClient(model=model)
        if client.available:
            return client
    return NullClient()


def get_client(tier: Tier = "default") -> LLMClient:
    """Return the configured client for a tier (cached per process).

    The cache is keyed by ``(tier, provider, local_only, ...)`` — see
    :func:`_cached_client`. Call :func:`reset_client_cache` (or the
    ``get_client.cache_clear`` alias kept for older tests) after mutating
    settings in-process.
    """
    from hygeia.config import settings

    cfg = settings.llm
    model = {"default": cfg.model, "fast": cfg.fast_model, "strong": cfg.strong_model}[tier]
    provider = cfg.provider.lower()
    local_only = bool(settings.privacy.local_only)
    return _cached_client(
        tier,
        provider,
        local_only,
        model,
        cfg.ollama_model,
        cfg.ollama_base_url,
        bool(settings.resolved_anthropic_key()),
    )


def reset_client_cache() -> None:
    """Drop all cached clients — call after changing LLM/privacy settings."""
    _cached_client.cache_clear()


# Backwards compatibility: the test-suite (conftest.py) calls
# ``get_client.cache_clear()`` directly.
get_client.cache_clear = _cached_client.cache_clear  # type: ignore[attr-defined]
