# Demo production

This reproduces the historical v0.4 Python demo. Its performance card does not
represent the newer native build.

See [the complete recording guide](../docs/demo.md).

The production has three parts:

1. `record.py` creates 100,000 synthetic files, measures fresh CLI searches and
   records the real GTK application. It verifies search results, clipboard copying,
   a fixture-only systemd timer and a manual index refresh.
2. `blood_rain.py` renders the red-lit opening in Blender Cycles.
3. `render.py` adds captions, camera crops, the liquid wordmark and red accents,
   original synthesized audio, measured performance and project credits.
4. The final MP4 files are separate release assets. They are not bundled in the app.

The application clips are edited at 1× speed. The script does not synthesize UI
results or replace the app's timing text.

```sh
GDK_SCALE=2 GTK_THEME=Adwaita xvfb-run -a \
  -s '-screen 0 1920x1440x24' python3 demo/record.py
blender -b --factory-startup --python demo/blood_rain.py -- --output /tmp/blood-rain-render
python3 demo/render.py --format portrait --stills --rain-dir /tmp/blood-rain-render
python3 demo/render.py --format portrait --rain-dir /tmp/blood-rain-render
python3 demo/render.py --format landscape --rain-dir /tmp/blood-rain-render
```

Dependencies: the app's normal desktop requirements, FFmpeg, Xvfb, Pillow and NumPy.
The rain opening additionally needs Blender 4.5 and an NVIDIA OptiX/CUDA GPU.
Outputs default to `dist/demo/`.
