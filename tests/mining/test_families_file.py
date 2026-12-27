import copy
import json

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.mining.families.family_file import (
    FAMILY_FORMAT_VERSION,
    family_file_path,
    read_family_file,
    write_family_file,
)

def sample_document():
    return {
        "schema_version": FAMILY_FORMAT_VERSION,
        "timeframe": "M5",
        "min_equal_trades": 0.7,
        "line_count": 2,
        "families": [
            {
                "id": "M5-0",
                "timeframe": "M5",
                "rounds": [1, 2],
                "directions": ["long", "short"],
                "stop_types": ["points", "percent"],
                "target_types": ["stop_multiple"],
                "exit_modes": ["opposite_signal", "no_signal_exit"],
                "lines": 2,
                "best_fr": 7.0,
                "median_fr": 6.5,
                "ranges_to_test": {
                    "parameters": {
                        "channel_period": {"min": 5, "max": 8},
                        "offset_ticks": {"min": 2, "max": 4},
                    },
                    "stop": {
                        "points": {"min": 100, "max": 100},
                        "percent": {"min": 0.5, "max": 0.5},
                    },
                    "target": {"min": 1.5, "max": 2.0},
                },
                "windows": [
                    {"start": "09:00", "end": "10:00", "close": "10:00"},
                    {"start": "10:00", "end": "11:00", "close": "11:30"},
                ],
                "weekday_groups": [["mon", "tue"], ["wed"]],
                "cover_line_id": "1-0",
                "line_ids": ["1-0", "2-5"],
            }
        ],
    }

def test_write_and_read_family_file(tmp_path):
    folder = tmp_path / "search"
    folder.mkdir()
    document = sample_document()
    path = write_family_file(folder, "M5", document)
    assert path == family_file_path(folder, "M5")
    assert path.name == "M5.families.json"
    assert read_family_file(folder, "M5") == document
    first = path.read_bytes()
    write_family_file(folder, "M5", copy.deepcopy(document))
    assert path.read_bytes() == first
    assert [item.name for item in folder.iterdir()] == ["M5.families.json"]

def test_failed_atomic_write_keeps_older_file(tmp_path, monkeypatch):
    folder = tmp_path / "search"
    folder.mkdir()
    path = write_family_file(folder, "M5", sample_document())
    older = path.read_bytes()
    changed = sample_document()
    changed["min_equal_trades"] = 0.6

    def fail_replace(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(
        "strategy_lab.mining.families.family_file.os.replace", fail_replace
    )
    with pytest.raises(SlabError) as info:
        write_family_file(folder, "M5", changed)
    assert info.value.code == "internal_error"
    assert path.read_bytes() == older
    assert [item.name for item in folder.iterdir()] == ["M5.families.json"]

def test_missing_family_file_has_stable_error(tmp_path):
    folder = tmp_path / "search"
    folder.mkdir()
    with pytest.raises(SlabError) as info:
        read_family_file(folder, "M5")
    assert info.value.code == "family_file_not_found"
    assert info.value.hint

def test_unknown_version_is_refused(tmp_path):
    folder = tmp_path / "search"
    folder.mkdir()
    for version in (2, 0, -1):
        document = sample_document()
        document["schema_version"] = version
        family_file_path(folder, "M5").write_text(
            json.dumps(document), encoding="utf-8"
        )
        with pytest.raises(SlabError) as info:
            read_family_file(folder, "M5")
        assert info.value.code == "family_format_unsupported"
        assert info.value.file == str(family_file_path(folder, "M5"))

def damaged_documents():
    bad_json = ["", "{", "[]", '{"schema_version": 1, "x": NaN}']
    documents = []
    for text in bad_json:
        documents.append(("json", text))
    wrong_version = sample_document()
    wrong_version["schema_version"] = "1"
    documents.append(("version type", json.dumps(wrong_version)))
    wrong_timeframe = sample_document()
    wrong_timeframe["timeframe"] = "M15"
    documents.append(("timeframe mismatch", json.dumps(wrong_timeframe)))
    wrong_limit = sample_document()
    wrong_limit["min_equal_trades"] = 1.5
    documents.append(("bad limit", json.dumps(wrong_limit)))
    missing_field = sample_document()
    del missing_field["families"][0]["ranges_to_test"]
    documents.append(("missing field", json.dumps(missing_field)))
    duplicate = sample_document()
    duplicate["families"][0]["line_ids"] = ["1-0", "1-0"]
    documents.append(("duplicate line", json.dumps(duplicate)))
    wrong_count = sample_document()
    wrong_count["line_count"] = 9
    documents.append(("line count", json.dumps(wrong_count)))
    wrong_range = sample_document()
    wrong_range["families"][0]["ranges_to_test"]["stop"]["points"]["min"] = 200
    documents.append(("range order", json.dumps(wrong_range)))
    wrong_stop = sample_document()
    del wrong_stop["families"][0]["ranges_to_test"]["stop"]["percent"]
    documents.append(("stop range mismatch", json.dumps(wrong_stop)))
    wrong_cover = sample_document()
    wrong_cover["families"][0]["cover_line_id"] = "2-5"
    documents.append(("cover", json.dumps(wrong_cover)))
    return documents

@pytest.mark.parametrize(
    "name,text", damaged_documents(), ids=[item[0] for item in damaged_documents()]
)
def test_damaged_family_file_is_refused(tmp_path, name, text):
    folder = tmp_path / "search"
    folder.mkdir()
    path = family_file_path(folder, "M5")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SlabError) as info:
        read_family_file(folder, "M5")
    assert info.value.code == "family_file_corrupted"
    assert info.value.file == str(path)
    assert info.value.hint

def test_invalid_timeframe_for_path_is_refused(tmp_path):
    for bad in ("", "5", "M0", "M1441", "M5/x"):
        with pytest.raises(ValueError):
            family_file_path(tmp_path, bad)
