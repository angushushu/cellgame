"""Freeze the installed Cell Tide client for the current OS and architecture."""
from pathlib import Path

import PyInstaller.__main__

root = Path(__file__).resolve().parent.parent
out = root / 'desktop' / '.packaging'
PyInstaller.__main__.run([
    '--noconfirm', '--onedir', '--name', 'celltide-client',
    '--distpath', str(out / 'dist'), '--workpath', str(out / 'work'),
    '--specpath', str(out), '--collect-data', 'celltide',
    '--collect-submodules', 'websockets',
    '--add-data', f'{root / "species"}:celltide/species',
    '--add-data', f'{root / "server" / "default_world_rules.py"}:celltide/server',
    str(root / 'desktop' / 'backend_entry.py'),
])
