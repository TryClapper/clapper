"""Never invented: the one checker for every new fact the AI writes (a how-to's notes, a
highlight label, a line, an answer, a rewritten section).

A :class:`Claim` is one fact in every form it takes (``surfaces``: the words on screen and the words spoken,
say), with the quotes it rests on (``cites``) and its label or key. It passes when every quote is really in
its source, each surface's words mostly come from its quotes and its label (:data:`OWN_WORDS`; plain
connecting words don't count), and its numbers and names appear in a quote or the label verbatim
(:func:`verbatim_tokens`). Standard library only: the open core uses it as Clapper does.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

OWN_WORDS: Final = 0.67
"""a surface's words that must come from its quotes and its label (the rest: plain connecting words)"""
MIN_QUOTE: Final = 3
"""a quote shorter than this (normalised) proves nothing"""

_WORD = re.compile(r"[a-z0-9][a-z0-9'%-]*")
_NUM = re.compile(r"\d[\d.,:%]*")
_SENTENCE = re.compile(r"(?<=[.!?:])\s+|\n+")
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9'&.-]*")
GLUE: Final = frozenset(
    """a an and are as at be but by can for from has have if in into is it its it's not no of on or so that
    the their them they this to too was with you your only also just any each who what when where which will
    may one two get gets got give gives use uses used do does don't can't cannot isn't won't here there
    people person someone they'll you'll""".split()  # noqa: SIM905
)


@dataclass(frozen=True)
class SpanRef:
    """A quote from a source: ``source`` is its id (``pack:s03/t2``, ``guide:g3#p12``, ``page:4/c2``)."""

    source: str
    quote: str


@dataclass(frozen=True)
class Source:
    id: str
    kind: Literal["pack", "guide", "page", "transcript"]
    text: str


@dataclass(frozen=True)
class Claim:
    surfaces: tuple[str, ...]
    """every form the fact takes, each checked against the same cites (on-screen text, the spoken say)"""
    cites: tuple[SpanRef, ...]
    label: str = ""
    """its key or label: its words are allowed too"""


@dataclass
class GroundingResult:
    kept: list[Claim] = field(default_factory=list)
    dropped: list[tuple[Claim, str]] = field(default_factory=list)
    """each with why, in plain words"""

    @property
    def ok(self) -> bool:
        return not self.dropped


def norm(s: str) -> str:
    """Lowercase plain text: markdown marks (``**``, ``_``, backticks, table bars) and spacing don't count."""
    s = re.sub(r"[*_`|#>]", " ", s.lower().replace("’", "'"))
    return " ".join(s.split())


def _stem(w: str) -> str:
    """A light stem: "included", "including", "includes" and "include" are one word."""
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf) and not w.endswith("ss"):
            return w[: -len(suf)].rstrip("e")
    return w.rstrip("e") if len(w) > 3 else w  # "role" and "roles" alike


def words(s: str) -> set[str]:
    """Its content words, stemmed (connecting words left out)."""
    out = set()
    for w in _WORD.findall(norm(s)):
        w = w.strip("'-")
        if w and w not in GLUE:
            out.add(_stem(w))
    return out


def verbatim_tokens(s: str) -> list[str]:
    """What must appear verbatim in a quote or the label: its numbers ("98%", "1,200", "3:30") and its names
    (a capitalised word that doesn't start a sentence: "Stripe", "Acme")."""
    nums = [n.rstrip(".,:") for n in _NUM.findall(s)]
    names = []
    for sentence in _SENTENCE.split(s.strip()):
        toks = _TOKEN.findall(sentence)
        names += [t.rstrip(".") for t in toks[1:] if t[0].isupper() and len(t) > 1]
    return [t for t in [*nums, *names] if t]


def _within(tok: str, text: str) -> bool:
    """A number or name is in ``text`` verbatim; a plural name also when its singular is ("Owners" vs
    "Owner: …")."""
    t = norm(tok)
    return t in text or (tok[0].isalpha() and t.endswith("s") and t[:-1] in text)


def why_not(claim: Claim, sources: Mapping[str, Source]) -> str:
    """Why ``claim`` can't be shown ("" when it can)."""
    if not claim.cites:
        return "it cites nothing"
    quotes = []
    for c in claim.cites:
        src = sources.get(c.source)
        if src is None or not src.text.strip():
            return f"no source {c.source!r} to quote"
        q = norm(c.quote)
        if len(q) < MIN_QUOTE or q not in norm(src.text):
            return f"its quote isn't in {c.source}"
        quotes.append(q)
    within = " ".join([*quotes, norm(claim.label)])
    for s in claim.surfaces:
        for tok in verbatim_tokens(s):
            if not _within(tok, within):
                what = "number" if tok[0].isdigit() else "name"
                return f"its {what} {tok} isn't in its quote"
    allowed = set().union(*(words(c.quote) for c in claim.cites)) | words(claim.label)
    for k, s in enumerate(claim.surfaces):
        ws = words(s)
        if not ws:
            continue
        own = len(ws & allowed) / len(ws)
        if own < OWN_WORDS:
            what = "text" if k == 0 else "voice" if k == 1 else f"form {k + 1}"
            return f"its {what} says more than its quote ({', '.join(sorted(ws - allowed)[:4])})"
    return ""


def answer_why_not(text: str, cites: Sequence[SpanRef], sources: Mapping[str, Source]) -> str:
    """Why an answer in plain words can't be shown ("" when it can): what it quotes is really there (in the
    source it names, else anywhere), and its numbers and names are in a quote or a source. Unlike a claim,
    its wording is its own (an answer summarises; on-screen copy and notes keep to their quotes)."""
    every = norm(" ".join(s.text for s in sources.values()))
    quoted = []
    for c in cites:
        src = sources.get(c.source)
        q = norm(c.quote)
        if len(q) < MIN_QUOTE:
            continue
        if q not in (norm(src.text) if src is not None else every) and q not in every:
            return f"its quote {c.quote[:40]!r} isn't in what was made or the documents"
        quoted.append(q)
    within = " ".join([*quoted, every])
    for tok in verbatim_tokens(text):
        if not _within(tok, within):
            what = "number" if tok[0].isdigit() else "name"
            return f"its {what} {tok} isn't in what was made or the documents"
    return ""


def check(claims: Sequence[Claim], sources: Mapping[str, Source]) -> GroundingResult:
    """Which claims can be shown, and why the others can't."""
    out = GroundingResult()
    for c in claims:
        why = why_not(c, sources)
        if why:
            out.dropped.append((c, why))
        else:
            out.kept.append(c)
    return out
