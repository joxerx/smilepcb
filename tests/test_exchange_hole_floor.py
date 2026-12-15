"""A minimal project still has a live KiCad hole rule at export time."""
import pytest
from smilepcb.keyboard_exchange import effective_hole_clearance_nm


def test_native_floor_is_mandatory_even_if_project_omits_default():
    assert effective_hole_clearance_nm(250, {}) == 250000
    assert effective_hole_clearance_nm(250, {'min_hole_clearance': .2}) == 250000
    assert effective_hole_clearance_nm(250, {'min_hole_clearance': .35}) == 350000


@pytest.mark.parametrize('bad',[None, '250', float('nan'), float('inf'), -1, True])
def test_reject_invalid_clearance_in_either_source(bad):
    with pytest.raises(ValueError):
        effective_hole_clearance_nm(bad, {'min_hole_clearance': .25})
    with pytest.raises(ValueError):
        effective_hole_clearance_nm(250, {'min_hole_clearance': bad})
