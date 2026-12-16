"""
Add-on level tests: the queue in the UI -> specs, checks, storage, paths.

The add-on is registered inside the test process (bpy module); rendering
still goes through the real runner and worker processes.
"""

import json
import os

import bpy
import pytest

from conftest import run_queue
import rendercue
from rendercue import checks, jobs, paths, runner, storage


@pytest.fixture
def addon(project):
    rendercue.register()
    yield bpy.context.window_manager.rendercue
    rendercue.unregister()


def _add(settings, scene, **props):
    job = settings.jobs.add()
    job.scene = scene
    for key, value in props.items():
        setattr(job, key, value)
    return job


def _errors(context):
    return [i.message for i in checks.check_queue(context) if i.level == checks.ERROR]


# --- Specs: UI queue -> worker contract ------------------------------------------------

def test_specs_from_ui_queue_render_end_to_end(project, addon):
    a = project.scene("A", output="//out/a_####", frames=(1, 2))
    b = project.scene("B", frames=(1, 2))          # default /tmp/ -> next to blend
    project.save()
    _add(addon, a, override_resolution=True, resolution_scale=50)
    _add(addon, b, enabled=False)                   # disabled jobs are not rendered
    specs = jobs.build_job_specs(bpy.context)
    assert [s["scene"] for s in specs] == ["A"]
    assert {"path": "render.resolution_percentage", "value": 50} in specs[0]["overrides"]
    results = run_queue(project, specs)
    assert results[0]["state"] == runner.DONE, results[0]["reason"]
    assert project.files("out") == ["a_0001.png", "a_0002.png"]


def test_engine_override_comes_first(project, addon):
    scene = project.scene("A", output="//o/a_####", engine='BLENDER_WORKBENCH')
    project.save()
    _add(addon, scene, override_samples=True, samples=7,
         override_engine=True, render_engine='CYCLES', override_denoising=True, use_denoising=False)
    ops = jobs.build_job_specs(bpy.context)[0]["overrides"]
    assert ops[0] == {"path": "render.engine", "value": "CYCLES"}
    assert {"op": "samples", "value": 7} in ops
    assert {"path": "cycles.use_denoising", "value": False} in ops


# --- Checks ---------------------------------------------------------------------------

def test_camera_required_only_for_3d_scenes(project, addon):
    shot = project.scene("Shot")
    edit = project.scene("Edit", camera=False)
    seq = edit.sequence_editor_create()
    (seq.strips if hasattr(seq, "strips") else seq.sequences).new_scene("s", shot, 1, 1)
    nocam = project.scene("NoCam", camera=False)
    project.save()
    assert checks.scene_needs_camera(edit) is False
    assert checks.scene_needs_camera(nocam) is True
    _add(addon, edit)
    _add(addon, nocam)
    errors = _errors(bpy.context)
    assert any("NoCam" in e and "camera" in e for e in errors)
    assert not any("Edit" in e for e in errors)


def test_camera_override_satisfies_camera_check(project, addon):
    """Regression: a camera-less scene with a Camera override was rejected."""
    scene = project.scene("NoCam", camera=False)
    scene.collection.objects.link(project.camera)
    project.save()
    _add(addon, scene, override_camera=True, camera=project.camera)
    assert not any("camera" in e.lower() for e in _errors(bpy.context))


def test_output_collision_is_an_error(project, addon):
    a = project.scene("A", output="//shared/f_####")
    b = project.scene("B", output="//shared/f_####")
    project.save()
    _add(addon, a)
    _add(addon, b)
    assert any("both write to" in e for e in _errors(bpy.context))


def test_unbaked_simulation_warns_when_starting_mid_range(project, addon):
    scene = project.scene("Sim", frames=(1, 50))
    mesh = bpy.data.objects.new("Cloth", bpy.data.meshes.new("m"))
    scene.collection.objects.link(mesh)
    mesh.modifiers.new("Cloth", 'CLOTH')
    project.save()
    _add(addon, scene)
    assert not [i for i in checks.check_queue(bpy.context) if "simulation" in i.message]
    _add(addon, scene, override_frame_range=True, frame_start=20, frame_end=30)
    warnings = [i for i in checks.check_queue(bpy.context) if "simulation" in i.message]
    assert warnings and warnings[0].level == checks.WARNING and "Cloth" in warnings[0].message


def test_unsaved_file_is_an_error(project, addon):
    _add(addon, project.scene("A"))
    assert any("Save" in e for e in _errors(bpy.context))


# --- Storage ---------------------------------------------------------------------------

def test_queue_round_trip_through_blend(project, addon):
    a = project.scene("A", frames=(1, 100))
    project.save()
    _add(addon, a, override_frame_range=True, frame_start=10, frame_end=20,
         override_camera=True, camera=project.camera, enabled=False)
    addon.output_location = 'CUSTOM'
    addon.global_output_path = "//custom/"
    storage.save_to_blend(bpy.context)
    addon.jobs.clear()
    addon.output_location = 'SCENE'
    assert storage.load_from_blend(bpy.context) == 1
    job = addon.jobs[0]
    assert (job.scene, job.frame_start, job.frame_end) == (a, 10, 20)
    assert job.override_frame_range and job.camera == project.camera and not job.enabled
    assert addon.output_location == 'CUSTOM' and addon.global_output_path == "//custom/"


def test_empty_queue_removes_stored_copy(project, addon):
    _add(addon, project.scene("A"))
    storage.save_to_blend(bpy.context)
    addon.jobs.clear()
    storage.save_to_blend(bpy.context)
    assert not storage.has_saved_queue()


def test_reads_rendercue_1x_queue_files(project, addon, workdir):
    project.scene("Shot", frames=(1, 100))
    v1 = {"global_output_path": "//old/", "output_location": "BLEND",
          "jobs": [{"scene_name": "Shot", "override_frame_range": True,
                    "frame_start": 5, "frame_end": 9, "override_samples": True, "samples": 32}]}
    path = os.path.join(workdir, "v1.json")
    with open(path, "w") as f:
        json.dump(v1, f)
    assert storage.load_from_file(bpy.context, path) == 1
    job = addon.jobs[0]
    assert job.scene.name == "Shot" and (job.frame_start, job.frame_end) == (5, 9)
    assert job.override_samples and job.samples == 32 and job.enabled


def test_rejects_queue_from_newer_version(project, addon, workdir):
    path = os.path.join(workdir, "future.json")
    with open(path, "w") as f:
        json.dump({"schema": 99, "jobs": []}, f)
    with pytest.raises(ValueError):
        storage.load_from_file(bpy.context, path)


# --- Paths -----------------------------------------------------------------------------

def test_scene_names_are_safe_folder_names(project, addon):
    scene = project.scene("Odd/Name:1")
    project.save()
    _add(addon, scene)
    out_dir = paths.job_output_dirs(addon)[0][1]
    assert out_dir.endswith(os.path.join("project_RenderCue", "Odd_Name_1"))


def test_blend_folder_and_tmp_outputs_are_treated_as_unset(project):
    project.save()
    for value in ("//", "/tmp/", ""):
        scene = project.scene(f"S{len(value)}", output=value)
        assert not paths.scene_output_usable(scene), value
    assert paths.scene_output_usable(project.scene("Good", output="//renders/x_####"))
    assert not paths.is_temp_dir(os.path.join(project.root, "temp"))  # user folder named temp


def test_unsaved_changes_are_not_an_issue(project, addon):
    """The render uses a snapshot of the file in memory, so no save is needed."""
    _add(addon, project.scene("A"))
    project.save()
    bpy.context.scene.render.resolution_percentage = 50
    messages = [i.message for i in checks.check_queue(bpy.context)]
    assert not any("unsaved" in m.lower() or "save" in m.lower() for m in messages), messages


def test_panel_icons_exist(project, addon):
    """Icons used by the panel exist in this Blender version."""
    import re
    known = set(bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items.keys())
    src = ""
    for name in ("ui.py", "operators.py"):
        with open(os.path.join(os.path.dirname(rendercue.__file__), name)) as f:
            src += f.read()
    used = set(re.findall(r"icon\w*\s*=\s*'([A-Z][A-Z0-9_]+)'", src))
    used.update(re.findall(r"icon\w*\s*=.*\belse '([A-Z][A-Z0-9_]+)'", src))
    for table in re.findall(r"icons? = \{[^}]*\}|_ICONS = \{[^}]*\}", src):
        used.update(re.findall(r":\s*'([A-Z][A-Z0-9_]+)'", table))
    assert len(used) > 20
    missing = sorted(i for i in used if i not in known)
    assert not missing, missing


# --- Status bar ------------------------------------------------------------------------

class _FakeLayout:
    """Records what a draw function puts in the layout (UILayout can't be made here)."""

    def __init__(self):
        self.items = []

    def row(self, **_):
        return self

    def label(self, text="", icon='NONE'):
        self.items.append(("label", text, icon))

    def operator(self, idname, text="", icon='NONE'):
        self.items.append(("op", idname, text))


def _draw_status_bar():
    from rendercue import ui

    class Header:
        layout = _FakeLayout()
    ui.draw_status_bar(Header, bpy.context)
    return Header.layout.items


def test_status_bar_while_rendering_shows_progress_file_and_controls(project, addon):
    addon.is_rendering = True
    addon.current_job_index, addon.total_jobs_count = 1, 5
    addon.finished_frames_count, addon.total_frames_to_render = 25, 100
    addon.etr, addon.snapshot_label = "14m 0s", "14:32"
    items = _draw_status_bar()
    text = items[0][1]
    assert "Job 2/5" in text and "25%" in text and "14m 0s left" in text and "file as of 14:32" in text
    ops = [i[1] for i in items if i[0] == "op"]
    assert ops == ["rendercue.pause_render", "rendercue.stop_render"]

    addon.pause_requested = True
    items = _draw_status_bar()
    assert "pausing after the current frame" in items[0][1]
    assert [i[1] for i in items if i[0] == "op"] == ["rendercue.stop_render"]
    addon.current_job_is_video = True
    assert "pausing after this video" in _draw_status_bar()[0][1]


def test_status_bar_reminds_of_a_paused_render(project, addon):
    addon.resume_run_dir, addon.resume_paused = "/some/run", True
    addon.resume_label = "2 of 5 job(s) done, file as of 14:32"
    items = _draw_status_bar()
    assert items[0][1].startswith("RenderCue paused: 2 of 5")
    assert ("op", "rendercue.resume_render", "Resume") in items
    # A stopped (not paused) render is offered in the panel only
    addon.resume_paused = False
    assert _draw_status_bar() == []


def test_pause_button_requests_a_pause_once(project, addon, workdir):
    from rendercue import render
    s = {"id": "job-01", "scene": "A", "frame_start": 1, "frame_end": 10}
    run = runner.QueueRun("x.blend", [s], os.path.join(workdir, "run"),
                          runner.python_module_command())
    run.jobs[0]["state"] = runner.RUNNING  # as if its worker were rendering
    run.current = 0
    os.makedirs(run.run_dir)
    render._active_run = run
    try:
        assert bpy.ops.rendercue.pause_render.poll()
        assert bpy.ops.rendercue.pause_render() == {'FINISHED'}
        assert run.pause_requested and addon.pause_requested
        assert os.path.exists(os.path.join(run.run_dir, runner.PAUSE_FILE))
        assert not bpy.ops.rendercue.pause_render.poll()  # already pausing
    finally:
        render._active_run = None
    assert not bpy.ops.rendercue.pause_render.poll()  # nothing rendering


def test_engine_list_matches_this_blender(project, addon):
    """The Engine override offers only ids this Blender accepts, and Eevee is
    recognised under its 4.5 ('BLENDER_EEVEE_NEXT') and 5.x ('BLENDER_EEVEE') ids."""
    from rendercue import version_compat
    scene = bpy.context.scene
    ids = [i[0] for i in version_compat.get_available_engines()]
    assert ids[0] == 'CYCLES' and 'BLENDER_WORKBENCH' in ids
    eevee = [i for i in ids if version_compat.is_eevee_engine(i)]
    assert len(eevee) == 1
    for ident in ids:
        scene.render.engine = ident
        assert scene.render.engine == ident
    scene.render.engine = eevee[0]
    scene.eevee.taa_render_samples = 23
    job = _add(addon, scene)
    job.override_samples = True
    assert job.samples == 23
