"""Supply ownership and rollback at the joint outlet boundary."""
from copy import deepcopy
from types import SimpleNamespace
import time

import pytest

from smilepcb.keyboard_routing import controller_recovery as recovery
from smilepcb.keyboard_routing.supply_escape import escape_with_supply


def test_only_owned_closed_rails_are_offered_and_a_failed_search_is_atomic(monkeypatch):
    objects = {
        name: {"net": net, "locked": name == "locked", "class": "PCB_TRACK"}
        for name, net in (("soft", "+rail"), ("unrelated", "+aux"), ("locked", "+rail"),
                          ("fixed", "DATA"), ("unowned", "+rail"), ("return", "GND"))
    }
    original = deepcopy(objects)
    items = [SimpleNamespace(m_Uuid=SimpleNamespace(AsString=lambda name=name: name)) for name in objects]
    board = SimpleNamespace(GetTracks=lambda: items, BuildConnectivity=lambda: None,
                            Delete=lambda item: objects.pop(item.m_Uuid.AsString()))

    def rollback(board, frame, copies):
        objects.clear()
        objects.update(copies)

    helpers = SimpleNamespace(snapshot=lambda board: {"tracks": deepcopy(objects), "footprints": {}},
                              copy_tracks=lambda board: deepcopy(objects), partitions=lambda *args: [],
                              restore_tracks=rollback)
    monkeypatch.setattr(recovery, "_tools", lambda: helpers)

    def rejected(deadline):
        assert objects.keys() == original.keys() - {"soft"}
        objects["trial"] = {}
        return {"accepted": False, "reason": "blocked"}

    proof = {}
    kw = dict(closed={"nets": {"+rail": {}, "DATA": {}, "GND": {}}}, run=rejected,
              deadline=time.monotonic() + 40, proof=proof)
    assert escape_with_supply(board, {}, owned=objects.keys() - {"unowned"}, **kw) is None
    assert proof["reason"] == "blocked" and not proof["accepted"]
    assert objects == original
    with pytest.raises(ValueError, match="Stale"):
        escape_with_supply(board, {}, owned={"missing"}, **kw)
    assert objects == original
