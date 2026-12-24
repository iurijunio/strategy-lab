import pytest

from strategy_lab.platform import hardware

MEMINFO = (
    "MemTotal:       16316484 kB\n"
    "MemFree:         8123456 kB\n"
    "MemAvailable:   12000000 kB\n"
)
STATUS = "Name:\tpython\nVmPeak:\t  900000 kB\nVmRSS:\t  123456 kB\nThreads:\t1\n"


def test_parse_meminfo_total_returns_bytes():
    assert hardware.parse_meminfo_total(MEMINFO) == 16316484 * 1024


@pytest.mark.parametrize(
    "text",
    [
        "",
        "MemFree: 2048 kB\n",
        "MemTotal: 2048 MB\n",
        "MemTotal: many kB\n",
        "MemTotal: 2048\n",
    ],
)
def test_parse_meminfo_total_rejects_invalid_text(text):
    with pytest.raises(ValueError):
        hardware.parse_meminfo_total(text)


def test_parse_status_rss_returns_bytes():
    assert hardware.parse_status_rss(STATUS) == 123456 * 1024


@pytest.mark.parametrize(
    "text",
    [
        "",
        "VmPeak: 4096 kB\n",
        "VmRSS: 4096 MB\n",
        "VmRSS: many kB\n",
        "VmRSS: 4096\n",
    ],
)
def test_parse_status_rss_rejects_invalid_text(text):
    with pytest.raises(ValueError):
        hardware.parse_status_rss(text)


def test_available_cores_is_positive():
    cores = hardware.available_cores()
    assert type(cores) is int
    assert cores >= 1


def test_real_machine_memory_values_are_positive():
    total = hardware.total_memory_bytes()
    rss = hardware.process_memory_bytes()
    assert type(total) is int and total > 0
    assert type(rss) is int and rss > 0
