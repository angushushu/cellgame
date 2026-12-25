"""Start the frozen backend outside the checkout and verify bundled routes."""
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import ProxyHandler, build_opener

base = Path(__file__).resolve().parent / '.packaging' / 'dist' / 'celltide-client'
exe = base / ('celltide-client.exe' if os.name == 'nt' else 'celltide-client')
with TemporaryDirectory() as folder:
    log = Path(folder) / 'backend.log'
    with log.open('wb') as output:
        process = subprocess.Popen([str(exe), '--http-port', '0', '--config', 'client.properties'],
                                   cwd=folder, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                text = log.read_text(encoding='utf-8', errors='replace')
                match = re.search(r'http://127\.0\.0\.1:\d+/', text)
                if match or process.poll() is not None:
                    break
                time.sleep(0.2)
            if not match:
                raise RuntimeError(f'Backend did not start:\n{text}')
            client = build_opener(ProxyHandler({}))
            with client.open(match[0], timeout=5) as response:
                page = response.read().decode('utf-8')
            # Everything the page loads has to be in the bundle too.
            files = re.findall(r'<(?:script|link)[^>]*?(?:src|href)="/([^"]+)"', page)
            if len(files) < 10:
                raise RuntimeError(f'Only {len(files)} scripts and styles found on the page')
            for route in ('', 'guide', 'api/state', 'api/species?name=beginner', *files):
                with client.open(match[0] + route, timeout=5) as response:
                    if response.status != 200 or not response.read():
                        raise RuntimeError(f'Invalid response for {route}')
        finally:
            # Rule workers can inherit the redirected log handle on Windows.
            # Stop the tree while the parent PID still identifies its workers.
            if os.name == 'nt' and process.poll() is None:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               capture_output=True, timeout=10)
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
