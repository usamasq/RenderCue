"""
RenderCue Operators Module

This module defines all the Blender Operators (actions) used in the addon.
Operators handle user interactions such as adding jobs, starting renders,
and managing the queue.
"""

import bpy
import os
from . import storage
from . import ui_helpers
from . import paths
from . import checks
from . import profiles
from . import version_compat

class RENDERCUE_OT_add_job(bpy.types.Operator):
    """Add the current active scene to the render queue."""
    bl_idname = "rendercue.add_job"
    bl_label = "Add Scene"
    bl_description = "Add the current active scene to the render queue"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        
        job = settings.jobs.add()
        job.scene = context.scene
        
        # Set default overrides to match scene? No, keep them disabled by default.
        settings.active_job_index = len(settings.jobs) - 1
        return {'FINISHED'}

class RENDERCUE_OT_remove_job(bpy.types.Operator):
    """Remove the currently selected job from the queue."""
    bl_idname = "rendercue.remove_job"
    bl_label = "Remove Job"
    bl_description = "Remove the currently selected job from the queue"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        """Check if operator can run."""
        return context.window_manager.rendercue.jobs and context.window_manager.rendercue.active_job_index >= 0

    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        
        settings.jobs.remove(settings.active_job_index)
        
        if settings.active_job_index >= len(settings.jobs):
            settings.active_job_index = max(0, len(settings.jobs) - 1)
            
        return {'FINISHED'}

class RENDERCUE_OT_move_job(bpy.types.Operator):
    """Move the selected job up or down in the list."""
    bl_idname = "rendercue.move_job"
    bl_label = "Move Job"
    bl_description = "Move the selected job up or down in the list"
    bl_options = {'REGISTER', 'UNDO'}
    
    direction: bpy.props.EnumProperty(items=[('UP', "Up", ""), ('DOWN', "Down", "")])

    @classmethod
    def poll(cls, context):
        """Check if operator can run."""
        return context.window_manager.rendercue.jobs and context.window_manager.rendercue.active_job_index >= 0

    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        idx = settings.active_job_index
        
        if self.direction == 'UP' and idx > 0:
            settings.jobs.move(idx, idx - 1)
            settings.active_job_index -= 1
        elif self.direction == 'DOWN' and idx < len(settings.jobs) - 1:
            settings.jobs.move(idx, idx + 1)
            settings.active_job_index += 1
            
        return {'FINISHED'}

class RENDERCUE_OT_move_job_to_top(bpy.types.Operator):
    """Move the selected job to the top of the queue."""
    bl_idname = "rendercue.move_job_to_top"
    bl_label = "Move to Top"
    bl_description = "Move the selected job to the first position"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.window_manager.rendercue
        return settings.jobs and settings.active_job_index > 0

    def execute(self, context):
        settings = context.window_manager.rendercue
        idx = settings.active_job_index
        
        # Move to position 0
        settings.jobs.move(idx, 0)
        settings.active_job_index = 0
        return {'FINISHED'}

class RENDERCUE_OT_move_job_to_bottom(bpy.types.Operator):
    """Move the selected job to the bottom of the queue."""
    bl_idname = "rendercue.move_job_to_bottom"
    bl_label = "Move to Bottom"
    bl_description = "Move the selected job to the last position"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.window_manager.rendercue
        return settings.jobs and settings.active_job_index < len(settings.jobs) - 1

    def execute(self, context):
        settings = context.window_manager.rendercue
        idx = settings.active_job_index
        last_idx = len(settings.jobs) - 1
        
        # Move to last position
        settings.jobs.move(idx, last_idx)
        settings.active_job_index = last_idx
        return {'FINISHED'}


class RENDERCUE_OT_populate_all(bpy.types.Operator):
    """Add all scenes in this .blend file to the render queue."""
    bl_idname = "rendercue.populate_all"
    bl_label = "Add All Scenes"
    bl_description = "Add all scenes in this .blend file to the render queue"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        
        existing_scenes = {job.scene for job in settings.jobs if job.scene}
        
        count = 0
        for scene in bpy.data.scenes:
            # Exclude existing scenes and 3D scenes without a camera
            if scene not in existing_scenes and (
                    scene.camera or not checks.scene_needs_camera(scene)):
                job = settings.jobs.add()
                job.scene = scene
                count += 1
                
        if count > 0:
            self.report({'INFO'}, f"Added {count} scenes to queue")
        else:
            self.report({'WARNING'}, "No new renderable scenes found (3D scenes need a camera)")
            
        return {'FINISHED'}

class RENDERCUE_OT_open_output_folder(bpy.types.Operator):
    """Open the global output directory in the OS file explorer."""
    bl_idname = "rendercue.open_output_folder"
    bl_label = "Open Output Folder"
    bl_description = "Open the global output directory in your operating system's file explorer"
    
    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue

        # Selected job's folder, else the folder that contains all outputs
        target_path = None
        if 0 <= settings.active_job_index < len(settings.jobs):
            active = settings.jobs[settings.active_job_index]
            for job, out_dir, _mode in paths.job_output_dirs(settings):
                if job == active:
                    target_path = out_dir
                    break
        if not target_path:
            target_path = paths.common_output_dir(settings)

        # Walk up to the nearest folder that exists (nothing rendered yet)
        probe = target_path
        while probe and not os.path.isdir(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                probe = None
                break
            probe = parent
        if not probe:
            self.report({'WARNING'}, f"Directory does not exist: {target_path}")
            return {'CANCELLED'}
        if probe != target_path:
            self.report({'INFO'}, f"Not rendered yet, opening {probe}")

        bpy.ops.wm.path_open(filepath=probe)
        return {'FINISHED'}

class RENDERCUE_OT_validate_queue(bpy.types.Operator):
    """Check the queue for common errors before rendering."""
    bl_idname = "rendercue.validate_queue"
    bl_label = "Validate Queue"
    bl_description = "Check for missing cameras, invalid paths, and other errors before rendering"
    
    def execute(self, context):
        """Execute the operator."""
        warnings, errors = ui_helpers.validate_queue_for_render(context)
        for warn in warnings:
            self.report({'WARNING'}, warn)
        if errors:
            for err in errors:
                self.report({'ERROR'}, err)
            self.report({'ERROR'}, f"Validation Failed: {len(errors)} errors found")
            return {'CANCELLED'}
        self.report({'INFO'}, "Queue validated. Ready to render.")
        return {'FINISHED'}

class RENDERCUE_OT_save_preset(bpy.types.Operator):
    """Save the queue to a file, to use it in another .blend file."""
    bl_idname = "rendercue.save_preset"
    bl_label = "Save Queue to File"
    bl_description = "Save the queue (jobs and their settings) to a JSON file, to use it in another .blend file"
    
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})
    
    def invoke(self, context, event):
        """Invoke the file selector."""
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
        
    def execute(self, context):
        """Execute the operator."""
        if not self.filepath.endswith(".json"):
            self.filepath += ".json"
            
        try:
            storage.save_to_file(context, self.filepath)
        except OSError as e:
            self.report({'ERROR'}, f"Could not save queue: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Queue saved: {self.filepath}")
        return {'FINISHED'}

class RENDERCUE_OT_load_preset(bpy.types.Operator):
    """Load a queue saved to a file."""
    bl_idname = "rendercue.load_preset"
    bl_label = "Load Queue from File"
    bl_description = "Load a queue saved to a JSON file (replaces the current queue)"
    
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})
    
    def invoke(self, context, event):
        """Invoke the file selector."""
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
        
    def execute(self, context):
        """Execute the operator."""
        try:
            count = storage.load_from_file(context, self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not load queue: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Loaded {count} job(s)")
        return {'FINISHED'}

class RENDERCUE_OT_switch_to_job_scene(bpy.types.Operator):
    """Switch the current window to the selected job's scene."""
    bl_idname = "rendercue.switch_to_job_scene"
    bl_label = "Switch to Scene"
    
    index: bpy.props.IntProperty()
    
    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        if self.index < 0 or self.index >= len(settings.jobs):
            return {'CANCELLED'}
            
        job = settings.jobs[self.index]
        if job.scene:
            context.window.scene = job.scene
            settings.active_job_index = self.index
            
            # Auto-switch to Layout workspace
            layout_ws = None
            # Try to find "Layout" or "General"
            for ws in bpy.data.workspaces:
                if ws.name == "Layout" or ws.name == "General":
                    layout_ws = ws
                    break
            
            # If not found, just pick the first one that isn't Video Editing
            if not layout_ws:
                for ws in bpy.data.workspaces:
                    if "Video Editing" not in ws.name:
                        layout_ws = ws
                        break
            
            if layout_ws:
                context.window.workspace = layout_ws
            
        return {'FINISHED'}

class RENDERCUE_OT_stop_render(bpy.types.Operator):
    """Stop rendering. Finished frames are kept and Resume continues later."""
    bl_idname = "rendercue.stop_render"
    bl_label = "Stop"
    bl_description = ("Stop rendering. Frames already written are kept, and Resume continues "
                      "where it stopped with the same version of the file")

    def execute(self, context):
        context.window_manager.rendercue.stop_requested = True
        self.report({'INFO'}, "Stopping render...")
        return {'FINISHED'}


def _active_job(context):
    settings = context.window_manager.rendercue
    if 0 <= settings.active_job_index < len(settings.jobs):
        return settings.jobs[settings.active_job_index]
    return None


class RENDERCUE_OT_set_profile(bpy.types.Operator):
    """Use a render profile for the selected job"""
    bl_idname = "rendercue.set_profile"
    bl_label = "Set Profile"
    bl_description = "Use this render profile. The job's own quality edits are cleared"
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
        settings = context.window_manager.rendercue
        targets = list(settings.jobs) if self.all_jobs else [_active_job(context)]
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
    """Save the selected job's quality settings as a new profile"""
    bl_idname = "rendercue.add_profile"
    bl_label = "Add Profile"
    bl_description = ("Save the selected job's quality settings as a profile you can use "
                      "in every file")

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
    """Remove the selected job's profile (built-in profiles can't be removed)"""
    bl_idname = "rendercue.remove_profile"
    bl_label = "Remove Profile"
    bl_description = "Remove this profile from every file. Jobs that use it switch to Final"

    @classmethod
    def poll(cls, context):
        job = _active_job(context)
        return (job is not None and not profiles.is_builtin(profiles.job_profile_name(job))
                and profiles.get(profiles.job_profile_name(job)) is not None)

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        name = profiles.job_profile_name(_active_job(context))
        try:
            profiles.remove_user(name)
        except (ValueError, OSError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        for job in context.window_manager.rendercue.jobs:
            if job.profile == name:
                profiles.apply(job, profiles.FINAL)
        self.report({'INFO'}, f"Removed profile '{name}'")
        return {'FINISHED'}


class RENDERCUE_OT_open_job_log(bpy.types.Operator):
    """Open the log of a job's last render."""
    bl_idname = "rendercue.open_job_log"
    bl_label = "Open Log"
    bl_description = "Open the log file of this job's last render"

    index: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        settings = context.window_manager.rendercue
        idx = self.index if self.index >= 0 else settings.active_job_index
        if not (0 <= idx < len(settings.jobs)) or not settings.jobs[idx].log_path:
            self.report({'WARNING'}, "This job has no log yet")
            return {'CANCELLED'}
        path = settings.jobs[idx].log_path
        if not os.path.exists(path):
            self.report({'WARNING'}, f"Log not found: {path}")
            return {'CANCELLED'}
        bpy.ops.wm.path_open(filepath=path)
        return {'FINISHED'}


class RENDERCUE_OT_confirm_render(bpy.types.Operator):
    """Show pre-render confirmation dialog with job details and validation"""
    bl_idname = "rendercue.confirm_render"
    bl_label = "Confirm Render Queue"
    bl_options = {'INTERNAL'}
    
    # Store validation results
    warnings = []
    errors = []
    
    def invoke(self, context, event):
        settings = context.window_manager.rendercue
        if not settings.jobs:
            self.report({'WARNING'}, "Queue is empty")
            return {'CANCELLED'}
            
        # Run validation first
        self.warnings, self.errors = ui_helpers.validate_queue_for_render(context)
        
        # Show dialog (wide width for better readability)
        return context.window_manager.invoke_props_dialog(self, width=650)
    
    def draw(self, context):
        layout = self.layout
        settings = context.window_manager.rendercue
        
        # === HEADER: Queue Summary ===
        summary = ui_helpers.get_queue_summary(context)
        
        # Clean summary box
        box = layout.box()
        
        # Title & File Status
        row = box.row()
        row.label(text="Queue Summary", icon=version_compat.get_icon('PROPERTIES'))
        
        file_icon = 'FILE_TICK' if summary['is_saved'] and not summary['is_dirty'] else 'FILE_BACKUP'
        sub = row.row()
        sub.alignment = 'RIGHT'
        sub.label(text=summary['filename'], icon=version_compat.get_icon(file_icon))
        
        # Stats Split
        split = box.split(factor=0.5)
        
        col = split.column()
        col.label(text=f"Total Jobs: {summary['total_jobs']}")
        
        col = split.column()
        col.label(text=f"Est. Frames: {summary['total_frames']}")
        
        row = box.row()
        row.label(text="Renders the file as it is now, unsaved changes included",
                  icon=version_compat.get_icon('INFO'))
        row = box.row()
        row.label(text="Changes you make while it renders are not used",
                  icon=version_compat.get_icon('BLANK1'))
            
        layout.separator()
        
        # === JOB LIST ===
        layout.label(text="Jobs to Render:", icon=version_compat.get_icon('OUTLINER_COLLECTION'))
        
        jobs_box = layout.box()
        
        if not settings.jobs:
             jobs_box.label(text="Queue is empty!", icon=version_compat.get_icon('ERROR'))
        
        for i, job in enumerate(settings.jobs):
            details = ui_helpers.get_job_confirmation_details(job)
            
            # Job Container
            job_col = jobs_box.column(align=True)
            job_box = job_col.box()
            
            # Header
            header = job_box.row()
            icon = 'CHECKMARK' if details['is_valid'] else 'ERROR'
            if job.render_status == 'COMPLETED': icon = 'FILE_TICK'
            
            header.label(text=f"{i+1}. {details['scene_name']}  \u00b7  {details['profile_display']}",
                         icon=version_compat.get_icon(icon))
            
            # Details Column
            content = job_box.column(align=True)
            content.scale_y = 0.9 # Slightly compact
            
            # Row 1: Camera & Engine
            row = content.row()
            row.label(text=f"Camera: {details['camera_display']}")
            row.label(text=f"Engine: {details['engine_display']}")
            
            # Row 2: Resolution & Range
            row = content.row()
            row.label(text=f"Res: {details['resolution_display']}")
            row.label(text=f"Frames: {details['range_display']} ({details['frames_display']})")
            
            # Overrides Indicator
            if details['has_overrides']:
                row = content.row()
                row.label(text=f"Overrides: {', '.join(details['override_names'])}", icon=version_compat.get_icon('MODIFIER'))

        layout.separator()
        
        # === VALIDATION STATUS ===
        if self.errors or self.warnings:
            val_box = layout.box()
            
            if self.errors:
                row = val_box.row()
                row.alert = True
                row.label(text=f"{len(self.errors)} Errors (Must Fix):", icon=version_compat.get_icon('ERROR'))
                
                col = val_box.column()
                col.alert = True
                for err in self.errors:
                    col.label(text=f"• {err}")
                val_box.separator()
                
            if self.warnings:
                val_box.label(text="Warnings:", icon=version_compat.get_icon('INFO'))
                col = val_box.column()
                for warn in self.warnings:
                    col.label(text=f"• {warn}")
        else:
            row = layout.row()
            row.alignment = 'CENTER'
            row.label(text="All checks passed. Ready to render.", icon=version_compat.get_icon('CHECKMARK'))
            
        layout.separator()
        

    
    def execute(self, context):
        if self.errors:
             self.report({'ERROR'}, "Cannot start render with errors")
             return {'CANCELLED'}

        # No save needed: the render operator takes a snapshot of the file
        # as it is in memory (snapshot.py), and the user's file is untouched.
        bpy.ops.rendercue.batch_render('INVOKE_DEFAULT')
        return {'FINISHED'}


class RENDERCUE_OT_clear_status(bpy.types.Operator):
    """Clear the last render status message."""
    bl_idname = "rendercue.clear_status"
    bl_label = "Clear Status"
    bl_description = "Clear the last render status message"
    
    def execute(self, context):
        """Execute the operator."""
        settings = context.window_manager.rendercue
        settings.last_render_status = 'NONE'
        settings.last_render_message = ""
        return {'FINISHED'}

class RENDERCUE_OT_load_data(bpy.types.Operator):
    """Load saved RenderCue data from this blend file."""
    bl_idname = "rendercue.load_data"
    bl_label = "Load RenderCue Data"
    bl_description = "Load saved RenderCue data from this blend file"
    def execute(self, context):
        """Execute the operator."""
        count = storage.load_from_blend(context)
        self.report({'INFO'}, f"Loaded {count} job(s) saved in this file")
        return {'FINISHED'}

classes = (
    RENDERCUE_OT_set_profile,
    RENDERCUE_OT_reset_profile,
    RENDERCUE_OT_add_profile,
    RENDERCUE_OT_remove_profile,
    RENDERCUE_OT_add_job,
    RENDERCUE_OT_remove_job,
    RENDERCUE_OT_move_job,
    RENDERCUE_OT_move_job_to_top,
    RENDERCUE_OT_move_job_to_bottom,
    RENDERCUE_OT_populate_all,
    RENDERCUE_OT_open_output_folder,
    RENDERCUE_OT_validate_queue,
    RENDERCUE_OT_save_preset,
    RENDERCUE_OT_load_preset,
    RENDERCUE_OT_switch_to_job_scene,
    RENDERCUE_OT_stop_render,
    RENDERCUE_OT_open_job_log,
    RENDERCUE_OT_load_data,

    RENDERCUE_OT_clear_status,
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
