"""
RenderCue Blender Addon

RenderCue renders a queue of scenes in the background, one Blender process
per job, from a snapshot of the file taken when Render is pressed.
- Render profiles (Preview / Draft / Final) per job
- Pause, Stop and Resume; progress in the status bar
- Blender 4.5 LTS and newer

This module handles the registration of all addon components.
"""

import bpy
from . import properties
from . import ui
from . import operators
from . import render
from . import preferences


bl_info = {
    "name": "RenderCue",
    "author": "Usama Bin Shahid",
    "version": (1, 2, 0),
    "blender": (4, 5, 0),
    "location": "Properties > Output > RenderCue | Render menu",
    "description": "Sequence. Queue. Render. Support development: https://www.patreon.com/c/usamasq",
    "warning": "",
    "doc_url": "",
    "category": "Render",
}

def register():
    properties.register()
    operators.register()
    ui.register()
    render.register()
    preferences.register()
    
    # Register handlers if auto-save is enabled
    # We need to delay this slightly to ensure preferences are loaded
    def register_handlers_delayed():
        try:
            prefs = bpy.context.preferences.addons[__package__].preferences
            if prefs.auto_save_queue:
                from . import storage
                storage.register_handlers()
        except (AttributeError, KeyError):
            pass
            
    bpy.app.timers.register(register_handlers_delayed, first_interval=0.1)

def unregister():
    from . import storage
    storage.unregister_handlers()
    preferences.unregister()
    render.unregister()
    ui.unregister()
    operators.unregister()
    properties.unregister()

