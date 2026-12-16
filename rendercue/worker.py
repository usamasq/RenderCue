"""
RenderCue Worker - renders ONE job in its own Blender process.

Launched by runner.py, never imported by the add-on UI:

    blender -b <file.blend> --python worker.py -- <job.json> <status.json>

For tests (bpy installed as a Python module) the same script also accepts
the blend file itself:

    python worker.py --blend <file.blend> -- <job.json> <status.json>

Design rules (see docs/PLAN.md):
- Render with Blender's own Render Animation, so video, '#' padding, path
  templates, Overwrite, File Output nodes and sequential simulation
  evaluation behave exactly as in Blender.
- Never fail silently: always finish with a status file whose "state" is
  DONE, DONE_WITH_SKIPS or FAILED, with a human readable "reason".
- The job spec is fully resolved by the add-on; this script only applies it.
"""

import json
import os
import sys
import time
import traceback

import bpy

# Sibling helper modules, imported as plain modules (not the add-on package),
# so the add-on is never registered twice inside the worker.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import version_compat as compat  # noqa: E402

# Job states (also used by runner.py)
DONE = "DONE"
DONE_WITH_SKIPS = "DONE_WITH_SKIPS"
FAILED = "FAILED"
RUNNING = "RUNNING"
PAUSED = "PAUSED"

PAUSE_FILE = "PAUSE"  # created by the runner next to the status file


def log(msg):
    """Log to stdout, which the runner captures into the job's log file."""
    print(f"[RenderCue] {msg}", flush=True)


class StatusWriter:
    """Writes the job's status JSON atomically so readers never see half a file."""

    def __init__(self, path, spec):
        self.path = path
        self.data = {
            "job_id": spec.get("id"),
            "state": RUNNING,
            "reason": "",
            "warnings": [],
            "frames_total": 0,
            "frames_done": 0,
            "frames_skipped": 0,
            "current_frame": None,
            "last_frame_seconds": 0.0,
            "average_frame_seconds": 0.0,
            "output_dir": spec.get("output_dir", ""),
            "started_at": time.time(),
            "ended_at": None,
        }

    def update(self, **fields):
        self.data.update(fields)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log(f"Could not write status: {e}")

    def warn(self, message):
        log(f"WARNING: {message}")
        self.data["warnings"].append(message)
        self.update()


# --- Overrides --------------------------------------------------------------

def _apply_path(scene, path, value):
    """Set a scene-relative RNA data path, e.g. 'render.resolution_percentage'."""
    owner_path, _, attr = path.rpartition(".")
    owner = scene.path_resolve(owner_path) if owner_path else scene
    setattr(owner, attr, value)


def apply_override(scene, override, status):
    """Apply one override from the job spec.

    Generic form:  {"path": "render.film_transparent", "value": true}
    Named ops (need logic beyond a single property):
        {"op": "samples", "value": 64}        engine-aware samples
        {"op": "camera", "value": "CamB"}
        {"op": "view_layer", "value": "FG"}   render only this view layer
        {"op": "file_format", "value": "FFMPEG"}
    """
    op = override.get("op")
    value = override.get("value")
    try:
        if op is None:
            _apply_path(scene, override["path"], value)
        elif op == "samples":
            if scene.render.engine == 'CYCLES':
                scene.cycles.samples = value
            elif compat.is_eevee_engine(scene.render.engine):
                compat.set_eevee_samples(scene, value)
            else:
                status.warn(f"Samples override ignored: engine {scene.render.engine} has no samples")
        elif op == "camera":
            cam = bpy.data.objects.get(value)
            if not cam or cam.type != 'CAMERA':
                raise ValueError(f"camera '{value}' not found")
            scene.camera = cam
        elif op == "view_layer":
            if value not in scene.view_layers:
                raise ValueError(f"view layer '{value}' not found")
            for vl in scene.view_layers:
                vl.use = (vl.name == value)
        elif op == "file_format":
            ok, actual, err = compat.set_image_format(scene, value)
            if not ok:
                status.warn(f"Format {value} not available, rendering as {actual}: {err}")
        else:
            status.warn(f"Unknown override op '{op}' ignored")
    except Exception as e:
        # An override that cannot be applied changes the result: fail loudly
        label = override.get("path") or op
        raise RuntimeError(f"Cannot apply override {label} = {value!r}: {e}") from e


# --- Rendering ----------------------------------------------------------------

def run_job(spec, status_path):
    """Render one job. Returns the process exit code (0 = success)."""
    status = StatusWriter(status_path, spec)
    status.update()
    try:
        return _run_job(spec, status)
    except Exception as e:
        log(traceback.format_exc())
        status.update(state=FAILED, reason=str(e) or e.__class__.__name__, ended_at=time.time())
        return 1


def _run_job(spec, status):
    scene_name = spec["scene"]
    scene = bpy.data.scenes.get(scene_name)
    if scene is None:
        raise RuntimeError(f"Scene '{scene_name}' not found in {bpy.data.filepath}")
    window = getattr(bpy.context, "window", None)
    if window:
        window.scene = scene

    # GPU: use the UI session's Cycles devices (background only sees saved prefs)
    gpu = compat.apply_cycles_devices(bpy.context, spec.get("cycles_devices"))
    if gpu:
        backend, devices = gpu
        log(f"Cycles compute: {backend} {', '.join(devices) or '(no GPU devices)'}")

    for override in spec.get("overrides", []):
        apply_override(scene, override, status)

    if scene.render.engine == 'CYCLES' and scene.cycles.device == 'GPU' and gpu and not gpu[1]:
        status.warn("Scene is set to GPU but no GPU device is available: rendering on CPU")

    # Frame range and output
    start, end = spec["frame_start"], spec["frame_end"]
    step = max(1, spec.get("frame_step", 1))
    scene.frame_start, scene.frame_end, scene.frame_step = start, end, step
    scene.render.filepath = spec["output_pattern"]
    is_movie = compat.scene_is_movie_output(scene)
    frames_total = 1 if is_movie else len(range(start, end + 1, step))
    os.makedirs(os.path.dirname(scene.render.frame_path(frame=start)) or ".", exist_ok=True)
    resume = spec.get("resume") if not is_movie else None
    if resume:
        _prepare_resume(scene, resume)

    status.update(frames_total=len(range(start, end + 1, step)), is_movie=is_movie)
    pause_path = os.path.join(os.path.dirname(os.path.abspath(status.path)), PAUSE_FILE)
    log(f"Rendering '{scene_name}' frames {start}-{end} step {step} "
        f"({scene.render.engine}, {compat.get_image_format(scene)}) to {scene.render.filepath}")

    # Progress from Blender's own render handlers
    rendered = {"count": 0, "started": 0.0, "total_seconds": 0.0}

    def pause_if_requested(where):
        # Images only: a video file can't be continued, so it is finished first
        if is_movie or not os.path.exists(pause_path):
            return
        last = status.data.get("last_written_frame")
        reason = f"Paused after frame {last}" if last is not None else "Paused before the first frame"
        status.update(state=PAUSED, reason=reason, current_frame=None, ended_at=time.time())
        log(f"{reason} ({where})")
        sys.stdout.flush()
        os._exit(0)  # every written frame is complete; nothing to clean up

    def on_pre(sc, *_):
        pause_if_requested("before frame")
        rendered["started"] = time.time()
        status.update(current_frame=sc.frame_current)

    def on_write(sc, *_):
        # The frame is complete on disk: a stop now cuts nothing off
        status.update(current_frame=None, last_written_frame=sc.frame_current)
        pause_if_requested("after frame")

    def on_post(sc, *_):
        secs = time.time() - rendered["started"] if rendered["started"] else 0.0
        rendered["count"] += 1
        rendered["total_seconds"] += secs
        status.update(frames_done=rendered["count"],
                      last_frame_seconds=round(secs, 2),
                      average_frame_seconds=round(rendered["total_seconds"] / rendered["count"], 2))

    bpy.app.handlers.render_pre.append(on_pre)
    bpy.app.handlers.render_post.append(on_post)
    bpy.app.handlers.render_write.append(on_write)
    try:
        bpy.ops.render.render(animation=True, scene=scene.name)
    finally:
        bpy.app.handlers.render_pre.remove(on_pre)
        bpy.app.handlers.render_post.remove(on_post)
        bpy.app.handlers.render_write.remove(on_write)

    return _finish(spec, scene, status, rendered["count"], frames_total, is_movie)


def _prepare_resume(scene, resume):
    """Keep the frames a stopped run already wrote, re-render the rest.

    The frame that was rendering when the run stopped may have been cut off
    while it was written, so it is removed, but only if this run wrote it.
    """
    scene.render.use_overwrite = False
    frame = resume.get("partial_frame")
    if frame is None:
        return
    path = scene.render.frame_path(frame=frame)
    try:
        if os.path.isfile(path) and os.path.getmtime(path) >= resume.get("after", 0):
            os.remove(path)
            log(f"Removed frame {frame}, which may be incomplete: {path}")
    except OSError as e:
        log(f"Could not remove possibly incomplete frame {path}: {e}")


def _finish(spec, scene, status, rendered, frames_total, is_movie):
    """Decide the final state from what was actually written."""
    if is_movie:
        out_dir = os.path.dirname(scene.render.frame_path(frame=scene.frame_start))
        prefix = os.path.basename(scene.render.filepath)
        written = [f for f in _listdir(out_dir)
                   if f.startswith(prefix) and os.path.getsize(os.path.join(out_dir, f)) > 0]
        if not written:
            status.update(state=FAILED, ended_at=time.time(),
                          reason=f"Video render produced no file in {out_dir}")
            return 1
        status.update(state=DONE, ended_at=time.time(), frames_skipped=0)
        log(f"Wrote {written[0]}")
        return 0

    skipped = max(0, frames_total - rendered)
    if rendered == 0 and skipped and scene.render.use_overwrite:
        status.update(state=FAILED, ended_at=time.time(),
                      reason="No frames were rendered")
        return 1
    if skipped and scene.render.use_overwrite:
        status.update(state=FAILED, ended_at=time.time(), frames_skipped=skipped,
                      reason=f"Only {rendered} of {frames_total} frames were rendered")
        return 1
    if spec.get("resume"):
        # Frames kept from before the stop are expected, not a warning
        state = DONE
        reason = f"Resumed: {skipped} frame(s) were already rendered" if skipped else ""
    else:
        state = DONE_WITH_SKIPS if skipped else DONE
        reason = f"{skipped} existing frame(s) skipped (Overwrite is off)" if skipped else ""
    status.update(state=state, reason=reason, frames_skipped=skipped, ended_at=time.time())
    log(f"Finished: {rendered} rendered, {skipped} skipped")
    return 0


def _listdir(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


# --- Entry point --------------------------------------------------------------

def _parse_args(argv):
    """Returns (blend_path_or_None, job_path, status_path)."""
    if "--" not in argv:
        raise SystemExit("usage: worker.py [--blend file.blend] -- job.json status.json")
    before, after = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    blend = before[before.index("--blend") + 1] if "--blend" in before else None
    if len(after) < 2:
        raise SystemExit("worker.py needs <job.json> <status.json> after --")
    return blend, after[0], after[1]


def main(argv=None):
    blend, job_path, status_path = _parse_args(sys.argv if argv is None else argv)
    with open(job_path, encoding="utf-8") as f:
        spec = json.load(f)
    if blend and os.path.abspath(bpy.data.filepath or "") != os.path.abspath(blend):
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
    return run_job(spec, status_path)


if __name__ == "__main__":
    code = main()
    # Inside Blender (-b) exit explicitly so the process ends after the job
    sys.stdout.flush()
    os._exit(code)
