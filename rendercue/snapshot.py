"""
RenderCue Snapshot - freeze the file at the moment Render is pressed.

Every job of a run renders from one copy of the .blend saved when the user
pressed Render. That way:

- unsaved changes are rendered (what you see is what renders),
- edits made while the queue renders, or while it is stopped, never leak
  into the remaining frames, so a resumed render matches an unbroken one.

The copy is saved in the SAME folder as the .blend, as a hidden file. When a
file is saved elsewhere, Blender only rewrites asset paths (textures,
libraries), not the render output path, simulation bake folders or File
Output nodes. A copy elsewhere would therefore write and read '//' paths in
the wrong place (verified on Blender 4.2 and 5.3).
"""

import os
import shutil
import sys

import bpy

SUFFIX = ".rendercue.blend"


def snapshot_path(blend_path):
    """Hidden snapshot file next to the .blend: '.<name>.rendercue.blend'."""
    folder, name = os.path.split(blend_path)
    return os.path.join(folder, "." + os.path.splitext(name)[0] + SUFFIX)


def folder_error(blend_path):
    """Why the snapshot can't be written next to the .blend, or ''."""
    folder = os.path.dirname(blend_path)
    if not os.path.isdir(folder):
        return f"The folder of the .blend file no longer exists: {folder}"
    if not os.access(folder, os.W_OK):
        return f"Can't write to the folder of the .blend file: {folder}"
    return ""


def space_error(blend_path, margin=2.0):
    """'' or why there's no room for the snapshot next to the .blend.

    The copy is about the size of the saved file (unsaved changes can make it
    larger), so ask for twice that, plus 100 MB for the renders to start.
    """
    try:
        needed = int(os.path.getsize(blend_path) * margin) + 100 * 1024 * 1024
        free = shutil.disk_usage(os.path.dirname(blend_path)).free
    except OSError:
        return ""
    if free < needed:
        return (f"Not enough disk space next to the .blend file to render: "
                f"{free // 2**20} MB free, about {needed // 2**20} MB needed")
    return ""


def create(blend_path=None):
    """Save the current file, as it is in memory, to its snapshot path.

    The open file keeps its name and its unsaved-changes state.
    Raises OSError or RuntimeError when the copy can't be written.
    """
    blend_path = blend_path or bpy.data.filepath
    if not blend_path:
        raise RuntimeError("Save the file once first")
    path = snapshot_path(blend_path)
    # Remove the previous snapshot first, so Blender doesn't keep a
    # '.blend1' backup of it (Save Versions preference).
    remove(path)
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=False,
                                check_existing=False)
    if not os.path.isfile(path):
        raise OSError(f"Blender did not write the snapshot: {path}")
    _hide_on_windows(path)
    return path


def remove(path):
    """Delete a snapshot and any backup Blender made of it."""
    if not path or not path.endswith(SUFFIX):
        return  # never delete anything that isn't a snapshot
    for candidate in (path, path + "1"):
        try:
            os.remove(candidate)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _hide_on_windows(path):
    if sys.platform != "win32":
        return  # the leading dot hides it on macOS and Linux
    try:
        import ctypes
        FILE_ATTRIBUTE_HIDDEN = 0x02
        ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN)
    except Exception:
        pass
