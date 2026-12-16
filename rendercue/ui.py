"""
RenderCue UI - one panel, a Render menu entry and the status bar.

Layout (docs/PLAN.md, UX rules):

    Properties > Output > RenderCue
      Job list            enabled, status, scene, profile, frames
      Selected job        result, profile (+ / -), shot settings, More
      Where renders go    output location for the whole queue
      Render / Resume

    Render menu           Add Scene to RenderCue, Render Queue, Resume
    Status bar            progress, Pause and Stop in every workspace

The panel only draws; all logic lives in profiles, paths, checks and render.
"""

import os
import time

import bpy

from . import checks
from . import paths
from . import profiles
from . import version_compat
from .constants import UI_STATUS_ICONS


def _icon(name):
    return version_compat.get_icon(name)


def _active_job(settings):
    if 0 <= settings.active_job_index < len(settings.jobs):
        return settings.jobs[settings.active_job_index]
    return None


def _needs_camera_but_has_none(job):
    if job.override_camera:
        return job.camera is None
    return job.scene.camera is None and checks.scene_needs_camera(job.scene)


# --- Job list ----------------------------------------------------------------------------

class RENDER_UL_render_cue_jobs(bpy.types.UIList):
    """Queue row: enabled, status, scene, profile, frames."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if not item.scene:
            layout.label(text="Missing scene", icon=_icon('ERROR'))
            return
        no_camera = _needs_camera_but_has_none(item)
        missing_profile = profiles.get(profiles.job_profile_name(item)) is None

        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        if not item.enabled:
            row.active = False
        row.alert = no_camera or missing_profile or item.render_status == 'FAILED'

        status_icon = 'ERROR' if (no_camera or missing_profile) else \
            UI_STATUS_ICONS.get(item.render_status, 'QUESTION')
        row.label(text="", icon=_icon(status_icon))
        name = item.scene.name + (" (no camera)" if no_camera else "")
        row.label(text=name, translate=False)

        sub = row.row(align=True)
        sub.alignment = 'RIGHT'
        sub.active = False
        profile_text = profiles.label(item).replace(" (modified)", "*")
        if item.render_status == 'RENDERING' and item.total_frames:
            sub.label(text=f"{100 * item.completed_frames // item.total_frames}%")
        else:
            start, end, step = _frame_range(item)
            frames = f"{start}-{end}" + (f" x{step}" if step > 1 else "")
            sub.label(text=f"{profile_text}  {frames}", translate=False)


def _frame_range(job):
    from . import jobs
    try:
        return jobs.frame_range(job)
    except Exception:
        return job.scene.frame_start, job.scene.frame_end, 1


# --- Selected job --------------------------------------------------------------------------

def draw_profile_row(layout, job):
    """Profile dropdown with Blender-style + / - buttons, and what it does."""
    box = layout.box()
    row = box.row(align=True)
    row.label(text="Profile", icon=_icon('PRESET'))
    missing = profiles.get(profiles.job_profile_name(job)) is None
    sub = row.row(align=True)
    sub.alert = missing
    sub.menu("RENDERCUE_MT_profiles", text=profiles.label(job))
    if profiles.is_modified(job):
        sub.operator("rendercue.reset_profile", text="", icon=_icon('LOOP_BACK'))
    sub.operator("rendercue.add_profile", text="", icon=_icon('ADD'))
    sub.operator("rendercue.remove_profile", text="", icon=_icon('REMOVE'))

    info = box.row()
    info.scale_y = 0.8
    info.enabled = False
    text = profiles.describe(profiles.effective(job))
    folder = profiles.folder_for(profiles.job_profile_name(job))
    if folder and not missing:
        text += f"  →  {folder}/"
    info.label(text=text)
    return box


def _toggle_row(col, job, toggle, heading, draw_value, fallback_text):
    """Blender-style row: [x] Heading  value  (or the value it would use)."""
    row = col.row(heading=heading, align=True)
    row.prop(job, toggle, text="")
    sub = row.row(align=True)
    if getattr(job, toggle):
        draw_value(sub)
    else:
        sub.active = False
        sub.label(text=fallback_text)


def _profile_value_text(job, field, fmt):
    profile = profiles.get(profiles.job_profile_name(job)) or {}
    if field in profile:
        return f"{fmt(profile[field])} ({profiles.job_profile_name(job)})"
    return "Scene setting"


def draw_quality(layout, settings, job):
    """The job's edits on top of its profile (collapsed unless edited)."""
    open_ = settings.ui_show_render or profiles.is_modified(job)
    row = layout.row()
    row.prop(settings, "ui_show_render", text="Adjust This Job",
             icon=_icon('TRIA_DOWN' if open_ else 'TRIA_RIGHT'), emboss=False)
    if not open_:
        return
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    _toggle_row(col, job, "override_resolution", "Resolution %",
                lambda r: r.prop(job, "resolution_scale", text=""),
                _profile_value_text(job, "resolution_percentage", lambda v: f"{v}%"))
    _toggle_row(col, job, "override_samples", "Samples",
                lambda r: r.prop(job, "samples", text=""),
                _profile_value_text(job, "samples", str))
    _toggle_row(col, job, "override_denoising", "Denoise",
                lambda r: r.prop(job, "use_denoising", text="On"),
                _profile_value_text(job, "denoise", lambda v: "On" if v else "Off"))
    _toggle_row(col, job, "override_frame_step", "Frame Step",
                lambda r: r.prop(job, "frame_step", text=""),
                _profile_value_text(job, "frame_step", str))


def draw_shot(layout, settings, job):
    """What to render: frame range, camera, output folder."""
    scene = job.scene
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False

    def frames(r):
        r.prop(job, "frame_start", text="")
        r.prop(job, "frame_end", text="")
    _toggle_row(col, job, "override_frame_range", "Frames", frames,
                f"{scene.frame_start} - {scene.frame_end} (scene)")
    _toggle_row(col, job, "override_camera", "Camera",
                lambda r: r.prop(job, "camera", text=""),
                f"{scene.camera.name} (scene)" if scene.camera else "None")

    def output(r):
        r.prop(job, "output_path", text="")
    out_dir = ""
    try:
        out_dir = paths.resolve_job_output(settings, job, scene, settings.active_job_index + 1)[0]
    except Exception:
        pass
    row = col.row(heading="Output", align=True)
    row.prop(job, "override_output", text="")
    sub = row.row(align=True)
    if job.override_output:
        output(sub)
    else:
        sub.active = False
        sub.label(text=_short_path(out_dir) or "Not set")
    sub.operator("rendercue.open_output_folder", text="", icon=_icon('FILE_FOLDER'))


def _short_path(path, keep=3):
    parts = os.path.normpath(path).split(os.sep) if path else []
    return path if len(parts) <= keep else "…" + os.sep + os.sep.join(parts[-keep:])


def draw_more(layout, settings, job):
    """Less common scene settings, collapsed by default."""
    active = any(getattr(job, t) for t in (
        "override_engine", "override_format", "override_view_layer", "override_transparent",
        "override_compositor", "override_device", "override_time_limit",
        "override_persistent_data"))
    open_ = settings.ui_show_job_output or active
    row = layout.row()
    row.prop(settings, "ui_show_job_output", text="More",
             icon=_icon('TRIA_DOWN' if open_ else 'TRIA_RIGHT'), emboss=False)
    if not open_:
        return
    scene = job.scene
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    _toggle_row(col, job, "override_engine", "Engine",
                lambda r: r.prop(job, "render_engine", text=""), f"{scene.render.engine} (scene)")
    _toggle_row(col, job, "override_format", "Format",
                lambda r: r.prop(job, "render_format", text=""),
                f"{version_compat.get_image_format(scene)} (scene)")
    _toggle_row(col, job, "override_view_layer", "View Layer",
                lambda r: r.prop_search(job, "view_layer", scene, "view_layers", text=""),
                "All enabled layers")
    _toggle_row(col, job, "override_transparent", "Transparent",
                lambda r: r.prop(job, "film_transparent", text="On"),
                "On (scene)" if scene.render.film_transparent else "Off (scene)")
    _toggle_row(col, job, "override_compositor", "Compositing",
                lambda r: r.prop(job, "use_compositor", text="On"),
                "On (scene)" if scene.render.use_compositing else "Off (scene)")
    engine = job.render_engine if job.override_engine else scene.render.engine
    if engine == 'CYCLES':
        _toggle_row(col, job, "override_device", "Device",
                    lambda r: r.prop(job, "device", text=""), f"{scene.cycles.device} (scene)")
        _toggle_row(col, job, "override_time_limit", "Time Limit",
                    lambda r: r.prop(job, "time_limit", text=""), "Scene setting")
        _toggle_row(col, job, "override_persistent_data", "Persistent Data",
                    lambda r: r.prop(job, "use_persistent_data", text="On"), "Scene setting")


def draw_result(layout, job):
    """Result of the job's last render: reason and log."""
    if not (job.status_reason or job.log_path):
        return
    row = layout.row(align=True)
    failed = job.render_status == 'FAILED'
    row.alert = failed
    row.label(text=job.status_reason or "Last render finished",
              icon=_icon('ERROR' if failed else 'INFO'))
    if job.log_path:
        row.operator("rendercue.open_job_log", text="Log", icon=_icon('TEXT'))


def draw_selected_job(layout, context, settings):
    job = _active_job(settings)
    if job is None or job.scene is None:
        return
    box = layout.box()
    box.label(text=job.scene.name, icon=_icon('SCENE_DATA'), translate=False)
    draw_result(box, job)
    for issue in checks.check_job(context, job, settings.active_job_index + 1):
        row = box.row()
        row.alert = issue.level == checks.ERROR
        text = issue.message.split(": ", 1)[-1]
        row.label(text=text, icon=_icon('ERROR' if issue.level == checks.ERROR else 'INFO'))
    draw_profile_row(box, job)
    draw_quality(box, settings, job)
    draw_shot(box, settings, job)
    draw_more(box, settings, job)


# --- Queue -------------------------------------------------------------------------------

def draw_output_location(layout, settings):
    open_ = settings.ui_show_global_output
    row = layout.row()
    row.prop(settings, "ui_show_global_output", text="Where Renders Go",
             icon=_icon('TRIA_DOWN' if open_ else 'TRIA_RIGHT'), emboss=False)
    if not open_:
        return
    col = layout.column()
    col.prop(settings, "output_location", expand=True)
    if settings.output_location == 'CUSTOM':
        col.prop(settings, "global_output_path", text="")
    sub = col.row()
    sub.active = False
    sub.label(text=paths.describe_output(settings))


def draw_start(layout, settings):
    if settings.resume_run_dir:
        box = layout.box()
        what = "Paused" if settings.resume_paused else "Stopped"
        box.label(text=f"{what} render: {settings.resume_label}", icon=_icon('PAUSE'))
        row = box.row()
        row.scale_y = 1.6
        row.operator("rendercue.resume_render", icon=_icon('PLAY'), text="Resume")
        row = box.row(align=True)
        row.operator("rendercue.confirm_render", icon=_icon('FILE_REFRESH'),
                     text="Start Over With Your Changes")
        row.operator("rendercue.discard_resume", icon=_icon('TRASH'), text="")
        return
    row = layout.row()
    row.scale_y = 1.6
    row.enabled = any(j.enabled and j.scene for j in settings.jobs)
    row.operator("rendercue.confirm_render", icon=_icon('RENDER_ANIMATION'), text="Render Queue")


def draw_last_result(layout, settings):
    if settings.last_render_status == 'NONE' or not settings.last_render_message:
        return
    icons = {'SUCCESS': 'CHECKMARK', 'FAILED': 'ERROR', 'CANCELLED': 'CANCEL', 'PAUSED': 'PAUSE'}
    row = layout.row(align=True)
    row.alert = settings.last_render_status == 'FAILED'
    row.label(text=settings.last_render_message,
              icon=_icon(icons.get(settings.last_render_status, 'INFO')))
    row.operator("rendercue.clear_status", text="", icon=_icon('X'))


def draw_progress(layout, settings):
    """While rendering: progress, which file, Pause / Stop."""
    box = layout.box()
    total = settings.total_frames_to_render
    factor = settings.finished_frames_count / total if total else 0.0
    text = status_bar_text(settings).replace("RenderCue  ", "")
    if hasattr(box, "progress"):
        box.progress(factor=factor, type='BAR', text=text)
    else:
        box.label(text=text)
    if settings.average_frame_seconds > 0 or settings.skipped_frames_count:
        details = []
        if settings.average_frame_seconds > 0:
            details.append(f"{settings.average_frame_seconds:.1f}s per frame")
        if settings.skipped_frames_count:
            details.append(f"{settings.skipped_frames_count} existing frames kept")
        row = box.row()
        row.active = False
        row.label(text=", ".join(details))
    if settings.saved_during_render:
        box.label(text="Your saved changes will be used in the next render", icon=_icon('INFO'))
    row = box.row(align=True)
    row.scale_y = 1.4
    if settings.pause_requested:
        row.label(text="Pausing after this video..." if settings.current_job_is_video
                  else "Pausing after the current frame...", icon=_icon('PAUSE'))
    else:
        row.operator("rendercue.pause_render", icon=_icon('PAUSE'), text="Pause")
    row.operator("rendercue.stop_render", icon=_icon('CANCEL'), text="Stop")


class RENDERCUE_PT_queue(bpy.types.Panel):
    """RenderCue: render several scenes in the background."""
    bl_idname = "RENDERCUE_PT_queue"
    bl_label = "RenderCue"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "output"

    def draw(self, context):
        layout = self.layout
        settings = context.window_manager.rendercue

        if settings.is_rendering:
            draw_progress(layout, settings)

        if not settings.jobs and bpy.data.texts.get(".rendercue_data"):
            row = layout.row(align=True)
            row.label(text="This file has a saved queue", icon=_icon('INFO'))
            row.operator("rendercue.load_data", icon=_icon('IMPORT'), text="Load")

        row = layout.row()
        row.template_list("RENDER_UL_render_cue_jobs", "", settings, "jobs",
                          settings, "active_job_index", rows=4)
        col = row.column(align=True)
        col.operator("rendercue.add_job", icon=_icon('ADD'), text="")
        col.operator("rendercue.remove_job", icon=_icon('REMOVE'), text="")
        col.separator()
        col.menu("RENDERCUE_MT_job_context_menu", icon=_icon('DOWNARROW_HLT'), text="")
        col.separator()
        col.operator("rendercue.move_job", icon=_icon('TRIA_UP'), text="").direction = 'UP'
        col.operator("rendercue.move_job", icon=_icon('TRIA_DOWN'), text="").direction = 'DOWN'

        row = layout.row(align=True)
        row.operator("rendercue.populate_all", icon=_icon('SCENE_DATA'), text="Add All Scenes")
        row.menu("RENDERCUE_MT_presets_menu", icon=_icon('FILE'), text="Queue File")

        if not settings.jobs:
            row = layout.row()
            row.active = False
            row.label(text="Add a scene with + or Add All Scenes")
            return

        draw_selected_job(layout, context, settings)
        draw_output_location(layout, settings)
        if not settings.is_rendering:
            draw_start(layout, settings)
            draw_last_result(layout, settings)


# --- Menus -------------------------------------------------------------------------------

class RENDERCUE_MT_job_context_menu(bpy.types.Menu):
    """Job options."""
    bl_label = "Job Options"
    bl_idname = "RENDERCUE_MT_job_context_menu"

    def draw(self, context):
        layout = self.layout
        settings = context.window_manager.rendercue
        layout.operator("rendercue.move_job_to_top", icon=_icon('TRIA_UP_BAR'))
        layout.operator("rendercue.move_job_to_bottom", icon=_icon('TRIA_DOWN_BAR'))
        layout.separator()
        if _active_job(settings) is not None:
            op = layout.operator("rendercue.switch_to_job_scene", text="Go to Scene",
                                 icon=_icon('SCENE_DATA'))
            op.index = settings.active_job_index
            layout.operator("rendercue.open_output_folder", text="Open Output Folder",
                            icon=_icon('FILE_FOLDER'))
            layout.operator("rendercue.open_job_log", text="Open Log", icon=_icon('TEXT'))
        layout.separator()
        layout.operator("rendercue.validate_queue", text="Check Queue", icon=_icon('CHECKMARK'))
        layout.separator()
        layout.operator("rendercue.remove_job", text="Remove Job", icon=_icon('TRASH'))


class RENDERCUE_MT_presets_menu(bpy.types.Menu):
    """Save the queue to a file or load one (quality presets are render profiles)."""
    bl_label = "Queue File"
    bl_idname = "RENDERCUE_MT_presets_menu"

    def draw(self, context):
        layout = self.layout
        layout.operator("rendercue.save_preset", icon=_icon('FILE_TICK'))
        layout.operator("rendercue.load_preset", icon=_icon('FILE_FOLDER'))


class RENDERCUE_MT_profiles(bpy.types.Menu):
    """Render profiles: quality settings for the selected job."""
    bl_idname = "RENDERCUE_MT_profiles"
    bl_label = "Render Profile"

    def draw(self, context):
        layout = self.layout
        settings = context.window_manager.rendercue
        job = _active_job(settings)
        current = profiles.job_profile_name(job) if job else None
        builtin_done = False
        for profile in profiles.all_profiles():
            name = profile["name"]
            if not profiles.is_builtin(name) and not builtin_done:
                layout.separator()
                builtin_done = True
            icon = 'CHECKMARK' if name == current else 'BLANK1'
            layout.operator("rendercue.set_profile", text=name, icon=_icon(icon)).name = name
        if current and profiles.get(current) is not None and len(settings.jobs) > 1:
            layout.separator()
            op = layout.operator("rendercue.set_profile", text=f"Use {current} for All Jobs",
                                 icon=_icon('DUPLICATE'))
            op.name, op.all_jobs = current, True


def draw_render_menu(self, context):
    """Entries in the top bar's Render menu."""
    settings = context.window_manager.rendercue
    layout = self.layout
    layout.separator()
    layout.operator("rendercue.add_job", text="Add Scene to RenderCue", icon=_icon('ADD'))
    if settings.resume_run_dir and not settings.is_rendering:
        layout.operator("rendercue.resume_render", text="Resume RenderCue Queue", icon=_icon('PLAY'))
    layout.operator("rendercue.confirm_render", text="Render RenderCue Queue",
                    icon=_icon('RENDER_ANIMATION'))


# --- Status bar ----------------------------------------------------------------------------

def status_bar_text(settings):
    """One short line for Blender's status bar while a render runs."""
    if settings.pause_requested:
        return ("RenderCue: pausing after this video..." if settings.current_job_is_video
                else "RenderCue: pausing after the current frame...")
    parts = [f"RenderCue  Job {settings.current_job_index + 1}/{settings.total_jobs_count}"]
    if settings.total_frames_to_render > 0:
        pct = 100 * settings.finished_frames_count / settings.total_frames_to_render
        parts.append(f"{pct:.0f}%")
    if settings.etr and settings.etr != "--:--":
        parts.append(f"{settings.etr} left")
    if settings.snapshot_label:
        parts.append(f"file as of {settings.snapshot_label}")
    return " · ".join(parts)


def draw_status_bar(self, context):
    """RenderCue in Blender's status bar, visible in every workspace.

    Rendering: progress, time left, which version of the file, Pause, Stop.
    Paused: a reminder with Resume. Finished: the result, for a few seconds.
    """
    settings = getattr(context.window_manager, "rendercue", None)
    if settings is None:
        return
    layout = self.layout

    if settings.is_rendering:
        row = layout.row(align=True)
        row.label(text=status_bar_text(settings),
                  icon=_icon('PAUSE' if settings.pause_requested else 'RENDER_ANIMATION'))
        if not settings.pause_requested:
            row.operator("rendercue.pause_render", text="", icon=_icon('PAUSE'))
        row.operator("rendercue.stop_render", text="", icon=_icon('CANCEL'))
        return

    if settings.resume_run_dir and settings.resume_paused:
        row = layout.row(align=True)
        row.label(text=f"RenderCue paused: {settings.resume_label}", icon=_icon('PAUSE'))
        row.operator("rendercue.resume_render", text="Resume", icon=_icon('PLAY'))
        return

    # The result of the last render, for a few seconds
    try:
        prefs = context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return
    if not (prefs.show_completion_statusbar and settings.completion_statusbar_timestamp > 0):
        return
    if time.time() - settings.completion_statusbar_timestamp >= prefs.statusbar_display_seconds:
        return
    icons = {'SUCCESS': 'CHECKMARK', 'FAILED': 'ERROR', 'CANCELLED': 'CANCEL', 'PAUSED': 'PAUSE'}
    layout.label(text=f"RenderCue: {settings.last_render_message}",
                 icon=_icon(icons.get(settings.last_render_status, 'INFO')))


# --- Registration --------------------------------------------------------------------------

_CLASSES = (
    RENDER_UL_render_cue_jobs,
    RENDERCUE_MT_job_context_menu,
    RENDERCUE_MT_presets_menu,
    RENDERCUE_MT_profiles,
    RENDERCUE_PT_queue,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.STATUSBAR_HT_header.append(draw_status_bar)
    bpy.types.TOPBAR_MT_render.append(draw_render_menu)


def unregister():
    for menu, fn in ((bpy.types.STATUSBAR_HT_header, draw_status_bar),
                     (bpy.types.TOPBAR_MT_render, draw_render_menu)):
        try:
            menu.remove(fn)
        except (AttributeError, ValueError):
            pass
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
