# Demo production

The current production records the compiled v0.5 application and shows separate
indexed-lookup and live-scan comparisons. The older Python recording script is
retained as `record.py` for the historical demo.

See [the complete recording guide](../docs/demo.md).

The production steps:

1. `benchmarks/compare_tools.py` creates 100,000 synthetic files and benchmarks live
   scans against fd and GNU find, checking every result.
2. `record_native.py` drives the compiled GTK app with X11 input events, recording
   real search, clipboard, scheduling and refresh operations.
3. `blood_rain.py` renders the red-lit opening in Blender Cycles.
4. `render.py` adds captions, camera crops, the liquid wordmark and red accents,
    an original 96 BPM electronic score, measured performance and project credits.
5. The final MP4 files are separate release assets. They are not bundled in the app.

The application clips are edited at 1× speed. The script does not synthesize UI
results or replace the app's timing text.

```sh
GDK_SCALE=2 GTK_THEME=Adwaita xvfb-run -a \
  -s '-screen 0 1920x1440x24' python3 demo/record_native.py
blender -b --factory-startup --python demo/blood_rain.py -- --output /tmp/blood-rain-render
python3 demo/render.py --format portrait --stills --rain-dir /tmp/blood-rain-render
python3 demo/render.py --format portrait --rain-dir /tmp/blood-rain-render
python3 demo/render.py --format landscape --rain-dir /tmp/blood-rain-render
```

Dependencies: the app's normal desktop requirements, FFmpeg, Xvfb, xdotool,
Python GI bindings, Pillow and NumPy. fd is needed for the comparison benchmark.
The rain opening additionally needs Blender 4.5 and an NVIDIA OptiX/CUDA GPU.
Outputs default to `dist/demo-v5/`. Use `--rescore EXISTING.mp4` to replace the
soundtrack without re-encoding the video.
