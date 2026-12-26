"""A self-contained, local status document. No server or network requests."""
import html
import subprocess
import sys
import time

from smilepcb.build_progress import LABELS, duration

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#111215;color:#f7f7f8;color-scheme:dark;font:15px/1.5 -apple-system,BlinkMacSystemFont,sans-serif}
main{width:min(94%,540px);margin:clamp(16px,6vh,72px) auto;padding:clamp(18px,4vw,32px);background:#1e1f22;border:1px solid #393b40;border-radius:17px}
header,li,footer{display:flex;align-items:center;gap:12px}
header{justify-content:space-between;font-weight:650}
header span:before{content:"";display:inline-block;background:#f8dc55;border-radius:50%;width:10px;height:10px;margin-right:8px}
time,small{font:13px ui-monospace,monospace;color:#b7b9c0}
h1{letter-spacing:-.03em;line-height:1.2;font-size:26px;margin:24px 0 6px}
p{color:#c0c2c8;margin:0;overflow-wrap:anywhere}
ol{margin:22px 0 0;list-style:none;padding:12px 0 0;border-top:1px solid #37383b}
li{min-height:39px;font-size:14px}
li span{flex:1}
i{width:21px;height:21px;border-radius:50%;font:600 13px/21px sans-serif;text-align:center;background:#243d35;color:#88e9bc}
.live i{border:2px solid #675d2a;border-top-color:#ffdf56;animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.live i{animation:none}}
.live,.live small{color:#ffdf56}
.failed,.failed small{color:#ff9c93}
.failed i{background:#522f32;color:#ff9c93}
progress{width:100%;accent-color:#f8dc55}
aside{border-top:1px solid #37383b;padding-top:15px;margin-top:14px;font-size:14px}
footer{flex-wrap:wrap;margin-top:18px}
a{display:block;padding:12px 14px;text-align:center;font-weight:600;font-size:14px;border-radius:8px;border:1px solid #55565a;color:inherit;text-decoration:none;flex:1 0 auto}
a:first-child{background:#f8dc55;border-color:#f8dc55;color:#191919}
a:hover{filter:brightness(1.12)}
"""


class Page:
    def __init__(self, folder, project):
        self.path = folder / "Progress.html"
        self.name = html.escape(project["name"][:96])
        self.profile = "STM32F072" if project["controller"] == "stm32" else "Pro Micro RP2040"
        self.profile += " · Per-key RGB" if project["rgb"] else " · No RGB"
        self.info = None
        self.disabled = False

    def launch(self):
        if sys.platform == "darwin" and sys.stdout.isatty() and not self.disabled:
            try:
                subprocess.run(["/usr/bin/open", str(self.path)], timeout=3,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass  # Terminal remains usable even without a default browser.

    def update(self, progress, state, detail, fraction):
        if self.disabled:
            return
        try:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(self.render(progress, state, detail, fraction), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            self.disabled = True
            print("Progress page unavailable. Follow the build in Terminal.", file=sys.stderr)

    def render(self, progress, state, detail, fraction):
        now = time.monotonic()
        elapsed = duration(now - progress.started)
        rows = "".join(f"<li><i>✓</i><span>{LABELS[key]}</span><time>{duration(seconds)}</time></li>"
                       for key, seconds in progress.history)
        done = state == "done" and self.info is not None
        failed = state == "failed" or (state == "done" and not done)
        css, icon = ("failed", "×") if failed else ("done", "✓") if done else ("live", "")
        rows += (f'<li class="{css}"><i>{icon}</i><span>{LABELS[progress.key]}</span>'
                 f'<time>{duration(now-progress.since)}</time></li>')
        script = ""
        if done:
            title = "Ready for review"
            note = ("ERC 0 · DRC 0 · 0 opens · " + html.escape(str(self.info["firmware"])))
            if self.info.get("unassigned"):
                note += "<br>Review disabled KC_NO positions in the guide."
            note += ('<footer><a href="./Order/Guide.html">Open order guide</a>'
                     '<a href="./Order.zip" download>Save Order.zip</a></footer>')
        elif failed:
            title, note = "Build stopped", "Check Terminal for the error. Do not use files from this run."
        else:
            title = "Building on this Mac"
            note = html.escape(detail) or "Keep Terminal open. You can close this page and reopen it from Results."
            if fraction is not None:
                note += f'<progress aria-label="Download" value="{fraction}" max="1"></progress>'
            # A killed process cannot write a final page. Stop refreshing rather
            # than showing an endless spinner on a stale document.
            script = """<script>
if (Date.now() - %d > 60000) {
  document.querySelector('h1').textContent = 'Updates stopped';
  document.querySelector('aside').textContent = 'Check Terminal for the latest status.';
  document.querySelector('.live').className = 'failed';
} else { setTimeout(() => location.reload(), 2500); }
</script>""" % int(time.time()*1000)
        return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>{title} · SmilePCB</title><style>{STYLE}</style>
<main><header><span>SmilePCB</span><time>{elapsed}</time></header>
<h1>{title}</h1><p>{self.name} · {self.profile}</p><ol>{rows}</ol><aside>{note}</aside></main>{script}</html>"""
