"""Translate a Builder v1 save into the same inputs as explicit KLE + config."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .keyboard_layout import PROFILE


def read_project(path, controller):
    with path.open("rb") as stream:
        raw = stream.read(524289)
    if len(raw)>524288:
        raise ValueError("Builder project exceeds 512 KiB")
    obj = json.loads(raw.decode("utf-8"))
    if (not isinstance(obj,dict) or obj.get("format")!="smilepcb-project"
            or type(obj.get("version")) is not int or obj["version"]!=1):
        raise ValueError("Expected a SmilePCB Builder v1 project")
    source, name = obj.get("source"), obj.get("name")
    if (not isinstance(source,str) or not isinstance(name,str) or not name.strip()
            or any(ord(c)<32 for c in name) or type(obj.get("rgb")) is not bool
            or not isinstance(obj.get("assignments"),list)):
        raise ValueError("Invalid layout, board name, RGB setting or keymap in project")
    if obj.get("controller",controller) != controller:
        raise ValueError("Project controller does not match the selected build command")
    return source, name.strip(), obj["rgb"], obj["assignments"]


@contextmanager
def build_inputs(args):
    if args.project is None:
        yield args.kle, args.config
        return
    source, name, rgb, codes = read_project(args.project,"stm32")
    # Ignore all UI state. Files, tool paths and flags only come from the CLI.
    config = dict(schema=1, name=name, profile=PROFILE, rgb=rgb,
                  keycodes=codes)
    with TemporaryDirectory(prefix="smilepcb-inputs-") as folder:
        kle, settings = Path(folder)/"layout.kle.json", Path(folder)/"keyboard.json"
        kle.write_bytes(source.encode("utf-8"))
        settings.write_text(json.dumps(config,indent=2)+"\n",encoding="utf-8")
        yield kle,settings
