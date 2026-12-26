"""Board-specific offline assembly instructions and a two-sided location index."""
from collections import Counter
from html import escape
import json

from .manufacturing import MODULE, natural, read, write_csv


def supplies(stage, parts, stats, case):
    extras = [
        ("MX hot-swap socket",stats["keys"],"Kailh CPG151101S11 footprint. Check pickup and hand solder."),
        ("MX switch",stats["keys"],"Choose compatible pins and bottom housing. Check LED clearance."),
        ("Keycap set",1,"Match the widths in KiCad/layout.kle.json including the bottom row."),
    ]
    if parts["U_MCU"].fp==MODULE:
        extras.append(("SparkFun Pro Micro RP2040",1,"Castellated module with integrated USB-C. Hand solder U_MCU."))
    else:
        extras.extend([
            ("Complete UDB C5-JSH",1,"USB daughterboard with fuse and protection."),
            ("Four-wire JST SH harness",1,"Verify both connectors and every pin end to end."),
        ])
    for name,n in sorted(Counter(p.fp.split(":")[-1] for p in parts.values()
                                 if p.fp.startswith("KeyboardParts:STAB_")).items()):
        extras.append((name,n,"PCB-mount stabilizer set. Verify wire span, travel and clearances."))
    if case:
        extras.extend([("M3 bolt kit",len(case["holes"]),"Trial 30 mm bolts, washers and nuts."),
                       ("M2 mounting kit",4,"Conductive regular head under 4 mm, trial 10 mm screws, nuts and washers."),
                       ("M2 spacers",4,"2 mm high. Confirm footprint and screw clearance on C5-JSH."),
                       ("Case plates",1,"See Case/README.txt for materials and part counts."),
                       ("Non-slip feet",4,"Allow clearance for bottom nuts.")])
    write_csv(stage/"Manufacturing/Extras.csv",["Item","Quantity","Check"],extras)
    return "".join(f"<tr><td>{escape(name)}</td><td>{n}</td><td>{note}</td></tr>" for name,n,note in extras)


def locator(parts, pins, case):
    """The bottom view is mirrored left to right, like turning over a real PCB."""
    items = []
    for ref in sorted(parts,key=natural):
        p = parts[ref]
        pin = pins.get(ref)
        items.append([ref,p.value,p.side,p.x,p.y,p.angle,p.kind,pin])
    if case:
        x,y,u,v = case["pcb"]
    else:
        x,y = min(p.x for p in parts.values())-10,min(p.y for p in parts.values())-10
        u,v = max(p.x for p in parts.values())+10,max(p.y for p in parts.values())+10
    data = json.dumps([items,[x,y,u,v]],separators=(",",":")).replace("<",r"\u003c")
    return f'<script type="application/json" id="data">{data}</script>'


def led_instructions(parts,pins,count):
    # Native and imported cores use different LED land patterns.
    patterns = {
        "LED_SMD:LED_SK6812MINI-E_3.2x2.8mm_P1.5mm_ReverseMount":
            ("SK6812MINI-E-012","GND","GND, DIN, switched VDD and DOUT"),
        "KeyboardParts:MINI_E":
            ("SK6812MINI-E Rev02","+5V_RGB","switched VDD, DOUT, DIN and GND"),
    }
    first = parts["LED1"]
    expected = patterns.get(first.fp)
    if not expected:
        raise ValueError("Unknown LED footprint")
    value,net,sequence = expected
    for i in range(1,count+1):
        ref = f"LED{i}"
        if parts[ref].fp!=first.fp or parts[ref].value!=value or pins[ref][2]!=net:
            raise ValueError(f"Unexpected LED type or pin 1 at {ref}")
    return value,sequence


def guide(stage, stats, parts, pins, case):
    cfg = read(stage/"KiCad/keyboard.json")
    qmk = read(stage/"KiCad/qmk/keyboard.json")
    rules = read(stage/"KiCad/keyboard.kicad_pro")["board"]["design_settings"]["rules"]
    name = escape(cfg["name"])
    title = f'{stats["keys"]} keys' + (' / RGB' if stats["leds"] else '')
    fw = stats["firmware_sha256"]
    population = stats["assembly"]
    holes = stats["holes"]
    extras = supplies(stage,parts,stats,case)
    test = {pins[p.ref][2]:p.ref for p in parts.values() if p.kind=="test"}
    point_rows = "".join(f"<tr><td>{r}</td><td>{escape(net)}</td><td>{parts[r].side.title()}</td>"
                         f"<td>{parts[r].x:.3f}</td><td>{parts[r].y:.3f}</td></tr>"
                         for net,r in sorted(test.items(),key=lambda x:natural(x[1])))
    keymap = qmk["layouts"]["LAYOUT"]["layout"]
    codes = cfg["keycodes"]
    if len(codes)!=len(keymap):
        raise ValueError("Keymap count mismatch")
    write_csv(stage/"Firmware/Keys.csv",["Layout index","Row","Column","Keycode"],
              ([i,*key["matrix"],code] for i,(key,code) in enumerate(zip(keymap,codes),1)))
    rgb_steps = rgb_check = ""
    if stats["leds"]:
        led,sequence = led_instructions(parts,pins,stats["leds"])
        if led=="SK6812MINI-E-012":
            led+=" B/1"
        cap = int(qmk["rgb_matrix"]["max_brightness"])
        rgb_steps = f"""<li>Fit {stats["leds"]} reverse-mount <strong>{led}</strong> LEDs.
        The emitting face looks through the routed opening toward the keys. Match pads 1 through 4
        to {sequence}. Confirm the marker on an actual sample before reflow.
        Check each local capacitor and follow the data chain in the schematic.</li>"""
        rgb_check = f"""<li>Check each LED after USB enumeration. The QMK brightness limit is {cap}/255.
        Keep it in place. If a section stays dark, inspect the first dark LED and the preceding
        DOUT connection. Measure the LED rail at the far end, startup current, peak current,
        full-white current and suspend current before approving a batch.</li>"""
    size = case_notes = ""
    if case:
        x,y,u,v = case["pcb"]
        size = f"Expected outer size <strong>{u-x:g} x {v-y:g} mm</strong>. "
        case_notes = f"""<section id="case"><h2>06 &nbsp; Fit the case</h2>
        <p>Layered MX prototype, {u-x+20:g} x {v-y+20:g} mm. Check the
        <a href="Case/README.txt">cut list and stack</a>. Import DXF in mm and cut the
        <a href="Case/Coupon.dxf">test coupon</a> first. Check clip fit, stabilizer sweep,
        connector access, fastener clearance and the actual material thickness.</p>
        <img src="Case/Mount.svg" alt="USB-C at the rear on four M2 spacers, internal harness to the front JST">
        <p>Mount the C5-JSH to the base on four 2 mm spacers, components up, USB-C facing the rear opening.
        Confirm the plug fits the 22 x 12 mm opening and review shield continuity.
        Check clearance below the main PCB. The drawing assumes at most 4.5 mm of downward projection above the USB board.</p>
        <img src="Case/Preview.svg" alt="Plate, closed upper frames, lower USB frames and bottom panel">
        <p><a href="Case/Plate.dxf">Plate</a> &nbsp; <a href="Case/Upper.dxf">Upper</a> &nbsp; <a href="Case/Frame.dxf">Frame</a>
        &nbsp; <a href="Case/Base.dxf">Base</a> &nbsp; <a href="Case/Case.scad">OpenSCAD stack</a></p>
        <ol><li>Install PCB stabilizers. Clip switches into the plate and align pins into supported sockets.</li>
        <li>Place four Frame layers with their openings over the USB port, then two Upper layers.
        Route the harness along the floor and turn it inside the front pocket. Check for pinching.</li>
        <li>With power disconnected, plug in the main JST and lower the populated plate. Fasten evenly,
        add feet and caps, then repeat all key and lighting tests.</li></ol></section>"""
    stripe = "ROW" if pins["D1"][2].startswith("ROW") else "KEY"
    diode = escape(parts["D1"].value)
    unassigned = [str(i) for i,c in enumerate(codes,1) if c=="KC_NO"]
    warning = (f'<p class="notice">Disabled positions in KLE order (starting at 1) &nbsp; {", ".join(unassigned)}. '
               'Confirm these are intentional before ordering. Change the keymap and rebuild if needed.</p>'
               if unassigned else "")
    if parts["U_MCU"].fp==MODULE:
        usb = "Check the USB-C notch, shield stakes and plug clearance against the module."
        resources = '<a href="https://learn.sparkfun.com/tutorials/pro-micro-rp2040-hookup-guide">SparkFun module guide</a> &nbsp;'
        startup = f"""<li>Dry-fit the SparkFun Pro Micro RP2040 component side up on the top pads.
        Align pad 1 and the USB-C end with the notch. Confirm that the module lies flat and the plug clears the case.
        With power off, tack opposite corners. Check registration, then hand solder the castellated edges.
        Inspect for bridges and open joints. Check for power shorts before applying current-limited power.</li>
        </ol></section><section><h2>05 &nbsp; Flash and test</h2><ol>
        <li>Check <a href="Firmware/firmware.uf2">firmware.uf2</a> against the build SHA-256.</li></ol><code>{fw}</code>
        <ol start="2"><li>Hold BOOT while connecting the module to your computer with a USB-C data cable.
        Release BOOT. Confirm the RPI-RP2 volume belongs to this board.
        Copy firmware.uf2 to that drive and wait for the module to restart.</li>
        <li>Reconnect normally. """
    else:
        usb = "Review the USB pair and return path against the actual stack-up."
        resources = """<a href="https://docs.qmk.fm/flashing#stm32-apm32-dfu">QMK DFU</a> &nbsp;
<a href="https://github.com/Unified-Daughterboard/UDB-C-JSH">UDB C5-JSH</a> &nbsp;
"""
        startup = f"""<li>With power disconnected, check for shorts between +5V, +3V3 and GND.
Verify the complete UDB C5-JSH and cable end to end. Pin 1 carries fused +5V, 2 D-, 3 D+, 4 GND.
Do not wire by cable color. Stop if anything differs from the schematic.</li>
<li>Use current-limited first power. Check the regulator output between {test["+3V3"]} and {test["GND"]}.
Disconnect immediately on excess current, heat or incorrect voltage. Remove power before fitting a programming jig.</li></ol></section>
<section><h2>05 &nbsp; Flash and test</h2>
<p>Flash before installing the plate. Test pad coordinates below are the original KiCad X and Y in mm, viewed from above, Y down.</p>
<table><thead><tr><th>Pad</th><th>Signal</th><th>Side</th><th>X</th><th>Y</th></tr></thead><tbody>{point_rows}</tbody></table>
<ol><li>Open QMK Toolbox and select <a href="Firmware/firmware.bin">the matching firmware.bin</a>.
Verify its SHA-256 against the independently saved build receipt.</li></ol><code>{fw}</code>
<ol start="2"><li>Use momentary contacts. Hold BOOT0 ({test["BOOT0"]}) at +3V3 ({test["+3V3"]}).
Never use +5V. Connect the UDB to a USB data port. With BOOT0 held, briefly connect
NRST ({test["NRST"]}) to GND ({test["GND"]}), release reset, then release BOOT0.</li>
<li>Confirm STM32 DFU (0483:DF11) and the target device before clicking Flash. Wait for successful completion.
If DFU is missing, check the data cable, pinout, boot contacts and device driver.</li>
<li>Unplug, remove the jig and reconnect normally. """
    html = f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} | SmilePCB assembly guide</title>
<style>{STYLE}</style>
<header><b>SmilePCB</b><span>Build guide &nbsp; / &nbsp; Prototype</span></header>
<main><p class="label">{name}</p><h1>{title}</h1>
<p>{escape(parts["U_MCU"].value)} &nbsp; / &nbsp; Two copper layers &nbsp; / &nbsp; MX hot-swap</p>
<p class="notice"><b>First article only.</b> Software checks passed. Hardware, part sourcing and physical fit need a prototype review.</p>
<section><h2>01 &nbsp; Verify the build</h2>
<p>Keep the extracted folder together. Open <a href="KiCad/keyboard.kicad_pro">the KiCad project</a> and check
the outline, switch positions, connector, diode orientation and stabilizers. Compare the
<a href="Firmware/Keys.csv">key list</a> with your layout. {codes.count("KC_NO")} unassigned KC_NO entries.</p>{warning}
<p>KiCad {stats["kicad"]} &middot; <a href="Reports/ERC.json">ERC 0</a> &middot;
<a href="Reports/DRC.json">DRC 0</a> &middot; <a href="Reports/DRC-refill.json">DRC after refill 0</a>
&middot; 0 opens &middot; 0 schematic mismatches</p>
<p>Verify <a href="SHA256SUMS">file hashes</a> before use. If you edit the circuit, regenerate
the package and firmware together.</p></section>
<section><h2>02 &nbsp; Order the PCB</h2>
<ol><li>Upload only <a href="Manufacturing/Gerber.zip">Gerber.zip</a> to the bare-board service.
It contains two copper, two mask, two legend and one profile layer, plus separate plated and unplated drill files.</li>
<li>Choose FR-4, two layers, 1.6 mm and 1 oz copper. {size}
Ask the shop to confirm its stack-up and capabilities for {rules["min_track_width"]} mm tracks,
{rules["min_clearance"]} mm clearance and {rules["min_through_hole_diameter"]} mm minimum drill.
{usb}</li>
<li>Overlay all files in the fab viewer. Confirm the profile{", "+str(stats["leds"])+" LED windows" if stats["leds"] else ""},
mask openings and socket holes. Expect {holes["PTH"]} plated and {holes["NPTH"]} non-plated hits.
Stop if holes, slots or copper shift, disappear or flip. Order a small trial run.</li></ol></section>
<section><h2>03 &nbsp; Source the parts</h2>
<p>For assembly use <a href="Manufacturing/BOM.csv">BOM.csv</a> and
<a href="Manufacturing/CPL.csv">CPL.csv</a> together.
{population["lines"]} part groups, {population["smt"]} placements
({population["sides"].get("Top",0)} top, {population["sides"].get("Bottom",0)} bottom).
<a href="Manufacturing/Stencil.zip">Stencil.zip</a> contains the matching paste layers only.</p>
<ol><li>Assign exact supplier part numbers and confirm stock. Review tolerances, ratings and effective
capacitance under bias. Confirm placement capabilities for every populated side and any reverse LEDs. Resolve any substitutions before paying.</li>
<li>CPL positions are KiCad origins in mm, Y up, degrees counterclockwise, both sides in top coordinates.
Verify each footprint's pickup center, side, rotation and pin 1 in the assembler's preview.
Check polarized components and connector orientation. Reject unmatched references.
Supplier-specific pickup offsets and rotation corrections are not applied.</li>
<li>Order <a href="Manufacturing/Extras.csv">these extras</a> separately.
<a href="Manufacturing/Manual.csv">Manual.csv</a> locates the hand-fitted parts already counted below.
The <a href="KiCad/BOM.csv">source component list</a> is for cross-checking only.</li></ol>
<table><thead><tr><th>Item</th><th>Qty</th><th>Check</th></tr></thead><tbody>{extras}</tbody></table></section>
<section><h2>04 &nbsp; Assemble and inspect</h2>
<p>Find a part below. Bottom view flips the board left to right. Marks show footprint origins.
The highlighted part shows pad 1 in yellow when present. Confirm pad shapes and orientation in KiCad.</p>
<div id="locator"><div class="controls"><button id="front">Top</button><button id="back">Bottom</button>
<select aria-label="Find a part" id="ref"></select><button id="fit">Full board</button></div>
<svg id="map" role="img" aria-label="Component position map"></svg><output id="detail"></output></div>
<ol><li>Use ESD precautions. Inspect both sides against the placement map before reflow.
If assembling by hand, fit the passives and ICs first, then the connector and diodes.
Match U_MCU pin 1 to its pad. Point the {diode} stripe at pad 1 on the {stripe} side.</li>
{rgb_steps}
<li>Hand solder the Kailh sockets on the bottom. Align their openings with the drilled holes.
Inspect for bridges, shifted parts and cold joints under magnification.</li>
{startup}Test all {stats["keys"]} positions against
Keys.csv, accounting for disabled entries. Test modifiers and multi-key combinations. Support the sockets from behind.</li>
{rgb_check}</ol>
<p>QMK source is in KiCad/qmk. Review the USB VID and PID before distribution.
Record the first article results before making more units.</p></section>
{case_notes}
<footer>Further reading &nbsp;
{resources}
<a href="https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly">Placement format</a>
</footer></main>{locator(parts,pins,case)}<script>{SCRIPT}</script></html>"""
    (stage/"Guide.html").write_text(html,encoding="utf-8")


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f7f6ef;color:#191c19;font:16px/1.55 system-ui,sans-serif}
main,header{width:min(920px,92%);margin:auto}header,.controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{padding:18px 0;border-bottom:2px solid;justify-content:space-between;font-size:14px}header b{font-size:23px;letter-spacing:-1px}
.label{font:600 14px monospace;text-transform:uppercase;margin-top:3em}h1{font-size:clamp(46px,8vw,82px);letter-spacing:-.06em;line-height:1;margin:0}
h2{font-size:clamp(22px,4vw,32px);line-height:1.15;letter-spacing:-.04em;margin:0 0 18px}
a{color:inherit;text-underline-offset:3px;font-weight:600}a:hover{background:#ffde41}
section,footer{border-top:1px solid #878a82;padding:27px 0}li{margin:12px 0;padding-left:4px}ol{padding-left:22px}
.notice{background:#ffdf4c;padding:16px;margin:26px 0}table{width:100%;font-size:14px;border-collapse:collapse}
th,td{text-align:left;padding:9px 5px;border-bottom:1px solid #c5c6bf;overflow-wrap:anywhere}
code{font-size:13px;overflow-wrap:anywhere}button,select{font:inherit;border:0;padding:7px 12px;cursor:pointer;background:#edf2f2;color:#132337;max-width:100%}
button[aria-pressed=true]{background:#ffdf4c}#locator{background:#0e1e2d;color:white;padding:14px}
#map,img{display:block;width:100%;margin:12px 0}#map{height:clamp(200px,32vw,350px)}
output{display:block;font:14px/1.5 monospace;overflow-wrap:anywhere}
@media print{body{font-size:11pt}#locator,.controls{display:none}table,li,h2{break-inside:avoid}h2{break-after:avoid}}
"""

SCRIPT = r"""
const $=id=>document.getElementById(id);
const [items,[x,y,u,v]]=JSON.parse($('data').textContent);
const select=$('ref'), map=$('map');
let side='bottom', focusPart=null;
const flip=px=>side==='bottom'?x+u-px:px;
function dot(cx,cy,r,fill,label){
  const c=document.createElementNS(map.namespaceURI,'circle');
  for(const [k,val] of Object.entries({cx:flip(cx),cy,r,fill})) c.setAttribute(k,val);
  c.style.cursor='pointer';
  c.onclick=()=>show(label);
  const title=document.createElementNS(map.namespaceURI,'title');
  title.textContent=label;
  c.appendChild(title);
  map.appendChild(c);
}
function draw(){
  map.replaceChildren();
  $('front').setAttribute('aria-pressed',String(side==='top'));
  $('back').setAttribute('aria-pressed',String(side==='bottom'));
  const box=focusPart?[flip(focusPart[3])-14,focusPart[4]-8,28,16]:[x-2,y-2,u-x+4,v-y+4];
  map.setAttribute('viewBox',box.join(' '));
  const rect=document.createElementNS(map.namespaceURI,'rect');
  for(const [k,val] of Object.entries({x,y,width:u-x,height:v-y,fill:'#193349',stroke:'#557187','stroke-width':0.16}))
    rect.setAttribute(k,val);
  map.appendChild(rect);
  for(const [r,,s,px,py,,kind] of items) if(s===side){
    const color=kind==='test'?'#ffde41':kind==='manual'?'#9cb9d0':'#59d6bd';
    dot(px,py,focusPart ? .28 : kind==='manual' ? 1.5 : .85,color,r);
  }
  $('detail').textContent='Select a reference to inspect it. Green for SMT, blue for manual, yellow for test pads.';
  if(focusPart){
    const [r,val,s,px,py,angle,kind,pin]=focusPart;
    dot(px,py,.45,'#ff8366',r);
    if(pin)dot(pin[0],pin[1],.21,'#ffde41',r);
    $('detail').textContent=r+' / '+val+' / '+s+' / KiCad X '+px+' Y '+py+' mm / '+angle+'°'+(pin?' / Pad 1 '+pin[2]:'');
  }
}
function show(r){
  focusPart=items.find(a=>a[0]===r);
  if(focusPart)side=focusPart[2];
  select.value=r;
  draw();
}
select.add(new Option('Find a part',''));
for(const [r] of items)select.add(new Option(r,r));
select.onchange=()=>show(select.value);
$('front').onclick=()=>{side='top';show('')};
$('back').onclick=()=>{side='bottom';show('')};
$('fit').onclick=()=>show('');
draw();
"""
