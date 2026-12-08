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
const DATA = { club:null, ringkasan:{}, track:[], member:[], preset:[] };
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
  DATA.preset = b.presets || [];
  sesi = b.race;
  state.trackId = sesi.track_id || (DATA.track[0] && DATA.track[0].id) || null;
  const c = sesi.cfg || {};
  const cocok = DATA.preset.find(p => p.id === c.preset_id)
    || DATA.preset.find(p => p.name === c.nama);
  state.presetId = cocok ? cocok.id : ((DATA.preset[0] && DATA.preset[0].id) || null);
  pulihkanPeserta();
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
  const r = await api('/api/race/state');
  sesi = r.race;
  if(window.YurLapsEvents) window.YurLapsEvents.race(sesi);
  return sesi;
}

/* ============================================================================
   NAVIGASI
   ========================================================================== */
const VIEWS = ['practice','quickrace','history','member','guest','track','decoder','sound'];
function show(v){
  VIEWS.forEach(k => { const s = $('view-' + k); if(s) s.style.display = (k === v) ? '' : 'none'; });
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('on', b.dataset.view === v));
  window.scrollTo(0,0);
  if(v === 'history') renderHistory();
  if(v === 'practice'){renderPractice();refreshPractice();}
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
    await segarkanSesi();renderChips();renderWarnings();renderBoard();renderDetail();renderLog();renderTombol();renderRaceStatus();
    if(!$('modalLap').hidden)renderLapModal();
    if(before!=='done'&&sesi.status==='done')selesaiTampil();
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
  $('btnStart').disabled=locked||!state.presetId||!trackAktif();
  $('btnStart').style.display=st==='idle'?'':'none';
  $('btnStart').innerHTML=SVG_PLAY+' Start';
  $('btnResume').style.display=paused&&sesi.start_decoder_ts!=null?'':'none';
  $('btnResume').disabled=false;
  $('btnReset').style.display=sesi?.can_reset?'':'none';
  $('btnFinish').style.display=['live','countdown','paused'].includes(st)?'':'none';
  $('btnFinish').disabled=!['live','countdown','paused'].includes(st);
  $('btnReview').style.display=unresolved?'':'none';
  ['btnPeserta','selTrack','selPreset','gearBtnTop','accountClub','btnTrackAdd'].forEach(id=>$(id).disabled=locked);
  $('menuLogout').disabled=locked;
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
function renderTrackPage(){
  const wrap = $('trackWrap');
  wrap.innerHTML = DATA.track.map(t => `
    <div class="trackrow${t.active?' active':''}" data-id="${t.id}">
      <span class="ico"><svg viewBox="0 0 24 24"><path d="M5 5c-4 0-4 14 0 14h4c4 0 2-6 6-6h3c5 0 5-8 0-8z"/></svg></span>
      <span class="who"><b>${esc(t.name)} ${t.active?'<span class="badge-sync ya">Aktif</span>':''} ${t.synced
        ? '<span class="badge-sync ya">tersinkron</span>'
        : '<span class="badge-sync belum">belum sinkron</span>'}</b>
        <span>${esc(t.addr || '—')}${t.loop_width_m ? ' · lebar loop ' + t.loop_width_m + ' m' : ' · lebar loop belum diisi'} · min lap ${Number(t.min_lap_ms||1500)/1000} detik</span></span>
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
  const body = { name, addr: $('trkAddr').value.trim(),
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
  const b = await api('/api/club/bootstrap');
  DATA.club = b.club || {};
  DATA.ringkasan = b.ringkasan || {};
  DATA.track = b.tracks || [];
  DATA.member = b.members || [];
  DATA.preset = b.presets || [];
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

(async function init(){
  try{
    await muatAwal();
    await renderHistory();
    show('practice');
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
