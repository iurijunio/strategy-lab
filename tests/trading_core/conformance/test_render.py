from trading_core.conformance.compare import compare_trades
from trading_core.contracts.trades import ExitReason


def test_render_trade_difference_readable(sample):
    expected = sample.make()
    actual = sample.change("exit_reason", 0, int(ExitReason.STOP))
    result = compare_trades(expected, actual)
    text = result.render()
    assert text.splitlines()[0] == "not equal: trade 0 differs"
    assert "exit_reason: expected target, actual stop" in text
    assert "actual after: " in text
    assert "expected before" not in text


def test_render_side_and_timestamps_and_none_levels(sample):
    expected = sample.make()
    actual = sample.changes(("side", 1, 1), ("entry_ts", 1, "2026-01-05T09:11:00"))
    result = compare_trades(expected, actual)
    text = result.render()
    assert "entry_ts: expected 2026-01-05T09:10:00, actual 2026-01-05T09:11:00" in text
    assert "side: expected sell, actual buy" in text
    assert "stop=none target=none" in text


def test_render_level_difference_shows_none(sample):
    expected = sample.make()
    actual = sample.change("stop_price", 2, 1490)
    result = compare_trades(expected, actual)
    text = result.render()
    assert "stop_price: expected none, actual 1490" in text


def test_render_missing_and_extra(sample):
    expected = sample.make()
    missing = compare_trades(expected, sample.take(2))
    missing_text = missing.render()
    assert missing_text.splitlines()[0] == "not equal: missing trade at index 2"
    assert "missing trade 2: entry=2026-01-05T09:20:00" in missing_text
    assert " 3@1500->1510 signal " in missing_text
    extra = compare_trades(sample.take(2), expected)
    extra_text = extra.render()
    assert extra_text.splitlines()[0] == "not equal: extra trade at index 2"
    assert "extra trade 2: entry=2026-01-05T09:20:00" in extra_text


def test_render_overflow_and_group_and_ambiguous(sample):
    overflow = compare_trades(
        sample.make(), sample.to_trades(sample.columns(), overflow=True)
    ).render()
    assert overflow.splitlines()[0] == "not equal: overflow differs"
    ambiguous = compare_trades(
        sample.make(), sample.make(), expected_ambiguous_total=1
    ).render()
    assert "ambiguous_total: expected 1, actual 0" in ambiguous
    duplicate = compare_trades(
        sample.make(), sample.changes(("group_id", 2, 7))
    ).render()
    assert duplicate.splitlines()[0] == ("not equal: duplicate group_id at trade 2")
    assert "group_id: expected unique, actual 7" in duplicate


def test_render_money_total(sample):
    actual = sample.changes(
        ("gross", 0, sample.base["gross"][0] + 4e-7),
        ("gross", 1, sample.base["gross"][1] + 4e-7),
        ("gross", 2, sample.base["gross"][2] + 4e-7),
    )
    text = compare_trades(sample.make(), actual).render()
    assert "money totals differ" in text.splitlines()[0]
    assert "gross_total: expected 20.0" in text


def test_render_multiple_differences_lists_each(sample):
    actual = sample.changes(("entry_price", 1, 2001), ("mae", 1, -13))
    text = compare_trades(sample.make(), actual).render()
    assert "entry_price: expected 2000, actual 2001" in text
    assert "mae: expected -12, actual -13" in text


def test_render_non_finite_money_is_readable(sample):
    actual = sample.change("gross", 0, float("nan"))
    text = compare_trades(sample.make(), actual).render()
    assert "gross: expected 20.0, actual nan" in text


def test_render_uses_str(sample):
    result = compare_trades(sample.make(), sample.make())
    assert str(result) == "equal"


def test_render_is_short_for_terminal(sample):
    actual = sample.change("gross", 1, -9.0)
    text = compare_trades(sample.make(), actual).render()
    lines = text.splitlines()
    assert len(lines) <= 6
    assert max(len(line) for line in lines) < 200
    assert all("\n" not in line for line in lines)
