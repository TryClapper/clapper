"""The guide: every document the person attached, at any step, in order, with where it came from. The
host keeps it per chat and writes it here as ``guide.json`` beside the chat's ``guide.txt``; a running
explore reads it between steps with :meth:`FileGuide.spans` ``after`` the last entry it saw, so a document
attached mid-run is announced once and used from then on. Standard library only.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from .grounding import Source

GUIDE_JSON: Final = "guide.json"
PARA_CHARS: Final = 1200
"""a span is at most this long (a longer paragraph is split at sentence ends)"""


@dataclass(frozen=True)
class GuideEntry:
    id: str
    """stable, in added order: "g1", "g2", … (never reused)"""
    file_id: str
    name: str
    added_at: str
    """ISO 8601, UTC"""
    message_id: int | None
    stage: str
    """when it came: ``before_story``, ``writing``, ``made``, ``exploring@step5``, …"""
    chars: int


@dataclass(frozen=True)
class GuideDoc:
    entry: GuideEntry
    text: str


def entry_number(entry_id: str) -> int:
    m = re.fullmatch(r"g(\d+)", entry_id)
    return int(m.group(1)) if m else 0


def paragraphs(text: str) -> list[str]:
    """The document's paragraphs (blank lines between), each at most :data:`PARA_CHARS` (split at sentence
    ends, else hard)."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        p = " ".join(para.split())
        while len(p) > PARA_CHARS:
            cut = max(
                p.rfind(". ", 0, PARA_CHARS), p.rfind("? ", 0, PARA_CHARS), p.rfind("! ", 0, PARA_CHARS)
            )
            cut = cut + 1 if cut > PARA_CHARS // 3 else PARA_CHARS
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out


def spans_of(docs: list[GuideDoc], budget_chars: int, after: str | None = None) -> list[Source]:
    """Quoted chunks with ids ``g3#p12`` (entry and paragraph, from 1): the newest documents first, each in
    its own order, until the budget is spent; ``after`` an entry id: only the entries added after it."""
    floor = entry_number(after) if after else 0
    picked = [d for d in docs if entry_number(d.entry.id) > floor]
    picked.sort(key=lambda d: entry_number(d.entry.id), reverse=True)
    out: list[Source] = []
    left = budget_chars
    for d in picked:
        for k, p in enumerate(paragraphs(d.text), 1):
            if len(p) > left:
                return out
            out.append(Source(id=f"guide:{d.entry.id}#p{k}", kind="guide", text=p))
            left -= len(p)
    return out


def text_of(docs: list[GuideDoc]) -> str:
    """Every document, in added order: what ``guide.txt`` holds."""
    return "\n\n".join(f"# {d.entry.name}\n\n{d.text.strip()}" for d in docs if d.text.strip())


class FileGuide:
    """The guide as written beside the chat (``guide.json``: ``{"entries": [{...entry, "text"}]}``)."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / GUIDE_JSON

    def docs(self) -> list[GuideDoc]:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        out = []
        for e in raw.get("entries") or [] if isinstance(raw, dict) else []:
            if not isinstance(e, dict):
                continue
            text = str(e.pop("text", "") or "")
            try:
                out.append(GuideDoc(GuideEntry(**{k: e[k] for k in GuideEntry.__dataclass_fields__}), text))
            except (KeyError, TypeError):
                continue
        out.sort(key=lambda d: entry_number(d.entry.id))
        return out

    def entries(self, after: str | None = None) -> list[GuideEntry]:
        floor = entry_number(after) if after else 0
        return [d.entry for d in self.docs() if entry_number(d.entry.id) > floor]

    def spans(self, budget_chars: int, after: str | None = None) -> list[Source]:
        return spans_of(self.docs(), budget_chars, after)

    def text(self) -> str:
        return text_of(self.docs())

    def write(self, docs: list[GuideDoc]) -> None:
        """Written whole (a temporary file moved into place: a reader never sees half of it)."""
        body: dict[str, Any] = {"entries": [{**asdict(d.entry), "text": d.text} for d in docs]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False))
        tmp.replace(self.path)
