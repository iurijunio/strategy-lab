from dataclasses import dataclass, fields


@dataclass(frozen=True, slots=True)
class RoundSummary:
    round_key: str
    end_reason: str
    tests: int
    discarded_tests: int
    tests_with_good_region: int
    good_region_count: int
    stored_region_count: int
    lines: int
    lines_to_scan: int
    elapsed_seconds: float
    last_find_test: int | None
    find_count: int
    regions_evaluated: int
    tests_without_acceptable_region: int
    sharpe_count: int
    sharpe_mean: float | None
    sharpe_variance: float | None
    sharpe_best: float | None

    def to_dict(self):
        return {field.name: getattr(self, field.name) for field in fields(self)}


def _optional_float(value):
    return None if value is None else float(value)


def build_summary(result, lines):
    return RoundSummary(
        round_key=result.round_key,
        end_reason=result.end_reason,
        tests=int(result.tests),
        discarded_tests=int(result.discarded_tests),
        tests_with_good_region=int(result.tests_with_good_region),
        good_region_count=int(result.good_region_count),
        stored_region_count=int(result.stored_region_count),
        lines=len(lines),
        lines_to_scan=int(sum(1 for line in lines if line.to_scan)),
        elapsed_seconds=float(result.elapsed_seconds),
        last_find_test=(
            None if result.last_find_test is None else int(result.last_find_test)
        ),
        find_count=int(result.find_count),
        regions_evaluated=int(result.regions_evaluated),
        tests_without_acceptable_region=int(result.tests - result.sharpe_count),
        sharpe_count=int(result.sharpe_count),
        sharpe_mean=_optional_float(result.sharpe_mean),
        sharpe_variance=_optional_float(result.sharpe_variance),
        sharpe_best=_optional_float(result.sharpe_best),
    )
