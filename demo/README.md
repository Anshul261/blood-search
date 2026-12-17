# Demo production

See [the complete recording guide](../docs/demo.md).

The production has three parts:

1. `record.py` creates 100,000 synthetic files, measures fresh CLI searches and
   records the real GTK application. It verifies search results, clipboard copying,
   a fixture-only systemd timer and a manual index refresh.
2. `render.py` adds captions, camera crops, the original animated drop mark,
   original synthesized audio, measured performance and project credits.
3. The final MP4 files are separate release assets. They are not bundled in the app.

The application clips are edited at 1× speed. The script does not synthesize UI
results or replace the app's timing text.

```sh
GDK_SCALE=2 GTK_THEME=Adwaita xvfb-run -a \
  -s '-screen 0 1920x1440x24' python3 demo/record.py
python3 demo/render.py --format portrait --stills
python3 demo/render.py --format portrait
python3 demo/render.py --format landscape
```

Dependencies: the app's normal desktop requirements, FFmpeg, Xvfb, Pillow and NumPy.
Outputs default to `dist/demo/`.
