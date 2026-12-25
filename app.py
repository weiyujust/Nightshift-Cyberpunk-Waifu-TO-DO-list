"""Night Shift: a small to-do window that opens at login."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import webview

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path.home() / "AppData" / "Roaming" / "NightShift"
STATE_PATH = DATA_DIR / "state.json"
LOG_PATH = DATA_DIR / "app.log"
ICON_PATH = APP_DIR / "assets" / "icon.ico"
STARTUP_LINK = (
    Path.home()
    / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/Night Shift.lnk"
)

WIDTH = 380
HEIGHT = 560
MIN_W, MIN_H = 320, 440
MAX_W, MAX_H = 920, 1100

ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9
MONITOR_DEFAULTTONEAREST = 2


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.c_ulong),
    ]

LOCK = threading.Lock()
STATE: dict = {}
WINDOW = None
MUTEX = None


def log(message: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass


def sanitize_tasks(tasks) -> list:
    clean = []
    if not isinstance(tasks, list):
        return clean
    for item in tasks[:400]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).replace("\r", " ").replace("\n", " ").strip()
        if not text:
            continue
        text = text[:240]
        task_id = str(item.get("id") or "").strip()[:40]
        if not task_id:
            task_id = "t" + str(int(time.time() * 1000))
        done = bool(item.get("done"))
        try:
            created = int(item.get("created") or 0)
        except (TypeError, ValueError):
            created = 0
        finished = item.get("finished")
        try:
            finished = int(finished) if finished else None
        except (TypeError, ValueError):
            finished = None
        if not done:
            finished = None
        clean.append(
            {
                "id": task_id,
                "text": text,
                "done": done,
                "created": created or int(time.time() * 1000),
                "finished": finished,
            }
        )
    return clean


def load_state() -> dict:
    default = {"tasks": [], "on_top": True}
    if not STATE_PATH.exists():
        return default
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log(f"state read failed: {exc}")
        return default
    if not isinstance(raw, dict):
        return default
    raw["tasks"] = sanitize_tasks(raw.get("tasks"))
    raw["on_top"] = bool(raw.get("on_top", True))
    return raw


def commit() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(STATE, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def claim_single_instance() -> bool:
    """Return False when another Night Shift is already running."""
    global MUTEX
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.SetLastError(0)
    MUTEX = kernel32.CreateMutexW(None, False, "Local\\NightShiftTodo")
    if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
        return True
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, "Night Shift")
    if hwnd:
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    return False


class Api:
    def load_state(self) -> dict:
        cast = list_characters()
        with LOCK:
            saved = str(STATE.get("character") or "")
            if not any(item["id"] == saved for item in cast):
                saved = next(
                    (item["id"] for item in cast if item["id"].lower() == "portrait"),
                    cast[0]["id"] if cast else "",
                )
            return {
                "tasks": list(STATE.get("tasks", [])),
                "on_top": bool(STATE.get("on_top", True)),
                "autostart": autostart_enabled(),
                "characters": cast,
                "character": saved,
            }

    def set_character(self, name: str) -> dict:
        chosen = str(name or "")
        if not any(item["id"] == chosen for item in list_characters()):
            raise ValueError("unknown character")
        with LOCK:
            STATE["character"] = chosen
            commit()
        return {"character": chosen}

    def save_tasks(self, tasks) -> dict:
        clean = sanitize_tasks(tasks)
        with LOCK:
            STATE["tasks"] = clean
            commit()
        return {"ok": True, "count": len(clean)}

    def set_on_top(self, on: bool) -> None:
        enabled = bool(on)
        _apply_topmost(enabled)
        with LOCK:
            STATE["on_top"] = enabled
            commit()

    def set_autostart(self, on: bool) -> dict:
        enabled = _set_autostart_link(bool(on))
        return {"autostart": enabled}

    def minimize(self) -> None:
        if WINDOW is not None:
            WINDOW.minimize()

    def close_window(self) -> None:
        self.remember_bounds()
        if WINDOW is not None:
            WINDOW.destroy()

    def get_bounds(self) -> dict:
        return {
            "x": WINDOW.x,
            "y": WINDOW.y,
            "width": WINDOW.width,
            "height": WINDOW.height,
        }

    def set_size(self, width, height) -> None:
        if WINDOW is None:
            return
        try:
            width = int(width)
            height = int(height)
        except (TypeError, ValueError):
            return
        width = max(MIN_W, min(MAX_W, width))
        height = max(MIN_H, min(MAX_H, height))
        WINDOW.resize(width, height)
        with LOCK:
            STATE["width"] = width
            STATE["height"] = height
            commit()

    def remember_bounds(self) -> None:
        if WINDOW is None:
            return
        try:
            x, y = WINDOW.x, WINDOW.y
        except Exception as exc:
            log(f"bounds read failed: {exc}")
            return
        with LOCK:
            STATE["x"] = int(x)
            STATE["y"] = int(y)
            commit()


PIN_DELEGATES: list = []


def list_characters() -> list:
    """Pairs named like Ori-idle.jpg and Ori-smile.jpg. Blink frames are optional."""
    assets = APP_DIR / "assets"
    cast = []
    if not assets.is_dir():
        return cast
    for idle in sorted(assets.glob("*-idle.jpg"), key=lambda path: path.name.lower()):
        stem = idle.name[: -len("-idle.jpg")]
        if not stem or stem.startswith(".") or ".." in stem or "/" in stem or "\\" in stem:
            continue
        smile = assets / f"{stem}-smile.jpg"
        if not smile.is_file():
            continue
        blink = assets / f"{stem}-blink.jpg"
        smile_blink = assets / f"{stem}-smile-blink.jpg"
        cast.append(
            {
                "id": stem,
                "label": stem[:1].upper() + stem[1:],
                "idle": f"assets/{idle.name}",
                "smile": f"assets/{smile.name}",
                "blink": f"assets/{blink.name}" if blink.is_file() else "",
                "smileBlink": f"assets/{smile_blink.name}" if smile_blink.is_file() else "",
            }
        )
    return cast


def _pythonw() -> Path:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        sibling = exe.with_name("pythonw.exe")
        if sibling.exists():
            return sibling
    return exe


def autostart_enabled() -> bool:
    return STARTUP_LINK.is_file()


def _set_autostart_link(enabled: bool) -> bool:
    """Create or remove the sign-in shortcut. The Start menu shortcut stays."""
    if not enabled:
        try:
            STARTUP_LINK.unlink(missing_ok=True)
        except OSError as exc:
            log(f"autostart remove failed: {exc}")
            raise
        log("autostart off")
        return False

    STARTUP_LINK.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$sh = New-Object -ComObject WScript.Shell; "
        "$lnk = $sh.CreateShortcut($env:NIGHTSHIFT_LINK); "
        "$lnk.TargetPath = $env:NIGHTSHIFT_PYTHON; "
        "$lnk.Arguments = $env:NIGHTSHIFT_ARGS; "
        "$lnk.WorkingDirectory = $env:NIGHTSHIFT_CWD; "
        "$lnk.IconLocation = $env:NIGHTSHIFT_ICON; "
        "$lnk.WindowStyle = 1; "
        "$lnk.Description = 'Night Shift to-do'; "
        "$lnk.Save()"
    )
    env = os.environ.copy()
    env["NIGHTSHIFT_LINK"] = str(STARTUP_LINK)
    env["NIGHTSHIFT_PYTHON"] = str(_pythonw())
    env["NIGHTSHIFT_ARGS"] = f'"{APP_DIR / "app.py"}"'
    env["NIGHTSHIFT_CWD"] = str(APP_DIR)
    env["NIGHTSHIFT_ICON"] = f"{ICON_PATH},0" if ICON_PATH.exists() else ""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env=env,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0 or not STARTUP_LINK.is_file():
        detail = (result.stderr or result.stdout or "shortcut was not created").strip()
        log(f"autostart failed: {detail}")
        raise OSError(detail)
    log("autostart on")
    return True


def _hwnd(window) -> int:
    return int(window.native.Handle.ToInt32())


def _force_topmost(hwnd: int, enabled: bool) -> None:
    # Own a WinDLL copy. Setting argtypes on ctypes.windll.user32 breaks
    # pywebview's later SetWindowPos calls and can kill the window.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowPos.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = ctypes.c_bool
    user32.SetWindowPos(
        hwnd,
        ctypes.c_void_p(-1 if enabled else -2),
        0,
        0,
        0,
        0,
        0x0001 | 0x0002 | 0x0010,
    )


def _apply_topmost(enabled: bool) -> None:
    """Pin on the WinForms thread.

    Writing TopMost from the JS bridge thread deadlocks the window. Setting it
    before the frameless border is applied clears the real topmost flag, and a
    later TopMost = True is ignored because WinForms still thinks it is on.
    """
    if WINDOW is None or getattr(WINDOW, "native", None) is None:
        return
    form = WINDOW.native

    def apply() -> None:
        try:
            if enabled:
                form.TopMost = False
            form.TopMost = bool(enabled)
            _force_topmost(int(form.Handle.ToInt32()), enabled)
            log("pin on" if enabled else "pin off")
        except Exception as exc:
            log(f"pin failed: {exc}")

    try:
        if form.InvokeRequired:
            from System import Action

            delegate = Action(apply)
            PIN_DELEGATES.append(delegate)
            del PIN_DELEGATES[:-4]
            form.BeginInvoke(delegate)
        else:
            apply()
    except Exception as exc:
        log(f"pin failed: {exc}")
        raise


def _dpi_scale(hwnd: int) -> float:
    get_dpi = ctypes.windll.user32.GetDpiForWindow
    get_dpi.argtypes = [ctypes.c_void_p]
    get_dpi.restype = ctypes.c_uint
    dpi = get_dpi(hwnd)
    return dpi / 96 if dpi else 1.0


def _work_area(hwnd: int) -> RECT:
    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = ctypes.c_bool
    monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise OSError("GetMonitorInfoW failed")
    return info.rcWork


def place_on_screen() -> None:
    """Keep the window on the work area. pywebview positions are DPI-logical."""
    if WINDOW is None:
        return
    hwnd = _hwnd(WINDOW)
    scale = _dpi_scale(hwnd)
    work = _work_area(hwnd)
    width = int(WINDOW.width)
    height = int(WINDOW.height)
    left = WINDOW.x * scale
    top = WINDOW.y * scale
    right = left + width * scale
    bottom = top + height * scale
    on_screen = (
        right > work.left + 80
        and left < work.right - 80
        and bottom > work.top + 40
        and top < work.bottom - 40
    )
    if on_screen and "x" in STATE:
        return
    margin = 20
    x = int((work.right - margin) / scale - width)
    y = int((work.bottom - margin) / scale - height)
    x = max(int(work.left / scale), x)
    y = max(int(work.top / scale), y)
    WINDOW.move(x, y)
    log(f"placed at {x},{y} scale {scale:.2f} work {work.left},{work.top},{work.right},{work.bottom}")


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_LEAVING = False
SHUTDOWN_HOOKS: list = []


def _prepare_shutdown() -> None:
    """Hear about shutdown before WebView2, and skip the retry screen.

    The browser process stays at the default level 0x280. Matching that level
    lets Windows tear it down while this process is still disposing the
    control, which is what leaves a program on the shutdown screen.
    """
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.SetProcessShutdownParameters.argtypes = [ctypes.c_uint, ctypes.c_uint]
    kernel.SetProcessShutdownParameters.restype = ctypes.c_bool
    if not kernel.SetProcessShutdownParameters(0x3FF, 0x0001):
        log(f"shutdown priority failed: {ctypes.get_last_error()}")


def _webview_descendant_pids(root: int) -> list[int]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    kernel.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel.Process32FirstW.restype = ctypes.c_bool
    kernel.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel.Process32NextW.restype = ctypes.c_bool
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.restype = ctypes.c_bool
    snap = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    children: dict[int, list[int]] = {}
    names: dict[int, str] = {}
    try:
        if kernel.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                pid = int(entry.th32ProcessID)
                parent = int(entry.th32ParentProcessID)
                children.setdefault(parent, []).append(pid)
                names[pid] = entry.szExeFile
                if not kernel.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel.CloseHandle(snap)
    found = []
    stack = list(children.get(root, []))
    while stack:
        pid = stack.pop()
        stack.extend(children.get(pid, []))
        if names.get(pid, "").lower() == "msedgewebview2.exe":
            found.append(pid)
    return found


def _end_process() -> None:
    global _LEAVING
    if _LEAVING:
        return
    _LEAVING = True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.TerminateProcess.restype = ctypes.c_bool
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.restype = ctypes.c_bool
    for pid in _webview_descendant_pids(os.getpid()):
        handle = kernel.OpenProcess(0x0001, False, pid)
        if handle:
            kernel.TerminateProcess(handle, 0)
            kernel.CloseHandle(handle)
    log("exit")
    os._exit(0)


def _is_windows_shutdown(args) -> bool:
    reason = getattr(args, "CloseReason", None)
    if str(reason) == "WindowsShutDown":
        return True
    try:
        return int(reason) == 3
    except (TypeError, ValueError):
        return False


def _end_after_reply() -> None:
    # Let the shutdown query return "yes" before this process disappears.
    time.sleep(0.2)
    _end_process()


def _install_shutdown_hook() -> None:
    """Exit on the shutdown close, before WebView2 disposal runs."""
    if WINDOW is None or getattr(WINDOW, "native", None) is None:
        return
    form = WINDOW.native

    def on_closing(sender, args) -> None:
        try:
            if not _is_windows_shutdown(args):
                return
            log("shutdown close")
            args.Cancel = False
            threading.Thread(target=_end_after_reply, daemon=True).start()
        except Exception:
            log(traceback.format_exc())

    def subscribe() -> None:
        try:
            form.FormClosing += on_closing
            SHUTDOWN_HOOKS.append(on_closing)
            log("shutdown hook on")
        except Exception:
            log(traceback.format_exc())

    try:
        if form.InvokeRequired:
            from System import Action

            delegate = Action(subscribe)
            SHUTDOWN_HOOKS.append(delegate)
            form.BeginInvoke(delegate)
        else:
            subscribe()
    except Exception:
        log(traceback.format_exc())


def main() -> None:
    global STATE, WINDOW
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log("starting")
    if not claim_single_instance():
        log("already running")
        return
    try:
        _prepare_shutdown()
    except Exception:
        log(traceback.format_exc())

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NightShift.Todo")
    except Exception:
        pass

    STATE = load_state()
    api = Api()
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True

    width = int(STATE.get("width") or WIDTH)
    height = int(STATE.get("height") or HEIGHT)
    width = max(MIN_W, min(MAX_W, width))
    height = max(MIN_H, min(MAX_H, height))
    kwargs = {}
    if "x" in STATE and "y" in STATE:
        kwargs["x"] = int(STATE["x"])
        kwargs["y"] = int(STATE["y"])

    WINDOW = webview.create_window(
        "Night Shift",
        url=str(APP_DIR / "index.html"),
        js_api=api,
        width=width,
        height=height,
        resizable=True,
        frameless=True,
        easy_drag=False,
        on_top=bool(STATE.get("on_top", True)),
        shadow=True,
        focus=True,
        min_size=(MIN_W, MIN_H),
        background_color="#160614",
        text_select=True,
        **kwargs,
    )

    bounds_timer = {"timer": None}

    def schedule_bounds() -> None:
        timer = bounds_timer["timer"]
        if timer is not None:
            timer.cancel()
        timer = threading.Timer(0.4, api.remember_bounds)
        timer.daemon = True
        bounds_timer["timer"] = timer
        timer.start()

    WINDOW.events.moved += schedule_bounds
    WINDOW.events.closing += api.remember_bounds

    def after_show() -> None:
        WINDOW.events.shown.wait(10)
        try:
            place_on_screen()
            api.remember_bounds()
            _apply_topmost(bool(STATE.get("on_top", True)))
            _install_shutdown_hook()
        except Exception:
            log(traceback.format_exc())

    webview.start(after_show, icon=str(ICON_PATH) if ICON_PATH.exists() else None, gui="edgechromium")
    log("closed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        ctypes.windll.user32.MessageBoxW(
            0,
            "Night Shift could not open. The log is in %APPDATA%\\NightShift\\app.log",
            "Night Shift",
            0x10,
        )
        sys.exit(1)
