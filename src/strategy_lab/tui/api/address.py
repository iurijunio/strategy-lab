from pathlib import Path

from strategy_lab.config.load import load_config

LOCAL_HOSTS = {"0.0.0.0": "127.0.0.1", "::": "::1"}


def api_base_url(root: Path) -> str:
    model = load_config(root, "api").model
    host = LOCAL_HOSTS.get(model.host, model.host)
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{model.port}"
