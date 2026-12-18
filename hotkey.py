"""Global Windows hotkey listener using Win32 RegisterHotKey."""

from collections.abc import Callable
import ctypes
from ctypes import wintypes
import threading

_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_HOTKEY_ID = 1

HOTKEY_OPTIONS: dict[str, tuple[int, int]] = {
    "F8": (_MOD_NOREPEAT, 0x77),
    "F9": (_MOD_NOREPEAT, 0x78),
    "F10": (_MOD_NOREPEAT, 0x79),
    "F11": (_MOD_NOREPEAT, 0x7A),
    "Ctrl+Alt+H": (_MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, ord("H")),
    "Ctrl+Alt+J": (_MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, ord("J")),
}


class GlobalHotkeyListener:
    """Registers a single global hotkey on a background Win32 message thread."""

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._stop_event = threading.Event()

    def start(self, hotkey_name: str) -> bool:
        """Start listening for the given hotkey name. Returns True if registered."""
        self.stop()
        if hotkey_name not in HOTKEY_OPTIONS:
            return False

        modifiers, vk = HOTKEY_OPTIONS[hotkey_name]
        ready_event = threading.Event()
        registered = False
        self._stop_event.clear()

        def _worker() -> None:
            nonlocal registered
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._thread_id = kernel32.GetCurrentThreadId()

            # Ensure message queue exists before PostThreadMessageW can be called
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

            registered = bool(user32.RegisterHotKey(None, _HOTKEY_ID, modifiers, vk))
            ready_event.set()

            if not registered:
                return

            try:
                while not self._stop_event.is_set():
                    res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if res <= 0:
                        break
                    if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                        self._on_trigger()
            finally:
                user32.UnregisterHotKey(None, _HOTKEY_ID)

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()
        ready_event.wait(timeout=2.0)

        if not registered:
            self.stop()
        return registered

    def stop(self) -> None:
        """Unregister hotkey and terminate the message loop thread."""
        self._stop_event.set()
        if self._thread_id is not None:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
