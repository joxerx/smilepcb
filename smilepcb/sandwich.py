"""Experimental layered MX case. Coordinates are millimetres, front view."""
import json
from itertools import combinations
from math import ceil


def design(parts, bounds, stabilizers):
    left, top, right, bottom = bounds
    jack = parts["J_UDB"]
    if not (jack.side=="bottom" and jack.angle%360==180 and 0<=bottom-jack.y<=8
            and left+16<jack.x<right-16):
        raise ValueError("This case requires a south-facing bottom JST near the bottom edge")
    switches = [p for p in parts.values() if p.fp=="KeyboardParts:MX_HS"]
    if not switches or any(p.angle%180 or p.side!="bottom" for p in switches):
        raise ValueError("Only straight MX hot-swap switches are supported by this case")
    windows = [(p.x-7,p.y-7,p.x+7,p.y+7) for p in switches]
    # Clearance slots for PCB-mounted stabilizers. Derive wire spans from the footprint holes.
    windows.extend((x-3.7,y-8.3,x+3.7,y+8.3) for x,y in stabilizers)
    for x,y,u,v in windows:
        if min(x-left,y-top,right-u,bottom-v)<.5:
            raise ValueError("A plate window is too close to the cavity wall")
    for (x,y,u,v),(a,b,c,d) in combinations(windows,2):
        if max(x-c,a-u,y-d,b-v)<1-1e-6:
            raise ValueError("Plate apertures overlap or leave less than 1 mm of web")
    # The rear (minimum Y) houses the C5. The front JST needs room to turn
    # inside the enclosure, even when it points away from the USB port.
    x0,y0,x1,y1 = left-10,top-10,right+10,bottom+17
    cx = (left+right)/2
    if right-left<52 or bottom-top<36 or not left+20 <= jack.x <= right-20:
        raise ValueError("Insufficient space for the C5-JSH mount or internal cable pocket")
    port_left,port_right = cx-11,cx+11
    pocket_end = bottom+12
    cavity = [(right+1,top-1),(right+1,bottom+1),(jack.x+18,bottom+1),
              (jack.x+18,pocket_end),(jack.x-18,pocket_end),(jack.x-18,bottom+1),
              (left-1,bottom+1),(left-1,top-1)]
    frame = [(port_right,y0),(x1,y0),(x1,y1),(x0,y1),(x0,y0),(port_left,y0),
             (port_left,top-1),*reversed(cavity),(port_right,top-1)]
    holes = []
    for y,avoid,radius in [(y0+4.5,cx,18),(y1-4.5,jack.x,24)]:
        row = {x0+4.5,x1-4.5}
        for x in (avoid-radius,avoid+radius):
            if min(abs(x-prev) for prev in row)>12:
                row.add(x)
        row = sorted(row)
        for a,b in zip(row,row[1:]):
            n = ceil((b-a)/94)
            holes.extend((a+(b-a)*i/n,y) for i in range(n))
        holes.append((row[-1],y))
    for x in (x0+4.5,x1-4.5):
        if y1-y0>96:
            holes.append((x,(y0+y1)/2))

    # UDB-C-JSH, PCB 2b6c52a. The supplied C4 STEP is used only for the
    # shared TYPE-C-31-M-12 receptacle. Z=0 is the inner face of the base.
    rear = y0+2
    mount_holes = [(cx+dx,rear+dy) for dy in (2,14.5) for dx in (-7,7)]
    spacer, pcb_t, usb_t = 2,1.6062,3.26
    frame_mm, port_layers, frame_count = 3,4,6
    pcb_under = frame_count*frame_mm-3.5-1.6
    usb_center = spacer+pcb_t+.05+3.21/2
    plug_low,plug_high = usb_center-4.5,usb_center+4.5
    gap = pcb_under-4.5-(spacer+pcb_t+usb_t)
    if plug_low<.5 or plug_high>port_layers*frame_mm-.5 or gap<1:
        raise ValueError("USB plug or daughterboard violates the prototype height envelope")
    mount = dict(model="UDB C5-JSH",x=cx,y=rear,width=18,depth=16.5,holes=mount_holes,
                 diameter=2.4,spacer=spacer,pcb_thickness=pcb_t,usb_width=8.94,
                 usb_height=usb_t,plug_bottom=plug_low,plug_top=plug_high,plug_width=16,
                 vertical_clearance=round(gap,4),main_inward_limit=4.5,main_underside=pcb_under)
    return dict(pcb=bounds,outer=(x0,y0,x1,y1),frame=frame,cavity=cavity,windows=windows,holes=holes,
                switches=len(switches),daughterboard=mount,port_layers=port_layers,slot_width=22,
                jack=(jack.x,jack.y),pocket_end=pocket_end,hole_diameter=3.3,plate_mm=1.5,
                base_mm=3,frame_mm=frame_mm,frame_count=frame_count)


def rect(box):
    x,y,u,v = box
    return [(x,y),(u,y),(u,v),(x,v)]


def dxf(polygons, holes, diameter, mounts=(), mount_diameter=2.4):
    """ASCII R12, one closed polyline per cut, millimetres, origin at lower left."""
    lines = ["0","SECTION","2","HEADER","9","$ACADVER","1","AC1009","0","ENDSEC",
             "0","SECTION","2","ENTITIES"]
    for points in polygons:
        lines.extend(["0","POLYLINE","8","0","66","1","70","1","10","0","20","0","30","0"])
        for x,y in points:
            lines.extend(["0","VERTEX","8","0","10",f"{x:.6f}","20",f"{y:.6f}","30","0"])
        lines.extend(["0","SEQEND","8","0"])
    for centers,size in ((holes,diameter),(mounts,mount_diameter)):
        for x,y in centers:
            lines.extend(["0","CIRCLE","8","0","10",f"{x:.6f}","20",f"{y:.6f}","30","0","40",str(size/2)])
    return "\n".join(lines+["0","ENDSEC","0","EOF",""])


def write_case(folder, model):
    folder.mkdir(exist_ok=True)
    (folder/"Dimensions.json").write_text(json.dumps(model,indent=2)+"\n")
    x0,y0,x1,y1 = model["outer"]
    width,height = x1-x0,y1-y0

    def up(points):
        return [(round(x-x0,6),round(y1-y,6)) for x,y in points]

    outlines = dict(Plate=[rect(model["outer"]),*map(rect,model["windows"])],
                    Upper=[rect(model["outer"]), model["cavity"]],
                    Frame=[model["frame"]], Base=[rect(model["outer"])])
    holes = up(model["holes"])
    udb = model["daughterboard"]
    mounts = up(udb["holes"])
    lower = model["port_layers"]
    upper = model["frame_count"] - lower
    cx,rear = up([(udb["x"],udb["y"])])[0]
    diameter = model["hole_diameter"]
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width+16} {4*(height+22)+5}">']
    scad = ["// Millimetres. F6 to render. Set explode=0 for the assembled stack.",
            "$fn=48;", "explode=6;",f'plate={model["plate_mm"]}; base={model["base_mm"]};',
            f'wall={model["frame_mm"]}; count={model["frame_count"]};',
            f"bolts={json.dumps(holes)};", f"hole={diameter};",
            f"m2={json.dumps(mounts)};",f'm2_bore={udb["diameter"]}; lower={lower}; show_udb=true;']
    for i,(name,paths) in enumerate(outlines.items()):
        polys = list(map(up,paths))
        extra = mounts if name=="Base" else []
        (folder/(name+".dxf")).write_text(dxf(polys,holes,diameter,extra,udb["diameter"]))
        scad += [f"module {name}() {{", "  difference() {", f"    polygon({json.dumps(polys[0])});",
                 "    for(p=bolts) translate(p) circle(d=hole);"]
        if extra:
            scad.append("    for(p=m2) translate(p) circle(d=m2_bore);")
        if len(polys)>1:
            scad.append(f"    for(p={json.dumps(polys[1:])}) polygon(p);")
        scad.extend(["  }","}"])
        tone = ["#9ec6e0","#e8d494","#e5bf53","#c7d2ca"][i]
        count = dict(Upper=upper,Frame=lower).get(name,1)
        stock = model["frame_mm" if name=="Upper" else name.lower()+"_mm"]
        svg.append(f'<g transform="translate(8 {i*(height+22)+13})"><text y="-4" font-family="Helvetica, sans-serif" font-size="5" fill="#192c40">{name}   /   {count} x {stock} mm   /   {width:g} x {height:g} mm</text>')
        path = " ".join("M"+" L".join(f"{x-x0:g},{y-y0:g}" for x,y in poly)+" Z" for poly in paths)
        svg.append(f'<path d="{path}" fill-rule="evenodd" fill="{tone}" stroke="#233d52" stroke-width=".28"/>')
        for x,y in model["holes"]:
            svg.append(f'<circle cx="{x-x0:g}" cy="{y-y0:g}" r="{diameter/2}" fill="white" stroke="#233d52" stroke-width=".25"/>')
        for x,y in extra:
            svg.append(f'<circle cx="{x}" cy="{height-y}" r="{udb["diameter"]/2}" fill="white" stroke="#233d52" stroke-width=".28"/>')
        svg.append('</g>')
    (folder/"Preview.svg").write_text("\n".join(svg+["</svg>"]))
    scad += ['color("Gainsboro") linear_extrude(base) Base();',
             'for (i=[0:count-1]) translate([0,0,base+explode+i*(wall+explode)])',
             '  color(i<lower ? "Goldenrod" : "Wheat") linear_extrude(wall) {',
             '    if (i<lower) Frame(); else Upper(); }',
             'translate([0,0,base+count*wall+(count+1)*explode])',
             '  color("LightSteelBlue") linear_extrude(plate) Plate();']
    scad += [f'cx={cx}; rear={rear}; spacer={udb["spacer"]}; pcb={udb["pcb_thickness"]};',
             'module UDB() {',
             '  color("Silver") for(p=m2) translate(p) difference(){cylinder(d=3.7,h=spacer); cylinder(d=2.2,h=spacer);}',
             '  color("SeaGreen") translate([0,0,spacer]) linear_extrude(pcb) difference(){',
             '    translate([cx-7,rear-14.5]) offset(r=2) square([14,12.5]);',
             '    for(p=m2) translate(p) circle(d=2.2); }',
             '  color("Silver") translate([cx-4.47,rear-7.9,spacer+pcb]) cube([8.94,7.9,3.26]);',
             '  color("White") translate([cx-3,rear-16.75,spacer+pcb]) cube([6,4.25,3]);',
             '}', 'if(show_udb) translate([0,0,base]) UDB();']
    write_mount(folder, model)
    (folder/"Case.scad").write_text("\n".join(scad)+"\n")
    # Small trial piece for the switch snap and PCB-mounted stabilizer clearance.
    coupon = [rect((0,0,52,24)), rect((13,5,27,19)),rect((4.4,3.7,11.8,20.3)),
              rect((28.2,3.7,35.6,20.3))]
    (folder/"Coupon.dxf").write_text(dxf(coupon,[(44,12)],diameter))
    (folder/"README.txt").write_text(f"""EXPERIMENTAL MX SANDWICH    /    {width:g} x {height:g} mm
All drawings use mm. DXF R12 is unitless. Import at 1:1, no scaling.
Viewed from above. USB-C faces the top edge. Preview.svg shows cut parts.
Mount.svg shows the C5-JSH position, screw pattern and cable path.
Case.scad shows the stack and a simplified daughterboard envelope. Set
show_udb=false to hide it. Main PCB, switches, wires and fasteners are omitted.
Dimensions.json uses the PCB's top view coordinates. DXFs use the lower left of the case.

1. Cut Coupon.dxf first in the 1.5 mm plate material. Check the 52 x 24 mm
   outer size, MX clips in a 14 mm opening, the two 7.4 x 16.6 mm stabilizer
   windows and the 3.3 mm clearance hole. Confirm kerf, inside corner radius
   and stabilizer travel with actual parts. No cutter compensation is included.
2. Trial fit printed templates against the board, keycaps and JST plug.
   Check the wire path and the parts beneath the space bar. Only then cut
   one 1.5 mm Plate (e.g. deburred aluminum), {lower} x Frame (3 mm each),
   {upper} x Upper (3 mm each) and one 3 mm Base (e.g. insulating acrylic).
   Cut inside features first. The base alone has four extra 2.4 mm holes.
3. Fit the UDB C5-JSH onto four 2 mm spacers over the base with the parts up.
   USB-C points out at the rear. The board edge is recessed 2 mm. Use four
   conductive M2 regular head screws (head OD below 4 mm, try 10 mm length),
   washers under the base and nuts outside. Verify screw clearances, isolation
   and the intended shield connection. An insulating case does not bond a
   metal plate to the shield. Review ESD grounding before use.
4. Insert the 1:1 JST-SH harness. Stack the {lower} Frame pieces with their
   22 mm openings at the USB end. Stack {upper} Upper pieces over them.
   Check insertion with the actual USB plug. The rear opening is 22 x 12 mm.
   Run the harness along the base. Allow slack and a gentle turn in the
   closed front pocket. Check bend radius, connector seating and strain relief.
5. Populate, inspect, flash and test the main board before covering its pads.
   Fit PCB stabilizers. Clip several MX switches into the plate and align
   pins straight into supported sockets. Check travel before adding the rest.
6. The switches retain the main board. No screw passes through that PCB.
   The 18 mm cavity assumes a 3.5 mm plate underside to PCB top gap and
   1.6 mm PCB. This leaves {udb["main_underside"]:g} mm underneath. The model
   allows 4.5 mm mainboard projections over the USB area. Check the actual
   gaps, connector envelope, loose wire, board flex and insulation.
7. Connect the main JST with power disconnected and lower the populated plate.
   Use {len(holes)} M3 through bolts (try 30 mm), washers and nuts around the
   perimeter. Verify thread engagement. Tighten evenly without stressing the
   acrylic. Fit feet tall enough to clear protruding nuts, then fit keycaps.

UDB dimensions from Unified-Daughterboard/UDB-C-JSH, revision 2b6c52a.
https://github.com/Unified-Daughterboard/UDB-C-JSH/tree/2b6c52aa2de6f9f60ca99c6250e4bdf01e8f4eea
https://github.com/Unified-Daughterboard/Unified-Daughterboard.github.io/blob/main/info-designer-case.md
Prototype dimensions only. No physical fit, load, vibration or thermal qualification.
""")


def write_mount(folder,model):
    """Top view of the base and a magnified view of the centered rear mount."""
    u = model["daughterboard"]
    x0,y0,x1,y1 = model["outer"]
    cx = u["x"]
    jack_x,jack_y = model["jack"]
    left,top,right,bottom = model["pcb"]
    width,height = x1-x0,y1-y0

    def drawing(detail):
        frame = "M"+" L".join(f"{x:g} {y:g}" for x,y in model["frame"])+" Z"
        lines = [f'<rect x="{x0}" y="{y0}" width="{width}" height="{height}" rx="1" fill="#d9e2e7"/>',
                 f'<path d="{frame}" fill="#425565"/>',
                 f'<rect x="{left}" y="{top}" width="{right-left}" height="{bottom-top}" fill="none" stroke="#587589" stroke-dasharray="2 1" stroke-width=".35"/>']
        for x,y in model["holes"]:
            lines.append(f'<circle cx="{x}" cy="{y}" r="1.65" fill="#fbfaf4"/>')
        lines.extend([f'<rect x="{cx-9}" y="{y0+2}" width="18" height="16.5" rx="2" fill="#196757"/>',
                      f'<rect x="{cx-4.47}" y="{y0+2}" width="8.94" height="7.9" rx=".4" fill="#f3f5f8" stroke="#82929e" stroke-width=".2"/>',
                      f'<rect x="{cx-3}" y="{y0+14.5}" width="6" height="4.25" fill="#fffdf5"/>'])
        for x,y in u["holes"]:
            lines.append(f'<circle cx="{x}" cy="{y}" r="1.85" fill="#aac3bf"/><circle cx="{x}" cy="{y}" r="1.1" fill="#14333d"/>')
        if detail:
            lines.append(f'<text x="{cx}" y="{y0+6.6}" text-anchor="middle" font-size="1.55">USB-C</text>')
            lines.append(f'<text x="{cx}" y="{y0+12.6}" text-anchor="middle" fill="#fff" font-size="1.65">C5-JSH</text>')
            lines.append(f'<text x="{cx}" y="{y0+17}" text-anchor="middle" font-size="1.22">JST</text>')
        else:
            lines += [f'<path d="M{cx} {y0+18.75} v10 C{cx} {top+height*.48} {jack_x-9} {bottom-25} {jack_x-9} {bottom+4} q0 4 4 4 h1 q4 0 4 -4 V{jack_y+2}" stroke="#d38108" stroke-width="2.3" fill="none"/>',
                      f'<rect x="{jack_x-3}" y="{jack_y-2}" width="6" height="4.5" fill="#23394d"/>']
        return "".join(lines)
    scale = min(660/width,285/height)
    mark = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 432">
<rect width="1080" height="432" fill="#fbfaf4"/>
<g font-family="Helvetica, Arial, sans-serif" fill="#172933">
<text x="26" y="38" font-size="22" font-weight="bold">Inside the base</text>
<text x="720" y="38" font-size="22" font-weight="bold">Rear USB-C mount</text>
<text x="26" y="66" font-size="16">Top view. Main PCB shown as a dashed outline.</text>
<text x="720" y="66" font-size="16">22 x 12 mm opening</text>
<g transform="translate(26 92) scale({scale}) translate({-x0} {-y0})">{drawing(False)}</g>
<svg x="720" y="92" width="332" height="249" viewBox="{cx-14} {y0} 28 21" overflow="hidden">{drawing(True)}</svg>
<text x="26" y="410" font-size="16" fill="#935904">JST-SH harness · schematic path along the floor</text>
<text x="720" y="374" font-size="16">4 x M2 on 14 x 12.5 mm centers</text>
<text x="720" y="400" font-size="16">2 mm spacers · 2 mm rear recess</text>
</g></svg>'''
    (folder/"Mount.svg").write_text(mark)
