# RenderCue Architecture

This document gives new contributors an overview of how the add-on is built.

## Design in one paragraph

The queue lives in the open Blender session. When you press Render, RenderCue saves a **snapshot** of the file as it is in memory and turns each enabled job into a plain JSON **job spec**. A **runner** then starts **one background Blender process per job**. Each process opens the snapshot, applies the job's overrides, and calls Blender's own *Render Animation*, so video, Overwrite/skip-existing, File Output nodes and simulations behave exactly as they do in Blender. The worker writes a status file that the UI reads once a second. A job that fails is marked FAILED with a reason and a log, and the queue moves on to the next job.

## Module overview

| Module | Needs `bpy`? | Responsibility |
| --- | --- | --- |
| `jobs.py` | yes | Turns queue items into JSON job specs (`build_job_specs`). Owns the override table and the order overrides are applied in (engine first). |
| `worker.py` | runs inside Blender | Standalone script, run as `blender -b file.blend --python worker.py -- job.json status.json`. Applies GPU settings and overrides, renders, and writes the status file. A failed override fails the job. |
| `runner.py` | no | `QueueRun`: runs the specs one process at a time, writes `job-NN.json`, `job-NN.log` and `run.json` into the run folder, maps crashes to FAILED with the last error line, and supports cancel. |
| `checks.py` | yes | Pre-render checks returning `Issue(level, job, message)`. They read the scene's content: VSE and compositor-only scenes need no camera, and unbaked simulations produce a warning. Validate Queue, the render dialog and the inline list warnings all use these checks. |
| `snapshot.py` | yes | Saves the file, as it is in memory, to a hidden `.<name>.rendercue.blend` next to the .blend, and deletes it when the run is done. It must sit in the same folder: a copy saved elsewhere keeps `//` output, bake and File Output paths, which would then point to the wrong folder. |
| `profiles.py` | partly | Render profiles (Preview / Draft / Final + user profiles in `profiles.json` in the add-on's user folder). A job stores only its profile name; its Resolution, Samples, Denoising and Frame Step settings are edits on top of it. `quality_overrides()` turns the result into worker overrides, leaving out what the engine doesn't have, and drops the frame step for video. Each profile except Final gets its own output subfolder (applied in `paths.resolve_job_output`). |
| `paths.py` | partly | The single output resolver (Scene Output / Next to Blend / Custom / per-job override), plus collision and permission checks. |
| `storage.py` | yes | Saves the queue as JSON in the hidden text block `.rendercue_data` and in preset files, with a schema version (`SCHEMA = 2`). Reads 1.x files and refuses newer ones. |
| `render.py` | yes | The modal operator: builds specs, starts a `QueueRun`, mirrors its state into the UI properties, and shows the summary and notifications at the end. |
| `properties.py` | yes | `RenderCueJob` / `RenderCueSettings` property groups, registered on the WindowManager. |
| `ui.py` | yes | One panel (Properties → Output), the job list, the Render menu entries and the status bar. It only draws; tests draw it through a recording layout (`tests/test_panel.py`) that checks every property, operator and menu it names exists. |
| `operators.py`, `ui_helpers.py` | yes | User actions and the confirm dialog. |
| `version_compat.py` | yes | Differences between Blender 4.5 and 5.x (media types, format lists, Cycles devices, engines). The worker imports it as a plain module. |
| `notifications.py` | no | Desktop notifications (Windows, macOS, Linux) and webhooks. |
| `preferences.py`, `constants.py`, `__init__.py` | yes | Preferences, UI constants and registration. |

## Run folder

Every render creates `<extension user dir>/runs/<timestamp>_<blend>/` containing:

- `job-NN.json`: the spec handed to the worker
- `job-NN.status.json`: written by the worker (state, reason, frames done/skipped, timings)
- `job-NN.log`: the worker's full output; *Open Log* in the job list opens it
- `run.json`: a summary of the whole run, including the snapshot path, the user's .blend (`source`) and when the snapshot was taken

**Resume:** `runner.find_resumable()` returns the newest run of a file if it was stopped or cut off and its snapshot still exists. `QueueRun.resume()` keeps finished jobs and runs the rest again with `"resume"` in the spec. The worker then turns Overwrite off, so frames on disk are kept, and removes the frame that was rendering when the run stopped if that run wrote it (it may be incomplete). Only the newest run counts, because a new render replaces the snapshot.

Job states: `PENDING`, `RUNNING`, `DONE`, `DONE_WITH_SKIPS` (existing frames kept because Overwrite is off), `FAILED`, `CANCELLED`, `PAUSED`.

**Pause:** `QueueRun.request_pause()` creates a `PAUSE` file in the run folder. The worker checks for it in Blender's `render_write` handler (right after a frame is written) and in `render_pre`, then exits with state `PAUSED`. No frame is cut off. Video jobs ignore it and finish their file, and the runner starts no further job. After every written frame the worker clears `current_frame` in its status, so a Stop between frames never makes Resume delete a complete frame.

## Rules

- **Isolation:** a job never changes the open scene and never sees another job's overrides, because each job runs in its own process that starts from the snapshot.
- **What you see is what renders:** the snapshot includes unsaved changes, and edits made after pressing Render (even saved ones) are not used until the next render. RenderCue never saves the user's file.
- **Fail loudly:** an override that cannot be applied, a missing scene, a video with no file, or skipped frames with Overwrite on all mark the job FAILED with a reason.
- **Version differences** go in `version_compat.py`. The code supports Blender 4.5 LTS up to the latest release.
- **Specs are plain data.** The worker and runner don't know about the UI, so new job types (bake, script) and other runners (a farm) can be added later without changing them.

## Extension points

- **A new quality setting:** add a field to `profiles.FIELDS`, handle it in `profiles.quality_overrides()` and `describe()`, and give the built-in profiles a value if they need one.
- **A new override:** add the property to `RenderCueJob`, an entry in `jobs._OVERRIDES` (or `_CYCLES_OVERRIDES`), and the UI control. Generic overrides use `{"path": "render.x", "value": v}`. Anything else needs a named handler in `worker.apply_override`.
- **A new job type:** give the spec a new `type` and dispatch on it in `worker.py`.

## Tests

`tests/` runs the add-on and the worker against the `bpy` package from PyPI. No Blender install is needed:

```bash
pip install bpy pytest
python -m pytest tests
```

CI (`.github/workflows/tests.yml`) runs the suite on Blender 4.5 LTS (Python 3.11) and on the latest Blender (Python 3.13). Tests render tiny Cycles CPU scenes in `tests/.work/`.
