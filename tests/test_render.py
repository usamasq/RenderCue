"""
End-to-end: .blend + job specs -> runner -> worker (separate process) -> files.

Each test pins down a behaviour users depend on, most of them bugs that
reached users before (see docs/PLAN.md, section 1).
"""

import os
import sys

import bpy

from conftest import run_queue, spec
from rendercue import runner


def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def test_images_follow_scene_output_path_with_padding_and_templates(project):
    """Scene Output mode renders where Output Properties says (# and templates)."""
    pattern = "//renders/{scene_name}/beauty_####_v2" if bpy.app.version >= (5, 0, 0) \
        else "//renders/Shot010/beauty_####_v2"
    project.scene("Shot010", output=pattern)
    project.save()
    jobs = run_queue(project, [spec(project, "Shot010")])
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    assert project.files("renders", "Shot010") == [
        "beauty_0001_v2.png", "beauty_0002_v2.png", "beauty_0003_v2.png"]
    assert jobs[0]["frames_done"] == 3


def test_default_tmp_output_falls_back_next_to_blend(project):
    project.scene("Shot", output="/tmp/")
    project.save()
    jobs = run_queue(project, [spec(project, "Shot")])
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    assert project.files("project_RenderCue", "Shot") == [
        "Shot_0001.png", "Shot_0002.png", "Shot_0003.png"]


def test_video_output_is_one_file(project):
    """Regression: FFmpeg jobs failed on every frame but were marked Completed."""
    scene = project.scene("Edit", output="//video/edit_")
    project.video(scene)
    project.save()
    jobs = run_queue(project, [spec(project, "Edit")])
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    files = project.files("video")
    assert len(files) == 1 and files[0].startswith("edit_0001-0003"), files


def test_format_override_to_video(project):
    """Regression: on Blender 5 the FFmpeg override silently fell back to PNG."""
    project.scene("Shot", output="//out/shot_")
    project.save()
    s = spec(project, "Shot", overrides=[{"op": "file_format", "value": "FFMPEG"}])
    jobs = run_queue(project, [s])
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    files = project.files("out")
    assert len(files) == 1 and not files[0].endswith(".png"), files


def test_existing_frames_are_skipped_when_overwrite_is_off(project):
    scene = project.scene("Shot", output="//seq/f_####")
    scene.render.use_overwrite = False
    project.save()
    os.makedirs(os.path.join(project.root, "seq"))
    existing = os.path.join(project.root, "seq", "f_0002.png")
    with open(existing, "wb") as f:
        f.write(b"keep")
    jobs = run_queue(project, [spec(project, "Shot")])
    assert jobs[0]["state"] == runner.DONE_WITH_SKIPS, jobs[0]["reason"]
    assert jobs[0]["frames_done"] == 2 and jobs[0]["frames_skipped"] == 1
    with open(existing, "rb") as f:
        assert f.read() == b"keep"


def test_failed_job_does_not_stop_the_queue(project):
    """Regression: one failure cancelled the whole (overnight) queue."""
    project.scene("A", output="//a/a_####")
    project.scene("B", output="//b/b_####")
    project.save()
    bad = spec(project, "A", idx=1, overrides=[{"op": "camera", "value": "NoSuchCamera"}])
    good = spec(project, "B", idx=2)
    jobs = run_queue(project, [bad, good])
    assert jobs[0]["state"] == runner.FAILED
    assert "NoSuchCamera" in jobs[0]["reason"]
    assert jobs[1]["state"] == runner.DONE, jobs[1]["reason"]
    assert len(project.files("b")) == 3


def test_missing_scene_fails_with_reason(project):
    project.scene("A", output="//a/a_####")
    project.save()
    s = spec(project, "A")
    s["scene"] = "Gone"
    jobs = run_queue(project, [s])
    assert jobs[0]["state"] == runner.FAILED
    assert "Gone" in jobs[0]["reason"]


def test_overrides_apply_and_do_not_leak_between_jobs(project):
    """Regression: a job's overrides carried over into the next job of the same scene."""
    project.scene("Shot", output="//r/s_####", frames=(1, 1))
    project.save()
    half = spec(project, "Shot", idx=1, overrides=[
        {"path": "render.resolution_percentage", "value": 50},
        {"op": "samples", "value": 2}])
    full = spec(project, "Shot", idx=2, duplicate=True)
    jobs = run_queue(project, [half, full])
    assert [j["state"] for j in jobs] == [runner.DONE, runner.DONE], [j["reason"] for j in jobs]
    assert _png_size(os.path.join(project.root, "r", "s_0001.png")) == (8, 8)
    assert _png_size(os.path.join(project.root, "r", "Job2", "s_0001.png")) == (16, 16)


def test_bad_override_fails_loudly(project):
    project.scene("Shot", output="//r/s_####", frames=(1, 1))
    project.save()
    s = spec(project, "Shot", overrides=[{"path": "render.no_such_setting", "value": 1}])
    jobs = run_queue(project, [s])
    assert jobs[0]["state"] == runner.FAILED
    assert "no_such_setting" in jobs[0]["reason"]


def test_sequencer_scene_without_camera_renders(project):
    """An edit scene (VSE strips, no camera) is a valid job."""
    shot = project.scene("Shot", frames=(1, 2))
    edit = project.scene("Edit", output="//edit/e_####", frames=(1, 2), camera=False)
    seq = edit.sequence_editor_create()
    strips = seq.strips if hasattr(seq, "strips") else seq.sequences
    strips.new_scene("shot", shot, 1, 1)
    project.save()
    jobs = run_queue(project, [spec(project, "Edit")])
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    assert project.files("edit") == ["e_0001.png", "e_0002.png"]


def test_crashed_worker_is_reported(project):
    project.scene("Shot", output="//r/s_####", frames=(1, 1))
    project.save()

    def crash(blend, job, status):
        return [sys.executable, "-c", "import sys; print('Error: simulated crash'); sys.exit(3)"]

    jobs = run_queue(project, [spec(project, "Shot")], command=crash)
    assert jobs[0]["state"] == runner.FAILED
    assert "code 3" in jobs[0]["reason"] and "simulated crash" in jobs[0]["reason"]
