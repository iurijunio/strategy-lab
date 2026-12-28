import json
import shutil
import threading
import time
from types import SimpleNamespace

import httpx

from queue_support import api_server, client_for, free_port

from strategy_lab.config.paths import project_root


def _prepare_server_root(source, target):
    shutil.copytree(source, target)
    defaults_api = project_root() / "configs" / "defaults" / "api.json"
    shutil.copyfile(defaults_api, target / "configs" / "defaults" / "api.json")
    port = free_port()
    (target / "configs" / "api.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": port}),
        encoding="utf-8",
    )
    return f"http://127.0.0.1:{port}"


def test_health_answers_quickly_while_one_line_opens(tmp_path, api_multi):
    target = tmp_path / "server"
    base_url = _prepare_server_root(api_multi.root, target)
    line_id = api_multi.lines[0]["id"]
    url = f"{base_url}/api/v1/searches/{api_multi.task_id}/lines/{line_id}"
    project = SimpleNamespace(root=target)
    with api_server(tmp_path, project, base_url, mode="idle", interval=1.0):
        result = {}
        started = threading.Event()

        def open_line_request():
            started.set()
            begin = time.monotonic()
            try:
                response = httpx.get(url, timeout=60.0, trust_env=False)
                result["status"] = response.status_code
                result["text"] = response.text
            except Exception as exc:
                result["error"] = repr(exc)
            finally:
                result["elapsed"] = time.monotonic() - begin

        thread = threading.Thread(target=open_line_request)
        thread.start()
        latencies = []
        try:
            assert started.wait(5.0)
            time.sleep(0.3)
            with client_for(base_url) as client:
                deadline = time.monotonic() + 60.0
                while thread.is_alive() and time.monotonic() < deadline:
                    begin = time.monotonic()
                    health = client.get("/api/v1/health")
                    elapsed = time.monotonic() - begin
                    assert health.status_code == 200
                    assert health.json()["status"] == "ok"
                    latencies.append(elapsed)
                    assert elapsed < 1.0
                    time.sleep(0.02)
        finally:
            thread.join(60.0)
        assert not thread.is_alive()
        assert "error" not in result, result.get("error")
        assert result["status"] == 200, result.get("text")
        assert result["elapsed"] > 0.5
        assert latencies
