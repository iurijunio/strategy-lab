import json
import sys


def main() -> int:
    payload = {
        "code": "usage_error",
        "message": "Invalid command or arguments.",
        "hint": "Run 'slab --help' for available commands.",
    }
    print(json.dumps(payload), file=sys.stderr)
    return 2
