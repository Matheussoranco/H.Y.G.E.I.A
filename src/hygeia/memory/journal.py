"""The health journal — an append-only log of notes, events and provenance.

Deliberately boring: plain JSON, keyword search, no embeddings. The journal is
the record of what HYGEIA did and why (what was imported, what was flagged,
what left the machine), so it must stay readable by a human with a text editor
and survive any version of this package.

It is also the egress log. When ``privacy.log_egress`` is on, every outbound
prompt is recorded here by size and purpose — never by content, because a log
of everything you sent to a model is a second copy of your health record.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from hygeia.core.records import new_id, utc_now

logger = logging.getLogger(__name__)


def _lock_file(f) -> None:
    """Best-effort exclusive lock (fcntl on POSIX, msvcrt on Windows, nothing elsewhere)."""
    with contextlib.suppress(Exception):
        import fcntl

        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        return
    with contextlib.suppress(Exception):
        import msvcrt

        f.seek(0, os.SEEK_END)
        size = max(f.tell(), 1)
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, size)


def _atomic_write(path: Path, text: str) -> None:
    """Write via tmp+rename so readers never see a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            _lock_file(f)
            f.write(text)
            f.flush()
            with contextlib.suppress(Exception):
                os.fsync(f.fileno())
        with contextlib.suppress(OSError):
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
        # rename preserves the tmp file's permissions at the destination on most
        # OSes, but guarantee 0600 on the final path (the journal holds the same
        # data as the vault).
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


class Journal:
    """Append-only entries: ``{id, ts, kind, content, tags, meta}``."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from hygeia.config import settings

            path = settings.data_dir() / "journal.json"
        self.path = Path(path)
        self._lock = threading.RLock()
        self._entries: list[dict[str, Any]] = []
        # journal.json holds health notes — same requirement as vault.db.
        with contextlib.suppress(OSError):
            if self.path.exists():
                os.chmod(self.path, 0o600)
        if self.path.exists():
            try:
                self._entries = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                # Never swallow a parse error silently: preserve the original as
                # .corrupt for forensics and restart empty.
                corrupt = self.path.with_name(self.path.name + ".corrupt")
                with contextlib.suppress(OSError):
                    os.replace(self.path, corrupt)
                logger.warning(
                    "Journal %s unreadable (%s); moved to %s and restarted empty.",
                    self.path,
                    exc,
                    corrupt,
                )
                self._entries = []

    def add(
        self,
        kind: str,
        content: str,
        tags: list[str] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append one entry and persist immediately."""
        entry = {
            "id": new_id("jrn"),
            "ts": utc_now().isoformat(timespec="seconds").replace("+00:00", "Z"),
            "kind": kind,
            "content": content,
            "tags": tags or [],
            "meta": meta or {},
        }
        self._entries.append(entry)
        with self._lock:
            snapshot = json.dumps(self._entries, ensure_ascii=False, indent=2)
            _atomic_write(self.path, snapshot)
        return entry

    def log_egress(self, purpose: str, characters: int, redactions: str = "") -> None:
        """Record that a prompt left the machine — metadata only, never content."""
        from hygeia.config import settings

        if not settings.privacy.log_egress:
            return
        self.add(
            "egress",
            f"{purpose}: {characters} characters sent to a hosted model",
            tags=["privacy"],
            meta={"characters": characters, "redactions": redactions},
        )

    def entries(self, kind: str | None = None) -> list[dict[str, Any]]:
        return [e for e in self._entries if kind is None or e.get("kind") == kind]

    def search(
        self,
        query: str = "",
        kind: str | None = None,
        tags: list[str] | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Keyword-scored search; an empty query ranks by recency alone."""
        wanted_tags = {t.casefold() for t in (tags or [])}
        terms = [t for t in query.casefold().split() if t]

        candidates = []
        for entry in self._entries:
            if kind is not None and entry.get("kind") != kind:
                continue
            entry_tags = {str(t).casefold() for t in entry.get("tags", [])}
            if wanted_tags and not wanted_tags <= entry_tags:
                continue
            haystack = entry.get("content", "").casefold() + " " + " ".join(entry_tags)
            score = sum(haystack.count(term) for term in terms)
            if terms and score == 0:
                continue
            candidates.append((score, entry.get("ts", ""), entry))

        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [entry for _, _, entry in candidates[:limit]]

    def save(self) -> Path:
        with self._lock:
            snapshot = json.dumps(self._entries, ensure_ascii=False, indent=2)
            _atomic_write(self.path, snapshot)
        return self.path
