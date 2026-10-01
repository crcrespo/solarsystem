"""Reproducible rendering benchmark, including GPU readback; no estimated FPS claims."""
import json
import platform
import time

import numpy as np
from vispy import app, gloo


def run_benchmark(snapshot):
    app.use_app("pyside6")
    from PySide6 import QtWidgets

    from .render_data import prepare_cloud
    from .renderer import AtlasScene

    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    if snapshot.catalog and snapshot.prepared is None:
        snapshot.prepared = prepare_cloud(snapshot.catalog, snapshot.reference_jd)
    atlas = AtlasScene(snapshot)
    atlas.canvas.size = (1280, 800)
    atlas.canvas.show()
    application.processEvents()
    atlas.preset("atlas")
    levels = []
    maximum = len(atlas.point_data)
    for count in sorted({min(maximum, n) for n in (120000, 300000, 750000, maximum)}):
        atlas.detail.count = count
        atlas.apply_detail()
        for i in range(5):
            atlas.set_time(i)
            atlas.canvas.render()
        timings = []
        for day in np.linspace(-30, 30, 40):
            start = time.perf_counter()
            atlas.set_time(day)
            atlas.canvas.render()
            timings.append((time.perf_counter()-start)*1000)
        levels.append({"objects": atlas.visible_count, "frames": len(timings),
                       "median_ms": float(np.median(timings)),
                       "p95_ms": float(np.percentile(timings, 95))})
    result = {"objects": maximum, "trails": len(atlas.trail_ids),
              "platform": platform.platform(), "gpu": str(gloo.gl.glGetParameter(gloo.gl.GL_RENDERER)),
              "logical_canvas_size": list(atlas.canvas.size),
              "physical_canvas_size": list(atlas.canvas.physical_size),
              "frames": len(timings), "method": "synchronous render + framebuffer readback",
              "levels": levels, "adaptive_budget_ms": atlas.detail.budget_ms,
              "median_ms": float(np.median(timings)), "p95_ms": float(np.percentile(timings, 95)),
              "median_equivalent_fps": float(1000/np.median(timings))}
    print(json.dumps(result, indent=2))
    atlas.canvas.close()
    return result
