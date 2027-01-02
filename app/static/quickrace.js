/* ============================================================================
   YurLaps — timing UI. Local APIs own persistence, decoder timing and cloud sync.
   ========================================================================== */
(function(){
'use strict';

const BASE = (window.__YURLAPS_CFG__ && window.__YURLAPS_CFG__.base) || '';
const $ = id => document.getElementById(id);
const SVG_PLAY = '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5l12 7-12 7z"/></svg>';
const pad = n => String(n).padStart(2,'0');
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

/* ---------- format ---------- */
function fmtLap(ms){
  if(ms == null || !isFinite(ms)) return '—';
  ms=Math.round(ms);
  const m = Math.floor(ms / 60000), s = Math.floor(ms / 1000) % 60, r = ms % 1000;
  return m ? `${m}:${pad(s)}.${String(r).padStart(3,'0')}` : `${s}.${String(r).padStart(3,'0')}`;
}
function fmtClock(ms){
  ms = Math.max(0, ms || 0);
  const m = Math.floor(ms / 60000), s = Math.floor(ms / 1000) % 60, d = Math.floor((ms % 1000) / 100);
  return `${pad(m)}:${pad(s)}.${d}`;
}
function fmtDurationSeconds(value){
  const total = Math.max(0, Math.round(Number(value) || 0));
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor(total % 3600 / 60))}:${pad(total % 60)}`;
}
function localDateISO(date){
  const d = date || new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
function fmtTgl(ts){
  if(!ts) return '—';
  const d = new Date(ts > 1e11 ? ts : ts * 1000);
  return pad(d.getDate()) + ' ' + ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'][d.getMonth()]
    + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
}
/* Kecepatan passing: jarak antarkabel (m) / duration (µs). */
function kmh(widthM, passingUs){
  if(!(widthM > 0) || !(passingUs > 0)) return null;
  return Math.round(widthM * 3600000 / passingUs * 100) / 100;
}

function rata(a){ return a.length ? a.reduce((x,y) => x+y, 0) / a.length : null; }
function sigma(a){
  if(a.length < 2) return null;
  const m = rata(a);
  return Math.sqrt(a.reduce((s,v) => s + (v-m)*(v-m), 0) / a.length);
}
function mmss(v){
  if(v == null || v === '') return '—';
  const total = Math.max(0, Math.round(Number(v) || 0));
  if(total >= 3600){
    const h = Math.floor(total/3600), m = Math.floor(total%3600/60), s = total%60;
    return h + ' jam' + (m ? ' ' + m + ' menit' : '') + (s ? ' ' + s + ' detik' : '');
  }
  if(total >= 60){
    const m = Math.floor(total/60), s = total%60;
    return m + ' menit' + (s ? ' ' + s + ' detik' : '');
  }
  return total + ' detik';
}

/* ============================================================================
   API
   ========================================================================== */
/* Rute yang memakai POST walau tanpa badan permintaan. Tanpa daftar ini,
   fetch memakai GET dan rute POST akan menjawab 404. */
const RUTE_POST = ['/api/practice/close','/api/practice/delete','/api/race/track','/api/race/cfg','/api/race/peserta',
  '/api/race/start','/api/race/go','/api/race/pass','/api/race/finish','/api/race/lap',
  '/api/race/reset','/api/race/resume','/api/race/save','/api/race/discard','/api/race/upload',
  '/api/track','/api/track/delete','/api/tracks/sync','/api/preset','/api/preset/delete',
  '/api/event/pause','/api/event/resume','/api/event/archive','/api/event/metadata',
  '/api/championship/save','/api/championship/delete','/api/championship/publish',
  '/api/championship/flyer'];
function whenAuth(){
  const auth = typeof window !== 'undefined' && window.YurLapsAuth;
  if(auth && auth.ready && typeof auth.ready.then === 'function'){
    return Promise.resolve(auth.ready).catch(() => {});
  }
  return null;
}
async function api(path, body){
  const opt = { headers: {} };
  const route=path.split('?')[0];
  const pending = whenAuth();
  if(pending) await pending;
  if(body !== undefined || RUTE_POST.includes(route)){
    opt.method = 'POST';
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body === undefined ? {} : body);
  }
  let r;
  try{
    r = await fetch(BASE + path, opt);
  }catch(e){
    throw new Error('Tidak bisa menghubungi layanan lokal YurLaps.');
  }
  let j = {};
  try{ j = await r.json(); }catch(e){}
  if(!r.ok || j.ok === false){
    const err = new Error(j.error || ('Permintaan gagal (' + r.status + ')'));
    err.data = j;
    err.status = r.status;
    throw err;
  }
  return j;
}

/* ============================================================================
   STATE LOKAL UI
   ========================================================================== */
const DATA = {
  club:null, cloud:null, ringkasan:{}, track:[], member:[], preset:[], classes:[],
  activeEvent:null, events:[], archivedEvents:[], eventFormats:{}, eventCurrent:null,
  eventResults:[], eventStandings:[], eventQualifying:[], eventDirty:false,
  eventStageLaps:{}, eventStageLapsPending:{},
  eventLapBoard:{}, eventLapWarnings:{}, eventLapCanCorrect:{},
  eventLapCanUndo:{}, eventLapReason:{},
  eventTab:'setup', eventClassFilter:null, eventBusy:false,
  eventStandingsView:{classId:null, qualifyingOpen:false, blocks:{}},
  eventStageFilter:'all', eventTimingStage:null, eventStageSelected:null,
  eventCheckin:null, eventTimingRenderKey:'', eventCheckinPollAt:0,
  eventTimingPollAt:0, eventStageSelecting:false, eventEntryEdit:null,
  eventEntryMode:'member', eventTimingNotice:null, eventStageEntriesStage:null,
  championships:[], championshipCurrent:null, championshipDirty:false,
  championshipBusy:false, championshipRuleTables:{}, championshipLinked:[],
  championshipStandings:{}, championshipSummary:null,
  eventBackChampionship:null, championshipReturnScroll:0
};
function clearEventLapCache(){
  DATA.eventStageLaps = {};
  DATA.eventStageLapsPending = {};
  DATA.eventLapBoard = {};
  DATA.eventLapWarnings = {};
  DATA.eventLapCanCorrect = {};
  DATA.eventLapCanUndo = {};
  DATA.eventLapReason = {};
}
const state = { trackId:null, classId:null, presetId:null, peserta:[] };
let sesi = null;        // snapshot dari server
const raceUiState = { sessionId:null, eventId:0, status:null, countdownValue:null, cfg:null,
  hasStatus:false, hasCountdown:false, hasCfg:false };
let raceFinishedNotice = null;
let dirty = false;
let toastTimer = null;

function toast(msg, duration){
  const t = $('toast');
  if(!t) return;
  t.textContent = msg;
  t.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('on'),
    Math.max(1600, Number(duration) || 2600));
}
function clearError(){
  const box = $('errorBanner');
  if(box) box.hidden = true;
}
/* ---------------------------------------------------------------------------
   In-app confirm/prompt.
   Native Windows dialogs (confirm/prompt) can leave the Electron renderer
   without keyboard focus. These keep the whole flow inside the page and
   restore focus to the button that opened them.
   ------------------------------------------------------------------------- */
const MODAL_IDS = ['modalPeserta','modalSetting','modalSave','modalLap','modalSesiLaps','modalTrack',
  'modalGenerate','modalRegulations','modalEntry','modalStageEntries','modalSesi',
  'modalLogin','modalFinish','modalUpdates','modalConfirm'];
function modalOpen(){
  return MODAL_IDS.some(id => {
    const node = $(id);
    return !!(node && !node.hidden);
  });
}
function refocusWindow(){
  try{
    if(window.yurlapsShell && typeof window.yurlapsShell.refocus === 'function')
      window.yurlapsShell.refocus();
  }catch(e){ /* browser/preview: nothing to refocus */ }
}
const confirmQueue = [];
let confirmActive = null;
let confirmLastFocus = null;
function confirmError(text){
  const box = $('confirmError');
  if(!box) return;
  box.textContent = text || '';
  box.hidden = !text;
  const input = $('confirmInput');
  if(input && input.setAttribute) input.setAttribute('aria-invalid', text ? 'true' : 'false');
}
function confirmFocus(){
  const item = confirmActive;
  if(!item) return;
  const target = item.options.prompt ? $('confirmInput') : $('confirmOk');
  try{
    if(target && typeof target.focus === 'function') target.focus();
    if(item.options.prompt && target && typeof target.select === 'function') target.select();
  }catch(e){ /* focus can fail while the window is minimized */ }
}
function showNextConfirm(){
  if(confirmActive || !confirmQueue.length) return;
  confirmActive = confirmQueue.shift();
  const options = confirmActive.options;
  confirmLastFocus = document.activeElement && typeof document.activeElement.focus === 'function'
    ? document.activeElement : null;
  $('confirmTitle').textContent = options.title || 'Konfirmasi';
  $('confirmMessage').textContent = options.message || '';
  $('confirmMark').textContent = options.danger ? '!' : '?';
  $('confirmOk').textContent = options.okLabel || 'Lanjutkan';
  $('confirmCancel').textContent = options.cancelLabel || 'Batal';
  const dlg = $('confirmDlg');
  if(dlg && dlg.classList) dlg.classList.toggle('danger', !!options.danger);
  const ok = $('confirmOk');
  if(ok && ok.classList){
    ok.classList.toggle('danger', !!options.danger);
    ok.classList.toggle('primary', !options.danger);
  }
  const field = $('confirmInputField');
  const input = $('confirmInput');
  if(field) field.hidden = !options.prompt;
  if(options.prompt){
    $('confirmInputLabel').textContent = options.label || 'Nilai';
    const hint = $('confirmInputHint');
    if(hint){ hint.textContent = options.hint || ''; hint.hidden = !options.hint; }
    if(input){
      input.type = options.inputType || 'text';
      if(options.min != null) input.setAttribute('min', String(options.min));
      else if(input.removeAttribute) input.removeAttribute('min');
      if(options.max != null) input.setAttribute('max', String(options.max));
      else if(input.removeAttribute) input.removeAttribute('max');
      input.placeholder = options.placeholder || '';
      input.value = options.value == null ? '' : String(options.value);
    }
  }
  confirmError('');
  $('modalConfirm').hidden = false;
  setTimeout(confirmFocus, 30);
}
function finishConfirm(result){
  if(!confirmActive) return;
  const active = confirmActive;
  confirmActive = null;
  $('modalConfirm').hidden = true;
  const restore = confirmLastFocus;
  confirmLastFocus = null;
  active.resolve(result);
  if(restore){
    try{ if(typeof restore.focus === 'function') restore.focus(); }catch(e){ /* detached */ }
  }
  showNextConfirm();
}
function submitConfirm(){
  if(!confirmActive) return;
  const options = confirmActive.options;
  if(!options.prompt){ finishConfirm(true); return; }
  const input = $('confirmInput');
  const value = String((input && input.value) || '').trim();
  const error = typeof options.validate === 'function' ? options.validate(value) : '';
  if(error){ confirmError(error); confirmFocus(); return; }
  finishConfirm(value);
}
function cancelConfirm(){
  if(!confirmActive) return;
  finishConfirm(confirmActive.options.prompt ? null : false);
}
function handleConfirmKey(event){
  if(!confirmActive) return;
  if(event.key === 'Escape'){ if(event.preventDefault) event.preventDefault(); cancelConfirm(); return; }
  if(event.key === 'Enter'){ if(event.preventDefault) event.preventDefault(); submitConfirm(); return; }
  if(event.key !== 'Tab') return;
  const input = $('confirmInput');
  const field = $('confirmInputField');
  const order = [];
  if(confirmActive.options.prompt && field && !field.hidden && input) order.push(input);
  order.push($('confirmCancel'), $('confirmOk'));
  if(!order.length) return;
  const active = document.activeElement;
  const index = order.indexOf(active);
  if(event.preventDefault) event.preventDefault();
  const next = event.shiftKey
    ? (index <= 0 ? order[order.length - 1] : order[index - 1])
    : (index < 0 || index === order.length - 1 ? order[0] : order[index + 1]);
  try{ if(next && typeof next.focus === 'function') next.focus(); }catch(e){ /* ignore */ }
}
function uiConfirm(message, options={}){
  return new Promise(resolve => {
    confirmQueue.push({options:{...options, message, prompt:false}, resolve});
    showNextConfirm();
  });
}
function uiPrompt(message, value='', options={}){
  return new Promise(resolve => {
    confirmQueue.push({options:{...options, message, prompt:true, value}, resolve});
    showNextConfirm();
  });
}
$('confirmCancel').onclick = cancelConfirm;
$('confirmOk').onclick = submitConfirm;
$('confirmInput').oninput = () => confirmError('');
$('modalConfirm').addEventListener('click', event => {
  if(event.target === $('modalConfirm')) cancelConfirm();
});
document.addEventListener('visibilitychange', () => {
  if(document.visibilityState === 'visible'){
    setTimeout(refocusWindow, 80);
    setTimeout(() => { refreshOpenEvent(); }, 200);
  }
});
function showError(msg){
  const box = $('errorBanner');
  const text = $('errorBannerText');
  if(!box || !text){ toast(msg, 5000); return; }
  text.textContent = msg;
  box.hidden = false;
  const close = $('errorBannerClose');
  if(close) close.onclick = clearError;
}
function gagal(e){
  const message = e && e.message ? e.message : String(e);
  const problems = e?.data?.problems;
  showError(Array.isArray(problems) && problems.length
    ? problems.join('\n') : message);
}

function trackAktif(){
  if(sesi && sesi.track && sesi.track.id === state.trackId) return sesi.track;
  return DATA.track.find(t => t.id === state.trackId) || DATA.track[0] || null;
}
function presetAktif(){
  return DATA.preset.find(p => p.id === state.presetId) || DATA.preset[0] || null;
}
function sedangJalan(){
  return sesi && ['live','countdown','paused'].includes(sesi.status);
}

/* ============================================================================
   MUAT DATA
   ========================================================================== */
function masterWebsiteUrl(){
  const base = String((DATA.cloud && DATA.cloud.website) || '')
    .replace(/\/+$/, '');
  const clubId = DATA.club && DATA.club.club_id;
  if(!base){
    // The HTML link owns the public fallback; this file must not call the
    // internet directly, so never embed a domain here.
    const link = $('btnClassAdd');
    return link ? link.getAttribute('href') : '/community';
  }
  return base + (clubId ? '/club/' + encodeURIComponent(clubId) : '/community');
}
function applyMasterLinks(){
  const link = $('btnClassAdd');
  if(link) link.href = masterWebsiteUrl();
}
async function muatAwal(){
  const b = await api('/api/club/bootstrap');
  DATA.club = b.club || {};
  DATA.cloud = b.cloud || {};
  DATA.ringkasan = b.ringkasan || {};
  DATA.track = b.tracks || [];
  DATA.member = b.members || [];
  DATA.classes = b.classes || [];
  DATA.preset = b.presets || [];
  DATA.activeEvent = b.active_event || null;
  applyMasterLinks();
  sesi = reconcileRaceUi(b.race);
  state.trackId = sesi.track_id || (DATA.track[0] && DATA.track[0].id) || null;
  const c = sesi.cfg || {};
  state.classId = DATA.classes.some(item => String(item.id) === String(c.class_id))
    ? String(c.class_id) : ((DATA.classes[0] && DATA.classes[0].id) || null);
  const cocok = DATA.preset.find(p => p.id === c.preset_id)
    || DATA.preset.find(p => p.name === c.nama);
  state.presetId = cocok ? cocok.id : ((DATA.preset[0] && DATA.preset[0].id) || null);
  pulihkanPeserta();
  try {
    const list = await api('/api/event/list');
    DATA.events = list.events || [];
    DATA.archivedEvents = list.archived_events || [];
  } catch(e) { DATA.events = []; DATA.archivedEvents = []; }
  await ensureChampionshipOptions(true);
  renderAll();
  renderHistory();
}

/* Peserta sesi di server -> bentuk yang dipakai daftar peserta. */
function pulihkanPeserta(){
  state.peserta = (sesi.peserta || []).map((p,i) => ({
    uid:p.uid, memberId:p.member_id || '', name:p.name, nick:p.nick, kelas:p.kelas,
    tp:p.transponder == null ? '' : String(p.transponder), no:p.no || i+1, luar:!!p.luar, ttsName:p.tts_name||''
  }));
}

function raceEventMaxId(race){
  let max = 0;
  for(const event of (race && Array.isArray(race.events) ? race.events : [])){
    const id = Number(event && event.id);
    if(Number.isFinite(id) && id > max) max = id;
  }
  return max;
}
function adoptRaceUiSnapshot(race, snapshotMax){
  raceUiState.sessionId = race && race.session_id != null ? race.session_id : null;
  raceUiState.eventId = Number.isFinite(Number(snapshotMax)) ? Number(snapshotMax) : raceEventMaxId(race);
  raceUiState.status = race && race.status !== undefined ? race.status : null;
  raceUiState.countdownValue = race && race.countdown_value !== undefined ? race.countdown_value : null;
  raceUiState.cfg = race && race.cfg ? Object.assign({}, race.cfg) : null;
  raceUiState.hasStatus = !!race && race.status !== undefined && race.status !== null;
  raceUiState.hasCountdown = !!race && race.countdown_value !== undefined && race.countdown_value !== null;
  raceUiState.hasCfg = !!race && !!race.cfg;
  return race;
}
function reconcileRaceUi(race){
  if(!race) return race;
  const sid = race.session_id != null ? race.session_id : null;
  const snapshotMax = raceEventMaxId(race);
  if(raceUiState.sessionId === sid){
    if(snapshotMax < raceUiState.eventId){
      if(raceUiState.hasStatus) race.status = raceUiState.status;
      if(raceUiState.hasCountdown) race.countdown_value = raceUiState.countdownValue;
      if(raceUiState.hasCfg && raceUiState.cfg) race.cfg = Object.assign({}, raceUiState.cfg);
      return race;
    }
  }
  return adoptRaceUiSnapshot(race, snapshotMax);
}
function applyRaceUiEvent(envelope){
  if(!envelope || envelope.kind !== 'race_event') return false;
  const sid = envelope.session_id;
  if(!sesi || sid == null || String(sesi.session_id) !== String(sid)) return false;
  if(raceUiState.sessionId === null || String(raceUiState.sessionId) !== String(sid)){
    adoptRaceUiSnapshot(sesi, raceEventMaxId(sesi));
  }
  const event = envelope.event || {};
  const eventId = Number(event.id);
  if(Number.isFinite(eventId) && eventId <= raceUiState.eventId) return false;
  let changed = false;
  if(envelope.cfg && typeof envelope.cfg === 'object'){
    sesi.cfg = Object.assign({}, sesi.cfg || {}, envelope.cfg);
    raceUiState.cfg = Object.assign({}, envelope.cfg);
    raceUiState.hasCfg = true;
    changed = true;
  }
  if(envelope.status != null){
    sesi.status = envelope.status;
    raceUiState.status = envelope.status;
    raceUiState.hasStatus = true;
    changed = true;
  }
  if(event.kind === 'countdown' && event.value != null){
    const value = Number(event.value);
    if(Number.isFinite(value)){
      sesi.countdown_value = value;
      raceUiState.countdownValue = value;
      raceUiState.hasCountdown = true;
      changed = true;
    }
    if(envelope.status == null){
      sesi.status = 'countdown';
      raceUiState.status = 'countdown';
      raceUiState.hasStatus = true;
      changed = true;
    }
  }else if(event.kind === 'go' && envelope.status == null){
    sesi.status = 'live';
    raceUiState.status = 'live';
    raceUiState.hasStatus = true;
    changed = true;
  }else if(event.kind === 'finish' && envelope.status == null){
    sesi.status = 'done';
    raceUiState.status = 'done';
    raceUiState.hasStatus = true;
    changed = true;
  }
  if(Number.isFinite(eventId)) raceUiState.eventId = eventId;
  if(changed){
    renderRaceStatus();
    renderTombol();
  }
  return changed;
}
async function segarkanSesi(){
  const previousActive = DATA.activeEvent;
  const r = await api('/api/race/state');
  sesi = reconcileRaceUi(r.race);
  DATA.activeEvent = r.active_event || null;
  if(window.YurLapsEvents && typeof window.YurLapsEvents.race === 'function')
    window.YurLapsEvents.race(sesi, DATA.activeEvent);
  return sesi;
}

/* ============================================================================
   NAVIGASI
   ========================================================================== */
const VIEWS = ['practice','quickrace','event','championship','history','member','guest','track','class','decoder','settings'];
async function show(v){
  if(v !== 'event' && DATA.eventDirty && $('eventDetailPane') && !$('eventDetailPane').hidden){
    if(!(await uiConfirm('Perubahan setup Event belum disimpan. Tinggalkan Event tanpa menyimpan?', {
      title:'Tinggalkan Event?', okLabel:'Tinggalkan', danger:true
    }))) return;
    DATA.eventDirty = false;
    $('eventDetailPane').hidden = true;
    $('eventListPane').hidden = false;
  }
  if(v !== 'championship' && DATA.championshipDirty
      && $('championshipDetailPane') && !$('championshipDetailPane').hidden){
    if(!(await uiConfirm('Perubahan Championship belum disimpan. Tinggalkan Championship tanpa menyimpan?', {
      title:'Tinggalkan Championship?', okLabel:'Tinggalkan', danger:true
    }))) return;
    DATA.championshipDirty = false;
    $('championshipDetailPane').hidden = true;
    $('championshipListPane').hidden = false;
  }
  VIEWS.forEach(k => {
    const s = $('view-' + k);
    if(!s) return;
    s.style.display = (k === v) ? '' : 'none';
    if(k === v && s.classList){
      s.classList.remove('view-in');
      void s.offsetWidth;
      s.classList.add('view-in');
    }
  });
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('on', b.dataset.view === v));
  window.scrollTo(0,0);
  if(v === 'history') renderHistory();
  if(v === 'practice'){renderPractice();refreshPractice();}
  if(v === 'event') muatEventPage().catch(gagal);
  if(v === 'championship') muatChampionshipPage().catch(gagal);
  if(v === 'member') renderMember();
  if(v === 'guest') { renderGuest(); refreshGuestCapture(); }
  if(v === 'track') renderTrackPage();
  if(v === 'class') renderClassPage();
  if(v === 'decoder'){ segarkanDecoder(); renderDecoderLog(); }
  if(v === 'settings' && window.YurLapsOverlayClient) window.YurLapsOverlayClient.loadSettings();
}
document.querySelectorAll('.tab').forEach(t => t.onclick = () => show(t.dataset.view));

/* ============================================================================
   RENDER: TRACK + PRESET + CHIPS
   ========================================================================== */
function klassAktif(){
  return (DATA.classes || []).find(item =>
    String(item.id) === String(state.classId)) || null;
}
function trackClassRecord(track, classId){
  if(!track) return null;
  const records = Array.isArray(track.records) ? track.records : [];
  if(classId){
    return records.find(item => String(item.class_id) === String(classId)) || null;
  }
  return records[0] || null;
}
function trackRecordChips(track){
  const rows = (track && track.records) || [];
  if(!rows.length){
    return '<span class="rec-chip empty">Belum ada rekor</span>';
  }
  return rows.map(item => `<span class="rec-chip${String(item.class_id)===String(state.classId)?' on':''}">
    <span>${esc(item.class_name || 'Tanpa kelas')}</span>
    <b>${fmtLap(item.best_ms)}</b><i>${esc(item.holder || '—')}</i></span>`).join('');
}
function renderClassSelect(){
  const sel = $('selClass');
  if(!sel) return;
  sel.innerHTML = (DATA.classes || []).map(item =>
    `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join('')
    || '<option value="">Belum ada class</option>';
  sel.value = state.classId || '';
  sel.disabled = !!DATA.activeEvent || (!!sesi && sesi.status !== 'idle');
}
function renderTrackSelect(){
  const sel = $('selTrack');
  sel.innerHTML = DATA.track.map(t =>
    `<option value="${t.id}">${esc(t.name)}</option>`).join('');
  sel.value = state.trackId || '';
  sel.disabled = !!sesi && sesi.status!=='idle';
  const t = trackAktif();
  if(!t){ $('topTrack').textContent = '—'; return; }
  $('topTrack').textContent = t.name;
  $('footTrack').textContent = t.name;
  const nSesi = t.n_race || 0;
  const rec = trackClassRecord(t, state.classId);
  const cls = klassAktif();
  $('trackMeta').innerHTML =
    `<b>${nSesi} sesi di track ini</b><span>Rekor${cls ? ' ' + esc(cls.name) : ''}: ${fmtLap(rec?.best_ms)} · ${esc(rec?.holder || '—')}`
    + (t.loop_width_m ? ` · lebar loop ${t.loop_width_m} m` : ' · lebar loop belum diisi') + `</span>`;
  $('trackSrc').textContent = t.synced ? 'dari website' : 'lokal · belum sinkron';
}
function renderPresetSelect(){
  const sel = $('selPreset');
  if(DATA.activeEvent){
    const active = DATA.activeEvent;
    sel.innerHTML = `<option value="">${esc(active.stage_name || 'Sesi Event')} · Event</option>`;
    sel.value = '';
    sel.disabled = true;
    $('gearBtnTop').disabled = true;
    return;
  }
  sel.innerHTML = DATA.preset.map(p =>
    `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  sel.value = state.presetId || '';
  sel.disabled=!!sesi&&sesi.status!=='idle';
  $('gearBtnTop').disabled=!!sesi&&sesi.status!=='idle';
}
function renderChips(){
  const c = (sesi && sesi.cfg) || {};
  const t = trackAktif();
  const target = c.target === 'time'
    ? `Batas waktu ${mmss(c.value)}`
    : `${c.value} lap`;
  const start = c.start_mode === 'grid' ? 'Grid' : 'Bergiliran';
  const call = c.stagger_mode === 'auto'
    ? 'Otomatis · ' + (Number(c.stagger_gap_ms || 10000) / 1000) + ' detik'
    : 'Manual';
  const finish = c.target === 'time' ? 'Waktu habis'
    : (c.lap_finish_mode === 'all_laps' ? 'Semua lap' : 'Lap berjalan');
  const items = [
    ['Class', klassAktif()?.name || c.class_name || '—'],
    ['Target', target],
    ['Peringkat', RANK_LABEL[c.rank] || c.rank || '—'],
    ['Start', start]
  ];
  if(c.start_mode === 'staggered') items.push(['Panggilan', call]);
  items.push(['Finis', finish]);
  items.push(['Minimum lap', ((t?.min_lap_ms || 1500) / 1000) + ' detik']);
  let html = items.map(([k, v]) =>
    `<span class="meta-item"><span>${esc(k)}</span><b>${esc(v)}</b></span>`).join('');
  if(t && !t.loop_width_m)
    html += '<span class="meta-item meta-warn"><span>Kecepatan</span><b>Lebar loop belum diisi</b></span>';
  if(!state.peserta.length)
    html += '<span class="meta-item meta-warn"><span>Peserta</span><b>Belum dipilih</b></span>';
  $('chipsInfo').innerHTML = html;
  $('qrTitle').textContent = presetAktif()?.name || c.nama || 'Quick Race';
  $('sessionSub').textContent = (t ? t.name : 'Track belum dipilih') + ' · ' + state.peserta.length + ' peserta';
  if(DATA.activeEvent){
    const a = DATA.activeEvent;
    $('qrTitle').textContent = a.event_name || 'Event';
    $('sessionSub').textContent = [a.stage_name, a.class_name ? 'Kelas ' + a.class_name : '']
      .filter(Boolean).join(' · ') + ' · ' + state.peserta.length + ' peserta';
  }
}
function unresolvedWarnings(){
  return ((sesi && sesi.warnings) || []).filter(w=>!w.reviewed);
}
/* Arahkan widget "Simpan overlay" ke hasil sesi yang sedang tampil.
   Elemen hanya memuat ulang status saat target benar-benar berubah. */
function setOverlayTarget(el, scope, refId, stageId){
  if(!el)return;
  const next=[scope||'race',refId||'',stageId||''];
  const cur=[
    (el.getAttribute&&el.getAttribute('data-scope'))||(el.dataset&&el.dataset.scope)||'',
    (el.getAttribute&&el.getAttribute('data-ref-id'))||(el.dataset&&el.dataset.refId)||'',
    (el.getAttribute&&el.getAttribute('data-stage-id'))||(el.dataset&&el.dataset.stageId)||''
  ];
  const key=next.join('|');
  if(el.__ovTargetKey===key&&cur.join('|')===key)return;
  el.__ovTargetKey=key;
  if(el.dataset){el.dataset.scope=next[0];el.dataset.refId=next[1];el.dataset.stageId=next[2];}
  if(typeof el.setAttribute==='function'){
    el.setAttribute('data-scope',next[0]);
    el.setAttribute('data-ref-id',next[1]);
    el.setAttribute('data-stage-id',next[2]);
  }
  if(window.YurLapsOverlayClient&&typeof window.YurLapsOverlayClient.mount==='function'){
    window.YurLapsOverlayClient.mount(el);
  }
}
function renderWarnings(){
  const strip=$('warnStrip');
  const saved=!!(sesi&&sesi.saved_id);
  const discarded=!!(sesi&&sesi.discarded);
  setOverlayTarget($('qrOverlayAction'),'race',saved?sesi.saved_id:'','');
  if(!strip)return;
  const open=unresolvedWarnings();
  const canCorrect=!!(sesi&&sesi.can_correct);
  strip.hidden=!open.length||!canCorrect;
  if(open.length&&canCorrect){
    const names=[...new Set(open.map(w=>w.name))];
    $('warnText').textContent=open.length+' lap perlu diperiksa'
      +(names.length?' · '+names.slice(0,3).join(', ')+(names.length>3?'…':'')+'':'')
      +' — periksa, lalu tandai “Lap benar” atau koreksi.';
  }
  const lock=$('lockStrip');
  if(!lock)return;
  lock.hidden=!(saved||discarded);
  if(lock.hidden)return;
  $('lockText').textContent=saved
    ? 'Hasil tersimpan & terkunci. Lap tidak bisa dikoreksi lagi.'
    : 'Sesi dibuang. Tidak ada hasil yang disimpan.';
  const history=$('lockHistory');
  if(history) history.hidden=!saved;
}

/* ============================================================================
   RENDER: PAPAN SKOR (dari server)
   ========================================================================== */
let previousLaps=new Map();
let lastPositions=new Map();
let lastPositionSession=null;

function rankMeta(mode){
  return RANK_META[mode]||RANK_META.result;
}
function rankPair(mode){
  const meta=rankMeta(mode);
  if(meta.pair===5)return {avgKey:'top5_ms',consKey:'consecutive5_ms',
    avg:'Rata5',cons:'5 berurut',
    avgTitle:'Rata-rata 5 lap tercepat',consTitle:'5 lap berurutan terbaik'};
  return {avgKey:'top3_ms',consKey:'consecutive_ms',
    avg:'Rata3',cons:'3 berurut',
    avgTitle:'Rata-rata 3 lap tercepat',consTitle:'3 lap berurutan terbaik'};
}
function movementFor(uid,pos){
  const prev=lastPositions.get(uid);
  return prev==null||!pos?0:prev-pos;
}
function resetBoardMotion(){
  previousLaps=new Map();
  lastPositions=new Map();
}
function towerBadges(p,done){
  const started=p.first_decoder_ts!=null||(p.real_laps||0)>0;
  const nc=p.classification==='NC'&&(done||started);
  const status=String(p.result_status||'').toUpperCase();
  const visible=status==='FIN'||status==='LIVE'||(done&&status);
  let out='';
  if(nc)out+=' <span class="badge-nc">NC</span>';
  if(visible)out+=` <span class="outside st-${status.toLowerCase()}">${esc(status)}</span>`;
  return out;
}
function towerRowHtml(p,i,movement){
  const mode=(sesi&&sesi.cfg&&sesi.cfg.rank)||p.rank_mode||'result';
  const meta=rankMeta(mode);
  const pair=rankPair(mode);
  const pos=Number(p.pos)||i+1;
  const done=!!p._stored||!!(sesi&&sesi.status==='done');
  const lap=p.n_lap??(p.laps||[]).length;
  const target=!p._stored&&sesi&&sesi.cfg&&sesi.cfg.target==='laps'?Number(sesi.cfg.value):null;
  const est=p.synthetic_laps?`<span class="est-tag" title="${p.synthetic_laps} lap estimasi tidak dihitung untuk pace">+${p.synthetic_laps} est</span>`:'';
  const medal=pos<=3?` rank-badge ${['gold','silver','bronze'][pos-1]}`:'';
  const move=movement>0
    ? `<span class="chg up" title="Naik ${movement} posisi">▲${movement}</span>`
    : movement<0
      ? `<span class="chg down" title="Turun ${Math.abs(movement)} posisi">▼${Math.abs(movement)}</span>`
      : '<span class="chg">—</span>';
  const gapLeader=pos===1?'Leader':fmtGap(p.gap_leader);
  const gapInt=pos===1?'—':fmtGap(p.gap_previous);
  const isRank=key=>key===meta.key?' is-rank':'';
  return `<div class="tower-main">
<div class="tower-pos"><span class="rank${medal}">${pos}</span>${move}</div>
<div class="tower-driver"><span class="nm-line">${esc(p.nick||p.name)}${towerBadges(p,done)}</span><small>#${p.no||i+1} · TP ${p.transponder??'—'}</small></div>
<div class="tower-cell lap"><span>Lap</span><b>${lap}${target?`<small>/${target}</small>`:''}</b>${est}</div>
<div class="tower-cell last"><span>Last</span><b>${fmtLap(p.terakhir_ms)}</b></div>
<div class="tower-cell total${isRank('total_ms')}"><span>Total</span><b>${fmtLap(p.total_ms)}</b></div>
<div class="tower-gap"><span>Gap <b>${gapLeader}</b></span><span>Int <b>${gapInt}</b></span></div>
<div class="tower-cue" aria-hidden="true"><svg class="chev" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9l6 6 6-6"/></svg></div>
</div>
<div class="tower-stats">
<span class="stat${isRank('best_ms')}" title="Lap tercepat"><i>Best</i><b>${fmtLap(p.best_ms)}</b></span>
<span class="stat${isRank(pair.avgKey)}" title="${pair.avgTitle}"><i>${pair.avg}</i><b>${fmtLap(p[pair.avgKey])}</b></span>
<span class="stat${isRank(pair.consKey)}" title="${pair.consTitle}"><i>${pair.cons}</i><b>${fmtLap(p[pair.consKey])}</b></span>
<span class="stat"><i>Konsistensi</i><b>${p.consistency==null?'—':Number(p.consistency).toFixed(1)+'%'}</b></span>
</div>`;
}
function bindTowerRow(row){
  row.onclick=()=>toggleDetail(row.dataset.uid);
  row.onkeydown=e=>{
    if(e.key==='Enter'||e.key===' '){e.preventDefault();toggleDetail(row.dataset.uid);}
  };
}
function rectTop(el){
  try{return el.getBoundingClientRect().top;}catch(e){return 0;}
}
function reducedMotion(){
  return !!(typeof window!=='undefined'&&window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}
function renderBoard(){
  const body=$('boardBody'), kosong=$('boardEmpty'), tower=$('board');
  const baris=(sesi&&sesi.klasemen)||[];
  const status=(sesi&&sesi.status)||'idle';
  const session=(sesi&&sesi.session_id)||'';
  if(session!==lastPositionSession||status==='idle'||status==='countdown'){
    lastPositionSession=session;
    resetBoardMotion();
  }
  const mode=(sesi&&sesi.cfg&&sesi.cfg.rank)||'result';
  if($('boardMode'))$('boardMode').textContent='Peringkat: '+(RANK_LABEL[mode]||rankMeta(mode).label);
  if(!baris.length){
    const stale=body?[...body.querySelectorAll('.row')]:[];
    if(body){
      if(stale.length&&typeof body.replaceChildren==='function')body.replaceChildren();
      else body.innerHTML='';
    }
    kosong.style.display='';tower.style.display='none';
    state.selectedUid=null;
    $('detailCard').hidden=true;
    $('boardHint').textContent='Klik baris driver untuk membuka detail.';
    return;
  }
  kosong.style.display='none';tower.style.display='';
  if(state.selectedUid&&!baris.some(p=>p.uid===state.selectedUid))state.selectedUid=null;
  // Keyed, in-place patching: existing row nodes (and their handlers/focus)
  // survive every 300 ms poll.  Only changed HTML/classes/attributes and
  // actual order changes touch the DOM, so rows never blink.
  const oldRowList=body?[...body.querySelectorAll('.row')]:[];
  const oldRows=new Map(oldRowList.map(row=>[row.dataset.uid,row]));
  const oldIndex=new Map(oldRowList.map((row,index)=>[row.dataset.uid,index]));
  const oldTops=new Map(oldRowList.map(row=>[row.dataset.uid,rectTop(row)]));
  const moves=new Map(baris.map(p=>[p.uid,movementFor(p.uid,Number(p.pos)||0)]));
  const done=status==='done';
  const animated=!reducedMotion();
  const ordered=[];
  const rendered=new Map();
  baris.forEach((p,i)=>{
    let row=oldRows.get(p.uid);
    const isNew=!row;
    if(!row){
      row=document.createElement('article');
      row.className='tower-row row';
      row.dataset.uid=p.uid;
      row.tabIndex=0;
      if(row.setAttribute)row.setAttribute('role','button');
      bindTowerRow(row);
    }
    const flash=previousLaps.has(p.uid)&&p.n_lap>previousLaps.get(p.uid);
    previousLaps.set(p.uid,p.n_lap);
    const started=p.first_decoder_ts!=null||(p.real_laps||0)>0;
    const nc=p.classification==='NC'&&(done||started);
    const baseClass='tower-row row'
      +(state.selectedUid===p.uid?' sel open':'')
      +(nc?' nc':'');
    if(flash&&!row.__flashing){
      row.__flashing=true;
      row.__baseClass=baseClass;
      if(row.__flashTimer)clearTimeout(row.__flashTimer);
      row.className=baseClass+(row.__entering?' row-enter':'')+' lap-flash';
      row.__flashTimer=setTimeout(()=>{
        row.__flashing=false;
        row.__flashTimer=0;
        if(row.classList)row.classList.remove('lap-flash');
        else row.className=row.__baseClass||baseClass;
      },700);
    }else if(row.__baseClass!==baseClass){
      row.__baseClass=baseClass;
      row.className=baseClass+(row.__flashing?' lap-flash':'')+(row.__entering?' row-enter':'');
    }
    if(isNew&&animated){
      row.__entering=true;
      row.className=row.className+' row-enter';
      row.__enterTimer=setTimeout(()=>{
        row.__entering=false;
        row.__enterTimer=0;
        if(row.classList)row.classList.remove('row-enter');
      },360);
    }
    const html=towerRowHtml(p,i,moves.get(p.uid)||0);
    if(row.__towerHtml!==html){
      row.__towerHtml=html;
      row.innerHTML=html;
    }
    const expanded=state.selectedUid===p.uid?'true':'false';
    if(row.getAttribute&&row.getAttribute('aria-expanded')!==expanded)
      row.setAttribute('aria-expanded',expanded);
    ordered.push(row);
    rendered.set(p.uid,row);
  });
  if(body){
    const current=[...body.querySelectorAll('.row')];
    let same=current.length===ordered.length;
    if(same){
      for(let i=0;i<ordered.length;i++){
        if(current[i]!==ordered[i]){same=false;break;}
      }
    }
    if(!same){
      if(typeof body.replaceChildren==='function')body.replaceChildren(...ordered);
      else{
        for(const row of current)if(row.remove)row.remove();
        ordered.forEach(row=>body.appendChild(row));
      }
    }
  }
  if(animated){
    baris.forEach((p,i)=>{
      const row=rendered.get(p.uid),oldTop=oldTops.get(p.uid),wasIndex=oldIndex.get(p.uid);
      if(!row||oldTop==null||wasIndex===i||!row.animate)return;
      const delta=oldTop-rectTop(row);
      if(Math.abs(delta)>1)row.animate([{transform:`translateY(${delta}px)`},{transform:'translateY(0)'}],
        {duration:340,easing:'cubic-bezier(.2,.7,.3,1)'});
    });
  }
  lastPositions=new Map(baris.map(p=>[p.uid,Number(p.pos)||0]));
  $('boardHint').textContent=state.selectedUid
    ?'Klik baris lagi atau tekan Esc untuk menutup detail.'
    :'Klik baris driver untuk membuka detail.';
}
function toggleDetail(uid){
  state.selectedUid=state.selectedUid===uid?null:uid;
  renderBoard();renderDetail();
  if(state.selectedUid){
    const card=$('detailCard');
    if(card&&typeof card.scrollIntoView==='function')card.scrollIntoView({block:'nearest',behavior:'smooth'});
  }
}
function tutupDetail(){
  if(!state.selectedUid)return;
  const uid=state.selectedUid;
  state.selectedUid=null;
  renderBoard();renderDetail();
  let row=null;
  $('boardBody').querySelectorAll('.row').forEach(r=>{if(r.dataset.uid===uid)row=r;});
  if(row&&typeof row.focus==='function')row.focus({preventScroll:true});
}
function lapChartHtml(p){
  const lap=p.laps||[],meta=p.lap_meta||[];
  if(!lap.length)return '<div class="note">Belum ada lap untuk digambarkan.</div>';
  const lo=Math.min(...lap),hi=Math.max(...lap),span=hi-lo;
  const height=ms=>span?16+((ms-lo)/span)*74:55;
  const avg=p.rata_ms;
  const avgPct=avg==null?null:Math.max(0,Math.min(100,height(avg)));
  const bars=lap.map((ms,i)=>{
    const m=meta[i]||{};
    const est=m.source==='estimated';
    const best=!est&&p.best_ms!=null&&Math.round(ms)===Math.round(p.best_ms);
    const delta=p.best_ms==null?'':best?'Best':`Δ ${((ms-p.best_ms)/1000).toFixed(3)}`;
    return `<div class="lap-bar-wrap${best?' best':''}${est?' est':''}" title="L${i+1} · ${fmtLap(ms)}${delta&&!best?' · '+delta:''}${est?' · estimasi':''}"><div class="lap-bar" style="height:${height(ms).toFixed(1)}%"></div><span class="lap-bar-label">L${i+1}</span></div>`;
  }).join('');
  const avgLine=avgPct==null?'':`<div class="lap-avg" style="bottom:${avgPct.toFixed(1)}%"><span>Rata-rata ${fmtLap(avg)}</span></div>`;
  const width=Math.max(lap.length*26,180);
  return `<div class="lap-chart-scroll"><div class="lap-chart-inner" style="min-width:${width}px"><div class="lap-bars">${avgLine}${bars}</div></div></div>`;
}
function driverStatusText(p,done){
  const started=p.first_decoder_ts!=null||(p.real_laps||0)>0;
  const nc=p.classification==='NC'&&(done||started);
  const status=String(p.result_status||'').toUpperCase();
  const parts=[];
  if(nc)parts.push('NC');
  if(status)parts.push(status);
  return parts.join(' · ')||'—';
}
function renderDetail(){
  const p=((sesi&&sesi.klasemen)||[]).find(x=>x.uid===state.selectedUid);
  const card=$('detailCard');
  if(!p){card.hidden=true;return;}
  card.hidden=false;
  const done=!!(sesi&&sesi.status==='done');
  $('dNama').textContent='#'+(p.no||'—');
  $('dAv').textContent=(p.nick||p.name).slice(0,2).toUpperCase();
  $('dPanggil').textContent=p.nick||p.name;
  $('dLengkap').textContent=p.transponder==null
    ?`${p.name} · transponder belum dipetakan`
    :`${p.name} · TP ${p.transponder}`;
  $('dStatus').textContent=driverStatusText(p,done);
  const statusClass=String(p.result_status||'').toLowerCase();
  $('dStatus').className='detail-status'+(statusClass?` st-${statusClass}`:'');
  $('dCorrect').hidden=!sesi?.can_correct;
  $('dTotal').textContent=fmtLap(p.total_ms);
  $('dBest').textContent=fmtLap(p.best_ms);
  $('dAvg').textContent=fmtLap(p.rata_ms);
  $('dLast').textContent=fmtLap(p.terakhir_ms);
  $('dCons').textContent=p.consistency==null?'—':Number(p.consistency).toFixed(1)+'%';
  $('dSig').textContent=p.sigma_ms==null?'σ —':'σ '+(p.sigma_ms/1000).toFixed(3)+' s';
  $('dTop3').textContent=fmtLap(p.top3_ms);
  $('dTop5').textContent=fmtLap(p.top5_ms);
  $('dCons3').textContent=fmtLap(p.consecutive_ms);
  $('dCons5').textContent=fmtLap(p.consecutive5_ms);
  $('dTopSpeed').textContent=speed(p.top_speed_kmh);
  $('dAverageSpeed').textContent=speed(p.average_speed_kmh);
  const target=sesi&&sesi.cfg&&sesi.cfg.target==='laps'?Number(sesi.cfg.value):null;
  $('dLaps').textContent=String(p.real_laps??p.n_lap??0);
  $('dLapNote').textContent=(target?`dari ${target} lap`:`${p.n_lap||0} lap total`)
    +(p.synthetic_laps?` · ${p.synthetic_laps} est`:'');
  const lap=p.laps||[],meta=p.lap_meta||[];
  $('dLapCount').textContent=`${lap.length} lap`;
  const passes=(p.passings||[]).filter(x=>x.lap_ms!=null);
  const passByTime=new Map(passes.map(v=>[v.decoder_timecode,v]));
  $('dLapList').innerHTML=lap.length?'<div class="table-scroll"><table><thead><tr><th>Lap</th><th>Waktu</th><th>Δ best</th><th>Sumber</th><th>Sinyal</th><th>Hit</th><th>Passing µs</th><th>Speed</th></tr></thead><tbody>'+lap.map((ms,i)=>{
    const m=meta[i]||{};
    const v=m.source==='estimated'?{}:(m.decoder_timecode!=null?passByTime.get(m.decoder_timecode):passes[i])||{};
    return {ms,i,passing:v,meta:m};
  }).reverse().map(({ms,i,passing:v,meta:m})=>{
    const best=p.best_ms!=null&&Math.round(ms)===Math.round(p.best_ms);
    const delta=p.best_ms==null?'—':best?'Best':`+${((ms-p.best_ms)/1000).toFixed(3)}`;
    return `<tr><td>L${i+1}</td><td class="${best?'best':'num'}">${fmtLap(ms)}</td><td class="num delta">${delta}</td><td>${m.source==='estimated'?'<span class="est-tag">estimasi</span>':m.merged_from?'<span class="est-tag merged">gabungan</span>':'nyata'}</td><td>${signalCell(v)}</td><td>${numeric(v.hit_count)}</td><td>${numeric(v.pass_duration_us)}</td><td>${speed(v.speed_kmh)}</td></tr>`;
  }).join('')+'</tbody></table></div>':'<div class="note">Belum ada lap untuk driver ini.</div>';
  $('dGraph').innerHTML=lapChartHtml(p);
}

function renderLog(){
  const log=sesi?.log||[];
  $('pLogN').textContent=log.length+' terakhir';
  const labels={origin:'Start clock',lap:'Lap tercatat',finished:'Finish',ignored:'Diabaikan'};
  $('pLog').innerHTML=log.length?'<div class="table-scroll"><table><thead><tr><th>Driver / TP</th><th>Status</th><th>Sinyal</th><th>Hit</th><th>Passing µs</th><th>Waktu decoder</th></tr></thead><tbody>'+log.map(e=>`<tr class="${e.skip?'skip':''}"><td class="nm">${esc(e.nama)}<small>TP ${esc(e.transponder)}</small></td><td title="${esc(e.alasan||'')}">${esc(e.alasan||labels[e.status]||(e.skip?'Diabaikan':'Lap '+e.lap))}</td><td class="num">${signalCell(e)}</td><td class="num">${numeric(e.hit_count)}</td><td class="num">${numeric(e.dur_us)}</td><td class="num">${numeric(e.decoder_timecode)}</td></tr>`).join('')+'</tbody></table></div>':'<div class="note">Belum ada passing pada tampilan ini. Setiap passing, termasuk yang diabaikan, dicatat di sini.</div>';
}

/* ============================================================================
   PRACTICE (data nyata dari recorder lokal; tidak ada fixture/demo)
   ========================================================================== */
const practiceData = { state: null, history: [] };
let practiceRefreshBusy = false;
function practiceStats(laps){
  const a = (laps || []).map(Number).filter(v => Number.isFinite(v) && v > 0);
  if (!a.length) return {laps:0,total:null,best:null,top3:null,cons:null,p80:null,consistency:null};
  const sorted = a.slice().sort((x,y)=>x-y), avg = rata(a), sd = sigma(a);
  const cons = a.length < 3 ? null : Math.min(...Array.from({length:a.length-2},(_,i)=>rata(a.slice(i,i+3))));
  return {laps:a.length,total:a.reduce((s,v)=>s+v,0),best:sorted[0],top3:a.length>=3?rata(sorted.slice(0,3)):null,cons,
    p80:rata(sorted.slice(0, Math.ceil(a.length * .8))),consistency:Math.max(0,100*(1-(sd||0)/avg))};
}
function sessionLapsByTp(session){
  if (session?.laps && !Array.isArray(session.laps)) return session.laps;
  if (session?.laps_ms && !Array.isArray(session.laps_ms)) return session.laps_ms;
  return Object.fromEntries((session?.drivers || []).map(d=>[String(d.transponder ?? d.transponder_id),d.laps_ms || d.laps || []]));
}
function practiceRows(session){
  const frozen = new Map((session?.drivers || []).map(d=>[String(d.transponder ?? d.transponder_id),d]));
  return Object.entries(sessionLapsByTp(session)).map(([tp,laps])=>{
    // Never reassign old results to the current owner of a transponder.
    const driver = frozen.get(tp) || {transponder:tp,name:`TP ${tp}`};
    const passings = driver.passings || [];
    const speeds = passings.map(p=>p.speed_kmh).filter(v=>v!=null&&Number.isFinite(Number(v))).map(Number);
    return {...practiceStats(laps),tp,driver,session,lapTimes:laps,passings,
      name:driver.nickname||driver.nick||driver.driver||driver.name||`TP ${tp}`,
      fullName:driver.driver||driver.name||`Transponder ${tp}`,avatar:driver.avatar_url||'',
      topSpeed:driver.top_speed_kmh ?? (speeds.length?Math.max(...speeds):null)};
  });
}
function numeric(v, decimals=0){return v==null||!Number.isFinite(Number(v))?'—':Number(v).toFixed(decimals);}
function finiteDb(value){
  if(value == null || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
function signalInfo(value){
  const signal = value && typeof value.signal === 'object' && value.signal ? value.signal : {};
  const rssi = finiteDb(signal.rssi_dbfs ?? value?.rssi);
  const mer = finiteDb(signal.mer_db ?? value?.mer);
  const snr = finiteDb(signal.snr_db);
  const noise = finiteDb(signal.noise_dbfs ?? signal.noise?.dbfs);
  return {signal, rssi, mer, snr, noise,
    level: signal.level || 'unknown', label: signal.label || '',
    source: signal.source || (mer != null ? 'mer' : snr != null ? 'snr' : null)};
}
function signalDb(value){
  const s = signalInfo(value);
  if(s.mer != null) return {source:'MER', value:s.mer, unit:'dB'};
  if(s.snr != null) return {source:'SNR', value:s.snr, unit:'dB'};
  if(s.rssi != null) return {source:'RSSI', value:s.rssi, unit:'dBFS'};
  return null;
}
function dbText(text, digits=1){return text == null ? '—' : Number(text).toFixed(digits);}
function signalCell(value){
  const s = signalInfo(value), db = signalDb(value);
  if(!db) return '—';
  const title = [s.label, s.mer != null ? 'MER ' + dbText(s.mer) + ' dB' : '',
    s.snr != null ? 'SNR ' + dbText(s.snr) + ' dB' : '',
    s.rssi != null ? 'RSSI ' + dbText(s.rssi) + ' dBFS' : '',
    s.noise != null ? 'Noise ' + dbText(s.noise) + ' dBFS' : ''].filter(Boolean).join(' · ');
  return `<span class="signal-score ${esc(s.level)}" title="${esc(title)}">${db.source} ${dbText(db.value)} ${db.unit}</span>`;
}
function strengthCell(value){
  const sig = value && typeof value.signal === 'object' && value.signal ? value.signal : {};
  const rssi = finiteDb(sig.rssi_dbfs ?? value?.rssi);
  if(rssi == null) return '—';
  return `<span class="signal-score">RSSI ${dbText(rssi)} dBFS</span>`;
}
function noiseStability(values){
  const clean = (values || []).filter(v => Number.isFinite(Number(v))).slice(-12).map(Number);
  if(clean.length < 3) return '—';
  return Math.max(...clean) - Math.min(...clean) > 6 ? 'Berubah' : 'Stabil';
}
function practiceDetail(item, tp){
  const d=practiceRows(item).find(row=>String(row.tp)===String(tp));if(!d)return;
  reportRaceId=null;
  $('sesiTitle').textContent=d.name+' · Practice';
  $('sesiSub').textContent=`${item.track_name||'Track'} · ${fmtTgl(item.started_at)}${item.ended_at?' – '+fmtTgl(item.ended_at):' · sesi aktif'} · ${item.sync==='terkirim'?'tersinkron':item.ended_at?'menunggu sinkronisasi':'mencatat latihan'}`;
  const passes=d.passings.length?d.passings:d.lapTimes.map((ms,i)=>({seq:i+1,lap_ms:ms}));
  $('sesiBody').innerHTML=`<div class="practice-detail-banner"><b>${esc(d.fullName)} · TP ${esc(d.tp)}</b><span>Practice hanya terlihat oleh pemilik akun. Practice tidak masuk rekor race track.</span></div>
    <div class="metrics practice-metrics">${[['Laps',d.laps],['Total time',fmtLap(d.total)],['Best lap',fmtLap(d.best)],['Top3 avg',fmtLap(d.top3)],['Top3 consecutive',fmtLap(d.cons)],['P80 avg',fmtLap(d.p80)],['Consistency',d.consistency==null?'—':d.consistency.toFixed(1)+'%'],['Top speed',speed(d.topSpeed)]].map(([label,value])=>`<div class="metric"><span>${label}</span><b>${value}</b></div>`).join('')}</div>
    <h3>Detail setiap lap</h3><div class="report-table"><table><thead><tr><th>Lap</th><th>Waktu lap</th><th>Selisih best</th><th>Waktu passing</th><th>Sinyal</th><th>Hit</th><th>Passing · µs</th><th>Speed</th></tr></thead><tbody>${passes.map((p,i)=>`<tr><td>${p.origin?'Start':p.seq??i+1}</td><td class="${p.lap_ms===d.best?'best':'num'}">${fmtLap(p.lap_ms)}</td><td class="num">${p.lap_ms!=null&&d.best!=null?'+'+((p.lap_ms-d.best)/1000).toFixed(3):'—'}</td><td class="num">${p.at?esc(fmtTgl(p.at)):p.decoder_timecode!=null?numeric(p.decoder_timecode)+' ms':'—'}</td><td class="num">${signalCell(p)}</td><td class="num">${numeric(p.hit_count)}</td><td class="num">${numeric(p.pass_duration_us)}</td><td class="num">${speed(p.speed_kmh)}</td></tr>`).join('')||'<tr><td colspan="8" class="empty">Passing pertama membuka clock. Menunggu lap pertama.</td></tr>'}</tbody></table></div>`;
  $('sesiPdf').style.display='none';$('modalSesi').hidden=false;
  clearSesiOverlayTarget();
}
function renderPractice(){
  const ps=practiceData.state||{}, active=ps.session||null;
  const sessions=Array.isArray(ps.active_sessions)?ps.active_sessions:active?[active]:[];
  const rows=sessions.flatMap(practiceRows).sort((a,b)=>(a.best??Infinity)-(b.best??Infinity));
  $('practiceTrack').textContent=active?.track_name||trackAktif()?.name||'Pilih track di menu Track';
  $('practiceDrivers').textContent=rows.length;$('practiceLaps').textContent=rows.reduce((n,d)=>n+d.laps,0);
  $('practiceSync').textContent=accountData.syncing?'Sinkronisasi…':cloudOnline()?'Online · otomatis':'Tersimpan di perangkat';
  $('practiceLive').innerHTML=ps.active?'<i></i> Otomatis aktif':sesi?.status!=='idle'?'Dijeda selama race':'Menunggu track aktif';
  $('practiceWindow').textContent=`Sesi ditutup setelah ${Number(ps.idle_seconds||120)} detik tanpa passing driver`;
  $('practiceClose').disabled=!sessions.length;
  $('practiceBadge').textContent=rows.length;$('practiceBadge').classList.toggle('on',rows.length>0);
  $('practiceBody').innerHTML=rows.length?rows.map((d,i)=>`<tr class="row" data-practice-live="${i}"><td class="nm"><span class="rank-dot ${['gold','silver','bronze'][i]||''}">${i+1}</span> ${esc(d.name)}<small>TP ${esc(d.tp)}</small></td><td class="num r">${d.laps}</td><td class="num r">${fmtLap(d.total)}</td><td class="best r">${fmtLap(d.best)}</td><td class="num r">${fmtLap(d.top3)}</td><td class="num r">${fmtLap(d.cons)}</td><td class="num r">${fmtLap(d.p80)}</td><td class="num r">${d.consistency==null?'—':d.consistency.toFixed(1)+'%'}</td><td class="num r">${speed(d.topSpeed)}</td></tr>`).join(''):'<tr><td colspan="9" class="empty"><b>Belum ada practice aktif</b>Passing pertama membuka sesi saat track aktif dan race tidak berjalan.</td></tr>';
  $('practiceBody').querySelectorAll('[data-practice-live]').forEach(b=>b.onclick=()=>{const d=rows[Number(b.dataset.practiceLive)];practiceDetail(d.session,d.tp);});
  const hist=(practiceData.history||[]).filter(s=>s.ended_at!=null);
  const groups=new Map();
  hist.forEach((s,si)=>practiceRows(s).forEach(d=>{const key=String(d.driver.driver_id||d.driver.user_id||d.driver.member_id||'tp-'+d.tp);if(!groups.has(key))groups.set(key,{key,name:d.name,full:d.fullName,avatar:d.avatar,sessions:[]});groups.get(key).sessions.push({session:s,tp:d.tp,laps:d.laps,index:si});}));
  const opened=new Set([...$('practiceSessions').querySelectorAll('details[open]')].map(el=>el.dataset.memberKey));
  $('practiceSessionCount').textContent=hist.length+' sesi · '+groups.size+' member';
  $('practiceSessions').innerHTML=groups.size?[...groups.values()].map(g=>`<details class="practice-member" data-member-key="${esc(g.key)}" ${opened.has(g.key)?'open':''}><summary>${g.avatar&&/^https?:/.test(g.avatar)?`<img class="avatar" src="${esc(g.avatar)}" alt="" referrerpolicy="no-referrer">`:`<span class="avatar">${esc(g.name.slice(0,2).toUpperCase())}</span>`}<span><b>${esc(g.name)}</b><small>${g.sessions.length} sesi latihan</small></span></summary>${g.sessions.map(({session:s,tp,laps,index})=>`<div class="practice-log-row"><button class="practice-session" data-practice-index="${index}" data-practice-tp="${esc(tp)}"><span><b>${esc(s.track_name||'Sesi practice')}</b><span>${esc(fmtTgl(s.started_at))} · ${laps} lap · ${s.sync==='terkirim'?'tersinkron':'menunggu sinkronisasi'}</span></span><span class="session-arrow">›</span></button><button class="btn sm" type="button" data-practice-delete="${esc(s.id)}" data-practice-synced="${s.sync==='terkirim'}" aria-label="Hapus sesi practice ${esc(s.track_name||fmtTgl(s.started_at))} dari komputer">Hapus</button></div>`).join('')}</details>`).join(''):'<div class="empty"><b>Belum ada sesi selesai</b>Sesi tersimpan per driver setelah jeda idle, pergantian track, atau race dimulai.</div>';
  $('practiceSessions').querySelectorAll('[data-practice-index]').forEach(b=>b.onclick=()=>practiceDetail(hist[Number(b.dataset.practiceIndex)],b.dataset.practiceTp));
  $('practiceSessions').querySelectorAll('[data-practice-delete]').forEach(b=>b.onclick=async()=>{
    const message=b.dataset.practiceSynced==='true'?'Hapus salinan sesi ini dari komputer? Sesi yang sudah tersinkron tetap ada di website.':'Hapus sesi practice ini dari komputer?';
    if(!(await uiConfirm(message,{title:'Hapus sesi practice?',okLabel:'Hapus',danger:true})))return;
    b.disabled=true;
    try{await api('/api/practice/delete',{id:b.dataset.practiceDelete});await refreshPractice();toast('Sesi lokal dihapus');}
    catch(e){b.disabled=false;gagal(e);}
  });
  $('practiceClock').textContent=new Date().toLocaleTimeString('id-ID',{hour:'2-digit',minute:'2-digit'});
}
$('practiceClose').onclick=async()=>{
  if(!(await uiConfirm('Tutup semua sesi Practice aktif dan simpan hasilnya sekarang?',{title:'Tutup Practice?',okLabel:'Tutup sesi'})))return;
  $('practiceClose').disabled=true;
  try{await api('/api/practice/close',{});await refreshPractice();toast('Sesi Practice ditutup');}
  catch(e){$('practiceClose').disabled=false;gagal(e);}
};
async function refreshPractice(){
  if(practiceRefreshBusy)return;practiceRefreshBusy=true;
  try{const [a,h]=await Promise.all([api('/api/practice/state'),api('/api/practice/history')]);practiceData.state=a.practice||null;practiceData.history=h.sessions||[];renderPractice();}
  catch(e){$('practiceSync').textContent='Layanan lokal belum terhubung';}
  finally{practiceRefreshBusy=false;}
}

/* ============================================================================
   COUNTDOWN + START + FINISH
   ========================================================================== */
let racePollBusy=false;
async function mulaiCountdown(){
  if(!state.peserta.length){toast('Pilih peserta dulu');openPeserta();return;}
  if(sesi?.status!=='idle'){toast('Simpan atau buang sesi lalu Reset terlebih dahulu');return;}
  try{
    sesi=(await api('/api/race/peserta',{peserta:state.peserta.map(p=>({member_id:p.memberId,name:p.name,nick:p.nick,kelas:p.kelas,transponder:p.tp===''?null:Number(p.tp)}))})).race;
    pulihkanPeserta();
    const missing=(sesi.peserta||[]).filter(p=>!String(p.tts_name||'').trim());
    if(missing.length){toast('Isi nama TTS terlebih dahulu: '+missing.map(p=>p.nick||p.name).join(', '));await show('member');return;}
    sesi=(await api('/api/race/start')).race;renderAll();renderRaceStatus();
  }catch(e){gagal(e);}
}
function renderRaceStatus(){
  if(!sesi)return;
  const st=sesi.status;
  const target=sesi.cfg?.target==='time'?sesi.cfg.value*1000:0;
  $('qrClock').textContent=target&&sesi.cfg.start_mode==='grid'?fmtClock(Math.max(0,target-(sesi.elapsed_ms||0))):fmtClock(sesi.elapsed_ms||0);
  const label={idle:'SIAP',countdown:'COUNTDOWN',live:'LIVE',paused:'TIMING DIJEDA',done:'SELESAI'}[st]||st;
  $('liveTag').className=st==='live'?'live':'live idle';$('liveTag').innerHTML='<i></i>'+label;
  $('cdLayer').hidden=st!=='countdown';
  if(st==='countdown'){
    $('cdNum').textContent=String(sesi.countdown_value??sesi.cfg.cd);
    $('cdWho').textContent=`${trackAktif()?.name||'Track'} · ${state.peserta.length} pembalap`;
    $('cdCap').textContent='Bersiap';
  }
}
async function refreshRace(){
  if(racePollBusy)return;racePollBusy=true;
  try{
    await segarkanSesi();
    await refreshEventTiming();
    renderChips();renderWarnings();renderBoard();renderDetail();renderLog();renderTombol();renderRaceStatus();
    tickEventTimingClock();
    if(!$('modalLap').hidden)renderLapModal();
    if(sesi.status==='done'&&raceFinishedNotice!==sesi.session_id)selesaiTampil();
  }catch(e){$('qrLead').textContent=e.message;}finally{racePollBusy=false;}
}

async function selesai(alasan){
  if(!sesi || !['live','paused','countdown'].includes(sesi.status)) return;
  try{
    await api('/api/race/finish', { alasan: alasan || 'dihentikan operator' });
    sesi = await segarkanSesi();
  }catch(e){ return gagal(e); }
  $('cdLayer').hidden=true;
  selesaiTampil();
}

function bukaFinish(){
  if(!sesi || !['live','paused','countdown'].includes(sesi.status)) return;
  if(DATA.activeEvent){
    const a = DATA.activeEvent;
    uiConfirm('Stop timing sesi ' + (a.stage_name || 'Event')
      + '? Hasil belum masuk Event sampai tombol Simpan sesi ditekan.', {
        title:'Stop timing Event?', okLabel:'Stop timing'
      }).then(ok => { if(ok) stopActiveEventTiming(); });
    return;
  }
  $('modalFinish').hidden = false;
}
async function finishAndSave(){
  $('modalFinish').hidden = true;
  await selesai('dihentikan operator');
}
async function finishAndDiscard(){
  $('modalFinish').hidden = true;
  try{
    await api('/api/race/finish', { alasan:'dibuang operator' });
    const r = await api('/api/race/discard');
    sesi = r.race;
    $('cdLayer').hidden=true;
    renderAll(); toast('Sesi race dibuang');
  }catch(e){ gagal(e); }
}

function selesaiTampil(){
  if(sesi && sesi.session_id != null) raceFinishedNotice = sesi.session_id;
  $('cdLayer').hidden=true;
  $('liveTag').className = 'live idle';
  $('liveTag').innerHTML = '<i></i>SELESAI';
  $('asideDec').textContent = 'aktif · menunggu lintasan';
  renderAll();
  if(DATA.activeEvent){
    renderEventLocked();
    toast('Timing sesi selesai · simpan hasil atau reset sesi');
    return;
  }
  toast('Sesi selesai · ' + (sesi.alasan_selesai || ''));
  if(unresolvedWarnings().length){
    // Do not hide unresolved data behind the save dialog. The operator must
    // review the warning strip first, then open save explicitly.
    renderWarnings();
    toast(unresolvedWarnings().length+' lap perlu diperiksa sebelum disimpan');
    return;
  }
  if(!sesi.saved_id&&!sesi.discarded)bukaSave();
}

async function resetSesi(diam){
  if(!sesi?.can_reset){toast('Simpan atau buang sesi sebelum Reset');return;}
  try{
    const r = await api('/api/race/reset');
    sesi = r.race;
  }catch(e){ return gagal(e); }
  $('cdLayer').hidden=true;
  $('qrClock').textContent = '00:00.0';
  $('liveTag').className = 'live idle';
  $('liveTag').innerHTML = '<i></i>SIAP';
  pulihkanPeserta();previousLaps.clear();state.selectedUid=null;
  renderAll();
  if(!diam) toast('Sesi direset');
}

function renderTombol(){
  const st=sesi?.status||'idle', locked=st!=='idle', paused=st==='paused';
  const unresolved=st==='done'&&!sesi?.can_reset;
  const eventRace=!!(typeof DATA!=='undefined'&&DATA&&DATA.activeEvent);
  $('btnStart').disabled=locked||!state.presetId||!trackAktif();
  $('btnStart').style.display=st==='idle'?'':'none';
  $('btnStart').innerHTML=SVG_PLAY+' Start';
  $('btnResume').style.display=paused&&sesi.start_decoder_ts!=null?'':'none';
  $('btnResume').disabled=false;
  $('btnReset').style.display=!eventRace&&sesi?.can_reset?'':'none';
  $('btnFinish').style.display=['live','countdown','paused'].includes(st)?'':'none';
  $('btnFinish').disabled=!['live','countdown','paused'].includes(st);
  $('btnReview').style.display=!eventRace&&unresolved?'':'none';
  const lapBtn=$('btnLapCorrect');
  if(lapBtn){
    const hasLaps=((sesi&&sesi.klasemen)||[]).some(p=>(p.laps||[]).length);
    const canCorrect=!!(sesi&&sesi.can_correct);
    lapBtn.style.display=!eventRace&&hasLaps?'':'none';
    lapBtn.disabled=eventRace||!hasLaps||!canCorrect;
    lapBtn.title=canCorrect?'Koreksi lap sesi ini'
      :(sesi&&sesi.saved_id?'Hasil sudah disimpan & terkunci'
      :(sesi&&sesi.discarded?'Sesi sudah dibuang':'Koreksi lap tidak tersedia'));
  }
  ['btnPeserta','selTrack','selPreset','gearBtnTop','accountClub','btnTrackAdd'].forEach(id=>$(id).disabled=locked);
  $('menuLogout').disabled=locked;
  if(eventRace){
    ['btnStart','btnFinish','btnResume','btnReview','btnLapCorrect'].forEach(id=>{
      $(id).disabled=true; $(id).style.display='none';
    });
    $('btnReset').style.display='none';
    $('qrLead').textContent='Event sedang berjalan. Timing hanya tersedia di menu Event.';
    return;
  }
  $('qrLead').textContent=paused?'Timing dilanjutkan tanpa menunggu status decoder.'
    :st==='live'?'Sesi berjalan. Lap tercatat dari decoder.'
    :st==='countdown'?'Countdown berjalan. Leaderboard tetap terlihat.'
    :st==='done'?(sesi.saved_id
      ?'Sesi tersimpan & terkunci. Tekan Reset untuk race berikutnya.'
      :sesi.discarded
        ?'Sesi dibuang. Tekan Reset untuk race berikutnya.'
        :'Sesi selesai. Pilih Simpan / buang sesi sebelum Reset.')
    :!trackAktif()?'Buat dan aktifkan track di menu Track.'
    :!state.presetId?'Buat preset melalui tombol gear sebelum memulai.'
    :state.peserta.length?'Siap. Tekan Start untuk memulai countdown.':'Pilih peserta, lalu Start.';
}
$('btnResume').onclick = async () => {
  try { sesi = (await api('/api/race/resume')).race; renderAll();renderRaceStatus(); }
  catch (e) { gagal(e); }
};

/* ============================================================================
   PESERTA
   ========================================================================== */
function openPeserta(){
  pulihkanPeserta();
  $('rSearch').value = '';
  renderRoster();
  $('modalPeserta').hidden = false;
}
function renderRoster(){
  const q = ($('rSearch').value || '').toLowerCase();
  const box = $('rRows');
  const dipilih = new Map(state.peserta.map(p => [p.memberId, p]));
  const localTps = new Set(DATA.member.filter(m => ['local_guest','local'].includes(m.source))
    .flatMap(m => (m.transponder||[]).map(String)));
  const availableTps = m => m.source === 'guest'
    ? (m.transponder||[]).filter(tp => !localTps.has(String(tp)))
    : (m.transponder||[]);
  const rows = DATA.member.filter(m => {
    if(m.status !== 'active' || !availableTps(m).length) return false;
    if(!q) return true;
    return (m.name + ' ' + m.nick + ' ' + (m.transponder || []).join(' '))
      .toLowerCase().includes(q);
  });
  box.innerHTML = rows.map(m => {
    const on = dipilih.has(m.id);
    const p = dipilih.get(m.id);
    const tps = availableTps(m);
    // The first transponder returned for a car is the account's active/default
    // binding. Operators can still change it before saving the roster.
    const tp = p ? p.tp : (tps.length ? String(tps[0]) : '');
    const sub = m.source === 'cloud' || m.source === 'website' ? 'Member club' : 'Tamu';
    const options = tps.map(id => {
      const car = (m.transponder_details || []).find(v => String(v.transponder_id) === String(id)) || {};
      const isDefault = !p && String(tp) === String(id);
      return `<option value="${esc(id)}" ${String(tp) === String(id) ? 'selected' : ''}>${esc([car.rc_brand || m.mobil, car.rc_class || m.kelas, 'TP '+id, isDefault ? 'Default aktif' : ''].filter(Boolean).join(' · '))}</option>`;
    }).join('');
    return `<div class="rrow ${on ? 'on' : ''}" data-id="${m.id}">
      <input type="checkbox" ${on ? 'checked' : ''} data-chk>
      <span class="nm"><b>${esc(m.nick || m.name)}</b><small>${esc(sub)} · ${esc(m.name)}${!m.tts_name?' · TTS belum diisi':''}</small></span>
      <select data-tp aria-label="Mobil ${esc(m.name)}"><option value="">${tps.length > 1 ? 'Pilih mobil' : 'Pilih transponder'}</option>${options}</select>
    </div>`;
  }).join('') || '<div class="note" style="padding:14px">Tidak ada member yang cocok.</div>';

  $('rInfo').textContent = state.peserta.length + ' dipilih';

  box.querySelectorAll('.rrow').forEach(row => {
    const id = row.dataset.id;
    const m = DATA.member.find(x => x.id === id);
    const chk = row.querySelector('[data-chk]');
    const inpTp = row.querySelector('[data-tp]');
    [...row.querySelectorAll('input,select')].forEach(inp =>
      inp.onclick = e => e.stopPropagation());

    chk.onchange = () => {
      if(chk.checked){
        const tp = inpTp.value;
        const no = state.peserta.length + 1;
        state.peserta.push({ uid:'', memberId:m.id, name:m.name, nick:m.nick,
          kelas: m.kelas || '', tp, no, luar: false });
      } else {
        state.peserta = state.peserta.filter(p => p.memberId !== m.id);
      }
      renderRoster();
    };
    inpTp.onchange = () => {
      const p = state.peserta.find(x => x.memberId === id);
      if(!p) return;
      p.tp = inpTp.value;
    };
  });
}
$('rSearch').oninput = renderRoster;
$('rNone').onclick = () => { state.peserta = []; renderRoster(); };
$('rCancel').onclick = () => {pulihkanPeserta();$('modalPeserta').hidden = true;};
$('rSave').onclick = async () => {
  const missing = state.peserta.find(p => !p.tp);
  if(missing){ toast('Pilih mobil/transponder untuk '+(missing.nick||missing.name)); return; }
  state.peserta.sort((a,b) => a.no - b.no).forEach((p,i) => p.no = i+1);
  try{
    const r = await api('/api/race/peserta', { peserta: state.peserta.map(p => ({
      member_id:p.memberId, no:p.no, name:p.name, nick:p.nick,
      transponder:p.tp === '' ? null : Number(p.tp), luar:p.luar
    })) });
    sesi = r.race;
  }catch(e){ return gagal(e); }
  pulihkanPeserta();
  $('modalPeserta').hidden = true;
  renderAll();
  toast(state.peserta.length + ' peserta disiapkan');
};

/* ============================================================================
   PRESET: satu editor untuk buat, ubah, duplikat, dan hapus.
   ========================================================================== */
let editPresetId=null;
let lastLapValue=10,lastTimeValue=180;
const rankHelp={
  result:'Hasil: jumlah lap terbanyak dulu, lalu total waktu. Ini pengganti total waktu lama.',
  best:'Satu lap penuh tercepat. Lap pembuka tidak dihitung.',
  top3:'Rata-rata tiga lap penuh terbaik. Butuh minimal tiga lap nyata.',
  top5:'Rata-rata lima lap penuh terbaik. Butuh minimal lima lap nyata.',
  consecutive3:'Rata-rata tiga lap berurutan tercepat. Lap estimasi memutus rangkaian.',
  consecutive5:'Rata-rata lima lap berurutan tercepat. Lap estimasi memutus rangkaian.'
};
const RANK_META={
  result:{label:'Hasil (lap + total waktu)',key:'total_ms',pair:3},
  best:{label:'Lap tercepat',key:'best_ms',pair:3},
  top3:{label:'Rata-rata 3 lap terbaik',key:'top3_ms',pair:3},
  top5:{label:'Rata-rata 5 lap terbaik',key:'top5_ms',pair:5},
  consecutive3:{label:'3 lap berurutan tercepat',key:'consecutive_ms',pair:3},
  consecutive5:{label:'5 lap berurutan tercepat',key:'consecutive5_ms',pair:5}
};
const RANK_LABEL={result:'Hasil (lap + total waktu)',
  best:'Lap tercepat',top3:'Rata-rata 3 lap terbaik',top5:'Rata-rata 5 lap terbaik',
  consecutive3:'3 lap berurutan tercepat',consecutive5:'5 lap berurutan tercepat'};
function presetConfig(p){
  const v=p||{},target=v.target||'time';
  const value=v.value ?? (target==='time'?180:10);
  const start=v.start_mode||'grid';
  const rank=(v.rank==='lapsTime'||v.rank==='position')?'result':
    (v.rank==='consecutive'?'consecutive3':(v.rank||'result'));
  const finish=target==='laps'&&start==='staggered'?'all_laps':
    (v.lap_finish_mode==='all_laps'?'all_laps':'current_lap');
  return {preset_id:v.id||v.preset_id||null,name:v.name||v.nama||'Quick Race',target,value,
    target_time_ms:v.target_time_ms ?? (target==='time'?Number(value)*1000:null),
    rank:RANK_META[rank]?rank:'result',
    start_mode:start,cd:v.cd ?? 5,
    random_go:!!v.random_go,
    lap_finish_mode:finish,
    stagger_mode:v.stagger_mode==='auto'?'auto':'manual',
    stagger_gap_ms:v.stagger_gap_ms ?? 10000,sound:v.sound===0?0:1};
}
function pilihChip(wrapId,v){document.querySelectorAll('#'+wrapId+' button').forEach(b=>b.classList.toggle('on',b.dataset.v===String(v)));}
function targetChoice(){return document.querySelector('#setTarget button.on')?.dataset.v||'laps';}
function durasiDetik(h,m,s){return Number(h||0)*3600+Number(m||0)*60+Number(s||0);}
function isiNilai(target,value){
  const time=target==='time';
  $('lapStepper').hidden=time;
  $('durationField').hidden=!time;
  $('setTargetLbl').textContent=time?'Batas waktu':'Jumlah lap';
  if($('setTargetLbl').setAttribute)$('setTargetLbl').setAttribute('for',time?'setHours':'setValue');
  if(time){
    const sec=Math.max(1,Number(value)||180);
    $('setHours').value=Math.floor(sec/3600);
    $('setMinutes').value=Math.floor(sec%3600/60);
    $('setSeconds').value=sec%60;
  }else{
    $('setValue').value=Math.max(1,Math.min(999,Number(value)||10));
  }
}
function presetExplanations(){
  const stagger=$('setStart').value==='staggered';
  const target=targetChoice();
  const forceAll=stagger&&target==='laps';
  $('staggerField').hidden=!stagger;
  $('staggerGapField').hidden=!stagger||$('setStagger').value!=='auto';
  $('lapFinishField').hidden=target!=='laps';
  if(forceAll)$('setLapFinish').value='all_laps';
  $('setLapFinish').disabled=forceAll;
  $('lapFinishHelp').dataset.help=forceAll
    ?'Format bergiliran mewajibkan semua driver menyelesaikan jumlah lap target.'
    :'Lap berjalan: driver pertama yang mencapai target mengakhiri race; selisih lap bisa terjadi. Semua lap: setiap driver harus menyelesaikan jumlah lap target.';
  $('clockTrigger').textContent=stagger?'Passing pertama':'GO';
  $('clockHelp').dataset.help=stagger
    ?'Clock mulai dari passing pertama masing-masing driver, bukan saat nama dipanggil.'
    :'Clock Grid berjalan global sejak GO dan berhenti saat race dihentikan.';
  $('setValueHelp').dataset.help=target==='time'
    ?'Isi jam, menit, dan detik. Waktu habis tetap menyelesaikan lap yang sedang berjalan.'
    :'Jumlah lap penuh yang harus diselesaikan. Passing pertama hanya membuka clock.';
  $('setRankHelp').dataset.help=rankHelp[$('setRank').value]||'';
}
function fillPreset(p){
  const c=presetConfig(p);
  $('setName').value=c.name; pilihChip('setTarget',c.target); isiNilai(c.target,c.value);
  $('setRank').value=c.rank;$('setStart').value=c.start_mode;$('setCd').value=c.cd;
  $('setRandomGo').checked=c.random_go;$('setLapFinish').value=c.lap_finish_mode;
  $('setSound').checked=c.sound!==0;
  $('setStagger').value=c.stagger_mode;$('setStaggerGap').value=c.stagger_gap_ms/1000;
  presetExplanations();
}
function renderEditPresetSelect(){
  $('editPresetSelect').innerHTML=(editPresetId?'':'<option value="">Preset baru</option>')+DATA.preset.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  $('editPresetSelect').value=editPresetId||'';
  $('presetDelete').disabled=!editPresetId||DATA.preset.length<=1;
  $('presetDuplicate').disabled=!editPresetId;
}
/* Preset editor is shared by Quick Race (gear button) and Event phases.
   In Event mode the catalog is updated and every matching Event phase is
   refreshed; Quick Race configuration is never touched. */
let presetEditContext = null;
function bukaSetting(id=state.presetId, context=null){
  if(!context && sesi && sesi.status!=='idle'){
    toast('Reset sesi lebih dahulu untuk mengubah preset');return;
  }
  presetEditContext = context || null;
  editPresetId=id||null;
  const p=DATA.preset.find(x=>x.id===editPresetId)
    || (context ? presetConfig(context.phase) : presetConfig(sesi&&sesi.cfg));
  fillPreset(p);renderEditPresetSelect();$('modalSetting').hidden=false;
}
$('gearBtnTop').onclick=()=>bukaSetting();
$('editPresetSelect').onchange=()=>{editPresetId=$('editPresetSelect').value||null;fillPreset(DATA.preset.find(p=>p.id===editPresetId));renderEditPresetSelect();};
$('presetNew').onclick=()=>{editPresetId=null;fillPreset({name:'Preset baru',target:'laps',value:10,rank:'result',lap_finish_mode:'current_lap'});renderEditPresetSelect();$('setName').focus();};
$('presetDuplicate').onclick=()=>{const c=readPresetForm();if(!c)return;editPresetId=null;fillPreset({...c,name:c.name+' (salinan)'});renderEditPresetSelect();$('setName').focus();};
$('presetDelete').onclick=async()=>{
  const p=DATA.preset.find(x=>x.id===editPresetId);if(!p||DATA.preset.length<=1)return;
  if(!(await uiConfirm('Hapus preset "'+p.name+'"? Hasil race lama tetap tersimpan.',{title:'Hapus preset?',okLabel:'Hapus',danger:true})))return;
  try{
    const r=await api('/api/preset/delete',{id:p.id});
    DATA.preset=r.presets||[];
    if(presetEditContext){
      (DATA.eventCurrent?.format?.phases || []).forEach(phase => {
        if(String(phase.preset_id) === String(p.id)){
          phase.preset_id = null; phase.preset_name = '';
          markEventDirty();
        }
      });
      tutupPreset();
      renderEventSetup();
      toast('Preset dihapus dari katalog');
      return;
    }
    state.presetId=DATA.preset[0]?.id||null;
    await applyPreset(state.presetId);bukaSetting(state.presetId);toast('Preset dihapus');
  }catch(e){gagal(e);}
};
function tutupPreset(){
  presetEditContext = null;
  $('modalSetting').hidden=true;
  hideHelp();
}
function presetSnapshotFields(cfg){
  return {
    target: cfg.target === 'laps' ? 'laps' : 'time',
    value: Math.max(1, Number(cfg.value) || 1),
    rank: evRank(cfg.rank),
    start_mode: cfg.start_mode === 'staggered' ? 'staggered' : 'grid',
    cd: Math.max(5, Math.min(15, Number(cfg.cd) || 5)),
    sound: !!cfg.sound,
    random_go: !!cfg.random_go,
    stagger_mode: cfg.stagger_mode === 'auto' ? 'auto' : 'manual',
    stagger_gap_ms: Math.max(1000, Number(cfg.stagger_gap_ms) || 10000),
    lap_finish_mode: cfg.lap_finish_mode === 'all_laps' ? 'all_laps' : 'current_lap'
  };
}
$('setCancel').onclick=tutupPreset;
$('setClose').onclick=tutupPreset;
function ubahLap(delta){
  const el=$('setValue');
  el.value=Math.max(1,Math.min(999,(Number(el.value)||1)+delta));
}
$('lapMinus').onclick=()=>ubahLap(-1);
$('lapPlus').onclick=()=>ubahLap(1);
document.querySelectorAll('#setTarget button').forEach(b=>b.onclick=()=>{
  if(targetChoice()==='time')lastTimeValue=durasiDetik($('setHours').value,$('setMinutes').value,$('setSeconds').value);
  else lastLapValue=Number($('setValue').value)||10;
  pilihChip('setTarget',b.dataset.v);
  isiNilai(b.dataset.v,b.dataset.v==='time'?Math.max(1,lastTimeValue):Math.max(1,lastLapValue));
  presetExplanations();
});
$('setStart').onchange=presetExplanations;
$('setStagger').onchange=presetExplanations;$('setRank').onchange=presetExplanations;
function readPresetForm(){
  const target=targetChoice();let value;
  if(target==='time'){
    const h=Number($('setHours').value||0),m=Number($('setMinutes').value||0),s=Number($('setSeconds').value||0);
    if(![h,m,s].every(Number.isInteger)||h<0||h>24||m<0||m>59||s<0||s>59){
      toast('Isi batas waktu dengan jam, menit, dan detik yang benar');$('setHours').focus();return null;
    }
    value=durasiDetik(h,m,s);
  }else{
    value=Number($('setValue').value);
    if(!Number.isInteger(value)||value<1||value>999){toast('Jumlah lap harus 1 sampai 999');$('setValue').focus();return null;}
  }
  const cd=Number($('setCd').value),gap=Number($('setStaggerGap').value);
  if(!Number.isInteger(value)||value<1){toast('Target harus lebih dari nol');return null;}
  if(target==='time'&&value>86400){toast('Batas waktu maksimal 24 jam');$('setHours').focus();return null;}
  if(!Number.isInteger(cd)||cd<5||cd>15){toast('Hitung mundur harus 5 sampai 15 angka');return null;}
  if(!Number.isFinite(gap)||gap<1){toast('Jeda panggilan minimal 1 detik');return null;}
  if(gap>600){toast('Jeda panggilan maksimal 600 detik');$('setStaggerGap').focus();return null;}
  const name=$('setName').value.trim();if(!name){toast('Nama preset wajib diisi');return null;}
  const stagger=$('setStart').value==='staggered';
  return {name,target,value,target_time_ms:target==='time'?value*1000:null,cd,
    random_go:$('setRandomGo').checked,
    lap_finish_mode:target!=='laps'?'current_lap':(stagger?'all_laps':$('setLapFinish').value),
    rank:$('setRank').value,start_mode:$('setStart').value,
    stagger_mode:$('setStagger').value,stagger_gap_ms:Math.round(gap*1000),
    sound:$('setSound').checked?1:0};
}
$('presetForm').onsubmit=async e=>{
  e.preventDefault();const body=readPresetForm();if(!body)return;
  if(editPresetId)body.id=editPresetId;
  $('setSave').disabled=true;
  try{
    const r=await api('/api/preset',body);
    DATA.preset=r.presets||[];
    if(presetEditContext){
      const saved = r.preset || {};
      const fields = presetSnapshotFields(presetConfig(saved));
      const created = !editPresetId;
      if(created) attachPresetToPhase(saved, presetEditContext.phase);
      const dirty = applyPresetToEvent(saved, fields);
      tutupPreset();
      renderEventSetup();
      renderEventDetail();
      toast(dirty
        ? (created ? 'Preset baru dipakai di ' : 'Preset diperbarui di ')
          + dirty + ' fase Event'
        : 'Preset disimpan di katalog club');
      return;
    }
    state.presetId=r.preset.id;await applyPreset(state.presetId);tutupPreset();toast('Preset disimpan dan aktif');
  }catch(err){gagal(err);}finally{$('setSave').disabled=false;}
};
/* A brand-new preset created from an Event phase becomes that phase's
   preset.  A phase that already produced results keeps its snapshot. */
function attachPresetToPhase(preset, phase){
  const event = DATA.eventCurrent;
  if(!event || !preset?.id || !phase) return 0;
  const locked = new Set((event.stages || [])
    .filter(stage => ['live','review','saved','locked','published'].includes(stage.status))
    .map(stage => String(stage.phase_id)));
  if(locked.has(String(phase.id))) return 0;
  phase.preset_id = String(preset.id);
  phase.preset_name = preset.name || '';
  return 1;
}
/* Copy a saved preset into every Event phase that uses it. Phases that
   already produced results keep their snapshot so history stays intact. */
function applyPresetToEvent(preset, fields){
  const event = DATA.eventCurrent;
  if(!event || !preset?.id) return 0;
  const locked = new Set((event.stages || [])
    .filter(stage => ['live','review','saved','locked','published'].includes(stage.status))
    .map(stage => String(stage.phase_id)));
  let changed = 0;
  (event.format?.phases || []).forEach(phase => {
    if(String(phase.preset_id) !== String(preset.id)) return;
    phase.preset_name = preset.name || phase.preset_name;
    if(locked.has(String(phase.id))) return;
    Object.assign(phase, presetSnapshotFields(fields || preset));
    eventClampPhase(phase);
    changed += 1;
  });
  if(changed) markEventDirty();
  return changed;
}
async function applyPreset(id){
  const p=DATA.preset.find(x=>x.id===id);if(!p)return;
  if(p.class_id && DATA.classes.some(x=>String(x.id)===String(p.class_id)))
    state.classId=p.class_id;
  const cls=klassAktif();
  const cfg=Object.assign(presetConfig(p), {class_id:cls?.id||'', class_name:cls?.name||''});
  const r=await api('/api/race/cfg',cfg);sesi=r.race||await segarkanSesi();state.presetId=p.id;renderAll();
}
$('selPreset').onchange=async()=>{try{await applyPreset($('selPreset').value);toast('Preset aktif: '+(presetAktif()?.name||''));}catch(e){$('selPreset').value=state.presetId||'';gagal(e);}};
$('selClass').onchange=async()=>{
  state.classId=$('selClass').value||null;
  if(sesi?.status!=='idle'){renderAll();return;}
  try{
    const cls=klassAktif();
    const cfg=Object.assign({},presetConfig(presetAktif()||{}),{
      class_id:cls?.id||'',class_name:cls?.name||''});
    sesi=(await api('/api/race/cfg',cfg)).race||sesi;
    renderAll();toast('Class aktif: '+(cls?.name||'—'));
  }catch(e){gagal(e);}
};

/* ============================================================================
   TRACK
   ========================================================================== */
function trackLocation(t){
  const area = [t.city, t.province].filter(Boolean).join(', ');
  const parts = [t.addr, area, t.country_code].filter(Boolean);
  return parts.join(' · ') || '—';
}
function renderTrackPage(){
  const wrap = $('trackWrap');
  wrap.innerHTML = DATA.track.map(t => `
    <div class="trackrow${t.active?' active':''}" data-id="${t.id}">
      <span class="ico"><svg viewBox="0 0 24 24"><path d="M5 5c-4 0-4 14 0 14h4c4 0 2-6 6-6h3c5 0 5-8 0-8z"/></svg></span>
      <span class="who"><b>${esc(t.name)} ${t.active?'<span class="badge-sync ya">Aktif</span>':''} ${t.track_id
        ? '<span class="badge-sync ya">website</span>'
        : '<span class="badge-sync belum">lokal</span>'} ${t.synced
        ? '<span class="badge-sync ya">tersinkron</span>'
        : '<span class="badge-sync belum">belum sinkron</span>'}</b>
        <span>${esc(trackLocation(t))}${t.loop_width_m ? ' · lebar loop ' + t.loop_width_m + ' m' : ' · lebar loop belum diisi'} · min lap ${Number(t.min_lap_ms||1500)/1000} detik</span>
        <span class="track-records">${trackRecordChips(t)}</span></span>
      ${t.best_ms ? `<span class="rec"><b>${fmtLap(t.best_ms)}</b>${esc(t.holder || '—')}</span>` : ''}
      <span class="act">
        <button class="btn sm" data-act="activate" ${t.active?'disabled':''}>Aktifkan</button><button class="btn sm" data-act="edit">${t.track_id ? 'Atur timing' : 'Edit'}</button>
        ${t.track_id ? '' : '<button class="btn sm icon danger" data-act="del" title="Hapus">×</button>'}
      </span>
    </div>`).join('') || '<div class="empty"><b>Belum ada track</b>Tambahkan track dari website, lalu atur timing di sini.</div>';

  wrap.querySelectorAll('.trackrow').forEach(row => {
    const id = row.dataset.id;
    row.querySelectorAll('button').forEach(b => b.onclick = async () => {
      if(sesi&&sesi.status!=='idle'){toast('Selesaikan dan reset race sebelum mengubah track');return;}
      if(b.dataset.act === 'edit') return bukaTrack(id);
      if(b.dataset.act === 'activate'){try{const t=DATA.track.find(x=>x.id===id);const r=await api('/api/track',{...t,active:true});DATA.track=r.tracks;state.trackId=id;await api('/api/race/track',{track_id:id});sesi=await segarkanSesi();renderAll();toast('Track aktif diperbarui');}catch(e){gagal(e);}return;}
      if(DATA.track.length <= 1){ toast('Minimal satu track harus ada'); return; }
      if(!(await uiConfirm('Hapus track ini? Sesi lama tetap tersimpan dengan nama track-nya.',{title:'Hapus track?',okLabel:'Hapus',danger:true}))) return;
      try{
        const r = await api('/api/track/delete', { id });
        DATA.track = r.tracks;
        if(state.trackId === id){
          state.trackId = (DATA.track[0] || {}).id;
          await api('/api/race/track', { track_id: state.trackId });
          sesi = await segarkanSesi();
        }
      }catch(e){ return gagal(e); }
      renderTrackPage(); renderTrackSelect(); renderAll();
      toast('Track dihapus');
    });
  });

  $('chipTrackN').textContent = DATA.track.length + ' track';
  $('chipTrackSync').textContent = DATA.track.filter(t => !t.synced).length + ' belum disinkronkan';
  $('mTrack').textContent = DATA.track.length;
}

let editTrackId = null;
function bukaTrack(id){
  if(sesi&&sesi.status!=='idle'){toast('Reset sesi sebelum mengubah track');return;}
  editTrackId = id || null;
  const t = id ? DATA.track.find(x => x.id === id) : null;
  const canonical = !!(t && t.track_id);
  ['trkName','trkAddr','trkCountry','trkProvince','trkCity','trkPostal','trkNote'].forEach(field => {
    const node = $(field);
    if(node) node.disabled = canonical;
  });
  const sourceNote = $('trkSourceNote');
  if(sourceNote) sourceNote.hidden = !canonical;
  $('trkTitle').textContent = t ? (canonical ? 'Atur timing track' : 'Edit track') : 'Tambah track lokal';
  $('trkName').value = t ? t.name : '';
  $('trkAddr').value = t ? (t.addr || '') : '';
  $('trkCountry').value = t ? (t.country_code || '') : (DATA.club?.country_code || 'ID');
  $('trkProvince').value = t ? (t.province || '') : (DATA.club?.province || '');
  $('trkCity').value = t ? (t.city || '') : (DATA.club?.city || '');
  $('trkPostal').value = t ? (t.postal_code || '') : (DATA.club?.postal_code || '');
  $('trkWidth').value = t ? (t.loop_width_m || '') : '';
  $('trkNote').value = t ? (t.note || '') : '';
  $('trkMinLap').value=Number(t?.min_lap_ms||1500)/1000;
  $('trkActive').checked=t?!!t.active:DATA.track.length===0;
  hitungTrack();
  $('modalTrack').hidden = false;
}
function hitungTrack(){
  const w = Number($('trkWidth').value);
  $('trkHitung').innerHTML = w
    ? `Jarak antarkabel <b>${w} m</b> · passing 90.000 µs → <b>${kmh(w,90000)} km/h</b>`
    : 'Isi lebar loop untuk melihat contoh kecepatan.';
}
$('trkWidth').oninput = hitungTrack;
$('trkCancel').onclick = () => { $('modalTrack').hidden = true; };
$('trkSave').onclick = async () => {
  const name = $('trkName').value.trim();
  if(!name){ toast('Nama track belum diisi'); $('trkName').focus(); return; }
  if(!Number.isFinite(Number($('trkMinLap').value))||Number($('trkMinLap').value)<0.1){toast('Minimum lap time harus minimal 0,1 detik');return;}
  if($('trkWidth').value&&!(Number($('trkWidth').value)>0)){toast('Lebar loop harus lebih dari nol');return;}
  const country = $('trkCountry').value.trim().toUpperCase();
  if(country && !/^[A-Z]{2}$/.test(country)){toast('Kode negara harus dua huruf, contoh ID');$('trkCountry').focus();return;}
  const body = { name, addr: $('trkAddr').value.trim(),
    location:{ country_code:country, province:$('trkProvince').value.trim(),
      city:$('trkCity').value.trim(), address:$('trkAddr').value.trim(),
      postal_code:$('trkPostal').value.trim() },
    loop_width_m: $('trkWidth').value || null, note: $('trkNote').value.trim(), min_lap_s:Number($('trkMinLap').value), active:$('trkActive').checked };
  if(editTrackId) body.id = editTrackId;
  try{
    const r = await api('/api/track', body);
    DATA.track = r.tracks;
    if(r.track.active){
      state.trackId = r.track.id;
      if(!sedangJalan()) await api('/api/race/track', { track_id: r.track.id });
      sesi = await segarkanSesi();
    }
  }catch(e){ return gagal(e); }
  const baru = !editTrackId;
  const timing = !baru && !!$('trkName').disabled;
  $('modalTrack').hidden = true;
  editTrackId = null;
  renderTrackPage(); renderTrackSelect(); renderAll();
  toast(baru ? 'Track ditambahkan' : (timing ? 'Pengaturan timing track disimpan' : 'Track diperbarui'));
};
$('btnTrackAdd').onclick = () => bukaTrack(null);
$('btnTrackSync').onclick = async () => {
  try{
    await api('/api/tracks/sync', {});
  }catch(e){
    // 409 = belum ada koneksi; tetap beri tahu apa yang terjadi
    toast(e.message);
  }
};

/* ============================================================================
   MEMBER + DECODER
   ========================================================================== */
function renderMember(){
  const q = ($('memberSearch').value || '').toLowerCase();
  const list = DATA.member.filter(m => ['cloud','website'].includes(m.source) &&
    (!q || (m.name + ' ' + m.nick + ' ' + (m.transponder||[]).join(' ')).toLowerCase().includes(q)));
  $('memberList').innerHTML = list.map(m => `
    <div class="member">
      ${m.avatar_url&&/^https?:/.test(m.avatar_url)?`<img class="avatar" src="${esc(m.avatar_url)}" alt="" referrerpolicy="no-referrer">`:`<span class="avatar">${esc((m.nick || m.name).slice(0,2).toUpperCase())}</span>`}
      <span class="who"><b>${esc(m.nick || m.name)}</b><span>${esc(m.name)}</span></span>
      <span class="tps">${(m.transponder||[]).length
        ? m.transponder.map(t=>{const car=(m.transponder_details||[]).find(v=>String(v.transponder_id)===String(t));return `<span class="tp">${esc(t)}${car?' · '+esc([car.rc_brand,car.rc_class].filter(Boolean).join(' / ')):''}</span>`;}).join('')
        : '<span style="font-size:10px">transponder belum dipetakan</span>'}<br>${
        esc([m.mobil, m.kelas, m.tts_name?'TTS: '+m.tts_name:'TTS belum diisi'].filter(Boolean).join(' · '))}</span>
      <span class="role ${esc(m.role)}">akun club</span><span class="note">Kelola di website</span>
      <span class="st-p ${m.status}">${m.status === 'active' ? 'aktif' : 'menunggu'}</span>
    </div>`).join('') || '<div class="empty">Tidak ada member yang cocok.</div>';
  $('memberCount').textContent = list.length + ' tampil';
  const clubName = (DATA.club && DATA.club.name) || 'Club';
  if ($('memberClubName')) $('memberClubName').textContent = clubName;
  $('mActive').textContent  = list.filter(m => m.status === 'active').length;
  $('mPending').textContent = list.filter(m => m.status === 'pending').length;
  $('mTp').textContent = list.reduce((s,m) => s + (m.transponder||[]).length, 0);
  $('mTrack').textContent = DATA.track.length;
}
$('memberSearch').oninput = renderMember;

let capturedGuestTp = null;
function renderGuest(){
  const guests = DATA.member.filter(m => ['guest','local_guest','local'].includes(m.source));
  const byTp = new Map();
  guests.forEach(m => (m.transponder||[]).forEach(tp => {
    const key=String(tp), row=byTp.get(key)||{};
    row[m.source==='guest'?'account':'local'] = m;
    byTp.set(key,row);
  }));
  $('guestCount').textContent = byTp.size+' tamu';
  $('guestList').innerHTML = [...byTp].map(([tp,row]) => {
    const m=row.local||row.account;
    const conflict=row.local&&row.account;
    return `<div class="member" style="gap:14px;flex-wrap:wrap">
      <span class="avatar">${esc((m.nick||m.name).slice(0,2).toUpperCase())}</span>
      <span class="who"><b>${esc(m.nick||m.name)}</b><span>${esc(m.name)} · TP ${esc(tp)}</span></span>
      <span class="tps">${esc([m.mobil,m.kelas,'TTS: '+(m.tts_name||'—')].filter(Boolean).join(' · '))}</span>
      <span class="role">${row.local?'Lokal':'Profil akun'}</span>
      ${row.local?.source==='local_guest'?`<button class="btn sm" data-guest-delete="${esc(row.local.id)}">Hapus</button>`:''}
      ${conflict?`<div style="width:100%;padding:10px;background:#f4f8fc;border-radius:8px">Akun cocok ditemukan: <b>${esc(row.account.name)}</b> · Nick ${esc(row.account.nick||'—')} · TTS ${esc(row.account.tts_name||'—')} · Class ${esc(row.account.kelas||'—')} · RC ${esc(row.account.mobil||'—')}
        <button class="btn sm" data-guest-resolve="${esc(tp)}" data-account-id="${esc(row.account.id)}">Ganti ke profil akun</button></div>`:''}
    </div>`;
  }).join('') || '<div class="empty">Belum ada tamu. Tekan Tangkap transponder dan minta satu passing.</div>';
}
$('guestList').onclick=async e=>{
  const del=e.target.closest('[data-guest-delete]');
  if(del){
    if(!(await uiConfirm('Hapus tamu lokal ini? Hasil race yang sudah tersimpan tetap ada.',{title:'Hapus tamu?',okLabel:'Hapus',danger:true})))return;
    try{const r=await api('/api/guest/delete',{id:del.dataset.guestDelete});DATA.member=r.members;renderGuest();renderRoster();toast('Tamu lokal dihapus');}
    catch(err){gagal(err);}return;
  }
  const b=e.target.closest('[data-guest-resolve]');if(!b)return;
  try{const r=await api('/api/guest/resolve',{transponder:b.dataset.guestResolve,account_id:b.dataset.accountId});DATA.member=r.members;renderGuest();renderRoster();toast('Profil akun digunakan untuk sesi berikutnya');}
  catch(err){gagal(err);}
};
$('guestCaptureStart').onclick=async()=>{
  try{await api('/api/guest/capture/start',{});capturedGuestTp=null;$('guestCaptureBox').hidden=false;$('guestForm').hidden=true;$('guestCaptureState').textContent='Menunggu passing…';}
  catch(err){gagal(err);}
};
$('guestCaptureCancel').onclick=()=>{$('guestCaptureBox').hidden=true;capturedGuestTp=null;};
async function refreshGuestCapture(){
  if($('view-guest').style.display==='none'||$('guestCaptureBox').hidden||capturedGuestTp)return;
  try{
    const r=await api('/api/guest/capture');
    if(r.state==='idle'){$('guestCaptureState').textContent='Tidak ada passing dalam 30 detik.';return;}
    if(r.state!=='captured')return;
    capturedGuestTp=String(r.capture.transponder);
    $('guestCapturedTp').textContent=capturedGuestTp;
    const m=r.profile;
    if(m && ['cloud','website','guest'].includes(m.source)){
      $('guestCaptureState').textContent=(m.source==='guest'?'Profil tamu ditemukan: ':'Member club: ')+(m.nick||m.name);
      $('guestForm').hidden=true;
      await muatUlangData();renderGuest();return;
    }
    $('guestCaptureState').textContent='Transponder '+capturedGuestTp+' terbaca';
    $('guestForm').hidden=false;
    $('guestName').value=m?.name||'';$('guestNick').value=m?.nick||'';
    $('guestTts').value=m?.tts_name||'';$('guestClass').value=m?.kelas||'';$('guestBrand').value=m?.mobil||'';
  }catch(err){$('guestCaptureState').textContent=err.message;}
}
setInterval(refreshGuestCapture,1000);
$('guestForm').onsubmit=async e=>{
  e.preventDefault();if(!capturedGuestTp)return;
  try{
    const r=await api('/api/guest/save',{transponder:capturedGuestTp,name:$('guestName').value,
      nick:$('guestNick').value,tts_name:$('guestTts').value,kelas:$('guestClass').value,mobil:$('guestBrand').value});
    DATA.member=r.members;capturedGuestTp=null;$('guestCaptureBox').hidden=true;renderGuest();toast('Tamu disimpan');
  }catch(err){gagal(err);}
};

let decOnline = false;
let decoderBusy = false;
let decoderNoise = null;
let driverBusy = false;
let driverDevice = null;
let driverNotice = '';
let decoderListMarkup = null;
let gainSibuk = false;
let gainTersimpan = null;
function renderDriver(device){
  const card = $('driverCard');
  if(!card) return;
  driverDevice = device || {};
  const status = driverDevice.status || 'unknown';
  const present = !!driverDevice.present;
  const canInstall = !!driverDevice.can_install;
  let state = 'unknown', title = 'Status decoder belum dapat dipastikan';
  let message = 'Periksa sambungan YurLaps Decoder lalu coba lagi.';
  if(status === 'ok'){
    state = 'ok'; title = 'Decoder siap dipakai';
    message = 'Decoder siap menerima data passing.';
  }else if(status === 'no_driver'){
    state = 'warn'; title = 'Driver decoder belum terpasang';
    message = 'Driver decoder belum terpasang. Pasang driver agar YurLaps Decoder dapat dipakai.';
  }else if(status === 'not_plugged'){
    state = 'idle'; title = 'Decoder belum terhubung';
    message = 'Decoder belum terhubung. Hubungkan YurLaps Decoder ke port USB lalu periksa ulang.';
  }else if(driverDevice.message){
    message = driverDevice.message;
  }
  card.dataset.state = state;
  $('driverTitle').textContent = title;
  if(!canInstall && status !== 'ok' && driverDevice.install_reason){
    message += ' ' + driverDevice.install_reason;
  }
  if(status === 'ok'){
    driverNotice = '';
  }else if(driverNotice){
    message = driverNotice;
  }
  $('driverMessage').textContent = message;
  const install = $('btnDriverInstall');
  install.hidden = !(canInstall && present && status !== 'ok');
  install.disabled = driverBusy || sedangJalan();
  install.title = canInstall ? 'Memasang driver membutuhkan izin administrator (UAC).'
                             : (driverDevice.install_reason || 'Pemasang driver tidak tersedia.');
  $('btnDriverCheck').disabled = driverBusy;
}
function renderDecoderNoise(){
  const value = $('decNoise'), meta = $('decNoiseMeta');
  if(!value) return;
  if(!decoderNoise || decoderNoise.noise_power == null){
    value.textContent = '—';
    if(meta) meta.textContent = 'Menunggu status decoder';
    return;
  }
  value.textContent = dbText(decoderNoise.noise_power) + ' dBFS';
  if(meta){
    const parts = ['Realtime dari status decoder'];
    if(decoderNoise.dc_offset != null) parts.push('DC ' + dbText(decoderNoise.dc_offset, 2));
    if(decoderNoise.jitter_p95_ms != null) parts.push('jitter ' + dbText(decoderNoise.jitter_p95_ms) + ' ms');
    meta.textContent = parts.join(' · ');
  }
}
function setDecoderNoise(event){
  if(!event) return;
  const noise = finiteDb(event.noise_power);
  if(noise == null) return;
  decoderNoise = {
    noise_power: noise,
    dc_offset: finiteDb(event.dc_offset),
    jitter_p95_ms: finiteDb(event.jitter_p95_ms),
    frames_received: event.frames_received ?? null,
    frames_processed: event.frames_processed ?? null,
    timecode: event.timecode ?? null,
  };
  renderDecoderNoise();
}
async function segarkanDecoder(){
  if(decoderBusy || driverBusy) return;
  decoderBusy = true;
  try{
    const st = await api('/api/state');
    const d = st.decoder || {}, status = d.status || {}, manager = d.manager || {};
    renderDriver(d.device || {});
    decOnline = !!d.online;
    $('decDev').textContent = 'YurLaps Decoder';
    const devices = d.devices || [];
    const listMarkup = devices.length ? devices.map(device => {
      const serial = device.serial || '';
      const description = device.problem || (device.active ? 'Aktif otomatis saat tersambung' : 'Terdeteksi, belum aktif');
      return `<div style="display:flex;align-items:center;gap:12px;padding:9px 0;border-bottom:1px solid #e8edf2;flex-wrap:wrap">
        <div style="flex:1;min-width:180px"><b class="mono">${esc(serial || 'ID belum terbaca')}</b><small style="display:block;color:#64748b">YurLaps Decoder · ${esc(description)}</small></div>
        <span class="note">Gain ${Number(device.gain ?? 20).toFixed(1)} dB</span>
        <button type="button" class="btn sm ${device.active ? '' : 'primary'}" data-dec-serial="${esc(serial)}" data-dec-enabled="${device.active ? 'false' : 'true'}" ${(!device.selectable && !device.active) || sedangJalan() ? 'disabled' : ''}>${device.active ? 'Nonaktifkan' : 'Aktifkan decoder'}</button>
      </div>`;
    }).join('') : '<div class="note">Belum ada YurLaps Decoder terdeteksi.</div>';
    if(listMarkup !== decoderListMarkup){$('decSerialList').innerHTML = listMarkup;decoderListMarkup = listMarkup;}
    const deviceSeen = manager.device_present === true;
    $('topDecoder').className='pill '+(decOnline?'online':'offline');
    $('topDecoderText').textContent=decOnline?'Decoder menerima data':deviceSeen?'Decoder terdeteksi, menunggu data':'Decoder tidak terhubung';
    $('decLed').textContent = decOnline ? '● Data diterima' : deviceSeen ? '● Menunggu data' : '○ Tidak terhubung';
    $('decLed').style.color = decOnline ? '#168657' : deviceSeen ? '#9b6a19' : '#64748b';
    $('decRate').textContent = (d.counters || {}).P || 0;
    const allPasses = d.passes || [];
    const signal = d.signal || (allPasses.length ? allPasses[allPasses.length - 1].signal : null) || {};
    const sig = signalInfo({signal}), primary = signalDb({signal});
    const qualityLabel = sig.label && sig.label !== '—' ? sig.label : '';
    $('decSignal').textContent = primary ? `${primary.source} ${dbText(primary.value)} ${primary.unit}` : '—';
    $('decSignalLabel').textContent = primary ? (qualityLabel || 'Nilai dB decoder') : 'Menunggu passing';
    const statusNoise = finiteDb(status.noise_power);
    if(statusNoise != null){
      decoderNoise = {
        noise_power: statusNoise,
        dc_offset: finiteDb(status.dc_offset),
        jitter_p95_ms: finiteDb(status.jitter_p95_ms),
        frames_received: status.frames_received ?? null,
        frames_processed: status.frames_processed ?? null,
        timecode: status.timecode ?? null,
      };
    }else if(!decoderNoise){
      decoderNoise = null;
    }
    renderDecoderNoise();
    const g = Math.max(0, Math.min(49, Number(d.gain ?? 20)));
    $('decGain').textContent = g.toFixed(1) + ' dB';
    gainTersimpan = g;
    if(document.activeElement !== $('gainRange') && !gainSibuk){
      $('gainRange').value = g;
      $('gainVal').textContent = g.toFixed(1) + ' dB';
    }
    $('gainRange').disabled = sedangJalan() || !d.selected_serial;
    $('btnDecStart').disabled = sedangJalan() || !d.selected_serial;
    const passes = allPasses.slice().reverse();
    $('decLogN').textContent = passes.length + ' terakhir';
    $('decLogBody').innerHTML = passes.map(p=>`<tr><td class="mono">${esc(p.transponder_id)}</td><td class="nm">${esc(p.driver || 'Belum terdaftar')}</td>
      <td class="num r">${strengthCell(p)}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">Belum ada passing. Transponder yang belum terdaftar juga akan muncul di sini.</td></tr>';
  }catch(e){ /* polling error ignored; UI stays on last state */ }finally{decoderBusy=false;}
}
function renderDecoderLog(){segarkanDecoder();}
function catatDecoder(){segarkanDecoder();}
setInterval(segarkanDecoder, 1000);
$('decSerialList').onclick = async event => {
  const button = event.target.closest('button[data-dec-serial]');
  if(!button) return;
  button.disabled = true;
  try{
    const enabled = button.dataset.decEnabled === 'true';
    await api('/api/decoder/select', {serial: button.dataset.decSerial, enabled});
    toast(enabled ? 'Serial disimpan. Decoder sedang diaktifkan.' : 'Decoder dinonaktifkan.');
  }catch(err){gagal(err);}
  await segarkanDecoder();
};
$('btnDriverInstall').onclick = async () => {
  if(driverBusy) return;
  driverNotice = '';
  const ya = await uiConfirm('Pasang driver decoder untuk YurLaps Decoder?\n\n'
    + 'Windows akan menampilkan dialog izin administrator (UAC). Setujui agar '
    + 'driver dapat dipasang. Decoder akan dijeda sebentar.', {
      title:'Pasang driver decoder', okLabel:'Pasang driver'
    });
  if(!ya) return;
  driverBusy = true;
  $('btnDriverInstall').disabled = true;
  $('btnDriverCheck').disabled = true;
  $('btnDriverInstall').textContent = 'Memasang…';
  $('driverMessage').textContent = 'Menunggu izin Windows dan memasang driver…';
  try{
    const r = await api('/api/device/install-driver', {});
    toast(r.message || 'Driver decoder selesai dipasang.');
  }catch(err){
    const msg = err && err.message ? err.message : String(err);
    driverNotice = msg;
    $('driverMessage').textContent = msg;
    toast(msg, 7000);
  }finally{
    driverBusy = false;
    $('btnDriverInstall').textContent = 'Pasang driver';
    refocusWindow();
    await segarkanDecoder();
  }
};
$('btnDriverCheck').onclick = async () => {
  if(driverBusy) return;
  driverNotice = '';
  driverBusy = true;
  $('btnDriverCheck').disabled = true;
  $('driverMessage').textContent = 'Memeriksa sambungan YurLaps Decoder…';
  try{
    const r = await api('/api/device/redetect', {});
    toast((r.device && r.device.message) || 'Pemeriksaan perangkat selesai.');
  }catch(err){
    gagal(err);
  }finally{
    driverBusy = false;
    await segarkanDecoder();
  }
};
/* Gain: geser = angka di layar; lepas = konfirmasi lalu simpan (0–49 dB).
   Tanpa debounce: satu gerakan = satu konfirmasi. */
$('gainRange').oninput = e => {
  $('gainVal').textContent = Number(e.target.value).toFixed(1) + ' dB';
  if(gainTersimpan == null || Number(e.target.value) !== Number(gainTersimpan)){
    $('gainStatus').textContent = 'belum disimpan';
  }
};
$('gainRange').onchange = async e => {
  const nilai = Math.max(0, Math.min(49, Number(e.target.value)));
  if(gainSibuk) return;
  if(gainTersimpan != null && nilai === Number(gainTersimpan)){
    if(!$('gainStatus').textContent.startsWith('disimpan')){
      $('gainStatus').textContent = 'tidak berubah';
    }
    return;
  }
  if(sedangJalan()){
    toast('Sesi sedang berjalan — gain tidak diubah. Selesaikan sesi dulu.');
    if(gainTersimpan != null){
      $('gainRange').value = gainTersimpan;
      $('gainVal').textContent = Number(gainTersimpan).toFixed(1) + ' dB';
    }
    $('gainStatus').textContent = 'tidak diubah saat sesi berjalan';
    return;
  }
  const ya = await uiConfirm('Ubah gain ke ' + nilai.toFixed(1) + ' dB?\n\n'
    + 'YurLaps Decoder akan dijalankan ulang dengan gain baru. '
    + 'Sebaiknya lakukan saat tidak ada pembalap di lintasan.', {
      title:'Ubah gain decoder?', okLabel:'Ubah gain'
    });
  if(!ya){ segarkanDecoder(); return; }
  gainSibuk = true;
  $('gainStatus').textContent = 'menyimpan…';
  try{
    const r = await api('/api/decoder/gain', { gain: nilai });
    gainTersimpan = Number(r.gain == null ? nilai : r.gain);
    $('gainStatus').textContent = r.restarted
      ? 'disimpan · decoder dijalankan ulang'
      : 'disimpan · decoder tidak sedang dikelola YurLaps';
    toast(r.message || ('Gain ' + nilai.toFixed(1) + ' dB disimpan'));
  }catch(err){
    $('gainStatus').textContent = 'gagal disimpan';
    gagal(err);
  }finally{
    gainSibuk = false;
  }
  setTimeout(segarkanDecoder, 1200);
};

$('btnDecStart').onclick = async () => {
  try{
    await api('/api/decoder/restart', {});
    toast('YurLaps mencoba menyalakan ulang decoder…');
  }catch(e){ gagal(e); }
  setTimeout(segarkanDecoder, 1200);
};

/* ============================================================================
   HISTORY
   ========================================================================== */
let historyCache = [];
async function renderHistory(){
  let list = [];
  try{
    const r = await api('/api/races');
    list = r.races || [];
  }catch(e){ gagal(e); }
  historyCache = list;
  renderHistFilter();
  $('histBadge').textContent = list.length;

  const q = $('histFilter').value || 'semua';
  const tampil = list.filter(r2 => q === 'semua' || r2.track_id === q);
  $('histWrap').style.display = tampil.length ? 'none' : '';
  $('hist').style.display = tampil.length ? '' : 'none';
  $('histCount').textContent = tampil.length + ' sesi';

  const tb = $('histBody');
  tb.innerHTML = tampil.map(r2 => {
    const badge = r2.sync === 'terkirim'
      ? '<span class="st-live">tersinkron</span>'
      : '<span class="st-out">menunggu sinkronisasi</span>';
    const durasi = r2.elapsed_ms || 0;
    return `<tr class="row" data-id="${r2.id}">
      <td class="nm">${esc(r2.name)}<small>${fmtTgl(r2.started_at)}</small></td>
      <td>${esc(r2.track_name || '—')}</td>
      <td class="num r">${r2.n_driver || 0}</td>
      <td class="num r">${r2.n_lap || 0}</td>
      <td class="best r">${fmtLap(r2.best)}</td>
      <td class="num r">${fmtClock(durasi)}</td>
      <td class="r">${badge}</td>
      <td class="r"><button class="btn sm danger" data-act="hapus">Hapus</button></td>
    </tr>`;
  }).join('');

  tb.querySelectorAll('tr.row').forEach(tr => {
    tr.onclick = e => {
      if(e.target.dataset.act === 'hapus') return hapusHistory(tr.dataset.id);
      bukaSesi(tr.dataset.id);
    };
  });
  renderHistRekap(list);
}

function renderHistRekap(list){
  const semuaLap = list.reduce((s,r2) => s + (r2.n_lap || 0), 0);
  const terbaik = Math.min(...list.filter(r2 => r2.best).map(r2 => r2.best).concat([Infinity]));
  const belum = list.filter(r2 => r2.sync !== 'terkirim').length;
  $('rTotal').textContent = list.length;
  $('rBelum').textContent = belum;
  $('rSent').textContent = list.length - belum;
  $('rLap').textContent = semuaLap;
  $('histRekap').innerHTML = list.length
    ? `<span class="chip">Best: <b>${fmtLap(isFinite(terbaik) ? terbaik : null)}</b></span>`
      + `<span class="chip">Terakhir: <b>${esc(list[0].name)}</b></span>`
    : '<span class="chip">Belum ada sesi tersimpan.</span>';
}

async function unggah(id){
  try{
    await api('/api/race/upload', { id });
  }catch(e){ toast(e.message); }
}
async function hapusHistory(id){
  if(!(await uiConfirm('Hapus sesi ini dari perangkat dan website?',{title:'Hapus sesi?',okLabel:'Hapus',danger:true}))) return;
  try{
    await api('/api/races/delete', {id});
    historyCache = historyCache.filter(x=>x.id!==id);
    renderHistory(); toast('Sesi dihapus dan sinkronisasi penghapusan dijadwalkan');
  }catch(e){
    toast(e.message || 'Sesi tidak dapat dihapus');
  }
}

async function bukaSesi(id){
  let r;
  try{
    const res = await api('/api/races/' + encodeURIComponent(id));
    r = res.race;
  }catch(e){ return gagal(e); }
  $('sesiTitle').innerHTML = esc(r.name)
    + ' <span class="event-status completed" style="margin-left:8px;vertical-align:middle">Final</span>';
  $('sesiPdf').style.display='';
  const durasi = r.end_decoder_ts != null && r.start_decoder_ts != null ? Math.max(0,r.end_decoder_ts-r.start_decoder_ts) : 0;
  $('sesiSub').textContent = `${r.track_name || '—'} · ${fmtTgl(r.started_at)} · durasi ${fmtClock(durasi)}`
    + ` · ${r.drivers.length} pembalap · ${r.drivers.reduce((s,d) => s + d.laps.length, 0)} lap`
    + ` · ${r.sync === 'terkirim' ? 'tersinkron' : 'menunggu sinkronisasi'}`
    + ' · hasil final';
  reportRaceId = id;
  const ds=r.drivers, count=Math.max(0,...ds.map(d=>d.laps.length));
  $('sesiBody').innerHTML = `<div class="final-note"><b>Hasil final &amp; terkunci</b>
    History bersifat baca-saja. Lap tidak bisa dikoreksi di sini.</div>
    <p class="note">Acuan GO decoder: ${r.start_decoder_ts ?? 'tidak tersedia (arsip lama)'} ms · ${esc(r.finish_reason || '')}. Data lokal.</p>
    <h3>Results</h3><div class="report-table"><table><thead><tr><th>Pos</th><th>Chg</th><th>Driver</th><th>Gap ∑</th><th>Gap Δ</th><th>Laps</th><th>Total</th><th>Best lap</th><th>Top3 avg</th><th>Top5 avg</th><th>Top3 consecutive</th><th>Top5 consecutive</th><th>P80 avg</th><th>Consistency</th><th>Top speed</th></tr></thead><tbody>`
    + ds.map((d,i)=>`<tr>${resultCells(d,i)}</tr>`).join('')+'</tbody></table></div>'
    + '<h3 style="margin-top:24px">Lap times</h3><div class="report-table"><table><thead><tr><th>Lap</th>'
    + ds.map(d=>`<th>${esc(d.nick||d.name)}</th>`).join('')+'</tr></thead><tbody>'
    + Array.from({length:count},(_,i)=>`<tr><td>${i+1}</td>${ds.map(d=>`<td class="num" style="color:${d.laps[i]===d.best_ms?'#c43e2e':'inherit'}">${fmtLap(d.laps[i])}</td>`).join('')}</tr>`).join('')+'</tbody></table></div>'
    + reportCharts(ds,r.cfg||{})
    + '<p class="note">P80 avg: rata-rata 80% lap tercepat (dibulatkan ke atas). Consistency: 100 × (1 − σ/rata-rata). Passing pertama membuka clock; statistik dihitung dari lap penuh.</p>'
    + '<h3>Detail pembalap</h3>'+ds.map(d=>`<details class="side-card"><summary>${esc(d.nick||d.name)}</summary><p>Top speed: ${speed(d.top_speed_kmh)} · Average speed: ${speed(d.average_speed_kmh)}</p><p class="note">Dari passing duration dan jarak antarkabel ${r.loop_width_m ?? '—'} m.</p></details>`).join('');
  $('modalSesi').hidden = false;
  setOverlayTarget($('sesiOverlayAction'),'race',id,'');
}
function clearSesiOverlayTarget(){
  setOverlayTarget($('sesiOverlayAction'),'race','','');
}
$('sesiClose').onclick = () => { $('modalSesi').hidden = true; clearSesiOverlayTarget(); };
$('histFilter').onchange = renderHistory;

/* ============================================================================
   SIMPAN RACE -> HISTORY
   ========================================================================== */
function nomorSesiBaru(){
  return (sesi && sesi.cfg ? sesi.cfg.nama : 'Quick Race') + ' #' + (historyCache.length + 1);
}
function bukaSave(){
  const kal = (sesi && sesi.klasemen) || [];
  const totalLap = kal.reduce((s,p) => s + p.n_lap, 0);
  const running = ['live','paused'].includes(sesi && sesi.status);
  $('saveName').value = nomorSesiBaru();
  $('saveSub').textContent = running
    ? 'Race masih berjalan. Menyimpan sekarang akan menghentikan sesi dan mengunci hasil.'
    : 'Sesi sudah dihentikan. Menyimpan sekarang akan mengunci hasil.';
  $('saveTrack').textContent = (trackAktif() || {}).name || '—';
  $('saveTrack').title = (trackAktif() || {}).name || '';
  $('saveSum').textContent = kal.length + ' pembalap · ' + totalLap + ' lap';
  $('saveTop3').innerHTML = kal.slice(0,3).map((p,i) =>
    `${i+1}. <b>${esc(p.nick || p.name)}</b> — ${p.n_lap} lap`
    + (p.best_ms ? ' · best ' + fmtLap(p.best_ms) : '')).join('<br>')
    || 'Belum ada lap tercatat.';
  const open=unresolvedWarnings();
  $('saveWarning').hidden=!open.length;
  $('saveWarning').innerHTML=open.length
    ? `<b>${open.length} lap belum ditinjau.</b> Tinjau dulu, atau tetap simpan dan kunci hasil.
       <button type="button" class="btn sm" id="saveReview">Tinjau sekarang</button>`
    : '';
  $('saveOk').textContent=open.length?'Tetap simpan':'Simpan & kunci';
  if(open.length){
    $('saveReview').onclick=()=>{
      $('modalSave').hidden=true;
      openLapModal(open[0].uid);
    };
  }
  $('modalSave').hidden = false;
}
$('saveCancel').onclick = () => { $('modalSave').hidden = true; };
$('saveDrop').onclick = async () => {
  if(!(await uiConfirm('Buang sesi ini? Lap yang tercatat akan hilang.',{title:'Buang sesi?',okLabel:'Buang sesi',danger:true}))) return;
  $('modalSave').hidden = true;
  try{
    const r = await api('/api/race/discard');
    sesi = r.race;
  }catch(e){ return gagal(e); }
  pulihkanPeserta();
  renderAll();
  toast('Sesi dibuang. Tekan Reset untuk race berikutnya.');
};
$('saveOk').onclick = async () => {
  const kal = (sesi && sesi.klasemen) || [];
  if(!kal.reduce((s,p) => s + p.n_lap, 0)
     && !(await uiConfirm('Belum ada lap tercatat. Tetap simpan sesi kosong dan kunci hasil?', {
       title:'Simpan sesi kosong?', okLabel:'Simpan & kunci'
     }))) return;
  try{
    const r = await api('/api/race/save', { nama: $('saveName').value.trim() });
    toast('Tersimpan & terkunci: ' + r.tersimpan.nama);
  }catch(e){ return gagal(e); }
  $('modalSave').hidden = true;
  await segarkanSesi();
  renderAll();
  await renderHistory();
  toast('Sesi tersimpan & terkunci. Tekan Reset untuk race berikutnya.');
};

/* ============================================================================
   KOREKSI LAP + KUNCI DRIVER
   ========================================================================== */
let lapModalUid=null;
let lapModalMode='live';
let lapModalStageId=null;
let lapFocus=null;
function median(values){
  const a=(values||[]).filter(v=>Number.isFinite(Number(v))).map(Number).sort((x,y)=>x-y);
  if(!a.length)return null;
  const m=Math.floor(a.length/2);
  return a.length%2?a[m]:(a[m-1]+a[m])/2;
}
function lapModalContext(){
  if(lapModalMode==='saved'){
    const event=DATA.eventCurrent;
    const stage=(event?.stages||[]).find(item =>
      String(item.id)===String(lapModalStageId));
    return {
      mode:'saved', event, stage,
      drivers:DATA.eventLapBoard[lapModalStageId]||[],
      warnings:DATA.eventLapWarnings[lapModalStageId]||[],
      can:!!DATA.eventLapCanCorrect[lapModalStageId],
      undo:!!DATA.eventLapCanUndo[lapModalStageId],
      reason:DATA.eventLapReason[lapModalStageId]||'',
      empty: stage ? 'Sesi ini belum memiliki lap tersimpan.'
                   : 'Sesi tidak ditemukan.'
    };
  }
  const can=!!(sesi&&sesi.can_correct);
  return {
    mode:'live', event:DATA.activeEvent||null, stage:null,
    drivers:(sesi&&sesi.klasemen)||[],
    warnings:(sesi&&sesi.warnings)||[],
    can,
    undo:!!(sesi&&(sesi.corrections||[]).length),
    reason:can?'':(sesi?.saved_id?'Hasil sudah disimpan & terkunci.'
      :sesi?.discarded?'Sesi sudah dibuang.'
      :'Koreksi lap belum tersedia.'),
    empty:'Belum ada driver pada sesi ini.'
  };
}
function openLapModal(uid){
  if(!sesi)return;
  if(!sesi.can_correct){
    toast(lapModalContext().reason||'Koreksi lap belum tersedia.');
    return;
  }
  lapModalMode='live';
  lapModalStageId=null;
  lapFocus=null;
  const kal=(sesi&&sesi.klasemen)||[];
  const firstWarning=((sesi&&sesi.warnings)||[]).find(w=>!w.reviewed);
  lapModalUid=uid||(firstWarning&&firstWarning.uid)||(state.selectedUid||'')||(kal[0]&&kal[0].uid)||null;
  renderLapModal();
  $('modalLap').hidden=false;
}
function applyEventLapBoard(stageId, data){
  if(Array.isArray(data?.laps)) DATA.eventStageLaps[stageId]=data.laps;
  if(Array.isArray(data?.board)) DATA.eventLapBoard[stageId]=data.board;
  if(Array.isArray(data?.warnings)) DATA.eventLapWarnings[stageId]=data.warnings;
  DATA.eventLapCanCorrect[stageId]=!!data?.can_correct;
  DATA.eventLapCanUndo[stageId]=!!data?.can_undo;
  DATA.eventLapReason[stageId]=data?.reason||'';
  DATA.eventTimingRenderKey='';
}
async function loadEventLapBoard(stage){
  const event=DATA.eventCurrent;
  if(!event||!stage)return null;
  const data=await api('/api/event/stage-laps?event_id='
    + encodeURIComponent(event.id) + '&stage_id=' + encodeURIComponent(stage.id));
  applyEventLapBoard(stage.id, data);
  return data;
}
function openSavedLapModal(stage, uid){
  if(!stage)return;
  lapModalMode='saved';
  lapModalStageId=stage.id;
  lapFocus=null;
  const board=DATA.eventLapBoard[stage.id]||[];
  const firstWarning=(DATA.eventLapWarnings[stage.id]||[]).find(w=>!w.reviewed);
  lapModalUid=uid||(firstWarning&&firstWarning.uid)||(board[0]&&board[0].uid)||null;
  renderLapModal();
  $('modalLap').hidden=false;
}
async function openEventLapModal(stage){
  if(!stage||DATA.eventBusy)return;
  const event=DATA.eventCurrent;
  const live=DATA.activeEvent?.event_id===event?.id
    && String(DATA.activeEvent.stage_id)===String(stage.id);
  const stored=['saved','locked','published'].includes(String(stage.status));
  if(!stored){
    if(live){ openLapModal(); return; }
    toast('Koreksi lap tersedia saat sesi berjalan atau setelah hasil disimpan');
    return;
  }
  if(!DATA.eventLapBoard[stage.id]){
    try{ await loadEventLapBoard(stage); }
    catch(e){ return gagal(e); }
  }
  openSavedLapModal(stage);
}
function eventSesiStageDriverRows(event, stage){
  const board = DATA.eventLapBoard[stage.id] || [];
  if(board.length) return board.map(row => ({
    id:String(row.uid),
    label:row.nick || row.name || String(row.uid)
  }));
  return (stage.entry_ids || []).map(id => ({
    id:String(id),
    label:eventEntryName(event, id)
  }));
}
function eventLapNumber(value, fallback){
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.trunc(number) : fallback;
}
function eventLapPositiveMs(value){
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.round(number) : null;
}
function eventLapFlag(value, fallback){
  if(value === undefined || value === null) return !!fallback;
  if(typeof value === 'string')
    return !['0', 'false', 'no', ''].includes(value.trim().toLowerCase());
  return !!value;
}
function eventLapPaceStats(laps, row){
  const real = [];
  (laps || []).forEach((lap, index) => {
    if(!lap || !lap.valid || lap.synthetic) return;
    const ms = eventLapPositiveMs(lap.lap_ms);
    if(ms == null) return;
    real.push({no:eventLapNumber(lap.lap_no, index + 1), ms});
  });
  real.sort((a, b) => a.no - b.no || a.ms - b.ms);
  const ordered = real.map(item => item.ms).sort((a, b) => a - b);
  const mean = items => items.length
    ? Math.round(items.reduce((sum, value) => sum + value, 0) / items.length) : null;
  const consecutive = size => {
    let best = null, window = [], previous = null;
    real.forEach(item => {
      if(previous != null && item.no !== previous + 1) window = [];
      window.push(item.ms);
      if(window.length > size) window.shift();
      if(window.length === size){
        const average = window.reduce((sum, value) => sum + value, 0) / size;
        if(best == null || average < best) best = average;
      }
      previous = item.no;
    });
    return best == null ? null : Math.round(best);
  };
  const stored = key => eventLapPositiveMs(row?.[key]);
  return {
    best_ms: stored('best_ms') ?? (ordered.length ? ordered[0] : null),
    total_ms: stored('total_ms') ?? (ordered.length
      ? ordered.reduce((sum, value) => sum + value, 0) : null),
    top3_ms: stored('top3_ms') ?? (ordered.length >= 3 ? mean(ordered.slice(0, 3)) : null),
    top5_ms: stored('top5_ms') ?? (ordered.length >= 5 ? mean(ordered.slice(0, 5)) : null),
    consecutive_ms: stored('consecutive_ms') ?? consecutive(3),
    consecutive5_ms: stored('consecutive5_ms') ?? consecutive(5)
  };
}
function renderEventSesiLapsModal(stage, entryId){
  const event = DATA.eventCurrent;
  const board = DATA.eventLapBoard[stage.id] || [];
  const boardRow = board.find(item => String(item.uid) === String(entryId));
  const resultRow = ((eventTimingResult(stage) || {}).rows || []).find(item =>
    item && String(item.entry_id) === String(entryId)) || {};
  const row = boardRow ? {...resultRow, ...boardRow} : resultRow;
  const hasRow = !!(boardRow || resultRow.entry_id != null);
  const entry = eventEntry(event, entryId) || {};
  const name = row?.nick || row?.name || entry.nick || entry.name || String(entryId);
  const stored = (DATA.eventStageLaps[stage.id] || []).filter(lap =>
    String(lap.entry_id) === String(entryId));
  const meta = row?.lap_meta || [];
  const rawLaps = stored.length ? stored : (row?.laps || []).map((lap_ms, index) => ({
    entry_id: entryId, lap_no: index + 1, lap_ms,
    source: meta[index]?.source || 'decoder',
    valid: meta[index]?.valid !== false,
    reviewed: !!meta[index]?.reviewed
  }));
  const laps = rawLaps.map((lap, index) => {
    const m = meta[index] || {};
    const source = String(lap.source || m.source || 'decoder');
    const valid = eventLapFlag(lap.valid, m.valid !== false);
    const reviewed = eventLapFlag(lap.reviewed, !!m.reviewed);
    const lapMs = eventLapPositiveMs(lap.lap_ms) ?? 0;
    return {
      ...lap,
      lap_no: eventLapNumber(lap.lap_no, index + 1),
      lap_ms: lapMs,
      source,
      valid,
      reviewed,
      synthetic: !valid || source === 'estimated' || source === 'synthetic'
    };
  });
  const stats = eventLapPaceStats(laps, row);
  const count = eventLapNumber(row?.n_lap, null)
    ?? eventLapNumber(Array.isArray(row?.laps) ? row.laps.length : row?.laps, null)
    ?? laps.length;
  $('sesiLapsTitle').textContent = 'Lap tersimpan · ' + name;
  $('sesiLapsSub').textContent = [event?.name, stage.name].filter(Boolean).join(' · ');
  const bits = [`${laps.length} lap`];
  if(hasRow){
    if(row.n_lap != null) bits.push(`${row.n_lap} lap dihitung`);
    if(row.real_laps != null) bits.push(`${row.real_laps} lap nyata`);
    if(row.synthetic_laps) bits.push(`${row.synthetic_laps} estimasi`);
    if(stats.best_ms != null) bits.push(`Best ${fmtLap(stats.best_ms)}`);
  }
  $('sesiLapsSummary').innerHTML = `<b>${esc(name)}</b>`
    + (entry.transponder ? ` · TP ${esc(entry.transponder)}` : '')
    + `<small>${esc(bits.join(' · '))}</small>`;
  const status = String(row?.result_status || row?.status || 'FIN').toUpperCase();
  const classification = String(row?.classification || status).toUpperCase();
  const metaBits = [];
  if(hasRow){
    metaBits.push(`<span class="lap-pill st-${esc(status.toLowerCase())}">Status <b>${esc(status)}</b></span>`);
    metaBits.push(`<span class="lap-pill">Klasifikasi <b>${esc(classification)}</b></span>`);
    if(row.points !== undefined && row.points !== null && row.points !== '')
      metaBits.push(`<span class="lap-pill">Poin <b>${esc(row.points)}</b></span>`);
    if(row.scored_position != null)
      metaBits.push(`<span class="lap-pill">Posisi resmi <b>${esc(row.scored_position)}</b></span>`);
    if(row.dropped) metaBits.push('<span class="lap-pill">Drop <b>Ya</b></span>');
    if(row.best_round) metaBits.push('<span class="lap-pill">Best round <b>Ya</b></span>');
  }
  if($('sesiLapsMeta')) $('sesiLapsMeta').innerHTML = metaBits.join('');
  const averageMs = stats.total_ms && count > 0 ? Math.round(stats.total_ms / count) : null;
  const consistency = row?.consistency == null || !Number.isFinite(Number(row.consistency))
    ? null : Number(row.consistency).toFixed(1) + '%';
  const statItems = [
    ['Best', stats.best_ms == null ? '—' : fmtLap(stats.best_ms), 'best'],
    ['Total', stats.total_ms == null ? '—' : fmtLap(stats.total_ms), 'total'],
    ['Rata-rata', averageMs == null ? '—' : fmtLap(averageMs), 'average'],
    ['Top 3', stats.top3_ms == null ? '—' : fmtLap(stats.top3_ms), 'top3'],
    ['Top 5', stats.top5_ms == null ? '—' : fmtLap(stats.top5_ms), 'top5'],
    ['3 lap berurutan', stats.consecutive_ms == null ? '—' : fmtLap(stats.consecutive_ms), 'consecutive'],
    ['5 lap berurutan', stats.consecutive5_ms == null ? '—' : fmtLap(stats.consecutive5_ms), 'consecutive5'],
    ['Konsistensi', consistency == null ? '—' : consistency, 'consistency']
  ];
  if($('sesiLapsStats')) $('sesiLapsStats').innerHTML = statItems.map(item =>
    `<div class="lap-stat" data-lap-stat="${item[2]}"><span>${esc(item[0])}</span><b>${esc(item[1])}</b></div>`).join('');
  $('sesiLapsRows').innerHTML = laps.map(lap => {
    const ms = lap.lap_ms;
    const isBest = !lap.synthetic && stats.best_ms != null
      && ms > 0 && Math.round(ms) === Math.round(stats.best_ms);
    const delta = !lap.synthetic && stats.best_ms != null && ms > 0
      ? (isBest ? 'Best' : `+${((ms - stats.best_ms) / 1000).toFixed(3)}`)
      : '—';
    return `<tr${lap.synthetic ? ' class="est-row"' : ''}>
      <td>L${esc(lap.lap_no)}</td>
      <td class="num${isBest ? ' best' : ''}">${fmtLap(ms)}</td>
      <td class="num delta">${esc(delta)}</td>
      <td class="mono">${esc(lap.source)}</td>
      <td>${lap.valid ? 'Ya' : 'Tidak'}</td>
      <td>${lap.reviewed ? 'Sudah' : 'Belum'}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="6" class="empty">Belum ada lap tersimpan untuk driver ini.</td></tr>';
  $('sesiLapsNote').textContent = 'Hanya baca. Gunakan Koreksi lap di tab Timing untuk mengubah hasil tersimpan.';
}
async function openEventSesiDriverLaps(stageId, entryId){
  const event = DATA.eventCurrent;
  const stage = (event?.stages || []).find(item =>
    String(item.id) === String(stageId));
  if(!event || !stage || entryId == null) return;
  if(!['saved','locked','published'].includes(String(stage.status))){
    toast('Lap tersimpan tersedia setelah sesi disimpan');
    return;
  }
  if(!DATA.eventLapBoard[stage.id]){
    try{ await loadEventLapBoard(stage); }
    catch(e){ return gagal(e); }
  }
  renderEventSesiLapsModal(stage, String(entryId));
  $('modalSesiLaps').hidden = false;
}
function renderLapModal(){
  const ctx=lapModalContext();
  const select=$('lapDriver');
  const kal=ctx.drivers||[];
  const openWarnings=(ctx.warnings||[]).filter(w=>!w.reviewed);
  const state=$('lapState');
  if(state){
    if(!ctx.can){
      state.className='lap-state locked';
      state.innerHTML='<b>Koreksi ditutup</b>'+esc(ctx.reason||'Sesi ini tidak dapat dikoreksi.');
    }else if(ctx.mode==='saved'){
      state.className='lap-state';
      state.innerHTML='<b>Hasil tersimpan · masih bisa dikoreksi</b>'
        +'Koreksi dibuka sampai sesi berikutnya di kelas ini dimulai. '
        +'Finalisasi Event mengunci semua hasil.';
    }else if(ctx.event){
      state.className='lap-state';
      state.innerHTML='<b>Koreksi langsung</b>'
        +'Perubahan langsung memperbarui klasemen sesi Event. '
        +'Hasil Event belum final sampai Finalisasi Event.';
    }else{
      state.className='lap-state';
      state.innerHTML='<b>Koreksi sebelum disimpan</b>'
        +'Perubahan langsung memperbarui klasemen. '
        +'Menyimpan hasil mengunci sesi ini secara permanen.';
    }
  }
  const next=$('lapNext');
  if(next){
    next.textContent='Tinjau berikutnya'+(openWarnings.length?` (${openWarnings.length})`:'');
    next.disabled=!openWarnings.length;
  }
  const reset=$('lapReset');
  if(reset)
    reset.textContent=ctx.mode==='saved'?'Reset hasil driver (DNS)':'Reset start driver (DNS)';
  if(!kal.length){
    select.innerHTML='';select.dataset.signature='';
    $('lapSub').textContent=ctx.empty;
    $('lapPreview').textContent='';
    $('lapUndo').disabled=true;$('lapReset').disabled=true;$('lapReviewAll').disabled=true;
    $('lapRows').innerHTML='<tr><td colspan="5" class="empty">Belum ada lap.</td></tr>';
    return;
  }
  if(!lapModalUid||!kal.some(p=>p.uid===lapModalUid))
    lapModalUid=openWarnings[0]?.uid||kal[0].uid;
  const signature=ctx.mode+':'+(lapModalStageId||'')+'|'
    +kal.map(p=>`${p.uid}:${p.n_lap}:${p.result_status}`).join('|');
  if(select.dataset.signature!==signature){
    select.innerHTML=kal.map(p=>`<option value="${esc(p.uid)}">${esc(p.nick||p.name)} · ${p.n_lap} lap${p.classification==='NC'?' · NC':''}</option>`).join('');
    select.dataset.signature=signature;
  }
  select.value=lapModalUid;
  const p=kal.find(x=>x.uid===lapModalUid)||kal[0];
  const laps=p.laps||[],meta=p.lap_meta||[];
  const warnings=ctx.warnings.filter(w=>w.uid===p.uid);
  const byIndex=new Map(warnings.map(w=>[w.index,w]));
  const can=ctx.can;
  if(lapFocus==null){
    const warning=warnings.find(w=>!w.reviewed);
    lapFocus=warning?Number(warning.index):null;
  }
  if(lapFocus!=null&&(!Number.isInteger(Number(lapFocus))
      ||Number(lapFocus)<0||Number(lapFocus)>=laps.length))lapFocus=null;
  lapFocus=lapFocus==null?null:Number(lapFocus);
  const head=ctx.mode==='saved'
    ? [ctx.event?.name, ctx.stage?.name].filter(Boolean).join(' · ')
    : ctx.event
      ? [ctx.event.event_name, ctx.event.stage_name].filter(Boolean).join(' · ')
      : '';
  $('lapSub').textContent=(head?head+' · ':'')
    +`${p.nick||p.name} · ${p.n_lap} lap`
    +(p.synthetic_laps?` · ${p.synthetic_laps} estimasi`:'')
    +` · ${p.real_laps??p.n_lap} lap nyata untuk pace`
    +(!can&&ctx.reason?` · ${ctx.reason}`:'');
  let preview=`Best ${fmtLap(p.best_ms)} · Top3 ${fmtLap(p.top3_ms)} · Top5 ${fmtLap(p.top5_ms)}`
    +` · Top3 cons ${fmtLap(p.consecutive_ms)} · Top5 cons ${fmtLap(p.consecutive5_ms)}`;
  if(lapFocus!=null&&laps[lapFocus]!=null){
    const ms=laps[lapFocus];
    const others=laps.filter((v,j)=>j!==lapFocus&&(meta[j]||{}).source!=='estimated');
    const estimate=Math.max(1,Math.min(ms-1,Math.round(median(others)??ms/2)));
    preview+=`<small><b>Fokus L${lapFocus+1}</b> · ${fmtLap(ms)} · `
      +(ms>1?`Pecah → ${fmtLap(estimate)} estimasi + ${fmtLap(ms-estimate)} nyata`:'Pecah tidak tersedia')
      +(lapFocus<laps.length-1
        ?` · Gabung → ${fmtLap(ms)} ke L${lapFocus+2}`
        :' · Hapus → lap terakhir dihapus')
      +'</small>';
  }
  $('lapPreview').innerHTML=preview;
  $('lapUndo').disabled=!can||!ctx.undo;
  $('lapReset').disabled=!can;
  $('lapReviewAll').disabled=!can||!warnings.some(w=>!w.reviewed);
  const rows=laps.map((ms,i)=>{
    const m=meta[i]||{},w=byIndex.get(i);
    const synthetic=m.source==='estimated';
    const others=laps.filter((v,j)=>j!==i&&(meta[j]||{}).source!=='estimated');
    const estimate=Math.max(1,Math.min(ms-1,Math.round(median(others)??ms/2)));
    const plusPreview=ms>1
      ? `Pecah → ${fmtLap(estimate)} estimasi + ${fmtLap(ms-estimate)} nyata`
      : 'Pecah tidak tersedia';
    const minusPreview=i<laps.length-1
      ? `Gabung → ${fmtLap(ms)} ke L${i+2}`
      : 'Hapus → lap terakhir dihapus';
    const focused=i===lapFocus;
    return `<tr class="${synthetic?'est-row':''} ${w?'warn-row '+w.kind:''}${focused?' focus-row':''}" data-lap-index="${i}">
<td>L${i+1}</td><td class="num">${fmtLap(ms)}</td>
<td>${synthetic?'<span class="est-tag">estimasi</span>':m.merged_from?'<span class="est-tag merged">gabungan</span>':w?`<span class="lap-warn ${w.kind}">${w.kind==='long'?'terlalu panjang':'terlalu pendek'}</span>`:'nyata'}</td>
<td class="lap-preview-cell">${plusPreview}<br>${minusPreview}</td>
<td class="lap-actions"><button type="button" class="btn mini" data-lap-plus="${i}" ${can&&ms>1?'':'disabled'} title="Pecah lap ini menjadi estimasi dan sisa nyata">Pecah</button>
<button type="button" class="btn mini" data-lap-minus="${i}" ${can?'':'disabled'} title="${i<laps.length-1?'Gabungkan lap ini ke lap berikutnya':'Hapus lap terakhir'}">${i<laps.length-1?'Gabung':'Hapus'}</button>
${w&&!w.reviewed?`<button type="button" class="btn mini ok" data-lap-review="${esc(w.lap_id)}" ${can?'':'disabled'}>Lap benar</button>`:''}</td></tr>`;
  }).join('');
  $('lapRows').innerHTML=rows||'<tr><td colspan="5" class="empty">Belum ada lap untuk dikoreksi.</td></tr>';
  $('lapRows').querySelectorAll('[data-lap-plus]').forEach(b=>b.onclick=()=>lapAction('plus',{index:Number(b.dataset.lapPlus)}));
  $('lapRows').querySelectorAll('[data-lap-minus]').forEach(b=>b.onclick=()=>lapAction('minus',{index:Number(b.dataset.lapMinus)}));
  $('lapRows').querySelectorAll('[data-lap-review]').forEach(b=>b.onclick=()=>lapAction('review',{lap_id:b.dataset.lapReview}));
  const focusRow=$('lapRows').querySelector('tr.focus-row');
  if(focusRow&&typeof focusRow.scrollIntoView==='function')
    focusRow.scrollIntoView({block:'nearest'});
}
async function savedLapAction(action,payload){
  const event=DATA.eventCurrent;
  if(!event||!lapModalStageId||!lapModalUid)return;
  const driver=(DATA.eventLapBoard[lapModalStageId]||[])
    .find(p=>p.uid===lapModalUid);
  const lastLap=action==='minus'&&driver
    &&Number(payload.index)===(driver.laps||[]).length-1;
  try{
    const r=await api('/api/event/lap',{
      event_id:event.id,stage_id:lapModalStageId,action,
      entry_id:lapModalUid,...payload});
    DATA.eventCurrent=r.event||DATA.eventCurrent;
    DATA.eventStandings=r.standings||DATA.eventStandings;
    DATA.eventQualifying=r.qualifying||DATA.eventQualifying;
    applyEventLapBoard(lapModalStageId,r);
    if(action==='plus')lapFocus=Number(payload.index);
    else if(action==='minus')lapFocus=Math.max(0,Number(payload.index));
    else if(['reset','undo','review','review_all'].includes(action))lapFocus=null;
    toast(action==='review'?'Lap ditandai benar'
      :action==='review_all'?'Semua lap pada driver ini ditandai benar'
      :action==='undo'?'Koreksi dibatalkan'
      :action==='plus'?'Lap dipecah menjadi dua'
      :action==='minus'?(lastLap?'Lap terakhir dihapus':'Lap digabung ke lap berikutnya')
      :action==='reset'?'Driver direset (DNS)'
      :'Koreksi lap diterapkan');
    renderEventDetail();
    if(!(DATA.eventCurrent?.stages||[]).some(item =>
        String(item.id)===String(lapModalStageId))){
      $('modalLap').hidden=true;
      return;
    }
    renderLapModal();
  }catch(e){gagal(e);}
}
async function lapAction(action,payload){
  if(!lapModalUid)return;
  if(lapModalMode==='saved')return savedLapAction(action,payload);
  const ctx=lapModalContext();
  const driver=(ctx.drivers||[]).find(p=>p.uid===lapModalUid);
  const lastLap=action==='minus'&&driver
    &&Number(payload.index)===(driver.laps||[]).length-1;
  try{
    const r=await api('/api/race/lap',{action,uid:lapModalUid,...payload});
    sesi=reconcileRaceUi(r.race);
    if(action==='plus')lapFocus=Number(payload.index);
    else if(action==='minus')lapFocus=Math.max(0,Number(payload.index));
    else if(['reset','undo','review'].includes(action))lapFocus=null;
    renderAll();renderLapModal();
    toast(action==='review'?'Lap ditandai benar'
      :action==='undo'?'Koreksi dibatalkan'
      :action==='plus'?'Lap dipecah menjadi dua'
      :action==='minus'?(lastLap?'Lap terakhir dihapus':'Lap digabung ke lap berikutnya')
      :action==='reset'?'Driver direset (DNS)'
      :'Koreksi lap diterapkan');
    if(sesi.status==='done'&&raceFinishedNotice!==sesi.session_id)selesaiTampil();
  }catch(e){gagal(e);}
}
$('lapDriver').onchange=()=>{lapModalUid=$('lapDriver').value;lapFocus=null;renderLapModal();};
$('lapNext').onclick=()=>{
  const ctx=lapModalContext();
  const open=ctx.warnings.filter(w=>!w.reviewed);
  if(!open.length){toast('Semua lap sudah ditinjau');return;}
  const at=ctx.drivers.findIndex(p=>p.uid===lapModalUid);
  let target=open.find(w=>w.uid===lapModalUid
    &&(lapFocus==null||Number(w.index)>lapFocus));
  if(!target&&at>=0){
    for(let step=1;step<=ctx.drivers.length;step++){
      const p=ctx.drivers[(at+step)%ctx.drivers.length];
      target=open.find(w=>w.uid===p.uid);
      if(target)break;
    }
  }
  target=target||open.find(w=>w.uid===lapModalUid)||open[0];
  lapModalUid=target.uid;
  lapFocus=Number(target.index);
  renderLapModal();
};
$('lockHistory').onclick=()=>{show('history');};
$('lapClose').onclick=()=>{$('modalLap').hidden=true;};
$('sesiLapsClose').onclick=()=>{$('modalSesiLaps').hidden=true;};
$('lapUndo').onclick=()=>lapAction('undo',{});
$('lapReset').onclick=async()=>{
  if(!lapModalUid)return;
  const saved=lapModalMode==='saved';
  if(!(await uiConfirm(saved
    ? 'Reset hasil driver ini? Semua lap tersimpan dihapus dan driver menjadi DNS.'
    : 'Reset start driver ini? Semua lap dan baseline driver dihapus; driver menjadi DNS jika race dihentikan.',
    {title:saved ? 'Reset hasil driver?' : 'Reset start driver?',okLabel:'Reset driver',danger:true})))return;
  await lapAction('reset',{});
};
$('lapReviewAll').onclick=async()=>{
  if(lapModalMode==='saved'){ await lapAction('review_all',{}); return; }
  const warnings=((sesi&&sesi.warnings)||[]).filter(w=>w.uid===lapModalUid&&!w.reviewed);
  for(const w of warnings){
    try{sesi=(await api('/api/race/lap',{action:'review',uid:lapModalUid,lap_id:w.lap_id})).race;}
    catch(e){return gagal(e);}
  }
  renderAll();renderLapModal();toast('Semua lap pada driver ini ditandai benar');
};
$('warnOpen').onclick=()=>openLapModal(unresolvedWarnings()[0]?.uid);
$('dCorrect').onclick=()=>openLapModal(state.selectedUid);
$('dClose').onclick=tutupDetail;

/* ============================================================================
   HELP: penjelasan singkat di balik tombol ?, tampil saat hover/fokus/klik.
   ========================================================================== */
let helpStuck=null;
function helpButton(target){
  return target&&target.closest?target.closest('.help[data-help]'):null;
}
function placeHelp(btn){
  const tip=$('helpTip');
  if(!tip)return;
  tip.textContent=btn.dataset.help||'';
  tip.hidden=false;
  const rect=btn.getBoundingClientRect();
  const vw=window.innerWidth||1024,vh=window.innerHeight||768;
  const width=Math.min(280,vw-24);
  tip.style.maxWidth=width+'px';
  const tw=Math.min(width,tip.offsetWidth||width),th=tip.offsetHeight||60;
  const left=Math.min(Math.max(12,rect.left+rect.width/2-tw/2),vw-tw-12);
  let top=rect.bottom+8;
  if(top+th>vh-12)top=Math.max(12,rect.top-th-8);
  tip.style.left=left+'px';tip.style.top=top+'px';
}
function hideHelp(){
  const tip=$('helpTip');if(tip)tip.hidden=true;
  if(helpStuck){helpStuck.classList.remove('on');helpStuck=null;}
}
function toggleHelp(btn){
  const tip=$('helpTip');
  if(helpStuck===btn&&tip&&!tip.hidden){hideHelp();return;}
  if(helpStuck)helpStuck.classList.remove('on');
  helpStuck=btn;btn.classList.add('on');placeHelp(btn);
}
document.addEventListener('click',e=>{
  const btn=helpButton(e.target);
  if(btn){e.preventDefault();e.stopPropagation();toggleHelp(btn);return;}
  if(helpStuck)hideHelp();
});
document.addEventListener('mouseover',e=>{
  const btn=helpButton(e.target);
  if(btn&&!helpStuck)placeHelp(btn);
});
document.addEventListener('mouseout',e=>{
  const btn=helpButton(e.target);
  if(btn&&!helpStuck){const tip=$('helpTip');if(tip)tip.hidden=true;}
});
document.addEventListener('focusin',e=>{
  const btn=helpButton(e.target);
  if(btn&&!helpStuck)placeHelp(btn);
});
document.addEventListener('focusout',e=>{
  const btn=helpButton(e.target);
  if(btn&&!helpStuck){const tip=$('helpTip');if(tip)tip.hidden=true;}
});
document.addEventListener('keydown',e=>{
  if(confirmActive && $('modalConfirm') && !$('modalConfirm').hidden){handleConfirmKey(e);return;}
  if(e.key!=='Escape')return;
  if(state.selectedUid){tutupDetail();return;}
  if(helpStuck){hideHelp();return;}
  if($('modalSetting') && !$('modalSetting').hidden){tutupPreset();return;}
  if($('modalRegulations') && !$('modalRegulations').hidden){
    $('modalRegulations').hidden = true;
    return;
  }
  if($('modalStageEntries') && !$('modalStageEntries').hidden){
    closeStageEntriesModal();
    return;
  }
  if($('modalSesiLaps') && !$('modalSesiLaps').hidden){
    $('modalSesiLaps').hidden = true;
    return;
  }
  clearError();
});

/* ============================================================================
   AKSI TOMBOL QUICK RACE
   ========================================================================== */
$('btnPeserta').onclick = openPeserta;
$('btnReset').onclick = () => resetSesi(false);
$('btnStart').onclick = mulaiCountdown;
$('btnFinish').onclick = bukaFinish;
$('btnLapCorrect').onclick = () => openLapModal();
$('btnReview').onclick=bukaSave;
$('btnClearLog').onclick=async()=>{try{sesi=(await api('/api/race/log/clear',{})).race;renderLog();toast('Tampilan passing log dibersihkan');}catch(e){gagal(e);}};
$('finishCancel').onclick = () => { $('modalFinish').hidden = true; toast('Race dilanjutkan'); };
$('finishSave').onclick = finishAndSave;
$('finishDiscard').onclick = finishAndDiscard;

$('selTrack').onchange = async () => {
  const id = $('selTrack').value;
  if(sesi?.status!=='idle'){ $('selTrack').value = state.trackId; toast('Track tidak bisa diganti saat sesi berjalan'); return; }
  try{
    const r = await api('/api/race/track', { track_id:id });
    sesi = r.race;
    state.trackId = id;
  }catch(e){ return gagal(e); }
  renderTrackSelect(); renderAll();
  toast('Track: ' + ((trackAktif() || {}).name || '—'));
};

/* ============================================================================
   RENDER SEMUA
   ========================================================================== */
function renderAll(){
  renderTrackSelect();
  renderClassSelect();
  renderPresetSelect();
  renderChips(); renderWarnings();
  $('nPeserta').textContent = state.peserta.length;
  renderBoard(); renderDetail(); renderLog(); renderTombol();renderRaceStatus();
  renderEventLocked(); renderEventBadge(); renderChampionshipBadge();
  renderMember(); renderTrackPage();
  $('topClub').textContent = (DATA.club && DATA.club.name) || '—';
  const namaClub = (DATA.club && DATA.club.name) || 'Club';
  $('akunNick').textContent = namaClub;
  $('akunAv').textContent = namaClub.slice(0,2).toUpperCase();
  $('akunRole').textContent = (DATA.club && DATA.club.role ? DATA.club.role : 'leader')
    + ' · ' + ((DATA.club && DATA.club.name) || '—');
  if(sesi){
    const belum = (DATA.ringkasan && DATA.ringkasan.belum_terkirim) || 0;
    $('pilltxt').textContent = 'Offline — ' + belum + ' sesi menunggu sinkronisasi';
  }
  renderHistFilter();
  renderAccount();
  renderPractice();
}
function renderHistFilter(){
  const sel = $('histFilter');
  const lama = sel.value;
  const tracks=new Map(DATA.track.map(t=>[t.id,t.name]));
  historyCache.forEach(r=>{if(r.track_id&&!tracks.has(r.track_id))tracks.set(r.track_id,r.track_name||'Track arsip');});
  sel.innerHTML='<option value="semua">Semua track</option>'+[...tracks].map(([id,name])=>`<option value="${esc(id)}">${esc(name)}</option>`).join('');
  sel.value = lama && [...sel.options].some(o => o.value === lama) ? lama : 'semua';
}

async function muatUlangData(){
  const previousActive = DATA.activeEvent;
  const b = await api('/api/club/bootstrap');
  DATA.club = b.club || {};
  DATA.cloud = b.cloud || {};
  DATA.ringkasan = b.ringkasan || {};
  DATA.track = b.tracks || [];
  DATA.member = b.members || [];
  DATA.classes = b.classes || [];
  DATA.preset = b.presets || [];
  DATA.activeEvent = b.active_event || null;
  applyMasterLinks();
  sesi = reconcileRaceUi(b.race);
  if(!DATA.track.some(t => t.id === state.trackId)){
    state.trackId = sesi.track_id || (DATA.track[0] && DATA.track[0].id) || null;
  }
  if(!DATA.classes.some(c => String(c.id) === String(state.classId))){
    state.classId = (sesi?.cfg?.class_id
      && DATA.classes.some(c => String(c.id) === String(sesi.cfg.class_id)))
      ? sesi.cfg.class_id : ((DATA.classes[0] && DATA.classes[0].id) || null);
  }
  if(!DATA.preset.some(p => p.id === state.presetId)){
    state.presetId = (DATA.preset[0] && DATA.preset[0].id) || null;
  }
  pulihkanPeserta();
}

let clubRefreshBusy=false;
async function refreshClub(){
  if(clubRefreshBusy||modalOpen())return;
  clubRefreshBusy=true;
  try{await muatUlangData();renderAll();if($('view-history').style.display!=='none')await renderHistory();}
  catch(e){/* Keep the last complete local snapshot and retry. */}
  finally{clubRefreshBusy=false;}
}

window.YurLapsUI={api,toast,getRace:()=>sesi,getMembers:()=>DATA.member,refreshAccount:()=>refreshAccount(),
  confirm:uiConfirm,prompt:uiPrompt,modalOpen,refocus:refocusWindow};

/* ---------------------------------------------------------------------------
   Panel akun: OAuth website YurLaps + status sinkronisasi nyata.
   ------------------------------------------------------------------------- */
let accountData = { user_id:null, email:'', selected_club:null, clubs:[], online:false, syncing:false };
function cloudOnline(){return !!accountData.online && !(typeof navigator!=='undefined' && navigator.onLine===false);}
let accountBusy = false;
function accountName(){
  if(accountData.nickname||accountData.name)return accountData.nickname||accountData.name;
  if(accountData.email) return accountData.email.split('@')[0].replace(/^./,c=>c.toUpperCase());
  return 'Login';
}
function renderAccount(){
  const logged=!!accountData.user_id;
  const name=logged ? accountName() : 'Login';
  const club=(accountData.clubs||[]).find(c=>c.id===accountData.selected_club) || (DATA.club&&DATA.club.name ? {name:DATA.club.name}:null);
  $('akunNick').textContent=name; $('akunAv').textContent=logged ? name.slice(0,2).toUpperCase() : 'YL';
  $('akunRole').textContent=logged ? ((club&&club.name)||'Pilih club') : 'akun belum masuk';
  $('menuName').textContent=logged ? name : 'Belum login';
  $('menuEmail').textContent=logged ? (accountData.email || 'Akun YurLaps') : 'Masuk untuk sinkronisasi';
  $('menuAvatar').textContent=logged ? name.slice(0,2).toUpperCase() : 'YL';
  ['akunAv','menuAvatar'].forEach(id=>{
    const avatar=$(id);
    avatar.style.backgroundImage=logged&&/^https?:/.test(accountData.avatar_url||'')?'url("'+String(accountData.avatar_url).replace(/["\\\n\r]/g,'')+'")':'';
    avatar.style.backgroundSize='cover';avatar.style.backgroundPosition='center';
    if(avatar.style.backgroundImage)avatar.textContent='';
  });
  $('menuLogin').hidden=logged; $('clubSelectField').hidden=!logged; $('menuLogout').hidden=!logged;
  const choices=accountData.clubs||[];
  $('accountClub').innerHTML='<option value="">Pilih club</option>'+choices.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('');
  $('accountClub').value=accountData.selected_club||'';
  $('accountClub').disabled=!!sesi&&sesi.status!=='idle';$('menuLogout').disabled=!!sesi&&sesi.status!=='idle';
  $('accountClubHint').textContent=choices.length?'Member, track, dan hasil memakai club ini.':'Belum ada club yang dapat dikelola akun ini.';
  const syncError=$('accountSyncError');
  syncError.hidden=!logged || !accountData.error;
  syncError.textContent=accountData.error ? 'Sinkronisasi: '+accountData.error : '';
  $('menuSync').hidden=!logged;
  const online=cloudOnline();
  $('pill').classList.toggle('online',online); $('pill').classList.toggle('offline',!online);
  const pending = Number(accountData.pending_races||0) + Number(accountData.pending_practice||0) + Number(accountData.pending_tracks||0);
  let syncText = logged ? (!online?'Offline · data tersimpan lokal':accountData.syncing?'Sinkronisasi…':'Online · sinkronisasi otomatis') : 'Offline · login untuk sinkronisasi';
  if(logged && !accountData.syncing && pending) syncText += ` · ${pending} menunggu`;
  if(logged && accountData.error && !accountData.syncing) syncText += ' · periksa pesan';
  $('pilltxt').textContent=syncText;
  $('pill').title=accountData.error||'';
}
async function refreshAccount(){
  try{ const r=await api('/api/cloud/status'); accountData=r.cloud||{}; renderAccount(); }
  catch(e){ /* account status unavailable while local server starts */ }
}
window.addEventListener('online',()=>{
  renderAccount();
  // A browser online event should wake the durable cloud queue immediately;
  // waiting for the periodic worker tick made recovery look stuck.
  api('/api/cloud/sync',{}).catch(()=>{}).finally(()=>refreshAccount());
});
window.addEventListener('offline',renderAccount);
$('btnAkun').onclick=e=>{e.stopPropagation();if(!accountData.user_id){$('menuLogin').click();return;}const m=$('accountMenu');m.hidden=!m.hidden;renderAccount();};
$('menuLogin').onclick=async()=>{
  $('accountMenu').hidden=true;
  // CAPTCHA belongs to the website. Always hand off login to the default browser.
  try{
    const r=await api('/api/cloud/login',{});
    if(window.yurlapsShell?.openExternal) await window.yurlapsShell.openExternal(r.url);
    else window.open(r.url,'_blank','noopener,noreferrer');
    toast('Halaman login dibuka di browser. Kembali ke aplikasi setelah berhasil.');
  }catch(e){$('loginError').textContent=e.message; $('modalLogin').hidden=false;}
};
$('menuReload').onclick=()=>{
  $('accountMenu').hidden=true;
  // Reload only rebuilds this view. Timing, laps and the live session are
  // owned by the local engine and keep running.
  refocusWindow();
  window.location.reload();
};
$('menuSync').onclick=async()=>{
  try{
    await api('/api/cloud/sync',{});
    toast('Sinkronisasi dimulai');
    await refreshAccount();
  }catch(e){gagal(e);}
};
$('loginCancel').onclick=()=> $('modalLogin').hidden=true;
$('loginForm').onsubmit=async e=>{
  e.preventDefault();if(accountBusy)return;accountBusy=true;$('loginSubmit').disabled=true;$('loginError').textContent='';
  try{const r=await api('/api/cloud/password-login',{email:$('loginEmail').value.trim(),password:$('loginPassword').value});
    $('loginPassword').value='';accountData=r.cloud||{};await refreshAccount();await muatUlangData();renderAll();$('modalLogin').hidden=true;toast('Berhasil login');
  }catch(err){$('loginError').textContent=err.message;}finally{accountBusy=false;$('loginSubmit').disabled=false;}
};
$('accountClub').onchange=async()=>{
  const id=$('accountClub').value;if(!id)return;
  try{const r=await api('/api/cloud/select',{club_id:id});accountData=r.cloud||{};await muatUlangData();state.trackId=sesi.track_id;renderAll();await refreshPractice();toast('Club aktif diperbarui');}
  catch(e){$('accountClub').value=accountData.selected_club||'';gagal(e);}
};
$('menuLogout').onclick=async()=>{try{await api('/api/cloud/logout',{});accountData={};$('accountMenu').hidden=true;await muatUlangData();state.trackId=sesi.track_id;renderAll();await refreshPractice();toast('Kamu sudah logout');}catch(e){gagal(e);}};
document.addEventListener('click',e=>{const m=$('accountMenu');if(m&&!m.hasAttribute('hidden')&&!m.contains(e.target)&&e.target!==$('btnAkun'))m.setAttribute('hidden','');});

/* ============================================================================
   MULAI
   ========================================================================== */
window.addEventListener('unhandledrejection', ev => {
  console.error('YurLaps: janji gagal', ev.reason && ev.reason.stack || ev.reason);
});

function speed(v){return v == null ? '—' : Number(v).toFixed(2)+' km/h';}
function fmtGap(v){return !v?'—':v.laps!=null?`${v.laps>0?'+':''}${v.laps}L`:`${v.ms>=0?'+':''}${(v.ms/1000).toFixed(3)}`;}
function resultCells(p,i){
  const nc=p.classification==='NC';
  const tags=(nc?'<span class="outside">NC</span>':'')
    +(p.result_status&&p.result_status!=="FIN"?`<span class="outside">${esc(p.result_status)}</span>`:'');
  return `<td class="pos">${p.pos || i+1}</td><td>${p.change>0?'▲'+p.change:p.change<0?'▼'+Math.abs(p.change):'—'}</td>
<td class="nm">${esc(p.nick || p.name)} ${tags}<small>#${p.no || i+1} · TP ${p.transponder ?? '—'}</small></td>
<td class="num">${fmtGap(p.gap_leader)}</td><td class="num">${fmtGap(p.gap_previous)}</td><td class="num">${p.n_lap ?? (p.laps||[]).length}</td>
${['total_ms','best_ms','top3_ms','top5_ms','consecutive_ms','consecutive5_ms','p80_ms'].map(k=>`<td class="num">${fmtLap(p[k])}</td>`).join('')}
<td class="num">${p.consistency==null?'—':p.consistency.toFixed(1)+'%'}</td><td class="num">${speed(p.top_speed_kmh)}</td>`;}
const reportColors=['#e65a43','#4988db','#19a56a','#a769dc','#da8e20','#24a9b4','#c8508b','#7a9b2b','#65758d'];
function reportCharts(drivers,cfg){
 const legend=drivers.map((d,i)=>`<span style="color:${reportColors[i%reportColors.length]}">● ${esc(d.nick||d.name)}</span>`).join('');
 const gridPosition=cfg.start_mode==='grid'&&cfg.rank==='position';
 const raceTime=!gridPosition&&(!cfg.rank||cfg.rank==='result'||cfg.rank==='lapsTime');
 const all=drivers.map(d=>{const passings=(d.passings||[]).filter(p=>!p.origin&&p.lap_ms!=null);const origin=Number(d.result_origin_ts);return (d.laps||[]).map((_,i)=>{const elapsed=d.laps.slice(0,i+1).reduce((a,b)=>a+b,0);if(gridPosition)return passings[i]?.decoder_timecode??elapsed+Number(d.first_decoder_ts||0);return raceTime&&Number.isFinite(origin)?origin+elapsed:elapsed;});});
 const count=Math.max(1,...all.map(a=>a.length));
 function chart(title,type){
  const series=drivers.map(()=>[]); let ymax=type==='pos'?Math.max(1,drivers.length):1;
  for(let lap=0;lap<count;lap++){
   const order=all.map((a,i)=>({i,t:a[lap]})).filter(v=>v.t!=null).sort((a,b)=>a.t-b.t);
   order.forEach((v,pos)=>{const value=type==='pos'?pos+1:(v.t-order[0].t)/1000;series[v.i].push([lap+1,value]);ymax=Math.max(ymax,value);});
  }
  const y=v=>type==='pos'?40+(v-1)*240/Math.max(1,ymax-1):280-v/ymax*240;
  const grid=Array.from({length:6},(_,i)=>{let v=type==='pos'?1+(ymax-1)*i/5:ymax*i/5;return `<line x1="55" y1="${y(v)}" x2="950" y2="${y(v)}" stroke="#e0e5eb"/><text x="8" y="${y(v)+4}" font-size="11" fill="#64748b">${type==='pos'?'P':''}${v.toFixed(type==='pos'?0:1)}</text>`;}).join('');
  const x=v=>55+(v-1)*895/Math.max(1,count-1);
  const lines=series.map((points,i)=>`<polyline fill="none" stroke="${reportColors[i%reportColors.length]}" stroke-width="2" points="${points.map(p=>`${x(p[0])},${y(p[1])}`).join(' ')}"/>${points.map(p=>`<circle cx="${x(p[0])}" cy="${y(p[1])}" r="3" fill="${reportColors[i%reportColors.length]}"/>`).join('')}`).join('');
  const labels=Array.from({length:count},(_,i)=>i+1).filter(n=>n===1||n===count||n%Math.max(1,Math.ceil(count/12))===0).map(n=>`<text x="${x(n)}" y="305" font-size="11">${n}</text>`).join('');
  return `<section class="report-chart"><h3>${title}</h3><svg viewBox="0 0 980 325">${grid}${lines}${labels}<text x="470" y="322" font-size="11">Lap</text></svg><div class="report-legend">${legend}</div></section>`;
 }
 const pace=drivers.map(d=>(d.laps||[]).slice().sort((a,b)=>a-b));
 const values=pace.flat();const low=Math.min(...values,Infinity),high=Math.max(...values,0);
 let distribution='';
 if(values.length){
  const x=v=>160+(v-low)/Math.max(1,high-low)*760;
  distribution=pace.map((laps,i)=>{if(!laps.length)return '';const n=laps.length,median=(laps[Math.floor((n-1)/2)]+laps[Math.floor(n/2)])/2;
   const y=30+i*32;return `<text x="4" y="${y+4}" font-size="12">${esc(drivers[i].nick||drivers[i].name)}</text><line x1="${x(laps[0])}" y1="${y}" x2="${x(laps[n-1])}" y2="${y}" stroke="#eeb2ac" stroke-width="12"/><line x1="${x(laps[Math.floor((n-1)*.25)])}" y1="${y}" x2="${x(laps[Math.floor((n-1)*.75)])}" y2="${y}" stroke="#dc6357" stroke-width="12"/><line x1="${x(median)}" y1="${y-9}" x2="${x(median)}" y2="${y+9}" stroke="#182b40" stroke-width="2"/>`;}).join('');
  const y=pace.length*32+24;distribution+=Array.from({length:6},(_,i)=>{const v=low+(high-low)*i/5;return `<text x="${x(v)}" y="${y}" font-size="11">${(v/1000).toFixed(2)} s</text>`;}).join('');
 }
 return chart('Position progression','pos')+chart('Gap to leader · seconds','gap')+`<section class="report-chart"><h3>Lap time distribution · medians</h3><svg viewBox="0 0 980 ${Math.max(100,pace.length*32+50)}">${distribution||'<text x="20" y="40">Belum ada lap penuh</text>'}</svg><p class="note">Rentang min–max, kotak kuartil 25–75%, garis median.</p></section>`;
}
let reportRaceId=null;
$('sesiPdf').onclick=async()=>{
 if(!reportRaceId)return;
 try{const pending=whenAuth();if(pending)await pending;const r=await fetch(BASE+'/api/races/'+encodeURIComponent(reportRaceId)+'/pdf');if(!r.ok)throw Error('Ekspor PDF gagal');
 const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='YurLaps-race.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
 }catch(e){gagal(e);}
};

/* ============================================================================
   EVENT
   Event setup, participants, session cards, timing, and classification.
   Everything stays local; Quick Race and Practice never feed Event results.
   ========================================================================== */
const EVENT_STATUS_LABEL = {
  draft:'Draft', registration:'Pendaftaran', registration_closed:'Pendaftaran ditutup',
  scheduled:'Terjadwal', paused:'Dijeda', running:'Berjalan', completed:'Selesai'
};
const EVENT_STAGE_LABEL = {
  planned:'Belum siap', ready:'Siap', active:'Aktif', live:'Live',
  review:'Review', saved:'Tersimpan', locked:'Terkunci', published:'Publik',
  cancelled:'Dibatalkan'
};
const EVENT_ENTRY_LABEL = {
  registered:'Terdaftar', approved:'Disetujui', checked_in:'Hadir',
  withdrawn:'Mundur', rejected:'Ditolak'
};
const EVENT_ENTRY_INACTIVE = ['withdrawn', 'rejected'];
const EVENT_PHASE_KIND = {qualifying:'Kualifikasi', final:'Final'};
const EVENT_CLASSIFICATION_LABEL = {
  points_drop:'Poin + drop terburuk', best_result:'1 hasil terbaik'
};
function eventClassificationMode(phase){
  if(!phase || phase.kind !== 'qualifying') return 'points_drop';
  const mode = String(phase.classification?.mode || 'points_drop');
  return ['points_drop', 'best_result'].includes(mode)
    ? mode : 'points_drop';
}
function eventClassificationTimeMode(phase){
  return eventClassificationMode(phase) === 'best_result';
}
function eventClassificationDetail(phase){
  const mode = eventClassificationMode(phase);
  if(mode === 'best_result')
    return `${EVENT_CLASSIFICATION_LABEL.best_result} · Peringkat ${EVENT_RANK_LABEL[evRank(phase?.rank)] || EVENT_RANK_LABEL.result}`;
  return EVENT_CLASSIFICATION_LABEL.points_drop;
}
const EVENT_RANK_LABEL = {
  result:'Hasil (lap + total waktu)', best:'Lap tercepat',
  top3:'Rata-rata 3 lap terbaik', top5:'Rata-rata 5 lap terbaik',
  consecutive3:'3 lap berurutan tercepat', consecutive5:'5 lap berurutan tercepat'
};
const EVENT_RANK_HELP = {
  result:'Jumlah lap terbanyak menjadi urutan pertama, lalu total waktu race.',
  best:'Satu lap penuh tercepat. Lap pembuka dan lap estimasi tidak dihitung.',
  top3:'Rata-rata tiga lap penuh tercepat. Butuh minimal tiga lap nyata.',
  top5:'Rata-rata lima lap penuh tercepat. Butuh minimal lima lap nyata.',
  consecutive3:'Rata-rata tiga lap berurutan tercepat. Lap estimasi memutus rangkaian.',
  consecutive5:'Rata-rata lima lap berurutan tercepat. Lap estimasi memutus rangkaian.'
};
const EVENT_MIN_LAPS = {result:1, best:1, top3:3, top5:5, consecutive3:3, consecutive5:5};
const EVENT_TIEBREAK_LABEL = {
  points:'Poin ronde terbaik', second_points:'Poin ronde terbaik kedua',
  third_points:'Poin ronde terbaik ketiga',
  best_round_time:'Lap/waktu ronde terbaik',
  second_round_time:'Lap/waktu ronde terbaik kedua',
  best_finish:'Posisi finis terbaik', best_finish_time:'Lap/waktu finis terbaik',
  second_finish_time:'Lap/waktu finis terbaik kedua',
  wins:'Jumlah kemenangan', seed:'Urutan kualifikasi',
  best_lap:'Lap tercepat', second_best_lap:'Lap tercepat kedua',
  third_best_lap:'Lap tercepat ketiga'
};
const EVENT_TIEBREAK_OPTIONS = {
  qualifying:['points','second_points','third_points','best_round_time',
    'second_round_time','best_lap','second_best_lap','third_best_lap','seed'],
  final:['best_finish','best_finish_time','second_finish_time','wins','seed']
};
const EVENT_TIEBREAK_MIN_RESULTS = {
  points:1, second_points:2, third_points:3,
  best_round_time:1, second_round_time:2,
  best_finish:1, best_finish_time:1, second_finish_time:2,
  wins:1, seed:1, best_lap:1, second_best_lap:2, third_best_lap:3
};
function eventTiebreakPool(phase, includeDropped){
  const sessions = Math.max(1, Number(phase?.sessions) || 1);
  const mode = eventClassificationMode(phase);
  const useDropped = includeDropped == null
    ? !!phase?.seed?.include_dropped : !!includeDropped;
  if(mode === 'best_result' || useDropped) return sessions;
  const drop = Math.max(0, Math.min(sessions - 1,
    Number(phase?.drop?.worst) || 0));
  return Math.max(1, sessions - drop);
}
function eventTiebreakAvailable(phase, key, includeDropped){
  const kind = phase?.kind || 'qualifying';
  if(!(EVENT_TIEBREAK_OPTIONS[kind] || []).includes(key)) return false;
  return (EVENT_TIEBREAK_MIN_RESULTS[key] || 1)
    <= eventTiebreakPool(phase, includeDropped);
}
function eventEffectiveTiebreak(phase, includeDropped){
  const rows = Array.isArray(phase?.seed?.tiebreak) ? phase.seed.tiebreak : [];
  const filtered = rows.filter(key => eventTiebreakAvailable(phase, key, includeDropped));
  return [...new Set(filtered)];
}

function eventUid(prefix){
  const id = (window.crypto && window.crypto.randomUUID)
    ? window.crypto.randomUUID()
    : Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  return prefix ? prefix + '-' + id : id;
}
function cloneEvent(value){ return JSON.parse(JSON.stringify(value == null ? null : value)); }
function eventFinal(event){
  return !!(event && (event.published_at
    || String(event.results_state || '') === 'final'));
}
function eventLocked(event){
  return !!(event && (eventFinal(event) || event.archived_at));
}
/* Final Events keep their results frozen but still allow safe metadata
   (name, date, flyer, Championship link).  Archived Events stay fully locked. */
function eventMetadataOnly(event){
  return !!(event && eventFinal(event) && !event.archived_at);
}
function eventLockedMessage(event){
  return event?.archived_at
    ? 'Event diarsipkan. Pulihkan dulu untuk mengubah.'
    : 'Event sudah final dan tidak dapat diubah.';
}
function eventStatusLabel(status){ return EVENT_STATUS_LABEL[status] || status || 'Draft'; }
function eventStageLabel(status){ return EVENT_STAGE_LABEL[status] || status || '—'; }
function eventEntryLabel(status){ return EVENT_ENTRY_LABEL[status] || status || '—'; }
function eventClassLabel(event, id){
  const item = (event?.classes || []).find(c => String(c.id) === String(id));
  if(item) return item.name;
  const catalog = (DATA.classes || []).find(c => String(c.id) === String(id));
  return catalog ? catalog.name : (id || 'Kelas');
}
function eventEntry(event, id){
  return (event?.entries || []).find(item => String(item.id) === String(id)) || null;
}
function eventEntryName(event, id){
  const item = eventEntry(event, id);
  return item ? (item.nick || item.name || item.id) : String(id || '—');
}
function eventActiveEntries(event){
  return (event?.entries || []).filter(item =>
    !EVENT_ENTRY_INACTIVE.includes(String(item.status || '')));
}
function eventPhaseById(event, id){
  return (event?.format?.phases || []).find(item =>
    String(item.id) === String(id)) || null;
}
function eventPhaseKindLabel(kind){ return EVENT_PHASE_KIND[kind] || kind || 'Fase'; }
function eventFormatSummary(format){
  return ((format && format.phases) || []).map(phase => {
    const kind = phase.kind === 'qualifying' ? 'Q'
      : phase.kind === 'final' ? 'F' : 'H';
    let text = kind + (Number(phase.sessions) || 1);
    if(phase.kind === 'final' && phase.bump_up?.enabled){
      text += '·bump' + (Number(phase.bump_up.count) || 1);
    } else if(phase.kind === 'final' && phase.groups?.count){
      text += '·' + phase.groups.count + 'g';
    }
    const mode = eventClassificationMode(phase);
    if(mode === 'best_result') text += '·1 terbaik ' + (EVENT_RANK_LABEL[evRank(phase.rank)] || EVENT_RANK_LABEL.result);
    else if(Number(phase.drop?.worst)) text += '·drop ' + Number(phase.drop.worst);
    return text;
  }).join(' → ');
}
function evBumpLayout(total, maxSize, bumpCount, count){
  total = Math.max(0, Number(total) || 0);
  maxSize = Math.max(1, Number(maxSize) || 1);
  bumpCount = Math.max(0, Number(bumpCount) || 0);
  if(!total) return [];
  if(bumpCount >= maxSize)
    throw new Error('Jumlah bump harus lebih kecil dari max driver per final');
  let tiers = count ? Number(count) : 0;
  if(!tiers){
    tiers = 1;
    while(tiers * maxSize - (tiers - 1) * bumpCount < total) tiers += 1;
  }
  const capacity = tiers * maxSize - (tiers - 1) * bumpCount;
  if(capacity < total)
    throw new Error(`Kapasitas ${tiers} final hanya ${capacity} driver; dibutuhkan ${total}`);
  if(tiers < 1 || tiers > 26)
    throw new Error('Jumlah final maksimal 26');
  if(tiers === 1)
    return [{label:'A', direct:total, grid:total}];
  const direct = maxSize - bumpCount;
  if(direct < 1)
    throw new Error('Jumlah bump menyisakan terlalu sedikit peserta langsung');
  const bottom = total - (tiers - 1) * direct;
  if(bottom > maxSize)
    throw new Error(`Final terbawah berisi ${bottom} driver, maksimum ${maxSize}`);
  const rows = [];
  for(let index = 0; index < tiers; index += 1){
    const directCount = index < tiers - 1 ? direct : bottom;
    rows.push({
      label:String.fromCharCode(65 + index),
      direct:directCount,
      grid:directCount + (index < tiers - 1 ? bumpCount : 0)
    });
  }
  return rows;
}
function evPhasePreview(phase, total){
  if(!total) return 'Belum ada peserta';
  const max = Math.max(1, Number(phase.groups?.max) || 1);
  if(phase.kind === 'final' && phase.bump_up?.enabled){
    try {
      const layout = evBumpLayout(total, max, phase.bump_up.count,
        phase.groups?.mode === 'manual' ? phase.groups.count : null);
      return layout.map(row => `${row.label} ${row.grid}`).join(' · ')
        + ` · bump ${Number(phase.bump_up.count) || 1}`;
    } catch(e) {
      return e.message;
    }
  }
  const count = phase.groups?.mode === 'manual'
    ? Math.max(1, Number(phase.groups?.count) || 1)
    : Math.max(1, Math.ceil(total / max));
  return `${count} grup × maks ${max}`;
}
function eventFormatPreview(event){
  const classes = event.classes || [];
  if(!classes.length)
    return '<div class="event-empty-soft">Tambahkan kelas untuk melihat perkiraan lapangan.</div>';
  const entries = eventActiveEntries(event);
  const phases = event.format?.phases || [];
  const rows = classes.map(klass => {
    const total = entries.filter(entry =>
      String(entry.class_id) === String(klass.id)).length;
    let sessions = 0;
    const phaseRows = phases.map(phase => {
      let count = 1;
      if(total){
        const max = Math.max(1, Number(phase.groups?.max) || 1);
        if(phase.kind === 'final' && phase.bump_up?.enabled){
          try {
            count = evBumpLayout(total, max, phase.bump_up.count,
              phase.groups?.mode === 'manual' ? phase.groups.count : null).length;
          } catch(e) { count = 1; }
        } else {
          count = phase.groups?.mode === 'manual'
            ? Math.max(1, Number(phase.groups?.count) || 1)
            : Math.max(1, Math.ceil(total / max));
        }
      } else {
        count = 0;
      }
      sessions += count * Math.max(1, Number(phase.sessions) || 1);
      return `<div class="ev-preview-row"><span>${esc(phase.name || eventPhaseKindLabel(phase.kind))}</span>
        <b>${esc(evPhasePreview(phase, total))}</b></div>`;
    }).join('');
    return `<div class="ev-preview-class">
      <div class="ev-preview-head"><b>${esc(klass.name || 'Kelas')}</b>
        <span>${total} peserta${sessions ? ' · ' + sessions + ' sesi' : ''}</span></div>
      ${phaseRows}
    </div>`;
  }).join('');
  return `<div class="ev-preview-grid">${rows}</div>`;
}
function eventTemplateCards(event){
  const locked = eventLocked(event) || (event.stages || []).length > 0
    || DATA.activeEvent?.event_id === event.id;
  const descriptions = {
    '3q3f':'3 ronde kualifikasi + 3 leg final. Pilihan aman untuk lomba club.',
    'ifmar':'Standar IFMAR: 3 kualifikasi + 3 final, drop hasil terburuk.',
    'bump-up':'3 kualifikasi + final bertingkat. Dua teratas naik ke final atas.'
  };
  return Object.entries(DATA.eventFormats || {}).map(([id, fmt]) => {
    const active = String(event.format?.id || '') === String(id);
    return `<button type="button" class="ev-template${active ? ' on' : ''}"
      data-ev-template="${esc(id)}" role="radio" aria-checked="${active}"
      ${locked ? 'disabled' : ''}>
      <b>${esc(fmt.name || id)}</b>
      <span>${esc(descriptions[id] || eventFormatSummary(fmt))}</span>
      <small>${esc(eventFormatSummary(fmt))}</small>
    </button>`;
  }).join('');
}
async function applyEventTemplate(templateId){
  const event = DATA.eventCurrent;
  const template = DATA.eventFormats?.[templateId];
  if(!event || !template) return;
  if(eventLocked(event) || (event.stages || []).length
      || DATA.activeEvent?.event_id === event.id){
    toast('Format terkunci karena jadwal sudah dibuat. Buat Event baru untuk format lain.');
    return;
  }
  if(String(event.format?.id || '') === String(templateId)) return;
  if(!(await uiConfirm(`Ganti format ke "${template.name}"?\nPengaturan fase saat ini akan diganti dengan template.`, {
    title:'Ganti format Event?', okLabel:'Ganti format', danger:true
  })))
    return;
  event.format = cloneEvent(template);
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
  toast('Format diganti ke ' + (template.name || templateId));
}
function setEventPath(root, path, value){
  const keys = String(path || '').split('.').filter(Boolean);
  let target = root;
  for(let i = 0; i < keys.length - 1; i += 1){
    const key = keys[i];
    if(target[key] == null) target[key] = /^\d+$/.test(keys[i + 1]) ? [] : {};
    target = target[key];
  }
  if(keys.length) target[keys[keys.length - 1]] = value;
}
function markEventDirty(){
  DATA.eventDirty = true;
  const state = $('eventSaveState');
  if(state){
    state.textContent = 'Perubahan belum disimpan';
    state.classList.add('dirty');
  }
}
function evHelp(text){
  return `<button type="button" class="help" data-help="${esc(text)}" aria-label="Penjelasan">?</button>`;
}
function evOptions(entries, selected){
  return (entries || []).map(([value, label]) =>
    `<option value="${esc(value)}"${String(value) === String(selected) ? ' selected' : ''}>${esc(label)}</option>`
  ).join('');
}
function evNumber(path, value, attrs){
  const a = attrs || {};
  return `<input type="number" data-evt="${esc(path)}" data-evt-type="int"
    value="${value == null ? '' : esc(value)}" min="${a.min ?? 0}" max="${a.max ?? 9999}"
    step="${a.step ?? 1}"${a.rerender ? ' data-evt-rerender="1"' : ''}
    ${a.disabled ? 'disabled' : ''}>`;
}
function evRank(value){
  const key = String(value || 'result');
  return EVENT_RANK_LABEL[key] ? key : 'result';
}
function eventClampPhase(phase){
  const sessions = Math.max(1, Math.min(20, Number(phase.sessions) || 1));
  phase.sessions = sessions;
  phase.drop = phase.drop || {};
  phase.classification = phase.classification || {};
  if(phase.kind === 'qualifying'){
    const rawMode = String(phase.classification.mode || 'points_drop');
    const legacy = {best_lap:'best', best_round:'result'};
    if(legacy[rawMode]){
      phase.rank = legacy[rawMode];
      phase.classification.mode = 'best_result';
    } else {
      phase.classification.mode = ['points_drop', 'best_result'].includes(rawMode)
        ? rawMode : 'points_drop';
    }
  } else {
    phase.classification.mode = 'points_drop';
  }
  if(phase.kind === 'final'){
    const bump = phase.bump_up || {};
    phase.bump_up = {
      enabled:!!bump.enabled,
      count:Math.max(1, Math.min(100, Number(bump.count) || 2)),
      grid:'rear'
    };
    if(phase.bump_up.enabled){
      // Bump-up finals are one leg per tier; the result feeds the final above.
      phase.sessions = 1;
      phase.drop.worst = 0;
    }
  }
  phase.drop.worst = Math.max(0, Math.min(phase.sessions - 1,
    Number(phase.drop.worst) || 0));
  phase.seed = phase.seed || {};
  phase.seed.include_dropped = phase.classification.mode === 'points_drop'
    && phase.drop.worst > 0 && !!phase.seed.include_dropped;
  if(!Array.isArray(phase.seed.tiebreak)) phase.seed.tiebreak = [];
  phase.seed.tiebreak = eventEffectiveTiebreak(phase);
  if(!phase.seed.tiebreak.length) phase.seed.tiebreak = ['seed'];
  if(phase.rank && !EVENT_RANK_LABEL[phase.rank]) phase.rank = 'result';
  if(phase.target !== 'laps' && phase.target !== 'time') phase.target = 'time';
  phase.value = Math.max(1, Number(phase.value) || (phase.target === 'time' ? 300 : 10));
  if(phase.target === 'laps' && phase.rank){
    const minimum = EVENT_MIN_LAPS[phase.rank] || 1;
    if(phase.value < minimum) phase.value = minimum;
  }
  phase.groups = phase.groups || {};
  const groups = phase.groups;
  groups.min = Math.max(1, Number(groups.min) || 1);
  groups.max = Math.max(groups.min, Number(groups.max) || groups.min);
  if(!['auto','manual'].includes(groups.mode)) groups.mode = 'auto';
  if(groups.mode === 'manual'){
    groups.count = Math.max(1, Math.min(26, Number(groups.count) || 1));
  } else {
    groups.count = null;
  }
  if(!['snake','block','random'].includes(groups.distribution))
    groups.distribution = phase.kind === 'final' ? 'block' : 'snake';
  if(!['fill','even'].includes(groups.sizing)) groups.sizing = 'fill';
  if(phase.kind === 'final'){
    groups.distribution = 'block';
    groups.sizing = 'fill';
    groups.reseed = 'none';
    phase.seed = phase.seed || {};
    phase.seed.mode = 'standings';
  }
  if(phase.kind === 'qualifying'){
    if(!['none','second','all'].includes(groups.reseed)) groups.reseed = 'none';
    if(!['round','group'].includes(groups.reseed_scope)) groups.reseed_scope = 'round';
    const allowed = groups.reseed_scope === 'group'
      ? ['rank','reverse','random'] : ['snake','block','random'];
    if(!allowed.includes(groups.reseed_format)) groups.reseed_format = allowed[0];
  }
  phase.points = phase.points || {};
  phase.points.winner = String(phase.points.winner ?? 0) === '1' ? 1 : 0;
  phase.points.basis = phase.kind === 'qualifying'
    ? (phase.points.basis === 'group' ? 'group' : 'round')
    : 'group';
  phase.points.table = (Array.isArray(phase.points.table) ? phase.points.table : [])
    .slice(0, 100)
    .map(value => {
      const number = Number(value);
      return Number.isFinite(number) && number >= 0 ? number : 0;
    });
  if(!['last','penalty'].includes(phase.points.dnq_mode)) phase.points.dnq_mode = 'last';
  if(phase.points.dnq_points != null && phase.points.dnq_points !== '')
    phase.points.dnq_points = Math.max(0, Number(phase.points.dnq_points) || 0);
  else phase.points.dnq_points = null;
}
function eventIfmarTable(winner, count){
  const table = [];
  for(let index = 0; index < count; index += 1)
    table.push(index === 0 ? Number(winner) || 0 : index + 1);
  return table;
}
function eventPointsMode(points){
  return Array.isArray(points?.table) && points.table.length
    ? 'custom'
    : (String(points?.winner ?? 0) === '1' ? 'ifmar1' : 'ifmar0');
}
function eventPointsDirection(points){
  const table = Array.isArray(points?.table) ? points.table.map(Number) : [];
  if(!table.length) return 'low';
  let rises = false, falls = false;
  for(let index = 1; index < table.length; index += 1){
    if(table[index] > table[index - 1]) rises = true;
    if(table[index] < table[index - 1]) falls = true;
  }
  if(rises && falls) return '';
  if(!rises && !falls) return '';
  return rises ? 'low' : 'high';
}
function eventPointsDirectionText(points){
  const direction = eventPointsDirection(points);
  if(direction === 'low') return 'Poin kecil menang, misalnya 10, 15, 20.';
  if(direction === 'high') return 'Poin besar menang, misalnya 100, 90, 80.';
  return 'Tabel harus berurutan naik atau turun. Tabel campuran atau semua sama ditolak.';
}
function eventPointsSummary(phase){
  const points = phase?.points || {};
  if(Array.isArray(points.table) && points.table.length)
    return 'Tabel kustom · ' + points.table.length + ' posisi · '
      + (eventPointsDirection(points) === 'high' ? 'poin besar menang' : 'poin kecil menang');
  return String(points.winner ?? 0) === '1' ? '1, 2, 3, …' : '0, 2, 3, …';
}

function eventAllStagesSaved(event){
  const stages=event?.stages||[];
  return stages.length>0
    && stages.every(stage => ['saved','locked','published']
      .includes(String(stage.status)));
}
function updateEventHeader(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const title = $('eventTitle');
  if(title) title.textContent = event.name || 'Event';
  const parts = [
    event.date || '',
    event.track?.name || 'Track belum dipilih',
    (event.classes || []).length + ' kelas',
    (event.stages || []).length + ' sesi',
    eventFormatSummary(event.format)
  ].filter(Boolean);
  const meta = $('eventMeta');
  if(meta) meta.textContent = parts.join(' · ');
  const status = eventFinal(event) ? 'completed' : (event.status || 'draft');
  const badge = $('eventStatus');
  if(badge){
    badge.textContent = (event.archived_at ? 'Diarsip · ' : '')
      + (eventFinal(event) ? 'Final' : eventStatusLabel(status));
    badge.className = 'event-status ' + status;
  }
  const stageCount = $('eventStageCount');
  if(stageCount) stageCount.textContent = (event.stages || []).length;
  const entryCount = $('eventEntryCount');
  if(entryCount) entryCount.textContent = eventActiveEntries(event).length;
  const results = DATA.eventResults || [];
  const back = $('eventBack');
  if(back){
    const toChampionship = !!DATA.eventBackChampionship;
    back.textContent = toChampionship ? '← Kembali ke Championship' : '←';
    back.classList.toggle('back-champ', toChampionship);
    back.title = toChampionship ? 'Kembali ke Championship' : 'Kembali ke daftar Event';
    back.setAttribute('aria-label', back.title);
  }
  const generate = $('eventGenerate');
  const archived = !!event.archived_at;
  if(generate){
    const active = DATA.activeEvent?.event_id === event.id;
    const blocked = eventLocked(event) || DATA.eventBusy || active || results.length > 0;
    generate.style.display = archived ? 'none' : '';
    generate.textContent = (event.stages || []).length ? 'Buat ulang jadwal' : 'Buat jadwal';
    generate.disabled = blocked;
    generate.title = results.length
      ? 'Reset hasil sesi terlebih dahulu sebelum membuat ulang jadwal'
      : active ? 'Selesaikan timing Event terlebih dahulu'
      : 'Pilih kelas lalu buat jadwal sesi';
  }
  const remove = $('eventDelete');
  if(remove){
    remove.textContent = archived ? 'Pulihkan Event' : 'Arsipkan Event';
    remove.className = archived ? 'btn' : 'btn danger';
    remove.disabled = DATA.eventBusy;
    remove.title = archived
      ? 'Tampilkan lagi Event ini di daftar dan website'
      : 'Sembunyikan Event dari daftar aktif dan website tanpa menghapus datanya';
  }
  const pause = $('eventPause');
  if(pause){
    const status = String(event.status || '');
    const canPause = !archived && !eventFinal(event)
      && status !== 'paused' && status !== 'completed'
      && (event.stages || []).length > 0;
    pause.hidden = !canPause;
    pause.disabled = DATA.eventBusy || !canPause;
    pause.title = 'Hentikan timing di antara sesi dan lepas decoder; progres sesi tersimpan untuk dilanjutkan';
  }
  const resume = $('eventResume');
  if(resume){
    const paused = !archived && !eventFinal(event)
      && String(event.status || '') === 'paused';
    resume.hidden = !paused;
    resume.disabled = DATA.eventBusy || !paused;
    resume.title = 'Lanjutkan Event yang dijeda dari sesi terakhir yang tersimpan';
  }
  const finalize = $('eventFinalize');
  if(finalize){
    const ready = eventAllStagesSaved(event) && !eventFinal(event) && !archived;
    finalize.style.display = ready ? '' : 'none';
    finalize.disabled = !ready || DATA.eventBusy;
    finalize.title = ready
      ? 'Kunci hasil untuk website dan tutup semua koreksi. Event final tidak dapat diubah lagi.'
      : 'Finalisasi tersedia setelah semua sesi tersimpan';
  }
}
function renderEventBadge(){
  const badge = $('eventBadge');
  if(!badge) return;
  const count = (DATA.events || []).length;
  badge.textContent = count;
  badge.classList.toggle('on', count > 0);
}
function renderEventTabs(){
  document.querySelectorAll('.event-tabs [data-etab]').forEach(button =>
    button.classList.toggle('on', button.dataset.etab === DATA.eventTab));
  ['setup','peserta','sesi','timing','klasemen'].forEach(tab => {
    const panel = $('eventTab-' + tab);
    if(panel) panel.hidden = tab !== DATA.eventTab;
  });
}
function renderEventTabContent(){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventTab === 'setup') return renderEventSetup();
  if(DATA.eventTab === 'peserta') return renderEventPeserta();
  if(DATA.eventTab === 'sesi') return renderEventSesi();
  if(DATA.eventTab === 'timing') return renderEventTiming();
  if(DATA.eventTab === 'klasemen') return renderEventStandings();
}
function renderEventDetail(){
  if(!DATA.eventCurrent) return;
  updateEventHeader();
  renderEventTabs();
  renderEventTabContent();
}
function eventCardMarkup(item, activeId, archived){
  const classes = (item.classes || []).map(c => c.name).filter(Boolean).join(', ');
  const active = !archived && String(item.id) === String(activeId);
  const status = eventFinal(item) ? 'completed' : (item.status || 'draft');
  const paused = !archived && !eventFinal(item) && status === 'paused';
  const canPause = !archived && !eventFinal(item) && !paused
    && status !== 'completed' && Number(item.stage_count || 0) > 0;
  return `<article class="event-card${active ? ' active' : ''}${archived ? ' archived' : ''}" data-event-open="${esc(item.id)}" role="button" tabindex="0">
    <div class="event-card-main">
      <div class="event-card-eyebrow">
        <span class="event-status ${esc(status)}">${esc(eventFinal(item) ? 'Final' : eventStatusLabel(status))}</span>
        ${archived ? '<span class="event-status completed">Diarsip</span>' : ''}
        <span class="note">${esc(item.date || '')}</span>
        ${active ? '<span class="event-status live">Sesi aktif</span>' : ''}
        ${item.championship_id ? '<span class="event-status completed">Championship</span>' : ''}
      </div>
      <h3>${esc(item.name || 'Event')}</h3>
      <div class="event-sub">${esc(item.track || 'Track belum dipilih')}${classes ? ' · ' + esc(classes) : ''}</div>
      <div class="event-format">${esc(item.format || 'Format belum diatur')}</div>
    </div>
    <div class="event-card-side">
      <div class="event-card-stats">
        <div><span>Peserta</span><b>${item.entry_count || 0}</b></div>
        <div><span>Sesi</span><b>${item.saved_stages || 0}/${item.stage_count || 0}</b></div>
      </div>
      <div class="event-card-actions">
        ${archived
          ? `<button class="btn sm" type="button" data-event-restore="${esc(item.id)}">Pulihkan</button>`
          : `${paused
              ? `<button class="btn sm" type="button" data-event-resume="${esc(item.id)}">Lanjutkan</button>`
              : (canPause
                ? `<button class="btn sm" type="button" data-event-pause="${esc(item.id)}">Jeda</button>`
                : '')}
            <button class="btn sm" type="button" data-event-archive="${esc(item.id)}">Arsipkan</button>`}
        <button class="btn sm" type="button">Buka</button>
      </div>
    </div>
  </article>`;
}
function bindEventCards(box){
  if(!box) return;
  const stop = handler => event => {
    event.stopPropagation();
    if(event.target.closest) {
      const btn = event.target.closest('button');
      if(btn && btn.disabled) return;
    }
    handler();
  };
  box.querySelectorAll('[data-event-restore]').forEach(node => {
    node.onclick = stop(() => restoreArchivedEvent(node.dataset.eventRestore).catch(gagal));
  });
  box.querySelectorAll('[data-event-archive]').forEach(node => {
    node.onclick = stop(() => archiveEventById(node.dataset.eventArchive).catch(gagal));
  });
  box.querySelectorAll('[data-event-pause]').forEach(node => {
    node.onclick = stop(() => pauseEventById(node.dataset.eventPause).catch(gagal));
  });
  box.querySelectorAll('[data-event-resume]').forEach(node => {
    node.onclick = stop(() => resumeEventById(node.dataset.eventResume).catch(gagal));
  });
  box.querySelectorAll('[data-event-open]').forEach(node => {
    node.onclick = event => {
      if(event.target.closest('[data-event-restore],[data-event-archive],[data-event-pause],[data-event-resume]')) return;
      openEvent(node.dataset.eventOpen).catch(gagal);
    };
    node.onkeydown = event => {
      if(event.target.closest('[data-event-restore],[data-event-archive],[data-event-pause],[data-event-resume]')) return;
      if(event.key === 'Enter' || event.key === ' '){
        event.preventDefault();
        openEvent(node.dataset.eventOpen).catch(gagal);
      }
    };
  });
}
function renderEventList(){
  const events = DATA.events || [];
  const archived = DATA.archivedEvents || [];
  const activeId = DATA.activeEvent?.event_id || '';
  const counts = {draft:0, registration:0, registration_closed:0, scheduled:0, paused:0, running:0, completed:0};
  events.forEach(item => {
    const status = eventFinal(item) ? 'completed' : item.status;
    if(counts[status] != null) counts[status] += 1;
  });
  const summary = $('eventListSummary');
  if(summary){
    summary.innerHTML =
      `<span class="chip"><b>${events.length}</b> Event</span>`
      + `<span class="chip"><b>${counts.registration}</b> pendaftaran</span>`
      + `<span class="chip"><b>${counts.scheduled}</b> terjadwal</span>`
      + `<span class="chip"><b>${counts.paused}</b> dijeda</span>`
      + `<span class="chip"><b>${counts.running}</b> berjalan</span>`
      + `<span class="chip"><b>${counts.completed}</b> selesai</span>`
      + (DATA.activeEvent ? `<span class="chip warn"><b>Live</b> ${esc(DATA.activeEvent.event_name || 'Event')}</span>` : '');
  }
  const box = $('eventList');
  if(box){
    box.innerHTML = events.length
      ? events.map(item => eventCardMarkup(item, activeId, false)).join('')
      : '<div class="event-empty-soft"><b style="display:block;color:var(--ink);margin-bottom:4px">Belum ada Event</b>'
        + 'Buat Event pertama, pilih track dan kelas, lalu susun format lomba. '
        + 'Hasil Quick Race dan Practice tidak masuk ke Event.</div>';
    bindEventCards(box);
  }
  const archiveWrap = $('eventArchiveWrap');
  if(archiveWrap) archiveWrap.hidden = !archived.length;
  const archiveCount = $('eventArchiveCount');
  if(archiveCount) archiveCount.textContent = archived.length;
  const archiveBox = $('eventArchivedList');
  if(archiveBox){
    archiveBox.innerHTML = archived.map(item =>
      eventCardMarkup(item, activeId, true)).join('');
    bindEventCards(archiveBox);
  }
}
async function muatEventList(){
  const data = await api('/api/event/list');
  DATA.events = data.events || [];
  DATA.archivedEvents = data.archived_events || [];
  renderEventList();
  renderEventBadge();
}
async function ensureEventFormats(){
  if(DATA.eventFormats && Object.keys(DATA.eventFormats).length) return;
  try {
    const data = await api('/api/event/formats');
    DATA.eventFormats = data.formats || {};
  } catch(e) {
    DATA.eventFormats = {};
  }
}
async function muatEventPage(){
  await ensureEventFormats();
  await ensureChampionshipOptions(true);
  await muatEventList();
  if(DATA.eventCurrent && $('eventDetailPane') && !$('eventDetailPane').hidden){
    if(DATA.eventDirty) renderEventDetail();
    else {
      try { await reloadCurrentEvent(true); } catch(e) { renderEventDetail(); }
    }
  }
}
/* Website registrations are merged by the cloud worker every ~10 seconds.
   Refresh the open Event and the list at the same cadence so a new entry
   appears without closing the Event.  Never refresh while the operator is
   editing, has a dialog open, or is timing a stage. */
async function refreshOpenEvent(){
  if(document.visibilityState === 'hidden') return;
  const view = $('view-event');
  if(!view || view.style.display === 'none') return;
  if(DATA.eventDirty || DATA.eventBusy) return;
  if(document.querySelector('.modal:not([hidden])')) return;
  const pane = $('eventDetailPane');
  if(pane && !pane.hidden){
    if(DATA.eventTab === 'timing') return;
    const active = document.activeElement;
    if(active && pane.contains(active)
        && /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName)) return;
  }
  try { await muatEventPage(); } catch(e) { /* keep the current view */ }
}
function defaultEventLocation(track){
  const source = (track && track.location) || {};
  return {
    country_code: String(source.country_code || track?.country_code
      || DATA.club?.country_code || 'ID').toUpperCase().slice(0, 2),
    province: source.province || track?.province || '',
    city: source.city || track?.city || '',
    address: source.address || track?.address || track?.addr || '',
    postal_code: source.postal_code || track?.postal_code || ''
  };
}
function prepareEventTrack(event){
  event.track = event.track || {};
  const track = (DATA.track || []).find(item =>
    String(item.id) === String(event.track.local_id));
  if(!track) return;
  if(!event.track.name) event.track.name = track.name || '';
  const source = defaultEventLocation(track);
  event.track.location = Object.assign(defaultEventLocation(null),
    event.track.location || {}, {
      country_code: event.track.location?.country_code || source.country_code,
      province: event.track.location?.province || source.province,
      city: event.track.location?.city || source.city,
      address: event.track.location?.address || source.address,
      postal_code: event.track.location?.postal_code || source.postal_code
    });
}
async function openEvent(eventId, options){
  const data = await api('/api/event?id=' + encodeURIComponent(eventId));
  await ensureChampionshipOptions(true);
  DATA.eventBackChampionship = options?.fromChampionship
    ? String(options.fromChampionship) : null;
  DATA.eventCurrent = data.event;
  DATA.eventResults = data.results || [];
  DATA.eventStandings = data.standings || [];
  DATA.eventQualifying = data.qualifying || [];
  clearEventLapCache();
  DATA.activeEvent = data.active_event || DATA.activeEvent || null;
  DATA.eventStageSelected = data.event_stage?.stage_id || null;
  DATA.eventDirty = false;
  DATA.eventTab = 'setup';
  DATA.eventClassFilter = null;
  DATA.eventStandingsView = {classId:null, qualifyingOpen:false, blocks:{}};
  DATA.eventTimingStage = data.active_event?.stage_id || null;
  DATA.eventCheckin = null;
  DATA.eventTimingRenderKey = '';
  prepareEventTrack(DATA.eventCurrent);
  $('eventListPane').hidden = true;
  $('eventDetailPane').hidden = false;
  renderEventDetail();
  window.scrollTo(0,0);
}
async function reloadCurrentEvent(keepTab){
  const id = DATA.eventCurrent?.id;
  if(!id) return;
  const tab = keepTab ? DATA.eventTab : 'setup';
  const data = await api('/api/event?id=' + encodeURIComponent(id));
  DATA.eventCurrent = data.event;
  DATA.eventResults = data.results || [];
  DATA.eventStandings = data.standings || [];
  DATA.eventQualifying = data.qualifying || [];
  DATA.activeEvent = data.active_event || null;
  DATA.eventStageSelected = data.event_stage?.stage_id || null;
  DATA.eventDirty = false;
  DATA.eventTab = tab;
  clearEventLapCache();
  if(DATA.eventTimingStage && !(DATA.eventCurrent.stages || []).some(stage =>
      String(stage.id) === String(DATA.eventTimingStage)))
    DATA.eventTimingStage = null;
  prepareEventTrack(DATA.eventCurrent);
  DATA.eventTimingRenderKey = '';
  renderEventDetail();
}
async function closeEventDetail(force){
  if(!force && DATA.eventDirty
      && !(await uiConfirm('Perubahan setup Event belum disimpan. Kembali ke daftar tanpa menyimpan?', {
        title:'Kembali tanpa menyimpan?', okLabel:'Kembali', danger:true
      }))) return;
  DATA.eventDirty = false;
  DATA.eventCurrent = null;
  DATA.eventResults = [];
  DATA.eventStandings = [];
  DATA.eventQualifying = [];
  clearEventLapCache();
  DATA.eventTimingStage = null;
  DATA.eventStageSelected = null;
  DATA.eventCheckin = null;
  DATA.eventClassFilter = null;
  DATA.eventStandingsView = {classId:null, qualifyingOpen:false, blocks:{}};
  const backTo = DATA.eventBackChampionship;
  DATA.eventBackChampionship = null;
  $('eventDetailPane').hidden = true;
  $('eventListPane').hidden = false;
  renderEventList();
  renderEventBadge();
  if(backTo && typeof openChampionship === 'function'){
    show('championship').then(() => openChampionship(backTo, {
      scroll: DATA.championshipReturnScroll
    })).catch(gagal);
  }
}
async function newEvent(){
  if(DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await ensureEventFormats();
    const template = DATA.eventFormats['3q3f']
      || DATA.eventFormats['ifmar']
      || Object.values(DATA.eventFormats || {})[0];
    if(!template){ toast('Format Event belum tersedia'); return; }
    const track = trackAktif();
    const klass = klassAktif();
    const draft = {
      schema_version:1,
      id:eventUid('event'),
      club_id:DATA.club?.club_id || null,
      name:'Event Baru',
      date:localDateISO(),
      status:'draft',
      track:{
        local_id:track?.id || null,
        remote_id:null,
        name:track?.name || '',
        location:defaultEventLocation(track)
      },
      championship_id:null,
      classes:klass ? [{id:klass.id, name:klass.name, checkin_sensor:true}] : [],
      entries:[],
      entry_conflicts:[],
      format:cloneEvent(template),
      stages:[],
      settings:{online_registration:false},
      standings:[],
      published_standings:[],
      published_stages:[],
      published_best_laps:[],
      published_at:null,
      registration_closed_at:null,
      revision:0
    };
    const saved = await api('/api/event/save', {event:draft});
    await muatEventList();
    await openEvent(saved.event.id);
    DATA.eventDirty = false;
    const input = $('eventNameInput');
    if(input){ input.focus(); input.select(); }
    toast('Event baru dibuat. Lengkapi setup lalu simpan.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}

function readFileBase64(file){
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '');
    reader.onerror = () => reject(new Error('Gagal membaca file'));
    reader.readAsDataURL(file);
  });
}

async function uploadEventFlyer(file){
  const event = DATA.eventCurrent;
  if(!file || !event) return;
  if(!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)){
    toast('Flyer harus JPG, PNG, atau WebP');
    return;
  }
  if(file.size > 5 * 1024 * 1024){
    toast('Ukuran flyer maksimal 5 MB');
    return;
  }
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const raw = await readFileBase64(file);
    const result = await api('/api/event/flyer', {
      event_id: event.id,
      content_type: file.type,
      data: raw,
    });
    event.flyer_url = result.url;
    markEventDirty();
    renderEventSetup();
    toast('Flyer diunggah. Simpan setup untuk menerapkan.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}

function eventPresetOptions(phase){
  const rows = DATA.preset || [];
  const known = rows.some(item => String(item.id) === String(phase.preset_id));
  let html = '<option value="">— Pilih preset —</option>';
  if(phase.preset_id && !known){
    html += `<option value="${esc(phase.preset_id)}" selected>${esc(phase.preset_name || phase.preset_id)} (snapshot)</option>`;
  }
  return html + rows.map(item =>
    `<option value="${esc(item.id)}"${String(item.id) === String(phase.preset_id) ? ' selected' : ''}>${esc(item.name || 'Preset')}</option>`
  ).join('');
}
function eventApplyPreset(index, presetId){
  const event = DATA.eventCurrent;
  const phase = event?.format?.phases?.[index];
  if(!phase) return;
  if(!presetId){
    phase.preset_id = null;
    phase.preset_name = '';
    markEventDirty();
    renderEventSetup();
    toast('Preset dilepas. Pilih preset untuk mengatur race.');
    return;
  }
  const preset = (DATA.preset || []).find(item => String(item.id) === String(presetId));
  if(!preset) return;
  const cfg = presetConfig(preset);
  Object.assign(phase, presetSnapshotFields(cfg));
  phase.preset_id = preset.id;
  phase.preset_name = preset.name || '';
  eventClampPhase(phase);
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
  toast('Preset ' + (preset.name || '') + ' dimuat ke ' + (phase.name || 'fase'));
}
function eventPhaseAutoGroups(event, phase){
  const max = Math.max(1, Number(phase.groups?.max) || 1);
  const rows = (event.classes || []).map(klass => {
    const count = eventActiveEntries(event).filter(entry =>
      String(entry.class_id) === String(klass.id)).length;
    return count ? `${klass.name}: ${count} peserta → ${Math.max(1, Math.ceil(count / max))} grup` : '';
  }).filter(Boolean);
  return rows.join(' · ');
}
function eventTiebreakOptions(phase, current){
  const kind = phase?.kind || 'qualifying';
  const options = EVENT_TIEBREAK_OPTIONS[kind] || EVENT_TIEBREAK_OPTIONS.qualifying;
  return options.map(key => {
    const ok = eventTiebreakAvailable(phase, key);
    return `<option value="${esc(key)}"${key === current ? ' selected' : ''}${ok ? '' : ' disabled'}>${esc(EVENT_TIEBREAK_LABEL[key] || key)}${ok ? '' : ' — butuh hasil lebih banyak'}</option>`;
  }).join('');
}
function eventTiebreakBuilder(phase, index, lock){
  const rows = phase.seed?.tiebreak || [];
  const items = rows.map((key, order) => `<div class="ev-tb-row">
    <span class="ev-tb-order">${order + 1}</span>
    <select data-evt="format.phases.${index}.seed.tiebreak.${order}" ${lock ? 'disabled' : ''}>${eventTiebreakOptions(phase, key)}</select>
    <button type="button" class="btn icon" data-ev-tb-up="${index}:${order}" title="Naikkan"${order === 0 ? ' disabled' : ''}>↑</button>
    <button type="button" class="btn icon" data-ev-tb-down="${index}:${order}" title="Turunkan"${order === rows.length - 1 ? ' disabled' : ''}>↓</button>
    <button type="button" class="btn icon danger" data-ev-tb-del="${index}:${order}" title="Hapus"${lock ? ' disabled' : ''}>×</button>
  </div>`).join('');
  const used = new Set(rows);
  const remaining = (EVENT_TIEBREAK_OPTIONS[phase.kind] || [])
    .filter(key => !used.has(key) && eventTiebreakAvailable(phase, key));
  const pointsMode = eventClassificationMode(phase) === 'points_drop';
  const dropWorst = Math.max(0, Number(phase.drop?.worst) || 0);
  const showDropToggle = pointsMode && dropWorst > 0;
  const includeDropped = showDropToggle && !!phase.seed?.include_dropped;
  const pool = eventTiebreakPool(phase);
  const poolNote = includeDropped
    ? `Bahan tie-breaker memakai semua ${pool} hasil, termasuk yang di-drop.`
    : (pointsMode && dropWorst > 0
      ? `Hanya ${pool} hasil terhitung yang dipakai; hasil yang di-drop tidak ikut.`
      : `Bahan tie-breaker memakai ${pool} hasil.`);
  const dropToggle = showDropToggle ? `
    <label class="ev-check ev-tb-include"><input type="checkbox"
      data-evt="format.phases.${index}.seed.include_dropped"
      data-evt-rerender="1"${includeDropped ? ' checked' : ''}${lock ? ' disabled' : ''}>
      Gunakan hasil yang di-drop untuk tie-breaker</label>` : '';
  return `<div class="ev-tb">${items || '<div class="note">Belum ada tie-breaker.</div>'}
    <button type="button" class="btn sm" data-ev-tb-add="${index}"${lock || !remaining.length ? ' disabled' : ''}>+ Tambah tie-breaker</button>
    ${dropToggle}
    <p class="note">Urutan dibaca dari atas. Kriteria pertama yang membedakan menentukan posisi. ${esc(poolNote)} Kriteria yang butuh lebih banyak hasil otomatis dinonaktifkan.</p>
  </div>`;
}

function renderEventSetup(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const lock = eventLocked(event);
  const archived = !!event.archived_at;
  const metaLock = archived;
  const metadataOnly = eventMetadataOnly(event);
  const track = event.track || {};
  const location = track.location || {};
  const locationText = [location.address, location.city, location.province,
    location.postal_code, location.country_code].filter(Boolean).join(' · ') || 'Lokasi mengikuti track terpilih.';
  const classes = event.classes || [];
  const phases = event.format?.phases || [];
  const warnings = [];
  if(archived) warnings.push(eventLockedMessage(event) + ' Seluruh setup dan peserta dikunci.');
  else if(metadataOnly) warnings.push('Event sudah final. Hasil dan pengaturan lomba terkunci; hanya nama, tanggal, Championship, dan flyer yang dapat diubah.');
  if(DATA.activeEvent?.event_id === event.id)
    warnings.push('Timing Event sedang berjalan. Setup tidak dapat disimpan sampai sesi selesai.');
  if(!track.local_id) warnings.push('Pilih track agar lokasi dan rekor Event benar.');
  if(!classes.length) warnings.push('Tambahkan minimal satu kelas dari katalog club.');
  if(!eventActiveEntries(event).length) warnings.push('Belum ada peserta. Tambahkan di tab Peserta.');
  if(!phases.length) warnings.push('Format Event tidak memiliki fase aktif.');
  const classRows = classes.map(klass => {
    const entries = eventActiveEntries(event).filter(entry =>
      String(entry.class_id) === String(klass.id)).length;
    const stages = (event.stages || []).filter(stage =>
      String(stage.class_id) === String(klass.id)).length;
    const used = entries > 0 || stages > 0;
    return `<div class="ev-class-row">
      <span class="ev-class-mark">${esc((klass.name || 'K').slice(0, 2).toUpperCase())}</span>
      <div class="ev-class-copy"><b>${esc(klass.name || 'Kelas')}</b>
        <small>${entries} peserta · ${stages} sesi</small></div>
      <button class="btn sm danger" type="button" data-ev-class-remove="${esc(klass.id)}"
        ${used || lock ? 'disabled' : ''} title="${used ? 'Kelas sudah dipakai peserta atau sesi' : 'Keluarkan kelas dari Event'}">Keluarkan</button>
    </div>`;
  }).join('');
  const availableClasses = (DATA.classes || []).filter(item =>
    !classes.some(klass => String(klass.id) === String(item.id)));
  const classPicker = `<div class="ev-inline">
    <select id="evClassPick" ${lock || !availableClasses.length ? 'disabled' : ''}>
      ${availableClasses.length
        ? availableClasses.map(item => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join('')
        : '<option value="">Semua kelas sudah masuk</option>'}
    </select>
    <button class="btn sm" type="button" data-ev-class-add ${lock || !availableClasses.length ? 'disabled' : ''}>+ Tambah kelas</button>
  </div>${availableClasses.length ? '' : '<p class="note">Semua kelas katalog sudah masuk Event.</p>'}`;
  const warningHtml = warnings.length
    ? `<div class="event-warning">${warnings.map(esc).join(' · ')}</div>` : '';
  const phaseHtml = phases.map((phase, index) =>
    renderEventPhase(event, phase, index, lock)).join('')
    || '<div class="event-warning bad">Format tidak memiliki fase aktif. Buat Event baru dari template.</div>';
  const champId = String(event.championship_id || '');
  const championships = DATA.championships || [];
  const champKnown = championships.some(item => String(item.id) === champId);
  const champOptions = championships.map(item =>
    `<option value="${esc(item.id)}"${String(item.id) === champId ? ' selected' : ''}>${esc(item.name || 'Championship')}</option>`).join('');
  $('eventTab-setup').innerHTML = `
    <div class="ev-setup">
      ${warningHtml}
      <div class="ev-main">
          <section class="ev-card">
            <div class="ev-card-head"><div><b>Informasi Event</b>
              <span>${metadataOnly ? 'Nama, tanggal, Championship, dan flyer masih dapat diubah. Track dan format terkunci.' : 'Nama, tanggal, dan track yang dipakai.'}</span></div></div>
            <div class="ev-form two">
              <label class="ev-field"><span>Nama Event ${evHelp('Nama ini tampil di daftar Event, sertifikat, dan hasil publik.')}</span>
                <input id="eventNameInput" data-evt="name" maxlength="120" value="${esc(event.name || '')}" ${metaLock ? 'disabled' : ''}></label>
              <label class="ev-field"><span>Tanggal ${evHelp('Tanggal perlombaan. Tidak mengubah urutan sesi.')}</span>
                <input type="date" data-evt="date" value="${esc(event.date || '')}" ${metaLock ? 'disabled' : ''}></label>
              <label class="ev-field span2"><span>Track ${evHelp('Track menentukan lokasi, minimum lap, dan rekor per kelas. Lokasi tidak diedit manual.')}</span>
                <select data-evt="track.local_id" data-evt-rerender="1" ${lock ? 'disabled' : ''}>
                  <option value="">— Pilih track —</option>
                  ${(DATA.track || []).map(item => `<option value="${esc(item.id)}"${String(item.id) === String(track.local_id) ? ' selected' : ''}>${esc(item.name)}</option>`).join('')}
                </select></label>
              <div class="ev-readonly span2"><span>Lokasi</span><b>${esc(locationText)}</b></div>
              <label class="ev-field span2"><span>Championship ${evHelp('Tautkan Event ke paling banyak satu Championship. Hanya Event final dan tidak diarsip yang dihitung ke klasemen Championship.')}</span>
                <div class="ev-inline">
                  <select data-evt="championship_id" data-evt-rerender="1" ${metaLock ? 'disabled' : ''}>
                    <option value="">— Tidak ditautkan —</option>
                    ${champId && !champKnown ? `<option value="${esc(champId)}" selected>${esc(champId)}</option>` : ''}
                    ${champOptions}
                  </select>
                  ${champId ? `<button class="btn sm" type="button" data-ev-open-championship="${esc(champId)}">Buka Championship</button>` : ''}
                </div>
                <small class="ev-hint">Satu Event paling banyak tertaut ke satu Championship. Kelola Championship di menu Championship.</small>
              </label>
              <div class="ev-field span2"><span>Flyer Event ${evHelp('Flyer portrait tampil di halaman publik Event. File diunggah ke website saat Event disinkronkan.')}</span>
                <div class="ev-flyer-row">
                  <div class="ev-flyer-preview">${event.flyer_url
                    ? `<img src="${esc(event.flyer_url)}" alt="Flyer Event">`
                    : 'Belum ada flyer'}</div>
                  <div class="ev-flyer-controls">
                    <input type="file" id="eventFlyerInput" accept="image/jpeg,image/png,image/webp" ${metaLock ? 'disabled' : ''}>
                    <small class="ev-hint">Portrait 3:4. JPG, PNG, atau WebP. Maksimal 5 MB.</small>
                    ${event.flyer_url && !metaLock ? '<button class="btn sm" type="button" data-ev-flyer-remove>Hapus flyer</button>' : ''}
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section class="ev-card">
            <div class="ev-card-head"><div><b>Kelas Event</b>
              <span>Kelas diambil dari katalog club; satu transponder boleh dipakai di beberapa kelas.</span></div>
              <span class="ev-pill">${classes.length} kelas</span></div>
            <div class="ev-class-list">${classRows || '<div class="event-empty-soft">Belum ada kelas di Event ini.</div>'}</div>
            <div class="ev-card-foot">${classPicker}</div>
          </section>

          <section class="ev-card ev-format-card">
            <div class="ev-card-head"><div><b>Format lomba</b>
              <span>Pilih template yang paling dekat, lalu sesuaikan tiap fase di bawah.</span></div>
              <span class="ev-pill">${esc(event.format?.name || 'Format')}</span></div>
            <div class="ev-template-grid" role="radiogroup" aria-label="Template format lomba">
              ${eventTemplateCards(event)}
            </div>
            <div class="ev-format-preview-wrap">
              <div class="ev-preview-title"><b>Perkiraan lapangan</b>
                <span>Dihitung langsung dari peserta aktif dan batas grup. Final bump-up memakai grid setelah bumper masuk.</span></div>
              ${eventFormatPreview(event)}
            </div>
            <div class="ev-card-foot ev-format-foot">
              <span class="note">${(event.stages || []).length
                ? 'Template terkunci karena jadwal sudah dibuat. Hapus jadwal lewat menu Sesi bila ingin mengganti format.'
                : 'Mengganti template akan mengganti seluruh pengaturan fase. Simpan setup setelah selesai.'}</span>
              <button class="btn sm" type="button" data-ev-regulations>Lihat regulasi lengkap</button>
            </div>
          </section>

          <div class="ev-phase-list">${phaseHtml}</div>
      </div>
      ${archived ? '' : `<div class="event-savebar">
        <span class="event-save-state" id="eventSaveState">${DATA.eventDirty ? 'Perubahan belum disimpan' : 'Semua perubahan tersimpan'}${DATA.eventDirty ? ' ' : ''}</span>
        <div class="right">
          <button class="btn" type="button" data-ev-revert ${DATA.eventDirty ? '' : 'disabled'}>Batalkan perubahan</button>
          <button class="btn primary" type="button" data-ev-save>${metadataOnly ? 'Simpan metadata' : 'Simpan setup'}</button>
        </div>
      </div>`}
    </div>`;
  if(DATA.eventDirty){
    const saveState = $('eventSaveState');
    if(saveState) saveState.classList.add('dirty');
  }
}
function eventPhasePresetRow(phase, index, lock){
  const name = phase.preset_name || '';
  const snapshot = name
    ? [phase.target === 'laps' ? (Number(phase.value) || 0) + ' lap'
        : fmtDurationSeconds(phase.value),
       EVENT_RANK_LABEL[evRank(phase.rank)] || '',
       phase.start_mode === 'staggered' ? 'Bergiliran' : 'Grid']
      .filter(Boolean).join(' · ')
    : 'Belum ada preset. Target, ranking, dan start mengikuti preset.';
  return `<div class="ev-preset-row">
    <label class="ev-field">
      <span>Preset balapan ${evHelp('Preset adalah katalog bersama club. Nilai target, ranking, start, dan finish disalin dari preset; ubah lewat tombol kelola.')}</span>
      <select data-ev-phase-preset="${index}" ${lock ? 'disabled' : ''}>${eventPresetOptions(phase)}</select>
    </label>
    <button class="btn sm" type="button" data-ev-preset-manage="${index}"
      ${lock ? 'disabled' : ''}>${phase.preset_id ? 'Kelola preset' : 'Buat preset'}</button>
  </div>
  <p class="ev-preset-note ${name ? '' : 'warn'}">${esc(snapshot)}</p>`;
}

function eventBumpControls(phase, index, lock){
  const enabled = !!phase.bump_up?.enabled;
  const count = Math.max(1, Number(phase.bump_up?.count) || 2);
  return `<div class="ev-bump-box${enabled ? ' on' : ''}">
    <label class="check-label"><input type="checkbox"
      data-evt="format.phases.${index}.bump_up.enabled" data-evt-rerender="1"
      ${enabled ? 'checked' : ''} ${lock ? 'disabled' : ''}>
      Final bertingkat (bump-up)</label>
    <p class="note">Final dijalankan dari tingkat terbawah ke A. Pemenang
      ${enabled ? count : 'N'} teratas naik ke final di atasnya dan start di
      belakang. DNS dan DNQ tidak naik.</p>
    ${enabled ? `<div class="ev-form two">
      <label class="ev-field"><span>Jumlah bump per final ${evHelp('Banyaknya driver dari final bawah yang naik ke final di atasnya. Harus lebih kecil dari max driver per final.')}</span>
        ${evNumber(`format.phases.${index}.bump_up.count`, count,
          {min:1,max:Math.max(1, Number(phase.groups?.max || 10) - 1),disabled:lock,rerender:true})}</label>
      <div class="ev-readonly"><span>Urutan lomba</span>
        <b>C → B → A, start bumper di belakang</b></div>
    </div>` : ''}
  </div>`;
}

function eventPhaseSeeding(event, phase, index, lock){
  const groups = phase.groups || {};
  const auto = eventPhaseAutoGroups(event, phase);
  const bump = phase.kind === 'final' && phase.bump_up?.enabled;
  return `
    <div class="ev-form three">
      <label class="ev-field"><span>Min driver per grup ${evHelp('Batas bawah isi grup. Grup yang lebih kecil dari angka ini tidak dapat dimulai.')}</span>
        ${evNumber(`format.phases.${index}.groups.min`, groups.min, {min:1,max:100,disabled:lock,rerender:true})}</label>
      <label class="ev-field"><span>Max driver per grup ${evHelp('Batas atas isi grup. Jumlah grup dihitung dari angka ini.')}</span>
        ${evNumber(`format.phases.${index}.groups.max`, groups.max, {min:1,max:100,disabled:lock,rerender:true})}</label>
      <label class="ev-field"><span>Mode grup ${evHelp('Otomatis menghitung jumlah grup dari jumlah peserta. Manual memakai jumlah grup yang dipilih.')}</span>
        <select data-evt="format.phases.${index}.groups.mode" data-evt-rerender="1" ${lock ? 'disabled' : ''}>
          ${evOptions([['auto','Otomatis'],['manual','Manual']], groups.mode || 'auto')}
        </select></label>
      ${groups.mode === 'manual'
        ? `<label class="ev-field"><span>Jumlah grup ${evHelp('Jumlah grup tetap untuk setiap ronde.')}</span>
            ${evNumber(`format.phases.${index}.groups.count`, groups.count, {min:1,max:26,disabled:lock,rerender:true})}</label>`
        : `<div class="ev-readonly"><span>Jumlah grup</span><b>${esc(auto || 'Mengikuti peserta')}</b></div>`}
      ${bump || phase.kind === 'final' ? '' : `<label class="ev-field"><span>Pembagian grup ${evHelp('Isi grup teratas dulu: grup A diisi sampai batas max dulu, sisanya ke grup berikutnya. Bagi rata: jumlah driver diseimbangkan antar grup.')}</span>
        <select data-evt="format.phases.${index}.groups.sizing" ${lock ? 'disabled' : ''}>
          ${evOptions([['fill','Isi grup teratas dulu'],['even','Bagi rata']], groups.sizing || 'fill')}
        </select></label>`}
    </div>
    ${phase.kind === 'qualifying' ? `
    <div class="ev-form three">
      <label class="ev-field"><span>Seeding awal ${evHelp('Urutan peserta ronde pertama. Tidak ada nilai awal, jadi hanya urutan pendaftaran atau acak.')}</span>
        <select data-evt="format.phases.${index}.seed.mode" ${lock ? 'disabled' : ''}>
          ${evOptions([['registration','Sesuai pendaftaran'],['random','Acak']], phase.seed?.mode || 'registration')}
        </select></label>
      <label class="ev-field"><span>Re-seed ${evHelp('Tidak ada: semua ronde memakai grup dan urutan awal. Hanya ronde kedua: Q2 disusun dari hasil Q1, Q3 menyalin Q2. Semua ronde: setiap ronde disusun dari hasil sebelumnya.')}</span>
        <select data-evt="format.phases.${index}.groups.reseed" data-evt-rerender="1" ${lock ? 'disabled' : ''}>
          ${evOptions([['none','Tidak ada'],['second','Hanya ronde kedua'],['all','Semua ronde']], groups.reseed || 'none')}
        </select></label>
      <label class="ev-field"><span>Seeding scope ${evHelp('Per ronde: peserta dibagi ulang ke grup. Di dalam grup: keanggotaan grup tetap, hanya urutan start yang diubah.')}</span>
        <select data-evt="format.phases.${index}.groups.reseed_scope" data-evt-rerender="1"
          ${lock || (groups.reseed || 'none') === 'none' ? 'disabled' : ''}>
          ${evOptions([['round','Per ronde'],['group','Di dalam grup']], groups.reseed_scope || 'round')}
        </select></label>
    </div>
    <div class="ev-form two">
      <label class="ev-field span2"><span>Format seeding ${evHelp((groups.reseed_scope === 'group')
        ? 'Peringkat: urutan dari hasil sebelumnya. Terbalik: pembalap tercepat start di belakang. Acak: urutan diacak.'
        : 'Snake: peserta disebar bergantian antar grup. Blok: dibagi berurutan. Acak: pembagian diacak.')}</span>
        <select data-evt="format.phases.${index}.groups.reseed_format"
          ${lock || (groups.reseed || 'none') === 'none' ? 'disabled' : ''}>
          ${(groups.reseed_scope === 'group'
            ? evOptions([['rank','Peringkat'],['reverse','Peringkat terbalik'],['random','Acak']], groups.reseed_format || 'rank')
            : evOptions([['snake','Snake'],['block','Blok'],['random','Acak']], groups.reseed_format || 'snake'))}
        </select></label>
    </div>` : `
    ${eventBumpControls(phase, index, lock)}
    <div class="ev-form two">
      <div class="ev-readonly"><span>Pembagian grup</span><b>${bump
        ? 'Final bertingkat otomatis'
        : 'Blok peringkat kualifikasi'}</b></div>
      <div class="ev-readonly"><span>Peserta final</span><b>${bump
        ? 'Finalis langsung + bumper dari final bawah'
        : 'Semua peserta · tanpa potong / re-seed'}</b></div>
    </div>`}`;
}

function eventPhaseScoring(phase, index, lock){
  const points = phase.points || {};
  const isQualifying = phase.kind === 'qualifying';
  const classification = eventClassificationMode(phase);
  const timeMode = isQualifying && classification !== 'points_drop';
  const mode = points.dnq_mode === 'penalty' ? 'penalty' : 'last';
  const tableMode = eventPointsMode(points);
  const table = Array.isArray(points.table) ? points.table : [];
  const basis = points.basis === 'group' ? 'group' : 'round';
  const preview = eventIfmarTable(points.winner, 10)
    .map((value, position) => 'P' + (position + 1) + '=' + value).join('  ');
  const classificationControl = isQualifying
    ? `<label class="ev-field"><span>Mode klasifikasi ${evHelp('Poin + drop terburuk: urutan dari total poin ronde yang dihitung. 1 hasil terbaik: urutan dari satu ronde terbaik per pembalap, memakai Peringkat dari preset fase. Poin dan drop tidak dipakai pada mode 1 hasil terbaik.')}</span>
        <select data-ev-classification-mode="${index}" ${lock ? 'disabled' : ''}>
          <option value="points_drop"${classification === 'points_drop' ? ' selected' : ''}>Poin + drop terburuk</option>
          <option value="best_result"${classification === 'best_result' ? ' selected' : ''}>1 hasil terbaik (ikut Peringkat preset)</option>
        </select></label>`
    : `<div class="ev-readonly"><span>Mode klasifikasi</span><b>Poin + drop terburuk</b></div>`;
  if(timeMode){
    const rankText = EVENT_RANK_LABEL[evRank(phase.rank)] || EVENT_RANK_LABEL.result;
    return `
      <div class="ev-form two">
        ${classificationControl}
        <div class="ev-readonly"><span>Dasar klasifikasi</span><b>1 hasil terbaik · ${esc(rankText)}</b></div>
      </div>
      <p class="note ev-classification-note">Mode 1 hasil terbaik memakai satu ronde terbaik per pembalap. Peringkat tiap ronde mengikuti preset fase: <b>${esc(rankText)}</b>. Poin ronde dan drop tidak dipakai; pengaturan poin di bawah tetap tersimpan untuk mode Poin + drop terburuk.</p>`;
  }
  const editor = tableMode === 'custom' ? `
    <div class="ev-points-editor">
      <div class="ev-points-grid">${table.map((value, row) => `
        <label><span>P${row + 1}</span>
          <input type="number" min="0" max="100000" step="any"
            data-evt="format.phases.${index}.points.table.${row}"
            data-evt-rerender="1" value="${esc(value)}" ${lock ? 'disabled' : ''}>
        </label>`).join('')}</div>
      <div class="ev-points-actions">
        <button class="btn xs" type="button" data-ev-points-add="${index}"
          ${lock || table.length >= 100 ? 'disabled' : ''}>+ 5 posisi</button>
        <button class="btn xs" type="button" data-ev-points-remove="${index}"
          ${lock || table.length <= 5 ? 'disabled' : ''}>− 5 posisi</button>
        <button class="btn xs" type="button" data-ev-points-reset="${index}"
          ${lock ? 'disabled' : ''}>Isi ulang IFMAR</button>
      </div>
      <p class="note">Posisi setelah P${table.length} memakai poin terakhir (${esc(table[table.length - 1] ?? 0)}). ${esc(eventPointsDirectionText(points))} Tabel maksimal 100 posisi.</p>
    </div>` : `<p class="ev-points-preview">${esc(preview)}</p>`;
  return `
    <div class="ev-form three">
      ${classificationControl}
      <label class="ev-field"><span>Tabel poin ${evHelp('IFMAR 0: 0, 2, 3, 4, … IFMAR 1: 1, 2, 3, 4, … Kustom: isi poin tiap posisi. Naik (10, 15, 20) berarti poin kecil menang; turun (100, 90, 80) berarti poin besar menang.')}</span>
        <select data-ev-points-mode="${index}" ${lock ? 'disabled' : ''}>
          ${evOptions([['ifmar0','IFMAR 0'],['ifmar1','IFMAR 1'],['custom','Kustom']], tableMode)}
        </select></label>
      ${isQualifying
        ? `<label class="ev-field"><span>Basis poin ${evHelp('Gabungan per ronde: semua grup dalam satu ronde disatukan lalu diberi poin. Per grup: setiap grup dinilai sendiri; juara tiap grup mendapat poin juara.')}</span>
            <select data-evt="format.phases.${index}.points.basis" data-evt-rerender="1" ${lock ? 'disabled' : ''}>
              ${evOptions([['round','Gabungan per ronde'],['group','Per grup']], basis)}
            </select></label>`
        : `<div class="ev-readonly"><span>Basis poin</span><b>Per grup — juara tiap grup mendapat poin juara</b></div>`}
      <label class="ev-field"><span>DNQ / DNS ${evHelp('Posisi terakhir: semua peserta yang gagal mendapat poin yang sama, yaitu poin posisi paling belakang. Poin penalti: semua mendapat angka tetap.')}</span>
        <select data-evt="format.phases.${index}.points.dnq_mode" data-evt-rerender="1" ${lock ? 'disabled' : ''}>
          ${evOptions([['last','Posisi terakhir'],['penalty','Poin penalti']], mode)}
        </select></label>
    </div>
    ${mode === 'penalty'
      ? `<div class="ev-form"><label class="ev-field"><span>Poin penalti ${evHelp('Angka yang diberikan ke semua DNQ/DNS. Kosongkan untuk memakai poin posisi paling belakang.')}</span>
          ${evNumber(`format.phases.${index}.points.dnq_points`, points.dnq_points, {min:0,max:100000,disabled:lock})}</label></div>`
      : ''}
    ${editor}`;
}

function renderEventPhase(event, phase, index, lock){
  const isFinal = phase.kind === 'final';
  const bump = isFinal && !!phase.bump_up?.enabled;
  const classification = eventClassificationMode(phase);
  const timeMode = phase.kind === 'qualifying' && classification !== 'points_drop';
  const modeLabel = EVENT_CLASSIFICATION_LABEL[classification] || classification;
  const rankText = EVENT_RANK_LABEL[evRank(phase.rank)] || EVENT_RANK_LABEL.result;
  const bestResultLabel = `${modeLabel} · ${rankText}`;
  const steps = isFinal
    ? ['Jumlah leg', 'Drop worst', 'Preset', bump ? 'Final bertingkat' : 'Pembagian grup', 'Scoring', 'Tie-breaker']
    : ['Jumlah ronde', 'Drop worst', 'Preset', 'Seeding', 'Scoring', 'Tie-breaker'];
  const label = number => `<span class="ev-step-no">${number}</span>`;
  return `<section class="ev-phase">
    <div class="ev-phase-head">
      <span class="ev-phase-kind ${isFinal ? 'final' : ''}">${isFinal ? 'F' : 'Q'}</span>
      <div><b>${esc(phase.name || eventPhaseKindLabel(phase.kind))}</b>
        <span>${bump
          ? 'Final bertingkat: jalankan dari bawah, bumper start di belakang'
          : isFinal ? 'Grid dan grup dari klasemen kualifikasi'
          : timeMode
            ? '1 hasil terbaik · ' + rankText
            : (phase.points?.basis === 'group'
                ? 'Tiap grup dinilai sendiri per ronde'
                : 'Semua grup digabung per ronde')}</span></div>
      <span class="ev-pill">${Number(phase.sessions) || 1} ${isFinal ? 'leg' : 'ronde'}${bump ? ' · bump ' + (Number(phase.bump_up?.count) || 1) : ''}${timeMode ? ' · ' + rankText : Number(phase.drop?.worst) ? ' · drop ' + Number(phase.drop.worst) : ''}</span>
    </div>
    <div class="ev-phase-body">
      <div class="ev-flow-grid">
        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(1)} ${steps[0]} ${evHelp(bump
            ? 'Final bump-up memakai 1 leg per tingkat. Hasil leg langsung menentukan siapa yang naik ke final di atasnya.'
            : isFinal
              ? 'Jumlah leg final. Setiap leg memakai grid dan grup yang sama dari kualifikasi.'
              : 'Jumlah ronde kualifikasi. Basis poin menentukan apakah semua grup digabung atau dinilai per grup.')}</div>
          <div class="ev-form two">
            <label class="ev-field"><span>${isFinal ? 'Leg final' : 'Ronde'}</span>
              ${evNumber(`format.phases.${index}.sessions`, phase.sessions, {min:1,max:20,disabled:lock,rerender:true})}</label>
            <div class="ev-readonly"><span>${timeMode ? 'Mode klasifikasi' : 'Poin per ronde'}</span>
              <b>${esc(timeMode ? bestResultLabel : eventPointsSummary(phase))}${!isFinal && !timeMode && phase.points?.basis === 'group' ? ' · per grup' : ''}</b></div>
          </div>
        </div>

        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(2)} Drop worst ${evHelp('Jumlah hasil terburuk yang dibuang. Nilai 0 sampai jumlah ' + (isFinal ? 'leg' : 'ronde') + ' dikurangi 1.')}</div>
          ${timeMode
            ? `<div class="ev-readonly"><span>Drop worst</span><b>Tidak dipakai dalam mode ${esc(modeLabel)}</b></div>
               <p class="note">Mode 1 hasil terbaik hanya memakai satu hasil terbaik; poin dan drop diabaikan.</p>`
            : `<div class="ev-form two">
            <label class="ev-field"><span>Drop worst</span>
              ${evNumber(`format.phases.${index}.drop.worst`, phase.drop?.worst || 0,
                {min:0,max:Math.max(0,Number(phase.sessions||1)-1),disabled:lock,rerender:true})}</label>
            <div class="ev-readonly"><span>Dihitung</span>
              <b>${Math.max(1, Number(phase.sessions||1) - (Number(phase.drop?.worst)||0))} hasil terbaik</b></div>
          </div>`}
        </div>

        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(3)} Preset</div>
          ${eventPhasePresetRow(phase, index, lock)}
        </div>

        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(4)} ${steps[3]} ${evHelp(bump
            ? 'Aktifkan final bertingkat untuk membagi finalis ke beberapa final. Pemenang tiap final naik ke final di atasnya; klasemen akhir tetap satu urutan.'
            : isFinal
              ? 'Finalis dibagi dari klasemen kualifikasi. Tidak ada re-seed atau potong peserta.'
              : 'Menentukan grup dan urutan peserta tiap ronde.')}</div>
          ${eventPhaseSeeding(event, phase, index, lock)}
        </div>

        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(5)} Scoring ${evHelp('Tabel poin menentukan nilai tiap posisi. IFMAR memakai juara 0 atau 1 lalu satu poin per posisi; Kustom memakai angka yang diisi sendiri. Hasil kualifikasi hanya dipakai untuk urutan, klasemen Event berasal dari final.')}</div>
          ${eventPhaseScoring(phase, index, lock)}
        </div>

        <div class="ev-flow-block">
          <div class="ev-flow-title">${label(6)} Tie-breaker ${evHelp('Urutan kriteria saat hasil sama. Kriteria pertama yang membedakan menentukan posisi. Opsi hasil drop memakai ronde yang sudah dibuang sebagai bahan tie-breaker, tanpa mengubah total resmi.')}</div>
          ${eventTiebreakBuilder(phase, index, lock)}
        </div>
      </div>
    </div>
  </section>`;
}

function eventClassIdFromName(event, name){
  const wanted = String(name || '').trim().toLowerCase();
  if(!wanted) return '';
  return (event.classes || []).find(item =>
    String(item.name || '').trim().toLowerCase() === wanted)?.id || '';
}
function eventMemberCars(member, event){
  if(!member) return [];
  const details = Array.isArray(member.transponder_details)
    ? member.transponder_details : [];
  return (member.transponder || []).map(String).filter(Boolean).map(transponder => {
    const detail = details.find(item =>
      String(item.transponder_id) === String(transponder)) || {};
    const className = String(detail.rc_class || member.kelas || '');
    const eventClassId = String(detail.class_id || '');
    const classId = (event?.classes || []).some(item =>
      String(item.id) === eventClassId)
      ? eventClassId
      : eventClassIdFromName(event, className);
    const brand = String(detail.rc_brand || member.mobil || '');
    const model = String(detail.rc_model || '');
    return {
      id:String(detail.id || transponder),
      transponder,
      class_id:classId,
      class_name:className || eventClassLabel(event, classId),
      brand,
      model,
      label:[brand, model, className, 'TP ' + transponder].filter(Boolean).join(' · ')
    };
  });
}
function eventEntryStatusPill(entry){
  const status = String(entry?.status || 'registered');
  const cls = status === 'checked_in' ? 'ok'
    : status === 'approved' ? 'ready'
    : status === 'withdrawn' ? 'muted'
    : status === 'rejected' ? 'bad' : '';
  return `<span class="ev-status ${cls}">${esc(eventEntryLabel(status))}</span>`;
}
function eventSensorWindow(item){
  if(!item) return '';
  const left = Math.max(0, Math.ceil((Number(item.until) || 0) - Date.now()/1000));
  const minutes = Math.floor(left / 60);
  const seconds = left % 60;
  return minutes ? minutes + ' mnt ' + seconds + ' dtk' : seconds + ' dtk';
}
function renderEventConflicts(event){
  const conflicts = event.entry_conflicts || [];
  if(!conflicts.length) return '';
  return `<div class="ev-conflicts">
    <div class="ev-conflicts-head"><b>Pendaftaran online bentrok</b>
      <span>${conflicts.length} pendaftar menunggu keputusan. Pilih data yang dipakai di kelas tersebut.</span></div>
    ${conflicts.map(item => `<div class="ev-conflict">
      <div class="ev-conflict-main"><b>${esc(item.nick || item.name || 'Pendaftar online')}</b>
        <span>${esc(item.name || '')} · TP ${esc(item.transponder || '—')} · ${esc(item.class_name || eventClassLabel(event, item.class_id))}</span>
        <small>${esc(item.reason || 'Transponder atau akun sudah dipakai peserta lokal.')}</small></div>
      <div class="ev-conflict-actions">
        <button class="btn sm" type="button" data-ev-conflict="keep" data-conflict-id="${esc(item.id)}">Pertahankan lokal</button>
        <button class="btn sm primary" type="button" data-ev-conflict="replace" data-conflict-id="${esc(item.id)}">Ganti data lokal</button>
      </div>
    </div>`).join('')}
  </div>`;
}
function renderEventPeserta(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const lock = eventLocked(event);
  const classes = event.classes || [];
  const entries = eventActiveEntries(event);
  const online = !!event.settings?.online_registration && !lock;
  const armed = DATA.eventCheckin;
  const armedClass = armed?.class_id || '';
  const armedLabel = armed
    ? `Sensor check-in ${armedClass ? eventClassLabel(event, armedClass) : 'semua kelas'} · ${eventSensorWindow(armed)}`
    : '';
  const classCards = classes.map(klass => {
    const rows = entries.filter(entry =>
      String(entry.class_id) === String(klass.id)).sort((a, b) => {
        const rank = status => ({checked_in:0, approved:1, registered:2}[status] ?? 3);
        return rank(a.status) - rank(b.status)
          || String(a.nick || a.name || '').localeCompare(String(b.nick || b.name || ''));
      });
    const present = rows.filter(entry => String(entry.status) === 'checked_in').length;
    const raceReady = rows.filter(entry => entry.race_checkin_at).length;
    const classArmed = armed && (!armedClass || String(armedClass) === String(klass.id));
    const body = rows.length ? `<div class="ev-table-wrap"><table class="ev-table">
      <thead><tr><th>Peserta</th><th>Transponder</th><th>Sumber</th><th>Status</th>
        <th>Check-in race</th><th class="r">Aksi</th></tr></thead>
      <tbody>${rows.map(entry => {
        const member = eventMemberCars(eventMemberForEntry(entry), event)
          .find(car => String(car.transponder) === String(entry.transponder));
        const pending = String(entry.source || '') === 'online'
          && String(entry.status || '') === 'registered';
        return `<tr>
          <td><div class="ev-driver"><b>${esc(entry.nick || entry.name || 'Peserta')}</b>
            <span>${esc(entry.name || '')}${member?.label ? ' · ' + esc(member.label) : ''}</span></div></td>
          <td><span class="ev-tp">${esc(entry.transponder || '—')}</span></td>
          <td><span class="ev-source">${esc(entry.source === 'online' ? 'Online' : entry.source === 'local_guest' ? 'Tamu' : 'Lokal')}</span></td>
          <td>${eventEntryStatusPill(entry)}</td>
          <td>${entry.race_checkin_at
            ? `<span class="ev-race-checkin on">${fmtTgl(entry.race_checkin_at)}</span>`
            : '<span class="ev-race-checkin">Belum</span>'}</td>
          <td class="r"><div class="ev-row-actions">
            ${pending ? `<button class="btn xs primary" type="button" data-ev-entry-action="approve" data-ev-entry-id="${esc(entry.id)}">Setujui</button>
              <button class="btn xs danger" type="button" data-ev-entry-action="reject" data-ev-entry-id="${esc(entry.id)}">Tolak</button>` : ''}
            ${String(entry.status) === 'checked_in'
              ? `<button class="btn xs" type="button" data-ev-entry-action="checkout" data-ev-entry-id="${esc(entry.id)}">Batal hadir</button>`
              : !pending && String(entry.status) !== 'rejected'
                ? `<button class="btn xs" type="button" data-ev-entry-action="checkin" data-ev-entry-id="${esc(entry.id)}">Hadir</button>` : ''}
            <button class="btn xs" type="button" data-ev-entry-edit="${esc(entry.id)}" ${lock ? 'disabled' : ''}>Edit</button>
            <button class="btn xs danger" type="button" data-ev-entry-delete="${esc(entry.id)}" ${lock ? 'disabled' : ''}>×</button>
          </div></td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>` : '<div class="event-empty-soft">Belum ada peserta di kelas ini.</div>';
    return `<section class="ev-card ev-class-card">
      <div class="ev-class-head">
        <div class="ev-class-title"><span class="ev-class-mark">${esc((klass.name || 'K').slice(0,2).toUpperCase())}</span>
          <div><b>${esc(klass.name || 'Kelas')}</b>
            <span>${rows.length} peserta · ${present} hadir · ${raceReady} check-in race</span></div></div>
        <div class="ev-class-tools">
          <label class="ev-switch"><input type="checkbox" data-ev-sensor="${esc(klass.id)}" ${klass.checkin_sensor === false ? '' : 'checked'} ${lock ? 'disabled' : ''}>
            <span>Sensor ${evHelp('Bila aktif, transponder peserta di kelas ini dapat menandai check-in race saat listening mode. Mode ini tidak mencatat lap dan bukan Practice.')}</span></label>
          ${classArmed
            ? `<button class="btn sm danger" type="button" data-ev-sensor-stop>Stop sensor · ${esc(eventSensorWindow(armed))}</button>`
            : `<button class="btn sm" type="button" data-ev-sensor-arm="${esc(klass.id)}" ${lock ? 'disabled' : ''}>Mulai check-in sensor</button>`}
          <button class="btn sm primary" type="button" data-ev-entry-add="${esc(klass.id)}" ${lock ? 'disabled' : ''}>+ Peserta</button>
        </div>
      </div>
      ${body}
    </section>`;
  }).join('');
  const pending = entries.filter(entry => String(entry.source) === 'online'
    && String(entry.status) === 'registered').length;
  const conflicts = (event.entry_conflicts || []).length;
  $('eventTab-peserta').innerHTML = `
    <div class="ev-peserta">
      <div class="ev-toolbar">
        <div><b>Peserta Event</b>
          <span>${entries.length} aktif · ${pending} menunggu approve · ${conflicts} bentrok</span></div>
        <div class="ev-toolbar-actions">
          <button class="btn sm ${online ? 'primary' : ''}" type="button" data-ev-registration="${online ? 'close' : 'open'}" ${lock ? 'disabled' : ''}>
            Pendaftaran online ${online ? 'ON' : 'OFF'}</button>
          <button class="btn sm" type="button" data-ev-checkin-all ${lock ? 'disabled' : ''}>Check-in semua</button>
          <button class="btn sm" type="button" data-ev-entry-add="" ${lock ? 'disabled' : ''}>+ Tambah peserta</button>
        </div>
      </div>
      ${armed ? `<div class="ev-sensor-banner"><span class="ev-sensor-dot"></span>
        <div><b>Listening check-in aktif</b><span>${esc(armedLabel)}. Kendaraan boleh lewat; sistem hanya menandai check-in race, tidak mencatat lap atau hasil.</span></div>
        <button class="btn sm danger" type="button" data-ev-sensor-stop>Stop</button></div>` : ''}
      ${renderEventConflicts(event)}
      ${classCards || '<div class="event-empty-soft"><b style="display:block;color:var(--ink);margin-bottom:4px">Belum ada kelas</b>Tambahkan kelas di tab Setup.</div>'}
      <p class="note">Pendaftaran online memerlukan akun dan transponder yang sudah diklaim. Peserta non-member dapat mendaftar, lalu pengurus menyetujui di sini.</p>
    </div>`;
}
function eventMemberForEntry(entry){
  if(!entry) return null;
  const direct = (DATA.member || []).find(item =>
    String(item.id) === String(entry.member_id));
  if(direct) return direct;
  const account = (DATA.member || []).find(item =>
    entry.account_id && String(item.account_id || item.id) === String(entry.account_id));
  if(account) return account;
  return (DATA.member || []).find(item =>
    (item.transponder || []).map(String).includes(String(entry.transponder))) || null;
}
async function refreshEventCheckin(force){
  const event = DATA.eventCurrent;
  if(!event) return;
  const needed = DATA.eventTab === 'peserta'
    || (DATA.eventTab === 'timing' && sesi?.status === 'idle');
  if(!needed && !force) return;
  try {
    const data = await api('/api/event/checkin/status');
    const before = JSON.stringify(DATA.eventCheckin || null);
    DATA.eventCheckin = data.checkin || null;
    if(before !== JSON.stringify(DATA.eventCheckin || null)){
      if(DATA.eventTab === 'peserta') renderEventPeserta();
      if(DATA.eventTab === 'timing') renderEventTiming(true);
    }
  } catch(e) {
    /* Listening status is optional; ignore transient decoder errors. */
  }
}
async function eventRegistrationAction(action){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/registration', {event_id:event.id, action});
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderEventDetail();
    toast(action === 'open'
      ? 'Pendaftaran online dibuka'
      : 'Pendaftaran online ditutup');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function eventEntryStatusAction(entryId, action){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await api('/api/event/entry-status', {event_id:event.id, entry_id:entryId, action});
    await reloadCurrentEvent(true);
    await muatEventList();
    toast(action === 'approve' ? 'Pendaftaran disetujui'
      : action === 'reject' ? 'Pendaftaran ditolak'
      : action === 'checkin' ? 'Peserta ditandai hadir'
      : 'Kehadiran dibatalkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function eventCheckinAll(){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/checkin', {event_id:event.id, all:true});
    DATA.eventCurrent = data.event;
    renderEventDetail();
    toast(data.skipped
      ? 'Peserta hadir ditandai · ' + data.skipped + ' pending/mundur dilewati'
      : 'Semua peserta aktif ditandai hadir');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function eventSensorToggle(classId, enabled){
  const event = DATA.eventCurrent;
  const klass = (event?.classes || []).find(item =>
    String(item.id) === String(classId));
  if(!klass) return;
  const before = klass.checkin_sensor !== false;
  klass.checkin_sensor = !!enabled;
  const saved = await saveEventDraft(true);
  if(!saved){
    klass.checkin_sensor = before;
    toast('Sensor check-in gagal disimpan');
    return;
  }
  renderEventPeserta();
  toast(enabled ? 'Sensor check-in kelas aktif' : 'Sensor check-in kelas dimatikan');
}
async function armEventCheckin(classId){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  const raw = await uiPrompt('Berapa menit listening check-in dibuka?', '10', {
    title:'Buka listening check-in', okLabel:'Buka check-in',
    label:'Durasi (menit)', hint:'Isi 1 sampai 240 menit.',
    inputType:'number', min:1, max:240,
    validate:value => {
      const n = Number(value);
      return Number.isFinite(n) && n >= 1 && n <= 240 ? '' : 'Isi durasi 1 sampai 240 menit.';
    }
  });
  if(raw == null) return;
  const minutes = Math.max(1, Math.min(240, Number(raw) || 10));
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/checkin/arm', {
      event_id:event.id, class_id:classId || '', minutes
    });
    DATA.eventCheckin = data.checkin || null;
    renderEventPeserta();
    toast('Listening check-in dibuka ' + minutes + ' menit');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function stopEventCheckin(){
  try {
    await api('/api/event/checkin/stop', {});
  } catch(e) {
    /* ignore */
  }
  DATA.eventCheckin = null;
  if(DATA.eventTab === 'peserta') renderEventPeserta();
  if(DATA.eventTab === 'timing') renderEventTiming(true);
  toast('Listening check-in dihentikan');
}
function renderEntryModalMember(){
  const event = DATA.eventCurrent;
  const mode = DATA.eventEntryMode === 'guest' ? 'guest' : 'member';
  const member = (DATA.member || []).find(item =>
    String(item.id) === String($('entryMember').value));
  const cars = eventMemberCars(member, event);
  const klass = String($('entryClass').value || '');
  const matching = cars.filter(car => !car.class_id || !klass
    || String(car.class_id) === klass);
  const options = (matching.length ? matching : cars);
  const previousCar = String($('entryCar').value || '');
  const wasManual = previousCar === '__manual';
  const current = (wasManual
    ? String($('entryTransponder').value || '')
    : (previousCar || String($('entryTransponder').value || ''))).trim();
  const hasCurrent = options.some(car => String(car.transponder) === current);
  $('entryCar').innerHTML = options.map(car =>
    `<option value="${esc(car.transponder)}"${String(car.transponder) === current ? ' selected' : ''}>${esc(car.label)}</option>`).join('')
    + `<option value="__manual"${wasManual || !options.length || (current && !hasCurrent) ? ' selected' : ''}>Transponder manual…</option>`;
  if(member){
    if(!$('entryName').value) $('entryName').value = member.name || '';
    if(!$('entryNick').value) $('entryNick').value = member.nick || '';
  }
  if(mode === 'member'){
    const manual = $('entryCar').value === '__manual';
    $('entryTransponder').hidden = !manual;
    if(!manual) $('entryTransponder').value = $('entryCar').value;
  } else {
    $('entryTransponder').hidden = false;
  }
  $('entryMode').querySelectorAll('button').forEach(button =>
    button.classList.toggle('on', button.dataset.entryMode === mode));
  $('entryMemberWrap').hidden = mode !== 'member';
  $('entryGuestWrap').hidden = mode === 'member';
}
function openEntryModal(classId, entryId){
  const event = DATA.eventCurrent;
  if(!event) return;
  const entry = entryId ? eventEntry(event, entryId) : null;
  DATA.eventEntryEdit = entry ? entry.id : null;
  DATA.eventEntryMode = entry
    ? (entry.member_id || entry.account_id ? 'member' : 'guest')
    : ((DATA.member || []).length ? 'member' : 'guest');
  $('entryTitle').textContent = entry ? 'Edit peserta' : 'Tambah peserta';
  $('entryClass').innerHTML = (event.classes || []).map(klass =>
    `<option value="${esc(klass.id)}">${esc(klass.name)}</option>`).join('');
  $('entryClass').value = entry?.class_id || classId || (event.classes[0]?.id || '');
  $('entryClass').disabled = !!entry;
  const members = DATA.member || [];
  $('entryMember').innerHTML = members.map(member =>
    `<option value="${esc(member.id)}">${esc((member.nick || member.name || '') + (member.name && member.nick ? ' · ' + member.name : ''))}</option>`).join('')
    || '<option value="">Belum ada member</option>';
  if(entry?.member_id) $('entryMember').value = entry.member_id;
  $('entryName').value = entry?.name || '';
  $('entryNick').value = entry?.nick || '';
  $('entryTransponder').value = entry?.transponder || '';
  $('entryCar').value = entry?.transponder || '';
  renderEntryModalMember();
  $('modalEntry').hidden = false;
  setTimeout(() => $('entryMember').focus(), 20);
}
function closeEntryModal(){
  $('modalEntry').hidden = true;
  DATA.eventEntryEdit = null;
}
async function saveEventEntry(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const classId = $('entryClass').value;
  const edit = DATA.eventEntryEdit ? eventEntry(event, DATA.eventEntryEdit) : null;
  if(!classId){ toast('Pilih kelas Event'); return; }
  let payload = {
    id: edit?.id || eventUid('entry'),
    class_id: classId,
    status: edit?.status || 'registered',
    source: edit?.source || 'local'
  };
  if(DATA.eventEntryMode === 'member'){
    const member = (DATA.member || []).find(item =>
      String(item.id) === String($('entryMember').value));
    if(!member){ toast('Pilih member'); return; }
    const selected = $('entryCar').value;
    const car = eventMemberCars(member, event).find(item =>
      String(item.transponder) === String(selected)) || {};
    const transponder = selected === '__manual'
      ? $('entryTransponder').value.trim()
      : String(car.transponder || $('entryTransponder').value || '');
    payload = Object.assign(payload, {
      member_id:member.id,
      account_id:member.account_id || edit?.account_id || null,
      name:$('entryName').value.trim() || member.name || '',
      nick:$('entryNick').value.trim() || member.nick || '',
      transponder,
      car_id:car.id || '',
      car_class:car.class_name || '',
      car_brand:car.brand || '',
      car_model:car.model || '',
      source:edit?.source || 'local'
    });
  } else {
    payload = Object.assign(payload, {
      member_id:'',
      account_id:edit?.account_id || null,
      name:$('entryName').value.trim(),
      nick:$('entryNick').value.trim(),
      transponder:$('entryTransponder').value.trim(),
      car_id:'', car_class:'', car_brand:'', car_model:'',
      source:edit?.source === 'online' ? 'online' : 'local_guest'
    });
  }
  if(!payload.name){ toast('Nama peserta wajib diisi'); return; }
  if(!payload.transponder){ toast('Transponder wajib diisi'); return; }
  if(DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await api('/api/event/entry', {event_id:event.id, entry:payload});
    closeEntryModal();
    await reloadCurrentEvent(true);
    await muatEventList();
    toast(edit ? 'Peserta diperbarui' : 'Peserta ditambahkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function deleteEventEntry(entryId){
  const event = DATA.eventCurrent;
  const entry = eventEntry(event, entryId);
  if(!event || !entry) return;
  if(!(await uiConfirm('Hapus ' + (entry.nick || entry.name || 'peserta') + ' dari Event?',{title:'Hapus peserta?',okLabel:'Hapus',danger:true}))) return;
  try {
    await api('/api/event/entry', {event_id:event.id, delete:true, entry:{id:entryId}});
    await reloadCurrentEvent(true);
    await muatEventList();
    toast('Peserta dihapus');
  } catch(e) {
    gagal(e);
  }
}
async function resolveEventConflict(conflictId, action){
  const event = DATA.eventCurrent;
  if(!event) return;
  const verb = action === 'replace'
    ? 'Ganti data peserta lokal dengan pendaftar online ini?'
    : 'Pertahankan peserta lokal dan abaikan pendaftaran online ini?';
  if(!(await uiConfirm(verb, {title:'Pendaftaran online',okLabel:action === 'replace' ? 'Ganti data' : 'Abaikan',danger:action === 'replace'}))) return;
  try {
    await api('/api/event/conflict', {event_id:event.id, conflict_id:conflictId, action});
    await reloadCurrentEvent(true);
    toast(action === 'replace' ? 'Data lokal diganti pendaftar online' : 'Pendaftaran online diabaikan');
  } catch(e) {
    gagal(e);
  }
}

function eventStageMatchesFilter(stage, filter){
  return filter === 'all' || String(stage.class_id) === String(filter);
}
function eventStageCorrectionText(event, stage){
  const status = String(stage?.status || '');
  if(event?.archived_at) return {text:'Arsip · koreksi ditutup', tone:'locked'};
  if(eventFinal(event)) return {text:'Event final · koreksi ditutup', tone:'locked'};
  if(status === 'saved')
    return {text:'Bisa dikoreksi sampai sesi berikutnya dimulai', tone:'open'};
  if(status === 'locked')
    return {text:'Terkunci · sesi berikutnya sudah dimulai', tone:'locked'};
  if(status === 'published')
    return {text:'Terkunci · Event sudah final', tone:'locked'};
  if(status === 'review' || status === 'live')
    return {text:'Koreksi lap tersedia sebelum disimpan', tone:'open'};
  if(status === 'active') return {text:'Siap dijalankan', tone:'muted'};
  return {text:'Belum ada hasil', tone:'muted'};
}
function eventStageEntriesBlockReason(event, stage){
  if(!event || !stage) return 'Sesi tidak ditemukan';
  if(event.archived_at) return 'Event diarsipkan';
  if(eventFinal(event)) return 'Event sudah dipublikasikan atau final';
  if(stage.kind === 'final')
    return 'Peserta Final dihasilkan otomatis dari kualifikasi';
  if(stage.kind !== 'qualifying')
    return 'Atur peserta manual hanya tersedia untuk kualifikasi';
  const status = String(stage.status || '');
  const raceStarted = stage.race_started_at != null
    && stage.race_started_at !== '';
  if(!(status === 'planned' || status === 'ready'
      || (status === 'active' && !raceStarted)))
    return 'Peserta hanya dapat diubah sebelum sesi dimulai';
  if((event.stages || []).some(item =>
    String(item.id) !== String(stage.id)
    && String(item.status) === 'live'))
    return 'Masih ada race Event yang berjalan';
  if(DATA.activeEvent) return 'Masih ada sesi Event yang aktif';
  const phases = event.format?.phases || [];
  const stageOrder = item => {
    const phaseIndex = phases.findIndex(phase =>
      String(phase.id) === String(item.phase_id));
    const phase = phaseIndex >= 0 ? phases[phaseIndex] : {};
    let tier = 0;
    if(phase.kind === 'final' && phase.bump_up?.enabled){
      const code = String(item.group || 'A').toUpperCase().charCodeAt(0);
      tier = -(Number.isFinite(code) ? code - 65 : 0);
    }
    return [phaseIndex < 0 ? phases.length : phaseIndex,
      Number(item.round) || 0, tier];
  };
  const order = stageOrder(stage);
  const later = (event.stages || []).some(item => {
    if(String(item.class_id || '') !== String(stage.class_id || '')) return false;
    const other = stageOrder(item);
    const isLater = other[0] > order[0]
      || (other[0] === order[0] && (other[1] > order[1]
        || (other[1] === order[1] && other[2] > order[2])));
    return isLater && ['live', 'review', 'saved', 'locked', 'published']
      .includes(String(item.status || ''));
  });
  if(later) return 'Sesi setelahnya sudah dimulai; reset paksa dulu';
  return '';
}
function eventCanEditStageEntries(event, stage){
  return !eventStageEntriesBlockReason(event, stage);
}
function eventStageSiblings(event, stage){
  return (event.stages || []).filter(item =>
    String(item.id) !== String(stage.id)
    && String(item.class_id || '') === String(stage.class_id || '')
    && String(item.phase_id || '') === String(stage.phase_id || '')
    && Number(item.round) === Number(stage.round));
}
function eventStageEntryRoster(event, stage){
  const entries = eventActiveEntries(event).filter(entry =>
    String(entry.class_id) === String(stage.class_id))
    .slice().sort((a, b) =>
      String(a.nick || a.name || '').localeCompare(
        String(b.nick || b.name || ''), 'id', {sensitivity:'base'}));
  const siblings = eventStageSiblings(event, stage);
  const current = new Set((stage.entry_ids || []).map(String));
  const placement = entryId => {
    const id = String(entryId);
    if(current.has(id)) return {kind:'current', label:'Grup ' + (stage.group || 'A')};
    const other = siblings.find(item =>
      (item.entry_ids || []).map(String).includes(id));
    if(other) return {kind:'move',
      label:'Pindah dari Grup ' + (other.group || 'A'), sibling:other};
    return {kind:'new', label:'Belum ada grup'};
  };
  return {entries, siblings, placement};
}
function updateStageEntriesCount(){
  const event = DATA.eventCurrent;
  const stage = (event?.stages || []).find(item =>
    String(item.id) === String(DATA.eventStageEntriesStage || ''));
  if(!event || !stage) return;
  const phase = eventPhaseById(event, stage.phase_id);
  const max = Number(phase?.groups?.max) || 0;
  const boxes = [...($('stageEntriesBody')?.querySelectorAll('input[data-stage-entry-id]') || [])];
  const selected = boxes.filter(box => box.checked).length;
  boxes.forEach(box => {
    const row = box.closest?.('.ev-stage-entry-row');
    if(row) row.classList.toggle('on', box.checked);
  });
  const count = $('stageEntriesCount');
  if(count){
    count.textContent = selected + ' peserta dipilih'
      + (max ? ' · maksimal ' + max : '');
    count.classList.toggle('over', !!max && selected > max);
  }
  const save = $('stageEntriesSave');
  if(save) save.disabled = !selected || (!!max && selected > max);
}
function renderStageEntriesModal(){
  const event = DATA.eventCurrent;
  const stage = (event?.stages || []).find(item =>
    String(item.id) === String(DATA.eventStageEntriesStage || ''));
  if(!event || !stage){ closeStageEntriesModal(); return; }
  const phase = eventPhaseById(event, stage.phase_id);
  const max = Number(phase?.groups?.max) || 0;
  const min = Number(phase?.groups?.min) || 0;
  const roster = eventStageEntryRoster(event, stage);
  const selectedIds = new Set((stage.entry_ids || []).map(String));
  $('stageEntriesTitle').textContent = 'Atur peserta · '
    + (stage.name || ('Kualifikasi ' + (Number(stage.round) || 1)));
  $('stageEntriesSub').textContent = [
    eventClassLabel(event, stage.class_id),
    'Grup ' + (stage.group || 'A'),
    'Ronde ' + (Number(stage.round) || 1),
    max ? 'maks ' + max + ' peserta' : '',
    min > 1 ? 'min ' + min : ''
  ].filter(Boolean).join(' · ');
  const rows = roster.entries.map(entry => {
    const id = String(entry.id);
    const checked = selectedIds.has(id);
    const place = roster.placement(id);
    const blocked = !checked && place.kind === 'move'
      && ['live', 'review'].includes(String(place.sibling?.status || ''));
    const note = place.kind === 'move' && !blocked
      ? place.label + ' · otomatis dipindahkan' : place.label;
    return `<label class="ev-stage-entry-row${checked ? ' on' : ''}${blocked ? ' locked' : ''}">
      <input type="checkbox" data-stage-entry-id="${esc(id)}" ${checked ? 'checked' : ''} ${blocked ? 'disabled' : ''}>
      <span class="ev-stage-entry-copy"><b>${esc(entry.nick || entry.name || id)}</b>
        <small>${esc(entry.name || '—')} · TP ${esc(entry.transponder || '—')}</small></span>
      <span class="ev-stage-entry-place ${esc(place.kind)}">${esc(blocked
        ? 'Grup ' + (place.sibling?.group || 'A') + ' sedang berjalan' : note)}</span>
    </label>`;
  }).join('');
  $('stageEntriesBody').innerHTML = `
    <div class="ev-stage-entries-bar">
      <b id="stageEntriesCount" class="ev-stage-entries-count"></b>
      <span class="ev-stage-entries-hint">Satu pembalap hanya boleh berada di 1 grup pada ronde yang sama.</span>
    </div>
    <div class="ev-stage-entries-list">${rows || '<div class="note">Belum ada peserta aktif di kelas ini.</div>'}</div>
    <p class="note">Peserta yang sudah tercatat di grup lain pada ronde ini akan dipindahkan otomatis saat disimpan. Hasil manual yang sudah tersimpan tidak dapat dipindahkan. Pengaturan ini hanya untuk kualifikasi; peserta final dihasilkan otomatis.</p>`;
  updateStageEntriesCount();
}
function closeStageEntriesModal(){
  const modal = $('modalStageEntries');
  if(modal) modal.hidden = true;
  DATA.eventStageEntriesStage = null;
}
async function openStageEntriesModal(stageId){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventBusy) return;
  if(DATA.eventDirty && !(await saveEventDraft(true))) return;
  const current = DATA.eventCurrent;
  const stage = (current?.stages || []).find(item =>
    String(item.id) === String(stageId));
  if(!stage){ toast('Sesi tidak ditemukan'); return; }
  const reason = eventStageEntriesBlockReason(current, stage);
  if(reason){ toast(reason); return; }
  DATA.eventStageEntriesStage = String(stage.id);
  renderStageEntriesModal();
  $('modalStageEntries').hidden = false;
}
async function saveStageEntriesModal(){
  const event = DATA.eventCurrent;
  const stage = (event?.stages || []).find(item =>
    String(item.id) === String(DATA.eventStageEntriesStage || ''));
  if(!event || !stage || DATA.eventBusy) return;
  const boxes = [...($('stageEntriesBody')?.querySelectorAll('input[data-stage-entry-id]') || [])];
  const entryIds = boxes.filter(box => box.checked && !box.disabled)
    .map(box => String(box.dataset.stageEntryId));
  if(!entryIds.length){ toast('Pilih minimal satu peserta'); return; }
  const phase = eventPhaseById(event, stage.phase_id);
  const max = Number(phase?.groups?.max) || 0;
  if(max && entryIds.length > max){
    toast('Grup ' + (stage.group || 'A') + ' maksimal ' + max + ' peserta');
    return;
  }
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/stage-entries', {
      event_id: event.id, stage_id: stage.id, entry_ids: entryIds});
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || [];
    DATA.eventStandings = data.standings || [];
    DATA.eventQualifying = data.qualifying || [];
    closeStageEntriesModal();
    await muatEventList();
    renderEventDetail();
    toast('Peserta sesi kualifikasi diperbarui');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
function renderEventSesi(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const classes = event.classes || [];
  const filter = DATA.eventStageFilter || 'all';
  const stages = (event.stages || []).filter(stage =>
    eventStageMatchesFilter(stage, filter));
  const filterButtons = classes.length > 1
    ? `<div class="ev-filter"><button type="button" class="${filter === 'all' ? 'on' : ''}" data-ev-stage-filter="all">Semua kelas</button>
      ${classes.map(klass => `<button type="button" class="${String(filter) === String(klass.id) ? 'on' : ''}" data-ev-stage-filter="${esc(klass.id)}">${esc(klass.name)}</button>`).join('')}</div>`
    : '';
  if(!stages.length){
    $('eventTab-sesi').innerHTML = `<div class="ev-toolbar">
      <div><b>Jadwal sesi</b><span>Belum ada sesi.</span></div>
      <div class="ev-toolbar-actions">${filterButtons}</div>
    </div>
    <div class="event-empty-soft" style="padding:30px;text-align:center">
      <b style="display:block;color:var(--ink);margin-bottom:5px">Belum ada sesi</b>
      Gunakan tombol Buat jadwal di atas. Bila re-seed aktif, hanya ronde pertama yang diisi di awal.
    </div>`;
    return;
  }
  const groups = classes.map(klass => {
    const list = stages.filter(stage => String(stage.class_id) === String(klass.id));
    if(!list.length) return '';
    return `<section class="ev-stage-group">
      <div class="ev-stage-group-head"><b>${esc(klass.name || 'Kelas')}</b>
        <span>${list.length} sesi · ${list.filter(stage => ['saved','locked','published'].includes(stage.status)).length} tersimpan</span></div>
      <div class="ev-stage-grid">${list.map(stage => {
        const entries = stage.entry_ids || [];
        const status = String(stage.status || 'planned');
        const canActivate = status === 'ready';
        const canDeactivate = status === 'active';
        const canView = ['review','saved','locked','published'].includes(status);
        const kindLabel = stage.kind === 'qualifying' ? 'Kualifikasi' : 'Final';
        const bumpers = stage.bumpers || [];
        const phase = eventPhaseById(event, stage.phase_id);
        const bump = stage.kind === 'final' && phase?.bump_up?.enabled;
        const groupCode = String(stage.group || '').charCodeAt(0);
        const hasLowerFinal = bump && Number.isFinite(groupCode)
          && (event.stages || []).some(item =>
            item.kind === 'final' && String(item.phase_id) === String(stage.phase_id)
            && String(item.class_id) === String(stage.class_id)
            && Number(item.round) === Number(stage.round)
            && String(item.group || '').charCodeAt(0) === groupCode + 1);
        const waiting = hasLowerFinal && status === 'planned' && entries.length
          ? ` · menunggu final ${String.fromCharCode(groupCode + 1)}`
          : '';
        const correction = eventStageCorrectionText(event, stage);
        const canEditEntries = eventCanEditStageEntries(event, stage);
        const stored = ['saved','locked','published'].includes(status);
        const driverLinks = stored ? eventSesiStageDriverRows(event, stage) : [];
        return `<article class="ev-stage-card ${esc(status)}">
          <div class="ev-stage-card-head">
            <span class="ev-stage-badge">${esc(stage.kind === 'qualifying' ? 'Q' : stage.kind === 'final' ? 'F' : 'H')}${Number(stage.round) || 1}${esc(stage.group || '')}</span>
            <b>${esc(stage.name || 'Sesi')}</b>
            <span class="ev-stage-state ${esc(status)}">${esc(eventStageLabel(status))}</span>
          </div>
          <div class="ev-stage-meta">${esc(klass.name || 'Kelas')}
            · ${esc(kindLabel)} · ${entries.length} peserta${bumpers.length ? ' · ' + bumpers.length + ' bumper' : ''}${waiting}</div>
          <div class="ev-stage-correction ${correction.tone}">${esc(correction.text)}</div>
          ${driverLinks.length ? `<div class="ev-stage-drivers">
            <span class="ev-stage-drivers-label">Lap tersimpan per driver</span>
            ${driverLinks.map(item => `<button type="button" class="ev-stage-driver" data-ev-sesi-stage="${esc(stage.id)}" data-ev-sesi-entry="${esc(item.id)}" title="Lihat semua lap tersimpan">${esc(item.label)}</button>`).join('')}
          </div>` : ''}
          ${bumpers.length ? `<div class="ev-stage-bump">Bumper:
            ${bumpers.map(item => `<span>${esc(eventEntryName(event, item.entry_id))}</span>`).join('')}</div>` : ''}
          <div class="ev-stage-actions">
            ${canView ? `<button class="btn sm" type="button" data-ev-view-stage="${esc(stage.id)}">${status === 'review' ? 'Buka timing' : 'Lihat hasil'}</button>` : ''}
            ${canEditEntries ? `<button class="btn sm" type="button" data-ev-stage-entries="${esc(stage.id)}">Atur peserta</button>` : ''}
            ${canActivate ? `<button class="btn sm primary" type="button" data-ev-activate="${esc(stage.id)}">Aktifkan</button>` : ''}
            ${canDeactivate ? `<button class="btn sm" type="button" data-ev-deactivate="${esc(stage.id)}">Nonaktifkan</button>` : ''}
          </div>
        </article>`;
      }).join('')}</div>
    </section>`;
  }).join('');
  $('eventTab-sesi').innerHTML = `<div class="ev-toolbar">
    <div><b>Jadwal sesi</b><span>${stages.length} sesi · ${stages.filter(stage => ['saved','locked','published'].includes(stage.status)).length} tersimpan</span></div>
    <div class="ev-toolbar-actions">${filterButtons}</div>
  </div>
  ${groups || '<div class="event-empty-soft">Tidak ada sesi pada filter ini.</div>'}`;
}
async function eventActivateStage(stageId){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  if(DATA.eventDirty && !(await saveEventDraft(true))) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/activate', {event_id:event.id, stage_id:stageId});
    DATA.eventCurrent = data.event;
    DATA.eventStageSelected = stageId;
    DATA.eventTimingStage = stageId;
    DATA.eventCheckin = null;
    DATA.eventTab = 'timing';
    await muatEventList();
    renderEventDetail();
    toast('Sesi aktif. Tekan Start di tab Timing.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function eventDeactivateStage(stageId){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/deactivate', {event_id:event.id, stage_id:stageId});
    DATA.eventCurrent = data.event;
    DATA.eventStageSelected = data.active_stage?.stage_id || null;
    if(String(DATA.eventTimingStage) === String(stageId)) DATA.eventTimingStage = null;
    DATA.eventCheckin = null;
    await muatEventList();
    renderEventDetail();
    toast('Sesi dinonaktifkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}

function eventScheduleProblems(event, classIds){
  const selected = new Set((classIds && classIds.length)
    ? classIds.map(String)
    : (event.classes || []).map(item => String(item.id)));
  const problems = [];
  const conflicts = (event.entry_conflicts || []).filter(item =>
    !item.class_id || selected.has(String(item.class_id)));
  if(conflicts.length)
    problems.push(conflicts.length + ' pendaftar online bentrok transponder; selesaikan di tab Peserta.');
  (event.classes || []).forEach(klass => {
    const classId = String(klass.id);
    if(!selected.has(classId)) return;
    const name = klass.name || classId;
    const rows = eventActiveEntries(event).filter(entry =>
      String(entry.class_id) === classId);
    if(!rows.length){ problems.push(name + ': belum ada peserta aktif.'); return; }
    const pending = rows.filter(entry => String(entry.source) === 'online'
      && String(entry.status) === 'registered');
    if(pending.length)
      problems.push(name + ': ' + pending.length + ' pendaftar online menunggu approve.');
    const missing = rows.filter(entry => String(entry.status) !== 'checked_in');
    if(missing.length)
      problems.push(name + ': ' + missing.length + ' peserta belum check-in ('
        + missing.slice(0, 3).map(entry => entry.nick || entry.name || '').join(', ')
        + (missing.length > 3 ? '...' : '') + ').');
    const seen = new Map();
    rows.forEach(entry => {
      const tp = String(entry.transponder || '');
      if(!tp){
        problems.push(name + ': ' + (entry.name || 'peserta') + ' belum punya transponder.');
      } else if(seen.has(tp)){
        problems.push(name + ': transponder ' + tp + ' dipakai '
          + seen.get(tp) + ' dan ' + (entry.nick || entry.name));
      } else {
        seen.set(tp, String(entry.nick || entry.name || ''));
      }
    });
  });
  return problems;
}
function renderGenerateModal(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const boxes = [...$('genClasses').querySelectorAll('input[data-gen-class]')];
  const selected = boxes.filter(box => box.checked).map(box => box.dataset.genClass);
  const all = !!boxes.length && boxes.every(box => box.checked);
  $('genAll').checked = all;
  const problems = eventScheduleProblems(event, selected);
  const wrap = $('genWarn');
  wrap.hidden = !problems.length;
  wrap.className = 'ev-gen-warn' + (problems.some(text => /belum ada peserta aktif|belum punya transponder|bentrok/i.test(text)) ? ' bad' : '');
  wrap.innerHTML = problems.length
    ? `<b>Periksa sebelum membuat jadwal</b><ul>${problems.map(text => `<li>${esc(text)}</li>`).join('')}</ul>
       <span>Check-in seluruh peserta atau selesaikan konflik agar jadwal dapat dibuat.</span>`
    : '<b>Siap dibuat</b><span>Semua peserta pada kelas terpilih sudah lolos pemeriksaan awal.</span>';
  $('genNote').textContent = selected.length
    ? selected.length + ' kelas dipilih. Jadwal kelas lain tidak berubah.'
    : 'Pilih minimal satu kelas.';
}
function openGenerateModal(){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(eventLocked(event)){ toast(eventLockedMessage(event)); return; }
  if((DATA.eventResults || []).length){
    toast('Reset hasil sesi terlebih dahulu sebelum membuat ulang jadwal');
    return;
  }
  if(!(event.classes || []).length){ toast('Tambahkan kelas di tab Setup'); return; }
  $('genClasses').innerHTML = (event.classes || []).map(klass => {
    const count = eventActiveEntries(event).filter(entry =>
      String(entry.class_id) === String(klass.id)).length;
    return `<label class="ev-gen-class"><input type="checkbox" data-gen-class="${esc(klass.id)}" checked>
      <span><b>${esc(klass.name)}</b><small>${count} peserta</small></span></label>`;
  }).join('');
  renderGenerateModal();
  $('modalGenerate').hidden = false;
}
function renderEventRegulations(sheet){
  $('regTitle').textContent = sheet.title || 'Regulasi Event';
  $('regBody').innerHTML = (sheet.sections || []).map(section => `
    <section class="ev-reg-section">
      <h3>${esc(section.title || '')}</h3>
      ${(section.lines || []).map(line => {
        const sub = /^\s+/.test(String(line));
        return `<p class="ev-reg-line${sub ? ' sub' : ''}">${esc(String(line).trim())}</p>`;
      }).join('')}
    </section>`).join('');
}
async function openEventRegulations(){
  const event = DATA.eventCurrent;
  if(!event) return;
  try {
    // The sheet is generated from the saved document. Persist pending Setup
    // edits first so the printed rules match the format on screen.
    if(DATA.eventDirty && !(await saveEventDraft(true))) return;
    const data = await api('/api/event/regulations?id=' + encodeURIComponent(event.id));
    renderEventRegulations(data.regulations || {});
    $('modalRegulations').hidden = false;
    $('regClose')?.focus();
  } catch(e) {
    gagal(e);
  }
}
async function generateEventStages(selectedClasses){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  if(DATA.eventDirty){
    const saved = await saveEventDraft(true);
    if(!saved) return;
  }
  const classes = (selectedClasses || []).map(String);
  if(!classes.length){ toast('Pilih minimal satu kelas'); return; }
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/generate-stage', {event_id:event.id, class_ids:classes});
    DATA.eventCurrent = data.event;
    DATA.eventResults = [];
    DATA.eventStandings = [];
    DATA.eventQualifying = [];
    clearEventLapCache();
    DATA.eventDirty = false;
    DATA.eventTab = 'sesi';
    DATA.eventStageFilter = 'all';
    $('modalGenerate').hidden = true;
    await muatEventList();
    renderEventDetail();
    toast('Jadwal sesi dibuat');
  } catch(e) {
    const problems = e.data?.problems;
    if(Array.isArray(problems) && problems.length){
      const wrap = $('genWarn');
      wrap.hidden = false;
      wrap.className = 'ev-gen-warn bad';
      wrap.innerHTML = `<b>Jadwal belum dapat dibuat</b><ul>${problems.map(text => `<li>${esc(text)}</li>`).join('')}</ul>`;
    } else {
      gagal(e);
    }
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function generateCheckinAll(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const boxes = [...$('genClasses').querySelectorAll('input[data-gen-class]')];
  const selected = boxes.filter(box => box.checked).map(box => box.dataset.genClass);
  if(!selected.length){ toast('Pilih minimal satu kelas'); return; }
  try {
    let data = {event:event};
    for(const classId of selected){
      data = await api('/api/event/checkin', {event_id:event.id, class_id:classId});
    }
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderGenerateModal();
    toast(data.skipped
      ? 'Check-in selesai · ' + data.skipped + ' pendaftar pending dilewati'
      : 'Semua peserta kelas terpilih ditandai hadir');
  } catch(e) {
    gagal(e);
  }
}
async function saveEventDraft(silent){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return false;
  if(event.archived_at){ if(!silent) toast(eventLockedMessage(event)); return false; }
  const metadataOnly = eventMetadataOnly(event);
  DATA.eventBusy = true;
  try {
    // Final Events use a dedicated whitelisted metadata endpoint so frozen
    // results/format/schedule can never be changed by a stale Setup form.
    const data = metadataOnly
      ? await api('/api/event/metadata', {
          event_id: event.id,
          name: event.name || '',
          date: event.date || '',
          flyer_url: event.flyer_url || null,
          championship_id: event.championship_id || null,
        })
      : await api('/api/event/save', {event:cloneEvent(event)});
    DATA.eventCurrent = data.event;
    DATA.eventDirty = false;
    const state = $('eventSaveState');
    if(state){
      state.textContent = 'Semua perubahan tersimpan';
      state.classList.remove('dirty');
    }
    await muatEventList();
    updateEventHeader();
    renderEventTabContent();
    if(!silent){
      toast(metadataOnly ? 'Metadata Event disimpan' : 'Setup Event disimpan');
    }
    return true;
  } catch(e) {
    gagal(e);
    return false;
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function revertEventDraft(){
  if(!DATA.eventDirty) return;
  if(!(await uiConfirm('Batalkan semua perubahan setup yang belum disimpan?',{title:'Batalkan perubahan?',okLabel:'Batalkan perubahan',danger:true}))) return;
  await reloadCurrentEvent(true);
  toast('Perubahan dibatalkan');
}
async function restoreArchivedEvent(eventId){
  if(!eventId || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await api('/api/event/archive', {event_id:eventId, archived:false});
    await muatEventList();
    if(String(DATA.eventCurrent?.id) === String(eventId)){
      await reloadCurrentEvent(true);
    }
    toast('Event dipulihkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    if(DATA.eventCurrent) updateEventHeader();
  }
}

async function archiveEventById(eventId){
  if(!eventId || DATA.eventBusy) return;
  const item = (DATA.events || []).find(row => String(row.id) === String(eventId))
    || (String(DATA.eventCurrent?.id || '') === String(eventId)
      ? DATA.eventCurrent : null);
  if(!item) return;
  if(item.archived_at) return restoreArchivedEvent(eventId);
  if(!(await uiConfirm(archiveEventPrompt(item), {
    title:'Arsipkan Event?', okLabel:'Arsipkan', danger:true
  }))) return;
  DATA.eventBusy = true;
  const wasOpen = String(DATA.eventCurrent?.id || '') === String(eventId)
    && $('eventDetailPane') && !$('eventDetailPane').hidden;
  try {
    await api('/api/event/archive', {event_id:eventId, archived:true});
    await refreshAfterTimingRelease(eventId);
    await muatEventList();
    if(wasOpen) closeEventDetail(true);
    toast('Event diarsipkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    if(DATA.eventCurrent) updateEventHeader();
  }
}
function archiveEventPrompt(event){
  const active = String(DATA.activeEvent?.event_id || '') === String(event.id)
    || String(event.status || '') === 'running';
  return 'Arsipkan Event ' + (event.name || '') + '?'
    + (active ? ' Sesi timing aktif Event ini akan dihentikan dan decoder dilepas.' : '')
    + ' Hasil Event, medali, dan rekor Event disembunyikan dari website. Data tetap tersimpan dan dapat dipulihkan.';
}
async function refreshAfterTimingRelease(eventId){
  const wasActive = String(DATA.activeEvent?.event_id || '') === String(eventId);
  const running = !!(sesi && ['live','countdown','paused'].includes(sesi.status));
  if(wasActive || running){
    try {
      await segarkanSesi();
      renderAll();
      renderRaceStatus();
    } catch(e) {
      if(wasActive) DATA.activeEvent = null;
      renderEventLocked();
    }
  } else if(wasActive) {
    DATA.activeEvent = null;
    renderEventLocked();
  }
  if(wasActive && DATA.activeEvent && String(DATA.activeEvent.event_id) === String(eventId)){
    DATA.activeEvent = null;
    renderEventLocked();
  }
}
async function pauseEventById(eventId){
  if(!eventId || DATA.eventBusy) return;
  const item = (DATA.events || []).find(row => String(row.id) === String(eventId))
    || (String(DATA.eventCurrent?.id || '') === String(eventId)
      ? DATA.eventCurrent : null);
  if(!item) return;
  if(eventLocked(item) && !item.archived_at){ toast(eventLockedMessage(item)); return; }
  if(String(item.status || '') === 'paused'){ toast('Event sudah dijeda'); return; }
  if(!(await uiConfirm('Jeda Event ' + (item.name || '') + '? Sesi timing yang sedang berjalan akan dihentikan dan decoder dilepas. Progres sesi tersimpan; Event dapat dilanjutkan kapan saja.', {
    title:'Jeda Event?', okLabel:'Jeda', danger:true
  }))) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/pause', {event_id:eventId});
    sesi = data.race || sesi;
    DATA.activeEvent = data.active_event || null;
    DATA.eventCheckin = data.checkin || null;
    if(window.YurLapsEvents) window.YurLapsEvents.race(sesi, DATA.activeEvent);
    await muatEventList();
    if(String(DATA.eventCurrent?.id || '') === String(eventId)
        && $('eventDetailPane') && !$('eventDetailPane').hidden){
      DATA.eventCurrent = data.event || DATA.eventCurrent;
      await reloadCurrentEvent(true);
    }
    renderAll();
    renderRaceStatus();
    toast('Event dijeda · timing dihentikan sementara');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    if(DATA.eventCurrent) updateEventHeader();
  }
}
async function resumeEventById(eventId){
  if(!eventId || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/resume', {event_id:eventId});
    await muatEventList();
    if(String(DATA.eventCurrent?.id || '') === String(eventId)
        && $('eventDetailPane') && !$('eventDetailPane').hidden){
      DATA.eventCurrent = data.event || DATA.eventCurrent;
      await reloadCurrentEvent(true);
    }
    renderAll();
    toast('Event dilanjutkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    if(DATA.eventCurrent) updateEventHeader();
  }
}
async function archiveCurrentEvent(){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  if(event.archived_at) return restoreArchivedEvent(event.id);
  await archiveEventById(event.id);
}

function eventTimingStage(){
  const event = DATA.eventCurrent;
  if(!event) return null;
  const activeStage = DATA.activeEvent?.event_id === event.id
    ? DATA.activeEvent.stage_id : null;
  if(activeStage){
    const found = (event.stages || []).find(stage => String(stage.id) === String(activeStage));
    if(found) return found;
  }
  if(DATA.eventTimingStage){
    const found = (event.stages || []).find(stage =>
      String(stage.id) === String(DATA.eventTimingStage));
    if(found) return found;
  }
  return (event.stages || []).find(stage => stage.status === 'active') || null;
}
function eventTimingCanReset(stage){
  const event = DATA.eventCurrent;
  if(!event || !stage || eventLocked(event)) return false;
  if(!['review','saved'].includes(String(stage.status))) return false;
  if((event.stages || []).some(item =>
    String(item.id) !== String(stage.id) && item.status === 'live')) return false;
  return !(event.stages || []).some(item =>
    String(item.class_id) === String(stage.class_id)
    && Number(item.sequence) > Number(stage.sequence)
    && ['active','live','review','saved','locked','published'].includes(item.status));
}
function eventNextReadyStage(stage){
  const event = DATA.eventCurrent;
  if(!event || !stage) return null;
  const stages = (event.stages || []).slice().sort((a, b) =>
    Number(a.sequence) - Number(b.sequence));
  const sameClass = stages.filter(item =>
    String(item.class_id) === String(stage.class_id)
    && Number(item.sequence) > Number(stage.sequence));
  return sameClass.find(item => item.status === 'ready')
    || stages.find(item => item.status === 'ready') || null;
}
/* Event timing reuses the Quick Race console, tower, and passing log markup so
   both pages look and feel identical. Only the controls differ: no track,
   class, or preset pickers, and no manual participant selection, because the
   stage card already owns the field. */
function eventTimingEntries(stage){
  const event = DATA.eventCurrent;
  if(!event || !stage) return [];
  return (stage.entry_ids || []).map(id => eventEntry(event, id)).filter(Boolean);
}
function eventTimingClock(){
  if(!sesi) return '00:00.0';
  const target = sesi.cfg?.target === 'time' ? Number(sesi.cfg.value || 0) * 1000 : 0;
  if(target && sesi.cfg?.start_mode === 'grid')
    return fmtClock(Math.max(0, target - (sesi.elapsed_ms || 0)));
  return fmtClock(sesi.elapsed_ms || 0);
}
function eventTimingResult(stage){
  if(!stage) return null;
  return (DATA.eventResults || []).find(result =>
    String(result.stage_id) === String(stage.id)) || null;
}
function eventTimingRows(stage){
  const live = DATA.activeEvent?.event_id === DATA.eventCurrent?.id
    && String(DATA.activeEvent.stage_id) === String(stage?.id);
  if(live && sesi?.klasemen?.length) return sesi.klasemen;
  const stored = eventTimingResult(stage);
  if(stored && !live
      && ['review','saved','locked','published'].includes(String(stage.status))){
    const rows = stored.rows || [];
    if(rows.length){
      let leader = null;
      let previous = null;
      return rows.map((row, index) => {
        const entry = eventEntry(DATA.eventCurrent, row.entry_id) || {};
        const total = row.total_ms == null ? null : Number(row.total_ms);
        if(index === 0) leader = total;
        const gapLeader = total != null && leader != null ? total - leader : null;
        const gapPrevious = total != null && previous != null ? total - previous : null;
        previous = total;
        const ms = value => value == null ? null : Number(value);
        return {
          uid:String(row.entry_id), pos:Number(row.position) || index + 1,
          no:index + 1, nick:entry.nick || entry.name || String(row.entry_id),
          name:entry.name || '', transponder:entry.transponder || '',
          n_lap:Number(row.laps) || 0, total_ms:total,
          best_ms:ms(row.best_ms),
          top3_ms:ms(row.top3_ms),
          top5_ms:ms(row.top5_ms),
          consecutive_ms:ms(row.consecutive_ms),
          consecutive5_ms:ms(row.consecutive5_ms),
          consistency:ms(row.consistency),
          real_laps:row.real_laps == null ? null : Number(row.real_laps),
          synthetic_laps:Number(row.synthetic_laps) || 0,
          terakhir_ms:null,
          result_status:row.status || row.result_status || 'FIN',
          classification:row.classification || row.status || row.result_status || 'FIN',
          points:row.points, dropped:!!row.dropped, best_round:!!row.best_round,
          gap_leader:gapLeader, gap_previous:gapPrevious, _stored:true
        };
      });
    }
  }
  return eventTimingEntries(stage).map((entry, index) => ({
    uid:String(entry.id), pos:index + 1, no:index + 1,
    nick:entry.nick || entry.name || 'Peserta', name:entry.name || '',
    transponder:entry.transponder || '', n_lap:0, total_ms:null, best_ms:null,
    terakhir_ms:null, race_checkin_at:entry.race_checkin_at || null,
    _prestart:true
  }));
}
function eventTimingTowerRowsHtml(stage, rows){
  if(!rows.length) return '';
  const prestart = !!rows[0]?._prestart;
  const savedStage = ['saved','locked','published'].includes(String(stage?.status || ''));
  return rows.map((p, i) => {
    if(prestart){
      return `<article class="tower-row prestart row${p.race_checkin_at ? ' checked' : ''}">
        <div class="tower-main">
          <div class="tower-pos"><span class="rank">${p.no}</span></div>
          <div class="tower-driver"><span class="nm-line">${esc(p.nick)}</span>
            <small>TP ${esc(p.transponder || '—')}</small></div>
          <div class="tower-cell total"><span>Check-in race</span>
            <b>${p.race_checkin_at ? 'Siap' : 'Belum'}</b></div>
        </div>
      </article>`;
    }
    const lapAttrs = savedStage && p._stored
      ? ` role="button" tabindex="0" data-ev-sesi-stage="${esc(stage.id)}" data-ev-sesi-entry="${esc(p.uid)}" aria-label="Lihat lap dan statistik ${esc(p.nick || p.name || '')}" title="Lihat lap dan statistik"`
      : '';
    return `<article class="tower-row row"${lapAttrs}>${towerRowHtml(p, i, 0)}</article>`;
  }).join('');
}
function eventTimingTower(stage){
  const rows = eventTimingRows(stage);
  if(!rows.length)
    return '<div class="event-empty-soft">Sesi ini belum memiliki peserta.</div>';
  return `<div id="evBoard" class="tower">${eventTimingTowerRowsHtml(stage, rows)}</div>`;
}
function eventTimingLog(stage){
  const event = DATA.eventCurrent;
  const live = DATA.activeEvent?.event_id === event?.id
    && (!stage || String(DATA.activeEvent.stage_id) === String(stage.id));
  let log = [];
  if(live && sesi?.log){
    log = sesi.log;
  } else if(stage){
    log = (DATA.eventStageLaps[stage.id] || []).map(lap => {
      const entry = eventEntry(event, lap.entry_id) || {};
      const valid = lap.valid === undefined ? true : !!lap.valid;
      return {
        nama:entry.nick || entry.name || lap.entry_id,
        transponder:entry.transponder || '',
        alasan:'Lap ' + (lap.lap_no || '?') + ' · ' + fmtLap(lap.lap_ms)
          + (valid ? '' : ' (tidak valid)'),
        skip:!valid, rssi:null, hit_count:null, dur_us:null, decoder_timecode:null
      };
    });
  }
  if(!log.length)
    return '<div class="note">Belum ada passing. Tekan Start, lalu driver melewati garis.</div>';
  return '<div class="table-scroll"><table><thead><tr><th>Driver / TP</th><th>Status</th>'
    + '<th>Sinyal</th><th>Hit</th><th>Passing µs</th><th>Waktu decoder</th></tr></thead><tbody>'
    + log.map(e => `<tr class="${e.skip ? 'skip' : ''}"><td class="nm">${esc(e.nama)}`
      + `<small>TP ${esc(e.transponder)}</small></td>`
      + `<td title="${esc(e.alasan || '')}">${esc(e.alasan || (e.skip ? 'Diabaikan' : 'Lap ' + e.lap))}</td>`
      + `<td class="num">${signalCell(e)}</td><td class="num">${numeric(e.hit_count)}</td>`
      + `<td class="num">${numeric(e.dur_us)}</td><td class="num">${numeric(e.decoder_timecode)}</td></tr>`).join('')
    + '</tbody></table></div>';
}
function eventTimingLogCount(stage, active){
  return active && sesi?.log ? (sesi.log || []).length
    : (DATA.eventStageLaps[stage.id] || []).length;
}
function patchEventTimingLog(stage, active, knownHtml){
  const log = $('evLog');
  if(!log) return;
  const html = knownHtml !== undefined ? knownHtml : eventTimingLog(stage);
  if(log.__evLogHtml !== html){
    log.__evLogHtml = html;
    log.innerHTML = html;
  }
  const length = eventTimingLogCount(stage, active);
  if(log.dataset && log.dataset.sig !== String(length)) log.dataset.sig = String(length);
  const logCount = $('evLogN');
  const text = length + ' lintasan';
  if(logCount && logCount.textContent !== text) logCount.textContent = text;
}
function setEvRowAttr(row, name, value){
  if(!row) return;
  if(value === null || value === undefined){
    if(row.hasAttribute && row.hasAttribute(name) && row.removeAttribute) row.removeAttribute(name);
    return;
  }
  if(row.getAttribute && row.getAttribute(name) === String(value)) return;
  if(row.setAttribute) row.setAttribute(name, String(value));
}
function patchEventTimingBoard(board, stage, rows, savedStage){
  // Keyed in-place patch: live timing polls update changed cells only and
  // FLIP-move rows whose order changed, so the board never blinks.
  const oldRows = [...board.querySelectorAll('.tower-row')];
  const oldByKey = new Map();
  oldRows.forEach(row => {
    const key = row.__evKey || (row.dataset && row.dataset.evSesiEntry) || '';
    if(key && !oldByKey.has(key)) oldByKey.set(key, row);
  });
  const oldIndex = new Map(oldRows.map((row, index) => [row, index]));
  const oldTops = new Map(oldRows.map(row => [row, rectTop(row)]));
  const animated = !reducedMotion();
  const ordered = [];
  rows.forEach((p, i) => {
    const key = String(p.uid);
    let row = oldByKey.get(key);
    const isNew = !row;
    if(!row){
      row = document.createElement('article');
      row.__evKey = key;
      row.__evHtml = '';
      row.__evClass = '';
      row.className = 'tower-row row';
    }
    const lapInfo = savedStage && p._stored;
    setEvRowAttr(row, 'role', lapInfo ? 'button' : null);
    setEvRowAttr(row, 'tabindex', lapInfo ? '0' : null);
    setEvRowAttr(row, 'data-ev-sesi-stage', lapInfo ? stage.id : null);
    setEvRowAttr(row, 'data-ev-sesi-entry', lapInfo ? key : null);
    setEvRowAttr(row, 'aria-label', lapInfo
      ? 'Lihat lap dan statistik ' + (p.nick || p.name || '') : null);
    setEvRowAttr(row, 'title', lapInfo ? 'Lihat lap dan statistik' : null);
    const html = towerRowHtml(p, i, 0);
    if(row.__evHtml !== html){
      row.__evHtml = html;
      row.innerHTML = html;
    }
    const cls = 'tower-row row';
    if(row.__evClass !== cls){
      row.__evClass = cls;
      row.className = cls + (isNew && animated ? ' row-enter' : '');
      if(isNew && animated){
        setTimeout(() => {
          if(row.classList) row.classList.remove('row-enter');
          else row.className = 'tower-row row';
        }, 360);
      }
    }
    ordered.push(row);
  });
  const current = [...board.querySelectorAll('.tower-row')];
  let same = current.length === ordered.length;
  if(same){
    for(let i = 0; i < ordered.length; i++){
      if(current[i] !== ordered[i]){ same = false; break; }
    }
  }
  if(!same){
    if(typeof board.replaceChildren === 'function') board.replaceChildren(...ordered);
    else{
      for(const row of current){ if(row.remove) row.remove(); }
      ordered.forEach(row => board.appendChild(row));
    }
  }
  if(animated){
    rows.forEach((p, i) => {
      const row = ordered[i];
      const wasIndex = oldIndex.get(row);
      const oldTop = oldTops.get(row);
      if(wasIndex === undefined || wasIndex === i || oldTop == null || !row.animate) return;
      const delta = oldTop - rectTop(row);
      if(Math.abs(delta) > 1) row.animate([{transform:`translateY(${delta}px)`},{transform:'translateY(0)'}],
        {duration:340,easing:'cubic-bezier(.2,.7,.3,1)'});
    });
  }
}
function renderEventTiming(force){
  if(DATA.eventTab !== 'timing') return;
  const event = DATA.eventCurrent;
  if(!event) return;
  const stage = eventTimingStage();
  if(!stage){
    const key = 'none:' + (event.stages || []).length;
    if(key === DATA.eventTimingRenderKey && !force) return;
    DATA.eventTimingRenderKey = key;
    DATA.eventTimingShellKey = '';
    $('eventTab-timing').innerHTML = `<div class="ev-timing-empty">
      <b>Belum ada sesi aktif</b>
      <p>Buka tab Sesi, lalu tekan Aktifkan pada sesi yang siap.</p>
      <button class="btn primary" type="button" data-ev-goto-sesi>Buka tab Sesi</button>
    </div>`;
    return;
  }
  const active = DATA.activeEvent?.event_id === event.id
    && String(DATA.activeEvent.stage_id) === String(stage.id);
  const runStatus = active ? (sesi?.status || 'idle') : 'idle';
  const phase = eventPhaseById(event, stage.phase_id);
  const missing = eventTimingEntries(stage).filter(entry => !entry.race_checkin_at);
  const running = active && ['countdown', 'live', 'paused'].includes(runStatus);
  const done = active && runStatus === 'done';
  const review = String(stage.status) === 'review' || done;
  const saved = ['saved', 'locked', 'published'].includes(String(stage.status));
  const canStart = String(stage.status) === 'active' && !active;
  const canReset = (review || saved)
    && (eventTimingCanReset(stage) || done);
  const stored = eventTimingResult(stage);
  const eventLockedNow = eventLocked(event);
  const liveWarnings = active
    ? ((sesi && sesi.warnings) || []).filter(w => !w.reviewed) : [];
  const savedWarnings = (DATA.eventLapWarnings[stage.id] || [])
    .filter(w => !w.reviewed);
  const liveCanCorrect = !!active && !eventLockedNow
    && !!sesi?.can_correct && runStatus !== 'idle';
  const savedCanCorrect = saved && !eventLockedNow
    && !!DATA.eventLapCanCorrect[stage.id];
  const canCorrect = liveCanCorrect || savedCanCorrect;
  const correctReason = saved
    ? (DATA.eventLapReason[stage.id] || '') : '';
  const warnings = saved ? savedWarnings : liveWarnings;
  const finalizeReady = eventAllStagesSaved(event) && !eventFinal(event)
    && !event.archived_at;
  const statusText = active
    ? ({idle:'SIAP',countdown:'COUNTDOWN',live:'LIVE',paused:'TIMING DIJEDA',done:'SELESAI'}[runStatus] || runStatus)
    : eventStageLabel(stage.status);
  const canEditEntries = eventCanEditStageEntries(event, stage);
  const target = phase?.target === 'time' ? Number(phase.value || 0) * 1000 : 0;
  const clock = active ? eventTimingClock()
    : target ? fmtClock(target) : '00:00.0';
  const boardRows = eventTimingRows(stage);
  const boardPrestart = !!(boardRows[0] && boardRows[0]._prestart);
  const savedStage = saved;
  const boardRowsHtml = boardRows.length
    ? eventTimingTowerRowsHtml(stage, boardRows) : '';
  // Shell signature covers only structural/control-bar changes.  Live
  // leaderboard values and the passing log are excluded so frequent updates
  // patch the existing board/log nodes instead of rebuilding the whole tab.
  const shellSignature = [event.id, event.name || '', stage.id, stage.name || '',
    stage.status, stage.phase_id || '', phase?.name || '', phase?.target || '',
    phase?.value ?? '', runStatus, active ? 'active' : 'idle',
    sesi?.session_id || '', stored ? 'stored' : '', savedStage ? 'saved' : '',
    boardPrestart ? 'pre' : 'tower', boardRows.length,
    warnings.map(w => [w.uid || '', w.lap_id ?? w.lap ?? '', w.index ?? ''].join(':')).join(','),
    canCorrect ? 'can' : 'no', finalizeReady ? 'fin' : '',
    canEditEntries ? 'edit' : '', eventLockedNow ? 'locked' : 'open',
    DATA.eventLapCanCorrect?.[stage.id] ? 'cc' : '',
    DATA.eventLapReason?.[stage.id] || '',
    sesi?.can_correct ? 'livecan' : '',
    eventClassLabel(event, stage.class_id) || '',
    eventTimingEntries(stage).map(entry => String(entry.id) + ':' + (entry.race_checkin_at || '')).join(',')
  ].join('/');
  const signature = shellSignature + '#' + boardRowsHtml;
  if(signature === DATA.eventTimingRenderKey && !force) return;
  const timingHost = $('eventTab-timing');
  const boardNode = $('evBoard');
  // Real DOM + same shell: patch keyed rows/log in place (no innerHTML reset).
  if(boardNode && !boardPrestart && DATA.eventTimingShellKey === shellSignature){
    patchEventTimingBoard(boardNode, stage, boardRows, savedStage);
    patchEventTimingLog(stage, active);
    DATA.eventTimingRenderKey = signature;
    return;
  }
  DATA.eventTimingRenderKey = signature;
  DATA.eventTimingShellKey = shellSignature;
  const logHtml = eventTimingLog(stage);
  const logLength = eventTimingLogCount(stage, active);
  timingHost.innerHTML = `
    <section class="session-console" aria-label="Status sesi Event">
      <div class="session-main">
        <span class="live ${running ? '' : 'idle'}" id="evLiveTag"><i></i>${esc(statusText)}</span>
        <div class="session-id">
          <b>${esc(stage.name || 'Sesi')}</b>
          <span>${esc(event.name || 'Event')} · ${esc(eventClassLabel(event, stage.class_id))} · ${esc(phase?.name || eventPhaseKindLabel(stage.kind))}</span>
        </div>
        <div class="session-clock"><span>Race clock</span><b id="evClock">${clock}</b></div>
      </div>
    </section>
    <div class="control-bar ev-timing-bar">
      <div class="control-actions">
        <button class="btn" type="button" data-ev-reset-timing ${canReset ? '' : 'disabled'}>Reset</button>
        ${canEditEntries ? `<button class="btn" type="button" data-ev-stage-entries="${esc(stage.id)}">Atur peserta</button>` : ''}
        ${!eventLockedNow ? `<button class="btn" type="button" data-ev-lap ${canCorrect ? '' : 'disabled'} title="${esc(correctReason || (canCorrect ? 'Koreksi lap sesi ini' : 'Koreksi lap belum tersedia'))}">Koreksi lap</button>` : ''}
        <button class="btn primary" type="button" data-ev-start ${canStart ? '' : 'disabled'}>${SVG_PLAY} Start</button>
        <button class="btn fin" type="button" data-ev-stop ${running ? '' : 'disabled'}>Stop</button>
        <button class="btn primary" type="button" data-ev-save-race ${review ? '' : 'disabled'}>Simpan sesi</button>
      </div>
    </div>
    ${canStart && missing.length ? `<div class="warn-strip" role="status"><span class="warn-ico">!</span>
      <span>${missing.length} peserta belum check-in race: ${esc(missing.slice(0, 4).map(entry => entry.nick || entry.name || '').join(', '))}${missing.length > 4 ? ', ...' : ''}. Start tetap bisa dijalankan setelah konfirmasi.</span></div>` : ''}
    ${warnings.length ? `<div class="warn-strip" role="status"><span class="warn-ico">!</span>
      <span>${warnings.length} lap perlu diperiksa${saved ? ' pada hasil tersimpan' : ''} — tinjau lap panjang/pendek sebelum hasil dikunci.</span>
      ${saved && !canCorrect && correctReason ? `<span class="note">${esc(correctReason)}</span>` : ''}
      ${canCorrect ? '<button type="button" class="btn sm" data-ev-lap>Periksa lap</button>' : ''}</div>` : ''}
    ${done ? '<div class="warn-strip" role="status"><span class="warn-ico">!</span><span>Race selesai otomatis. Periksa klasemen, lalu tekan Simpan sesi.</span></div>' : ''}
    ${finalizeReady ? `<div class="warn-strip" role="status"><span class="warn-ico">!</span>
      <span>Semua sesi sudah tersimpan, tetapi Event belum final. Koreksi lap masih dibuka sampai Finalisasi Event. Finalisasi mengunci hasil untuk website dan menutup semua koreksi.</span>
      <button type="button" class="btn sm" data-ev-finalize>Finalisasi Event</button></div>` : ''}
    ${saved ? `<p class="note">Hasil sesi sudah tersimpan${String(stage.status) === 'locked' ? ' dan terkunci karena sesi berikutnya sudah dimulai' : String(stage.status) === 'published' ? ' dan dikunci oleh Finalisasi Event' : ''}.${saved && canCorrect ? ' Koreksi lap dibuka sampai sesi berikutnya di kelas ini dimulai; Finalisasi Event menutup semua koreksi.' : saved && correctReason ? ' Koreksi ditutup: ' + esc(correctReason) + '.' : ''}</p>` : ''}
    ${!saved && !done && review ? '<p class="note">Hasil sesi sudah dihentikan. Simpan sesi atau reset sesi.</p>' : ''}
    ${saved ? `<div class="overlay-result-bar"><div class="overlay-action" data-overlay-action data-scope="event_stage" data-ref-id="${esc(event.id)}" data-stage-id="${esc(stage.id)}"></div></div>` : ''}
    <section class="board-card" aria-label="Klasemen sesi">
      <div class="board-head"><div class="board-title"><h2>Klasemen</h2></div></div>
      ${boardRows.length ? `<div id="evBoard" class="tower">${boardRowsHtml}</div>` : '<div class="event-empty-soft">Sesi ini belum memiliki peserta.</div>'}
    </section>
    <section class="log-card" aria-label="Passing log">
      <div class="log-head"><h2>Passing log</h2><span id="evLogN">${logLength} lintasan</span></div>
      <div class="plog table-scroll" id="evLog">${logHtml}</div>
    </section>`;
  // Annotate freshly parsed nodes so later polls patch them in place.
  const freshBoard = $('evBoard');
  if(freshBoard && !boardPrestart && boardRows.length){
    const freshRows = [...freshBoard.querySelectorAll('.tower-row')];
    freshRows.forEach((row, i) => {
      const p = boardRows[i];
      if(!p) return;
      row.__evKey = String(p.uid);
      row.__evHtml = towerRowHtml(p, i, 0);
      row.__evClass = row.className;
    });
  }
  const freshLog = $('evLog');
  if(freshLog){
    freshLog.__evLogHtml = logHtml;
    if(freshLog.dataset) freshLog.dataset.sig = String(logLength);
  }
  if(saved && window.YurLapsOverlayClient && typeof window.YurLapsOverlayClient.mount === 'function'){
    window.YurLapsOverlayClient.mount(timingHost);
  }
}

function tickEventTimingClock(){
  if(DATA.eventTab !== 'timing') return;
  const stage = eventTimingStage();
  if(!stage) return;
  const active = DATA.activeEvent?.event_id === DATA.eventCurrent?.id
    && String(DATA.activeEvent.stage_id) === String(stage.id);
  const clock = $('evClock');
  if(clock && active) clock.textContent = eventTimingClock();
  if(active) patchEventTimingLog(stage, true);
}
async function prepareEventTimingTab(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const activeStage = (event.stages || []).find(stage => stage.status === 'active');
  if(!DATA.activeEvent && activeStage){
    DATA.eventTimingStage = activeStage.id;
    if(String(DATA.eventStageSelected) !== String(activeStage.id)){
      try {
        const data = await api('/api/event/activate', {
          event_id:event.id, stage_id:activeStage.id
        });
        DATA.eventCurrent = data.event;
        DATA.eventStageSelected = activeStage.id;
      } catch(e) {
        toast(e.message || 'Sesi belum dapat diaktifkan');
      }
    }
  }
  if(DATA.activeEvent?.event_id === event.id)
    DATA.eventTimingStage = DATA.activeEvent.stage_id;
  if(!DATA.eventTimingStage){
    const live = (event.stages || []).find(stage =>
      ['live','review'].includes(stage.status));
    if(live) DATA.eventTimingStage = live.id;
  }
  DATA.eventTimingRenderKey = '';
}
async function switchEventTab(tab){
  if(!DATA.eventCurrent) return;
  if(tab === 'timing') await prepareEventTimingTab();
  DATA.eventTab = tab;
  renderEventTabs();
  renderEventTabContent();
  if(tab === 'peserta') refreshEventCheckin(true);
  if(tab === 'timing') refreshEventTiming(true);
}
async function startEventTiming(force){
  const event = DATA.eventCurrent;
  const stage = eventTimingStage();
  if(!event || !stage || DATA.eventBusy) return;
  if(String(stage.status) !== 'active'){ toast('Aktifkan sesi di tab Sesi terlebih dahulu'); return; }
  DATA.eventBusy = true;
  try {
    let data;
    let forced = !!force;
    for(;;){
      try {
        data = await api('/api/event/start', {
          event_id:event.id, stage_id:stage.id, force:forced
        });
        break;
      } catch(e) {
        const missing = e.data?.missing;
        if(forced || !Array.isArray(missing) || !missing.length) throw e;
        if(!(await uiConfirm('Belum check-in race: ' + missing.slice(0, 6).join(', ')
            + (missing.length > 6 ? ', ...' : '')
            + '.\n\nMulai timing tetap?', {title:'Mulai tanpa check-in?',okLabel:'Mulai timing'}))) return;
        forced = true;
      }
    }
    DATA.eventCurrent = data.event;
    sesi = data.race;
    try {
      const state = await api('/api/race/state');
      sesi = state.race;
      DATA.activeEvent = state.active_event || null;
    } catch(e) { /* snapshot Start tetap dipakai */ }
    DATA.eventStageSelected = null;
    DATA.eventTimingRenderKey = '';
    renderAll();
    renderEventDetail();
    toast('Timing sesi dimulai');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function stopEventTiming(){
  const event = DATA.eventCurrent;
  const stage = eventTimingStage();
  if(!event || !stage || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/stop', {event_id:event.id, stage_id:stage.id});
    DATA.eventCurrent = data.event || DATA.eventCurrent;
    sesi = await segarkanSesi();
    DATA.eventTimingRenderKey = '';
    renderAll();
    renderEventDetail();
    toast('Timing dihentikan. Simpan sesi atau reset sesi.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function saveEventTiming(){
  const event = DATA.eventCurrent;
  const stage = eventTimingStage();
  if(!event || !stage || DATA.eventBusy) return;
  const active = DATA.activeEvent?.event_id === event.id
    && String(DATA.activeEvent.stage_id) === String(stage.id);
  const warningCount = active
    ? ((sesi?.warnings) || []).filter(w => !w.reviewed).length
    : (DATA.eventLapWarnings[stage.id] || []).filter(w => !w.reviewed).length;
  if(warningCount && !(await uiConfirm(
    'Masih ada ' + warningCount + ' lap mencurigakan yang belum ditinjau. Simpan sesi tetap? Setelah disimpan, koreksi masih bisa dilakukan sampai sesi berikutnya di kelas ini dimulai.',
    {title:'Simpan tanpa meninjau lap?',okLabel:'Simpan sesi'}))) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/result', {event_id:event.id, stage_id:stage.id});
    DATA.eventCurrent = data.event;
    DATA.eventStandings = data.standings || [];
    DATA.eventQualifying = data.qualifying || [];
    DATA.activeEvent = null;
    sesi = await segarkanSesi();
    await reloadCurrentEvent(true);
    const after = (DATA.eventCurrent?.stages || []).find(item =>
      String(item.id) === String(stage.id));
    const next = eventNextReadyStage(after);
    if(next){
      DATA.eventTimingStage = next.id;
      DATA.eventTimingRenderKey = '';
    }
    renderAll();
    toast(next
      ? 'Sesi disimpan · lanjut ke ' + (next.name || 'sesi berikutnya')
      : 'Sesi disimpan · koreksi masih dibuka sampai sesi berikutnya');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function finalizeEvent(){
  if(!DATA.eventCurrent || DATA.eventBusy) return;
  if(DATA.eventDirty && !(await saveEventDraft(true))) return;
  const event = DATA.eventCurrent;
  if(!eventAllStagesSaved(event)){
    toast('Semua sesi harus tersimpan sebelum finalisasi');
    return;
  }
  if(eventFinal(event)) return;
  if(!(await uiConfirm(
    'Finalisasi Event? Hasil akan dikirim sebagai final ke website dan seluruh koreksi dikunci. Tindakan ini tidak dapat dibatalkan.',
    {title:'Finalisasi Event?',okLabel:'Finalisasi',danger:true}))) return;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/publish', {event_id:event.id});
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || [];
    DATA.eventStandings = data.standings || [];
    DATA.eventQualifying = data.qualifying || [];
    clearEventLapCache();
    await muatEventList();
    renderEventDetail();
    toast('Event difinalkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function resetEventTiming(){
  const event = DATA.eventCurrent;
  const stage = eventTimingStage();
  if(!event || !stage || DATA.eventBusy) return;
  if(!(await uiConfirm('Reset hasil ' + (stage.name || 'sesi') + '? Sesi kembali siap dijalankan.',{title:'Reset hasil sesi?',okLabel:'Reset hasil',danger:true}))) return;
  DATA.eventBusy = true;
  try {
    await api('/api/event/reset', {event_id:event.id, stage_id:stage.id});
    sesi = await segarkanSesi();
    DATA.activeEvent = null;
    await reloadCurrentEvent(true);
    DATA.eventTimingStage = stage.id;
    DATA.eventTimingRenderKey = '';
    renderAll();
    renderEventDetail();
    toast('Sesi direset');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function refreshEventTiming(force){
  const event = DATA.eventCurrent;
  if(!event) return;
  const pollEvent = async () => {
    const data = await api('/api/event?id=' + encodeURIComponent(event.id));
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || [];
    DATA.eventStandings = data.standings || [];
    DATA.eventQualifying = data.qualifying || [];
    DATA.activeEvent = data.active_event || DATA.activeEvent;
    DATA.eventStageSelected = data.event_stage?.stage_id || null;
    updateEventHeader();
    return data;
  };
  if(DATA.eventTab === 'timing'){
    const stage = eventTimingStage();
    const activeStage = DATA.activeEvent?.event_id === event.id
      ? String(DATA.activeEvent.stage_id) : '';
    const prestart = stage && stage.status === 'active' && sesi?.status === 'idle';
    const raceDone = stage && activeStage === String(stage.id) && sesi?.status === 'done';
    if((prestart || raceDone) && !DATA.eventDirty
        && Date.now() - (DATA.eventTimingPollAt || 0) > 1000){
      DATA.eventTimingPollAt = Date.now();
      try {
        await pollEvent();
        renderEventTiming(true);
      } catch(e) { /* polling best effort */ }
    }
    const fresh = eventTimingStage();
    if(fresh && ['saved','locked','published'].includes(String(fresh.status))
        && eventTimingResult(fresh)
        && DATA.eventStageLaps[fresh.id] === undefined
        && !DATA.eventStageLapsPending[fresh.id]){
      DATA.eventStageLapsPending[fresh.id] = true;
      try {
        const laps = await api('/api/event/stage-laps?event_id='
          + encodeURIComponent(event.id) + '&stage_id=' + encodeURIComponent(fresh.id));
        applyEventLapBoard(fresh.id, laps);
      } catch(e) {
        DATA.eventStageLaps[fresh.id] = [];
      } finally {
        DATA.eventStageLapsPending[fresh.id] = false;
        DATA.eventTimingRenderKey = '';
      }
    }
    renderEventTiming(!!force);
    await refreshEventCheckin();
  } else if(DATA.eventTab === 'peserta'){
    /* Listening check-in updates race_checkin_at on the server; refresh the
       table while the sensor is armed so the operator sees arrivals live. */
    if(DATA.eventCheckin && !DATA.eventDirty
        && Date.now() - (DATA.eventCheckinPollAt || 0) > 2200){
      DATA.eventCheckinPollAt = Date.now();
      try {
        await pollEvent();
        renderEventPeserta();
        renderEventSesi();
      } catch(e) { /* polling best effort */ }
    }
    await refreshEventCheckin();
  }
}
async function handleEventPracticeAutoEnd(){
  /* Practice is not part of Events anymore. Kept for the old timer caller. */
}

/* ---------------------------------------------------------------------------
   Event standings presentation.  The desktop app remains the scoring
   authority; these helpers only arrange the saved results the same way the
   public website does: class chips, complete per-round tables, a points
   matrix, charts and the classification rules.
   ------------------------------------------------------------------------ */
const EVENT_CHART_COLORS = ['#6db3ff', '#ffb866', '#55e6b8', '#c79bff',
  '#ff7f9f', '#ffe066', '#76dcff', '#ff9f6e'];
const EVENT_TIEBREAK_HINT = {
  points: 'Poin terendah dari satu ronde yang dihitung.',
  second_points: 'Poin terendah kedua dari ronde yang dihitung.',
  third_points: 'Poin terendah ketiga dari ronde yang dihitung.',
  best_round_time: 'Lap dan waktu tempuh pada ronde dengan hasil terbaik.',
  second_round_time: 'Lap dan waktu tempuh pada ronde terbaik kedua.',
  best_finish: 'Posisi finis paling depan di ronde yang dihitung.',
  best_finish_time: 'Waktu finis dari posisi finis terbaik.',
  second_finish_time: 'Waktu finis dari posisi finis terbaik kedua.',
  wins: 'Jumlah kemenangan di ronde yang dihitung.',
  seed: 'Urutan awal dari pendaftaran atau kualifikasi.',
  best_lap: 'Satu lap tercepat sepanjang ronde yang dihitung.',
  second_best_lap: 'Lap tercepat kedua.',
  third_best_lap: 'Lap tercepat ketiga.'
};
const EVENT_DEFAULT_TIEBREAK = {
  qualifying: ['points', 'second_points', 'third_points', 'best_round_time',
    'second_round_time', 'best_lap', 'second_best_lap', 'third_best_lap', 'seed'],
  final: ['best_finish', 'best_finish_time', 'second_finish_time', 'wins', 'seed']
};

function eventStandingsEnabledPhases(format){
  return ((format && format.phases) || []).filter(phase =>
    phase && phase.enabled !== false);
}
function eventStandingsPhase(format, kind){
  return eventStandingsEnabledPhases(format).find(phase =>
    phase.kind === kind) || null;
}
function eventStandingsKindPhase(event, kind){
  return eventStandingsPhase(event && event.format, kind);
}
function eventIsBumpUp(phase){
  return phase?.kind === 'final' && Boolean(phase?.bump_up?.enabled);
}
function eventRoundCode(kind, round, group, phase){
  if(kind === 'final' && eventIsBumpUp(phase))
    return 'F' + String(group || 'A').toUpperCase();
  if(kind === 'qualifying') return 'Q' + (Number(round) || 1);
  return 'F' + (Number(round) || 1);
}
function eventRoundLabel(kind, round, group, phase){
  if(kind === 'final' && eventIsBumpUp(phase))
    return 'Final ' + String(group || 'A').toUpperCase();
  if(kind === 'qualifying') return 'Kualifikasi ' + (Number(round) || 1);
  return 'Final ' + (Number(round) || 1);
}
function eventRankBasis(rank){
  if(rank === 'best') return 'best';
  if(rank === 'top3') return 'top3';
  if(rank === 'top5') return 'top5';
  if(rank === 'consecutive3') return 'consecutive3';
  if(rank === 'consecutive5') return 'consecutive5';
  return 'time';
}
function eventStandingsMode(kind, phase){
  return kind === 'qualifying' ? eventClassificationMode(phase) : 'points_drop';
}
function eventStandingsTimeMode(mode){
  return mode === 'best_result';
}
function eventStandingsModeShort(mode){
  return mode === 'best_result' ? '1 hasil terbaik' : 'Poin + drop terburuk';
}
function eventStandingsModeLabel(mode, phase){
  if(mode === 'best_result'){
    const rank = EVENT_RANK_LABEL[evRank(phase?.rank)] || EVENT_RANK_LABEL.result;
    return '1 hasil terbaik · ' + rank;
  }
  return 'Poin + drop terburuk';
}
function eventStandingsModeHint(mode, phase){
  if(mode === 'best_result'){
    const rank = EVENT_RANK_LABEL[evRank(phase?.rank)] || EVENT_RANK_LABEL.result;
    return `Satu ronde terbaik per pembalap, diurutkan dengan Peringkat preset: ${rank}. Drop dan poin tidak dipakai.`;
  }
  return 'Total poin dari ronde yang dihitung setelah drop terburuk.';
}
function eventStandingsRankMetricText(row, rank){
  if(!row) return '—';
  const status = String(row.status || '').toUpperCase();
  if(['DNS', 'DNQ'].includes(status)) return '—';
  const key = evRank(rank);
  if(key === 'best') return fmtLap(row.best_ms);
  if(key === 'top3') return fmtLap(row.top3_ms);
  if(key === 'top5') return fmtLap(row.top5_ms);
  if(key === 'consecutive3') return fmtLap(row.consecutive_ms ?? row.consecutive3_ms);
  if(key === 'consecutive5') return fmtLap(row.consecutive5_ms);
  return fmtLap(row.total_ms);
}
function eventStandingsRankNumeric(row, rank){
  if(!row) return null;
  const status = String(row.status || '').toUpperCase();
  if(['DNS', 'DNQ'].includes(status)) return null;
  const key = evRank(rank);
  const field = key === 'best' ? 'best_ms'
    : key === 'top3' ? 'top3_ms'
      : key === 'top5' ? 'top5_ms'
        : key === 'consecutive3' ? 'consecutive_ms'
          : key === 'consecutive5' ? 'consecutive5_ms' : 'total_ms';
  const value = Number(row[field] ?? (key === 'consecutive3' ? row.consecutive3_ms : null));
  return Number.isFinite(value) && value > 0 ? value : null;
}
function eventClassificationRules(event, kind){
  const phase = eventStandingsKindPhase(event, kind);
  if(!phase) return null;
  const classificationMode = eventStandingsMode(kind, phase);
  const timeMode = eventStandingsTimeMode(classificationMode);
  const points = phase.points || {};
  const winner = Number(points.winner ?? 0);
  const table = Array.isArray(points.table) ? points.table : [];
  const direction = eventPointsDirection(points);
  const low = direction !== 'high';
  const tablePreview = table.length
    ? table.slice(0, 6).join(', ') + (table.length > 6 ? ', …' : '') : '';
  const dnqMode = points.dnq_mode === 'penalty' ? 'penalty' : 'last';
  const dnqPoints = dnqMode === 'penalty' ? Number(points.dnq_points ?? 0) : null;
  const dropWorst = Math.max(0, Number(phase.drop?.worst || 0));
  const tiebreak = eventEffectiveTiebreak(phase);
  const rank = evRank(phase.rank);
  const rankLabel = EVENT_RANK_LABEL[rank] || EVENT_RANK_LABEL.result;
  const includeDropped = classificationMode === 'points_drop'
    && dropWorst > 0 && !!phase.seed?.include_dropped;
  const pointHints = {
    points: low ? 'Poin terendah dari satu ronde yang dihitung.'
      : 'Poin tertinggi dari satu ronde yang dihitung.',
    second_points: low ? 'Poin terendah kedua dari ronde yang dihitung.'
      : 'Poin tertinggi kedua dari ronde yang dihitung.',
    third_points: low ? 'Poin terendah ketiga dari ronde yang dihitung.'
      : 'Poin tertinggi ketiga dari ronde yang dihitung.'
  };
  const primaryCriterion = timeMode ? {
    key: 'total',
    label: 'Hasil terbaik · ' + rankLabel,
    hint: `Satu ronde terbaik per pembalap, diurutkan dengan Peringkat preset: ${rankLabel}.`
  } : {
    key: 'total',
    label: 'Total poin',
    hint: table.length
      ? `Tabel kustom ${tablePreview}. ${low ? 'Total kecil menang.' : 'Total besar menang.'}`
      : `Jumlah poin dari hasil yang dihitung. ${low ? 'Makin kecil makin baik.' : 'Makin besar makin baik.'}`
  };
  const criteria = [primaryCriterion, ...tiebreak.map(key => ({
    key,
    label: EVENT_TIEBREAK_LABEL[key] || String(key).replace(/_/g, ' '),
    hint: (includeDropped ? 'Termasuk hasil yang di-drop. ' : '')
      + (pointHints[key] || EVENT_TIEBREAK_HINT[key] || '')
  }))];
  const staggerGap = Number(phase.stagger_gap_ms || 10000);
  return {
    phase,
    kind,
    name: phase.name || eventPhaseKindLabel(kind),
    rank,
    rankLabel,
    rankBasis: eventRankBasis(phase.rank),
    classificationMode,
    timeMode,
    classificationLabel: eventStandingsModeLabel(classificationMode, phase),
    modeLabel: eventStandingsModeShort(classificationMode),
    modeHint: eventStandingsModeHint(classificationMode, phase),
    winner,
    direction,
    pointsText: timeMode
      ? '1 hasil terbaik · ' + rankLabel
      : table.length
        ? `Tabel kustom (${low ? 'poin kecil menang' : 'poin besar menang'}): ${tablePreview}`
        : `P1 = ${winner}, P2 = 2, P3 = 3, dst.`,
    dnqMode,
    dnqPoints,
    dnqText: timeMode
      ? 'DNS/DNQ = posisi terakhir'
      : dnqMode === 'penalty'
        ? `DNS/DNQ = ${dnqPoints} poin`
        : 'DNS/DNQ = poin posisi terakhir',
    dropWorst,
    dropText: timeMode
      ? 'Tanpa drop'
      : dropWorst > 0
        ? `${dropWorst} hasil terburuk dibuang`
        : 'Semua hasil dihitung',
    criteria,
    tiebreakText: criteria.map(item => item.label).join(' → '),
    bumpUp: eventIsBumpUp(phase),
    bumpCount: Number(phase.bump_up?.count || 0),
    startMode: phase.start_mode === 'staggered' ? 'staggered' : 'grid',
    staggerGapMs: staggerGap,
    startText: phase.start_mode === 'staggered'
      ? phase.stagger_mode === 'auto'
        ? `Bergiliran otomatis · ${Math.round(staggerGap / 1000)} detik`
        : 'Bergiliran manual'
      : 'Grid',
    sessions: Number(phase.sessions || 0),
    groupCount: Number(phase.groups?.count || 0)
  };
}
function eventSafePosition(value){
  const number = Number(value);
  return Number.isFinite(number) && number > 0 && number < 100000000
    ? number : null;
}
function eventStageResultMap(){
  const map = {};
  (DATA.eventResults || []).forEach(result => {
    if(result && result.stage_id != null) map[String(result.stage_id)] = result;
  });
  return map;
}
function eventStandingsSummaryIndex(kind){
  const source = kind === 'qualifying'
    ? (DATA.eventQualifying || []) : (DATA.eventStandings || []);
  const index = new Map();
  source.forEach(row => {
    (row.results || row.rounds || []).forEach(round => {
      if(!round || !row.entry_id) return;
      const entryId = String(row.entry_id);
      if(round.stage_id) index.set(String(round.stage_id) + ':' + entryId, round);
      if(round.round != null)
        index.set('round:' + String(round.round) + ':' + entryId, round);
    });
  });
  return index;
}
function eventStandingsRoundRow(stage, raw, summaries, bump, synthetic){
  const hasStage = stage && stage.id != null && String(stage.id) !== '';
  const stageId = hasStage ? String(stage.id) : '';
  const entryId = String(raw.entry_id || '');
  const roundNo = Number(stage?.round || raw.round) || 0;
  const summary = (stageId ? summaries.get(stageId + ':' + entryId) : null)
    || (roundNo ? summaries.get('round:' + roundNo + ':' + entryId) : null)
    || {};
  const position = eventSafePosition(summary.position ?? raw.position);
  const scored = eventSafePosition(summary.scored_position ?? raw.scored_position)
    || position;
  const display = bump ? position : (scored || position);
  const status = String((summary.status ?? raw.status)
    || (synthetic ? 'DNS' : 'FIN')).toUpperCase();
  return {
    ...raw,
    ...summary,
    stage_id: summary.stage_id !== undefined
      ? (summary.stage_id ? String(summary.stage_id) : '') : stageId,
    stage_name: stage?.name || '',
    stage_sequence: Number(stage?.sequence) || 0,
    round: roundNo,
    group: String(summary.group ?? raw.group ?? stage?.group ?? ''),
    kind: stage?.kind || raw.kind,
    class_id: String(stage?.class_id || raw.class_id || ''),
    entry_id: entryId,
    position: position || null,
    scored_position: scored || null,
    display_position: display || null,
    points: Number(summary.points ?? raw.points ?? 0),
    dropped: Boolean(summary.dropped ?? raw.dropped),
    counted: summary.counted !== undefined ? Boolean(summary.counted)
      : !Boolean(summary.dropped ?? raw.dropped),
    best_round: Boolean(summary.best_round ?? raw.best_round),
    classification_mode: summary.classification_mode || raw.classification_mode || '',
    status,
    best_ms: summary.best_ms ?? raw.best_ms ?? null,
    total_ms: summary.total_ms ?? raw.total_ms ?? null,
    laps: summary.laps ?? raw.laps ?? 0,
    top3_ms: summary.top3_ms ?? raw.top3_ms ?? null,
    top5_ms: summary.top5_ms ?? raw.top5_ms ?? null,
    consecutive_ms: summary.consecutive_ms ?? raw.consecutive_ms ?? null,
    consecutive5_ms: summary.consecutive5_ms ?? raw.consecutive5_ms ?? null
  };
}
function eventRoundGroups(event, classId, kind){
  const phase = eventStandingsKindPhase(event, kind);
  if(!phase) return [];
  const stages = (event.stages || []).filter(stage =>
    String(stage.kind || eventPhaseById(event, stage.phase_id)?.kind || '')
      === kind
    && String(stage.class_id || '') === String(classId));
  if(!stages.length) return [];
  const summaries = eventStandingsSummaryIndex(kind);
  const stored = eventStageResultMap();
  const bump = eventIsBumpUp(phase);
  const direction = eventPointsDirection(phase.points);
  const groupLabels = new Set(stages.map(stage => String(stage.group || 'A')));
  const groupedFinal = kind === 'final' && (bump || groupLabels.size > 1);

  function rowsFor(stageList){
    const rows = [];
    let resultStages = 0;
    stageList.forEach(stage => {
      const stageId = String(stage.id);
      const storedResult = stored[stageId];
      const hasResult = Object.prototype.hasOwnProperty.call(stored, stageId);
      if(hasResult) resultStages += 1;
      const present = new Set();
      ((storedResult && storedResult.rows) || []).forEach(raw => {
        present.add(String(raw.entry_id || ''));
        rows.push(eventStandingsRoundRow(stage, raw, summaries, bump, false));
      });
      if(hasResult){
        (stage.entry_ids || []).forEach(entryId => {
          if(present.has(String(entryId))) return;
          rows.push(eventStandingsRoundRow(stage, {entry_id: String(entryId)},
            summaries, bump, true));
        });
      }
    });
    if(kind === 'qualifying'){
      const roundNos = new Set(stageList.map(stage => Number(stage.round) || 1));
      const source = DATA.eventQualifying || [];
      source.filter(row => String(row.class_id) === String(classId))
        .forEach(row => {
          (row.results || row.rounds || []).forEach(round => {
            if(!round || round.stage_id) return;
            const roundNo = Number(round.round);
            if(!roundNos.has(roundNo)) return;
            const entryId = String(row.entry_id || '');
            if(!entryId) return;
            if(rows.some(item => String(item.entry_id) === entryId
                && Number(item.round) === roundNo)) return;
            const template = stageList.find(stage =>
              Number(stage.round) === roundNo) || stageList[0] || {round:roundNo};
            rows.push(eventStandingsRoundRow({...template, id:null},
              {entry_id:entryId, round:roundNo, status:'DNS'},
              summaries, false, true));
          });
        });
    }
    rows.sort((a, b) =>
      (a.display_position || 100000000) - (b.display_position || 100000000)
      || (direction === 'high'
        ? (Number(b.points) || 0) - (Number(a.points) || 0)
        : (Number(a.points) || 0) - (Number(b.points) || 0))
      || String(a.entry_id || '').localeCompare(String(b.entry_id || '')));
    return {
      rows,
      resultStages,
      groups:[...new Set(rows.map(row => row.group).filter(Boolean))]
    };
  }

  function roundSummary(stageList, meta){
    const sorted = [...stageList].sort((a, b) =>
      (Number(a.round) || 0) - (Number(b.round) || 0)
      || (Number(a.sequence) || 0) - (Number(b.sequence) || 0));
    const built = rowsFor(sorted);
    const everySaved = sorted.length && sorted.every(stage =>
      ['saved', 'locked', 'published'].includes(String(stage.status || '')));
    return {
      ...meta,
      stages: sorted,
      stageIds: sorted.map(stage => String(stage.id)),
      rows: built.rows,
      hasResults: built.resultStages > 0,
      status: everySaved ? 'saved' : built.resultStages ? 'live' : 'planned',
      groups: built.groups
    };
  }

  if(groupedFinal){
    const byGroup = new Map();
    stages.forEach(stage => {
      const group = String(stage.group || 'A');
      if(!byGroup.has(group)) byGroup.set(group, []);
      byGroup.get(group).push(stage);
    });
    return [...byGroup.entries()].map(([group, list]) => {
      const sorted = [...list].sort((a, b) =>
        (Number(a.round) || 0) - (Number(b.round) || 0)
        || (Number(a.sequence) || 0) - (Number(b.sequence) || 0));
      const rounds = bump ? [] : [...new Set(sorted.map(stage =>
        Number(stage.round) || 1))].sort((a, b) => a - b).map(roundNo => {
        const roundStages = sorted.filter(stage =>
          (Number(stage.round) || 1) === roundNo);
        return roundSummary(roundStages, {
          key:'r:' + roundNo,
          round:roundNo,
          group,
          bump:false,
          shortLabel:eventRoundCode(kind, roundNo, group, phase),
          label:eventRoundLabel(kind, roundNo, group, phase)
        });
      });
      const label = bump
        ? eventRoundLabel(kind, 1, group, phase)
        : 'Grup ' + group;
      const built = roundSummary(sorted, {
        key:'g:' + group,
        round:bump ? 1 : 0,
        group,
        bump,
        shortLabel:label,
        label,
        rounds
      });
      if(rounds.length){
        built.rows = rounds.flatMap(round => round.rows);
        built.hasResults = rounds.some(round => round.hasResults);
        built.status = rounds.every(round => round.status === 'saved')
          ? 'saved' : built.hasResults ? 'live' : 'planned';
        built.groups = [...new Set(built.rows.map(row => row.group).filter(Boolean))];
      }
      return built;
    }).sort((a, b) =>
      (Number(a.stages[0]?.sequence) || 0) - (Number(b.stages[0]?.sequence) || 0)
      || String(a.shortLabel).localeCompare(String(b.shortLabel)));
  }

  const rounds = new Map();
  stages.forEach(stage => {
    const round = Number(stage.round) || 1;
    const key = 'r:' + round;
    if(!rounds.has(key)) rounds.set(key, []);
    rounds.get(key).push(stage);
  });
  return [...rounds.entries()].map(([key, list]) => {
    const roundNo = Number(list[0]?.round) || 1;
    return roundSummary(list, {
      key,
      round:roundNo,
      group:'',
      bump,
      shortLabel:eventRoundCode(kind, roundNo, '', phase),
      label:eventRoundLabel(kind, roundNo, '', phase)
    });
  }).sort((a, b) =>
    (Number(a.stages[0]?.sequence) || 0) - (Number(b.stages[0]?.sequence) || 0)
    || String(a.shortLabel).localeCompare(String(b.shortLabel)));
}
function eventBuildColumns(phase, groups){
  if(!groups.length) return [];
  if(eventIsBumpUp(phase)){
    return [{
      key: 'final',
      label: 'Final',
      shortLabel: 'Final',
      stageIds: groups.flatMap(group => group.stageIds),
      groups: groups.map(group => group.key)
    }];
  }
  if(phase?.kind === 'final' && groups.some(group =>
    (group.rounds || []).length)){
    // A non-bump-up final with several groups has one column per leg. Every
    // group's stage in that leg feeds the same column, while the group label
    // stays on the driver row and group order stays A → B → C.
    const byRound = new Map();
    groups.forEach(group => {
      (group.rounds || []).forEach(round => {
        const roundNo = Number(round.round) || 1;
        if(!byRound.has(roundNo)){
          byRound.set(roundNo, {
            key: round.key,
            label: round.label,
            shortLabel: round.shortLabel,
            round: roundNo,
            stageIds: []
          });
        }
        byRound.get(roundNo).stageIds.push(...(round.stageIds || []));
      });
    });
    return [...byRound.values()].sort((a, b) => a.round - b.round);
  }
  return groups.map(group => ({
    key: group.key,
    label: group.label,
    shortLabel: group.shortLabel,
    stageIds: group.stageIds,
    round: group.round,
    group: group.group
  }));
}
function eventBuildMatrix(standings, columns, stageMap, direction = 'low', timeMode = false){
  const rows = (standings || []).map(row => {
    const results = row.results || row.rounds || [];
    const cells = {};
    columns.forEach(column => {
      const matches = results
        .filter(round => column.stageIds.includes(String(round.stage_id)))
        .sort((a, b) =>
          (eventSafePosition(a.scored_position ?? a.position) || 100000000)
          - (eventSafePosition(b.scored_position ?? b.position) || 100000000));
      const cell = matches[0];
      cells[column.key] = cell ? {
        stage_id: String(cell.stage_id || ''),
        points: cell.points !== null && cell.points !== undefined
          ? Number(cell.points) : null,
        dropped: Boolean(cell.dropped),
        counted: cell.counted !== undefined ? Boolean(cell.counted)
          : !Boolean(cell.dropped),
        best_round: Boolean(cell.best_round),
        position: eventSafePosition(cell.scored_position ?? cell.position),
        group_position: eventSafePosition(cell.position),
        status: cell.status || '',
        best_ms: cell.best_ms ?? null,
        total_ms: cell.total_ms ?? null,
        laps: cell.laps ?? null,
        top3_ms: cell.top3_ms ?? null,
        top5_ms: cell.top5_ms ?? null,
        consecutive_ms: cell.consecutive_ms ?? null,
        consecutive5_ms: cell.consecutive5_ms ?? null,
        group: stageMap.get(String(cell.stage_id))?.group || ''
      } : null;
    });
    const counted = Object.values(cells).filter(cell =>
      cell && !cell.dropped && Number.isFinite(cell.points));
    const points = row.points !== null && row.points !== undefined
      ? Number(row.points)
      : counted.reduce((sum, cell) => sum + cell.points, 0);
    const bestResult = results.find(item => item && item.best_round) || null;
    return {
      ...row,
      cells,
      officialPosition: eventSafePosition(row.position) || 0,
      points,
      best_result: bestResult,
      group: row.group
        || Object.values(cells).find(cell => cell?.group)?.group || '',
      tier: row.tier ?? null
    };
  }).sort((a, b) =>
    (a.officialPosition || 100000000) - (b.officialPosition || 100000000));
  const leader = rows.length
    ? (direction === 'high'
      ? Math.max(...rows.map(row => row.points))
      : Math.min(...rows.map(row => row.points))) : 0;
  rows.forEach(row => {
    row.gap = direction === 'high' ? leader - row.points : row.points - leader;
  });
  return rows;
}
function eventStandingsBestRoundOf(row){
  const results = row?.results || row?.rounds || [];
  const direct = results.find(item => item && item.best_round);
  if(direct) return direct;
  const key = Array.isArray(row?.best_round_time) ? row.best_round_time : null;
  if(!key) return null;
  const laps = Number(key[0]) < 0 ? -Number(key[0]) : Number(key[0]) || 0;
  return {laps, total_ms:key[1], best_ms:key[2],
    stage_id:row.best_round_stage_id || ''};
}
function eventStandingsStageCode(event, stageId){
  if(!stageId) return '';
  const stage = (event?.stages || []).find(item =>
    String(item.id) === String(stageId));
  if(!stage) return '';
  const phase = eventPhaseById(event, stage.phase_id);
  return eventRoundCode(stage.kind || phase?.kind, stage.round,
    stage.group, phase);
}
function eventStandingsModel(event, classId, kind){
  if(!event || !kind) return null;
  const phase = eventStandingsKindPhase(event, kind);
  if(!phase) return null;
  const source = kind === 'qualifying'
    ? (DATA.eventQualifying || []) : (DATA.eventStandings || []);
  let standings = source.filter(row =>
    String(row.class_id) === String(classId));
  if(kind !== 'qualifying' && phase.id){
    const matching = standings.filter(row => row.phase_id == null
      || String(row.phase_id) === String(phase.id));
    if(matching.length) standings = matching;
    else if(kind === 'final'
        && standings.some(row => row.phase_id != null)) standings = [];
  }
  const groups = eventRoundGroups(event, classId, kind);
  const columns = eventBuildColumns(phase, groups);
  const classificationMode = eventStandingsMode(kind, phase);
  const timeMode = eventStandingsTimeMode(classificationMode);
  const direction = eventPointsDirection(phase.points);
  const stageMap = new Map((event.stages || []).map(stage =>
    [String(stage.id), stage]));
  const matrix = eventBuildMatrix(standings, columns, stageMap, direction, timeMode);
  const groupedFinal = kind === 'final' && !eventIsBumpUp(phase)
    && groups.length > 1
    && groups.every(group => String(group.key).startsWith('g:'));
  const groupModels = {};
  if(groupedFinal){
    groups.forEach(group => {
      const roundColumns = (group.rounds || []).map(round => ({
        key: round.key,
        label: round.label,
        shortLabel: round.shortLabel,
        stageIds: round.stageIds,
        round: round.round,
        group: group.group
      }));
      const rowGroup = row => String(row.group
        || (row.results || row.rounds || []).find(item => item?.group)?.group
        || '');
      const groupStandings = standings.filter(row =>
        rowGroup(row) === String(group.group));
      // Each group is its own classification: group_position is the official
      // rank inside the group; the Event position stays untouched.
      const groupMatrix = eventBuildMatrix(groupStandings, roundColumns,
        stageMap, direction, timeMode);
      groupMatrix.forEach(row => {
        row.eventPosition = eventSafePosition(row.position) || null;
        row.officialPosition = eventSafePosition(row.group_position)
          || eventSafePosition(row.position) || row.officialPosition;
      });
      groupMatrix.sort((a, b) =>
        (a.officialPosition || 100000000) - (b.officialPosition || 100000000));
      const groupLeader = groupMatrix.length
        ? (direction === 'high'
          ? Math.max(...groupMatrix.map(row => row.points))
          : Math.min(...groupMatrix.map(row => row.points))) : 0;
      groupMatrix.forEach(row => {
        row.gap = direction === 'high'
          ? groupLeader - row.points : row.points - groupLeader;
      });
      groupModels[String(group.group)] = {
        group: String(group.group),
        label: group.label,
        columns: roundColumns,
        matrix: groupMatrix,
        groupSize: groupMatrix.length
      };
    });
  }
  return {
    phase,
    kind,
    direction,
    classificationMode,
    timeMode,
    modeLabel: eventStandingsModeShort(classificationMode),
    modeHint: eventStandingsModeHint(classificationMode, phase),
    rules: eventClassificationRules(event, kind),
    groups,
    columns,
    matrix,
    groupedFinal,
    groupViewAvailable: groupedFinal,
    groupModels,
    available: matrix.length > 0 || groups.some(group => group.hasResults),
    hasSchedule: groups.length > 0,
    className: (event.classes || []).find(klass =>
      String(klass.id) === String(classId))?.name || ''
  };
}
function eventPhaseHasAllResults(event, phase){
  if(!event || !phase) return false;
  const stages = (event.stages || []).filter(stage =>
    String(stage.phase_id) === String(phase.id));
  if(!stages.length) return false;
  const stored = eventStageResultMap();
  return stages.every(stage =>
    Object.prototype.hasOwnProperty.call(stored, String(stage.id)));
}
function eventStandingsEventFinished(event){
  const stages = event.stages || [];
  if(!stages.length) return false;
  const stored = eventStageResultMap();
  return stages.every(stage =>
    Object.prototype.hasOwnProperty.call(stored, String(stage.id)));
}
function eventStandingsSortEmpty(value){
  return value === null || value === undefined || value === ''
    || (typeof value === 'number' && !Number.isFinite(value));
}
function eventStandingsCompare(a, b){
  if(typeof a === 'number' && typeof b === 'number') return a - b;
  return String(a).localeCompare(String(b), 'id',
    {numeric: true, sensitivity: 'base'});
}
function eventStandingsApplySort(rows, sort, accessors){
  if(!sort || !sort.key || !accessors[sort.key]) return rows;
  const direction = sort.dir === 'desc' ? -1 : 1;
  return [...rows].sort((a, b) => {
    const av = accessors[sort.key](a);
    const bv = accessors[sort.key](b);
    const aEmpty = eventStandingsSortEmpty(av);
    const bEmpty = eventStandingsSortEmpty(bv);
    if(aEmpty || bEmpty) return aEmpty && bEmpty ? 0 : aEmpty ? 1 : -1;
    const compared = eventStandingsCompare(av, bv);
    if(compared) return compared * direction;
    return (eventSafePosition(a.display_position ?? a.officialPosition) || 100000000)
      - (eventSafePosition(b.display_position ?? b.officialPosition) || 100000000);
  });
}
function eventStandingsStatusRank(status){
  const value = String(status || '').toUpperCase();
  if(value === 'FIN') return 0;
  if(value === 'DNF') return 1;
  if(value === 'DNQ') return 2;
  if(value === 'DNS') return 3;
  return 4;
}
function eventStandingsRankMetric(rank){
  if(rank === 'best') return 'best_ms';
  if(rank === 'top3') return 'top3_ms';
  if(rank === 'top5') return 'top5_ms';
  if(rank === 'consecutive3') return 'consecutive_ms';
  if(rank === 'consecutive5') return 'consecutive5_ms';
  return 'time';
}
function eventStandingsBehind(row, winner, rank){
  if(!row || !winner || row === winner) return null;
  const status = String(row.status || 'FIN').toUpperCase();
  if(!['FIN', 'DNF'].includes(status)) return null;
  const metric = eventStandingsRankMetric(rank);
  if(metric !== 'time'){
    const value = Number(row[metric]);
    const leader = Number(winner[metric]);
    if(Number.isFinite(value) && Number.isFinite(leader)
        && value > 0 && leader > 0)
      return {ms: Math.max(0, value - leader)};
    return null;
  }
  const laps = Number(row.laps) || 0;
  const leaderLaps = Number(winner.laps) || 0;
  if(leaderLaps > laps) return {laps: leaderLaps - laps};
  const total = Number(row.total_ms);
  const leaderTotal = Number(winner.total_ms);
  if(Number.isFinite(total) && Number.isFinite(leaderTotal))
    return {ms: Math.max(0, total - leaderTotal)};
  return null;
}
function eventStandingsBehindText(behind){
  if(!behind) return '—';
  if(behind.laps) return '+' + behind.laps + ' lap';
  if(Number.isFinite(behind.ms)) return '+' + fmtLap(behind.ms);
  return '—';
}
function eventStandingsAverageLap(row){
  const total = Number(row?.total_ms);
  const laps = Number(row?.laps);
  if(!Number.isFinite(total) || !Number.isFinite(laps)
      || total <= 0 || laps <= 0) return null;
  return total / laps;
}
function eventStandingsName(event, row){
  const entry = eventEntry(event, row?.entry_id);
  return entry?.nick || entry?.name
    || row?.nick || row?.name || row?.entry_id || 'Peserta';
}
function eventStandingsSplit(value){
  const text = String(value == null ? '' : value);
  const index = text.indexOf('|');
  return index < 0 ? [text, ''] : [text.slice(0, index), text.slice(index + 1)];
}
function eventStandingsBlockState(kind){
  if(!DATA.eventStandingsView)
    DATA.eventStandingsView = {classId:null, qualifyingOpen:false, blocks:{}};
  const view = DATA.eventStandingsView;
  view.blocks = view.blocks || {};
  const key = String(kind || 'final');
  if(!view.blocks[key]) view.blocks[key] = {};
  const block = view.blocks[key];
  if(block.roundKey == null) block.roundKey = '';
  if(block.groupKey == null) block.groupKey = '';
  if(block.standingsView !== 'group') block.standingsView = 'event';
  if(block.roundSort === undefined) block.roundSort = null;
  if(block.matrixSort === undefined) block.matrixSort = null;
  if(!block.chartTab) block.chartTab = 'heatmap';
  if(!block.heatmapMode) block.heatmapMode = 'position';
  if(block.showAll === undefined) block.showAll = false;
  return block;
}
function eventStandingsResetBlocks(){
  if(!DATA.eventStandingsView)
    DATA.eventStandingsView = {classId:null, qualifyingOpen:false, blocks:{}};
  DATA.eventStandingsView.blocks = {};
  DATA.eventStandingsView.qualifyingOpen = false;
  DATA.eventStandingsView.classId = null;
}
function eventStandingsAvailableClasses(event){
  const ids = new Set();
  (DATA.eventStandings || []).forEach(row => ids.add(String(row.class_id)));
  (DATA.eventQualifying || []).forEach(row => ids.add(String(row.class_id)));
  const stored = eventStageResultMap();
  (event.stages || []).forEach(stage => {
    if(stored[String(stage.id)]
        && (stored[String(stage.id)].rows || []).length)
      ids.add(String(stage.class_id));
  });
  const known = (event.classes || []).filter(klass =>
    ids.has(String(klass.id)));
  return known.length ? known : (event.classes || []);
}
function eventStandingsSortButton(scope, kind, key, label, sort, preferred, title){
  const active = sort && sort.key === key;
  const mark = active ? (sort.dir === 'desc' ? '▼' : '▲') : '';
  return `<button type="button" class="ev-std-sort${active ? ' on' : ''}"
    data-ev-std-${scope}-sort="${esc(kind)}|${esc(key)}"
    data-preferred="${preferred || 'asc'}"
    ${title ? `title="${esc(title)}"` : ''}>${esc(label)}<span>${mark}</span></button>`;
}
function eventStandingsSortNotice(scope, kind, sort, label){
  if(!sort) return '';
  return `<div class="ev-std-notice">
    <span>Urutan tampilan: <b>${esc(label)} ${sort.dir === 'desc' ? 'menurun' : 'menaik'}</b>.
      Posisi resmi tidak berubah.</span>
    <button type="button" class="ev-std-reset" data-ev-std-${scope}-reset="${esc(kind)}">Urutan resmi</button>
  </div>`;
}
function eventStandingsPosBadge(position){
  const value = eventSafePosition(position);
  const tone = value === 1 ? ' p1' : value === 2 ? ' p2' : value === 3 ? ' p3' : '';
  return `<span class="ev-std-pos${tone}">${value || '—'}</span>`;
}
function eventStandingsGroupBadge(group, bump, withPrefix){
  if(!group) return '<span class="ev-std-muted">—</span>';
  if(bump) return `<span class="event-tier">Final ${esc(group)}</span>`;
  return `<span class="ev-std-group">${esc(withPrefix ? 'Grup ' + group : group)}</span>`;
}
function eventStandingsStatusPill(status){
  const value = String(status || 'FIN').toUpperCase();
  return `<span class="ev-std-status ${value.toLowerCase()}">${esc(value)}</span>`;
}
function eventStandingsMetric(rules){
  const basis = rules?.rankBasis;
  if(basis === 'top3') return {key:'top3', label:'Top 3',
    accessor: row => Number(row.top3_ms) || null, render: row => fmtLap(row.top3_ms)};
  if(basis === 'top5') return {key:'top5', label:'Top 5',
    accessor: row => Number(row.top5_ms) || null, render: row => fmtLap(row.top5_ms)};
  if(basis === 'consecutive3') return {key:'consecutive3', label:'3 lap',
    accessor: row => Number(row.consecutive_ms) || null,
    render: row => fmtLap(row.consecutive_ms)};
  if(basis === 'consecutive5') return {key:'consecutive5', label:'5 lap',
    accessor: row => Number(row.consecutive5_ms) || null,
    render: row => fmtLap(row.consecutive5_ms)};
  return null;
}
function eventStandingsRoundCard(event, model, group, block){
  const rules = model.rules;
  const timeMode = Boolean(model.timeMode || rules?.timeMode);
  const mode = model.classificationMode || rules?.classificationMode || 'points_drop';
  const bestLabel = mode === 'best_result' ? 'Hasil terbaik' : 'Best';
  const metricColumn = eventStandingsMetric(rules);
  const rowGroups = new Set(group.rows.map(row => String(row.group || ''))
    .filter(Boolean));
  const showGroup = eventIsBumpUp(model.phase) || rowGroups.size > 1;
  const winner = group.rows.find(row =>
    ['FIN', 'DNF'].includes(String(row.status || '').toUpperCase()))
    || group.rows[0];
  const accessors = {
    name: row => eventStandingsName(event, row),
    group: row => row.group,
    laps: row => Number(row.laps) > 0 ? Number(row.laps) : null,
    time: row => Number(row.total_ms) > 0 ? Number(row.total_ms) : null,
    behind: row => {
      const behind = eventStandingsBehind(row, winner, rules?.rank);
      if(!behind) return row === winner ? 0 : null;
      return behind.laps ? 1000000000000 + behind.laps * 1000000 : behind.ms;
    },
    best: row => Number(row.best_ms) > 0 ? Number(row.best_ms) : null,
    avg: row => eventStandingsAverageLap(row),
    points: row => Number(row.points),
    status: row => eventStandingsStatusRank(row.status)
  };
  const sortLabels = {name:'Pembalap', group:'Grup', laps:'Lap', time:'Waktu',
    behind:'Selisih', best:'Best lap', avg:'Rata-rata', points:'Poin',
    status:'Status'};
  if(metricColumn){
    accessors[metricColumn.key] = metricColumn.accessor;
    sortLabels[metricColumn.key] = metricColumn.label;
  }
  const rows = eventStandingsApplySort(group.rows, block.roundSort, accessors);
  const basis = key => {
    if(rules?.rankBasis === 'best') return key === 'best';
    if(metricColumn) return key === metricColumn.key;
    return key === 'laps';
  };

  if(!group.hasResults){
    return `<section class="ev-std-card ev-std-emptyround">
      <span class="ev-std-empty-icon">⚑</span>
      <b>${esc(group.label)} belum dijalankan</b>
      <p>Hasil akan tampil otomatis setelah sesi disimpan dari aplikasi YurLaps.</p>
    </section>`;
  }

  const storedStages = eventStageResultMap();
  const lapDetailStage = stageId => {
    const id = String(stageId || '');
    if(!id || !storedStages[id]) return '';
    const stage = (event?.stages || []).find(item => String(item.id) === id);
    return stage && ['saved','locked','published'].includes(String(stage.status || ''))
      ? id : '';
  };
  const body = rows.map(row => {
    const behind = eventStandingsBehind(row, winner, rules?.rank);
    const position = eventSafePosition(row.display_position);
    const stageName = row.stage_name || '';
    const lapStageId = lapDetailStage(row.stage_id);
    const lapEntryId = String(row.entry_id || '');
    const lapAttrs = lapStageId && lapEntryId
      ? ` data-ev-sesi-stage="${esc(lapStageId)}" data-ev-sesi-entry="${esc(lapEntryId)}" tabindex="0" aria-label="Lihat lap dan statistik ${esc(eventStandingsName(event, row))}" title="Lihat lap dan statistik"`
      : '';
    return `<tr class="${position === 1 ? 'leader ' : ''}${row.best_round ? 'bestround' : ''}${lapAttrs ? ' ev-lap-row' : ''}"${lapAttrs}>
      <td class="ev-std-sticky-pos">${eventStandingsPosBadge(position)}</td>
      <td class="ev-std-sticky-name"><b>${esc(eventStandingsName(event, row))}</b>
        <small>${esc(stageName)}${row.best_round
          ? ` <em class="ev-std-bestmark">${esc(bestLabel)}</em>` : ''}</small></td>
      ${showGroup ? `<td>${eventStandingsGroupBadge(row.group, rules?.bumpUp, model.kind === 'final')}</td>` : ''}
      <td class="r">${Number(row.laps) > 0 ? Number(row.laps) : '—'}</td>
      <td class="r" title="${row.total_ms ? esc(row.total_ms + ' ms') : ''}">${fmtLap(row.total_ms)}</td>
      <td class="r">${eventStandingsBehindText(behind)}</td>
      <td class="r strong" title="${row.best_ms ? esc(row.best_ms + ' ms') : ''}">${fmtLap(row.best_ms)}</td>
      ${metricColumn ? `<td class="r">${metricColumn.render(row)}</td>` : ''}
      <td class="r">${fmtLap(eventStandingsAverageLap(row))}</td>
      ${timeMode ? '' : `<td class="r"><span class="ev-std-pts">${Number(row.points) || 0}</span></td>`}
      <td>${eventStandingsStatusPill(row.status)}</td>
      <td class="r"><button type="button" class="ev-std-open"
        data-ev-std-open-stage="${esc(row.stage_id)}"
        title="Buka ${esc(stageName || group.label)}"
        aria-label="Buka ${esc(stageName || group.label)}">↗</button></td>
    </tr>`;
  }).join('');

  const head = [
    '<th class="ev-std-sticky-pos">Pos</th>',
    `<th class="ev-std-sticky-name">${eventStandingsSortButton('round', model.kind, 'name', 'Pembalap', block.roundSort, 'asc')}</th>`,
    showGroup ? `<th>${eventStandingsSortButton('round', model.kind, 'group', 'Grup', block.roundSort, 'asc')}</th>` : '',
    `<th class="r">${eventStandingsSortButton('round', model.kind, 'laps', 'Lap', block.roundSort, 'desc', basis('laps') ? 'Dasar urutan ronde' : 'Jumlah lap')}</th>`,
    `<th class="r">${eventStandingsSortButton('round', model.kind, 'time', 'Waktu', block.roundSort, 'asc', 'Total waktu tempuh')}</th>`,
    `<th class="r">${eventStandingsSortButton('round', model.kind, 'behind', 'Selisih', block.roundSort, 'asc')}</th>`,
    `<th class="r">${eventStandingsSortButton('round', model.kind, 'best', 'Best lap', block.roundSort, 'asc', basis('best') ? 'Dasar urutan ronde' : 'Lap tercepat')}</th>`,
    metricColumn ? `<th class="r">${eventStandingsSortButton('round', model.kind, metricColumn.key, metricColumn.label, block.roundSort, 'asc', 'Dasar urutan ronde')}</th>` : '',
    `<th class="r">${eventStandingsSortButton('round', model.kind, 'avg', 'Rata-rata', block.roundSort, 'asc')}</th>`,
    timeMode ? '' : `<th class="r">${eventStandingsSortButton('round', model.kind, 'points', 'Poin', block.roundSort, 'asc')}</th>`,
    `<th>${eventStandingsSortButton('round', model.kind, 'status', 'Status', block.roundSort, 'asc')}</th>`,
    '<th class="r">Sesi</th>'
  ].filter(Boolean).join('');

  const note = [
    rules?.rankBasis === 'best'
      ? 'Urutan ronde memakai best lap.'
      : metricColumn
        ? `Urutan ronde memakai ${metricColumn.label.toLowerCase()}.`
        : 'Urutan ronde memakai jumlah lap, lalu waktu tempuh.',
    timeMode ? `Klasifikasi kualifikasi: ${rules?.classificationLabel || model.modeLabel}.` : ''
  ].filter(Boolean).join(' ');
  return `<section class="ev-std-card">
    <div class="ev-std-card-head">
      <div>
        <div class="ev-std-title-row"><h4>${esc(group.label)}</h4>
          ${group.group && !rules?.bumpUp
            ? `<span class="ev-std-group">Grup ${esc(group.group)}</span>` : ''}
          <span class="ev-std-count">${rows.length} driver</span>
          ${group.status === 'live' ? '<span class="ev-std-state live">LIVE</span>' : ''}</div>
        <p>${rowGroups.size > 1
          ? 'Klasifikasi ronde digabung dari semua grup.'
          : 'Klasifikasi ronde untuk grup ini.'} Klik baris driver untuk melihat lap dan statistik. Klik judul kolom untuk mengurutkan tampilan.</p>
      </div>
      <span class="ev-std-chip-soft">${esc(timeMode ? model.modeLabel : 'Poin ronde')}</span>
    </div>
    <div class="ev-std-card-body">
      ${eventStandingsSortNotice('round', model.kind, block.roundSort,
        sortLabels[block.roundSort?.key] || 'kolom')}
      <div class="ev-std-scroll">
        <table class="ev-std-table"><thead><tr>${head}</tr></thead>
          <tbody>${body}</tbody></table>
      </div>
      <p class="ev-std-footnote">${esc(note)}${rules?.startMode === 'staggered'
        ? ' Start bergiliran: waktu dihitung dari start masing-masing pembalap.' : ''}</p>
    </div>
  </section>`;
}
function eventStandingsPointsCard(event, model, block, options = {}){
  const timeMode = Boolean(model.timeMode || model.rules?.timeMode);
  const groupView = Boolean(options.groupView);
  const groupLabel = String(options.groupLabel || '');
  const showGroup = !groupView && (model.rules?.bumpUp
    || new Set(model.matrix.map(row => row.group).filter(Boolean)).size > 1);
  if(timeMode){
    const rank = model.rules?.rank || evRank(model.phase?.rank);
    const rankLabel = model.rules?.rankLabel || EVENT_RANK_LABEL[rank] || EVENT_RANK_LABEL.result;
    const accessors = {
      name: row => eventStandingsName(event, row),
      group: row => row.group,
      best: row => Number(row.best_lap) > 0 ? Number(row.best_lap) : null,
      bestRound: row => {
        const best = eventStandingsBestRoundOf(row);
        return eventStandingsRankNumeric(best, rank);
      }
    };
    const sortLabels = {name:'Pembalap', group:'Grup', best:'Best lap',
      bestRound:'Hasil terbaik'};
    model.columns.forEach(column => {
      accessors['col:' + column.key] = row =>
        row.cells?.[column.key]?.position ?? null;
      sortLabels['col:' + column.key] = column.label;
    });
    const rows = eventStandingsApplySort(model.matrix, block.matrixSort, accessors);
    const leader = model.matrix[0];
    const head = [
      '<th class="ev-std-sticky-pos">Pos</th>',
      `<th class="ev-std-sticky-name">${eventStandingsSortButton('matrix', model.kind, 'name', 'Pembalap', block.matrixSort, 'asc')}</th>`,
      showGroup ? `<th>${eventStandingsSortButton('matrix', model.kind, 'group', 'Grup', block.matrixSort, 'asc')}</th>` : '',
      ...model.columns.map(column =>
        `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'col:' + column.key, column.shortLabel, block.matrixSort, 'asc', 'Urutkan berdasarkan posisi ' + column.label)}</th>`),
      `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'bestRound', 'Hasil terbaik', block.matrixSort, 'asc', 'Nilai hasil terbaik menurut Peringkat preset')}</th>`,
      `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'best', 'Best lap', block.matrixSort, 'asc')}</th>`
    ].filter(Boolean).join('');
    const body = rows.map(row => {
      const best = eventStandingsBestRoundOf(row);
      const bestCode = eventStandingsStageCode(event,
        best?.stage_id || row.best_round_stage_id);
      const cells = model.columns.map(column => {
        const cell = row.cells?.[column.key];
        if(!cell) return '<td class="r"><span class="ev-std-empty-cell">—</span></td>';
        const metric = eventStandingsRankMetricText(cell, rank);
        const title = [
          column.label,
          cell.position ? 'P' + cell.position : null,
          cell.best_ms ? 'best ' + fmtLap(cell.best_ms) : null,
          cell.total_ms ? 'total ' + fmtLap(cell.total_ms) : null,
          cell.laps ? cell.laps + ' lap' : null,
          cell.best_round ? `Hasil terbaik klasifikasi (${rankLabel})` : null,
          cell.status || null
        ].filter(Boolean).join(' · ');
        return `<td class="r"><span class="ev-std-cell ev-std-timecell${cell.best_round ? ' best' : ''}${cell.counted ? '' : ' uncounted'}" title="${esc(title)}">
          <b>${cell.position ? 'P' + cell.position : '—'}</b>
          <small>${esc(metric)}</small>
          ${cell.best_round ? '<em class="ev-std-bestmark">Best</em>' : ''}
        </span></td>`;
      }).join('');
      return `<tr class="${row.officialPosition === 1 ? 'leader ' : ''}${best ? 'hasbest' : ''}">
        <td class="ev-std-sticky-pos">${eventStandingsPosBadge(row.officialPosition)}</td>
        <td class="ev-std-sticky-name"><b>${esc(eventStandingsName(event, row))}</b>
          ${row.officialPosition === 1
            ? '<small class="leader-label">Pemimpin klasifikasi</small>' : ''}
          ${best ? `<small class="ev-std-bestnote">${esc(bestCode || 'Hasil terbaik')}${' · ' + eventStandingsRankMetricText(best, rank)}</small>` : ''}</td>
        ${showGroup ? `<td>${eventStandingsGroupBadge(row.group, model.rules?.bumpUp, model.kind === 'final')}</td>` : ''}
        ${cells}
        <td class="r strong">${best ? esc(eventStandingsRankMetricText(best, rank)) : '—'}</td>
        <td class="r strong">${fmtLap(row.best_lap)}</td>
      </tr>`;
    }).join('');
    const leaderBest = leader ? eventStandingsBestRoundOf(leader) : null;
    const leaderValue = leaderBest
      ? eventStandingsRankMetricText(leaderBest, rank) : '—';
    return `<section class="ev-std-card">
      <div class="ev-std-card-head">
        <div>
          <div class="ev-std-title-row"><h4>Klasifikasi 1 Hasil Terbaik</h4>
            <span class="ev-std-state total">${esc(rankLabel)}</span></div>
          <p>${esc(model.modeLabel)}: satu hasil terbaik per pembalap, diurutkan dengan Peringkat preset. Poin dan drop tidak dipakai.</p>
        </div>
        <div class="ev-std-rulechips">
          <span class="ev-std-rulechip">${esc(model.rules?.pointsText || model.modeLabel)}</span>
          <span class="ev-std-rulechip">Tanpa drop</span>
        </div>
      </div>
      <div class="ev-std-card-body">
        ${eventStandingsSortNotice('matrix', model.kind, block.matrixSort,
          sortLabels[block.matrixSort?.key] || 'kolom')}
        <div class="ev-std-scroll">
          <table class="ev-std-table ev-std-matrix"><thead><tr>${head}</tr></thead>
            <tbody>${body}</tbody></table>
        </div>
        <div class="ev-std-legendline">
          <span><b>Best</b> = hasil terbaik yang menentukan klasifikasi.</span>
          <span><b>Posisi</b> = urutan pada ronde tersebut.</span>
          ${leader ? `<span><b>Pemimpin</b> = ${esc(eventStandingsName(event, leader))} · ${esc(leaderValue)}.</span>` : ''}
        </div>
      </div>
    </section>`;
  }
  const accessors = {
    name: row => eventStandingsName(event, row),
    group: row => row.group,
    total: row => Number(row.points),
    gap: row => Number(row.gap),
    wins: row => Number(row.wins || 0),
    best: row => Number(row.best_lap) > 0 ? Number(row.best_lap) : null,
    finish: row => Number(row.best_finish) || null
  };
  const sortLabels = {name:'Pembalap', group:'Grup', total:'Total poin',
    gap:'Gap', wins:'Menang', best:'Best lap', finish:'Finis terbaik'};
  model.columns.forEach(column => {
    accessors['col:' + column.key] = row =>
      row.cells?.[column.key]?.points ?? null;
    sortLabels['col:' + column.key] = column.label;
  });
  const rows = eventStandingsApplySort(model.matrix, block.matrixSort, accessors);
  const leader = model.matrix[0];

  const head = [
    '<th class="ev-std-sticky-pos">Pos</th>',
    `<th class="ev-std-sticky-name">${eventStandingsSortButton('matrix', model.kind, 'name', 'Pembalap', block.matrixSort, 'asc')}</th>`,
    showGroup ? `<th>${eventStandingsSortButton('matrix', model.kind, 'group', 'Grup', block.matrixSort, 'asc')}</th>` : '',
    ...model.columns.map(column =>
      `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'col:' + column.key, column.shortLabel, block.matrixSort, model.direction === 'high' ? 'desc' : 'asc', 'Urutkan berdasarkan poin ' + column.label)}</th>`),
    `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'total', 'Total', block.matrixSort, model.direction === 'high' ? 'desc' : 'asc')}</th>`,
    `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'gap', 'Gap', block.matrixSort, 'asc')}</th>`,
    `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'wins', 'Menang', block.matrixSort, 'desc')}</th>`,
    `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'best', 'Best lap', block.matrixSort, 'asc')}</th>`,
    `<th class="r">${eventStandingsSortButton('matrix', model.kind, 'finish', 'Finis', block.matrixSort, 'asc')}</th>`
  ].filter(Boolean).join('');

  const body = rows.map(row => {
    const cells = model.columns.map(column => {
      const cell = row.cells?.[column.key];
      if(!cell) return '<td class="r"><span class="ev-std-empty-cell">—</span></td>';
      const title = [
        column.label,
        cell.position ? 'P' + cell.position : null,
        `${cell.points ?? 0} poin`,
        cell.dropped ? 'drop' : null,
        cell.best_ms ? 'best ' + fmtLap(cell.best_ms) : null
      ].filter(Boolean).join(' · ');
      return `<td class="r"><span class="ev-std-cell${cell.dropped ? ' dropped' : ''}"
        title="${esc(title)}"><b>${cell.points ?? 0}</b>${cell.dropped
        ? '<em>drop</em>' : ''}</span></td>`;
    }).join('');
    return `<tr class="${row.officialPosition === 1 ? 'leader' : ''}">
      <td class="ev-std-sticky-pos">${eventStandingsPosBadge(row.officialPosition)}</td>
      <td class="ev-std-sticky-name"><b>${esc(eventStandingsName(event, row))}</b>
        ${row.officialPosition === 1
          ? `<small class="leader-label">${groupView ? 'Pemimpin grup' : 'Pemimpin klasemen'}</small>` : ''}</td>
      ${showGroup ? `<td>${eventStandingsGroupBadge(row.group, model.rules?.bumpUp, model.kind === 'final')}</td>` : ''}
      ${cells}
      <td class="r"><b class="ev-std-total">${row.points}</b></td>
      <td class="r">${row.gap ? '+' + row.gap : '—'}</td>
      <td class="r">${row.wins ?? 0}</td>
      <td class="r strong">${fmtLap(row.best_lap)}</td>
      <td class="r">${row.best_finish ? 'P' + row.best_finish : '—'}</td>
    </tr>`;
  }).join('');

  const cardTitle = 'Klasemen Poin' + (groupLabel ? ' · Grup ' + groupLabel : '');
  return `<section class="ev-std-card">
    <div class="ev-std-card-head">
      <div>
        <div class="ev-std-title-row"><h4>${esc(cardTitle)}</h4>
          <span class="ev-std-state total">TOTAL</span>
          ${groupView ? `<span class="ev-std-group">Grup ${esc(groupLabel)}</span>` : ''}</div>
        <p>${groupView
          ? 'Klasemen resmi grup: poin, drop, dan selisih dihitung di dalam grup. Juara grup mendapat poin juara.'
          : 'Poin tiap ronde, hasil yang dibuang, dan selisih ke pemimpin.'}</p>
      </div>
      <div class="ev-std-rulechips">
        ${groupView ? '<span class="ev-std-rulechip">Poin per grup</span>' : ''}
        ${model.rules?.pointsText ? `<span class="ev-std-rulechip">${esc(model.rules.pointsText)}</span>` : ''}
        ${model.rules?.dropText ? `<span class="ev-std-rulechip">${esc(model.rules.dropText)}</span>` : ''}
      </div>
    </div>
    <div class="ev-std-card-body">
      ${eventStandingsSortNotice('matrix', model.kind, block.matrixSort,
        sortLabels[block.matrixSort?.key] || 'kolom')}
      <div class="ev-std-scroll">
        <table class="ev-std-table ev-std-matrix"><thead><tr>${head}</tr></thead>
          <tbody>${body}</tbody></table>
      </div>
      <div class="ev-std-legendline">
        <span><b>Coret</b> = hasil terburuk yang tidak dihitung.</span>
        <span><b>Gap</b> = selisih poin ke ${groupView ? 'pemimpin grup' : 'pemimpin'}.</span>
        ${leader ? `<span><b>${groupView ? 'Pemimpin grup' : 'Pemimpin'}</b> = ${esc(eventStandingsName(event, leader))} · ${leader.points} poin.</span>` : ''}
      </div>
    </div>
  </section>`;
}
function eventStandingsChartNote(text){
  return `<div class="ev-std-chartnote"><p>${esc(text)}</p></div>`;
}
function eventCountingSum(points, dropWorst, direction = 'low'){
  const drop = Math.min(Math.max(0, dropWorst || 0),
    Math.max(0, points.length - 1));
  const sorted = direction === 'high'
    ? [...points].sort((a, b) => a - b)
    : [...points].sort((a, b) => b - a);
  return sorted.slice(drop).reduce((sum, value) => sum + value, 0);
}
function eventBuildPositionSeries(event, rows, columns){
  return {
    labels: columns.map(column => column.shortLabel),
    series: (rows || []).map(row => ({
      id: String(row.entry_id || ''),
      name: eventStandingsName(event, row),
      group: row.group || '',
      officialPosition: Number(row.officialPosition || row.position) || null,
      values: columns.map(column => {
        const cell = row.cells?.[column.key];
        return cell ? eventSafePosition(cell.position) : null;
      })
    }))
  };
}
function eventBuildPointsGapSeries(event, rows, columns, dropWorst, direction = 'low'){
  const complete = (rows || []).filter(row => columns.every(column => {
    const cell = row.cells?.[column.key];
    return cell && cell.points !== null && cell.points !== undefined
      && Number.isFinite(Number(cell.points));
  }));
  if(!complete.length) return null;
  const cumulative = complete.map(row => {
    const points = [];
    const values = [];
    columns.forEach(column => {
      points.push(Number(row.cells[column.key].points) || 0);
      values.push(eventCountingSum(points, dropWorst, direction));
    });
    return {row, values};
  });
  const leaders = columns.map((_, index) => direction === 'high'
    ? Math.max(...cumulative.map(item => item.values[index]))
    : Math.min(...cumulative.map(item => item.values[index])));
  return {
    labels: columns.map(column => column.shortLabel),
    series: cumulative.map(({row, values}) => ({
      id: String(row.entry_id || ''),
      name: eventStandingsName(event, row),
      group: row.group || '',
      officialPosition: Number(row.officialPosition || row.position) || null,
      values: values.map((value, index) => direction === 'high'
        ? leaders[index] - value
        : value - leaders[index])
    })),
    excluded: (rows || []).length - complete.length
  };
}
function eventBuildPaceSeries(event, rows, columns){
  const minima = columns.map(column => {
    const values = (rows || []).map(row =>
      Number(row.cells?.[column.key]?.best_ms))
      .filter(value => Number.isFinite(value) && value > 0);
    return values.length ? Math.min(...values) : null;
  });
  if(minima.every(value => value === null)) return null;
  return {
    labels: columns.map(column => column.shortLabel),
    series: (rows || []).map(row => ({
      id: String(row.entry_id || ''),
      name: eventStandingsName(event, row),
      group: row.group || '',
      officialPosition: Number(row.officialPosition || row.position) || null,
      values: columns.map((column, index) => {
        const best = Number(row.cells?.[column.key]?.best_ms);
        if(!Number.isFinite(best) || best <= 0 || !minima[index]) return null;
        return Math.max(0, best - minima[index]);
      })
    })),
    best: minima
  };
}
function eventStandingsLineChart(event, data, mode, meta){
  const series = (data.series || []).filter(item =>
    item.values.some(value => Number.isFinite(value)));
  if(!series.length)
    return eventStandingsChartNote('Belum ada data untuk digambarkan.');
  const W = 860, H = 300, left = 54, right = 18, top = 20, bottom = 42;
  const chartW = W - left - right;
  const chartH = H - top - bottom;
  const labels = data.labels || [];
  const values = series.flatMap(item => item.values)
    .filter(value => Number.isFinite(value));
  const maxValue = Math.max(mode === 'position' ? 2 : 1, ...values);
  const x = index => left + (labels.length === 1
    ? chartW / 2 : (index / Math.max(1, labels.length - 1)) * chartW);
  const y = value => mode === 'position'
    ? top + ((value - 1) / Math.max(1, maxValue - 1)) * chartH
    : top + (value / maxValue) * chartH;
  let ticks;
  if(mode === 'position'){
    ticks = [...new Set([1, Math.ceil(maxValue / 4),
      Math.ceil(maxValue / 2), Math.ceil((maxValue * 3) / 4), maxValue])]
      .filter(value => value >= 1);
  } else if(maxValue <= 6){
    ticks = Array.from({length: Math.ceil(maxValue) + 1}, (_, index) => index);
  } else {
    ticks = [0, maxValue / 4, maxValue / 2, maxValue * 3 / 4, maxValue];
  }
  const axisLabel = value => mode === 'position'
    ? 'P' + Math.round(value)
    : mode === 'points' ? String(Math.round(value)) : fmtLap(value);
  const unit = mode === 'position' ? 'Posisi'
    : mode === 'points' ? 'Selisih poin' : 'Selisih best lap';
  const caption = mode === 'position'
    ? 'Posisi pada klasifikasi tiap ronde. P1 paling atas.'
    : mode === 'points'
      ? `Selisih poin kumulatif ke pemimpin setelah tiap ronde. Drop diterapkan. 0 = pemimpin.${meta?.excluded ? ' ' + meta.excluded + ' pembalap tidak ditampilkan karena hasilnya belum lengkap.' : ''}`
      : 'Selisih best lap ke yang tercepat di ronde itu. 0 = tercepat.';
  const segments = valuesList => {
    const chunks = [];
    let current = [];
    valuesList.forEach((value, index) => {
      if(!Number.isFinite(value)){
        if(current.length) chunks.push(current);
        current = [];
        return;
      }
      current.push({x:x(index), y:y(value), value, index});
    });
    if(current.length) chunks.push(current);
    return chunks;
  };
  const grid = ticks.map(tick => `<g>
    <line x1="${left}" x2="${W - right}" y1="${y(tick)}" y2="${y(tick)}"
      stroke="rgba(255,255,255,.12)" stroke-dasharray="3 6" />
    <text x="${left - 8}" y="${y(tick) + 4}" text-anchor="end"
      font-size="11" fill="#94a3b8">${esc(axisLabel(tick))}</text>
  </g>`).join('');
  const xLabels = labels.map((label, index) =>
    `<text x="${x(index)}" y="${H - 12}" text-anchor="middle"
      font-size="11" fill="#94a3b8">${esc(label)}</text>`).join('');
  const lines = series.map((item, index) => {
    const color = EVENT_CHART_COLORS[index % EVENT_CHART_COLORS.length];
    const chunks = segments(item.values).map(chunk => chunk.length > 1
      ? `<polyline points="${chunk.map(point =>
          point.x.toFixed(1) + ',' + point.y.toFixed(1)).join(' ')}"
          fill="none" stroke="${color}" stroke-width="2.4"
          stroke-linecap="round" stroke-linejoin="round" />`
      : '').join('');
    const points = item.values.map((value, valueIndex) =>
      Number.isFinite(value) ? `<circle cx="${x(valueIndex)}"
        cy="${y(value)}" r="3.2" fill="#0b1b33" stroke="${color}"
        stroke-width="2"><title>${esc(item.name)} · ${esc(labels[valueIndex] || '')} · ${esc(axisLabel(value))}</title></circle>` : '').join('');
    return `<g>${chunks}${points}</g>`;
  }).join('');
  const legend = series.map((item, index) => `<span class="ev-std-legend-item">
    <i style="background:${EVENT_CHART_COLORS[index % EVENT_CHART_COLORS.length]}"></i>
    ${item.officialPosition ? `<em>P${item.officialPosition}</em>` : ''}${esc(item.name)}
  </span>`).join('');
  return `<div class="ev-std-linechart">
    <div class="ev-std-chart-meta"><span>${esc(unit)}</span>
      <span>${mode === 'position' ? '1 = terbaik' : '0 = terbaik'}</span></div>
    <svg viewBox="0 0 ${W} ${H}" class="ev-std-svg" role="img"
      aria-label="${esc(caption)}">${grid}${xLabels}${lines}</svg>
    <div class="ev-std-legend">${legend}</div>
    <p class="ev-std-chart-note">${esc(caption)}</p>
  </div>`;
}
function eventStandingsHeatmap(event, model, rows, block){
  const columns = model.columns;
  const timeMode = Boolean(model.timeMode || model.rules?.timeMode);
  const classificationMode = model.classificationMode || 'points_drop';
  const mode = !timeMode && block.heatmapMode === 'points' ? 'points' : 'position';
  const values = rows.flatMap(row => columns.map(column => {
    const cell = row.cells?.[column.key];
    const value = mode === 'position'
      ? Number(cell?.position) : Number(cell?.points);
    return Number.isFinite(value) && value > 0 ? value : null;
  })).filter(value => value !== null);
  const max = Math.max(mode === 'position' ? 2 : 1, ...values);
  const tileColor = cell => {
    if(!cell) return 'rgba(255,255,255,.035)';
    const value = mode === 'position'
      ? Number(cell.position) : Number(cell.points);
    if(!Number.isFinite(value)) return 'rgba(255,255,255,.035)';
    const ratio = mode === 'position'
      ? Math.min(1, Math.max(0, (value - 1) / Math.max(1, max - 1)))
      : Math.min(1, Math.max(0, value / max));
    const hue = 152 - 152 * ratio;
    return `hsl(${hue} 64% ${40 - ratio * 6}%)`;
  };
  const droppedTile = 'repeating-linear-gradient(135deg, transparent 0 5px, rgba(0,0,0,.22) 5px 7px)';
  const head = `<tr><th class="ev-std-heatname">Pembalap</th>
    ${columns.map(column => `<th>${esc(column.shortLabel)}</th>`).join('')}</tr>`;
  const body = rows.map((row, index) => {
    const cells = columns.map(column => {
      const cell = row.cells?.[column.key];
      if(!cell) return `<td class="ev-std-heattile"><span class="empty">—</span></td>`;
      const title = [
        column.label,
        cell.position ? 'P' + cell.position : null,
        timeMode ? '' : `${cell.points ?? 0} poin`,
        cell.best_ms ? 'best ' + fmtLap(cell.best_ms) : null,
        timeMode && cell.total_ms ? 'total ' + fmtLap(cell.total_ms) : null,
        cell.best_round ? 'Hasil terbaik klasifikasi' : null,
        !timeMode && cell.dropped ? 'drop' : null
      ].filter(Boolean).join(' · ');
      const outline = cell.best_round
        ? 'outline:2px solid #ffe066;outline-offset:-2px;'
        : (!timeMode && cell.dropped
          ? 'background-image:' + droppedTile + ';outline:1px solid rgba(255,255,255,.45);'
          : '');
      const small = timeMode
        ? eventStandingsRankMetricText(cell, model.rules?.rank)
        : (mode === 'position' ? (cell.points ?? 0) + ' pt' : 'P' + (cell.position || '—'));
      return `<td class="ev-std-heattile${cell.best_round ? ' best' : ''}" title="${esc(title)}"
        style="background-color:${tileColor(cell)};${outline}">
        <b>${mode === 'position' ? 'P' + (cell.position || '—') : (cell.points ?? 0)}</b>
        <small>${esc(small)}</small>
        ${cell.best_round ? '<em class="ev-std-bestmark">Best</em>' : ''}
      </td>`;
    }).join('');
    return `<tr><td class="ev-std-heatname">
      <span class="dot" style="background:${EVENT_CHART_COLORS[index % EVENT_CHART_COLORS.length]}"></span>
      <b>${esc(eventStandingsName(event, row))}</b>
      ${row.group ? `<small>${esc(row.group)}</small>` : ''}
    </td>${cells}</tr>`;
  }).join('');
  return `<div class="ev-std-heatmap">
    <div class="ev-std-heatmap-top">
      <div class="ev-std-toggle">
        <button type="button" class="${mode === 'position' ? 'on' : ''}"
          data-ev-std-heatmap="${esc(model.kind)}|position">Posisi</button>
        ${timeMode ? '' : `<button type="button" class="${mode === 'points' ? 'on' : ''}"
          data-ev-std-heatmap="${esc(model.kind)}|points">Poin</button>`}
      </div>
      <div class="ev-std-heatlegend"><span>Terbaik</span>
        <i></i><span>Terburuk</span>
        ${timeMode ? '<em class="best"></em><span>hasil terbaik</span>'
          : '<em></em><span>drop</span>'}</div>
    </div>
    <div class="ev-std-scroll">
      <table class="ev-std-heattable"><thead>${head}</thead><tbody>${body}</tbody></table>
    </div>
    <p>Warna mengikuti posisi di ronde tersebut.${timeMode
      ? ' Bingkai kuning menandai hasil terbaik yang menentukan klasifikasi.'
      : ' Coretan diagonal menandai hasil yang dibuang dari total.'}</p>
  </div>`;
}
function eventStandingsCharts(event, model, block){
  const columns = model.columns || [];
  const rows = block.showAll ? model.matrix : model.matrix.slice(0, 8);
  const timeMode = Boolean(model.timeMode || model.rules?.timeMode);
  const allowedTabs = timeMode
    ? ['heatmap', 'position', 'pace'] : ['heatmap', 'position', 'points', 'pace'];
  const tab = allowedTabs.includes(block.chartTab) ? block.chartTab : 'heatmap';
  const tabs = [['heatmap', 'Peta'], ['position', 'Posisi'],
    ...(timeMode ? [] : [['points', 'Poin']]), ['pace', 'Pace']];
  let body = '';
  if(tab === 'heatmap'){
    body = eventStandingsHeatmap(event, model, rows, block);
  } else if(tab === 'position'){
    body = columns.length > 1
      ? eventStandingsLineChart(event,
          eventBuildPositionSeries(event, rows, columns), 'position')
      : eventStandingsChartNote('Grafik posisi butuh minimal dua ronde. Peta hasil di atas sudah menampilkan ronde ini.');
  } else if(tab === 'points'){
    const data = eventBuildPointsGapSeries(event, rows, columns,
      model.rules?.dropWorst || 0, model.direction || 'low');
    body = data
      ? columns.length > 1
        ? eventStandingsLineChart(event, data, 'points', {excluded:data.excluded})
        : eventStandingsChartNote('Grafik poin butuh minimal dua ronde. Total poin ronde ini ada di tabel klasemen poin.')
      : eventStandingsChartNote('Grafik poin butuh hasil lengkap di semua ronde untuk pembalap yang ditampilkan.');
  } else {
    const data = eventBuildPaceSeries(event, rows, columns);
    body = data
      ? columns.length > 1
        ? eventStandingsLineChart(event, data, 'pace')
        : eventStandingsChartNote('Grafik pace butuh minimal dua ronde. Best lap ronde ini ada di tabel per ronde.')
      : eventStandingsChartNote('Belum ada best lap untuk digambarkan.');
  }
  const tabButtons = tabs.map(([id, label]) =>
    `<button type="button" class="${tab === id ? 'on' : ''}"
      data-ev-std-chart="${esc(model.kind)}|${id}">${label}</button>`).join('');
  return `<section class="ev-std-chartcard">
    <div class="ev-std-chart-head">
      <div><span class="eyebrow">Visualisasi</span>
        <h4>Grafik per ronde</h4></div>
      <div class="ev-std-charttabs">${tabButtons}</div>
    </div>
    <div class="ev-std-chart-body">${body}</div>
    <div class="ev-std-chart-foot">
      <span>${model.matrix.length} pembalap · ${columns.length} ronde. Grafik memakai urutan resmi, bukan urutan tabel.</span>
      ${model.matrix.length > 8 ? `<button type="button" class="ev-std-showall"
        data-ev-std-showall="${esc(model.kind)}">${block.showAll
          ? 'Tampilkan top 8' : 'Tampilkan semua (' + model.matrix.length + ')'}</button>` : ''}
    </div>
  </section>`;
}
function eventStandingsRules(model){
  const rules = model.rules;
  if(!rules) return '';
  const timeMode = Boolean(model.timeMode || rules.timeMode);
  const cards = (timeMode ? [
    ['Klasifikasi', rules.classificationLabel, rules.modeHint],
    ['Drop & poin', 'Tidak dipakai', 'Mode 1 hasil terbaik tidak menghitung poin ronde maupun drop.'],
    ['Dasar sesi', rules.rankLabel, 'Dipakai untuk mengurutkan hasil tiap ronde.'],
    ['Start', rules.startText, rules.startMode === 'staggered'
      ? 'Waktu dihitung dari start masing-masing pembalap.'
      : 'Semua pembalap memakai horn start yang sama.']
  ] : [
    ['Poin', rules.pointsText, rules.dnqText],
    ['Drop', rules.dropText, 'Sistem tidak membuang satu-satunya hasil.'],
    ['Dasar urutan', rules.rankLabel, 'Dipakai untuk mengurutkan hasil tiap ronde.'],
    ['Start', rules.startText, rules.startMode === 'staggered'
      ? 'Waktu dihitung dari start masing-masing pembalap.'
      : 'Semua pembalap memakai horn start yang sama.']
  ]).map(([label, value, hint]) => `<div class="ev-std-rulecard">
    <span>${esc(label)}</span><b>${esc(value)}</b><small>${esc(hint)}</small>
  </div>`).join('');
  const criteria = rules.criteria.map((item, index) => `<li>
    <i>${index + 1}</i><span><b>${esc(item.label)}</b>
    ${item.hint ? `<small>${esc(item.hint)}</small>` : ''}</span>
  </li>`).join('');
  return `<details class="ev-std-rules">
    <summary>
      <span class="ev-std-rules-icon">?</span>
      <span class="ev-std-rules-copy"><b>Cara penilaian & membaca tabel</b>
        <small>${esc(rules.tiebreakText)}</small></span>
      <span class="ev-std-chev">▾</span>
    </summary>
    <div class="ev-std-rules-body">
      <div class="ev-std-rulecards">${cards}</div>
      <div class="ev-std-tiebreak"><h5>Urutan tie-break</h5>
        <ol>${criteria}</ol></div>
      ${rules.bumpUp ? `<div class="ev-std-inline-note violet">
        <b>Bump-up:</b> finalis A selalu di atas finalis B, lalu C.
        Poin dan tie-break dihitung di dalam grup masing-masing.
        ${rules.bumpCount ? rules.bumpCount + ' driver teratas naik ke final di atasnya.' : ''}
      </div>` : ''}
      ${model.groupViewAvailable ? `<div class="ev-std-inline-note blue">
        <b>Final per grup:</b> urutan resmi Event selalu Grup A → B → C, lalu poin dan tie-break di dalam grup.
        Juara tiap grup mendapat poin juara; DNS/DNQ dan drop dihitung memakai ukuran grup masing-masing.
      </div>` : ''}
      ${rules.startMode === 'staggered' ? `<div class="ev-std-inline-note blue">
        <b>Start bergiliran:</b> setiap pembalap punya jam sendiri, dimulai dari crossing pertama.
        Total waktu dan best lap tetap bisa dibandingkan, tetapi selisih adalah selisih waktu tempuh,
        bukan jarak fisik di lintasan.
      </div>` : ''}
      <div class="ev-std-rules-foot">
        <div><h5>Arti status</h5><div class="ev-std-statusline">
          ${eventStandingsStatusPill('FIN')}<span>finish</span>
          ${eventStandingsStatusPill('DNF')}<span>tidak finis</span>
          ${eventStandingsStatusPill('DNQ')}<span>tidak lolos syarat lap</span>
          ${eventStandingsStatusPill('DNS')}<span>tidak start</span>
        </div></div>
        <div><h5>Cara membaca</h5><ul class="ev-std-reading">
          <li><b>16 / 5:03.293</b> = 16 lap dalam 5 menit 3,293 detik.</li>
          <li><b>+1.827</b> = selisih waktu; <b>+1 lap</b> = kalah satu lap.</li>
          ${timeMode
            ? '<li><b>Best</b> = hasil terbaik yang menentukan klasifikasi.</li>'
            : '<li><b>drop</b> = hasil terburuk tidak dihitung ke total.</li>'}
        </ul></div>
      </div>
    </div>
  </details>`;
}
function eventStandingsBestLaps(event, classId){
  const stageMap = new Map((event.stages || []).map(stage =>
    [String(stage.id), stage]));
  const stored = eventStageResultMap();
  const best = new Map();
  Object.keys(stored).forEach(stageId => {
    const stage = stageMap.get(stageId);
    if(!stage || String(stage.class_id || '') !== String(classId)) return;
    ((stored[stageId] && stored[stageId].rows) || []).forEach(row => {
      const ms = Number(row.best_ms);
      const entryId = String(row.entry_id || '');
      if(!entryId || !Number.isFinite(ms) || ms <= 0) return;
      const current = best.get(entryId);
      if(!current || ms < current.best_ms){
        best.set(entryId, {entry_id: entryId, best_ms: ms,
          stage_name: stage.name || ''});
      }
    });
  });
  return [...best.values()].sort((a, b) => a.best_ms - b.best_ms).slice(0, 10);
}
function eventStandingsBestLapCard(event, classId){
  const rows = eventStandingsBestLaps(event, classId);
  if(!rows.length) return '';
  return `<section class="ev-std-card ev-std-best">
    <div class="ev-std-card-head">
      <div><div class="ev-std-title-row"><h4>Best lap Event</h4></div>
        <p>Hanya lap valid dari Event. Practice dan Quick Race tidak dihitung.</p></div>
      <span class="ev-std-chip-soft">Top ${rows.length}</span>
    </div>
    <div class="ev-std-best-grid">${rows.map((row, index) => `<div class="ev-std-best-row">
      ${eventStandingsPosBadge(index + 1)}
      <span class="ev-std-best-name"><b>${esc(eventStandingsName(event, row))}</b>
        <small>${esc(row.stage_name || 'Event')}</small></span>
      <b class="ev-std-best-time">${fmtLap(row.best_ms)}</b>
    </div>`).join('')}</div>
  </section>`;
}
function eventStandingsBlockHtml(event, model, options){
  if(!model) return '';
  const block = eventStandingsBlockState(model.kind);
  const groups = model.groups || [];
  const groupedFinal = Boolean(model.groupViewAvailable);
  const viewMode = groupedFinal && block.standingsView === 'group'
    ? 'group' : 'event';
  const activeGroup = groups.find(group => group.key === block.roundKey)
    || groups.find(group => group.hasResults) || groups[0] || null;
  block.roundKey = activeGroup ? activeGroup.key : '';
  let activeGroupKey = String(block.groupKey || '');
  if(groupedFinal && !groups.some(group =>
    String(group.group) === activeGroupKey)){
    activeGroupKey = String((groups.find(group => group.hasResults)
      || groups[0])?.group || '');
  }
  if(groupedFinal) block.groupKey = activeGroupKey;
  const activeGroupData = groupedFinal && viewMode === 'group'
    ? (model.groupModels[activeGroupKey] || null) : null;
  const finished = eventStandingsEventFinished(event);
  const timeMode = Boolean(model.timeMode || model.rules?.timeMode);
  const title = model.kind === 'qualifying'
    ? (options?.primary ? 'Klasemen Kualifikasi' : 'Kualifikasi (TQ)')
    : (viewMode === 'group' ? 'Klasemen Grup' : 'Klasemen Event');
  const subtitle = model.kind === 'qualifying'
    ? (timeMode
      ? `Klasifikasi 1 hasil terbaik — ${model.modeLabel}. Menentukan TQ dan grid final.`
      : 'Urutan sementara dari poin kualifikasi. Menentukan TQ dan grid final.')
    : groupedFinal
      ? (viewMode === 'group'
        ? 'Klasemen resmi tiap grup. Poin, drop, dan tie-break dihitung di dalam grup; juara tiap grup mendapat poin juara.'
        : 'Urutan resmi: Grup A → B → C, lalu poin dan tie-break di dalam grup. Pilih grup untuk rincian ronde dan poin per grup.')
      : 'Urutan resmi dari hasil final, lengkap dengan rincian per ronde.';
  const ruleChips = model.rules ? [
    groupedFinal && viewMode === 'group' ? 'Poin per grup' : '',
    model.rules.pointsText,
    timeMode ? 'Tanpa drop' : model.rules.dropText,
    'Dasar: ' + model.rules.rankLabel,
    model.rules.startMode === 'staggered' ? 'Start bergiliran' : ''
  ].filter(Boolean).map(text =>
    `<span class="ev-std-rulechip">${esc(text)}</span>`).join('') : '';
  const viewToggle = groupedFinal ? `<div class="ev-std-viewbar">
    <div class="ev-std-seg" role="tablist" aria-label="Tampilan klasemen">
      <button type="button" role="tab" aria-selected="${viewMode === 'event'}"
        class="ev-std-segbtn${viewMode === 'event' ? ' on' : ''}"
        data-ev-std-view="${esc(model.kind)}|event">Klasemen Event</button>
      <button type="button" role="tab" aria-selected="${viewMode === 'group'}"
        class="ev-std-segbtn${viewMode === 'group' ? ' on' : ''}"
        data-ev-std-view="${esc(model.kind)}|group">Klasemen Grup</button>
    </div>
    <span class="ev-std-viewhint">${viewMode === 'group'
      ? 'Klasemen resmi per grup. Pilih grup untuk melihat klasemen dan rincian rondenya.'
      : 'Urutan resmi Event. Pilih grup untuk melihat rincian ronde di grup itu.'}</span>
  </div>` : '';
  const driverCount = group => {
    const ids = new Set((group.rows || []).map(row =>
      String(row.entry_id || '')).filter(Boolean));
    return ids.size || (group.rounds || group.stages || []).length;
  };
  const roundButtons = viewMode === 'group' && groupedFinal
    ? groups.map(group => {
        const active = String(group.group) === activeGroupKey;
        const data = model.groupModels[String(group.group)];
        const count = data ? data.matrix.length : driverCount(group);
        return `<button type="button" class="ev-std-roundbtn${active ? ' on' : ''}"
          data-ev-std-group="${esc(model.kind)}|${esc(group.group)}"${active ? ' aria-current="true"' : ''}>
          <i class="dot ${group.status}"></i><span>Grup ${esc(group.group)}</span>
          <b>${count}</b></button>`;
      }).join('')
    : groups.map(group => {
        const active = activeGroup && group.key === activeGroup.key;
        const count = groupedFinal ? driverCount(group)
          : (group.rows.length || group.stages.length);
        const hasBest = group.rows.some(row => row.best_round);
        return `<button type="button" class="ev-std-roundbtn${active ? ' on' : ''}${hasBest ? ' hasbest' : ''}"
          data-ev-std-round="${esc(model.kind)}|${esc(group.key)}"${hasBest ? ' title="Berisi hasil terbaik klasifikasi"' : ''}>
          <i class="dot ${group.status}"></i><span>${esc(group.shortLabel)}</span>
          ${hasBest ? '<em class="ev-std-bestmark">Best</em>' : ''}
          <b>${count}</b></button>`;
      }).join('');
  let html = `<section class="ev-std-block">
    <div class="ev-std-block-head">
      <div>
        <div class="ev-std-title-row"><h3>${esc(title)}</h3>
          <span class="ev-std-state ${finished ? 'final' : 'live'}">${finished ? 'FINAL' : 'LIVE'}</span></div>
        <p>${esc(subtitle)}</p>
      </div>
      <div class="ev-std-rulechips">${ruleChips}</div>
    </div>
    ${viewToggle}
    ${roundButtons ? `<div class="ev-std-rounds">${roundButtons}</div>` : ''}
  </section>`;
  if(viewMode === 'event'){
    if(activeGroup){
      if((activeGroup.rounds || []).length){
        html += `<div class="ev-std-grouproll">${activeGroup.rounds.map(round =>
          eventStandingsRoundCard(event, model, round, block)).join('')}</div>`;
      } else {
        html += eventStandingsRoundCard(event, model, activeGroup, block);
      }
    } else {
      html += `<section class="ev-std-card ev-std-emptyround">
        <span class="ev-std-empty-icon">⚑</span>
        <b>Jadwal sesi belum dibuat</b>
        <p>Buat jadwal dari tab Setup agar ronde dan klasemen bisa ditampilkan.</p>
      </section>`;
    }
    if(model.matrix.length && model.columns.length){
      html += eventStandingsCharts(event, model, block);
      html += eventStandingsPointsCard(event, model, block);
    } else {
      html += `<section class="ev-std-card ev-std-emptyround small">
        <b>Klasemen poin belum tersedia</b>
        <p>Hasil ronde di atas tetap bisa dibuka per sesi setelah disimpan.</p>
      </section>`;
    }
  } else {
    const activeGroupObj = groups.find(group =>
      String(group.group) === activeGroupKey) || null;
    if(activeGroupObj){
      html += (activeGroupObj.rounds || []).length
        ? `<div class="ev-std-subhead"><span>Rincian ronde · Grup ${esc(activeGroupData?.group || activeGroupKey)}</span>
            <small>Semua leg grup ini ditampilkan terpisah.</small></div>
          <div class="ev-std-grouproll">${activeGroupObj.rounds.map(round =>
            eventStandingsRoundCard(event, model, round, block)).join('')}</div>`
        : eventStandingsRoundCard(event, model, activeGroupObj, block);
    }
    if(activeGroupData && activeGroupData.matrix.length
        && activeGroupData.columns.length){
      const groupModel = {...model,
        columns: activeGroupData.columns,
        matrix: activeGroupData.matrix};
      html += eventStandingsCharts(event, groupModel, block);
      html += eventStandingsPointsCard(event, groupModel, block,
        {groupView: true, groupLabel: activeGroupData.group});
    } else {
      html += `<section class="ev-std-card ev-std-emptyround small">
        <b>Klasemen grup belum tersedia</b>
        <p>Simpan hasil final grup ini agar klasemennya bisa dihitung.</p>
      </section>`;
    }
  }
  html += eventStandingsRules(model);
  return html;
}
function renderEventStandings(){
  const pane = $('eventTab-klasemen');
  const event = DATA.eventCurrent;
  if(!pane || !event) return;
  if(!DATA.eventStandingsView)
    DATA.eventStandingsView = {classId:null, qualifyingOpen:false, blocks:{}};
  const view = DATA.eventStandingsView;
  const classes = eventStandingsAvailableClasses(event);
  let activeClassId = String(view.classId || '');
  if(!classes.some(klass => String(klass.id) === activeClassId))
    activeClassId = String(classes[0]?.id || '');
  view.classId = activeClassId;

  const classButtons = classes.map(klass => `<button type="button"
    class="ev-std-class${String(klass.id) === activeClassId ? ' on' : ''}"
    data-ev-std-class="${esc(klass.id)}"><i></i>${esc(klass.name)}</button>`).join('');

  if(!classes.length){
    pane.innerHTML = `<div class="ev-std">
      <section class="ev-std-hero"><div class="ev-std-hero-main">
        <div class="ev-std-eyebrow"><span class="ev-std-state waiting">MENUNGGU HASIL</span></div>
        <h2>Klasemen Event</h2>
        <p>Tambahkan kelas dan peserta ke Event, lalu buat jadwal dari tab Setup.</p>
      </div><div class="ev-std-mini">
        <div><span>Ronde</span><b>0</b></div><div><span>Pembalap</span><b>0</b></div>
      </div></section>
      <div class="ev-std-empty"><b>Klasemen belum tersedia</b>
        <p>Klasemen, hasil per ronde, dan best lap tampil otomatis begitu sesi pertama disimpan.</p></div>
    </div>`;
    return;
  }

  const standingsRows = (DATA.eventStandings || []).filter(row =>
    String(row.class_id) === activeClassId);
  const standingsPhase = standingsRows.length
    ? eventPhaseById(event, standingsRows[0].phase_id) : null;
  const fallbackKind = standingsPhase?.kind
    || (eventStandingsKindPhase(event, 'final') ? 'final' : null)
    || (eventStandingsKindPhase(event, 'qualifying') ? 'qualifying' : null)
    || eventStandingsEnabledPhases(event.format).slice(-1)[0]?.kind
    || 'final';
  const standingsModel = eventStandingsModel(event, activeClassId, fallbackKind);
  const qualifyingModel = eventStandingsModel(event, activeClassId, 'qualifying');
  const primary = standingsModel?.available ? standingsModel
    : qualifyingModel?.available ? qualifyingModel : standingsModel;
  const finished = !!(primary?.available &&
    eventStandingsEventFinished(event));
  const showQualifying = !!(primary && primary.kind !== 'qualifying'
    && primary.available && qualifyingModel?.available);
  const title = !primary?.available ? 'Klasemen Event'
    : primary.kind === 'qualifying' ? 'Klasemen Kualifikasi'
      : 'Klasemen Event';
  const subtitle = !primary?.available
    ? 'Klasemen, hasil per ronde, dan best lap valid tampil otomatis begitu sesi pertama disimpan dari aplikasi YurLaps. Tidak perlu tombol publikasi.'
    : primary.kind === 'final'
      ? (primary.groupViewAvailable
        ? 'Urutan resmi Event mengunci grup A → B → C, lalu poin dan tie-break di dalam grup. Buka tombol Grup untuk klasemen dan rincian ronde tiap grup.'
        : 'Klasemen dihitung dari hasil final. Rincian tiap ronde dan poin ada di bawah.')
      : (primary.timeMode
        ? `Klasifikasi 1 hasil terbaik — ${primary.modeLabel}. Sementara ini urutan kualifikasi yang ditampilkan.`
        : 'Klasemen Event tampil setelah hasil final tersedia. Sementara ini urutan kualifikasi yang ditampilkan.');
  const roundCount = primary?.groups?.length
    ? new Set(primary.groups.flatMap(group =>
        (group.rounds?.length ? group.rounds : (group.stages || []))
          .map(item => Number(item.round) || 1))).size
    : 0;
  const driverCount = primary?.matrix?.length || 0;

  let body = '';
  if(primary?.available){
    body += eventStandingsBlockHtml(event, primary, {primary:true});
  } else {
    const hasSchedule = (event.stages || []).length > 0;
    body += `<div class="ev-std-empty"><b>Klasemen belum tersedia</b>
      <p>${hasSchedule
        ? 'Simpan sesi untuk melihat klasemen Event. Hasil kualifikasi hanya dipakai untuk grid final.'
        : 'Jadwal sesi belum dibuat. Buat jadwal dari tab Setup terlebih dahulu.'}</p>
      <div class="ev-std-empty-actions">
        ${hasSchedule ? '<button type="button" class="btn" data-ev-goto-sesi>Buka tab Sesi</button>' : ''}
      </div></div>`;
  }
  if(showQualifying){
    body += `<section class="ev-std-qual">
      <button type="button" class="ev-std-qual-head"
        data-ev-std-qual-toggle="1" aria-expanded="${view.qualifyingOpen ? 'true' : 'false'}">
        <span class="ev-std-qual-icon">TQ</span>
        <span class="ev-std-qual-copy"><b>Kualifikasi (TQ)</b>
          <small>${qualifyingModel.timeMode
            ? 'Klasifikasi 1 hasil terbaik — ' + esc(qualifyingModel.modeLabel) + '.'
            : 'Klasemen sementara kualifikasi dan rincian poin per ronde.'}</small></span>
        <span class="ev-std-chev">${view.qualifyingOpen ? '▴' : '▾'}</span>
      </button>
      ${view.qualifyingOpen
        ? `<div class="ev-std-qual-body">${eventStandingsBlockHtml(event, qualifyingModel, {primary:false})}</div>`
        : ''}
    </section>`;
  }
  body += eventStandingsBestLapCard(event, activeClassId);

  pane.innerHTML = `<div class="ev-std">
    <section class="ev-std-hero">
      <div class="ev-std-hero-main">
        <div class="ev-std-eyebrow">
          <span class="ev-std-state ${!primary?.available ? 'waiting' : finished ? 'final' : 'live'}">${!primary?.available ? 'MENUNGGU HASIL' : finished ? 'FINAL' : 'LIVE'}</span>
          <span class="ev-std-auto">Diperbarui otomatis · ${esc(event.name || 'Event')}</span>
        </div>
        <h2>${esc(title)}</h2>
        <p>${esc(subtitle)}</p>
        <div class="ev-std-classes">${classButtons}</div>
      </div>
      <div class="ev-std-mini">
        <div><span>Ronde</span><b>${roundCount}</b></div>
        <div><span>Pembalap</span><b>${driverCount}</b></div>
      </div>
    </section>
    ${body}
  </div>`;
}

/* ============================================================================
   CLASS CATALOG
   ========================================================================== */
function renderClassPage(){
  const rows = DATA.classes || [];
  const list = $('classList');
  if(!list) return;
  $('chipClassN').textContent = rows.length + ' class';
  $('classCountNote').textContent = rows.length + ' class';
  list.innerHTML = rows.map(item => {
    const meta = [item.scale, item.surface, item.drive, item.power,
      item.motor, item.ruleset].filter(Boolean).join(' · ');
    const source = item.source === 'cloud'
      ? '<span class="badge-sync ya">website</span>'
      : '<span class="badge-sync belum">lokal lama</span>';
    return `<div class="class-row ${item.active === false ? 'off' : ''}">
      <span class="class-mark">${esc((item.name || 'C').slice(0,2).toUpperCase())}</span>
      <div class="class-copy"><b>${esc(item.name || 'Class')} ${source}</b>
        <span>${esc(meta || 'Tanpa detail teknis')}</span>
        <small>${esc(item.key || item.id || '')} · urutan ${Number(item.sort_order) || 0}${item.active === false ? ' · nonaktif' : ''}</small></div>
    </div>`;
  }).join('') || '<div class="empty"><b>Belum ada class</b>Buat katalog kelas dari dashboard club di website.</div>';
}

/* ============================================================================
   EVENT LIVE BAR
   ========================================================================== */
function renderEventLocked(){
  const bar = $('eventLocked');
  if(!bar) return;
  const active = DATA.activeEvent;
  bar.hidden = !active;
  if(!active) return;
  $('eventLockedName').textContent = active.event_name || 'Event';
  const classText = active.class_name ? ' \u00b7 ' + active.class_name : '';
  $('eventLockedStage').textContent = (active.stage_name || 'Sesi') + classText;
}
async function stopActiveEventTiming(){
  const active = DATA.activeEvent;
  if(!active || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/stop', {
      event_id:active.event_id, stage_id:active.stage_id
    });
    DATA.activeEvent = null;
    sesi = data.race || await segarkanSesi();
    DATA.eventTimingStage = active.stage_id;
    DATA.eventTimingRenderKey = '';
    renderAll();
    renderRaceStatus();
    renderEventLocked();
    try {
      await openEvent(active.event_id);
      await switchEventTab('timing');
      show('event');
    } catch(e) {
      /* Event may have been deleted; the race snapshot is still stopped. */
    }
    toast('Timing sesi dihentikan. Simpan sesi atau reset sesi.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
  }
}
/* ============================================================================
   EVENT FIELD + CLICK HANDLERS
   ========================================================================== */
function handleEventEdit(e){
  const field = e.target;
  if(!field || !field.matches) return;
  const event = DATA.eventCurrent;
  if(!event) return;
  if(field.id === 'eventFlyerInput'){
    uploadEventFlyer(field.files?.[0]);
    return;
  }
  const fromInput = e.type === 'input';
  /* Select/checkbox fire both input and change; handle them once. */
  if(fromInput && field.matches('select, input[type="checkbox"], input[type="radio"]'))
    return;
  if(field.matches('[data-ev-sensor]')){
    eventSensorToggle(field.dataset.evSensor, field.checked);
    return;
  }
  if(field.matches('[data-ev-phase-preset]')){
    eventApplyPreset(Number(field.dataset.evPhasePreset), field.value);
    return;
  }
  if(field.dataset.evClassificationMode != null){
    const phase = event.format?.phases?.[Number(field.dataset.evClassificationMode)];
    if(phase && phase.kind === 'qualifying'){
      phase.classification = phase.classification || {};
      phase.classification.mode = ['points_drop', 'best_result']
        .includes(field.value) ? field.value : 'points_drop';
      eventClampPhase(phase);
      markEventDirty();
      updateEventHeader();
      renderEventSetup();
    }
    return;
  }
  if(field.dataset.evPointsMode != null){
    const phase = event.format?.phases?.[Number(field.dataset.evPointsMode)];
    if(phase){
      phase.points = phase.points || {};
      if(field.value === 'custom'){
        if(!Array.isArray(phase.points.table) || !phase.points.table.length)
          phase.points.table = eventIfmarTable(phase.points.winner, 10);
      } else {
        phase.points.table = [];
        phase.points.winner = field.value === 'ifmar1' ? 1 : 0;
      }
      eventClampPhase(phase);
      markEventDirty();
      updateEventHeader();
      renderEventSetup();
    }
    return;
  }
  const path = field.dataset.evt;
  if(!path) return;
  let value;
  if(field.type === 'checkbox') value = field.checked;
  else if(field.type === 'number'){
    value = field.value === '' ? null : Number(field.value);
    if(value != null && !Number.isFinite(value)) value = null;
  } else {
    value = field.value;
  }
  if(path === 'track.local_id'){
    event.track = event.track || {};
    const track = (DATA.track || []).find(item =>
      String(item.id) === String(value));
    event.track.local_id = value || null;
    event.track.name = track?.name || '';
    event.track.location = defaultEventLocation(track);
    markEventDirty();
    renderEventSetup();
    updateEventHeader();
    return;
  }
  if(path === 'championship_id') value = value || null;
  if(path.endsWith('.stagger_gap_ms') && value != null) value = Math.round(value * 1000);
  setEventPath(event, path, value);
  const phaseMatch = path.match(/^format\.phases\.(\d+)\./);
  if(phaseMatch){
    const phase = event.format.phases[Number(phaseMatch[1])];
    if(phase){
      if(path.endsWith('.groups.reseed_scope')){
        phase.groups.reseed_format = value === 'group' ? 'rank' : 'snake';
      }
      eventClampPhase(phase);
    }
  }
  markEventDirty();
  updateEventHeader();
  /* Number inputs update on every keystroke; rerendering the form then would
     replace the focused field mid-edit. Wait for change (blur/Enter). */
  const rerender = field.dataset.evtRerender || field.matches('select');
  if(rerender && !(fromInput && field.type === 'number')) renderEventSetup();
}
function handleEventClick(e){
  const event = DATA.eventCurrent;
  const button = e.target.closest('button, [data-event-open], [data-ev-sesi-entry]');
  if(!button) return;
  if(button.dataset.evSave != null){ saveEventDraft(false); return; }
  if(button.dataset.evFlyerRemove != null){
    event.flyer_url = null;
    markEventDirty();
    renderEventSetup();
    toast('Flyer dihapus. Simpan setup untuk menerapkan.');
    return;
  }
  if(button.dataset.evRevert != null){ revertEventDraft(); return; }
  if(button.dataset.evPointsAdd != null || button.dataset.evPointsRemove != null
      || button.dataset.evPointsReset != null){
    const index = Number(button.dataset.evPointsAdd ?? button.dataset.evPointsRemove
      ?? button.dataset.evPointsReset);
    const phase = event.format?.phases?.[index];
    if(!phase) return;
    phase.points = phase.points || {};
    let table = Array.isArray(phase.points.table) ? phase.points.table.slice() : [];
    if(button.dataset.evPointsReset != null){
      table = eventIfmarTable(phase.points.winner, Math.max(table.length, 10));
    } else if(button.dataset.evPointsAdd != null){
      if(!table.length) table = eventIfmarTable(phase.points.winner, 10);
      const target = Math.min(100, table.length + 5);
      while(table.length < target){
        const position = table.length + 1;
        table.push(position === 1 ? Number(phase.points.winner) || 0 : position);
      }
    } else {
      table = table.slice(0, Math.max(5, table.length - 5));
    }
    phase.points.table = table.slice(0, 100);
    eventClampPhase(phase);
    markEventDirty();
    updateEventHeader();
    renderEventSetup();
    return;
  }
  if(button.dataset.evTemplate != null){
    applyEventTemplate(button.dataset.evTemplate);
    return;
  }
  if(button.dataset.evRegulations != null){ openEventRegulations(); return; }
  if(button.dataset.evOpenChampionship != null){
    const championshipId = button.dataset.evOpenChampionship;
    show('championship').then(() => openChampionship(championshipId)).catch(gagal);
    return;
  }
  if(button.dataset.evGenerate != null){ openGenerateModal(); return; }
  if(button.dataset.evPresetManage != null){
    const index = Number(button.dataset.evPresetManage);
    const phase = event.format?.phases?.[index];
    if(!phase) return;
    bukaSetting(phase.preset_id || '', {event, phase});
    return;
  }
  if(button.dataset.evClassAdd != null){
    const pick = $('evClassPick');
    const classId = pick?.value;
    if(!classId){ toast('Pilih class dari katalog'); return; }
    const item = (DATA.classes || []).find(row => String(row.id) === String(classId));
    if(!item){ toast('Class tidak ditemukan'); return; }
    if((event.classes || []).some(klass => String(klass.id) === String(item.id))){
      toast('Class sudah ada di Event'); return;
    }
    event.classes = event.classes || [];
    event.classes.push({id:item.id, name:item.name, checkin_sensor:true});
    markEventDirty();
    renderEventSetup();
    updateEventHeader();
    toast('Class ditambahkan ke Event');
    return;
  }
  if(button.dataset.evClassRemove != null){
    const classId = button.dataset.evClassRemove;
    const used = eventActiveEntries(event).some(entry =>
      String(entry.class_id) === String(classId))
      || (event.stages || []).some(stage =>
        String(stage.class_id) === String(classId));
    if(used){ toast('Class masih dipakai peserta atau sesi'); return; }
    event.classes = (event.classes || []).filter(klass =>
      String(klass.id) !== String(classId));
    markEventDirty();
    renderEventSetup();
    updateEventHeader();
    return;
  }
  if(button.dataset.evClassSensor != null){
    DATA.eventTab = 'peserta';
    renderEventDetail();
    toast('Atur sensor check-in per kelas di tab Peserta');
    return;
  }
  if(button.dataset.evTbAdd != null){
    const index = Number(button.dataset.evTbAdd);
    const phase = event.format?.phases?.[index];
    if(!phase) return;
    phase.seed = phase.seed || {};
    phase.seed.tiebreak = phase.seed.tiebreak || [];
    const used = new Set(phase.seed.tiebreak);
    const option = (EVENT_TIEBREAK_OPTIONS[phase.kind] || [])
      .find(key => !used.has(key) && eventTiebreakAvailable(phase, key));
    if(!option){ toast('Tidak ada tie-breaker lain yang tersedia untuk jumlah hasil ini'); return; }
    phase.seed.tiebreak.push(option);
    markEventDirty();
    renderEventSetup();
    return;
  }
  if(button.dataset.evTbUp != null || button.dataset.evTbDown != null
      || button.dataset.evTbDel != null){
    const raw = button.dataset.evTbUp || button.dataset.evTbDown
      || button.dataset.evTbDel;
    const [indexRaw, orderRaw] = raw.split(':');
    const index = Number(indexRaw), order = Number(orderRaw);
    const phase = event.format?.phases?.[index];
    if(!phase?.seed?.tiebreak) return;
    const list = phase.seed.tiebreak;
    if(button.dataset.evTbDel != null){
      list.splice(order, 1);
    } else {
      const delta = button.dataset.evTbUp != null ? -1 : 1;
      const target = order + delta;
      if(target < 0 || target >= list.length) return;
      [list[order], list[target]] = [list[target], list[order]];
    }
    markEventDirty();
    renderEventSetup();
    return;
  }
  if(button.dataset.evEntryAdd != null){
    openEntryModal(button.dataset.evEntryAdd || '');
    return;
  }
  if(button.dataset.evEntryEdit != null){
    openEntryModal(null, button.dataset.evEntryEdit);
    return;
  }
  if(button.dataset.evEntryDelete != null){
    deleteEventEntry(button.dataset.evEntryDelete);
    return;
  }
  if(button.dataset.evEntryAction != null){
    eventEntryStatusAction(button.dataset.evEntryId, button.dataset.evEntryAction);
    return;
  }
  if(button.dataset.evRegistration != null){
    eventRegistrationAction(button.dataset.evRegistration);
    return;
  }
  if(button.dataset.evCheckinAll != null){ eventCheckinAll(); return; }
  if(button.dataset.evSensorArm != null){
    armEventCheckin(button.dataset.evSensorArm);
    return;
  }
  if(button.dataset.evSensorStop != null){ stopEventCheckin(); return; }
  if(button.dataset.evConflict != null){
    resolveEventConflict(button.dataset.conflictId, button.dataset.evConflict);
    return;
  }
  if(button.dataset.evStageFilter != null){
    DATA.eventStageFilter = button.dataset.evStageFilter || 'all';
    renderEventSesi();
    return;
  }
  if(button.dataset.evStageEntries != null){
    openStageEntriesModal(button.dataset.evStageEntries);
    return;
  }
  if(button.dataset.evSesiEntry != null){
    openEventSesiDriverLaps(button.dataset.evSesiStage || '',
                             button.dataset.evSesiEntry);
    return;
  }
  if(button.dataset.evActivate != null){
    eventActivateStage(button.dataset.evActivate);
    return;
  }
  if(button.dataset.evViewStage != null){
    DATA.eventTimingStage = button.dataset.evViewStage;
    DATA.eventTimingRenderKey = '';
    switchEventTab('timing');
    return;
  }
  if(button.dataset.evDeactivate != null){
    eventDeactivateStage(button.dataset.evDeactivate);
    return;
  }
  if(button.dataset.evStart != null){ startEventTiming(false); return; }
  if(button.dataset.evStop != null){ stopEventTiming(); return; }
  if(button.dataset.evSaveRace != null){ saveEventTiming(); return; }
  if(button.dataset.evLap != null){ openEventLapModal(eventTimingStage()); return; }
  if(button.dataset.evFinalize != null){ finalizeEvent(); return; }
  if(button.dataset.evResetTiming != null){ resetEventTiming(); return; }
  if(button.dataset.evGotoSesi != null){
    switchEventTab('sesi');
    return;
  }
  if(button.dataset.evStdClass != null){
    const classId = button.dataset.evStdClass || '';
    if(String(DATA.eventStandingsView?.classId || '') === String(classId)) return;
    eventStandingsResetBlocks();
    DATA.eventStandingsView.classId = classId;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdView != null){
    const [kind, mode] = eventStandingsSplit(button.dataset.evStdView);
    const block = eventStandingsBlockState(kind);
    block.standingsView = mode === 'group' ? 'group' : 'event';
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdGroup != null){
    const [kind, group] = eventStandingsSplit(button.dataset.evStdGroup);
    const block = eventStandingsBlockState(kind);
    block.groupKey = group;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdRound != null){
    const [kind, key] = eventStandingsSplit(button.dataset.evStdRound);
    const block = eventStandingsBlockState(kind);
    block.roundKey = key;
    block.roundSort = null;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdRoundSort != null){
    const [kind, key] = eventStandingsSplit(button.dataset.evStdRoundSort);
    const block = eventStandingsBlockState(kind);
    block.roundSort = block.roundSort?.key === key
      ? {key, dir:block.roundSort.dir === 'asc' ? 'desc' : 'asc'}
      : {key, dir:button.dataset.preferred === 'desc' ? 'desc' : 'asc'};
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdRoundReset != null){
    eventStandingsBlockState(button.dataset.evStdRoundReset).roundSort = null;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdMatrixSort != null){
    const [kind, key] = eventStandingsSplit(button.dataset.evStdMatrixSort);
    const block = eventStandingsBlockState(kind);
    block.matrixSort = block.matrixSort?.key === key
      ? {key, dir:block.matrixSort.dir === 'asc' ? 'desc' : 'asc'}
      : {key, dir:button.dataset.preferred === 'desc' ? 'desc' : 'asc'};
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdMatrixReset != null){
    eventStandingsBlockState(button.dataset.evStdMatrixReset).matrixSort = null;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdChart != null){
    const [kind, tab] = eventStandingsSplit(button.dataset.evStdChart);
    eventStandingsBlockState(kind).chartTab = tab || 'heatmap';
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdHeatmap != null){
    const [kind, mode] = eventStandingsSplit(button.dataset.evStdHeatmap);
    eventStandingsBlockState(kind).heatmapMode = mode === 'points' ? 'points' : 'position';
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdShowall != null){
    const block = eventStandingsBlockState(button.dataset.evStdShowall);
    block.showAll = !block.showAll;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdQualToggle != null){
    DATA.eventStandingsView.qualifyingOpen = !DATA.eventStandingsView.qualifyingOpen;
    renderEventStandings();
    return;
  }
  if(button.dataset.evStdOpenStage != null){
    const stage = (event?.stages || []).find(item =>
      String(item.id) === String(button.dataset.evStdOpenStage));
    if(!stage) return;
    const stored = (DATA.eventResults || []).some(result =>
      String(result.stage_id) === String(stage.id));
    if(stored || ['active', 'live', 'review', 'saved', 'locked', 'published']
        .includes(String(stage.status || ''))){
      DATA.eventTimingStage = stage.id;
      DATA.eventTimingRenderKey = '';
      switchEventTab('timing');
    } else {
      DATA.eventStageFilter = stage.class_id || 'all';
      switchEventTab('sesi');
      toast('Sesi belum punya hasil. Aktifkan dari tab Sesi.');
    }
    return;
  }
  if(button.dataset.evClassFilter != null){
    DATA.eventClassFilter = button.dataset.evClassFilter || 'all';
    renderEventStandings();
    return;
  }
}
function handleEventKeydown(e){
  if(e.target && e.target.id === 'eventNameInput'){
    if(e.key !== 'Enter') return;
    e.preventDefault();
    saveEventDraft(false);
    return;
  }
  if(e.key !== 'Enter' && e.key !== ' ' && e.key !== 'Spacebar') return;
  if(e.repeat) return;
  const target = e.target;
  if(!target || !target.closest) return;
  if(target.closest('button, input, select, textarea, a')) return;
  const row = target.closest('[data-ev-sesi-entry]');
  if(!row){ return; }
  e.preventDefault();
  openEventSesiDriverLaps(row.dataset.evSesiStage || '',
                           row.dataset.evSesiEntry);
}
$('eventDetailPane').addEventListener('input', handleEventEdit);
$('eventDetailPane').addEventListener('change', handleEventEdit);
$('eventDetailPane').addEventListener('click', handleEventClick);
$('eventDetailPane').addEventListener('keydown', handleEventKeydown);
document.querySelectorAll('.event-tabs [data-etab]').forEach(button => {
  button.onclick = () => switchEventTab(button.dataset.etab || 'setup');
});
$('eventNew').onclick = () => newEvent();
$('eventBack').onclick = () => closeEventDetail(false);
$('eventGenerate').onclick = () => openGenerateModal();
$('eventFinalize').onclick = () => finalizeEvent();
$('eventRegulations').onclick = () => openEventRegulations();
$('regClose').onclick = () => { $('modalRegulations').hidden = true; };
$('regPrint').onclick = () => {
  window.print();
  // The Windows print dialog is a native window; take keyboard focus back
  // once it closes so timing fields stay editable.
  setTimeout(refocusWindow, 350);
};
$('modalRegulations').addEventListener('click', event => {
  if(event.target.id === 'modalRegulations') $('modalRegulations').hidden = true;
});
$('eventDelete').onclick = () => archiveCurrentEvent();
$('eventPause').onclick = () => pauseEventById(DATA.eventCurrent?.id);
$('eventResume').onclick = () => resumeEventById(DATA.eventCurrent?.id);
$('genAll').onchange = () => {
  const checked = $('genAll').checked;
  $('genClasses').querySelectorAll('input[data-gen-class]').forEach(box => {
    box.checked = checked;
  });
  renderGenerateModal();
};
$('genClasses').addEventListener('change', () => renderGenerateModal());
$('genCancel').onclick = () => { $('modalGenerate').hidden = true; };
$('genSubmit').onclick = () => {
  const boxes = [...$('genClasses').querySelectorAll('input[data-gen-class]')];
  generateEventStages(boxes.filter(box => box.checked).map(box => box.dataset.genClass));
};
$('genCheckinAll').onclick = () => generateCheckinAll();
$('entryClass').onchange = () => {
  $('entryTransponder').value = '';
  $('entryCar').value = '';
  renderEntryModalMember();
};
$('entryMember').onchange = () => {
  $('entryName').value = '';
  $('entryNick').value = '';
  $('entryTransponder').value = '';
  $('entryCar').value = '';
  renderEntryModalMember();
};
$('entryCar').onchange = () => {
  if($('entryCar').value !== '__manual')
    $('entryTransponder').value = $('entryCar').value;
  renderEntryModalMember();
};
$('entryMode').querySelectorAll('button').forEach(button => {
  button.onclick = () => {
    const mode = button.dataset.entryMode === 'guest' ? 'guest' : 'member';
    if(mode === DATA.eventEntryMode) return;
    DATA.eventEntryMode = mode;
    if(mode === 'guest'){
      $('entryName').value = '';
      $('entryNick').value = '';
      $('entryTransponder').value = '';
    }
    renderEntryModalMember();
  };
});
$('entryCancel').onclick = () => closeEntryModal();
$('entryForm').onsubmit = event => {
  event.preventDefault();
  saveEventEntry();
};
$('stageEntriesCancel').onclick = () => closeStageEntriesModal();
$('stageEntriesSave').onclick = () => saveStageEntriesModal();
$('stageEntriesBody').addEventListener('change', event => {
  if(event.target.matches && event.target.matches('input[data-stage-entry-id]'))
    updateStageEntriesCount();
});
$('modalStageEntries').addEventListener('click', event => {
  if(event.target.id === 'modalStageEntries') closeStageEntriesModal();
});

/* ============================================================================
   CHAMPIONSHIP
   Aturan dan snapshot klasemen dihitung aplikasi; website hanya menampilkan
   kelas yang dipublikasikan. Satu Event paling banyak tertaut ke satu
   Championship lewat Setup Event.
   ========================================================================== */
const CHAMP_POINTS_MODES = [
  ['event_position', 'Posisi klasemen akhir Event'],
  ['event_points', 'Total poin akhir Event']
];
const CHAMP_TIEBREAK_OPTIONS = [
  ['points', 'Poin ronde terbaik'],
  ['wins', 'Jumlah kemenangan'],
  ['best_finish', 'Posisi finis terbaik'],
  ['best_lap', 'Lap tercepat'],
  ['best_finish_time', 'Waktu finis terbaik'],
  ['best_round_time', 'Lap/waktu ronde terbaik'],
  ['seed', 'Urutan kualifikasi']
];
const CHAMP_TIEBREAK_LABEL = {
  points:'Poin ronde terbaik', wins:'Jumlah kemenangan',
  best_finish:'Posisi finis terbaik', best_lap:'Lap tercepat',
  best_finish_time:'Waktu finis terbaik',
  best_round_time:'Lap/waktu ronde terbaik', seed:'Urutan kualifikasi'
};
function champDefaultRules(){
  return {
    points_mode:'event_position',
    points_table:[10, 8, 6, 5, 4, 3, 2, 1],
    missing_points:0,
    drop_worst:0,
    drop_missing:true,
    tie_break:['points', 'wins', 'best_finish', 'best_lap'],
    direction:'high'
  };
}
function champDefaultTable(){
  return [10, 8, 6, 5, 4, 3, 2, 1];
}
function champTableDirection(table){
  const values = Array.isArray(table) ? table.map(Number) : [];
  if(!values.length) return '';
  if(values.some(value => !Number.isFinite(value) || value < 0)) return '';
  if(values.length === 1) return 'high';
  let rises = false, falls = false;
  for(let index = 1; index < values.length; index += 1){
    if(values[index] > values[index - 1]) rises = true;
    if(values[index] < values[index - 1]) falls = true;
  }
  if(rises && falls) return '';
  if(!rises && !falls) return '';
  return rises ? 'low' : 'high';
}
function champDirectionForTable(table){
  return champTableDirection(table) === 'low' ? 'low' : 'high';
}
function champDirectionText(direction){
  if(direction === 'low') return 'Poin kecil menang';
  if(direction === 'high') return 'Poin besar menang';
  return 'Tabel belum valid';
}
function champNormalizeRuleForUi(raw, base){
  const defaults = Object.assign({}, champDefaultRules(),
    base && typeof base === 'object' ? cloneEvent(base) : {});
  const src = raw && typeof raw === 'object' ? raw : {};
  const merged = Object.assign({}, defaults, src);
  let table = merged.points_table;
  if(typeof table === 'string')
    table = table.split(/[\s,;]+/).filter(Boolean).map(Number);
  if(!Array.isArray(table)) table = [];
  merged.points_table = table.map(value => {
    const number = Number(value);
    return Number.isFinite(number) && number >= 0 ? number : 0;
  }).slice(0, 200);
  merged.points_mode = merged.points_mode === 'event_points'
    ? 'event_points' : 'event_position';
  merged.missing_points = Math.max(0, Number(merged.missing_points) || 0);
  merged.drop_worst = Math.max(0, Math.min(50,
    Math.round(Number(merged.drop_worst) || 0)));
  merged.drop_missing = merged.drop_missing !== false
    && merged.drop_missing !== 0 && merged.drop_missing !== '0'
    && merged.drop_missing !== 'false';
  const tieRaw = Array.isArray(merged.tie_break)
    ? merged.tie_break
    : (typeof merged.tie_break === 'string'
      ? merged.tie_break.split(',') : []);
  const tie = [];
  tieRaw.forEach(item => {
    const key = String(item || '').trim();
    if(CHAMP_TIEBREAK_LABEL[key] && !tie.includes(key)) tie.push(key);
  });
  merged.tie_break = tie.length ? tie : ['points', 'wins', 'best_finish', 'best_lap'];
  if(merged.points_mode === 'event_position')
    merged.direction = champDirectionForTable(merged.points_table);
  else if(!['high', 'low'].includes(merged.direction))
    merged.direction = 'high';
  return merged;
}
function champEnsureRules(doc){
  if(!doc) return;
  doc.rules = doc.rules && typeof doc.rules === 'object' ? doc.rules : {};
  doc.rules.default = champNormalizeRuleForUi(doc.rules.default || {});
  const overrides = doc.rules.classes && typeof doc.rules.classes === 'object'
    ? doc.rules.classes : {};
  const classIds = new Set((doc.classes || []).map(item => String(item.id)));
  const next = {};
  Object.keys(overrides).forEach(classId => {
    if(!classIds.has(String(classId))) return;
    next[String(classId)] = champNormalizeRuleForUi(overrides[classId],
      doc.rules.default);
  });
  doc.rules.classes = next;
  doc.classes = Array.isArray(doc.classes) ? doc.classes : [];
}
function champHasOverride(doc, classId){
  return !!(doc?.rules?.classes
    && Object.prototype.hasOwnProperty.call(doc.rules.classes, String(classId)));
}
function champClassPublished(doc, classId){
  const key = String(classId || '');
  if(doc?.published_classes
      && Object.prototype.hasOwnProperty.call(doc.published_classes, key))
    return !!doc.published_classes[key];
  return !!(doc?.published_standings
    && Object.prototype.hasOwnProperty.call(doc.published_standings, key));
}
function champRulesForScope(doc, scope){
  if(!doc) return null;
  if(!scope || scope === 'default') return doc.rules.default;
  return doc.rules.classes?.[scope] || null;
}
function champRulePayload(rules){
  const normalized = champNormalizeRuleForUi(rules);
  const payload = {
    points_mode: normalized.points_mode,
    points_table: normalized.points_table.slice(),
    missing_points: normalized.missing_points,
    drop_worst: normalized.drop_worst,
    drop_missing: normalized.drop_missing,
    tie_break: normalized.tie_break.slice()
  };
  payload.direction = payload.points_mode === 'event_position'
    ? champDirectionForTable(payload.points_table)
    : (normalized.direction === 'low' ? 'low' : 'high');
  return payload;
}
function prepareChampionshipDocument(doc){
  champEnsureRules(doc);
  const classes = (doc.classes || []).map(item => ({
    id:String(item.id), name:String(item.name || 'Kelas')
  }));
  const rules = {default: champRulePayload(doc.rules.default), classes: {}};
  classes.forEach(item => {
    if(champHasOverride(doc, item.id))
      rules.classes[item.id] = champRulePayload(doc.rules.classes[item.id]);
  });
  return {
    id: doc.id,
    name: String(doc.name || '').trim() || 'Championship',
    flyer_url: doc.flyer_url || null,
    classes,
    rules
  };
}
function champFormatPoints(value){
  const number = Number(value);
  if(!Number.isFinite(number)) return '0';
  return String(Math.round(number * 100) / 100);
}
function champDirectionHint(table){
  const hasTable = Array.isArray(table) && table.length;
  const values = hasTable ? table : champDefaultTable();
  const direction = champTableDirection(values);
  const label = direction === 'low' ? 'poin kecil menang'
    : direction === 'high' ? 'poin besar menang'
    : 'tabel harus berurutan naik atau turun dan tidak semua sama';
  return (hasTable
    ? String(values.length) + ' posisi · '
    : 'Kosong memakai 10, 8, 6, 5, 4, 3, 2, 1 · ') + label;
}
function champRuleEditorHtml(doc, scope, rules){
  const safeScope = esc(scope);
  const rawTable = Array.isArray(rules.points_table) ? rules.points_table : [];
  const table = rawTable.length ? rawTable : champDefaultTable();
  const tableDirection = champTableDirection(table);
  const mode = rules.points_mode === 'event_points'
    ? 'event_points' : 'event_position';
  const direction = rules.direction === 'low' ? 'low' : 'high';
  const tie = rules.tie_break || [];
  const tieRows = tie.map((item, index) => `<li class="champ-tb-row">
      <span class="champ-tb-n">${index + 1}</span>
      <b>${esc(CHAMP_TIEBREAK_LABEL[item] || item)}</b>
      <span class="champ-tb-tools">
        <button class="btn xs" type="button" data-champ-tb-up="${safeScope}:${index}" ${index === 0 ? 'disabled' : ''} title="Naikkan" aria-label="Naikkan tie-break">↑</button>
        <button class="btn xs" type="button" data-champ-tb-down="${safeScope}:${index}" ${index === tie.length - 1 ? 'disabled' : ''} title="Turunkan" aria-label="Turunkan tie-break">↓</button>
        <button class="btn xs danger" type="button" data-champ-tb-del="${safeScope}:${index}" ${tie.length <= 1 ? 'disabled' : ''} title="Hapus" aria-label="Hapus tie-break">×</button>
      </span>
    </li>`).join('');
  const remaining = CHAMP_TIEBREAK_OPTIONS.filter(([key]) => !tie.includes(key));
  const tableEditor = mode === 'event_points'
    ? `<p class="note ev-points-preview">Tabel poin hanya dipakai pada mode Posisi klasemen akhir Event. Total poin akhir Event dijumlahkan apa adanya.</p>`
    : `<div class="ev-points-editor champ-points-editor">
        <div class="ev-points-grid">${table.map((value, row) => `
          <label><span>P${row + 1}</span>
            <input type="number" min="0" max="100000" step="any"
              data-champ-points-index="${safeScope}:${row}"
              value="${esc(champFormatPoints(value))}" autocomplete="off">
          </label>`).join('')}</div>
        <div class="ev-points-actions">
          <button class="btn xs" type="button" data-champ-points-add="${safeScope}"
            ${table.length >= 200 ? 'disabled' : ''}>+ 5 posisi</button>
          <button class="btn xs" type="button" data-champ-points-remove="${safeScope}"
            ${table.length <= 5 ? 'disabled' : ''}>− 5 posisi</button>
          <button class="btn xs" type="button" data-champ-points-reset="${safeScope}">Isi ulang 10, 8, 6, …</button>
        </div>
        <p class="note">${tableDirection
          ? `Posisi setelah P${table.length} memakai poin terakhir (${esc(champFormatPoints(table[table.length - 1] ?? 0))}). ${esc(champDirectionHint(table))}.`
          : 'Tabel harus berurutan naik (poin kecil menang) atau turun (poin besar menang) dan tidak boleh semua angka sama.'}</p>
      </div>`;
  return `<div class="champ-rules">
    <div class="ev-form two">
      <label class="ev-field"><span>Mode poin ${evHelp('Posisi klasemen akhir Event: poin diambil dari posisi akhir pembalap di klasemen Event memakai tabel poin posisi. Total poin akhir Event: jumlahkan poin akhir Event apa adanya.')}</span>
        <select data-champ-rule="points_mode" data-champ-scope="${safeScope}">
          ${CHAMP_POINTS_MODES.map(([value, label]) => `<option value="${value}"${mode === value ? ' selected' : ''}>${esc(label)}</option>`).join('')}
        </select></label>
      ${mode === 'event_points'
        ? `<label class="ev-field"><span>Arah poin ${evHelp('Poin besar menang bila total poin lebih tinggi menang. Poin kecil menang bila total poin lebih rendah menang.')}</span>
            <select data-champ-rule="direction" data-champ-scope="${safeScope}">
              <option value="high"${direction === 'high' ? ' selected' : ''}>Poin besar menang</option>
              <option value="low"${direction === 'low' ? ' selected' : ''}>Poin kecil menang</option>
            </select></label>`
        : `<div class="ev-readonly"><span>Arah poin mengikuti tabel</span><b>${esc(champDirectionText(tableDirection))}</b></div>`}
      <div class="ev-field span2"><span>Tabel poin posisi ${evHelp('Isi poin untuk P1, P2, P3, dan seterusnya. Posisi setelah baris terakhir memakai poin terakhir. Tabel naik berarti poin kecil menang; tabel turun berarti poin besar menang. Maksimal 200 posisi.')}</span>
        ${tableEditor}
      </div>
      <label class="ev-field"><span>Poin ronde terlewat ${evHelp('Poin yang diberikan bila peserta tidak ikut ronde atau kelasnya tidak ada di Event tersebut.')}</span>
        <input type="number" min="0" step="1" data-champ-rule="missing_points" data-champ-scope="${safeScope}" value="${esc(String(Number(rules.missing_points) || 0))}"></label>
      <label class="ev-field"><span>Buang hasil terburuk ${evHelp('Jumlah hasil ronde terburuk yang tidak dihitung. Hasil tersimpan tidak pernah dibuang semuanya; minimal satu hasil tersimpan tetap dihitung.')}</span>
        <input type="number" min="0" max="50" step="1" data-champ-rule="drop_worst" data-champ-scope="${safeScope}" value="${esc(String(Number(rules.drop_worst) || 0))}"></label>
      <label class="ev-check span2"><input type="checkbox" data-champ-rule="drop_missing" data-champ-scope="${safeScope}"${rules.drop_missing ? ' checked' : ''}>
        <span>Boleh membuang ronde terlewat ${evHelp('Bila aktif, ronde yang tidak diikuti dapat ikut dibuang sebagai hasil terburuk. Bila mati, hanya ronde yang benar-benar diikuti yang dapat dibuang.')}</span></label>
    </div>
    <div class="champ-tb">
      <div class="champ-tb-head"><b>Tie-break</b><span class="note">Urutan kriteria setelah total poin; yang atas dipakai lebih dulu. Bila semua tie-break masih sama, posisi resmi dibagi bersama.</span></div>
      <ol class="champ-tb-list">${tieRows || '<li class="champ-tb-empty">Belum ada tie-break.</li>'}</ol>
      <div class="ev-inline">
        <select id="champTbPick-${safeScope}" data-champ-tb-pick="${safeScope}" ${remaining.length ? '' : 'disabled'}>
          ${remaining.length
            ? remaining.map(([key, label]) => `<option value="${key}">${esc(label)}</option>`).join('')
            : '<option value="">Semua tie-break sudah dipakai</option>'}
        </select>
        <button class="btn sm" type="button" data-champ-tb-add="${safeScope}" ${remaining.length ? '' : 'disabled'}>+ Tambah tie-break</button>
      </div>
    </div>
  </div>`;
}
function champStandingsPreviewHtml(doc, classItem){
  const classId = String(classItem.id || '');
  const model = (DATA.championshipStandings || {})[classId];
  const columns = model?.columns || [];
  const matrix = model?.matrix || [];
  if(!model || !matrix.length)
    return '<div class="event-empty-soft">Belum ada hasil. Hanya Event final, tidak diarsip, dengan peserta di kelas ini yang dihitung.</div>';
  const head = `<tr><th>#</th><th>Driver</th>${columns.map(col =>
    `<th class="r">${esc(col.shortLabel || col.label || col.key)}</th>`).join('')}<th class="r">Total</th></tr>`;
  const rows = matrix.map((row, index) => {
    const cells = columns.map(col => {
      const cell = row.cells?.[col.key];
      if(!cell) return '<td class="r">—</td>';
      const marks = [];
      if(cell.missing) marks.push('DNS');
      if(cell.dropped) marks.push('drop');
      return `<td class="r">${esc(champFormatPoints(cell.points))}${marks.length
        ? ` <small class="champ-cell-note">${esc(marks.join(' · '))}</small>` : ''}</td>`;
    }).join('');
    return `<tr><td>${Number(row.position) || index + 1}</td>
      <td><b>${esc(row.name || 'Driver')}</b>${row.guest
        ? ' <small class="champ-guest">guest</small>' : ''}${row.nick
        ? ` <small>${esc(row.nick)}</small>` : ''}</td>
      ${cells}
      <td class="r"><b>${esc(champFormatPoints(row.points))}</b></td></tr>`;
  }).join('');
  const eventNames = (model.events || []).map(item => item.name)
    .filter(Boolean).join(', ');
  return `<div class="champ-preview-meta">${esc(columns.length + ' ronde · '
      + matrix.length + ' pembalap' + (eventNames ? ' · ' + eventNames : ''))}</div>
    <div class="table-scroll"><table class="ev-table champ-preview-table">
      <thead>${head}</thead><tbody>${rows}</tbody></table></div>`;
}
function championshipClassCardHtml(doc, item){
  const classId = String(item.id || '');
  const published = champClassPublished(doc, classId);
  const override = champHasOverride(doc, classId);
  const rules = override ? doc.rules.classes[classId] : doc.rules.default;
  const safeId = esc(classId);
  return `<section class="ev-card champ-class-card${published ? ' published' : ''}" data-champ-class="${safeId}">
    <div class="ev-card-head">
      <div class="champ-class-title">
        <span class="ev-class-mark">${esc((item.name || 'K').slice(0, 2).toUpperCase())}</span>
        <div><b>${esc(item.name || 'Kelas')}</b>
          <span>${published
            ? 'Terbit di website · snapshot klasemen tersimpan'
            : 'Draft · belum tampil di website'}</span></div>
      </div>
      <div class="champ-class-actions">
        <button class="btn sm${published ? '' : ' primary'}" type="button" data-champ-publish="${safeId}" data-champ-published="${published ? '1' : '0'}">${published ? 'Tarik dari website' : 'Publikasikan kelas'}</button>
        <button class="btn sm danger" type="button" data-champ-class-remove="${safeId}">Keluarkan kelas</button>
      </div>
    </div>
    <div class="champ-class-body">
      <label class="ev-check champ-override"><input type="checkbox" data-champ-override="${safeId}"${override ? ' checked' : ''}>
        <span>Aturan khusus kelas ini ${evHelp('Aktif: kelas memakai aturan poin, drop, dan tie-break sendiri. Mati: kelas mengikuti aturan default Championship.')}</span></label>
      ${override
        ? champRuleEditorHtml(doc, classId, rules)
        : '<p class="note champ-inherit">Kelas ini mengikuti aturan default Championship di bawah.</p>'}
      <div class="champ-preview">
        <div class="champ-preview-head"><b>Pratinjau klasemen</b>
          <span>Dihitung dari aturan dan Event final tersimpan; simpan Championship untuk memperbarui.</span></div>
        ${champStandingsPreviewHtml(doc, item)}
      </div>
    </div>
  </section>`;
}
function champLinkedEventsHtml(events){
  const rows = events || [];
  if(!rows.length)
    return '<div class="event-empty-soft">Belum ada Event tertaut. Buka Event, pilih Championship di Setup, lalu simpan setup Event. Satu Event hanya dapat tertaut ke satu Championship.</div>';
  return rows.map(event => {
    const final = eventFinal(event);
    const archived = !!event.archived_at;
    const status = final ? 'completed' : (event.status || 'draft');
    return `<div class="event-card champ-linked-event${archived ? ' archived' : ''}">
      <div class="event-card-main">
        <div class="event-card-eyebrow">
          <span class="event-status ${esc(status)}">${esc(final ? 'Final' : eventStatusLabel(status))}</span>
          ${archived ? '<span class="event-status">Diarsip</span>' : ''}
          ${!final && !archived ? '<span class="event-status draft">Belum dihitung</span>' : ''}
          <span class="note">${esc(event.date || '')}</span>
        </div>
        <h3>${esc(event.name || 'Event')}</h3>
        <div class="event-sub">${esc(event.track || 'Track belum dipilih')} · ${esc(String(event.entry_count || 0) + ' peserta')}${archived ? ' · Event diarsip tidak dihitung' : ''}</div>
      </div>
      <div class="event-card-side"><div class="event-card-actions">
        <button class="btn sm" type="button" data-champ-event-open="${esc(event.id)}">Buka Event</button>
      </div></div>
    </div>`;
  }).join('');
}
function renderChampionshipHeader(){
  const doc = DATA.championshipCurrent;
  if(!doc) return;
  const title = $('championshipTitle');
  if(title) title.textContent = doc.name || 'Championship';
  const classes = doc.classes || [];
  const published = classes.filter(item => champClassPublished(doc, item.id)).length;
  const linked = DATA.championshipLinked || [];
  const finalCount = linked.filter(item => eventFinal(item) && !item.archived_at).length;
  const meta = $('championshipMeta');
  if(meta) meta.textContent = classes.length + ' kelas · ' + published
    + ' kelas terbit · ' + finalCount + ' Event final tertaut'
    + (DATA.championshipDirty ? ' · Perubahan belum disimpan' : '');
  const badge = $('championshipStatus');
  if(badge){
    badge.textContent = published > 0
      ? (published === classes.length && classes.length ? 'Terbit' : 'Sebagian terbit')
      : 'Draft';
    badge.className = 'event-status ' + (published > 0 ? 'completed' : 'draft');
  }
  const save = $('championshipSave');
  if(save) save.disabled = DATA.championshipBusy;
  const remove = $('championshipDelete');
  if(remove) remove.disabled = DATA.championshipBusy;
}
function renderChampionshipDetail(){
  const doc = DATA.championshipCurrent;
  if(!doc) return;
  champEnsureRules(doc);
  renderChampionshipHeader();
  const box = $('championshipSetup');
  if(!box) return;
  const classes = doc.classes || [];
  const published = classes.filter(item => champClassPublished(doc, item.id)).length;
  const catalog = DATA.classes || [];
  const available = catalog.filter(item =>
    !classes.some(klass => String(klass.id) === String(item.id)));
  const classRows = classes.map(item =>
    championshipClassCardHtml(doc, item)).join('');
  const classPicker = `<div class="ev-inline">
    <select id="champClassPick" ${available.length ? '' : 'disabled'}>
      ${available.length
        ? available.map(item => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join('')
        : `<option value="">${catalog.length ? 'Semua kelas katalog sudah masuk' : 'Belum ada kelas di katalog club'}</option>`}
    </select>
    <button class="btn sm" type="button" data-champ-class-add ${available.length ? '' : 'disabled'}>+ Tambah kelas</button>
  </div>${catalog.length ? '' : '<p class="note">Buat katalog kelas dari dashboard club di website lalu muat ulang.</p>'}`;
  const linked = DATA.championshipLinked || [];
  box.innerHTML = `<div class="ev-setup champ-setup">
    ${DATA.championshipDirty
      ? '<div class="event-warning">Perubahan Championship belum disimpan. Simpan untuk menerapkan aturan, kelas, flyer, dan publikasi.</div>'
      : ''}
    <div class="ev-main">
      <section class="ev-card">
        <div class="ev-card-head"><div><b>Informasi Championship</b>
          <span>Nama dan flyer tampil di website setelah minimal satu kelas dipublikasikan.</span></div>
          <span class="ev-pill">${published > 0 ? published + ' kelas terbit' : 'Draft'}</span></div>
        <div class="ev-form two">
          <label class="ev-field"><span>Nama Championship ${evHelp('Nama ini tampil di daftar Championship, klasemen, dan halaman publik website.')}</span>
            <input id="champNameInput" data-champ-field="name" maxlength="120" value="${esc(doc.name || '')}" ${DATA.championshipBusy ? 'disabled' : ''}></label>
          <div class="ev-readonly"><span>Status website</span>
            <b>${published > 0 ? published + ' dari ' + classes.length + ' kelas terbit' : 'Belum ada kelas terbit'}</b></div>
          <div class="ev-field span2"><span>Flyer Championship ${evHelp('Flyer portrait tampil di halaman publik Championship. File diunggah ke website; simpan Championship untuk menerapkan URL flyer.')}</span>
            <div class="ev-flyer-row">
              <div class="ev-flyer-preview">${doc.flyer_url
                ? `<img src="${esc(doc.flyer_url)}" alt="Flyer Championship">`
                : 'Belum ada flyer'}</div>
              <div class="ev-flyer-controls">
                <input type="file" id="champFlyerInput" accept="image/jpeg,image/png,image/webp" ${DATA.championshipBusy ? 'disabled' : ''}>
                <small class="ev-hint">Portrait 3:4. JPG, PNG, atau WebP. Maksimal 5 MB.</small>
                ${doc.flyer_url ? '<button class="btn sm" type="button" data-champ-flyer-remove>Hapus flyer</button>' : ''}
              </div>
            </div>
          </div>
        </div>
      </section>

      <section class="ev-card">
        <div class="ev-card-head"><div><b>Kelas Championship</b>
          <span>Ambil kelas dari katalog club agar cocok dengan kelas Event. Publikasi dilakukan per kelas.</span></div>
          <span class="ev-pill">${classes.length} kelas · ${published} terbit</span></div>
        <div class="ev-class-list">${classRows
          || '<div class="event-empty-soft">Belum ada kelas di Championship. Tambahkan kelas dari katalog club di bawah.</div>'}</div>
        <div class="ev-card-foot">${classPicker}</div>
      </section>

      <section class="ev-card">
        <div class="ev-card-head"><div><b>Aturan default Championship</b>
          <span>Dipakai semua kelas yang tidak memiliki aturan khusus.</span></div>
          <span class="ev-pill">Default</span></div>
        ${champRuleEditorHtml(doc, 'default', doc.rules.default)}
      </section>

      <section class="ev-card">
        <div class="ev-card-head"><div><b>Event tertaut</b>
          <span>Hanya Event final dan tidak diarsip yang dihitung ke klasemen. Tautkan atau lepas Event dari Setup Event (maksimal satu Championship per Event).</span></div>
          <span class="ev-pill">${linked.length} Event</span></div>
        <div class="champ-linked-list">${champLinkedEventsHtml(linked)}</div>
      </section>
    </div>
  </div>`;
}
function renderChampionshipBadge(){
  const badge = $('championshipBadge');
  if(!badge) return;
  const count = (DATA.championships || []).length;
  badge.textContent = count;
  badge.classList.toggle('on', count > 0);
}
function renderChampionshipList(){
  const rows = DATA.championships || [];
  const published = rows.filter(row => Number(row.published_class_count || 0) > 0
    || row.status === 'published').length;
  const classes = rows.reduce((total, row) => total + Number(row.class_count || 0), 0);
  const events = rows.reduce((total, row) => total + Number(row.official_event_count || 0), 0);
  const summary = $('championshipSummary');
  if(summary){
    summary.innerHTML =
      `<span class="chip"><b>${rows.length}</b> Championship</span>`
      + `<span class="chip"><b>${published}</b> terbit</span>`
      + `<span class="chip"><b>${rows.length - published}</b> draft</span>`
      + `<span class="chip"><b>${classes}</b> kelas</span>`
      + `<span class="chip"><b>${events}</b> Event final</span>`;
  }
  const box = $('championshipList');
  if(!box) return;
  if(!rows.length){
    box.innerHTML = '<div class="event-empty-soft"><b style="display:block;color:var(--ink);margin-bottom:4px">Belum ada Championship</b>'
      + 'Buat Championship, tautkan Event final dari Setup Event, lalu publikasikan kelas yang siap tampil di website.</div>';
    return;
  }
  box.innerHTML = rows.map(item => {
    const isPublished = Number(item.published_class_count || 0) > 0
      || item.status === 'published';
    const classCount = Number(item.class_count || 0);
    const pubCount = Number(item.published_class_count || 0);
    return `<article class="event-card championship-card" data-championship-open="${esc(item.id)}" role="button" tabindex="0">
      <div class="event-card-main">
        <div class="event-card-eyebrow">
          <span class="event-status ${isPublished ? 'completed' : 'draft'}">${isPublished
            ? (classCount > 0 && pubCount >= classCount ? 'Terbit' : 'Sebagian terbit')
            : 'Draft'}</span>
          <span class="note">${esc(pubCount + ' dari ' + classCount + ' kelas terbit')}</span>
        </div>
        <h3>${esc(item.name || 'Championship')}</h3>
        <div class="event-sub">${esc(String(item.official_event_count || 0) + ' Event final · '
          + String(item.event_count || 0) + ' Event tertaut · ' + String(pubCount) + ' kelas di website')}</div>
      </div>
      <div class="event-card-side">
        <div class="event-card-actions">
          ${item.flyer_url ? '<span class="champ-list-flyer" aria-hidden="true">Flyer</span>' : ''}
          <button class="btn sm" type="button">Buka</button>
        </div>
      </div>
    </article>`;
  }).join('');
  bindChampionshipList(box);
}
function bindChampionshipList(box){
  if(!box) return;
  box.querySelectorAll('[data-championship-open]').forEach(node => {
    node.onclick = () => openChampionship(node.dataset.championshipOpen).catch(gagal);
    node.onkeydown = event => {
      if(event.key === 'Enter' || event.key === ' '){
        event.preventDefault();
        openChampionship(node.dataset.championshipOpen).catch(gagal);
      }
    };
  });
}
async function ensureChampionshipOptions(force){
  if(!force && (DATA.championships || []).length) return DATA.championships;
  try {
    const data = await api('/api/championship/list');
    DATA.championships = Array.isArray(data.championships) ? data.championships : [];
  } catch(e) {
    if(!Array.isArray(DATA.championships)) DATA.championships = [];
  }
  renderChampionshipBadge();
  return DATA.championships;
}
async function muatChampionshipList(){
  const data = await api('/api/championship/list');
  DATA.championships = Array.isArray(data.championships) ? data.championships : [];
  renderChampionshipList();
  renderChampionshipBadge();
}
function applyChampionshipDetail(data){
  DATA.championshipCurrent = data?.championship || null;
  DATA.championshipLinked = Array.isArray(data?.linked_events) ? data.linked_events : [];
  DATA.championshipStandings = data?.standings && typeof data.standings === 'object'
    ? data.standings : {};
  DATA.championshipSummary = data?.summary || null;
  DATA.championshipDirty = false;
  DATA.championshipRuleTables = {};
  if(DATA.championshipCurrent) champEnsureRules(DATA.championshipCurrent);
}
async function reloadChampionship(){
  const id = DATA.championshipCurrent?.id;
  if(!id) return;
  const data = await api('/api/championship?id=' + encodeURIComponent(id));
  applyChampionshipDetail(data);
  renderChampionshipDetail();
}
async function openChampionship(championshipId, options){
  if(!championshipId) return;
  const data = await api('/api/championship?id=' + encodeURIComponent(championshipId));
  applyChampionshipDetail(data);
  $('championshipListPane').hidden = true;
  $('championshipDetailPane').hidden = false;
  renderChampionshipDetail();
  window.scrollTo(0, options && Number.isFinite(Number(options.scroll))
    ? Number(options.scroll) : 0);
}
async function muatChampionshipPage(){
  await muatChampionshipList();
  if(DATA.championshipCurrent && $('championshipDetailPane')
      && !$('championshipDetailPane').hidden){
    if(DATA.championshipDirty) renderChampionshipDetail();
    else {
      try { await reloadChampionship(); }
      catch(e) { renderChampionshipDetail(); }
    }
  }
}
async function closeChampionshipDetail(force){
  if(!force && DATA.championshipDirty
      && !(await uiConfirm('Perubahan Championship belum disimpan. Kembali ke daftar tanpa menyimpan?', {
        title:'Kembali tanpa menyimpan?', okLabel:'Kembali', danger:true
      }))) return;
  DATA.championshipDirty = false;
  DATA.championshipCurrent = null;
  DATA.championshipLinked = [];
  DATA.championshipStandings = {};
  DATA.championshipSummary = null;
  DATA.championshipRuleTables = {};
  $('championshipDetailPane').hidden = true;
  $('championshipListPane').hidden = false;
  renderChampionshipList();
  renderChampionshipBadge();
}
function newChampionship(){
  if(DATA.championshipBusy) return;
  const doc = {
    id: eventUid(),
    club_id: DATA.club?.club_id || null,
    name: 'Championship Baru',
    flyer_url: null,
    status: 'draft',
    published_at: null,
    published_classes: {},
    published_standings: {},
    classes: [],
    rules: {default: champDefaultRules(), classes: {}},
    revision: 0
  };
  champEnsureRules(doc);
  DATA.championshipCurrent = doc;
  DATA.championshipLinked = [];
  DATA.championshipStandings = {};
  DATA.championshipSummary = null;
  DATA.championshipRuleTables = {};
  DATA.championshipDirty = true;
  $('championshipListPane').hidden = true;
  $('championshipDetailPane').hidden = false;
  renderChampionshipDetail();
  const input = $('champNameInput');
  if(input){ input.focus(); input.select(); }
  window.scrollTo(0, 0);
}
function champMarkDirty(){
  if(DATA.championshipDirty) return;
  DATA.championshipDirty = true;
  renderChampionshipHeader();
}
async function saveChampionshipDraft(silent){
  const doc = DATA.championshipCurrent;
  if(!doc || DATA.championshipBusy) return false;
  if(!String(doc.name || '').trim()){
    toast('Nama Championship wajib diisi');
    return false;
  }
  DATA.championshipBusy = true;
  renderChampionshipHeader();
  try {
    const payload = prepareChampionshipDocument(doc);
    const data = await api('/api/championship/save', {championship: payload});
    DATA.championshipCurrent = data.championship || doc;
    champEnsureRules(DATA.championshipCurrent);
    DATA.championshipDirty = false;
    DATA.championshipRuleTables = {};
    try {
      const detail = await api('/api/championship?id='
        + encodeURIComponent(DATA.championshipCurrent.id));
      applyChampionshipDetail(detail);
    } catch(e) {
      DATA.championshipSummary = data.summary || DATA.championshipSummary;
    }
    await muatChampionshipList();
    renderChampionshipDetail();
    if(!silent) toast('Championship disimpan');
    return true;
  } catch(e) {
    gagal(e);
    return false;
  } finally {
    DATA.championshipBusy = false;
    renderChampionshipHeader();
  }
}
async function publishChampionshipClass(classId, published){
  let doc = DATA.championshipCurrent;
  if(!doc || DATA.championshipBusy) return;
  const exists = (DATA.championships || []).some(item =>
    String(item.id) === String(doc.id));
  if(DATA.championshipDirty || !exists){
    const saved = await saveChampionshipDraft(true);
    if(!saved) return;
    doc = DATA.championshipCurrent;
    if(!doc) return;
  }
  DATA.championshipBusy = true;
  renderChampionshipHeader();
  try {
    const data = await api('/api/championship/publish', {
      championship_id: doc.id, class_id: classId, published: !!published
    });
    DATA.championshipCurrent = data.championship || doc;
    champEnsureRules(DATA.championshipCurrent);
    DATA.championshipDirty = false;
    DATA.championshipRuleTables = {};
    try {
      const detail = await api('/api/championship?id='
        + encodeURIComponent(DATA.championshipCurrent.id));
      applyChampionshipDetail(detail);
    } catch(e) {
      DATA.championshipSummary = data.summary || DATA.championshipSummary;
    }
    await muatChampionshipList();
    renderChampionshipDetail();
    toast(published ? 'Kelas dipublikasikan ke website' : 'Kelas ditarik dari website');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.championshipBusy = false;
    renderChampionshipHeader();
  }
}
async function deleteCurrentChampionship(){
  const doc = DATA.championshipCurrent;
  if(!doc || DATA.championshipBusy) return;
  if(!(await uiConfirm('Hapus Championship ' + (doc.name || '') + '? Event yang tertaut akan dilepas dan snapshot website dihapus. Data Event tidak ikut terhapus.', {
    title:'Hapus Championship?', okLabel:'Hapus', danger:true
  }))) return;
  const exists = (DATA.championships || []).some(item =>
    String(item.id) === String(doc.id));
  DATA.championshipBusy = true;
  renderChampionshipHeader();
  try {
    if(exists) await api('/api/championship/delete', {championship_id: doc.id});
    DATA.championshipCurrent = null;
    DATA.championshipDirty = false;
    await closeChampionshipDetail(true);
    await muatChampionshipList();
    toast('Championship dihapus');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.championshipBusy = false;
  }
}
async function uploadChampionshipFlyer(file){
  const doc = DATA.championshipCurrent;
  if(!file || !doc || DATA.championshipBusy) return;
  if(!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)){
    toast('Flyer harus JPG, PNG, atau WebP');
    return;
  }
  if(file.size > 5 * 1024 * 1024){
    toast('Ukuran flyer maksimal 5 MB');
    return;
  }
  const exists = (DATA.championships || []).some(item =>
    String(item.id) === String(doc.id));
  if(DATA.championshipDirty || !exists){
    const saved = await saveChampionshipDraft(true);
    if(!saved) return;
  }
  DATA.championshipBusy = true;
  renderChampionshipHeader();
  try {
    const raw = await readFileBase64(file);
    const result = await api('/api/championship/flyer', {
      championship_id: DATA.championshipCurrent.id,
      content_type: file.type,
      data: raw
    });
    DATA.championshipCurrent.flyer_url = result.url;
    champMarkDirty();
    renderChampionshipDetail();
    toast('Flyer diunggah. Simpan Championship untuk menerapkan.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.championshipBusy = false;
    renderChampionshipHeader();
  }
}
function handleChampionshipEdit(e){
  const field = e.target;
  const doc = DATA.championshipCurrent;
  if(!field || !doc || !field.matches) return;
  if(field.id === 'champFlyerInput'){
    uploadChampionshipFlyer(field.files?.[0]);
    return;
  }
  if(field.dataset.champField === 'name'){
    doc.name = field.value;
    const title = $('championshipTitle');
    if(title) title.textContent = doc.name || 'Championship';
    champMarkDirty();
    return;
  }
  const fromInput = e.type === 'input';
  if(fromInput && field.matches('select, input[type="checkbox"], input[type="radio"]'))
    return;
  if(field.dataset.champOverride != null){
    const classId = String(field.dataset.champOverride);
    doc.rules.classes = doc.rules.classes || {};
    if(field.checked){
      if(!doc.rules.classes[classId])
        doc.rules.classes[classId] = champNormalizeRuleForUi(
          cloneEvent(doc.rules.default));
    } else {
      delete doc.rules.classes[classId];
    }
    champMarkDirty();
    renderChampionshipDetail();
    return;
  }
  if(field.dataset.champPointsIndex != null){
    const raw = String(field.dataset.champPointsIndex);
    const cut = raw.lastIndexOf(':');
    if(cut < 0) return;
    const scope = raw.slice(0, cut);
    const index = Number(raw.slice(cut + 1));
    const rules = champRulesForScope(doc, scope);
    if(!rules || !Number.isInteger(index) || index < 0) return;
    if(!Array.isArray(rules.points_table) || !rules.points_table.length)
      rules.points_table = champDefaultTable();
    if(index >= rules.points_table.length) return;
    const number = field.value === '' ? 0 : Number(field.value);
    if(Number.isFinite(number) && number >= 0)
      rules.points_table[index] = Math.min(100000, number);
    else if(!fromInput)
      rules.points_table[index] = 0;
    if(rules.points_mode === 'event_position')
      rules.direction = champDirectionForTable(rules.points_table);
    champMarkDirty();
    if(!fromInput) renderChampionshipDetail();
    return;
  }
  const rule = field.dataset.champRule;
  if(rule){
    const scope = field.dataset.champScope || 'default';
    const rules = champRulesForScope(doc, scope);
    if(!rules) return;
    if(rule === 'points_mode'){
      rules.points_mode = field.value === 'event_points'
        ? 'event_points' : 'event_position';
      if(rules.points_mode === 'event_position')
        rules.direction = champDirectionForTable(rules.points_table);
      champMarkDirty();
      renderChampionshipDetail();
      return;
    }
    if(rule === 'direction'){
      rules.direction = field.value === 'low' ? 'low' : 'high';
      champMarkDirty();
      return;
    }
    if(rule === 'missing_points'){
      const number = Number(field.value);
      rules.missing_points = Number.isFinite(number) && number > 0 ? number : 0;
      champMarkDirty();
      return;
    }
    if(rule === 'drop_worst'){
      const number = Number(field.value);
      rules.drop_worst = Number.isFinite(number) && number > 0
        ? Math.max(0, Math.min(50, Math.round(number))) : 0;
      champMarkDirty();
      return;
    }
    if(rule === 'drop_missing'){
      rules.drop_missing = !!field.checked;
      champMarkDirty();
      return;
    }
  }
}
async function handleChampionshipClick(e){
  const doc = DATA.championshipCurrent;
  if(!doc) return;
  const button = e.target && e.target.closest
    ? e.target.closest('button') : null;
  if(!button || !button.dataset) return;
  const d = button.dataset;
  if(d.champFlyerRemove != null){
    doc.flyer_url = null;
    champMarkDirty();
    renderChampionshipDetail();
    toast('Flyer dihapus. Simpan Championship untuk menerapkan.');
    return;
  }
  if(d.champEventOpen != null){
    const champId = doc.id;
    DATA.championshipReturnScroll = (typeof window !== 'undefined' && window.scrollY) || 0;
    await show('event');
    await openEvent(String(d.champEventOpen), {fromChampionship: champId});
    return;
  }
  if(d.champClassAdd != null){
    const pick = $('champClassPick');
    const classId = pick?.value;
    if(!classId){ toast('Pilih kelas dari katalog'); return; }
    const item = (DATA.classes || []).find(row => String(row.id) === String(classId));
    if(!item){ toast('Kelas tidak ditemukan'); return; }
    doc.classes = doc.classes || [];
    if(doc.classes.some(klass => String(klass.id) === String(item.id))){
      toast('Kelas sudah ada di Championship');
      return;
    }
    doc.classes.push({id:item.id, name:item.name});
    champMarkDirty();
    renderChampionshipDetail();
    toast('Kelas ditambahkan ke Championship');
    return;
  }
  if(d.champClassRemove != null){
    const classId = String(d.champClassRemove);
    const klass = (doc.classes || []).find(item => String(item.id) === classId);
    const published = champClassPublished(doc, classId);
    if(published && !(await uiConfirm('Keluarkan kelas ' + (klass?.name || '') + ' dari Championship? Snapshot website kelas ini ikut dihapus saat Championship disimpan.', {
      title:'Keluarkan kelas?', okLabel:'Keluarkan', danger:true
    }))) return;
    doc.classes = (doc.classes || []).filter(item => String(item.id) !== classId);
    if(doc.rules.classes) delete doc.rules.classes[classId];
    if(doc.published_classes) delete doc.published_classes[classId];
    if(doc.published_standings) delete doc.published_standings[classId];
    champMarkDirty();
    renderChampionshipDetail();
    toast('Kelas dikeluarkan. Simpan Championship untuk menerapkan.');
    return;
  }
  if(d.champPublish != null){
    const classId = String(d.champPublish);
    const currently = d.champPublished === '1'
      || champClassPublished(doc, classId);
    await publishChampionshipClass(classId, !currently);
    return;
  }
  if(d.champPointsAdd != null || d.champPointsRemove != null
      || d.champPointsReset != null){
    const scope = String(d.champPointsAdd ?? d.champPointsRemove
      ?? d.champPointsReset);
    const rules = champRulesForScope(doc, scope);
    if(!rules) return;
    let table = Array.isArray(rules.points_table) && rules.points_table.length
      ? rules.points_table.slice() : champDefaultTable();
    if(d.champPointsReset != null){
      table = champDefaultTable();
    } else if(d.champPointsAdd != null){
      const direction = champTableDirection(table) || 'high';
      const step = direction === 'low' ? 1 : -1;
      const target = Math.min(200, Math.max(table.length, 5) + 5);
      while(table.length < target){
        const last = Number(table[table.length - 1]) || 0;
        table.push(Math.max(0, last + step));
      }
    } else {
      table = table.slice(0, Math.max(5, table.length - 5));
    }
    rules.points_table = table.slice(0, 200);
    if(rules.points_mode === 'event_position')
      rules.direction = champDirectionForTable(rules.points_table);
    champMarkDirty();
    renderChampionshipDetail();
    return;
  }
  if(d.champTbAdd != null){
    const scope = String(d.champTbAdd);
    const rules = champRulesForScope(doc, scope);
    if(!rules) return;
    const pick = document.getElementById('champTbPick-' + scope)
      || $('champTbPick-' + scope);
    const key = pick?.value;
    if(!key) return;
    rules.tie_break = (rules.tie_break || []).slice();
    if(!rules.tie_break.includes(key)) rules.tie_break.push(key);
    champMarkDirty();
    renderChampionshipDetail();
    return;
  }
  if(d.champTbDel != null || d.champTbUp != null
      || d.champTbDown != null || d.champTbReset != null){
    const raw = String(d.champTbDel ?? d.champTbUp ?? d.champTbDown
      ?? d.champTbReset ?? '');
    const cut = raw.lastIndexOf(':');
    if(cut < 0) return;
    const scope = raw.slice(0, cut);
    const index = Number(raw.slice(cut + 1));
    const rules = champRulesForScope(doc, scope);
    if(!rules) return;
    const list = (rules.tie_break || []).slice();
    if(d.champTbDel != null){
      if(list.length <= 1){ toast('Minimal satu tie-break'); return; }
      if(index >= 0 && index < list.length) list.splice(index, 1);
    } else {
      const delta = d.champTbUp != null ? -1 : 1;
      const target = index + delta;
      if(index < 0 || index >= list.length || target < 0 || target >= list.length)
        return;
      [list[index], list[target]] = [list[target], list[index]];
    }
    rules.tie_break = list;
    champMarkDirty();
    renderChampionshipDetail();
    return;
  }
}
$('championshipNew').onclick = () => newChampionship();
$('championshipBack').onclick = () => closeChampionshipDetail(false);
$('championshipSave').onclick = () => saveChampionshipDraft(false);
$('championshipDelete').onclick = () => deleteCurrentChampionship();
$('championshipSetup').addEventListener('input', handleChampionshipEdit);
$('championshipSetup').addEventListener('change', handleChampionshipEdit);
$('championshipSetup').addEventListener('click', handleChampionshipClick);

(async function init(){
  try{
    const pending = whenAuth();
    if(pending) await pending;
    await muatAwal();
    if(sesi && sesi.status === 'done') raceFinishedNotice = sesi.session_id;
    if(window.YurLapsEvents && typeof window.YurLapsEvents.onRaceEvent === 'function')
      window.YurLapsEvents.onRaceEvent(applyRaceUiEvent);
    if(window.YurLapsEvents && typeof window.YurLapsEvents.onDecoderNoise === 'function')
      window.YurLapsEvents.onDecoderNoise(setDecoderNoise);
    await renderHistory();
    show(DATA.activeEvent ? 'quickrace' : 'practice');
    // Jangan menimpa keadaan sesi: kalau aplikasi dibuka ulang di tengah
    // balapan, timer & label LIVE harus lanjut, bukan kembali ke SIAP.
    const st = sesi ? sesi.status : 'idle';
    const target = sesi && sesi.cfg && sesi.cfg.target === 'time'
      ? sesi.cfg.value * 1000 : 0;
    $('qrClock').textContent = target
      ? fmtClock(Math.max(0, target - (sesi.elapsed_ms || 0)))
      : fmtClock((sesi && sesi.elapsed_ms) || 0);
    renderRaceStatus();
    setInterval(refreshRace,300);
    segarkanDecoder();
    await refreshPractice();
    await refreshAccount();
    setInterval(refreshPractice, 4000);
    setInterval(refreshAccount, 5000);
    setInterval(refreshClub,10000);
    setInterval(refreshOpenEvent,10000);
    window.addEventListener('focus', () => { refreshOpenEvent(); });
  }catch(e){
    toast(e.message || 'Gagal memuat data dari layanan lokal');
    document.body.insertAdjacentHTML('beforeend',
      '<div class="modal"><div class="dlg"><h2>Layanan lokal tidak menjawab</h2>'
      + '<div class="sub">' + esc(e.message || '') + '</div>'
      + '<div class="note">Aplikasi ini memerlukan proses YurLaps di komputer yang sama. '
      + 'Tutup lalu jalankan ulang YurLaps.</div></div></div>');
  }
  setTimeout(()=>{const s=$('startupSplash'); if(s){s.classList.add('hide');setTimeout(()=>s.hidden=true,550);}},700);
})();
})();
