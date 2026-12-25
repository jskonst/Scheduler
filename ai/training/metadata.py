import hashlib
import sys

from ai.training.corpus import DATA


def peak_memory_bytes():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("faults", wintypes.DWORD),
                ("peak", ctypes.c_size_t),
                ("rest", ctypes.c_size_t * 7),
            ]

        current = ctypes.windll.kernel32.GetCurrentProcess
        current.restype = wintypes.HANDLE
        counters = Counters()
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if read(current(), ctypes.byref(counters), ctypes.sizeof(counters)):
            return counters.peak
        return None
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def digest(files):
    result = hashlib.sha256()
    for path in sorted(files):
        result.update(path.name.encode())
        result.update(path.read_text(encoding="utf-8").encode())
    return result.hexdigest()


def corpus_digest():
    return digest(path for path in DATA.rglob("*") if path.suffix in {".txt", ".json", ".tsv"})
