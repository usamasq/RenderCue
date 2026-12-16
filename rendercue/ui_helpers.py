"""Helper functions for RenderCue UI feedback."""
import bpy
import os
from . import version_compat
from . import checks

# =============================================================================
# OVERRIDE GROUPING & METADATA
# =============================================================================

OVERRIDE_GROUPS = [
    ('Render', ['engine', 'samples', 'device', 'denoising', 'time_limit', 'persistent_data']),
    ('Dimensions', ['frame_range', 'frame_step', 'resolution']),
    ('Output', ['output', 'format', 'transparent', 'compositor']),
    ('Scene', ['camera', 'view_layer']),
]

GROUP_ICONS = {
    'Render': 'SHADING_RENDERED',
    'Dimensions': 'ARROW_LEFTRIGHT',
    'Output': 'FILE_FOLDER',
    'Scene': 'SCENE_DATA',
}

# Metadata for each override type
# key: {display_name, bool_prop, val_prop, apply_type}
OVERRIDE_METADATA = {
    'engine': {
        'display': 'Engine', 
        'bool': 'override_engine', 
        'val': 'render_engine', 
        'apply': 'universal'
    },
    'samples': {
        'display': 'Samples', 
        'bool': 'override_samples', 
        'val': 'samples', 
        'apply': 'universal'
    },
    'device': {
        'display': 'Device', 
        'bool': 'override_device', 
        'val': 'device', 
        'apply': 'universal'
    },
    'denoising': {
        'display': 'Denoising', 
        'bool': 'override_denoising', 
        'val': 'use_denoising', 
        'apply': 'universal'
    },
    'time_limit': {
        'display': 'Time Limit', 
        'bool': 'override_time_limit', 
        'val': 'time_limit', 
        'apply': 'universal'
    },
    'persistent_data': {
        'display': 'Persistent Data', 
        'bool': 'override_persistent_data', 
        'val': 'use_persistent_data', 
        'apply': 'universal'
    },
    'frame_range': {
        'display': 'Frame Range', 
        'bool': 'override_frame_range', 
        'val': 'frame_range', # Special handling in operator
        'apply': 'universal'
    },
    'frame_step': {
        'display': 'Frame Step', 
        'bool': 'override_frame_step', 
        'val': 'frame_step', 
        'apply': 'universal'
    },
    'resolution': {
        'display': 'Resolution', 
        'bool': 'override_resolution', 
        'val': 'resolution_scale', 
        'apply': 'universal'
    },
    'output': {
        'display': 'Output', 
        'bool': 'override_output', 
        'val': 'output_path', # Special handling
        'apply': 'warn'
    },
    'format': {
        'display': 'Format', 
        'bool': 'override_format', 
        'val': 'render_format', 
        'apply': 'universal'
    },
    'transparent': {
        'display': 'Transparent', 
        'bool': 'override_transparent', 
        'val': 'film_transparent', 
        'apply': 'universal'
    },
    'compositor': {
        'display': 'Compositor', 
        'bool': 'override_compositor', 
        'val': 'use_compositor', 
        'apply': 'universal'
    },
    'camera': {
        'display': 'Camera', 
        'bool': 'override_camera', 
        'val': 'camera', 
        'apply': 'smart_camera'
    },
    'view_layer': {
        'display': 'View Layer', 
        'bool': 'override_view_layer', 
        'val': 'view_layer', 
        'apply': 'smart_view_layer'
    },
}

def validate_queue_for_render(context):
    """All pre-render checks as (warnings, errors) message lists (see checks.py)."""
    return checks.split(checks.check_queue(context))

def get_job_confirmation_details(job):
    """Get comprehensive summary of a job for confirmation dialog."""
    if not job.scene:
        return {'scene_name': "Invalid Job", 'is_valid': False}
        
    # Helper for formatting
    def fmt(base, override, is_active):
        return f"{base} -> {override}" if is_active else str(base)

    # Camera
    scene_cam = job.scene.camera.name if job.scene.camera else "None"
    job_cam = job.camera.name if job.camera else "None"
    camera_display = fmt(scene_cam, job_cam, job.override_camera)
        
    # Resolution
    res_x = job.scene.render.resolution_x
    res_y = job.scene.render.resolution_y
    base_scale = job.scene.render.resolution_percentage
    
    base_x = int(res_x * base_scale / 100)
    base_y = int(res_y * base_scale / 100)
    base_res = f"{base_x}x{base_y} ({base_scale}%)"
    
    from . import jobs, profiles
    quality = profiles.effective(job) or {}
    final_scale = quality.get("resolution_percentage", base_scale)
    final_x = int(res_x * final_scale / 100)
    final_y = int(res_y * final_scale / 100)
    final_res = f"{final_x}x{final_y} ({final_scale}%)"
    
    res_display = fmt(base_res, final_res, final_scale != base_scale)
    
    # Engine
    base_engine = version_compat.get_engine_display_name(job.scene.render.engine)
    job_engine = version_compat.get_engine_display_name(job.render_engine)
    engine_display = fmt(base_engine, job_engine, job.override_engine)
    
    # Frame Range
    base_start = job.scene.frame_start
    base_end = job.scene.frame_end
    base_range = f"{base_start}-{base_end}"
    
    job_range = f"{job.frame_start}-{job.frame_end}"
    range_display = fmt(base_range, job_range, job.override_frame_range)
    
    # Frame Count (Calculated)
    # Use scene defaults when override is disabled
    start, end, step = jobs.frame_range(job)  # includes the profile's frame step
    count = max(0, (end - start) // max(1, step) + 1)
    frames_display = f"{count} frames"
    if step > 1:
        frames_display += f" (step {step})"

    # Collect all active overrides for display
    overrides = []
    if job.override_output: overrides.append("Output")
    if job.override_camera: overrides.append("Camera")
    if job.override_resolution: overrides.append("Resolution")
    if job.override_frame_range: overrides.append("Range")
    if job.override_engine: overrides.append("Engine")
    if job.override_samples: overrides.append("Samples")
    if job.override_device: overrides.append("Device")
    if job.override_view_layer: overrides.append("View Layer")
    
    return {
        'scene_name': job.scene.name,
        'profile_display': profiles.label(job),
        'camera_display': camera_display,
        'resolution_display': res_display,
        'engine_display': engine_display,
        'range_display': range_display,
        'frames_display': frames_display,
        'overrides_count': len(overrides),
        'override_names': overrides,
        'has_overrides': len(overrides) > 0,
        'is_valid': True
    }

def get_queue_summary(context):
    """Get queue summary statistics."""
    settings = context.window_manager.rendercue
    
    total_jobs = len(settings.jobs)
    total_frames = 0
    
    for job in settings.jobs:
        if job.scene:
            # Use scene defaults when override is disabled
            if job.override_frame_range:
                start = job.frame_start
                end = job.frame_end
            else:
                start = job.scene.frame_start
                end = job.scene.frame_end
            
            step = job.frame_step if job.override_frame_step else job.scene.frame_step
            count = max(0, (end - start) // max(1, step) + 1)
            total_frames += count
            
    is_saved = bool(bpy.data.filepath)
    is_dirty = bpy.data.is_dirty
    
    return {
        'total_jobs': total_jobs,
        'total_frames': total_frames,
        'is_saved': is_saved,
        'is_dirty': is_dirty,
        'filename': os.path.basename(bpy.data.filepath) if is_saved else "Untitled.blend"
    }
