"""The video styles a person can pick in setup, and the structure each one gives the story.

The problem-scene styles share one structure (an opening that shows the pain as that style's concrete thing,
the product, a callback that answers the opening, the end card). A story written before styles existed has no
style and keeps the old five beats.

The run's skill (``video/skill/launch-motion/SKILL.md`` › 1b, and the kit's ``STYLES.md``) describes the same
styles; keep the two in step.
"""


from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

AUTO: Final = "auto"
LEGACY: Final = "legacy"
"""A story from before styles: the five beats hook, problem, fix, payoff, logo."""


@dataclass(frozen=True)
class Part:
    id: str
    label: str
    share: float
    """its share of the video's length in a blank story"""
    required: bool = True
    hint: str = ""
    """what the part is, for the story writer and the person"""
    feature_hint: str = ""
    """what the part is in a video about one feature, when that differs (else ``hint``)"""


@dataclass(frozen=True)
class Style:
    id: str
    name: str
    blurb: str
    """one line for the picker"""
    fits: str
    """the products it fits, for the story writer"""
    parts: tuple[Part, ...]
    lengths: tuple[str, ...]
    rules: str = ""
    """the style's own rules for the story writer, beyond its parts' hints"""


def _problem_parts(callback: bool, opening: str, callback_hint: str) -> tuple[Part, ...]:
    return (
        Part("opening", "Opening", 0.26, hint=opening),
        Part(
            "product",
            "Product",
            0.46,
            hint="the product fixes it on one concrete example, then at scale (one or more scenes). Other "
            "features can show up inside that example wherever they really happen in it (the deal it set up "
            "gets its emails synced, the report counts it), so one example carries several features",
        ),
        Part("rest", "The rest", 0.0, required=False, hint=REST_HINT, feature_hint=REST_FEATURE_HINT),
        Part("callback", "Callback", 0.14, required=callback, hint=callback_hint),
        Part("end", "End", 0.14, hint="the logo and the call to action"),
    )


REST_HINT: Final = (
    "the product's other features or product lines that the main example didn't already show, one quick "
    "beat each (its name and one result, about 1.5 s each, each line naming it), ending on one line that "
    "they're all in one place in the product. In a 30-40 s video it comes in whenever the site offers more "
    "than the main feature; leave it out only when the product does one thing or the main example already "
    "showed them all. How the middle splits between the main feature and the rest is the story's call: "
    "more of one, less of the other, no fixed seconds"
)
REST_FEATURE_HINT: Final = "leave this part out: a video about one feature never tours the others"


CRAFT: Final[dict[str, str]] = {}
"""The paid story writer's own notes: ``pain`` (every length), ``short`` (30-40 s problem videos) and each
style's rules by id. The free edition's writer gets its own from Clapper (``oss-skill/story.md``)."""



ALL_LENGTHS: Final = ("short", "medium", "long")
MIN_SECONDS: Final = {"short": 30, "medium": 60, "long": 90}
"""the shortest video each length makes (story.LENGTHS has the ranges)"""

STYLES: Final[dict[str, Style]] = {
    s.id: s
    for s in (
        Style(
            "pile",
            "Pile",
            "Separate failures pile up on the customer, each with its cost.",
            "products that catch or prevent failures: QA, monitoring, security, compliance",
            _problem_parts(
                False,
                "attention, then the failures land one by one as cards, each with its cost, and a punch line",
                "optional: the same failure cards come back, caught by the product",
            ),
            ALL_LENGTHS,
            rules=CRAFT.get("pile", ""),
        ),
        Style(
            "tangle",
            "Tangle",
            "Many connected parts; a failure starts in one and travels to a person.",
            "dev tools, infrastructure, testing platforms, integration-heavy products",
            _problem_parts(
                True,
                "the system's parts, wired together in a tangle; one part fails and the failure travels to a "
                "person, with its cost, and a punch line",
                "the same parts come back: the product drops in as the hub and the tangle becomes clean "
                "spokes",
            ),
            ALL_LENGTHS,
        ),
        Style(
            "tangle-of-thoughts",
            "Dilemma",
            "A hard decision with many considerations; a quick answer misses them.",
            "thinking, research and decision products, AI assistants, planning tools",
            _problem_parts(
                True,
                "a hard question surrounded by a tangle of considerations; a quick generic answer misses "
                "them and leads to a bad decision, and a punch line",
                "the same question and thoughts come back: the tangle lets go, the thoughts line up and run "
                "into one decision",
            ),
            ALL_LENGTHS,
        ),
    )
}

PROBLEM_PARTS: Final = STYLES["tangle"].parts
"""The parts of a story when the run picks the style (Hook, problem, fix with a story the person writes)."""

LEGACY_PARTS: Final = (
    Part("hook", "Hook", 0.12),
    Part("problem", "The problem", 0.22),
    Part("fix", "The fix", 0.34),
    Part("payoff", "Payoff", 0.17),
    Part("logo", "Logo", 0.15),
)

CHOICES: Final = (AUTO, *STYLES)
"""Every style a story can be in (the writer's pick is recorded as the problem style it chose)."""

WHOLE_VIDEO: tuple[str, ...] = ()
"""Formats that shape the whole video (not a problem scene the writer picks for "Hook, problem, fix")."""

SCENES_AT_LEAST: dict[tuple[str | None, str], int] = {}
"""A part a blank story splits into at least this many scenes (by style and part; else one, or two for a
"feature" part)."""

SCENE_COUNTS: dict[str, dict[str, str]] = {}
"""How many scenes the writer is asked for in a style whose parts need more than the usual count (a Day
video has a scene per moment), by length."""

PROBLEM_STYLES: Final = tuple(k for k in STYLES if k not in WHOLE_VIDEO)
"""What the writer picks from for "Hook, problem, fix"."""

OFFERED: tuple[str, ...] = (AUTO, *PROBLEM_STYLES)
"""What a person picks from, in the picker's order: every style, then Auto."""


def choices_for(edition: str) -> tuple[str, ...]:
    """The styles a story can be in for ``edition``: the free edition has Pile, Tangle and Dilemma (picked
    at random); the paid app has every style."""
    from launchframe_video.edition import FREE_STYLES

    return FREE_STYLES if edition == "free" else CHOICES


AUTO_NAME: Final = "Hook, problem, fix"
"""an ``auto`` story's name in messages (its problem style still to pick)"""
AUTO_PICK: Final = "Auto"
"""the picker's option for ``auto``"""
AUTO_BLURB: Final = (
    "Grabs attention with the pain your product removes, shows the fix, ends on your logo. "
    "We pick the style that tells your product's story best."
)

TAGS: Final = {
    "pile": "Stacked failures",
    "tangle": "Connected failures",
    "tangle-of-thoughts": "Hard decisions",
    AUTO: "We choose",
}
"""Two words about each style, beside its name in the picker."""





def known(style: str | None) -> bool:
    """A style a story can be in: a launch style or Auto."""
    return style in CHOICES


def min_seconds(style: str | None) -> int:
    """The shortest video the style makes (30, or 60 for a style whose shortest length is medium)."""
    return MIN_SECONDS[lengths_for(style)[0]]


SHORT_PROBLEM_SHARES: Final = {"opening": 0.18, "product": 0.48, "rest": 0.20, "end": 0.14}
"""A short (30-40 s) problem-style video: the hook and problem in about 6-7 s (the user's call, 2026-11-22:
9 s of problem in a 30 s video left the features rushed), the main feature as the hero, then the rest of
the product one quick beat each, ending on "all in one place" (the user's call, 2026-11-25: the Pipeline
CRM video spent 19 s on one feature and left its other product lines to an unspoken line on the end card).
A short video has no callback: its seconds go to the rest. Medium and long keep the standard split (their
tour of other products is in the skill)."""


def parts_for(style: str | None, length: str | None = None) -> tuple[Part, ...]:
    """The parts a story in ``style`` is made of (``None`` or ``legacy``: the old five beats; ``auto``: the
    problem-scene parts, the run picking which problem style). With ``length`` "short", a problem style
    keeps its opening brief, tours the rest of the product and has no callback
    (:data:`SHORT_PROBLEM_SHARES`); a longer one has no "rest" part (its tour is in the skill). Without a
    length: every part a story may use."""
    if style in STYLES:
        parts = STYLES[style].parts
    elif style == AUTO:
        parts = PROBLEM_PARTS
    else:
        return LEGACY_PARTS
    if length == "short" and (style == AUTO or style in PROBLEM_STYLES):
        parts = tuple(
            replace(p, share=SHORT_PROBLEM_SHARES[p.id]) for p in parts if p.id in SHORT_PROBLEM_SHARES
        )
    elif length is not None:
        parts = tuple(p for p in parts if p.id != "rest")
    return parts


def lengths_for(style: str | None) -> tuple[str, ...]:
    return STYLES[style].lengths if style in STYLES else ALL_LENGTHS


def name_of(style: str | None) -> str:
    if style in STYLES:
        return STYLES[style].name
    return AUTO_NAME if style == AUTO else ""


def structure_line(style: str | None) -> str:
    """The structure in one line: ``Opening → Product → Callback (optional) → End``."""
    return " → ".join(p.label + ("" if p.required else " (optional)") for p in parts_for(style))


NOT_FOR: Final[dict[str, str]] = {
    "pile": "a product whose pain is one thing going wrong, a choice, a daily routine or a patchwork of old"
    " tools, rather than several separate failures that each cost something",
    "tangle": "a product that isn't about connected systems or a failure spreading between them",
    "tangle-of-thoughts": "a product that doesn't help someone decide or think something through",
}
"""what each style is not for, so Auto doesn't take the broadest one by default"""


def auto_choices(length: str | None = None, kind: str = "product") -> tuple[str, ...]:
    """What Auto picks from: every style that makes ``length``."""
    whole = [k for k in WHOLE_VIDEO if length is None or length in STYLES[k].lengths]
    return (*PROBLEM_STYLES, *whole)


def writer_brief(
    style: str, length: str, kind: str = "product", *, recent: Sequence[str] = (), seed: str = ""
) -> str:
    """What the story writer is told about the style: the chosen one's parts, or (``auto``) the five
    problem-scene styles to pick from. In a video about one feature (``kind``) each part is that feature's
    (its ``feature_hint`` where the part's own hint is about the whole product)."""
    if style in STYLES:
        s = STYLES[style]
        feature = kind == "feature"
        lines = [f'The person chose the style "{s.name}" ({s.blurb}). The scenes follow its parts, in order:']
        if feature:
            lines[0] += " This is a video about ONE feature, so every part is that feature's:"
        lines += [
            f"- {p.id} ({p.label}{'' if p.required else ', optional'}): "
            + (p.feature_hint if feature and p.feature_hint else p.hint)
            for p in parts_for(s.id, length)
        ]
        if s.rules:
            lines += [
                f"\nThe {s.name} style's own rules (they win over any general rule they contradict):",
                s.rules,
            ]
        lines += ["", CRAFT["pain"]] if "pain" in CRAFT else []
        if length == "short" and s.id in PROBLEM_STYLES and "short" in CRAFT:
            lines += ["", CRAFT["short"]]
        return "\n".join(lines)
    # no style wins by being first: an order of its own for each product, the same each time it's asked
    picks = sorted(
        auto_choices(length, kind), key=lambda k: hashlib.sha256(f"{seed}/{k}".encode()).hexdigest()
    )
    lines = [
        "The person left the style to you. Research what the product does, who uses it and the pain it "
        "removes, then pick the one style below that tells this product's story best (the story decides the "
        "style, never the other way round), and send its id as style. The styles are in no order of "
        "preference: weigh each one's fit and what it is not for. Its parts give the scenes, in order."
    ]
    named = [STYLES[k].name for k in recent if k in STYLES]
    if named:
        lines.append(
            "So that this workspace's videos don't all look alike: its last videos were made as "
            f"{', '.join(named)} (the latest first). Don't pick {named[0]} again unless no other style fits "
            "this product; when two styles fit about as well, take the one it hasn't used lately."
        )
    for s in (STYLES[k] for k in picks):
        lines.append(
            f'\n"{s.id}": {s.name}. {s.blurb} Fits {s.fits}. Not for {NOT_FOR.get(s.id, "-")}. Parts:'
        )
        lines += [
            f"- {p.id} ({p.label}{'' if p.required else ', optional'}): "
            + (p.feature_hint if kind == "feature" and p.feature_hint else p.hint)
            for p in parts_for(s.id, length)
        ]
    ruled = [STYLES[k] for k in picks if STYLES[k].rules]
    if ruled:
        lines.append(
            "\nEach style's own rules. Only the one you pick applies; they say nothing about which to pick."
        )
        lines += [f"\n{s.name}'s rules: {s.rules}" for s in ruled]
    lines += ["", CRAFT["pain"]] if "pain" in CRAFT else []
    if length == "short" and "short" in CRAFT:
        whole = [STYLES[k].name for k in picks if k not in PROBLEM_STYLES]
        others = f" (not {', '.join(whole)}, which keep their own parts)" if whole else ""
        lines += ["", f"If you pick a hook, problem, fix style{others}:"]
        lines += [CRAFT["short"]]
    return "\n".join(lines)
