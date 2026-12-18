"""Registrable domains from the Public Suffix List (its ICANN and private sections), vendored in ``psl/`` and
read once, never fetched: ``app.acme.co.uk`` → ``acme.co.uk``; ``myapp.vercel.app`` → ``myapp.vercel.app``
(``vercel.app`` is a suffix: every app under it is its own site)."""

from __future__ import annotations

import gzip
import ipaddress
from functools import cache
from pathlib import Path
from typing import Final

LIST: Final = Path(__file__).parent / "psl" / "public_suffix_list.dat.gz"
SHA256: Final = "be3c5efd9195a1085de3e1520363d0bce8908752a69790d561fd90a7833f78c6"


@cache
def _rules() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """(plain rules, wildcard rules without their ``*.``, exception rules without their ``!``)"""
    plain, wild, exc = set(), set(), set()
    for raw in gzip.decompress(LIST.read_bytes()).decode("utf-8").splitlines():
        line = raw.strip().split()[0] if raw.strip() else ""
        if not line or line.startswith("//"):
            continue
        line = line.encode("idna").decode("ascii") if not line.isascii() else line
        if line.startswith("!"):
            exc.add(line[1:].lower())
        elif line.startswith("*."):
            wild.add(line[2:].lower())
        else:
            plain.add(line.lower())
    return frozenset(plain), frozenset(wild), frozenset(exc)


def _idna(host: str) -> str:
    host = host.strip().rstrip(".").lower()
    try:
        return host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        return host


def public_suffix(host: str) -> str:
    """The longest public suffix of ``host`` (the list's rules; an unknown TLD is its own suffix)."""
    plain, wild, exc = _rules()
    labels = _idna(host).split(".")
    for i in range(len(labels)):
        cand = ".".join(labels[i:])
        if cand in exc:
            return ".".join(labels[i + 1 :])
        if cand in plain:
            return cand
        if i + 1 < len(labels) and ".".join(labels[i + 1 :]) in wild:
            return cand
    return labels[-1]


def registrable(host: str) -> str | None:
    """The registrable domain of ``host`` (its public suffix and one more label); None for an IP address, a
    single label (``localhost``) or a host that is itself a public suffix."""
    host = _idna(host)
    if not host or "." not in host:
        return None
    try:
        ipaddress.ip_address(host.strip("[]"))
        return None
    except ValueError:
        pass
    suffix = public_suffix(host)
    if host == suffix:
        return None
    rest = host[: -len(suffix) - 1].split(".")
    return f"{rest[-1]}.{suffix}"


def same_site(host: str, app_host: str) -> bool:
    """``host`` is on the app's own site: the same registrable domain, or (when the app's host has none: an IP
    address, ``localhost``, a public suffix) exactly the app's host."""
    host, app_host = _idna(host), _idna(app_host)
    if not host or not app_host:
        return False
    base = registrable(app_host)
    if base is None:
        return host == app_host
    return host == base or host.endswith("." + base)
