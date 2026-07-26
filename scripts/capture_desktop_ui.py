from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import ImageGrab
from tkinter import Tk

from tt_agent.desktop_app import DesktopApp, _enable_windows_dpi_awareness


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture a reproducible desktop UI screenshot")
    parser.add_argument("--project", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1180)
    parser.add_argument("--height", type=int, default=760)
    parser.add_argument("--template-selector", action="store_true")
    parser.add_argument("--memory-selector", action="store_true")
    args = parser.parse_args()

    _enable_windows_dpi_awareness()
    root = Tk()
    app = DesktopApp(root)
    if args.project:
        app._set_session(app.controller.load_project(args.project.resolve()))
    target = root
    root.geometry(f"{args.width}x{args.height}+40+40")
    if args.template_selector and args.memory_selector:
        parser.error("choose only one selector to capture")
    if args.template_selector:
        target = app._choose_template(wait=False)
        target.geometry("760x500+80+80")
    elif args.memory_selector:
        target = app._choose_memory_rule(wait=False)
        if target is None:
            raise RuntimeError("No confirmed local rules are available")
        target.geometry("760x460+80+80")
    root.attributes("-topmost", True)
    root.deiconify()
    root.lift()
    root.focus_force()
    root.update_idletasks()
    root.update()
    time.sleep(0.4)
    root.update()
    left = target.winfo_rootx()
    top = target.winfo_rooty()
    width = target.winfo_width()
    height = target.winfo_height()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab((left, top, left + width, top + height)).save(args.output)
    root.destroy()
    print(f"screenshot={args.output.resolve()} size={width}x{height}")


if __name__ == "__main__":
    main()
