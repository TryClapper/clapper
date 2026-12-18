"""What the explore pass finds and the take replays.

A step names its target the way a person reads the page (role + accessible name, and which match it was),
so the take finds it again in a fresh page. Risky steps (send, invite, delete, pay…) are decided here in
code, never left to the model: the agent must get the person's yes first, and a "no" keeps the step as
shown-but-not-pressed.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

Action = Literal["click", "type", "select", "press", "goto", "scroll"]

RISKY = re.compile(
    r"\b(send|sends|resend|invite|delete|deletes|remove|trash|erase|wipe|destroy|purge|archive|leave|"
    r"deactivate|unsubscribe|revoke|reset|regenerate|rotate|pay|buy|purchase|checkout|check out|place order|"
    r"subscribe|upgrade|downgrade|transfer|charge|refund|approve|reject|decline|merge|deploy|release|publish|"
    r"unpublish|post|reply|forward|share|submit|confirm|yes|ok|okay|empty|block|ban|kick|permanently|"
    r"close account|cancel (subscription|plan|order|account|membership)|disconnect|uninstall|discard|"
    r"terminate|void|revert|roll ?back|execute|trigger|run (workflow|job|pipeline|automation|now)|"
    r"mark (as )?paid|clear (all|data|history|everything)|"
    r"accept (the )?(invite|invites|invitation|invitations|offer|request|quote|proposal)|"
    # other languages: delete, send, remove, cancel, confirm, pay, buy, order
    r"löschen|entfernen|senden|absenden|versenden|abschicken|bestätigen|bestellen|kaufen|zahlungspflichtig|"
    r"bezahlen|supprimer|envoyer|confirmer|valider|payer|acheter|commander|eliminar|borrar|enviar|"
    r"confirmar|pagar|comprar|excluir|apagar|cancelar|elimina|invia|conferma|cancella|rimuovi|paga|"
    r"acquista|verwijderen|verzenden|versturen|bevestigen|betalen|kopen)\b"
    r"|削除|送信|删除|刪除|发送|發送|傳送|购买|購入|支付|삭제|전송|보내기|결제|구매"
    r"|удалить|отправить|حذف|إرسال",
    re.IGNORECASE,
)
"""a press that could reach a real person or real money or data, anywhere in the element's name, in English
and the commonest other languages (2026-12-17 sweep: only names starting with a short English list were
caught, so "Confirm", "Yes, delete", "Move to trash", "Post", "Löschen" were pressed without asking; then
"Resend", "Absenden", "Jetzt kaufen", "Discard", "Run workflow", "Mark as paid", "삭제"…)"""
# "Invite someone" opens a form; "Invite" or "Send invitation" sends one. In a dialog or a form, the same
# words are the button that sends it ("Invite members" under the list of addresses), so there they ask.
NOT_RISKY = re.compile(
    r"^invite (an? |new )?(someone|people|members?|teammates?|colleagues?|your team|users?|team ?members?)$",
    re.IGNORECASE,
)
FIELDS = frozenset({"textbox", "searchbox", "combobox", "slider", "spinbutton", "listbox"})
"""roles typed or chosen in, never pressed: a click there sends or changes nothing. Every other role (button,
link, menuitem, option, tab, switch, gridcell…) can be clicked to do what its name says."""


def is_risky(name: str, role: str = "button", boxed: bool = False) -> bool:
    """True when pressing an element of this role with this name could reach a real person or real
    money/data: any role that can be pressed (not a field, :data:`FIELDS`), since an app's own "Delete
    project" can be an option, a menu item or a grid cell. A button with no name (an icon alone: often a
    trash can) counts: what it does can't be read (a nameless link is a logo or a menu icon: it only goes
    somewhere). ``boxed``: it sits in a dialog or a form, where "Invite members" sends the invitations."""
    if role in FIELDS:
        return False
    n = " ".join(name.split())
    if not n:
        return role == "button"
    return bool(RISKY.search(n)) and (boxed or not NOT_RISKY.match(n))


@dataclass(frozen=True)
class Element:
    ref: int
    role: str
    name: str
    value: str | None = None
    secret: bool = False
    boxed: bool = False
    """inside a dialog or a form (:func:`is_risky`)"""


def format_page(url: str, title: str, headings: list[str], elements: list[Element]) -> str:
    """The page as the agent reads it. Values of secret fields (passwords, codes) are never shown."""
    lines = [f"URL: {url}", f"Title: {title}"]
    if headings:
        lines.append("Headings: " + " › ".join(headings))
    lines.append("Elements:")
    for e in elements:
        line = f"[{e.ref}] {e.role} {e.name}".rstrip()
        if e.secret:
            line += " (secret)"
        elif e.value:
            line += f' = "{e.value}"'
        if is_risky(e.name, e.role, e.boxed):
            line += " (risky: asks the person first)"
        lines.append(line)
    return "\n".join(lines)


_REJECT = re.compile(r"reject|decline|necessary|essential|only required|deny|refuse", re.IGNORECASE)
_DISMISS = re.compile(r"^(got it|ok|okay|close|dismiss|understood)$", re.IGNORECASE)
_ACCEPT = re.compile(r"accept|allow|agree", re.IGNORECASE)


def banner_button(buttons: list[str]) -> str | None:
    """Which cookie-banner button to press before the take: the least tracking one that closes it."""
    for pattern in (_REJECT, _DISMISS, _ACCEPT):
        for b in buttons:
            if pattern.search(b.strip()):
                return b
    return None


@dataclass
class Step:
    n: int
    action: Action
    why: str
    url: str
    role: str = ""
    name: str = ""
    nth: int = 0  # which match of role + name, in page order
    value: str = ""
    risky: bool = False
    approved: bool = True  # False: shown (pointed at) in the video, never pressed
    still: str = ""  # picture after the step, relative to the run folder
    expect: str = ""
    """"done looks like": text the page shows once the step is done ("Pass rate (%)"), seen on the page by
    the explore pass when it was saved (else empty); the take waits for it as well as for the whole page"""


@dataclass
class Chapter:
    title: str
    steps: list[int]


@dataclass
class Steps:
    task: str
    app: str
    steps: list[Step] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    prep: list[str] = field(default_factory=list)  # banner buttons pressed before the take
    notes: str = ""

    def set_chapters(self, chapters: list[dict[str, object]]) -> None:
        """The agent's chapters, keeping only real step numbers, each once, and no empty chapter."""
        known = {s.n for s in self.steps}
        used: set[int] = set()
        self.chapters = []
        for c in chapters:
            raw = c.get("steps")
            keep: list[int] = []
            for item in raw if isinstance(raw, list) else []:
                if str(item).isdigit() and int(item) in known and int(item) not in used:
                    used.add(int(item))
                    keep.append(int(item))
            if keep:
                self.chapters.append(Chapter(title=str(c.get("title", ""))[:60], steps=keep))

    def kept(self) -> list[Step]:
        """The steps the video shows, in chapter order; steps in no chapter were detours."""
        by_n = {s.n: s for s in self.steps}
        return [by_n[n] for c in self.chapters for n in c.steps]

    def end_at(self, n: int) -> list[int]:
        """The video ends on kept step ``n``: every kept step after it leaves the chapters (a chapter left
        empty goes too). Returns the steps dropped."""
        order = [s.n for s in self.kept()]
        if n not in order:
            return []
        dropped = order[order.index(n) + 1 :]
        gone = set(dropped)
        left = [Chapter(c.title, [m for m in c.steps if m not in gone]) for c in self.chapters]
        self.chapters = [c for c in left if c.steps]
        return dropped

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path) -> Steps:
        d = json.loads(path.read_text())
        return cls(
            task=d["task"],
            app=d["app"],
            steps=[Step(**s) for s in d.get("steps", [])],
            chapters=[Chapter(**c) for c in d.get("chapters", [])],
            prep=list(d.get("prep", [])),
            notes=d.get("notes", ""),
        )


_ALIASES = {"\r": "enter", "\n": "enter", "return": "enter", "numpadenter": "enter", " ": "space",
            "spacebar": "space"}  # fmt: skip
CANT_READ = "activate the focused element"


def _key(key: str) -> str:
    last = key if key in ("+", " ") else key.split("+")[-1]
    return _ALIASES.get(last.lower(), _ALIASES.get(last, last.lower()))


_SEARCH = re.compile(r"search|find|filter|look ?up|jump to|go to|quick ?open|command|query", re.IGNORECASE)
"""a box whose Enter only looks something up (by its name or placeholder)"""


def risky_key(key: str, focused: dict[str, object] | None) -> str | None:
    """What a key press would set off, when that is risky; None when the press is harmless.

    Enter or Space presses the focused button, and Enter submits the focused field's form, so either can
    do what a risky click does. Fails closed: an Enter/Space whose target can't be read (nothing focused
    we can see, focus inside a frame) counts as risky, and so does a form with no named submit button, and
    Enter in a text box outside any form (a chat or comment box sends on Enter) unless it is a search box.
    """
    k = _key(key)
    if k not in ("enter", "space"):
        return None
    if not focused or focused.get("frame"):
        return CANT_READ
    name, role = str(focused.get("name", "")), str(focused.get("role", ""))
    boxed = bool(focused.get("in_form") or focused.get("in_dialog"))
    if role not in FIELDS and is_risky(name, role, boxed):
        return name or "press a button with no name"
    if k == "enter" and focused.get("composer"):
        # a chat composer (a multi-line box, an editable area): Enter sends what's typed, form or no form
        return "send what's typed"
    if focused.get("in_form") and k == "enter":
        buttons = [str(b) for b in focused.get("form_buttons", []) or []]  # type: ignore[attr-defined]
        if not buttons:
            return "submit the form"
        for b in buttons:
            if is_risky(b, "button", boxed=True):
                return b
        return None
    if k == "enter" and role in ("textbox", "searchbox") and not focused.get("in_form"):
        # a one-line chat or comment box on a plain <input> sends on Enter too; a search box only looks
        if role == "searchbox" or focused.get("search") or _SEARCH.search(name):
            return None
        return "send what's typed"
    return None
