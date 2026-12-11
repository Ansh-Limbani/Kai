"""KAI Windows Desktop Companion & AI Assistant Backend."""

import os
import sys

__version__ = "1.0.0"


def _configure_windows_com_paths() -> None:
    """Keep comtypes cache & UIAutomation logs in writable APPDATA when installed read-only (MSIX/Program Files)."""
    if sys.platform != "win32":
        return
    try:
        from .config import get_app_data_dir

        cache_dir = get_app_data_dir() / "comtypes_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_str = str(cache_dir)

        import comtypes  # type: ignore
        import comtypes.client  # type: ignore

        comtypes.client.gen_dir = cache_str
        try:
            import comtypes.gen as comtypes_gen  # type: ignore

            gen_paths = list(getattr(comtypes_gen, "__path__", []) or [])
            if cache_str not in gen_paths:
                comtypes_gen.__path__ = [cache_str, *gen_paths]
        except Exception:
            pass
    except Exception:
        pass
    try:
        import uiautomation as auto  # type: ignore

        auto.Logger.SetLogFile("")
    except Exception:
        pass


_configure_windows_com_paths()
