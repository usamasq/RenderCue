"""
RenderCue Render Operator - starts a queue run and mirrors its progress in the UI.

All rendering happens in separate Blender processes managed by runner.py,
one per job, so Blender stays responsive and jobs cannot affect each other.
This module only translates between the runner and the UI properties.

Every run renders a snapshot of the file taken when Render is pressed
(snapshot.py), so edits made while it renders never reach the remaining
frames, and a stopped run can be resumed with exactly the same file.
"""

import atexit
import logging
import os
import time

import bpy
from bpy.app.handlers import persistent

from . import jobs as job_specs
from . import runner as queue_runner
from . import snapshot
from .notifications import send_webhook, show_notification

log = logging.getLogger("RenderCue")

# The active run (one at a time), kept at module level so it can be stopped
# from any operator and killed if Blender exits.
_active_run = None

# Runner job state -> RenderCueJob.render_status
_STATUS_MAP = {
    queue_runner.PENDING: 'PENDING',
    queue_runner.RUNNING: 'RENDERING',
    queue_runner.DONE: 'COMPLETED',
    queue_runner.DONE_WITH_SKIPS: 'COMPLETED',
    queue_runner.FAILED: 'FAILED',
    queue_runner.CANCELLED: 'CANCELLED',
    queue_runner.PAUSED: 'PAUSED',
}


def active_run():
    return _active_run


def _cleanup_at_exit():
    if _active_run and not _active_run.finished:
        _active_run.cancel()


atexit.register(_cleanup_at_exit)


def runs_root():
    """Folder that keeps run logs and status (survives Blender restarts)."""
    try:
        return bpy.utils.extension_path_user(__package__, path="runs", create=True)
    except (AttributeError, ValueError, TypeError):
        # Legacy add-on install (not an extension)
        return bpy.utils.user_resource('SCRIPTS', path="rendercue_runs", create=True)


def _format_duration(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")


def _tag_redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {'PROPERTIES', 'VIEW_3D', 'STATUSBAR'}:
                area.tag_redraw()


def _time_label(timestamp):
    """'14:32' today, 'Dec 14 14:32' on another day."""
    if not timestamp:
        return ""
    t = time.localtime(timestamp)
    if time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d"):
        return time.strftime("%H:%M", t)
    return time.strftime("%b %d %H:%M", t)


def refresh_resumable(context=None):
    """Look for a stopped render of the open file that can be resumed."""
    context = context or bpy.context
    wm = getattr(context, "window_manager", None)
    settings = getattr(wm, "rendercue", None)
    if settings is None:
        return
    run_dir = None
    if bpy.data.filepath and not (_active_run and not _active_run.finished):
        run_dir = queue_runner.find_resumable(runs_root(), bpy.data.filepath)
    settings.resume_run_dir = run_dir or ""
    settings.resume_label = ""
    settings.resume_paused = False
    if run_dir:
        data = queue_runner.read_run(run_dir) or {}
        settings.resume_paused = bool(data.get("paused"))
        jobs = data.get("jobs", [])
        done = sum(1 for j in jobs if j.get("state") in queue_runner.FINISHED_OK)
        settings.resume_label = (f"{done} of {len(jobs)} job(s) done, "
                                 f"file as of {_time_label(data.get('snapshot_time'))}")


class _RunMonitor:
    """Shared by Render and Resume: starts a QueueRun and follows it."""

    _timer = None

    def _begin(self, context, run):
        global _active_run
        settings = context.window_manager.rendercue
        # Reset UI state
        for job in settings.jobs:
            job.render_status = 'PENDING'
            job.status_reason = ""
            job.log_path = ""
            job.completed_frames = 0
            job.total_frames = 0
        settings.is_rendering = True
        settings.stop_requested = False
        settings.pause_requested = False
        settings.current_job_is_video = False
        settings.saved_during_render = False
        settings.snapshot_label = _time_label(run.snapshot_time)
        settings.total_jobs_count = len(run.specs)
        settings.progress_message = "Resuming..." if run.resumed else "Starting..."
        settings.etr = "--:--"

        try:
            run.start()
        except OSError as e:
            settings.is_rendering = False
            if not run.resumed:
                snapshot.remove(run.blend_path)
            self.report({'ERROR'}, f"Could not start rendering: {e}")
            return {'CANCELLED'}
        _active_run = run
        settings.resume_run_dir = ""
        settings.resume_label = ""
        settings.resume_paused = False
        log.info(f"Rendering {len(run.specs)} job(s) from {run.blend_path}, logs in {run.run_dir}")

        self._sync(context, run)
        wm = context.window_manager
        self._timer = wm.event_timer_add(1.0, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        run = _active_run
        settings = context.window_manager.rendercue
        if run is None:
            return self._finish(context, None)
        if settings.stop_requested and not run.finished:
            run.cancel()
        running = run.poll() if not run.finished else False
        self._sync(context, run)
        if not running:
            return self._finish(context, run)
        return {'PASS_THROUGH'}

    # --- UI sync ---------------------------------------------------------------

    def _sync(self, context, run):
        """Copy the runner's state into the UI properties."""
        settings = context.window_manager.rendercue
        for job_state in run.jobs:
            idx = job_state["index"]
            if idx >= len(settings.jobs):
                continue
            job = settings.jobs[idx]
            if job.scene is None or job.scene.name != job_state.get("scene", job.scene.name):
                continue  # the queue was reordered since this run started
            job.render_status = _STATUS_MAP.get(job_state["state"], 'PENDING')
            reason = job_state["reason"] or "; ".join(job_state["warnings"])
            job.status_reason = reason
            job.log_path = job_state["log"]
            job.completed_frames = job_state["frames_done"] + job_state["frames_skipped"]
            job.total_frames = job_state["frames_total"]
            if job_state["started_at"]:
                job.start_time = job_state["started_at"]
            if job_state["ended_at"]:
                job.end_time = job_state["ended_at"]

        totals = run.counts()
        settings.finished_frames_count = totals["frames_done"] + totals["frames_skipped"]
        settings.total_frames_to_render = totals["frames_total"]
        settings.skipped_frames_count = totals["frames_skipped"]
        settings.failed_frames_count = 0
        settings.pause_requested = run.pause_requested
        current = run.current_job
        settings.current_job_is_video = bool(current and current.get("is_movie"))
        if current:
            settings.current_job_index = [j["id"] for j in run.jobs].index(current["id"])
            settings.average_frame_seconds = current["average_frame_seconds"]
            done = current["frames_done"] + current["frames_skipped"]
            settings.progress_message = f"{current['label']}: frame {done}/{current['frames_total']}"
            remaining = totals["frames_total"] - settings.finished_frames_count
            if current["average_frame_seconds"] > 0 and remaining > 0:
                settings.etr = _format_duration(remaining * current["average_frame_seconds"])
        _tag_redraw(context)

    def _finish(self, context, run):
        global _active_run
        wm = context.window_manager
        settings = wm.rendercue
        if self._timer:
            wm.event_timer_remove(self._timer)
            self._timer = None
        settings.is_rendering = False
        settings.stop_requested = False
        settings.pause_requested = False
        _active_run = None
        if run is None:
            return {'CANCELLED'}

        totals = run.counts()
        duration = _format_duration((run.ended_at or time.time()) - (run.started_at or time.time()))
        failed = [j for j in run.jobs if j["state"] == queue_runner.FAILED]

        settings.completion_statusbar_timestamp = time.time()

        # Keep the snapshot only while the run can still be resumed
        if not run.interrupted:
            snapshot.remove(run.blend_path)
        settings.saved_during_render = False
        refresh_resumable(context)

        if run.paused and not run.cancelled:
            settings.last_render_status = 'PAUSED'
            message = (f"Paused with {totals['done']} of {len(run.jobs)} job(s) done. "
                       f"Resume continues where it stopped")
        elif run.cancelled:
            settings.last_render_status = 'CANCELLED'
            message = (f"Stopped after {totals['done']} of {len(run.jobs)} job(s). "
                       f"Resume continues where it stopped")
        elif failed:
            settings.last_render_status = 'FAILED'
            message = (f"{len(failed)} of {len(run.jobs)} job(s) failed. "
                       f"{failed[0]['label']}: {failed[0]['reason']}")
        else:
            settings.last_render_status = 'SUCCESS'
            skipped = f", {totals['frames_skipped']} existing skipped" if totals["frames_skipped"] else ""
            message = f"{totals['done']} job(s), {totals['frames_done']} frames{skipped} in {duration}"
        settings.last_render_message = message
        settings.progress_message = message
        log.info(f"Queue finished: {message}")

        prefs = context.preferences.addons[__package__].preferences
        titles = {'SUCCESS': "RenderCue finished", 'FAILED': "RenderCue: jobs failed",
                  'CANCELLED': "RenderCue stopped", 'PAUSED': "RenderCue paused"}
        title = titles[settings.last_render_status]
        user_ended = run.cancelled or run.paused  # the user is at the computer
        if prefs.show_notifications and not user_ended:
            show_notification(title, message)
        if prefs.webhook_url and not user_ended:
            send_webhook(prefs.webhook_url, message, title=title,
                         color=0xff0000 if failed else 0x00ff00)

        _tag_redraw(context)
        return {'FINISHED'}


class RENDERCUE_OT_batch_render(_RunMonitor, bpy.types.Operator):
    """Render all enabled jobs in the background. Blender stays responsive."""

    bl_idname = "rendercue.batch_render"
    bl_label = "Render Cue"
    bl_description = ("Render all enabled jobs in the background, from a snapshot of the file "
                      "as it is now. Changes you make while it renders are not used")
    bl_options = {'REGISTER'}

    def execute(self, context):
        if _active_run and not _active_run.finished:
            self.report({'WARNING'}, "A queue is already rendering")
            return {'CANCELLED'}
        if not bpy.data.filepath:
            self.report({'ERROR'}, "Save the file once, so RenderCue knows where your project is")
            return {'CANCELLED'}

        specs = job_specs.build_job_specs(context)
        if not specs:
            self.report({'WARNING'}, "No enabled jobs to render")
            return {'CANCELLED'}

        error = snapshot.folder_error(bpy.data.filepath) or snapshot.space_error(bpy.data.filepath)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        taken_at = time.time()
        try:
            snap = snapshot.create(bpy.data.filepath)
        except (OSError, RuntimeError) as e:
            self.report({'ERROR'}, f"Could not save a copy of the file to render: {e}")
            return {'CANCELLED'}

        blend_name = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
        run_dir = os.path.join(runs_root(), f"{time.strftime('%Y%m%d-%H%M%S')}_{blend_name}")
        run = queue_runner.QueueRun(snap, specs, run_dir,
                                    queue_runner.blender_command(bpy.app.binary_path),
                                    source=bpy.data.filepath, snapshot_time=taken_at)
        return self._begin(context, run)

class RENDERCUE_OT_pause_render(bpy.types.Operator):
    """Pause after the frame being rendered"""

    bl_idname = "rendercue.pause_render"
    bl_label = "Pause"
    bl_description = ("Pause after the frame being rendered. Nothing is lost, and Resume "
                      "continues with the same version of the file. A video job finishes "
                      "its file first")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(_active_run and not _active_run.finished
                    and not _active_run.pause_requested)

    def execute(self, context):
        _active_run.request_pause()
        settings = context.window_manager.rendercue
        settings.pause_requested = True
        _tag_redraw(context)
        self.report({'INFO'}, "Pausing after this video" if settings.current_job_is_video
                    else "Pausing after the current frame")
        return {'FINISHED'}


class RENDERCUE_OT_resume_render(_RunMonitor, bpy.types.Operator):
    """Continue the last stopped render of this file"""

    bl_idname = "rendercue.resume_render"
    bl_label = "Resume"
    bl_description = ("Continue the stopped render with the file as it was when that render "
                      "started. Finished jobs and frames are kept")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        settings = context.window_manager.rendercue
        return bool(settings.resume_run_dir) and not settings.is_rendering

    def execute(self, context):
        if _active_run and not _active_run.finished:
            self.report({'WARNING'}, "A queue is already rendering")
            return {'CANCELLED'}
        settings = context.window_manager.rendercue
        try:
            run = queue_runner.QueueRun.resume(
                settings.resume_run_dir, queue_runner.blender_command(bpy.app.binary_path))
        except (OSError, ValueError, KeyError) as e:
            refresh_resumable(context)
            self.report({'ERROR'}, f"Can't resume: {e}")
            return {'CANCELLED'}
        return self._begin(context, run)


class RENDERCUE_OT_discard_resume(bpy.types.Operator):
    """Forget the stopped render and delete its copy of the file"""

    bl_idname = "rendercue.discard_resume"
    bl_label = "Discard Stopped Render"
    bl_description = ("Forget the stopped render and delete the copy of the file it kept for "
                      "Resume. Rendered frames are kept")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        settings = context.window_manager.rendercue
        return bool(settings.resume_run_dir) and not settings.is_rendering

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        settings = context.window_manager.rendercue
        data = queue_runner.read_run(settings.resume_run_dir) or {}
        snapshot.remove(data.get("blend", ""))
        refresh_resumable(context)
        _tag_redraw(context)
        return {'FINISHED'}


@persistent
def _on_save_post(*_args):
    """Saving while a queue renders: tell the user the render won't use it."""
    if _active_run and not _active_run.finished:
        settings = getattr(bpy.context.window_manager, "rendercue", None)
        if settings is not None:
            settings.saved_during_render = True


@persistent
def _on_load_post(*_args):
    bpy.app.timers.register(_deferred_refresh, first_interval=0.2)


def _deferred_refresh():
    try:
        refresh_resumable(bpy.context)
    except Exception as e:
        log.debug(f"Could not look for a resumable render: {e}")
    return None


_CLASSES = (RENDERCUE_OT_batch_render, RENDERCUE_OT_pause_render, RENDERCUE_OT_resume_render,
            RENDERCUE_OT_discard_resume)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    if _on_save_post not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(_on_save_post)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.timers.register(_deferred_refresh, first_interval=0.5)


def unregister():
    if _active_run and not _active_run.finished:
        _active_run.cancel()
    for handlers, fn in ((bpy.app.handlers.save_post, _on_save_post),
                         (bpy.app.handlers.load_post, _on_load_post)):
        if fn in handlers:
            handlers.remove(fn)
    if bpy.app.timers.is_registered(_deferred_refresh):
        bpy.app.timers.unregister(_deferred_refresh)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
