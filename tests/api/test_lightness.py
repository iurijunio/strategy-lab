import json
import shutil
import subprocess
import sys
from pathlib import Path

from strategy_lab.config.paths import project_root

ROOT = project_root()
CHILD = r"""
import json, sys, time
from pathlib import Path

root = Path(sys.argv[1])
from fastapi.testclient import TestClient
from strategy_lab import api_entry
from strategy_lab.api.app import create_app
from strategy_lab.api import server

app = create_app(root)
headers = {"X-Slab-Client": "1"}
with TestClient(app, base_url="http://127.0.0.1") as client:
    headers = {"X-Slab-Client": "1", "Content-Type": "application/json"}
    sheet = json.loads(
        (root / "configs" / "defaults" / "instruments" / "win.json").read_text(
            encoding="utf-8"
        )
    )
    sheet["source_folder"] = "WDO_N"
    sheet["source_symbol"] = "WDO$N"
    statuses = {
        "health": client.get("/api/v1/health").status_code,
        "device": client.get("/api/v1/device").status_code,
        "usage": client.get("/api/v1/usage").status_code,
        "configs": client.get("/api/v1/configs").status_code,
        "config": client.get("/api/v1/config?name=device").status_code,
        "schema": client.get("/api/v1/config/schema?name=device").status_code,
        "patch": client.patch(
            "/api/v1/config?name=device",
            json={"changes": {"max_parallel_jobs": 2}},
            headers=headers,
        ).status_code,
        "reset": client.post(
            "/api/v1/config/reset?name=device", json={}, headers=headers
        ).status_code,
        "strategies": client.get("/api/v1/strategies").status_code,
        "plan": client.post(
            "/api/v1/searches/plan",
            json={"strategy": "channel_breakout", "instrument": "win"},
            headers=headers,
        ).status_code,
        "worker": client.get("/api/v1/worker").status_code,
        "post_worker": client.post(
            "/api/v1/worker", json={}, headers=headers
        ).status_code,
        "searches": client.post(
            "/api/v1/searches",
            json={
                "strategy": "channel_breakout",
                "instrument": "win",
                "run": False,
            },
            headers=headers,
        ).status_code,
        "jobs": client.get("/api/v1/jobs").status_code,
        "job": client.get("/api/v1/jobs/1").status_code,
        "pause": client.post(
            "/api/v1/jobs/999/pause", json={}, headers=headers
        ).status_code,
        "resume": client.post(
            "/api/v1/jobs/999/resume", json={}, headers=headers
        ).status_code,
        "cancel": client.post(
            "/api/v1/jobs/999/cancel", json={}, headers=headers
        ).status_code,
        "delete": client.delete(
            "/api/v1/jobs/999", headers=headers
        ).status_code,
        "instruments": client.get("/api/v1/instruments").status_code,
        "create_instrument": client.post(
            "/api/v1/instruments",
            json={"instrument": "wdo", "sheet": sheet, "ranges_from": "win"},
            headers=headers,
        ).status_code,
        "patch_instrument": client.patch(
            "/api/v1/config?name=instruments/wdo",
            json={"changes": {"holdout_months": 2}},
            headers=headers,
        ).status_code,
        "files": client.get("/api/v1/instruments/win/files").status_code,
        "upload_bad_name": client.post(
            "/api/v1/instruments/win/files",
            params={"name": "Bad"},
            content=b"",
            headers={
                "X-Slab-Client": "1",
                "Content-Type": "application/vnd.apache.parquet",
            },
        ).status_code,
        "delete_file": client.delete(
            "/api/v1/instruments/win/files/missing", headers=headers
        ).status_code,
        "openapi": client.get("/openapi.json").status_code,
    }
bad = sorted(
    name
    for name in list(sys.modules)
    if name in {"numba", "llvmlite", "ribs", "duckdb"}
    or name.startswith(("numba.", "llvmlite.", "ribs.", "duckdb."))
    or name == "strategy_lab.cli"
    or name.startswith("strategy_lab.cli.")
)
result_statuses = {
    "lines": client.get("/api/v1/searches/999/lines").status_code,
    "line_bad": client.get("/api/v1/searches/999/lines/bad").status_code,
    "families": client.get("/api/v1/searches/999/families").status_code,
    "family_lines": client.get(
        "/api/v1/searches/999/families/M1-0/lines"
    ).status_code,
    "redo_families": client.post(
        "/api/v1/searches/999/families", json={}, headers=headers
    ).status_code,
    "attempts": client.get("/api/v1/attempts").status_code,
    "delete_empty": client.post(
        "/api/v1/attempts/delete", json={}, headers=headers
    ).status_code,
    "delete_unconfirmed": client.post(
        "/api/v1/attempts/delete",
        json={"strategy": "x"},
        headers=headers,
    ).status_code,
    "delete_instrument": client.delete(
        "/api/v1/instruments/wdo", headers=headers
    ).status_code,
    "delete_missing_instrument": client.delete(
        "/api/v1/instruments/missing", headers=headers
    ).status_code,
}

def wait_op(operation_id):
    for _ in range(600):
        answer = client.get(f"/api/v1/operations/{operation_id}")
        if answer.status_code != 200:
            return answer.status_code
        if answer.json()["state"] != "running":
            return 200
        time.sleep(0.01)
    return 0

import_answer = client.post(
    "/api/v1/candles/win/import", json={}, headers=headers
)
op_import = import_answer.json().get("id")
import_state = wait_op(op_import) if op_import else import_answer.status_code
verify_answer = client.post(
    "/api/v1/candles/win/verify", json={}, headers=headers
)
op_verify = verify_answer.json().get("id")
verify_state = wait_op(op_verify) if op_verify else verify_answer.status_code
candle_statuses = {
    "candles": client.get("/api/v1/candles").status_code,
    "import": import_answer.status_code,
    "import_state": import_state,
    "verify": verify_answer.status_code,
    "verify_state": verify_state,
    "operation": (
        client.get(f"/api/v1/operations/{op_import}").status_code
        if op_import
        else 0
    ),
    "operation_missing": client.get("/api/v1/operations/op-999").status_code,
    "operation_bad": client.get("/api/v1/operations/bad").status_code,
    "delete": client.delete(
        "/api/v1/candles/win", headers={"X-Slab-Client": "1"}
    ).status_code,
}
heavy = sorted(
    name
    for name in list(sys.modules)
    if name in {"numba", "llvmlite", "ribs"}
    or name.startswith(("numba.", "llvmlite.", "ribs."))
    or name == "strategy_lab.cli"
    or name.startswith("strategy_lab.cli.")
)
print(
    "LIGHT:"
    + json.dumps(
        {
            "statuses": statuses,
            "bad": bad,
            "result_statuses": result_statuses,
            "candle_statuses": candle_statuses,
            "heavy": heavy,
        }
    )
)
"""


def test_api_open_and_endpoints_load_no_heavy_or_cli_modules(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        ROOT / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [line for line in result.stdout.splitlines() if line.startswith("LIGHT:")]
    assert marker, result.stdout
    answer = json.loads(marker[-1][len("LIGHT:") :])
    assert answer["statuses"] == {
        "health": 200,
        "device": 200,
        "usage": 200,
        "configs": 200,
        "config": 200,
        "schema": 200,
        "patch": 200,
        "reset": 200,
        "strategies": 200,
        "plan": 200,
        "worker": 200,
        "post_worker": 200,
        "searches": 200,
        "jobs": 200,
        "job": 200,
        "pause": 404,
        "resume": 404,
        "cancel": 404,
        "delete": 404,
        "instruments": 200,
        "create_instrument": 201,
        "patch_instrument": 200,
        "files": 200,
        "upload_bad_name": 400,
        "delete_file": 404,
        "openapi": 200,
    }
    assert answer["bad"] == []
    assert answer["result_statuses"] == {
        "lines": 404,
        "line_bad": 404,
        "families": 404,
        "family_lines": 404,
        "redo_families": 404,
        "attempts": 200,
        "delete_empty": 400,
        "delete_unconfirmed": 409,
        "delete_instrument": 200,
        "delete_missing_instrument": 404,
    }
    assert answer["candle_statuses"] == {
        "candles": 200,
        "import": 202,
        "import_state": 200,
        "verify": 202,
        "verify_state": 200,
        "operation": 200,
        "operation_missing": 404,
        "operation_bad": 404,
        "delete": 404,
    }
    assert answer["heavy"] == []
