# Demo video and comparison methods

The current demo (v6) is **30 seconds** long. It records the compiled native app,
including sensitivity labels, on a generated 100,000-file home folder.

| Scene | Length | What it shows |
| --- | ---: | --- |
| Opening | 2.5 s | Wordmark and tagline |
| Search | 3.6 s | `invoice`, select, copy the path |
| Commands | 4.1 s | `/`, Tab completes `/name`, then `proposal` |
| Live search | 2.8 s | `/live invoice` through Blood's bfd |
| Labels | 8.2 s | `/protected`, marked results, `/hide on`, the same search again |
| Proof | 5.2 s | Live-scan medians for Blood Search, fd and GNU find |
| Outro | 3.6 s | Name and credits |

Outputs: `blood-search-demo-landscape-v6.mp4` (1920 × 1080) and
`blood-search-demo-portrait-v6.mp4` (1080 × 1350, for the X feed). Both use H.264
High, 30 fps, AAC stereo, BT.709 color and MP4 fast start.

What changed from v5:

- The whole app window is shown sharp. v5 cropped corners of it and enlarged them
  about 2.5×. The window is recorded at 540 points wide at 2× and shown at 90%.
- Results show real-looking home folders (`/home/demo/Work/...`). v5 showed a
  temporary build path.
- The app runs in dark mode, with no jagged border and one footer line.
- The indexed-lookup comparison with the old Python version is no longer shown.
  It compared the app with itself. The fd and GNU find comparison remains.
- Key presses that change state (Ctrl+Shift+C, Tab, Enter) appear as captions.
- The opening is drawn in 2D. The Blender rain from v5 is no longer used.

Application footage plays at 1×. Only the pauses between takes are cut.

## Background music

The original 96 BPM electronic score combines sustained chords, a repeating
melody, bass, kick and light percussion. The beat runs from the first app scene
until the outro. One falling drop sound marks the opening. The mix targets
-16 LUFS with a -1.5 dBTP ceiling. It uses no third-party samples.

## Indexed lookup

This is the published native-vs-Python application benchmark. The v6 video no
longer shows it:

| Implementation | Median |
| --- | ---: |
| Python v0.4 reference | 24.62 ms |
| Native v0.5 CLI | 1.26 ms |

The measured ratio is **19.5×**. There were 41 alternating warm launches against
the same SQLite file with 100,000 generated filenames. Timings include process
startup, and output bytes matched. See [all measurements](native-measurements.json)
and [`benchmarks/native.py`](../benchmarks/native.py).

This comparison does not compare an indexed lookup to a filesystem walk.

## Live filename search

This separate test measures fresh filesystem walks with warm OS caches.
No timed command uses a filename index.

| Program | Median |
| --- | ---: |
| Blood Search v0.5 `live`, using bundled bfd 0.1.2 | 10.47 ms |
| fd 10.5.2 | 26.20 ms |
| GNU find 4.9.0 | 25.83 ms |

On this fixture, Blood Search's median latency was **2.50× lower than fd** and
**2.47× lower than GNU find**.

Conditions:

- 100,000 generated files in the same directory tree.
- Query `invoice`, returning three known paths.
- ASCII case-insensitive literal matching against full paths.
- Regular files and symlinks included; hidden/ignore filtering disabled.
- NUL-separated output captured for every program.
- Every result count and path set checked against the same expected result.
- Two excluded warmup rounds, then 41 measured rounds in randomized order.
- Process startup included. Default worker settings.
- `LC_ALL=C` applied to every program.
- The tested Blood Search executable came from the shipped Debian package,
  including its baseline x86-64 Blood binaries.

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

The recording runs in a container built from the dev image plus FFmpeg and xdotool.
The renderer runs anywhere with Python 3, Pillow, NumPy, FFmpeg and the Geist font
in `assets/`.

```sh
make -C native
docker run --rm -u "$(id -u):$(id -g)" \
  --tmpfs /home/demo:uid=$(id -u),gid=$(id -g),size=2g,exec -e HOME=/home/demo \
  -e GDK_SCALE=2 -e GTK_THEME=Adwaita:dark -e NO_AT_BRIDGE=1 \
  -v "$PWD:/src" -w /src -v "$(command -v bfd):/usr/local/bin/bfd:ro" \
  -v "$(command -v bgrep):/usr/local/bin/bgrep:ro" IMAGE \
  xvfb-run -a -s '-screen 0 1920x1440x24' python3 demo/record_native.py

python3 demo/render.py --format landscape --stills   # storyboard check
python3 demo/render.py --format landscape
python3 demo/render.py --format portrait
```

`IMAGE` needs the packages listed in [development](development.md), plus
`ffmpeg` and `xdotool`. Outputs go to `dist/demo-v6`. To refresh the fd and GNU
find numbers, run `benchmarks/compare_tools.py` as described above.

The earlier videos are described in [historical demo notes](demo-v2.md); the v5
sources are in the `v0.5.0` tag.

## X attribution

Use `@anomalyco` and `@opencode`, verified from their official sites.
[Suggested post copy](x-post.txt) includes the scope of the speed claim.
