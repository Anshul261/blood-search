#!/usr/bin/env python3
"""Edit the recorded app into captioned landscape and X feed videos with an original score."""

import argparse
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess
import tarfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist/demo-v7"
FPS = 30
BG = (10, 10, 10)
INK = (242, 242, 242)
MUTED = (150, 150, 150)
RED = (211, 47, 47)
RED_TEXT = (255, 112, 118)
REVISION = "v7"
LOUDNESS_FILTER = "loudnorm=I=-16:TP=-1.5:LRA=7"
SOURCE = (1920, 1440)

# (name, seconds, source start, title, subtitles as (local start, text)).
# App scenes play their source interval at 1x; only the pauses between takes are cut.
SCENES = [
    ("intro", 2.5, None, "", []),
    ("native", 4.4, None, "", []),
    ("search", 3.6, 0.5, "Find any file.", [(0, "Type a few letters. Copy the path.")]),
    ("live", 2.8, 8.8, "Search the disk live.", [(0, "/live hands filename matching to Blood's bfd.")]),
    ("labels", 5.9, 14.6, "Respect sensitivity labels.", [
        (0, "Labeled and encrypted files are marked."),
        (2.0, "/hide on leaves them out of results."),
    ]),
    ("rewrite", 5.0, None, "", []),
    ("proof", 4.4, None, "", []),
    ("small", 4.4, None, "", []),
    ("outro", 3.4, None, "", []),
]
DURATION = sum(scene[1] for scene in SCENES)
APP_SCENES = [scene[0] for scene in SCENES if scene[2] is not None]
KEYS = {"ctrl+shift+c": (("Ctrl", "Shift", "C"), "Copy path"),
        "Tab": (("Tab",), "Complete"), "Return": (("Enter",), "Run")}


def scene_start(name):
    return sum(scene[1] for scene in SCENES[:[s[0] for s in SCENES].index(name)])


def ease(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


@lru_cache(maxsize=100)
def font(size, weight=400):
    result = ImageFont.truetype(str(ROOT / "assets/Geist.ttf"), size)
    result.set_variation_by_axes([weight])
    return result


def text(image, value, x, y, size, color=INK, weight=400, anchor="la", alpha=1.0):
    if alpha <= 0:
        return
    if alpha >= .999:
        ImageDraw.Draw(image).text((round(x), round(y)), value, font=font(size, weight),
                                  fill=color, anchor=anchor)
        return
    layer = Image.new("RGBA", image.size)
    ImageDraw.Draw(layer).text((round(x), round(y)), value, font=font(size, weight),
                              fill=(*color, round(alpha * 255)), anchor=anchor)
    image.paste(layer, (0, 0), layer)


def lines(value, size, max_width, weight=500):
    result = []
    current = ""
    for word in value.split():
        candidate = (current + " " + word).strip()
        if current and font(size, weight).getlength(candidate) > max_width:
            result.append(current)
            current = word
        else:
            current = candidate
    return result + ([current] if current else [])


def paragraph(image, value, x, y, size, width, color=INK, weight=400, gap=1.16, alpha=1.0):
    for line in lines(value, size, width, weight):
        text(image, line, x, y, size, color, weight, alpha=alpha)
        y += size * gap
    return y


def bezier(a, b, c, d):
    t = np.linspace(0, 1, 32)
    return [(float((1-u)**3*a[0] + 3*(1-u)**2*u*b[0] + 3*(1-u)*u*u*c[0] + u**3*d[0]),
             float((1-u)**3*a[1] + 3*(1-u)**2*u*b[1] + 3*(1-u)*u*u*c[1] + u**3*d[1]))
            for u in t]


@lru_cache(maxsize=40)
def drop_mask(size):
    scale = size / 64
    points = []
    for curve in (
        ((32, 3), (27, 18), (12, 31), (12, 43)),
        ((12, 43), (12, 54), (21, 62), (32, 62)),
        ((32, 62), (43, 62), (52, 54), (52, 43)),
        ((52, 43), (52, 31), (37, 18), (32, 3)),
    ):
        points.extend(bezier(*curve))
    mask = Image.new("L", (size, round(size * 68 / 64)), 0)
    ImageDraw.Draw(mask).polygon([(x*scale, y*scale) for x, y in points], fill=255)
    return mask


def droplet(image, cx, cy, size, fill=1.0, phase=0.0, alpha=1.0):
    large = max(8, round(size * 2))
    mask = drop_mask(large)
    width, height = mask.size
    layer = Image.new("RGB", mask.size, (55, 24, 24))
    if fill >= .999:
        layer.paste(RED, (0, 0, width, height))
    else:
        level = height * (1 - fill)
        wave_points = [(x, level + math.sin(x / width * math.pi * 3 + phase) * 5)
                       for x in range(width + 1)]
        ImageDraw.Draw(layer).polygon(wave_points + [(width, height), (0, height)], fill=RED)
    layer = layer.resize((round(size), round(size * 68 / 64)), Image.Resampling.LANCZOS)
    mask = mask.resize(layer.size, Image.Resampling.LANCZOS)
    if alpha < 1:
        mask = mask.point(lambda p: round(p * alpha))
    image.paste(layer, (round(cx - layer.width / 2), round(cy - layer.height / 2)), mask)


@lru_cache(maxsize=24)
def lettering_mask(value, size, weight):
    face = font(size, weight)
    mask = Image.new("L", (math.ceil(face.getlength(value)) + 12, size * 2))
    ImageDraw.Draw(mask).text((4, 0), value, font=face, fill=255)
    return mask.crop(mask.getbbox())


def liquid_lettering(image, value, cx, top, size, progress=1.0, phase=0.0, color=RED, alpha=1.0):
    mask = lettering_mask(value, size, 600)
    width, height = mask.size
    layer = Image.new("RGB", mask.size, (70, 22, 26) if color == RED else color)
    if progress >= .999:
        layer.paste(color, (0, 0, width, height))
    else:
        level = height * (1-progress)
        edge = [(x, level + math.sin(x / max(width, 1) * math.pi * 4 + phase) * height*.045)
                for x in range(0, width + 3, 3)]
        ImageDraw.Draw(layer).polygon(edge + [(width, height), (0, height)], fill=color)
    if alpha < 1:
        mask = mask.point(lambda p: round(p * alpha))
    image.paste(layer, (round(cx-width/2), round(top)), mask)
    return width, height


def wordmark(image, cx, top, size, progress, phase, alpha=1.0, search_alpha=None):
    """'Blood' fills with liquid; 'Search' sits beside it in white. Returns the centre of 'Blood'."""
    blood = lettering_mask("Blood", size, 600).width
    search = lettering_mask("Search", size, 600).width
    gap = size * .25
    left = cx - (blood + gap + search) / 2
    liquid_lettering(image, "Blood", left + blood/2, top, size, progress, phase, alpha=alpha)
    liquid_lettering(image, "Search", left + blood + gap + search/2, top, size, color=INK,
                     alpha=alpha if search_alpha is None else search_alpha)
    return left + blood/2


class Footage:
    """Reads the recording in order and returns the app window cut from the Xvfb desktop."""

    def __init__(self, path):
        self.process = subprocess.Popen([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.index = -1
        self.window = None
        self.size = SOURCE[0] * SOURCE[1] * 3

    def get(self, seconds):
        desired = max(0, round(seconds * FPS))
        while self.index < desired:
            raw = self.process.stdout.read(self.size)
            if len(raw) != self.size:
                raise RuntimeError(f"Footage ended before source time {seconds:.2f}s")
            self.index += 1
            if self.index == desired:
                frame = np.frombuffer(raw, np.uint8).reshape(SOURCE[1], SOURCE[0], 3)
                # The window sits at (0, 0) on a black desktop with no window manager.
                rows = np.flatnonzero(frame[:, 4].sum(axis=1) > 30)
                columns = np.flatnonzero(frame[4].sum(axis=1) > 30)
                self.window = Image.fromarray(frame[:rows[-1]+1, :columns[-1]+1].copy())
        return self.window

    def close(self):
        self.process.stdout.close()
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=10)


@lru_cache(maxsize=16)
def window_masks(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0]-1, size[1]-1), radius, fill=255)
    pad = 60
    shadow = Image.new("L", (size[0]+pad*2, size[1]+pad*2), 0)
    ImageDraw.Draw(shadow).rounded_rectangle((pad, pad+14, pad+size[0], pad+size[1]+14), radius, fill=150)
    return mask, shadow.filter(ImageFilter.GaussianBlur(28)), pad


def place_window(image, window, x, y, scale, alpha):
    size = (round(window.width * scale), round(window.height * scale))
    picture = window.resize(size, Image.Resampling.LANCZOS)
    mask, shadow, pad = window_masks(size, round(22 * scale / .8))
    if alpha < 1:
        mask = mask.point(lambda p: round(p * alpha))
        shadow = shadow.point(lambda p: round(p * alpha))
    image.paste((0, 0, 0), (round(x)-pad, round(y)-pad), shadow)
    image.paste(picture, (round(x), round(y)), mask)
    outline = Image.new("RGBA", size)
    ImageDraw.Draw(outline).rounded_rectangle((0, 0, size[0]-1, size[1]-1), round(22 * scale / .8),
                                              outline=(255, 255, 255, round(34 * alpha)), width=2)
    image.paste(outline, (round(x), round(y)), outline)


def brand(image, x, y, alpha=1.0):
    droplet(image, x + 14, y + 20, 30, alpha=alpha)
    text(image, "Blood Search", x + 40, y + 4, 28, weight=500, alpha=alpha)


def keycaps(image, x, y, keys, label, alpha, size):
    if alpha <= 0:
        return
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    face = font(size, 500)
    a = round(255 * alpha)
    for key in keys:
        width = face.getlength(key) + size * 1.1
        draw.rounded_rectangle((x, y, x + width, y + size * 1.9), size * .35,
                               fill=(34, 34, 34, a), outline=(90, 90, 90, a), width=2)
        draw.text((x + width/2, y + size * .95), key, font=face, fill=(*INK, a), anchor="mm")
        x += width + size * .4
    draw.text((x + size * .3, y + size * .95), label, font=font(size), fill=(*MUTED, a), anchor="lm")
    image.paste(layer, (0, 0), layer)


def app_scene(image, scene, local, footage, events, offset, portrait):
    width, height = image.size
    name, duration, source, title, subtitles = scene
    first, last = name == APP_SCENES[0], name == APP_SCENES[-1]
    caption = ease(local / .3) * ease((duration - local) / .2)
    window_alpha = (ease(local / .35) if first else 1) * (ease((duration - local) / .3) if last else 1)
    rise = (1 - ease(local / .45)) * 24 if first else 0
    window = footage.get(source + local + offset)
    if portrait:
        brand(image, 54, 52)
        text(image, "Real app · 1× speed", width - 54, 58, 22, MUTED, anchor="ra")
        y = paragraph(image, title, 54, 118, 60, width - 108, weight=500, alpha=caption)
        caption_x, subtitle_y, subtitle_width = 54, y + 4, width - 108
        scale, wx, wy = .9, 54, 262 + rise
        keys_y, footer = 1252, None
    else:
        brand(image, 110, 84)
        y = paragraph(image, title, 110, 360, 66, 640, weight=500, alpha=caption)
        caption_x, subtitle_y, subtitle_width = 110, y + 14, 640
        scale, wx, wy = .9, 1920 - 100 - 972, 70 + rise
        keys_y, footer = y + 150, (110, height - 70)
    for index, (start, value) in enumerate(subtitles):
        end = subtitles[index + 1][0] if index + 1 < len(subtitles) else duration
        if start <= local < end:
            paragraph(image, value, caption_x, subtitle_y, 32, subtitle_width, MUTED,
                      alpha=caption * ease((local - start) / .25))
    place_window(image, window, wx, wy, scale, window_alpha)
    now = source + local
    for event in events:
        if event["kind"] == "key" and event["value"] in KEYS and 0 <= now - event["time"] < 1.3:
            age = now - event["time"]
            keys, label = KEYS[event["value"]]
            keycaps(image, caption_x, keys_y, keys, label,
                    caption * ease(age / .12) * ease((1.3 - age) / .3), 26)
    if footer:
        text(image, "Real app at 1× speed · Generated demo files", *footer, 22, MUTED, alpha=window_alpha)


def intro(image, time, portrait, duration):
    """The wordmark is on screen from the first frame; a drop lands in 'Blood' and fills it."""
    width, height = image.size
    impact = .45
    out = ease((duration - time) / .25)
    fill = ease((time - impact) / .9)
    search_alpha = (.5 + .5 * ease(time / .8)) * out
    if portrait:
        size, top, blood_x = 200, height * .40 - 150, width / 2
        tag_y = height * .40 + 250
    else:
        size, top = 150, height * .42 - 70
        blood = lettering_mask("Blood", size, 600).width
        blood_x = width/2 - (blood + size*.25 + lettering_mask("Search", size, 600).width)/2 + blood/2
        tag_y = height * .42 + 140
    landing = top + size * .45
    for delay in (0, .16):  # Ripples spread behind the lettering from where the drop lands.
        ring = time - impact - delay
        if 0 < ring < .9:
            r = 30 + ring * (420 if portrait else 620)
            layer = Image.new("RGBA", image.size)
            ImageDraw.Draw(layer).ellipse((blood_x - r, landing - r*.3, blood_x + r, landing + r*.3),
                                          outline=(*RED, round(170 * (1 - ring/.9) * out)), width=4)
            image.paste(layer, (0, 0), layer)
    if portrait:
        liquid_lettering(image, "Blood", blood_x, top, size, fill, time*4, alpha=out)
        liquid_lettering(image, "Search", width/2, height * .40 + 60, 120, color=INK, alpha=search_alpha)
    else:
        wordmark(image, width/2, top, size, fill, time*4, out, search_alpha)
    if time < impact:
        droplet(image, blood_x, -80 + (landing + 80) * (time / impact) ** 2, 64)
    text(image, "Find any file in milliseconds.", width/2, tag_y, 44 if portrait else 46,
         anchor="ma", alpha=ease((time - 1.0) / .35) * out)
    text(image, "Now Blood native.", width/2, tag_y + 70, 32 if portrait else 34,
         RED_TEXT, anchor="ma", alpha=ease((time - 1.25) / .35) * out)


def facts(deb, index_bytes):
    """Sizes come from the package itself and line counts from the sources."""
    with subprocess.Popen(["dpkg-deb", "--fsys-tarfile", str(deb)], stdout=subprocess.PIPE) as process:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            files = {Path(member.name).name: member.size for member in archive if member.isfile()}
    return {"download": deb.stat().st_size, "installed": sum(files.values()), "index": index_bytes,
            "command": files["blood-search"], "launcher": files["blood-search-ui"],
            "lines": sum(len(path.read_text().splitlines()) for path in (ROOT / "blood").glob("[a-z]*/*.blood"))}


def native(image, time, sizes, portrait, duration):
    width, height = image.size
    alpha = ease(time / .3) * ease((duration - time) / .25)
    margin = 66 if portrait else 160
    brand(image, margin, 56 if portrait else 84, alpha)
    size = 118 if portrait else 150
    top = 170 if portrait else 190
    mask = lettering_mask("Blood native.", size, 600)
    liquid_lettering(image, "Blood native.", margin + mask.width/2, top, size, ease((time - .1) / .9), time*4, alpha=alpha)
    y = top + mask.height + (40 if portrait else 44)
    text(image, f"{sizes['lines']:,} lines of Blood. 0 lines of C++.", margin, y, 42 if portrait else 46, weight=500,
         alpha=alpha * ease((time - .5) / .3))
    rows = [("Search command", "Blood"), ("Launcher", "Blood"), ("Office label reader", "Blood"),
            ("Live search: bfd + bgrep", "Blood")]
    first, pitch = y + (130 if portrait else 120), 116 if portrait else 86
    for index, (name, language) in enumerate(rows):
        shown = alpha * ease((time - .8 - index*.18) / .3)
        row = first + index*pitch
        droplet(image, margin + 16, row + 22, 28, alpha=shown)
        text(image, name, margin + 54, row, 36, weight=500, alpha=shown)
        text(image, language, width - margin if portrait else margin + 760, row, 36, RED_TEXT, weight=500, anchor="ra",
             alpha=shown)
    paragraph(image, "SQLite and GTK 3 are the system's own C libraries.", margin, height - (130 if portrait else 100), 24,
              width - 2*margin, MUTED, alpha=alpha)


def small(image, time, sizes, portrait, duration):
    width, height = image.size
    alpha = ease(time / .3) * ease((duration - time) / .25)
    margin = 66 if portrait else 160
    brand(image, margin, 56 if portrait else 84, alpha)
    y = paragraph(image, f"The whole app is a {sizes['download']/1e6:.0f} MB download.", margin, 150 if portrait else 190,
                  72 if portrait else 80, width - 2*margin, weight=500, alpha=alpha)
    text(image, "Search, launcher, label reader, bfd and bgrep.", margin, y + 12, 32 if portrait else 34, MUTED, alpha=alpha)
    cards = [(f"{sizes['command']/1e3:.0f} KB", "Search command"), (f"{sizes['launcher']/1e3:.0f} KB", "Launcher"),
             (f"{sizes['index']/1e6:.0f} MB", "Index of these 100,000 files")]
    for index, (value, label) in enumerate(cards):
        shown = alpha * ease((time - .4 - index*.2) / .35)
        x, row = (margin, 480 + index*220) if portrait else (margin + index*(width - 2*margin)/3, 500)
        text(image, value, x, row, 116 if portrait else 120, weight=600, alpha=shown)
        text(image, label, x + 4, row + (138 if portrait else 150), 32 if portrait else 34, MUTED, alpha=shown)
    paragraph(image, f"{sizes['installed']/1e6:.1f} MB installed. Uses the system's SQLite and GTK 3. Longer paths make a larger index.", margin,
              height - (130 if portrait else 100), 24, width - 2*margin, MUTED, alpha=alpha)


def rewrite(image, time, versions, portrait, duration):
    """C++ and Blood medians. Each pair is drawn against its own C++ time."""
    width, height = image.size
    alpha = ease(time / .3) * ease((duration - time) / .25)
    margin = 66 if portrait else 160
    results = versions["results"]
    best = max(value["cpp"]["median_ms"] / value["blood"]["median_ms"] for value in results.values())
    brand(image, margin, 56 if portrait else 84, alpha)
    y = paragraph(image, f"Up to {math.floor(best * 2) / 2:g}× faster than our C++ version.", margin, 130 if portrait else 160,
                  64 if portrait else 76, width - 2*margin, weight=500, alpha=alpha)
    paragraph(image, f"C++ before, Blood now. Same results on {versions['files']:,} files.", margin, y + 10,
              32 if portrait else 34, width - 2*margin, MUTED, alpha=alpha)
    top, pitch = (400, 196) if portrait else (360, 148)
    plot = width - 2*margin
    rows = [("Search: two letters", "two_letters"), ("Search: common name", "common_name"),
            ("Search: rare name", "rare_name"), ("Build the index", "index_build")]
    for index, (name, key) in enumerate(rows):
        row = top + index*pitch
        cpp, blood = (results[key][program]["median_ms"] for program in ("cpp", "blood"))
        digits = 0 if cpp >= 100 else 1 if cpp >= 10 else 2
        size = 32 if portrait else 34
        text(image, name, margin, row, size, weight=500, alpha=alpha)
        after = f"{blood:,.{digits}f} ms"
        text(image, after, width - margin, row, size, RED_TEXT, weight=500, anchor="ra", alpha=alpha)
        text(image, f"{cpp:,.{digits}f} ms  →", width - margin - font(size, 500).getlength(after) - 16, row, size,
             MUTED, anchor="ra", alpha=alpha)
        bars = Image.new("RGBA", image.size)
        for line, (share, color) in enumerate(((1, (95, 95, 95)), (blood / cpp, RED))):
            grow = ease((time - .35 - index*.12 - line*.35) / .6)
            if grow > 0:
                y = row + 54 + line*26
                ImageDraw.Draw(bars).rounded_rectangle((margin, y, margin + max(8, plot*share*grow), y + 20), 6,
                                                       fill=(*color, round(255 * alpha)))
        image.paste(bars, (0, 0), bars)
    footnote = (f"Medians of {versions['runs']} warm runs, {versions['index_builds']} for the index. "
                "Each pair is drawn relative to C++.")
    paragraph(image, footnote, margin, height - (130 if portrait else 90), 24, width - 2*margin, MUTED, alpha=alpha)


def proof(image, time, live, portrait, duration):
    width, height = image.size
    alpha = ease(time / .3) * ease((duration - time) / .25)
    margin = 66 if portrait else 160
    results = live["results"]
    values = [
        ("Blood Search /live", results["blood_search_live"]["median_ms"], RED),
        ("fd 10.5.2", results["fd"]["median_ms"], (120, 120, 120)),
        ("GNU find 4.9.0", results["gnu_find"]["median_ms"], (82, 82, 82)),
    ]
    brand(image, margin, 56 if portrait else 84, alpha)
    y = paragraph(image, f'{live["speedup_vs_fd"]:.1f}× faster than fd.', margin, 150 if portrait else 190,
                  72 if portrait else 80, width - 2*margin, weight=500, alpha=alpha)
    paragraph(image, "Live filename search across 100,000 files. No index.", margin, y + 12,
              32 if portrait else 34, width - 2*margin, MUTED, alpha=alpha)
    top, pitch = (480, 190) if portrait else (440, 150)
    plot = width - 2*margin
    scale = plot / (math.ceil(max(v for _, v, _ in values) / 10) * 10)
    for index, (name, value, color) in enumerate(values):
        grow = ease((time - .35 - index*.18) / .7)
        row = top + index*pitch
        text(image, name, margin, row, 34 if portrait else 36, weight=500, alpha=alpha)
        text(image, f"{value*grow:.1f} ms", width - margin, row, 34 if portrait else 36,
             INK if index == 0 else MUTED, weight=500, anchor="ra", alpha=alpha)
        bar = Image.new("RGBA", image.size)
        ImageDraw.Draw(bar).rounded_rectangle(
            (margin, row + 58, margin + max(8, value * scale * grow), row + 98), 8,
            fill=(*color, round(255 * alpha)))
        image.paste(bar, (0, 0), bar)
    note = top + 3*pitch + (10 if portrait else 0)
    text(image, f'Also {live["speedup_vs_find"]:.1f}× faster than GNU find.', margin, note,
         30 if portrait else 32, alpha=alpha * ease((time - 1.5) / .4))
    footnote = f"Median of {live['runs']} warm runs · same 3 paths checked every run · includes process startup"
    paragraph(image, footnote, margin, height - (130 if portrait else 100), 24, width - 2*margin, MUTED,
              alpha=alpha)


def outro(image, time, portrait, duration):
    width, height = image.size
    out = ease((duration - time) / .45)
    cy = height * (.30 if portrait else .27)
    droplet(image, width/2, cy + math.sin(time * 2.4) * 6, (170 if portrait else 150) * (.85 + .15*ease(time/.5)),
            fill=.55 + .45*ease(time/1.2), phase=time*4, alpha=ease(time/.15) * out)
    top = cy + (150 if portrait else 130)
    wordmark(image, width/2, top, 96 if portrait else 110, 1, 0, alpha=ease((time - .05)/.3) * out)
    step = 70 if portrait else 72
    rows = [("Fast local file search for Linux.", 40, INK),
            ("Written in Blood, with bfd + bgrep by Anomaly", 32, RED_TEXT),
            ("@anomalyco   @opencode", 30, MUTED)]
    y = top + (170 if portrait else 190)
    for index, (value, size, color) in enumerate(rows):
        text(image, value, width/2, y + index*step, size, color, anchor="ma",
             alpha=ease((time - .3 - index*.15)/.3) * out)
    text(image, "Open source · .deb for Ubuntu 22.04 and 24.04", width/2, height - (120 if portrait else 90),
         24, MUTED, anchor="ma", alpha=ease((time - 1.0)/.4) * out)


def make_audio(path):
    rate = 48000
    samples = round(DURATION * rate)
    audio = np.zeros((samples, 2), dtype=np.float64)
    beat = 60 / 96
    beat_in, beat_out = scene_start("native"), scene_start("outro")
    chords = [(130.813, 155.563, 195.998), (103.826, 130.813, 155.563),
              (155.563, 195.998, 233.082), (116.541, 146.832, 174.614)]
    rng = np.random.default_rng(49)

    def add(start, signal, pan=.5):
        index = round(start * rate)
        length = min(len(signal), samples-index)
        if length <= 0:
            return
        audio[index:index+length, 0] += signal[:length] * math.sqrt(1-pan)
        audio[index:index+length, 1] += signal[:length] * math.sqrt(pan)

    for bar in range(math.ceil(DURATION / (beat*4))):
        start = bar*beat*4
        chord = chords[(bar//2) % len(chords)]
        t = np.arange(round((beat*4 + 1.5) * rate)) / rate
        envelope = np.minimum(t/.5, 1) * np.exp(-np.maximum(t-beat*3, 0)/.8)
        for i, frequency in enumerate(chord):
            signal = np.sin(2*np.pi*frequency*t)
            signal += .3*np.sin(2*np.pi*frequency*1.003*t)
            signal += .15*np.sin(2*np.pi*frequency*2*t)
            add(start, signal*envelope*.038, .2 + i*.3)
        for step in range(8):
            onset = start+step*beat/2
            t = np.arange(round(.9*rate))/rate
            envelope = (1-np.exp(-t/.008))*np.exp(-t/.16)
            frequency = chord[(0, 1, 2, 1, 0, 2, 1, 2)[step]]*4
            signal = (np.sin(2*np.pi*frequency*t)
                      + .2*np.sin(2*np.pi*frequency*2*t))*envelope
            level = .025 if onset < beat_in else .06
            pan = .25 if step % 2 else .75
            add(onset, signal*level, pan)
            add(onset+beat*.75, signal*level*.28, 1-pan)
        for step in range(4):
            onset = start+step*beat
            if onset < beat_in or onset >= beat_out:
                continue
            # A pitched kick and harmonic bass stay audible on small speakers.
            t = np.arange(round(.34*rate))/rate
            phase = 2*np.pi*(48*t+95*.022*(1-np.exp(-t/.022)))
            kick = np.sin(phase)*(1-np.exp(-t/.001))*np.exp(-t/.075)
            add(onset, kick*.31)
            t = np.arange(round(.47*rate))/rate
            frequency = chord[0]/2
            bass = sum(np.sin(2*np.pi*frequency*h*t)/h for h in range(1, 5))
            bass *= (1-np.exp(-t/.025))*np.exp(-t/.18)
            add(onset+.04, bass*.095)
            if step % 2:
                t = np.arange(round(.18*rate))/rate
                noise = rng.normal(0, 1, len(t))
                snap = noise-np.convolve(noise, np.ones(15)/15, mode="same")
                snap *= (1-np.exp(-t/.001))*np.exp(-t/.026)
                add(onset, snap*.065, .55)
            for half in (0, .5):
                t = np.arange(round(.09*rate))/rate
                noise = rng.normal(0, 1, len(t))
                hat = noise-np.convolve(noise, np.ones(5)/5, mode="same")
                hat *= (1-np.exp(-t/.0007))*np.exp(-t/.012)
                add(onset+half*beat, hat*(.024 if half else .014), .35 if half else .65)
    # One falling drop lands as the opening title appears.
    t = np.arange(round(.5*rate))/rate
    phase = 2*np.pi*(150*t + 700*(1-np.exp(-t*30))/30)
    add(.55, np.sin(phase)*(1-np.exp(-t*800))*np.exp(-t*9)*.22)
    t = np.arange(round(1.2*rate))/rate
    add(.55, np.sin(2*np.pi*55*t)*np.exp(-t*3.2)*.25)
    timeline = np.arange(samples) / rate
    fade = np.minimum(timeline / .3, 1) * np.minimum(np.maximum(DURATION-timeline, 0)/1.2, 1)
    audio *= fade[:, None]
    audio = np.tanh(audio*1.2)
    peak = np.max(np.abs(audio))
    if peak:
        audio *= .88/peak
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes((audio * 32767).astype("<i2").tobytes())


def scene_at(time):
    beginning = 0.0
    for scene in SCENES:
        if time < beginning + scene[1]:
            return scene, time - beginning
        beginning += scene[1]
    return SCENES[-1], SCENES[-1][1]


def draw_frame(time, shape, footage, events, offset, live, versions, sizes):
    portrait = shape == "portrait"
    image = Image.new("RGB", (1080, 1350) if portrait else (1920, 1080), BG)
    scene, local = scene_at(time)
    if scene[0] == "intro":
        intro(image, local, portrait, scene[1])
    elif scene[0] == "native":
        native(image, local, sizes, portrait, scene[1])
    elif scene[0] == "small":
        small(image, local, sizes, portrait, scene[1])
    elif scene[0] == "rewrite":
        rewrite(image, local, versions, portrait, scene[1])
    elif scene[0] == "proof":
        proof(image, local, live, portrait, scene[1])
    elif scene[0] == "outro":
        outro(image, local, portrait, scene[1])
    else:
        app_scene(image, scene, local, footage, events, offset, portrait)
    return image


def render(shape, output, deb, stills=False):
    live = json.loads((ROOT / "docs/live-comparison.json").read_text())
    versions = json.loads((ROOT / "docs/cpp-vs-blood.json").read_text())
    events = json.loads((output / "recording-events.json").read_text())
    # Event times count from the recorder's clock; this is where that clock's zero sits in the video.
    recording = json.loads((output / "native-recording.json").read_text())
    offset = recording["event_zero_in_video"]
    sizes = facts(deb, recording["index_before_recording"]["bytes"])
    footage = Footage(output / "raw-app.mkv")
    if stills:
        times = [scene_start(n) + d for n, d in (("intro", 1.8), ("native", 2.8), ("search", 2.9), ("live", 2.0),
                 ("labels", 1.6), ("labels", 5.4), ("rewrite", 2.8), ("proof", 2.5), ("small", 2.5), ("outro", 1.8))]
        thumbs = []
        for time in times:
            frame = draw_frame(time, shape, footage, events, offset, live, versions, sizes)
            frame.save(output / f"{shape}-{time:04.1f}.png")
            frame.thumbnail((480, 600))
            thumbs.append((time, frame))
        cell_w, cell_h = 500, (635 if shape == "portrait" else 310)
        sheet = Image.new("RGB", (cell_w*5, cell_h*2), (30, 30, 30))
        for i, (time, frame) in enumerate(thumbs):
            x, y = (i % 5)*cell_w, (i // 5)*cell_h
            sheet.paste(frame, (x, y+30))
            ImageDraw.Draw(sheet).text((x+8, y+4), f"{time:.1f}s", font=font(20), fill=INK)
        sheet.save(output / f"{shape}-storyboard.jpg", quality=92)
        footage.close()
        return
    audio = output / f"original-score-{REVISION}.wav"
    if not audio.exists():
        make_audio(audio)
    width, height = (1080, 1350) if shape == "portrait" else (1920, 1080)
    target = output / f"blood-search-demo-{shape}-{REVISION}.mp4"
    log = (output / f"encode-{shape}-{REVISION}.log").open("wb")
    encoder = subprocess.Popen([
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}",
        "-framerate", str(FPS), "-i", "-", "-i", str(audio),
        "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-af", LOUDNESS_FILTER,
        "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-threads", "4",
        "-profile:v", "high", "-level:v", "4.2",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-t", str(DURATION), "-movflags", "+faststart",
        "-metadata", "title=Blood Search | Fast local file search for Linux",
        "-metadata", "comment=Native app recorded at 1x on generated demo files. Benchmarks from docs/cpp-vs-blood.json and docs/live-comparison.json.",
        str(target),
    ], stdin=subprocess.PIPE, stdout=log, stderr=log)
    try:
        for frame_index in range(round(DURATION*FPS)):
            encoder.stdin.write(draw_frame(frame_index/FPS, shape, footage, events, offset, live, versions, sizes).tobytes())
        encoder.stdin.close()
        if encoder.wait(timeout=120):
            raise RuntimeError(f"Video encoding failed; see {log.name}")
    finally:
        footage.close()
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()
        log.close()
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("portrait", "landscape"), default="portrait")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--deb", type=Path, help="The .deb whose sizes the video shows")
    parser.add_argument("--stills", action="store_true")
    parser.add_argument("--rescore", type=Path,
                        help="Replace a finished video's audio without re-encoding its picture.")
    args = parser.parse_args()
    if args.rescore:
        args.output.mkdir(parents=True, exist_ok=True)
        audio = args.output / f"original-score-{REVISION}.wav"
        make_audio(audio)
        target = args.output / f"blood-search-demo-{args.format}-{REVISION}.mp4"
        if args.rescore.resolve() == target.resolve():
            parser.error("The source video and output must be different files.")
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
            "-i", str(args.rescore), "-i", str(audio),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-af", LOUDNESS_FILTER, "-c:a", "aac", "-b:a", "192k",
            "-ar", "48000", "-ac", "2", "-t", str(DURATION),
            "-movflags", "+faststart", str(target),
        ], check=True)
        print(target)
        return
    if not args.deb:
        parser.error("Pass --deb with the package to measure.")
    render(args.format, args.output, args.deb, args.stills)


if __name__ == "__main__":
    main()
