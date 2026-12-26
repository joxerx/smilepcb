import io
from pathlib import Path
import subprocess
import sys

import pytest
from smilepcb import build_progress as ui

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'installer'))
try:
    import install as kit
    from progress_page import Page
finally:
    sys.path.pop(0)


class Tty(io.StringIO):
    def isatty(self):
        return True


def test_bytes_and_bars_handle_resume_and_rename(tmp_path):
    a, b = tmp_path/'a.archive', tmp_path/'b.dmg'
    pending = [(a, 10), (b, 20)]
    assert kit.received(pending) == (0, 30)
    a.write_bytes(bytes(10))
    b.with_suffix('.part').write_bytes(bytes(5))
    assert kit.received(pending) == (15, 30)
    assert ui.bar(6, 0, .5) == "███···"
    b.write_bytes(bytes(20))
    assert kit.received(pending) == (30, 30)
    assert ui.bar(12, 0) != ui.bar(12, .5)
    assert ui.bar(12, 40).count("━") == 3


def test_tty_bars_and_cancellation(tmp_path, monkeypatch):
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "62")
    stream = Tty()
    page = Page(tmp_path, dict(name='<b> & "x"', controller='promicro', rgb=True))
    with pytest.raises(KeyboardInterrupt):
        with ui.Progress(stream, page) as p:
            p.start('download', measure=lambda: (15_000_000, 30_000_000))
            live = page.path.read_text()
            assert '15.0 / 30.0 MB' in live and 'value="0.5"' in live
            assert 'location.reload()' in live and 'href=' not in live
            p.start('route')
            raise KeyboardInterrupt
    result = page.path.read_text()
    assert 'Build stopped' in result and 'href=' not in result and 'location.reload' not in result
    assert '&lt;b&gt; &amp; &quot;x&quot;' in result
    text = stream.getvalue()
    assert text.count('✓') == text.count('×') == 1
    assert all(len(line) < 62 for line in text.splitlines())
    assert '█' in text and '━' in text


def test_no_links_until_confirmed_even_when_output_exists(tmp_path):
    (tmp_path/'Order.zip').touch()
    page = Page(tmp_path, dict(name='Name',controller='stm32',rgb=False))
    stream = io.StringIO()
    with ui.Progress(stream, page) as p:
        p.start('verify')
        assert 'href=' not in page.path.read_text()
        page.info = dict(firmware='firmware.bin',unassigned=[1])
    result = page.path.read_text()
    assert 'Ready for review' in result and 'location.reload' not in result
    assert 'KC_NO' in result and './Order.zip' in result and './Order/Guide.html' in result
    assert '\r' not in stream.getvalue()


def test_interactive_cli_leaves_json_untouched(monkeypatch):
    monkeypatch.delenv("SMILEPCB_BUILD_EVENTS",raising=False)
    monkeypatch.setenv("TERM", "xterm")
    stream = Tty()
    monkeypatch.setattr(sys, "stderr", stream)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    with ui.cli_progress():
        ui.phase('route', 'noisy')
        ui.phase('qmk')
        ui.phase(None)
        print('{}')
    assert stream.getvalue().count('✓') == 2
    assert out.getvalue() == '{}\n'
    assert not ui.reporting()


def test_launcher_events_and_nonzero_exit(tmp_path):
    page = Page(tmp_path,dict(controller='stm32',rgb=True,name='board'))
    stream = io.StringIO()
    with pytest.raises(subprocess.CalledProcessError):
        with ui.Progress(stream,page) as p:
            kit.run_engine([sys.executable,'-c',
                'import os; assert os.environ["SMILEPCB_BUILD_EVENTS"]=="1";'
                'print("::smilepcb-stage::route");print("::smilepcb-stage::unknown");'
                'print("::smilepcb-stage::checks");print("DRC failed");exit(1)'],tmp_path,p)
    assert 'KiCad ERC / DRC' in page.path.read_text() and 'Order.zip' not in page.path.read_text()
    assert 'DRC failed' in (tmp_path/'engine.log').read_text() and 'unknown' not in stream.getvalue()


def test_page_only_opens_for_interactive_mac(tmp_path,monkeypatch):
    page = Page(tmp_path,dict(controller='stm32',rgb=True,name='board'))
    calls=[]
    monkeypatch.setattr(sys,'platform','darwin')
    monkeypatch.setattr(sys,'stdout',io.StringIO())
    monkeypatch.setattr(subprocess,'run',lambda args,**kw:calls.append(args))
    page.launch()
    assert not calls
    monkeypatch.setattr(sys,'stdout',Tty())
    page.launch()
    assert calls==[['/usr/bin/open',str(tmp_path/'Progress.html')]]
