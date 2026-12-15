"""Candidate salvage tests for feeder repair's final incumbent recovery wave."""
from test_feeder_witness_lifecycle import Fixture, frame


def test_candidate_retries_only_partitions_still_open_after_first_recovery(monkeypatch):
    fixture = Fixture(monkeypatch)
    native_graph = __import__(
        'smilepcb.keyboard_routing.native_graph', fromlist=['route_components'])
    route = native_graph.route_components
    owner_attempts = []

    def recover_once_more(board, router, requested, **kwargs):
        if fixture.owner in requested:
            owner_attempts.append(set(requested))
            if len(owner_attempts) == 1:
                return 0
        return route(board, router, requested, **kwargs)

    monkeypatch.setattr(native_graph, 'route_components', recover_once_more)
    history = fixture.run()

    assert history[0]['accepted'] is True
    assert history[0]['after'] == {}
    assert owner_attempts == [{fixture.owner}, {fixture.owner}]
    assert frame(fixture.board)['tracks']['owner-restored']['net'] == fixture.owner
    assert fixture.scope_after == fixture.scope_before
