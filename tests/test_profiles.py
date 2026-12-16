"""
Render profiles: Preview / Draft / Final and the user's own, applied per job.
"""

import os

import bpy
import pytest

from conftest import run_queue
import rendercue
from rendercue import checks, jobs, profiles, runner, storage


@pytest.fixture
def addon(project):
    rendercue.register()
    yield bpy.context.window_manager.rendercue
    rendercue.unregister()


def _job(settings, scene, profile=None):
    job = settings.jobs.add()
    job.scene = scene
    if profile:
        profiles.apply(job, profile)
    return job


def _overrides(spec):
    return {o.get("path") or o.get("op"): o["value"] for o in spec["overrides"]}


def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def test_builtin_profiles():
    assert [p["name"] for p in profiles.all_profiles()] == ["Preview", "Draft", "Final"]
    assert profiles.folder_for("Final") == "" and profiles.folder_for("Preview") == "preview"
    assert profiles.describe(profiles.get("Final")) == "The scene's own settings"
    assert "25% size" in profiles.describe(profiles.get("Preview"))


def test_new_jobs_use_final_and_change_nothing(project, addon):
    _job(addon, project.scene("Shot", output="//out/shot_"))
    project.save()
    spec = jobs.build_job_specs(bpy.context)[0]
    assert spec["profile"] == "Final" and spec["overrides"] == []
    assert spec["output_dir"].endswith(os.sep + "out")


def test_preview_profile_settings_and_folder(project, addon):
    _job(addon, project.scene("Shot", output="//out/shot_", frames=(1, 10)), "Preview")
    project.save()
    spec = jobs.build_job_specs(bpy.context)[0]
    ov = _overrides(spec)
    assert ov["render.resolution_percentage"] == 25
    assert ov["samples"] == 16
    assert ov["cycles.use_denoising"] is True
    assert ov["render.use_simplify"] is True
    assert ov["render.use_motion_blur"] is False
    assert spec["frame_step"] == 2
    assert spec["output_dir"].endswith(os.path.join("out", "preview"))
    assert os.path.join("preview", "shot_") in spec["output_pattern"]


def test_preview_of_a_video_keeps_every_frame(project, addon):
    """A frame step would make the video play too fast."""
    scene = project.scene("Edit", output="//video/edit_")
    project.video(scene)
    _job(addon, scene, "Preview")
    project.save()
    assert jobs.build_job_specs(bpy.context)[0]["frame_step"] == 1


def test_samples_left_out_for_workbench(project, addon):
    _job(addon, project.scene("Shot", engine='BLENDER_WORKBENCH'), "Draft")
    project.save()
    ov = _overrides(jobs.build_job_specs(bpy.context)[0])
    assert "samples" not in ov and "cycles.use_denoising" not in ov
    assert ov["render.resolution_percentage"] == 50


def test_job_edits_start_from_the_profile_and_reset(project, addon):
    job = _job(addon, project.scene("Shot"), "Preview")
    assert profiles.label(job) == "Preview"
    job.override_samples = True
    assert job.samples == 16  # starts from the profile, not the scene
    job.samples = 99
    assert profiles.label(job) == "Preview (modified)"
    project.save()
    assert _overrides(jobs.build_job_specs(bpy.context)[0])["samples"] == 99
    bpy.ops.rendercue.reset_profile()
    assert profiles.label(job) == "Preview" and not job.override_samples


def test_choosing_a_profile_clears_edits_and_can_apply_to_all(project, addon):
    a = _job(addon, project.scene("A"), "Preview")
    b = _job(addon, project.scene("B"))
    a.override_resolution = True
    addon.active_job_index = 0
    bpy.ops.rendercue.set_profile(name="Draft")
    assert a.profile == "Draft" and not a.override_resolution and b.profile == "Final"
    bpy.ops.rendercue.set_profile(name="Draft", all_jobs=True)
    assert b.profile == "Draft"


def test_user_profiles_save_use_and_remove(project, addon):
    a = _job(addon, project.scene("A"), "Draft")
    b = _job(addon, project.scene("B"))
    a.override_samples = True
    a.samples = 200
    addon.active_job_index = 0
    assert bpy.ops.rendercue.add_profile(name="Client Review") == {'FINISHED'}
    saved = profiles.get("Client Review")
    assert saved["samples"] == 200 and saved["resolution_percentage"] == 50
    assert a.profile == "Client Review" and not profiles.is_modified(a)
    assert profiles.folder_for("Client Review") == "client_review"
    b.profile = "Client Review"

    with pytest.raises(ValueError):
        profiles.save_user({"name": "Final"})
    with pytest.raises(ValueError):
        profiles.remove_user("Preview")

    assert bpy.ops.rendercue.remove_profile() == {'FINISHED'}
    assert profiles.get("Client Review") is None
    assert a.profile == "Final" and b.profile == "Final"


def test_missing_profile_is_an_error(project, addon):
    job = _job(addon, project.scene("A"))
    job.profile = "Gone"
    project.save()
    errors = [i.message for i in checks.check_queue(bpy.context) if i.level == checks.ERROR]
    assert any("Profile 'Gone' no longer exists" in e for e in errors), errors
    assert profiles.label(job) == "Gone (missing)"


def test_profile_is_saved_with_the_queue(project, addon):
    _job(addon, project.scene("A"), "Preview")
    project.save()
    storage.save_to_blend(bpy.context)
    addon.jobs.clear()
    assert storage.load_from_blend(bpy.context) == 1
    assert addon.jobs[0].profile == "Preview"


def test_queues_from_before_profiles_use_final(project, addon):
    _job(addon, project.scene("A"))
    data = storage.queue_to_dict(bpy.context)
    for job in data["jobs"]:
        job.pop("profile", None)
    addon.jobs.clear()
    storage.queue_from_dict(bpy.context, data)
    assert addon.jobs[0].profile == "Final"


def test_preview_and_final_of_one_scene_render_side_by_side(project, addon):
    scene = project.scene("Shot", output="//out/shot_", frames=(1, 3))
    _job(addon, scene, "Preview")
    _job(addon, scene, "Final")
    profiles.save_user({"name": "Stamped", "resolution_percentage": 50, "burn_in": True})
    _job(addon, scene, "Stamped")
    project.save()
    assert not [i for i in checks.check_queue(bpy.context) if i.level == checks.ERROR]

    specs = jobs.build_job_specs(bpy.context)
    results = run_queue(project, specs)
    assert [j["state"] for j in results] == [runner.DONE] * 3, [j["reason"] for j in results]
    preview = os.path.dirname(specs[0]["output_pattern"].replace("//", project.root + os.sep, 1))
    preview_files = sorted(os.listdir(specs[0]["output_dir"]))
    assert preview_files == ["shot_0001.png", "shot_0003.png"]  # every 2nd frame
    assert _png_size(os.path.join(specs[0]["output_dir"], preview_files[0])) == (4, 4)
    final_files = sorted(os.listdir(specs[1]["output_dir"]))
    assert final_files == ["shot_0001.png", "shot_0002.png", "shot_0003.png"]
    assert _png_size(os.path.join(specs[1]["output_dir"], final_files[0])) == (16, 16)
    assert specs[2]["output_dir"].endswith("stamped")
    assert len(os.listdir(specs[2]["output_dir"])) == 3


class _Layout:
    """Records draw calls (UILayout can't be created outside a real UI)."""

    def __init__(self):
        self.items = []

    def __getattr__(self, name):  # alert, enabled, scale_y, ... are just stored
        raise AttributeError(name)

    def box(self):
        return self

    def row(self, **_):
        return self

    def separator(self):
        self.items.append(("sep",))

    def label(self, text="", icon='NONE', **_):
        self.items.append(("label", text))

    def menu(self, idname, text=""):
        self.items.append(("menu", idname, text))

    def operator(self, idname, text="", icon='NONE'):
        class Props:
            pass
        props = Props()
        self.items.append(("op", idname, text, props))
        return props


def test_profile_row_and_menu_draw(project, addon):
    from rendercue import ui
    a = _job(addon, project.scene("A"), "Preview")
    _job(addon, project.scene("B"))
    a.override_samples = True
    layout = _Layout()
    ui.draw_profile_row(layout, a)
    kinds = [(i[0], i[1]) for i in layout.items]
    assert ("menu", "RENDERCUE_MT_profiles") in kinds
    assert ("menu", "RENDERCUE_MT_profiles", "Preview (modified)") in [i[:3] for i in layout.items]
    ops = [i[1] for i in layout.items if i[0] == "op"]
    assert ops == ["rendercue.reset_profile", "rendercue.add_profile", "rendercue.remove_profile"]
    assert any("25% size" in i[1] and "preview/" in i[1] for i in layout.items if i[0] == "label")

    profiles.save_user({"name": "Mine", "samples": 8})

    class Menu:
        layout = _Layout()
    addon.active_job_index = 0
    ui.RENDERCUE_MT_profiles.draw(Menu, bpy.context)
    texts = [i[2] for i in Menu.layout.items if i[0] == "op"]
    assert texts == ["Preview", "Draft", "Final", "Mine", "Use Preview for All Jobs"]
    assert Menu.layout.items[-1][3].all_jobs is True


def test_confirm_dialog_shows_what_the_profile_renders(project, addon):
    from rendercue import ui_helpers
    job = _job(addon, project.scene("Shot", frames=(1, 10)), "Preview")
    details = ui_helpers.get_job_confirmation_details(job)
    assert details["profile_display"] == "Preview"
    assert details["resolution_display"].endswith("4x4 (25%)")
    assert details["frames_display"] == "5 frames (step 2)"
