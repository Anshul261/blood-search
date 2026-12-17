#!/usr/bin/env python3
"""Edit real app footage into captioned X videos with original motion and audio."""

import argparse
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist/demo-v5"
FPS = 30
BG = (10, 10, 10)
INK = (242, 242, 242)
MUTED = (166, 166, 166)
RED = (211, 47, 47)
RED_TEXT = (255, 112, 118)
REVISION = "v5"
LOUDNESS_FILTER = "loudnorm=I=-16:TP=-1.5:LRA=7"

# Source intervals remain at 1x. Only pauses between demonstrations are trimmed.
SCENES = [
    ("intro", 5.0, None, "", ""),
    ("invoice", 4.5, 0.8, "Find the invoice.", "Search across your folders. Copy the path."),
    ("commands", 5.1, 5.5, "Stay on the keyboard.", "Type / for commands. Tab completes."),
    ("live", 4.0, 11.0, "Search live with Blood.", "/live delegates filename matching to bfd."),
    ("auto", 5.6, 15.2, "Keep the index fresh.", "Scheduled refresh. No resident watcher."),
    ("refresh", 6.1, 21.0, "New file. Ready to find.", "Run /refresh, then find the new file."),
    ("benchmark", 6.5, None, "", ""),
    ("comparison", 7.0, None, "", ""),
    ("outro", 5.0, None, "", ""),
]
DURATION = sum(scene[1] for scene in SCENES)


def ease(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


@lru_cache(maxsize=100)
def font(size, weight=400):
    result = ImageFont.truetype(str(ROOT / "assets/Geist.ttf"), size)
    result.set_variation_by_axes([weight])
    return result


def text(image, value, x, y, size, color=INK, weight=400, anchor="la", alpha=1):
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


def lines(value, size, max_width):
    result = []
    current = ""
    for word in value.split():
        candidate = (current + " " + word).strip()
        if current and font(size, 500).getlength(candidate) > max_width:
            result.append(current)
            current = word
        else:
            current = candidate
    return result + ([current] if current else [])


def paragraph(image, value, x, y, size, width, color=INK, weight=400, gap=1.16):
    wrapped = lines(value, size, width)
    for line in wrapped:
        text(image, line, x, y, size, color, weight)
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


def liquid_lettering(image, value, cx, top, size, progress=1.0, phase=0.0, color=RED):
    mask = lettering_mask(value, size, 600)
    width, height = mask.size
    layer = Image.new("RGB", mask.size, (104, 30, 35) if color == RED else color)
    if progress >= .999:
        layer.paste(color, (0, 0, width, height))
    else:
        level = height * (1-progress)
        edge = [(x, level + math.sin(x / max(width, 1) * math.pi * 4 + phase) * height*.045)
                for x in range(0, width + 3, 3)]
        ImageDraw.Draw(layer).polygon(edge + [(width, height), (0, height)], fill=color)
    image.paste(layer, (round(cx-width/2), round(top)), mask)
    return width, height


def liquid_pool(image, time, depth):
    width, height = image.size
    edge = [(x, height-depth + math.sin(x/width*math.pi*3-time*2.2)*10
             + math.sin(x/width*math.pi*7+time*1.4)*4)
            for x in range(0, width+8, 8)]
    ImageDraw.Draw(image).polygon(edge + [(width, height), (0, height)], fill=RED)


def blood_edges(image, local_time, portrait):
    """Liquid moves in the canvas margins, outside the recorded application."""
    width, height = image.size
    pulse = 1-ease(local_time/.8)
    base = (13 if portrait else 18) + pulse*18
    points = [(max(4, base + math.sin(y*.009-local_time*3.8)*6), y)
              for y in range(0, height+8, 8)]
    draw = ImageDraw.Draw(image)
    draw.polygon([(0, 0), *points, (0, height)], fill=RED)
    right = [(width-7-math.sin(y*.011+local_time*3)*4, y)
             for y in range(0, height+8, 8)]
    draw.polygon([(width, 0), *right, (width, height)], fill=(104, 22, 28))
    liquid_pool(image, local_time, 15)
    if local_time < .85:
        y = -70 + (height+140)*ease(local_time/.85)
        droplet(image, base+8, y, 42)


class Footage:
    def __init__(self, path):
        self.process = subprocess.Popen([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.index = -1
        self.frame = None
        self.size = 1920 * 1440 * 3

    def get(self, seconds):
        desired = max(0, round(seconds * FPS))
        while self.index < desired:
            raw = self.process.stdout.read(self.size)
            if len(raw) != self.size:
                raise RuntimeError(f"Footage ended before source time {seconds:.2f}s")
            self.index += 1
            if self.index == desired:
                self.frame = Image.frombytes("RGB", (1920, 1440), raw)
                column = np.asarray(self.frame.crop((0, 0, 1, 1440))).sum(axis=2).ravel()
                rows = np.flatnonzero(column > 30)
                height = int(rows[-1] + 1) if len(rows) else 0
                # Replace only the empty Xvfb desktop around the actual app window.
                self.frame.paste(BG, (1480, 0, 1920, 1440))
                self.frame.paste(BG, (0, height, 1920, 1440))
        return self.frame

    def close(self):
        self.process.stdout.close()
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=10)


def scene_at(time):
    beginning = 0.0
    for scene in SCENES:
        if time < beginning + scene[1]:
            return scene, time - beginning
        beginning += scene[1]
    return SCENES[-1], SCENES[-1][1]


def header(image, width, portrait):
    margin = 64 if portrait else 96
    droplet(image, margin + 17, 69, 38)
    text(image, "Blood Search", margin + 48, 46, 32, weight=500)
    text(image, "Blood's bfd + bgrep", width - margin, 48, 27, RED_TEXT, anchor="ra")


def camera(name, time, portrait):
    if portrait:
        roi = (20, 120, 820, 710)
        if name == "commands":
            roi = (20, 120, 900, 780)
        if name == "live":
            roi = (20, 120, 860, 520)
    else:
        roi = (20, 120, 1100, 550)
        if name == "commands":
            roi = (20, 120, 1120, 500)
        if name == "live":
            roi = (20, 120, 1100, 500)
    if name == "auto":
        target = (450, 0, 760, 615) if portrait else (440, 260, 780, 330)
        progress = ease((time - 2.6) / .75)
        roi = tuple(a + (b-a)*progress for a, b in zip(roi, target))
    x, y, w, h = roi
    zoom = 1 + .022 * ease(time / 4)
    return x, y, w / zoom, h / zoom


def app_scene(image, scene, local_time, footage, portrait):
    width, height = image.size
    _, duration, raw_start, title, subtitle = scene
    blood_edges(image, local_time, portrait)
    header(image, width, portrait)
    margin = 64 if portrait else 96
    y = 151 if portrait else 125
    title_size = 68 if portrait else 70
    title_width = width - margin * 2
    y = paragraph(image, title, margin, y, title_size, title_width, weight=500)
    paragraph(image, subtitle, margin, y + 18, 30 if portrait else 32,
              title_width, color=MUTED)
    box = (64, 420, width - 128, 770) if portrait else (140, 300, width - 280, 650)
    source = footage.get(raw_start + local_time)
    x, y, w, h = camera(scene[0], local_time, portrait)
    crop = source.crop((round(x), round(y), round(x+w), round(y+h)))
    scale = min(box[2] / crop.width, box[3] / crop.height)
    size = (round(crop.width * scale), round(crop.height * scale))
    crop = crop.resize(size, Image.Resampling.LANCZOS)
    px = round(box[0] + (box[2]-size[0])/2)
    py = round(box[1] + (box[3]-size[1])/2)
    opacity = ease(local_time / .14) * ease((duration-local_time) / .12)
    if opacity < .999:
        crop = Image.blend(Image.new("RGB", size, BG), crop, opacity)
    image.paste(crop, (px, py))
    text(image, "Native Linux / WSL2 · Demo files · 1× playback",
         margin, height - 82, 23 if portrait else 26, MUTED)


def intro(image, time, portrait, rain=None):
    width, height = image.size
    if rain is not None:
        scale = max(width/rain.width, height/rain.height)
        rain = rain.resize((round(rain.width*scale), round(rain.height*scale)),
                           Image.Resampling.LANCZOS)
        left, top = (rain.width-width)//2, (rain.height-height)//2
        rain = rain.crop((left, top, left+width, top+height))
        veil = .04+.70*ease((time-.65)/1.0)
        image.paste(Image.blend(rain, Image.new("RGB", image.size, BG), veil))
    else:
        liquid_pool(image, time, (112 if portrait else 86) * ease(time/1.3))
    arrival = ease(time/.85)
    cy = height * .235
    for delay, shift in (() if rain is not None else ((0.0, -110), (.28, 110), (.52, -54))):
        progress = (time-delay)/.8
        if 0 < progress < 1:
            droplet(image, width/2+shift*(1-ease(progress)),
                    -50+(cy+60)*ease(progress), 44*(1-.35*progress))
    if rain is None:
        droplet(image, width/2, cy-(1-arrival)*130,
                (310 if portrait else 280) + math.sin(min(time, 1)*math.pi)*18,
                fill=.12+.88*ease(time/1.1), phase=time*5)
    else:
        text(image, "Blood Search", 64 if portrait else 96, 50, 30, weight=500)
    if rain is not None and time < 1.1:
        return
    fill = .2+.8*ease((time-(1.1 if rain is not None else .2))/1.15)
    if portrait:
        liquid_lettering(image, "Blood", width/2, 525, 220, fill, time*4)
        liquid_lettering(image, "Search", width/2, 732, 126, color=INK)
        credit_y, subtitle_y = 945, 1022
    else:
        size = 166
        blood_width = lettering_mask("Blood", size, 600).width
        search_width = lettering_mask("Search", size, 600).width
        left = (width-blood_width-search_width-42)/2
        liquid_lettering(image, "Blood", left+blood_width/2, 480, size, fill, time*4)
        liquid_lettering(image, "Search", left+blood_width+42+search_width/2,
                         480, size, color=INK)
        credit_y, subtitle_y = 720, 800
    text(image, "Built with Blood's bfd + bgrep.", width/2, credit_y,
         40 if portrait else 48, color=RED_TEXT, anchor="ma")
    text(image, "Fast local file search.", width/2, subtitle_y,
         32 if portrait else 36, anchor="ma", alpha=.6+.4*ease(time/.6))


def benchmark(image, time, metrics, portrait):
    width, height = image.size
    blood_edges(image, time, portrait)
    header(image, width, portrait)
    margin = 64 if portrait else 120
    native = metrics["indexed"]["results"]["native"]["median_ms"]
    previous = metrics["indexed"]["results"]["python"]["median_ms"]
    ratio = previous/native
    text(image, "Indexed lookup.", margin, 178 if portrait else 148,
         64 if portrait else 72, weight=500)
    number = f'{native:.2f}'
    y = 390 if portrait else 310
    text(image, number, margin, y + (1-ease(time/.4))*24, 190 if portrait else 210,
         color=RED_TEXT, weight=450)
    number_width = font(190 if portrait else 210, 450).getlength(number)
    text(image, "ms", margin + number_width + 20, y + 115, 54, MUTED)
    text(image, "Median native CLI search", margin, y + 265, 39 if portrait else 44)
    text(image, f"{ratio:.1f}× faster than the Python version", margin, y + 338,
         31 if portrait else 35, INK)
    text(image, f"{previous:.2f} ms → {native:.2f} ms", margin, y + 410,
         34 if portrait else 39, RED_TEXT)
    if portrait:
        text(image, "41 runs · Same index · Identical results", margin,
             y + 495, 27, MUTED)
    else:
        text(image, f"{ratio:.1f}×", 1190, y + 50, 110, weight=450)
        text(image, "Lower CLI latency", 1190, y + 215, 36, MUTED)
    text(image, "100,000 generated files · 41 warm launches · Same SQLite index",
         margin, height - 130, 24 if portrait else 28, MUTED)
    text(image, "Includes process startup. Linux / WSL2. Hardware and files affect results.",
         margin, height - 92, 24 if portrait else 28, MUTED)


def comparison(image, time, metrics, portrait):
    width, height = image.size
    blood_edges(image, time, portrait)
    header(image, width, portrait)
    data = metrics["live"]
    values = [
        ("Blood Search live", data["results"]["blood_search_live"]["median_ms"], RED),
        ("fd 10.5.2", data["results"]["fd"]["median_ms"], (123, 123, 123)),
        ("GNU find 4.9.0", data["results"]["gnu_find"]["median_ms"], (88, 88, 88)),
    ]
    margin = 64 if portrait else 96
    y = 158 if portrait else 132
    title = f'{data["speedup_vs_fd"]:.1f}× faster live search.'
    y = paragraph(image, title, margin, y, 61 if portrait else 70, width-2*margin, weight=500)
    paragraph(image, "Versus fd. Same files. No filename index.", margin, y+20,
              29 if portrait else 33, width-2*margin, MUTED)
    max_ms = math.ceil(max(value for _, value, _ in values)/10)*10
    top = 440 if portrait else 355
    pitch = 190 if portrait else 155
    plot_width = width-2*margin
    for index, (name, value, color) in enumerate(values):
        row_y = top+index*pitch
        text(image, name, margin, row_y, 33 if portrait else 36, weight=500)
        text(image, f"{value:.2f} ms", width-margin, row_y, 33 if portrait else 36,
             INK, anchor="ra")
        bar_width = plot_width*value/max_ms
        ImageDraw.Draw(image).rectangle((margin, row_y+66, margin+bar_width, row_y+106), fill=color)
    axis_y = top+2*pitch+126
    text(image, "0", margin, axis_y, 23, MUTED)
    text(image, f"{max_ms} ms", width-margin, axis_y, 23, MUTED, anchor="ra")
    text(image, f'Also {data["speedup_vs_find"]:.2f}× faster than GNU find on this fixture.',
         margin, height-193, 28 if portrait else 30, INK)
    text(image, "100,000 generated files · Warm live scans · 41 alternating runs",
         margin, height-124, 23 if portrait else 27, MUTED)
    text(image, "Same 3 matching paths verified every run. Includes process startup.",
         margin, height-84, 23 if portrait else 27, MUTED)


def outro(image, time, portrait):
    width, height = image.size
    liquid_pool(image, time, 100 if portrait else 80)
    cy = height * (.24 if portrait else .22)
    droplet(image, width/2, cy, (260 if portrait else 220) + 9*math.sin(time*2),
            fill=.75+.25*ease(time/.7), phase=time*4)
    text(image, "Blood Search", width/2, cy + (190 if portrait else 160),
         96 if portrait else 112, color=RED_TEXT, weight=500, anchor="ma")
    text(image, "Runs locally. No API fees.", width/2, cy + (350 if portrait else 305),
         36 if portrait else 43, anchor="ma")
    text(image, "Blood tools by Anomaly", width/2, cy + (425 if portrait else 380),
         36 if portrait else 42, color=RED_TEXT, anchor="ma")
    text(image, "bfd + bgrep · SQLite filename index", width/2, cy + (488 if portrait else 443),
         27 if portrait else 31, MUTED, anchor="ma")
    text(image, "@anomalyco   @opencode", width/2, cy + (546 if portrait else 501),
         31 if portrait else 35, anchor="ma")
    text(image, "Open source · Linux release available", width/2,
         height - (229 if portrait else 169),
         25 if portrait else 28, MUTED, anchor="ma")


def make_audio(path):
    rate = 48000
    samples = round(DURATION * rate)
    audio = np.zeros((samples, 2), dtype=np.float64)
    beat = 60 / 96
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
            level = .025 if onset < 5 else .06
            pan = .25 if step % 2 else .75
            add(onset, signal*level, pan)
            add(onset+beat*.75, signal*level*.28, 1-pan)
        if start < 5 or start >= 43.8:
            continue
        for step in range(4):
            onset = start+step*beat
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
        for step in range(8):
            t = np.arange(round(.09*rate))/rate
            noise = rng.normal(0, 1, len(t))
            hat = noise-np.convolve(noise, np.ones(5)/5, mode="same")
            hat *= (1-np.exp(-t/.0007))*np.exp(-t/.012)
            add(start+step*beat/2, hat*(.024 if step % 2 else .014),
                .35 if step % 2 else .65)
    # Water texture and pitched drops accompany the opening rain.
    rain_time = np.arange(round(5*rate))/rate
    noise = rng.normal(0, 1, len(rain_time))
    soft_noise = np.convolve(noise, np.ones(9)/9, mode="same")
    rain_envelope = np.minimum(rain_time/.25, 1)*np.minimum((5-rain_time)/.8, 1)
    add(0, soft_noise*rain_envelope*.012, .5)
    for start in np.arange(.12, 4.7, .19):
        t = np.arange(round(.16*rate))/rate
        phase = 2*np.pi*(180*t + 330*(1-np.exp(-t*25))/25)
        impact = np.sin(phase)*(1-np.exp(-t*600))*np.exp(-t*35)
        add(float(start), impact*.035, float(rng.uniform(.15, .85)))
    timeline = np.arange(samples) / rate
    fade = np.minimum(timeline / .8, 1) * np.minimum(np.maximum(DURATION-timeline, 0)/1.3, 1)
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


def draw_frame(time, shape, footage, metrics, rain_dir=None):
    portrait = shape == "portrait"
    size = (1080, 1350) if portrait else (1920, 1080)
    image = Image.new("RGB", size, BG)
    scene, local = scene_at(time)
    if scene[0] == "intro":
        rain = None
        if rain_dir:
            number = min(150, 1+int(local*FPS))
            with Image.open(rain_dir / f"frame-{number:04d}.png") as source:
                rain = source.convert("RGB")
        intro(image, local, portrait, rain)
    elif scene[0] == "benchmark":
        benchmark(image, local, metrics, portrait)
    elif scene[0] == "comparison":
        comparison(image, local, metrics, portrait)
    elif scene[0] == "outro":
        outro(image, local, portrait)
    else:
        app_scene(image, scene, local, footage, portrait)
    return image


def render(shape, output, stills=False, rain_dir=None):
    metrics = {
        "indexed": json.loads((ROOT / "docs/native-measurements.json").read_text()),
        "live": json.loads((ROOT / "docs/live-comparison.json").read_text()),
    }
    footage = Footage(output / "raw-app.mp4")
    if stills:
        times = [.4, 2.8, 7.2, 10.8, 17.1, 22.6, 28.8, 32.6, 39.5, 46]
        thumbs = []
        for time in times:
            frame = draw_frame(time, shape, footage, metrics, rain_dir)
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
        "-metadata", "title=Blood Search | Real local file search",
        "-metadata", "comment=Native v0.5 app at 1x. Separate indexed and live-scan benchmarks. Generated 100k-file corpus.",
        str(target),
    ], stdin=subprocess.PIPE, stdout=log, stderr=log)
    try:
        for frame_index in range(round(DURATION*FPS)):
            image = draw_frame(frame_index/FPS, shape, footage, metrics, rain_dir)
            encoder.stdin.write(image.tobytes())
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
    parser.add_argument("--stills", action="store_true")
    parser.add_argument("--rescore", type=Path,
                        help="Replace a finished video's audio without re-encoding its picture.")
    parser.add_argument("--rain-dir", type=Path,
                        help="Blender-rendered frame-0001.png through frame-0150.png.")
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
    render(args.format, args.output, args.stills, args.rain_dir)


if __name__ == "__main__":
    main()
