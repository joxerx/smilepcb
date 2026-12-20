"""Geometry-based matrix assignment within the existing STM32 GPIO allowlist.

This is a placement heuristic, not a proof of routability. Native routing and
complete ERC/DRC remain the acceptance authority.
"""
from copy import deepcopy
import math
from .keyboard_layout import matrix_gpio_pool


def minimum_assignment(costs):
    """Minimum-cost rectangular matching, rows <= columns, stable on ties."""
    n=len(costs);m=len(costs[0]) if n else 0
    if not n or m<n or any(len(row)!=m for row in costs) or any(
            type(value) not in (int,float) or not math.isfinite(value) for row in costs for value in row):
        raise ValueError('Assignment requires a finite rectangular cost matrix with at least one column per row')
    u=[0]*(n+1);v=[0]*(m+1);matched=[0]*(m+1);previous=[0]*(m+1)
    for row in range(1,n+1):
        matched[0]=row;column=0;slack=[math.inf]*(m+1);used=[False]*(m+1)
        while True:
            used[column]=True;active=matched[column];delta=math.inf;next_column=0
            for other in range(1,m+1):
                if used[other]:continue
                reduced=costs[active-1][other-1]-u[active]-v[other]
                if reduced<slack[other]:slack[other]=reduced;previous[other]=column
                if slack[other]<delta:delta=slack[other];next_column=other
            for other in range(m+1):
                if used[other]:u[matched[other]]+=delta;v[other]-=delta
                else:slack[other]-=delta
            column=next_column
            if not matched[column]:break
        while column:
            old=previous[column];matched[column]=matched[old];column=old
    result=[None]*n
    for column in range(1,m+1):
        if matched[column]:result[matched[column]-1]=column-1
    return result


def assign_matrix_gpio(cfg,pin_xy,targets,*,excluded_gpios=(),banks=None,preferred_banks=(),uncertain_gpios=(),unwitnessed_gpios=(),matrix_center_x=None, matrix_center_y=None, field_points=None):
    """Return a new shared CAD/QMK model, keeping fixed-function pins reserved."""
    updated=deepcopy(cfg);mcu=next(part for part in updated['parts'] if part['ref']=='U_MCU')
    groups=('rows','cols');pads=cfg['mcu_gpio_pads']
    logical={group:[mcu['nets'][pads[gpio]] for gpio in cfg['layout']['gpio'][group]] for group in groups}
    names=[name for group in groups for name in logical[group]]
    if len(set(names))!=len(names):raise ValueError('Matrix roles require distinct signal identities')
    if set(targets)!=set(names):raise ValueError('Every matrix net requires its physical destination centroid')
    pads=cfg['mcu_gpio_pads'];safe=matrix_gpio_pool(cfg)
    available=sorted(gpio for gpio in pin_xy if gpio in safe and gpio in pads and
                     (mcu['nets'][pads[gpio]] in names or mcu['nets'][pads[gpio]].startswith('NC_') or
                      pads[gpio] in mcu.get('no_connect',()) and mcu['nets'][pads[gpio]].startswith('unconnected-')))
    if isinstance(excluded_gpios,(str,bytes)) or set(excluded_gpios)-set(available):
        raise ValueError('GPIO access feedback must select available safe matrix pins')
    uncertain=set(uncertain_gpios)
    if uncertain-set(available):raise ValueError('Unknown uncertain matrix GPIO')
    unwitnessed=set(unwitnessed_gpios)
    if unwitnessed-set(available):raise ValueError('Unknown unwitnessed matrix GPIO')
    excluded=set(excluded_gpios);available=[gpio for gpio in available if gpio not in excluded]
    uncertain-=excluded;unwitnessed-=excluded
    points=[*pin_xy.values(),*targets.values()]
    if any(len(point)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in point) for point in points):
        raise ValueError('GPIO geometry requires finite two-dimensional coordinates')
    if len(available)<len(names):raise ValueError('Insufficient available safe GPIO locations')
    def cost(net,gpio):return sum((a-b)**2 for a,b in zip(targets[net],pin_xy[gpio]))
    method='minimum squared distance to native matrix-pad centroids; routability unproven'
    trunk_plans = []
    column_demand = None
    if banks is None:
        assignment=minimum_assignment([[cost(net,gpio) for gpio in available] for net in names])
        selected={net:available[index] for net,index in zip(names,assignment)}
    else:
        from .keyboard_routing.bank_geometry import bank_allocation
        filtered={side:[g for g in rows if g in available] for side,rows in banks.items()}
        if {g for rows in filtered.values() for g in rows}!=set(available):
            raise ValueError('Physical banks omit available GPIOs')
        ordered = cfg['layout'].get('matrix_style') == 'ordered'
        if ordered and matrix_center_x is not None:
            west = sum(targets[net][0] < matrix_center_x for net in logical['cols'])
            column_demand = {'W': west, 'E': len(logical['cols'])-west}
        allocation=bank_allocation(filtered,{group:len(logical[group]) for group in groups},
            preferred=preferred_banks,uncertain_pins=uncertain,unwitnessed_pins=unwitnessed,
            family_preferences={'cols': ('W', 'E')} if ordered else None,
            family_demands={'cols': column_demand} if column_demand is not None else None)
        planned = False
        if ordered and cfg.get('field_runways'):
            from .stm32.field_runways import choose_columns, spare_row_banks, split_overflow
            columns = choose_columns(cfg['field_runways'], filtered, len(logical['cols']))
            offered = spare_row_banks(filtered, columns or (), uncertain | unwitnessed)
            candidates = {g for pins in offered.values() for g in pins}
            target_y = sum(targets[n][1] for n in logical['rows'])/max(1,len(logical['rows']))
            chip_y = sum(y for x,y in pin_xy.values())/len(pin_xy)
            facing='N' if target_y < chip_y else 'S'
            rows = bank_allocation(offered, {'rows': len(logical['rows'])},
                family_preferences={'rows':(facing,)},
                uncertain_pins=uncertain & candidates, unwitnessed_pins=unwitnessed & candidates)
            spill = split_overflow(cfg['field_runways'], filtered, len(logical['rows']),
                                   len(logical['cols']), uncertain, unwitnessed, facing)
            if spill:
                allocation = spill
                planned = True
            elif columns and rows:
                planned = True
                allocation = dict(rows=rows['rows'],cols=columns)
            else:
                updated.pop('field_runways',None)
        if allocation is None:raise ValueError('No exclusive physical-bank capacity for matrix roles')
        selected={}
        for group in groups:
            axis=1 if group=='rows' else 0;chosen=set(allocation[group])
            chunks=[(side,[g for g in pins if g in chosen]) for side,pins in filtered.items()]
            chunks=[(side,pins) for side,pins in chunks if pins]
            chunks.sort(key=lambda q:(sum(pin_xy[g][axis] for g in q[1])/len(q[1]),q[0]))
            signals=sorted(logical[group],key=lambda n:(targets[n][axis],n))
            if (group=='rows' and planned and matrix_center_y is not None
                    and cfg['layout'].get('rgb') and not cfg['field_runways'].get('overflow')):
                from .keyboard_routing.trunk_plan import order_rows, plan_lanes
                center = (matrix_center_x, matrix_center_y)
                by_pin = order_rows(chunks, signals, pin_xy, targets, center)
                trunk_plans = plan_lanes(cfg['field_runways'], chunks, allocation['cols'],
                                         by_pin, pin_xy, targets, center,
                                         field_points=field_points, column_nets=logical['cols'])
                if trunk_plans:
                    updated['trunk_plans'] = trunk_plans
                    selected.update((n,g) for g,n in by_pin.items())
                    continue
            selected.update(zip(signals,[g for _,pins in chunks for g in pins]))
        method='certified-first exclusive banks; contiguous target-ordered chunks; joint routability unproven'
        if planned:
            method='lateral field corridors with physical window assignment'
    previous={name:gpio for group in groups for name,gpio in zip(logical[group],cfg['layout']['gpio'][group])}
    if any(gpio not in pin_xy for gpio in previous.values()):raise ValueError('Current GPIO geometry is missing')
    declared_unused=set(mcu.get('no_connect',()))
    for pin,net in list(mcu['nets'].items()):
        if net in names or pin in declared_unused and net.startswith('unconnected-'):
            mcu['nets'][pin]='NC_MCU_'+pin
    for net,gpio in selected.items():mcu['nets'][pads[gpio]]=net
    mcu['no_connect']=sorted(pin for pin,net in mcu['nets'].items() if net.startswith('NC_'))
    for group in groups:
        value=[selected[name] for name in logical[group]]
        updated['layout']['gpio'][group]=value;updated['qmk']['matrix_pins'][group]=value[:]
    return updated,{'method':method,
        **({'column_bank_demand': column_demand} if column_demand is not None else {}),
        **({'trunk_plans':trunk_plans} if trunk_plans else {}),
        'assignment':selected,'previous':previous,'safe_available_pins':len(available),'excluded_gpios':sorted(excluded),'uncertain_selected':sorted(set(selected.values())&uncertain),'unwitnessed_selected':sorted(set(selected.values())&unwitnessed),
        'squared_distance_before':sum(cost(net,gpio) for net,gpio in previous.items()),
        'squared_distance_after':sum(cost(net,gpio) for net,gpio in selected.items())}


def validate_exit_mapping(mapping,families,source_nets,*,assignment_scope='within-role'):
    """Validate logical scope; native source/capability proof remains mandatory."""
    if assignment_scope not in ('within-role','matrix'):
        raise ValueError('Unknown final GPIO assignment scope')
    if (not isinstance(mapping,dict) or any(not isinstance(a,str) or not isinstance(z,str)
            for a,z in mapping.items()) or isinstance(source_nets,(str,bytes))):
        raise ValueError('Expected explicit matrix signal identities')
    sources=list(source_nets)
    if len(sources)!=len(set(sources)) or set(mapping)!=set(sources):
        raise ValueError('GPIO permutation omitted or duplicated a source interface')
    if (set(mapping)!=set(mapping.values()) or not set(mapping)<=set(families)
            or any(families[n] not in ('rows','columns') for n in mapping)):
        raise ValueError('Final GPIO assignment must be a matrix signal bijection')
    if assignment_scope=='matrix':
        if set(mapping)!=set(families):
            raise ValueError('Matrix assignment must cover every matrix function')
    elif any(families[a]!=families[z] for a,z in mapping.items()):
        raise ValueError('Final GPIO assignment must be a within-role permutation')
    return dict(mapping)
