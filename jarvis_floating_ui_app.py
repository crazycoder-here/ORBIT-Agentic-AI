"""
jarvis_floating_ui_app.py
Dedicated Standalone Launcher for JARVIS Spatial 3D Floating Desktop Interface (Episode 35)
Usage: python jarvis_floating_ui_app.py [--legacy]
Built for Swayam Dhawale - Pulse of AI.
"""

import sys
import os

# Ensure current directory is in sys.path
root_dir = os.path.dirname(os.path.abspath(__file__))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

def main():
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    # Check if user specifically requested legacy Python Tkinter HUD
    if "--legacy" in sys.argv:
        from jarvis_floating_ui.manager import FloatingUIManager
        app = FloatingUIManager()
        try:
            app.start()
        except KeyboardInterrupt:
            app.shutdown()
        return

    # Deploy Primary 3D Spatial Floating Desktop Interface
    import fui_bridge
    fui_bridge.ensure_server_running(7777)
    res = fui_bridge.deploy_floating_ui()
    print(res)

    try:
        if fui_bridge._floating_ui_process:
            fui_bridge._floating_ui_process.wait()
    except KeyboardInterrupt:
        fui_bridge.dismiss_floating_ui()

if __name__ == "__main__":
    main()