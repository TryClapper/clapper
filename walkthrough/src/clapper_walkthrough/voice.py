"""The narrator (the core's :class:`clapper_walkthrough_core.ports.Tts`).

- ``system`` (default): the computer's own voice. macOS: ``say``, the best English voice installed (a Premium
  or Enhanced one when there is one: System Settings, Accessibility, Spoken Content, Manage Voices). Windows:
  the built-in voice (System.Speech, through PowerShell). Elsewhere, or with none: captions only, with a hint.
- ``kokoro``: Kokoro-82M on this machine (``pip install 'clapper-walkthrough[kokoro]'``, about 1 GB). Optional:
  its packages install a GPL espeak-ng helper, which is never called here (English runs without it).
- ``elevenlabs``: your own ElevenLabs key (``ELEVENLABS_API_KEY``); the text goes only to ElevenLabs.
- ``none``: captions only (lines timed as if spoken).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Final

from clapper_walkthrough_core.ports import Clip, Speech

KOKORO_VOICE: Final = "af_heart"
SILENT_WORD_S: Final = 0.4


def _mp3(wav: Path) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "line.mp3"
        subprocess.run(  # noqa: S603
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(wav),
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(out),
            ],  # noqa: S607
            check=True,
        )
        return out.read_bytes()


class Kokoro:
    voice = KOKORO_VOICE
    model = "kokoro-82m"

    def __init__(self, voice: str = KOKORO_VOICE) -> None:
        self.voice = voice
        self._pipe: Any = None

    def _pipeline(self) -> Any:
        if self._pipe is None:
            try:
                from kokoro import KPipeline
                from misaki import en
            except ImportError as e:
                raise RuntimeError(
                    "the Kokoro voice isn't installed: pip install 'clapper-walkthrough[kokoro]', or use --voice system"
                ) from e
            self._pipe = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
            self._pipe.g2p = en.G2P(trf=False, british=False, fallback=None, unk="")  # no espeak
        return self._pipe

    def say(self, speech: Speech) -> Clip:
        import numpy as np
        import soundfile as sf

        chunks = [a.numpy() for _, _, a in self._pipeline()(speech.text, voice=self.voice) if a is not None]
        audio = np.concatenate(chunks) if chunks else np.zeros(2400, dtype="float32")
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "line.wav"
            sf.write(str(wav), audio, 24000)
            return Clip(_mp3(wav), "mp3")


class Silent:
    """Captions only: a line as long as it would take to say, almost silent (a 120 Hz hum at -43 dB, below
    hearing on most speakers, so the timing reads it as a line)."""

    voice = "none"
    model = "none"

    def say(self, speech: Speech) -> Clip:
        secs = max(1.0, len(speech.text.split()) * SILENT_WORD_S)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "line.mp3"
            subprocess.run(  # noqa: S603
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=120:sample_rate=24000",  # noqa: S607
                 "-t", f"{secs:.2f}", "-af", "volume=0.06", "-c:a", "libmp3lame", "-q:a", "4", str(out)],
                check=True,
            )  # fmt: skip
            return Clip(out.read_bytes(), "mp3")


class ElevenLabs:
    """Your own ElevenLabs key. The key is read here, sent only to ElevenLabs, never written anywhere."""

    model = "eleven_turbo_v2_5"

    def __init__(self, key: str, voice: str = "21m00Tcm4TlvDq8ikWAM") -> None:
        self.key, self.voice = key, voice

    def say(self, speech: Speech) -> Clip:
        import urllib.error

        body = {"text": speech.text, "model_id": self.model}
        if speech.previous:
            body["previous_text"] = speech.previous
        if speech.next:
            body["next_text"] = speech.next
        req = urllib.request.Request(  # noqa: S310 - a fixed https endpoint
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice}",
            data=json.dumps(body).encode(),
            headers={"xi-api-key": self.key, "content-type": "application/json", "accept": "audio/mpeg"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
                return Clip(r.read(), "mp3")
        except urllib.error.HTTPError as e:  # never the request (it holds the key): only what ElevenLabs said
            raise RuntimeError(f"ElevenLabs answered {e.code}: check your key and voice") from None
        except urllib.error.URLError:
            raise RuntimeError("ElevenLabs can't be reached") from None


NOVELTY: Final = frozenset(
    "Albert,Bad News,Bahh,Bells,Boing,Bubbles,Cellos,Wobble,Fred,Good News,Jester,Junior,Organ,Superstar,"
    "Trinoids,Whisper,Zarvox,Ralph,Kathy,Grandma,Grandpa,Rocko,Sandy,Shelley,Reed,Eddy,Flo".split(",")
)
"""macOS's joke and character voices: never a narrator"""
LIKED: Final = ("Ava", "Zoe", "Evan", "Nathan", "Joelle", "Samantha", "Daniel", "Karen", "Moira", "Serena", "Tessa",
                "Alex", "Rishi")  # fmt: skip
"""good narrators, best first, when no Premium or Enhanced voice is installed"""
_SAY_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<lang>[a-z]{2,3}_[A-Z]{2})\s+#")


def mac_voices(listing: str) -> list[tuple[str, str]]:
    """``say -v '?'``'s English voices: (name, locale)."""
    out = []
    for line in listing.splitlines():
        m = _SAY_LINE.match(line)
        if m and m["lang"].startswith("en_") and (m["name"], m["lang"]) not in out:
            out.append((m["name"].strip(), m["lang"]))
    return out


def pick_mac_voice(listing: str) -> str | None:
    """The best English narrator ``say`` has: a Premium voice, else an Enhanced one, else the best of
    :data:`LIKED`, else any English voice that isn't a novelty one; None when there's none."""
    voices = [n for n, _ in mac_voices(listing)]

    def base(name: str) -> str:
        return name.split(" (")[0]

    for tag in ("Premium", "Enhanced"):
        for n in voices:
            if tag in n and base(n) not in NOVELTY:
                return n
    for liked in LIKED:
        for n in voices:
            if base(n) == liked:
                return n
    plain = [n for n in voices if base(n) not in NOVELTY]
    return plain[0] if plain else None


class MacSay:
    """macOS ``say`` to a file."""

    model = "say"

    def __init__(self, voice: str) -> None:
        self.voice = voice

    def say(self, speech: Speech) -> Clip:
        with tempfile.TemporaryDirectory() as d:
            aiff, txt = Path(d) / "line.aiff", Path(d) / "line.txt"
            txt.write_text(speech.text)
            subprocess.run(["say", "-v", self.voice, "-o", str(aiff), "-f", str(txt)], check=True)  # noqa: S603,S607
            return Clip(_mp3(aiff), "mp3")


WINDOWS_SAY = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$en = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'en-*' } | Select-Object -First 1
if ($en) { $s.SelectVoice($en.VoiceInfo.Name) }
$s.SetOutputToWaveFile($args[1])
$s.Speak([IO.File]::ReadAllText($args[0]))
$s.Dispose()
"""


class WindowsSpeech:
    """Windows' built-in voice (System.Speech) through PowerShell."""

    voice = "windows"
    model = "system.speech"

    def say(self, speech: Speech) -> Clip:
        with tempfile.TemporaryDirectory() as d:
            wav, txt, ps1 = Path(d) / "line.wav", Path(d) / "line.txt", Path(d) / "say.ps1"
            txt.write_text(speech.text, encoding="utf-8")
            ps1.write_text(WINDOWS_SAY)
            subprocess.run(  # noqa: S603
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ps1),
                    str(txt),
                    str(wav),
                ],  # noqa: S607
                check=True,
            )
            return Clip(_mp3(wav), "mp3")


CAPTIONS_HINT: Final = (
    "No voice on this computer, so the video has captions only. For a voice: macOS has one built in, "
    "Windows too; anywhere, pip install 'clapper-walkthrough[kokoro]' and use --voice kokoro."
)


def system(platform: str | None = None) -> Any:
    """The computer's own voice, or captions only (with :data:`CAPTIONS_HINT` as ``hint``)."""
    platform = platform or sys.platform
    if platform == "darwin" and shutil.which("say"):
        try:
            listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=20).stdout  # noqa: S603,S607
        except (OSError, subprocess.SubprocessError):
            listing = ""
        name = pick_mac_voice(listing)
        if name:
            return MacSay(name)
    if platform.startswith("win") and shutil.which("powershell"):
        return WindowsSpeech()
    quiet = Silent()
    quiet.hint = CAPTIONS_HINT  # type: ignore[attr-defined]
    return quiet


def make(name: str, home: Path | None = None) -> Any:
    """The narrator by name: ``system`` (the default), ``kokoro``, ``elevenlabs`` (``ELEVENLABS_API_KEY`` set) or
    ``none``."""
    if name == "none":
        return Silent()
    if name in ("system", ""):
        return system()
    if name == "elevenlabs":
        from .keys import Keys

        key = Keys(home).get("elevenlabs") if home is not None else os.environ.get("ELEVENLABS_API_KEY", "")
        if not key:
            raise RuntimeError("no ElevenLabs key: set ELEVENLABS_API_KEY, or save it in the settings")
        return ElevenLabs(key, os.environ.get("ELEVENLABS_VOICE_ID") or "21m00Tcm4TlvDq8ikWAM")
    if name == "kokoro":
        return Kokoro()
    raise ValueError(f"no voice {name!r}: system, kokoro, elevenlabs or none")


def kokoro_installed() -> bool:
    try:
        import kokoro  # noqa: F401
    except ImportError:
        return False
    return True
