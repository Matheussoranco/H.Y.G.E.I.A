"""The cognitive cycle end to end, plus the chat session and privacy gate."""

from __future__ import annotations

import pytest

from hygeia.chat import ChatSession
from hygeia.core.graph import build_graph, run_cycle
from hygeia.core.records import Observation
from hygeia.core.state import make_initial_state


def test_initial_state_is_fully_populated():
    state = make_initial_state("q", "ask")
    for key in ("messages", "question", "mode", "phase", "errors", "observations"):
        assert key in state


def test_ask_cycle_answers_from_the_vault(vault, series):
    vault.add_observations(series("resting_heart_rate", [58] * 20, unit="bpm"))
    state = run_cycle("what is my resting heart rate?", mode="ask", vault=vault)
    assert state["answer_expert"] == "vitals"
    assert "58" in state["answer"]
    assert state["triage"].level == "none"


def test_triage_stops_the_cycle_in_every_mode(vault, fake_client):
    """An emergency must not be buried under analysis or sent to a model."""
    vault.add_observation(Observation(metric="spo2", value=84.0, unit="%", source="test"))
    client = fake_client("this model must not be called")

    for mode in ("ask", "briefing", "shop"):
        state = run_cycle("how are my numbers?", mode=mode, vault=vault, client=client)
        assert state["triage"].blocking() is True
        assert state["phase"] == "triaged"
        assert state.get("basket") is None
        # The escalation block is the complete answer, not a postscript.
        head = state["answer"][:400].lower()
        assert "emergency" in head or "now" in head
    assert client.calls == []


def test_vault_orders_mixed_timezone_observations_chronologically(vault):
    from hygeia.core.records import parse_ts

    vault.add_observation(
        Observation(metric="weight", value=1, ts=parse_ts("2026-01-01T23:00:00-05:00"), source="x")
    )
    vault.add_observation(
        Observation(metric="weight", value=2, ts=parse_ts("2026-01-02T00:30:00+00:00"), source="x")
    )
    assert vault.latest("weight").value == 1


def test_briefing_cycle_produces_a_briefing(vault, series):
    vault.add_observations(series("steps", [8000] * 14, unit="count"))
    state = run_cycle("", mode="briefing", vault=vault)
    assert state["briefing"] is not None
    assert state["answer"].startswith("# Today")


def test_review_cycle_produces_a_weekly_briefing(vault, series):
    vault.add_observations(series("steps", [8000] * 14, unit="count"))
    state = run_cycle("", mode="review", vault=vault)
    assert state["briefing"].period == "week"


def test_shop_cycle_produces_a_basket(vault):
    state = run_cycle("", mode="shop", vault=vault)
    assert state["basket"] is not None
    assert state["basket"].approved is False


def test_unknown_mode_raises():
    with pytest.raises(ValueError, match="unknown mode"):
        run_cycle("q", mode="nonsense")


def test_cycle_records_an_outcome_for_the_meta_learner(vault, series):
    from hygeia.meta import get_meta_learner

    vault.add_observations(series("steps", [8000] * 10, unit="count"))
    run_cycle("what are my steps?", mode="ask", vault=vault)
    assert get_meta_learner().stats()["total"] >= 1


def test_build_graph_returns_none_without_langgraph():
    """The sequential pipeline is authoritative; langgraph is optional."""
    graph = build_graph()
    assert graph is None or hasattr(graph, "invoke")


# ── Chat ───────────────────────────────────────────────────────────────────


def test_chat_session_answers_and_keeps_history(vault, series):
    vault.add_observations(series("steps", [8000] * 14, unit="count"))
    session = ChatSession(vault=vault)
    reply = session.send("how are my steps?")
    assert reply.strip()
    assert len(session.history) == 2


def test_chat_disclaims_on_the_first_turn(vault):
    session = ChatSession(vault=vault)
    assert "not medical advice" in session.send("how am I doing?")


def test_chat_triages_on_every_turn_not_just_the_first(vault):
    """People disclose the serious thing three messages in."""
    session = ChatSession(vault=vault)
    session.send("how did I sleep?")
    session.send("what about my steps?")
    reply = session.send("also I have crushing chest pain")
    assert "emergency" in reply.lower() or "now" in reply.lower()


def test_chat_handles_empty_input(vault):
    assert ChatSession(vault=vault).send("   ").strip()


def test_chat_history_is_bounded(vault):
    session = ChatSession(vault=vault)
    for _ in range(15):
        session.send("how am I doing?")
    assert len(session.history) <= 20


def test_chat_reset(vault):
    session = ChatSession(vault=vault)
    session.send("hello")
    session.reset()
    assert session.history == []


# ── Privacy gate ───────────────────────────────────────────────────────────


def test_local_only_blocks_the_hosted_client(monkeypatch):
    from hygeia.config import settings
    from hygeia.llm.client import AnthropicClient, get_client

    monkeypatch.setattr(settings.privacy, "local_only", True)
    monkeypatch.setattr(settings.llm, "provider", "anthropic")
    get_client.cache_clear()
    assert get_client().name == "null"

    # Even a directly constructed hosted client refuses to send.
    response = AnthropicClient().complete([{"role": "user", "content": "hi"}])
    assert "local_only" in response.error


def test_hosted_prompts_are_redacted_before_sending(monkeypatch):
    """The redaction must happen inside the client, not at each call site."""
    from hygeia.config import settings
    from hygeia.llm.client import AnthropicClient, _apply_privacy

    monkeypatch.setattr(settings.privacy, "local_only", False)
    monkeypatch.setattr(settings.privacy, "redact_before_egress", True)

    messages = [{"role": "user", "content": "Patient: Maria Silva\nMRN: 4429183"}]
    cleaned, _system, blocked = _apply_privacy(AnthropicClient(), messages, "")
    assert blocked == ""
    assert "Maria Silva" not in cleaned[0]["content"]
    assert "4429183" not in cleaned[0]["content"]


def test_local_client_is_not_redacted(monkeypatch):
    """Nothing leaves the machine, so there is nothing to strip."""
    from hygeia.llm.client import OllamaClient, _apply_privacy

    messages = [{"role": "user", "content": "Patient: Maria Silva"}]
    cleaned, _system, blocked = _apply_privacy(OllamaClient(), messages, "")
    assert blocked == ""
    assert cleaned[0]["content"] == "Patient: Maria Silva"


def test_image_egress_is_off_by_default(tmp_path, monkeypatch):
    from hygeia.config import settings
    from hygeia.vision.ocr import describe_image

    monkeypatch.setattr(settings.privacy, "local_only", False)
    assert settings.privacy.allow_image_egress is False

    photo = tmp_path / "lab.jpg"
    photo.write_bytes(b"fake")
    assert describe_image(photo, "read this") == ""


def test_image_egress_redacts_text_and_is_audited(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from hygeia.config import settings
    from hygeia.llm.client import AnthropicClient
    from hygeia.memory import Journal
    from hygeia.vision.ocr import describe_image

    class FakeVisionClient(AnthropicClient):
        @property
        def available(self):
            return True

        def _sdk(self):
            return SimpleNamespace(
                messages=SimpleNamespace(
                    create=lambda **kwargs: (
                        calls.append(kwargs),
                        SimpleNamespace(content=[SimpleNamespace(type="text", text="ok")]),
                    )[1]
                )
            )

    calls = []
    monkeypatch.setattr(settings.privacy, "local_only", False)
    monkeypatch.setattr(settings.privacy, "allow_image_egress", True)
    monkeypatch.setattr(settings.privacy, "redact_before_egress", True)
    photo = tmp_path / "lab.jpg"
    photo.write_bytes(b"fake")

    assert (
        describe_image(
            photo,
            "Patient: Maria Silva, MRN: 4429183",
            system="Name: Maria Silva",
            client=FakeVisionClient(),
        )
        == "ok"
    )
    sent = calls[0]
    assert "Maria Silva" not in sent["system"]
    assert "Maria Silva" not in sent["messages"][0]["content"][1]["text"]
    assert len(Journal().entries(kind="egress")) == 1
