"""Conversational session — chat with your own health record.

Keeps a rolling message history and routes each turn through the cognitive
cycle, so every reply is grounded in the vault rather than in the conversation
alone. Triage runs on every single turn, not just the first: people disclose
the serious thing three messages in, after warming up with something small.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from hygeia.core.graph import run_cycle
from hygeia.safety.constitution import with_disclaimer

logger = logging.getLogger(__name__)

MAX_HISTORY = 20
"""Turns kept in memory. The vault is the long-term store, not the transcript."""


@dataclass
class ChatSession:
    """A running conversation about one person's health data."""

    client: Any = None
    vault: Any = None
    history: list[dict[str, str]] = field(default_factory=list)
    disclaim_every_turn: bool = False
    """Off by default: a disclaimer on all 40 replies stops being read."""

    _turns: int = 0

    def send(self, message: str) -> str:
        """Take one user turn and return the reply."""
        text = (message or "").strip()
        if not text:
            return "Say something and I will look it up in your data."

        self.history.append({"role": "user", "content": text})
        self._turns += 1

        state = run_cycle(text, mode="ask", client=self.client, vault=self.vault)
        reply = state.get("answer", "") or "I could not find anything relevant in your data."

        triage = state.get("triage")
        escalated = triage is not None and triage.blocking()

        # Disclaim on the first turn, on any escalation, and periodically —
        # enough to be honest, rarely enough to still register.
        if escalated or self._turns == 1 or self.disclaim_every_turn or self._turns % 10 == 0:
            reply = with_disclaimer(reply)

        self.history.append({"role": "assistant", "content": reply})
        if len(self.history) > MAX_HISTORY:
            self.history = self.history[-MAX_HISTORY:]
        return reply

    def reset(self) -> None:
        self.history.clear()
        self._turns = 0

    def transcript(self) -> str:
        """The conversation so far, as markdown."""
        lines = []
        for turn in self.history:
            who = "You" if turn["role"] == "user" else "HYGEIA"
            lines.append(f"**{who}:** {turn['content']}")
        return "\n\n".join(lines)
