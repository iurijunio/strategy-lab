import gc

from strategy_lab.errors import SlabError
from strategy_lab.platform import hardware


def memory_limit_bytes(max_memory_mb: int) -> int:
    return int(max_memory_mb) * hardware.BYTES_PER_MEGABYTE


def over_memory_limit(max_memory_mb: int, memory_bytes: int | None = None) -> bool:
    current = (
        hardware.process_memory_bytes() if memory_bytes is None else int(memory_bytes)
    )
    return current > memory_limit_bytes(max_memory_mb)


def memory_error(max_memory_mb: int, memory_bytes: int) -> SlabError:
    used = int(memory_bytes) / hardware.BYTES_PER_MEGABYTE
    return SlabError(
        "memory_limit",
        f"Process memory {used:.1f} MB exceeds max_memory_mb {max_memory_mb} MB.",
        "Raise max_memory_mb in configs/device.json, or use fewer running tasks.",
    )


def release_memory() -> bool:
    gc.collect()
    try:
        hardware.trim_process_memory()
    except Exception:
        return False
    return True
