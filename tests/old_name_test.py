"""What players made while the game was called CellGame still works."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import celltide.api  # noqa: E402
from celltide.species import flow_design  # noqa: E402
from celltide.species.runtime import load_rule  # noqa: E402

THEME = """
const store = new Map(Object.entries(%s));
global.localStorage = new Proxy({
  getItem: key => store.has(key) ? store.get(key) : null,
  setItem: (key, value) => store.set(key, value), removeItem: key => store.delete(key),
}, {ownKeys: () => [...store.keys()], getOwnPropertyDescriptor: () => ({enumerable: true, configurable: true})});
global.window = {dispatchEvent() {}};
global.document = {documentElement: {dataset: {}}, querySelectorAll: () => [], addEventListener() {}};
require(%s);
console.log(JSON.stringify([Object.fromEntries(store), document.documentElement.dataset.theme]));
"""


def test_old_imports_are_the_same_modules():
    import cellgame.api
    from cellgame.shared.models import Action
    from celltide.shared.models import Action as Now
    assert cellgame.api is celltide.api and Action is Now
    assert celltide.api.__name__ == "celltide.api"
    try:
        import cellgame.no_such_module  # noqa: F401
    except ModuleNotFoundError:
        return
    raise AssertionError("a module that never existed was found")


def test_a_species_copied_from_a_flowchart():
    source = flow_design.design_source(flow_design.DEFAULT_DESIGN)
    assert "from celltide." in source
    assert callable(load_rule(source.replace("from celltide.", "from cellgame.")))


def test_browser_settings_move_to_the_new_name():
    saved = {"cellgame.theme": "light", "cellgame.macros": "[1]", "cellgame.viewMode": "2d",
             "celltide.viewMode": "2.5d", "other": "x"}
    code = THEME % (json.dumps(saved), json.dumps(str(ROOT / "shared" / "theme.js")))
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    store, theme = json.loads(done.stdout)
    assert theme == "light"
    assert store == {"celltide.theme": "light", "celltide.macros": "[1]", "celltide.viewMode": "2.5d", "other": "x"}, store


if __name__ == "__main__":
    test_old_imports_are_the_same_modules()
    test_a_species_copied_from_a_flowchart()
    test_browser_settings_move_to_the_new_name()
    print("OLD NAME TEST PASSED")
