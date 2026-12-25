const { app, BrowserWindow, dialog, nativeImage } = require('electron');
const { spawn } = require('node:child_process');
const { existsSync, mkdirSync } = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');

const root = path.resolve(__dirname, '..');
const windows = process.platform === 'win32';
const preferences = { nodeIntegration: false, contextIsolation: true, sandbox: true };
let backend;
let quitting = false;

function startBackend() {
  const venv = path.join(root, 'venv', windows ? 'Scripts/python.exe' : 'bin/python');
  const cwd = app.isPackaged ? app.getPath('userData') : root;
  if (app.isPackaged) mkdirSync(cwd, { recursive: true });
  const python = app.isPackaged
    ? path.join(process.resourcesPath, 'backend', windows ? 'celltide-client.exe' : 'celltide-client')
    : process.env.CELLTIDE_PYTHON || (existsSync(venv) ? venv : windows ? 'python' : 'python3');
  const args = ['--config', path.join(cwd, 'client.properties'), '--http-port', '0'];
  if (!app.isPackaged) args.unshift('-u', '-m', 'client.main');
  const child = spawn(python, args, {
    cwd, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
  });
  backend = child;
  let stderr = '';
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', chunk => {
    process.stderr.write(chunk);
    stderr = (stderr + chunk).slice(-2000);
  });
  const lines = readline.createInterface({ input: child.stdout });
  return new Promise((resolve, reject) => {
    let ready = false;
    const timer = setTimeout(() => reject(new Error(`Python 客户端启动超时。\n${stderr}`)), 30000);
    lines.on('line', line => {
      console.log(line);
      const match = /^\[client\] console page at (http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/)$/u.exec(line);
      if (!ready && match) {
        ready = true;
        clearTimeout(timer);
        resolve(match[1]);
      }
    });
    child.once('error', error => {
      clearTimeout(timer);
      if (!child.pid) backend = undefined;
      reject(new Error(`无法启动 ${python}：${error.message}`));
    });
    child.once('close', (code, signal) => {
      clearTimeout(timer);
      backend = undefined;
      if (quitting) return;
      const error = new Error(`Python 客户端已退出 (${signal || code})。\n${stderr}`);
      if (ready) fail(error);
      else reject(error);
    });
  });
}

function fail(error) {
  if (quitting) return;
  dialog.showErrorBox('Cell Tide 客户端错误', error.message);
  app.quit();
}

async function openGame() {
  const url = await startBackend();
  if (quitting) return;
  const origin = new URL(url).origin;
  const guide = new URL('/guide', url).href;
  const icon = nativeImage.createFromPath(path.join(__dirname, 'build', 'icon.png'));
  if (process.platform === 'darwin' && !app.isPackaged) app.dock.setIcon(icon);
  const win = new BrowserWindow({ width: 1360, height: 900, show: false, title: 'Cell Tide', icon, webPreferences: preferences });
  const restrict = contents => {
    const guard = (event, target) => {
      if (URL.parse(event.url ?? target)?.origin !== origin) event.preventDefault();
    };
    contents.on('will-navigate', guard);
    contents.on('will-redirect', guard);
  };
  restrict(win.webContents);
  win.webContents.setWindowOpenHandler(({ url: target }) => target === guide
    ? { action: 'allow', overrideBrowserWindowOptions: { icon, webPreferences: preferences } }
    : { action: 'deny' });
  win.webContents.on('did-create-window', child => {
    restrict(child.webContents);
    child.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  });
  await win.loadURL(url);
  if (!win.isDestroyed()) win.show();
}

app.on('window-all-closed', () => app.quit());
app.on('before-quit', event => {
  quitting = true;
  const child = backend;
  if (!child) return;
  event.preventDefault();
  if (child.exitCode !== null || child.signalCode !== null) {
    backend = undefined;
    setImmediate(() => app.quit());
    return;
  }
  const force = setTimeout(() => child.kill('SIGKILL'), 1500);
  child.once('close', () => {
    clearTimeout(force);
    app.quit();
  });
  child.kill();
});
app.whenReady().then(openGame).catch(fail);
