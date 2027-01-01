'use strict';
/**
 * Proses utama YurLaps (Electron).
 *
 * Tugasnya cuma dua:
 *   1. jalankan mesin Python (`python -m app --electron`) sebagai proses anak,
 *   2. tampilkan UI-nya di jendela aplikasi sendiri.
 *
 * Mesin Python mendengarkan HANYA di 127.0.0.1 dengan port acak, jadi:
 *   - tidak ada dialog firewall Windows,
 *   - UI tidak bisa dibuka dari komputer lain di jaringan,
 *   - tidak ada jendela konsol hitam.
 *
 * Saat dijalankan dari source (belum dibundel), mesin dipanggil lewat
 * interpreter Python yang ditemukan. Saat dibundel (build), mesin dipanggil
 * lewat YurLapsEngine.exe yang disalin electron-builder ke folder resources.
 */
const { app, BrowserWindow, Menu, shell, dialog, ipcMain, screen } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');

const IS_DEV = process.argv.includes('--dev');
const ROOT = path.join(__dirname, '..', '..');          // .../desktop
const REPO = path.join(ROOT, '..');                     // .../stintlab

/** @type {import('node:child_process').ChildProcess | null} */
let engine = null;
/** @type {BrowserWindow | null} */
let win = null;
let engineUrl = '';
let engineToken = '';

/** Layar Live (v2): jendela kedua untuk monitor eksternal. */
/** @type {BrowserWindow | null} */
let liveWin = null;
let liveDisplayId = '';
let liveFullscreen = true;
let livePrefLoaded = false;

/** Renderer overlay tersembunyi per job (v2). jobId -> { win, timer, sender } */
const renderWorkers = new Map();
const RENDER_TIMEOUT_MS = 15 * 60 * 1000;

function isSafeExternalUrl(value) {
  try {
    const url = new URL(String(value || ''));
    return (url.protocol === 'https:' || url.protocol === 'http:') && !!url.hostname;
  } catch {
    return false;
  }
}

function isEngineUrl(value) {
  try {
    return new URL(value).origin === new URL(engineUrl).origin;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// 1. Cari mesin Python
// ---------------------------------------------------------------------------
function engineCommand() {
  // (a) hasil build: resources/engine/YurLapsEngine.exe
  const bundled = path.join(process.resourcesPath || '', 'engine', 'YurLapsEngine.exe');
  if (process.platform === 'win32' && fs.existsSync(bundled)) {
    return { cmd: bundled, args: ['--electron'], cwd: path.dirname(bundled) };
  }
  const bundledPosix = path.join(process.resourcesPath || '', 'engine', 'YurLapsEngine');
  if (process.platform !== 'win32' && fs.existsSync(bundledPosix)) {
    return { cmd: bundledPosix, args: ['--electron'], cwd: path.dirname(bundledPosix) };
  }
  // (b) dari source: python -m app --electron, dijalankan dari folder proyek
  const envPy = process.env.YURLAPS_PYTHON;
  const py = envPy || (process.platform === 'win32' ? 'python' : 'python3');
  return { cmd: py, args: ['-m', 'app', '--electron'], cwd: REPO };
}

// ---------------------------------------------------------------------------
// 2. Jalankan mesin, tunggu satu baris JSON {"event":"ready","port":...}
// ---------------------------------------------------------------------------
function startEngine() {
  return new Promise((resolve, reject) => {
    const { cmd, args, cwd } = engineCommand();
    engine = spawn(cmd, args, {
      cwd,
      env: { ...process.env, PYTHONUNBUFFERED: '1', YURLAPS_ELECTRON: '1' },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });

    let buffer = '';
    let settled = false;
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error('Mesin YurLaps tidak merespons dalam 30 detik.'));
      }
    }, 30000);

    engine.stdout.setEncoding('utf8');
    engine.stdout.on('data', (chunk) => {
      buffer += chunk;
      let nl;
      while ((nl = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (!line) continue;
        if (IS_DEV) console.log('[mesin]', line);
        if (line.startsWith('{')) {
          try {
            const msg = JSON.parse(line);
            if (msg.event === 'ready' && !settled) {
              settled = true;
              clearTimeout(timer);
              engineToken = typeof msg.token === 'string' ? msg.token : '';
              engineUrl = `http://${msg.host}:${msg.port}/`;
              resolve(engineUrl);
            }
          } catch {
            /* bukan JSON: log biasa, abaikan */
          }
        }
      }
    });

    engine.stderr.setEncoding('utf8');
    engine.stderr.on('data', (d) => {
      if (IS_DEV) process.stderr.write(`[mesin:err] ${d}`);
    });

    engine.on('error', (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });

    engine.on('exit', (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`Mesin YurLaps berhenti (kode ${code}).`));
      }
      // Mesin mati mendadak -> tutup jendela supaya tidak menampilkan UI beku
      if (win && !win.isDestroyed() && !app.isQuiting) {
        dialog.showErrorBox(
          'YurLaps berhenti',
          `Mesin timing berhenti (kode ${code}). Aplikasi akan ditutup.\n` +
            'Jika ini berulang, jalankan YurLaps.exe dan kirimkan pesan galat yang muncul.'
        );
        app.isQuiting = true;
        app.quit();
      }
    });
  });
}

// ---------------------------------------------------------------------------
// 2b. Jendela tambahan: Layar Live + renderer overlay tersembunyi (v2)
// ---------------------------------------------------------------------------
function isAllowedEnginePath(url) {
  try {
    const parsed = new URL(url);
    return parsed.origin === new URL(engineUrl).origin;
  } catch {
    return false;
  }
}

function hardenWebContents(contents) {
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  const guard = (event, url) => {
    if (!isAllowedEnginePath(url)) event.preventDefault();
  };
  contents.on('will-navigate', guard);
  contents.on('will-redirect', guard);
  contents.on('will-attach-webview', (event) => event.preventDefault());
}

function dispatchToMain(channel, payload) {
  if (win && !win.isDestroyed()) {
    try { win.webContents.send(channel, payload); } catch { /* window closing */ }
  }
}

// --- Preferensi monitor Layar Live -----------------------------------------
function livePrefPath() {
  return path.join(app.getPath('userData'), 'live-display.json');
}

function loadLivePref() {
  if (livePrefLoaded) return;
  livePrefLoaded = true;
  try {
    const raw = JSON.parse(fs.readFileSync(livePrefPath(), 'utf8'));
    if (raw && typeof raw === 'object') {
      liveDisplayId = raw.displayId === undefined || raw.displayId === null
        ? '' : String(raw.displayId);
      liveFullscreen = raw.fullscreen !== false;
    }
  } catch { /* first run */ }
}

function saveLivePref() {
  try {
    const file = livePrefPath();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify({ displayId: liveDisplayId, fullscreen: liveFullscreen }));
  } catch { /* tidak fatal */ }
}

function listDisplays() {
  try {
    const primaryId = screen.getPrimaryDisplay().id;
    return screen.getAllDisplays().map((display) => {
      const bounds = display.bounds || { width: 0, height: 0 };
      const size = display.size || bounds;
      return {
        id: String(display.id),
        label: display.label || `Monitor ${display.id}`,
        primary: display.id === primaryId,
        internal: display.internal === true,
        width: size.width,
        height: size.height,
        scaleFactor: display.scaleFactor || 1,
      };
    });
  } catch {
    return [];
  }
}

function pickLiveDisplay(preferredId) {
  const displays = screen.getAllDisplays();
  const wanted = preferredId === undefined ? liveDisplayId : String(preferredId || '');
  if (wanted) {
    const match = displays.find((display) => String(display.id) === wanted);
    if (match) return match;
  }
  const primary = screen.getPrimaryDisplay();
  return displays.find((display) => display.id !== primary.id && display.internal !== true)
    || displays.find((display) => display.id !== primary.id)
    || primary;
}

function liveWindowOpen() {
  return !!(liveWin && !liveWin.isDestroyed());
}

function liveStatus() {
  return {
    open: liveWindowOpen(),
    displayId: liveDisplayId,
    fullscreen: liveFullscreen,
    displays: listDisplays(),
  };
}

function pushLiveStatus() {
  dispatchToMain('yurlaps:live-status', liveStatus());
}

// --- Layar Live window -----------------------------------------------------
function placeLiveWindow(display, fullscreen) {
  if (!liveWin || liveWin.isDestroyed() || !display) return;
  const bounds = display.bounds;
  try {
    if (fullscreen) {
      if (!liveWin.isFullScreen()) liveWin.setFullScreen(true);
    } else {
      if (liveWin.isFullScreen()) liveWin.setFullScreen(false);
      liveWin.setBounds({
        x: bounds.x + 40,
        y: bounds.y + 40,
        width: Math.max(640, bounds.width - 80),
        height: Math.max(360, bounds.height - 120),
      });
    }
  } catch { /* display may have disappeared */ }
}

function openLiveWindow(payload) {
  if (!engineUrl) throw new Error('Mesin YurLaps belum siap');
  loadLivePref();
  const opts = (payload && typeof payload === 'object') ? payload : {};
  if (opts.displayId !== undefined && opts.displayId !== null) {
    liveDisplayId = String(opts.displayId || '');
  }
  if (opts.fullscreen !== undefined) liveFullscreen = !!opts.fullscreen;
  const display = pickLiveDisplay(liveDisplayId);
  liveDisplayId = String(display.id);
  saveLivePref();

  if (liveWindowOpen()) {
    placeLiveWindow(display, liveFullscreen);
    pushLiveStatus();
    return liveStatus();
  }

  const bounds = display.bounds;
  liveWin = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    show: false,
    frame: false,
    fullscreen: !!liveFullscreen,
    fullscreenable: true,
    backgroundColor: '#08131d',
    title: 'YurLaps — Layar Live',
    autoHideMenuBar: true,
    icon: path.join(ROOT, 'assets', 'yurlaps.ico'),
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
    },
  });
  liveWin.setMenuBarVisibility(false);
  hardenWebContents(liveWin.webContents);
  liveWin.webContents.on('before-input-event', (_event, input) => {
    const key = String(input.key || '').toLowerCase();
    const mod = input.control || input.meta;
    if (key === 'f5' || (mod && key === 'r')) {
      try { input.preventDefault && input.preventDefault(); } catch { /* ignore */ }
    }
  });
  liveWin.once('ready-to-show', () => {
    if (!liveWin || liveWin.isDestroyed()) return;
    try {
      if (liveFullscreen && !liveWin.isFullScreen()) liveWin.setFullScreen(true);
    } catch { /* ignore */ }
    liveWin.show();
    pushLiveStatus();
  });
  liveWin.on('closed', () => {
    liveWin = null;
    pushLiveStatus();
  });
  liveWin.on('enter-full-screen', pushLiveStatus);
  liveWin.on('leave-full-screen', pushLiveStatus);

  const url = engineUrl + 'live' + (engineToken ? '#t=' + encodeURIComponent(engineToken) : '');
  liveWin.loadURL(url).catch(() => {});
  pushLiveStatus();
  return liveStatus();
}

function closeLiveWindow() {
  if (liveWin && !liveWin.isDestroyed()) {
    try { liveWin.destroy(); } catch { /* ignore */ }
  }
  liveWin = null;
  pushLiveStatus();
  return liveStatus();
}

function handleDisplaysChanged() {
  if (!app.isReady()) return;
  loadLivePref();
  let displays = [];
  try { displays = screen.getAllDisplays(); } catch { displays = []; }
  const ids = new Set(displays.map((display) => String(display.id)));
  if (liveDisplayId && !ids.has(String(liveDisplayId))) {
    liveDisplayId = '';
    try {
      const fallback = pickLiveDisplay('');
      liveDisplayId = String(fallback.id);
      if (liveWindowOpen()) placeLiveWindow(fallback, liveFullscreen);
    } catch { /* screen may be unavailable */ }
    saveLivePref();
  }
  dispatchToMain('yurlaps:displays-changed', listDisplays());
  pushLiveStatus();
}

// --- Renderer overlay tersembunyi ------------------------------------------
function cleanupRenderWorker(jobId, error) {
  const id = String(jobId || '');
  const entry = renderWorkers.get(id);
  if (!entry) return;
  renderWorkers.delete(id);
  if (entry.timer) clearTimeout(entry.timer);
  const worker = entry.win;
  if (worker && !worker.isDestroyed()) {
    try { worker.destroy(); } catch { /* ignore */ }
  }
  if (entry.sender && !entry.sender.isDestroyed()) {
    try {
      entry.sender.send('yurlaps:overlay-done', { jobId: id, error: error || '' });
    } catch { /* ignore */ }
  }
}

function startOverlayWorker(jobId, sender) {
  const id = String(jobId || '').trim();
  if (!/^[A-Za-z0-9_-]{1,80}$/.test(id)) throw new Error('ID job overlay tidak valid');
  if (!engineUrl) throw new Error('Mesin YurLaps belum siap');
  if (renderWorkers.has(id)) return { ok: true, jobId: id, reused: true };

  const worker = new BrowserWindow({
    show: false,
    width: 1280,
    height: 720,
    skipTaskbar: true,
    focusable: false,
    backgroundColor: '#00b140',
    title: 'YurLaps Overlay Renderer',
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
      autoplayPolicy: 'no-user-gesture-required',
    },
  });
  worker.setMenuBarVisibility(false);
  hardenWebContents(worker.webContents);

  const entry = {
    win: worker,
    timer: null,
    sender: (sender && !sender.isDestroyed()) ? sender : null,
  };
  entry.timer = setTimeout(() => {
    cleanupRenderWorker(id, 'Render overlay melewati batas waktu');
  }, RENDER_TIMEOUT_MS);
  renderWorkers.set(id, entry);

  worker.webContents.on('did-fail-load', (_event, code, description) => {
    cleanupRenderWorker(id, 'Renderer overlay gagal dimuat: ' + (description || code || 'unknown'));
  });
  worker.webContents.on('render-process-gone', () => {
    cleanupRenderWorker(id, 'Renderer overlay berhenti mendadak');
  });
  worker.on('closed', () => {
    const current = renderWorkers.get(id);
    if (current && current.win === worker) {
      renderWorkers.delete(id);
      if (current.timer) clearTimeout(current.timer);
      if (current.sender && !current.sender.isDestroyed()) {
        try {
          current.sender.send('yurlaps:overlay-done',
            { jobId: id, error: 'Renderer overlay tertutup sebelum selesai' });
        } catch { /* ignore */ }
      }
    }
  });

  const url = engineUrl + 'overlay-render?job=' + encodeURIComponent(id)
    + (engineToken ? '#t=' + encodeURIComponent(engineToken) : '');
  worker.loadURL(url).catch(() => {});
  return { ok: true, jobId: id };
}

function shutdownRenderWorkers() {
  for (const id of Array.from(renderWorkers.keys())) {
    const entry = renderWorkers.get(id);
    renderWorkers.delete(id);
    if (entry && entry.timer) clearTimeout(entry.timer);
    if (entry && entry.win && !entry.win.isDestroyed()) {
      try { entry.win.destroy(); } catch { /* ignore */ }
    }
  }
}

let displayWatchersReady = false;
function setupDisplayWatchers() {
  if (displayWatchersReady) return;
  displayWatchersReady = true;
  for (const name of ['display-added', 'display-removed', 'display-metrics-changed']) {
    try { screen.on(name, () => handleDisplaysChanged()); } catch { /* ignore */ }
  }
}

// ---------------------------------------------------------------------------
// 3. Jendela
// ---------------------------------------------------------------------------
function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    backgroundColor: '#f7f9fc',
    title: 'YurLaps',
    autoHideMenuBar: true,
    icon: path.join(ROOT, 'assets', 'yurlaps.ico'),
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      autoplayPolicy: 'no-user-gesture-required',
    },
  });

  win.setMenuBarVisibility(false);
  const initialUrl = engineUrl + (engineToken ? '#t=' + encodeURIComponent(engineToken) : '');
  win.loadURL(initialUrl);

  win.once('ready-to-show', () => {
    if (!win || win.isDestroyed()) return;
    win.show();
    win.focus();
    win.webContents.focus();
  });

  const pushFullscreen = () => {
    if (win && !win.isDestroyed()) {
      win.webContents.send('yurlaps:fullscreen', win.isFullScreen());
    }
  };
  win.on('enter-full-screen', pushFullscreen);
  win.on('leave-full-screen', pushFullscreen);

  // Tautan luar dibuka di browser, bukan di dalam jendela aplikasi.
  // Navigasi jendela utama dibatasi ke origin mesin lokal sehingga halaman
  // eksternal tidak pernah mendapat akses ke preload/IPC jendela aplikasi.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeExternalUrl(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  const guardNavigation = (event, url) => {
    if (!isEngineUrl(url)) event.preventDefault();
  };
  win.webContents.on('will-navigate', guardNavigation);
  win.webContents.on('will-redirect', guardNavigation);
  win.webContents.on('will-attach-webview', (event) => event.preventDefault());

  // F5/Ctrl+R sengaja dinonaktifkan: tidak ada "refresh" di aplikasi timing.
  // Ctrl+Shift+R tetap tersedia sebagai pemulihan tampilan yang aman; sesi
  // timing tetap berjalan di mesin lokal.
  win.webContents.on('before-input-event', (event, input) => {
    const k = (input.key || '').toLowerCase();
    const mod = input.control || input.meta;
    if (mod && input.shift && k === 'r') {
      event.preventDefault();
      win.webContents.reload();
      return;
    }
    if (k === 'f5' || (mod && k === 'r')) {
      event.preventDefault();
    }
  });

  win.on('closed', () => {
    win = null;
    // Jendela utama ditutup: Layar Live dan renderer overlay ikut berhenti.
    if (liveWin && !liveWin.isDestroyed()) {
      try { liveWin.destroy(); } catch { /* ignore */ }
    }
    liveWin = null;
    shutdownRenderWorkers();
  });
}

// ---------------------------------------------------------------------------
// 4. Siklus hidup
// ---------------------------------------------------------------------------
app.isQuiting = false;

// --- IPC dari preload ------------------------------------------------------
ipcMain.on('yurlaps:toggle-fullscreen', () => {
  if (!win) return;
  win.setFullScreen(!win.isFullScreen());
});
ipcMain.on('yurlaps:refocus', () => {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
  win.webContents.focus();
});
ipcMain.handle('yurlaps:is-fullscreen', () => (win ? win.isFullScreen() : false));
ipcMain.handle('yurlaps:open-external', (_event, url) => {
  if (!isSafeExternalUrl(url)) throw new Error('URL login tidak valid');
  return shell.openExternal(url);
});

// --- Layar Live ------------------------------------------------------------
ipcMain.handle('yurlaps:live-displays', () => listDisplays());
ipcMain.handle('yurlaps:live-status', () => {
  loadLivePref();
  return liveStatus();
});
ipcMain.handle('yurlaps:live-get-display', () => {
  loadLivePref();
  return { displayId: liveDisplayId, fullscreen: liveFullscreen };
});
ipcMain.handle('yurlaps:live-set-display', (_event, payload) => {
  loadLivePref();
  const opts = (payload && typeof payload === 'object') ? payload : {};
  let wanted = opts.displayId !== undefined && opts.displayId !== null
    ? String(opts.displayId) : liveDisplayId;
  let displays = [];
  try { displays = screen.getAllDisplays(); } catch { displays = []; }
  if (!displays.some((display) => String(display.id) === wanted)) {
    wanted = '';
  }
  if (wanted) liveDisplayId = wanted;
  else if (displays.length) {
    try { liveDisplayId = String(pickLiveDisplay('').id); } catch { liveDisplayId = ''; }
  }
  if (opts.fullscreen !== undefined) liveFullscreen = !!opts.fullscreen;
  saveLivePref();
  if (liveWindowOpen()) {
    try { placeLiveWindow(pickLiveDisplay(liveDisplayId), liveFullscreen); } catch { /* ignore */ }
  }
  pushLiveStatus();
  return liveStatus();
});
ipcMain.handle('yurlaps:live-open', (_event, payload) => openLiveWindow(payload));
ipcMain.handle('yurlaps:live-close', () => closeLiveWindow());

// --- Renderer overlay tersembunyi -----------------------------------------
ipcMain.handle('yurlaps:overlay-render', (event, jobId) => startOverlayWorker(jobId, event.sender));
ipcMain.on('yurlaps:overlay-done', (_event, payload) => {
  const id = payload && typeof payload === 'object' ? payload.jobId : payload;
  const jobId = String(id || '').trim();
  if (jobId) cleanupRenderWorker(jobId, '');
});

// Satu instance saja: dua instance akan berebut port & data
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
      win.webContents.focus();
    }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    try {
      setupDisplayWatchers();
      loadLivePref();
      await startEngine();
      createWindow();
      const { autoUpdater } = require('electron-updater');
      const { configureUpdates } = require('./updates');
      const backend = async action => {
        const headers = { 'Content-Type': 'application/json' };
        if (engineToken) headers['X-YurLaps-Token'] = engineToken;
        const response = await fetch(engineUrl + 'api/update/' + action, { method: 'POST',
          headers, body: '{}' });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.error || 'Pembaruan belum dapat dipasang');
      };
      configureUpdates({ app, ipcMain, autoUpdater, getWindow: () => win,
        prepare: () => backend('prepare'), cancel: () => backend('cancel'),
        stopEngine: () => new Promise((resolve, reject) => {
          const child = engine;
          if (!child || child.exitCode !== null) return reject(new Error('Mesin timing tidak aktif'));
          app.isQuiting = true;
          const timer = setTimeout(() => {
            child.removeListener('exit', done);
            app.isQuiting = false;
            reject(new Error('Mesin belum berhenti. Tunggu penyimpanan selesai sebelum mencoba lagi.'));
          }, 20000);
          function done() { clearTimeout(timer); engine = null; resolve(); }
          child.once('exit', done);
          child.stdin.end();
        })
      });
    } catch (err) {
      dialog.showErrorBox('YurLaps gagal dijalankan', String(err && err.message ? err.message : err));
      app.isQuiting = true;
      app.quit();
    }
  });
}

function stopEngine() {
  if (!engine) return;
  try {
    engine.stdin.end();          // mesin berhenti saat stdin ditutup
  } catch { /* sudah mati */ }
  const child = engine;
  engine = null;
  setTimeout(() => {
    try {
      if (!child.killed) child.kill();
    } catch { /* sudah mati */ }
  }, 3000);
}

app.on('before-quit', () => {
  app.isQuiting = true;
  if (liveWin && !liveWin.isDestroyed()) {
    try { liveWin.destroy(); } catch { /* ignore */ }
  }
  liveWin = null;
  shutdownRenderWorkers();
  stopEngine();
});

app.on('window-all-closed', () => {
  app.isQuiting = true;
  stopEngine();
  app.quit();
});

process.on('exit', stopEngine);
