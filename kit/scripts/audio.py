"""Generic soundtrack builder: music bed + sound effects + voiceover, mastered to -14 LUFS.

Reads video.json (scene order/lengths) and audio.json:
  {
    "bpm": 120,
    "tension": ["s01"],        # scenes under a low pulse + drone (the problem)
    "riser_into": "s02",       # riser that lands on this scene's first frame (the turn)
    "groove": ["s02"],         # kick, hats, arp (the solution)
    "resolve": "s03",          # impact + held chord, fade to the end (logo / CTA)
    "dip": ["s05", "s06"],     # optional: a quieter stretch while a problem builds mid-video (pads down, no hats/arp, low pulse)
    "lift": "s07",             # optional: where the solution starts. Riser into it, impact, then a bigger groove
                               #   (brighter progression, bass, clap on 2 and 4, open hats, two-octave arp) until "resolve"
    "events": [ {"scene": "s01", "frame": 18, "sound": "thud", "gain": 0.7, "pan": -0.3}, ... ]
  }
Sounds: pop, tick, whoosh, buzz, chime, click (two-part mouse click), thud, blip, typing (needs "chars", "cps").
Voiceover: public/audio/vo/timing.json  [{"scene","frame","file","text"}]  — each clip levelled to -16 LUFS (measured gain),
music ducked under it. Missing clips are skipped. Writes public/audio/mix.wav (kit.mjs build muxes it in).
Clip sound: public/audio/clips.json  [{"scene","frame","file","from","seconds"}]  — the person's own video clips play with
their own sound: each clip's audio (from "from" s, "seconds" long: the part the scene shows) placed at its scene frame,
levelled to -18 LUFS by measured gain; the music keeps playing under it, dipped about 5 dB. A near-silent clip is
left out (no sound to play). The <OffthreadVideo> stays muted so the sound isn't doubled. Writes what it placed to
public/audio/clips-placed.json.
"""
import json, os, re, subprocess, sys, wave
import numpy as np

SR, FPS = 48000, 60
spec = json.load(open("video.json"))
cfg = json.load(open("audio.json")) if os.path.exists("audio.json") else {}
starts, t0 = {}, 0
for s in spec["scenes"]:
    starts[s["id"]] = t0; t0 += s["frames"]
cut = []  # the editor's cut list, when the video has one: [(scene, from, to, film start, length)]; a blank is (None, 0, 0, …)
DUR = t0 / FPS; N = int(DUR * SR); t = np.arange(N) / SR
rng = np.random.default_rng(7)
BEAT = 60 / cfg.get("bpm", 120)
mus, sfx = np.zeros((N, 2)), np.zeros((N, 2))
note = lambda m: 440 * 2 ** ((m - 69) / 12)
# a scene the video doesn't have (a sound plan written for other scenes): None, as for one the cut list leaves out
F = lambda sid, f: (starts[sid] + f) / FPS if sid in starts else None
sec = lambda sid: (starts[sid] / FPS, (starts[sid] + next(s["frames"] for s in spec["scenes"] if s["id"] == sid)) / FPS) if sid in starts else None
_named = [x for k in ("tension", "groove", "dip") for x in (cfg.get(k) or [])] + [cfg.get(k) for k in ("riser_into", "lift", "resolve") if cfg.get(k)] + [e.get("scene") for e in cfg.get("events", [])]
_unknown = sorted({str(x) for x in _named if x not in starts})
if _unknown: print(f"audio.json names scenes this video doesn't have (skipped): {', '.join(_unknown)}. Write audio.json for this video's scenes.", file=sys.stderr)
# F and sec give None for what the cut list doesn't show: it isn't played
# The editor's sound settings (timeline.sound): volume (percent, 0-150), mute, and for a voice line or an effect a
# shift in frames within its scene; fades for the music. Only with the cut list the server asked for. STEMS: write
# each part on its own for the editor's live preview (public/audio/stems/), with no settings applied, and no mix.
SOUND, STEMS = {}, False
def part(name):
    g = SOUND.get(name); return g if isinstance(g, dict) else {}
def item(name, key):
    got = part(name).get("lines" if name == "voice" else "items"); got = got.get(key) if isinstance(got, dict) else None
    return got if isinstance(got, dict) else {}
num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
def vol(d):
    """a setting's factor: 0 muted, else its volume (100 = as made)"""
    if d.get("mute") is True or d.get("removed") is True: return 0.0
    v = d.get("volume", 100); return v / 100 if num(v) and 0 <= v <= 150 else 1.0
def shift(d):
    s = d.get("shift", 0); return int(s) if num(s) and s == int(s) and abs(s) <= 5 * FPS else 0
def fade(d, k):
    f = d.get(k, 0); return int(f) if num(f) and f == int(f) and 0 <= f <= 10 * FPS else 0

secs = lambda ids: [x for x in map(sec, ids) if x]
for k in ("riser_into", "lift", "resolve"):
    if cfg.get(k) and sec(cfg[k]) is None: del cfg[k]

def add(buf, start, sig, pan=0.0, gain=1.0):
    i = int(start * SR); n = len(buf)
    if i >= n or i + len(sig) <= 0: return
    if i < 0: sig, i = sig[-i:], 0
    sig = sig[: n - i] * gain
    buf[i:i + len(sig), 0] += sig * (1 - pan) ** 0.5; buf[i:i + len(sig), 1] += sig * (1 + pan) ** 0.5

def env(n, a, r):
    e = np.ones(n); a, r = max(1, min(n // 2, int(a * SR))), max(1, min(n // 2, int(r * SR))); e[:a] = np.linspace(0, 1, a); e[-r:] *= np.linspace(1, 0, r); return e

# ---- sounds ----
def kick():
    n = int(0.35 * SR); tt = np.arange(n) / SR
    return np.sin(2 * np.pi * np.cumsum(50 + 90 * np.exp(-tt * 30)) / SR) * np.exp(-tt * 9)
def hat():
    n = int(0.05 * SR); return np.diff(np.r_[0, rng.standard_normal(n)]) * np.exp(-np.arange(n) / SR * 90) * 0.4
def whoosh(ln=0.35):
    n = int(ln * SR); tt = np.arange(n) / SR
    return np.convolve(rng.standard_normal(n), np.ones(24) / 24, "same") * np.sin(np.pi * tt / ln) ** 2 * 1.6
def tick(f=2400):
    n = int(0.04 * SR); tt = np.arange(n) / SR; return np.sin(2 * np.pi * f * tt) * np.exp(-tt * 120)
def pop(f=700):
    n = int(0.09 * SR); tt = np.arange(n) / SR; return np.sin(2 * np.pi * np.cumsum(f + 600 * np.exp(-tt * 40)) / SR) * np.exp(-tt * 40)
def blip(f=660):
    n = int(0.18 * SR); tt = np.arange(n) / SR; return np.sign(np.sin(2 * np.pi * f * tt)) * np.exp(-tt * 14) * 0.4
def chime(base=76):
    n = int(1.6 * SR); tt = np.arange(n) / SR
    return sum(np.sin(2 * np.pi * note(base + d) * tt) * np.exp(-tt * (3 + i)) for i, d in enumerate([0, 7, 12])) / 3
def buzz(ln=0.4):
    n = int(ln * SR); tt = np.arange(n) / SR
    return (2 * ((tt * 98) % 1) - 1) * (0.6 + 0.4 * np.sin(2 * np.pi * 22 * tt)) * np.exp(-tt * 5) * 0.35
def click():
    n = int(0.14 * SR); out = np.zeros(n)
    for st, f, g in ((0.0, 2200, 1.0), (0.085, 3000, 0.6)):
        i = int(st * SR); m = int(0.025 * SR); u = np.arange(m) / SR
        out[i:i + m] += (np.sin(2 * np.pi * f * u) * 0.6 + rng.standard_normal(m) * 0.4) * np.exp(-u * 260) * g
    m = int(0.03 * SR); u = np.arange(m) / SR; out[:m] += np.sin(2 * np.pi * 140 * u) * np.exp(-u * 120) * 0.5
    return out
def marker(ln=0.48):
    """a marker-pen swipe: band-passed felt noise dragging over paper, a soft landing thump"""
    n = int(ln * SR); tt = np.arange(n) / SR
    x = np.fft.rfft(rng.standard_normal(n)); f = np.fft.rfftfreq(n, 1 / SR)
    x[(f < 900) | (f > 4200)] *= 0.08
    body = np.fft.irfft(x, n)
    k = 18; grain = np.interp(np.linspace(0, k, n), np.arange(k + 1), rng.uniform(0.55, 1.0, k + 1))
    e = np.minimum(1, tt / 0.02) * np.minimum(1, np.maximum(0, (ln - tt) / 0.09))
    out = body * e * grain * (0.75 + 0.25 * np.sin(np.pi * tt / ln)) + np.sin(2 * np.pi * 90 * tt) * np.exp(-tt * 40) * 0.3
    return out / (np.max(np.abs(out)) or 1) * 0.6
SOUNDS = {"marker": marker, "pop": pop, "tick": tick, "whoosh": whoosh, "buzz": buzz, "chime": chime, "click": click, "thud": kick, "blip": blip}

# ---- music ----
tension = secs(cfg.get("tension", []))
for a, b in tension:  # low pulse + drone
    for k in range(int((b - a) / (BEAT / 2))):
        n = int(0.2 * SR); tt = np.arange(n) / SR; add(mus, a + k * BEAT / 2, np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 14), gain=0.5)
    n = int((b - a) * SR); tt = np.arange(n) / SR
    add(mus, a, (np.sin(2 * np.pi * 110 * tt) + 0.6 * np.sin(2 * np.pi * 116.5 * tt)) * env(n, 0.6, 0.3) * 0.06)
if cfg.get("riser_into"):
    land = sec(cfg["riser_into"])[0]; n = int(1.0 * SR); tt = np.arange(n) / SR
    add(mus, land - 1.0, (rng.standard_normal(n) * 0.22 + np.sin(2 * np.pi * np.cumsum(250 + 1300 * tt ** 2) / SR) * 0.15) * tt ** 2.2)
    add(mus, land, kick(), gain=1.2)
chords = [[57, 60, 64, 67], [53, 57, 60, 64], [48, 55, 60, 64], [55, 59, 62, 67]]
dip = secs(cfg.get("dip", []))
in_dip = lambda x: any(a <= x < b for a, b in dip)
LIFT = sec(cfg["lift"])[0] if cfg.get("lift") else DUR
RESOLVE = sec(cfg["resolve"])[0] if cfg.get("resolve") else DUR
pad_from = min([a for a, _ in secs(cfg.get("groove", []))] + ([sec(cfg["resolve"])[0]] if cfg.get("resolve") else []) + [LIFT] or [DUR])
seg = 2 * BEAT * 2
k = 0; st = pad_from
while st < LIFT:
    ch = chords[k % 4]; n = int(min(seg + 0.1, DUR - st) * SR); tt = np.arange(n) / SR
    add(mus, st, sum(np.sin(2 * np.pi * note(m) * tt) + 0.25 * np.sin(2 * np.pi * note(m) * 2.004 * tt) for m in ch) * env(n, 0.2, 0.3) / 4, gain=0.12 if in_dip(st) else 0.24)
    st += seg; k += 1
for a, b in secs(cfg.get("groove", [])):
    b = min(b, LIFT); x = a
    while x < b:
        add(mus, x, kick(), gain=0.45 if in_dip(x) else 0.65)
        if not in_dip(x): add(mus, x + BEAT / 2, hat(), pan=0.3, gain=0.4)
        x += BEAT
    for j in range(int(max(0, b - a) / (BEAT / 4))):
        if in_dip(a + j * BEAT / 4): continue
        n = int(0.14 * SR); tt = np.arange(n) / SR
        add(mus, a + j * BEAT / 4, np.sin(2 * np.pi * note(chords[int(j // 16) % 4][j % 4] + 12) * tt) * np.exp(-tt * 22), pan=0.4 * np.sin(j * 0.7), gain=0.07)
for a, b in dip:  # a low, patient pulse under the mid-video problem
    for j in range(int((b - a) / BEAT)):
        n = int(0.25 * SR); tt = np.arange(n) / SR; add(mus, a + j * BEAT, np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 10), gain=0.35)
if LIFT < DUR:  # the solution: riser, impact, bigger groove until the resolve
    n = int(2.0 * SR); tt = np.arange(n) / SR
    add(mus, LIFT - 2.0, (rng.standard_normal(n) * 0.18 + np.sin(2 * np.pi * np.cumsum(220 + 1500 * (tt / 2) ** 2) / SR) * 0.14) * (tt / 2) ** 2.4)
    n = int(1.4 * SR); tt = np.arange(n) / SR
    add(mus, LIFT, np.convolve(rng.standard_normal(n), np.ones(6) / 6, "same") * np.exp(-tt * 3.2) * 0.22); add(mus, LIFT, kick(), gain=1.4)
    prog, roots = [[53, 57, 60, 65, 69], [48, 55, 60, 64, 67], [55, 59, 62, 67, 71], [57, 60, 64, 69, 72]], [41, 36, 43, 45]  # F C G Am
    k, st = 0, LIFT
    while st < DUR:
        ch = prog[k % 4]; n = int(min(seg + 0.15, DUR - st) * SR); tt = np.arange(n) / SR
        add(mus, st, sum(np.sin(2 * np.pi * note(m) * tt) + 0.3 * np.sin(2 * np.pi * note(m) * 2.003 * tt) + 0.1 * np.sin(2 * np.pi * note(m) * 3.01 * tt) for m in ch) * env(n, 0.05, 0.25) / len(ch), gain=0.56)
        if st < RESOLVE:
            for j in range(8):
                n2 = int(0.22 * SR); t2 = np.arange(n2) / SR
                add(mus, st + j * BEAT / 2, (np.sin(2 * np.pi * note(roots[k % 4]) * t2) + 0.3 * np.sin(2 * np.pi * note(roots[k % 4]) * 2 * t2)) * np.exp(-t2 * 9), gain=0.52)
        st += seg; k += 1
    def clap():
        n = int(0.18 * SR); tt = np.arange(n) / SR; x = np.convolve(rng.standard_normal(n), [1, -1], "same")
        return x * (np.exp(-tt * 28) + 0.6 * np.exp(-np.abs(tt - 0.012) * 300) + 0.5 * np.exp(-np.abs(tt - 0.024) * 300)) * 0.35
    def ohat():
        n = int(0.16 * SR); tt = np.arange(n) / SR; return np.diff(np.r_[0, rng.standard_normal(n)]) * np.exp(-tt * 22) * 0.3
    x, i = LIFT, 0
    while x < RESOLVE:
        add(mus, x, kick(), gain=1.15)
        if i % 2: add(mus, x, clap(), gain=1.05)
        add(mus, x + BEAT / 2, ohat(), pan=-0.25, gain=0.7)
        for q in (0.25, 0.75): add(mus, x + BEAT * q, hat(), pan=0.35, gain=0.22)
        x += BEAT; i += 1
    for j in range(int(max(0, RESOLVE - LIFT) / (BEAT / 4))):
        st = LIFT + j * BEAT / 4; ch = prog[int((st - LIFT) // seg) % 4]; n = int(0.16 * SR); tt = np.arange(n) / SR; m = ch[[0, 2, 4, 3, 1, 3, 4, 2][j % 8]] + 12
        add(mus, st, (np.sin(2 * np.pi * note(m) * tt) + 0.4 * np.sin(2 * np.pi * note(m + 12) * tt)) * np.exp(-tt * 18), pan=0.45 * np.sin(j * 0.9), gain=0.15)
if cfg.get("resolve"): add(mus, sec(cfg["resolve"])[0], kick(), gain=1.1)
mus *= np.clip((DUR - t) / 1.5, 0, 1)[:, None]
def as_set(mus):
    """the person's music settings: volume, mute, fades"""
    m = part("music"); mus = mus * vol(m)
    n = min(N, int(fade(m, "fadeIn") / FPS * SR))
    if n: mus[:n] *= np.linspace(0, 1, n)[:, None]
    n = min(N, int(fade(m, "fadeOut") / FPS * SR))
    if n: mus[N - n:] *= np.linspace(1, 0, n)[:, None]
    return mus
# The music the person picked in the editor (timeline.sound.music.track; LF_MUSIC_TRACK for the preview's parts):
# (or audio.json "music.track") "none" for no music, a library track's id (placed below, once the voice lines' times are known), else the
# music composed above.
TRACK = os.environ.get("LF_MUSIC_TRACK") if STEMS else part("music").get("track") or (cfg.get("music") or {}).get("track")
TRACK = TRACK if isinstance(TRACK, str) and re.fullmatch(r"none|[A-Za-z0-9_.-]{1,80}", TRACK) else None
if TRACK == "none": mus[:] = 0
mus = as_set(mus)

# ---- sound effects ----
def effect(e):
    """one event's sound on its own (stereo), from its first sample"""
    if e["sound"] == "typing":
        step = 1 / (e.get("cps", 1.8) * FPS); out = np.zeros((int((max(0, e["chars"] - 1) * step + 0.05) * SR) + 1, 2))
        for j in range(e["chars"]): add(out, j * step, tick(rng.uniform(3000, 4200)), pan=e.get("pan", 0), gain=e.get("gain", 0.1))
        return out
    sig = SOUNDS[e["sound"]](); out = np.zeros((len(sig), 2)); add(out, 0, sig, pan=e.get("pan", 0), gain=e.get("gain", 0.5)); return out
def place(buf, start, x):
    i = int(start * SR)
    if i < 0: x, i = x[-i:], 0
    x = x[: max(0, len(buf) - i)]; buf[i:i + len(x)] += x
fx_stems = []
for e in cfg.get("events", []):
    key = f'{e["scene"]}@{e["frame"]}:{e["sound"]}'; it = item("effects", key)
    at = F(e["scene"], e["frame"] + shift(it))
    if at is None and not STEMS: continue
    x = effect(e)
    if STEMS: fx_stems.append((key, e, x))
    if at is not None: place(sfx, at, x * vol(part("effects")) * vol(it))
# the kit's sounds a person can add in the editor, at the level an effect is made at
PICKS = ("pop", "tick", "whoosh", "chime", "click", "thud", "blip")
pick = lambda name: effect({"sound": name, "gain": 0.5})

# ---- voiceover + ducking ----
VO_LUFS, VO_PEAK = -16.0, 10 ** (-1.5 / 20)

def lufs(path):
    """integrated loudness of a file (ebur128), or None when it's too short or silent to measure"""
    err = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    return float(found[-1]) if found and float(found[-1]) > -60 else None

def voice(path):
    """one VO clip at -16 LUFS by a single measured gain (true peak kept under -1.5 dB). Not ffmpeg's loudnorm:
    in its default dynamic mode, ffmpeg 5.x returns any clip under 3 s about 30 dB too quiet, which silently
    dropped short lines ("Four leaks. One platform.", the call to action) from finished videos."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ar", str(SR), "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    clip = np.frombuffer(raw, dtype="<i2").astype(float) / 32768
    level = lufs(path)
    if level is None: sys.exit(f"voice-over {path} is silent or too short to measure: record the line again")
    clip = clip * 10 ** ((VO_LUFS - level) / 20)
    peak = np.abs(clip).max() if len(clip) else 0
    if peak > VO_PEAK: clip *= VO_PEAK / peak
    rms = 20 * np.log10(max(1e-9, np.sqrt(np.mean(clip[np.abs(clip) > 1e-3] ** 2)) if np.any(np.abs(clip) > 1e-3) else 1e-9))
    if rms < VO_LUFS - 12: sys.exit(f"voice-over {path} came out at {rms:.0f} dB after levelling (want about {VO_LUFS:g}): it would be inaudible")
    return clip

# ---- the person's clips, with their own sound ----
CLIP_LUFS, CLIP_SILENT, CLIP_DIP_DB = -18.0, -45.0, -5.0

def clip_sound(path, start, seconds):
    """(stereo samples levelled to CLIP_LUFS, measured LUFS), or (None, LUFS or None) when the part has no sound
    worth playing (no audio stream, or quieter than CLIP_SILENT)"""
    cut = ["-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.0, seconds):.3f}", "-i", path, "-vn"]
    raw = subprocess.run(["ffmpeg", "-v", "error", *cut, "-ar", str(SR), "-ac", "2", "-f", "s16le", "-"], capture_output=True).stdout
    if not raw: return None, None
    err = subprocess.run(["ffmpeg", "-nostats", *cut, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    level = float(found[-1]) if found else None
    if level is None or level < CLIP_SILENT: return None, level
    x = np.frombuffer(raw, dtype="<i2").astype(float).reshape(-1, 2) / 32768 * 10 ** ((CLIP_LUFS - level) / 20)
    peak = np.abs(x).max() if len(x) else 0
    if peak > VO_PEAK: x *= VO_PEAK / peak
    n = len(x); f = min(n // 2, int(0.02 * SR))  # 20 ms fades: no click at the cut
    if f: x[:f] *= np.linspace(0, 1, f)[:, None]; x[-f:] *= np.linspace(1, 0, f)[:, None]
    return x, level

clips = np.zeros((N, 2)); clip_act = np.zeros(N); placed = []
ct = "public/audio/clips.json"
for c in (json.load(open(ct)) if os.path.exists(ct) else []):
    at = F(c["scene"], c.get("frame", 0))
    if at is None:
        placed.append({**c, "placed": False, "why": "cut away"}); continue
    if not os.path.exists(c["file"]):
        placed.append({**c, "at": round(at, 3), "placed": False, "why": "missing file"}); continue
    x, level = clip_sound(c["file"], float(c.get("from", 0)), float(c["seconds"]))
    if x is None:
        placed.append({**c, "at": round(at, 3), "placed": False, "why": "no sound", "lufs": level}); continue
    i = int(at * SR); x = x[: max(0, N - i)]
    clips[i:i + len(x)] += x; clip_act[i:i + len(x)] = 1
    placed.append({**c, "at": round(at, 3), "end": round(at + len(x) / SR, 3), "placed": True, "lufs": level,
                   "gain_db": round(CLIP_LUFS - level, 1), "music_dip_db": CLIP_DIP_DB})
clip_env = np.convolve(clip_act, np.ones(int(0.15 * SR)) / int(0.15 * SR), "same")
music_under_clip = 1 - (1 - 10 ** (CLIP_DIP_DB / 20)) * clip_env  # about -5 dB while a clip plays: both are heard
if placed:
    os.makedirs("public/audio", exist_ok=True)
    json.dump(placed, open("public/audio/clips-placed.json", "w"), indent=1)

vo = np.zeros(N); act = np.zeros(N)
vt = "public/audio/vo/timing.json"
lines = [ln for ln in (json.load(open(vt)) if os.path.exists(vt) else []) if os.path.exists(ln["file"])]
for ln in lines: ln["frame"] += shift(item("voice", ln["scene"]))  # where the person moved it, in its scene
vo_stems = [(ln, voice(ln["file"])) for ln in lines] if STEMS else []
# a line's place in the film (seconds) and its level; a line added in the editor plays from its piece's start
base_s = lambda ln: ln["t"] if "t" in ln else F(ln["scene"], ln["frame"])
at_s = lambda ln: None if base_s(ln) is None else max(base_s(ln), ln.get("wait", 0))
gain = lambda ln: vol(part("voice")) * (ln["g"] if "t" in ln else vol(item("voice", ln["scene"])))
lines = [ln for ln in lines if at_s(ln) is not None and gain(ln) > 0]
said = sorted(int(at_s(ln) * SR) for ln in lines)
for ln in lines:
    clip = voice(ln["file"]) * gain(ln)
    i = int(at_s(ln) * SR); clip = clip[: max(0, N - i)]
    vo[i:i + len(clip)] += clip; act[i:i + len(clip)] = 1
duck_env = np.convolve(act, np.ones(int(0.25 * SR)) / int(0.25 * SR), "same")
DUCK = 0.7  # how far the music dips under a voice line (x 0.3, about -10.5 dB)
MASTERED, _note = False, {}
mix = mus * 0.7 * ((1 - DUCK * duck_env) * music_under_clip)[:, None] + sfx * (1 - 0.3 * duck_env)[:, None] + np.repeat(vo[:, None], 2, axis=1) * 1.25 + clips * 1.25
mix /= (peak := max(1e-9, np.abs(mix).max() * 1.05))


os.makedirs("public/audio", exist_ok=True)
with wave.open("public/audio/raw.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((mix * 32767).astype("<i2").tobytes())
if not MASTERED:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "public/audio/raw.wav", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "public/audio/mix.wav"], check=True)
print(f"mix.wav {DUR:.3f}s · {len(cfg.get('events', []))} sfx events · {sum(c['placed'] for c in placed)} clip sounds")
