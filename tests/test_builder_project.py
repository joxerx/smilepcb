import json
import sys

import pytest

from smilepcb import cli


def test_project_build_preserves_assignments_and_rgb(monkeypatch, tmp_path):
    saved = tmp_path/"keyboard.smilepcb.json"
    kle = '[["A","B"],["C","D"]]'
    keys = ["KC_D","KC_C","KC_B","KC_A"]
    saved.write_text(json.dumps(dict(format="smilepcb-project",version=1,source=kle,
                                     name="Test",rgb=False,assignments=keys)))
    out = tmp_path/"keyboard"
    seen = []

    def build(layout, config, tools, output, **kwargs):
        assert layout.read_text()==kle
        settings = json.loads(config.read_text())
        assert settings["keycodes"]==keys and settings["rgb"] is False
        assert settings["name"]=="Test" and kwargs["auto_route"]
        seen.append(output)
        return {"complete":True}

    monkeypatch.setattr("smilepcb.stm32.generate.generate_keyboard",build)
    monkeypatch.setattr(sys,"argv",["smilepcb","build","--project",str(saved),"--auto-route",
                                   "--tools","tools.json","--controller-source","donor","--output",str(out)])
    cli.main()
    assert seen==[out]


@pytest.mark.parametrize("flags",[["--rgb"],["--config","other.json"],["--kle","second.json"],["--case"]])
def test_conflicting_inputs(monkeypatch,flags):
    monkeypatch.setattr(sys,"argv",["smilepcb","build","--project","test.json","--tools","tools.json",
                                   "--output","out","--spine-first",*flags])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2


@pytest.mark.parametrize("data", [
    b" " * 524289,
    b'{"version":true,"format":"smilepcb-project"}',
    b'{"version":1,"format":"smilepcb-project","name":"Board","source":"[]","rgb":"false","assignments":[]}',
])
def test_bad_project_never_runs_the_router(tmp_path, monkeypatch, data):
    project = tmp_path / "example.smilepcb.json"
    project.write_bytes(data)
    monkeypatch.setattr("smilepcb.stm32.generate.generate_keyboard",
                        lambda *a, **k: pytest.fail("invalid project reached the router"))
    monkeypatch.setattr(sys, "argv", ["smilepcb", "build", "--project", str(project),
                                     "--tools", "tools.json", "--output", str(tmp_path / "build"),
                                     "--spine-first"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1


def test_incomplete_build_never_exports_case(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("smilepcb.keyboard_tools.load_tools", lambda path: {"kicad_app": "KiCad.app"})
    monkeypatch.setattr("smilepcb.stm32.generate.generate_keyboard", lambda *a, **k: {"complete": False})
    monkeypatch.setattr("smilepcb.manufacturing.package",
                        lambda *a, **k: pytest.fail("incomplete board reached the exporter"))
    order = tmp_path / "order"
    monkeypatch.setattr(sys, "argv", ["smilepcb", "build", "--kle", "input.json",
                                     "--tools", "tools.json", "--output", str(tmp_path / "build"),
                                     "--spine-first", "--package", str(order), "--case"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "Build incomplete" in capsys.readouterr().err
    assert not order.exists()


def test_controller_is_explicit_but_old_saves_work(tmp_path):
    from smilepcb.builder_project import read_project
    path=tmp_path/"layout.json"
    obj=dict(format="smilepcb-project",version=1,name="Keyboard",source='[["A"]]',
             assignments=["KC_A"],rgb=False)
    path.write_text(json.dumps(obj))
    assert read_project(path,"stm32")==('[["A"]]','Keyboard',False,['KC_A'])
    obj["controller"]="promicro"
    path.write_text(json.dumps(obj))
    assert read_project(path,"promicro")[2] is False
    with pytest.raises(ValueError,match='controller'):
        read_project(path,"stm32")


@pytest.mark.parametrize("option", [["--rgb"],["--keycodes","codes.json"]])
def test_module_rejects_conflicting_project_overrides(option, monkeypatch,tmp_path,capsys):
    monkeypatch.setattr(sys,"argv",["smilepcb","promicro","--project","test.json",
                                    "--tools","tools.json","--output",str(tmp_path/"out"),*option])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==1 and "already contains" in capsys.readouterr().err
    assert not (tmp_path/"out").exists()
