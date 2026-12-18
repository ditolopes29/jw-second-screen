"""Persistent JSON configuration for JW Second Screen Overlay."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sys


def _resolve_config_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / "SegundaTelaJW" / "config.json"
    return Path(__file__).resolve().parent / "config.json"


CONFIG_PATH = _resolve_config_path()


@dataclass
class AppConfig:
    """User preferences persisted between sessions."""

    image_path: str = ""
    monitor_device: str = ""
    fit_mode: str = "contain"  # contain | cover | stretch
    hotkey: str = "F9"
    auto_threshold: float = 3.5


def load_config() -> AppConfig:
    """Load config from disk, returning defaults if missing or invalid."""
    if not CONFIG_PATH.exists():
        return AppConfig()
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return AppConfig(
            image_path=str(raw.get("image_path", "")),
            monitor_device=str(raw.get("monitor_device", "")),
            fit_mode=str(raw.get("fit_mode", "contain")),
            hotkey=str(raw.get("hotkey", "F9")),
            auto_threshold=float(raw.get("auto_threshold", 3.5)),
        )
    except Exception:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    """Write config to disk."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(asdict(config), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
