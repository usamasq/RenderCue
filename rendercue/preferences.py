"""RenderCue add-on preferences."""

import bpy

from . import storage


def _update_auto_save(self, context):
    if self.auto_save_queue:
        storage.register_handlers()
    else:
        storage.unregister_handlers()


class RenderCuePreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    auto_save_queue: bpy.props.BoolProperty(
        name="Save Queue in the .blend File", default=True, update=_update_auto_save,
        description="Save the queue with the .blend file and restore it when the file is opened")
    show_notifications: bpy.props.BoolProperty(
        name="Desktop Notification", default=True,
        description="Show a desktop notification when the queue finishes or a job fails")
    show_completion_statusbar: bpy.props.BoolProperty(
        name="Result in Status Bar", default=True,
        description="Show the result of the last render in the status bar")
    statusbar_display_seconds: bpy.props.IntProperty(
        name="Seconds", default=30, min=5, max=120,
        description="How long the result stays in the status bar")

    def draw(self, context):
        layout = self.layout
        layout.label(text="RenderCue is in Properties > Output, and in the Render menu.")
        col = layout.column()
        col.prop(self, "auto_save_queue")
        col.prop(self, "show_notifications")
        row = col.row()
        row.prop(self, "show_completion_statusbar")
        sub = row.row()
        sub.active = self.show_completion_statusbar
        sub.prop(self, "statusbar_display_seconds")
        row = layout.row()
        row.operator("wm.url_open", text="Documentation").url = "https://github.com/usamasq/RenderCue"
        row.operator("wm.url_open", text="Report an Issue").url = \
            "https://github.com/usamasq/RenderCue/issues"


def register():
    bpy.utils.register_class(RenderCuePreferences)


def unregister():
    bpy.utils.unregister_class(RenderCuePreferences)
