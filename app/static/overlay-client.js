/* ============================================================================
   YurLaps overlay client (v2)
   ----------------------------------------------------------------------------
   1. Pengaturan -> Overlay: global overlay settings form, live 16:9 preview
      and debounced auto-save (POST /api/overlay/config).
   2. Pengaturan -> Umum: Layar Live controls (Electron display picker,
      fullscreen toggle, open/close) with a browser popup fallback.
   3. Pengaturan tab switching (Umum / Overlay / Suara / Aplikasi).
   4. Shared "Simpan overlay" widget mounted on any element marked
      [data-overlay-action][data-scope][data-ref-id][data-stage-id]:
        Simpan overlay -> progress -> Unduh MP4 + Render ulang
      The widget talks only to the local backend and renders the H.264 stream
      in a hidden Electron window or hidden browser iframe.
   ========================================================================== */
(function(){
'use strict';

const $ = id => (typeof document !== 'undefined' ? document.getElementById(id) : null);
const SETTINGS_TABS = ['umum', 'overlay', 'suara', 'aplikasi'];
const JOB_POLL_MS = 650;
const RENDER_TIMEOUT_MS = 15 * 60 * 1000;

function escHtml(value){
  return String(value == null ? '' : value).replace(/[&<>"']/g, c =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function escAttr(value){ return escHtml(value); }

function uiApi(path, body){
  const ui = (typeof window !== 'undefined') ? window.YurLapsUI : null;
  if(!ui || typeof ui.api !== 'function') return Promise.reject(new Error('Layanan lokal tidak tersedia'));
  return ui.api(path, body);
}
function uiToast(message){
  const ui = (typeof window !== 'undefined') ? window.YurLapsUI : null;
  if(ui && typeof ui.toast === 'function') ui.toast(message);
}
function overlayModule(){
  return (typeof window !== 'undefined' && window.YurLapsOverlay) ? window.YurLapsOverlay : null;
}
function liveShell(){
  const shell = (typeof window !== 'undefined') ? window.yurlapsShell : null;
  return (shell && typeof shell.openLive === 'function') ? shell : null;
}

const state = {
  tab: 'umum',
  bound: false,
  liveModeBound: false,
  // overlay settings
  loaded: false, loading: null,
  config: null, settings: null, language: 'id',
  saving: false, pendingSave: false, saveTimer: null,
  // preview
  previewRaf: 0, previewActive: false, previewSample: null, previewCtx: null,
  previewTracker: null,
  // layar live
  live: {
    inited: false, isElectron: false, displays: [], displayId: '',
    fullscreen: true, open: false, popup: null, popupWatch: null, remoteOpen: false,
  },
};

/* ============================================================================
   FORMAT / STATUS HELPERS
   ========================================================================== */
function setOvStatus(text){
  const chip = $('ovSaved');
  if(chip) chip.textContent = text;
}
function updateFormLabels(){
  const opacity = $('ovPanelOpacity');
  const opacityOut = $('ovPanelOpacityVal');
  if(opacity && opacityOut){
    const value = Number(opacity.value);
    opacityOut.textContent = Math.round((isFinite(value) ? value : 0.88) * 100) + '%';
  }
  const radius = $('ovRadius');
  const radiusOut = $('ovRadiusVal');
  if(radius && radiusOut){
    const value = Number(radius.value);
    radiusOut.textContent = Math.round(isFinite(value) ? value : 0) + ' px';
  }
  const rows = $('ovRows');
  const rowsOut = $('ovRowsVal');
  if(rows && rowsOut){
    const value = Number(rows.value);
    rowsOut.textContent = String(Math.round(isFinite(value) ? value : 10));
  }
}

function updateEncoderHint(encoder){
  const note = $('ovEncoderNote');
  if(!note) return;
  const available = !!(encoder && encoder.available);
  if(available){
    note.textContent = 'Encoder video siap' + (encoder.name ? ' (' + encoder.name + ')' : '') + '.';
    if(note.classList) note.classList.remove('ov-warn');
  } else {
    note.textContent = 'Encoder video (ffmpeg) belum tersedia. Render overlay memerlukan build desktop Windows lengkap atau YURLAPS_FFMPEG.';
    if(note.classList) note.classList.add('ov-warn');
  }
}

/* ============================================================================
   OVERLAY SETTINGS FORM + PREVIEW
   ========================================================================== */
function inputValue(id, fallback){
  const el = $(id);
  if(!el) return fallback === undefined ? '' : fallback;
  const value = el.value;
  return (value === undefined || value === null) ? (fallback === undefined ? '' : fallback) : String(value);
}
function inputChecked(id, fallback){
  const el = $(id);
  return el ? !!el.checked : !!fallback;
}
function setInputValue(id, value){
  const el = $(id);
  if(el) el.value = (value === undefined || value === null) ? '' : String(value);
}
function setInputChecked(id, value){
  const el = $(id);
  if(el) el.checked = !!value;
}
function columnBoxes(){
  const out = [];
  if(typeof document === 'undefined' || !document.querySelectorAll) return out;
  const list = document.querySelectorAll('[data-ov-column]');
  if(!list) return out;
  for(let i = 0; i < list.length; i++) out.push(list[i]);
  return out;
}
function fillColumns(columns){
  const cols = columns || {};
  const boxes = columnBoxes();
  for(let i = 0; i < boxes.length; i++){
    const box = boxes[i];
    const key = box.getAttribute ? box.getAttribute('data-ov-column') : '';
    if(key && Object.prototype.hasOwnProperty.call(cols, key)) box.checked = !!cols[key];
  }
}
function fillForm(settings){
  if(!settings) return;
  setInputValue('ovPreset', settings.preset || 'broadcast');
  setInputValue('ovPanelColor', settings.panel_color);
  setInputValue('ovAccentColor', settings.accent_color);
  setInputValue('ovTextColor', settings.text_color);
  setInputValue('ovMutedColor', settings.muted_color);
  setInputValue('ovHighlightColor', settings.highlight_color);
  setInputValue('ovPanelOpacity', settings.panel_opacity);
  setInputValue('ovRadius', settings.radius);
  setInputValue('ovFont', settings.font || 'system');
  setInputValue('ovRows', settings.rows);
  setInputChecked('ovHeader', settings.header);
  setInputChecked('ovShowEvent', settings.show_event_name);
  setInputChecked('ovShowTrack', settings.show_track);
  setInputChecked('ovShowClock', settings.show_clock);
  setInputChecked('ovShowTarget', settings.show_target);
  setInputChecked('ovShowBranding', settings.show_branding);
  setInputValue('ovBrandingText', settings.branding_text);
  fillColumns(settings.columns || {});
  updateFormLabels();
}
function readFormSettings(){
  const OV = overlayModule();
  const current = state.settings || (OV ? OV.normalizeSettings(state.config && state.config.settings) : {});
  const raw = Object.assign({}, current, {
    preset: inputValue('ovPreset', current.preset || 'broadcast'),
    panel_color: inputValue('ovPanelColor', current.panel_color),
    accent_color: inputValue('ovAccentColor', current.accent_color),
    text_color: inputValue('ovTextColor', current.text_color),
    muted_color: inputValue('ovMutedColor', current.muted_color),
    highlight_color: inputValue('ovHighlightColor', current.highlight_color),
    panel_opacity: Number(inputValue('ovPanelOpacity', current.panel_opacity)),
    radius: Number(inputValue('ovRadius', current.radius)),
    font: inputValue('ovFont', current.font || 'system'),
    rows: Number(inputValue('ovRows', current.rows)),
    header: inputChecked('ovHeader', current.header),
    show_event_name: inputChecked('ovShowEvent', current.show_event_name),
    show_track: inputChecked('ovShowTrack', current.show_track),
    show_clock: inputChecked('ovShowClock', current.show_clock),
    show_target: inputChecked('ovShowTarget', current.show_target),
    show_branding: inputChecked('ovShowBranding', current.show_branding),
    branding_text: inputValue('ovBrandingText', current.branding_text || 'YurLaps'),
    columns: Object.assign({}, current.columns || {}),
  });
  const boxes = columnBoxes();
  if(boxes.length){
    raw.columns = {};
    for(let i = 0; i < boxes.length; i++){
      const key = boxes[i].getAttribute ? boxes[i].getAttribute('data-ov-column') : '';
      if(key) raw.columns[key] = !!boxes[i].checked;
    }
  }
  return OV ? OV.normalizeSettings(raw) : raw;
}

function scheduleSave(){
  if(state.saveTimer) clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => {
    state.saveTimer = null;
    saveOverlayConfig({silent: true});
  }, 550);
}

async function saveOverlayConfig(options){
  const opts = options && typeof options === 'object' ? options : {};
  if(state.saveTimer){ clearTimeout(state.saveTimer); state.saveTimer = null; }
  if(!state.settings) return;
  if(state.saving){ state.pendingSave = true; return; }
  const OV = overlayModule();
  const payload = OV ? OV.normalizeSettings(state.settings) : Object.assign({}, state.settings);
  state.saving = true;
  setOvStatus('Menyimpan…');
  try {
    const res = await uiApi('/api/overlay/config', {overlay: payload});
    if(res && res.config){
      state.config = res.config;
      if(res.config.language) state.language = res.config.language;
      if(res.config.settings) state.settings = OV ? OV.normalizeSettings(res.config.settings) : res.config.settings;
      updateEncoderHint(res.encoder || (state.config && state.config.encoder));
    }
    setOvStatus('Tersimpan');
    if(!opts.silent) uiToast('Pengaturan overlay tersimpan');
  } catch (err) {
    setOvStatus('Gagal: ' + (err && err.message ? err.message : 'tidak diketahui'));
    if(!opts.silent) uiToast('Gagal menyimpan pengaturan overlay: ' + (err && err.message ? err.message : err));
  } finally {
    state.saving = false;
    if(state.pendingSave){
      state.pendingSave = false;
      scheduleSave();
    }
  }
}

function loadOverlayConfig(force){
  if(state.loaded && !force) return Promise.resolve(state.config);
  if(state.loading) return state.loading;
  setOvStatus('Memuat pengaturan…');
  state.loading = uiApi('/api/overlay/config').then(res => {
    const cfg = (res && res.config) || {};
    state.config = cfg;
    const OV = overlayModule();
    state.settings = OV ? OV.normalizeSettings(cfg.settings) : (cfg.settings || {});
    const lang = OV ? OV.normalizeLanguage(cfg.language) : (cfg.language || 'id');
    if(lang !== state.language || !state.previewSample) state.previewSample = null;
    state.language = lang;
    state.loaded = true;
    fillForm(state.settings);
    updateEncoderHint(res && res.encoder);
    setOvStatus('Tersimpan');
    drawPreview(0);
    return state.config;
  }).catch(err => {
    setOvStatus('Gagal memuat: ' + (err && err.message ? err.message : ''));
    throw err;
  }).finally(() => { state.loading = null; });
  return state.loading;
}

function resetOverlayDefaults(){
  const OV = overlayModule();
  const defaults = (state.config && state.config.defaults) || (OV ? OV.DEFAULT_SETTINGS : null);
  if(!defaults) return;
  state.settings = OV ? OV.normalizeSettings(Object.assign({}, defaults)) : Object.assign({}, defaults);
  fillForm(state.settings);
  drawPreview(0);
  saveOverlayConfig({silent: false});
}

/* ---------- live 16:9 preview -------------------------------------------- */
const PREVIEW_SWAP_MS = 4200;
const PREVIEW_ROTATIONS = [0, 2, 4, 1, 3, 5];

function ensurePreviewSample(OV){
  if(!state.previewSample){
    state.previewSample = OV.samplePayload(state.language || 'id');
    state.previewTracker = null;
  }
  return state.previewSample;
}

function previewRows(sample, elapsedMs, reduced){
  const base = Array.isArray(sample.rows) ? sample.rows : [];
  if(reduced || !base.length) return base;
  const step = Math.floor(Math.max(0, Number(elapsedMs) || 0) / PREVIEW_SWAP_MS);
  const offset = PREVIEW_ROTATIONS[step % PREVIEW_ROTATIONS.length] % base.length;
  if(!offset) return base;
  return base.slice(offset).concat(base.slice(0, offset))
    .map((row, index) => Object.assign({}, row, {pos: index + 1}));
}

function drawPreview(elapsedMs){
  const OV = overlayModule();
  const canvas = $('ovPreviewCanvas');
  if(!OV || !canvas) return;
  let ctx = state.previewCtx;
  if(!ctx){
    if(typeof canvas.getContext !== 'function') return;
    ctx = canvas.getContext('2d');
    if(!ctx) return;
    state.previewCtx = ctx;
  }
  const sample = ensurePreviewSample(OV);
  const elapsed = Math.max(0, Number(elapsedMs) || 0);
  const loopSec = (elapsed / 1000) % 30;
  const serverNow = Number(sample.server_time || (Date.now() / 1000));
  const liveState = OV.resolveLiveState(sample, serverNow + loopSec, 'quick');
  const reduced = OV.prefersReducedMotion();
  let motion = false;
  if(reduced){
    state.previewTracker = null;
    liveState.rows = previewRows(sample, elapsed, true);
  } else {
    const rows = previewRows(sample, elapsed, false);
    if(!state.previewTracker) state.previewTracker = OV.createRowMotion();
    motion = state.previewTracker.update(rows, elapsed);
    liveState.rows = rows;
  }
  const settings = state.settings || (state.config && state.config.settings) || {};
  OV.render(ctx, settings, liveState, {
    language: state.language || 'id',
    background: OV.GREEN,
    motion: motion,
  });
}

function ensurePreviewLoop(){
  if(state.previewRaf || state.previewActive) return;
  const OV = overlayModule();
  if(!OV) return;
  const canvas = $('ovPreviewCanvas');
  if(!canvas) return;
  if(typeof window.requestAnimationFrame !== 'function'){
    drawPreview(0);
    return;
  }
  ensurePreviewSample(OV);
  state.previewActive = true;
  const start = Date.now();
  const tick = () => {
    if(!state.previewActive){ state.previewRaf = 0; return; }
    const view = $('view-settings');
    if((view && view.style && view.style.display === 'none') || state.tab !== 'overlay'){
      state.previewActive = false;
      state.previewRaf = 0;
      return;
    }
    drawPreview(Date.now() - start);
    state.previewRaf = window.requestAnimationFrame(tick);
  };
  state.previewRaf = window.requestAnimationFrame(tick);
}

function stopPreview(){
  state.previewActive = false;
  if(state.previewRaf && typeof window.cancelAnimationFrame === 'function'){
    try { window.cancelAnimationFrame(state.previewRaf); } catch (_) {}
  }
  state.previewRaf = 0;
}

/* ============================================================================
   LAYAR LIVE CONTROLS (Pengaturan -> Umum)
   ========================================================================== */
function pickDefaultDisplayId(){
  const list = state.live.displays || [];
  const external = list.find(d => !d.primary && !d.internal)
    || list.find(d => !d.primary)
    || list.find(d => d.primary)
    || list[0];
  return external ? String(external.id) : '';
}

function populateLiveDisplays(){
  const sel = $('liveDisplay');
  if(!sel) return;
  const list = state.live.displays || [];
  const selected = state.live.displayId || pickDefaultDisplayId();
  if(list.length){
    sel.innerHTML = list.map((d, index) => {
      const id = String(d.id);
      let label = d.label ? String(d.label) : ('Monitor ' + (index + 1));
      if(d.primary) label += ' (Utama)';
      if(d.internal) label += ' · Laptop';
      else if(list.length > 1) label += ' · Eksternal';
      return '<option value="' + escAttr(id) + '">' + escHtml(label) + '</option>';
    }).join('');
  } else {
    sel.innerHTML = '<option value="">Tidak ada monitor terdeteksi</option>';
  }
  if(selected && list.some(d => String(d.id) === String(selected))) sel.value = String(selected);
  else if(list.length) sel.value = String(list[0].id);
  state.live.displayId = sel.value ? String(sel.value) : '';
  const info = $('liveDisplayInfo');
  if(info){
    const active = list.find(d => String(d.id) === String(state.live.displayId));
    info.textContent = active
      ? `${active.width || '—'}×${active.height || '—'}${active.primary ? ' · monitor utama' : ''}${active.internal ? ' · layar laptop' : ''}`
      : '';
  }
}

function setLiveModeUi(){
  const electron = state.live.isElectron;
  const displayField = $('liveDisplayField');
  const fsField = $('liveFullscreenField');
  if(displayField) displayField.hidden = !electron;
  if(fsField) fsField.hidden = !electron;
  const hint = $('liveHint');
  if(hint){
    hint.textContent = electron
      ? 'Pilih monitor yang terhubung ke laptop. Layar Live tampil di monitor itu, mengikuti pengaturan Overlay global, dan operator tetap bekerja di jendela utama.'
      : 'Mode browser: Layar Live terbuka sebagai jendela terpisah. Pilih monitor dan layar penuh dari jendela tersebut.';
  }
  const openBtn = $('liveOpen');
  if(openBtn) openBtn.textContent = electron ? 'Buka Layar Live' : 'Buka Layar Live (jendela baru)';
  const closeBtn = $('liveClose');
  if(closeBtn) closeBtn.hidden = !electron;
}

function updateLiveChip(){
  const live = state.live;
  const chip = $('liveStatusChip');
  if(chip){
    chip.textContent = live.open
      ? (live.fullscreen ? 'Tampil layar penuh' : 'Tampil di monitor')
      : 'Belum dibuka';
    if(chip.classList) chip.classList.toggle('on', !!live.open);
  }
  const openBtn = $('liveOpen');
  if(openBtn){
    if(live.isElectron) openBtn.disabled = !!live.open;
    else openBtn.disabled = false;
  }
  const closeBtn = $('liveClose');
  if(closeBtn) closeBtn.disabled = !live.open;
}

function applyLiveStatus(status){
  if(!status || typeof status !== 'object') return;
  const live = state.live;
  if(Array.isArray(status.displays) && status.displays.length) live.displays = status.displays;
  if(status.displayId !== undefined && status.displayId !== null && status.displayId !== '')
    live.displayId = String(status.displayId);
  else if(!live.displayId) live.displayId = pickDefaultDisplayId();
  live.fullscreen = status.fullscreen !== false;
  if(status.open !== undefined) live.open = !!status.open;
  else if(!live.isElectron) live.open = !!(live.popup && !live.popup.closed);
  setLiveModeUi();
  if(live.isElectron){
    populateLiveDisplays();
    const fs = $('liveFullscreen');
    if(fs) fs.checked = live.fullscreen;
  }
  updateLiveChip();
}

function refreshLive(){
  initLive();
  const shell = liveShell();
  if(shell){
    if(typeof shell.liveStatus === 'function'){
      return Promise.resolve(shell.liveStatus()).then(st => {
        applyLiveStatus(st || {open: false, displays: state.live.displays});
        return st;
      }).catch(() => null);
    }
    const displaysP = typeof shell.liveDisplays === 'function'
      ? Promise.resolve(shell.liveDisplays()).catch(() => []) : Promise.resolve([]);
    const prefP = typeof shell.getLiveDisplay === 'function'
      ? Promise.resolve(shell.getLiveDisplay()).catch(() => null) : Promise.resolve(null);
    return Promise.all([displaysP, prefP]).then(([displays, pref]) => {
      const st = {
        open: false,
        displays: Array.isArray(displays) ? displays : [],
        displayId: pref && pref.displayId != null ? pref.displayId : '',
        fullscreen: pref ? pref.fullscreen !== false : true,
      };
      applyLiveStatus(st);
      return st;
    });
  }
  // Browser fallback: popup reference only lives in this page.
  state.live.isElectron = false;
  state.live.open = !!(state.live.popup && !state.live.popup.closed);
  setLiveModeUi();
  updateLiveChip();
  return Promise.resolve({open: state.live.open});
}

async function saveLivePreference(){
  const live = state.live;
  const sel = $('liveDisplay');
  const fs = $('liveFullscreen');
  if(sel && sel.value) live.displayId = String(sel.value);
  if(fs) live.fullscreen = !!fs.checked;
  if(!live.isElectron){
    applyLiveStatus({open: !!(live.popup && !live.popup.closed)});
    return;
  }
  const shell = liveShell();
  if(!shell) return;
  updateLiveChip();
  if(typeof shell.setLiveDisplay !== 'function') return;
  try {
    const st = await shell.setLiveDisplay({displayId: live.displayId, fullscreen: live.fullscreen});
    if(st && typeof st === 'object'){
      if(st.displays || st.open !== undefined) applyLiveStatus(st);
      else {
        if(st.displayId !== undefined && st.displayId !== '') live.displayId = String(st.displayId);
        if(st.fullscreen !== undefined) live.fullscreen = st.fullscreen !== false;
        updateLiveChip();
      }
    }
  } catch (err) {
    uiToast('Gagal menyimpan pilihan monitor: ' + (err && err.message ? err.message : err));
  }
}

function watchPopup(){
  const live = state.live;
  if(live.popupWatch){ clearInterval(live.popupWatch); live.popupWatch = null; }
  if(!live.popup) return;
  live.popupWatch = setInterval(() => {
    if(!live.popup) return;
    let closed = false;
    try { closed = !!live.popup.closed; } catch (_) { closed = true; }
    if(!closed) return;
    clearInterval(live.popupWatch);
    live.popupWatch = null;
    live.popup = null;
    live.open = false;
    updateLiveChip();
  }, 900);
}

async function onLiveOpen(){
  const shell = liveShell();
  if(!shell){
    let popup = null;
    try {
      popup = window.open('/live', 'yurlaps-live', 'popup=yes,width=1280,height=720');
    } catch (_) { popup = null; }
    if(!popup){
      uiToast('Jendela Layar Live diblokir browser. Izinkan pop-up untuk alamat ini.');
      return;
    }
    state.live.popup = popup;
    state.live.open = true;
    updateLiveChip();
    watchPopup();
    return;
  }
  const openBtn = $('liveOpen');
  if(openBtn) openBtn.disabled = true;
  try {
    const st = await shell.openLive({
      displayId: state.live.displayId || '',
      fullscreen: !!state.live.fullscreen,
    });
    if(st && typeof st === 'object') applyLiveStatus(st);
    else refreshLive();
  } catch (err) {
    if(openBtn) openBtn.disabled = false;
    uiToast('Gagal membuka Layar Live: ' + (err && err.message ? err.message : err));
  }
}

async function onLiveClose(){
  const shell = liveShell();
  if(!shell){
    const popup = state.live.popup;
    state.live.popup = null;
    if(state.live.popupWatch){ clearInterval(state.live.popupWatch); state.live.popupWatch = null; }
    try { if(popup && !popup.closed) popup.close(); } catch (_) {}
    state.live.open = false;
    updateLiveChip();
    return;
  }
  try {
    const st = await shell.closeLive();
    if(st && typeof st === 'object') applyLiveStatus(st);
    else applyLiveStatus({open: false});
  } catch (err) {
    uiToast('Gagal menutup Layar Live: ' + (err && err.message ? err.message : err));
  }
}

function initLive(){
  if(state.live.inited) return;
  state.live.inited = true;
  const shell = liveShell();
  state.live.isElectron = !!shell;
  const bind = (id, event, handler) => {
    const el = $(id);
    if(!el || typeof el.addEventListener !== 'function') return;
    if(el.__ovLiveBound) return;
    el.__ovLiveBound = true;
    el.addEventListener(event, handler);
  };
  bind('liveOpen', 'click', onLiveOpen);
  bind('liveClose', 'click', onLiveClose);
  bind('liveDisplay', 'change', saveLivePreference);
  bind('liveFullscreen', 'change', saveLivePreference);
  if(shell){
    if(typeof shell.onLiveStatus === 'function'){
      try { shell.onLiveStatus(status => applyLiveStatus(status)); } catch (_) {}
    }
    if(typeof shell.onDisplaysChanged === 'function'){
      try {
        shell.onDisplaysChanged(list => {
          if(Array.isArray(list)) state.live.displays = list;
          populateLiveDisplays();
        });
      } catch (_) {}
    }
  }
  setLiveModeUi();
  updateLiveChip();
}

/* ============================================================================
   PENGATURAN TABS + LOAD
   ========================================================================== */
function showSettings(tab){
  const requested = String(tab || '');
  const target = SETTINGS_TABS.indexOf(requested) >= 0 ? requested : (state.tab || 'umum');
  state.tab = target;
  if(typeof document !== 'undefined' && document.querySelectorAll){
    const tabs = document.querySelectorAll('[data-settings-tab]');
    for(let i = 0; i < tabs.length; i++){
      const btn = tabs[i];
      const on = btn.getAttribute && btn.getAttribute('data-settings-tab') === target;
      if(btn.classList) btn.classList.toggle('on', !!on);
      if(btn.setAttribute) btn.setAttribute('aria-selected', on ? 'true' : 'false');
    }
    const panels = document.querySelectorAll('[data-settings-panel]');
    for(let i = 0; i < panels.length; i++){
      const panel = panels[i];
      const on = panel.getAttribute && panel.getAttribute('data-settings-panel') === target;
      panel.hidden = !on;
      if(panel.classList) panel.classList.toggle('on', !!on);
    }
  }
  if(target === 'overlay'){
    if(!state.loaded) loadOverlayConfig().catch(() => {});
    ensurePreviewLoop();
  } else {
    stopPreview();
  }
  if(target === 'suara') loadSoundSettings();
  if(target === 'aplikasi') refreshAppVersion();
  return target;
}

function loadSoundSettings(){
  const sound = (typeof window !== 'undefined') ? window.YurLapsSound : null;
  if(!sound || typeof sound.load !== 'function'){
    syncTtsStatus();
    return Promise.resolve();
  }
  let result;
  try { result = sound.load(); } catch (_) { result = null; }
  return Promise.resolve(result).catch(() => {}).then(syncTtsStatus);
}

function syncTtsStatus(){
  const target = $('ovTtsStatus');
  if(!target) return;
  const source = $('supertonicStatus');
  const text = source && source.textContent ? String(source.textContent).trim() : '';
  target.textContent = text
    ? 'Status TTS: ' + text
    : 'Status TTS mengikuti pengaturan tab Suara.';
}

async function refreshAppVersion(){
  const el = $('appVersion');
  if(!el) return;
  let version = '';
  try {
    const data = await uiApi('/api/health');
    if(data && data.version) version = String(data.version);
  } catch (_) {}
  if(!version && typeof window !== 'undefined' && window.yurlapsShell && window.yurlapsShell.version){
    version = String(window.yurlapsShell.version);
  }
  if(version) el.textContent = 'YurLaps ' + version;
}

function bindSettingsForm(){
  if(typeof document === 'undefined') return;
  if(document.querySelectorAll){
    const tabs = document.querySelectorAll('[data-settings-tab]');
    for(let i = 0; i < tabs.length; i++){
      const btn = tabs[i];
      if(!btn || typeof btn.addEventListener !== 'function' || btn.__ovTabBound) continue;
      btn.__ovTabBound = true;
      btn.addEventListener('click', () => {
        const value = btn.getAttribute ? btn.getAttribute('data-settings-tab') : '';
        if(value) showSettings(value);
      });
    }
  }
  const form = $('ovForm');
  if(form && typeof form.addEventListener === 'function' && !form.__ovFormBound){
    form.__ovFormBound = true;
    const handle = (ev) => {
      const target = ev && ev.target;
      const id = target && target.id ? target.id : '';
      const OV = overlayModule();
      if(id === 'ovPreset' && OV){
        const presetId = String(inputValue('ovPreset', 'broadcast'));
        const base = readFormSettings();
        state.settings = OV.normalizeSettings(OV.applyPreset(base, presetId));
        fillForm(state.settings);
      } else {
        state.settings = readFormSettings();
        updateFormLabels();
      }
      drawPreview(0);
      scheduleSave();
    };
    form.addEventListener('input', handle);
    form.addEventListener('change', handle);
  }
  const saveBtn = $('ovSave');
  if(saveBtn && !saveBtn.__ovBound){
    saveBtn.__ovBound = true;
    saveBtn.addEventListener('click', () => {
      state.settings = readFormSettings();
      updateFormLabels();
      drawPreview(0);
      saveOverlayConfig({silent: false});
    });
  }
  const resetBtn = $('ovReset');
  if(resetBtn && !resetBtn.__ovBound){
    resetBtn.__ovBound = true;
    resetBtn.addEventListener('click', resetOverlayDefaults);
  }
  const soundLink = $('ovOpenSound');
  if(soundLink && !soundLink.__ovBound){
    soundLink.__ovBound = true;
    soundLink.addEventListener('click', () => showSettings('suara'));
  }
}

function loadSettings(){
  initLive();
  bindSettingsForm();
  refreshAppVersion();
  return Promise.allSettled([
    loadOverlayConfig(false).catch(() => {}),
    loadSoundSettings(),
    refreshLive(),
  ]).then(() => {
    showSettings(state.tab || 'umum');
    syncTtsStatus();
  });
}

/* ============================================================================
   SHARED "SIMPAN OVERLAY" WIDGET
   ========================================================================== */
const widgetRecords = new Set();
const launchedJobs = new Set();
const rendererFrames = new Map(); // jobId -> {iframe, timer}

function connected(el){
  if(!el) return false;
  if(typeof el.isConnected === 'boolean') return el.isConnected;
  return true;
}
function attr(el, name){
  if(!el) return '';
  if(typeof el.getAttribute === 'function'){
    const value = el.getAttribute(name);
    if(value !== null && value !== undefined) return String(value);
  }
  const dataKey = name.replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  return (el.dataset && el.dataset[dataKey] != null) ? String(el.dataset[dataKey]) : '';
}
function scopeQuery(scope, refId, stageId){
  return 'scope=' + encodeURIComponent(scope)
    + '&ref_id=' + encodeURIComponent(refId)
    + '&stage_id=' + encodeURIComponent(stageId || '');
}

function stopRecordPolling(rec){
  if(rec.pollTimer){ clearInterval(rec.pollTimer); rec.pollTimer = null; }
}
function stopRecord(rec){
  stopRecordPolling(rec);
  rec.reqSeq = (rec.reqSeq || 0) + 1;
  rec.refreshing = false;
  rec.again = false;
}
function disposeRecord(rec){
  stopRecord(rec);
  rec.disposed = true;
  widgetRecords.delete(rec);
}

function removeRendererFrame(jobId){
  const entry = rendererFrames.get(String(jobId));
  if(!entry) return;
  if(entry.timer) clearTimeout(entry.timer);
  rendererFrames.delete(String(jobId));
  const iframe = entry.iframe;
  if(iframe && iframe.parentNode){
    try { iframe.parentNode.removeChild(iframe); } catch (_) {}
  }
}
function releaseJobRenderer(jobId){
  const id = String(jobId || '');
  if(!id) return;
  launchedJobs.delete(id);
  removeRendererFrame(id);
}

function ensureRendererForJob(rec, job){
  if(!job || !job.id) return;
  const jobId = String(job.id);
  rec.launchedJobId = jobId;
  if(launchedJobs.has(jobId)) return;
  launchedJobs.add(jobId);
  const shell = (typeof window !== 'undefined') ? window.yurlapsShell : null;
  if(shell && typeof shell.overlayRender === 'function'){
    try {
      Promise.resolve(shell.overlayRender(jobId)).catch(() => {});
    } catch (_) {}
    return;
  }
  // Browser fallback: hidden same-origin iframe running overlay-render.html.
  if(typeof document === 'undefined' || !document.body) return;
  const iframe = document.createElement('iframe');
  iframe.setAttribute('aria-hidden', 'true');
  iframe.setAttribute('tabindex', '-1');
  iframe.style.cssText = 'position:fixed;left:-10000px;top:0;width:1920px;height:1080px;'
    + 'border:0;opacity:0;pointer-events:none;';
  iframe.src = '/overlay-render?job=' + encodeURIComponent(jobId);
  document.body.appendChild(iframe);
  const timer = setTimeout(() => {
    releaseJobRenderer(jobId);
    promptWidgetRefreshForJob(jobId);
  }, RENDER_TIMEOUT_MS);
  rendererFrames.set(jobId, {iframe, timer});
}

function promptWidgetRefreshForJob(jobId){
  const id = String(jobId || '');
  widgetRecords.forEach(rec => {
    if(rec.disposed) return;
    if(String(rec.launchedJobId || '') === id || (rec.status && rec.status.job && String(rec.status.job.id) === id)){
      refreshRecord(rec);
    }
  });
}

function widgetStateLabel(job){
  const jobState = String((job && job.state) || '');
  if(jobState === 'queued') return 'Menunggu giliran render…';
  if(jobState === 'preparing') return 'Menyiapkan audio & TTS…';
  if(jobState === 'encoding') return 'Menyusun MP4…';
  return 'Membuat overlay…';
}
function progressOf(job){
  const value = Number(job && job.progress);
  if(!isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

function renderWidget(rec){
  const el = rec.el;
  if(!el) return;
  const OV = overlayModule();
  let html = '';
  if(rec.phase === 'loading'){
    html = '<span class="ov-note">Memeriksa overlay…</span>';
  } else if(rec.phase === 'empty'){
    html = '';
  } else if(rec.phase === 'rendering'){
    const job = rec.job || (rec.status && rec.status.job) || {};
    const pct = progressOf(job);
    html = '<span class="ov-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '">'
      + '<i style="width:' + pct + '%"></i></span>'
      + '<span class="ov-note">' + escHtml(widgetStateLabel(job)) + ' ' + pct + '%</span>';
  } else if(rec.phase === 'done'){
    const video = (rec.status && rec.status.video) || null;
    html = '<button type="button" class="btn sm primary" data-ov-action="download"'
      + (rec.downloading ? ' disabled' : '') + '>'
      + (rec.downloading ? 'Mengunduh…' : 'Unduh MP4') + '</button>'
      + '<button type="button" class="btn sm" data-ov-action="render"' + (rec.starting ? ' disabled' : '') + '>Render ulang</button>';
    if(rec.notice) html += '<span class="ov-note ov-warn">' + escHtml(rec.notice) + '</span>';
    if(video && Array.isArray(video.warnings) && video.warnings.length){
      html += '<span class="ov-note" title="' + escAttr(video.warnings.join(' · ')) + '">Audio/TTS: '
        + escHtml(video.warnings[0]) + '</span>';
    }
  } else if(rec.phase === 'ready'){
    html = '<button type="button" class="btn sm primary" data-ov-action="render"'
      + (rec.starting ? ' disabled' : '') + '>'
      + (rec.starting ? 'Memulai render…' : 'Simpan overlay') + '</button>';
    if(rec.notice) html += '<span class="ov-note ov-warn">' + escHtml(rec.notice) + '</span>';
  } else if(rec.phase === 'unavailable'){
    const text = rec.error || 'Overlay belum tersedia untuk sesi ini.';
    html = '<button type="button" class="btn sm" data-ov-action="render" disabled>Simpan overlay</button>'
      + '<span class="ov-note ov-warn">' + escHtml(text) + '</span>';
  } else {
    const text = rec.error || 'Render overlay gagal.';
    html = '<button type="button" class="btn sm primary" data-ov-action="render"'
      + (rec.starting ? ' disabled' : '') + '>'
      + (rec.starting ? 'Memulai render…' : 'Coba lagi') + '</button>'
      + '<span class="ov-note ov-warn">' + escHtml(text) + '</span>';
  }
  el.innerHTML = html;
  if(el.setAttribute) el.setAttribute('data-ov-phase', rec.phase || '');
  if(typeof el.querySelectorAll === 'function'){
    const buttons = el.querySelectorAll('[data-ov-action]');
    for(let i = 0; i < buttons.length; i++){
      const btn = buttons[i];
      if(typeof btn.addEventListener !== 'function') continue;
      btn.addEventListener('click', () => {
        const action = attr(btn, 'data-ov-action');
        if(action === 'download') downloadWidgetVideo(rec);
        else if(action === 'render') startWidgetRender(rec);
      });
    }
  }
  // Keep OV reference meaningful for future column rendering extensions.
  void OV;
}

function updateRecFromStatus(rec, data){
  const prev = rec.status;
  const prevJob = prev && prev.job ? prev.job : null;
  const prevVideo = prev && prev.video ? prev.video : null;
  const newJob = data && data.job ? data.job : null;
  const newVideo = data && data.video ? data.video : null;

  if(prevJob && !newJob){
    const finished = !!newVideo && (!prevVideo
      || newVideo.rendered_at !== prevVideo.rendered_at
      || newVideo.url !== prevVideo.url);
    releaseJobRenderer(prevJob.id);
    rec.job = null;
    if(finished){
      rec.phase = 'done';
      rec.error = '';
      rec.notice = '';
    } else if(newVideo){
      rec.phase = 'done';
      rec.error = '';
      rec.notice = 'Render overlay gagal. Video sebelumnya masih tersedia.';
    } else {
      rec.phase = 'error';
      rec.error = 'Render overlay gagal. Periksa pengaturan overlay lalu coba lagi.';
      rec.notice = '';
    }
    stopRecordPolling(rec);
  } else if(newJob){
    rec.job = newJob;
    rec.phase = 'rendering';
    rec.error = '';
    rec.notice = '';
    ensureRendererForJob(rec, newJob);
    startRecordPolling(rec);
  } else if(newVideo){
    rec.job = null;
    rec.phase = 'done';
    rec.error = '';
    stopRecordPolling(rec);
    if(rec.launchedJobId) releaseJobRenderer(rec.launchedJobId);
    rec.launchedJobId = '';
  } else if(data && data.can_render){
    rec.job = null;
    rec.phase = 'ready';
    rec.error = '';
    rec.notice = data.reason || '';
    stopRecordPolling(rec);
  } else {
    rec.job = null;
    rec.phase = 'unavailable';
    rec.error = (data && data.reason) || 'Overlay belum dapat dibuat untuk sesi ini.';
    rec.notice = '';
    stopRecordPolling(rec);
  }
  rec.status = data || null;
}

function applyWidgetStatus(rec, data){
  if(rec.disposed) return;
  const wasRendering = rec.phase === 'rendering';
  updateRecFromStatus(rec, data);
  if(rec.phase === 'rendering' && wasRendering) rec.notice = '';
  renderWidget(rec);
}

function startRecordPolling(rec){
  if(rec.pollTimer) return;
  rec.pollTimer = setInterval(() => {
    if(rec.disposed){ stopRecordPolling(rec); return; }
    if(!connected(rec.el)){ disposeRecord(rec); return; }
    refreshRecord(rec);
  }, JOB_POLL_MS);
}

function refreshRecord(rec){
  if(!rec || rec.disposed) return Promise.resolve();
  if(!connected(rec.el)){ disposeRecord(rec); return Promise.resolve(); }
  if(!rec.refId || (rec.scope === 'event_stage' && !rec.stageId)) return Promise.resolve();
  if(rec.refreshing){ rec.again = true; return Promise.resolve(); }
  rec.refreshing = true;
  const seq = (rec.reqSeq = (rec.reqSeq || 0) + 1);
  const query = scopeQuery(rec.scope, rec.refId, rec.stageId);
  return uiApi('/api/overlay/status?' + query).then(data => {
    if(rec.disposed || seq !== rec.reqSeq) return;
    if(!connected(rec.el)){ disposeRecord(rec); return; }
    rec.failed = false;
    applyWidgetStatus(rec, data || {});
  }).catch(err => {
    if(rec.disposed || seq !== rec.reqSeq) return;
    if(!connected(rec.el)){ disposeRecord(rec); return; }
    const status = err && err.status;
    if(status === 409){
      // Saved result required; container should normally only exist when saved.
      rec.status = null;
      rec.phase = 'unavailable';
      rec.error = (err && err.message) || 'Simpan hasil sesi terlebih dahulu';
      rec.notice = '';
      stopRecordPolling(rec);
      renderWidget(rec);
      return;
    }
    rec.failed = true;
    if(rec.phase === 'loading' || (!rec.status && !rec.error)){
      rec.status = null;
      rec.phase = 'error';
      rec.error = (err && err.message) || 'Status overlay gagal dimuat';
      renderWidget(rec);
    }
  }).finally(() => {
    rec.refreshing = false;
    if(rec.again && !rec.disposed){
      rec.again = false;
      refreshRecord(rec);
    }
  });
}

async function startWidgetRender(rec){
  if(rec.starting || rec.disposed) return;
  if(!rec.refId || (rec.scope === 'event_stage' && !rec.stageId)) return;
  rec.starting = true;
  rec.notice = '';
  renderWidget(rec);
  try {
    const res = await uiApi('/api/overlay/render', {
      scope: rec.scope,
      ref_id: rec.refId,
      stage_id: rec.stageId || '',
    });
    const job = res && res.job ? res.job : null;
    if(!job || !job.id) throw new Error('Server tidak mengembalikan job render');
    rec.phase = 'rendering';
    rec.error = '';
    rec.notice = '';
    rec.job = job;
    rec.status = Object.assign({}, rec.status || {}, {job});
    ensureRendererForJob(rec, job);
    startRecordPolling(rec);
    renderWidget(rec);
  } catch (err) {
    const message = (err && err.message) ? err.message : 'Render overlay gagal dimulai';
    rec.notice = message;
    if(rec.status && rec.status.video) rec.phase = 'done';
    else if(rec.status && rec.status.can_render) rec.phase = 'ready';
    else {
      rec.phase = 'error';
      rec.error = message;
    }
    uiToast(message);
    renderWidget(rec);
    // Re-sync with the server when the failure might be a stale state.
    if(err && (err.status === 409 || err.status === 404)) refreshRecord(rec);
  } finally {
    rec.starting = false;
  }
}

async function downloadWidgetVideo(rec){
  if(rec.downloading) return;
  const video = rec.status && rec.status.video;
  if(!video || !video.url){
    uiToast('Video overlay belum tersedia');
    return;
  }
  rec.downloading = true;
  renderWidget(rec);
  try {
    const response = await fetch(video.url, {credentials: 'same-origin', cache: 'no-store'});
    if(!response.ok){
      let detail = '';
      try { const data = await response.json(); detail = data && data.error ? data.error : ''; } catch (_) {}
      throw new Error(detail || ('Gagal mengunduh MP4 (HTTP ' + response.status + ')'));
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = video.file_name || 'overlay-yurlaps.mp4';
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) {} }, 5000);
    uiToast('Video overlay diunduh');
  } catch (err) {
    uiToast('Gagal mengunduh video: ' + (err && err.message ? err.message : err));
  } finally {
    rec.downloading = false;
    renderWidget(rec);
  }
}

function createWidgetRecord(el){
  const rec = {
    el, scope: '', refId: '', stageId: '',
    targetKey: '', status: null, job: null, phase: 'empty',
    error: '', notice: '', starting: false, downloading: false,
    refreshing: false, again: false, reqSeq: 0, pollTimer: null,
    disposed: false, failed: false, launchedJobId: '',
  };
  widgetRecords.add(rec);
  return rec;
}

function widgetElements(root){
  const out = [];
  const scopeRoot = (root && typeof root === 'object' && (root.querySelectorAll || root.getAttribute || root.matches))
    ? root : (typeof document !== 'undefined' ? document : null);
  if(!scopeRoot) return out;
  if(typeof scopeRoot.matches === 'function'){
    try {
      if(scopeRoot.matches('[data-overlay-action]')) out.push(scopeRoot);
    } catch (_) {}
  } else if(typeof scopeRoot.getAttribute === 'function'){
    // data-overlay-action is a boolean attribute; presence is enough.
    if(scopeRoot.getAttribute('data-overlay-action') !== null) out.push(scopeRoot);
  } else if(scopeRoot.dataset && Object.prototype.hasOwnProperty.call(scopeRoot.dataset, 'overlayAction')){
    out.push(scopeRoot);
  }
  if(typeof scopeRoot.querySelectorAll === 'function'){
    const list = scopeRoot.querySelectorAll('[data-overlay-action]');
    if(list){
      for(let i = 0; i < list.length; i++){
        if(out.indexOf(list[i]) < 0) out.push(list[i]);
      }
    }
  }
  return out;
}

function pruneDetachedRecords(keepEl){
  const stale = [];
  widgetRecords.forEach(rec => {
    if(rec.el !== keepEl && !connected(rec.el)) stale.push(rec);
  });
  for(let i = 0; i < stale.length; i++) disposeRecord(stale[i]);
}

function mount(root){
  const els = widgetElements(root);
  for(let i = 0; i < els.length; i++){
    const el = els[i];
    if(!el) continue;
    pruneDetachedRecords(el);
    const scope = attr(el, 'data-scope') || 'race';
    const refId = attr(el, 'data-ref-id');
    const stageId = attr(el, 'data-stage-id');
    const key = scope + '|' + refId + '|' + stageId;
    let rec = findRecord(el);
    if(!rec){
      rec = createWidgetRecord(el);
    }
    if(rec.targetKey !== key){
      stopRecord(rec);
      rec.targetKey = key;
      rec.scope = scope;
      rec.refId = refId;
      rec.stageId = stageId;
      rec.status = null;
      rec.job = null;
      rec.error = '';
      rec.notice = '';
      rec.launchedJobId = '';
      rec.phase = (refId && (scope !== 'event_stage' || stageId)) ? 'loading' : 'empty';
      if(rec.phase === 'empty'){
        rec.el.innerHTML = '';
        if(rec.el.setAttribute) rec.el.setAttribute('data-ov-phase', '');
        continue;
      }
      renderWidget(rec);
    }
    if(rec.phase !== 'empty') refreshRecord(rec);
  }
  return els.length;
}

function findRecord(el){
  let found = null;
  widgetRecords.forEach(rec => { if(rec.el === el) found = rec; });
  return found;
}

/* ---------- cross-window/iframe completion signal ------------------------- */
if(typeof window !== 'undefined' && typeof window.addEventListener === 'function'){
  window.addEventListener('message', event => {
    const data = event && event.data;
    if(!data || typeof data !== 'object' || data.type !== 'yurlaps:overlay-done') return;
    try {
      if(event.origin && window.location && window.location.origin
          && event.origin !== window.location.origin) return;
    } catch (_) {}
    const jobId = String(data.jobId || '');
    if(!jobId) return;
    releaseJobRenderer(jobId);
    promptWidgetRefreshForJob(jobId);
  });
}

/* Mount overlay widgets that were rendered before this script loaded (for
   example the Quick Race lock strip restored from a saved session). */
if(typeof document !== 'undefined' && typeof document.addEventListener === 'function'
    && typeof document.getElementById === 'function'){
  const autoMount = () => { try { mount(document); } catch (_) {} };
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', autoMount);
  else if(document.readyState !== 'loading') setTimeout(autoMount, 0);
}

window.YurLapsOverlayClient = {
  mount,
  refresh(recOrEl){
    const rec = recOrEl && widgetRecords.has(recOrEl) ? recOrEl : findRecord(recOrEl);
    return rec ? refreshRecord(rec) : Promise.resolve();
  },
  refreshAll(){
    widgetRecords.forEach(rec => { if(!rec.disposed) refreshRecord(rec); });
  },
  showSettings,
  loadSettings,
  loadOverlayConfig,
  saveOverlayConfig,
  refreshLive,
  loadSoundSettings,
  drawPreview,
  get state(){ return state; },
};
})();
