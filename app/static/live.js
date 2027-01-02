/* ============================================================================
   YurLaps Layar Live (v2) — external-display live timing window.
   ----------------------------------------------------------------------------
   Reads the same local live payload as the website Live page
   (/api/live/state + SSE "live_state" events) and draws it with the shared
   1920x1080 canvas renderer (overlay-canvas.js) over a dark background.
   Overlay appearance follows the global overlay settings; changes broadcast
   as SSE "overlay_config" update the screen immediately.  No rendering of
   post-race videos happens here.
   ========================================================================== */
(function(){
'use strict';

const OV = window.YurLapsOverlay;
const canvas = document.getElementById('liveCanvas');
const ctx = canvas ? canvas.getContext('2d') : null;
const connEl = document.getElementById('liveConn');
const fsBtn = document.getElementById('liveFsBtn');

let settings = null;
let language = 'id';
let payload = null;
let mode = 'practice';
let source = null;
let lastSseAt = 0;
let sseOpen = false;
let pollInFlight = false;
let raf = 0;
let rowMotion = null;
let motionMode = '';
let motionSession = '';

function normalizeMode(value){
  return ['quick', 'event', 'practice'].indexOf(String(value || '')) >= 0
    ? String(value) : 'practice';
}

function authReady(){
  const auth = window.YurLapsAuth;
  if(auth && auth.ready && typeof auth.ready.then === 'function')
    return Promise.resolve(auth.ready).catch(() => {});
  return Promise.resolve();
}

async function fetchJson(path){
  const response = await fetch(path, {credentials:'same-origin', cache:'no-store'});
  const data = await response.json();
  if(!response.ok || (data && data.ok === false))
    throw new Error((data && data.error) || ('HTTP ' + response.status));
  return data;
}

function setConn(text, level){
  if(!connEl) return;
  if(!text){ connEl.hidden = true; connEl.textContent = ''; return; }
  connEl.hidden = false;
  connEl.textContent = text;
  connEl.className = 'live-chip' + (level === 'muted' ? ' muted' : '');
}

function applyConfig(config){
  if(!config || typeof config !== 'object' || !OV) return;
  if(config.settings) settings = OV.normalizeSettings(config.settings);
  if(config.language) language = OV.normalizeLanguage(config.language);
}

async function loadConfig(){
  try {
    const data = await fetchJson('/api/overlay/config');
    applyConfig(data.config);
  } catch (_) { /* keep previous/last known settings */ }
}

async function loadState(fromPoll){
  try {
    const data = await fetchJson('/api/live/state');
    if(data && data.payload){
      payload = data.payload;
      mode = normalizeMode(data.mode);
      if(fromPoll && !sseOpen) setConn('Mode polling', 'muted');
    }
    return true;
  } catch (_) {
    if(fromPoll && !sseOpen) setConn('Menunggu server…', 'muted');
    return false;
  }
}

function resize(){
  if(!OV) return;
  const scale = Math.max(0.05, Math.min(window.innerWidth / OV.WIDTH,
                                         window.innerHeight / OV.HEIGHT));
  canvas.style.width = Math.round(OV.WIDTH * scale) + 'px';
  canvas.style.height = Math.round(OV.HEIGHT * scale) + 'px';
}

function drawPlaceholder(){
  if(!ctx || !OV) return;
  ctx.clearRect(0, 0, OV.WIDTH, OV.HEIGHT);
  ctx.fillStyle = 'rgba(230,238,248,0.62)';
  ctx.font = "600 36px 'Segoe UI', system-ui, -apple-system, Roboto, Arial, sans-serif";
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('Menunggu data lintasan…', OV.WIDTH / 2, OV.HEIGHT / 2);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
}

function monotonicNow(){
  return (window.performance && typeof window.performance.now === 'function')
    ? window.performance.now() : Date.now();
}

function draw(){
  if(ctx && OV){
    if(settings && payload){
      const nowSec = Date.now() / 1000;
      const nowMs = monotonicNow();
      const state = OV.resolveLiveState(payload, nowSec, mode);
      if(!rowMotion){
        // Getter so an OS reduced-motion change is honoured on the next frame.
        rowMotion = OV.createRowMotion({
          get reducedMotion(){ return OV.prefersReducedMotion(); }
        });
      }
      const session = String(state.session_id || state.name || '');
      if(mode !== motionMode || session !== motionSession){
        motionMode = mode;
        motionSession = session;
        rowMotion.reset(state.rows, nowMs);
      }
      const motion = rowMotion.update(state.rows, nowMs);
      OV.render(ctx, settings, state, {
        language: language, background: 'transparent',
        fullWidth: true, motion: motion
      });
    } else {
      drawPlaceholder();
    }
  }
  raf = window.requestAnimationFrame(draw);
}

function connect(){
  if(typeof EventSource !== 'function') return;
  try { if(source) source.close(); } catch (_) {}
  source = new EventSource('/api/events');
  source.onopen = () => {
    sseOpen = true;
    lastSseAt = Date.now();
    setConn('', '');
    loadState(false);
    loadConfig();
  };
  source.onmessage = (ev) => {
    sseOpen = true;
    lastSseAt = Date.now();
    setConn('', '');
    let env;
    try { env = JSON.parse(ev.data); } catch (_) { return; }
    if(!env || typeof env !== 'object') return;
    if(env.kind === 'live_state' && env.payload){
      payload = env.payload;
      mode = normalizeMode(env.mode);
    } else if(env.kind === 'overlay_config'){
      applyConfig(env.config);
    } else if(env.kind === 'race_event'){
      const event = env.event || {};
      if(event.kind === 'countdown' || event.kind === 'go' || event.kind === 'finish'){
        // Make sure clock/countdown transitions show up as soon as possible.
        loadState(false);
      }
    }
  };
  source.onerror = () => {
    sseOpen = false;
    setConn('Menghubungkan ulang…', '');
  };
}

function setupFullscreen(){
  if(!fsBtn) return;
  const shell = window.yurlapsShell;
  if(shell && shell.isAppWindow){
    fsBtn.hidden = true;
    return;
  }
  fsBtn.onclick = () => {
    if(document.fullscreenElement){
      if(document.exitFullscreen) document.exitFullscreen();
    } else if(document.documentElement.requestFullscreen){
      document.documentElement.requestFullscreen().catch(() => {});
    }
  };
  document.addEventListener('fullscreenchange', () => {
    fsBtn.textContent = document.fullscreenElement ? '✕' : '⛶';
    fsBtn.title = document.fullscreenElement ? 'Keluar layar penuh' : 'Layar penuh';
  });
  let hideTimer = null;
  const wake = () => {
    fsBtn.classList.remove('idle');
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => fsBtn.classList.add('idle'), 2200);
  };
  window.addEventListener('mousemove', wake);
  window.addEventListener('pointerdown', wake);
  wake();
}

async function boot(){
  if(!OV || !canvas || !ctx){
    setConn('Renderer live tidak tersedia', '');
    return;
  }
  await authReady();
  await Promise.all([loadConfig(), loadState(false)]);
  resize();
  window.addEventListener('resize', resize);
  setupFullscreen();
  connect();
  // Fallback polling when SSE is unavailable (proxy, old browser, reconnect).
  setInterval(() => {
    if(pollInFlight) return;
    if(sseOpen && Date.now() - lastSseAt < 3000) return;
    pollInFlight = true;
    loadState(true).finally(() => { pollInFlight = false; });
  }, 1500);
  raf = window.requestAnimationFrame(draw);
}

window.YurLapsLive = {
  get state(){
    return {payload: payload, mode: mode, settings: settings, language: language,
            sseOpen: sseOpen};
  },
  reload: loadState,
  reloadConfig: loadConfig
};

if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
})();
