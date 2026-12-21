"""Freeze the installed CellGame client for the current OS and architecture."""
from pathlib import Path

import PyInstaller.__main__

root = Path(__file__).resolve().parent.parent
out = root / 'desktop' / '.packaging'
PyInstaller.__main__.run([
    '--noconfirm', '--onedir', '--name', 'cellgame-client',
    '--distpath', str(out / 'dist'), '--workpath', str(out / 'work'),
    '--specpath', str(out), '--collect-data', 'cellgame',
    '--collect-submodules', 'websockets',
    '--add-data', f'{root / "species"}:cellgame/species',
    '--add-data', f'{root / "server" / "default_world_rules.py"}:cellgame/server',
    str(root / 'desktop' / 'backend_entry.py'),
])
