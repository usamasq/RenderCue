"""
RenderCue Storage - the queue as a versioned JSON document.

One serialiser for everything that stores a queue:
- the hidden text block inside the .blend (saved automatically), and
- queue files the user saves or loads.

Schema 2:
{
  "schema": 2,
  "output_location": "SCENE",
  "global_output_path": "//renders/",
  "jobs": [ {"scene": "Shot010", "enabled": true,
             "override_samples": true, "samples": 64, "camera": "CamB", ...}, ... ]
}

Jobs are serialised from their properties automatically, so adding a property
to RenderCueJob needs no change here. Schema 1 (RenderCue 1.x, no "schema"
key, "scene_name") is read transparently.
"""

import json
import logging

import bpy
from bpy.app.handlers import persistent

SCHEMA = 2
TEXT_BLOCK = ".rendercue_data"

# Runtime state, never stored
_RUNTIME = {"rna_type", "render_status", "completed_frames", "total_frames",
            "error_message", "start_time", "end_time", "log_path", "status_reason"}
# Settings stored with the queue
_SETTINGS = ("output_location", "global_output_path")

log = logging.getLogger("RenderCue")


def _job_props(job):
    return [p for p in job.bl_rna.properties if p.identifier not in _RUNTIME]


def job_to_dict(job):
    data = {}
    for prop in _job_props(job):
        key = prop.identifier
        value = getattr(job, key)
        if prop.type == 'POINTER':
            data[key] = value.name if value else None
        elif getattr(prop, "is_array", False):
            data[key] = list(value)
        else:
            data[key] = value
    return data


def dict_to_job(job, data):
    """Fill a job from a dict. Toggles first: their update callbacks copy the
    scene's values into the job, which the stored values then replace."""
    props = {p.identifier: p for p in _job_props(job)}
    scene_name = data.get("scene", data.get("scene_name"))  # schema 1: scene_name
    job.scene = bpy.data.scenes.get(scene_name) if scene_name else None
    if scene_name and job.scene is None:
        log.warning(f"Queue: scene '{scene_name}' not found, job kept without scene")

    ordered = sorted((k for k in data if k in props and k != "scene"),
                     key=lambda k: not k.startswith("override_"))
    for key in ordered:
        prop, value = props[key], data[key]
        try:
            if prop.type == 'POINTER':
                if prop.fixed_type.identifier == 'Object':
                    setattr(job, key, bpy.data.objects.get(value) if value else None)
            else:
                setattr(job, key, value)
        except (TypeError, ValueError, AttributeError) as e:
            log.warning(f"Queue: could not restore '{key}' = {value!r}: {e}")

    if job.frame_end < job.frame_start:
        job.frame_end = job.frame_start


def queue_to_dict(context):
    settings = context.window_manager.rendercue
    data = {"schema": SCHEMA}
    for key in _SETTINGS:
        data[key] = getattr(settings, key)
    data["jobs"] = [job_to_dict(job) for job in settings.jobs]
    return data


def queue_from_dict(context, data):
    """Replace the queue with the document's contents."""
    schema = data.get("schema", 1)
    if schema > SCHEMA:
        raise ValueError(f"Queue was saved by a newer RenderCue (schema {schema})")
    settings = context.window_manager.rendercue
    settings.jobs.clear()
    for key in _SETTINGS:
        if key in data:
            try:
                setattr(settings, key, data[key])
            except (TypeError, ValueError):
                log.warning(f"Queue: unknown value for {key}: {data[key]!r}")
    for job_data in data.get("jobs", []):
        dict_to_job(settings.jobs.add(), job_data)
    settings.active_job_index = 0 if settings.jobs else -1
    return len(settings.jobs)


# --- Files and the .blend text block ------------------------------------------

def save_to_file(context, filepath):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(queue_to_dict(context), f, indent=2)


def load_from_file(context, filepath):
    with open(filepath, encoding="utf-8") as f:
        return queue_from_dict(context, json.load(f))


def save_to_blend(context):
    """Store the queue in the .blend (hidden text block); remove it when empty."""
    text = bpy.data.texts.get(TEXT_BLOCK)
    if not context.window_manager.rendercue.jobs:
        if text:
            bpy.data.texts.remove(text)
        return
    if text is None:
        text = bpy.data.texts.new(TEXT_BLOCK)
    text.from_string(json.dumps(queue_to_dict(context), indent=2))


def load_from_blend(context):
    text = bpy.data.texts.get(TEXT_BLOCK)
    if text is None:
        return 0
    try:
        return queue_from_dict(context, json.loads(text.as_string()))
    except (ValueError, TypeError) as e:
        log.error(f"Could not read the queue stored in this file: {e}")
        return 0


def has_saved_queue():
    return bpy.data.texts.get(TEXT_BLOCK) is not None


# --- Automatic save/load with the .blend ------------------------------------------

@persistent
def _on_save_pre(_dummy):
    save_to_blend(bpy.context)


@persistent
def _on_load_post(_dummy):
    # Defer: the window manager is not fully ready inside load_post
    bpy.app.timers.register(_deferred_load, first_interval=0.1)


def _deferred_load():
    load_from_blend(bpy.context)
    return None  # a timer returning a number would run again


def register_handlers():
    if _on_save_pre not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(_on_save_pre)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister_handlers():
    if _on_save_pre in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(_on_save_pre)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
