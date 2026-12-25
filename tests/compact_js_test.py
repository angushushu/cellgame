"""The browser's reader of the compact map (shared/compact_map.js) agrees with Python's, tick by tick."""
import base64
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from celltide.shared import WEB_ASSETS
from celltide.shared.compact_map import FORMAT, MapReceiver, MapSender
from celltide.shared.models import WorldArrays
from compact_games import play


def total(values):
    found = 0
    for value in values.ravel().tolist():
        found = (found * 31 + value) & 0xFFFFFFFF
    return found


def stream(ticks):
    """(messages, what Python understands of each)."""
    sender, receiver = MapSender(ticks[0].world, ticks[0].number, ticks[0].organisms), MapReceiver()
    messages = [sender.snapshot()]
    for i, tick in enumerate(ticks[1:]):
        delta = tick.delta
        messages.append(sender.delta(tick.world, tick.number, delta["visual_events"], delta["organism_updates"],
                                     delta["organism_removed"]))
        if i == 20:
            messages.append(sender.snapshot())
    seen = []
    for message in messages:
        update = receiver.read(message)
        picture = update.picture
        seen.append({"tick": picture.tick, "layers": {name: total(layer) for name, layer in picture.layers.items()},
                     "food": total(picture.food), "events": update.events, "organisms": picture.organisms})
    return messages, seen


def odd_ticks():
    """Values at their limits, and records that need the long form."""
    first = play(("grazer",), 32, 32, 1, 1)[0]
    world = WorldArrays(32, 32)
    world.owner[2, 3], world.species[2, 3], world.state[2, 3] = 7, -4, 2 ** 32 - 1
    world.energy[2, 3], world.organism[2, 3], world.bonds[2, 3] = -32768, 2 ** 31 - 1, 255
    world.env_food[0], world.fauna[4, 8], world.blocks[4, 0], world.env_temp[:] = 1000.5, 9, 200, 39
    records = {"2147483647": {"id": 2147483647, "note": "新"}}
    delta = {"visual_events": [["attack", 8, 4, 0, 0, 7, 3]], "organism_updates": records, "organism_removed": ["5"]}
    return [first, first._replace(number=9, world=world, organisms={}, delta=delta)]


def check(ticks):
    messages, wanted = stream(ticks)
    rng, last = np.random.default_rng(2), messages[-1]
    damaged = [b"", last, last[:-1], messages[0][:-3]]
    damaged += [messages[0][:i] + bytes([messages[0][i] ^ 64]) + messages[0][i + 1:] for i in rng.integers(0, len(messages[0]), 25)]
    encode = lambda many: [base64.b64encode(message).decode() for message in many]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "stream.json"
        path.write_text(json.dumps({"messages": encode(messages), "damaged": encode(damaged)}), encoding="utf-8")
        run = subprocess.run(["node", str(ROOT / "tests" / "compact_js_reader.cjs"), str(path)], capture_output=True, timeout=90)
    assert run.returncode == 0, run.stderr.decode("utf-8", "replace")[-1500:]
    found = json.loads(run.stdout.decode("utf-8"))
    assert found["format"] == FORMAT
    for js, py in zip(found["seen"], wanted, strict=True):
        assert js == json.loads(json.dumps(py)), (js["tick"], {name for name in js["layers"] if js["layers"][name] != py["layers"][name]},
                                                  [key for key in py if js[key] != py[key]])


if __name__ == "__main__":
    if not shutil.which("node"):
        raise SystemExit("node is needed for this test")
    check(play(("swarm", "hunter", "grazer"), 64, 48, 45, 5))
    check(play(("swarm", "blob"), 37, 90, 25, 8))
    check(odd_ticks())
    for name in ("/compact-entropy.js", "/compact-map.js"):
        assert (ROOT / "shared" / WEB_ASSETS[name][0]).is_file()
    print("COMPACT JS TEST PASSED")
