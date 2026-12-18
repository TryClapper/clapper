"""The app's own brand, read from the app itself during the run (nothing paid, nothing sent anywhere): its
logo, colours and font. Walkthrough videos wear the product's brand, never this tool's.

Where it comes from, best first:

- **logo**: an image or inline SVG in the page header or nav whose name says logo, the apple-touch-icon, the
  largest site icon, the ``og:image``;
- **primary colour**: ``theme-color``, a brand/primary CSS custom property, the main button's colour, the
  links' colour; **background** and **text**: the page's own;
- **font**: the body's font family, and its web-font file when the page loads one.

For an app on a subdomain (``app.acme.com``) the marketing site's home page (``acme.com``, the same site) is
read too and preferred for the logo and colours (it carries the brand best); the app fills in the rest.
The result is ``brand.json`` in the take folder (with ``brand/`` holding the logo and font files); the person
can correct it in the chat or on the local page.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from clapper_walkthrough_core import psl

FILE: Final = "brand.json"
DIR: Final = "brand"
NEUTRAL: Final = {"primary": "#1f2937", "background": "#ffffff", "text": "#111827", "font": ""}
"""no brand found: plain greys, never another product's colours"""

READ_JS: Final = r"""() => {
  const abs = (u) => { try { return new URL(u, location.href).href } catch (e) { return '' } };
  const css = getComputedStyle(document.documentElement), body = getComputedStyle(document.body || document.documentElement);
  const vars = {};
  for (const sheet of [...document.styleSheets]) {
    let rules; try { rules = sheet.cssRules } catch (e) { continue }
    for (const r of rules || []) {
      if (!r.style || !r.selectorText || !/^(:root|html|body)$/.test(r.selectorText.trim())) continue;
      for (const name of r.style) if (name.startsWith('--')) vars[name] = css.getPropertyValue(name).trim();
    }
  }
  const fonts = [];
  for (const sheet of [...document.styleSheets]) {
    let rules; try { rules = sheet.cssRules } catch (e) { continue }
    for (const r of rules || []) {
      if (r.constructor && r.constructor.name === 'CSSFontFaceRule') {
        const fam = (r.style.getPropertyValue('font-family') || '').replace(/["']/g, '').trim();
        const m = (r.style.getPropertyValue('src') || '').match(/url\(["']?([^"')]+)["']?\)/);
        if (m) fonts.push({family: fam, url: abs(m[1]), weight: r.style.getPropertyValue('font-weight') || ''});
      }
    }
  }
  const icons = [...document.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"], link[rel="apple-touch-icon-precomposed"]')]
    .map((l) => ({href: abs(l.getAttribute('href')), rel: l.rel, sizes: l.getAttribute('sizes') || ''}));
  const meta = (n) => { const m = document.querySelector(`meta[name="${n}"], meta[property="${n}"]`); return m ? m.content : '' };
  const named = (el) => ((el.getAttribute('class') || '') + ' ' + (el.id || '') + ' ' + (el.getAttribute('alt') || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('src') || '')).toLowerCase();
  const top = [...document.querySelectorAll('header, nav, [role=banner], a[href="/"], a[href="./"]')];
  let logo = null;
  for (const scope of top) {
    for (const el of scope.querySelectorAll('img, svg')) {
      const r = el.getBoundingClientRect();
      if (r.width < 12 || r.height < 12) continue;
      if (/logo|brand|wordmark/.test(named(el)) || /logo|brand/.test(named(el.closest('a,div') || el))) {
        logo = el.tagName.toLowerCase() === 'img' ? {kind: 'img', src: abs(el.currentSrc || el.src)} : {kind: 'svg', svg: el.outerHTML};
        break;
      }
    }
    if (logo) break;
  }
  const btn = [...document.querySelectorAll('button, [type=submit], a.btn, .btn-primary, .button-primary')]
    .find((b) => { const c = getComputedStyle(b).backgroundColor; return c && !/rgba?\(0, 0, 0, 0\)|transparent/.test(c) && !/255, 255, 255/.test(c) });
  const link = document.querySelector('main a[href], a[href]');
  return {
    url: location.href, title: document.title, site: meta('og:site_name') || meta('application-name'),
    theme: meta('theme-color'), og: abs(meta('og:image')), vars, icons, logo, fonts,
    button: btn ? getComputedStyle(btn).backgroundColor : '', link: link ? getComputedStyle(link).color : '',
    background: body.backgroundColor, text: body.color, font: body.fontFamily,
  };
}"""


def hex_of(color: str) -> str | None:
    """``#rrggbb`` for a CSS colour (hex, rgb(), rgba() with some opacity); None when unreadable or clear."""
    color = (color or "").strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", color)
    if m:
        h = m[1]
        return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h)
    m = re.fullmatch(r"rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)(?:[ ,/]+([\d.]+))?\s*\)", color)
    if m and (m[4] is None or float(m[4]) > 0.5):
        return "#" + "".join(f"{min(255, int(x)):02x}" for x in m.groups()[:3])
    return None


def _grey(h: str) -> bool:
    r, g, b = (int(h[i : i + 2], 16) for i in (1, 3, 5))
    return max(r, g, b) - min(r, g, b) < 18


def primary_of(got: dict[str, Any], links: bool = True) -> str | None:
    """The brand's main colour: theme-color, a brand/primary CSS variable, the main button, then (``links``)
    the links."""
    cands = [got.get("theme", "")]
    for key in ("--brand", "--primary", "--color-primary", "--brand-color", "--accent", "--color-brand"):
        cands.append((got.get("vars") or {}).get(key, ""))
    cands += [v for k, v in (got.get("vars") or {}).items() if re.search(r"brand|primary|accent", k)]
    cands += [got.get("button", "")] + ([got.get("link", "")] if links else [])
    for c in cands:
        h = hex_of(c)
        if h and not _grey(h):
            return h
    return None


def _size(icon: dict[str, str]) -> int:
    m = re.match(r"(\d+)x\d+", icon.get("sizes") or "")
    return int(m[1]) if m else (180 if "apple" in icon.get("rel", "") else 16)


SYSTEM_STACK: Final = {
    "-apple-system",
    "blinkmacsystemfont",
    "system-ui",
    "ui-sans-serif",
    "ui-serif",
    "ui-monospace",
}
"""a font stack starting with one of these is the operating system's own font: no brand font"""
GENERIC: Final = {"sans-serif", "serif", "monospace", "cursive", "fantasy", "inherit", "initial"}


def family_of(stack: str) -> str:
    """The brand's font in a CSS font stack ("" for the system's own font or a generic family)."""
    names = [p.strip().strip("\"'") for p in (stack or "").split(",") if p.strip()]
    if not names or names[0].lower() in SYSTEM_STACK or names[0].lower() in GENERIC:
        return ""
    return names[0]


def fold(
    app: dict[str, Any], home: dict[str, Any] | None, also: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The brand from the app page's reading and the marketing home page's (preferred for logo and colours);
    ``also``: other pages of the app read earlier (its login screen), used for what these two lack."""
    first = [r for r in (home, app, *(also or [])) if r]
    primary = next((p for r in first if (p := primary_of(r, links=False))), None) or next(
        (p for r in first if (p := primary_of(r))), None
    )
    logo: dict[str, Any] | None = None
    for r in first:
        if r.get("logo"):
            logo = r["logo"]
            break
    if logo is None:
        icons = sorted(
            (i for r in first for i in r.get("icons") or [] if i.get("href")), key=_size, reverse=True
        )
        if icons and _size(icons[0]) >= 64:
            logo = {"kind": "img", "src": icons[0]["href"]}
        elif any(r.get("og") for r in first):
            logo = {"kind": "img", "src": next(r["og"] for r in first if r.get("og"))}
        elif icons:
            logo = {"kind": "img", "src": icons[0]["href"]}
    family = next((f for r in (app, *first) if (f := family_of(r.get("font") or ""))), "")
    font_file = next((f["url"] for r in first for f in r.get("fonts") or [] if f.get("family") == family), "")
    name = (
        next((r.get("site") for r in first if r.get("site")), "")
        or re.split(r"\s[-|–·]\s", app.get("title") or "")[-1]
    )
    return {
        "name": name.strip()[:60],
        "primary": primary or NEUTRAL["primary"],
        "background": hex_of(app.get("background", "")) or NEUTRAL["background"],
        "text": hex_of(app.get("text", "")) or NEUTRAL["text"],
        "font": family,
        "logo_source": logo,
        "font_source": font_file,
        "read_from": [r.get("url") for r in first],
    }


async def reading(page: Any) -> dict[str, Any]:
    """What one page shows of the brand (:data:`READ_JS`); {} when it can't be read."""
    try:
        got = await page.evaluate(READ_JS)
    except Exception:
        return {}
    return got if isinstance(got, dict) else {}


async def read(
    page: Any, app_url: str, folder: Path, also: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Read the brand from ``page`` (inside the app) and, for an app on a subdomain, the marketing home page;
    save the logo and the font file next to ``brand.json``. Never fails the run: a brand it can't read is
    the neutral one."""
    try:
        app = await page.evaluate(READ_JS)
    except Exception:
        app = {}
    home = None
    host = (urlsplit(app_url).hostname or "").lower()
    base = psl.registrable(host)
    if base and base != host:
        try:
            other = await page.context.new_page()
            try:
                await other.goto(f"https://{base}/", wait_until="domcontentloaded", timeout=20000)
                if psl.same_site((urlsplit(other.url).hostname or ""), host):
                    home = await other.evaluate(READ_JS)
            finally:
                await other.close()
        except Exception:
            home = None
    brand = fold(app, home, also)
    d = folder / DIR
    d.mkdir(parents=True, exist_ok=True)
    brand["logo"] = await _logo(page, brand.pop("logo_source"), d, app_url)
    brand["font_file"] = await _fetch(page, brand.pop("font_source"), d / "font", app_url, FONTS)
    save(folder, brand)
    return load(folder)


IMAGES: Final = {"image/svg+xml": ".svg", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
                 "image/x-icon": ".ico", "image/vnd.microsoft.icon": ".ico"}  # fmt: skip
FONTS: Final = {"font/woff2": ".woff2", "font/woff": ".woff", "font/ttf": ".ttf", "font/otf": ".otf",
                "application/font-woff2": ".woff2", "application/font-woff": ".woff"}  # fmt: skip
MAX_BYTES: Final = {".svg": 300_000, ".png": 2_000_000, ".jpg": 2_000_000, ".webp": 2_000_000, ".ico": 300_000,
                    ".woff2": 3_000_000, ".woff": 3_000_000, ".ttf": 3_000_000, ".otf": 3_000_000}  # fmt: skip
FILE_NAME: Final = re.compile(r"^brand/(logo|font)\.(svg|png|jpg|webp|ico|woff2|woff|ttf|otf)$")


def resolve(host: str) -> list[str]:
    """Every address ``host`` resolves to (one lookup)."""
    import socket

    try:
        return sorted(
            {info[4][0].split("%")[0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
        )
    except OSError:
        return []


def _all_public(addresses: list[str]) -> bool:
    import ipaddress

    try:
        return bool(addresses) and all(
            ipaddress.ip_address(a).is_global and not ipaddress.ip_address(a).is_multicast for a in addresses
        )
    except ValueError:
        return False


def public(host: str) -> bool:
    """Every address ``host`` resolves to is a public one (never this machine, a private network, the
    link-local metadata range or anything reserved)."""
    return _all_public(resolve(host))


def allowed(url: str, app_url: str) -> str | None:
    """How ``url`` may be fetched: ``site`` (the app's own site, with the page's cookies), ``public`` (another
    https site, without any cookie) or None (refused). Only https, but for a local test app its own address."""
    from clapper_walkthrough_core.login import LOCAL_HOSTS

    u, app = urlsplit(url), urlsplit(app_url)
    host, app_host = (u.hostname or "").lower(), (app.hostname or "").lower()
    if not host or not app_host:
        return None
    if app_host in LOCAL_HOSTS:  # a local test app: its own address only, plain http allowed
        return "site" if host == app_host and u.scheme in ("http", "https") and u.port == app.port else None
    if u.scheme != "https" or not public(host):
        return None
    return "site" if psl.same_site(host, app_host) else "public"


async def _fetch(page: Any, url: str, stem: Path, app_url: str, kinds: dict[str, str]) -> str:
    """Download a logo or font: on the app's own site with the page's cookies, from another public https site
    without any cookie; never a redirect, only the listed content types, within a size cap."""
    how = allowed(url, app_url) if url else None
    if how is None:
        return ""
    try:
        if how == "site":
            r = await page.context.request.get(url, timeout=15000, max_redirects=0)
            if r.status != 200:
                return ""
            kind, body = (r.headers.get("content-type") or "").split(";")[0].strip(), await r.body()
        else:
            kind, body = _get_public(url)
        ext = kinds.get(kind)
        if ext is None or not body or len(body) > MAX_BYTES[ext]:
            return ""
        if ext == ".svg" and not _safe_svg(body.decode("utf-8", "replace")):
            return ""
        path = stem.with_suffix(ext)
        path.write_bytes(body)
        return f"{DIR}/{path.name}"
    except Exception:
        return ""


def _get_public(url: str) -> tuple[str, bytes]:
    """GET an https ``url`` on another site with no cookie and no redirect: its host resolved once, every
    address checked public, and the connection made to that checked address (the certificate verified for
    the host name), so a DNS answer that changes after the check is never used."""
    import http.client
    import socket
    import ssl

    u = urlsplit(url)
    host = u.hostname or ""
    addresses = resolve(host)
    if u.scheme != "https" or not _all_public(addresses):
        return "", b""
    pinned = addresses[0]

    class Pinned(http.client.HTTPSConnection):
        def connect(self) -> None:
            sock = socket.create_connection((pinned, self.port), self.timeout)
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)

    conn = Pinned(host, u.port or 443, timeout=15)
    try:
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        conn.request("GET", path, headers={"Host": host, "User-Agent": "clapper-walkthrough"})
        r = conn.getresponse()
        if r.status != 200:  # a redirect is never followed
            return "", b""
        return (r.getheader("content-type") or "").split(";")[0].strip(), r.read(3_000_001)
    finally:
        conn.close()


def _safe_svg(svg: str) -> bool:
    """A logo never runs or loads anything."""
    return not re.search(
        r"<script|<foreignobject|\son\w+\s*=|javascript:|(href|src)\s*=\s*[\"']?\s*(https?:|//|data:text)",
        svg,
        re.I,
    )


async def _logo(page: Any, logo: dict[str, Any] | None, d: Path, app_url: str) -> str:
    if not logo:
        return ""
    if logo.get("kind") == "svg":
        svg = str(logo.get("svg") or "")[:300_000]
        if "xmlns" not in svg:
            svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
        if not svg.lstrip().startswith("<svg") or not _safe_svg(svg):
            return ""
        (d / "logo.svg").write_text(svg)
        return f"{DIR}/logo.svg"
    return await _fetch(page, str(logo.get("src") or ""), d / "logo", app_url, IMAGES)


FAMILY: Final = re.compile(r"[^\w \-]")


def clean(folder: Path, b: dict[str, Any]) -> dict[str, Any]:
    """A brand safe to put into the film's pages: colours only as #rrggbb, a font family of letters, digits,
    spaces and hyphens, a plain name, files only inside the take's ``brand/`` folder."""
    out: dict[str, Any] = {}
    for key in ("primary", "background", "text"):
        out[key] = hex_of(str(b.get(key) or "")) or NEUTRAL[key]
    out["font"] = FAMILY.sub("", str(b.get("font") or ""))[:60].strip()
    out["name"] = re.sub(r"[\x00-\x1f<>]", "", str(b.get("name") or ""))[:60].strip()
    for key in ("logo", "font_file"):
        rel = str(b.get(key) or "")
        ok = bool(FILE_NAME.match(rel)) and (folder / rel).resolve().parent == (folder / DIR).resolve()
        out[key] = rel if ok else ""
    out["confirmed"] = bool(b.get("confirmed"))
    out["read_from"] = [str(u)[:300] for u in (b.get("read_from") or []) if isinstance(u, str)][:3]
    return out


def load(folder: Path) -> dict[str, Any]:
    path = folder / FILE
    try:
        got = json.loads(path.read_text()) if path.is_file() else {}
    except ValueError:
        got = {}
    return clean(folder, got if isinstance(got, dict) else {})


def save(folder: Path, brand: dict[str, Any]) -> None:
    (folder / FILE).write_text(json.dumps(clean(folder, brand), indent=1, ensure_ascii=False))


def correct(folder: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """The person's or Claude's corrections: colours as #rrggbb, a font family name, a name."""
    brand = load(folder)
    for key in ("primary", "background", "text"):
        if key in changes and changes[key]:
            h = hex_of(str(changes[key]))
            if h is None:
                raise ValueError(f"{key} must be a colour like #2f5bea")
            brand[key] = h
    if changes.get("font") is not None:
        font = FAMILY.sub("", str(changes["font"]))[:60].strip()
        if font != brand["font"]:
            brand["font"], brand["font_file"] = font, ""
    if changes.get("name") is not None:
        brand["name"] = str(changes["name"])
    brand["confirmed"] = True
    save(folder, brand)
    return load(folder)


def summary(b: dict[str, Any]) -> str:
    """The brand in a line for the chat."""
    bits = [f"name {b.get('name') or '(none)'}", f"primary {b.get('primary')}", f"background {b.get('background')}",
            f"text {b.get('text')}", f"font {b.get('font') or '(the system font)'}",
            "a logo" if b.get("logo") else "no logo found"]  # fmt: skip
    return ", ".join(bits)


def data_uri(path: Path) -> str:
    kind = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
            ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
            ".otf": "font/otf"}.get(path.suffix, "application/octet-stream")  # fmt: skip
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


def readable_on(bg: str) -> str:
    """Black or white, whichever reads on ``bg``."""
    r, g, b = (int(bg[i : i + 2], 16) for i in (1, 3, 5))
    return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#ffffff"
