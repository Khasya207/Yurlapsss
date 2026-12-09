/* ============================================================================
   YurLaps — timing UI. Local APIs own persistence, decoder timing and cloud sync.
   ========================================================================== */
(function(){
'use strict';

const BASE = (window.__YURLAPS_CFG__ && window.__YURLAPS_CFG__.base) || '';
const ACCESS_QUERY = new URLSearchParams(window.location.search).get('t');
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
  '/api/track','/api/track/delete','/api/tracks/sync','/api/preset','/api/preset/delete'];
async function api(path, body){
  const opt = { headers: {} };
  const route=path.split('?')[0];
  // LAN/browser launches may protect the local API with ?t=TOKEN. Preserve
  // that token for every fetch so the UI does not silently look empty.
  if (ACCESS_QUERY && !/[?&]t=/.test(path)) path += (path.includes('?') ? '&' : '?') + 't=' + encodeURIComponent(ACCESS_QUERY);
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
    throw new Error(j.error || ('Permintaan gagal (' + r.status + ')'));
  }
  return j;
}

/* ============================================================================
   STATE LOKAL UI
   ========================================================================== */
const DATA = {
  club:null, ringkasan:{}, track:[], member:[], preset:[], classes:[],
  activeEvent:null, events:[], eventFormats:{}, eventCurrent:null,
  eventResults:[], eventStandings:[], eventQualifying:[], eventDirty:false,
  eventTab:'setup', eventClassFilter:null, eventBusy:false,
  eventStageEdit:null, eventStageDraft:[], eventStageFilter:'all',
  eventTimingStage:null, eventLastActiveId:null, classCatalogOpen:false,
  classDraft:null, classEditingId:null, eventCheckin:null,
  eventPracticeState:null, eventPracticeWasActive:false,
  eventPracticeNotice:null, eventPracticeEnd:null, eventPracticeStopping:false,
  eventStageOverride:false
};
const state = { trackId:null, presetId:null, peserta:[] };
let sesi = null;        // snapshot dari server
let dirty = false;
let toastTimer = null;

function toast(msg){
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('on'), 2200);
}
function gagal(e){ toast(e && e.message ? e.message : String(e)); }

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
async function muatAwal(){
  const b = await api('/api/club/bootstrap');
  DATA.club = b.club || {};
  DATA.ringkasan = b.ringkasan || {};
  DATA.track = b.tracks || [];
  DATA.member = b.members || [];
  DATA.classes = b.classes || [];
  DATA.preset = b.presets || [];
  DATA.activeEvent = b.active_event || null;
  sesi = b.race;
  state.trackId = sesi.track_id || (DATA.track[0] && DATA.track[0].id) || null;
  const c = sesi.cfg || {};
  const cocok = DATA.preset.find(p => p.id === c.preset_id)
    || DATA.preset.find(p => p.name === c.nama);
  state.presetId = cocok ? cocok.id : ((DATA.preset[0] && DATA.preset[0].id) || null);
  pulihkanPeserta();
  try { DATA.events = (await api('/api/event/list')).events || []; } catch(e) { DATA.events = []; }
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

async function segarkanSesi(){
  const previousActive = DATA.activeEvent;
  const r = await api('/api/race/state');
  sesi = r.race;
  DATA.activeEvent = r.active_event || null;
  if(previousActive?.mode === 'practice' && !DATA.activeEvent)
    DATA.eventPracticeEnd = previousActive;
  if(window.YurLapsEvents) window.YurLapsEvents.race(sesi, DATA.activeEvent);
  return sesi;
}

/* ============================================================================
   NAVIGASI
   ========================================================================== */
const VIEWS = ['practice','quickrace','event','history','member','guest','track','decoder','sound'];
function show(v){
  if(v !== 'event' && DATA.eventDirty && $('eventDetailPane') && !$('eventDetailPane').hidden){
    if(!confirm('Perubahan setup Event belum disimpan. Tinggalkan Event tanpa menyimpan?')) return;
    DATA.eventDirty = false;
    $('eventDetailPane').hidden = true;
    $('eventListPane').hidden = false;
  }
  VIEWS.forEach(k => { const s = $('view-' + k); if(s) s.style.display = (k === v) ? '' : 'none'; });
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('on', b.dataset.view === v));
  window.scrollTo(0,0);
  if(v === 'history') renderHistory();
  if(v === 'practice'){renderPractice();refreshPractice();}
  if(v === 'event') muatEventPage().catch(gagal);
  if(v === 'member') renderMember();
  if(v === 'guest') { renderGuest(); refreshGuestCapture(); }
  if(v === 'track') renderTrackPage();
  if(v === 'decoder'){ segarkanDecoder(); renderDecoderLog(); }
  if(v === 'sound' && window.YurLapsSound) window.YurLapsSound.load();
}
document.querySelectorAll('.tab').forEach(t => t.onclick = () => show(t.dataset.view));

/* ============================================================================
   RENDER: TRACK + PRESET + CHIPS
   ========================================================================== */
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
  $('trackMeta').innerHTML =
    `<b>${nSesi} sesi di track ini</b><span>Rekor: ${fmtLap(t.best_ms)} · ${esc(t.holder || '—')}`
    + (t.loop_width_m ? ` · lebar loop ${t.loop_width_m} m` : ' · lebar loop belum diisi') + `</span>`;
  $('trackSrc').textContent = t.synced ? 'dari website' : 'lokal · belum sinkron';
}
function renderPresetSelect(){
  const sel = $('selPreset');
  if(DATA.activeEvent){
    const active = DATA.activeEvent;
    sel.innerHTML = `<option value="">${esc(active.stage_name || 'Babak Event')} · Event</option>`;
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
function renderWarnings(){
  const strip=$('warnStrip');
  if(!strip)return;
  const open=unresolvedWarnings();
  strip.hidden=!open.length;
  if(!open.length)return;
  const names=[...new Set(open.map(w=>w.name))];
  $('warnText').textContent=open.length+' lap perlu diperiksa'
    +(names.length?' · '+names.slice(0,3).join(', ')+(names.length>3?'…':'')+'':'')
    +' — periksa, lalu tandai “Lap benar” atau koreksi.';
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
  const done=!!(sesi&&sesi.status==='done');
  const lap=p.n_lap??(p.laps||[]).length;
  const target=sesi&&sesi.cfg&&sesi.cfg.target==='laps'?Number(sesi.cfg.value):null;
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
    if(body)body.innerHTML='';
    kosong.style.display='';tower.style.display='none';
    state.selectedUid=null;
    $('detailCard').hidden=true;
    $('boardHint').textContent='Klik baris driver untuk membuka detail.';
    return;
  }
  kosong.style.display='none';tower.style.display='';
  if(state.selectedUid&&!baris.some(p=>p.uid===state.selectedUid))state.selectedUid=null;
  const oldRows=new Map([...body.querySelectorAll('.row')].map(row=>[row.dataset.uid,row]));
  const oldTops=new Map([...oldRows.values()].map(row=>[row.dataset.uid,rectTop(row)]));
  const moves=new Map(baris.map(p=>[p.uid,movementFor(p.uid,Number(p.pos)||0)]));
  const keep=new Set(baris.map(p=>p.uid));
  for(const [uid,row] of oldRows){
    if(!keep.has(uid)){if(row.remove)row.remove();else if(body.removeChild)body.removeChild(row);oldRows.delete(uid);}
  }
  const done=status==='done';
  const rendered=new Map();
  baris.forEach((p,i)=>{
    let row=oldRows.get(p.uid);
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
    row.className='tower-row row'
      +(state.selectedUid===p.uid?' sel open':'')
      +(flash?' lap-flash':'')
      +(nc?' nc':'');
    row.innerHTML=towerRowHtml(p,i,moves.get(p.uid)||0);
    if(row.setAttribute)row.setAttribute('aria-expanded',state.selectedUid===p.uid?'true':'false');
    body.appendChild(row);
    rendered.set(p.uid,row);
    if(flash&&row.classList){
      if(row.__flashTimer)clearTimeout(row.__flashTimer);
      row.__flashTimer=setTimeout(()=>row.classList.remove('lap-flash'),700);
    }
  });
  if(!reducedMotion()){
    baris.forEach(p=>{
      const row=rendered.get(p.uid),oldTop=oldTops.get(p.uid);
      if(!row||oldTop==null||!row.animate)return;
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
  $('dLapList').innerHTML=lap.length?'<div class="table-scroll"><table><thead><tr><th>Lap</th><th>Waktu</th><th>Δ best</th><th>Sumber</th><th>RSSI</th><th>Hit</th><th>Passing µs</th><th>Speed</th></tr></thead><tbody>'+lap.map((ms,i)=>{
    const m=meta[i]||{};
    const v=m.source==='estimated'?{}:(m.decoder_timecode!=null?passByTime.get(m.decoder_timecode):passes[i])||{};
    return {ms,i,passing:v,meta:m};
  }).reverse().map(({ms,i,passing:v,meta:m})=>{
    const best=p.best_ms!=null&&Math.round(ms)===Math.round(p.best_ms);
    const delta=p.best_ms==null?'—':best?'Best':`+${((ms-p.best_ms)/1000).toFixed(3)}`;
    return `<tr><td>L${i+1}</td><td class="${best?'best':'num'}">${fmtLap(ms)}</td><td class="num delta">${delta}</td><td>${m.source==='estimated'?'<span class="est-tag">estimasi</span>':m.merged_from?'<span class="est-tag merged">gabung</span>':'real'}</td><td>${numeric(v.rssi,1)}</td><td>${numeric(v.hit_count)}</td><td>${numeric(v.pass_duration_us)}</td><td>${speed(v.speed_kmh)}</td></tr>`;
  }).join('')+'</tbody></table></div>':'<div class="note">Belum ada lap untuk driver ini.</div>';
  $('dGraph').innerHTML=lapChartHtml(p);
}

function renderLog(){
  const log=sesi?.log||[];
  $('pLogN').textContent=log.length+' terakhir';
  const labels={origin:'Start clock',lap:'Lap tercatat',finished:'Finish',ignored:'Diabaikan'};
  $('pLog').innerHTML=log.length?'<div class="table-scroll"><table><thead><tr><th>Driver / TP</th><th>Status</th><th>RSSI</th><th>Hit</th><th>Passing µs</th><th>Waktu decoder</th></tr></thead><tbody>'+log.map(e=>`<tr class="${e.skip?'skip':''}"><td class="nm">${esc(e.nama)}<small>TP ${esc(e.transponder)}</small></td><td title="${esc(e.alasan||'')}">${esc(e.alasan||labels[e.status]||(e.skip?'Diabaikan':'Lap '+e.lap))}</td><td class="num">${numeric(e.rssi,1)}</td><td class="num">${numeric(e.hit_count)}</td><td class="num">${numeric(e.dur_us)}</td><td class="num">${numeric(e.decoder_timecode)}</td></tr>`).join('')+'</tbody></table></div>':'<div class="note">Belum ada passing pada tampilan ini. Setiap passing, termasuk yang diabaikan, dicatat di sini.</div>';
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
function practiceDetail(item, tp){
  const d=practiceRows(item).find(row=>String(row.tp)===String(tp));if(!d)return;
  reportRaceId=null;
  $('sesiTitle').textContent=d.name+' · Practice';
  $('sesiSub').textContent=`${item.track_name||'Track'} · ${fmtTgl(item.started_at)}${item.ended_at?' – '+fmtTgl(item.ended_at):' · sesi aktif'} · ${item.sync==='terkirim'?'tersinkron':item.ended_at?'menunggu sinkronisasi':'mencatat latihan'}`;
  const passes=d.passings.length?d.passings:d.lapTimes.map((ms,i)=>({seq:i+1,lap_ms:ms}));
  $('sesiBody').innerHTML=`<div class="practice-detail-banner"><b>${esc(d.fullName)} · TP ${esc(d.tp)}</b><span>Privasi dikelola pemilik akun di website. Practice tidak masuk rekor race track.</span></div>
    <div class="metrics practice-metrics">${[['Laps',d.laps],['Total time',fmtLap(d.total)],['Best lap',fmtLap(d.best)],['Top3 avg',fmtLap(d.top3)],['Top3 consecutive',fmtLap(d.cons)],['P80 avg',fmtLap(d.p80)],['Consistency',d.consistency==null?'—':d.consistency.toFixed(1)+'%'],['Top speed',speed(d.topSpeed)]].map(([label,value])=>`<div class="metric"><span>${label}</span><b>${value}</b></div>`).join('')}</div>
    <h3>Detail setiap lap</h3><div class="report-table"><table><thead><tr><th>Lap</th><th>Waktu lap</th><th>Selisih best</th><th>Waktu passing</th><th>RSSI · dB</th><th>Hit</th><th>Passing · µs</th><th>Speed</th></tr></thead><tbody>${passes.map((p,i)=>`<tr><td>${p.origin?'Start':p.seq??i+1}</td><td class="${p.lap_ms===d.best?'best':'num'}">${fmtLap(p.lap_ms)}</td><td class="num">${p.lap_ms!=null&&d.best!=null?'+'+((p.lap_ms-d.best)/1000).toFixed(3):'—'}</td><td class="num">${p.at?esc(fmtTgl(p.at)):p.decoder_timecode!=null?numeric(p.decoder_timecode)+' ms':'—'}</td><td class="num">${numeric(p.rssi,1)}</td><td class="num">${numeric(p.hit_count)}</td><td class="num">${numeric(p.pass_duration_us)}</td><td class="num">${speed(p.speed_kmh)}</td></tr>`).join('')||'<tr><td colspan="8" class="empty">Passing pertama membuka clock. Menunggu lap pertama.</td></tr>'}</tbody></table></div>`;
  $('sesiPdf').style.display='none';$('modalSesi').hidden=false;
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
    if(!confirm(message))return;
    b.disabled=true;
    try{await api('/api/practice/delete',{id:b.dataset.practiceDelete});await refreshPractice();toast('Sesi lokal dihapus');}
    catch(e){b.disabled=false;gagal(e);}
  });
  $('practiceClock').textContent=new Date().toLocaleTimeString('id-ID',{hour:'2-digit',minute:'2-digit'});
}
$('practiceClose').onclick=async()=>{
  if(!confirm('Tutup semua sesi Practice aktif dan simpan hasilnya sekarang?'))return;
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
    if(missing.length){toast('Isi nama TTS terlebih dahulu: '+missing.map(p=>p.nick||p.name).join(', '));show('member');return;}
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
  const before=sesi?.status;
  try{
    await segarkanSesi();
    await handleEventPracticeAutoEnd();
    await refreshEventTiming();
    renderChips();renderWarnings();renderBoard();renderDetail();renderLog();renderTombol();renderRaceStatus();
    if(!$('modalLap').hidden)renderLapModal();
    if(before!=='done'&&sesi.status==='done'
        &&DATA.activeEvent?.mode!=='practice'&&!DATA.eventPracticeEnd)selesaiTampil();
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
  if(DATA.activeEvent?.mode === 'practice'){ stopEventPractice(); return; }
  if(DATA.activeEvent){
    const a = DATA.activeEvent;
    if(confirm('Stop timing babak ' + (a.stage_name || 'Event')
        + '? Hasil belum masuk Event sampai tombol Simpan hasil babak ditekan.'))
      selesai('dihentikan operator');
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
  $('cdLayer').hidden=true;
  $('liveTag').className = 'live idle';
  $('liveTag').innerHTML = '<i></i>SELESAI';
  $('asideDec').textContent = 'aktif · menunggu lintasan';
  renderAll();
  if(DATA.activeEvent){
    renderEventLiveBar();
    toast('Timing babak selesai · simpan hasil atau batalkan babak');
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
  const eventRace=!!DATA.activeEvent;
  $('btnStart').disabled=locked||!state.presetId||!trackAktif();
  $('btnStart').style.display=st==='idle'?'':'none';
  $('btnStart').innerHTML=SVG_PLAY+' Start';
  $('btnResume').style.display=paused&&sesi.start_decoder_ts!=null?'':'none';
  $('btnResume').disabled=false;
  $('btnReset').style.display=!eventRace&&sesi?.can_reset?'':'none';
  $('btnFinish').style.display=['live','countdown','paused'].includes(st)?'':'none';
  $('btnFinish').disabled=!['live','countdown','paused'].includes(st);
  $('btnReview').style.display=!eventRace&&unresolved?'':'none';
  ['btnPeserta','selTrack','selPreset','gearBtnTop','accountClub','btnTrackAdd'].forEach(id=>$(id).disabled=locked);
  $('menuLogout').disabled=locked;
  if(eventRace){
    const a=DATA.activeEvent;
    $('qrLead').textContent=st==='done'
      ? 'Timing '+(a.stage_name||'babak')+' selesai. Simpan hasil atau batalkan babak dari banner Event.'
      :st==='countdown'?'Countdown babak Event berjalan. Leaderboard tetap terlihat.'
      :st==='paused'?'Timing babak Event dijeda. Lanjutkan timing atau batalkan babak.'
      :st==='live'?'Babak Event berjalan. Lap tercatat dari decoder; hasil disimpan dari banner Event.'
      :'Babak Event aktif. Buka Event untuk melihat jadwal.';
    return;
  }
  $('qrLead').textContent=paused?'Timing dilanjutkan tanpa menunggu status decoder.'
    :st==='live'?'Sesi berjalan. Lap tercatat dari decoder.'
    :st==='countdown'?'Countdown berjalan. Leaderboard tetap terlihat.'
    :st==='done'?sesi.can_reset?(sesi.saved_id?'Sesi tersimpan.':'Sesi dibuang.')+' Tekan Reset untuk menyiapkan race berikutnya.':'Sesi selesai. Pilih Simpan / buang sesi sebelum Reset.'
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
  result:'Total waktu dari clock mulai sampai finis. Jumlah lap tetap menjadi urutan pertama.',
  best:'Satu lap penuh tercepat. Lap pembuka tidak dihitung.',
  top3:'Rata-rata tiga lap penuh tercepat. Butuh minimal tiga lap nyata.',
  top5:'Rata-rata lima lap penuh tercepat. Butuh minimal lima lap nyata.',
  consecutive:'Rata-rata tiga lap berurutan terbaik. Lap estimasi memutus rangkaian.',
  consecutive5:'Rata-rata lima lap berurutan terbaik. Lap estimasi memutus rangkaian.'
};
const RANK_META={
  position:{label:'Posisi lintasan',key:'total_ms',pair:3},
  result:{label:'Total waktu',key:'total_ms',pair:3},
  best:{label:'Lap tercepat',key:'best_ms',pair:3},
  top3:{label:'Rata-rata 3 lap',key:'top3_ms',pair:3},
  top5:{label:'Rata-rata 5 lap',key:'top5_ms',pair:5},
  consecutive:{label:'3 lap berurutan',key:'consecutive_ms',pair:3},
  consecutive5:{label:'5 lap berurutan',key:'consecutive5_ms',pair:5}
};
const RANK_LABEL={position:'Posisi lintasan (lama)',result:'Total waktu',
  best:'Lap tercepat',top3:'Rata-rata 3 lap tercepat',top5:'Rata-rata 5 lap tercepat',
  consecutive:'3 lap berurutan terbaik',consecutive5:'5 lap berurutan terbaik'};
function presetConfig(p){
  const v=p||{},target=v.target||'time';
  const value=v.value ?? (target==='time'?180:10);
  const start=v.start_mode||'grid';
  const rank=(v.rank==='lapsTime'||v.rank==='position')?'result':(v.rank||'result');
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
function bukaSetting(id=state.presetId){
  if(sesi&&sesi.status!=='idle'){toast('Reset sesi lebih dahulu untuk mengubah preset');return;}
  editPresetId=id||null;
  const p=DATA.preset.find(x=>x.id===editPresetId)||presetConfig(sesi&&sesi.cfg);
  fillPreset(p);renderEditPresetSelect();$('modalSetting').hidden=false;
}
$('gearBtnTop').onclick=()=>bukaSetting();
$('editPresetSelect').onchange=()=>{editPresetId=$('editPresetSelect').value||null;fillPreset(DATA.preset.find(p=>p.id===editPresetId));renderEditPresetSelect();};
$('presetNew').onclick=()=>{editPresetId=null;fillPreset({name:'Preset baru',target:'laps',value:10,rank:'result',lap_finish_mode:'current_lap'});renderEditPresetSelect();$('setName').focus();};
$('presetDuplicate').onclick=()=>{const c=readPresetForm();if(!c)return;editPresetId=null;fillPreset({...c,name:c.name+' (salinan)'});renderEditPresetSelect();$('setName').focus();};
$('presetDelete').onclick=async()=>{
  const p=DATA.preset.find(x=>x.id===editPresetId);if(!p||DATA.preset.length<=1)return;
  if(!confirm('Hapus preset "'+p.name+'"? Hasil race lama tetap tersimpan.'))return;
  try{const r=await api('/api/preset/delete',{id:p.id});DATA.preset=r.presets||[];state.presetId=DATA.preset[0]?.id||null;await applyPreset(state.presetId);bukaSetting(state.presetId);toast('Preset dihapus');}catch(e){gagal(e);}
};
function tutupPreset(){
  $('modalSetting').hidden=true;
  hideHelp();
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
  try{const r=await api('/api/preset',body);DATA.preset=r.presets||[];state.presetId=r.preset.id;await applyPreset(state.presetId);tutupPreset();toast('Preset disimpan dan aktif');}catch(err){gagal(err);}finally{$('setSave').disabled=false;}
};
async function applyPreset(id){
  const p=DATA.preset.find(x=>x.id===id);if(!p)return;
  const r=await api('/api/race/cfg',presetConfig(p));sesi=r.race||await segarkanSesi();state.presetId=p.id;renderAll();
}
$('selPreset').onchange=async()=>{try{await applyPreset($('selPreset').value);toast('Preset aktif: '+(presetAktif()?.name||''));}catch(e){$('selPreset').value=state.presetId||'';gagal(e);}};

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
      <span class="who"><b>${esc(t.name)} ${t.active?'<span class="badge-sync ya">Aktif</span>':''} ${t.synced
        ? '<span class="badge-sync ya">tersinkron</span>'
        : '<span class="badge-sync belum">belum sinkron</span>'}</b>
        <span>${esc(trackLocation(t))}${t.loop_width_m ? ' · lebar loop ' + t.loop_width_m + ' m' : ' · lebar loop belum diisi'} · min lap ${Number(t.min_lap_ms||1500)/1000} detik</span></span>
      <span class="rec"><b>${fmtLap(t.best_ms)}</b>${esc(t.holder || '—')}</span>
      <span class="act">
        <button class="btn sm" data-act="activate" ${t.active?'disabled':''}>Aktifkan</button><button class="btn sm" data-act="edit">Edit</button>
        <button class="btn sm icon danger" data-act="del" title="Hapus">×</button>
      </span>
    </div>`).join('') || '<div class="empty"><b>Belum ada track</b>Tekan “Tambah track”.</div>';

  wrap.querySelectorAll('.trackrow').forEach(row => {
    const id = row.dataset.id;
    row.querySelectorAll('button').forEach(b => b.onclick = async () => {
      if(sesi&&sesi.status!=='idle'){toast('Selesaikan dan reset race sebelum mengubah track');return;}
      if(b.dataset.act === 'edit') return bukaTrack(id);
      if(b.dataset.act === 'activate'){try{const t=DATA.track.find(x=>x.id===id);const r=await api('/api/track',{...t,active:true});DATA.track=r.tracks;state.trackId=id;await api('/api/race/track',{track_id:id});sesi=await segarkanSesi();renderAll();toast('Track aktif diperbarui');}catch(e){gagal(e);}return;}
      if(DATA.track.length <= 1){ toast('Minimal satu track harus ada'); return; }
      if(!confirm('Hapus track ini? Sesi lama tetap tersimpan dengan nama track-nya.')) return;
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
  $('trkTitle').textContent = t ? 'Edit track' : 'Tambah track';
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
  $('modalTrack').hidden = true;
  editTrackId = null;
  renderTrackPage(); renderTrackSelect(); renderAll();
  toast(baru ? 'Track ditambahkan' : 'Track diperbarui');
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
    if(!confirm('Hapus tamu lokal ini? Hasil race yang sudah tersimpan tetap ada.'))return;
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
let driverBusy = false;
let driverDevice = null;
let decoderListMarkup = null;
function renderDriver(device){
  const card = $('driverCard');
  if(!card) return;
  driverDevice = device || {};
  const status = driverDevice.status || 'unknown';
  const present = !!driverDevice.present;
  const canInstall = !!driverDevice.can_install;
  let state = 'unknown', title = 'Status driver belum dapat dipastikan';
  if(status === 'ok'){ state = 'ok'; title = 'Driver WinUSB siap'; }
  else if(status === 'no_driver'){ state = 'warn'; title = 'Driver WinUSB belum terpasang'; }
  else if(status === 'not_plugged'){ state = 'idle'; title = 'Decoder belum terhubung'; }
  card.dataset.state = state;
  $('driverTitle').textContent = title;
  let message = driverDevice.message || 'Status driver YurLaps Decoder belum tersedia.';
  if(!canInstall && status !== 'ok' && driverDevice.install_reason){
    message += ' ' + driverDevice.install_reason;
  }
  $('driverMessage').textContent = message;
  const service = driverDevice.service ? ('Layanan: ' + driverDevice.service) : '';
  $('driverService').textContent = service;
  const install = $('btnDriverInstall');
  install.hidden = !(canInstall && present && status !== 'ok');
  install.disabled = driverBusy || sedangJalan();
  install.title = canInstall ? 'Memasang driver membutuhkan izin administrator (UAC).'
                             : (driverDevice.install_reason || 'Pemasang driver tidak tersedia.');
  $('btnDriverCheck').disabled = driverBusy;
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
    $('decSelectedSerial').textContent = d.selected_serial || 'Belum dipilih';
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
    $('topDecoder').className='pill '+(decOnline||manager.running?'online':'offline');
    $('topDecoderText').textContent=decOnline?'Decoder menerima data':manager.running?'Decoder aktif':'Decoder tidak terhubung';
    $('decLed').textContent = decOnline ? '● Data diterima' : manager.running ? '● Proses aktif · belum ada data' : '○ Tidak terhubung';
    $('decLed').style.color = decOnline ? '#168657' : '#9b6a19';
    $('decRate').textContent = (d.counters || {}).P || 0;
    $('decNoise').textContent = decOnline && Number.isFinite(status.noise_power) ? status.noise_power.toFixed(1) : '—';
    $('decDiagnostic').textContent = decOnline
      ? `Menerima passing · ${d.counters.P || 0} terbaca`
      : manager.running ? 'Menunggu passing dari YurLaps Decoder.'
      : manager.last_error || manager.message || 'YurLaps Decoder belum berjalan. Periksa perangkat dan driver USB.';
    const g = Number(d.gain ?? 20);
    $('decGain').textContent = g.toFixed(1) + ' dB';
    gainTersimpan = g;
    if(document.activeElement !== $('gainRange') && !gainSibuk){$('gainRange').value=g;$('gainVal').textContent=g.toFixed(1)+' dB';}
    $('gainRange').disabled = sedangJalan() || !d.selected_serial;
    $('btnDecStart').disabled = sedangJalan() || !d.selected_serial;
    const passes = (d.passes || []).slice().reverse();
    $('decLogN').textContent = passes.length + ' terakhir';
    $('decLogBody').innerHTML = passes.map(p=>`<tr><td class="mono">${esc(p.transponder_id)}</td><td class="nm">${esc(p.driver || 'Belum terdaftar')}</td>
      <td class="num r">${p.rssi == null ? '—' : Number(p.rssi).toFixed(1)}</td>
      <td class="num r">${p.hit_count ?? '—'}</td><td class="num r">${p.pass_duration_us ?? '—'}</td>
      <td class="num r">${p.decoder_timecode ?? '—'}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">Belum ada passing. Transponder yang belum terdaftar juga akan muncul di sini.</td></tr>';
    const values = (d.noise_history || []).map(x=>x.noise).filter(Number.isFinite);
    if(values.length){const low=Math.min(...values)-2, high=Math.max(...values)+2;
      $('noiseChart').innerHTML=`<text x="8" y="18" fill="#64748b" font-size="11">${high.toFixed(1)} dBFS</text><text x="8" y="102" fill="#64748b" font-size="11">${low.toFixed(1)} dBFS</text><polyline fill="none" stroke="#278bc7" stroke-width="2" points="${values.map((v,i)=>`${80+i*800/Math.max(1,values.length-1)},${100-(v-low)/(high-low)*90}`).join(' ')}"/>`;
    }else $('noiseChart').innerHTML='<text x="20" y="60" fill="#64748b">Belum ada status noise dari decoder</text>';
  }catch(e){$('decDiagnostic').textContent=e.message;}finally{decoderBusy=false;}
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
  const ya = confirm('Pasang driver WinUSB untuk YurLaps Decoder?\n\n'
    + 'Windows akan menampilkan dialog izin administrator (UAC). Setujui agar '
    + 'driver dapat dipasang. Decoder akan dijeda sebentar.');
  if(!ya) return;
  driverBusy = true;
  $('btnDriverInstall').disabled = true;
  $('btnDriverCheck').disabled = true;
  $('btnDriverInstall').textContent = 'Memasang…';
  $('driverMessage').textContent = 'Menunggu izin Windows dan memasang driver…';
  try{
    const r = await api('/api/device/install-driver', {});
    toast(r.message || 'Driver WinUSB selesai dipasang.');
  }catch(err){
    gagal(err);
  }finally{
    driverBusy = false;
    $('btnDriverInstall').textContent = 'Pasang driver';
    await segarkanDecoder();
  }
};
$('btnDriverCheck').onclick = async () => {
  if(driverBusy) return;
  driverBusy = true;
  $('btnDriverCheck').disabled = true;
  $('driverMessage').textContent = 'Memeriksa driver YurLaps Decoder…';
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
/* Gain: geser = angka di layar; lepas = konfirmasi lalu simpan.
   Tanpa jeda/debounce: satu gerakan = satu konfirmasi (sebelumnya konfirmasi
   bisa muncul dua kali karena nilai dikirim dari dua jalur). */
let gainSibuk = false;
let gainTersimpan = null;

$('gainRange').oninput = e => {
  $('gainVal').textContent = Number(e.target.value).toFixed(1) + ' dB';
  if(gainTersimpan == null || Number(e.target.value) !== Number(gainTersimpan)){
    $('gainStatus').textContent = 'belum disimpan';
  }
};

$('gainRange').onchange = async e => {
  const nilai = Number(e.target.value);
  if(gainSibuk) return;
  if(gainTersimpan != null && nilai === Number(gainTersimpan)){
    if(!$('gainStatus').textContent.startsWith('disimpan')){
      $('gainStatus').textContent = 'tidak berubah';
    }
    return;
  }
  if(sesi && sesi.status === 'live'){
    toast('Sesi sedang berjalan — gain tidak diubah. Selesaikan sesi dulu.');
    // kembalikan tampilan ke nilai yang benar-benar tersimpan
    if(gainTersimpan != null){
      $('gainRange').value = gainTersimpan;
      $('gainVal').textContent = Number(gainTersimpan).toFixed(1) + ' dB';
    }
    $('gainStatus').textContent = 'tidak diubah saat sesi berjalan';
    return;
  }
  const ya = confirm('Ubah gain ke ' + nilai.toFixed(1) + ' dB?\n\n'
    + 'YurLaps Decoder akan dijalankan ulang dengan gain baru. '
    + 'Sebaiknya lakukan saat tidak ada pembalap di lintasan.');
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
  if(!confirm('Hapus sesi ini dari perangkat dan website?')) return;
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
  $('sesiTitle').textContent = r.name;
  $('sesiPdf').style.display='';
  const durasi = r.end_decoder_ts != null && r.start_decoder_ts != null ? Math.max(0,r.end_decoder_ts-r.start_decoder_ts) : 0;
  $('sesiSub').textContent = `${r.track_name || '—'} · ${fmtTgl(r.started_at)} · durasi ${fmtClock(durasi)}`
    + ` · ${r.drivers.length} pembalap · ${r.drivers.reduce((s,d) => s + d.laps.length, 0)} lap`
    + ` · ${r.sync === 'terkirim' ? 'tersinkron' : 'menunggu sinkronisasi'}`;
  reportRaceId = id;
  const ds=r.drivers, count=Math.max(0,...ds.map(d=>d.laps.length));
  $('sesiBody').innerHTML = `<p class="note">Acuan GO decoder: ${r.start_decoder_ts ?? 'tidak tersedia (arsip lama)'} ms · ${esc(r.finish_reason || '')}. Data lokal.</p>
    <h3>Results</h3><div class="report-table"><table><thead><tr><th>Pos</th><th>Chg</th><th>Driver</th><th>Gap ∑</th><th>Gap Δ</th><th>Laps</th><th>Total</th><th>Best lap</th><th>Top3 avg</th><th>Top5 avg</th><th>Top3 consecutive</th><th>Top5 consecutive</th><th>P80 avg</th><th>Consistency</th><th>Top speed</th></tr></thead><tbody>`
    + ds.map((d,i)=>`<tr>${resultCells(d,i)}</tr>`).join('')+'</tbody></table></div>'
    + '<h3 style="margin-top:24px">Lap times</h3><div class="report-table"><table><thead><tr><th>Lap</th>'
    + ds.map(d=>`<th>${esc(d.nick||d.name)}</th>`).join('')+'</tr></thead><tbody>'
    + Array.from({length:count},(_,i)=>`<tr><td>${i+1}</td>${ds.map(d=>`<td class="num" style="color:${d.laps[i]===d.best_ms?'#c43e2e':'inherit'}">${fmtLap(d.laps[i])}</td>`).join('')}</tr>`).join('')+'</tbody></table></div>'
    + reportCharts(ds,r.cfg||{})
    + '<p class="note">P80 avg: rata-rata 80% lap tercepat (dibulatkan ke atas). Consistency: 100 × (1 − σ/rata-rata). Passing pertama membuka clock; statistik dihitung dari lap penuh.</p>'
    + '<h3>Detail pembalap</h3>'+ds.map(d=>`<details class="side-card"><summary>${esc(d.nick||d.name)}</summary><p>Top speed: ${speed(d.top_speed_kmh)} · Average speed: ${speed(d.average_speed_kmh)}</p><p class="note">Dari passing duration dan jarak antarkabel ${r.loop_width_m ?? '—'} m.</p></details>`).join('');
  $('modalSesi').hidden = false;
}
$('sesiClose').onclick = () => { $('modalSesi').hidden = true; };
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
  $('saveName').value = nomorSesiBaru();
  $('saveSub').textContent = 'Sesi dihentikan (' + (sesi.alasan_selesai || 'operator') + '). '
    + 'Sesi akan masuk ke History Race.';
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
    ? `<b>${open.length} lap belum ditinjau.</b> Periksa warning sebelum menyimpan; lap estimasi tidak dihitung untuk best/top3/top5/consecutive.`
    : '';
  $('modalSave').hidden = false;
}
$('saveCancel').onclick = () => { $('modalSave').hidden = true; };
$('saveDrop').onclick = async () => {
  if(!confirm('Buang sesi ini? Lap yang tercatat akan hilang.')) return;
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
     && !confirm('Belum ada lap tercatat. Tetap simpan sesi kosong?')) return;
  try{
    const r = await api('/api/race/save', { nama: $('saveName').value.trim() });
    toast('Tersimpan: ' + r.tersimpan.nama);
  }catch(e){ return gagal(e); }
  $('modalSave').hidden = true;
  await segarkanSesi();
  renderAll();
  await renderHistory();
  toast('Sesi tersimpan dan masuk antrean sinkronisasi. Tekan Reset untuk race berikutnya.');
};

/* ============================================================================
   KOREKSI LAP + KUNCI DRIVER
   ========================================================================== */
let lapModalUid=null;
function median(values){
  const a=(values||[]).filter(v=>Number.isFinite(Number(v))).map(Number).sort((x,y)=>x-y);
  if(!a.length)return null;
  const m=Math.floor(a.length/2);
  return a.length%2?a[m]:(a[m-1]+a[m])/2;
}
function openLapModal(uid){
  const kal=(sesi&&sesi.klasemen)||[];
  const firstWarning=((sesi&&sesi.warnings)||[]).find(w=>!w.reviewed);
  lapModalUid=uid||(firstWarning&&firstWarning.uid)||(state.selectedUid||'')||(kal[0]&&kal[0].uid)||null;
  renderLapModal();
  $('modalLap').hidden=false;
}
function renderLapModal(){
  const kal=(sesi&&sesi.klasemen)||[];
  const select=$('lapDriver');
  if(!kal.length){
    select.innerHTML='';select.dataset.signature='';
    $('lapSub').textContent='Belum ada driver pada sesi ini.';
    $('lapPreview').textContent='';
    $('lapUndo').disabled=!sesi?.can_correct||!(sesi&&(sesi.corrections||[]).length);
    $('lapReset').disabled=true;$('lapReviewAll').disabled=true;
    $('lapRows').innerHTML='<tr><td colspan="5" class="empty">Belum ada lap.</td></tr>';
    return;
  }
  if(!lapModalUid||!kal.some(p=>p.uid===lapModalUid))
    lapModalUid=(unresolvedWarnings()[0]||{}).uid||kal[0].uid;
  const signature=kal.map(p=>`${p.uid}:${p.n_lap}:${p.result_status}`).join('|');
  if(select.dataset.signature!==signature){
    select.innerHTML=kal.map(p=>`<option value="${esc(p.uid)}">${esc(p.nick||p.name)} · ${p.n_lap} lap${p.classification==='NC'?' · NC':''}</option>`).join('');
    select.dataset.signature=signature;
  }
  select.value=lapModalUid;
  const p=kal.find(x=>x.uid===lapModalUid)||kal[0];
  const laps=p.laps||[],meta=p.lap_meta||[];
  const warnings=((sesi&&sesi.warnings)||[]).filter(w=>w.uid===p.uid);
  const byIndex=new Map(warnings.map(w=>[w.index,w]));
  const can=!!(sesi&&sesi.can_correct);
  $('lapSub').textContent=`${p.nick||p.name} · ${p.n_lap} lap`
    +(p.synthetic_laps?` · ${p.synthetic_laps} estimasi`:'')
    +` · ${p.real_laps??p.n_lap} lap nyata untuk pace`;
  $('lapPreview').innerHTML=`Best ${fmtLap(p.best_ms)} · Top3 ${fmtLap(p.top3_ms)} · Top5 ${fmtLap(p.top5_ms)}`
    +` · Top3 cons ${fmtLap(p.consecutive_ms)} · Top5 cons ${fmtLap(p.consecutive5_ms)}`;
  $('lapUndo').disabled=!can||!(sesi&&(sesi.corrections||[]).length);
  $('lapReset').disabled=!can;
  $('lapReviewAll').disabled=!can||!warnings.some(w=>!w.reviewed);
  const rows=laps.map((ms,i)=>{
    const m=meta[i]||{},w=byIndex.get(i);
    const synthetic=m.source==='estimated';
    const others=laps.filter((v,j)=>j!==i&&(meta[j]||{}).source!=='estimated');
    const estimate=Math.max(1,Math.min(ms-1,Math.round(median(others)??ms/2)));
    const plusPreview=ms>1?`+1 → ${fmtLap(estimate)} estimasi + ${fmtLap(ms-estimate)} real`:'+1 tidak tersedia';
    const minusPreview=i<laps.length-1?`−1 → gabung ${fmtLap(ms)} ke L${i+2}`:'−1 → hapus lap terakhir';
    return `<tr class="${synthetic?'est-row':''} ${w?'warn-row '+w.kind:''}" data-lap-index="${i}">
<td>L${i+1}</td><td class="num">${fmtLap(ms)}</td>
<td>${synthetic?'<span class="est-tag">estimasi</span>':m.merged_from?'<span class="est-tag merged">gabungan</span>':w?`<span class="lap-warn ${w.kind}">${w.kind==='long'?'terlalu panjang':'terlalu pendek'}</span>`:'real'}</td>
<td class="lap-preview-cell">${plusPreview}<br>${minusPreview}</td>
<td class="lap-actions"><button type="button" class="btn mini" data-lap-plus="${i}" ${can&&ms>1?'':'disabled'} title="Tambah satu lap estimasi">+1</button>
<button type="button" class="btn mini" data-lap-minus="${i}" ${can?'':'disabled'} title="Hapus/gabung lintasan ini">−1</button>
${w&&!w.reviewed?`<button type="button" class="btn mini ok" data-lap-review="${esc(w.lap_id)}" ${can?'':'disabled'}>Lap benar</button>`:''}</td></tr>`;
  }).reverse().join('');
  $('lapRows').innerHTML=rows||'<tr><td colspan="5" class="empty">Belum ada lap untuk dikoreksi.</td></tr>';
  $('lapRows').querySelectorAll('[data-lap-plus]').forEach(b=>b.onclick=()=>lapAction('plus',{index:Number(b.dataset.lapPlus)}));
  $('lapRows').querySelectorAll('[data-lap-minus]').forEach(b=>b.onclick=()=>lapAction('minus',{index:Number(b.dataset.lapMinus)}));
  $('lapRows').querySelectorAll('[data-lap-review]').forEach(b=>b.onclick=()=>lapAction('review',{lap_id:b.dataset.lapReview}));
}
async function lapAction(action,payload){
  if(!lapModalUid)return;
  const before=sesi?.status;
  try{
    const r=await api('/api/race/lap',{action,uid:lapModalUid,...payload});
    sesi=r.race;renderAll();renderLapModal();
    if(action==='review')toast('Lap ditandai benar');
    if(before!=='done'&&sesi.status==='done')selesaiTampil();
  }catch(e){gagal(e);}
}
$('lapDriver').onchange=()=>{lapModalUid=$('lapDriver').value;renderLapModal();};
$('lapClose').onclick=()=>{$('modalLap').hidden=true;};
$('lapUndo').onclick=()=>lapAction('undo',{});
$('lapReset').onclick=async()=>{
  if(!lapModalUid)return;
  if(!confirm('Reset start driver ini? Semua lap dan baseline driver dihapus; driver menjadi DNS jika race dihentikan.'))return;
  await lapAction('reset',{});
};
$('lapReviewAll').onclick=async()=>{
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
  if(e.key!=='Escape')return;
  if(state.selectedUid){tutupDetail();return;}
  if(helpStuck){hideHelp();return;}
  if(!$('modalSetting').hidden)tutupPreset();
});

/* ============================================================================
   AKSI TOMBOL QUICK RACE
   ========================================================================== */
$('btnPeserta').onclick = openPeserta;
$('btnReset').onclick = () => resetSesi(false);
$('btnStart').onclick = mulaiCountdown;
$('btnFinish').onclick = bukaFinish;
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
  renderPresetSelect();
  renderChips(); renderWarnings();
  $('nPeserta').textContent = state.peserta.length;
  renderBoard(); renderDetail(); renderLog(); renderTombol();renderRaceStatus();
  renderEventLiveBar(); renderEventBadge();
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
  DATA.ringkasan = b.ringkasan || {};
  DATA.track = b.tracks || [];
  DATA.member = b.members || [];
  DATA.classes = b.classes || [];
  DATA.preset = b.presets || [];
  DATA.activeEvent = b.active_event || null;
  if(previousActive?.mode === 'practice' && !DATA.activeEvent
      && !DATA.eventPracticeStopping)
    DATA.eventPracticeEnd = previousActive;
  sesi = b.race;
  if(!DATA.track.some(t => t.id === state.trackId)){
    state.trackId = sesi.track_id || (DATA.track[0] && DATA.track[0].id) || null;
  }
  if(!DATA.preset.some(p => p.id === state.presetId)){
    state.presetId = (DATA.preset[0] && DATA.preset[0].id) || null;
  }
  pulihkanPeserta();
}

let clubRefreshBusy=false;
async function refreshClub(){
  if(clubRefreshBusy||!$('modalPeserta').hidden||!$('modalTrack').hidden||!$('modalSetting').hidden)return;
  clubRefreshBusy=true;
  try{await muatUlangData();renderAll();if($('view-history').style.display!=='none')await renderHistory();}
  catch(e){/* Keep the last complete local snapshot and retry. */}
  finally{clubRefreshBusy=false;}
}

window.YurLapsUI={api,toast,getRace:()=>sesi,getMembers:()=>DATA.member,refreshAccount:()=>refreshAccount()};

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
$('menuSync').onclick=async()=>{
  try{
    await api('/api/cloud/sync',{});
    toast('Sinkronisasi dimulai');
    await refreshAccount();
  }catch(e){gagal(e);}
};
$('importRace').onclick=()=>$('importRaceFile').click();
$('importRaceFile').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;
  try{
    if(file.size>900000)throw Error('File impor terlalu besar');
    const document=JSON.parse(await file.text());
    const track=DATA.track.find(t=>t.active);
    if(!track)throw Error('Aktifkan track tujuan di menu Track');
    if(!confirm(`Impor ${document.name||'race'} ke club ${DATA.club.name}, track ${track.name}?\nTanggal: ${document.started_at}\nPassing pertama tiap driver dibuang. Nama dipertahankan; akun belum ditautkan.`))return;
    const result=await api('/api/races/import',{document});
    await renderHistory();
    toast(result.already_imported?'Sesi ini sudah diimpor':'Hasil diimpor dan masuk antrean sinkronisasi otomatis');
  }catch(err){gagal(err);}finally{e.target.value='';}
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
 try{const r=await fetch(BASE+'/api/races/'+encodeURIComponent(reportRaceId)+'/pdf'+(ACCESS_QUERY?'?t='+encodeURIComponent(ACCESS_QUERY):''));if(!r.ok)throw Error('Ekspor PDF gagal');
 const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='YurLaps-race.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
 }catch(e){gagal(e);}
};

/* ============================================================================
   EVENT
   Setup and schedule stay local. A stage borrows the Quick Race timing tower;
   its result is archived only through /api/event/result.
   ========================================================================== */
const EVENT_STATUS_LABEL = {
  draft:'Draft', registration:'Pendaftaran', registration_closed:'Pendaftaran ditutup',
  scheduled:'Terjadwal', running:'Berjalan', completed:'Selesai'
};
const EVENT_STAGE_LABEL = {
  planned:'Belum siap', ready:'Siap', practice:'Latihan', practice_done:'Latihan selesai',
  live:'Live', review:'Review', saved:'Tersimpan', locked:'Terkunci',
  published:'Publik', cancelled:'Dibatalkan'
};
const EVENT_ENTRY_LABEL = {
  registered:'Terdaftar', approved:'Disetujui', checked_in:'Hadir',
  withdrawn:'Mundur', rejected:'Ditolak'
};
const EVENT_ENTRY_INACTIVE = ['withdrawn', 'rejected'];
const EVENT_STAGE_ACTIVE = ['practice', 'practice_done', 'live', 'review'];
const EVENT_PHASE_KIND = { qualifying:'Kualifikasi', heat:'Heat', final:'Final' };
const EVENT_PHASE_ORDER = { qualifying:0, heat:1, final:2 };
const EVENT_RANK_LABEL = {
  result:'Total waktu', best:'Lap tercepat', top3:'Rata-rata 3 lap',
  top5:'Rata-rata 5 lap', position:'Posisi lintasan'
};
const EVENT_RANK_HELP = {
  result:'Total waktu dari clock mulai sampai finis. Jumlah lap tetap menjadi urutan pertama.',
  best:'Satu lap penuh tercepat. Lap pembuka tidak dihitung.',
  top3:'Rata-rata tiga lap penuh tercepat. Butuh minimal tiga lap nyata.',
  top5:'Rata-rata lima lap penuh tercepat. Butuh minimal lima lap nyata.',
  position:'Posisi lintasan saat crossing. Pilihan lama; gunakan Total waktu untuk race modern.'
};
const EVENT_SEED_LABEL = {
  registration:'Urutan pendaftaran', random:'Acak', manual:'Manual',
  best_n:'Best lap beberapa sesi', standings:'Klasemen fase sebelumnya'
};
const EVENT_ADVANCE_LABEL = {
  all:'Semua peserta', rank:'Isi kapasitas fase berikutnya',
  top_n:'Top N keseluruhan', top_n_plus_fastest:'Top N per grup + fastest loser',
  manual:'Manual'
};
const EVENT_DIST_LABEL = { snake:'Sebar (snake)', block:'Blok', rank:'Urutan peringkat' };
const EVENT_POINTS_MODE = { none:'Tanpa poin', position:'Poin posisi', tq:'Poin posisi + TQ' };
const EVENT_DEFAULT_POINTS = [100,90,80,70,60,50,40,30,20,10];

function eventUid(prefix){
  const id = (window.crypto && crypto.randomUUID)
    ? crypto.randomUUID()
    : Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  return prefix ? prefix + '-' + id : id;
}
function cloneEvent(value){ return JSON.parse(JSON.stringify(value == null ? null : value)); }
function eventStatusLabel(status){ return EVENT_STATUS_LABEL[status] || status || 'Draft'; }
function eventClassLabel(event, id){
  const item = (event.classes || []).find(c => String(c.id) === String(id));
  return item ? item.name : (id || 'Kelas');
}
function eventEntry(event, id){
  return (event.entries || []).find(item => String(item.id) === String(id)) || null;
}
function eventEntryName(event, id){
  const item = eventEntry(event, id);
  return item ? (item.nick || item.name || item.id) : String(id || '—');
}
function eventActiveEntries(event){
  return (event.entries || []).filter(item =>
    !EVENT_ENTRY_INACTIVE.includes(String(item.status || '')));
}
function eventStageIsActive(stage){
  return EVENT_STAGE_ACTIVE.includes(String(stage?.status || ''));
}
function eventPracticeMinutes(event, stage){
  const phase = eventPhaseById(event, stage?.phase_id);
  return Math.max(0, Number(phase?.practice) || 0);
}
function eventPracticeDetected(event, stage){
  const active = DATA.eventPracticeState;
  if(DATA.activeEvent?.mode === 'practice'
      && String(DATA.activeEvent.stage_id) === String(stage?.id)
      && active?.detected_entry_ids)
    return active.detected_entry_ids.map(String);
  return (stage?.practice?.detected_entry_ids || []).map(String);
}
function eventPracticeMissing(event, stage){
  if(String(stage?.status) !== 'practice_done') return [];
  const detected = new Set(eventPracticeDetected(event, stage));
  return (stage.entry_ids || []).map(String).filter(id => !detected.has(id));
}
function eventPhaseById(event, id){
  return (event.format?.phases || []).find(item => String(item.id) === String(id)) || null;
}
function eventMemberForEntry(entry){
  if(!entry) return null;
  const direct = DATA.member.find(item => String(item.id) === String(entry.member_id));
  if(direct) return direct;
  return DATA.member.find(item =>
    (item.transponder || []).map(String).includes(String(entry.transponder))) || null;
}
function eventPhaseTargetText(phase){
  if(!phase) return '—';
  if(phase.target === 'time') return fmtDurationSeconds(phase.value);
  return (Number(phase.value) || 0) + ' lap';
}
function eventFormatSummary(format){
  return ((format && format.phases) || []).map(phase => {
    const kind = phase.kind === 'qualifying' ? 'Q' : phase.kind === 'heat' ? 'H' : 'F';
    let text = kind + phase.sessions;
    if(phase.kind === 'final' && phase.groups?.count) text += ' · ' + phase.groups.count + ' grup';
    if(phase.drop?.worst) text += ' · drop ' + phase.drop.worst;
    return text;
  }).join(' → ');
}
function setEventPath(root, path, value){
  const keys = String(path || '').split('.').filter(Boolean);
  let target = root;
  for(let i = 0; i < keys.length - 1; i++){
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
function renderEventBadge(){
  const badge = $('eventBadge');
  if(!badge) return;
  const count = (DATA.events || []).length;
  badge.textContent = count;
  badge.classList.toggle('on', count > 0);
}
function updateEventHeader(){
  const event = DATA.eventCurrent;
  if(!event) return;
  $('eventTitle').textContent = event.name || 'Event';
  const parts = [
    event.date || '',
    event.track?.name || 'Track belum dipilih',
    eventActiveEntries(event).length + ' peserta',
    eventFormatSummary(event.format)
  ].filter(Boolean);
  $('eventMeta').textContent = parts.join(' · ');
  const status = event.published_at ? 'completed' : (event.status || 'draft');
  const badge = $('eventStatus');
  badge.textContent = eventStatusLabel(status);
  badge.className = 'event-status ' + status;
  $('eventStageCount').textContent = (event.stages || []).length;
  const entryCount = $('eventEntryCount');
  if(entryCount) entryCount.textContent = eventActiveEntries(event).length;
  const generate = $('eventGenerate');
  if(generate){
    generate.style.display = event.published_at ? 'none' : '';
    generate.textContent = (event.stages || []).length ? 'Buat ulang babak' : 'Buat babak';
    generate.disabled = !!event.published_at || DATA.eventBusy || !!DATA.activeEvent;
  }
  const remove = $('eventDelete');
  if(remove){
    remove.style.display = event.published_at ? 'none' : '';
    remove.disabled = DATA.eventBusy || DATA.activeEvent?.event_id === event.id;
  }
  const publish = $('eventPublish');
  if(publish){
    const stages = event.stages || [];
    const savedStages = stages.filter(stage => ['saved','locked','published'].includes(stage.status)).length;
    const running = stages.some(stage => ['live','review'].includes(stage.status));
    publish.style.display = event.published_at ? 'none' : '';
    publish.disabled = DATA.eventBusy || !!DATA.activeEvent || running || !savedStages;
    publish.title = !savedStages
      ? 'Simpan minimal satu hasil babak sebelum publikasi'
      : running ? 'Selesaikan race yang sedang berjalan' : 'Kunci Event dan kirim hasil ke website';
  }
}
function renderEventTabs(){
  document.querySelectorAll('.event-tabs [data-etab]').forEach(button =>
    button.classList.toggle('on', button.dataset.etab === DATA.eventTab));
  ['setup','driver','stages','standings'].forEach(tab => {
    const panel = $('eventTab-' + tab);
    if(panel) panel.hidden = tab !== DATA.eventTab;
  });
}
function renderEventList(){
  const events = DATA.events || [];
  const activeId = DATA.activeEvent?.event_id || '';
  const counts = { draft:0, registration:0, running:0, completed:0 };
  events.forEach(item => { if(counts[item.status] != null) counts[item.status] += 1; });
  $('eventListSummary').innerHTML =
    `<span class="chip"><b>${events.length}</b> Event</span>`
    + `<span class="chip"><b>${counts.registration}</b> pendaftaran</span>`
    + `<span class="chip"><b>${counts.running}</b> berjalan</span>`
    + `<span class="chip"><b>${counts.completed}</b> selesai</span>`
    + (DATA.activeEvent ? `<span class="chip warn"><b>Live</b> ${esc(DATA.activeEvent.event_name || 'Event')}</span>` : '');
  const box = $('eventList');
  if(!events.length){
    box.innerHTML = '<div class="event-empty-soft"><b style="display:block;color:var(--ink);margin-bottom:4px">Belum ada Event</b>'
      + 'Buat Event pertama, pilih track dan kelas, lalu susun format lomba. '
      + 'Quick Race tetap terpisah dan tidak tercampur ke hasil Event.</div>';
    return;
  }
  box.innerHTML = events.map(item => {
    const classes = (item.classes || []).map(c => c.name).filter(Boolean).join(', ');
    const active = String(item.id) === String(activeId);
    const status = item.published_at ? 'completed' : (item.status || 'draft');
    return `<article class="event-card ${active ? 'active' : ''}" data-event-open="${esc(item.id)}" role="button" tabindex="0">
      <div class="event-card-main">
        <div class="event-card-eyebrow">
          <span class="event-status ${esc(status)}">${esc(eventStatusLabel(status))}</span>
          <span class="note">${esc(item.date || '')}</span>
          ${active ? '<span class="event-status live">Babak aktif</span>' : ''}
        </div>
        <h3>${esc(item.name || 'Event')}</h3>
        <div class="event-sub">${esc(item.track || 'Track belum dipilih')}${classes ? ' · ' + esc(classes) : ''}</div>
        <div class="event-format">${esc(item.format || 'Format belum diatur')}</div>
      </div>
      <div class="event-card-side">
        <div class="event-card-stats">
          <div><span>Peserta</span><b>${item.entry_count || 0}</b></div>
          <div><span>Babak</span><b>${item.saved_stages || 0}/${item.stage_count || 0}</b></div>
        </div>
        <button class="btn sm" type="button" data-event-open="${esc(item.id)}">Buka</button>
      </div>
    </article>`;
  }).join('');
}
async function muatEventList(){
  const data = await api('/api/event/list');
  DATA.events = data.events || [];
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
  await muatEventList();
  if(DATA.eventCurrent && $('eventDetailPane') && !$('eventDetailPane').hidden){
    if(DATA.eventDirty) renderEventDetail();
    else {
      try { await reloadCurrentEvent(true); } catch(e) { renderEventDetail(); }
    }
  }
}
function defaultEventLocation(track){
  const source = (track && track.location) || {};
  return {
    country_code: String(source.country_code || track?.country_code
      || DATA.club?.country_code || 'ID').toUpperCase().slice(0, 2),
    province: source.province || track?.province || '',
    city: source.city || track?.city || '',
    address: source.address || track?.address || '',
    postal_code: source.postal_code || track?.postal_code || ''
  };
}
function eventPickTrack(trackId){
  const event = DATA.eventCurrent;
  if(!event) return;
  const track = DATA.track.find(item => String(item.id) === String(trackId));
  event.track = event.track || {};
  event.track.location = event.track.location || defaultEventLocation(null);
  if(!track){
    event.track.local_id = null;
    event.track.name = '';
    return;
  }
  event.track.local_id = track.id;
  event.track.name = track.name || '';
  const source = defaultEventLocation(track);
  const hasSource = ['province','city','address','postal_code'].some(key => source[key]);
  if(hasSource){
    event.track.location = source;
  } else if(!event.track.location.country_code){
    event.track.location.country_code = source.country_code;
  }
}
function prepareEventLocation(event){
  event.track = event.track || {};
  event.track.location = Object.assign(defaultEventLocation(null), event.track.location || {});
  const track = DATA.track.find(item => String(item.id) === String(event.track.local_id));
  if(track){
    if(!event.track.name) event.track.name = track.name || '';
    const source = defaultEventLocation(track);
    ['country_code','province','city','address','postal_code'].forEach(key => {
      if(!event.track.location[key] && source[key]) event.track.location[key] = source[key];
    });
  }
}
async function openEvent(eventId){
  const data = await api('/api/event?id=' + encodeURIComponent(eventId));
  DATA.eventCurrent = data.event;
  DATA.eventResults = data.results || [];
  DATA.eventStandings = data.standings || [];
  DATA.eventQualifying = data.qualifying || [];
  DATA.activeEvent = data.active_event || DATA.activeEvent || null;
  DATA.eventDirty = false;
  DATA.eventTab = 'setup';
  DATA.eventClassFilter = null;
  DATA.eventStageFilter = 'all';
  DATA.eventStageEdit = null;
  DATA.eventStageDraft = [];
  DATA.eventStageOverride = false;
  DATA.eventTimingStage = DATA.activeEvent
    && String(DATA.activeEvent.event_id) === String(eventId)
    ? DATA.activeEvent.stage_id : null;
  DATA.eventPracticeState = null;
  DATA.eventPracticeNotice = null;
  prepareEventLocation(DATA.eventCurrent);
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
  DATA.eventDirty = false;
  DATA.eventTab = tab;
  if(DATA.eventTimingStage && !(DATA.eventCurrent.stages || []).some(stage =>
      String(stage.id) === String(DATA.eventTimingStage)))
    DATA.eventTimingStage = null;
  prepareEventLocation(DATA.eventCurrent);
  renderEventDetail();
}
function closeEventDetail(force){
  if(!force && DATA.eventDirty
      && !confirm('Perubahan setup Event belum disimpan. Kembali ke daftar tanpa menyimpan?')) return;
  DATA.eventDirty = false;
  DATA.eventCurrent = null;
  DATA.eventResults = [];
  DATA.eventStandings = [];
  DATA.eventQualifying = [];
  DATA.eventStageEdit = null;
  DATA.eventStageDraft = [];
  DATA.eventTimingStage = null;
  DATA.eventPracticeState = null;
  DATA.eventPracticeNotice = null;
  $('eventDetailPane').hidden = true;
  $('eventListPane').hidden = false;
  renderEventList();
  renderEventBadge();
}
function renderEventDetail(){
  const event = DATA.eventCurrent;
  if(!event) return;
  updateEventHeader();
  renderEventSetup();
  renderEventDrivers();
  renderEventStages();
  renderEventStandings();
  renderEventTabs();
}
async function newEvent(){
  if(DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await ensureEventFormats();
    const track = trackAktif();
    const template = DATA.eventFormats['3q3f'] || eventFallbackFormat();
    const draft = {
      schema_version:1,
      id:eventUid('event'),
      club_id:DATA.club?.club_id || null,
      name:'Event Baru',
      date:new Date().toISOString().slice(0, 10),
      status:'draft',
      track:{
        local_id:track?.id || null,
        remote_id:null,
        name:track?.name || '',
        location:defaultEventLocation(track)
      },
      championship_id:null,
      classes:[],
      entries:[],
      format:cloneEvent(template),
      stages:[],
      standings:[],
      published_standings:[],
      published_at:null,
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
document.querySelectorAll('.event-tabs [data-etab]').forEach(button => {
  button.onclick = () => {
    DATA.eventTab = button.dataset.etab || 'setup';
    if(DATA.eventTab !== 'stages'){
      DATA.eventStageEdit = null;
      DATA.eventStageDraft = [];
      DATA.eventStageOverride = false;
    }
    if(DATA.eventTab === 'driver') refreshEventCheckin();
    if(DATA.eventTab === 'stages') renderEventStages();
    if(DATA.eventTab === 'standings') renderEventStandings();
    renderEventTabs();
  };
});
$('eventList').onclick = e => {
  const item = e.target.closest('[data-event-open]');
  if(item) openEvent(item.dataset.eventOpen).catch(gagal);
};
$('eventList').onkeydown = e => {
  if(e.key !== 'Enter' && e.key !== ' ') return;
  const item = e.target.closest('[data-event-open]');
  if(item){ e.preventDefault(); openEvent(item.dataset.eventOpen).catch(gagal); }
};
$('eventBack').onclick = () => closeEventDetail(false);
$('eventNew').onclick = () => newEvent();
$('eventGenerate').onclick = () => generateEventStages(false);
$('eventPublish').onclick = () => publishCurrentEvent();
$('eventDelete').onclick = () => deleteCurrentEvent();
function eventFallbackPhase(kind){
  const final = kind === 'final';
  return {
    id:kind, name:EVENT_PHASE_KIND[kind], kind, enabled:true,
    sessions:kind === 'final' ? 2 : 3,
    target:'time', value:final ? 480 : 300,
    rank:kind === 'qualifying' ? 'best' : 'position',
    points:{
      mode:kind === 'qualifying' ? 'none' : 'position',
      table:kind === 'qualifying' ? [] : EVENT_DEFAULT_POINTS.slice(),
      tq_bonus:0, count:final, final_order:'overall'
    },
    groups:{
      mode:final ? 'manual' : 'auto', min:4, max:8,
      count:final ? 2 : null, distribution:final ? 'rank' : 'snake'
    },
    seed:{
      mode:kind === 'qualifying' ? 'best_n' : final ? 'standings' : 'registration',
      best_of:kind === 'qualifying' ? 2 : null,
      tiebreak:kind === 'qualifying'
        ? ['best_lap','second_best_lap','third_best_lap']
        : ['points','wins','best_finish','best_lap','second_best_lap']
    },
    drop:{worst:final ? 1 : 0, dns:true, dnf:true, dsq:false},
    advance:final ? null : {mode:'rank', top_n:1, fastest:0}
  };
}
function eventFallbackFormat(){
  return {
    id:'custom', name:'Format Lomba', version:1,
    phases:[eventFallbackPhase('qualifying'), eventFallbackPhase('final')]
  };
}
function eventTemplatePhase(kind){
  for(const template of Object.values(DATA.eventFormats || {})){
    const found = (template.phases || []).find(phase => phase.kind === kind);
    if(found) return cloneEvent(found);
  }
  return eventFallbackPhase(kind);
}
function eventOptions(items, selected){
  return items.map(item =>
    `<option value="${esc(item[0])}"${String(selected ?? '') === String(item[0]) ? ' selected' : ''}>${esc(item[1])}</option>`
  ).join('');
}
function eventPhaseKindLabel(kind){ return EVENT_PHASE_KIND[kind] || kind; }
function eventSetupWarnings(event){
  const warnings = [];
  const classes = event.classes || [];
  const active = eventActiveEntries(event);
  if(!classes.length) warnings.push('Event belum memiliki kelas. Tambahkan minimal satu kelas sebelum membuat babak.');
  if(!active.length) warnings.push('Event belum memiliki peserta aktif. Tambahkan peserta dari member lokal sebelum membuat babak.');
  (event.format?.phases || []).forEach(phase => {
    if(Number(phase.groups?.min) > Number(phase.groups?.max))
      warnings.push(`${phase.name}: minimum driver tidak boleh lebih besar dari maksimum.`);
  });
  const first = event.format?.phases?.[0];
  if(first && classes.length){
    const groupsCfg = first.groups || {};
    for(const klass of classes){
      const count = active.filter(entry => String(entry.class_id) === String(klass.id)).length;
      if(!count) continue;
      const max = Math.max(1, Number(groupsCfg.max) || 8);
      const min = Math.max(1, Number(groupsCfg.min) || 1);
      const groups = groupsCfg.count ? Number(groupsCfg.count) : Math.max(1, Math.ceil(count / max));
      const base = Math.floor(count / groups);
      const extra = count % groups;
      const sizes = Array.from({length:groups}, (_, index) => base + (index < extra ? 1 : 0));
      if(count > groups * max)
        warnings.push(`${klass.name}: ${count} driver tidak muat dalam ${groups} grup dengan maksimum ${max}.`);
      else if(sizes.some(size => size < min))
        warnings.push(`${klass.name}: grup terkecil berisi ${Math.min(...sizes)} driver, minimum ${min}. Ubah min/max atau jumlah grup.`);
      else if(sizes.some(size => size > max))
        warnings.push(`${klass.name}: grup terbesar berisi ${Math.max(...sizes)} driver, maksimum ${max}.`);
    }
  }
  const stages = event.stages || [];
  if(stages.length){
    const firstPhaseId = event.format?.phases?.[0]?.id;
    const firstPhase = event.format?.phases?.[0];
    for(const klass of classes){
      if(firstPhase?.seed?.mode === 'manual') continue;
      const firstStages = stages.filter(stage =>
        String(stage.phase_id) === String(firstPhaseId)
        && String(stage.class_id) === String(klass.id));
      if(!firstStages.length) continue;
      const scheduled = new Set(firstStages.flatMap(stage =>
        (stage.entry_ids || []).map(String)));
      const missing = active.filter(entry => String(entry.class_id) === String(klass.id)
        && !scheduled.has(String(entry.id)));
      if(missing.length){
        warnings.push(`${klass.name}: ${missing.map(entry => entry.nick || entry.name || entry.id).join(', ')} belum masuk jadwal babak pertama. Atur peserta atau buat ulang babak.`);
      }
    }
    const unavailable = [];
    for(const stage of stages.filter(item => ['planned','ready'].includes(String(item.status)))){
      for(const entryId of stage.entry_ids || []){
        const entry = (event.entries || []).find(item => String(item.id) === String(entryId));
        if(!entry || EVENT_ENTRY_INACTIVE.includes(String(entry.status || ''))
            || String(entry.class_id) !== String(stage.class_id)){
          unavailable.push(`${stage.name || 'Babak'}: ${entry ? (entry.nick || entry.name || entryId) : entryId}`);
        }
      }
    }
    if(unavailable.length){
      warnings.push(`Peserta tidak aktif di jadwal: ${unavailable.join(', ')}. Atur peserta babak.`);
    }
  }
  const duplicates = [];
  for(const klass of classes){
    const seen = new Map();
    for(const entry of active.filter(item => String(item.class_id) === String(klass.id)
        && item.transponder != null && item.transponder !== '')){
      const tp = String(entry.transponder);
      if(seen.has(tp)) duplicates.push(`${klass.name}: transponder ${tp} dipakai ${seen.get(tp)} dan ${entry.nick || entry.name}.`);
      else seen.set(tp, entry.nick || entry.name);
    }
  }
  warnings.push(...duplicates);
  return warnings;
}
function renderEventSetup(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const published = !!event.published_at;
  const activeNow = !!DATA.activeEvent
    && String(DATA.activeEvent.event_id) === String(event.id);
  const lock = published || activeNow ? ' disabled' : '';
  const location = event.track?.location || {};
  const trackOptions = eventOptions(
    [['', 'Belum pilih track lokal']].concat(DATA.track.map(track => [track.id, track.name])),
    event.track?.local_id || ''
  );
  const warnings = eventSetupWarnings(event);
  const classes = event.classes || [];
  const catalog = DATA.classes || [];
  const catalogById = new Map(catalog.map(item => [String(item.id), item]));
  const availableClasses = catalog.filter(item =>
    !classes.some(klass => String(klass.id) === String(item.id)));
  const classUsage = id => (event.entries || []).filter(entry =>
    String(entry.class_id) === String(id)).length;
  const classStageUsage = id => (event.stages || []).some(stage =>
    String(stage.class_id) === String(id));
  const classRows = classes.map(klass => {
    const catalogItem = catalogById.get(String(klass.id));
    const meta = catalogItem
      ? [catalogItem.scale, catalogItem.surface, catalogItem.drive,
         catalogItem.power, catalogItem.motor, catalogItem.ruleset].filter(Boolean).join(' · ')
      : 'Kelas dari Event lama · tambahkan padanan di katalog untuk data baru.';
    const used = classUsage(klass.id);
    const stageUsed = classStageUsage(klass.id);
    return `<div class="event-class-row">
      <div><b>${esc(klass.name || 'Kelas')}</b><small>${esc(meta || 'Tanpa detail')}</small></div>
      <span class="event-class-count">${used} driver</span>
      <button class="btn sm danger" type="button" data-event-class-remove="${esc(klass.id)}"
        title="${stageUsed ? 'Kelas sudah dipakai jadwal babak' : used ? 'Kelas masih dipakai peserta' : 'Keluarkan kelas dari Event'}"
        ${lock || stageUsed || used ? ' disabled' : ''}>Hapus</button>
    </div>`;
  }).join('');

  const classDraft = DATA.classDraft || {};
  const classForm = DATA.classCatalogOpen ? `
    <div class="event-catalog">
      <div class="event-catalog-head">
        <b>${DATA.classEditingId ? 'Ubah kelas katalog' : 'Kelas baru di katalog club'}</b>
        <span class="note">ID kelas stabil dipakai Event dan garage.</span>
      </div>
      <div class="event-form-grid three">
        <div class="field"><label>Nama kelas</label><input id="classCatalogName" maxlength="80"
          value="${esc(classDraft.name || '')}" placeholder="1/10 Buggy 17.5T"></div>
        <div class="field"><label>Skala</label><input id="classCatalogScale" maxlength="40"
          value="${esc(classDraft.scale || '')}" placeholder="1/10"></div>
        <div class="field"><label>Permukaan</label><input id="classCatalogSurface" maxlength="40"
          value="${esc(classDraft.surface || '')}" placeholder="Offroad / aspal"></div>
        <div class="field"><label>Penggerak</label><input id="classCatalogDrive" maxlength="40"
          value="${esc(classDraft.drive || '')}" placeholder="2WD / 4WD"></div>
        <div class="field"><label>Power</label><input id="classCatalogPower" maxlength="40"
          value="${esc(classDraft.power || '')}" placeholder="17.5T / Open"></div>
        <div class="field"><label>Motor</label><input id="classCatalogMotor" maxlength="60"
          value="${esc(classDraft.motor || '')}" placeholder="Brushless 17.5T"></div>
        <div class="field"><label>Ruleset</label><input id="classCatalogRules" maxlength="80"
          value="${esc(classDraft.ruleset || '')}" placeholder="IFMAR / club"></div>
        <div class="field"><label>Urutan</label><input id="classCatalogSort" type="number" step="1"
          value="${esc(classDraft.sort_order ?? 0)}"></div>
      </div>
      <div class="event-inline" style="margin-top:9px">
        <button class="btn sm primary" type="button" data-class-save>${DATA.classEditingId ? 'Simpan perubahan' : 'Tambah ke katalog'}</button>
        ${DATA.classEditingId ? '<button class="btn sm" type="button" data-class-cancel>Batal ubah</button>' : ''}
      </div>
      <div class="event-catalog-list">
        ${catalog.length ? catalog.map(item => `
          <div class="event-catalog-row">
            <div><b>${esc(item.name)}</b><small>${esc([item.scale,item.surface,item.drive,item.power,item.motor,item.ruleset].filter(Boolean).join(' · ') || item.key)}</small></div>
            <button class="btn sm" type="button" data-class-edit="${esc(item.id)}">Ubah</button>
            <button class="btn sm danger" type="button" data-class-delete="${esc(item.id)}">Hapus</button>
          </div>`).join('')
          : '<div class="event-empty-soft">Katalog masih kosong. Buat kelas club pertama di atas.</div>'}
      </div>
    </div>` : '';

  const format = event.format || eventFallbackFormat();
  const phaseCards = (format.phases || []).map((phase, index) =>
    renderEventPhaseCard(event, phase, index, published)).join('');
  const missingKinds = ['qualifying','heat','final']
    .filter(kind => !(format.phases || []).some(phase => phase.kind === kind));
  const addPhaseButtons = missingKinds.map(kind =>
    `<button class="btn sm" type="button" data-event-phase-add="${kind}"${lock}>+ ${eventPhaseKindLabel(kind)}</button>`
  ).join('');
  const templateButtons = Object.entries(DATA.eventFormats || {}).map(([key, template]) =>
    `<button class="btn sm" type="button" data-event-template="${esc(key)}"${lock}>${esc(template.name || key)}</button>`
  ).join('');

  $('eventTab-setup').innerHTML = `
    ${warnings.length ? `<div class="event-warning"><span>!</span><div>${warnings.map(item => esc(item)).join('<br>')}</div></div>` : ''}
    <div class="event-setup-grid">
      <section class="event-section">
        <h3>Detail Event <span class="event-section-note">${published ? 'Sudah dipublikasikan · hanya baca' : activeNow ? 'Babak sedang berjalan · hanya baca' : 'Nama, tanggal, dan track'}</span></h3>
        <div class="event-form-grid">
          <div class="field span2"><label for="eventNameInput">Nama Event</label>
            <input id="eventNameInput" data-evt="name" value="${esc(event.name || '')}" maxlength="120"${lock}></div>
          <div class="field"><label>Tanggal</label>
            <input type="date" data-evt="date" value="${esc(event.date || '')}"${lock}></div>
          <div class="field"><label>Track lokal</label>
            <select data-event-track${lock}>${trackOptions}</select>
            <p class="note">Event memilih satu track. Race day memakai track lokal ini.</p></div>
        </div>
      </section>
      <section class="event-section">
        <h3>Lokasi track <span class="event-section-note">Untuk hasil publik dan website</span></h3>
        <div class="event-form-grid">
          <div class="field"><label>Kode negara</label>
            <input data-evt="track.location.country_code" value="${esc(location.country_code || '')}" maxlength="2" placeholder="ID"${lock}></div>
          <div class="field"><label>Provinsi</label>
            <input data-evt="track.location.province" value="${esc(location.province || '')}" maxlength="80"${lock}></div>
          <div class="field"><label>Kota</label>
            <input data-evt="track.location.city" value="${esc(location.city || '')}" maxlength="80"${lock}></div>
          <div class="field"><label>Kode pos</label>
            <input data-evt="track.location.postal_code" value="${esc(location.postal_code || '')}" maxlength="16"${lock}></div>
          <div class="field span2"><label>Alamat</label>
            <input data-evt="track.location.address" value="${esc(location.address || '')}" maxlength="240"${lock}></div>
        </div>
        <p class="note">Lokasi disimpan pada Event. Pilih track yang sudah memiliki lokasi agar tidak perlu mengisi ulang.</p>
      </section>
    </div>

    <section class="event-section">
      <h3>Kelas Event <span class="event-section-note">${classes.length} kelas · katalog club</span></h3>
      <div class="event-class-picker">
        <div class="field" style="flex:1;min-width:190px">
          <label>Tambah kelas dari katalog</label>
          <select id="eventClassCatalog"${lock}>
            <option value="">${availableClasses.length ? 'Pilih kelas katalog…' : 'Semua kelas katalog sudah dipakai'}</option>
            ${availableClasses.map(item => `<option value="${esc(item.id)}">${esc(item.name)}</option>`).join('')}
          </select>
        </div>
        <button class="btn sm primary" type="button" data-event-class-add
          ${lock || !availableClasses.length ? ' disabled' : ''}>Tambahkan ke Event</button>
        <button class="btn sm" type="button" data-class-catalog-toggle${lock}>${DATA.classCatalogOpen ? 'Tutup katalog' : 'Kelola katalog kelas'}</button>
      </div>
      <div class="event-classes" style="margin-top:9px">${classRows || '<div class="event-empty-soft">Belum ada kelas. Buat kelas club di katalog, lalu tambahkan ke Event.</div>'}</div>
      ${classForm}
      <p class="note">Kelas Event selalu memakai <b>class_id</b> dari katalog. Nama kelas tidak dapat diketik bebas di Event atau peserta.</p>
    </section>

    <section class="event-section">
      <h3>Race day <span class="event-section-note">Latihan, check-in, dan pengamanan final</span></h3>
      <div class="event-form-grid three">
        <div class="field"><label class="event-check-row"><input type="checkbox" data-evt="settings.practice_checkin"${event.settings?.practice_checkin !== false ? ' checked' : ''}${lock}> Check-in dari latihan</label>
          <button type="button" class="help" data-help="Peserta yang transpondernya terdeteksi saat latihan otomatis ditandai hadir. Matikan bila check-in hanya manual." aria-label="Penjelasan check-in latihan">?</button></div>
        <div class="field"><label class="event-check-row"><input type="checkbox" data-evt="settings.require_checkin"${event.settings?.require_checkin ? ' checked' : ''}${lock}> Wajib check-in</label>
          <button type="button" class="help" data-help="Babak tidak dapat dimulai bila masih ada peserta yang belum check-in. Pesan akan menyebut nama peserta yang belum hadir." aria-label="Penjelasan wajib check-in">?</button></div>
        <div class="field"><label class="event-check-row"><input type="checkbox" data-evt="settings.allow_final_override"${event.settings?.allow_final_override ? ' checked' : ''}${lock}> Izinkan override Final</label>
          <button type="button" class="help" data-help="Membuka tombol override peserta Final sebelum Final dimulai. Setelah Final berjalan, peserta tidak dapat diubah lagi." aria-label="Penjelasan override Final">?</button></div>
      </div>
      <p class="note">Latihan berjalan per babak dan tidak pernah otomatis memulai race. Lap latihan tidak masuk hasil Event.</p>
    </section>

    <section class="event-section">
      <h3>Format Lomba <span class="event-section-note">${esc(eventFormatSummary(format))}</span></h3>
      <div class="event-format-toolbar">
        <label style="font-size:10px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted)">Nama format</label>
        <input data-evt="format.name" value="${esc(format.name || '')}" maxlength="100"${lock}>
        ${templateButtons ? `<span class="event-section-note" style="margin-left:4px">Template:</span>${templateButtons}` : ''}
        <span class="event-inline">${addPhaseButtons}</span>
      </div>
      ${phaseCards || '<div class="event-empty-soft">Format belum memiliki fase. Tambahkan Kualifikasi, Heat, atau Final.</div>'}
      <p class="note">Mengubah format tidak otomatis mengubah jadwal yang sudah dibuat. Setelah menyimpan, tekan <b>Buat ulang babak</b>.</p>
    </section>

    <div class="event-savebar">
      <span class="event-save-state ${DATA.eventDirty ? 'dirty' : ''}" id="eventSaveState">${published ? 'Event sudah dipublikasikan' : activeNow ? 'Babak sedang berjalan · setup terkunci' : DATA.eventDirty ? 'Perubahan belum disimpan' : 'Tersimpan'}</span>
      <div class="right">
        ${published || activeNow ? '' : `<button class="btn" type="button" data-event-revert>Batalkan perubahan</button>
        <button class="btn primary" type="button" data-event-save>Simpan Event</button>`}
      </div>
    </div>`;
}
function eventDurationPicker(index, value, lock){
  const total = Math.max(0, Math.round(Number(value) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total % 3600 / 60);
  const seconds = total % 60;
  const part = (unit, amount, label) =>
    `<label><input type="number" min="0" max="${unit === 'h' ? 24 : 59}" step="1"
      data-event-duration="${index}" data-duration-unit="${unit}" value="${amount}"
      inputmode="numeric" aria-label="${label}"${lock}><span class="unit">${label}</span></label>`;
  return `<div class="timer event-duration" data-event-duration-box="${index}">
    ${part('h', hours, 'Jam')}<span class="colon">:</span>
    ${part('m', minutes, 'Menit')}<span class="colon">:</span>
    ${part('s', seconds, 'Detik')}
  </div>`;
}
function renderEventPhaseCard(event, phase, index, published){
  const lock = published ? ' disabled' : '';
  const path = `format.phases.${index}`;
  const points = phase.points || {};
  const groups = phase.groups || {};
  const seed = phase.seed || {};
  const drop = phase.drop || {};
  const advance = phase.advance || {mode:'all', top_n:1, fastest:0};
  const sessionValue = Number(phase.sessions) || 1;
  const targetValue = Math.max(1, Number(phase.value) || 1);
  const seedBest = seed.best_of == null ? '' : seed.best_of;
  const groupCount = groups.count == null ? '' : groups.count;
  const countChecked = points.count && points.mode !== 'none' ? ' checked' : '';
  const countLocked = published || points.mode === 'none' ? ' disabled' : '';
  const enableAdvance = phase.kind !== 'final';
  const practiceValue = Math.max(0, Number(phase.practice) || 0);
  return `<article class="event-phase" data-phase-index="${index}">
    <div class="event-phase-head">
      <span class="event-kind">${esc(EVENT_PHASE_KIND[phase.kind] || phase.kind)}</span>
      <b>${esc(phase.name || EVENT_PHASE_KIND[phase.kind] || 'Fase')}</b>
      <span class="event-section-note">${phase.sessions} sesi · ${esc(eventPhaseTargetText(phase))}</span>
      <span class="event-phase-actions">
        <button class="btn sm danger" type="button" data-event-phase-remove="${index}"${lock}>Hapus fase</button>
      </span>
    </div>
    <div class="event-phase-body">
      <div class="event-form-grid">
        <div class="field span2"><label>Nama fase</label><input data-evt="${path}.name" value="${esc(phase.name || '')}" maxlength="80"${lock}></div>
        <div class="field"><label>Jumlah sesi</label><input type="number" min="1" max="20" step="1" data-evt="${path}.sessions" value="${sessionValue}"${lock}></div>
      </div>
      <div class="event-form-grid three">
        <div class="field">
          <div class="field-label"><label>Target</label>
            <button type="button" class="help" data-help="Batas waktu memakai hh:mm:ss dan dihitung dari clock start. Jumlah lap menyelesaikan race setelah driver mencapai lap target." aria-label="Penjelasan target">?</button></div>
          <select data-event-phase-target="${index}"${lock}>
          ${eventOptions([['time','Batas waktu'],['laps','Jumlah lap']], phase.target)}</select></div>
        <div class="field"><label>${phase.target === 'time' ? 'Batas waktu (hh:mm:ss)' : 'Target lap'}</label>
          ${phase.target === 'time'
            ? eventDurationPicker(index, phase.value, lock)
            : `<input type="number" min="1" step="1" data-event-phase-value="${index}" value="${targetValue}"${lock}>`}</div>
        <div class="field">
          <div class="field-label"><label>Peringkat</label>
            <button type="button" class="help" data-help="${esc(EVENT_RANK_HELP[phase.rank] || '')}" aria-label="Penjelasan peringkat">?</button></div>
          <select data-evt="${path}.rank"${lock}>
            ${eventOptions(Object.entries(EVENT_RANK_LABEL), phase.rank)}</select></div>
      </div>
      <div class="event-form-grid three">
        <div class="field">
          <div class="field-label"><label>Latihan sebelum babak (menit)</label>
            <button type="button" class="help" data-help="Latihan berjalan sebelum race dan tidak otomatis memulai race. 0 = lewati latihan. Peserta yang terdeteksi dapat otomatis check-in sesuai pengaturan Race day." aria-label="Penjelasan latihan">?</button></div>
          <input type="number" min="0" max="60" step="1" data-evt="${path}.practice" value="${practiceValue}"${lock}>
          <p class="note">0 = lewati latihan. Latihan tidak otomatis memulai race.</p></div>
        <div class="field span2">
          <div class="field-label"><label>Mode poin</label>
            <button type="button" class="help" data-help="Tanpa poin: hasil hanya untuk seeding/advancement. Poin posisi: tabel poin menentukan urutan. Poin TQ menambahkan bonus untuk lap tercepat." aria-label="Penjelasan mode poin">?</button></div>
          <select data-evt="${path}.points.mode"${lock}>
          ${eventOptions(Object.entries(EVENT_POINTS_MODE), points.mode)}</select></div>
      </div>
      <div class="event-form-grid three">
        <div class="field span2"><label>Tabel poin (pisahkan koma)</label>
          <input class="event-points-input" data-evt="${path}.points.table" data-event-points
            value="${esc((points.table || []).join(', '))}" placeholder="100, 90, 80, 70…"${lock}></div>
      </div>
      <div class="event-form-grid three">
        <div class="field">
          <div class="field-label"><label>Arah poin</label>
            <button type="button" class="help" data-help="High-point: poin besar lebih baik (contoh 100, 90, 80). Low-point: poin kecil lebih baik (IFMAR Q P1=0). Pilih low untuk IFMAR." aria-label="Penjelasan arah poin">?</button></div>
          <select data-evt="${path}.points.direction"${lock}>
            ${eventOptions([['high','High-point'],['low','Low-point (IFMAR)']], points.direction || 'high')}</select>
        </div>
        <div class="field">
          <div class="field-label"><label>DNS</label>
            <button type="button" class="help" data-help="Poin untuk peserta yang tidak start. Kosong = otomatis: 0 pada high-point, 500 pada kualifikasi low-point, atau poin posisi terakhir pada Final low-point." aria-label="Penjelasan poin DNS">?</button></div>
          <input type="number" min="0" step="1" data-evt="${path}.points.dns"
            value="${points.dns == null ? '' : Number(points.dns)}" placeholder="Otomatis"${lock}>
        </div>
        <div class="field">
          <div class="field-label"><label>DNF</label>
            <button type="button" class="help" data-help="Poin untuk peserta yang start tetapi tidak finis. Kosong = otomatis seperti DNS. DNF tetap dapat di-drop bila opsi drop DNF dicentang." aria-label="Penjelasan poin DNF">?</button></div>
          <input type="number" min="0" step="1" data-evt="${path}.points.dnf"
            value="${points.dnf == null ? '' : Number(points.dnf)}" placeholder="Otomatis"${lock}>
        </div>
      </div>
      <div class="event-form-grid three">
        <div class="field">
          <div class="field-label"><label>DSQ</label>
            <button type="button" class="help" data-help="Poin untuk peserta yang didiskualifikasi. Kosong = otomatis. DSQ tidak dapat di-drop secara default karena penalti harus tetap terlihat." aria-label="Penjelasan poin DSQ">?</button></div>
          <input type="number" min="0" step="1" data-evt="${path}.points.dsq"
            value="${points.dsq == null ? '' : Number(points.dsq)}" placeholder="Otomatis"${lock}>
        </div>
        <div class="field span2"><span class="note">Penalti low-point tidak boleh 0. Isi angka lebih besar dari poin posisi terakhir bila club memakai penalti khusus.</span></div>
      </div>
      <div class="event-form-grid three">
        <div class="field"><label>Bonus TQ</label><input type="number" min="0" max="100" step="1"
          data-evt="${path}.points.tq_bonus" value="${Number(points.tq_bonus) || 0}"${lock}></div>
        <div class="field span2"><label>Masuk klasemen Event</label>
          <label class="event-check-row"><input type="checkbox" data-evt="${path}.points.count"${countChecked}${lock}${countLocked}>
            Hitung poin fase ini ke klasemen utama Event</label>
          ${points.mode === 'none'
            ? '<p class="note">Pilih mode poin posisi atau TQ dulu agar poin fase ini bisa masuk klasemen.</p>'
            : ''}</div>
      </div>
      <div class="event-form-grid three">
        <div class="field"><label>Mode grup</label><select data-evt="${path}.groups.mode"${lock}>
          ${eventOptions([['auto','Otomatis'],['manual','Manual']], groups.mode)}</select></div>
        <div class="field">
          <div class="field-label"><label>Minimum driver</label>
            <button type="button" class="help" data-help="Batas bawah jumlah driver per grup. Bila grup lebih kecil dari minimum, babak diberi peringatan dan tidak dapat dimulai. Minimum tidak boleh lebih besar dari maksimum." aria-label="Penjelasan minimum driver">?</button></div>
          <input type="number" min="1" max="100" step="1"
          data-evt="${path}.groups.min" value="${Number(groups.min) || 1}"${lock}></div>
        <div class="field">
          <div class="field-label"><label>Maksimum driver</label>
            <button type="button" class="help" data-help="Batas atas jumlah driver per grup. Pembagian grup otomatis memakai angka ini sebelum jumlah grup manual." aria-label="Penjelasan maksimum driver">?</button></div>
          <input type="number" min="1" max="100" step="1"
          data-evt="${path}.groups.max" value="${Number(groups.max) || 1}"${lock}></div>
      </div>
      <div class="event-form-grid three">
        <div class="field"><label>Jumlah grup <span class="note">(kosong = otomatis)</span></label>
          <input type="number" min="1" max="26" step="1" data-evt="${path}.groups.count" value="${groupCount}"
            placeholder="Otomatis"${lock}></div>
        <div class="field"><label>Distribusi</label><select data-evt="${path}.groups.distribution"${lock}>
          ${eventOptions(Object.entries(EVENT_DIST_LABEL), groups.distribution)}</select></div>
        <div class="field">
          <div class="field-label"><label>Drop terburuk</label>
            <button type="button" class="help" data-help="Jumlah hasil terburuk yang dibuang saat menjumlahkan poin. Best N sesi = drop sesi dikurangi N. DNS/DNF/DSQ mengikuti centang drop di bawah." aria-label="Penjelasan drop">?</button></div>
          <input type="number" min="0" max="20" step="1"
          data-evt="${path}.drop.worst" value="${Number(drop.worst) || 0}"${lock}></div>
      </div>
      <div class="event-form-grid three">
        <div class="field"><label>Seeding</label><select data-evt="${path}.seed.mode"${lock}>
          ${eventOptions(Object.entries(EVENT_SEED_LABEL), seed.mode)}</select></div>
        <div class="field"><label>Best of <span class="note">(kosong = otomatis)</span></label>
          <input type="number" min="1" max="20" step="1" data-evt="${path}.seed.best_of" value="${seedBest}"${lock}></div>
        <div class="field"><label>Tie-breaker</label><input data-evt="${path}.seed.tiebreak" data-event-tiebreak
          value="${esc((seed.tiebreak || []).join(', '))}" placeholder="best_lap, second_best_lap"${lock}></div>
      </div>
      ${seed.mode === 'manual' ? `<p class="event-section-note">
        Seeding manual: setelah <b>Buat babak</b>, pilih <b>Atur peserta</b> pada tiap babak
        untuk menentukan pembalap dan urutan grid.
      </p>` : ''}
      <div class="event-form-grid">
        <div class="field"><label>DNS</label><label class="event-check-row"><input type="checkbox"
          data-evt="${path}.drop.dns"${drop.dns ? ' checked' : ''}${lock}> Boleh di-drop</label></div>
        <div class="field"><label>DNF</label><label class="event-check-row"><input type="checkbox"
          data-evt="${path}.drop.dnf"${drop.dnf ? ' checked' : ''}${lock}> Boleh di-drop</label></div>
        <div class="field"><label>DSQ</label><label class="event-check-row"><input type="checkbox"
          data-evt="${path}.drop.dsq"${drop.dsq ? ' checked' : ''}${lock}> Boleh di-drop</label></div>
        <div class="field"><label>Nilai drop</label>
          <p class="note">Drop hanya berlaku pada hasil fase, belum ke klasemen Event.</p></div>
      </div>
      ${enableAdvance ? `<div class="event-form-grid three">
        <div class="field"><label>Advancement</label><select data-evt="${path}.advance.mode"${lock}>
          ${eventOptions(Object.entries(EVENT_ADVANCE_LABEL), advance.mode)}</select></div>
        <div class="field"><label>Top N</label><input type="number" min="1" max="100" step="1"
          data-evt="${path}.advance.top_n" value="${Number(advance.top_n) || 1}"${lock}></div>
        <div class="field"><label>Fastest loser</label><input type="number" min="0" max="100" step="1"
          data-evt="${path}.advance.fastest" value="${Number(advance.fastest) || 0}"${lock}></div>
      </div>` : ''}
      <p class="event-section-note">${phase.kind === 'qualifying'
        ? 'Kualifikasi memakai best lap. Q2/Q3 mempertahankan peserta Q1 sampai fase selesai.'
        : phase.kind === 'heat'
          ? 'Heat memakai poin posisi untuk advancement; poin tidak masuk klasemen Event kecuali dicentang.'
          : 'Final memakai urutan keseluruhan A1..A8 lalu B1..; leg bisa drop satu hasil.'}</p>
    </div>
  </article>`;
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
    const classId = (event.classes || []).some(item =>
      String(item.id) === eventClassId)
      ? eventClassId
      : eventClassIdFromName(event, className);
    const brand = String(detail.rc_brand || member.mobil || '');
    const model = String(detail.rc_model || '');
    return {
      id: String(detail.id || transponder),
      transponder,
      class_id: classId,
      class_name: className || eventClassLabel(event, classId),
      brand,
      model,
      label: [brand, model, className, 'TP ' + transponder].filter(Boolean).join(' · ')
    };
  });
}
function eventEntryStatusPill(entry){
  const status = String(entry?.status || 'registered');
  return `<span class="event-entry-pill ${esc(status)}">${esc(EVENT_ENTRY_LABEL[status] || status)}</span>`;
}
function eventDriverActions(entry){
  const id = esc(entry.id);
  const status = String(entry.status || 'registered');
  const actions = [];
  if(status === 'registered'){
    actions.push(`<button class="btn sm primary" type="button" data-entry-action="approve" data-entry-id="${id}">Setujui</button>`);
    actions.push(`<button class="btn sm danger" type="button" data-entry-action="reject" data-entry-id="${id}">Tolak</button>`);
  } else if(status === 'approved'){
    actions.push(`<button class="btn sm primary" type="button" data-entry-action="checkin" data-entry-id="${id}">Check-in</button>`);
    actions.push(`<button class="btn sm danger" type="button" data-entry-action="reject" data-entry-id="${id}">Tolak</button>`);
  } else if(status === 'checked_in'){
    actions.push(`<button class="btn sm" type="button" data-entry-action="checkout" data-entry-id="${id}">Batal check-in</button>`);
    actions.push(`<button class="btn sm danger" type="button" data-entry-action="withdraw" data-entry-id="${id}">Mundur</button>`);
  } else {
    actions.push(`<button class="btn sm" type="button" data-entry-action="approve" data-entry-id="${id}">Pulihkan</button>`);
  }
  actions.push(`<button class="btn sm danger" type="button" data-entry-delete="${id}" title="Hapus permanen dari Event">Hapus</button>`);
  return actions.join('');
}
function renderEventDrivers(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const published = !!event.published_at;
  const activeNow = !!DATA.activeEvent
    && String(DATA.activeEvent.event_id) === String(event.id);
  const lock = published || activeNow;
  const classes = event.classes || [];
  const entries = event.entries || [];
  const active = eventActiveEntries(event);
  const registrationOpen = String(event.status || '') === 'registration';
  const registrationLabel = eventStatusLabel(event.published_at ? 'completed' : event.status);
  const checkin = DATA.eventCheckin;
  const checkinLeft = checkin
    ? Math.max(0, Math.round((Number(checkin.until) || 0) - Date.now() / 1000))
    : 0;
  const memberOptions = [['', 'Pilih member lokal…']].concat(
    DATA.member.filter(item => item.status === 'active')
      .map(item => [item.id, (item.nick || item.name) +
        ' · ' + (item.transponder || []).length + ' mobil/TP'])
  );
  const classSections = classes.map(klass => {
    const rows = entries.filter(entry => String(entry.class_id) === String(klass.id));
    const checked = rows.filter(entry => String(entry.status) === 'checked_in').length;
    return `<section class="event-driver-class">
      <div class="event-driver-class-head">
        <h3>${esc(klass.name)}</h3>
        <span class="note">${rows.length} terdaftar · ${checked} hadir</span>
      </div>
      ${rows.length ? `<div class="event-driver-list">${rows.map(entry => {
        const member = eventMemberForEntry(entry);
        const car = [entry.car_brand, entry.car_model].filter(Boolean).join(' ');
        const source = entry.checkin_source === 'practice' ? 'check-in latihan'
          : entry.checkin_source === 'sensor' ? 'check-in sensor'
          : entry.checkin_source === 'manual' ? 'check-in manual' : '';
        return `<div class="event-driver-row">
          <div class="event-driver-name">
            <b>${esc(entry.nick || entry.name || 'Peserta')}</b>
            <small>${esc([entry.name, car, entry.transponder ? 'TP ' + entry.transponder : '', member ? '' : 'belum terhubung member'].filter(Boolean).join(' · '))}</small>
            ${source ? `<span class="event-driver-source">${esc(source)}</span>` : ''}
          </div>
          ${eventEntryStatusPill(entry)}
          <div class="event-driver-actions">${eventDriverActions(entry)}</div>
        </div>`;
      }).join('')}</div>` : '<div class="event-empty-soft">Belum ada driver di kelas ini.</div>'}
    </section>`;
  }).join('');
  const orphans = entries.filter(entry => !classes.some(klass =>
    String(klass.id) === String(entry.class_id)));
  $('eventTab-driver').innerHTML = `
    <div class="event-driver-top">
      <div class="event-registration-card">
        <div>
          <span class="event-registration-state ${registrationOpen ? 'open' : 'closed'}">${esc(registrationLabel)}</span>
          <b>Pendaftaran ${registrationOpen ? 'dibuka' : 'ditutup'}</b>
          <p class="note">Pendaftaran daring tetap opsional. Race day dapat berjalan sepenuhnya offline dari daftar lokal.</p>
        </div>
        <div class="event-inline">
          <button class="btn sm primary" type="button" data-event-registration="open"
            ${lock || registrationOpen ? ' disabled' : ''}>Buka pendaftaran</button>
          <button class="btn sm" type="button" data-event-registration="close"
            ${lock || !registrationOpen ? ' disabled' : ''}>Tutup pendaftaran</button>
        </div>
      </div>
      <div class="event-checkin-card">
        <div>
          <b>Sensor check-in</b>
          <p class="note">${checkin
            ? `Aktif · sisa ${Math.floor(checkinLeft / 60)} menit ${checkinLeft % 60} detik · ${(checkin.detected_entry_ids || []).length} terdeteksi`
            : 'Tidak aktif. Transponder yang lewat akan menandai driver hadir.'}</p>
        </div>
        <div class="event-inline">
          <input id="eventCheckinMinutes" type="number" min="1" max="240" step="1" value="10"
            aria-label="Menit check-in" style="width:72px"${lock ? ' disabled' : ''}>
          <button class="btn sm" type="button" data-event-checkin-arm${lock ? ' disabled' : ''}>Arm</button>
          <button class="btn sm danger" type="button" data-event-checkin-stop${lock || !checkin ? ' disabled' : ''}>Stop</button>
          <button class="btn sm" type="button" data-event-checkin-refresh>Status</button>
        </div>
      </div>
    </div>

    <section class="event-section">
      <h3>Tambah driver <span class="event-section-note">Pilih mobil/transponder · kelas mengikuti mobil</span></h3>
      <div class="event-form-grid three">
        <div class="field"><label>Member lokal</label>
          <select id="eventDriverMember"${lock ? ' disabled' : ''}>${eventOptions(memberOptions, '')}</select></div>
        <div class="field"><label>Mobil / transponder</label>
          <select id="eventDriverCar"${lock ? ' disabled' : ''}><option value="">Pilih member dulu</option></select></div>
        <div class="field"><label>Kelas Event</label>
          <div class="event-driver-class-read" id="eventDriverClass">—</div>
          <p class="note" id="eventDriverClassNote">Kelas diambil dari data mobil di garage.</p></div>
      </div>
      <div class="event-inline" style="margin-top:9px">
        <button class="btn sm primary" type="button" data-event-driver-add${lock ? ' disabled' : ''}>Tambah ke Event</button>
        <span class="note">${active.length} driver aktif · ${entries.length} total</span>
      </div>
    </section>

    ${classSections}
    ${orphans.length ? `<section class="event-warning">Ada ${orphans.length} peserta dengan kelas lama yang tidak ada di Event. Hapus atau daftarkan ulang dari kelas katalog.</section>` : ''}
    ${!classes.length ? '<div class="event-empty-soft" style="padding:24px;text-align:center">Tambahkan kelas dari katalog di tab Setup sebelum mendaftarkan driver.</div>' : ''}
  `;
  refreshEventDriverForm();
}
function refreshEventDriverForm(){
  const memberSelect = $('eventDriverMember');
  if(!memberSelect) return;
  const previous = memberSelect.value;
  const members = DATA.member.filter(item => item.status === 'active');
  memberSelect.innerHTML = '<option value="">Pilih member lokal…</option>' +
    members.map(member => `<option value="${esc(member.id)}">${esc(member.nick || member.name)}
      · ${(member.transponder || []).length} mobil/TP</option>`).join('');
  if(previous && members.some(item => String(item.id) === String(previous)))
    memberSelect.value = previous;
  refreshEventDriverCars();
}
function refreshEventDriverCars(){
  const memberSelect = $('eventDriverMember');
  const carSelect = $('eventDriverCar');
  const event = DATA.eventCurrent;
  if(!memberSelect || !carSelect || !event) return;
  const member = DATA.member.find(item => String(item.id) === String(memberSelect.value));
  const cars = eventMemberCars(member, event);
  carSelect.innerHTML = cars.length
    ? '<option value="">Pilih mobil / transponder…</option>' + cars.map(car =>
      `<option value="${esc(car.transponder)}">${esc(car.label || 'TP ' + car.transponder)}</option>`).join('')
    : '<option value="">Member belum memiliki mobil/transponder</option>';
  updateEventDriverClass();
}
function updateEventDriverClass(){
  const event = DATA.eventCurrent;
  const memberSelect = $('eventDriverMember');
  const carSelect = $('eventDriverCar');
  const target = $('eventDriverClass');
  const note = $('eventDriverClassNote');
  const addButton = document.querySelector('[data-event-driver-add]');
  if(!event || !memberSelect || !carSelect || !target) return;
  const member = DATA.member.find(item => String(item.id) === String(memberSelect.value));
  const car = eventMemberCars(member, event).find(item =>
    String(item.transponder) === String(carSelect.value));
  if(!car){
    target.textContent = '—';
    target.classList.add('muted');
    if(note) note.textContent = 'Kelas diambil dari data mobil di garage.';
    if(addButton) addButton.disabled = true;
    return;
  }
  const klass = (event.classes || []).find(item =>
    String(item.id) === String(car.class_id));
  if(klass){
    target.textContent = klass.name;
    target.classList.remove('muted');
    if(note) note.textContent = [car.brand, car.model, 'TP ' + car.transponder].filter(Boolean).join(' · ');
    if(addButton) addButton.disabled = false;
  } else {
    target.textContent = car.class_name || 'Kelas belum dikenal';
    target.classList.add('muted');
    if(note) note.textContent = 'Kelas mobil ini belum ada di Event. Tambahkan kelas yang sama di tab Setup.';
    if(addButton) addButton.disabled = true;
  }
}
async function refreshEventCheckin(){
  if(!DATA.eventCurrent || DATA.eventTab !== 'driver') return;
  try {
    const data = await api('/api/event/checkin/status');
    DATA.eventCheckin = data.checkin || null;
    renderEventDrivers();
  } catch(e) {
    /* sensor check-in is optional */
  }
}
async function eventRegistrationAction(action){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/registration',
      {event_id:event.id, action});
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderEventDetail();
    toast(action === 'open' ? 'Pendaftaran dibuka' : 'Pendaftaran ditutup');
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
  const labels = {approve:'Disetujui', reject:'Ditolak', checkin:'Check-in disimpan',
    checkout:'Check-in dibatalkan', withdraw:'Peserta mundur'};
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/entry-status',
      {event_id:event.id, entry_id:entryId, action});
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderEventDetail();
    toast(labels[action] || 'Status peserta diperbarui');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function addEventEntryFromGarage(){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  const member = DATA.member.find(item =>
    String(item.id) === String($('eventDriverMember')?.value));
  const car = eventMemberCars(member, event).find(item =>
    String(item.transponder) === String($('eventDriverCar')?.value));
  if(!member){ toast('Pilih member lokal terlebih dahulu'); return; }
  if(!car){ toast('Pilih mobil/transponder dari garage member'); return; }
  const klass = (event.classes || []).find(item =>
    String(item.id) === String(car.class_id));
  if(!klass){
    toast('Kelas mobil belum ada di Event. Tambahkan kelas di tab Setup.');
    return;
  }
  const duplicate = eventActiveEntries(event).some(entry =>
    String(entry.member_id) === String(member.id)
    && String(entry.class_id) === String(klass.id));
  if(duplicate){ toast('Member ini sudah terdaftar di kelas tersebut'); return; }
  const tpOwner = eventActiveEntries(event).find(entry =>
    String(entry.class_id) === String(klass.id)
    && String(entry.transponder) === String(car.transponder));
  if(tpOwner){ toast('Transponder sudah dipakai peserta lain di kelas ini'); return; }
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/entry', {
      event_id:event.id,
      entry:{
        class_id:klass.id,
        member_id:member.id,
        account_id:member.account_id || null,
        name:member.name || '',
        nick:member.nick || '',
        tts_name:member.tts_name || '',
        transponder:String(car.transponder),
        car_id:car.id,
        car_class:klass.name,
        car_brand:car.brand,
        car_model:car.model,
        status:'checked_in',
        checkin_source:'manual',
        checked_in_at:Date.now() / 1000,
        source:member.source || 'local'
      }
    });
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderEventDetail();
    toast((member.nick || member.name) + ' ditambahkan ke Event');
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
  if(!event || !entry || DATA.eventBusy) return;
  if(!confirm('Hapus ' + (entry.nick || entry.name) + ' dari Event? Hasil babak tidak berubah.')) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/entry',
      {event_id:event.id, entry_id:entryId, delete:true});
    DATA.eventCurrent = data.event;
    await muatEventList();
    renderEventDetail();
    toast('Peserta dihapus dari Event');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function armEventCheckin(){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  const minutes = Math.max(1, Math.min(240, Number($('eventCheckinMinutes')?.value) || 10));
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/checkin/arm', {event_id:event.id, minutes});
    DATA.eventCheckin = data.checkin || null;
    renderEventDrivers();
    toast('Sensor check-in aktif ' + minutes + ' menit');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
  }
}
async function stopEventCheckin(){
  if(DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    await api('/api/event/checkin/stop', {});
    DATA.eventCheckin = null;
    renderEventDrivers();
    toast('Sensor check-in dihentikan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
  }
}
function eventStageGroupProblem(event, stage, phase){
  if(!phase) return '';
  const entries = stage.entry_ids || [];
  const firstPhase = String(event.format?.phases?.[0]?.id) === String(phase.id);
  if(!entries.length && (firstPhase || stage.status === 'ready'))
    return 'Babak belum memiliki peserta.';
  const entryById = new Map((event.entries || []).map(entry =>
    [String(entry.id), entry]));
  const unavailable = entries.filter(entryId => {
    const entry = entryById.get(String(entryId));
    return !entry || EVENT_ENTRY_INACTIVE.includes(String(entry.status || ''))
      || String(entry.class_id) !== String(stage.class_id);
  });
  if(unavailable.length){
    const names = unavailable.map(entryId => {
      const entry = entryById.get(String(entryId));
      return entry ? (entry.nick || entry.name || entryId) : entryId;
    });
    return `Peserta tidak aktif: ${names.join(', ')}. Atur peserta babak.`;
  }
  const same = (event.stages || []).filter(item =>
    String(item.phase_id) === String(stage.phase_id)
    && String(item.class_id) === String(stage.class_id)
    && Number(item.round || 0) === Number(stage.round || 0));
  const sizes = same.map(item => (item.entry_ids || []).length).filter(size => size > 0);
  const min = Number(phase.groups?.min) || 1;
  const max = Number(phase.groups?.max) || 100;
  const bad = sizes.find(size => size < min || size > max);
  if(bad != null)
    return `Grup berisi ${bad} driver, harus antara ${min} dan ${max}.`;
  if(phase.groups?.count && same.length && Number(phase.groups.count) !== same.length)
    return `Jadwal memiliki ${same.length} grup, format menetapkan ${phase.groups.count}. Buat ulang babak.`;
  return '';
}
function eventStageResultText(event, result){
  const rows = (result?.rows || []).slice().sort((a, b) =>
    (Number(a.position) || 99) - (Number(b.position) || 99)).slice(0, 3);
  if(!rows.length) return '';
  return rows.map((row, index) => {
    const pos = Number(row.position) || index + 1;
    const points = Number(row.points || 0);
    return `${pos}. ${eventEntryName(event, row.entry_id)}${points ? ' · ' + points : ''}`;
  }).join(' · ');
}
function eventStageMatchesFilter(stage, filter){
  const status = String(stage?.status || 'planned');
  if(filter === 'active') return EVENT_STAGE_ACTIVE.includes(status);
  if(filter === 'done') return ['saved','locked','published'].includes(status);
  return true;
}
function eventStageFilterCounts(stages){
  return {
    all: stages.length,
    active: stages.filter(stage => eventStageMatchesFilter(stage, 'active')).length,
    done: stages.filter(stage => eventStageMatchesFilter(stage, 'done')).length
  };
}
function eventTimingStageFor(event){
  return (event?.stages || []).find(stage =>
    String(stage.id) === String(DATA.eventTimingStage)) || null;
}
function eventTimingRace(){
  const active = DATA.activeEvent;
  if(active?.mode === 'practice' && DATA.eventPracticeState?.race)
    return DATA.eventPracticeState.race;
  return sesi;
}
function eventTimingClockParts(event, stage){
  const active = DATA.activeEvent;
  const activeMatch = !!active && String(active.event_id) === String(event.id)
    && String(active.stage_id) === String(stage.id);
  const race = eventTimingRace();
  const cfg = race?.cfg || {};
  const elapsed = Math.max(0, Number(race?.elapsed_ms) || 0);
  const target = cfg.target === 'time' ? Math.max(0, Number(cfg.value) || 0) * 1000 : 0;
  if(activeMatch && active.mode === 'practice')
    return {label:'Sisa latihan', value:target ? Math.max(0, target - elapsed) : elapsed};
  if(target && cfg.start_mode === 'grid')
    return {label:'Sisa waktu', value:Math.max(0, target - elapsed)};
  return {label:'Waktu berjalan', value:elapsed};
}
function eventTimingBoardHtml(event, stage, detectedIds){
  const race = eventTimingRace();
  const rows = (race?.klasemen || []).slice(0, 12);
  if(!rows.length) return `<div class="event-empty-soft">Belum ada lap pada sesi timing ini.</div>`;
  const done = ['done','review'].includes(String(race?.status || ''));
  const detected = new Set((detectedIds || []).map(String));
  return `<div class="event-timing-board"><table>
    <thead><tr><th>#</th><th>Driver</th><th class="r">Lap</th><th class="r">Best</th>
      <th class="r">Last</th><th class="r">Gap</th><th>Status</th></tr></thead>
    <tbody>${rows.map((row, index) => {
      const entryId = String(row.uid ?? row.entry_id ?? '');
      const entry = eventEntry(event, entryId);
      const status = String(row.result_status || '').toUpperCase();
      const nc = row.classification === 'NC' && (done || row.first_decoder_ts != null
        || Number(row.real_laps) > 0);
      const gap = Number(row.pos || index + 1) === 1 ? 'Leader'
        : row.gap_leader != null ? fmtGap(row.gap_leader)
        : (row.total_ms != null && rows[0]?.total_ms != null
          ? fmtGap({ms:Number(row.total_ms) - Number(rows[0].total_ms)}) : '—');
      const marker = detected.has(entryId) || row.first_decoder_ts != null
        ? '<span class="event-detected-dot" title="Terdeteksi decoder">●</span>'
        : '';
      return `<tr>
        <td class="event-pos">${Number(row.pos || index + 1)}</td>
        <td class="event-driver"><b>${marker}${esc(entry?.nick || row.nick || row.name || entryId)}</b>
          <small>${esc(entry?.name || row.name || '')}${row.transponder != null ? ' · TP ' + esc(row.transponder) : ''}</small></td>
        <td class="r">${Number(row.n_lap ?? row.real_laps ?? 0)}</td>
        <td class="r">${fmtLap(row.best_ms)}</td>
        <td class="r">${fmtLap(row.terakhir_ms)}</td>
        <td class="r">${esc(gap)}</td>
        <td>${nc || status ? esc([nc ? 'NC' : '', status].filter(Boolean).join(' · ')) : '—'}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
}
function renderEventTimingPanel(event, stage){
  const phase = eventPhaseById(event, stage.phase_id);
  const status = String(stage.status || 'planned');
  const active = DATA.activeEvent;
  const activeMatch = !!active && String(active.event_id) === String(event.id)
    && String(active.stage_id) === String(stage.id);
  const activePractice = activeMatch && active.mode === 'practice';
  const activeRace = activeMatch && active.mode !== 'practice';
  const published = !!event.published_at;
  const practiceMinutes = eventPracticeMinutes(event, stage);
  const detected = eventPracticeDetected(event, stage);
  const missing = eventPracticeMissing(event, stage);
  const entries = stage.entry_ids || [];
  const clock = eventTimingClockParts(event, stage);
  const problem = eventStageGroupProblem(event, stage, phase);
  const dirty = DATA.eventDirty;
  const otherActive = !!active && !activeMatch;
  const clamp = status === 'live' || status === 'practice';
  const notice = DATA.eventPracticeNotice
    && (!DATA.eventPracticeNotice.stage_id
      || String(DATA.eventPracticeNotice.stage_id) === String(stage.id))
    ? DATA.eventPracticeNotice : null;
  const detectionChips = entries.length && (status === 'practice'
      || status === 'practice_done' || practiceMinutes > 0)
    ? entries.map(entryId => {
        const detectedNow = detected.map(String).includes(String(entryId));
        const missingNow = missing.map(String).includes(String(entryId));
        return `<span class="event-stage-entry ${detectedNow ? 'detected' : ''} ${missingNow ? 'missing' : ''}">
          ${detectedNow ? '<span class="event-detected-dot">●</span> ' : ''}${esc(eventEntryName(event, entryId))}
          ${missingNow ? '<small>belum terdeteksi</small>' : ''}</span>`;
      }).join('')
    : '';
  const saveReady = activeRace && sesi && sesi.status !== 'idle'
    && sesi.status !== 'countdown';
  let actions = '';
  if(!published && !activePractice && !activeRace){
    if(['planned','ready','practice_done'].includes(status)){
      if(practiceMinutes > 0){
        actions += `<button class="btn sm${status === 'practice_done' ? '' : ' primary'}" type="button"
          data-stage-practice-start="${esc(stage.id)}"
          title="${status === 'practice_done' ? 'Ulangi latihan sebelum race' : 'Mulai latihan ' + practiceMinutes + ' menit'}"
          ${DATA.eventBusy || dirty || otherActive ? ' disabled' : ''}>${status === 'practice_done' ? 'Latihan ulang' : 'Mulai latihan'}</button>`;
      }
      actions += `<button class="btn sm primary" type="button" data-stage-race-start="${esc(stage.id)}"
        title="${esc(problem || (otherActive ? 'Masih ada babak aktif' : 'Mulai race'))}"
        ${DATA.eventBusy || dirty || otherActive || !!problem ? ' disabled' : ''}>Mulai race</button>`;
    } else if(status === 'review'){
      actions += `<button class="btn sm primary" type="button" data-stage-save="${esc(stage.id)}"
        ${saveReady ? '' : ' disabled'}>Simpan hasil</button>`;
      if(activeMatch)
        actions += `<button class="btn sm danger" type="button" data-stage-cancel="${esc(stage.id)}">Batalkan babak</button>`;
      actions += `<button class="btn sm" type="button" data-stage-reset="${esc(stage.id)}"
        ${dirty ? ' disabled' : ''}>Reset sesi</button>`;
    } else if(['saved','locked'].includes(status)){
      actions += `<button class="btn sm" type="button" data-stage-reset="${esc(stage.id)}"
        ${dirty ? ' disabled' : ''}>Reset hasil</button>`;
      if(status === 'locked')
        actions += `<button class="btn sm danger" type="button" data-stage-force="${esc(stage.id)}">Reset paksa</button>`;
    }
  }
  if(activePractice){
    actions += `<button class="btn sm danger" type="button" data-stage-practice-stop="${esc(stage.id)}">Stop latihan</button>`;
  }
  if(activeRace && clamp){
    actions += `<button class="btn sm danger" type="button" data-stage-race-stop="${esc(stage.id)}">Stop timing</button>`;
  }
  if(activeRace && !clamp && (status === 'live' || status === 'review')){
    actions += `<button class="btn sm primary" type="button" data-stage-save="${esc(stage.id)}"
      ${saveReady ? '' : ' disabled'}>Simpan hasil</button>`;
  }
  if(activeMatch)
    actions += `<button class="btn sm" type="button" data-stage-open>Buka timing tower</button>`;
  actions += `<button class="btn sm" type="button" data-stage-timing-close>Tutup panel</button>`;
  const practicePanel = activePractice || status === 'practice'
    || status === 'practice_done' || practiceMinutes > 0;
  return `<section class="event-timing-panel ${activePractice ? 'practice' : activeRace ? 'live' : ''}">
    <div class="event-timing-head">
      <span class="event-timing-flag">${activePractice ? 'LATIHAN' : activeRace ? 'TIMING' : 'TIMING'}</span>
      <div class="event-timing-title">
        <b>${esc(stage.name || 'Babak')}</b>
        <span>${esc(eventClassLabel(event, stage.class_id))} · ${phase ? esc(eventPhaseKindLabel(phase.kind)) : 'Fase lama'}
          · ${phase ? esc(eventPhaseTargetText(phase)) : '—'}</span>
      </div>
      ${activeMatch || activePractice || activeRace
        ? `<div class="event-timing-clock"><span>${esc(clock.label)}</span><b>${fmtClock(clock.value)}</b></div>`
        : `<span class="event-stage-badge ${esc(status)}">${esc(EVENT_STAGE_LABEL[status] || status)}</span>`}
    </div>
    ${notice ? `<div class="event-practice-notice">${esc(notice.text || 'Waktu latihan habis')}</div>` : ''}
    ${status === 'practice_done' && missing.length
      ? `<div class="event-warning"><span>!</span><div><b>${missing.length} peserta belum terdeteksi saat latihan:</b>
          ${missing.map(entryId => esc(eventEntryName(event, entryId))).join(', ')}.
          Race tetap boleh dimulai; periksa transponder atau check-in manual di tab Driver.</div></div>` : ''}
    ${problem ? `<div class="event-warning bad"><span>!</span><div>${esc(problem)}</div></div>` : ''}
    ${practicePanel && detectionChips ? `<div class="event-detection">
      <div class="event-detection-head"><b>Deteksi transponder</b>
        <span class="note">${detected.length}/${entries.length} terdeteksi${status === 'practice_done' ? ' · latihan selesai' : ''}</span></div>
      <div class="event-detection-list">${detectionChips}</div>
      <p class="note">Deteksi dipakai untuk check-in dan peringatan sebelum race. Lap latihan tidak masuk hasil Event.</p>
    </div>` : ''}
    ${activeRace ? eventTimingBoardHtml(event, stage, detected) : activePractice ? eventTimingBoardHtml(event, stage, detected) : ''}
    ${actions ? `<div class="event-timing-actions">${actions}</div>` : ''}
  </section>`;
}
function renderEventStages(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const stages = event.stages || [];
  if(DATA.eventStageEdit){
    const editing = stages.find(stage => String(stage.id) === String(DATA.eventStageEdit));
    if(!editing || event.published_at
        || !['planned','ready'].includes(String(editing.status || ''))){
      DATA.eventStageEdit = null;
      DATA.eventStageDraft = [];
    }
  }
  if(DATA.eventTimingStage && !eventTimingStageFor(event))
    DATA.eventTimingStage = null;
  const filter = DATA.eventStageFilter || 'all';
  const counts = eventStageFilterCounts(stages);
  const warnings = eventSetupWarnings(event);
  if(DATA.eventDirty) warnings.unshift('Setup Event belum disimpan. Simpan setup sebelum memulai, mereset, atau menyiapkan babak.');
  const resultByStage = new Map((DATA.eventResults || []).map(result =>
    [String(result.stage_id), result]));
  let html = '';
  if(warnings.length){
    html += `<div class="event-warning"><span>!</span><div>${warnings.map(item => esc(item)).join('<br>')}</div></div>`;
  }
  if(DATA.activeEvent){
    const practice = DATA.activeEvent.mode === 'practice';
    html += `<div class="event-warning" style="border-color:#acd8ea;background:#f1f9fd;color:#075d85">
      <span>!</span><div>${practice ? 'Latihan' : 'Babak'} <b>${esc(DATA.activeEvent.stage_name || 'Event')}</b> sedang berjalan.
      Gunakan panel <b>Timing</b> di bawah untuk ${practice ? 'menghentikan latihan' : 'stop dan simpan hasil'}.</div></div>`;
  }
  html += `<div class="event-stage-filter" role="group" aria-label="Filter babak">
    <button type="button" class="${filter === 'all' ? 'on' : ''}" data-stage-filter="all">Semua <span>${counts.all}</span></button>
    <button type="button" class="${filter === 'active' ? 'on' : ''}" data-stage-filter="active">Aktif <span>${counts.active}</span></button>
    <button type="button" class="${filter === 'done' ? 'on' : ''}" data-stage-filter="done">Selesai <span>${counts.done}</span></button>
  </div>`;
  if(DATA.eventTimingStage){
    const timing = eventTimingStageFor(event);
    if(timing) html += renderEventTimingPanel(event, timing);
  }
  if(!stages.length){
    html += `<div class="event-empty-soft" style="padding:28px;text-align:center">
      <b style="display:block;color:var(--ink);margin-bottom:5px">Jadwal babak belum dibuat</b>
      Lengkapi track, kelas, peserta, dan format. Setelah itu tekan <b>Buat babak</b>.
      ${event.published_at ? '' : '<div style="margin-top:12px"><button class="btn primary" type="button" data-event-generate>Buat babak</button></div>'}
    </div>`;
  } else {
    const phases = event.format?.phases || [];
    const used = new Set();
    const visible = stage => eventStageMatchesFilter(stage, filter);
    for(const phase of phases){
      const phaseStages = stages.filter(stage =>
        String(stage.phase_id) === String(phase.id) && visible(stage));
      if(!phaseStages.length) continue;
      for(const stage of phaseStages) used.add(String(stage.id));
      const classIds = [...new Set(phaseStages.map(stage => String(stage.class_id)))];
      html += `<div class="event-stage-group">
        <div class="event-stage-group-head">
          <h3>${esc(phase.name || eventPhaseKindLabel(phase.kind))}</h3>
          <span class="note">${phase.sessions} sesi · ${esc(eventPhaseTargetText(phase))} · ${esc(EVENT_RANK_LABEL[phase.rank] || phase.rank || '')}</span>
        </div>`;
      for(const classId of classIds){
        const classStages = phaseStages.filter(stage => String(stage.class_id) === classId)
          .sort((a, b) => Number(a.round || 0) - Number(b.round || 0)
            || String(a.group || '').localeCompare(String(b.group || '')));
        html += `<div class="event-stage-class">
          <div class="note" style="margin:2px 0 7px;color:var(--muted)">${esc(eventClassLabel(event, classId))}</div>
          <div class="event-stage-grid">${classStages.map(stage =>
            renderEventStageCard(event, stage, phase, resultByStage.get(String(stage.id)))).join('')}</div>
        </div>`;
      }
      html += '</div>';
    }
    const orphan = stages.filter(stage => !used.has(String(stage.id)) && visible(stage));
    if(orphan.length){
      html += `<div class="event-stage-group">
        <div class="event-stage-group-head"><h3>Fase lain</h3>
          <span class="note">Jadwal dari format lama. Buat ulang babak untuk menyelaraskan.</span></div>
        <div class="event-stage-grid">${orphan.map(stage =>
          renderEventStageCard(event, stage, null, resultByStage.get(String(stage.id)))).join('')}</div>
      </div>`;
    }
    if(!stages.some(visible)){
      html += `<div class="event-empty-soft" style="padding:24px;text-align:center">
        Tidak ada babak pada filter <b>${filter === 'active' ? 'Aktif' : 'Selesai'}</b>.
        Pilih <b>Semua</b> untuk melihat seluruh jadwal.</div>`;
    }
  }
  $('eventTab-stages').innerHTML = html;
}
function renderEventStageEntryEditor(event, stage){
  const draft = Array.isArray(DATA.eventStageDraft) ? DATA.eventStageDraft : [];
  const active = eventActiveEntries(event).filter(entry =>
    String(entry.class_id) === String(stage.class_id));
  const activeById = new Map(active.map(entry => [String(entry.id), entry]));
  const selected = draft.map(entryId => activeById.get(String(entryId))).filter(Boolean);
  const available = active.filter(entry =>
    !draft.some(entryId => String(entryId) === String(entry.id)));
  const selectedHtml = selected.length
    ? selected.map((entry, index) => `<span class="event-stage-entry picked">
        <b>${index + 1}</b> ${esc(entry.nick || entry.name || entry.id)}
        <button type="button" class="event-stage-entry-btn" data-stage-entry-up="${esc(entry.id)}"
          title="Naikkan urutan grid" aria-label="Naikkan ${esc(entry.nick || entry.name || entry.id)}">↑</button>
        <button type="button" class="event-stage-entry-btn" data-stage-entry-down="${esc(entry.id)}"
          title="Turunkan urutan grid" aria-label="Turunkan ${esc(entry.nick || entry.name || entry.id)}">↓</button>
        <button type="button" class="event-stage-entry-btn remove" data-stage-entry-remove="${esc(entry.id)}"
          title="Keluarkan dari babak" aria-label="Keluarkan ${esc(entry.nick || entry.name || entry.id)}">×</button>
      </span>`).join('')
    : '<span class="note">Belum ada peserta dipilih.</span>';
  const availableHtml = available.length
    ? available.map(entry => `<button type="button" class="btn sm" data-stage-entry-add="${esc(entry.id)}">
        + ${esc(entry.nick || entry.name || entry.id)}</button>`).join('')
    : '<span class="note">Semua peserta aktif di kelas ini sudah dipilih.</span>';
  return `<div class="event-stage-editor">
    <div class="event-stage-editor-head">
      <b>Atur peserta</b>
      <span class="note">Urutan terpilih = urutan grid.</span>
    </div>
    <div class="event-stage-editor-selected">${selectedHtml}</div>
    <div class="event-stage-editor-available">${availableHtml}</div>
    <div class="event-stage-actions">
      <button type="button" class="btn sm primary" data-stage-entry-save>Simpan peserta</button>
      <button type="button" class="btn sm" data-stage-entry-cancel>Batal</button>
    </div>
  </div>`;
}
function renderEventStageCard(event, stage, phase, result){
  const status = String(stage.status || 'planned');
  const activeMatch = DATA.activeEvent
    && String(DATA.activeEvent.event_id) === String(event.id)
    && String(DATA.activeEvent.stage_id) === String(stage.id);
  const otherActive = !!DATA.activeEvent && !activeMatch;
  let problem = eventStageGroupProblem(event, stage, phase);
  const entries = stage.entry_ids || [];
  const detected = new Set(eventPracticeDetected(event, stage).map(String));
  const missing = new Set(eventPracticeMissing(event, stage).map(String));
  const chips = entries.map(entryId => {
    const isDetected = detected.has(String(entryId));
    const isMissing = missing.has(String(entryId));
    return `<span class="event-stage-entry ${isDetected ? 'detected' : ''} ${isMissing ? 'missing' : ''}"
      title="${isDetected ? 'Terdeteksi decoder saat latihan' : isMissing ? 'Belum terdeteksi saat latihan' : ''}">
      ${isDetected ? '<span class="event-detected-dot">●</span> ' : ''}${esc(eventEntryName(event, entryId))}</span>`;
  }).join('');
  const resultText = eventStageResultText(event, result);
  const savedTime = stage.saved_at
    ? new Date(stage.saved_at * 1000).toLocaleTimeString('id-ID', {hour:'2-digit', minute:'2-digit'})
    : '';
  const phases = event.format?.phases || [];
  const phaseIndex = phases.findIndex(item => String(item.id) === String(phase?.id));
  const previousPhase = phaseIndex > 0 ? phases[phaseIndex - 1] : null;
  const manualSeed = !!phase && (phaseIndex === 0
    ? phase.seed?.mode === 'manual'
    : previousPhase?.advance?.mode === 'manual');
  if(!entries.length && manualSeed)
    problem = 'Babak belum memiliki peserta. Atur peserta babak.';
  const editing = DATA.eventStageEdit === stage.id;
  const practiceMinutes = eventPracticeMinutes(event, stage);
  const detectionText = status === 'practice'
    ? ` · ${detected.size}/${entries.length} terdeteksi`
    : status === 'practice_done'
      ? (missing.size ? ` · ${missing.size} belum terdeteksi` : ' · semua terdeteksi')
      : '';
  let actions = '';
  if(!event.published_at && !editing){
    actions += `<button class="btn sm ${activeMatch ? 'primary' : ''}" type="button"
      data-stage-timing="${esc(stage.id)}"
      title="Panel timing: latihan, start, stop, simpan, reset"
      ${DATA.eventBusy ? ' disabled' : ''}>${activeMatch ? 'Timing live' : 'Timing'}</button>`;
  }
  if(['planned','ready'].includes(status) && !event.published_at && !editing){
    actions += `<button class="btn sm" type="button" data-stage-edit="${esc(stage.id)}"
      title="${DATA.eventDirty ? 'Simpan setup dulu' : 'Pilih dan urutkan peserta babak'}"
      ${DATA.eventDirty || otherActive ? ' disabled' : ''}>Atur peserta</button>`;
    if(!entries.length && !manualSeed){
      actions += `<button class="btn sm" type="button" data-stage-seed="${esc(stage.id)}"
        title="${DATA.eventDirty ? 'Simpan setup dulu' : 'Siapkan peserta dari fase sebelumnya'}"
        ${DATA.eventDirty || otherActive ? ' disabled' : ''}>Siapkan peserta</button>`;
    }
  }
  return `<article class="event-stage-card ${esc(status)}${activeMatch ? ' active' : ''}" data-stage-id="${esc(stage.id)}">
    <div class="event-stage-head">
      <b>${esc(stage.name || 'Babak')}</b>
      <span class="event-stage-badge ${esc(status)}">${esc(EVENT_STAGE_LABEL[status] || status)}</span>
      <span class="event-stage-time">${savedTime}</span>
    </div>
    <div class="event-stage-meta">${phase ? esc(eventPhaseKindLabel(phase.kind)) + ' · putaran ' + Number(stage.round || 0) + ' · grup ' + esc(stage.group || 'A') : 'Fase lama'}${phase ? ' · ' + esc(eventPhaseTargetText(phase)) : ''}${practiceMinutes ? ' · latihan ' + practiceMinutes + ' mnt' : ''}${detectionText}</div>
    ${editing ? renderEventStageEntryEditor(event, stage)
      : `<div class="event-stage-entries">${chips || '<span class="note">Belum ada peserta</span>'}</div>`}
    ${problem ? `<div class="event-warning bad" style="margin:0;padding:7px 9px">${esc(problem)}</div>` : ''}
    ${resultText ? `<div class="event-stage-result">${esc(resultText)}</div>` : ''}
    ${!editing && actions ? `<div class="event-stage-actions">${actions}</div>` : ''}
  </article>`;
}
function renderEventStandings(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const classes = event.classes || [];
  const scored = (event.format?.phases || []).some(phase => phase.points?.count);
  const qualifyPhase = (event.format?.phases || []).find(phase => phase.kind === 'qualifying');
  const qualifyPoints = !!(qualifyPhase && qualifyPhase.points?.mode !== 'none');
  const qualifyLow = String(qualifyPhase?.points?.direction || 'high') === 'low';
  if(classes.length > 1 && DATA.eventClassFilter == null) DATA.eventClassFilter = 'all';
  const filter = DATA.eventClassFilter || 'all';
  const rows = (DATA.eventStandings || []).filter(row =>
    filter === 'all' || String(row.class_id) === String(filter));
  const qualifyRows = (DATA.eventQualifying || []).filter(row =>
    filter === 'all' || String(row.class_id) === String(filter));
  const showClassColumn = filter === 'all' && classes.length > 1;
  const classButtons = classes.length > 1
    ? `<div class="event-class-filter">
        <button type="button" class="${filter === 'all' ? 'on' : ''}" data-event-class="all">Semua kelas</button>
        ${classes.map(klass => `<button type="button" class="${String(filter) === String(klass.id) ? 'on' : ''}"
          data-event-class="${esc(klass.id)}">${esc(klass.name)}</button>`).join('')}
      </div>` : '';
  let html = `<div class="event-standings-head">${classButtons}
    <span class="note" style="margin-left:auto">${scored
      ? 'Poin dari fase yang ditandai masuk klasemen Event.'
      : 'Tidak ada fase yang menghitung poin ke Event. Urutan memakai fase terakhir yang selesai.'}</span></div>`;
  if(qualifyPhase && (qualifyRows.length || DATA.eventQualifying?.length)){
    const qChips = row => (row.results || []).map(item => {
      const status = String(item.status || 'FIN').toUpperCase();
      const detail = status === 'FIN'
        ? 'P' + Number(item.scored_position || item.position || 0)
        : status;
      const points = qualifyPoints && item.points != null ? ' · ' + Number(item.points) : '';
      return `<span class="event-q-chip${item.dropped ? ' dropped' : ''}${status !== 'FIN' ? ' penalty' : ''}"
        title="${item.dropped ? 'Hasil di-drop' : 'Putaran kualifikasi'}">Q${Number(item.round) || 1}${esc(item.group || '')} ${esc(detail)}${points}</span>`;
    }).join('');
    const qBody = qualifyRows.length ? qualifyRows.map((row, index) => {
      const entry = eventEntry(event, row.entry_id);
      const position = Number(row.position) || index + 1;
      return `<tr class="${position === 1 ? 'tq-row' : ''}">
        <td class="event-pos">${position}</td>
        <td class="event-driver"><b>${esc(entry?.nick || entry?.name || row.entry_id)}</b>
          <small>${esc(entry?.name || '')}${entry?.transponder ? ' · TP ' + esc(entry.transponder) : ''}</small>
          <div class="event-q-chips">${qChips(row)}</div></td>
        ${showClassColumn ? `<td>${esc(eventClassLabel(event, row.class_id || entry?.class_id))}</td>` : ''}
        <td class="r">${fmtLap(row.best_lap)}</td>
        ${qualifyPoints ? `<td class="r"><b>${Number(row.points || 0)}</b><small>poin</small></td>` : ''}
        <td class="r">${row.best_finish == null ? '—' : 'P' + Number(row.best_finish)}</td>
      </tr>`;
    }).join('') : `<tr><td colspan="${4 + (showClassColumn ? 1 : 0) + (qualifyPoints ? 1 : 0)}"
      class="event-empty-cell">Belum ada hasil kualifikasi untuk kelas ini.</td></tr>`;
    html += `<section class="event-provisional">
      <div class="event-provisional-head">
        <b>Kualifikasi sementara</b>
        <span class="event-provisional-badge">TQ sementara</span>
        <span class="note">${qualifyLow
          ? 'Low-point IFMAR: jumlah poin terbaik setelah drop. DNS/DNF/DSQ memakai penalti.'
          : 'Urutan sementara dari babak kualifikasi yang sudah tersimpan.'}</span>
      </div>
      <div class="event-provisional-body">
        <div style="overflow:auto">
          <table class="event-standings-table event-qualifying-table">
            <thead><tr><th>#</th><th>Driver</th>
              ${showClassColumn ? '<th>Kelas</th>' : ''}
              <th class="r">Best lap</th>
              ${qualifyPoints ? '<th class="r">Poin Q</th>' : ''}
              <th class="r">Best finish</th></tr></thead>
            <tbody>${qBody}</tbody>
          </table>
        </div>
        <p class="note">Sementara · hanya babak kualifikasi yang sudah disimpan. Hasil resmi tampil di website setelah Event dipublikasikan.</p>
      </div>
    </section>`;
  }
  html += `<div class="event-standings-subhead"><b>Klasemen Event</b>
    <span class="note">${scored ? 'Poin final/heat yang masuk klasemen.' : 'Urutan keseluruhan Event.'}</span></div>`;
  if(!rows.length){
    const scoredPhases = (event.format?.phases || []).filter(phase => phase.points?.count);
    const scoredNames = scoredPhases.map(phase => phase.name || eventPhaseKindLabel(phase.kind));
    const hasScoredResult = (DATA.eventResults || []).some(result => {
      const stage = (event.stages || []).find(item => String(item.id) === String(result.stage_id));
      return stage && scoredPhases.some(phase => String(phase.id) === String(stage.phase_id));
    });
    const emptyCopy = scoredNames.length && !hasScoredResult
      ? `Klasemen Event dihitung dari ${scoredNames.join(', ')}. `
        + 'Hasil kualifikasi dan heat dipakai untuk seeding serta advancement, '
        + 'bukan sebagai poin klasemen utama.'
      : 'Simpan hasil fase yang masuk klasemen terlebih dahulu. '
        + 'Hasil Quick Race dan Practice tidak masuk klasemen Event.';
    html += `<div class="event-empty-soft" style="padding:28px;text-align:center">
      <b style="display:block;color:var(--ink);margin-bottom:5px">Klasemen belum tersedia</b>
      ${esc(emptyCopy)}
    </div>`;
  } else {
    html += `<div style="overflow:auto;background:#fff;border:1px solid var(--line);border-radius:11px">
      <table class="event-standings-table">
        <thead><tr><th>#</th><th>Driver</th>
          ${showClassColumn ? '<th>Kelas</th>' : ''}
          ${scored ? '<th class="r">Poin</th><th class="r">Menang</th>' : ''}
          <th class="r">Best lap</th><th class="r">Best finish</th></tr></thead>
        <tbody>${rows.map(row => {
          const entry = eventEntry(event, row.entry_id);
          return `<tr>
            <td class="event-pos">${Number(row.position) || '—'}</td>
            <td class="event-driver"><b>${esc(entry?.nick || entry?.name || row.entry_id)}</b>
              <small>${esc(entry?.name || '')}${entry?.transponder ? ' · TP ' + esc(entry.transponder) : ''}</small></td>
            ${showClassColumn ? `<td>${esc(eventClassLabel(event, row.class_id || entry?.class_id))}</td>` : ''}
            ${scored ? `<td class="r"><b>${Number(row.points || 0)}</b></td><td class="r">${Number(row.wins || 0)}</td>` : ''}
            <td class="r">${fmtLap(row.best_lap)}</td>
            <td class="r">${row.best_finish == null ? '—' : 'P' + Number(row.best_finish)}</td>
          </tr>`;
        }).join('')}</tbody>
      </table></div>`;
  }
  $('eventTab-standings').innerHTML = html;
}
function parseEventPoints(text){
  return String(text || '').split(',').map(item => item.trim()).filter(Boolean).map(item => {
    const value = Number(item.replace(',', '.'));
    return Number.isFinite(value) && value >= 0 ? value : 0;
  });
}
function parseEventTiebreak(text){
  return String(text || '').split(',').map(item => item.trim()).filter(Boolean);
}
function applyEventField(field){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(field.matches('[data-event-duration]')){
    const index = Number(field.dataset.eventDuration);
    const box = field.closest('[data-event-duration-box]');
    const phase = event.format?.phases?.[index];
    if(box && phase){
      const amount = unit => Math.max(0, Math.round(Number(
        box.querySelector(`[data-duration-unit="${unit}"]`)?.value) || 0));
      const total = amount('h') * 3600 + amount('m') * 60 + amount('s');
      phase.value = Math.max(1, total);
      field.dataset.applied = '1';
      markEventDirty();
      updateEventHeader();
    }
    return;
  }
  if(field.matches('[data-event-track]')){
    eventPickTrack(field.value);
    markEventDirty();
    renderEventSetup();
    updateEventHeader();
    return;
  }
  if(field.matches('[data-event-phase-target]')){
    const phase = event.format.phases[Number(field.dataset.eventPhaseTarget)];
    if(phase){
      phase.target = field.value === 'laps' ? 'laps' : 'time';
      phase.value = phase.target === 'time' ? 300 : 10;
    }
    markEventDirty();
    renderEventSetup();
    updateEventHeader();
    return;
  }
  if(field.matches('[data-event-phase-value]')){
    const phase = event.format.phases[Number(field.dataset.eventPhaseValue)];
    if(phase){
      const raw = Number(field.value);
      const value = Number.isFinite(raw) && raw > 0 ? raw : 1;
      phase.value = phase.target === 'time'
        ? Math.max(1, Math.round(value * 60))
        : Math.max(1, Math.round(value));
    }
    markEventDirty();
    updateEventHeader();
    return;
  }
  if(field.dataset.className != null){
    return;
  }
  const path = field.dataset.evt;
  if(!path) return;
  let value;
  if(field.type === 'checkbox') value = field.checked;
  else if(field.hasAttribute('data-event-points')) value = parseEventPoints(field.value);
  else if(field.hasAttribute('data-event-tiebreak')) value = parseEventTiebreak(field.value);
  else if(field.type === 'number'){
    value = field.value === '' ? null : Number(field.value);
    if(value != null && !Number.isFinite(value)) value = null;
  } else value = field.value;
  setEventPath(event, path, value);
  if(path.endsWith('.points.mode')){
    if(value === 'none') setEventPath(event, path.replace(/\.mode$/, '.count'), false);
    markEventDirty();
    updateEventHeader();
    renderEventSetup();
    return;
  }
  markEventDirty();
  updateEventHeader();
}
function toggleClassCatalog(){
  DATA.classCatalogOpen = !DATA.classCatalogOpen;
  if(!DATA.classCatalogOpen){
    DATA.classDraft = null;
    DATA.classEditingId = null;
  }
  renderEventSetup();
}
function editClassCatalog(classId){
  const item = (DATA.classes || []).find(row => String(row.id) === String(classId));
  if(!item) return;
  DATA.classEditingId = item.id;
  DATA.classDraft = cloneEvent(item);
  DATA.classCatalogOpen = true;
  renderEventSetup();
}
function cancelClassCatalogEdit(){
  DATA.classEditingId = null;
  DATA.classDraft = null;
  renderEventSetup();
}
function readClassCatalogForm(){
  return {
    id: DATA.classEditingId || undefined,
    name: $('classCatalogName')?.value.trim() || '',
    scale: $('classCatalogScale')?.value.trim() || '',
    surface: $('classCatalogSurface')?.value.trim() || '',
    drive: $('classCatalogDrive')?.value.trim() || '',
    power: $('classCatalogPower')?.value.trim() || '',
    motor: $('classCatalogMotor')?.value.trim() || '',
    ruleset: $('classCatalogRules')?.value.trim() || '',
    sort_order: Number($('classCatalogSort')?.value) || 0
  };
}
async function saveClassCatalog(){
  const event = DATA.eventCurrent;
  if(!event || DATA.eventBusy) return;
  const payload = readClassCatalogForm();
  if(!payload.name){ toast('Nama kelas wajib diisi'); $('classCatalogName')?.focus(); return; }
  DATA.eventBusy = true;
  try {
    const data = await api('/api/class', {class:payload});
    DATA.classes = data.classes || [];
    if(DATA.classEditingId && !event.published_at){
      const klass = (event.classes || []).find(item =>
        String(item.id) === String(DATA.classEditingId));
      if(klass && klass.name !== data.class.name){
        klass.name = data.class.name;
        markEventDirty();
      }
    }
    DATA.classDraft = null;
    DATA.classEditingId = null;
    renderEventSetup();
    updateEventHeader();
    toast('Katalog kelas disimpan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
  }
}
async function deleteClassCatalog(classId){
  const item = (DATA.classes || []).find(row => String(row.id) === String(classId));
  if(!item || DATA.eventBusy) return;
  if(!confirm('Hapus kelas ' + item.name + ' dari katalog club? Event dan garage yang memakainya akan menolak penghapusan.')) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/class/delete', {class_id:classId});
    DATA.classes = data.classes || [];
    if(String(DATA.classEditingId) === String(classId)){
      DATA.classEditingId = null;
      DATA.classDraft = null;
    }
    renderEventSetup();
    toast('Kelas dihapus dari katalog');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
  }
}
function addEventClassFromCatalog(){
  const event = DATA.eventCurrent;
  if(!event) return;
  const classId = $('eventClassCatalog')?.value || '';
  const item = (DATA.classes || []).find(row => String(row.id) === String(classId));
  if(!item){ toast('Pilih kelas dari katalog'); return; }
  if((event.classes || []).some(klass => String(klass.id) === String(item.id))){
    toast('Kelas itu sudah ada di Event'); return;
  }
  event.classes = event.classes || [];
  event.classes.push({id:item.id, name:item.name});
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
  toast('Kelas ditambahkan. Simpan Event untuk menyimpan perubahan.');
}
function removeEventClass(classId){
  const event = DATA.eventCurrent;
  if(!event) return;
  const used = (event.entries || []).some(entry => String(entry.class_id) === String(classId));
  if(used){ toast('Kelas masih dipakai peserta. Pindahkan atau hapus peserta dulu.'); return; }
  const inStages = (event.stages || []).some(stage => String(stage.class_id) === String(classId));
  if(inStages){ toast('Kelas sudah dipakai jadwal babak. Buat ulang babak setelah mengeluarkan kelas.'); return; }
  const klass = (event.classes || []).find(item => String(item.id) === String(classId));
  if(!klass) return;
  if(!confirm('Keluarkan kelas ' + klass.name + ' dari Event?')) return;
  event.classes = (event.classes || []).filter(item => String(item.id) !== String(classId));
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
}
function addEventPhase(kind){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(!EVENT_PHASE_KIND[kind]) return;
  if((event.format?.phases || []).some(phase => phase.kind === kind)){
    toast('Fase itu sudah ada'); return;
  }
  const phase = eventTemplatePhase(kind);
  phase.id = kind;
  let suffix = 2;
  while((event.format.phases || []).some(item => String(item.id) === String(phase.id))){
    phase.id = kind + '-' + suffix++;
  }
  phase.enabled = true;
  event.format.phases.push(phase);
  event.format.phases.sort((a, b) => (EVENT_PHASE_ORDER[a.kind] ?? 9) - (EVENT_PHASE_ORDER[b.kind] ?? 9));
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
}
function removeEventPhase(index){
  const event = DATA.eventCurrent;
  const phase = event?.format?.phases?.[index];
  if(!phase) return;
  const phaseStages = (event.stages || []).filter(stage => String(stage.phase_id) === String(phase.id));
  if(phaseStages.some(stage => stage.result_id
      || ['live','review','saved','locked','published'].includes(stage.status))){
    toast('Fase ini sudah memiliki hasil. Reset hasilnya dulu sebelum menghapus fase.');
    return;
  }
  if(phaseStages.length && !confirm('Hapus fase ' + (phase.name || phase.kind)
      + ' dan jadwal babaknya yang belum berjalan?')) return;
  event.format.phases.splice(index, 1);
  event.stages = (event.stages || []).filter(stage => String(stage.phase_id) !== String(phase.id));
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
}
function applyEventTemplate(key){
  const event = DATA.eventCurrent;
  const template = DATA.eventFormats[key];
  if(!event || !template) return;
  if((event.stages || []).length
      && !confirm('Ganti format dengan ' + (template.name || key)
        + '? Jadwal babak lama tetap ada sampai kamu menekan Buat ulang babak.')) return;
  event.format = cloneEvent(template);
  markEventDirty();
  renderEventSetup();
  updateEventHeader();
}
async function saveEventDraft(silent){
  const event = DATA.eventCurrent;
  if(!event) return false;
  if(event.published_at){ toast('Event sudah dipublikasikan'); return false; }
  if(DATA.eventBusy) return false;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/save', {event});
    DATA.eventCurrent = data.event;
    try {
      const detail = await api('/api/event?id=' + encodeURIComponent(data.event.id));
      DATA.eventCurrent = detail.event;
      DATA.eventResults = detail.results || [];
      DATA.eventStandings = detail.standings || [];
      prepareEventLocation(DATA.eventCurrent);
    } catch(e) {
      /* keep the save result if the follow-up read fails */
    }
    DATA.eventDirty = false;
    await muatEventList();
    const scroll = window.scrollY;
    renderEventDetail();
    window.scrollTo(0, scroll);
    if(!silent) toast('Event disimpan');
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
  if(DATA.eventDirty && !confirm('Batalkan semua perubahan yang belum disimpan?')) return;
  try { await reloadCurrentEvent(true); toast('Perubahan dibatalkan'); }
  catch(e) { gagal(e); }
}
async function generateEventStages(force){
  const event = DATA.eventCurrent;
  if(!event || event.published_at) return;
  if(DATA.eventBusy) return;
  if(DATA.eventDirty){
    const saved = await saveEventDraft(true);
    if(!saved) return;
  }
  const apply = data => {
    DATA.eventCurrent = data.event;
    DATA.eventResults = [];
    DATA.eventStandings = [];
    DATA.eventDirty = false;
    DATA.eventTab = 'stages';
  };
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const attempt = flag => api('/api/event/generate-stage',
      {event_id:DATA.eventCurrent.id, force:!!flag});
    let data;
    try {
      data = await attempt(force);
    } catch(e) {
      if(!force && /Babak sudah berjalan/i.test(e.message || '')){
        if(!confirm('Babak sudah berjalan. Buat ulang seluruh jadwal dan hapus hasil babak yang tersimpan?'))
          return;
        data = await attempt(true);
      } else {
        throw e;
      }
    }
    apply(data);
    await muatEventList();
    renderEventDetail();
    toast('Jadwal babak dibuat. Mulai dari babak pertama yang siap.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function publishCurrentEvent(){
  const event = DATA.eventCurrent;
  if(!event || event.published_at) return;
  if(DATA.eventBusy) return;
  if(DATA.eventDirty){ toast('Simpan perubahan Event dulu sebelum publikasi'); return; }
  if(DATA.activeEvent){ toast('Selesaikan babak Event yang aktif dulu'); return; }
  const savedStages = (event.stages || []).filter(stage =>
    ['saved','locked','published'].includes(stage.status));
  if(!savedStages.length){ toast('Simpan minimal satu hasil babak sebelum publikasi'); return; }
  const running = (event.stages || []).some(stage => ['live','review'].includes(stage.status));
  if(running){ toast('Selesaikan race yang sedang berjalan dulu'); return; }
  if(!confirm('Publikasikan ' + (event.name || 'Event')
      + '? Klasemen, hasil babak, dan best lap valid akan tampil di website. Event terkunci setelah publikasi.')) return;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/publish', {event_id:event.id});
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || DATA.eventResults;
    DATA.eventStandings = data.standings || [];
    DATA.eventDirty = false;
    await muatEventList();
    renderEventDetail();
    toast('Event dipublikasikan. Hasil siap disinkronkan ke website.');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function deleteCurrentEvent(){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(!confirm('Hapus Event ' + (event.name || '') + ' beserta hasil babaknya? Tindakan ini tidak bisa dibatalkan.')) return;
  try {
    await api('/api/event/delete', {event_id:event.id});
    closeEventDetail(true);
    await muatEventList();
    toast('Event dihapus');
  } catch(e) {
    gagal(e);
  }
}
async function startEventStage(stageId){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventDirty){ toast('Simpan setup Event dulu sebelum memulai babak'); return; }
  if(DATA.eventBusy) return;
  if(DATA.activeEvent){
    const practice = DATA.activeEvent.mode === 'practice';
    toast(practice
      ? 'Latihan masih berjalan. Stop latihan dulu sebelum memulai race.'
      : 'Masih ada babak Event yang aktif');
    return;
  }
  if(sesi && sesi.status !== 'idle'){ toast('Selesaikan race Quick Race yang berjalan dulu'); return; }
  const stage = (event.stages || []).find(item => String(item.id) === String(stageId));
  if(!stage) return;
  const phase = eventPhaseById(event, stage.phase_id);
  const problem = eventStageGroupProblem(event, stage, phase);
  if(problem){ toast(problem); return; }
  const missing = eventPracticeMissing(event, stage);
  if(missing.length && !confirm('Latihan selesai, tetapi ' + missing.length
      + ' peserta belum terdeteksi: ' + missing.map(entryId => eventEntryName(event, entryId)).join(', ')
      + '. Race tetap boleh dimulai. Lanjut mulai race?')) return;
  if(!missing.length && ['planned','ready'].includes(String(stage.status))
      && eventPracticeMinutes(event, stage) > 0
      && !confirm('Latihan ' + eventPracticeMinutes(event, stage)
        + ' menit belum dijalankan untuk babak ini. Mulai race tanpa latihan?')) return;
  if(!confirm('Mulai ' + (stage.name || 'babak') + '? Timer memakai ' + (eventPhaseTargetText(phase))
      + '. Hasil hanya masuk Event, bukan History Quick Race.')) return;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/start', {event_id:event.id, stage_id:stageId});
    DATA.eventCurrent = data.event;
    DATA.eventDirty = false;
    DATA.activeEvent = {
      event_id:event.id, stage_id:stageId, event_name:event.name || 'Event',
      stage_name:stage.name || 'Babak',
      class_name:eventClassLabel(event, stage.class_id),
      kind:stage.kind || '', group:stage.group || ''
    };
    DATA.eventPracticeNotice = null;
    DATA.eventPracticeState = null;
    DATA.eventTimingStage = stageId;
    await muatUlangData();
    DATA.eventTimingStage = stageId;
    renderAll();
    renderRaceStatus();
    renderEventLiveBar();
    renderEventDetail();
    toast('Babak ' + (stage.name || '') + ' dimulai · panel Timing ada di tab Babak');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
    renderEventLiveBar();
  }
}
async function startEventPractice(stageId){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventDirty){ toast('Simpan setup Event dulu sebelum memulai latihan'); return; }
  if(DATA.eventBusy) return;
  if(DATA.activeEvent){ toast('Masih ada babak Event yang aktif'); return; }
  if(sesi && sesi.status !== 'idle'){ toast('Selesaikan race Quick Race yang berjalan dulu'); return; }
  const stage = (event.stages || []).find(item => String(item.id) === String(stageId));
  if(!stage) return;
  const minutes = eventPracticeMinutes(event, stage);
  if(minutes <= 0){ toast('Latihan fase ini dimatikan (0 menit)'); return; }
  if(!confirm('Mulai latihan ' + minutes + ' menit untuk ' + (stage.name || 'babak')
      + '? Latihan tidak masuk hasil Event dan tidak otomatis memulai race.')) return;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/practice/start',
      {event_id:event.id, stage_id:stageId});
    DATA.eventCurrent = data.event;
    DATA.activeEvent = data.active_event || null;
    DATA.eventPracticeState = data.active_event
      ? {active:true, remaining_s:Math.max(0, Math.round(
          (Number(data.active_event.ends_at) || 0) - Date.now() / 1000)),
         detected_entry_ids:[], race:data.race}
      : null;
    DATA.eventPracticeWasActive = true;
    DATA.eventPracticeNotice = {
      stage_id:stageId,
      text:'Latihan berjalan ' + minutes + ' menit. Lap latihan tidak masuk hasil Event.'
    };
    DATA.eventTimingStage = stageId;
    await muatUlangData();
    DATA.eventTimingStage = stageId;
    DATA.eventPracticeNotice = {
      stage_id:stageId,
      text:'Latihan berjalan ' + minutes + ' menit. Lap latihan tidak masuk hasil Event.'
    };
    renderAll();
    renderRaceStatus();
    renderEventLiveBar();
    renderEventDetail();
    toast('Latihan ' + minutes + ' menit dimulai');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
    renderEventLiveBar();
  }
}
async function stopEventPractice(){
  const active = DATA.activeEvent;
  if(!active || active.mode !== 'practice') return;
  if(DATA.eventBusy) return;
  if(!confirm('Stop latihan ' + (active.stage_name || 'babak')
      + '? Race tidak otomatis dimulai. Peserta yang terdeteksi tetap tercatat.')) return;
  DATA.eventBusy = true;
  DATA.eventPracticeStopping = true;
  updateEventHeader();
  try {
    const data = await api('/api/event/practice/stop',
      {event_id:active.event_id, stage_id:active.stage_id});
    DATA.activeEvent = null;
    DATA.eventPracticeEnd = null;
    DATA.eventPracticeState = null;
    DATA.eventPracticeWasActive = false;
    DATA.eventPracticeNotice = {
      stage_id:active.stage_id,
      text:'Latihan dihentikan. Periksa deteksi lalu mulai race.'
    };
    const state = await api('/api/race/state');
    sesi = state.race;
    pulihkanPeserta();
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(active.event_id)){
      DATA.eventCurrent = data.event;
      DATA.eventResults = data.results || [];
      DATA.eventStandings = data.standings || [];
      DATA.eventQualifying = data.qualifying || [];
      DATA.eventDirty = false;
      DATA.eventTimingStage = active.stage_id;
    }
    renderAll();
    renderRaceStatus();
    renderEventLiveBar();
    if(DATA.eventCurrent && !$('eventDetailPane').hidden) renderEventDetail();
    await muatEventList();
    toast('Latihan dihentikan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    setTimeout(() => { DATA.eventPracticeStopping = false; }, 1500);
    updateEventHeader();
    renderEventLiveBar();
  }
}
async function stopEventStageTiming(stageId){
  const active = DATA.activeEvent;
  if(!active || active.mode === 'practice') return;
  if(DATA.eventBusy) return;
  if(String(active.stage_id) !== String(stageId)) return;
  if(!confirm('Stop timing ' + (active.stage_name || 'babak')
      + '? Hasil belum masuk Event sampai tombol Simpan hasil ditekan.')) return;
  DATA.eventBusy = true;
  updateEventHeader();
  renderEventLiveBar();
  try {
    await api('/api/event/stop', {event_id:active.event_id, stage_id:active.stage_id});
    const state = await api('/api/race/state');
    sesi = state.race;
    DATA.activeEvent = state.active_event || null;
    pulihkanPeserta();
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(active.event_id))
      await reloadCurrentEvent(true);
    DATA.eventTimingStage = stageId;
    renderAll();
    renderRaceStatus();
    renderEventLiveBar();
    toast('Timing dihentikan · pilih Simpan hasil di panel Timing');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
    renderEventLiveBar();
  }
}
async function saveEventStageResult(stageId){
  const active = DATA.activeEvent;
  if(!active || String(active.stage_id) !== String(stageId)){
    toast('Tidak ada sesi timing aktif untuk babak ini. Simpan dilakukan dari panel Timing setelah race.');
    return;
  }
  DATA.eventTimingStage = stageId;
  await saveActiveEventResult();
}
async function seedEventStage(stageId){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventDirty){ toast('Simpan setup Event dulu'); return; }
  if(DATA.eventBusy) return;
  DATA.eventBusy = true;
  try {
    const data = await api('/api/event/seed-stage', {event_id:event.id, stage_id:stageId});
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || [];
    DATA.eventStandings = data.standings || [];
    DATA.eventDirty = false;
    renderEventDetail();
    toast('Peserta babak disiapkan dari fase sebelumnya');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
function openEventStageEditor(stageId){
  const event = DATA.eventCurrent;
  const stage = (event?.stages || []).find(item => String(item.id) === String(stageId));
  if(!stage) return;
  DATA.eventStageEdit = stage.id;
  DATA.eventStageDraft = (stage.entry_ids || []).map(String);
  renderEventStages();
}
function closeEventStageEditor(){
  DATA.eventStageEdit = null;
  DATA.eventStageDraft = [];
  renderEventStages();
}
function addEventStageDraftEntry(entryId){
  const value = String(entryId);
  if(!DATA.eventStageDraft.some(item => String(item) === value))
    DATA.eventStageDraft.push(value);
  renderEventStages();
}
function removeEventStageDraftEntry(entryId){
  DATA.eventStageDraft = DATA.eventStageDraft.filter(item =>
    String(item) !== String(entryId));
  renderEventStages();
}
function moveEventStageDraftEntry(entryId, delta){
  const index = DATA.eventStageDraft.findIndex(item =>
    String(item) === String(entryId));
  const target = index + Number(delta);
  if(index < 0 || target < 0 || target >= DATA.eventStageDraft.length) return;
  const value = DATA.eventStageDraft[index];
  DATA.eventStageDraft[index] = DATA.eventStageDraft[target];
  DATA.eventStageDraft[target] = value;
  renderEventStages();
}
async function saveEventStageEntries(){
  const event = DATA.eventCurrent;
  if(!event || !DATA.eventStageEdit || DATA.eventBusy) return;
  DATA.eventBusy = true;
  updateEventHeader();
  try {
    const attempt = override => api('/api/event/stage-entries', {
      event_id:event.id, stage_id:DATA.eventStageEdit,
      entry_ids:DATA.eventStageDraft.slice(), override:!!override
    });
    let data;
    try {
      data = await attempt(false);
    } catch(e) {
      const message = String(e.message || '');
      if(/Override peserta Final/i.test(message)){
        if(!confirm('Override peserta Final? Peserta Final dihasilkan dari kualifikasi. '
            + 'Perubahan hanya boleh sebelum Final dimulai dan tidak dapat diubah setelah race berjalan.'))
          return;
        data = await attempt(true);
      } else if(/dihasilkan dari babak sebelumnya|Putaran lanjutan/i.test(message)){
        if(!confirm('Peserta babak ini dihasilkan otomatis dari hasil sebelumnya. '
            + 'Override akan mengganti daftar peserta babak. Lanjutkan?'))
          return;
        data = await attempt(true);
      } else {
        throw e;
      }
    }
    DATA.eventCurrent = data.event;
    DATA.eventResults = data.results || [];
    DATA.eventStandings = data.standings || [];
    DATA.eventQualifying = data.qualifying || [];
    DATA.eventStageEdit = null;
    DATA.eventStageDraft = [];
    await muatEventList();
    renderEventDetail();
    toast('Peserta babak disimpan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
function confirmEventForceReset(stage){
  return prompt('RESET PAKSA ' + (stage?.name || 'babak') + '\n\n'
    + 'Semua hasil babak ini dan babak setelahnya di kelas yang sama akan dihapus. '
    + 'Peserta babak lanjutan yang dihasilkan otomatis juga dikosongkan. '
    + 'Final yang sudah dimulai tidak dapat direset dari babak sebelumnya.\n\n'
    + 'Ketik RESET untuk melanjutkan:', '') === 'RESET';
}
async function resetEventStage(stageId, force){
  const event = DATA.eventCurrent;
  if(!event) return;
  if(DATA.eventDirty){ toast('Simpan setup Event dulu'); return; }
  if(DATA.eventBusy) return;
  const stage = (event.stages || []).find(item => String(item.id) === String(stageId));
  if(!stage) return;
  if(force){
    if(!confirmEventForceReset(stage)){ toast('Reset paksa dibatalkan'); return; }
  } else if(!confirm('Reset hasil ' + (stage.name || 'babak')
      + '? Babak kembali siap dijalankan dan hasil tersimpan dihapus.')) return;
  DATA.eventBusy = true;
  try {
    try {
      await api('/api/event/reset', {event_id:event.id, stage_id:stageId, force:!!force});
    } catch(e) {
      if(!force && /terkunci|putaran berikutnya|Buka kunci/i.test(e.message || '')){
        if(!confirmEventForceReset(stage)){
          toast('Reset dibatalkan');
          return;
        }
        await api('/api/event/reset', {event_id:event.id, stage_id:stageId, force:true});
        toast('Reset paksa selesai · hasil setelahnya ikut dihapus');
      } else {
        throw e;
      }
    }
    DATA.eventTimingStage = stageId;
    await reloadCurrentEvent(true);
    await muatEventList();
    if(!force) toast('Babak ' + (stage.name || '') + ' direset');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
  }
}
async function cancelStageById(eventId, stageId, promptText){
  if(DATA.eventBusy) return;
  if(!confirm(promptText || 'Batalkan babak ini? Semua lap sesi timing akan dihapus.')) return;
  DATA.eventBusy = true;
  updateEventHeader();
  renderEventLiveBar();
  try {
    const data = await api('/api/event/cancel', {event_id:eventId, stage_id:stageId});
    const state = await api('/api/race/state');
    sesi = state.race;
    DATA.activeEvent = state.active_event || null;
    pulihkanPeserta();
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(eventId)){
      DATA.eventCurrent = data.event;
      DATA.eventResults = data.results || [];
      DATA.eventStandings = data.standings || [];
      DATA.eventDirty = false;
    }
    renderAll();
    renderRaceStatus();
    if(DATA.eventCurrent && !$('eventDetailPane').hidden) renderEventDetail();
    await muatEventList();
    toast('Babak dibatalkan');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    updateEventHeader();
    renderEventLiveBar();
  }
}
function cancelActiveEvent(){
  const active = DATA.activeEvent;
  if(!active) return;
  cancelStageById(active.event_id, active.stage_id,
    'Batalkan ' + (active.stage_name || 'babak') + '? Semua lap sesi timing akan dihapus dan babak kembali siap.');
}
async function saveActiveEventResult(){
  const active = DATA.activeEvent;
  if(!active) return;
  if(active.mode === 'practice'){
    toast('Latihan tidak disimpan sebagai hasil Event. Stop latihan lalu mulai race.');
    return;
  }
  if(DATA.eventBusy) return;
  if(!sesi || sesi.status === 'idle'){
    toast('Tidak ada sesi timing untuk disimpan');
    return;
  }
  if(sesi.status === 'countdown'){
    toast('Tunggu countdown selesai atau batalkan babak');
    return;
  }
  if(sesi.status !== 'done'
      && !confirm('Simpan hasil ' + (active.stage_name || 'babak')
        + '? Timing akan dihentikan dan hasil masuk ke Event, bukan History Quick Race.')) return;
  const laps = (sesi.klasemen || []).reduce((total, item) => total + (Number(item.n_lap) || 0), 0);
  if(!laps && !confirm('Belum ada lap tercatat. Simpan semua peserta sebagai DNS/DNF?')) return;
  DATA.eventBusy = true;
  renderEventLiveBar();
  try {
    const data = await api('/api/event/result',
      {event_id:active.event_id, stage_id:active.stage_id});
    DATA.activeEvent = null;
    DATA.eventPracticeNotice = null;
    DATA.eventTimingStage = active.stage_id;
    const state = await api('/api/race/state');
    sesi = state.race;
    pulihkanPeserta();
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(active.event_id)){
      DATA.eventCurrent = data.event;
      DATA.eventResults = data.results || [];
      DATA.eventStandings = data.standings || [];
      DATA.eventQualifying = data.qualifying || [];
    }
    renderAll();
    renderRaceStatus();
    await muatEventList();
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(active.event_id)){
      await reloadCurrentEvent(true);
    }
    toast('Hasil ' + (active.stage_name || 'babak') + ' disimpan ke Event');
  } catch(e) {
    gagal(e);
  } finally {
    DATA.eventBusy = false;
    renderEventLiveBar();
  }
}
function renderEventLiveBar(){
  const bar = $('eventLiveBar');
  if(!bar) return;
  const active = DATA.activeEvent;
  if(!active){ bar.hidden = true; return; }
  bar.hidden = false;
  const practice = active.mode === 'practice';
  const status = sesi?.status || 'idle';
  const ended = !practice && (status === 'done' || status === 'idle');
  bar.classList.toggle('ended', ended);
  bar.classList.toggle('practice', practice);
  const flag = bar.querySelector('.event-live-flag');
  if(flag) flag.textContent = practice ? 'LATIHAN' : 'EVENT';
  $('eventLiveName').textContent = active.event_name || 'Event';
  let detail = [active.stage_name, active.class_name ? 'Kelas ' + active.class_name : '']
    .filter(Boolean).join(' · ');
  if(practice){
    const race = DATA.eventPracticeState?.race || sesi;
    const target = race?.cfg?.target === 'time' ? Number(race.cfg.value) * 1000 : 0;
    const remaining = Math.max(0, target - (Number(race?.elapsed_ms) || 0));
    detail += ' · latihan · sisa ' + fmtClock(remaining);
  } else {
    detail += status === 'done' ? ' · timing selesai'
      : status === 'countdown' ? ' · countdown'
      : status === 'paused' ? ' · timing dijeda'
      : status === 'live' ? ' · berjalan'
      : ' · tidak ada sesi timing';
  }
  $('eventLiveStage').textContent = detail;
  const save = $('eventLiveSave');
  save.hidden = practice;
  save.disabled = DATA.eventBusy || practice || !sesi || status === 'idle' || status === 'countdown';
  save.title = status === 'countdown' ? 'Tunggu countdown selesai' : 'Simpan hasil babak ke Event';
  const cancel = $('eventLiveCancel');
  cancel.textContent = practice ? 'Stop latihan' : 'Batalkan babak';
  cancel.disabled = DATA.eventBusy;
  $('eventLiveOpen').disabled = false;
}
$('eventLiveSave').onclick = () => {
  if(DATA.activeEvent?.mode === 'practice') return;
  saveActiveEventResult();
};
$('eventLiveCancel').onclick = () => {
  if(DATA.activeEvent?.mode === 'practice') stopEventPractice();
  else cancelActiveEvent();
};
$('eventLiveOpen').onclick = async () => {
  const active = DATA.activeEvent;
  show('event');
  if(!active) return;
  try {
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(active.event_id)){
      await reloadCurrentEvent(true);
    } else {
      await openEvent(active.event_id);
    }
    if(active.stage_id) DATA.eventTimingStage = active.stage_id;
    if(DATA.eventTab === 'stages') renderEventStages();
  } catch(e) { gagal(e); }
};
let eventPracticePollAt = 0;
let eventPracticePollBusy = false;
let eventTimingRenderAt = 0;
async function refreshEventTiming(){
  const active = DATA.activeEvent;
  if(!active) return;
  if(active.mode === 'practice'){
    const now = Date.now();
    if(!eventPracticePollBusy && now - eventPracticePollAt >= 500){
      eventPracticePollAt = now;
      eventPracticePollBusy = true;
      try{
        const state = await api('/api/event/practice/state');
        DATA.eventPracticeState = state.active ? state : null;
      }catch(e){
        /* Keep the last practice snapshot; the next tick retries. */
      }finally{
        eventPracticePollBusy = false;
      }
    }
  } else if(DATA.eventPracticeState){
    DATA.eventPracticeState = null;
  }
  renderEventLiveBar();
  const now = Date.now();
  if(DATA.eventCurrent && !$('eventDetailPane').hidden
      && DATA.eventTab === 'stages' && DATA.eventTimingStage
      && now - eventTimingRenderAt >= 900){
    eventTimingRenderAt = now;
    renderEventStages();
  }
}
async function handleEventPracticeAutoEnd(){
  const ended = DATA.eventPracticeEnd;
  if(!ended) return;
  DATA.eventPracticeEnd = null;
  if(DATA.eventPracticeStopping) return;
  DATA.eventPracticeState = null;
  DATA.eventPracticeWasActive = false;
  DATA.eventPracticeNotice = {
    stage_id: ended.stage_id || '',
    text: 'Waktu latihan habis'
  };
  if(ended.stage_id) DATA.eventTimingStage = ended.stage_id;
  try{
    if(DATA.eventCurrent && String(DATA.eventCurrent.id) === String(ended.event_id)){
      await reloadCurrentEvent(true);
      if(ended.stage_id) DATA.eventTimingStage = ended.stage_id;
      if(DATA.eventTab === 'stages') renderEventStages();
    }
    await muatEventList();
  }catch(e){
    /* Keep the current Event view; the next refresh retries. */
  }
  renderEventLiveBar();
  toast('Waktu latihan habis · periksa deteksi lalu mulai race');
}
function handleEventEdit(e){
  const field = e.target;
  if(field.id === 'eventDriverMember'){ refreshEventDriverCars(); return; }
  if(field.id === 'eventDriverCar'){ updateEventDriverClass(); return; }
  if(field.matches('[data-evt], [data-event-track], [data-event-phase-target], [data-event-phase-value], [data-event-duration]')){
    applyEventField(field);
  }
}
function handleEventClick(e){
  const event = DATA.eventCurrent;
  if(!event) return;
  let button = e.target.closest('[data-event-save]');
  if(button){ saveEventDraft(false); return; }
  button = e.target.closest('[data-event-revert]');
  if(button){ revertEventDraft(); return; }
  button = e.target.closest('[data-class-catalog-toggle]');
  if(button){ toggleClassCatalog(); return; }
  button = e.target.closest('[data-class-save]');
  if(button){ saveClassCatalog(); return; }
  button = e.target.closest('[data-class-cancel]');
  if(button){ cancelClassCatalogEdit(); return; }
  button = e.target.closest('[data-class-edit]');
  if(button){ editClassCatalog(button.dataset.classEdit); return; }
  button = e.target.closest('[data-class-delete]');
  if(button){ deleteClassCatalog(button.dataset.classDelete); return; }
  button = e.target.closest('[data-event-class-add]');
  if(button){ addEventClassFromCatalog(); return; }
  button = e.target.closest('[data-event-class-remove]');
  if(button){ removeEventClass(button.dataset.eventClassRemove); return; }
  button = e.target.closest('[data-event-driver-add]');
  if(button){ addEventEntryFromGarage(); return; }
  button = e.target.closest('[data-event-registration]');
  if(button){ eventRegistrationAction(button.dataset.eventRegistration); return; }
  button = e.target.closest('[data-entry-action]');
  if(button){ eventEntryStatusAction(button.dataset.entryId, button.dataset.entryAction); return; }
  button = e.target.closest('[data-entry-delete]');
  if(button){ deleteEventEntry(button.dataset.entryDelete); return; }
  button = e.target.closest('[data-event-checkin-arm]');
  if(button){ armEventCheckin(); return; }
  button = e.target.closest('[data-event-checkin-stop]');
  if(button){ stopEventCheckin(); return; }
  button = e.target.closest('[data-event-checkin-refresh]');
  if(button){ refreshEventCheckin(); return; }
  button = e.target.closest('[data-event-phase-add]');
  if(button){ addEventPhase(button.dataset.eventPhaseAdd); return; }
  button = e.target.closest('[data-event-phase-remove]');
  if(button){ removeEventPhase(Number(button.dataset.eventPhaseRemove)); return; }
  button = e.target.closest('[data-event-template]');
  if(button){ applyEventTemplate(button.dataset.eventTemplate); return; }
  button = e.target.closest('[data-event-generate]');
  if(button){ generateEventStages(false); return; }
  button = e.target.closest('[data-stage-filter]');
  if(button){
    DATA.eventStageFilter = button.dataset.stageFilter || 'all';
    renderEventStages();
    return;
  }
  button = e.target.closest('[data-event-class]');
  if(button){ DATA.eventClassFilter = button.dataset.eventClass; renderEventStandings(); return; }
  button = e.target.closest('[data-stage-timing]');
  if(button){ DATA.eventTimingStage = button.dataset.stageTiming; renderEventStages(); return; }
  button = e.target.closest('[data-stage-timing-close]');
  if(button){ DATA.eventTimingStage = null; renderEventStages(); return; }
  button = e.target.closest('[data-stage-practice-start]');
  if(button){ startEventPractice(button.dataset.stagePracticeStart); return; }
  button = e.target.closest('[data-stage-practice-stop]');
  if(button){ stopEventPractice(); return; }
  button = e.target.closest('[data-stage-race-start]');
  if(button){ startEventStage(button.dataset.stageRaceStart); return; }
  button = e.target.closest('[data-stage-race-stop]');
  if(button){ stopEventStageTiming(button.dataset.stageRaceStop); return; }
  button = e.target.closest('[data-stage-save]');
  if(button){ saveEventStageResult(button.dataset.stageSave); return; }
  button = e.target.closest('[data-stage-open]');
  if(button){ show('quickrace'); return; }
  button = e.target.closest('[data-stage-edit]');
  if(button){ openEventStageEditor(button.dataset.stageEdit); return; }
  button = e.target.closest('[data-stage-entry-add]');
  if(button){ addEventStageDraftEntry(button.dataset.stageEntryAdd); return; }
  button = e.target.closest('[data-stage-entry-remove]');
  if(button){ removeEventStageDraftEntry(button.dataset.stageEntryRemove); return; }
  button = e.target.closest('[data-stage-entry-up]');
  if(button){ moveEventStageDraftEntry(button.dataset.stageEntryUp, -1); return; }
  button = e.target.closest('[data-stage-entry-down]');
  if(button){ moveEventStageDraftEntry(button.dataset.stageEntryDown, 1); return; }
  button = e.target.closest('[data-stage-entry-save]');
  if(button){ saveEventStageEntries(); return; }
  button = e.target.closest('[data-stage-entry-cancel]');
  if(button){ closeEventStageEditor(); return; }
  button = e.target.closest('[data-stage-start]');
  if(button){ startEventStage(button.dataset.stageStart); return; }
  button = e.target.closest('[data-stage-seed]');
  if(button){ seedEventStage(button.dataset.stageSeed); return; }
  button = e.target.closest('[data-stage-reset]');
  if(button){ resetEventStage(button.dataset.stageReset, false); return; }
  button = e.target.closest('[data-stage-force]');
  if(button){ resetEventStage(button.dataset.stageForce, true); return; }
  button = e.target.closest('[data-stage-cancel]');
  if(button){
    const stage = (event.stages || []).find(item => String(item.id) === String(button.dataset.stageCancel));
    cancelStageById(event.id, button.dataset.stageCancel,
      'Batalkan ' + (stage?.name || 'babak') + '? Semua lap sesi timing akan dihapus.');
    return;
  }
}
function handleEventKeydown(e){
  if(e.key !== 'Enter') return;
  if(e.target.id === 'classCatalogName'){ e.preventDefault(); saveClassCatalog(); return; }
  if(['eventDriverMember','eventDriverCar'].includes(e.target.id)){
    e.preventDefault();
    addEventEntryFromGarage();
  }
}
$('eventDetailPane').addEventListener('input', handleEventEdit);
$('eventDetailPane').addEventListener('change', handleEventEdit);
$('eventDetailPane').addEventListener('click', handleEventClick);
$('eventDetailPane').addEventListener('keydown', handleEventKeydown);

(async function init(){
  try{
    await muatAwal();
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
