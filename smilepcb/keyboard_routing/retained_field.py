"""Use native draft objects only while building the board that produced them."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import time

_active = ContextVar('retained_field', default=None)


@contextmanager
def retaining(store):
    token = _active.set(store)
    try:
        yield
    finally:
        _active.reset(token)


def active_field(board):
    store = _active.get()
    return store if store is not None and store.board is board else None


def directed_links(order, nets):
    """The data driver is unknown during the draft. Only reuse LED-to-LED edges."""
    if len(nets) != len(order) or len(set(order)) != len(order) or len(set(nets)) != len(nets):
        raise ValueError('Ambiguous LED chain')
    return dict(zip(zip(order, order[1:]), nets[1:]))


def line_ends(edges):
    """Reject loops, branches and disconnected islands, even within one net."""
    adj = defaultdict(list)
    for a,b in edges:
        adj[a].append(b)
        adj[b].append(a)
    ends = [v for v in adj if len(adj[v]) == 1]
    if len(ends) != 2 or any(len(values)>2 for values in adj.values()):
        return None
    seen = set()
    todo = ends[:1]
    while todo:
        pt = todo.pop()
        if pt not in seen:
            seen.add(pt)
            todo.extend(adj[pt])
    return ends if len(seen) == len(adj) else None


def on_segment(a,b,pt):
    x,y=pt
    return (min(a[0],b[0])<=x<=max(a[0],b[0]) and min(a[1],b[1])<=y<=max(a[1],b[1])
            and (x-a[0])*(b[1]-a[1])==(y-a[1])*(b[0]-a[0]))


def _insert(board, uid, source, net):
    from smilepcb.native_worker import p
    item = source.Duplicate()
    item.SetUuid(p.KIID(uid))
    item.SetNet(board.FindNet(net))
    board.Add(item)
    return item


class RetainedField:
    def __init__(self, board):
        self.board = board
        self.links = []
        self.groups = {}
        self.templates = {}

    def capture(self, cfg, field, layers, data, supplies):
        from .conditional_geometry import copy_native_tracks
        self.layers = {'rows':layers['row_layer'], 'columns':layers['column_layer']}
        self.pairs = directed_links(cfg['layout']['rgb_order'], data) if data else {}
        self.supplies = set(supplies)
        ids = set()
        for family in self.layers:
            for row in field[family]:
                if row['complete'] and row['object_ids']:
                    self.groups[family,row['net']] = deepcopy(row)
                    ids.update(row['object_ids'])
        ids.update(uid for link in self.links for uid in link)
        self.templates = copy_native_tracks(self.board, ids)
        if set(self.templates) != ids:
            raise ValueError('Draft contains stale copper identifiers')

    def group(self, family, net, layer, deadline):
        """Readmit one whole row or column, never a partial line or a stale port."""
        from .local_router import LocalRouter, xy
        from smilepcb.native_worker import p
        from .grid_search import valid_plan
        record = self.groups.get((family,net))
        if not record or layer != self.layers[family]:
            return None
        if set(record['object_ids']).intersection(t.m_Uuid.AsString() for t in self.board.GetTracks()):
            raise ValueError('Retained matrix objects already on board')
        router = LocalRouter(self.board, deadline=deadline, compact=True,
                             track_width_nm=self.board.GetDesignSettings().m_TrackMinWidth)
        legs, vias = [], []
        for uid in record['object_ids']:
            item = self.templates[uid]
            if item.GetNetname() != net:
                return None
            if item.GetClass() == 'PCB_VIA':
                if item.GetDrillValue()!=router.drill or item.GetWidth(p.F_Cu)!=router.via_width:
                    return None
                vias.append(xy(item.GetPosition()))
            elif item.GetClass() == 'PCB_TRACK' and item.GetWidth()==router.track_width:
                legs.append((item.GetLayer(), [xy(item.GetStart()),xy(item.GetEnd())]))
            else:
                return None
        router._refresh_source_net(net)
        if not valid_plan(router, legs, vias, net) or router.expired():
            return None
        for uid in record['object_ids']:
            _insert(self.board, uid, self.templates[uid], net)
        return dict(deepcopy(record), retained=True)

    def transfer_rgb(self, cfg, deadline):
        """Restore only paths which join distinct live islands at both endpoints."""
        from smilepcb.keyboard_phases import ordered_nets
        from smilepcb.native_worker import p
        from .native_graph import copper_graph
        from .local_router import LocalRouter, xy
        from .grid_search import valid_plan
        from .corridor_reservations import current_corridors
        from .interface_launches import current_launch_inventory
        if current_corridors() or current_launch_inventory() is not None:
            raise ValueError('Transfer RGB only after accepting the controller interfaces')
        start = time.monotonic()
        board = self.board
        order = cfg['layout']['rgb_order']
        pairs = directed_links(order, dict(ordered_nets(cfg))['rgb'])
        mapping = {name:pairs[edge] for edge,name in self.pairs.items() if edge in pairs}
        mapping.update({net:net for net in self.supplies})
        before = {item.m_Uuid.AsString() for item in board.GetTracks()}
        counts = Counter()
        admitted = []
        result = dict(accepted=False, offered=len(self.links), retained=[], skipped={})
        try:
            graph = copper_graph(board, set(mapping.values()), deadline, include_zones=False)
            contacts = defaultdict(set)
            spans = defaultdict(list)
            parent = {}
            def find(v):
                while parent[v] != v:
                    v=parent[v]
                return v
            def at(net,layer,pt):
                """Include taps on a live centreline, never an edge graze."""
                hits={find(i) for i in contacts[net,layer,pt]}
                for a,b,i in spans[net,layer]:
                    if on_segment(a,b,pt):
                        hits.add(find(i))
                return hits
            for index,node in enumerate(graph['nodes']):
                root = graph['find'](index)
                parent[root]=root
                for layer in node['shapes']:
                    for pt in node['points']:
                        contacts[node['net'],layer,pt].add(root)
                    if node['item'].GetClass()=='PCB_TRACK':
                        spans[node['net'],layer].append((*node['points'],root))
            router=LocalRouter(board, deadline=deadline, compact=True,
                               track_width_nm=board.GetDesignSettings().m_TrackMinWidth)
            for batch in self.links:
                if router.expired():
                    raise TimeoutError('RGB draft transfer budget exhausted')
                items=[self.templates[u] for u in batch]
                net=mapping.get(items[0].GetNetname())
                if not net or any(mapping.get(t.GetNetname())!=net for t in items):
                    counts['changed']+=1
                    continue
                lines=[];vias=[];edges=[]
                for t in items:
                    if (t.GetClass()=='PCB_VIA' and t.GetDrillValue()==router.drill
                            and t.GetWidth(p.F_Cu)==router.via_width):
                        pt=xy(t.GetPosition())
                        vias.append(pt)
                        edges.append(((p.F_Cu,pt),(p.B_Cu,pt)))
                    elif t.GetClass()=='PCB_TRACK' and t.GetWidth()==router.track_width:
                        layer=t.GetLayer()
                        a,b=xy(t.GetStart()),xy(t.GetEnd())
                        lines.append((layer,[a,b]))
                        edges.append(((layer,a),(layer,b)))
                    else:
                        break
                if len(edges)!=len(items):
                    counts['dimensions']+=1
                    continue
                ends=line_ends(edges)
                if not ends:
                    counts['not_a_chain']+=1
                    continue
                roots=[at(net,layer,pt) for layer,pt in ends]
                if not all(len(roots_at_end)==1 for roots_at_end in roots) or roots[0]==roots[1]:
                    counts['contact']+=1
                    continue
                if not valid_plan(router,lines,vias,net):
                    counts['blocked']+=1
                    continue
                a,b=(next(iter(s)) for s in roots)
                parent[b]=a
                for uid,edge in zip(batch,edges):
                    if uid in before:
                        raise ValueError('RGB draft identity already in use')
                    track=_insert(board,uid,self.templates[uid],net)
                    router.index(track)
                    if track.GetClass()=='PCB_TRACK':
                        spans[net,edge[0][0]].append((edge[0][1],edge[1][1],a))
                    for layer,pt in edge:
                        contacts[net,layer,pt].add(a)
                admitted.append(dict(net=net,ids=batch,vias=len(vias)))
            board.BuildConnectivity()
            after=copper_graph(board,set(mapping.values()),deadline,include_zones=False)
            live={n['item'].m_Uuid.AsString():after['find'](i) for i,n in enumerate(after['nodes'])}
            for i,n in enumerate(graph['nodes']):
                if find(graph['find'](i))!=graph['find'](i):
                    first=graph['nodes'][find(graph['find'](i))]['item'].m_Uuid.AsString()
                    if live[first]!=live[n['item'].m_Uuid.AsString()]:
                        raise ValueError('Reused RGB path failed physical connectivity')
            result.update(accepted=True, retained=admitted)
        except TimeoutError:
            result['timeout']=True
        finally:
            if not result['accepted']:
                for item in list(board.GetTracks()):
                    if item.m_Uuid.AsString() not in before:
                        board.Delete(item)
                board.BuildConnectivity()
            result.update(elapsed_s=time.monotonic()-start,skipped=dict(counts))
        return result
