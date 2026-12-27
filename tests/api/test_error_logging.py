import logging
from pathlib import Path

from fastapi.testclient import TestClient

from strategy_lab.api.errors import log_unhandled_error
from strategy_lab.platform.bounded_log import BoundedLogStream

REPO_ROOT = Path(__file__).resolve().parents[2]
RELATIVE_FILE = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
ROUTE_MESSAGE = "Z" * 10000
MIDDLEWARE_MESSAGE = "M" * 10000

def route_boom():
    raise RuntimeError(ROUTE_MESSAGE)

ROUTE_LINE = route_boom.__code__.co_firstlineno + 1

def middleware_boom(raw):
    raise RuntimeError(MIDDLEWARE_MESSAGE)

MIDDLEWARE_LINE = middleware_boom.__code__.co_firstlineno + 1

def log_lines(caplog):
    prefix = "Unhandled error while serving API request"
    return [
        record.getMessage()
        for record in caplog.records
        if prefix in record.getMessage()
    ]

def assert_bounded_line(line):
    assert "\n" not in line and "\r" not in line
    assert len(line.encode("utf-8")) < 1500

def strip_test_frames(exc):
    traceback = exc.__traceback__
    while (
        traceback is not None
        and "test_error_logging" in traceback.tb_frame.f_code.co_filename
    ):
        traceback = traceback.tb_next
    exc.__traceback__ = traceback
    return exc

def test_route_error_logs_type_truncated_message_and_project_line(make_app, caplog):
    app = make_app()
    app.add_api_route("/api/v1/_test/boom", route_boom, methods=["GET"])
    with (
        caplog.at_level(logging.ERROR),
        TestClient(
            app, base_url="http://127.0.0.1", raise_server_exceptions=False
        ) as client,
    ):
        response = client.get("/api/v1/_test/boom")
    assert response.status_code == 500 and response.json()["code"] == "internal_error"
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert_bounded_line(line)
    assert "RuntimeError" in line
    assert "Z" * 200 in line and "Z" * 201 not in line
    assert line.endswith(f"{RELATIVE_FILE}:{ROUTE_LINE}")
    assert "Traceback" not in line

def test_middleware_error_logs_type_truncated_message_and_project_line(
    make_app, monkeypatch, caplog
):
    import strategy_lab.api.json_body as json_body

    monkeypatch.setattr(json_body, "parse_json_body", middleware_boom)
    app = make_app()
    with (
        caplog.at_level(logging.ERROR),
        TestClient(
            app, base_url="http://127.0.0.1", raise_server_exceptions=False
        ) as client,
    ):
        response = client.patch(
            "/api/v1/config",
            params={"name": "device"},
            content='{"changes": {}}',
            headers={
                "X-Slab-Client": "1",
                "Content-Type": "application/json",
            },
        )
        health = client.get("/api/v1/health")
    assert response.status_code == 500 and response.json()["code"] == "internal_error"
    assert health.status_code == 200
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert_bounded_line(line)
    assert "RuntimeError" in line
    assert "M" * 200 in line and "M" * 201 not in line
    assert line.endswith(f"{RELATIVE_FILE}:{MIDDLEWARE_LINE}")
    assert "Traceback" not in line

def test_control_characters_are_escaped_and_long_non_ascii_stays_bounded(
    make_app, caplog
):
    message = "first\nsecond\r\tthird\x00\u2028" + "😀" * 1000

    def boom():
        raise RuntimeError(message)

    app = make_app()
    app.add_api_route("/api/v1/_test/boom", boom, methods=["GET"])
    with (
        caplog.at_level(logging.ERROR),
        TestClient(
            app, base_url="http://127.0.0.1", raise_server_exceptions=False
        ) as client,
    ):
        response = client.get("/api/v1/_test/boom")
    assert response.status_code == 500
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert_bounded_line(line)
    assert "\\n" in line and "\\r" in line and "\\t" in line
    assert "\\x00" in line and "\\u2028" in line and "😀" in line
    assert "\x00" not in line and "\u2028" not in line
    assert "Traceback" not in line

def test_error_log_line_without_traceback_omits_location(caplog):
    with caplog.at_level(logging.ERROR):
        log_unhandled_error(RuntimeError("plain error"))
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert "RuntimeError: plain error" in line
    assert " at " not in line and "\n" not in line

def test_error_log_line_without_project_frame_uses_last_frame(tmp_path, caplog):
    script = tmp_path / "outside.py"
    script.write_text(
        "def fail():\n    raise ValueError('outside boom')\n", encoding="utf-8"
    )
    namespace = {}
    exec(compile(script.read_text(), str(script), "exec"), namespace)
    try:
        namespace["fail"]()
    except ValueError as exc:
        error = strip_test_frames(exc)
    with caplog.at_level(logging.ERROR):
        log_unhandled_error(error)
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert "ValueError: outside boom" in line
    assert line.endswith("outside.py:2")

def test_unreadable_messages_use_label_and_keep_type_and_location(caplog):
    class RaisingText(Exception):
        def __str__(self):
            raise RuntimeError("cannot format")

    class NonStringText(Exception):
        def __str__(self):
            return 123

    for error_type in (RaisingText, NonStringText):
        try:
            raise error_type("ignored")
        except error_type as exc:
            error = exc
        with caplog.at_level(logging.ERROR):
            log_unhandled_error(error)
        lines = log_lines(caplog)
        caplog.clear()
        assert len(lines) == 1
        line = lines[0]
        assert error_type.__name__ in line
        assert "<unprintable>" in line
        assert f"{RELATIVE_FILE}:" in line
        assert_bounded_line(line)

def test_type_name_is_escaped_and_limited(caplog):
    long_type = type("X" * 10000, (Exception,), {})
    try:
        raise long_type("long type")
    except long_type as exc:
        long_error = exc
    newline_type = type("Bad\nType\r", (Exception,), {})
    try:
        raise newline_type("newline type")
    except newline_type as exc:
        newline_error = exc
    with caplog.at_level(logging.ERROR):
        log_unhandled_error(long_error)
        log_unhandled_error(newline_error)
    lines = log_lines(caplog)
    assert len(lines) == 2
    assert "X" * 48 in lines[0] and "X" * 49 not in lines[0]
    assert_bounded_line(lines[0])
    assert "\n" not in lines[1] and "\r" not in lines[1]
    assert "Bad\\nType\\r" in lines[1]
    assert_bounded_line(lines[1])

def test_long_location_keeps_the_end(caplog):
    filename = "p" * 10000 + ".py"
    try:
        exec(compile("raise ValueError('long path')", filename, "exec"), {})
    except ValueError as exc:
        error = strip_test_frames(exc)
    with caplog.at_level(logging.ERROR):
        log_unhandled_error(error)
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert line.endswith("pppp.py:1")
    assert len(line.encode("utf-8")) < 1500

def test_surrogate_line_is_valid_utf8_in_bounded_log(tmp_path, capsys):
    log_path = tmp_path / "api.log"
    backup = tmp_path / "api.log.1"
    stream = BoundedLogStream(log_path, backup)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    api_logger = logging.getLogger("strategy_lab.api")
    old_handlers = list(api_logger.handlers)
    old_propagate = api_logger.propagate
    old_level = api_logger.level
    api_logger.handlers = [handler]
    api_logger.propagate = False
    api_logger.setLevel(logging.ERROR)
    try:
        log_unhandled_error(RuntimeError("\ud800" * 10))
        stream.flush()
    finally:
        api_logger.handlers = old_handlers
        api_logger.propagate = old_propagate
        api_logger.setLevel(old_level)
        handler.close()
        stream.close()
    captured = capsys.readouterr()
    assert "Logging error" not in captured.err
    text = log_path.read_bytes().decode("utf-8")
    lines = text.splitlines()
    assert len(lines) == 1
    assert "Unhandled error while serving API request" in lines[0]
    assert "\\ud800" in lines[0]

def test_venv_and_site_packages_frames_are_not_project_frames(
    tmp_path, monkeypatch, caplog
):
    import strategy_lab.api.errors as errors_module

    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / ".venv").mkdir()
    (project / "site-packages").mkdir()
    app_source = "def project_code():\n    dep()\n"
    app_file = project / "src" / "app.py"
    app_file.write_text(app_source, encoding="utf-8")
    monkeypatch.setattr(errors_module, "_PROJECT_ROOT", project)
    for relative in (".venv/dep.py", "site-packages/dep.py"):
        dep_file = project / relative
        dep_source = "def dep():\n    raise ValueError('boom')\n"
        dep_file.write_text(dep_source, encoding="utf-8")
        dep_namespace = {}
        exec(compile(dep_source, str(dep_file), "exec"), dep_namespace)
        app_namespace = {"dep": dep_namespace["dep"]}
        exec(compile(app_source, str(app_file), "exec"), app_namespace)
        try:
            app_namespace["project_code"]()
        except ValueError as exc:
            error = exc
        with caplog.at_level(logging.ERROR):
            log_unhandled_error(error)
        lines = log_lines(caplog)
        caplog.clear()
        assert len(lines) == 1
        assert lines[0].endswith("src/app.py:2")
        assert relative not in lines[0]

def test_worst_case_line_with_four_byte_characters_stays_bounded(caplog):
    emoji = "😀"
    error_type = type(emoji * 1000, (Exception,), {})
    filename = emoji * 1000 + ".py"
    namespace = {"Error": error_type, "text": emoji * 1000}
    try:
        exec(compile("raise Error(text)", filename, "exec"), namespace)
    except error_type as exc:
        error = strip_test_frames(exc)
    with caplog.at_level(logging.ERROR):
        log_unhandled_error(error)
    lines = log_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert_bounded_line(line)
    assert emoji * 48 in line and emoji * 200 in line
    assert emoji * 201 not in line
    assert line.encode("utf-8").decode("utf-8") == line
