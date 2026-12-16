# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

The core has been rebuilt as the foundation for 2.0 (see `docs/PLAN.md`).

### Added

- **Renders the file as it is when you press Render**: RenderCue saves a snapshot of the file, unsaved changes included, and every job renders it. Edits you make while it renders, even saved ones, are used by the next render instead of changing the remaining frames. The panel shows which version is rendering.
- **Render profiles**: Each job has a profile: **Preview** (25% size, 16 samples, denoised, every 2nd frame, simplified, no motion blur), **Draft** (50% size, 64 samples, denoised) or **Final** (the scene's own settings). Every profile except Final writes into its own subfolder, so previews never overwrite final renders. Editing a value shows "(modified)" with a reset button. Save your own profiles with **+**; they are available in every file. **Use for All Jobs** sets one profile for the whole queue.
- **Status bar**: While a render runs, Blender's status bar shows the job, progress, time left and which version of the file is rendering, with Pause and Stop, in every workspace. A paused render stays in the status bar with a Resume button.
- **Pause**: Pauses after the frame being rendered is written, so no frame is lost or cut off. A video job finishes its file first. Resume continues with the same file.
- **Resume**: After Pause or Stop, or after Blender was closed during a render, **Resume** continues with the same snapshot. Finished jobs and frames are kept, and the frame that was being written when it stopped is rendered again. **Start Over With Your Changes** starts a new render from the current file.

### Changed

- **A simpler panel in Properties → Output**: the job list, then the selected job's problems, profile, "Adjust This Job", frames, camera and output, with the less common settings under **More**. Render menu entries: Add Scene to RenderCue, Render RenderCue Queue, Resume.
- **The confirm dialog shows each job's profile** and the size and frame count the profile renders.
- **Disk space check**: rendering stops before it starts when there isn't room for the copy of the file next to the .blend.
- **Discard** a stopped render you won't resume, to delete the copy of the file it kept.
- **RenderCue no longer saves your file** before rendering. Previously the confirm dialog saved it without asking.
- **Requires Blender 4.5 LTS or newer.**
- **One Blender process per job**: Each job runs in its own background Blender that opens the saved file and uses Blender's own Render Animation. A crash or error in one job no longer stops the queue, and jobs can never affect each other.
- **Failures are explained**: A failed job shows the reason (for example a missing scene, an override that could not be applied, or "Blender exited with code X" with the last error line). **Log** opens that job's full log. Each render keeps its specs, status files and logs in a run folder in the extension's user directory.
- **Content-aware checks**: Scenes that only use the Video Sequencer or a compositor without a Render Layers node no longer need a camera. Rendering part of a range or with a frame step warns when the scene has unbaked simulations.
- **Jobs can be turned off** with a checkbox in the list instead of being removed.
- The queue is stored with a schema version. Older queues still load, and a queue saved by a newer RenderCue is refused instead of being misread.
- Compositor checks use the Blender 5.3 compositor effects API, so no deprecated API is called.
- **Go to Scene** only switches the scene; it no longer changes your workspace.

### Fixed

- **Eevee on Blender 4.5**: sample overrides and the Preview and Draft profiles' samples were ignored for Eevee scenes, and the Engine override offered an Eevee name 4.5 doesn't accept. The engine list now comes from the running Blender.

### Removed

- The **3D Viewport panel**, the **Dashboard** sub-panel, the **live preview thumbnail**, the **summary popup** and **Apply to All**. Progress is in the status bar, and results are on each job.
- The **Draft / Production quick presets**, replaced by render profiles. "Presets" (saving the queue to a file) is now called **Queue File**.
- The "Renumber frame step output" preference.
- **Webhooks** (Discord/Slack completion messages). RenderCue no longer needs network access.

### Developer

- Automated tests (`tests/`) run the add-on and real renders on Blender 4.5 LTS and the latest Blender through the `bpy` package, in CI on every push.
- Release zips no longer include `__pycache__`.

## [1.2.0] - 2026-12-15

### Added

- **Scene Output mode (new default)**: Jobs render to each scene's own Output Properties path, with `#` padding and Blender 5 path templates. Scenes still on the default `/tmp/` path fall back to the folder next to the blend file.
- **Resume / Skip Existing Frames**: With **Overwrite** turned off in Output Properties, frames that already exist are skipped.
- **Render Stats**: The progress panel shows average seconds per frame, failed frames and skipped frames.
- **Native Notifications on macOS and Linux** (Notification Center / `notify-send`), alongside the existing Windows toasts.
- **Output Collision Check**: The queue check reports an error when two jobs would write the same files.
- **Format list from Blender**: The Format override now lists exactly the formats your Blender supports (adds AVIF and WebP, drops the removed AVI formats).

### Changed

- **Queue Auto-Save is on by default**, so the queue is stored in the .blend file and restored when it is opened.
- **Each job starts from the saved file**: The worker reloads the .blend between jobs, so overrides from one job never leak into the next job of the same scene.
- **One output resolver** (`paths.py`) is shared by the worker, the path preview, the completion summary and Open Output Folder, so they always agree. Open Output Folder opens the selected job's folder.
- **One validation function** is shared by Validate Queue and the render confirmation dialog.
- Scene names with characters like `/` or `:` are made safe for folder and file names.

### Fixed

- A scene with no camera but a Camera override was rejected by the render check.
- The output path preview always showed "[Custom]" and did not match the real folder.
- Emptying the queue and saving brought the old queue back when the file was reopened.
- Validation no longer creates output folders or changes Cycles device preferences as a side effect.
- Output path overrides no longer accumulate between jobs of the same scene.

## [1.1.4] - 2026-12-15

### Fixed

- **FFmpeg / Video Output**: Jobs set to a video format no longer fail silently. They now render as one animation into a single video file (e.g. `Scene_0001-0250.mp4`) using the scene's encoding settings.
- **Format Override on Blender 5.x**: Overriding the format to FFmpeg or OpenEXR Multilayer now sets the required media type instead of silently falling back to PNG.
- **GPU Rendering in Background**: The background render now uses the Cycles compute device settings (backend and enabled GPUs) from the running session, even if preferences were never saved. Before, it could silently render on CPU.
- **Failed Jobs Reported as Completed**: A job with failed frames is now marked **Failed**, and the queue ends with an error instead of "All Jobs Completed".

### Added

- **Pre-render Warnings**: The queue check now flags video output jobs and Cycles jobs that will render on the CPU while a GPU is available or selected.

## [1.1.3] - 2025-12-09

### Fixed

- **Render Queue Status**: Fixed a bug where the Render Queue status was not updating correctly.

## [1.1.2] - 2025-12-05

### Added

- **UI Redesign**: Simplified 3-section layout (List, Overrides, Render) for better clarity.
- **Scene Summary Card**: New panel below the list showing engine, resolution, samples, and active overrides.
- **Context Menus**: Right-click job list for Move, Switch Scene, and Remove options.
- **Move to Top/Bottom**: New operators to quickly organize the queue.
- **Inline Validation**: Invalid jobs (e.g., missing cameras) are visually flagged with specific error messages.

### Changed

- **Queue List**: Removed redundant columns; now shows simplified Status • Name • [Switch] • Frames.
- **Validation**: Replaced "All scenes with camera" generic message with per-job validation warnings.
- **Global Output**: Collapsed by default to reduce clutter.

## [1.1.0] - 2025-12-04

### Added

- **Version Agnosticism**: RenderCue now supports Blender versions 3.0 through 5.0+.
- **Dynamic Engine Detection**: Automatically detects available render engines (Cycles, Eevee, Workbench, Eevee Next).
- **Version Compatibility Module**: New internal module to handle API differences between Blender versions transparently.

### Changed

- **Minimum Blender Version**: Lowered from 4.2.0 to 3.0.0.
- **Eevee Samples Handling**: Now intelligently switches between `samples` (Blender 3.x) and `taa_render_samples` (Blender 4.x/5.x).
- **Engine Overrides**: Removed hardcoded engine lists in favor of dynamic detection.
- **UI Updates**: Engine names and settings now adapt to the running Blender version.

### Fixed

- **Blender 5.0 Compatibility**: Resolved potential API conflicts with property access and Eevee settings in Blender 5.0.
- **Eevee Next Support**: Properly handles the merge of Eevee Next back into Eevee in Blender 4.2+.

## [1.0.2] - 2024-11-28

### Fixed

- Fixed `NameError` during installation.
- Fixed thumbnail refresh issues.

## [1.0.0] - 2024-11-27

- Initial Release
