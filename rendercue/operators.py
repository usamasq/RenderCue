"""
RenderCue Operators - queue editing, profiles, files and the confirm dialog.
(The render, pause and resume operators are in render.py.)
"""

import os

import bpy

from . import checks, jobs, paths, profiles, storage, version_compat


def _settings(context):
    return context.window_manager.rendercue


def _active_job(context):
    settings = _settings(context)
    if 0 <= settings.active_job_index < len(settings.jobs):
        return settings.jobs[settings.active_job_index]
    return None


def _report_all(op, warnings, errors):
    for msg in warnings:
        op.report({'WARNING'}, msg)
    for msg in errors:
        op.report({'ERROR'}, msg)


# --- Queue -------------------------------------------------------------------------------

class RENDERCUE_OT_add_job(bpy.types.Operator):
    """Add the current scene to the render queue"""
    bl_idname = "rendercue.add_job"
    bl_label = "Add Scene"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        settings.jobs.add().scene = context.scene
        settings.active_job_index = len(settings.jobs) - 1
        return {'FINISHED'}


class RENDERCUE_OT_remove_job(bpy.types.Operator):
    """Remove the selected job from the queue"""
    bl_idname = "rendercue.remove_job"
    bl_label = "Remove Job"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _active_job(context) is not None

    def execute(self, context):
        settings = _settings(context)
        settings.jobs.remove(settings.active_job_index)
        settings.active_job_index = min(settings.active_job_index, max(0, len(settings.jobs) - 1))
        return {'FINISHED'}


class RENDERCUE_OT_move_job(bpy.types.Operator):
    """Move the selected job in the queue"""
    bl_idname = "rendercue.move_job"
    bl_label = "Move Job"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.EnumProperty(items=[
        ('UP', "Up", "Move the job up"), ('DOWN', "Down", "Move the job down"),
        ('TOP', "To Top", "Move the job to the first position"),
        ('BOTTOM', "To Bottom", "Move the job to the last position")])

    @classmethod
    def poll(cls, context):
        return _active_job(context) is not None

    def execute(self, context):
        settings = _settings(context)
        idx, last = settings.active_job_index, len(settings.jobs) - 1
        target = {'UP': idx - 1, 'DOWN': idx + 1, 'TOP': 0, 'BOTTOM': last}[self.direction]
        target = max(0, min(last, target))
        if target != idx:
            settings.jobs.move(idx, target)
            settings.active_job_index = target
        return {'FINISHED'}


class RENDERCUE_OT_populate_all(bpy.types.Operator):
    """Add every scene of this file that can render (3D scenes need a camera)"""
    bl_idname = "rendercue.populate_all"
    bl_label = "Add All Scenes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = _settings(context)
        queued = {job.scene for job in settings.jobs if job.scene}
        added = [s for s in bpy.data.scenes
                 if s not in queued and (s.camera or not checks.scene_needs_camera(s))]
        for scene in added:
            settings.jobs.add().scene = scene
        if added:
            self.report({'INFO'}, f"Added {len(added)} scenes to queue")
        else:
            self.report({'WARNING'}, "No new renderable scenes found (3D scenes need a camera)")
        return {'FINISHED'}


class RENDERCUE_OT_switch_to_job_scene(bpy.types.Operator):
    """Show the selected job's scene in this window"""
    bl_idname = "rendercue.switch_to_job_scene"
    bl_label = "Go to Scene"

    index: bpy.props.IntProperty()

    def execute(self, context):
        settings = _settings(context)
        if not (0 <= self.index < len(settings.jobs)) or not settings.jobs[self.index].scene:
            return {'CANCELLED'}
        context.window.scene = settings.jobs[self.index].scene
        settings.active_job_index = self.index
        return {'FINISHED'}


class RENDERCUE_OT_validate_queue(bpy.types.Operator):
    """Check the queue for missing cameras, bad paths and other problems"""
    bl_idname = "rendercue.validate_queue"
    bl_label = "Check Queue"

    def execute(self, context):
        warnings, errors = checks.split(checks.check_queue(context))
        _report_all(self, warnings, errors)
        if errors:
            self.report({'ERROR'}, f"{len(errors)} problem(s) must be fixed before rendering")
            return {'CANCELLED'}
        self.report({'INFO'}, "Queue checked. Ready to render.")
        return {'FINISHED'}


class RENDERCUE_OT_stop_render(bpy.types.Operator):
    """Stop rendering. Frames already written are kept, and Resume continues where it stopped
    with the same version of the file"""
    bl_idname = "rendercue.stop_render"
    bl_label = "Stop"

    def execute(self, context):
        _settings(context).stop_requested = True
        self.report({'INFO'}, "Stopping render...")
        return {'FINISHED'}


class RENDERCUE_OT_clear_status(bpy.types.Operator):
    """Clear the last render result"""
    bl_idname = "rendercue.clear_status"
    bl_label = "Clear Status"

    def execute(self, context):
        settings = _settings(context)
        settings.last_render_status = 'NONE'
        settings.last_render_message = ""
        return {'FINISHED'}


# --- Files -------------------------------------------------------------------------------

def _nearest_existing_dir(path):
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        path = None if parent == path else parent
    return path


class RENDERCUE_OT_open_output_folder(bpy.types.Operator):
    """Open the selected job's output folder (or the folder that holds all outputs)"""
    bl_idname = "rendercue.open_output_folder"
    bl_label = "Open Output Folder"

    def execute(self, context):
        settings = _settings(context)
        active = _active_job(context)
        target = next((d for job, d, _mode in paths.job_output_dirs(settings) if job == active),
                      None) or paths.common_output_dir(settings)
        folder = _nearest_existing_dir(target)
        if not folder:
            self.report({'WARNING'}, f"Directory does not exist: {target}")
            return {'CANCELLED'}
        if folder != target:
            self.report({'INFO'}, f"Not rendered yet, opening {folder}")
        bpy.ops.wm.path_open(filepath=folder)
        return {'FINISHED'}


class RENDERCUE_OT_open_job_log(bpy.types.Operator):
    """Open the log file of this job's last render"""
    bl_idname = "rendercue.open_job_log"
    bl_label = "Open Log"

    index: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        settings = _settings(context)
        idx = self.index if self.index >= 0 else settings.active_job_index
        path = settings.jobs[idx].log_path if 0 <= idx < len(settings.jobs) else ""
        if not path or not os.path.exists(path):
            self.report({'WARNING'}, f"Log not found: {path}" if path else "This job has no log yet")
            return {'CANCELLED'}
        bpy.ops.wm.path_open(filepath=path)
        return {'FINISHED'}


class _JsonFileOperator:
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class RENDERCUE_OT_save_preset(_JsonFileOperator, bpy.types.Operator):
    """Save the queue (jobs and their settings) to a JSON file, to use it in another .blend file"""
    bl_idname = "rendercue.save_preset"
    bl_label = "Save Queue to File"

    def execute(self, context):
        if not self.filepath.endswith(".json"):
            self.filepath += ".json"
        try:
            storage.save_to_file(context, self.filepath)
        except OSError as e:
            self.report({'ERROR'}, f"Could not save queue: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Queue saved: {self.filepath}")
        return {'FINISHED'}


class RENDERCUE_OT_load_preset(_JsonFileOperator, bpy.types.Operator):
    """Load a queue saved to a JSON file (replaces the current queue)"""
    bl_idname = "rendercue.load_preset"
    bl_label = "Load Queue from File"

    def execute(self, context):
        try:
            count = storage.load_from_file(context, self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not load queue: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Loaded {count} job(s)")
        return {'FINISHED'}


class RENDERCUE_OT_load_data(bpy.types.Operator):
    """Load the queue saved in this .blend file"""
    bl_idname = "rendercue.load_data"
    bl_label = "Load RenderCue Data"

    def execute(self, context):
        count = storage.load_from_blend(context)
        self.report({'INFO'}, f"Loaded {count} job(s) saved in this file")
        return {'FINISHED'}


# --- Profiles ----------------------------------------------------------------------------

class RENDERCUE_OT_set_profile(bpy.types.Operator):
    """Use a render profile for the selected job"""
    bl_idname = "rendercue.set_profile"
    bl_label = "Set Profile"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty()
    all_jobs: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        if props.all_jobs:
            return f"Use '{props.name}' for every job in the queue"
        return profiles.describe(profiles.get(props.name))

    def execute(self, context):
        if profiles.get(self.name) is None:
            self.report({'ERROR'}, f"Profile '{self.name}' not found")
            return {'CANCELLED'}
        targets = list(_settings(context).jobs) if self.all_jobs else [_active_job(context)]
        for job in targets:
            if job is not None:
                profiles.apply(job, self.name)
        return {'FINISHED'}


class RENDERCUE_OT_reset_profile(bpy.types.Operator):
    """Undo this job's quality edits and use its profile as it is"""
    bl_idname = "rendercue.reset_profile"
    bl_label = "Reset to Profile"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        job = _active_job(context)
        return job is not None and profiles.is_modified(job)

    def execute(self, context):
        profiles.reset(_active_job(context))
        return {'FINISHED'}


class RENDERCUE_OT_add_profile(bpy.types.Operator):
    """Save the selected job's quality settings as a profile you can use in every file"""
    bl_idname = "rendercue.add_profile"
    bl_label = "Add Profile"

    name: bpy.props.StringProperty(name="Name", default="My Profile")

    @classmethod
    def poll(cls, context):
        job = _active_job(context)
        return job is not None and profiles.effective(job) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        job = _active_job(context)
        try:
            profiles.save_user(profiles.from_job(job, self.name))
        except (ValueError, OSError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        profiles.apply(job, self.name.strip())
        self.report({'INFO'}, f"Saved profile '{self.name.strip()}'")
        return {'FINISHED'}


class RENDERCUE_OT_remove_profile(bpy.types.Operator):
    """Remove this profile from every file. Jobs that use it switch to Final"""
    bl_idname = "rendercue.remove_profile"
    bl_label = "Remove Profile"

    @classmethod
    def poll(cls, context):
        job = _active_job(context)
        if job is None:
            return False
        name = profiles.job_profile_name(job)
        return not profiles.is_builtin(name) and profiles.get(name) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        name = profiles.job_profile_name(_active_job(context))
        try:
            profiles.remove_user(name)
        except (ValueError, OSError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        for job in _settings(context).jobs:
            if job.profile == name:
                profiles.apply(job, profiles.FINAL)
        self.report({'INFO'}, f"Removed profile '{name}'")
        return {'FINISHED'}


# --- Confirm dialog ----------------------------------------------------------------------

def _frame_count(job):
    start, end, step = jobs.frame_range(job)
    return max(0, (end - start) // step + 1), step


def job_details(job):
    """What a job renders, as text for the confirm dialog ('scene -> job' where it differs)."""
    if not job.scene:
        return {'scene_name': "Invalid Job", 'is_valid': False}
    scene, render = job.scene, job.scene.render

    def change(base, value, changed):
        return f"{base} -> {value}" if changed else str(base)

    def size(pct):
        return (f"{int(render.resolution_x * pct / 100)}x"
                f"{int(render.resolution_y * pct / 100)} ({pct}%)")

    base_pct = render.resolution_percentage
    pct = (profiles.effective(job) or {}).get("resolution_percentage", base_pct)
    engine = version_compat.get_engine_display_name
    count, step = _frame_count(job)
    overrides = [label for toggle, label in (
        ("override_output", "Output"), ("override_camera", "Camera"),
        ("override_frame_range", "Range"), ("override_engine", "Engine"),
        ("override_device", "Device"), ("override_view_layer", "View Layer"),
        ("override_format", "Format")) if getattr(job, toggle)]
    return {
        'scene_name': scene.name,
        'is_valid': True,
        'profile_display': profiles.label(job),
        'camera_display': change(scene.camera.name if scene.camera else "None",
                                  job.camera.name if job.camera else "None", job.override_camera),
        'resolution_display': change(size(base_pct), size(pct), pct != base_pct),
        'engine_display': change(engine(render.engine), engine(job.render_engine),
                                 job.override_engine),
        'range_display': change(f"{scene.frame_start}-{scene.frame_end}",
                                f"{job.frame_start}-{job.frame_end}", job.override_frame_range),
        'frames_display': f"{count} frames" + (f" (step {step})" if step > 1 else ""),
        'override_names': overrides,
    }


class RENDERCUE_OT_confirm_render(bpy.types.Operator):
    """Check the queue and show what will render before it starts"""
    bl_idname = "rendercue.confirm_render"
    bl_label = "Confirm Render Queue"
    bl_options = {'INTERNAL'}

    warnings = []
    errors = []

    def invoke(self, context, event):
        if not _settings(context).jobs:
            self.report({'WARNING'}, "Queue is empty")
            return {'CANCELLED'}
        self.warnings, self.errors = checks.split(checks.check_queue(context))
        return context.window_manager.invoke_props_dialog(self, width=650)

    def draw(self, context):
        layout = self.layout
        settings = _settings(context)
        queued = [j for j in settings.jobs if j.scene]

        box = layout.box()
        row = box.row()
        row.label(text="Queue Summary", icon='PROPERTIES')
        sub = row.row()
        sub.alignment = 'RIGHT'
        sub.label(text=os.path.basename(bpy.data.filepath) or "Untitled.blend",
                  icon='FILE_BACKUP' if bpy.data.is_dirty or not bpy.data.filepath else 'FILE_TICK')
        split = box.split(factor=0.5)
        split.label(text=f"Total Jobs: {len(settings.jobs)}")
        split.label(text=f"Est. Frames: {sum(_frame_count(j)[0] for j in queued)}")
        box.label(text="Renders the file as it is now, unsaved changes included", icon='INFO')
        box.label(text="Changes you make while it renders are not used", icon='BLANK1')

        layout.separator()
        layout.label(text="Jobs to Render:", icon='OUTLINER_COLLECTION')
        jobs_box = layout.box()
        for i, job in enumerate(settings.jobs):
            d = job_details(job)
            job_box = jobs_box.column(align=True).box()
            if not d['is_valid']:
                job_box.label(text=f"{i + 1}. {d['scene_name']}", icon='ERROR')
                continue
            icon = 'FILE_TICK' if job.render_status == 'COMPLETED' else 'CHECKMARK'
            job_box.label(text=f"{i + 1}. {d['scene_name']}  ·  {d['profile_display']}",
                          icon=icon)
            col = job_box.column(align=True)
            col.scale_y = 0.9
            row = col.row()
            row.label(text=f"Camera: {d['camera_display']}")
            row.label(text=f"Engine: {d['engine_display']}")
            row = col.row()
            row.label(text=f"Res: {d['resolution_display']}")
            row.label(text=f"Frames: {d['range_display']} ({d['frames_display']})")
            if d['override_names']:
                col.label(text=f"Overrides: {', '.join(d['override_names'])}", icon='MODIFIER')

        layout.separator()
        if not (self.errors or self.warnings):
            row = layout.row()
            row.alignment = 'CENTER'
            row.label(text="All checks passed. Ready to render.", icon='CHECKMARK')
            return
        box = layout.box()
        if self.errors:
            col = box.column()
            col.alert = True
            col.label(text=f"{len(self.errors)} Errors (Must Fix):", icon='ERROR')
            for err in self.errors:
                col.label(text=f"• {err}")
        if self.warnings:
            col = box.column()
            col.label(text="Warnings:", icon='INFO')
            for warn in self.warnings:
                col.label(text=f"• {warn}")

    def execute(self, context):
        if self.errors:
            self.report({'ERROR'}, "Cannot start render with errors")
            return {'CANCELLED'}
        # No save needed: the render takes a snapshot of the file as it is in memory.
        bpy.ops.rendercue.batch_render('INVOKE_DEFAULT')
        return {'FINISHED'}


classes = (
    RENDERCUE_OT_add_job,
    RENDERCUE_OT_remove_job,
    RENDERCUE_OT_move_job,
    RENDERCUE_OT_populate_all,
    RENDERCUE_OT_switch_to_job_scene,
    RENDERCUE_OT_validate_queue,
    RENDERCUE_OT_stop_render,
    RENDERCUE_OT_clear_status,
    RENDERCUE_OT_open_output_folder,
    RENDERCUE_OT_open_job_log,
    RENDERCUE_OT_save_preset,
    RENDERCUE_OT_load_preset,
    RENDERCUE_OT_load_data,
    RENDERCUE_OT_set_profile,
    RENDERCUE_OT_reset_profile,
    RENDERCUE_OT_add_profile,
    RENDERCUE_OT_remove_profile,
    RENDERCUE_OT_confirm_render,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
