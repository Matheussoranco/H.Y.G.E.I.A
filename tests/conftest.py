"""Shared fixtures — every test runs offline against an isolated vault.

Three guarantees the whole suite depends on: no test touches the developer's
real ``~/.hygeia`` vault, no test can reach the network, and no test can reach
a hosted model. A health project that leaked a developer's own data into a CI
log would be a serious failure, so these are autouse rather than opt-in.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

# Keep the test suite runnable directly from a source checkout as well as from
# an installed wheel. CI still installs the package, but this makes the local
# developer command deterministic and avoids a misleading collection failure.
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from hygeia.core.records import Observation  # noqa: E402
from hygeia.llm.client import LLMClient, LLMResponse  # noqa: E402


class FakeClient(LLMClient):
    """Deterministic LLM stand-in: replays canned responses, repeats the last."""

    name = "fake"
    hosted = False

    def __init__(self, *responses: str) -> None:
        self._responses = list(responses) or [""]
        self.calls: list[list[dict[str, str]]] = []

    @property
    def available(self) -> bool:
        return True

    def complete(self, messages, system="", max_tokens=None) -> LLMResponse:
        self.calls.append(list(messages))
        index = min(len(self.calls) - 1, len(self._responses) - 1)
        return LLMResponse(text=self._responses[index], model="fake")


@pytest.fixture()
def fake_client():
    return FakeClient


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path, monkeypatch):
    """Point ~/.hygeia at tmp_path, force offline, reset process singletons."""
    from hygeia.config import settings
    from hygeia.llm.client import get_client
    from hygeia.meta.learner import reset_meta_learner
    from hygeia.vault.store import reset_vault

    monkeypatch.setattr(settings, "home_dir", tmp_path / "hygeia-home")
    # Paths that resolve get_client() internally must never reach a real API.
    monkeypatch.setattr(settings.llm, "provider", "none")
    get_client.cache_clear()
    reset_vault()
    reset_meta_learner()
    yield
    reset_vault()
    reset_meta_learner()
    get_client.cache_clear()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Any real HTTP attempt is a test bug — fail loudly."""
    import httpx

    def _blocked(*args, **kwargs):
        raise RuntimeError("network access attempted during tests")

    monkeypatch.setattr(httpx, "get", _blocked)
    monkeypatch.setattr(httpx, "post", _blocked)
    yield


@pytest.fixture()
def vault():
    """A fresh, isolated vault."""
    from hygeia.vault.store import get_vault

    return get_vault()


def make_series(
    metric: str,
    values: list[float],
    unit: str = "",
    end: datetime | None = None,
    source: str = "test",
) -> list[Observation]:
    """One observation per day, ending today, oldest first."""
    end = end or datetime.now()
    start = end - timedelta(days=len(values) - 1)
    return [
        Observation(
            metric=metric,
            value=value,
            unit=unit,
            ts=start + timedelta(days=index),
            source=source,
        )
        for index, value in enumerate(values)
    ]


@pytest.fixture()
def series():
    return make_series
