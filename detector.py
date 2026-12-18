"""Detects whether JW Library's second-screen window is showing the Year Text or media."""

import ctypes
from ctypes import wintypes
from PIL import Image, ImageChops, ImageStat

from monitors import MonitorInfo

_PW_RENDERFULLCONTENT = 0x00000002
_SAMPLE_SIZE = (160, 90)


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _intersection_area(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> int:
    x_overlap = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    y_overlap = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return x_overlap * y_overlap


def find_jw_library_window(target_monitor: MonitorInfo) -> int | None:
    """Find the visible JW Library window that best matches the target monitor."""
    user32 = ctypes.windll.user32
    mon_rect = (
        target_monitor.x,
        target_monitor.y,
        target_monitor.x + target_monitor.width,
        target_monitor.y + target_monitor.height,
    )

    candidates: list[tuple[int, int]] = []  # (overlap_area, hwnd)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        title_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buf, 256)
        if title_buf.value != "JW Library":
            return True

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        if cls_buf.value != "ApplicationFrameWindow":
            return True

        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            win_rect = (rect.left, rect.top, rect.right, rect.bottom)
            area = _intersection_area(win_rect, mon_rect)
            if area > 0:
                candidates.append((area, hwnd))
        return True

    user32.EnumWindows(_enum_cb, 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def capture_window_sample(hwnd: int) -> Image.Image | None:
    """Capture a small grayscale thumbnail of a window even if covered by another window."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return None

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    hwnd_dc = user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        return None

    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
    old_bmp = gdi32.SelectObject(mem_dc, bmp)

    try:
        ok = user32.PrintWindow(hwnd, mem_dc, _PW_RENDERFULLCONTENT)
        if not ok:
            return None

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = width
        bmi.biHeight = -height
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        buf = ctypes.create_string_buffer(width * height * 4)
        bits = gdi32.GetDIBits(mem_dc, bmp, 0, height, buf, ctypes.byref(bmi), 0)
        if bits == 0:
            return None

        img = Image.frombuffer("RGB", (width, height), buf, "raw", "BGRX", 0, 1)
        return img.convert("L").resize(_SAMPLE_SIZE, Image.Resampling.BILINEAR)
    finally:
        gdi32.SelectObject(mem_dc, old_bmp)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)


def frame_difference(sample_a: Image.Image, sample_b: Image.Image) -> float:
    """Return mean absolute pixel difference (0..255) between two grayscale samples."""
    diff = ImageChops.difference(sample_a, sample_b)
    return ImageStat.Stat(diff).mean[0]
