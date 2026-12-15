"""Reproduce near-boundary USB and saved-board checks without native CAD."""
import subprocess

import pytest

from smilepcb.stm32 import route
from smilepcb import usb_policy


def test_usb_candidate_keeps_time_for_tuning_without_extending_optional_search():
    corridor, finish = usb_policy.usb_trial_limits(10, 70)
    # A two-second optional search and another 2.1 s for routing and proof.
    assert corridor <= 12
    assert finish > 14.1
    assert finish < 70


def test_usb_candidate_never_renews_a_nearly_expired_parent_budget():
    corridor, finish = usb_policy.usb_trial_limits(10, 11)
    assert 10 < corridor < finish <= 11


def test_intermediate_checks_can_finish_after_two_minutes(tmp_path):
    def run(project, target, name, *, timeout_s):
        if timeout_s <= 123:
            raise subprocess.TimeoutExpired('kicad-cli', timeout_s)
        return {'drc': {'unconnected_items': 1}}
    assert route.ordered_checks(tmp_path, tmp_path / 'checks', run)['drc']['unconnected_items'] == 1


def test_an_unfinished_check_cannot_trigger_copper_recovery(tmp_path):
    def run(project, target, name, *, timeout_s):
        raise subprocess.TimeoutExpired('kicad-cli', timeout_s)
    with pytest.raises(route.UnfinishedBoardCheck) as exc:
        route.ordered_checks(tmp_path, tmp_path / 'checks', run)
    assert isinstance(exc.value.__cause__, subprocess.TimeoutExpired)
