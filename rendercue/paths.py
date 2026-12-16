"""
RenderCue Path Utilities

Single place that decides where each job's frames are written, used by the
background worker, the UI preview, the completion summary and the
"Open Output Folder" operator so they can never disagree.

Output modes (settings.output_location):
- SCENE:  Use each scene's own Output Properties path (including '#' padding
          and Blender 5 path templates). Falls back to BLEND when the scene
          still points at Blender's default temp folder.
- BLEND:  //<BlendName>_RenderCue/<Scene>/<Scene>_####
- CUSTOM: <Custom Directory>/<Scene>/<Scene>_####
A per-job Output override always wins: <Override Dir>/<Scene>_####
"""

import os
import re
import sys
import tempfile

import bpy

# Characters that are illegal in file/folder names on at least one platform
_ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
MAX_FILENAME_LEN = 200
MAX_WINDOWS_PATH_LEN = 260


def _get(obj, key, default=None):
    """Read a value from a PropertyGroup or a manifest dict."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def sanitize_filename(name, max_len=MAX_FILENAME_LEN):
    """Make a scene name safe to use as a folder or file name on any OS.

    Scene names may contain '/', ':' etc., which would otherwise create
    unexpected sub-folders or fail on Windows.
    """
    if not name:
        return "unnamed"
    name = _ILLEGAL_FILENAME_CHARS.sub("_", name).strip().rstrip(".")
    if not name:
        name = "unnamed"
    if name.upper() in _WINDOWS_RESERVED:
        name = f"_{name}"
    if len(name) > max_len:
        name = name[:max_len]
    return name


def is_temp_dir(path):
    """True if path is inside the system temp folder or a top-level /tmp.

    Blender's default output path is '/tmp/', which on Windows resolves to
    the drive root (e.g. 'C:\\tmp\\'). Only a top-level tmp/temp folder is
    treated as temp, so a project folder like 'D:/Projects/temp' is not.
    """
    if not path:
        return True
    path = os.path.normcase(os.path.abspath(path))
    sys_temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    if path == sys_temp or path.startswith(sys_temp + os.sep):
        return True
    drive, rest = os.path.splitdrive(path)
    parts = [p for p in rest.replace("\\", "/").split("/") if p]
    return bool(parts) and parts[0].lower() in {"tmp", "temp"} and (
        len(parts) == 1 or sys.platform != "win32" or parts[0].lower() == "tmp")


def blend_output_root(blend_filepath=None):
    """//<BlendName>_RenderCue as an absolute path."""
    blend_filepath = blend_filepath if blend_filepath is not None else bpy.data.filepath
    blend_name = os.path.splitext(os.path.basename(blend_filepath))[0] or "Untitled"
    return bpy.path.abspath(f"//{blend_name}_RenderCue")


def scene_output_usable(scene):
    """True if the scene has its own (non-default, non-temp) output path."""
    fp = scene.render.filepath.strip()
    # Empty, or just the blend folder ('//', new scenes' default): every
    # scene would write 0001.png etc. into the same place, so treat as unset.
    if not fp or fp.replace("\\", "/").rstrip("/") in ("/", "", ".") or fp in ("//", "//./"):
        return False
    try:
        resolved = scene.render.frame_path(frame=scene.frame_start)
    except Exception:
        return False
    return not is_temp_dir(os.path.dirname(resolved))


def resolve_job_output(settings, job, scene, job_number=1, duplicate=False):
    """Decide where a job writes its frames (see _resolve_job_output).

    Every render profile except Final adds its own subfolder, e.g.
    '<folder>/preview/<file>', so a preview never overwrites a final render.
    """
    from . import profiles
    output_dir, pattern, mode = _resolve_job_output(settings, job, scene, job_number, duplicate)
    folder = profiles.folder_for(_get(job, "profile", "") or profiles.DEFAULT)
    if folder:
        output_dir = os.path.join(output_dir, folder)
        pattern = os.path.join(os.path.dirname(pattern), folder, os.path.basename(pattern))
    return output_dir, pattern, mode


def _resolve_job_output(settings, job, scene, job_number=1, duplicate=False):
    """Decide where a job writes its frames.

    Args:
        settings: RenderCueSettings or manifest dict (output_location,
            global_output_path).
        job: RenderCueJob or manifest job dict (override_output, output_path).
        scene: The job's bpy.types.Scene.
        job_number: 1-based index, used to keep duplicate jobs apart.
        duplicate: True if this scene appears earlier in the queue.

    Returns:
        tuple(str, str, str): (output_dir, filepath_pattern, mode)
        filepath_pattern is what to assign to scene.render.filepath; Blender
        then resolves '#' padding and templates per frame via frame_path().
        mode is 'OVERRIDE', 'SCENE', 'BLEND' or 'CUSTOM'.
    """
    scene_folder = sanitize_filename(scene.name)
    if duplicate:
        scene_folder = f"{scene_folder}_Job{job_number}"
    file_prefix = f"{sanitize_filename(scene.name)}_"

    # 1. Per-job override: files go straight into the chosen folder
    if _get(job, "override_output") and _get(job, "output_path"):
        output_dir = bpy.path.abspath(_get(job, "output_path"))
        if duplicate:
            output_dir = os.path.join(output_dir, f"Job{job_number}")
        return (os.path.normpath(output_dir),
                os.path.join(os.path.normpath(output_dir), file_prefix + "####"),
                'OVERRIDE')

    location = _get(settings, "output_location", 'SCENE')

    # 2. Scene's own output path
    if location == 'SCENE' and scene_output_usable(scene):
        # frame_path() resolves '#' and path templates without modifying the
        # scene, so this is safe to call while drawing the UI.
        pattern = scene.render.filepath
        resolved_dir = os.path.dirname(scene.render.frame_path(frame=scene.frame_start))
        if duplicate:
            # Keep a repeated scene's frames apart: <resolved dir>/JobN/<file>
            resolved_dir = os.path.join(resolved_dir, f"Job{job_number}")
            pattern = os.path.join(resolved_dir, os.path.basename(pattern))
        return (os.path.normpath(resolved_dir), pattern, 'SCENE')

    # 3. Custom directory / 4. next to the blend file
    if location == 'CUSTOM' and _get(settings, "global_output_path"):
        base = bpy.path.abspath(_get(settings, "global_output_path"))
        mode = 'CUSTOM'
    else:
        base = blend_output_root()
        mode = 'BLEND'
    output_dir = os.path.normpath(os.path.join(base, scene_folder))
    return (output_dir, os.path.join(output_dir, file_prefix + "####"), mode)


def describe_output(settings):
    """Short, human readable description of the output mode for the UI."""
    location = _get(settings, "output_location", 'SCENE')
    if location == 'SCENE':
        return "Each scene's Output path (or next to .blend if unset)"
    if location == 'CUSTOM':
        return "[Custom] / [Scene] / [Scene]_####"
    blend = os.path.splitext(os.path.basename(bpy.data.filepath))[0] or "Untitled"
    return f"// {blend}_RenderCue / [Scene] / [Scene]_####"


def check_output_dir(path):
    """Check an output folder can be created and written to.

    Returns:
        tuple(list[str], list[str]): (errors, warnings)
    """
    errors, warnings = [], []
    if not path:
        return ["Output path is empty"], warnings

    # Find the deepest existing parent to test permissions without creating
    # folders as a side effect of validation.
    probe = path
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if probe and os.path.isdir(probe) and not os.access(probe, os.W_OK):
        errors.append(f"No write permission for {probe}")

    if sys.platform == "win32" and len(path) > MAX_WINDOWS_PATH_LEN - 40:
        warnings.append(f"Output path is very long ({len(path)} characters); "
                        f"Windows may fail to write files")
    return errors, warnings


def job_output_dirs(settings):
    """Output folder of every job in the queue, in queue order.

    Returns:
        list[tuple]: (job, output_dir, mode) for jobs that have a scene.
    """
    seen = set()
    result = []
    for i, job in enumerate(settings.jobs):
        if not job.scene:
            continue
        duplicate = job.scene.name in seen
        seen.add(job.scene.name)
        out_dir, _pattern, mode = resolve_job_output(
            settings, job, job.scene, job_number=i + 1, duplicate=duplicate)
        result.append((job, out_dir, mode))
    return result


def common_output_dir(settings):
    """Deepest folder containing every job's output (for summaries)."""
    dirs = [d for _job, d, _mode in job_output_dirs(settings)]
    if not dirs:
        return blend_output_root()
    if len(dirs) == 1:
        return dirs[0]
    try:
        return os.path.commonpath(dirs)
    except ValueError:  # different drives on Windows
        return dirs[0]


def find_output_collisions(settings):
    """Jobs that would write their first frame to the same file.

    Typically two scenes sharing one Output Properties path. Video jobs are
    compared by their output file prefix.

    Returns:
        list[str]: Human readable descriptions, empty if none.
    """
    seen = {}
    names = set()
    problems = []
    for i, job in enumerate(settings.jobs):
        scene = job.scene
        if not scene:
            continue
        duplicate = scene.name in names
        names.add(scene.name)
        out_dir, pattern, mode = resolve_job_output(
            settings, job, scene, job_number=i + 1, duplicate=duplicate)
        if mode == 'SCENE' and not duplicate:
            first = scene.render.frame_path(frame=scene.frame_start)
        else:
            # RenderCue's own naming: unique per scene/job by construction
            first = pattern
        key = os.path.normcase(os.path.normpath(first))
        if key in seen:
            problems.append(f"Jobs {seen[key] + 1} and {i + 1} both write to {first}")
        else:
            seen[key] = i
    return problems
