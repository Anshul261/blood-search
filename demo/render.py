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
OUTPUT = ROOT / "dist/demo"
FPS = 30
BG = (10, 10, 10)
INK = (242, 242, 242)
MUTED = (166, 166, 166)
RED = (211, 47, 47)

# Source intervals remain at 1x. Only pauses between demonstrations are trimmed.
SCENES = [
    ("intro", 3.4, None, "", ""),
    ("invoice", 4.5, 0.8, "Find the invoice.", "Search across your folders. Copy the path."),
    ("commands", 5.1, 5.5, "Stay on the keyboard.", "Type / for commands. Tab completes."),
    ("path", 4.0, 11.0, "Narrow the search.", "/path searches the full file location."),
    ("auto", 5.6, 15.2, "Keep the index fresh.", "Scheduled refresh. No resident watcher."),
    ("refresh", 6.1, 21.0, "New file. Ready to find.", "Run /refresh, then find the new file."),
    ("benchmark", 5.3, None, "", ""),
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
    droplet(image, margin + 14, 69, 26)
    text(image, "Blood Search", margin + 40, 46, 32, weight=500)
    if not portrait:
        text(image, "Blood's bfd + bgrep", width - margin, 48, 27, MUTED, anchor="ra")


def camera(name, time, portrait):
    if portrait:
        roi = (20, 120, 820, 710)
        if name == "commands":
            roi = (20, 120, 900, 780)
        if name == "path":
            roi = (20, 120, 860, 520)
    else:
        roi = (20, 120, 1100, 550)
        if name == "commands":
            roi = (20, 120, 1120, 500)
        if name == "path":
            roi = (20, 120, 1100, 500)
    if name == "auto":
        target = (340, 0, 850, 615) if portrait else (330, 260, 860, 330)
        progress = ease((time - 2.6) / .75)
        roi = tuple(a + (b-a)*progress for a, b in zip(roi, target))
    x, y, w, h = roi
    zoom = 1 + .022 * ease(time / 4)
    return x, y, w / zoom, h / zoom


def app_scene(image, scene, local_time, footage, portrait):
    width, height = image.size
    _, duration, raw_start, title, subtitle = scene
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
    text(image, "Linux / WSL2 · Generated demo files · 1× playback",
         margin, height - 64, 23 if portrait else 26, MUTED)


def intro(image, time, portrait):
    width, height = image.size
    arrival = ease(time / .9)
    center_y = height * .37
    droplet(image, width/2, center_y - 70 - (1-arrival)*115,
            140 + math.sin(min(time, 1)*math.pi)*12,
            fill=ease(time / .85), phase=time*5)
    alpha = .6 + .4*ease(time/.55)
    text(image, "Blood Search", width/2, center_y + 50 + (1-arrival)*20,
         102 if portrait else 126, weight=500, anchor="ma", alpha=alpha)
    text(image, "Built with Blood's bfd + bgrep.", width/2, center_y + 202,
         37 if portrait else 43, color=MUTED, anchor="ma",
         alpha=.5+.5*ease((time-.2)/.6))
    text(image, "Fast local file search.", width/2, center_y + 268,
         31 if portrait else 36, anchor="ma", alpha=ease((time-.45)/.6))


def benchmark(image, time, metrics, portrait):
    width, height = image.size
    header(image, width, portrait)
    margin = 64 if portrait else 120
    text(image, "100,000 demo files.", margin, 178 if portrait else 148,
         64 if portrait else 72, weight=500)
    number = f'{metrics["warm_cli_median_ms"]:.1f}'
    y = 390 if portrait else 310
    text(image, number, margin, y + (1-ease(time/.4))*24, 190 if portrait else 210,
         weight=450)
    number_width = font(190 if portrait else 210, 450).getlength(number)
    text(image, "ms", margin + number_width + 20, y + 115, 54, MUTED)
    text(image, "Median warm CLI search", margin, y + 265, 39 if portrait else 44)
    text(image, "21 runs, including Python startup.", margin, y + 338, 28 if portrait else 32, MUTED)
    if portrait:
        text(image, f'{metrics["index_mib"]:.1f} MiB filename index', margin,
             y + 420, 34, MUTED)
    else:
        text(image, f'{metrics["index_mib"]:.1f}', 1220, y + 50, 110, weight=450)
        text(image, "MiB", 1540, y + 106, 47, MUTED)
        text(image, "Filename index", 1220, y + 215, 36, MUTED)
    text(image, "Measured on Linux / WSL2 using generated filenames.",
         margin, height - 100, 24 if portrait else 28, MUTED)
    text(image, "Your files and hardware will affect the result.",
         margin, height - 62, 24 if portrait else 28, MUTED)


def outro(image, time, portrait):
    width, height = image.size
    cy = height * .29
    droplet(image, width/2, cy, 105 + 4*math.sin(min(time, 1.5)*math.pi/1.5))
    text(image, "Blood Search", width/2, cy + 110, 96 if portrait else 112,
         weight=500, anchor="ma")
    text(image, "Runs locally. No API fees.", width/2, cy + 255,
         36 if portrait else 43, anchor="ma")
    text(image, "Blood tools by Anomaly", width/2, cy + 332,
         36 if portrait else 42, anchor="ma")
    text(image, "bfd + bgrep · SQLite filename index", width/2, cy + 392,
         27 if portrait else 31, MUTED, anchor="ma")
    text(image, "@anomalyco   @opencode", width/2, cy + 458,
         31 if portrait else 35, anchor="ma")
    url_y = cy + 570 if portrait else height - 136
    text(image, "github.com/Anshul261/super_search", width/2, url_y,
         28 if portrait else 36, (145, 181, 240), anchor="ma")
    text(image, "Open source · Linux release available", width/2, url_y + 56,
         25 if portrait else 28, MUTED, anchor="ma")


def make_audio(path):
    rate = 48000
    samples = round(DURATION * rate)
    audio = np.zeros((samples, 2), dtype=np.float64)
    beat = 60 / 88
    chords = [(130.813, 155.563, 195.998), (103.826, 130.813, 155.563),
              (155.563, 195.998, 233.082), (116.541, 146.832, 174.614)]

    def add(start, signal, pan=.5):
        index = round(start * rate)
        length = min(len(signal), samples-index)
        if length <= 0:
            return
        audio[index:index+length, 0] += signal[:length] * math.sqrt(1-pan)
        audio[index:index+length, 1] += signal[:length] * math.sqrt(pan)

    for bar in range(math.ceil(DURATION / (beat*4))):
        chord = chords[bar % len(chords)]
        t = np.arange(round((beat*4 + 1) * rate)) / rate
        envelope = np.minimum(t/.7, 1) * np.exp(-np.maximum(t-beat*3, 0)/.7)
        for i, frequency in enumerate(chord):
            signal = np.sin(2*np.pi*frequency*t) + .13*np.sin(2*np.pi*frequency*2*t)
            add(bar*beat*4, signal*envelope*.013, .25 + i*.25)
        for step in range(4):
            t = np.arange(round(1.1 * rate)) / rate
            envelope = (1-np.exp(-t/.009))*np.exp(-t/0.25)
            frequency = chord[step % 3] * 4
            signal = np.sin(2*np.pi*frequency*t) + .16*np.sin(2*np.pi*frequency*2*t)
            add(bar*beat*4+step*beat, signal*envelope*.022, .3+.4*(step%2))
    timeline = np.arange(samples) / rate
    fade = np.minimum(timeline / .8, 1) * np.minimum(np.maximum(DURATION-timeline, 0)/1.3, 1)
    audio *= fade[:, None]
    audio = np.clip(audio, -.92, .92)
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes((audio * 32767).astype("<i2").tobytes())


def draw_frame(time, shape, footage, metrics):
    portrait = shape == "portrait"
    size = (1080, 1350) if portrait else (1920, 1080)
    image = Image.new("RGB", size, BG)
    scene, local = scene_at(time)
    if scene[0] == "intro":
        intro(image, local, portrait)
    elif scene[0] == "benchmark":
        benchmark(image, local, metrics, portrait)
    elif scene[0] == "outro":
        outro(image, local, portrait)
    else:
        app_scene(image, scene, local, footage, portrait)
    return image


def render(shape, output, stills=False):
    metrics = json.loads((output / "measurements.json").read_text())
    footage = Footage(output / "raw-app.mp4")
    if stills:
        times = [1.8, 5.6, 9.2, 11.6, 15.5, 21.0, 25.0, 27.2, 31.0, 36.0]
        thumbs = []
        for time in times:
            frame = draw_frame(time, shape, footage, metrics)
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
    audio = output / "original-score.wav"
    if not audio.exists():
        make_audio(audio)
    width, height = (1080, 1350) if shape == "portrait" else (1920, 1080)
    target = output / f"blood-search-demo-{shape}.mp4"
    log = (output / f"encode-{shape}.log").open("wb")
    encoder = subprocess.Popen([
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}",
        "-framerate", str(FPS), "-i", "-", "-i", str(audio),
        "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-af", "loudnorm=I=-23:TP=-2:LRA=7",
        "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-threads", "4",
        "-profile:v", "high", "-level:v", "4.2",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-t", str(DURATION), "-movflags", "+faststart",
        "-metadata", "title=Blood Search | Real local file search",
        "-metadata", "comment=Generated 100k-file corpus. App clips at 1x. Original synthesized score.",
        str(target),
    ], stdin=subprocess.PIPE, stdout=log, stderr=log)
    try:
        for frame_index in range(round(DURATION*FPS)):
            image = draw_frame(frame_index/FPS, shape, footage, metrics)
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
    args = parser.parse_args()
    render(args.format, args.output, args.stills)


if __name__ == "__main__":
    main()
