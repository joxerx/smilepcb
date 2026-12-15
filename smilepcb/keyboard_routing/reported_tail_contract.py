"""A narrow removal or exact junction trim for positively owned DRC-reported tails."""
from copy import deepcopy


def reported_ids(findings):
    if not isinstance(findings,list) or not 0<len(findings)<=10000:raise ValueError('Native tail findings required')
    selected=set()
    for row in findings:
        if (not isinstance(row,dict) or row.get('type')!='track_dangling' or row.get('severity')!='warning'
                or not isinstance(row.get('items'),list) or len(row['items'])!=1):
            raise ValueError('Only native track-dangling warnings are eligible')
        uid=row['items'][0].get('uuid')
        if not isinstance(uid,str) or not uid or uid in selected:raise ValueError('Unique reported tail identities required')
        selected.add(uid)
    return selected


def interface_source_ids(project):
    from .interface_contract import load_interfaces
    receipt=load_interfaces(project)
    if receipt is None:return set()
    if not isinstance(receipt,dict) or not isinstance(receipt.get('tracks'),dict):
        raise ValueError('Actual controller source receipt required')
    return set(receipt['tracks'])


def authorize_reported_ids(findings,*,generated_ids,protected_ids,matrix_ids=()):
    selected=reported_ids(findings)
    if not selected<=set(generated_ids) or selected&(set(protected_ids)|set(matrix_ids)):
        raise ValueError('Reported tail lacks unprotected generated prerequisite ownership')
    return selected


def _access_trim(shape, retained):
    """Keep the original centreline from its anchored end to the last exact T.

    A width-only overlap is not an anchor. Never project to a nearby line,
    move a junction, or use another reported segment to authorize a trim.
    """
    if not shape.get('start') or not shape.get('end'):
        return None
    a, b = tuple(shape['start']), tuple(shape['end'])
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx*dx + dy*dy
    if not length2 or (dx and dy and abs(dx) != abs(dy)):
        return None
    hits = {}
    for other in retained:
        if other.get('net') != shape['net'] or other.get('layer') != shape['layer']:
            continue
        if other.get('class') != 'PCB_TRACK':
            continue
        for key in ('start', 'end'):
            x, y = other[key]
            u, v = x - a[0], y - a[1]
            dot = u*dx + v*dy
            if u*dy == v*dx and 0 <= dot <= length2:
                hits[dot] = [x, y]
    if len(hits) < 2 or (0 in hits) == (length2 in hits):
        return None
    if 0 in hits:
        return {**shape, 'end': hits[max(hits)]}
    return {**shape, 'start': hits[min(hits)]}


def retire_prerequisites(contract,findings,*,generated_ids,protected_ids):
    """Derive a candidate receipt. The native guard must re-prove all terminals.

    An access stub can be part of the frozen field. A DRC report alone must
    never authorize deleting a trunk, a via or the last access for a net.
    """
    selected=reported_ids(findings)
    if (not isinstance(contract,dict) or contract.get('schema')!=1
            or not isinstance(contract.get('roles'),dict) or not isinstance(contract.get('prerequisite_tracks'),dict)):
        raise ValueError('Actual field prerequisite receipt required')
    authorize_reported_ids(findings,generated_ids=generated_ids,protected_ids=protected_ids)
    roles=contract['roles']
    tracks=contract.get('tracks',{})
    if not isinstance(tracks,dict) or tracks.keys()!=roles.keys():
        raise ValueError('Missing matrix track bindings')
    access=selected & roles.keys()
    if access:
        if contract.get('scope')!='matrix-with-controller':
            raise ValueError('Access cleanup requires the full matrix')
        retained={(role,tracks[uid]['net']) for uid,role in roles.items()
                  if uid not in selected and tracks[uid].get('class')=='PCB_TRACK'}
        for uid in access:
            shape=tracks[uid]
            if (roles[uid] not in ('row_access','column_access')
                    or shape.get('class')!='PCB_TRACK' or shape.get('locked') is not False
                    or (roles[uid],shape.get('net')) not in retained):
                raise ValueError('Reported track is not redundant generated matrix access')
    result=deepcopy(contract)
    siblings = [shape for uid, shape in tracks.items() if uid not in selected]
    for uid in access:
        trimmed = _access_trim(tracks[uid], siblings)
        if trimmed is not None:
            result['tracks'][uid] = trimmed
            continue
        del result['tracks'][uid]
        del result['roles'][uid]
    result['prerequisite_tracks']={u:q for u,q in result['prerequisite_tracks'].items() if u not in selected}
    return result


def trimmed_bindings(before, contract, expected, selected):
    # Reconstruct the one permitted serialized coordinate delta independently
    # of the native worker. Net, layer, width and all other fields stay exact.
    result = {}
    for uid in set(selected) & expected['tracks'].keys():
        prior, new = contract['tracks'][uid], expected['tracks'][uid]
        entry = deepcopy(before[uid])
        key = 'start' if prior['start'] != new['start'] else 'end'
        [point] = [v for v in entry['shape'][1:] if v[0] == key]
        if (entry['shape'][0] != 'segment' or prior['net'] != entry['net']
                or point[1:] != [n / 1_000_000 for n in prior[key]]):
            raise ValueError('Access trim does not match the saved field')
        point[1:] = [n / 1_000_000 for n in new[key]]
        result[uid] = entry
    return result


def require_exact_tail_delta(before,after,selected,*,trims=None):
    selected=set(selected);old=before['tracks'];new=after['tracks']
    trims = trims or {}
    if (not selected or not selected<=old.keys() or any(old[u].get('locked',False) for u in selected)
            or before['footprints']!=after['footprints'] or set(old)-set(new)!=selected-trims.keys() or set(new)-set(old)
            or not trims.keys()<=selected or any(new.get(u)!=q or q==old[u] for u,q in trims.items())
            or any(new.get(u)!=q for u,q in old.items() if u not in selected)):
        raise ValueError('Reported-tail transition changed unreported copper or terminals')
