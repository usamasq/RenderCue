"""
RenderCue Checks - everything that is verified before a queue renders.

One function, check_queue(), returns a list of Issues. The confirm dialog,
the Validate operator and the job list all use it, so they cannot disagree.

    Issue.level: 'ERROR'   blocks rendering
                 'WARNING' rendering is allowed, the user should know
"""

from collections import namedtuple

import bpy

from . import jobs as job_specs
from . import paths
from . import profiles
from . import snapshot
from . import version_compat

Issue = namedtuple("Issue", "level job message")  # job: 1-based number or None

ERROR = 'ERROR'
WARNING = 'WARNING'


# --- Scene content --------------------------------------------------------------

def _compositor_tree(scene):
    """The scene's compositing node tree across Blender versions, or None."""
    effects = getattr(scene, "compositor_effects", None)  # Blender 5.3+
    if effects is not None:
        for effect in effects:
            if effect.enable_for_render and effect.node_group is not None:
                return effect.node_group
        return None
    if hasattr(scene, "compositing_node_group"):  # Blender 5.0 - 5.2
        return scene.compositing_node_group
    if getattr(scene, "use_nodes", False):  # Blender 4.x
        return scene.node_tree
    return None


def _sequencer_strips(scene):
    seq = scene.sequence_editor
    if not seq:
        return []
    for attr in ("strips_all", "sequences_all"):
        if hasattr(seq, attr):
            return list(getattr(seq, attr))
    return []


def scene_needs_camera(scene):
    """False when the scene's output does not come from its own 3D render.

    - Video Sequencer scenes with strips render the edit, not the 3D view.
    - A compositor without a Render Layers node composites other sources.
    """
    if scene.render.use_sequencer and _sequencer_strips(scene):
        return False
    tree = _compositor_tree(scene)
    if scene.render.use_compositing and tree is not None:
        if not any(node.type == 'R_LAYERS' for node in tree.nodes):
            return False
    return True


def _node_tree_has_simulation(tree, seen=None):
    seen = seen if seen is not None else set()
    if tree is None or tree.name in seen:
        return False
    seen.add(tree.name)
    for node in tree.nodes:
        if node.bl_idname == 'GeometryNodeSimulationOutput':
            return True
        if getattr(node, "node_tree", None) and _node_tree_has_simulation(node.node_tree, seen):
            return True
    return False


def unbaked_simulations(scene):
    """Names of simulations/caches in the scene that are not baked to disk."""
    found = []
    world = scene.rigidbody_world
    if world and world.point_cache and not world.point_cache.is_baked:
        found.append("Rigid Body World")
    for obj in scene.objects:
        for mod in obj.modifiers:
            cache = getattr(mod, "point_cache", None)
            if cache is not None and not cache.is_baked:
                found.append(f"{obj.name} ({mod.name})")
            elif mod.type == 'NODES' and _node_tree_has_simulation(mod.node_group):
                bakes = getattr(mod, "bakes", None)
                baked = bakes is not None and len(bakes) and all(
                    getattr(b, "bake_mode", None) == 'STILL' or getattr(b, "is_baked", False)
                    for b in bakes)
                if not baked:
                    found.append(f"{obj.name} ({mod.name}, simulation nodes)")
        for psys in getattr(obj, "particle_systems", []):
            if psys.point_cache and not psys.point_cache.is_baked:
                found.append(f"{obj.name} ({psys.name})")
    return found


# --- Queue checks -----------------------------------------------------------------

def check_queue(context):
    """All issues for the current queue, errors first."""
    settings = context.window_manager.rendercue
    issues = []

    # Unsaved changes are fine: the render uses a snapshot of the file as it
    # is now (snapshot.py). The file only needs a place on disk.
    if not bpy.data.filepath:
        issues.append(Issue(ERROR, None, "Save the file once, so RenderCue knows where your project is"))
    else:
        error = snapshot.folder_error(bpy.data.filepath) or snapshot.space_error(bpy.data.filepath)
        if error:
            issues.append(Issue(ERROR, None, error))

    enabled = [(i, j) for i, j in enumerate(settings.jobs) if getattr(j, "enabled", True)]
    if not enabled:
        issues.append(Issue(ERROR, None, "The queue is empty"))

    for i, job in enabled:
        issues.extend(check_job(context, job, i + 1))

    # Output folders and collisions (whole queue)
    if settings.output_location == 'CUSTOM' and not settings.global_output_path:
        issues.append(Issue(ERROR, None, "Custom output directory is empty"))
    checked = set()
    for job, out_dir, _mode in paths.job_output_dirs(settings):
        if out_dir in checked:
            continue
        checked.add(out_dir)
        errs, warns = paths.check_output_dir(out_dir)
        issues += [Issue(ERROR, None, f"{job.scene.name}: {e}") for e in errs]
        issues += [Issue(WARNING, None, f"{job.scene.name}: {w}") for w in warns]
    issues += [Issue(ERROR, None, msg) for msg in paths.find_output_collisions(settings)]

    issues.sort(key=lambda x: (x.level != ERROR, x.job or 0))
    return issues


def check_job(context, job, number):
    """Issues for one job."""
    out = []
    scene = job.scene
    if scene is None:
        return [Issue(ERROR, number, "No scene assigned (was it deleted?)")]
    label = scene.name

    # Camera: only when the scene renders its own 3D view
    if job.override_camera:
        if not job.camera:
            out.append(Issue(ERROR, number, f"{label}: Camera override has no camera selected"))
        elif job.camera.name not in scene.objects:
            out.append(Issue(ERROR, number, f"{label}: Camera '{job.camera.name}' is not in this scene"))
    elif scene.camera is None and scene_needs_camera(scene):
        out.append(Issue(ERROR, number, f"{label}: No active camera"))

    name = profiles.job_profile_name(job)
    if profiles.get(name) is None:
        return out + [Issue(ERROR, number, f"{label}: Profile '{name}' no longer exists. "
                                           f"Choose another profile")]

    start, end, step = job_specs.frame_range(job)
    if end < start:
        out.append(Issue(ERROR, number, f"{label}: Frame range {start}-{end} is empty"))

    if job.override_engine:
        from .properties import get_available_renderers
        if job.render_engine not in {e[0] for e in get_available_renderers(None, context)}:
            out.append(Issue(ERROR, number, f"{label}: Render engine '{job.render_engine}' is not available"))

    if job.override_view_layer and job.view_layer and job.view_layer not in scene.view_layers:
        out.append(Issue(ERROR, number, f"{label}: View layer '{job.view_layer}' not found"))

    # Simulations evaluate frame by frame from their start: results differ
    # when rendering starts later or skips frames without a bake.
    if start > scene.frame_start or step > 1:
        sims = unbaked_simulations(scene)
        if sims:
            why = f"starts at frame {start}" if start > scene.frame_start else f"uses frame step {step}"
            out.append(Issue(WARNING, number,
                             f"{label}: {why} but has unbaked simulations ({', '.join(sims[:3])}"
                             f"{'…' if len(sims) > 3 else ''}). Bake them for correct results"))

    for note in _render_notes(context, job, label):
        out.append(Issue(WARNING, number, note))

    if job.override_resolution:
        x = int(scene.render.resolution_x * job.resolution_scale / 100)
        y = int(scene.render.resolution_y * job.resolution_scale / 100)
        if x > 8192 or y > 8192:
            out.append(Issue(WARNING, number, f"{label}: Resolution {x}x{y} exceeds 8K"))
    return out


def _render_notes(context, job, label):
    """Video output and GPU expectations."""
    notes = []
    scene = job.scene
    fmt = job.render_format if job.override_format else version_compat.get_image_format(scene)
    if version_compat.is_movie_format(fmt):
        notes.append(f"{label}: renders one video file using the scene's Output > Encoding settings")
    if job_specs.effective_engine(job) == 'CYCLES':
        try:
            device = job.device if job.override_device else scene.cycles.device
            backend = context.preferences.addons['cycles'].preferences.compute_device_type
        except (AttributeError, KeyError):
            device, backend = None, None
        if device == 'GPU' and backend == 'NONE':
            notes.append(f"{label}: set to GPU, but no GPU backend is selected in "
                         f"Preferences > System; it will render on CPU")
        elif device == 'CPU' and backend not in (None, 'NONE'):
            notes.append(f"{label}: Cycles device is CPU although a {backend} GPU is available")
    return notes


def split(issues):
    """(warnings, errors) as message lists, for the existing UI."""
    warnings = [i.message for i in issues if i.level == WARNING]
    errors = [i.message for i in issues if i.level == ERROR]
    return warnings, errors
