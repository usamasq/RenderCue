![RenderCue Banner](assets/RenderCue.jpg)

# RenderCue

**Sequence. Queue. Render.**

![Blender Version](https://img.shields.io/badge/Blender-4.5%20LTS%20--%205.x-orange?logo=blender)
[![License](https://img.shields.io/badge/License-GPL%20v3-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/Version-1.1.2-green)](CHANGELOG.md)

RenderCue is the ultimate batch rendering solution for Blender, designed to bridge the gap between Scene Management and background execution. It provides a streamlined, professional interface to queue multiple scenes, override their settings per-job, and execute renders in the background—keeping your UI responsive so you can keep working.

Built for modern pipelines, RenderCue fully supports **Blender 4.5 LTS through 5.x**.

## 🚀 Features

- **Render queue**: Queue scenes from your .blend file, turn jobs on and off, and reorder them.
- **True background rendering**: Each job renders in its own background Blender, so Blender stays responsive and one job can't affect another.
- **Checks before rendering**: Missing cameras, output folders that clash, unbaked simulations and missing profiles are reported on the job and in the confirm dialog, before render time is wasted. Scenes that only use the Video Sequencer or the compositor don't need a camera.
- **Renders what you see, and nothing you change later**: Pressing Render captures the file as it is, unsaved changes included. You can keep working, and even save, while it renders: your changes are used by the next render, never halfway through this one.
- **Keeps going on failure**: If a job fails, the queue moves on to the next one. The job shows the reason, and **Log** opens that job's full render log.
- **Render profiles**: Give each job a profile instead of setting overrides one by one:
  - **Preview**: 25% size, 16 samples, denoised, every 2nd frame, simplified, no motion blur. For checking timing and motion.
  - **Draft**: 50% size, 64 samples, denoised. For checking lighting and look.
  - **Final**: your scene's own settings, untouched (the default).

  Each profile except Final writes into its own subfolder (`.../preview/`), so a preview never overwrites a final render. Change any value on a job and it shows "Draft (modified)", with a reset button. Use **+** to save a job's settings as your own profile, available in every file, and **−** to remove it. Samples and denoising are only used by engines that have them. A video keeps every frame, because a frame step would make it play too fast.
- **Always know it's rendering**: Blender's status bar shows the job, progress, time left and which version of the file is rendering, with Pause and Stop buttons, in every workspace.
- **Pause, Stop and Resume**: **Pause** waits until the frame being rendered is written, so nothing is lost (a video job finishes its file first). **Stop** ends right away, even by closing Blender. **Resume** continues either one with the same version of the file, keeping finished frames. **Start Over With Your Changes** renders again with the file as it is now.
- **Queue File**: Save the queue to a JSON file and load it in another .blend file.
- **Notifications**:
  - **Desktop Notifications**: Native notifications on Windows, macOS and Linux when the queue finishes.
  - **Webhooks**: Send completion reports to your Discord or Slack channels.

## 📦 Installation

1.  Download the latest release zip file.
2.  Open Blender.
3.  Go to **Edit > Preferences > Add-ons**.
4.  Click **Install...** and select the zip file.
5.  Enable the addon by checking the box next to **Render: RenderCue**.

## 🎮 Usage

RenderCue lives in **Properties → Output → RenderCue**, with entries in the top bar's **Render** menu.

### 1. Building the Queue

- Click **+** to add the current scene (or use **Render → Add Scene to RenderCue**), or **Add All Scenes**.
- Each row shows the job's checkbox, status, scene, profile and frames. Untick a job to skip it without removing it.
- Reorder with the arrows; the **v** menu has Move to Top/Bottom, Go to Scene, Open Output Folder, Open Log and Check Queue.

![Building the Queue](assets/Features1.jpg)

### 2. Setting Up a Job

Select a job to see its settings below the list:

- **Problems** with the job (such as a missing camera) are shown at the top.
- **Profile**: Preview, Draft, Final or one of your own, with a line saying what it does and which folder it writes to.
- **Adjust This Job**: Resolution %, Samples, Denoise and Frame Step for this job only. Each starts from the profile's value; changing one marks the profile "(modified)".
- **Frames, Camera, Output**: Tick to use a different frame range, camera or output folder than the scene's. Unticked, the row shows what the scene uses.
- **More**: Engine, Format, View Layer, Transparent, Compositing, and Cycles device, time limit and persistent data.

![Configuring Jobs](assets/Features2.jpg)

### 3. Rendering

- Click **Render Queue**, check the summary, and confirm.
- While it renders, the panel and Blender's **status bar** show progress, time left and which version of the file is rendering, with **Pause** and **Stop**.
- Keep working in Blender. Changes you make are used by the next render.
- When it's done you get a desktop notification. A failed job shows the reason; **Log** opens its full log.
- After Pause or Stop, **Resume** continues with the same version of the file. **Start Over With Your Changes** renders the current file, and the bin button discards the stopped render.

![Rendering](assets/Features3.jpg)

### Where Renders Go

Pick an **Output Location** under **Where Renders Go**:

- **Scene Output** (default): each scene renders to its own **Output Properties** path, exactly like Render Animation. `#` frame padding and Blender 5 path templates such as `{scene_name}` work. A scene still on Blender's default `/tmp/` path (or just `//`) falls back to *Next to Blend File*.
- **Next to Blend File**: `//<BlendName>_RenderCue/<Scene>/<Scene>_####`
- **Custom Directory**: `<Directory>/<Scene>/<Scene>_####`

A job's **Output Path** override always wins. A scene queued more than once gets a `Job<N>` subfolder so its runs don't overwrite each other. The queue check reports an error when two jobs would write the same files.

**Resuming a render**: turn off **Overwrite** in the scene's Output Properties, and frames that already exist are skipped. Re-running a half-finished queue then picks up where it stopped.

Each job starts from the same snapshot of the file, so overrides from one job never carry over into the next. While a render runs you'll see a hidden file named `.<your file>.rendercue.blend` next to your .blend: that's the snapshot. It's deleted when the render finishes, and kept after a stop so Resume can use it.

### Video Output (FFmpeg)

- Jobs whose output format is **FFmpeg Video** (set in the scene or via the Format override) are rendered as a single animation into one file, e.g. `Scene_0001-0250.mp4`.
- Container, codec and quality come from the scene's **Output Properties > Encoding** panel. FFmpeg is built into Blender, so no external executable is needed.
- Stopping during a video job leaves an incomplete file.

### GPU Rendering

- Renders run in a separate background Blender process. RenderCue passes along your current **Preferences > System > Cycles Render Devices** settings (CUDA / OptiX / HIP / Metal / oneAPI and the enabled devices), so the background render uses the same GPU even if you haven't saved your preferences.
- A Cycles scene only uses the GPU if its **Device** is set to *GPU Compute*. Use the **Device** override to force GPU per job. The pre-render check warns you if a Cycles job would run on the CPU while a GPU is available.
- The render log (`rendercue.log` in Blender's temp folder) records which backend and devices were used.

## Support

If you find this tool useful, consider supporting its development.

## License

**GPL v3**
