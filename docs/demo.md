# Demo video and comparison methods

The current demo (v7) is **36.4 seconds** long. It records the Blood build of the
app on a generated 100,000-file home folder.

| Scene | Length | What it shows |
| --- | ---: | --- |
| Opening | 2.5 s | Wordmark and tagline |
| Blood native | 4.4 s | Lines of Blood, and the parts written in it |
| Search | 3.6 s | `invoice`, select, copy the path |
| Live search | 2.8 s | `/live invoice` through Blood's bfd |
| Labels | 5.9 s | Marked results, `/hide on`, the same search again |
| C++ and Blood | 5.0 s | Medians for three searches and the index build |
| fd and GNU find | 4.4 s | Live-scan medians |
| Size | 4.4 s | Download, programs and index |
| Outro | 3.4 s | Name and credits |

Outputs: `blood-search-demo-landscape-v7.mp4` (1920 × 1080) and
`blood-search-demo-portrait-v7.mp4` (1080 × 1350, for the X feed). Both use H.264
High, 30 fps, AAC stereo, BT.709 color and MP4 fast start.

What changed from v6:

- The footage shows the Blood launcher. v6 showed the C++ one.
- New scenes cover the rewrite, the C++ comparison and the size.
- The fd and GNU find numbers were measured again with the Blood build.
- The slash-command scene is out and the labels scene is shorter.

Sizes come from the `.deb` passed to the renderer, and the line count from the
sources in `blood/`, so they match the build that was recorded. SQLite and GTK 3 are
C libraries from the system, and the video says so.

Application footage plays at 1×. Only the pauses between takes are cut.

## Background music

The original 96 BPM electronic score combines sustained chords, a repeating
melody, bass, kick and light percussion. The beat runs from the second scene
until the outro. One falling drop sound marks the opening. The mix targets
-16 LUFS with a -1.5 dBTP ceiling. It uses no third-party samples.

## Indexed lookup

This is the published native-vs-Python application benchmark. The video no
longer shows it. The native build here was the C++ version:

| Implementation | Median |
| --- | ---: |
| Python v0.4 reference | 24.62 ms |
| Native v0.5 CLI | 1.26 ms |

The measured ratio is **19.5×**. There were 41 alternating warm launches against
the same SQLite file with 100,000 generated filenames. Timings include process
startup, and output bytes matched. See [all measurements](native-measurements.json)
and [`benchmarks/native.py`](../benchmarks/native.py).

This comparison does not compare an indexed lookup to a filesystem walk.

## C++ and Blood

[`benchmarks/cpp_vs_blood.py`](../benchmarks/cpp_vs_blood.py) runs the last C++ build
(commit `3a1cab7`) and the packaged Blood build on the demo's generated files.

| Task | Matches | C++ | Blood |
| --- | ---: | ---: | ---: |
| `find py` | 15,110 | 40.35 ms | 11.22 ms |
| `find img --name` | 8,268 | 7.05 ms | 2.05 ms |
| `find invoice` | 3 | 1.00 ms | 0.71 ms |
| `index` | | 428 ms | 374 ms |

Each search ran 41 times per program in random order after two warmup rounds, and
the index was built five times. Startup is included. Every search returned the same
bytes, and both indexes have the same fingerprint and size. These times are for the
command. The launcher runs each search as its own process, so its displayed time on
small searches is higher than in the C++ launcher.
See [raw samples](cpp-vs-blood.json).

The gain depends on the paths. The video says "up to 3.5×" because three runs on the
short demo paths gave 3.5× to 3.6× for `py`. The same files in a folder with a path
about 100 characters longer gave 4.4× to 4.6×, and an index of 30.5 MB instead of
10.8 MB.

## Live filename search

This separate test measures fresh filesystem walks with warm OS caches.
No timed command uses a filename index.

| Program | Median |
| --- | ---: |
| Blood Search v0.5 `live`, using bundled bfd 0.1.2 | 7.22 ms |
| fd 10.5.2 | 13.83 ms |
| GNU find 4.9.0 | 20.68 ms |

On this fixture, Blood Search's median latency was **1.91× lower than fd** and
**2.86× lower than GNU find**.

Conditions:

- 100,000 generated files in the same directory tree.
- Query `invoice`, returning three known paths.
- ASCII case-insensitive literal matching against full paths.
- Regular files and symlinks included; hidden/ignore filtering disabled.
- NUL-separated output captured for every program.
- Every result count and path set checked against the same expected result.
- Two excluded warmup rounds, then 201 measured rounds in randomized order.
- Process startup included. Default worker settings.
- `LC_ALL=C` applied to every program.
- The tested Blood Search executable came from the Debian package,
  built from the Blood sources for baseline x86-64.

The fd executable came from the official v10.5.2 GNU/Linux release, the latest
release found when this test ran. Its archive SHA-256 was checked before execution.
GNU find was the host's installed 4.9.0 binary.

See [raw samples, commands, versions and executable hashes](live-comparison.json).
These are warm synthetic-fixture measurements, not universal or cold-disk claims.

## Native recording

[`corpus.py`](../demo/corpus.py) builds the generated home folder: 8 named text
and Office files, 3 encrypted Office files (one also labeled), 1 labeled `.docx`
and filler, 100,000 files in all. The Office files are written with the same
generators as `tests/test_labels.py`. The label ID is made up.

[`record_native.py`](../demo/record_native.py) launches the compiled app on an
isolated Xvfb display and sends real X11 key events through xdotool.
Python drives the recording, not the application. Before recording it checks
that the index holds 100,000 files and that `find --protected`, `find --labeled`
and `find review` return 3, 2 and 4 paths.

During the recording it checks:

- The selected invoice and proposal paths reach the clipboard.
- After `/hide on`, `hide-labeled status` is on and `find review` returns 2 paths.

FFmpeg uses wall-clock timestamps and constant-rate output, so a slow frame is
repeated instead of shifting later footage. The recorder reads the time of the
first captured frame from FFmpeg's log and stores where event time 0 falls in the
video (`event_zero_in_video`). The renderer uses that offset, so captions line up
with the footage.

The app's displayed query duration excludes its typing delay and painting.
The proof scene uses separate fresh CLI launches from `docs/live-comparison.json`.

## Reproduce

The recording runs in an Ubuntu 24.04 container with `ffmpeg`, `xdotool`, `xvfb`,
`python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-gsf-1`, `libsqlite3-0` and `adwaita-icon-theme`.
The renderer runs anywhere with Python 3, Pillow, NumPy, FFmpeg, `dpkg-deb` and the
Geist font in `assets/`. `DEB` is the package to show and `APP` is the
`usr/lib/super-search` folder unpacked from it.

```sh
docker run --init --rm -u "$(id -u):$(id -g)" --tmpfs /tmp:exec \
  --tmpfs /home/demo:uid=$(id -u),gid=$(id -g),size=2g,exec -e HOME=/home/demo \
  -e GDK_SCALE=2 -e GTK_THEME=Adwaita:dark -e NO_AT_BRIDGE=1 \
  -v "$PWD:/src" -w /src -v "$APP:/app:ro" IMAGE \
  xvfb-run -a -s '-screen 0 1920x1440x24' \
  python3 demo/record_native.py --native /app/blood-search

python3 demo/render.py --format landscape --deb "$DEB" --stills   # storyboard check
python3 demo/render.py --format landscape --deb "$DEB"
python3 demo/render.py --format portrait --deb "$DEB"
```

Outputs go to `dist/demo-v7`. To refresh the fd and GNU
find numbers, run `benchmarks/compare_tools.py` as described above.

The earlier videos are described in [historical demo notes](demo-v2.md); the v5
sources are in the `v0.5.0` tag.

## X attribution

Use `@anomalyco` and `@opencode`, verified from their official sites.
[Suggested post copy](x-post.txt) includes the scope of the speed claim.
