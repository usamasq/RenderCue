"""
RenderCue Properties - the queue (RenderCueJob items) and the add-on's state.

The settings live on the WindowManager, so the queue is shared by every scene.
Blender doesn't save WindowManager data, so storage.py saves the queue into
the .blend file itself. Everything marked SKIP_SAVE is runtime state.

A job's override toggles start their value from the scene, and the quality
settings (resolution, samples, denoising, frame step) from the job's render
profile, so turning one on never changes what the job renders by itself.
"""

import bpy

from . import version_compat

_RUNTIME = {'SKIP_SAVE'}


# --- Starting values for overrides -------------------------------------------------------

def _scene_value(job, attr):
    """What the scene uses now for a job setting (None if unknown)."""
    scene = job.scene
    render = scene.render
    engine = job.render_engine if job.override_engine else render.engine
    cycles = getattr(scene, "cycles", None)
    values = {
        "render_engine": lambda: render.engine,
        "view_layer": lambda: scene.view_layers[0].name if scene.view_layers else "",
        "camera": lambda: scene.camera,
        "frame_step": lambda: scene.frame_step,
        "film_transparent": lambda: render.film_transparent,
        "use_compositor": lambda: render.use_compositing,
        "frame_start": lambda: scene.frame_start,
        "frame_end": lambda: scene.frame_end,
        "resolution_scale": lambda: render.resolution_percentage,
        "use_persistent_data": lambda: render.use_persistent_data,
        "render_format": lambda: version_compat.get_image_format(scene),
        "samples": lambda: (cycles.samples if engine == 'CYCLES'
                            else version_compat.get_eevee_samples(scene)
                            if version_compat.is_eevee_engine(engine) else None),
        "use_denoising": lambda: cycles.use_denoising if engine == 'CYCLES' else None,
        "device": lambda: cycles.device if engine == 'CYCLES' else None,
        "time_limit": lambda: cycles.time_limit if engine == 'CYCLES' else None,
    }
    try:
        return values[attr]()
    except (AttributeError, KeyError, TypeError):
        return None


def _seed(toggle, attrs, profile_field=None):
    """Update callback: when `toggle` is turned on, start from the current value."""
    def update(self, context):
        if not getattr(self, toggle) or self.scene is None:
            return
        for attr in attrs:
            value = _scene_value(self, attr)
            if value is not None:
                try:
                    setattr(self, attr, value)
                except (TypeError, ValueError):
                    pass  # e.g. a scene format this Blender can't offer
        if profile_field:
            from . import profiles
            profile = profiles.get(profiles.job_profile_name(self))
            if profile and profile_field in profile:
                setattr(self, attrs[0], profile[profile_field])
    return update


def _update_output(self, context):
    # Start from the folder the job writes to now (the profile folder is
    # added on top of any output path, so leave it out here)
    if self.override_output and self.scene and not self.output_path:
        from . import paths
        try:
            self.output_path = paths.resolve_job_output(
                context.window_manager.rendercue, {"profile": "Final"}, self.scene)[0]
        except Exception:
            pass


def _update_frame_range(self, context):
    if self.frame_end < self.frame_start:
        self.frame_end = self.frame_start


_FORMAT_ITEMS = []  # keep a reference: Blender requires it for dynamic enums


def get_file_format_items(self, context):
    """File formats offered by the running Blender (images and video)."""
    if not _FORMAT_ITEMS:
        _FORMAT_ITEMS.extend(version_compat.get_file_format_items())
    return _FORMAT_ITEMS


def get_available_renderers(self, context):
    return version_compat.get_available_engines()


def _toggle(name, description, update):
    return bpy.props.BoolProperty(name=name, description=description, update=update,
                                  options=_RUNTIME)


# --- Job ---------------------------------------------------------------------------------

class RenderCueJob(bpy.types.PropertyGroup):
    """One job in the queue: a scene, its render profile and its own settings."""

    enabled: bpy.props.BoolProperty(
        name="Render", default=True, description="Include this job when rendering the queue")
    scene: bpy.props.PointerProperty(
        type=bpy.types.Scene, name="Scene", description="The scene to be rendered in this job")
    profile: bpy.props.StringProperty(
        name="Profile", default="Final", description="Render profile: the job's quality settings")

    # What to render
    override_frame_range: _toggle("Frames", "Use a different frame range than the scene",
                                  _seed("override_frame_range", ("frame_start", "frame_end")))
    frame_start: bpy.props.IntProperty(name="Start Frame", default=1, min=0, options=_RUNTIME,
                                       description="First frame to render", update=_update_frame_range)
    frame_end: bpy.props.IntProperty(name="End Frame", default=250, min=0, options=_RUNTIME,
                                     description="Last frame to render", update=_update_frame_range)
    override_camera: _toggle("Camera", "Use a different camera than the scene's",
                             _seed("override_camera", ("camera",)))
    camera: bpy.props.PointerProperty(type=bpy.types.Object, name="Camera", options=_RUNTIME,
                                      description="Camera to render with",
                                      poll=lambda self, obj: obj.type == 'CAMERA')
    override_output: _toggle("Output", "Save this job somewhere else", _update_output)
    output_path: bpy.props.StringProperty(name="Output Path", default="//", options=_RUNTIME,
                                          description="Folder for this job's files")

    # Quality: edits on top of the job's render profile
    override_resolution: _toggle("Resolution %", "Use a different resolution % for this job",
                                 _seed("override_resolution", ("resolution_scale",),
                                       "resolution_percentage"))
    resolution_scale: bpy.props.IntProperty(name="Scale %", default=100, min=1, soft_max=200,
                                            max=10000, options=_RUNTIME,
                                            description="Resolution scale (100 = full size)")
    override_samples: _toggle("Samples", "Use a different sample count for this job",
                              _seed("override_samples", ("samples",), "samples"))
    samples: bpy.props.IntProperty(name="Samples", default=128, min=1, soft_max=4096,
                                   options=_RUNTIME, description="Render samples")
    override_denoising: _toggle("Denoise", "Turn denoising on or off for this job (Cycles)",
                                _seed("override_denoising", ("use_denoising",), "denoise"))
    use_denoising: bpy.props.BoolProperty(name="Denoising", default=True, options=_RUNTIME,
                                          description="Denoise the rendered image")
    override_frame_step: _toggle("Frame Step", "Render every Nth frame for this job",
                                 _seed("override_frame_step", ("frame_step",), "frame_step"))
    frame_step: bpy.props.IntProperty(name="Step", default=1, min=1, options=_RUNTIME,
                                      description="Render every Nth frame")

    # More (less common scene settings)
    override_engine: _toggle("Engine", "Use a different render engine for this job",
                             _seed("override_engine", ("render_engine",)))
    render_engine: bpy.props.EnumProperty(name="Engine", items=get_available_renderers,
                                          options=_RUNTIME, description="Render engine")
    override_format: _toggle("Format", "Use a different file format for this job",
                             _seed("override_format", ("render_format",)))
    render_format: bpy.props.EnumProperty(name="Format", items=get_file_format_items,
                                          options=_RUNTIME, description="File format")
    override_view_layer: _toggle("View Layer", "Render only one view layer",
                                 _seed("override_view_layer", ("view_layer",)))
    view_layer: bpy.props.StringProperty(name="View Layer", default="", options=_RUNTIME,
                                         description="The view layer to render")
    override_transparent: _toggle("Transparent", "Turn the transparent background on or off",
                                  _seed("override_transparent", ("film_transparent",)))
    film_transparent: bpy.props.BoolProperty(name="Transparent", options=_RUNTIME,
                                             description="Render the world background transparent")
    override_compositor: _toggle("Compositing", "Turn compositing on or off for this job",
                                 _seed("override_compositor", ("use_compositor",)))
    use_compositor: bpy.props.BoolProperty(name="Compositing", default=True, options=_RUNTIME,
                                           description="Use the compositor while rendering")
    override_device: _toggle("Device", "Render on CPU or GPU (Cycles)",
                             _seed("override_device", ("device",)))
    device: bpy.props.EnumProperty(name="Device", default='GPU', options=_RUNTIME,
                                   items=[('CPU', "CPU", "Render on the CPU"),
                                          ('GPU', "GPU", "Render on the GPU")])
    override_time_limit: _toggle("Time Limit", "Limit the render time per frame (Cycles)",
                                 _seed("override_time_limit", ("time_limit",)))
    time_limit: bpy.props.FloatProperty(name="Time Limit", default=0.0, min=0.0, soft_max=3600.0,
                                        options=_RUNTIME, description="Seconds (0 = unlimited)")
    override_persistent_data: _toggle("Persistent Data", "Keep scene data between frames (Cycles)",
                                      _seed("override_persistent_data", ("use_persistent_data",)))
    use_persistent_data: bpy.props.BoolProperty(name="Persistent Data", options=_RUNTIME,
                                                description="Keep scene data in memory between frames")

    # Last render (runtime, never stored)
    render_status: bpy.props.EnumProperty(
        name="Render Status", default='PENDING', options=_RUNTIME,
        items=[('PENDING', "Pending", "Not rendered yet"),
               ('RENDERING', "Rendering", "Rendering now"),
               ('COMPLETED', "Completed", "Finished"),
               ('FAILED', "Failed", "Failed; see the reason and the log"),
               ('CANCELLED', "Cancelled", "Stopped"),
               ('PAUSED', "Paused", "Paused; Resume continues it")])
    status_reason: bpy.props.StringProperty(name="Result", options=_RUNTIME,
                                            description="Why the job failed, or what was skipped")
    log_path: bpy.props.StringProperty(name="Log", subtype='FILE_PATH', options=_RUNTIME,
                                       description="Log file of the job's last render")
    completed_frames: bpy.props.IntProperty(default=0, options=_RUNTIME)
    total_frames: bpy.props.IntProperty(default=0, options=_RUNTIME)


# --- Settings and state --------------------------------------------------------------------

class RenderCueSettings(bpy.types.PropertyGroup):
    """The queue, where renders go, and the state of the current render."""

    jobs: bpy.props.CollectionProperty(type=RenderCueJob, options=_RUNTIME)
    active_job_index: bpy.props.IntProperty(default=0, options=_RUNTIME)
    output_location: bpy.props.EnumProperty(
        name="Output Location", default='SCENE', options=_RUNTIME,
        description="Where to save the rendered files",
        items=[('SCENE', "Scene Output", "Each scene's own Output Properties path (# padding and "
                "path templates work). Scenes still on /tmp/ render next to the blend file"),
               ('BLEND', "Next to Blend File", "A <BlendName>_RenderCue folder next to the blend "
                "file, one subfolder per scene"),
               ('CUSTOM', "Custom Directory", "A folder you choose, one subfolder per scene")])
    global_output_path: bpy.props.StringProperty(
        name="Custom Directory", default="//render_cue_output/", options=_RUNTIME,
        description="Base folder when Output Location is Custom Directory")

    # Current render
    is_rendering: bpy.props.BoolProperty(options=_RUNTIME)
    stop_requested: bpy.props.BoolProperty(options=_RUNTIME)
    pause_requested: bpy.props.BoolProperty(options=_RUNTIME)
    current_job_is_video: bpy.props.BoolProperty(options=_RUNTIME)
    current_job_index: bpy.props.IntProperty(options=_RUNTIME)
    total_jobs_count: bpy.props.IntProperty(options=_RUNTIME)
    finished_frames_count: bpy.props.IntProperty(options=_RUNTIME)
    total_frames_to_render: bpy.props.IntProperty(options=_RUNTIME)
    skipped_frames_count: bpy.props.IntProperty(options=_RUNTIME)
    average_frame_seconds: bpy.props.FloatProperty(options=_RUNTIME)
    etr: bpy.props.StringProperty(default="--:--", options=_RUNTIME)
    snapshot_label: bpy.props.StringProperty(options=_RUNTIME)
    saved_during_render: bpy.props.BoolProperty(options=_RUNTIME)

    # A stopped render of this file that can be resumed
    resume_run_dir: bpy.props.StringProperty(options=_RUNTIME)
    resume_paused: bpy.props.BoolProperty(options=_RUNTIME)
    resume_label: bpy.props.StringProperty(options=_RUNTIME)

    # Last render's result
    last_render_status: bpy.props.EnumProperty(
        default='NONE', options=_RUNTIME,
        items=[('NONE', "None", ""), ('SUCCESS', "Success", ""), ('FAILED', "Failed", ""),
               ('CANCELLED', "Cancelled", ""), ('PAUSED', "Paused", "")])
    last_render_message: bpy.props.StringProperty(options=_RUNTIME)
    completion_statusbar_timestamp: bpy.props.FloatProperty(options=_RUNTIME)

    # Panel sections
    ui_show_render: bpy.props.BoolProperty(options=_RUNTIME)
    ui_show_job_output: bpy.props.BoolProperty(options=_RUNTIME)
    ui_show_global_output: bpy.props.BoolProperty(options=_RUNTIME)


def register():
    bpy.utils.register_class(RenderCueJob)
    bpy.utils.register_class(RenderCueSettings)
    bpy.types.WindowManager.rendercue = bpy.props.PointerProperty(type=RenderCueSettings)


def unregister():
    if hasattr(bpy.types.WindowManager, "rendercue"):
        del bpy.types.WindowManager.rendercue
    for cls in (RenderCueSettings, RenderCueJob):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
