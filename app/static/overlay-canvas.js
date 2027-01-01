/* ============================================================================
   YurLaps overlay canvas renderer (v2)
   ----------------------------------------------------------------------------
   One pure drawing module shared by:
     * the external-display live window (live.js)
     * the hidden post-race MP4 renderer (overlay-render.js)
     * the 16:9 settings preview (overlay-client.js)
   It has no DOM dependencies: everything is drawn on a 2D canvas in a virtual
   1920x1080 coordinate space.  For MP4 output the full frame is filled with
   chroma green (#00b140); the live window passes a transparent/dark background.

   Also exports helpers for Node tests via module.exports.
   ========================================================================== */
(function(root, factory){
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.YurLapsOverlay = api;
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this), function(){
'use strict';

const WIDTH = 1920;
const HEIGHT = 1080;
const FPS = 30;
const GREEN = '#00b140';

const COLUMN_DEFS = [
  {key:'pos', width:92, align:'center'},
  {key:'name', flex:true, min:200, align:'left'},
  {key:'laps', width:92, align:'center'},
  {key:'last', width:148, align:'right'},
  {key:'best', width:148, align:'right'},
  {key:'gap', width:152, align:'right'},
  {key:'total', width:160, align:'right'},
  {key:'status', width:128, align:'right'},
];
const COLUMN_KEYS = COLUMN_DEFS.map(c => c.key);

const DEFAULT_COLUMNS = {
  pos:true, name:true, laps:true, last:true, best:true, gap:true,
  total:false, status:true
};

const PRESET_STYLES = {
  broadcast: {
    panel_color:'#0b1b2b', panel_opacity:0.88, accent_color:'#00a8e8',
    text_color:'#ffffff', muted_color:'#b8c7d6', highlight_color:'#ffd166',
    font:'system', radius:18, header:true
  },
  minimal: {
    panel_color:'#0e1726', panel_opacity:0.72, accent_color:'#ffffff',
    text_color:'#ffffff', muted_color:'#a9b5c3', highlight_color:'#7dd3fc',
    font:'system', radius:10, header:true
  },
  motorsport: {
    panel_color:'#111318', panel_opacity:0.94, accent_color:'#ff3b30',
    text_color:'#ffffff', muted_color:'#c7ccd6', highlight_color:'#ffd60a',
    font:'condensed', radius:6, header:true
  },
};

const DEFAULT_SETTINGS = Object.assign({
  preset:'broadcast',
  branding_text:'YurLaps',
  show_event_name:true, show_track:true, show_clock:true,
  show_target:true, show_branding:true,
  rows:10,
  columns:Object.assign({}, DEFAULT_COLUMNS),
}, PRESET_STYLES.broadcast, {preset:'broadcast'});

const PRESET_ORDER = ['broadcast', 'minimal', 'motorsport'];

const LABELS = {
  id: {
    pos:'#', name:'PEMBALAP', laps:'LAP', last:'TERAKHIR', best:'TERBAIK',
    gap:'SELISIH', total:'TOTAL', status:'STATUS',
    target:'Target', lap:'lap', lapPlural:'lap', remaining:'Sisa',
    countdown:'Mulai dalam', practice:'Latihan', live:'LIVE',
    noRows:'Menunggu data lintasan…', paused:'Jeda'
  },
  en: {
    pos:'#', name:'DRIVER', laps:'LAPS', last:'LAST', best:'BEST',
    gap:'GAP', total:'TOTAL', status:'STATUS',
    target:'Target', lap:'lap', lapPlural:'laps', remaining:'Remaining',
    countdown:'Starting in', practice:'Practice', live:'LIVE',
    noRows:'Waiting for track data…', paused:'Paused'
  }
};

const FONT_FAMILIES = {
  system:"'Segoe UI', system-ui, -apple-system, Roboto, Arial, sans-serif",
  condensed:"'Arial Narrow', 'Roboto Condensed', 'Bahnschrift', 'DIN Alternate', 'Helvetica Neue', Arial, sans-serif",
  mono:"'Consolas', 'SFMono-Regular', Menlo, 'DejaVu Sans Mono', monospace"
};

function pad(n){ return String(n).padStart(2, '0'); }

function clampNumber(value, low, high, fallback){
  const num = Number(value);
  if (!isFinite(num)) return fallback;
  return Math.max(low, Math.min(high, num));
}

function normalizeLanguage(value){
  return String(value || '').trim().toLowerCase().startsWith('en') ? 'en' : 'id';
}

function normalizeSettings(raw){
  const src = raw && typeof raw === 'object' ? raw : {};
  const base = {
    preset: PRESET_ORDER.indexOf(src.preset) >= 0 ? src.preset : 'broadcast',
  };
  const style = PRESET_STYLES[base.preset];
  for (const key of ['panel_color', 'accent_color', 'text_color', 'muted_color',
                     'highlight_color', 'branding_text']) {
    base[key] = (typeof src[key] === 'string' && src[key].trim()) ? src[key].trim() : style[key];
  }
  base.font = ['system', 'condensed', 'mono'].indexOf(String(src.font || '').toLowerCase()) >= 0
    ? String(src.font).toLowerCase() : style.font;
  base.panel_opacity = clampNumber(src.panel_opacity, 0.2, 1, style.panel_opacity);
  base.radius = clampNumber(src.radius, 0, 40, style.radius);
  base.rows = Math.round(clampNumber(src.rows, 1, 20, 10));
  for (const key of ['header', 'show_event_name', 'show_track', 'show_clock',
                     'show_target', 'show_branding']) {
    base[key] = typeof src[key] === 'boolean' ? src[key] : style[key];
  }
  base.branding_text = String(base.branding_text || 'YurLaps').slice(0, 24) || 'YurLaps';
  base.columns = {};
  const cols = src.columns && typeof src.columns === 'object' ? src.columns : {};
  for (const key of COLUMN_KEYS) {
    base.columns[key] = typeof cols[key] === 'boolean' ? cols[key] : DEFAULT_COLUMNS[key];
  }
  return base;
}

function presetDefaults(presetId){
  const id = PRESET_ORDER.indexOf(presetId) >= 0 ? presetId : 'broadcast';
  return Object.assign({preset:id}, PRESET_STYLES[id]);
}

function applyPreset(settings, presetId){
  const current = settings && typeof settings === 'object' ? settings : {};
  const id = PRESET_ORDER.indexOf(presetId) >= 0 ? presetId : 'broadcast';
  return Object.assign({}, current, PRESET_STYLES[id], {preset:id});
}

/* ---------- formatting ---------------------------------------------------- */
function fmtLap(ms){
  if (ms == null || !isFinite(Number(ms))) return '—';
  let value = Math.round(Number(ms));
  if (value < 0) value = 0;
  const m = Math.floor(value / 60000);
  const s = Math.floor(value / 1000) % 60;
  const r = value % 1000;
  const frac = String(r).padStart(3, '0');
  return m ? `${m}:${pad(s)}.${frac}` : `${s}.${frac}`;
}

function fmtClock(ms){
  if (ms == null || !isFinite(Number(ms))) return '--:--.-';
  const value = Math.max(0, Number(ms));
  const m = Math.floor(value / 60000);
  const s = Math.floor(value / 1000) % 60;
  const d = Math.floor((value % 1000) / 100);
  return `${pad(m)}:${pad(s)}.${d}`;
}

function fmtDuration(ms){
  const value = Math.max(0, Math.round(Number(ms) || 0));
  const m = Math.floor(value / 60000);
  const s = Math.floor(value / 1000) % 60;
  if (value % 1000 === 0) return `${m}:${pad(s)}`;
  return `${m}:${pad(s)}.${Math.floor((value % 1000) / 100)}`;
}

function targetText(target, labels){
  if (!target || typeof target !== 'object') return '';
  if (target.type === 'laps') {
    const value = Number(target.value);
    if (!isFinite(value)) return '';
    const unit = value === 1 ? labels.lap : labels.lapPlural;
    return `${labels.target} ${value} ${unit}`;
  }
  if (target.type === 'time') {
    const value = Number(target.value);
    if (!isFinite(value)) return '';
    return `${labels.target} ${fmtDuration(value * 1000)}`;
  }
  return '';
}

function gapText(row, index, labels){
  if (!row) return '—';
  const pos = Number(row.pos) || (index + 1);
  if (pos <= 1) return '—';
  if (row.gap_laps != null && Number(row.gap_laps) > 0) {
    const laps = Number(row.gap_laps);
    return `+${laps} ${laps === 1 ? labels.lap : labels.lapPlural}`;
  }
  if (row.gap_ms != null && isFinite(Number(row.gap_ms))) {
    return '+' + fmtLap(Number(row.gap_ms));
  }
  return '—';
}

function statusText(status, labels){
  const raw = String(status || '').trim();
  if (!raw) return '';
  const lower = raw.toLowerCase();
  if (lower === 'live') return labels.live;
  if (lower === 'practice') return labels.practice;
  return raw.toUpperCase();
}

/* ---------- timeline / live state resolution ------------------------------ */
function _clockFrom(base, deltaMs){
  const status = String(base.status || '');
  const target = base.target && typeof base.target === 'object' ? base.target : null;
  const targetTotal = (target && target.type === 'time' && target.value != null
                       && isFinite(Number(target.value)))
    ? Number(target.value) * 1000 : null;
  let elapsed = base.elapsed_ms != null && isFinite(Number(base.elapsed_ms))
    ? Number(base.elapsed_ms) : null;
  let remaining = base.remaining_ms != null && isFinite(Number(base.remaining_ms))
    ? Number(base.remaining_ms) : null;
  let cdRemaining = base.countdown_remaining_ms != null
    && isFinite(Number(base.countdown_remaining_ms))
    ? Number(base.countdown_remaining_ms) : null;
  let cdValue = base.countdown_value != null && isFinite(Number(base.countdown_value))
    ? Number(base.countdown_value) : null;

  if (status === 'countdown') {
    if (cdRemaining == null && base.countdown_ends_at != null && base.server_time != null
        && isFinite(Number(base.countdown_ends_at)) && isFinite(Number(base.server_time))) {
      cdRemaining = Math.max(0, (Number(base.countdown_ends_at) - Number(base.server_time)) * 1000);
    }
    if (cdRemaining != null) {
      cdRemaining = Math.max(0, cdRemaining - deltaMs);
      cdValue = Math.max(0, Math.ceil(cdRemaining / 1000));
    } else if (cdValue != null) {
      cdValue = Math.max(0, cdValue - Math.floor(deltaMs / 1000));
    }
  } else if (status === 'live') {
    if (elapsed != null) {
      elapsed = elapsed + deltaMs;
      if (targetTotal != null) elapsed = Math.min(elapsed, targetTotal);
    }
    if (remaining != null) {
      remaining = Math.max(0, remaining - deltaMs);
    } else if (targetTotal != null && elapsed != null) {
      remaining = Math.max(0, targetTotal - elapsed);
    }
  }
  return {
    elapsed_ms: elapsed,
    remaining_ms: remaining,
    countdown_remaining_ms: cdRemaining,
    countdown_value: cdValue
  };
}

function resolveLiveState(payload, nowSec, mode){
  const data = payload && typeof payload === 'object' ? payload : {};
  const server = Number(data.server_time);
  const now = Number(nowSec);
  const delta = (data.server_time != null && isFinite(server) && isFinite(now))
    ? Math.max(0, (now - server) * 1000) : 0;
  const clock = _clockFrom(data, delta);
  const inferred = mode || (data.event ? 'event' : (data.target ? 'quick' : 'practice'));
  return Object.assign({}, data, clock, {
    mode: inferred,
    status: data.status || 'waiting',
    name: data.name || 'Race',
    rows: Array.isArray(data.rows) ? data.rows : [],
    target: data.target || null,
    track: data.track || {id:null, name:''},
    event: data.event || null,
    stage: data.stage || null
  });
}

function stateAt(timeline, tMs){
  const frames = (timeline && Array.isArray(timeline.frames)) ? timeline.frames : [];
  const kind = (timeline && timeline.kind) || 'quick';
  const t = Math.max(0, Number(tMs) || 0);
  if (!frames.length) {
    const meta = (timeline && timeline.meta) || {};
    return {
      t, mode: kind === 'event' ? 'event' : 'quick', status: 'waiting',
      name: meta.name || 'Race', event: null, stage: null,
      track: {id:null, name:meta.track || ''},
      target: null, rows: [], elapsed_ms: null, remaining_ms: null,
      countdown_remaining_ms: null, countdown_value: null
    };
  }
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if ((Number(frames[mid].t) || 0) <= t) lo = mid; else hi = mid - 1;
  }
  const frame = frames[lo] || {};
  const delta = Math.max(0, t - (Number(frame.t) || 0));
  const clock = _clockFrom(frame, delta);
  const state = Object.assign({}, frame);
  state.t = t;
  state.mode = frame.event ? 'event' : (kind === 'event' ? 'event' : 'quick');
  state.status = frame.status || 'waiting';
  state.name = frame.name || 'Race';
  state.event = frame.event || null;
  state.stage = frame.stage || null;
  state.track = frame.track || {id:null, name:''};
  state.target = frame.target || null;
  state.rows = Array.isArray(frame.rows) ? frame.rows : [];
  state.elapsed_ms = clock.elapsed_ms;
  state.remaining_ms = clock.remaining_ms;
  state.countdown_remaining_ms = clock.countdown_remaining_ms;
  state.countdown_value = clock.countdown_value;
  return state;
}

/* ---------- preview sample data ------------------------------------------- */
function samplePayload(language){
  const now = Date.now() / 1000;
  const en = normalizeLanguage(language) === 'en';
  return {
    server_time: now,
    name: en ? 'Saturday Club Race' : 'Balapan Klub Sabtu',
    status: 'live',
    event: {id:'sample-event', name: en ? 'Saturday Club Race' : 'Balapan Klub Sabtu'},
    stage: {id:'sample-stage', name:'Final A', kind:'final', group:'A',
            class_name: en ? 'GT Class' : 'Kelas GT'},
    track: {id:'sample-track', name:'Sirkuit Internasional Sentul'},
    target: {type:'time', value:180},
    countdown_ends_at: null,
    countdown_remaining_ms: null,
    countdown_value: null,
    elapsed_ms: 64200,
    remaining_ms: 115800,
    rows: [
      {pos:1, name:'Raka Pratama', laps:12, total_ms:642000, best_ms:51230, last_lap_ms:51880, gap_ms:0, gap_laps:0, status:'LIVE'},
      {pos:2, name:'Bima Nugraha', laps:12, total_ms:644310, best_ms:51410, last_lap_ms:52010, gap_ms:2310, gap_laps:0, status:'LIVE'},
      {pos:3, name:'Andi Saputra', laps:12, total_ms:645120, best_ms:51680, last_lap_ms:52440, gap_ms:3120, gap_laps:0, status:'LIVE'},
      {pos:4, name:'Dewi Lestari', laps:12, total_ms:647580, best_ms:51990, last_lap_ms:53120, gap_ms:5580, gap_laps:0, status:'LIVE'},
      {pos:5, name:'Fajar Ramadhan', laps:11, total_ms:611020, best_ms:52310, last_lap_ms:52760, gap_ms:0, gap_laps:1, status:'LIVE'},
      {pos:6, name:'Gilang Permana', laps:11, total_ms:612480, best_ms:52620, last_lap_ms:53910, gap_ms:0, gap_laps:1, status:'LIVE'}
    ]
  };
}

/* ---------- layout --------------------------------------------------------- */
function fontFamily(settings){
  return FONT_FAMILIES[settings.font] || FONT_FAMILIES.system;
}

function fontString(weight, size, family){
  return `${weight} ${Math.round(size)}px ${family}`;
}

function columnLayout(settings, innerWidth){
  const s = normalizeSettings(settings);
  let defs = COLUMN_DEFS.filter(c => c.flex || s.columns[c.key]);
  if (!defs.length) defs = COLUMN_DEFS.filter(c => c.key === 'pos' || c.key === 'name');
  const fixed = defs.filter(c => !c.flex);
  const flex = defs.filter(c => c.flex);
  const fixedTotal = fixed.reduce((sum, c) => sum + c.width, 0);
  const minFlex = flex.reduce((sum, c) => sum + c.min, 0);
  let scale = 1;
  if (flex.length) {
    if (fixedTotal + minFlex > innerWidth) {
      scale = fixedTotal > 0 ? Math.max(0.3, (innerWidth - minFlex) / fixedTotal) : 1;
    }
  } else if (fixedTotal > innerWidth && fixedTotal > 0) {
    scale = Math.max(0.3, innerWidth / fixedTotal);
  }
  const fixedScaled = fixedTotal * scale;
  const flexWidth = flex.length
    ? Math.max(0, innerWidth - fixedScaled) / flex.length : 0;
  const out = [];
  let x = 0;
  for (const def of defs) {
    const w = def.flex ? flexWidth : def.width * scale;
    out.push({key: def.key, x, w, align: def.align || 'left'});
    x += w;
  }
  return out;
}

function computeLayout(settings, state){
  const s = normalizeSettings(settings);
  const preset = s.preset;
  const marginX = 56;
  const marginTop = 44;
  const marginBottom = 52;
  const maxPanelW = WIDTH - marginX * 2;
  const panelWidth = Math.min(maxPanelW,
    preset === 'minimal' ? 1080 : (preset === 'motorsport' ? 1260 : 1200));
  const padX = preset === 'motorsport' ? 34 : 28;
  const showHeader = !!s.header;
  const headerH = showHeader ? (preset === 'minimal' ? 104 : 124) : 0;
  const colH = preset === 'minimal' ? 40 : 46;
  const bottomPad = preset === 'minimal' ? 10 : 14;
  const rows = (state && Array.isArray(state.rows)) ? state.rows : [];
  const maxRows = Math.max(1, Math.min(20, Math.round(Number(s.rows) || 10)));
  const visibleCount = rows.length ? Math.min(rows.length, maxRows) : 1;
  const maxPanelH = HEIGHT - marginTop - marginBottom;
  const chrome = headerH + colH + bottomPad;
  const maxRowH = preset === 'minimal' ? 68 : 76;
  let rowH = Math.floor((maxPanelH - chrome) / Math.max(1, visibleCount));
  rowH = Math.max(34, Math.min(maxRowH, rowH));
  let shown = visibleCount;
  while (shown > 1 && shown * rowH + chrome > maxPanelH) shown -= 1;
  const panelH = chrome + shown * rowH;
  const x = marginX;
  const y = HEIGHT - marginBottom - panelH;
  return {
    x, y, w: panelWidth, h: panelH, padX, innerWidth: panelWidth - padX * 2,
    headerH, colH, rowH, shown, maxRows, rowsCount: rows.length,
    bottomPad, preset, showHeader, empty: rows.length === 0,
    columns: columnLayout(s, panelWidth - padX * 2)
  };
}

/* ---------- drawing helpers ------------------------------------------------ */
function parseHex(hex, fallback){
  const raw = String(hex || '').trim();
  const m = /^#([0-9a-fA-F]{6})$/.exec(raw);
  if (!m) return parseHex(fallback || '#ffffff', '#ffffff');
  const value = parseInt(m[1], 16);
  return {r:(value >> 16) & 255, g:(value >> 8) & 255, b:value & 255};
}

function rgba(hex, alpha, fallback){
  const c = parseHex(hex, fallback);
  return `rgba(${c.r},${c.g},${c.b},${Math.max(0, Math.min(1, alpha))})`;
}

function pathRoundRect(ctx, x, y, w, h, r){
  const radius = Math.max(0, Math.min(Number(r) || 0, Math.min(w, h) / 2));
  ctx.beginPath();
  if (radius <= 0) {
    ctx.rect(x, y, w, h);
    return;
  }
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.arcTo(x + w, y, x + w, y + radius, radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.arcTo(x + w, y + h, x + w - radius, y + h, radius);
  ctx.lineTo(x + radius, y + h);
  ctx.arcTo(x, y + h, x, y + h - radius, radius);
  ctx.lineTo(x, y + radius);
  ctx.arcTo(x, y, x + radius, y, radius);
  ctx.closePath();
}

function fitText(ctx, text, maxWidth){
  const raw = String(text == null ? '' : text);
  if (maxWidth <= 0) return '';
  if (ctx.measureText(raw).width <= maxWidth) return raw;
  let lo = 0, hi = raw.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(raw.slice(0, mid) + '…').width <= maxWidth) lo = mid; else hi = mid - 1;
  }
  return lo > 0 ? raw.slice(0, lo).trimEnd() + '…' : '…';
}

function setTextBase(ctx, settings, color){
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'left';
  ctx.fillStyle = color;
}

/* ---------- render --------------------------------------------------------- */
function render(ctx, rawSettings, state, opts){
  if (!ctx || typeof ctx.fillRect !== 'function') return null;
  const settings = normalizeSettings(rawSettings);
  const options = opts && typeof opts === 'object' ? opts : {};
  const lang = normalizeLanguage(options.language);
  const labels = LABELS[lang];
  const background = options.background === undefined ? GREEN : options.background;
  const data = state && typeof state === 'object' ? state : {};
  const layout = computeLayout(settings, data);
  const family = fontFamily(settings);
  const preset = layout.preset;
  const st = String(data.status || 'waiting');

  // 1. Background (chroma green for MP4 / preview; transparent for live window)
  if (background && background !== 'transparent') {
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, WIDTH, HEIGHT);
  } else if (typeof ctx.clearRect === 'function') {
    ctx.clearRect(0, 0, WIDTH, HEIGHT);
  }

  const panel = layout;
  const accent = settings.accent_color;
  const highlight = settings.highlight_color;
  const textColor = settings.text_color;
  const muted = settings.muted_color;

  // 2. Panel body
  pathRoundRect(ctx, panel.x, panel.y, panel.w, panel.h, settings.radius);
  ctx.fillStyle = rgba(settings.panel_color, settings.panel_opacity, '#0b1b2b');
  ctx.fill();
  // subtle glass highlight towards the top
  ctx.save();
  pathRoundRect(ctx, panel.x, panel.y, panel.w, panel.h, settings.radius);
  ctx.clip();
  const sheen = ctx.createLinearGradient(0, panel.y, 0, panel.y + panel.h);
  sheen.addColorStop(0, 'rgba(255,255,255,0.07)');
  sheen.addColorStop(0.45, 'rgba(255,255,255,0.015)');
  sheen.addColorStop(1, 'rgba(0,0,0,0.10)');
  ctx.fillStyle = sheen;
  ctx.fillRect(panel.x, panel.y, panel.w, panel.h);

  // 3. Preset decoration stripes (clipped to panel)
  if (preset === 'broadcast') {
    ctx.fillStyle = accent;
    ctx.fillRect(panel.x, panel.y, panel.w, 6);
    ctx.fillStyle = rgba(accent, 0.16);
    ctx.fillRect(panel.x, panel.y + 6, panel.w, 2);
  } else if (preset === 'minimal') {
    ctx.fillStyle = accent;
    ctx.fillRect(panel.x, panel.y, 5, panel.h);
  } else if (preset === 'motorsport') {
    ctx.fillStyle = accent;
    ctx.beginPath();
    ctx.moveTo(panel.x, panel.y);
    ctx.lineTo(panel.x + 22, panel.y);
    ctx.lineTo(panel.x + 10, panel.y + panel.h);
    ctx.lineTo(panel.x, panel.y + panel.h);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = rgba(accent, 0.35);
    ctx.beginPath();
    ctx.moveTo(panel.x + 22, panel.y);
    ctx.lineTo(panel.x + 30, panel.y);
    ctx.lineTo(panel.x + 18, panel.y + panel.h);
    ctx.lineTo(panel.x + 10, panel.y + panel.h);
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();

  const left = panel.x + panel.padX;
  const right = panel.x + panel.w - panel.padX;
  const innerW = panel.innerWidth;

  // 4. Header
  if (panel.showHeader) {
    const hTop = panel.y;
    const brandOn = settings.show_branding && String(settings.branding_text || '').trim() !== '';
    if (brandOn) {
      ctx.font = fontString(700, 16, family);
      setTextBase(ctx, settings, rgba(accent, 0.95, accent));
      ctx.textAlign = 'right';
      ctx.fillText(String(settings.branding_text).toUpperCase(), right, hTop + 28);
      ctx.textAlign = 'left';
    }

    // Title + subtitle (left)
    const titleRaw = data.mode === 'practice' ? labels.practice : String(data.name || '');
    const title = settings.show_event_name ? titleRaw : '';
    const subParts = [];
    if (settings.show_track && data.track && data.track.name) subParts.push(String(data.track.name));
    if (data.stage && typeof data.stage === 'object') {
      const stageBits = [];
      if (data.stage.name) stageBits.push(String(data.stage.name));
      if (data.stage.class_name) stageBits.push(String(data.stage.class_name));
      if (stageBits.length) subParts.push(stageBits.join(' · '));
    }
    let subtitle = subParts.join(' · ');
    if (st === 'paused') subtitle = subtitle ? `${subtitle} · ${labels.paused}` : labels.paused;

    const rightReserve = Math.min(innerW * 0.42, 430);
    const titleMax = Math.max(160, innerW - rightReserve);
    let primary = title;
    let secondary = settings.show_track ? subtitle : '';
    if (!primary && secondary) { primary = secondary; secondary = ''; }

    const titleSize = preset === 'minimal' ? 34 : (preset === 'motorsport' ? 40 : 38);
    if (primary) {
      ctx.font = fontString(preset === 'motorsport' ? 800 : 700, titleSize, family);
      setTextBase(ctx, settings, textColor);
      ctx.fillText(fitText(ctx, primary, titleMax), left, hTop + (preset === 'minimal' ? 46 : 52));
    }
    if (secondary) {
      ctx.font = fontString(500, preset === 'minimal' ? 21 : 22, family);
      setTextBase(ctx, settings, muted);
      ctx.fillText(fitText(ctx, secondary, titleMax), left, hTop + (preset === 'minimal' ? 80 : 88));
    }

    // Right side: countdown or clock + target
    ctx.textAlign = 'right';
    if (st === 'countdown') {
      const raw = data.countdown_value != null ? Number(data.countdown_value) : 0;
      const value = Math.max(0, Math.ceil(raw));
      ctx.font = fontString(800, preset === 'minimal' ? 46 : 52, family);
      setTextBase(ctx, settings, highlight);
      ctx.textAlign = 'right';
      ctx.fillText(value > 0 ? String(value) : 'GO', right, hTop + (panel.headerH === 104 ? 58 : 64));
      ctx.font = fontString(600, 17, family);
      setTextBase(ctx, settings, muted);
      ctx.textAlign = 'right';
      ctx.fillText(labels.countdown, right, hTop + (panel.headerH === 104 ? 86 : 98));
    } else {
      const clockY = hTop + (panel.headerH === 104 ? 58 : 64);
      if (settings.show_clock && data.elapsed_ms != null) {
        ctx.font = fontString(700, preset === 'minimal' ? 40 : 44, family);
        setTextBase(ctx, settings, textColor);
        ctx.textAlign = 'right';
        ctx.fillText(fmtClock(data.elapsed_ms), right, clockY);
      }
      if (settings.show_target && data.target) {
        let targetLine = targetText(data.target, labels);
        if (targetLine && data.target.type === 'time' && st === 'live'
            && data.remaining_ms != null) {
          targetLine += ` · ${labels.remaining} ${fmtClock(data.remaining_ms)}`;
        }
        if (targetLine) {
          ctx.font = fontString(600, 19, family);
          setTextBase(ctx, settings, st === 'live' ? highlight : muted);
          ctx.textAlign = 'right';
          ctx.fillText(targetLine, right, hTop + (panel.headerH === 104 ? 86 : 98));
        }
      }
    }
    if (st === 'countdown' && settings.show_target && data.target) {
      // Target stays visible during countdown as a small caption on the left.
      const targetLine = targetText(data.target, labels);
      if (targetLine) {
        ctx.font = fontString(600, 19, family);
        setTextBase(ctx, settings, muted);
        ctx.textAlign = 'left';
        ctx.fillText(targetLine, left, hTop + (panel.headerH === 104 ? 86 : 98));
      }
    }
    ctx.textAlign = 'left';
  }

  // 5. Column header
  const colTop = panel.y + panel.headerH;
  if (panel.headerH > 0) {
    ctx.fillStyle = 'rgba(255,255,255,0.035)';
    ctx.fillRect(panel.x, colTop - 1, panel.w, 1);
  }
  if (preset === 'motorsport') {
    ctx.fillStyle = rgba(accent, 0.14);
    ctx.fillRect(panel.x, colTop, panel.w, panel.colH);
  } else if (preset === 'broadcast') {
    ctx.fillStyle = 'rgba(255,255,255,0.045)';
    ctx.fillRect(panel.x, colTop, panel.w, panel.colH);
  }
  {
    const centerY = colTop + panel.colH / 2;
    const colFont = fontString(700, preset === 'minimal' ? 15 : 16, family);
    ctx.font = colFont;
    for (const col of panel.columns) {
      const label = labels[col.key] || col.key.toUpperCase();
      setTextBase(ctx, settings, rgba(muted, 0.88, muted));
      if (col.align === 'center') {
        ctx.textAlign = 'center';
        ctx.fillText(label, left + col.x + col.w / 2, centerY);
      } else if (col.align === 'right') {
        ctx.textAlign = 'right';
        ctx.fillText(label, left + col.x + col.w - 6, centerY);
      } else {
        ctx.textAlign = 'left';
        ctx.fillText(label, left + col.x + 4, centerY);
      }
    }
    ctx.fillStyle = preset === 'motorsport' ? rgba(accent, 0.75) : 'rgba(255,255,255,0.09)';
    ctx.fillRect(panel.x + (preset === 'minimal' ? 14 : 0), colTop + panel.colH - (preset === 'motorsport' ? 3 : 1),
                 panel.w - (preset === 'minimal' ? 14 : 0), preset === 'motorsport' ? 3 : 1);
    ctx.textAlign = 'left';
  }

  // 6. Rows
  const rowsTop = colTop + panel.colH;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  if (!rows.length) {
    ctx.font = fontString(600, 24, family);
    setTextBase(ctx, settings, muted);
    ctx.textAlign = 'left';
    ctx.fillText(labels.noRows, left, rowsTop + panel.rowH / 2);
  } else {
    const visible = rows.slice(0, panel.shown);
    let fastest = null;
    for (const row of visible) {
      if (row && row.best_ms != null && isFinite(Number(row.best_ms)) && Number(row.best_ms) > 0) {
        if (fastest == null || Number(row.best_ms) < fastest) fastest = Number(row.best_ms);
      }
    }
    const rowH = panel.rowH;
    const nameSize = rowH >= 64 ? 27 : (rowH >= 50 ? 24 : Math.max(17, Math.round(rowH * 0.5)));
    const numSize = rowH >= 64 ? 25 : (rowH >= 50 ? 22 : Math.max(16, Math.round(rowH * 0.46)));
    const posSize = rowH >= 64 ? 25 : (rowH >= 50 ? 22 : Math.max(16, Math.round(rowH * 0.46)));
    for (let i = 0; i < visible.length; i++) {
      const row = visible[i] || {};
      const top = rowsTop + i * rowH;
      const centerY = top + rowH / 2;
      const pos = Number(row.pos) || (i + 1);

      // zebra + leader tint
      if (pos === 1 && preset !== 'minimal') {
        ctx.fillStyle = rgba(accent, 0.10);
        ctx.fillRect(panel.x, top, panel.w, rowH);
      } else if (i % 2 === 1) {
        ctx.fillStyle = 'rgba(255,255,255,0.025)';
        ctx.fillRect(panel.x, top, panel.w, rowH);
      }
      if (i > 0) {
        ctx.fillStyle = 'rgba(255,255,255,0.06)';
        ctx.fillRect(left, top, innerW, 1);
      }

      for (const col of panel.columns) {
        const cellX = left + col.x;
        if (col.key === 'pos') {
          const badgeW = Math.min(col.w - 14, preset === 'motorsport' ? 62 : 54);
          const badgeH = Math.min(rowH - 16, preset === 'motorsport' ? 46 : 42);
          const cx = cellX + col.w / 2;
          ctx.font = fontString(800, posSize, family);
          if (pos === 1) {
            ctx.fillStyle = preset === 'motorsport' ? highlight : accent;
            pathRoundRect(ctx, cx - badgeW / 2, centerY - badgeH / 2, badgeW, badgeH,
                          preset === 'minimal' ? 8 : (preset === 'motorsport' ? 4 : 10));
            ctx.fill();
            ctx.fillStyle = rgba(settings.panel_color, 0.95, '#0b1b2b');
          } else if (preset === 'motorsport') {
            ctx.fillStyle = 'rgba(255,255,255,0.08)';
            pathRoundRect(ctx, cx - badgeW / 2, centerY - badgeH / 2, badgeW, badgeH, 4);
            ctx.fill();
            ctx.fillStyle = textColor;
          } else {
            ctx.fillStyle = i < 2 ? rgba(accent, 0.95, accent) : muted;
          }
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(String(pos), cx, centerY + 1);
        } else if (col.key === 'name') {
          ctx.font = fontString(700, nameSize, family);
          setTextBase(ctx, settings, textColor);
          ctx.textAlign = 'left';
          ctx.fillText(fitText(ctx, String(row.name || '—'), col.w - 16), cellX + 4, centerY + 1);
        } else if (col.key === 'laps') {
          ctx.font = fontString(600, numSize, family);
          setTextBase(ctx, settings, textColor);
          ctx.textAlign = 'center';
          const laps = row.laps != null ? row.laps : row.n_lap;
          ctx.fillText(laps != null ? String(laps) : '—', cellX + col.w / 2, centerY + 1);
        } else if (col.key === 'last') {
          ctx.font = fontString(600, numSize - 1, family);
          setTextBase(ctx, settings, textColor);
          ctx.textAlign = 'right';
          ctx.fillText(fmtLap(row.last_lap_ms), cellX + col.w - 6, centerY + 1);
        } else if (col.key === 'best') {
          const isFastest = row.best_ms != null && fastest != null
            && Number(row.best_ms) === fastest;
          ctx.font = fontString(isFastest ? 800 : 600, numSize - 1, family);
          setTextBase(ctx, settings, isFastest ? highlight : muted);
          ctx.textAlign = 'right';
          ctx.fillText(fmtLap(row.best_ms), cellX + col.w - 6, centerY + 1);
        } else if (col.key === 'gap') {
          ctx.font = fontString(600, numSize - 1, family);
          setTextBase(ctx, settings, muted);
          ctx.textAlign = 'right';
          ctx.fillText(gapText(row, i, labels), cellX + col.w - 6, centerY + 1);
        } else if (col.key === 'total') {
          ctx.font = fontString(600, numSize - 1, family);
          setTextBase(ctx, settings, muted);
          ctx.textAlign = 'right';
          ctx.fillText(fmtLap(row.total_ms), cellX + col.w - 6, centerY + 1);
        } else if (col.key === 'status') {
          const rawStatus = String(row.status || '').trim();
          const lower = rawStatus.toLowerCase();
          const isLive = lower === 'live' || lower === 'practice';
          const isBad = ['dnf', 'dnq', 'dns'].indexOf(lower) >= 0;
          ctx.font = fontString(700, Math.max(14, Math.round(numSize - 6)), family);
          setTextBase(ctx, settings, isLive ? accent : (isBad ? highlight : muted));
          ctx.textAlign = 'right';
          ctx.fillText(fitText(ctx, statusText(rawStatus, labels), col.w - 10), cellX + col.w - 6, centerY + 1);
        }
      }
    }
  }
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  return layout;
}

return {
  WIDTH, HEIGHT, FPS, GREEN,
  COLUMN_DEFS, COLUMN_KEYS, DEFAULT_COLUMNS, DEFAULT_SETTINGS, PRESET_STYLES,
  PRESET_ORDER, LABELS, FONT_FAMILIES,
  normalizeSettings, normalizeLanguage, presetDefaults, applyPreset,
  fmtLap, fmtClock, fmtDuration, targetText, gapText, statusText,
  resolveLiveState, stateAt, samplePayload,
  columnLayout, computeLayout, render, rgba
};
});
