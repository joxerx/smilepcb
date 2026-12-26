"""Apple Silicon bootstrap. Uses only the Python standard library from Apple's CLT."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from smilepcb.build_progress import Progress, PREFIX, LABELS
from progress_page import Page
from download import digest, fetch
from tool_cache import identity, lookup, install

STM_ONLY = {"jre", "freerouting", "dfu", "stm32_hotswap_chiffre.kicad_pcb", "readme.md", "COPYING"}
SUBMODULES = ("chibios", "chibios-contrib", "printf", "lufa", "pico-sdk")


def inputs(folder):
    path = folder/"project.smilepcb.json"
    if path.is_symlink() or path.stat().st_size > 524288:
        raise ValueError("Expected a project up to 512 KiB")
    raw = path.read_bytes()
    project = json.loads(raw)
    if (not isinstance(project,dict) or project.get("format")!="smilepcb-project"
            or type(project.get("version")) is not int or project["version"]!=1
            or type(project.get("rgb")) is not bool or not isinstance(project.get("source"),str)
            or not isinstance(project.get("assignments"),list) or not project["assignments"]
            or not isinstance(project.get("name"),str) or not project["name"].strip()):
        raise ValueError("Download a valid Builder project")
    target = project.get("controller")
    if target not in ("stm32","promicro"):
        raise ValueError("Unknown controller")
    case, physical = project.get("case",False), project.get("physicalRows",False)
    if (type(case) is not bool or type(physical) is not bool
            or (case and target!="stm32") or (physical and target!="promicro")):
        raise ValueError("Invalid controller options")
    return raw, target, case, physical


def run(args, **kwargs):
    return subprocess.run([str(x) for x in args],check=True,**kwargs)


def unpack(archive, dest):
    # Archive hashes come from the launcher, never from the user's project.
    dest.mkdir(parents=True, exist_ok=True)
    run(["/usr/bin/tar","-xf",archive,"--strip-components","1","-C",dest])


@contextmanager
def kicad(dmg, work):
    volume = work/"volume"
    volume.mkdir()
    # Stay read-only and outside /Applications. Don't recursively delete a
    # directory containing a live volume if unplugging it fails.
    run(["/usr/bin/hdiutil","attach","-readonly","-nobrowse","-noautoopen",
         "-mountpoint",volume,dmg], stdout=subprocess.DEVNULL)
    try:
        app = volume/"KiCad/KiCad.app"
        cli = app/"Contents/MacOS/kicad-cli"
        version = subprocess.check_output([str(cli),"version"],text=True).strip()
        if version != "10.0.7":
            raise ValueError("Unexpected KiCad version " + version)
        yield app
    finally:
        for i in range(5):
            if subprocess.call(["/usr/bin/hdiutil","detach",str(volume)],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)==0:
                break
            time.sleep(2)
        else:
            raise RuntimeError("Could not unmount KiCad. Eject the read-only volume at "+str(volume))


def install_common(bundle, files, work, prefix):
    wheels = work/"wheels"
    wheels.mkdir()
    for name, path in files.items():
        if name.endswith(".whl"):
            shutil.copyfile(path,wheels/name)
    wheel, = [n for n in bundle.namelist() if n.endswith(".whl")]
    (wheels/wheel).write_bytes(bundle.read(wheel))
    unpack(files["python"],prefix/"python")
    py = prefix/"python/bin/python3"
    run([py,"-I","-m","pip","--isolated","--disable-pip-version-check",
         "install","--quiet","--no-cache-dir","--no-index","--no-deps","--no-compile",
         *sorted(wheels.glob("*.whl"))])
    # Only the compiled program persists. Keep compiler scratch files out of
    # the installed tree, including when the cache path contains spaces.
    make = work/"make"
    unpack(files["make"],make)
    with (work/"make.log").open("w") as log:
        run(["./configure","--quiet","--without-guile","--disable-nls",
             "--disable-dependency-tracking"],cwd=make,stdout=log,stderr=subprocess.STDOUT)
        run(["/usr/bin/make","-s","-j4"],cwd=make,stdout=log,stderr=subprocess.STDOUT)
    shutil.copy2(make/"make",py.parent/"gmake")
    unpack(files["gcc"],prefix/"gcc")
    run([prefix/"gcc/bin/arm-none-eabi-gcc","-dumpversion"],stdout=subprocess.DEVNULL)
    qmk = prefix/"firmware-src"
    unpack(files["qmk"],qmk)
    for name in SUBMODULES:
        unpack(files[name],qmk/"lib"/name)


def install_stm32(bundle, files, work, prefix):
    unpack(files["jre"],prefix/"jre")
    dfu = work/"dfu"
    unpack(files["dfu"],dfu)
    (dfu/"config.h").write_text("""#define PACKAGE "dfu-util"
#define PACKAGE_VERSION "0.11"
#define PACKAGE_BUGREPORT "https://sourceforge.net/projects/dfu-util/"
#define HAVE_NANOSLEEP 1
#define HAVE_ERR 1
#define HAVE_SYSEXITS_H 1
#define HAVE_UNISTD_H 1
""")
    run(["/usr/bin/cc","-O2","-DHAVE_CONFIG_H","-I.","src/suffix.c","src/dfu_file.c",
         "-o",prefix/"dfu-suffix"],cwd=dfu)
    shutil.copyfile(files["freerouting"],prefix/"freerouting.jar")
    donor = prefix/"controller"
    donor.mkdir()
    manifest = bundle.read("controller.json")
    (donor/"manifest.json").write_bytes(manifest)
    for item in json.loads(manifest)["files"]:
        name = item.get("local",item["path"])
        shutil.copyfile(files[name],donor/name)


def tool_plan(bundle, required, installed, module):
    wheel, = [n for n in bundle.namelist() if n.endswith(".whl")]
    groups = {"common": (wheel, install_common)}
    if not module:
        groups["stm32"] = ("controller.json", install_stm32)
    plan = {}
    needed = {"kicad": required["kicad"]}
    for group, (member, prepare) in groups.items():
        deps = {k:v for k,v in required.items() if k!="kicad" and (k in STM_ONLY)==(group=="stm32")}
        key = identity(group, deps, hashlib.sha256(bundle.read(member)).hexdigest())
        cached = lookup(installed, key)
        if cached is None:
            needed.update(deps)
        plan[group] = (key, cached, prepare)
    return plan, needed


def provision(bundle, files, work, installed, plan):
    prefixes = {}
    for group, (key, cached, prepare) in plan.items():
        if cached is None:
            cached = install(installed, key, partial(prepare, bundle, files, work))
        prefixes[group] = cached
    common = prefixes["common"]
    # Short executable paths for scripts and Make. Keep the user's installed
    # Python, QMK configuration and generated keyboard completely separate.
    (work/"python").symlink_to(common/"python",target_is_directory=True)
    py = work/"python/bin/python3"
    tools = dict(arm_gcc=common/"gcc/bin/arm-none-eabi-gcc",compiler_libraries=[],
                 qmk_home=common/"firmware-src",qmk_bin=py.with_name("qmk"))
    if "stm32" in prefixes:
        stm = prefixes["stm32"]
        tools.update(java=stm/"jre/Contents/Home/bin/java",freerouting_jar=stm/"freerouting.jar",
                     dfu_suffix=stm/"dfu-suffix")
        shutil.copytree(stm/"controller",work/"controller")
    return py, tools


def check_order(folder):
    with ZipFile(folder/"Order.zip") as archive:
        if archive.testzip() is not None:
            raise ValueError("Corrupt package")
        sums = (folder/"Order/SHA256SUMS").read_bytes()
        if archive.read("SHA256SUMS") != sums:
            raise ValueError("Archive manifest differs from the order directory")
        names = {"SHA256SUMS"}
        for line in sums.decode().splitlines():
            sha,rel = line.split("  ",1)
            if rel in names or Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ValueError("Invalid package entry")
            names.add(rel)
            if digest(folder/"Order"/rel)!=sha or hashlib.sha256(archive.read(rel)).hexdigest()!=sha:
                raise ValueError("Package digest mismatch for "+rel)
        if sorted(names)!=sorted(archive.namelist()) or not {"manifest.json","Guide.html"} <= names:
            raise ValueError("Incomplete package")
    info=json.loads((folder/"Order/manifest.json").read_bytes())
    if info.get("checks") != dict(erc=0,drc=0,opens=0,parity=0):
        raise ValueError("Incomplete KiCad reports")
    return info


def received(pending):
    """Use actual curl partial sizes, including resumes and restarts."""
    count = 0
    for path, size in pending:
        try:
            count += size if path.is_file() else min(size, path.with_suffix(".part").stat().st_size)
        except OSError:
            pass  # Between attempts or between rename and stat.
    return count, sum(size for _, size in pending)


def run_engine(command, work, progress):
    # Drain the same stream to disk as before, with only known stage events
    # affecting the UI. No terminal control sequences come from the project.
    env = dict(os.environ, SMILEPCB_BUILD_EVENTS="1")
    with (work/"engine.log").open("wb") as log, subprocess.Popen(
        command, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env
    ) as child:
        try:
            for line in child.stdout:
                log.write(line)
                if line.startswith(PREFIX.encode()):
                    key = line[len(PREFIX):].strip().decode("ascii", errors="replace")
                    if key in LABELS:
                        progress.start(key)
        except BaseException:
            child.terminate()
            raise
        if child.wait():
            raise subprocess.CalledProcessError(child.returncode, command)


def main():
    started = time.monotonic()
    folder = Path.cwd()
    raw,target,case,physical = inputs(folder)
    results = folder/"Results"
    results.mkdir(exist_ok=True)
    result = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=results))
    page = Page(result, json.loads(raw))
    with Progress(sys.stdout, page) as progress:
        progress.start("tools", "Checking the local cache")
        page.launch()
        info = build(started, result, progress, raw, target, case, physical)
        page.info = info
    print(f"{info['keys']} keys, {info['leds']} LEDs. ERC 0, DRC 0, opens 0. QMK {info['firmware']}.")
    print(f"Finished in {time.monotonic()-started:.1f} s.")
    print("Ready:",result/"Order.zip","\nGuide:",result/"Order/Guide.html",flush=True)
    if info.get("unassigned"):
        print("Review disabled KC_NO positions in the guide before ordering.")


def build(started, result, progress, raw, target, case, physical):
    module = target=="promicro"
    cache = Path.home()/"Library/Caches/SmilePCB/downloads"
    cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (cache/".lock").open("a") as lock, ZipFile(sys.argv[0]) as bundle:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            progress.note("Waiting for another SmilePCB build")
            fcntl.flock(lock,fcntl.LOCK_EX)
        progress.note("Checking the local cache")
        locked = time.monotonic()
        required = json.loads(bundle.read("tools.json"))
        if module:
            required = {k:v for k,v in required.items() if k not in STM_ONLY}
        installed = cache.parent/"installed"
        plan, needed = tool_plan(bundle, required, installed, module)
        hits = {group: entry[1] is not None for group,entry in plan.items()}
        looked_up = time.monotonic()
        pending = [(cache/(s["sha256"]+(".dmg" if name=="kicad" else ".archive")), s["size"])
                   for name, s in needed.items()]
        pending = [(path, size) for path, size in pending if not path.is_file()]
        missing = sum(size for _, size in pending)
        reserve = 600000000 if all(hits.values()) else 2500000000
        if (shutil.disk_usage(cache).free < missing+reserve or
                shutil.disk_usage("/private/tmp").free < reserve):
            raise ValueError("Insufficient free space for the downloads and temporary build")
        if missing:
            progress.start("download", measure=partial(received, pending))
        else:
            progress.note("Verifying cached archives")
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs={k:pool.submit(fetch,cache,k,v) for k,v in
                  sorted(needed.items(),key=lambda a:-a[1]["size"])}
            files={k:f.result() for k,f in jobs.items()}
        fetched = time.monotonic()
        # QMK and Make need short paths without spaces. All output and
        # diagnostics that need to persist go to the project directory.
        work=Path(tempfile.mkdtemp(prefix="smile-",dir="/private/tmp"))
        try:
            progress.start("prepare", "Using cached tools" if all(hits.values()) else "Installing tools")
            home=work/"home"
            home.mkdir()
            os.environ.update(HOME=str(home),PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",
                              XDG_CACHE_HOME=str(work/"cache"),XDG_CONFIG_HOME=str(work/"config"),
                              TMPDIR=str(work),GIT_CONFIG_NOSYSTEM="1",
                              PATH=str(work/"python/bin")+":/usr/bin:/bin:/usr/sbin:/sbin")
            py,tools=provision(bundle,files,work,installed,plan)
            provisioned=time.monotonic()
            with kicad(files["kicad"],work) as app:
                tools["kicad_app"]=app
                os.environ["SMILEPCB_KICAD_APP"]=str(app)
                (work/"local.json").write_text(json.dumps(tools,default=str))
                (work/"layout.json").write_bytes(raw)
                args=["promicro"] if module else ["build","--auto-route","--controller-source","controller"]
                if case:
                    args.append("--case")
                if physical:
                    args.append("--physical-rows")
                launched=time.monotonic()
                run_engine([py,"-u","-m","smilepcb.cli",*args,"--tools","local.json","--project","layout.json",
                            "--output","build","--package","Order"], work, progress)
                finished=time.monotonic()
                engine=json.loads((work/"build/result.json").read_bytes())
            progress.start("verify", "Checking the archive and saved files")
            info=check_order(work)
            # Write under a fresh directory. Never replace a previous order.
            shutil.copytree(work/"Order",result/"Order")
            shutil.copyfile(work/"Order.zip",result/"Order.zip")
            (result/"project.smilepcb.json").write_bytes(raw)
            check_order(result)
            saved=time.monotonic()
            timings = dict(lock_s=locked-started, installed_check_s=looked_up-locked,
                           archives_s=fetched-looked_up, provision_s=provisioned-fetched,
                           kicad_mount_s=launched-provisioned, build_and_export_s=finished-launched,
                           unmount_and_save_s=saved-finished)
            # Detailed metrics are subsets of build_and_export_s, not additional work.
            if module:
                details=engine["timing_s"]
            elif engine.get("method")=="spine-first":
                details=dict(route_refill=engine["route_s"],checks=engine["checks_s"],
                             firmware=engine["firmware"]["elapsed_s"])
            else:
                details={}
            record=dict(controller=target,elapsed_s=round(saved-started,2), cache_hits=hits,
                        timing_s={k:round(v,3) for k,v in timings.items()},
                        engine_s=details, export_checks=info["validation"],
                        project_sha256=digest(result/"project.smilepcb.json"),
                        order_sha256=digest(result/"Order.zip"),
                        tools={k:s["sha256"] for k,s in required.items()})
            (result/"build.json").write_text(json.dumps(record,indent=2)+"\n")
            return info
        except BaseException:
            progress.fail()
            print("Build incomplete. Diagnostics:",result,file=sys.stderr)
            diagnostics=result/"Diagnostics"
            diagnostics.mkdir(exist_ok=True)
            for log in work.glob("*.log"):
                shutil.copyfile(log,diagnostics/log.name)
            if (work/"engine.log").exists():
                lines = (work/"engine.log").read_text(errors="replace").splitlines()
                for line in [line for line in lines if not line.startswith(PREFIX)][-3:]:
                    print(line[:300],file=sys.stderr)
            for pattern in ["**/build.log","**/result.json","**/checks/*.json","**/progress.json","*.log"]:
                for item in (work/"build").glob(pattern):
                    if not item.is_file() or item.is_symlink() or "runtime" in item.parts:
                        continue
                    out=result/"Diagnostics"/item.relative_to(work/"build")
                    out.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(item,out)
            raise
        finally:
            if not os.path.ismount(work/"volume"):
                shutil.rmtree(work)


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('SmilePCB cancelled.')
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError) as error:
        sys.exit(f"SmilePCB stopped. {error}")
