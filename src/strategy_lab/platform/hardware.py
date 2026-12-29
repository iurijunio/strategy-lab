import os
from pathlib import Path

BYTES_PER_MEGABYTE = 1024 * 1024


def parse_meminfo_total(text: str) -> int:
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) != 3 or parts[2] != "kB":
                raise ValueError(f"Invalid MemTotal line: {line!r}")
            return int(parts[1]) * 1024
    raise ValueError("MemTotal line not found")


def parse_status_rss(text: str) -> int:
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) != 3 or parts[2] != "kB":
                raise ValueError(f"Invalid VmRSS line: {line!r}")
            return int(parts[1]) * 1024
    raise ValueError("VmRSS line not found")


def _read_linux_total_memory_bytes() -> int:
    text = Path("/proc/meminfo").read_text(encoding="utf-8")
    return parse_meminfo_total(text)


def _read_linux_process_memory_bytes() -> int:
    text = Path("/proc/self/status").read_text(encoding="utf-8")
    return parse_status_rss(text)


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.windll.kernel32
    _psapi = ctypes.windll.psapi
    _kernel32.GlobalMemoryStatusEx.argtypes = [
        ctypes.POINTER(_MemoryStatusEx),
    ]
    _kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    _psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
    _psapi.EmptyWorkingSet.restype = wintypes.BOOL

    def _read_windows_total_memory_bytes() -> int:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx failed")
        return int(status.ullTotalPhys)

    def _read_windows_process_memory_bytes() -> int:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        process = _kernel32.GetCurrentProcess()
        if not _psapi.GetProcessMemoryInfo(
            process, ctypes.byref(counters), counters.cb
        ):
            raise OSError("GetProcessMemoryInfo failed")
        return int(counters.WorkingSetSize)

    def _trim_windows_memory() -> None:
        process = _kernel32.GetCurrentProcess()
        if not _psapi.EmptyWorkingSet(process):
            raise OSError("EmptyWorkingSet failed")


def available_cores() -> int:
    counter = getattr(os, "process_cpu_count", None)
    count = counter() if counter is not None else None
    if count is None and hasattr(os, "sched_getaffinity"):
        count = len(os.sched_getaffinity(0))
    if count is None:
        count = os.cpu_count()
    return max(1, int(count or 1))


def total_memory_bytes() -> int:
    if os.name == "nt":
        return _read_windows_total_memory_bytes()
    return _read_linux_total_memory_bytes()


def process_memory_bytes() -> int:
    if os.name == "nt":
        return _read_windows_process_memory_bytes()
    return _read_linux_process_memory_bytes()


def trim_process_memory() -> None:
    if os.name == "nt":
        _trim_windows_memory()
        return
    import ctypes

    libc = ctypes.CDLL(None)
    trim = getattr(libc, "malloc_trim", None)
    if trim is None:
        return
    trim.argtypes = [ctypes.c_size_t]
    trim.restype = ctypes.c_int
    trim(0)
