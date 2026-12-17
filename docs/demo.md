# Native demo and comparison methods

The current demo is **48.8 seconds** and records the compiled Linux v0.5.0 app.
It retains the red-lit blood-rain opening and adds two separately labelled
performance comparisons. The v5 cut adds a fuller electronic soundtrack and
keeps the repository address off the closing screen.

- [X feed export, 1080 × 1350](https://github.com/Anshul261/blood-search/releases/download/v0.5.0/blood-search-demo-portrait-v5.mp4)
- [Landscape export, 1920 × 1080](https://github.com/Anshul261/blood-search/releases/download/v0.5.0/blood-search-demo-landscape-v5.mp4)

Both files use H.264, 30 fps, AAC stereo, BT.709 color and MP4 fast start.
The Blood opening, captions, comparisons and original audio are editorial layers.
Application footage remains at 1×.

## Background music

The original 96 BPM electronic score combines sustained chords, a repeating
melody, bass, kick, light percussion and synthesized rain. The beat enters at
five seconds and drops out for the closing credits. The mix targets -16 LUFS
with a -1.5 dBTP ceiling and fades out at the end. It uses no third-party samples.

To replace the audio in an existing export while copying its video stream:

```sh
python3 demo/render.py --format portrait \
  --rescore dist/demo-v4/blood-search-demo-portrait-v4.mp4
python3 demo/render.py --format landscape \
  --rescore dist/demo-v4/blood-search-demo-landscape-v4.mp4
```

## Indexed lookup

This is the published native-vs-Python application benchmark:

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

[`record_native.py`](../demo/record_native.py) launches the compiled app in an
isolated Xvfb display and sends real X11 keyboard/mouse events through xdotool.
Python drives the recording, not the application.

The recording verifies:

- Search results selected in the UI can be copied to the clipboard.
- Tab-completed `/name` queries preserve the command prefix.
- `/live` runs the Blood-backed native path.
- `/auto on` enables a real fixture-specific systemd user timer.
- `/refresh` updates the index after a generated handoff file is created.
- The new file can be found and copied from the UI.

The temporary timer is disabled afterward. The data contains no personal files.
The app's displayed query duration excludes its typing debounce and painting;
the benchmark cards measure separate fresh CLI launches.

## Reproduce

Install the normal app dependencies, Xvfb, xdotool, FFmpeg, Python GI bindings,
Pillow and NumPy. Obtain fd 10.5.2 from
[its official release](https://github.com/sharkdp/fd/releases/tag/v10.5.2).
Use a running systemd user session for the refresh scene.

```sh
dpkg-deb -x dist/blood-search_0.5.0_amd64.deb dist/demo-native-app

python3 benchmarks/compare_tools.py \
  --native "$PWD/dist/demo-native-app/usr/lib/super-search/blood-search" \
  --fd /path/to/fd-10.5.2 \
  --output docs/live-comparison.json

GDK_SCALE=2 GTK_THEME=Adwaita xvfb-run -a \
  -s '-screen 0 1920x1440x24' \
  python3 demo/record_native.py \
  --native "$PWD/dist/demo-native-app/usr/lib/super-search/blood-search"

blender -b --factory-startup --python demo/blood_rain.py -- \
  --output /tmp/blood-rain-render

python3 demo/render.py --format portrait --rain-dir /tmp/blood-rain-render
python3 demo/render.py --format landscape --rain-dir /tmp/blood-rain-render
```

Outputs go to `dist/demo-v5`. Rendered rain uses Blender 4.5 with OptiX or CUDA.
The renderer reads indexed measurements from `docs/native-measurements.json` and
live-scan measurements from `docs/live-comparison.json`.

The earlier Python-based video is retained under [historical demo notes](demo-v2.md).

## X attribution

Use `@anomalyco` and `@opencode`, verified from their official sites.
[Suggested post copy](x-post.txt) includes the scope of the speed claim.
