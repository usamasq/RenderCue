"""
RenderCue Render Operator - starts a queue run and mirrors its progress in the UI.

All rendering happens in separate Blender processes managed by runner.py,
one per job, so Blender stays responsive and jobs cannot affect each other.
This module only translates between the runner and the UI properties.
"""

import atexit
import logging
import os
import time

import bpy

from . import jobs as job_specs
from . import paths
from . import runner as queue_runner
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
            if area.type in {'PROPERTIES', 'VIEW_3D'}:
                area.tag_redraw()


class RENDERCUE_OT_batch_render(bpy.types.Operator):
    """Render all enabled jobs in the background. Blender stays responsive."""

    bl_idname = "rendercue.batch_render"
    bl_label = "Render Cue"
    bl_description = "Render all enabled jobs in the background, one Blender process per job"
    bl_options = {'REGISTER'}

    _timer = None

    def execute(self, context):
        global _active_run
        settings = context.window_manager.rendercue
        if _active_run and not _active_run.finished:
            self.report({'WARNING'}, "A queue is already rendering")
            return {'CANCELLED'}
        if not bpy.data.filepath:
            self.report({'ERROR'}, "Save the file before rendering")
            return {'CANCELLED'}

        specs = job_specs.build_job_specs(context)
        if not specs:
            self.report({'WARNING'}, "No enabled jobs to render")
            return {'CANCELLED'}

        blend_name = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
        run_dir = os.path.join(runs_root(), f"{time.strftime('%Y%m%d-%H%M%S')}_{blend_name}")
        run = queue_runner.QueueRun(bpy.data.filepath, specs, run_dir,
                                    queue_runner.blender_command(bpy.app.binary_path))

        # Reset UI state
        for job in settings.jobs:
            job.render_status = 'PENDING'
            job.status_reason = ""
            job.log_path = ""
            job.completed_frames = 0
            job.total_frames = 0
        settings.is_rendering = True
        settings.stop_requested = False
        settings.is_paused = False
        settings.has_preview_image = False
        settings.total_jobs_count = len(specs)
        settings.progress_message = "Starting..."
        settings.etr = "--:--"

        try:
            run.start()
        except OSError as e:
            settings.is_rendering = False
            self.report({'ERROR'}, f"Could not start rendering: {e}")
            return {'CANCELLED'}
        _active_run = run
        log.info(f"Rendering {len(specs)} job(s), logs in {run_dir}")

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
        current = run.current_job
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
        _active_run = None
        if run is None:
            return {'CANCELLED'}

        totals = run.counts()
        duration = _format_duration((run.ended_at or time.time()) - (run.started_at or time.time()))
        failed = [j for j in run.jobs if j["state"] == queue_runner.FAILED]

        settings.summary_total_jobs = len(run.jobs)
        settings.summary_successful_jobs = totals["done"]
        settings.summary_failed_jobs = totals["failed"]
        settings.summary_total_frames = totals["frames_done"]
        settings.summary_render_time = duration
        settings.summary_blend_file = os.path.basename(bpy.data.filepath)
        settings.summary_output_path = paths.common_output_dir(settings)
        settings.completion_statusbar_timestamp = time.time()

        if run.cancelled:
            settings.last_render_status = 'CANCELLED'
            message = f"Stopped after {totals['done']} of {len(run.jobs)} job(s)"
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
                  'CANCELLED': "RenderCue stopped"}
        title = titles[settings.last_render_status]
        if prefs.show_notifications and not run.cancelled:
            show_notification(title, message)
        if prefs.webhook_url and not run.cancelled:
            send_webhook(prefs.webhook_url, message, title=title,
                         color=0xff0000 if failed else 0x00ff00)

        bpy.app.timers.register(_show_summary, first_interval=0.1)
        _tag_redraw(context)
        return {'FINISHED'}


def _show_summary():
    try:
        bpy.ops.rendercue.show_summary_popup('INVOKE_DEFAULT')
    except Exception:
        pass
    return None


def register():
    bpy.utils.register_class(RENDERCUE_OT_batch_render)


def unregister():
    if _active_run and not _active_run.finished:
        _active_run.cancel()
    bpy.utils.unregister_class(RENDERCUE_OT_batch_render)
