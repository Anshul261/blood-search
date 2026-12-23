# Demo production

The v7 demo records the Blood build of the app on a generated home folder and edits it into
a 36.4-second landscape video and an X feed video. See
[the full guide](../docs/demo.md).

1. `corpus.py` builds 100,000 generated files, including encrypted and labeled
   Office files.
2. `record_native.py` drives the app with X11 key events on Xvfb, checks each
   result through the CLI, and records the screen with wall-clock timing.
3. `render.py` shows the whole app window with captions and key presses, adds the
   2D opening, the Blood, speed and size scenes, the outro and an original score.

App footage plays at 1×. The renderer does not change UI results or timing text.
The older Python-era recorder is kept as `record.py` for the historical demo.

Outputs go to `dist/demo-v7/`. The final MP4 files are release assets, not part
of the app.
