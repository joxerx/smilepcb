"""Route the high-density fan-out and displaced local supply as one transaction."""
import time


def escape_with_supply(board, cfg, *, owned, closed, run, deadline, proof, usb_max_length_nm=...):
    from .controller_recovery import _tools
    from .interface_launches import reserve_launches

    tools = _tools()
    entry = tools.snapshot(board)
    tracks = entry["tracks"]
    closed_supply = {name for name in closed["nets"] if name.startswith("+")}
    if not set(owned) <= tracks.keys():
        raise ValueError("Stale compiled supply inventory")
    soft = {u for u in owned if tracks[u]["net"] in closed_supply
            and not tracks[u]["locked"] and tracks[u]["class"] in ("PCB_TRACK", "PCB_VIA")}
    if not soft:
        return None
    started = time.monotonic()
    proof.update(accepted=False, offered=len(soft))
    copies = tools.copy_tracks(board)
    old = tools.partitions(board, deadline)
    pads = {d["uuid"]: d["net"] for f in entry["footprints"].values() for d in f["pads"]}
    try:
        for item in list(board.GetTracks()):
            if item.m_Uuid.AsString() in soft:
                board.Delete(item)
        board.BuildConnectivity()
        source = run(deadline - 12)
        if not source["accepted"]:
            raise ValueError(source.get("reason", "No joint outlets"))
        live = tools.snapshot(board)
        leads = set(source["added_ids"])
        if set(live["tracks"]) != (set(tracks) - soft) | leads or leads & tracks.keys():
            raise ValueError("Unexpected supply or lead inventory")
        from smilepcb.native_worker import p
        from .local_router import xy

        blocked = set()
        # Only matrix exits are outstanding at this stage. Reserve the same
        # forward run as the field builder while restoring local power.
        # Otherwise a short reconnection can fence off an entire pin bank.
        guarded = [dict(port, _guard_field_exit=True) for port in source["ports"]]
        with reserve_launches(guarded):
            world = tools.router(board, deadline=deadline, compact=True)
            for uid in sorted(soft):
                item = copies[uid]
                net = item.GetNetname()
                via = isinstance(item, p.PCB_VIA)
                if (via and not world.via_clear(xy(item.GetPosition()), net)) or not all(
                    world.clear(item.GetEffectiveShape(side), side, net, via=via)
                    for side in (p.F_Cu, p.B_Cu) if item.IsOnLayer(side)
                ):
                    blocked.add(uid)
                    continue
                clone = item.Duplicate()
                clone.SetUuid(p.KIID(uid))
                board.Add(clone)
            board.BuildConnectivity()
            proof["displaced"] = sorted(blocked)
            width = max((tracks[u]["width"] for u in blocked if tracks[u]["class"] == "PCB_TRACK"),
                        default=world.track_width)
            proof["repair_width_nm"] = width

            def factory(candidate, **kw):
                return tools.router(candidate, track_width_nm=width, **kw)

            affected = {tracks[u]["net"] for u in blocked}
            history, added = tools.restore(board, old, affected, pads, set(), factory,
                                           deadline=deadline-4, grids=(500000, 250000, 125000))
            proof["restoration"] = history
            if not tools.preserved(old, tools.partitions(board, deadline)):
                raise ValueError("Original supply contacts were not restored")
            if deadline-time.monotonic() < 3:
                raise TimeoutError("Supply recovery proof expired")
            proof["cleanup"] = tools.cleanup(board, protected=(set(tracks)-soft)|leads,
                                            budget_s=min(5, deadline-time.monotonic()-2))
        after = tools.snapshot(board)
        if (after["footprints"] != entry["footprints"]
                or any(after["tracks"].get(u) != tracks[u] for u in tracks.keys()-soft)
                or any(after["tracks"].get(u) != live["tracks"][u] for u in leads)):
            raise ValueError("Supply repair changed unrelated copper")
        new = after["tracks"].keys() - leads - tracks.keys()
        if not new <= added or any(after["tracks"][u]["net"] not in affected for u in new):
            raise ValueError("Unowned supply addition")
        changed = {u for u in new | soft if u in after["tracks"] and after["tracks"][u] != tracks.get(u)}
        if changed:
            nets = {after["tracks"][u]["net"] for u in changed}
            graph = tools.graph(board, nets, deadline, include_zones=False)
            if tools.prove(board, changed, graph, nets, deadline) != len(changed):
                raise ValueError("Supply additions lost copper proof")
        tools.via_clearance(board, deadline=deadline)
        tools.verify(board, cfg, closed, deadline=deadline)
        tools.usb(board, max_length_nm=usb_max_length_nm)
        if not tools.preserved(old, tools.partitions(board, deadline)):
            raise ValueError("Cleanup split an original pad group")
        # Capture the exact native supply baseline for the ordinary source audit.
        selected = tools.copy_tracks(board, leads)
        for item in list(board.GetTracks()):
            if item.m_Uuid.AsString() in leads:
                board.Delete(item)
        board.BuildConnectivity()
        before = tools.snapshot(board)
        for item in selected.values():
            board.Add(item)
        board.BuildConnectivity()
        if tools.snapshot(board) != after or time.monotonic() >= deadline:
            raise ValueError("Joint source baseline verification failed")
        proof.update(accepted=True, supply_added=sorted(new),
                     supply_removed=sorted(soft - after["tracks"].keys()), contacts_preserved=True)
        return source, before
    except (TimeoutError, ValueError) as error:
        proof.update(reason=str(error))
        return None
    finally:
        if not proof["accepted"]:
            tools.restore_tracks(board, entry, copies)
        proof["elapsed_s"] = time.monotonic()-started
