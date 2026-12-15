"""Atomic replacement of provisional feeders and the controller return tree."""

import time

from .feeder_grid import Scene, negotiate
from .feeder_repair import matrix_pad_state
from .handoff import preserves_contacts
from .interface_launches import reserve_launches


def eligible_batch(missing, seconds_left):
    # A single unresolved feeder still benefits from the cheaper local repair.
    return len(missing) > 1 and seconds_left > 45


def _replace(board, cfg, ports, nets, deadline, proof, partitions, bridge=None):
    """Keep transient resolution state separate from the caller until admission."""
    from .grid_search import valid_plan
    from .matrix import KeyboardRouter
    from .power import connect_controller_return_tree

    started = time.monotonic()
    with reserve_launches(ports):
        router = KeyboardRouter(
            board,
            deadline=deadline,
            compact=True,
            track_width_nm=board.GetDesignSettings().m_TrackMinWidth or 150000,
        )
        router.port_policy = router.launch_policy
        # A third of the lane pitch, rounded up to a 12.5 micron raster.
        pitch = router.track_width + max(
            router.minimum_clearance, router.generation.foreign_copper_clearance_nm
        )
        step = ((pitch + 37499) // 37500) * 12500
        proof["step_nm"] = step
        routes, proof["passes"] = negotiate(
            Scene(router, ports, nets, step, bridge), min(deadline - 12, time.monotonic() + 26)
        )
        bridge_ids = set()
        for net, legs, vias in routes:
            first = len(router.added)
            if time.monotonic() >= deadline:
                raise TimeoutError("Feeder admission expired")
            if not valid_plan(router, legs, vias, net):
                raise ValueError(f"Native admission rejected feeder on {net}")
            for layer, points in legs:
                router.add_path(points, layer, net)
            for via in vias:
                router.add_via(via, net)
            if bridge and net == bridge["net"]:
                bridge_ids.update(router.added[first:])
        proof["matrix_after"] = matrix_pad_state(board, nets, deadline)["missing"]
        if proof["matrix_after"]:
            raise ValueError("Proposed feeders have incomplete physical contact")
        proof["matrix_s"] = time.monotonic() - started
        created = set(router.added) - bridge_ids
    with reserve_launches([port for port in ports if port["net"] not in nets]):
        returns = connect_controller_return_tree(board, cfg, deadline=deadline - 2, retain_groups=partitions)
        proof["returns"] = returns
        proof["bridge_ids"] = sorted(bridge_ids)
    return created


def attempt_batch(board, cfg, nets, ports, feeder_ids, return_ids, *, deadline):
    """Retire only current-phase additions with positively verified ownership.

    Never partially commit a better count. Verify pad partitions including
    incidental contacts outside the controller before publishing replacement IDs.
    """
    from smilepcb.native_worker import snapshot

    from .completion import pad_partitions
    from .conditional_geometry import copy_native_tracks

    before = snapshot(board)
    edits = feeder_ids | return_ids
    planes = set(cfg["plane_nets"])
    for uid in edits:
        item = before["tracks"].get(uid)
        if not item or item["locked"] or item["net"] not in (nets if uid in feeder_ids else planes):
            raise ValueError("Invalid ownership for simultaneous routing")
    copies = copy_native_tracks(board, edits)
    if set(copies) != edits:
        raise ValueError("Missing copper in feeder rollback frame")
    proof = {
        "accepted": False,
        "start": time.monotonic(),
        "old_feeders": len(feeder_ids),
        "old_returns": len(return_ids),
    }
    try:
        partitions = pad_partitions(board, deadline)
        for item in list(board.GetTracks()):
            if item.m_Uuid.AsString() in edits:
                board.Delete(item)
        board.BuildConnectivity()
        created = _replace(board, cfg, ports, nets, deadline, proof, partitions)
        split = proof["returns"].get("return_split")
        if split and deadline - time.monotonic() > 25:
            # Retry once with a different negotiation problem. No IDs or paths
            # from the rejected return tree are admitted to the second scene.
            proof["retry_after"] = {key: proof.pop(key) for key in ("returns", "passes", "matrix_s")}
            for item in list(board.GetTracks()):
                if item.m_Uuid.AsString() in created:
                    board.Delete(item)
            board.BuildConnectivity()
            created = _replace(board, cfg, ports, nets, deadline, proof, partitions, split)
        if not proof["returns"]["accepted"]:
            raise ValueError("Controller ground could not be restored")
        board.BuildConnectivity()
        after = snapshot(board)
        kept = set(before["tracks"]) - edits
        if (
            after["footprints"] != before["footprints"]
            or any(after["tracks"].get(k) != before["tracks"][k] for k in kept)
            or set(after["tracks"]) - kept
            != created | set(proof["returns"]["added_ids"]) | set(proof["bridge_ids"])
            or any(after["tracks"][k]["net"] not in nets or after["tracks"][k]["locked"] for k in created)
            or any(
                after["tracks"][k]["net"] not in planes or after["tracks"][k]["locked"]
                for k in proof["bridge_ids"] + proof["returns"]["added_ids"]
            )
        ):
            raise ValueError("Batch changed fixed copper or lost ownership")
        if not preserves_contacts(
            list(map(list, partitions)), list(map(list, pad_partitions(board, deadline)))
        ):
            raise ValueError("Batch split an existing physical contact")
        if matrix_pad_state(board, nets, deadline)["missing"]:
            raise ValueError("Return routing split the matrix")
        if time.monotonic() >= deadline:
            raise TimeoutError("Feeder proof expired")
        feeder_ids.clear()
        feeder_ids.update(created)
        proof.update(accepted=True, contacts_preserved=True, new_feeders=len(created))
    except (TimeoutError, ValueError) as error:
        proof["reason"] = str(error)
    finally:
        if not proof["accepted"]:
            for item in list(board.GetTracks()):
                uid = item.m_Uuid.AsString()
                if uid in edits or uid not in before["tracks"]:
                    board.Delete(item)
            for item in copies.values():
                board.Add(item)
            board.BuildConnectivity()
            if snapshot(board) != before:
                raise ValueError("Failed to restore feeder batch")
            proof["rolled_back"] = True
        proof["elapsed_s"] = time.monotonic() - proof.pop("start")
    return proof
