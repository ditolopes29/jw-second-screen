"""Windows multi-monitor enumeration and DPI awareness helpers."""

from dataclasses import dataclass
import ctypes
from ctypes import wintypes


@dataclass(frozen=True)
class MonitorInfo:
    """Represents a physical display monitor in virtual screen coordinates."""

    index: int
    device_name: str
    x: int
    y: int
    width: int
    height: int
    is_primary: bool

    @property
    def label(self) -> str:
        """Human-readable monitor label for UI dropdowns."""
        primary_tag = " (Principal)" if self.is_primary else ""
        return f"Tela {self.index + 1}{primary_tag} - {self.width}x{self.height}"


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_MONITORINFOF_PRIMARY = 0x00000001


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so coordinates match physical pixels."""
    user32 = ctypes.windll.user32
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


def list_monitors() -> list[MonitorInfo]:
    """Return all connected monitors ordered with primary first, then left-to-right."""
    user32 = ctypes.windll.user32
    monitors: list[MonitorInfo] = []

    monitor_enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    def _callback(hmonitor, _hdc, _rect, _lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            rect = info.rcMonitor
            monitors.append(
                MonitorInfo(
                    index=len(monitors),
                    device_name=info.szDevice,
                    x=rect.left,
                    y=rect.top,
                    width=rect.right - rect.left,
                    height=rect.bottom - rect.top,
                    is_primary=bool(info.dwFlags & _MONITORINFOF_PRIMARY),
                )
            )
        return True

    user32.EnumDisplayMonitors(None, None, monitor_enum_proc(_callback), 0)
    return monitors
