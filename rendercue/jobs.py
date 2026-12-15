"""
RenderCue Job Specs

Turns the queue in the UI into explicit, fully resolved job specs that the
worker executes. A spec is plain JSON: it is the contract between the add-on
and worker.py (and, later, farm adapters).

Spec (schema 1):
{
  "schema": 1,
  "id": "job-02",
  "type": "render",                 # future: "bake", "script"
  "label": "Job 2 · Shot010",
  "scene": "Shot010",
  "frame_start": 1, "frame_end": 250, "frame_step": 1,
  "output_pattern": "//renders/{scene_name}/beauty_####",
  "output_dir": "/abs/renders/Shot010",
  "output_mode": "SCENE",
  "overrides": [ {"path": "render.resolution_percentage", "value": 50},
                 {"op": "samples", "value": 64}, ... ],   # applied in order
  "cycles_devices": {...}           # GPU snapshot from this session
}
"""

from . import paths
from . import version_compat

SPEC_SCHEMA = 1

# Order matters: the engine first (other settings depend on it), then the rest.
# (job toggle, job value, override builder)
_OVERRIDES = (
    ("override_engine", "render_engine", lambda v: {"path": "render.engine", "value": v}),
    ("override_camera", "camera", lambda v: {"op": "camera", "value": v.name} if v else None),
    ("override_view_layer", "view_layer", lambda v: {"op": "view_layer", "value": v} if v else None),
    ("override_resolution", "resolution_scale",
     lambda v: {"path": "render.resolution_percentage", "value": v}),
    ("override_format", "render_format", lambda v: {"op": "file_format", "value": v}),
    ("override_samples", "samples", lambda v: {"op": "samples", "value": v}),
    ("override_transparent", "film_transparent",
     lambda v: {"path": "render.film_transparent", "value": v}),
    ("override_compositor", "use_compositor",
     lambda v: {"path": "render.use_compositing", "value": v}),
    ("override_persistent_data", "use_persistent_data",
     lambda v: {"path": "render.use_persistent_data", "value": v}),
)

# Cycles-only overrides: skipped when the job does not render with Cycles
_CYCLES_OVERRIDES = (
    ("override_denoising", "use_denoising", lambda v: {"path": "cycles.use_denoising", "value": v}),
    ("override_device", "device", lambda v: {"path": "cycles.device", "value": v}),
    ("override_time_limit", "time_limit", lambda v: {"path": "cycles.time_limit", "value": v}),
)


def effective_engine(job):
    """Engine the job will render with."""
    return job.render_engine if job.override_engine else job.scene.render.engine


def frame_range(job):
    """(start, end, step) the job renders."""
    scene = job.scene
    start, end = ((job.frame_start, job.frame_end) if job.override_frame_range
                  else (scene.frame_start, scene.frame_end))
    step = job.frame_step if job.override_frame_step else scene.frame_step
    return start, end, max(1, step)


def build_overrides(job):
    """Ordered override list for one job."""
    result = []
    groups = _OVERRIDES + (_CYCLES_OVERRIDES if effective_engine(job) == 'CYCLES' else ())
    for toggle, value_attr, build in groups:
        if getattr(job, toggle, False):
            item = build(getattr(job, value_attr))
            if item:
                result.append(item)
    return result


def build_job_specs(context):
    """Specs for every job in the queue that has a scene, in queue order.

    Returns:
        list[dict]
    """
    settings = context.window_manager.rendercue
    gpu = version_compat.capture_cycles_devices(context)
    specs = []
    seen = set()
    for i, job in enumerate(settings.jobs):
        scene = job.scene
        if scene is None or not getattr(job, "enabled", True):
            continue
        duplicate = scene.name in seen
        seen.add(scene.name)
        out_dir, pattern, mode = paths.resolve_job_output(
            settings, job, scene, job_number=i + 1, duplicate=duplicate)
        start, end, step = frame_range(job)
        specs.append({
            "schema": SPEC_SCHEMA,
            "id": f"job-{i + 1:02d}",
            "index": i,
            "type": "render",
            "label": f"Job {i + 1} · {scene.name}",
            "scene": scene.name,
            "frame_start": start,
            "frame_end": end,
            "frame_step": step,
            "output_pattern": pattern,
            "output_dir": out_dir,
            "output_mode": mode,
            "overrides": build_overrides(job),
            "cycles_devices": gpu,
        })
    return specs
