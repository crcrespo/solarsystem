import numpy as np

from solar_atlas.detail import AdaptiveDetail


def sample(controller, cost, start=1.):
    for i in range(30):
        controller.observe(cost, start+i*.11)
    return controller.update(start+3.2)


def test_detail_grows_with_headroom_and_never_exceeds_available_objects():
    control = AdaptiveDetail(140000)
    assert sample(control, 4.)
    assert control.count == 140000
    assert not sample(control, 4., 6.)


def test_detail_reduces_work_before_missing_60fps_and_reserves_margin():
    control = AdaptiveDetail(1000000)
    assert np.isclose(control.budget_ms, 1000/60*.7)
    # 13 ms is already faster than 60 FPS, but leaves too little interaction margin.
    assert sample(control, 13.)
    assert control.count == 96000
    previous = control.count
    assert sample(control, 40., 6.)
    assert control.count == previous//2


def test_idle_stale_samples_single_spike_and_invalid_samples_do_not_reduce_detail():
    control = AdaptiveDetail(120000)
    for i in range(30):
        control.observe(100 if i == 15 else 5, 1+i*.11)
    assert not control.update(4.2)
    assert control.count == 120000
    assert not control.update(10)
    old = len(control.samples)
    for value in (float("nan"), float("inf"), -1, 0):
        control.observe(value, 10)
    assert len(control.samples) == old


def test_filters_empty_catalog_and_settling_period_are_bounded():
    control = AdaptiveDetail(1000000)
    control.set_maximum(0, 3.)
    assert control.count == 0
    assert not sample(control, 100., 4.)
    control.set_maximum(7, 9.)
    assert control.count == 7
    control.observe(1000., 9.1)
    assert not control.samples
    assert not sample(control, 100., 10.)
    assert control.count == 7


def test_recovered_cheaper_view_can_resume_loading_more_objects():
    control = AdaptiveDetail(1000000)
    sample(control, 25.)
    previous_ceiling = control.ceiling
    sample(control, 2., 6.)
    sample(control, 2., 10.)
    sample(control, 2., 14.)
    sample(control, 2., 18.)
    sample(control, 2., 22.)
    sample(control, 2., 26.)
    assert control.count > previous_ceiling


def test_temporary_contention_does_not_permanently_cap_a_view_with_fixed_overhead():
    control = AdaptiveDetail(1000000)
    sample(control, 25.)
    ceiling = control.ceiling
    for start in (6., 10., 14., 18., 22., 26., 30.):
        sample(control, 9., start)
    assert control.count > ceiling
