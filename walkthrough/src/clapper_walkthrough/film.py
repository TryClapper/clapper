"""The lite film: the plan (``plan.json``), the take (``take.mp4``) and the voice (``vo/``) made into one MP4 with
ffmpeg. A title card, a card per chapter (when there are several), the take with a ring on every click and the
narration as captions, a closer; each line's audio at its place. Cards and captions are drawn as pictures by
the same Chromium the take uses (no font setup needed).
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Final

from clapper_walkthrough_core import film_time as ft

from . import brand

W, H, FPS = 1920, 1080, 30
RING_S: Final = 0.9
"""how long a click's ring shows, from just before the click"""


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)  # noqa: S603,S607


def _holds(p: dict[str, Any]) -> list[tuple[float, float]]:
    a, b = float(p["from"]), float(p["to"])
    return sorted((float(h["at"]), float(h["dur"])) for h in p.get("holds") or [] if a <= float(h["at"]) < b)


def _speeds(p: dict[str, Any]) -> list[ft.Speed]:
    """A take part's faster stretches (long loading plays faster, :mod:`clapper_walkthrough_core.film_time`)."""
    a, b = float(p["from"]), float(p["to"])
    out = [ft.Speed(float(x["from"]), float(x["to"]), float(x["rate"])) for x in p.get("speeds") or []]
    return sorted((x for x in out if a <= x.start < x.end <= b + 1e-3 and x.rate >= 1), key=lambda x: x.start)


def part_seconds(p: dict[str, Any]) -> float:
    if p["kind"] == "take":
        return ft.part_length(float(p["from"]), float(p["to"]), _holds(p), _speeds(p))
    return float(p["dur_s"])


def length(plan: dict[str, Any]) -> float:
    return sum(part_seconds(p) for p in plan["parts"])


def _rgba(hexc: str, alpha: float) -> str:
    r, g, b = (int(hexc[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def looks(folder: Path) -> dict[str, str]:
    """The film's look from the app's own brand (``brand.json``; neutral greys when none was read): its
    colours, its font (its web-font file embedded when there is one) and its logo. Never this tool's."""
    b = brand.load(folder)
    font = f"'{b['font']}'," if b.get("font") else ""
    face = ""  # brand.load gives only clean values: #rrggbb colours, a plain family, files inside brand/
    ff = folder / str(b.get("font_file") or "")
    if b.get("font") and b.get("font_file") and ff.is_file():
        face = f"@font-face{{font-family:'{b['font']}';src:url({brand.data_uri(ff)});font-weight:100 900}}"
    logo = folder / str(b.get("logo") or "")
    return {
        "bg": b["background"], "text": b["text"], "primary": b["primary"],
        "muted": _rgba(b["text"], 0.62), "family": f"{font}-apple-system,'Segoe UI',system-ui,sans-serif",
        "face": face, "logo": brand.data_uri(logo) if b.get("logo") and logo.is_file() else "",
        "cap_bg": _rgba(b["text"], 0.86), "cap_text": brand.readable_on(b["text"]),
    }  # fmt: skip


def _card(part: dict[str, Any], title: dict[str, Any], look: dict[str, str]) -> str:
    css = f"""{look["face"]}
*{{margin:0;box-sizing:border-box}} body{{width:{W}px;height:{H}px;display:flex;align-items:center;
justify-content:center;background:{look["bg"]};font-family:{look["family"]};color:{look["text"]}}}
.c{{max-width:1400px;text-align:center;display:flex;flex-direction:column;align-items:center}}
.logo{{max-height:110px;max-width:420px;margin-bottom:44px}} .tag{{font-size:34px;letter-spacing:.08em;
text-transform:uppercase;color:{look["muted"]};margin-bottom:28px}} h1{{font-size:96px;line-height:1.08;font-weight:750}}
h1 em{{font-style:normal;color:{look["primary"]}}} .sub{{font-size:40px;color:{look["muted"]};margin-top:30px}}
.n{{font-size:32px;color:{look["primary"]};margin-bottom:20px;font-weight:600}}"""
    logo = (
        f"<img class='logo' src='{look['logo']}'>"
        if look["logo"] and part["kind"] in ("title", "closer")
        else ""
    )
    if part["kind"] == "title":
        head = html.escape(str(title.get("headline") or ""))
        hl = str(title.get("highlight") or "")
        if hl and html.escape(hl) in head:
            head = head.replace(html.escape(hl), f"<em>{html.escape(hl)}</em>", 1)
        tag, sub = str(title.get("tag") or ""), str(title.get("subhead") or "")
        body = f"{logo}<div class='tag'>{html.escape(tag)}</div><h1>{head}</h1>"
        body += f"<div class='sub'>{html.escape(sub)}</div>" if sub else ""
    elif part["kind"] == "chapter":
        body = f"<div class='n'>{int(part['n'])} of {int(part['total'])}</div><h1>{html.escape(str(part['title']))}</h1>"
    else:
        sub = str(part.get("subhead") or "")
        body = f"{logo}<h1>{html.escape(str(part.get('headline') or ''))}</h1>"
        body += f"<div class='sub'>{html.escape(sub)}</div>" if sub else ""
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body><div class='c'>{body}</div></body></html>"


def _pictures(work: Path, plan: dict[str, Any], rings: list[dict[str, Any]], look: dict[str, str]) -> None:
    """Draw the cards, the captions and the click rings as PNGs in ``work``, in the app's brand."""
    cap_css = (
        f"{look['face']} *{{margin:0}} body{{background:transparent;font-family:{look['family']}}}"
        f".cap{{display:inline-block;max-width:1500px;padding:18px 30px;border-radius:14px;background:{look['cap_bg']};"
        f"color:{look['cap_text']};font-size:40px;line-height:1.3;text-align:center;border-left:6px solid {look['primary']}}}"
    )
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": W, "height": H})
        for i, part in enumerate(plan["parts"]):
            if part["kind"] != "take":
                page.set_content(_card(part, plan["title"], look))
                page.screenshot(path=str(work / f"card{i}.png"))
        for line in plan["lines"]:
            page.set_content(
                f"<!doctype html><html><head><meta charset='utf-8'><style>{cap_css}</style></head><body>"
                f"<span class='cap' id='c'>{html.escape(line['text'])}</span></body></html>"
            )
            page.locator("#c").screenshot(path=str(work / f"cap-{line['id']}.png"), omit_background=True)
        for k, r in enumerate(rings):
            w, h = int(r["width"]) + 28, int(r["height"]) + 28
            page.set_viewport_size({"width": max(w, 8), "height": max(h, 8)})
            page.set_content(
                "<!doctype html><html><body style='margin:0;background:transparent'>"
                f"<div style='width:{w - 12}px;height:{h - 12}px;margin:3px;border:3px solid {look['primary']};"
                f"border-radius:12px;box-shadow:0 0 0 4px {_rgba(look['primary'], 0.25)}'></div></body></html>"
            )
            page.screenshot(path=str(work / f"ring{k}.png"), omit_background=True)
        b.close()


def _take_segment(take: Path, part: dict[str, Any], out: Path) -> None:
    """The take's range, each hold a frozen frame and each faster stretch played at its rate."""
    a, b = float(part["from"]), float(part["to"])
    holds, speeds = _holds(part), _speeds(part)
    cuts = sorted({a, b, *(h for h, _ in holds), *(x for s in speeds for x in (s.start, s.end) if a < x < b)})
    held = dict(holds)
    chains, names = [], []
    for i in range(len(cuts) - 1):
        lo, hi = cuts[i], cuts[i + 1]
        rate = next((s.rate for s in speeds if s.start <= (lo + hi) / 2 < s.end), 1.0)
        pad = f",tpad=stop_mode=clone:stop_duration={held[hi]:.3f}" if hi in held else ""
        chains.append(f"[0:v]trim=start={lo:.3f}:end={hi:.3f},setpts=(PTS-STARTPTS)/{rate:.4f}{pad}[p{i}]")
        names.append(f"[p{i}]")
    graph = (
        ";".join(chains)
        + ";"
        + "".join(names)
        + f"concat=n={len(names)}:v=1:a=0,fps={FPS},scale={W}:{H},format=yuv420p[v]"
    )
    _ff("-i", str(take), "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "20", "-an", str(out))  # fmt: skip


def _scene_at(part: dict[str, Any], t: float) -> float:
    return ft.scene_at(t, float(part["from"]), _holds(part), _speeds(part))


def render(folder: Path, out: Path) -> Path:
    """Make ``out`` from the take folder's plan, take and voice."""
    plan = json.loads((folder / "plan.json").read_text())
    events = json.loads((folder / "events.json").read_text())
    parts = plan["parts"]
    starts, t = [], 0.0
    for p in parts:
        starts.append(t)
        t += part_seconds(p)
    total = t
    rings: list[dict[str, Any]] = []
    for i, p in enumerate(parts):
        if p["kind"] != "take":
            continue
        for e in events:
            box = e.get("box")
            if (
                e.get("kind") in ("click", "type", "select", "point")
                and box
                and p["from"] <= e["t"] < p["to"]
            ):
                rings.append({**box, "part": i, "at": max(0.0, _scene_at(p, e["t"]) - 0.25)})
    with tempfile.TemporaryDirectory(prefix="walkthrough-film-") as d:
        work = Path(d)
        _pictures(work, plan, rings, looks(folder))
        segs = []
        for i, p in enumerate(parts):
            base = work / f"base{i}.mp4"
            if p["kind"] == "take":
                _take_segment(folder / "take.mp4", p, base)
            else:
                _ff("-loop", "1", "-t", f"{part_seconds(p):.3f}", "-i", str(work / f"card{i}.png"), "-vf",
                    f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(base))  # fmt: skip
            over: list[tuple[Path, str, float, float]] = []  # picture, position, from, to (scene seconds)
            for line in plan["lines"]:
                if line["part"] == i and line["dur"] > 0:
                    over.append(
                        (
                            work / f"cap-{line['id']}.png",
                            "(W-w)/2:H-h-70",
                            line["at"],
                            line["at"] + line["dur"],
                        )
                    )
            for k, r in enumerate(rings):
                if r["part"] == i:
                    pos = f"{max(0, int(r['x']) - 14)}:{max(0, int(r['y']) - 14)}"
                    over.append((work / f"ring{k}.png", pos, r["at"], r["at"] + RING_S))
            seg = work / f"seg{i}.mp4"
            if over:
                args = ["-i", str(base)]
                chain, last = [], "[0:v]"
                for j, (png, pos, a, b) in enumerate(over):
                    args += ["-i", str(png)]
                    chain.append(f"{last}[{j + 1}:v]overlay={pos}:enable='between(t,{a:.3f},{b:.3f})'[o{j}]")
                    last = f"[o{j}]"
                _ff(*args, "-filter_complex", ";".join(chain), "-map", last, "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(seg))  # fmt: skip
            else:
                shutil.copyfile(base, seg)
            segs.append(seg)
        listing = work / "segs.txt"
        listing.write_text("".join(f"file '{s}'\n" for s in segs))
        silent = work / "video.mp4"
        _ff("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(silent))
        args, mix = ["-i", str(silent)], []
        for line in plan["lines"]:
            audio = folder / line["audio"]
            if not audio.is_file():
                continue
            args += ["-i", str(audio)]
            ms = round((starts[line["part"]] + float(line["at"])) * 1000)
            mix.append(f"[{len(mix) + 1}:a]adelay={ms}|{ms}[a{len(mix)}]")
        if mix:
            labels = "".join(f"[a{k}]" for k in range(len(mix)))
            graph = (
                ";".join(mix) + f";{labels}amix=inputs={len(mix)}:normalize=0,apad,atrim=0:{total:.3f}[aout]"
            )
            _ff(*args, "-filter_complex", graph, "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac",
                "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out))  # fmt: skip
        else:
            shutil.copyfile(silent, out)
    return out
