from strategy_lab.errors import SlabError


def test_slab_error_details_never_replace_core_fields():
    error = SlabError(
        "original_code",
        "original message",
        "original hint",
        file="file.json",
        field="name",
        line=4,
        details={
            "code": "replaced",
            "message": "replaced",
            "hint": "replaced",
            "file": "replaced",
            "field": "replaced",
            "line": 99,
            "extra": 7,
        },
    )
    payload = error.to_dict()
    assert payload["code"] == "original_code"
    assert payload["message"] == "original message"
    assert payload["hint"] == "original hint"
    assert payload["file"] == "file.json"
    assert payload["field"] == "name"
    assert payload["line"] == 4
    assert payload["extra"] == 7
