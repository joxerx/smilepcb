"""Cross-check the static replay against the two published 1.4.0 builds."""

import json
from pathlib import Path


site = Path("demo")
report = json.loads(Path("docs/qualification/1.4.0.json").read_text())
inputs = Path("smilepcb/stm32/inputs")
boards = {"ansi61", "compact68"}
assets = {"index.html", "smile.svg", "style.css", "board.js", "replay.js"}
assets.update(f"data/{name}.json" for name in boards)
assert not any(item.is_symlink() for item in site.rglob("*"))
assert {str(f.relative_to(site)) for f in site.rglob("*") if f.is_file()} == assets


def layout(name):
    for row, keys in enumerate(json.loads((inputs / name / "layout.kle.json").read_text())):
        x, width = 0, 1
        for key in keys:
            if isinstance(key, dict):
                assert set(key) == {"w"}
                width = key["w"]
                continue
            yield [round((x + width / 2) * 1905), round((row + 0.5) * 1905), round(width * 1905), key]
            x += width
            width = 1


for name in boards:
    data = json.loads((site / "data" / f"{name}.json").read_text())
    run = next(r for r in report["trials"] if r["fixture"] == f"{name}-rgb")
    assert run["clean_qmk_build"] and run["layers"] == 2
    assert not any(run["independent_saved_copy"].values())
    assert data["version"] == report["version"]
    assert data["elapsed"] == run["elapsed_s"]
    assert len(data["keys"]) == run["switches"] == run["leds"]
    assert data["keys"] == list(layout(name))
    saves = data["snapshots"]
    assert len(saves) == len({s["sha256"] for s in saves}) == 4
    assert saves[-1]["sha256"] == run["board_sha256"]
    assert saves[-1]["vias"] == run["vias"]
    assert all(0 < batch[0] < 16 for batch in data["traces"] + data["vias"])
    assert {t[1] for t in data["traces"]} == {"F", "B"}
    for index, saved in enumerate(saves):
        mask = 1 << index
        segments = sum(t[-1].count("M") for t in data["traces"] if t[0] & mask)
        vias = sum(len(v[-1]) // 2 for v in data["vias"] if v[0] & mask)
        assert segments == saved["segments"] and vias == saved["vias"]
        print(name, index + 1, segments, "segments,", vias, "vias")
