"""
Snapshot and resume: a run renders the file as it was when Render was
pressed, and a stopped run continues with that same file.
"""

import json
import os
import time

import bpy

from conftest import spec
from rendercue import runner, snapshot


def _png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def _cmd():
    return runner.python_module_command()


def test_snapshot_is_hidden_next_to_the_blend_and_leaves_the_file_alone(project):
    project.scene("Shot")
    project.save()
    bpy.context.scene.render.resolution_x = 8  # unsaved change
    snap = snapshot.create(project.blend)
    assert os.path.dirname(snap) == os.path.dirname(project.blend)
    assert os.path.basename(snap) == ".project.rendercue.blend"
    assert os.path.isfile(snap)
    assert bpy.data.filepath == project.blend  # still working on the user's file
    snapshot.remove(snap)
    assert not os.path.exists(snap)


def test_remove_never_deletes_other_files(project):
    project.save()
    snapshot.remove(project.blend)
    assert os.path.isfile(project.blend)


def test_render_uses_unsaved_changes_and_ignores_later_edits(project):
    scene = project.scene("Shot", output="//out/shot_", frames=(1, 2))
    project.save()
    scene.render.resolution_x = 8  # not saved: still rendered
    snap = snapshot.create(project.blend)
    s = spec(project, "Shot")
    scene.render.resolution_x = 4  # made after Render: must not be rendered
    project.save()

    run = runner.QueueRun(snap, [s], os.path.join(project.root, "_run"), _cmd(),
                          source=project.blend, snapshot_time=time.time())
    jobs = run.run_blocking(timeout=600)
    assert jobs[0]["state"] == runner.DONE, jobs[0]["reason"]
    files = project.files("out")
    assert files == ["shot_0001.png", "shot_0002.png"]
    assert {_png_size(os.path.join(project.root, "out", f)) for f in files} == {(8, 16)}


def test_stopped_run_resumes_with_the_same_file(project):
    """Stop partway, edit and save the file, Resume: the rest matches the start."""
    scene = project.scene("Shot", output="//seq/f_####", frames=(1, 60))
    project.save()
    snap = snapshot.create(project.blend)
    runs = os.path.join(project.root, "runs")
    run_dir = os.path.join(runs, "r1")
    run = runner.QueueRun(snap, [spec(project, "Shot")], run_dir, _cmd(),
                          source=project.blend, snapshot_time=time.time())
    run.start()
    deadline = time.time() + 300
    while run.poll() and run.jobs[0]["frames_done"] < 3 and time.time() < deadline:
        time.sleep(0.05)
    assert not run.finished, "rendered everything before it could be stopped"
    run.cancel()
    assert run.interrupted
    assert runner.find_resumable(runs, project.blend) == run_dir

    # The user keeps working and saves; the resumed frames must not change
    scene.render.resolution_x = 4
    project.save()

    resumed = runner.QueueRun.resume(run_dir, _cmd())
    jobs = resumed.run_blocking(timeout=600)
    job = jobs[0]
    assert job["state"] == runner.DONE, job["reason"]
    files = project.files("seq")
    assert len(files) == 60
    assert job["frames_skipped"] > 0 and job["frames_done"] < 60
    assert "Resumed" in job["reason"]
    assert {_png_size(os.path.join(project.root, "seq", f)) for f in files} == {(16, 16)}
    assert runner.find_resumable(runs, project.blend) is None
    with open(job["log"]) as f:
        assert "===== Resumed" in f.read()


def test_resume_rerenders_a_frame_cut_off_while_writing(project):
    project.scene("Shot", output="//seq/f_####", frames=(1, 3))
    project.save()
    out = os.path.join(project.root, "seq")
    os.makedirs(out)
    started = time.time()
    # Frame 1: written before this run started (keep). Frame 2: the frame that
    # was being written when the run stopped (redo).
    for n in (1, 2):
        with open(os.path.join(out, f"f_000{n}.png"), "wb") as f:
            f.write(b"partial")
    os.utime(os.path.join(out, "f_0001.png"), (started - 100, started - 100))

    s = spec(project, "Shot", resume={"after": started - 1, "partial_frame": 2})
    run = runner.QueueRun(project.blend, [s], os.path.join(project.root, "_run"), _cmd())
    job = run.run_blocking(timeout=600)[0]
    assert job["state"] == runner.DONE, job["reason"]
    with open(os.path.join(out, "f_0001.png"), "rb") as f:
        assert f.read() == b"partial"  # kept: not written by the stopped run
    assert _png_size(os.path.join(out, "f_0002.png")) == (16, 16)
    assert job["frames_done"] == 2 and job["frames_skipped"] == 1


def _fake_run(runs, name, source, snap, states, started):
    path = os.path.join(runs, name)
    os.makedirs(path)
    with open(os.path.join(path, "run.json"), "w") as f:
        json.dump({"blend": snap, "source": source, "started_at": started,
                   "jobs": [{"id": f"job-{i:02d}", "state": s} for i, s in enumerate(states)]}, f)
    return path


def test_only_the_newest_stopped_run_of_a_file_can_resume(workdir):
    runs = os.path.join(workdir, "runs")
    blend = os.path.join(workdir, "a.blend")
    snap = os.path.join(workdir, ".a.rendercue.blend")
    open(snap, "w").close()
    _fake_run(runs, "old", blend, snap, ["DONE", "CANCELLED"], 1)
    assert runner.find_resumable(runs, blend).endswith("old")
    # A newer run that finished replaces the snapshot: nothing to resume
    _fake_run(runs, "new", blend, snap, ["DONE", "FAILED"], 2)
    assert runner.find_resumable(runs, blend) is None
    # Another file's runs don't count
    _fake_run(runs, "other", os.path.join(workdir, "b.blend"), snap, ["CANCELLED"], 3)
    assert runner.find_resumable(runs, blend) is None


def test_no_resume_without_the_snapshot(workdir):
    runs = os.path.join(workdir, "runs")
    blend = os.path.join(workdir, "a.blend")
    _fake_run(runs, "r", blend, os.path.join(workdir, ".a.rendercue.blend"), ["CANCELLED"], 1)
    assert runner.find_resumable(runs, blend) is None


# --- Pause -------------------------------------------------------------------------

def _run_until(run, condition, timeout=300):
    deadline = time.time() + timeout
    while run.poll() and not condition() and time.time() < deadline:
        time.sleep(0.05)


def test_pause_stops_after_a_complete_frame_and_resume_finishes(project):
    project.scene("Shot", output="//seq/f_####", frames=(1, 60))
    project.save()
    snap = snapshot.create(project.blend)
    runs = os.path.join(project.root, "runs")
    run_dir = os.path.join(runs, "r1")
    run = runner.QueueRun(snap, [spec(project, "Shot")], run_dir, _cmd(),
                          source=project.blend, snapshot_time=time.time())
    run.start()
    _run_until(run, lambda: run.jobs[0]["frames_done"] >= 3)
    assert not run.finished, "rendered everything before it could be paused"
    run.request_pause()
    _run_until(run, lambda: False)  # until the worker has paused

    job = run.jobs[0]
    assert run.finished and run.paused
    assert job["state"] == runner.PAUSED, job["reason"]
    assert job["reason"].startswith("Paused after frame")
    written = project.files("seq")
    assert 3 <= len(written) < 60
    # Every frame on disk is complete
    assert {_png_size(os.path.join(project.root, "seq", f)) for f in written} == {(16, 16)}
    assert not os.path.exists(os.path.join(run_dir, runner.PAUSE_FILE))
    assert runner.find_resumable(runs, project.blend) == run_dir
    assert runner.read_run(run_dir)["paused"] is True

    job = runner.QueueRun.resume(run_dir, _cmd()).run_blocking(timeout=600)[0]
    assert job["state"] == runner.DONE, job["reason"]
    assert len(project.files("seq")) == 60
    # Nothing on disk was thrown away: every paused frame was kept
    assert job["frames_skipped"] == len(written)


def test_pause_during_a_video_finishes_the_video_first(project):
    edit = project.scene("Edit", output="//video/edit_", frames=(1, 5))
    project.video(edit)
    project.scene("Shot", output="//seq/f_####", frames=(1, 2))
    project.save()
    run = runner.QueueRun(project.blend, [spec(project, "Edit", 1), spec(project, "Shot", 2)],
                          os.path.join(project.root, "_run"), _cmd())
    run.start()
    run.request_pause()
    _run_until(run, lambda: False)
    assert run.paused
    assert run.jobs[0]["state"] == runner.DONE, run.jobs[0]["reason"]
    assert len(project.files("video")) == 1
    assert run.jobs[1]["state"] == runner.PENDING
    assert project.files("seq") == []


def test_not_enough_disk_space_is_reported(project):
    project.save()
    assert snapshot.space_error(project.blend) == ""
    assert "Not enough disk space" in snapshot.space_error(project.blend, margin=10 ** 12)


def test_discard_forgets_the_stopped_render_and_deletes_its_copy(project):
    import rendercue
    project.scene("Shot")
    project.save()
    snap = snapshot.create(project.blend)
    run_dir = _fake_run(os.path.join(project.root, "runs"), "r", project.blend, snap,
                        ["CANCELLED"], 1)
    rendercue.register()
    try:
        settings = bpy.context.window_manager.rendercue
        settings.resume_run_dir = run_dir
        assert bpy.ops.rendercue.discard_resume() == {'FINISHED'}
        assert not os.path.exists(snap)
        assert settings.resume_run_dir == ""
        assert os.path.isfile(project.blend)
    finally:
        rendercue.unregister()
