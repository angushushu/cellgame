"""Cell Tide: multiplayer cellular automata.

The source checkout keeps its components at the project root. Published wheels
install them under this namespace to avoid generic top-level package names.
"""
from __future__ import annotations

import importlib
import sys
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import ModuleSpec
from pathlib import Path

__version__ = "0.3.0"

_source_root = Path(__file__).resolve().parent.parent
if (_source_root / "pyproject.toml").is_file() and (_source_root / "species" / "composer.py").is_file():
    __path__.append(str(_source_root))


class _OldName(MetaPathFinder, Loader):
    """``import cellgame...`` still works: the game's name before 0.3.0.

    Species that players wrote, or copied from their flowcharts, say it. They
    get the very same modules, not second copies.
    """

    def find_spec(self, fullname: str, path=None, target=None) -> ModuleSpec | None:
        return ModuleSpec(fullname, self) if fullname.split(".")[0] == "cellgame" else None

    def exec_module(self, module) -> None:
        name = module.__name__
        sys.modules[name] = importlib.import_module("celltide" + name[len("cellgame"):])


if not any(type(finder).__name__ == "_OldName" for finder in sys.meta_path):
    sys.meta_path.insert(0, _OldName())
