from smilepcb.keyboard_routing.bank_reflow_geometry import exit_orders


def test_group_fallback_keeps_first_success_order_first():
    orders = list(exit_orders([3, 1, 2, 0]))
    assert orders[0] == [3, 1, 2, 0]
    assert len(orders) == len({tuple(order) for order in orders})
    assert all(sorted(order) == [0, 1, 2, 3] for order in orders)


def test_group_fallback_is_bounded_for_long_bundles():
    order = list(range(61))
    candidates = list(exit_orders(order))
    assert len(candidates) <= 4
    assert candidates[0] == order
    assert all(sorted(candidate) == order for candidate in candidates)
    assert len(candidates) == 2
