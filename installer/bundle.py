"""Prepare the static browser download from a local, release-built wheel."""
import argparse
import hashlib
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent


def pack(wheel, dest):
    with ZipFile(wheel) as z:
        for source in (ROOT.parent/"smilepcb").rglob("*.py"):
            name = source.relative_to(ROOT.parent).as_posix()
            if z.read(name) != source.read_bytes():
                raise ValueError("Rebuild the SmilePCB wheel before packaging")
        donor = z.read("smilepcb/stm32/controller-manifest.json")
    dest.mkdir(parents=True, exist_ok=True)
    runner = dest/"runner.zip"
    with ZipFile(runner,"w") as z:
        for name, data in [
            ("__main__.py",(ROOT/"install.py").read_bytes()),
            ("tool_cache.py",(ROOT/"tool_cache.py").read_bytes()),
            ("smilepcb/__init__.py",b""),
            ("smilepcb/build_progress.py",(ROOT.parent/"smilepcb/build_progress.py").read_bytes()),
            ("progress_page.py",(ROOT/"progress_page.py").read_bytes()),
            ("download.py",(ROOT/"download.py").read_bytes()),
            ("tools.json",(ROOT/"macos-arm64.json").read_bytes()),
            ("controller.json",donor),
            (wheel.name,wheel.read_bytes()),
        ]:
            z.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    sha = hashlib.sha256(runner.read_bytes()).hexdigest()
    script = (ROOT/"build.sh").read_text().replace("@RUNNER_SHA@",sha)
    (dest/"build.sh").write_text(script)
    print(wheel.name,sha)


if __name__ == '__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument("wheel",type=Path)
    cli.add_argument("out",type=Path)
    args=cli.parse_args()
    pack(args.wheel,args.out)
