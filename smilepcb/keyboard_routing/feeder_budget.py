"""Opt-in MCU feeder search. Other local routers keep their time budgets."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic


_mode = ContextVar('feeder_budget', default=None)
_scout_until = ContextVar('scout_matrix_feeders', default=None)


@contextmanager
def planning(enabled, *, alternative=False, scout_until=None):
    token = _mode.set(bool(alternative) if enabled else None)
    scout_token = _scout_until.set(scout_until if enabled else None)
    try:
        yield
    finally:
        _scout_until.reset(scout_token)
        _mode.reset(token)


def enabled():
    return _mode.get() is not None


def defer_repair(missing, batch):
    """Only postpone the expensive blocker ladder after a failed joint attempt."""
    until = _scout_until.get()
    return (until is not None and monotonic() < until and len(missing) > 1 and batch is not None
            and batch.get('accepted') is False)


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
