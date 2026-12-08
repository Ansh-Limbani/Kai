from __future__ import annotations

import ctypes
import json
import os
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

import mss
try:
    import win32gui
    import win32ui
except ImportError:
    win32gui = None  # type: ignore[assignment]
    win32ui = None  # type: ignore[assignment]
from PIL import Image

_OCR_PS_SCRIPT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethodDefinition
})[0]
function AwaitOp($op, [Type]$t) {
    $m = $asTaskGeneric.MakeGenericMethod($t)
    $tsk = $m.Invoke($null, @($op))
    $tsk.Wait()
    return $tsk.Result
}
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $imgPath = $line.Trim()
    if (-not $imgPath) { continue }
    try {
        if (-not $eng) {
            @{ ok = $false; error = "Windows OCR recognizer unavailable" } | ConvertTo-Json -Compress
            continue
        }
        $file = AwaitOp ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = AwaitOp ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dec = AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = AwaitOp ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $stream.Dispose()
        $lines = @()
        foreach ($ln in $res.Lines) {
            $words = @()
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                $words += @{ text = $w.Text; x = [int]$r.X; y = [int]$r.Y; w = [int]$r.Width; h = [int]$r.Height }
            }
            $lines += @{ text = $ln.Text; words = $words }
        }
        @{ ok = $true; text = $res.Text; lines = $lines } | ConvertTo-Json -Depth 4 -Compress
    } catch {
        @{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress
    }
}
"""


class _OcrWorker:
    """Warm persistent Windows.Media.Ocr worker so repeated OCR calls complete in ~100ms."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._script_path: Path | None = None

    def _ensure_proc(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if self._script_path is None or not self._script_path.exists():
            script_file = Path(tempfile.gettempdir()) / f"kai_ocr_worker_{os.getpid()}.ps1"
            script_file.write_text(_OCR_PS_SCRIPT, encoding="utf-8")
            self._script_path = script_file
        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(self._script_path),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return self._proc

    def recognize_path(self, img_path: Path) -> dict[str, Any]:
        if os.name != "nt":
            return {"ok": False, "error": "Windows OCR is only available on Windows."}
        with self._lock:
            for attempt in range(2):
                proc = self._ensure_proc()
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(str(img_path) + "\n")
                    proc.stdin.flush()
                    out_line = proc.stdout.readline()
                    if not out_line:
                        raise RuntimeError("OCR worker returned EOF")
                    parsed = json.loads(out_line)
                    if isinstance(parsed, dict):
                        return parsed
                    return {"ok": False, "error": "Unexpected OCR output"}
                except Exception as exc:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    self._proc = None
                    if attempt == 1:
                        return {"ok": False, "error": str(exc) or type(exc).__name__}
            return {"ok": False, "error": "OCR worker failed"}


_WORKER = _OcrWorker()


def _is_mostly_black(img: Image.Image) -> bool:
    sample = img.convert("L").resize((32, 32))
    extrema = sample.getextrema()
    if not extrema:
        return True
    # Reject both all-black captures and flat/blank solid-color DWM/UWP frames
    return extrema[1] <= 3 or (extrema[1] - extrema[0]) <= 8


def capture_window_image(hwnd: int, bounds: dict[str, int] | None = None) -> Image.Image | None:
    """Capture a specific window cleanly via PrintWindow (with mss screen-region fallback)."""
    if os.name != "nt" or not hwnd:
        return None
    try:
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        w = max(1, r - l)
        h = max(1, b - t)
    except Exception:
        if not bounds:
            return None
        l, t, r, b = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
        w, h = max(1, r - l), max(1, b - t)

    hwnd_dc = None
    mfc_dc = None
    save_dc = None
    bitmap = None
    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, w, h)
        save_dc.SelectObject(bitmap)
        # PW_RENDERFULLCONTENT = 2 renders Electron/DWM/WebView2 windows cleanly
        ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
        if ok:
            bmpinfo = bitmap.GetInfo()
            bmpstr = bitmap.GetBitmapBits(True)
            img = Image.frombuffer(
                "RGB",
                (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
                bmpstr,
                "raw",
                "BGRX",
                0,
                1,
            )
            if not _is_mostly_black(img):
                return img
    except Exception:
        pass
    finally:
        try:
            if bitmap is not None:
                win32gui.DeleteObject(bitmap.GetHandle())
        except Exception:
            pass
        try:
            if save_dc is not None:
                save_dc.DeleteDC()
        except Exception:
            pass
        try:
            if mfc_dc is not None:
                mfc_dc.DeleteDC()
        except Exception:
            pass
        try:
            if hwnd_dc is not None:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass

    # Fallback: grab screen region via mss
    try:
        with mss.MSS() as sct:
            raw = sct.grab({"left": l, "top": t, "width": w, "height": h})
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        return None


def capture_desktop_image() -> Image.Image | None:
    try:
        with mss.MSS() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        try:
            from PIL import ImageGrab

            return ImageGrab.grab(all_screens=False)
        except Exception:
            return None


def ocr_image(img: Image.Image, *, offset_x: int = 0, offset_y: int = 0) -> dict[str, Any]:
    """Run Windows.Media.Ocr on a PIL image and return lines + screen-coordinate word boxes."""
    tmp_path = Path(tempfile.gettempdir()) / f"kai_ocr_{uuid.uuid4().hex[:8]}.png"
    try:
        img.save(tmp_path, format="PNG")
        res = _WORKER.recognize_path(tmp_path)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass

    if not res.get("ok"):
        return res

    lines_out: list[str] = []
    words_out: list[dict[str, Any]] = []
    for ln in res.get("lines") or []:
        ln_text = str(ln.get("text") or "").strip()
        if ln_text:
            lines_out.append(ln_text)
        for w in ln.get("words") or []:
            wx = int(w.get("x", 0)) + offset_x
            wy = int(w.get("y", 0)) + offset_y
            ww = int(w.get("w", 0))
            wh = int(w.get("h", 0))
            words_out.append(
                {
                    "text": str(w.get("text") or ""),
                    "bounds": [wx, wy, wx + ww, wy + wh],
                    "center": [wx + ww // 2, wy + wh // 2],
                }
            )

    return {
        "ok": True,
        "text": "\n".join(lines_out) if lines_out else str(res.get("text") or ""),
        "lines": lines_out,
        "words": words_out,
    }


def find_ocr_text_center(ocr_result: dict[str, Any], needle: str) -> tuple[int, int, str] | None:
    """Locate the screen center (cx, cy) of a word or multi-word phrase in OCR output."""
    import difflib

    q = " ".join((needle or "").strip().lower().split())
    if not q or not ocr_result.get("ok"):
        return None
    words = ocr_result.get("words") or []
    if not words:
        return None

    # Exact single word or token match
    q_tokens = q.split()
    if len(q_tokens) == 1:
        tok = q_tokens[0]
        for w in words:
            wt = str(w.get("text") or "").strip().lower()
            if wt == tok:
                cx, cy = w["center"]
                return int(cx), int(cy), w["text"]
        for w in words:
            wt = str(w.get("text") or "").strip().lower()
            if tok in wt:
                cx, cy = w["center"]
                return int(cx), int(cy), w["text"]
        best_ratio = 0.0
        best_word = None
        for w in words:
            wt = str(w.get("text") or "").strip().lower()
            ratio = difflib.SequenceMatcher(None, tok, wt).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_word = w
        if best_word is not None and best_ratio >= 0.84:
            cx, cy = best_word["center"]
            return int(cx), int(cy), best_word["text"]
    else:
        # Sliding window across adjacent OCR words
        for i in range(len(words) - len(q_tokens) + 1):
            window = words[i : i + len(q_tokens)]
            joined = " ".join(str(w.get("text") or "").strip().lower() for w in window)
            if joined == q or q in joined:
                xs = [w["bounds"][0] for w in window] + [w["bounds"][2] for w in window]
                ys = [w["bounds"][1] for w in window] + [w["bounds"][3] for w in window]
                cx = (min(xs) + max(xs)) // 2
                cy = (min(ys) + max(ys)) // 2
                return int(cx), int(cy), " ".join(str(w.get("text") or "") for w in window)
        best_ratio = 0.0
        best_win = None
        for i in range(len(words) - len(q_tokens) + 1):
            window = words[i : i + len(q_tokens)]
            joined = " ".join(str(w.get("text") or "").strip().lower() for w in window)
            ratio = difflib.SequenceMatcher(None, q, joined).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_win = window
        if best_win is not None and best_ratio >= 0.84:
            xs = [w["bounds"][0] for w in best_win] + [w["bounds"][2] for w in best_win]
            ys = [w["bounds"][1] for w in best_win] + [w["bounds"][3] for w in best_win]
            cx = (min(xs) + max(xs)) // 2
            cy = (min(ys) + max(ys)) // 2
            return int(cx), int(cy), " ".join(str(w.get("text") or "") for w in best_win)
    return None
