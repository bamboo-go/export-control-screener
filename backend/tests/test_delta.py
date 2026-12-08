from app.screening.delta import DELTA_ESCALATED, DELTA_NEW_HIT, PreviousState, detect_deltas


def types(ds):
    return sorted(d.delta_type for d in ds)


def test_first_scan_hit_is_new_hit_and_escalated():
    assert types(detect_deltas(None, "HIGH", 0.9, [1])) == [DELTA_ESCALATED, DELTA_NEW_HIT]


def test_first_scan_no_hit_has_no_delta():
    assert detect_deltas(None, "NONE", 0.0, []) == []


def test_same_hit_again_is_not_a_delta():
    prev = PreviousState("HIGH", 0.9, frozenset({1}))
    assert detect_deltas(prev, "HIGH", 0.92, [1]) == []


def test_new_entry_with_same_status_is_new_hit_only():
    prev = PreviousState("MEDIUM", 0.7, frozenset({1}))
    ds = detect_deltas(prev, "MEDIUM", 0.7, [1, 2])
    assert types(ds) == [DELTA_NEW_HIT] and ds[0].new_entry_ids == (2,)


def test_medium_to_high_is_escalated_only():
    prev = PreviousState("MEDIUM", 0.7, frozenset({1}))
    assert types(detect_deltas(prev, "HIGH", 0.9, [1])) == [DELTA_ESCALATED]


def test_improvement_is_not_notified():
    prev = PreviousState("HIGH", 0.9, frozenset({1}))
    assert detect_deltas(prev, "NONE", 0.1, []) == []
