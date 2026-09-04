"""The cognitive cycle — triage, load, understand, advise.

The sequential pipeline below is the authoritative implementation; when
langgraph is installed, :func:`build_graph` compiles the same node functions
into a StateGraph (checkpointing, streaming, LangGraph Studio) without changing
behaviour. Every node reads and returns ``HygeiaState`` deltas.

One structural rule: **triage is the entry node for every mode.** It is not a
step in the ask pipeline that other modes skip — a briefing that cheerfully
reports step counts while an SpO₂ of 84% sits in the same window is the exact
failure this ordering exists to prevent.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

from hygeia.core.state import APPEND_KEYS, HygeiaState, Mode, make_initial_state
from hygeia.llm.client import LLMClient, get_client

logger = logging.getLogger(__name__)


def _vault(vault: Any = None) -> Any:
    if vault is not None:
        return vault
    from hygeia.vault.store import get_vault

    return get_vault()


# ---------------------------------------------------------------------------
# Nodes (state → state delta)
# ---------------------------------------------------------------------------


def node_triage(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    """Screen the question and the recent measurements for red flags."""
    from hygeia.safety.triage import triage

    store = _vault(vault)
    recent = store.observations(since=datetime.now() - timedelta(days=2))
    result = triage(state.get("question", ""), recent)
    return {"triage": result, "phase": "triage"}


def node_load(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    """Load the observation window the rest of the cycle reasons over."""
    store = _vault(vault)
    days = state.get("window_days", 28)
    observations = store.observations(since=datetime.now() - timedelta(days=days))
    return {"observations": observations, "phase": "loaded"}


def node_ask(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    """Answer through the Mixture-of-Experts (triage already ran)."""
    from hygeia.experts import answer as moe_answer

    result = moe_answer(
        state.get("question", ""),
        client=client,
        vault=_vault(vault),
        screen=False,
    )
    return {
        "answer": result.answer,
        "answer_expert": result.expert,
        "phase": "answered",
        "messages": [{"role": "assistant", "content": result.answer}],
    }


def node_insights(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    from hygeia.coach.insights import build

    return {"insights": build(_vault(vault), limit=8), "phase": "insights"}


def node_recommend(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    from hygeia.coach.plan import build

    return {"recommendations": build(_vault(vault), limit=5), "phase": "recommend"}


def node_briefing(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    from hygeia.coach.briefing import daily, weekly

    store = _vault(vault)
    builder = weekly if state.get("mode") == "review" else daily
    briefing = builder(store, client=client)
    return {
        "briefing": briefing,
        "answer": briefing.markdown,
        "phase": "briefing",
    }


def node_shop(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    from hygeia.shopping.cart import build, markdown

    basket = build(vault=_vault(vault))
    return {"basket": basket, "answer": markdown(basket), "phase": "shop"}


def node_triage_stop(
    state: HygeiaState,
    client: LLMClient | None = None,
    vault: Any = None,
) -> dict[str, Any]:
    """Return only the escalation block when triage requires attention."""
    from hygeia.safety.triage import triage_markdown

    result = state.get("triage")
    return {
        "answer": triage_markdown(result) if result is not None else "",
        "phase": "triaged",
    }


# ---------------------------------------------------------------------------
# Sequential pipeline (authoritative)
# ---------------------------------------------------------------------------


def _merge(state: HygeiaState, delta: dict[str, Any]) -> None:
    """Apply a node delta using the state's append/replace semantics."""
    for key, value in delta.items():
        if key in APPEND_KEYS:
            state.setdefault(key, []).extend(value)  # type: ignore[typeddict-item]
        else:
            state[key] = value  # type: ignore[literal-required]


def _prepend_triage(state: HygeiaState) -> None:
    """Put the escalation block above whatever else the cycle produced."""
    from hygeia.safety.triage import triage_markdown

    result = state.get("triage")
    if result is None or not result.blocking():
        return
    block = triage_markdown(result)
    existing = state.get("answer", "")
    state["answer"] = f"{block}\n\n---\n\n{existing}" if existing else block


def run_cycle(
    question: str = "",
    mode: Mode | str = "ask",
    client: LLMClient | None = None,
    vault: Any = None,
    window_days: int = 28,
) -> HygeiaState:
    """Run one full cognitive cycle and return the final state."""
    client = client or get_client()
    store = _vault(vault)
    state = make_initial_state(question, mode, window_days)
    if question:
        state["messages"].append({"role": "user", "content": question})
    started = time.perf_counter()

    try:
        _merge(state, node_triage(state, client, store))

        if state["triage"] is not None and state["triage"].blocking():
            # Do not send an emergency question or the recent health window to
            # a model. The safe response is the escalation block itself.
            _merge(state, node_triage_stop(state, client, store))
        elif mode == "ask":
            _merge(state, node_ask(state, client, store))
        elif mode in {"briefing", "review"}:
            _merge(state, node_load(state, client, store))
            _merge(state, node_insights(state, client, store))
            _merge(state, node_recommend(state, client, store))
            _merge(state, node_briefing(state, client, store))
        elif mode == "shop":
            _merge(state, node_load(state, client, store))
            _merge(state, node_shop(state, client, store))
        else:
            raise ValueError(f"unknown mode '{mode}' (use ask | briefing | review | shop)")

        _prepend_triage(state)
    except ValueError:
        raise
    except Exception as exc:
        logger.exception("cycle failed")
        state.setdefault("errors", []).append(str(exc))

    _record_outcome(state, str(mode), time.perf_counter() - started)
    return state


def _record_outcome(state: HygeiaState, mode: str, duration_s: float) -> None:
    """Feed the MetaLearner and the journal; both are best-effort."""
    success = bool(state.get("answer")) and not state.get("errors")
    try:
        from hygeia.meta import get_meta_learner

        get_meta_learner().record(
            mode, f"cycle:{state.get('answer_expert') or mode}", success, duration_s
        )
    except Exception as exc:
        logger.debug("meta record failed: %s", exc)

    triage_result = state.get("triage")
    if triage_result is not None and triage_result.blocking():
        try:
            from hygeia.memory import Journal

            Journal().add(
                "triage",
                f"{triage_result.level}: {', '.join(triage_result.matched)}",
                tags=["safety"],
            )
        except Exception as exc:
            logger.debug("journal record failed: %s", exc)


# ---------------------------------------------------------------------------
# Optional LangGraph build
# ---------------------------------------------------------------------------


def build_graph(client: LLMClient | None = None, vault: Any = None):
    """Compile the same nodes into a LangGraph StateGraph; None if not installed."""
    try:
        from langgraph.graph import END, StateGraph
    except ImportError:
        return None

    client = client or get_client()
    store = _vault(vault)

    def wrap(fn):
        return lambda state: fn(state, client, store)

    graph = StateGraph(HygeiaState)
    graph.add_node("triage", wrap(node_triage))
    graph.add_node("load", wrap(node_load))
    graph.add_node("ask", wrap(node_ask))
    graph.add_node("insights", wrap(node_insights))
    graph.add_node("recommend", wrap(node_recommend))
    graph.add_node("briefing", wrap(node_briefing))
    graph.add_node("shop", wrap(node_shop))
    graph.add_node("triage_stop", wrap(node_triage_stop))

    graph.set_entry_point("triage")
    graph.add_conditional_edges(
        "triage",
        lambda state: (
            "triage_stop"
            if state.get("triage") is not None and state["triage"].blocking()
            else ("ask" if state.get("mode") == "ask" else "load")
        ),
        {"ask": "ask", "load": "load", "triage_stop": "triage_stop"},
    )
    graph.add_edge("triage_stop", END)
    graph.add_conditional_edges(
        "load",
        lambda state: "shop" if state.get("mode") == "shop" else "insights",
        {"shop": "shop", "insights": "insights"},
    )
    graph.add_edge("insights", "recommend")
    graph.add_edge("recommend", "briefing")
    graph.add_edge("briefing", END)
    graph.add_edge("ask", END)
    graph.add_edge("shop", END)
    return graph.compile()
