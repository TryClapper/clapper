"""The live page: laptop-size view, the snapshot the agent reads, finding a step's target again.

The explore pass and the take both find elements with the same snapshot code (role + accessible name +
which match), so a step found in one page is found again in a fresh one.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from playwright.async_api import Locator, Page

from .steps import Element, banner_button

# Laptop-size text in a 1920x1080 picture: the page is zoomed to 150% (at 100% the text looks 70% size in the
# video). Emulating a 1280x720 screen at 1.5x makes some recorders record at 1280x720 instead, so zoom it is.
# Element boxes come back in video pixels.
ZOOM = 1.5
_ZOOM_JS = f"if (window.top === window) document.documentElement.style.zoom = '{ZOOM}'"
"""the top document only: Chromium carries a page's zoom into its iframes (same- and cross-origin), so a
frame zoomed again showed its content 1.5 x 1.5 = 2.25 times (seen with an embedded dashboard)"""
# Zoom also scales "100vh": a full-height sidebar or app shell comes out 1.5 screens tall (its bottom items
# fall off the screen, a scrollbar appears). Anything exactly that tall is set back to one screen.
FIT_JS = f"""() => {{
  const z = {ZOOM}, full = innerHeight * z, screen = innerHeight / z;
  let n = 0;
  for (const el of document.querySelectorAll('body, body *')) {{
    const h = el.getBoundingClientRect().height;
    if (Math.abs(h - full) <= 2 && !el.dataset.wtFit) {{
      el.style.setProperty('height', screen + 'px', 'important');
      el.style.setProperty('min-height', '0', 'important');
      el.style.setProperty('max-height', screen + 'px', 'important');
      el.dataset.wtFit = '1';
      n += 1;
    }}
  }}
  return n;
}}"""

SNAPSHOT_JS = (Path(__file__).with_name("snapshot.js")).read_text()


async def laptop_view(page: Page) -> None:
    """Zoom every page of this browser to 150%, now and after each navigation (each page's top document; its
    frames take the zoom from it, at the same scale)."""
    await page.context.add_init_script(
        "document.addEventListener('DOMContentLoaded', () => { " + _ZOOM_JS + " });"
    )
    await page.evaluate(f"() => {{ {_ZOOM_JS} }}")
    await page.evaluate(FIT_JS)


async def settle(page: Page, quiet_ms: int = 600) -> None:
    """Wait for the page to stop loading and moving, without hanging on pages that never go idle."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=15000)
        await page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:  # noqa: S110 - chatty pages never reach networkidle; the pause below is enough
        pass
    await asyncio.sleep(quiet_ms / 1000)
    with contextlib.suppress(Exception):  # mid-navigation: the next settle fits it
        await page.evaluate(FIT_JS)


async def snapshot(page: Page) -> tuple[str, str, list[str], list[Element]]:
    d: dict[str, Any] = await page.evaluate(SNAPSHOT_JS)
    els = [Element(ref=e["ref"], role=e["role"], name=e["name"], value=e["value"], secret=e["secret"],
                   boxed=bool(e.get("boxed"))) for e in d["elements"]]  # fmt: skip
    return d["url"], d["title"], d["headings"], els


def nth_of(elements: list[Element], target: Element) -> int:
    """Which match of the target's role + name it is, in page order."""
    same = [e.ref for e in elements if e.role == target.role and e.name == target.name]
    return same.index(target.ref) if target.ref in same else 0


async def find(page: Page, role: str, name: str, nth: int = 0) -> Locator | None:
    """The element a step names, found again with the same snapshot rules; None when it isn't there."""
    _, _, _, els = await snapshot(page)
    same = [e for e in els if e.role == role and e.name == name]
    if not same:
        same = [e for e in els if e.role == role and e.name.lower().startswith(name.lower())]
    if not same:
        return None
    return page.locator(f'[data-wt-ref="{same[min(nth, len(same) - 1)].ref}"]')


async def dismiss_banner(page: Page) -> str | None:
    """Press a cookie banner's least-tracking button, if the page shows one. Returns what was pressed."""
    _, _, _, els = await snapshot(page)
    body = (await page.evaluate("() => document.body.innerText.slice(0, 20000)")).lower()
    if "cookie" not in body:
        return None
    pick = banner_button([e.name for e in els if e.role == "button"])
    if pick is None:
        return None
    target = await find(page, "button", pick)
    if target is None:
        return None
    await target.click()
    await settle(page, 300)
    return pick


async def still(page: Page, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    await page.screenshot(path=str(path), type="jpeg", quality=80)
