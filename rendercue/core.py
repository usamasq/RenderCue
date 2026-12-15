"""
RenderCue Core Module

This module contains the core logic for the RenderCue addon, including:
- StateManager: Handles saving and loading of the render queue.
- BackgroundWorker: Manages the background rendering process.
- RenderCueLogger: Provides a consistent logging interface.
- Utility functions for frame renumbering and file management.
"""

import bpy
import os
import json
import logging
import time
import glob
import re
import shutil
import uuid
from .constants import (
    MANIFEST_JOBS, MANIFEST_GLOBAL_OUTPUT, MANIFEST_OUTPUT_LOCATION,
    MANIFEST_RENUMBER_OUTPUT, MANIFEST_CYCLES_DEVICES,
    JOB_SCENE_NAME, JOB_FRAME_START, JOB_FRAME_END, JOB_OVERRIDE_FRAME_RANGE,
    JOB_OVERRIDE_OUTPUT, JOB_OUTPUT_PATH, JOB_OVERRIDE_RESOLUTION,
    JOB_RESOLUTION_SCALE, JOB_OVERRIDE_SAMPLES, JOB_SAMPLES,
    JOB_OVERRIDE_FORMAT, JOB_RENDER_FORMAT, JOB_OVERRIDE_ENGINE,
    JOB_RENDER_ENGINE, JOB_OVERRIDE_VIEW_LAYER, JOB_VIEW_LAYER,
    JOB_OVERRIDE_CAMERA, JOB_CAMERA, JOB_OVERRIDE_FRAME_STEP, JOB_FRAME_STEP,
    JOB_OVERRIDE_TRANSPARENT, JOB_FILM_TRANSPARENT,
    JOB_OVERRIDE_COMPOSITOR, JOB_USE_COMPOSITOR,
    JOB_OVERRIDE_DENOISING, JOB_USE_DENOISING,
    JOB_OVERRIDE_DEVICE, JOB_DEVICE,
    JOB_OVERRIDE_TIME_LIMIT, JOB_TIME_LIMIT,
    JOB_OVERRIDE_PERSISTENT_DATA, JOB_USE_PERSISTENT_DATA,
    STATUS_MESSAGE, STATUS_ETR, STATUS_FINISHED, STATUS_ERROR,
    STATUS_JOB_INDEX, STATUS_TOTAL_JOBS, STATUS_TIMESTAMP,
    STATUS_FINISHED_FRAMES, STATUS_TOTAL_FRAMES, STATUS_LAST_FRAME,
    STATUS_JOB_STATUSES, STATUS_JOB_PROGRESS, STATUS_JOB_TIMINGS,
    DEFAULT_ETR, PAUSE_SIGNAL_FILENAME, PREVIEW_FILENAME_PREFIX,
    DEBUG_LOG_FILENAME, STATUS_PAUSED_DURATION,
    STATUS_FAILED_FRAMES, STATUS_SKIPPED_FRAMES,
    STATUS_LAST_FRAME_SECONDS, STATUS_AVG_FRAME_SECONDS
)
from . import version_compat
from . import paths

# --- Logging ---

class RenderCueLogger:
    """Centralized logging configuration for RenderCue."""
    _logger = None

    @staticmethod
    def get_logger(output_dir=None):
        """Get or create the RenderCue logger.
        
        Args:
            output_dir (str, optional): Directory to save the log file. 
                                      If None, only console logging is configured.
        """
        if RenderCueLogger._logger:
            return RenderCueLogger._logger
            
        logger = logging.getLogger("RenderCue")
        logger.setLevel(logging.DEBUG)
        
        # Avoid adding handlers multiple times
        if not logger.handlers:
            # Console Handler
            ch = logging.StreamHandler()
            ch.setLevel(logging.INFO)
            formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            ch.setFormatter(formatter)
            logger.addHandler(ch)
            
            # File Handler (only if output_dir is provided)
            if output_dir:
                log_file = os.path.join(output_dir, "rendercue.log")
                fh = logging.FileHandler(log_file)
                fh.setLevel(logging.DEBUG)
                fh.setFormatter(formatter)
                logger.addHandler(fh)
        
        RenderCueLogger._logger = logger
        return logger

# --- State Management ---

class StateManager:
    """Manages the saving and loading of the RenderCue queue state."""
    
    @staticmethod
    def save_state(context, filepath):
        """Save the current render queue state to an external JSON file.

        Args:
            context (bpy.types.Context): Blender context.
            filepath (str): Path to save the JSON file.
        """
        settings = context.window_manager.rendercue
        data = {
            "timestamp": time.time(),
            MANIFEST_GLOBAL_OUTPUT: settings.global_output_path,
            MANIFEST_OUTPUT_LOCATION: settings.output_location,
            MANIFEST_RENUMBER_OUTPUT: context.preferences.addons[__package__].preferences.renumber_frame_step_output,
            MANIFEST_CYCLES_DEVICES: version_compat.capture_cycles_devices(context),
            MANIFEST_JOBS: []
        }
        
        for job in settings.jobs:
            job_data = {
                JOB_SCENE_NAME: job.scene.name if job.scene else None,
                
                JOB_OVERRIDE_FRAME_RANGE: job.override_frame_range,
                JOB_FRAME_START: job.frame_start,
                JOB_FRAME_END: job.frame_end,
                
                JOB_OVERRIDE_OUTPUT: job.override_output,
                JOB_OUTPUT_PATH: job.output_path,
                
                JOB_OVERRIDE_RESOLUTION: job.override_resolution,
                JOB_RESOLUTION_SCALE: job.resolution_scale,
                
                JOB_OVERRIDE_SAMPLES: job.override_samples,
                JOB_SAMPLES: job.samples,
                
                JOB_OVERRIDE_FORMAT: job.override_format,
                JOB_RENDER_FORMAT: job.render_format,
                
                JOB_OVERRIDE_ENGINE: job.override_engine,
                JOB_RENDER_ENGINE: job.render_engine,
                
                JOB_OVERRIDE_VIEW_LAYER: job.override_view_layer,
                JOB_VIEW_LAYER: job.view_layer,
                
                # New Overrides
                JOB_OVERRIDE_CAMERA: job.override_camera,
                JOB_CAMERA: job.camera.name if job.camera else None,
                JOB_OVERRIDE_FRAME_STEP: job.override_frame_step,
                JOB_FRAME_STEP: job.frame_step,
                JOB_OVERRIDE_TRANSPARENT: job.override_transparent,
                JOB_FILM_TRANSPARENT: job.film_transparent,
                JOB_OVERRIDE_COMPOSITOR: job.override_compositor,
                JOB_USE_COMPOSITOR: job.use_compositor,
                JOB_OVERRIDE_DENOISING: job.override_denoising,
                JOB_USE_DENOISING: job.use_denoising,
                JOB_OVERRIDE_DEVICE: job.override_device,
                JOB_DEVICE: job.device,
                JOB_OVERRIDE_TIME_LIMIT: job.override_time_limit,
                JOB_TIME_LIMIT: job.time_limit,
                JOB_OVERRIDE_PERSISTENT_DATA: job.override_persistent_data,
                JOB_USE_PERSISTENT_DATA: job.use_persistent_data
            }
            data[MANIFEST_JOBS].append(job_data)
            
        try:
            with open(filepath, 'w') as f:
                json.dump(data, f, indent=4)
        except OSError as e:
            logger = logging.getLogger("RenderCue")
            logger.error(f"Error saving state to {filepath}: {e}")
            
    @staticmethod
    def load_state(context, filepath):
        """Load render queue state from an external JSON file.

        Args:
            context (bpy.types.Context): Blender context.
            filepath (str): Path to the JSON file.

        Returns:
            bool: True if loaded successfully, False otherwise.
        """
        if not os.path.exists(filepath):
            return False
            
        try:
            with open(filepath, 'r') as f:
                data = json.load(f)
                
            settings = context.window_manager.rendercue
            settings.jobs.clear()
            
            settings.global_output_path = data.get(MANIFEST_GLOBAL_OUTPUT, settings.global_output_path)
            settings.output_location = data.get(MANIFEST_OUTPUT_LOCATION, 'BLEND')
            # settings.renumber_frame_step_output = data.get(MANIFEST_RENUMBER_OUTPUT, False)
            
            for job_data in data.get(MANIFEST_JOBS, []):
                job = settings.jobs.add()
                
                if job_data.get(JOB_SCENE_NAME):
                    job.scene = bpy.data.scenes.get(job_data[JOB_SCENE_NAME])
                    
                job.override_frame_range = job_data.get(JOB_OVERRIDE_FRAME_RANGE, False)
                job.frame_start = job_data.get(JOB_FRAME_START, 1)
                job.frame_end = job_data.get(JOB_FRAME_END, 250)
                
                # Enforce frame_end >= frame_start (bypassed by direct setattr)
                if job.frame_end < job.frame_start:
                    job.frame_end = job.frame_start
                
                job.override_output = job_data.get(JOB_OVERRIDE_OUTPUT, False)
                job.output_path = job_data.get(JOB_OUTPUT_PATH, "//")
                
                job.override_resolution = job_data.get(JOB_OVERRIDE_RESOLUTION, False)
                job.resolution_scale = job_data.get(JOB_RESOLUTION_SCALE, 100)
                
                job.override_samples = job_data.get(JOB_OVERRIDE_SAMPLES, False)
                job.samples = job_data.get(JOB_SAMPLES, 128)
                
                job.override_format = job_data.get(JOB_OVERRIDE_FORMAT, False)
                job.render_format = job_data.get(JOB_RENDER_FORMAT, 'PNG')
                
                job.override_engine = job_data.get(JOB_OVERRIDE_ENGINE, False)
                job.render_engine = job_data.get(JOB_RENDER_ENGINE, 'CYCLES')
                
                job.override_view_layer = job_data.get(JOB_OVERRIDE_VIEW_LAYER, False)
                job.view_layer = job_data.get(JOB_VIEW_LAYER, "")
                
                # New Overrides
                job.override_camera = job_data.get(JOB_OVERRIDE_CAMERA, False)
                camera_name = job_data.get(JOB_CAMERA)
                if camera_name and camera_name in bpy.data.objects:
                    job.camera = bpy.data.objects[camera_name]
                    
                job.override_frame_step = job_data.get(JOB_OVERRIDE_FRAME_STEP, False)
                job.frame_step = job_data.get(JOB_FRAME_STEP, 1)
                
                job.override_transparent = job_data.get(JOB_OVERRIDE_TRANSPARENT, False)
                job.film_transparent = job_data.get(JOB_FILM_TRANSPARENT, False)
                
                job.override_compositor = job_data.get(JOB_OVERRIDE_COMPOSITOR, False)
                job.use_compositor = job_data.get(JOB_USE_COMPOSITOR, True)
                
                job.override_denoising = job_data.get(JOB_OVERRIDE_DENOISING, False)
                job.use_denoising = job_data.get(JOB_USE_DENOISING, True)
                
                job.override_device = job_data.get(JOB_OVERRIDE_DEVICE, False)
                job.device = job_data.get(JOB_DEVICE, 'GPU')
                
                job.override_time_limit = job_data.get(JOB_OVERRIDE_TIME_LIMIT, False)
                job.time_limit = job_data.get(JOB_TIME_LIMIT, 0.0)
                
                job.override_persistent_data = job_data.get(JOB_OVERRIDE_PERSISTENT_DATA, False)
                job.use_persistent_data = job_data.get(JOB_USE_PERSISTENT_DATA, False)
                
            return True
        except (OSError, json.JSONDecodeError) as e:
            logger = logging.getLogger("RenderCue")
            logger.error(f"Error loading state: {e}")
            return False

    @staticmethod
    def _sanitize_job_data(job, job_data, scene):
        """
        Validate and sanitize loaded job data against scene defaults.
        
        This prevents corrupted saved data from causing issues like incorrect
        frame counts or invalid override states.
        
        Args:
            job: RenderCueJob property group
            job_data (dict): Loaded JSON data
            scene: Blender scene object (if available)
        """
        # Validate frame range
        logger = logging.getLogger("RenderCue")
        if scene and job.override_frame_range:
            # Sanity check: frame range should be within reasonable bounds
            if job.frame_start < 0:
                logger.warning(f"Negative frame_start ({job.frame_start}), resetting to scene default")
                job.frame_start = scene.frame_start
                
            if job.frame_end < job.frame_start:
                logger.warning(f"Invalid frame range ({job.frame_start}-{job.frame_end}), fixing")
                job.frame_end = job.frame_start
                
            # If frame range matches scene, disable override (it's redundant and could cause confusion)
            if job.frame_start == scene.frame_start and job.frame_end == scene.frame_end:
                job.override_frame_range = False
                logger.info("Frame range override matches scene defaults, disabled redundant override")
        
        # Validate frame step
        if job.override_frame_step and job.frame_step < 1:
            logger.warning(f"Invalid frame_step ({job.frame_step}), resetting to 1")
            job.frame_step = 1
            
        # Validate resolution scale
        if job.override_resolution:
            if job.resolution_scale < 1 or job.resolution_scale > 10000:
                logger.warning(f"Invalid resolution_scale ({job.resolution_scale}), resetting to 100")
                job.resolution_scale = 100
        
        # Validate samples
        if job.override_samples and job.samples < 1:
            logger.warning(f"Invalid samples ({job.samples}), resetting to 128")
            job.samples = 128

    @staticmethod
    def save_queue_to_text(context):
        """Save the current queue to an internal Blender Text Block.
        
        This allows the queue to be saved within the .blend file itself.

        Args:
            context (bpy.types.Context): Blender context.
        """
        settings = context.window_manager.rendercue
        data = {
            MANIFEST_GLOBAL_OUTPUT: settings.global_output_path,
            MANIFEST_OUTPUT_LOCATION: settings.output_location,
            MANIFEST_RENUMBER_OUTPUT: context.preferences.addons[__package__].preferences.renumber_frame_step_output,
            MANIFEST_JOBS: []
        }
        
        for job in settings.jobs:
            job_data = {
                JOB_SCENE_NAME: job.scene.name if job.scene else None,
                JOB_OVERRIDE_FRAME_RANGE: job.override_frame_range,
                JOB_FRAME_START: job.frame_start,
                JOB_FRAME_END: job.frame_end,
                JOB_OVERRIDE_OUTPUT: job.override_output,
                JOB_OUTPUT_PATH: job.output_path,
                JOB_OVERRIDE_RESOLUTION: job.override_resolution,
                JOB_RESOLUTION_SCALE: job.resolution_scale,
                JOB_OVERRIDE_SAMPLES: job.override_samples,
                JOB_SAMPLES: job.samples,
                JOB_OVERRIDE_FORMAT: job.override_format,
                JOB_RENDER_FORMAT: job.render_format,
                JOB_OVERRIDE_ENGINE: job.override_engine,
                JOB_RENDER_ENGINE: job.render_engine,
                JOB_OVERRIDE_VIEW_LAYER: job.override_view_layer,
                JOB_VIEW_LAYER: job.view_layer,
                
                # New Overrides
                JOB_OVERRIDE_CAMERA: job.override_camera,
                JOB_CAMERA: job.camera.name if job.camera else None,
                JOB_OVERRIDE_FRAME_STEP: job.override_frame_step,
                JOB_FRAME_STEP: job.frame_step,
                JOB_OVERRIDE_TRANSPARENT: job.override_transparent,
                JOB_FILM_TRANSPARENT: job.film_transparent,
                JOB_OVERRIDE_COMPOSITOR: job.override_compositor,
                JOB_USE_COMPOSITOR: job.use_compositor,
                JOB_OVERRIDE_DENOISING: job.override_denoising,
                JOB_USE_DENOISING: job.use_denoising,
                JOB_OVERRIDE_DEVICE: job.override_device,
                JOB_DEVICE: job.device,
                JOB_OVERRIDE_TIME_LIMIT: job.override_time_limit,
                JOB_TIME_LIMIT: job.time_limit,
                JOB_OVERRIDE_PERSISTENT_DATA: job.override_persistent_data,
                JOB_USE_PERSISTENT_DATA: job.use_persistent_data
            }
            data[MANIFEST_JOBS].append(job_data)
            
        text_name = ".rendercue_data"
        text = bpy.data.texts.get(text_name)
        if not text:
            text = bpy.data.texts.new(text_name)
            
        text.clear()
        text.write(json.dumps(data, indent=4))

    @staticmethod
    def load_queue_from_text(context):
        """Load the queue from an internal Blender Text Block.

        Args:
            context (bpy.types.Context): Blender context.
        """
        text_name = ".rendercue_data"
        text = bpy.data.texts.get(text_name)
        if not text:
            return
            
        try:
            data = json.loads(text.as_string())
            settings = context.window_manager.rendercue
            settings.jobs.clear()
            
            settings.global_output_path = data.get(MANIFEST_GLOBAL_OUTPUT, settings.global_output_path)
            settings.output_location = data.get(MANIFEST_OUTPUT_LOCATION, 'BLEND')
            # settings.renumber_frame_step_output = data.get(MANIFEST_RENUMBER_OUTPUT, False)
            
            for job_data in data.get(MANIFEST_JOBS, []):
                job = settings.jobs.add()
                
                # Load scene reference first so we can use it for validation
                scene = None
                if job_data.get(JOB_SCENE_NAME):
                    scene = bpy.data.scenes.get(job_data[JOB_SCENE_NAME])
                    job.scene = scene
                    
                job.override_frame_range = job_data.get(JOB_OVERRIDE_FRAME_RANGE, False)
                job.frame_start = job_data.get(JOB_FRAME_START, 1)
                job.frame_end = job_data.get(JOB_FRAME_END, 250)

                # Enforce frame_end >= frame_start
                if job.frame_end < job.frame_start:
                    job.frame_end = job.frame_start
                job.override_output = job_data.get(JOB_OVERRIDE_OUTPUT, False)
                job.output_path = job_data.get(JOB_OUTPUT_PATH, "//")
                job.override_resolution = job_data.get(JOB_OVERRIDE_RESOLUTION, False)
                job.resolution_scale = job_data.get(JOB_RESOLUTION_SCALE, 100)
                job.override_samples = job_data.get(JOB_OVERRIDE_SAMPLES, False)
                job.samples = job_data.get(JOB_SAMPLES, 128)
                job.override_format = job_data.get(JOB_OVERRIDE_FORMAT, False)
                job.render_format = job_data.get(JOB_RENDER_FORMAT, 'PNG')
                job.override_engine = job_data.get(JOB_OVERRIDE_ENGINE, False)
                job.render_engine = job_data.get(JOB_RENDER_ENGINE, 'CYCLES')
                job.override_view_layer = job_data.get(JOB_OVERRIDE_VIEW_LAYER, False)
                job.view_layer = job_data.get(JOB_VIEW_LAYER, "")
                
                # New Overrides
                job.override_camera = job_data.get(JOB_OVERRIDE_CAMERA, False)
                camera_name = job_data.get(JOB_CAMERA)
                if camera_name and camera_name in bpy.data.objects:
                    job.camera = bpy.data.objects[camera_name]
                    
                job.override_frame_step = job_data.get(JOB_OVERRIDE_FRAME_STEP, False)
                job.frame_step = job_data.get(JOB_FRAME_STEP, 1)
                
                job.override_transparent = job_data.get(JOB_OVERRIDE_TRANSPARENT, False)
                job.film_transparent = job_data.get(JOB_FILM_TRANSPARENT, False)
                
                job.override_compositor = job_data.get(JOB_OVERRIDE_COMPOSITOR, False)
                job.use_compositor = job_data.get(JOB_USE_COMPOSITOR, True)
                
                job.override_denoising = job_data.get(JOB_OVERRIDE_DENOISING, False)
                job.use_denoising = job_data.get(JOB_USE_DENOISING, True)
                
                job.override_device = job_data.get(JOB_OVERRIDE_DEVICE, False)
                job.device = job_data.get(JOB_DEVICE, 'GPU')
                
                job.override_time_limit = job_data.get(JOB_OVERRIDE_TIME_LIMIT, False)
                job.time_limit = job_data.get(JOB_TIME_LIMIT, 0.0)
                
                job.override_persistent_data = job_data.get(JOB_OVERRIDE_PERSISTENT_DATA, False)
                job.use_persistent_data = job_data.get(JOB_USE_PERSISTENT_DATA, False)
                
                # NEW: Validate and sanitize loaded data
                StateManager._sanitize_job_data(job, job_data, scene)
        except json.JSONDecodeError as e:
            logger = logging.getLogger("RenderCue")
            logger.error(f"Error loading queue from text: {e}")

    @staticmethod
    def register_handlers():
        """Register auto-save/load handlers."""
        if not _save_pre_handler in bpy.app.handlers.save_pre:
            bpy.app.handlers.save_pre.append(_save_pre_handler)
        if not _load_post_handler in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.append(_load_post_handler)

    @staticmethod
    def unregister_handlers():
        """Unregister auto-save/load handlers."""
        if _save_pre_handler in bpy.app.handlers.save_pre:
            bpy.app.handlers.save_pre.remove(_save_pre_handler)
        if _load_post_handler in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(_load_post_handler)

from bpy.app.handlers import persistent

@persistent
def _save_pre_handler(dummy):
    """Handler called before saving the blend file."""
    if bpy.context.window_manager.rendercue.jobs:
        StateManager.save_queue_to_text(bpy.context)
    else:
        # Queue was emptied: drop the stored copy so it isn't restored on load
        text = bpy.data.texts.get(".rendercue_data")
        if text:
            bpy.data.texts.remove(text)

@persistent
def _load_post_handler(dummy):
    """Handler called after loading a blend file."""
    # Use a timer to delay loading slightly to ensure context is ready
    bpy.app.timers.register(lambda: StateManager.load_queue_from_text(bpy.context) or None, first_interval=0.1)


# --- Utilities ---

def renumber_output_sequence(output_dir, file_pattern, start_frame, end_frame, step):
    """Renumber output files sequentially to close gaps caused by frame steps.
    
    Args:
        output_dir (str): Directory containing the rendered files.
        file_pattern (str): Glob pattern to match files (e.g. "*.png").
        start_frame (int): The starting frame number of the sequence.
        end_frame (int): The ending frame number of the sequence.
        step (int): The frame step used during rendering.
    """
    if step <= 1:
        return

    logger = logging.getLogger("RenderCue")
    logger.info(f"Renumbering sequence in {output_dir}...")
    
    # 1. Find all matching files
    # We need to be careful to only match files that look like frame numbers
    # Pattern usually is Name_####.ext
    # We'll use a regex to extract frame numbers for sorting
    
    files = glob.glob(os.path.join(output_dir, file_pattern))
    if not files:
        logger.info("No files found to renumber.")
        return

    # Regex to find the frame number at the end of the filename
    # Matches _1234.ext or .1234.ext
    frame_regex = re.compile(r'[._](\d+)\.\w+$')
    
    # Filter and sort files by frame number
    # List of (frame_number, full_path)
    frame_files = []
    for f in files:
        match = frame_regex.search(f)
        if match:
            frame_num = int(match.group(1))
            # Only include frames within our render range (roughly)
            # We allow some buffer in case of existing files, but primarily we care about the sequence order
            frame_files.append((frame_num, f))
            
    # Sort by frame number
    frame_files.sort(key=lambda x: x[0])
    
    if not frame_files:
        logger.info("No matching frame files found.")
        return

    # 2. Rename sequentially
    # We use a temp rename strategy to avoid collisions if the new names overlap with old ones
    # (e.g. renaming 3->2 when 2 exists)
    
    renames = []
    target_frame = 1 # Start from 1 for video editors, or start_frame?
    # Usually video editors want 1, 2, 3... or start_frame, start_frame+1...
    # Let's stick to sequential from start_frame for consistency with timeline
    target_frame = start_frame
    
    # First pass: Rename to temp
    temp_files = []
    
    try:
        for frame_num, old_path in frame_files:
            # Construct new filename
            # We assume standard Blender naming: Name_####.ext
            # We want to preserve the Name_ part and extension
            
            dirname, basename = os.path.split(old_path)
            match = frame_regex.search(basename)
            if not match:
                continue
                
            prefix = basename[:match.start(1)] # Everything before the number
            suffix = basename[match.end(1):]   # Everything after the number (usually empty or just extension)
            ext = os.path.splitext(basename)[1]
            
            # Reconstruct new name
            # Note: match.start(1) includes the separator (. or _) if we aren't careful
            # The regex is [._](\d+), so group 1 is just digits.
            # prefix will include the separator.
            
            new_name = f"{prefix}{target_frame:04d}{ext}" 
            # Note: Blender might use different padding, but 4 is standard. 
            # If original had different padding, we might want to detect it, but 4 is safe default.
            
            new_path = os.path.join(dirname, new_name)
            
            if new_path != old_path:
                # Rename to temp
                temp_name = f".tmp_renumber_{uuid.uuid4().hex}_{basename}"
                # uuid not imported, use time
                temp_name = f".tmp_renumber_{int(time.time()*1000)}_{target_frame}_{basename}"
                temp_path = os.path.join(dirname, temp_name)
                
                os.replace(old_path, temp_path)
                temp_files.append((temp_path, new_path))
            
            target_frame += 1
            
        # Second pass: Rename temp to final
        for temp_path, new_path in temp_files:
            os.replace(temp_path, new_path)
            
        logger.info(f"Successfully renumbered {len(temp_files)} files.")
        
    except Exception as e:
        logger.error(f"Error during renumbering: {e}")
        # Attempt rollback? Complex. For now just log.


# --- Background Worker ---

class BackgroundWorker:
    """Handles background rendering processes independent of the main Blender UI thread.
    
    This class manages the render queue execution, progress tracking, and status reporting
    to the main Blender instance via status files.
    """
    
    def __init__(self, manifest_path, status_path):
        """Initialize the background worker.

        Args:
            manifest_path (str): Path to the JSON manifest file containing job details.
            status_path (str): Path where the worker should write status updates.
        """
        self.manifest_path = manifest_path
        self.status_path = status_path
        self.manifest = {}
        self.jobs = []
        self.total_jobs = 0
        self.current_job_index = 0
        
        # Progress Tracking
        self.start_time = 0
        self.total_frames_to_render = 0
        self.finished_frames_count = 0
        self.last_preview_path = ""
        self.total_paused_duration = 0
        
        # Job Status Tracking
        self.job_statuses = []
        self.job_progress = []
        self.job_timings = []
        self.logger = None
        self.rendering_movie = False
        self.failed_frames = 0
        self.skipped_frames = 0
        self.skipped_seconds = 0.0
        self.frame_started_at = 0.0
        self.last_frame_seconds = 0.0
        self.gpu_backend = None
        self.gpu_devices = []
        
    def load_manifest(self):
        """Load the render job manifest from disk.

        Returns:
            bool: True if loaded successfully, False otherwise.
        """
        try:
            with open(self.manifest_path, 'r') as f:
                self.manifest = json.load(f)
            self.jobs = self.manifest.get(MANIFEST_JOBS, [])
            self.total_jobs = len(self.jobs)
            
            # Initialize tracking lists
            self.job_statuses = ['PENDING'] * self.total_jobs
            self.job_progress = [{'done': 0, 'total': 0} for _ in range(self.total_jobs)]
            self.job_timings = [{'start': 0.0, 'end': 0.0} for _ in range(self.total_jobs)]
            
            return True
        except (OSError, json.JSONDecodeError) as e:
            if self.logger:
                self.logger.error(f"Failed to load manifest: {e}")
            return False

    def log_status(self, message, etr=DEFAULT_ETR, finished=False, error=None, **kwargs):
        """Write current status to the status JSON file.

        Args:
            message (str): Status message to display in UI.
            etr (str): Estimated time remaining string.
            finished (bool): Whether the entire batch is complete.
            error (str, optional): Error message if an error occurred.
            **kwargs: Additional status fields (e.g., last_frame).
        """
        # Update last preview path if provided
        if STATUS_LAST_FRAME in kwargs:
            self.last_preview_path = kwargs[STATUS_LAST_FRAME]
            
        data = {
            STATUS_JOB_INDEX: self.current_job_index + 1, # 1-based for UI
            STATUS_TOTAL_JOBS: self.total_jobs,
            STATUS_MESSAGE: message,
            STATUS_ETR: etr,
            STATUS_FINISHED: finished,
            STATUS_ERROR: error,
            STATUS_TIMESTAMP: time.time(),
            STATUS_FINISHED_FRAMES: self.finished_frames_count,
            STATUS_TOTAL_FRAMES: self.total_frames_to_render,
            STATUS_LAST_FRAME: self.last_preview_path,
            STATUS_PAUSED_DURATION: self.total_paused_duration,
            STATUS_JOB_STATUSES: self.job_statuses,
            STATUS_JOB_PROGRESS: self.job_progress,
            STATUS_JOB_TIMINGS: self.job_timings,
            STATUS_FAILED_FRAMES: self.failed_frames,
            STATUS_SKIPPED_FRAMES: self.skipped_frames,
            STATUS_LAST_FRAME_SECONDS: round(self.last_frame_seconds, 2),
            STATUS_AVG_FRAME_SECONDS: round(self.average_frame_seconds(), 2),
        }
        try:
            with open(self.status_path, 'w') as f:
                json.dump(data, f)
        except OSError as e:
            if self.logger:
                self.logger.error(f"Failed to write status: {e}")

    def calculate_total_frames(self):
        """Calculate total frames to be rendered across all jobs."""
        self.total_frames_to_render = 0
        for job in self.jobs:
            # Note: This assumes scene data is available or passed in manifest.
            # Since we only have scene names in manifest, we rely on the blend file.
            scene_name = job.get(JOB_SCENE_NAME)
            if scene_name and scene_name in bpy.data.scenes:
                scene = bpy.data.scenes[scene_name]
                
                # Use scene defaults when override is disabled
                if job.get(JOB_OVERRIDE_FRAME_RANGE):
                    start = job[JOB_FRAME_START]
                    end = job[JOB_FRAME_END]
                else:
                    start = scene.frame_start
                    end = scene.frame_end
                
                # Determine step
                step = scene.frame_step
                if job.get(JOB_OVERRIDE_FRAME_STEP):
                    step = job.get(JOB_FRAME_STEP, 1)
                
                # Calculate frame count
                if start > end:
                    job_frames = 0
                else:
                    job_frames = (end - start) // step + 1
                
                self.total_frames_to_render += job_frames
                
                # Update total frames for this job in tracking
                idx = self.jobs.index(job)
                if idx < len(self.job_progress):
                    self.job_progress[idx]['total'] = job_frames

    def on_render_pre(self, scene, depsgraph=None):
        """Handler called before each frame render: start the frame timer."""
        self.frame_started_at = time.time()

    def average_frame_seconds(self):
        """Average render time of frames actually rendered (not skipped/paused)."""
        rendered = self.finished_frames_count - self.skipped_frames
        if rendered <= 0:
            return 0.0
        active = time.time() - self.start_time - self.total_paused_duration - self.skipped_seconds
        return max(0.0, active) / rendered

    def on_render_post(self, scene, depsgraph=None, skipped=False):
        """Handler called after each frame render to update progress and save preview.

        Args:
            scene (bpy.types.Scene): The scene that was rendered.
            depsgraph (bpy.types.Depsgraph, optional): Dependency graph.
            skipped (bool): The frame already existed and was not rendered.
        """

        self.finished_frames_count += 1
        
        # Update job progress
        if self.current_job_index < len(self.job_progress):
            self.job_progress[self.current_job_index]['done'] += 1

        if skipped:
            self.log_status(f"Skipped existing frame {scene.frame_current} of {scene.name}")
            return

        if self.frame_started_at:
            self.last_frame_seconds = time.time() - self.frame_started_at
        
        # Calculate ETR from frames actually rendered
        etr = DEFAULT_ETR
        avg_time_per_frame = self.average_frame_seconds()
        
        if avg_time_per_frame > 0 and self.total_frames_to_render > 0:
            remaining_frames = self.total_frames_to_render - self.finished_frames_count
            remaining_seconds = avg_time_per_frame * remaining_frames
            
            if remaining_seconds > 0:
                mins, secs = divmod(int(remaining_seconds), 60)
                hrs, mins = divmod(mins, 60)
                if hrs > 0:
                    etr = f"{hrs:02d}:{mins:02d}:{secs:02d}"
                else:
                    etr = f"{mins:02d}:{secs:02d}"
        

        
        # Save Preview Image
        # We save a separate JPEG for the preview
        # Use a fixed filename so Blender can reload it reliably
        preview_path = os.path.join(os.path.dirname(self.status_path), f"{PREVIEW_FILENAME_PREFIX}latest.jpg")
        
        # Debug Log
        debug_log_path = os.path.join(os.path.dirname(self.status_path), DEBUG_LOG_FILENAME)
        def log_debug(msg):
            try:
                with open(debug_log_path, "a") as f:
                    f.write(f"{time.ctime()}: {msg}\n")
            except OSError:
                pass

        try:
            preview_generated = False
            
            # Strategy 1: Try to save from Render Result buffer
            if 'Render Result' in bpy.data.images:
                img = bpy.data.images['Render Result']
                
                if img.has_data and img.size[0] > 0 and img.size[1] > 0:
                    try:
                        temp_preview_path = preview_path + ".tmp"
                        
                        # Create temporary scene with JPEG settings
                        temp_scene = bpy.data.scenes.new("RenderCue_TempPreview")
                        try:
                            temp_scene.render.image_settings.file_format = 'JPEG'
                            temp_scene.render.image_settings.color_mode = 'RGB'
                            if hasattr(temp_scene.render.image_settings, 'quality'):
                                temp_scene.render.image_settings.quality = 90
                            
                            img.save_render(filepath=temp_preview_path, scene=temp_scene)
                            
                            try:
                                os.replace(temp_preview_path, preview_path)
                                log_debug(f"Preview saved from buffer to {preview_path}")
                                preview_generated = True
                            except OSError as e:
                                log_debug(f"Atomic rename failed: {e}")
                                if os.path.exists(temp_preview_path):
                                    os.remove(temp_preview_path)
                        finally:
                            bpy.data.scenes.remove(temp_scene)
                    except Exception as e:
                        log_debug(f"Buffer save failed: {e}. Falling back to disk load.")
            
            # Strategy 2: Fallback to loading from disk if buffer failed
            if not preview_generated:
                log_debug(f"Attempting to load preview from disk: {scene.render.filepath}")
                
                filepath = scene.render.filepath
                loaded_img = None
                
                try:
                    # Find the actual file (handle extensions)
                    actual_path = None
                    if os.path.exists(filepath) and os.path.isfile(filepath):
                        actual_path = filepath
                    else:
                        for ext in ['.png', '.jpg', '.jpeg', '.exr', '.tif', '.tga', '.bmp']:
                            if os.path.exists(filepath + ext):
                                actual_path = filepath + ext
                                break
                    
                    if actual_path:
                        loaded_img = bpy.data.images.load(actual_path)
                        
                        # Save this loaded image as our preview thumbnail
                        # We can use img.save() directly since it's a loaded image, 
                        # but we want to convert to small JPG.
                        # So we use the same temp scene trick.
                        
                        temp_preview_path = preview_path + ".tmp"
                        temp_scene = bpy.data.scenes.new("RenderCue_TempPreview_Disk")
                        try:
                            temp_scene.render.image_settings.file_format = 'JPEG'
                            temp_scene.render.image_settings.color_mode = 'RGB'
                            if hasattr(temp_scene.render.image_settings, 'quality'):
                                temp_scene.render.image_settings.quality = 90
                                
                            loaded_img.save_render(filepath=temp_preview_path, scene=temp_scene)
                            
                            os.replace(temp_preview_path, preview_path)
                            log_debug(f"Preview saved from disk file to {preview_path}")
                            preview_generated = True
                            
                        finally:
                            bpy.data.scenes.remove(temp_scene)
                    else:
                        log_debug(f"Could not find rendered file at {filepath}")

                except Exception as e:
                    log_debug(f"Disk load fallback failed: {e}")
                finally:
                    if loaded_img:
                        bpy.data.images.remove(loaded_img)

            if not preview_generated:
                preview_path = ""
                
        except Exception as e:
            log_debug(f"Critical error in preview generation: {e}")
            if self.logger:
                self.logger.warning(f"Could not save preview: {e}")
            preview_path = ""

        msg = f"Rendering {self.current_job_index + 1}/{self.total_jobs}: {scene.name} (Frame {scene.frame_current})"

        self.log_status(msg, etr=etr, last_frame=preview_path)

        # Video jobs render as one animation, so the render loop cannot check
        # for pause between frames. Block here instead (between frames).
        if self.rendering_movie:
            self.check_pause()

    def reload_blend(self):
        """Re-open the .blend from disk and re-attach the render handlers."""
        try:
            bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath, load_ui=False)
        except Exception as e:
            self.logger.warning(f"Could not reload blend file between jobs: {e}")
        for handlers, func in ((bpy.app.handlers.render_pre, self.on_render_pre),
                               (bpy.app.handlers.render_post, self.on_render_post)):
            if func not in handlers:
                handlers.append(func)

    def apply_gpu_settings(self):
        """Use the UI session's Cycles GPU settings in this background process.

        A background Blender only loads the saved user preferences, so without
        this a GPU backend chosen but never saved would silently fall back to CPU.
        """
        try:
            result = version_compat.apply_cycles_devices(
                bpy.context, self.manifest.get(MANIFEST_CYCLES_DEVICES))
        except Exception as e:
            self.logger.warning(f"Could not apply Cycles device settings: {e}")
            return
        if result is None:
            self.logger.info("No Cycles device settings received; using saved preferences")
            return
        device_type, enabled = result
        self.gpu_backend = device_type
        self.gpu_devices = enabled
        if device_type == 'NONE' or not enabled:
            self.logger.warning(
                "No Cycles GPU devices available in background process: "
                "Cycles scenes set to GPU will render on CPU")
        else:
            self.logger.info(f"Cycles GPU backend {device_type}: {', '.join(enabled)}")


    def run(self):
        """Main execution loop for the background worker."""
        if not self.load_manifest():
            return

        # Initialize Logger
        self.logger = RenderCueLogger.get_logger(os.path.dirname(self.status_path))
        version_compat.log_version_info()
        self.logger.info(f"Starting Background Render: {self.total_jobs} jobs")
        
        self.apply_gpu_settings()
        self.calculate_total_frames()
        self.start_time = time.time()
        
        # Register Handlers (Only render_post for stats, render_pre is handled in loop)
        # Actually, with frame-by-frame, we can just call on_render_post manually or keep it.
        # But we need to be careful about when it's called. 
        # render(write_still=True) triggers handlers.
        bpy.app.handlers.render_pre.append(self.on_render_pre)
        bpy.app.handlers.render_post.append(self.on_render_post)
        
        global_output = self.manifest.get(MANIFEST_GLOBAL_OUTPUT, "//")
        output_location = self.manifest.get(MANIFEST_OUTPUT_LOCATION, "BLEND")
        
        # Pre-calculate scene usage for unique folder naming
        scene_usage_count = {}
        
        blend_name = os.path.splitext(os.path.basename(bpy.data.filepath))[0]

        for i, job in enumerate(self.jobs):
            self.current_job_index = i
            scene_name = job[JOB_SCENE_NAME]

            # Start every job from the saved file, so overrides and output
            # paths from an earlier job never leak into the next one (and
            # memory from the previous scene is released).
            if i > 0:
                self.reload_blend()
            
            if scene_name not in bpy.data.scenes:
                self.log_status(f"Scene {scene_name} not found", error=True)
                continue
                
            scene = bpy.data.scenes[scene_name]
            if getattr(bpy.context, 'window', None):
                bpy.context.window.scene = scene
            
            # Track scene usage for naming
            if scene_name not in scene_usage_count:
                scene_usage_count[scene_name] = 0
            scene_usage_count[scene_name] += 1
            
            # Update Job Status
            self.job_statuses[i] = 'RENDERING'
            self.job_timings[i]['start'] = time.time()
            self.log_status(f"Starting Job {i+1}: {scene_name}", etr="Calculating...")
            
            # Apply Overrides
            frame_start = scene.frame_start
            frame_end = scene.frame_end
            
            if job[JOB_OVERRIDE_FRAME_RANGE]:
                frame_start = job[JOB_FRAME_START]
                frame_end = job[JOB_FRAME_END]
                
            # Output Path Logic (shared with the UI, see paths.py)
            output_dir, output_pattern, output_mode = paths.resolve_job_output(
                self.manifest, job, scene,
                job_number=i + 1,
                duplicate=scene_usage_count[scene_name] > 1)
            self.logger.info(f"{scene_name}: output ({output_mode}) {output_pattern}")

            os.makedirs(output_dir, exist_ok=True)
            
            # Apply Render Settings Overrides
            if job.get(JOB_OVERRIDE_ENGINE):
                target_engine = job[JOB_RENDER_ENGINE]
                try:
                    current_engine = scene.render.engine
                    scene.render.engine = target_engine
                except (AttributeError, TypeError) as e:
                    error_msg = f"Error: Cannot set render engine to '{target_engine}': {e}. Using scene default '{current_engine}'"
                    self.logger.error(error_msg)
                    self.log_status(error_msg, error=str(e))
            
            # Camera Override (Universal)
            if job.get(JOB_OVERRIDE_CAMERA, False):
                camera_name = job.get(JOB_CAMERA)
                if camera_name and camera_name in bpy.data.objects:
                    camera_obj = bpy.data.objects[camera_name]
                    if camera_obj and camera_obj.type == 'CAMERA':
                        scene.camera = camera_obj
                    else:
                        self.logger.warning(f"Overridden camera '{camera_name}' is invalid or not a camera.")
                else:
                    self.logger.warning(f"Overridden camera '{camera_name}' not found.")
            
            # Frame Step (Universal)
            if job.get(JOB_OVERRIDE_FRAME_STEP, False):
                frame_step = job.get(JOB_FRAME_STEP, 1)
            else:
                frame_step = scene.frame_step
            
            # Transparent Background (Universal)
            if job.get(JOB_OVERRIDE_TRANSPARENT, False):
                scene.render.film_transparent = job[JOB_FILM_TRANSPARENT]
            
            # Compositor (Universal)
            if job.get(JOB_OVERRIDE_COMPOSITOR, False):
                scene.render.use_compositing = job[JOB_USE_COMPOSITOR]
                
            if job.get(JOB_OVERRIDE_VIEW_LAYER):
                vl_name = job[JOB_VIEW_LAYER]
                if vl_name and vl_name in scene.view_layers:
                    for vl in scene.view_layers:
                        vl.use = (vl.name == vl_name)
                elif vl_name:
                     available_layers = [vl.name for vl in scene.view_layers]
                     error_msg = f"Warning: View layer '{vl_name}' not found in scene '{scene.name}'. Available layers: {', '.join(available_layers)}"
                     self.logger.warning(error_msg)

            if job[JOB_OVERRIDE_RESOLUTION]:
                scene.render.resolution_percentage = job[JOB_RESOLUTION_SCALE]
                
            if job[JOB_OVERRIDE_FORMAT]:
                ok, actual, err = version_compat.set_image_format(scene, job[JOB_RENDER_FORMAT])
                if not ok:
                    self.logger.warning(f"{scene_name}: {err}")
                    # Not an error: the UI stops the whole queue on errors
                    self.log_status(f"{scene_name}: {err}")
                
            if job[JOB_OVERRIDE_SAMPLES]:
                if scene.render.engine == 'CYCLES':
                    scene.cycles.samples = job[JOB_SAMPLES]
                elif version_compat.is_eevee_engine(scene.render.engine):
                    version_compat.set_eevee_samples(scene, job[JOB_SAMPLES])
            
            # Cycles-Only Overrides
            if scene.render.engine == 'CYCLES':
                # Denoising (Risk #7: API Compatibility)
                if job.get(JOB_OVERRIDE_DENOISING, False):
                    try:
                        # Blender 3.0+
                        scene.cycles.use_denoising = job[JOB_USE_DENOISING]
                    except AttributeError:
                        try:
                            # Older versions might use different property or location
                            # For now, we log if it fails but don't crash
                            pass
                        except Exception as e:
                            self.logger.error(f"Failed to set denoising: {e}")
                
                # Device (Risk #8: API Complexity)
                if job.get(JOB_OVERRIDE_DEVICE, False):
                    target_device = job[JOB_DEVICE] # 'CPU' or 'GPU'
                    scene.cycles.device = target_device

                if scene.cycles.device == 'GPU' and self.gpu_backend is not None and not self.gpu_devices:
                    self.logger.warning(
                        f"{scene_name}: set to GPU but no GPU device is enabled in "
                        f"Preferences > System > Cycles Render Devices; rendering on CPU")
                else:
                    self.logger.info(f"{scene_name}: Cycles device {scene.cycles.device}")
                    
                    # If GPU is selected, we might need to ensure preferences are set correctly
                    # But changing system preferences from a background job is risky/complex.
                    # Setting scene.cycles.device is usually enough for the scene to *request* it.
                    # However, if no GPU is configured in preferences, it might fall back to CPU.
                    # We'll stick to setting the scene property as it's the safest per-job override.
                
                # Time Limit
                if job.get(JOB_OVERRIDE_TIME_LIMIT, False):
                    try:
                        scene.cycles.time_limit = job[JOB_TIME_LIMIT]
                    except AttributeError:
                        pass
                
                # Persistent Data
                if job.get(JOB_OVERRIDE_PERSISTENT_DATA, False):
                    try:
                        scene.render.use_persistent_data = job[JOB_USE_PERSISTENT_DATA]
                    except AttributeError:
                        pass

            # Render Loop
            if version_compat.scene_is_movie_output(scene):
                self.render_movie_job(i, scene, scene_name, output_dir, output_pattern,
                                      frame_start, frame_end, frame_step)
            else:
                current_frame = frame_start
                while current_frame <= frame_end:
                    # Check for Pause
                    self.check_pause()
                
                    # Set Frame
                    scene.frame_set(current_frame)
                
                    # Resolve this frame's file ('#' padding, extension and
                    # Blender 5 path templates) the same way Render Animation does
                    scene.render.filepath = output_pattern
                    full_path = scene.render.frame_path(frame=current_frame)

                    # Honour Output Properties > Overwrite: skip existing frames
                    if not scene.render.use_overwrite and os.path.exists(full_path):
                        self.logger.info(f"Skipping existing frame {current_frame}: {full_path}")
                        self.skipped_frames += 1
                        scene.frame_current = current_frame
                        self.on_render_post(scene, skipped=True)
                        current_frame += frame_step
                        continue

                    os.makedirs(os.path.dirname(full_path), exist_ok=True)
                    scene.render.filepath = full_path
                
                    # Render Frame
                    try:
                        self.log_status(f"Rendering {scene_name} (Frame {current_frame})", etr="Calculating...")
                        self.logger.info(f"Rendering frame {current_frame} to {full_path}")
                    
                        bpy.ops.render.render(write_still=True, scene=scene.name)
                    
                    except Exception as e:
                        msg = f"Error rendering {scene_name} frame {current_frame}: {str(e)}"
                        self.failed_frames += 1
                        self.logger.error(msg)
                        self.log_status(msg, error=str(e))
                        self.job_statuses[i] = 'FAILED'
                
                    current_frame += frame_step

            # Job Finished (keep FAILED if any frame failed)
            if self.job_statuses[i] != 'FAILED':
                self.job_statuses[i] = 'COMPLETED'
            self.job_timings[i]['end'] = time.time()
            
            # Renumber Output if enabled
            if (self.manifest.get(MANIFEST_RENUMBER_OUTPUT, False) and frame_step > 1
                    and output_mode != 'SCENE'
                    and not version_compat.scene_is_movie_output(scene)):
                try:
                    # Construct pattern based on scene name
                    # We assume standard naming used in render loop: f"{scene_name}_{current_frame:04d}"
                    pattern = os.path.basename(output_pattern).rstrip("#") + "*"
                    
                    renumber_output_sequence(
                        output_dir, 
                        pattern, 
                        frame_start, 
                        frame_end, 
                        frame_step
                    )
                except Exception as e:
                    self.logger.error(f"Renumbering failed: {e}")

        failed = self.job_statuses.count('FAILED')
        skipped = f" ({self.skipped_frames} existing frames skipped)" if self.skipped_frames else ""
        if failed:
            self.log_status(f"Finished with {failed} failed job(s){skipped}. See log for details.",
                            finished=True, error=f"{failed} job(s) failed")
        else:
            self.log_status(f"All Jobs Completed{skipped}", finished=True)
        self.logger.info("Background Render Complete")

    def render_movie_job(self, i, scene, scene_name, output_dir, output_pattern,
                         frame_start, frame_end, frame_step):
        """Render a job whose output is a video file (FFmpeg etc.).

        Video formats cannot be written one still at a time, so the whole range
        is rendered as a single animation into one file.
        """
        scene.frame_start = frame_start
        scene.frame_end = frame_end
        scene.frame_step = frame_step
        # Blender appends the frame range and container extension,
        # e.g. "Scene_0001-0250.mp4"
        scene.render.filepath = output_pattern.rstrip("#")
        scene.render.use_file_extension = True
        os.makedirs(output_dir, exist_ok=True)

        self.rendering_movie = True
        try:
            self.log_status(f"Rendering {scene_name} to video (frames {frame_start}-{frame_end})",
                            etr="Calculating...")
            self.logger.info(f"Rendering video {scene_name} frames {frame_start}-{frame_end} "
                             f"step {frame_step} to {output_dir}")
            bpy.ops.render.render(animation=True, scene=scene.name)
        except Exception as e:
            msg = f"Error rendering video for {scene_name}: {e}"
            self.logger.error(msg)
            self.log_status(msg, error=str(e))
            self.job_statuses[i] = 'FAILED'
        finally:
            self.rendering_movie = False

        # A video render that wrote nothing is a failure, not a success
        if self.job_statuses[i] != 'FAILED':
            prefix = os.path.basename(scene.render.filepath)
            try:
                written = [f for f in os.listdir(output_dir)
                           if f.startswith(prefix) and os.path.splitext(f)[1]
                           and os.path.getsize(os.path.join(output_dir, f)) > 0]
            except OSError:
                written = []
            if not written:
                msg = f"{scene_name}: video render produced no file in {output_dir}"
                self.logger.error(msg)
                self.log_status(msg, error=msg)
                self.job_statuses[i] = 'FAILED'

    def check_pause(self):
        """Check for pause signal file and block execution if found."""
        try:
            pause_file = os.path.join(os.path.dirname(self.status_path), PAUSE_SIGNAL_FILENAME)
            if os.path.exists(pause_file):
                self.log_status("Paused", etr="Paused")
                self.logger.info("Render Paused...")
                
                pause_start = time.time()
                while os.path.exists(pause_file):
                    time.sleep(1)
                
                pause_duration = time.time() - pause_start
                self.total_paused_duration += pause_duration
                
                self.logger.info(f"Render Resumed (Paused for {pause_duration:.1f}s)")
                self.log_status("Resuming...", etr="Calculating...")
        except OSError as e:
            if self.logger:
                self.logger.error(f"Pause Check Error: {e}")

def register():
    # Don't register handlers by default
    pass

def unregister():
    StateManager.unregister_handlers()
