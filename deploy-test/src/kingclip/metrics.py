"""运行指标：耗时、内存、帧数。不依赖 psutil。"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from dataclasses import dataclass, field


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def peak_rss_mb() -> float:
    """返回当前进程峰值物理内存占用（MB）。平台不支持时返回 -1。"""
    if sys.platform == "win32":
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        try:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            func = psapi.GetProcessMemoryInfo
            # 必须声明 argtypes，否则 64 位句柄会被截断成 32 位导致调用失败
            func.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters), ctypes.c_ulong]
            func.restype = ctypes.c_int
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ok = func(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb)
        except OSError:
            return -1.0
        if not ok:
            return -1.0
        return round(counters.PeakWorkingSetSize / (1024 * 1024), 1)
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024 if sys.platform == "darwin" else 1024 * 1024
        return round(usage / divisor, 1)
    except Exception:  # pragma: no cover - 非主流平台兜底
        return -1.0


@dataclass
class RunMetrics:
    """一次分析的运行时指标。"""

    started_at: float = field(default_factory=time.perf_counter)
    frames_sampled: int = 0
    frames_gated_out: int = 0
    frames_ocred: int = 0
    ocr_ms_total: float = 0.0
    decode_ms_total: float = 0.0
    video_duration_sec: float = 0.0

    def stop(self) -> None:
        pass

    def as_dict(self) -> dict:
        elapsed = time.perf_counter() - self.started_at
        realtime_factor = (
            round(self.video_duration_sec / elapsed, 2) if elapsed > 0 else 0.0
        )
        return {
            "elapsed_sec": round(elapsed, 2),
            "frames_sampled": self.frames_sampled,
            "frames_gated_out": self.frames_gated_out,
            "frames_ocred": self.frames_ocred,
            "ocr_avg_ms": (
                round(self.ocr_ms_total / self.frames_ocred, 1)
                if self.frames_ocred
                else 0.0
            ),
            "ocr_total_ms": round(self.ocr_ms_total, 1),
            "peak_memory_mb": peak_rss_mb(),
            "cpu_count": os.cpu_count(),
            "realtime_factor": realtime_factor,
        }
