from __future__ import annotations

import argparse
import ctypes
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab


user32 = ctypes.WinDLL("user32", use_last_error=True)
enum_windows_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class Rect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def _find_window(process_id: int) -> int | None:
    found: list[tuple[int, int]] = []

    @enum_windows_proc
    def callback(hwnd: int, _lparam: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        title_length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(title_length + 1)
        user32.GetWindowTextW(hwnd, title, len(title))
        if (
            owner.value == process_id
            and user32.IsWindowVisible(hwnd)
            and title.value == "T-T Agent 学术格式工作台"
        ):
            rect = Rect()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                found.append((area, hwnd))
        return True

    user32.EnumWindows(callback, 0)
    return max(found)[1] if found else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture the packaged desktop UI")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    _enable_dpi_awareness()
    command = [str(args.exe.resolve())]
    if args.project:
        command.extend(["--project", str(args.project.resolve())])
    process = subprocess.Popen(command)
    hwnd: int | None = None
    try:
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"portable app exited with code {process.returncode}")
            hwnd = _find_window(process.pid)
            if hwnd:
                break
            time.sleep(0.2)
        if not hwnd:
            raise TimeoutError("portable app did not create a visible window")

        stable_deadline = time.monotonic() + min(5.0, args.timeout)
        while time.monotonic() < stable_deadline:
            latest = _find_window(process.pid)
            if latest:
                hwnd = latest
                candidate = Rect()
                user32.GetWindowRect(hwnd, ctypes.byref(candidate))
                if candidate.right - candidate.left >= 900 and candidate.bottom - candidate.top >= 650:
                    break
            time.sleep(0.2)
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.8)
        rect = Rect()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        bounds = (rect.left, rect.top, rect.right, rect.bottom)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab(bounds).save(args.output)
        print(
            f"screenshot={args.output.resolve()} "
            f"size={rect.right - rect.left}x{rect.bottom - rect.top}"
        )
    finally:
        if process.poll() is None:
            if hwnd:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)


if __name__ == "__main__":
    main()
