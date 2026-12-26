# Builder archive

The two public assets for the Apple Silicon launcher are generated from this
directory and a wheel. See [the user workflow](../docs/manufacturing.md).
From the source root, with the site's checkout available as a sibling:

```sh
python3 -m build --wheel
python3 installer/bundle.py dist/smilepcb-2.3.0-py3-none-any.whl ../site/builder/kit
(cd ../site && node --test tests/*.test.mjs)
```

Build the wheel and the launcher from the same checkout. Deploy both assets
together. The site checks the runner digest against the script before creating
an archive in the browser. The ZIP contains the unchanged `build.sh` asset
as `Build.command` with Unix mode 0755. The data files use 0644. The script
checks the runner again on the Mac.
The website and its release process are the trust boundary for the script.
This integrity check does not sign the script or attest a third-party ZIP.

The runner is a zipapp that starts under the Python shipped with Apple
Command Line Tools. Its packaged wheel runs inside a private standalone
CPython with only the dependencies needed for keyboard builds and QMK.
The separate MCP server is outside this environment. Downloads are pinned in
`macos-arm64.json`. Review upstream releases, hashes and file sizes before
changing a pin. Keep the donor manifest, KiCad version and Freerouting JAR
consistent with the corresponding engine checks.

## Local progress

The interactive launcher writes `Results/<run>/Progress.html` atomically and
opens it once with macOS. The page reloads the local file while the job runs.
It needs no server. The launcher also shows per-stage progress in Terminal.
Direct CLI builds render on interactive stderr. The launcher requests stage
events from the child CLI and records its output in the private build log.
The two views consume the same events. Only the verified run links to the guide.

## Qualification

Use a new home directory with only the project ZIP under Downloads. Extract
the ZIP for the short command, or leave it zipped for the automatic extraction
command. Run with an empty environment and the system PATH. For example,
save the generated command in `command.sh` and run the following from the
isolated test directory:

```sh
mkdir -p tmp
/usr/bin/env -i HOME="$PWD/home" TMPDIR="$PWD/tmp/" PATH=/usr/bin:/bin:/usr/sbin:/sbin /bin/zsh -f command.sh
```

Run the same command twice. On the second run check the cache hits in
`build.json`, the check reuse decision and the new DRC-refill report.
Test an RGB STM32 layout and a compatible RGB two-bank RP2040 layout in
separate homes. Verify the saved ERC and both DRC reports, the Gerber
layers and drill files, and the BIN or UF2 against its checksum. Retest
without the cached tools when changing the dependency lock. An empty home
exercises provisioning but does not test the Apple setup dialog itself.
