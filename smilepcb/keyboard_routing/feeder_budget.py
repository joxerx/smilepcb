"""Opt-in MCU feeder search. Other local routers keep their time budgets."""
from contextlib import contextmanager
from contextvars import ContextVar


_mode = ContextVar('feeder_budget', default=None)


@contextmanager
def planning(enabled, *, alternative=False):
    token = _mode.set(bool(alternative) if enabled else None)
    try:
        yield
    finally:
        _mode.reset(token)


def enabled():
    return _mode.get() is not None


def stalled(previous, current):
    # Do not abandon the only legal pose, single-net recovery, or a fine
    # search which actually reduced the number of disconnected components.
    return _mode.get() is True and len(current) > 1 and previous == current


def configure(router, step):
    if enabled():
        # A finer lattice needs more trials. Keep the existing wall watchdog
        # as a backstop, not as the normal per-connection stopping condition.
        router.connection_expansions = 16384 if step >= 500000 else 32768
        router.search_budget_s = router.connection_budget_s = 30


def remaining(router, searches):
    cap = getattr(router, 'connection_expansions', None)
    if cap is None:
        return None
    return max(0, cap - sum(q['search'].get('expanded', 0) for q in searches))
