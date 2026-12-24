"""The last pass over a written article: nothing in it may fetch or run anything from outside.

Page text and a model's Markdown are data. After the writer's own pictures are in place, :func:`close_off`
leaves only those pictures as images, no raw HTML and no link to anything but a web page, an email address,
a place on the page or a plain relative path. It makes no guess about what a renderer treats as code, so the
whole text is filtered alike. Standard library only.
"""

from __future__ import annotations

import re
from typing import Final

_ALT: Final = r"""(?:[^\W_]|[ .,;:'"?()/&%+#=-])*"""
_IMAGE: Final = re.compile(r"!\[(?:(" + _ALT + r")\]\(([^()\s\\<>!\[\]]+)\))?")
"""``![`` alone, or a whole ``![alt](target)`` whose alt is letters, digits, spaces and ``. , ; : ' " ? ( ) /
& % + # = -`` only (anything else, from a backtick to a ``$``, can make a renderer read the target
differently) and whose target has no bracket, ``!``, backslash, ``<``, ``>``, parenthesis or space"""
_TAG_START: Final = re.compile(r"<(?=[A-Za-z/!?])")
_PATH: Final = r"[^\s:&\\()<>]++"
_START: Final = r"[ \t]*+<?+(?:https?://|mailto:|#|"
_TARGET: Final = re.compile(
    r"\](?:(\()(?!" + _START + _PATH + r"(?:[ \t]*+[)>]|[ \t]++[\"'(])|\)))"
    r"|(:)(?!" + _START + _PATH + r"(?:[ \t>\n]|$))))",
    re.I,
)
"""a ``](`` or ``]:`` (a link, or a link definition) whose target is not, as written on the same line,
``http://``, ``https://``, ``mailto:``, ``#…``, a plain relative path (at least one character, none of them
whitespace, ``:``, ``&``, a backslash, a parenthesis or an angle bracket) or, after ``](``, nothing closed
at once by ``)``. After ``](`` a relative path must be followed by spaces or tabs and then ``)``, ``>`` or
(after at least one space or tab) a title's ``"``, ``'`` or ``(``: never by a line break, since a browser
deletes line breaks and tabs inside a URL (``java⏎script:`` runs as ``javascript:``). After ``]:`` it may
end at a space, a tab, ``>`` or the end of the line. Fails closed: a target on the next line (after a
block-quote marker, say) or after a space inside ``<…>`` is neutralised. An allow-list on the raw text,
since entities and escapes are decoded inside a target; the possessive ``*+`` and ``++`` keep leading
spaces from letting one through and keep the scan linear."""


def close_off(markdown: str, allowed: set[str]) -> str:
    """``markdown`` with no way left to fetch or run anything from outside: line endings made ``\\n``, the
    only image kept is ``![alt](file)`` for a ``file`` in ``allowed`` (a plain alt text, see ``_IMAGE``; no
    title), every other ``![`` is written as plain text, any ``<`` that opens an HTML tag, closing tag,
    comment, declaration or processing instruction is escaped, and a link or link definition whose target is
    not a web page, an email address, a place on the page or a plain relative path (``javascript:``,
    ``data:``, ``file:``, ``tel:``…) gets its ``](`` or ``]:`` written as ``]\\(`` or ``]\\:``, so it stays
    text. The whole text is filtered alike, code samples included, so a sample showing HTML, image Markdown
    or such a link displays ``&lt;``, ``!\\[`` or ``]\\(`` literally. Linear in the text's length."""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")

    def image(m: re.Match[str]) -> str:
        return m.group(0) if m.group(2) in allowed else m.group(0).replace("![", "!\\[")

    text = _TAG_START.sub("&lt;", _IMAGE.sub(image, text))
    return _TARGET.sub(lambda m: "]\\" + (m.group(1) or m.group(2)), text)
