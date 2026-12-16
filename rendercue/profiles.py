"""
RenderCue Render Profiles - named quality settings for a job.

A profile sets QUALITY only (how good and how fast), never WHAT is rendered:
frame range, camera and scene stay separate job settings.

    Preview  quick check of timing and motion
    Draft    check of lighting and look
    Final    the scene's own settings, untouched

A job stores only its profile's name. The job's own Resolution, Samples,
Denoising and Frame Step settings are its edits on top of the profile: when
one is on, the job shows "<Profile> (modified)", and Reset turns them off.

Every profile except Final writes into its own subfolder of the job's output
folder (".../preview/"), so a preview never overwrites a final render.

User profiles are saved in the add-on's user folder (profiles.json), so they
work in every .blend file. Built-in profiles can't be changed or removed.
"""

import json
import os
import re

FINAL = "Final"
DEFAULT = FINAL

# Quality fields a profile can set. A missing field means "use the scene's".
FIELDS = ("resolution_percentage", "samples", "denoise", "frame_step",
          "simplify", "motion_blur", "burn_in")

BUILTIN = (
    {"name": "Preview", "resolution_percentage": 25, "samples": 16, "denoise": True,
     "frame_step": 2, "simplify": True, "motion_blur": False, "burn_in": False},
    {"name": "Draft", "resolution_percentage": 50, "samples": 64, "denoise": True},
    {"name": FINAL},
)
BUILTIN_NAMES = {p["name"] for p in BUILTIN}

# Simplify limits used by a profile with "simplify" on
SIMPLIFY_SUBDIVISION = 1
SIMPLIFY_CHILD_PARTICLES = 0.2

# Job edits: (field, job toggle, job value)
JOB_EDITS = (
    ("resolution_percentage", "override_resolution", "resolution_scale"),
    ("samples", "override_samples", "samples"),
    ("denoise", "override_denoising", "use_denoising"),
    ("frame_step", "override_frame_step", "frame_step"),
)

_storage_dir = None  # tests set this; otherwise the add-on's user folder
_cache = {"path": None, "mtime": None, "profiles": []}


# --- Storage -------------------------------------------------------------------------

def set_storage_dir(path):
    """Where profiles.json lives (tests, or a studio-wide folder later)."""
    global _storage_dir
    _storage_dir = path
    _cache.update(path=None, mtime=None, profiles=[])


def storage_path():
    folder = _storage_dir
    if folder is None:
        import bpy
        package = __package__ or "rendercue"
        try:
            folder = bpy.utils.extension_path_user(package, create=True)
        except (AttributeError, ValueError, TypeError):
            folder = bpy.utils.user_resource('CONFIG', path="rendercue", create=True)
    return os.path.join(folder, "profiles.json")


def _clean(profile):
    """Only known fields with sensible values."""
    out = {"name": str(profile.get("name", "")).strip()[:64]}
    for key in FIELDS:
        if key not in profile or profile[key] is None:
            continue
        value = profile[key]
        if key in ("denoise", "simplify", "motion_blur", "burn_in"):
            out[key] = bool(value)
        elif key == "resolution_percentage":
            out[key] = max(1, min(int(value), 10000))
        else:
            out[key] = max(1, int(value))
    return out


def user_profiles():
    """User profiles from profiles.json (cached until the file changes)."""
    path = storage_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return []
    if _cache["path"] == path and _cache["mtime"] == mtime:
        return list(_cache["profiles"])
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = [_clean(p) for p in data.get("profiles", []) if isinstance(p, dict)]
    except (OSError, ValueError, TypeError, AttributeError):
        items = []
    items = [p for p in items if p["name"] and p["name"] not in BUILTIN_NAMES]
    _cache.update(path=path, mtime=mtime, profiles=items)
    return list(items)


def _write_user(items):
    path = storage_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "profiles": items}, f, indent=2)
    os.replace(tmp, path)
    _cache.update(path=None, mtime=None, profiles=[])


def save_user(profile):
    """Add or replace a user profile. Raises ValueError for a bad name."""
    profile = _clean(profile)
    name = profile["name"]
    if not name:
        raise ValueError("A profile needs a name")
    if name in BUILTIN_NAMES:
        raise ValueError(f"'{name}' is a built-in profile; choose another name")
    items = [p for p in user_profiles() if p["name"] != name] + [profile]
    _write_user(items)
    return profile


def remove_user(name):
    if name in BUILTIN_NAMES:
        raise ValueError(f"'{name}' is built in and can't be removed")
    _write_user([p for p in user_profiles() if p["name"] != name])


# --- Lookup --------------------------------------------------------------------------

def all_profiles():
    """Built-in profiles first, then the user's, by name."""
    return [dict(p) for p in BUILTIN] + sorted(user_profiles(), key=lambda p: p["name"].lower())


def get(name):
    for p in all_profiles():
        if p["name"] == name:
            return dict(p)  # a copy: callers may change it
    return None


def is_builtin(name):
    return name in BUILTIN_NAMES


def folder_for(name):
    """Output subfolder of a profile ('' for Final)."""
    if not name or name == FINAL:
        return ""
    folder = re.sub(r"[^\w\-]+", "_", name.strip().lower()).strip("_")
    return folder or "profile"


def describe(profile):
    """Short description for the UI, e.g. '25% size, 16 samples, every 2nd frame'."""
    if profile is None:
        return "Profile not found"
    parts = []
    if "resolution_percentage" in profile:
        parts.append(f"{profile['resolution_percentage']}% size")
    if "samples" in profile:
        parts.append(f"{profile['samples']} samples")
    if profile.get("denoise"):
        parts.append("denoised")
    step = profile.get("frame_step")
    if step and step > 1:
        parts.append("every 2nd frame" if step == 2 else f"every {step}th frame")
    if profile.get("simplify"):
        parts.append("simplified")
    if profile.get("motion_blur") is False:
        parts.append("no motion blur")
    if profile.get("burn_in"):
        parts.append("name burned in")
    return ", ".join(parts) if parts else "The scene's own settings"


# --- Jobs ----------------------------------------------------------------------------

def job_profile_name(job):
    return getattr(job, "profile", "") or DEFAULT


def effective(job):
    """The job's profile with the job's own edits applied (None if missing)."""
    profile = get(job_profile_name(job))
    if profile is None:
        return None
    for field, toggle, value in JOB_EDITS:
        if getattr(job, toggle, False):
            profile[field] = getattr(job, value)
    return profile


def is_modified(job):
    return any(getattr(job, toggle, False) for _f, toggle, _v in JOB_EDITS)


def reset(job):
    """Drop the job's edits so it uses its profile as is."""
    for _field, toggle, _value in JOB_EDITS:
        setattr(job, toggle, False)


def apply(job, name):
    """Give a job a profile, starting from the profile's own values."""
    job.profile = name
    reset(job)


def label(job):
    name = job_profile_name(job)
    if get(name) is None:
        return f"{name} (missing)"
    return f"{name} (modified)" if is_modified(job) else name


def from_job(job, name):
    """A new profile from what a job uses now (its profile plus its edits)."""
    profile = effective(job) or {}
    profile["name"] = name
    return _clean(profile)


def quality_overrides(profile, scene, engine, is_movie):
    """Worker overrides for a profile's quality settings, and the frame step.

    Returns (overrides, frame_step or None). Settings that don't apply to the
    engine are left out quietly: a profile is meant to work on any scene.
    A frame step is not used for video output, where it would make the video
    play too fast.
    """
    from . import version_compat
    out = []
    if not profile:
        return out, None
    if "resolution_percentage" in profile:
        out.append({"path": "render.resolution_percentage", "value": profile["resolution_percentage"]})
    if "samples" in profile and (engine == 'CYCLES' or version_compat.is_eevee_engine(engine)):
        out.append({"op": "samples", "value": profile["samples"]})
    if "denoise" in profile and engine == 'CYCLES':
        out.append({"path": "cycles.use_denoising", "value": profile["denoise"]})
    if profile.get("simplify"):
        render = scene.render
        sub, child = SIMPLIFY_SUBDIVISION, SIMPLIFY_CHILD_PARTICLES
        if render.use_simplify:  # never less simplified than the scene already is
            sub = min(sub, render.simplify_subdivision_render)
            child = min(child, render.simplify_child_particles_render)
        out += [{"path": "render.use_simplify", "value": True},
                {"path": "render.simplify_subdivision_render", "value": sub},
                {"path": "render.simplify_child_particles_render", "value": child}]
    if "motion_blur" in profile:
        out.append({"path": "render.use_motion_blur", "value": profile["motion_blur"]})
    if profile.get("burn_in"):
        out += [{"path": "render.use_stamp", "value": True},
                {"path": "render.use_stamp_note", "value": True},
                {"path": "render.stamp_note_text", "value": profile["name"].upper()}]
    step = profile.get("frame_step")
    return out, (step if step and not is_movie else None)
