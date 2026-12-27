import ipaddress
import re

_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")
_PORT = re.compile(r"[0-9]{1,5}")


def is_ip_or_localhost(value: str) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if value == "localhost":
        return True
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def is_valid_origin(value: str) -> bool:
    return parse_origin(value) is not None


def parse_origin(value: str) -> tuple[str, str, int | None] | None:
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    if value == "null" or "*" in value or any(ch in value for ch in "?#@ \\"):
        return None
    if value.startswith("http://"):
        scheme, rest = "http", value[len("http://") :]
    elif value.startswith("https://"):
        scheme, rest = "https", value[len("https://") :]
    else:
        return None
    if not rest or "/" in rest:
        return None
    if rest.startswith("["):
        return _parse_bracket_host(scheme, rest)
    host, sep, port_text = rest.partition(":")
    if sep and not is_valid_port(port_text):
        return None
    if not _host_ok(host):
        return None
    return scheme, host.lower(), int(port_text) if sep else None


def _parse_bracket_host(scheme: str, rest: str) -> tuple[str, str, int | None] | None:
    end = rest.find("]")
    if end == -1:
        return None
    host = rest[1:end]
    try:
        ipaddress.IPv6Address(host)
    except ValueError:
        return None
    tail = rest[end + 1 :]
    if not tail:
        return scheme, host.lower(), None
    if not tail.startswith(":"):
        return None
    port_text = tail[1:]
    if not is_valid_port(port_text):
        return None
    return scheme, host.lower(), int(port_text)


def is_valid_port(text: str) -> bool:
    if _PORT.fullmatch(text) is None:
        return False
    if len(text) > 1 and text.startswith("0"):
        return False
    number = int(text)
    return 1 <= number <= 65535


def _host_ok(host: str) -> bool:
    if _HOST.fullmatch(host) is None or ".." in host:
        return False
    labels = host.split(".")
    if any(label.startswith("-") or label.endswith("-") for label in labels):
        return False
    if all(ch.isdigit() or ch == "." for ch in host):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return False
    return True
