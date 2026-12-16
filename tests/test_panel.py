"""
The panel, menus and job list, drawn through a recording layout.

UILayout can't be created without Blender's UI, so these tests draw into a
stand-in that records each call and checks that every property, operator and
menu the UI names really exists. That catches typos a real draw would hit.
"""

import bpy
import pytest

import rendercue
from rendercue import profiles, ui


@pytest.fixture
def addon(project):
    rendercue.register()
    yield bpy.context.window_manager.rendercue
    rendercue.unregister()


class Recorder:
    def __init__(self):
        self.calls = []

    # containers
    def row(self, **_):
        return self

    def column(self, **_):
        return self

    def box(self):
        return self

    def split(self, **_):
        return self

    def separator(self, **_):
        pass

    # widgets
    def label(self, text="", icon='NONE', **_):
        self.calls.append(("label", text))

    def prop(self, data, prop, **kw):
        assert prop in data.bl_rna.properties, f"{data} has no property '{prop}'"
        self.calls.append(("prop", prop, kw.get("text")))

    def prop_search(self, data, prop, search_data, search_prop, **_):
        assert prop in data.bl_rna.properties and search_prop in search_data.bl_rna.properties
        self.calls.append(("prop", prop, None))

    def operator(self, idname, text="", icon='NONE', **_):
        group, name = idname.split(".")
        getattr(getattr(bpy.ops, group), name).get_rna_type()  # raises if missing
        self.calls.append(("op", idname, text))

        class Props:
            pass
        return Props()

    def menu(self, idname, text="", **_):
        assert hasattr(bpy.types, idname), f"menu {idname} not registered"
        self.calls.append(("menu", idname, text))

    def template_list(self, list_type, *args, **_):
        assert hasattr(bpy.types, list_type)
        self.calls.append(("list", list_type))

    def progress(self, factor=0.0, text="", **_):
        self.calls.append(("progress", round(factor, 2), text))

    # helpers for asserts
    def texts(self):
        return [c[1] if c[0] == "label" else c[2] for c in self.calls
                if c[0] in ("label", "op", "progress", "menu")]

    def ops(self):
        return [c[1] for c in self.calls if c[0] == "op"]


def _draw_panel():
    class Panel:
        layout = Recorder()
    ui.RENDERCUE_PT_queue.draw(Panel, bpy.context)
    return Panel.layout


def _job(settings, scene, profile="Final"):
    job = settings.jobs.add()
    job.scene = scene
    profiles.apply(job, profile)
    return job


def test_panel_lives_in_output_properties(addon):
    assert ui.RENDERCUE_PT_queue.bl_context == "output"
    assert not hasattr(bpy.types, "VIEW3D_PT_render_cue")
    assert not hasattr(bpy.types, "RENDER_PT_render_cue_dashboard")


def test_empty_queue_shows_how_to_start(project, addon):
    layout = _draw_panel()
    assert "rendercue.add_job" in layout.ops() and "rendercue.populate_all" in layout.ops()
    assert any("Add a scene" in t for t in layout.texts())
    assert "rendercue.confirm_render" not in layout.ops()


def test_selected_job_shows_profile_shot_and_render(project, addon):
    job = _job(addon, project.scene("Shot010"), "Preview")
    job.override_samples = True
    project.save()
    layout = _draw_panel()
    texts = layout.texts()
    assert ("menu", "RENDERCUE_MT_profiles", "Preview (modified)") in layout.calls
    assert "rendercue.reset_profile" in layout.ops()
    assert any("25% size" in t for t in texts)
    props = [c[1] for c in layout.calls if c[0] == "prop"]
    for name in ("override_frame_range", "override_camera", "override_output", "samples"):
        assert name in props, name
    assert "override_engine" not in props  # "More" is collapsed
    assert ("op", "rendercue.confirm_render", "Render Queue") in layout.calls


def test_more_opens_when_a_setting_is_used(project, addon):
    job = _job(addon, project.scene("Shot"))
    job.override_engine = True
    props = [c[1] for c in _draw_panel().calls if c[0] == "prop"]
    assert "render_engine" in props and "override_transparent" in props


def test_camera_problem_is_shown_on_the_job(project, addon):
    _job(addon, project.scene("NoCam", camera=False))
    assert any("No active camera" in t for t in _draw_panel().texts())


def test_while_rendering_shows_progress_and_controls(project, addon):
    _job(addon, project.scene("Shot"))
    addon.is_rendering = True
    addon.current_job_index, addon.total_jobs_count = 0, 1
    addon.finished_frames_count, addon.total_frames_to_render = 5, 20
    addon.snapshot_label = "14:32"
    layout = _draw_panel()
    progress = [c for c in layout.calls if c[0] == "progress"][0]
    assert progress[1] == 0.25 and "file as of 14:32" in progress[2]
    assert "rendercue.pause_render" in layout.ops() and "rendercue.stop_render" in layout.ops()
    assert "rendercue.confirm_render" not in layout.ops()


def test_stopped_render_offers_resume_start_over_and_discard(project, addon):
    _job(addon, project.scene("Shot"))
    addon.resume_run_dir, addon.resume_label = "/run", "1 of 2 job(s) done, file as of 14:32"
    layout = _draw_panel()
    assert any(t.startswith("Stopped render: 1 of 2") for t in layout.texts())
    assert ("op", "rendercue.resume_render", "Resume") in layout.calls
    assert ("op", "rendercue.confirm_render", "Start Over With Your Changes") in layout.calls
    assert "rendercue.discard_resume" in layout.ops()


def test_job_list_row(project, addon):
    job = _job(addon, project.scene("Shot", frames=(1, 10)), "Preview")
    rec = Recorder()
    ui.RENDER_UL_render_cue_jobs.draw_item(None, bpy.context, rec, addon, job, 0, addon,
                                           "active_job_index", 0)
    assert "Shot" in rec.texts()
    assert "Preview  1-10 x2" in rec.texts()


def test_render_menu_entries(project, addon):
    class Menu:
        layout = Recorder()
    ui.draw_render_menu(Menu, bpy.context)
    assert Menu.layout.ops() == ["rendercue.add_job", "rendercue.confirm_render"]


def test_context_menus_draw(project, addon):
    _job(addon, project.scene("Shot"))
    for menu in (ui.RENDERCUE_MT_job_context_menu, ui.RENDERCUE_MT_presets_menu):
        class M:
            layout = Recorder()
        menu.draw(M, bpy.context)
        assert M.layout.ops()
