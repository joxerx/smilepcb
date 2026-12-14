"""Monotonic physical column allocation for sparse and staggered KLE rows."""


from collections import Counter


def _stagger_offsets(groups, reference_index):
    """Unwrap the phase of the 1u lattice through the physical rows."""
    pitch = 19_050_000
    phases = []
    for group in groups:
        phases.append(Counter(round(key['center_mm'][0] * 1e6) % pitch
                              for key in group if key['size_u'][0] == 1))
    if not phases[reference_index]:
        return [0] * len(groups)
    reference = phases[reference_index].most_common(1)[0][0]
    offsets = [0] * len(groups)
    for step in (-1, 1):
        previous = reference
        direction = step
        for i in range(reference_index + step, len(groups) if step > 0 else -1, step):
            if phases[i]:
                phase, count = phases[i].most_common(1)[0]
                if 2 * count > sum(phases[i].values()):
                    cycle = (previous - phase) // pitch
                    shifted = min((phase + cycle * pitch, phase + (cycle + 1) * pitch),
                                  key=lambda x: (abs(x - previous), -direction * (x - previous)))
                    if shifted != previous:
                        direction = 1 if shifted > previous else -1
                    previous = shifted
            offsets[i] = previous - reference
    return offsets


def align_matrix_columns(keys,rows,*,ordered=False):
    """Align rows to the densest row without crossing or sharing row cells.

    Serialized identities, keycodes, physical geometry and row assignments
    stay unchanged. Squared horizontal lead cost is minimized globally for
    each row; a greedy nearest-column choice can strand its later keys.
    """
    groups=[sorted((k for k in keys if k['matrix'][0]==r),key=lambda k:k['center_mm'][0])
            for r in range(rows)]
    reference=max(range(rows),key=lambda i:len(groups[i]))
    targets=[round(k['center_mm'][0]*1000000) for k in groups[reference]]
    columns=len(targets)
    offsets = _stagger_offsets(groups, reference) if ordered else [0] * rows
    for group, offset in zip(groups, offsets):
        count=len(group)
        cost=[[float('inf')]*(columns+1) for _ in range(count+1)]
        cost[0]=[0]*(columns+1);take={}
        for i,key in enumerate(group,1):
            x=round(key['center_mm'][0]*1000000)-offset
            for j,target in enumerate(targets,1):
                yes=cost[i-1][j-1]+(x-target)**2
                no=cost[i][j-1]
                take[i,j]=yes<no
                cost[i][j]=min(yes,no)
        i,j=count,columns
        while i:
            if take[i,j]:group[i-1]['matrix'][1]=j-1;i-=1
            j-=1
    return columns
