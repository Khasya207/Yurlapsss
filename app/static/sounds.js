/* Passing beeps are immediate. Supertonic TTS uses a separate FIFO queue.
   Announcements use the configured TTS language (Indonesian id-ID or
   English en-US). Browser speech in the same locale is a last-resort
   fallback when the local Supertonic runtime fails. */
(function(){
'use strict';
const $=id=>document.getElementById(id);
const API_BASE=(window.__YURLAPS_CFG__&&window.__YURLAPS_CFG__.base)||'';
const TTS_LANGUAGE='id-ID';
const SUPPORTED_LANGUAGES=['id-ID','en-US'];
const DEFAULT_VOICE='M1';
const FALLBACK_VOICES=[
  {id:'F1',name:'Wanita 1',gender:'female',default:false},
  {id:'F2',name:'Wanita 2',gender:'female',default:false},
  {id:'F3',name:'Wanita 3',gender:'female',default:false},
  {id:'F4',name:'Wanita 4',gender:'female',default:false},
  {id:'F5',name:'Wanita 5',gender:'female',default:false},
  {id:'M1',name:'Pria 1',gender:'male',default:true},
  {id:'M2',name:'Pria 2',gender:'male',default:false},
  {id:'M3',name:'Pria 3',gender:'male',default:false},
  {id:'M4',name:'Pria 4',gender:'male',default:false},
  {id:'M5',name:'Pria 5',gender:'male',default:false}
];
const queue=[];
const MAX_QUEUE=60;
const SUPERTONIC_FETCH_TIMEOUT_MS=12000;
const SUPERTONIC_AUDIO_TIMEOUT_MS=30000;
const TTS_CACHE_LIMIT=120;
const COUNTDOWN_TONE_GAP_MS=140;
const COUNTDOWN_PREWARM_VALUES=[5,4,3,2,1,6,7,8,9,10,11,12,13,14,15];
const ttsCache=new Map();
const decodedTts=new Map();
const decodePending=new Map();
const inflightFetches=new Map();
let speaking=false,audio=null,hornAudio=null,sessionId=null,lastEvent=0,lastRaceStatus=null,pendingBest=null,pollBusy=false,pollQueued=false,raceCfg={},raceActive=false,racePractice=false;
let speechToken=0,speechLimit=0,speechStartedAt=0,speechFinish=null,speechGuard=null,speechEndTimer=null;
let currentJob=null,activeAudioUrl=null,activeAudio=null;
let ttsGeneration=0;
let prewarmToken=0;
let countdownToken=0,countdownActive=false,countdownHold=false,countdownUsingSpeech=false,countdownTimer=null,countdownSource=null,countdownAudio=null,countdownAudioUrl=null,countdownSpeechSession=null;
let raceUiHandler=null;
let decoderNoiseHandler=null;
const bufferedRaceEvents=[];
let supertonicStatus=null;
let settings={sound_passing:true,sound_ignore:true,sound_countdown:true,announce_driver:false,announce_practice_lap:true,
  announce_position_mode:'off',announce_lap:false,announce_best_lap_mode:'off',announce_best_lap_every:3,
  announce_last_lap:false,announce_finish:true,announce_time_up:true,announce_remaining_scope:'off',
  tts_rate:1,tts_voice:DEFAULT_VOICE,tts_language:TTS_LANGUAGE,beep_volume:.6,beep_duration_ms:80,
  horn_enabled:true,horn_file:'builtin'};

function api(path,body){
  const ui=window.YurLapsUI;
  if(ui&&typeof ui.api==='function')return ui.api(path,body);
  return Promise.reject(new Error('Layanan lokal tidak tersedia'));
}
function whenAuth(){
  const auth=window.YurLapsAuth;
  if(auth&&auth.ready&&typeof auth.ready.then==='function'){
    return Promise.resolve(auth.ready).catch(()=>{});
  }
  return null;
}
function ttsUrl(path){
  return API_BASE+path;
}
function canonicalTtsLanguage(value){
  const text=String(value||'').trim().toLowerCase().replace(/_/g,'-');
  if(text==='en'||text==='en-us')return 'en-US';
  if(text==='id'||text==='id-id')return 'id-ID';
  return TTS_LANGUAGE;
}
function currentTtsLanguage(){
  return canonicalTtsLanguage(settings.tts_language);
}
function clampRate(value){
  const rate=Number(value);
  if(!Number.isFinite(rate))return 1;
  // Supertonic pronunciation becomes unclear above normal speed.
  return Math.max(.7,Math.min(1,rate));
}
function setText(id,text){
  const el=$(id);if(el)el.textContent=text;
}

/* ---------- audio primitives ------------------------------------------ */
function audioContext(){
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return null;
  audio=audio||new AC();
  if(audio.state==='suspended')audio.resume().catch(()=>{});
  return audio;
}
function tone(frequency,duration,type,volume){
  try{
    const ctx=audioContext();if(!ctx)return;
    const oscillator=ctx.createOscillator(),gain=ctx.createGain();
    oscillator.type=type;oscillator.frequency.value=frequency;
    const level=Math.max(.01,Math.min(1,volume)),now=ctx.currentTime;
    gain.gain.setValueAtTime(level,now);
    gain.gain.exponentialRampToValueAtTime(.001,now+duration);
    oscillator.connect(gain);gain.connect(ctx.destination);
    oscillator.start(now);oscillator.stop(now+duration);
    oscillator.onended=()=>{oscillator.disconnect();gain.disconnect();};
  }catch(_){/* Audio failure must not stop timing. */}
}
function countdownTone(value){
  const ctx=audioContext();if(!ctx)return null;
  try{
    const now=ctx.currentTime,osc=ctx.createOscillator(),gain=ctx.createGain();
    osc.type='sine';
    if(osc.frequency.setValueAtTime)osc.frequency.setValueAtTime(650+Number(value)*28,now);
    else osc.frequency.value=650+Number(value)*28;
    gain.gain.setValueAtTime(Math.max(.01,settings.beep_volume*.28),now);
    gain.gain.exponentialRampToValueAtTime(.001,now+.12);
    osc.connect(gain);gain.connect(ctx.destination);osc.start(now);osc.stop(now+.12);
    return {ctx,at:now};
  }catch(_){return null;}
}
function beep(ignore){const duration=Math.max(.02,Math.min(.3,Number(settings.beep_duration_ms||80)/1000));tone(ignore?520:1450,duration,'square',settings.beep_volume*(ignore?.45:.8));}
function horn(){
  tone(440,.45,'sawtooth',settings.beep_volume*.35);
  tone(554,.45,'sawtooth',settings.beep_volume*.25);
  tone(660,.45,'sawtooth',settings.beep_volume*.2);
}
function hornUrl(){return settings.horn_file==='custom'?'/api/sound/horn':'/static/assets/air-horn.mp3';}
function playHorn(){
  if(!settings.horn_enabled)return;
  try{
    hornAudio=hornAudio||new window.Audio();
    hornAudio.src=hornUrl();hornAudio.currentTime=0;
    hornAudio.volume=Math.max(0,Math.min(1,Number(settings.beep_volume)||.6));
    const p=hornAudio.play();
    if(p&&p.catch)p.catch(()=>{horn();});
  }catch(_){horn();}
}

/* ---------- localized announcement phrases ---------------------------- */
function ttsName(e){return String(e.tts_name||'').trim();}
function isEnglish(language){
  return canonicalTtsLanguage(language)==='en-US';
}
const EN_ONES=['zero','one','two','three','four','five','six','seven','eight','nine','ten',
  'eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen'];
const EN_TENS=['','','twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety'];
const ID_BASIC=['nol','satu','dua','tiga','empat','lima','enam','tujuh','delapan','sembilan',
  'sepuluh','sebelas'];
function spellEnglishNumber(value){
  const n=Math.trunc(Number(value));
  if(!Number.isFinite(n))return String(value);
  if(n<0)return 'minus '+spellEnglishNumber(-n);
  if(n<20)return EN_ONES[n];
  if(n<100){const tens=Math.floor(n/10),rest=n%10;return EN_TENS[tens]+(rest?' '+EN_ONES[rest]:'');}
  if(n<1000){const hundreds=Math.floor(n/100),rest=n%100;return EN_ONES[hundreds]+' hundred'+(rest?' '+spellEnglishNumber(rest):'');}
  const scales=[[1e12,'trillion'],[1e9,'billion'],[1e6,'million'],[1e3,'thousand']];
  for(const [size,name] of scales){
    if(n>=size){const q=Math.floor(n/size),rest=n%size;return spellEnglishNumber(q)+' '+name+(rest?' '+spellEnglishNumber(rest):'');}
  }
  return String(n);
}
function spellIndonesianNumber(value){
  const n=Math.trunc(Number(value));
  if(!Number.isFinite(n))return String(value);
  if(n<0)return 'minus '+spellIndonesianNumber(-n);
  if(n<12)return ID_BASIC[n];
  if(n<20)return ID_BASIC[n-10]+' belas';
  if(n<100){const tens=Math.floor(n/10),rest=n%10;return ID_BASIC[tens]+' puluh'+(rest?' '+ID_BASIC[rest]:'');}
  if(n<200)return 'seratus'+(n%100?' '+spellIndonesianNumber(n%100):'');
  if(n<1000){const hundreds=Math.floor(n/100),rest=n%100;return ID_BASIC[hundreds]+' ratus'+(rest?' '+spellIndonesianNumber(rest):'');}
  if(n<2000)return 'seribu'+(n%1000?' '+spellIndonesianNumber(n%1000):'');
  const scales=[[1e12,'triliun'],[1e9,'miliar'],[1e6,'juta'],[1e3,'ribu']];
  for(const [size,name] of scales){
    if(n>=size){const q=Math.floor(n/size),rest=n%size;return spellIndonesianNumber(q)+' '+name+(rest?' '+spellIndonesianNumber(rest):'');}
  }
  return String(n);
}
function spellNumber(value,language=currentTtsLanguage()){
  const n=Number(value);
  if(!Number.isFinite(n))return String(value);
  const english=isEnglish(language),speller=english?spellEnglishNumber:spellIndonesianNumber;
  const whole=Math.trunc(n);
  let text=speller(whole);
  const fixed=String(n);
  const dot=fixed.indexOf('.');
  if(dot>=0){
    const fraction=fixed.slice(dot+1).replace(/0+$/,'');
    if(fraction){
      const digits=[...fraction].map(ch=>speller(Number(ch))).join(' ');
      text+=(english?' point ':' koma ')+digits;
    }
  }
  return text;
}
function timeWords(lapMs,language=currentTtsLanguage()){
  const raw=Number(lapMs);
  if(!Number.isFinite(raw))return '';
  const ms=Math.max(0,Math.round(raw));
  const whole=Math.floor(ms/1000);
  const fraction=String(ms%1000).padStart(3,'0').replace(/0+$/,'');
  const english=isEnglish(language),speller=english?spellEnglishNumber:spellIndonesianNumber;
  let text=speller(whole);
  if(fraction){
    const digits=[...fraction].map(ch=>speller(Number(ch))).join(' ');
    text+=(english?' point ':' koma ')+digits;
  }
  return text;
}
function practiceLapText(name,lapMs,language=currentTtsLanguage()){
  return isEnglish(language)
    ?`${name} lap ${timeWords(lapMs,language)} seconds`
    :`${name} lap ${timeWords(lapMs,language)} detik`;
}
function bestLapText(name,lapMs,language=currentTtsLanguage()){
  return isEnglish(language)
    ?`${name} best lap ${timeWords(lapMs,language)} seconds`
    :`${name} lap terbaik ${timeWords(lapMs,language)} detik`;
}
function remainingWords(threshold,language=currentTtsLanguage()){
  const ms=Number(threshold);
  if(ms>=60000){
    const count=Math.round(ms/60000),spoken=spellNumber(count,language);
    return isEnglish(language)
      ?`${spoken} ${count===1?'minute':'minutes'} remaining`
      :`sisa waktu ${spoken} menit`;
  }
  const count=Math.round(ms/1000),spoken=spellNumber(count,language);
  return isEnglish(language)
    ?`${spoken} ${count===1?'second':'seconds'} remaining`
    :`sisa waktu ${spoken} detik`;
}
function countdownWords(value,language=currentTtsLanguage()){
  const index=Number(value);
  if(Number.isFinite(index)&&Number.isInteger(index)&&index>=0)return spellNumber(index,language);
  return String(value);
}
function positionPhrase(name,position,language=currentTtsLanguage()){
  return isEnglish(language)
    ?`${name} position ${spellNumber(position,language)}`
    :`${name} posisi ${spellNumber(position,language)}`;
}
function lastLapPhrase(name,position,language=currentTtsLanguage()){
  const where=position?(isEnglish(language)?' position ':' posisi ')+spellNumber(position,language):'';
  if(isEnglish(language))return `${name}${where} last lap`;
  return `${name}${where} lap terakhir`;
}
function finishPhrase(name,language=currentTtsLanguage()){
  return isEnglish(language)?`${name} finished`:`${name} selesai`;
}
function timeUpPhrase(name,language=currentTtsLanguage()){
  if(isEnglish(language))return name?`${name} time is up`:'Time is up';
  return name?`${name} waktu habis`:'Waktu habis';
}
function raceFinishPhrase(language=currentTtsLanguage()){
  return isEnglish(language)?'Race finished':'Balapan selesai';
}
function testPhrase(language=currentTtsLanguage()){
  return isEnglish(language)?'YurLaps sound test':'Tes suara YurLaps';
}
function practiceEndPhrase(language=currentTtsLanguage()){
  return isEnglish(language)?'Practice time is up':'Waktu latihan habis';
}

/* ---------- Supertonic audio cache and playback ----------------------- */
function makeTtsJob(text,language,voice,rate){
  return {text:String(text||''),
    language:canonicalTtsLanguage(language===undefined?settings.tts_language:language),
    voice:voice===undefined?selectedVoiceId():String(voice||''),
    rate:clampRate(rate===undefined?settings.tts_rate:rate)};
}
function invalidateTtsCache(){
  ttsGeneration++;prewarmToken++;
  ttsCache.clear();decodedTts.clear();decodePending.clear();inflightFetches.clear();
}
function ttsCacheKey(job){
  return ttsGeneration+'|'+canonicalTtsLanguage(job.language)+'|'+String(job.voice||'')+'|'+Number(job.rate).toFixed(2)+'|'+job.text;
}
function cachePut(key,blob){
  if(ttsCache.has(key))ttsCache.delete(key);
  ttsCache.set(key,blob);
  while(ttsCache.size>TTS_CACHE_LIMIT){
    const first=ttsCache.keys().next().value;
    ttsCache.delete(first);
    decodedTts.delete(first);
  }
}
function ensureDecoded(key,blob){
  if(decodedTts.has(key))return Promise.resolve(decodedTts.get(key));
  if(decodePending.has(key))return decodePending.get(key);
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC||!blob||typeof blob.arrayBuffer!=='function')return Promise.resolve(null);
  let ctx=null;
  try{ctx=audioContext();}catch(_){ctx=null;}
  if(!ctx||typeof ctx.decodeAudioData!=='function')return Promise.resolve(null);
  const pending=Promise.resolve().then(()=>blob.arrayBuffer()).then(buffer=>new Promise((resolve,reject)=>{
    let settled=false;
    const done=value=>{if(settled)return;settled=true;resolve(value);};
    const fail=error=>{if(settled)return;settled=true;reject(error);};
    try{
      const ret=ctx.decodeAudioData(buffer,done,fail);
      if(ret&&typeof ret.then==='function')ret.then(done,fail);
    }catch(error){fail(error);}
  })).then(buffer=>{
    if(buffer&&key.startsWith(ttsGeneration+'|')){
      if(decodedTts.has(key))decodedTts.delete(key);
      decodedTts.set(key,buffer);
      while(decodedTts.size>TTS_CACHE_LIMIT)decodedTts.delete(decodedTts.keys().next().value);
    }
    return buffer||null;
  }).catch(()=>null);
  let tracked;
  tracked=pending.then(buffer=>{
    if(decodePending.get(key)===tracked)decodePending.delete(key);
    return buffer;
  });
  decodePending.set(key,tracked);
  return tracked;
}
function fetchSupertonicBlob(job,voiceId){
  if(typeof window.fetch!=='function')return Promise.reject(new Error('fetch unavailable'));
  const body={text:job.text,language:canonicalTtsLanguage(job.language)};
  if(voiceId)body.voice=voiceId;
  const run=()=>window.fetch(ttsUrl('/api/tts/synthesize'),{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }).then(res=>{
    if(!res||!res.ok)throw new Error('Supertonic HTTP '+(res?res.status:'error'));
    return res.blob();
  }).then(blob=>{
    if(!blob||!(Number(blob.size)>44))throw new Error('Supertonic audio kosong');
    return blob;
  });
  const pending=whenAuth();
  return pending?pending.then(run):run();
}
function fetchTtsBlob(job){
  const key=ttsCacheKey(job),existing=inflightFetches.get(key);
  if(existing)return existing;
  let tracked;
  const base=fetchSupertonicBlob(job,job.voice).then(blob=>{
    if(key.startsWith(ttsGeneration+'|'))cachePut(key,blob);
    return blob;
  });
  tracked=base.then(value=>{
    if(inflightFetches.get(key)===tracked)inflightFetches.delete(key);
    return value;
  },error=>{
    if(inflightFetches.get(key)===tracked)inflightFetches.delete(key);
    throw error;
  });
  inflightFetches.set(key,tracked);
  return tracked;
}
function prefetchQueued(){
  if(typeof window.fetch!=='function'||!queue.length)return;
  const next=queue[0];
  if(!next)return;
  const job=makeTtsJob(next.text,next.language,next.voice,next.rate);
  const key=ttsCacheKey(job);
  if(ttsCache.has(key)||inflightFetches.has(key))return;
  fetchTtsBlob(job).catch(()=>{});
}
function prewarmCountdown(){
  if(typeof window.fetch!=='function')return;
  const token=++prewarmToken;
  const language=currentTtsLanguage(),voice=selectedVoiceId(),rate=clampRate(settings.tts_rate);
  let index=0;
  const step=()=>{
    if(token!==prewarmToken)return;
    if(speaking||raceActive||countdownActive){setTimeout(step,300);return;}
    if(index>=COUNTDOWN_PREWARM_VALUES.length)return;
    const value=COUNTDOWN_PREWARM_VALUES[index++];
    const job=makeTtsJob(countdownWords(value,language),language,voice,rate);
    const key=ttsCacheKey(job);
    if(decodedTts.has(key)){step();return;}
    const cached=ttsCache.get(key);
    const source=cached?Promise.resolve(cached):fetchTtsBlob(job);
    source.then(blob=>{
      if(token!==prewarmToken)return null;
      return ensureDecoded(key,blob);
    }).then(()=>{if(token===prewarmToken)step();}).catch(()=>{/* hentikan prewarm saat TTS gagal */});
  };
  setTimeout(step,0);
}
function stopCurrentAudio(){
  if(activeAudio){
    try{activeAudio.onended=null;activeAudio.onerror=null;activeAudio.pause();}catch(_){}
  }
  activeAudio=null;
  if(activeAudioUrl){
    try{if(window.URL&&typeof window.URL.revokeObjectURL==='function')window.URL.revokeObjectURL(activeAudioUrl);}catch(_){}
  }
  activeAudioUrl=null;
}

/* ---------- countdown channel (tone, then number after a fixed gap) --- */
function preemptNormalSpeech(){
  const session=currentJob;
  if(!session||session.countdown)return;
  session.done=true;
  clearFetchTimer(session);
  clearAudioTimer(session);
  clearSpeechTimers();
  stopSessionAudio(session);
  if(session.mode==='speech'){
    try{if(window.speechSynthesis&&window.speechSynthesis.cancel)window.speechSynthesis.cancel();}catch(_){}
  }
  if(currentJob===session)currentJob=null;
  speechFinish=null;
  speaking=false;
}
function cancelCountdownPlayback(){
  countdownToken++;
  if(countdownTimer){clearTimeout(countdownTimer);countdownTimer=null;}
  if(countdownSource){
    const source=countdownSource;countdownSource=null;
    try{source.onended=null;}catch(_){}
    try{if(typeof source.stop==='function')source.stop();}catch(_){}
    try{if(typeof source.disconnect==='function')source.disconnect();}catch(_){}
  }
  if(countdownAudio){
    const player=countdownAudio;countdownAudio=null;
    try{player.onended=null;player.onerror=null;player.pause();}catch(_){}
  }
  if(countdownAudioUrl){
    const url=countdownAudioUrl;countdownAudioUrl=null;
    try{if(window.URL&&typeof window.URL.revokeObjectURL==='function')window.URL.revokeObjectURL(url);}catch(_){}
  }
  const session=countdownSpeechSession;
  countdownSpeechSession=null;
  countdownUsingSpeech=false;
  if(session){
    session.done=true;
    if(currentJob===session){
      clearFetchTimer(session);clearAudioTimer(session);clearSpeechTimers();stopSessionAudio(session);
      try{if(window.speechSynthesis&&window.speechSynthesis.cancel)window.speechSynthesis.cancel();}catch(_){}
      currentJob=null;speechFinish=null;speaking=false;
    }
  }
  return countdownToken;
}
function stopCountdownPlayback(options){
  const opts=options||{};
  cancelCountdownPlayback();
  if(opts.release!==false){countdownActive=false;countdownHold=false;}
  if(opts.drain!==false&&!countdownActive&&!speaking&&queue.length)drain();
}
function finishCountdownPlayback(token){
  if(token!==countdownToken)return;
  if(countdownTimer){clearTimeout(countdownTimer);countdownTimer=null;}
  countdownSource=null;countdownAudio=null;
  if(countdownAudioUrl){
    const url=countdownAudioUrl;countdownAudioUrl=null;
    try{if(window.URL&&typeof window.URL.revokeObjectURL==='function')window.URL.revokeObjectURL(url);}catch(_){}
  }
  countdownUsingSpeech=false;
  if(!countdownHold){
    countdownActive=false;countdownHold=false;
    drain();
  }
}
function startCountdownSpeech(job,token){
  if(token!==countdownToken)return;
  const synth=window.speechSynthesis,Utterance=window.SpeechSynthesisUtterance;
  if(!synth||!Utterance){finishCountdownPlayback(token);return;}
  const session={token:++speechToken,countdown:true,countdownToken:token,job,done:false,mode:'speech',
    fetchTimer:null,audioTimer:null,audio:null,audioUrl:null};
  currentJob=session;
  speaking=true;
  countdownSpeechSession=session;
  countdownUsingSpeech=true;
  speechFinish=null;
  startBrowserSpeech(session);
}
function playCountdownNumber(value,language,options){
  const opts=options||{};
  const hold=!!opts.hold;
  const lang=canonicalTtsLanguage(language===undefined?settings.tts_language:language);
  cancelCountdownPlayback();
  preemptNormalSpeech();
  const token=countdownToken;
  const startedAt=Date.now();
  countdownActive=true;
  countdownHold=hold;
  countdownUsingSpeech=false;
  const job=makeTtsJob(countdownWords(value,lang),lang,selectedVoiceId(),clampRate(settings.tts_rate));
  const key=ttsCacheKey(job);
  let tone=null;
  try{tone=countdownTone(value);}catch(_){tone=null;}
  const ctx=tone&&tone.ctx?tone.ctx:null;
  const toneAt=tone?(Number(tone.at)||0):0;
  const gapSeconds=COUNTDOWN_TONE_GAP_MS/1000;
  const startDecoded=(buffer)=>{
    if(token!==countdownToken)return false;
    if(!buffer||!ctx||typeof ctx.createBufferSource!=='function')return false;
    let source=null;
    try{
      source=ctx.createBufferSource();
      source.buffer=buffer;
      if(typeof source.connect==='function')source.connect(ctx.destination);
      countdownSource=source;
      source.onended=()=>{
        if(token!==countdownToken||countdownSource!==source)return;
        countdownSource=null;
        finishCountdownPlayback(token);
      };
      if(tone)source.start(toneAt+gapSeconds);else source.start(0);
      return true;
    }catch(_){
      if(countdownSource===source)countdownSource=null;
      try{if(source&&typeof source.disconnect==='function')source.disconnect();}catch(__){}
      return false;
    }
  };
  const startFile=(blob)=>{
    if(token!==countdownToken)return false;
    try{
      if(!(window.URL&&typeof window.URL.createObjectURL==='function')||typeof window.Audio!=='function')return false;
      const url=window.URL.createObjectURL(blob);
      const player=new window.Audio(url);
      countdownAudio=player;countdownAudioUrl=url;
      player.volume=1;
      const releaseUrl=()=>{
        if(countdownAudioUrl===url){
          countdownAudioUrl=null;
          try{if(window.URL&&typeof window.URL.revokeObjectURL==='function')window.URL.revokeObjectURL(url);}catch(_){}
        }
      };
      const fail=()=>{
        if(token!==countdownToken||countdownAudio!==player)return;
        try{player.onended=null;player.onerror=null;player.pause();}catch(_){}
        countdownAudio=null;releaseUrl();
        startCountdownSpeech(job,token);
      };
      player.onended=()=>{
        if(token!==countdownToken||countdownAudio!==player)return;
        countdownAudio=null;releaseUrl();
        finishCountdownPlayback(token);
      };
      player.onerror=fail;
      const played=player.play();
      if(played&&typeof played.catch==='function')played.catch(fail);
      return true;
    }catch(_){return false;}
  };
  const playBlob=(blob)=>{
    if(token!==countdownToken)return;
    const cachedBuffer=decodedTts.get(key);
    if(cachedBuffer&&startDecoded(cachedBuffer))return;
    const playFileAfterGap=()=>{
      if(token!==countdownToken)return;
      const waitMs=tone?Math.max(0,COUNTDOWN_TONE_GAP_MS-Math.max(0,Date.now()-startedAt)):0;
      const run=()=>{
        countdownTimer=null;
        if(token!==countdownToken)return;
        if(!startFile(blob))startCountdownSpeech(job,token);
      };
      if(waitMs>0)countdownTimer=setTimeout(run,waitMs);else run();
    };
    if(ctx&&typeof ctx.decodeAudioData==='function'&&blob&&typeof blob.arrayBuffer==='function'){
      ensureDecoded(key,blob).then(buffer=>{
        if(token!==countdownToken)return;
        if(buffer&&startDecoded(buffer))return;
        playFileAfterGap();
      });
    }else{
      playFileAfterGap();
    }
  };
  const decoded=decodedTts.get(key);
  if(decoded&&startDecoded(decoded))return;
  const startSpeechAfterGap=()=>{
    if(token!==countdownToken)return;
    const waitMs=tone?Math.max(0,COUNTDOWN_TONE_GAP_MS-Math.max(0,Date.now()-startedAt)):0;
    const run=()=>{
      countdownTimer=null;
      if(token!==countdownToken)return;
      startCountdownSpeech(job,token);
    };
    if(waitMs>0)countdownTimer=setTimeout(run,waitMs);else run();
  };
  const cached=ttsCache.get(key);
  if(cached){playBlob(cached);return;}
  if(typeof window.fetch==='function'){
    fetchTtsBlob(job).then(blob=>{
      if(token!==countdownToken)return;
      playBlob(blob);
    }).catch(()=>{
      startSpeechAfterGap();
    });
    return;
  }
  startCountdownSpeech(job,token);
}

/* ---------- matching-locale browser speech fallback ------------------- */
function speechMs(text,rate){
  const speed=clampRate(rate);
  return Math.max(5000,Math.min(60000,4000+String(text||'').length*240/speed));
}
function clearSpeechTimers(){
  clearTimeout(speechGuard);speechGuard=null;
  clearTimeout(speechEndTimer);speechEndTimer=null;
}
function pickBrowserVoice(language){
  const synth=window.speechSynthesis;
  if(!synth||typeof synth.getVoices!=='function')return null;
  let voices=[];
  try{voices=synth.getVoices()||[];}catch(_){voices=[];}
  const target=canonicalTtsLanguage(language).toLowerCase();
  const prefix=target.startsWith('en')?'en':'id';
  const langOf=voice=>String(voice&&voice.lang||'').trim().toLowerCase().replace(/_/g,'-');
  const matches=voices.filter(voice=>{
    const lang=langOf(voice);
    return lang===target||lang===prefix||lang.startsWith(prefix+'-');
  });
  return matches.find(voice=>langOf(voice)===target)||matches[0]||null;
}
function clearFetchTimer(session){
  if(session&&session.fetchTimer){clearTimeout(session.fetchTimer);session.fetchTimer=null;}
}
function clearAudioTimer(session){
  if(session&&session.audioTimer){clearTimeout(session.audioTimer);session.audioTimer=null;}
}
function stopSessionAudio(session){
  if(session&&session.audio){
    try{session.audio.onended=null;session.audio.onerror=null;session.audio.pause();}catch(_){}
    session.audio=null;
  }
  if(session&&session.audioUrl){
    try{if(window.URL&&typeof window.URL.revokeObjectURL==='function')window.URL.revokeObjectURL(session.audioUrl);}catch(_){}
    session.audioUrl=null;
  }
  clearAudioTimer(session);
  stopCurrentAudio();
}
function endJob(session,reason){
  if(!session||currentJob!==session||session.done)return;
  session.done=true;
  clearFetchTimer(session);
  clearAudioTimer(session);
  clearSpeechTimers();
  stopSessionAudio(session);
  if(reason==='timeout'||reason==='error'){
    try{if(window.speechSynthesis&&window.speechSynthesis.cancel)window.speechSynthesis.cancel();}catch(_){}
  }
  speechFinish=null;
  speaking=false;
  currentJob=null;
  if(session.countdown){
    if(countdownSpeechSession===session)countdownSpeechSession=null;
    countdownUsingSpeech=false;
    if(session.countdownToken===countdownToken)finishCountdownPlayback(session.countdownToken);
    return;
  }
  drain();
}
function startBrowserSpeech(session){
  if(!session||session.done||currentJob!==session)return;
  clearFetchTimer(session);
  clearAudioTimer(session);
  if(session.mode==='audio')stopSessionAudio(session);
  session.mode='speech';
  clearSpeechTimers();
  const job=session.job;
  const synth=window.speechSynthesis,Utterance=window.SpeechSynthesisUtterance;
  if(!synth||!Utterance){endJob(session,'error');return;}
  const limit=speechMs(job.text,job.rate);
  speechLimit=limit;speechStartedAt=Date.now();
  let finished=false,started=false,retried=false;
  const utterance=new Utterance(job.text);
  utterance.lang=canonicalTtsLanguage(job.language);utterance.rate=clampRate(job.rate);
  try{
    const voice=pickBrowserVoice(job.language);
    if(voice)utterance.voice=voice;
  }catch(_){}
  const finish=reason=>{
    if(finished||session.done||currentJob!==session)return;
    finished=true;
    clearSpeechTimers();
    if(reason==='timeout'||reason==='error'){
      try{if(reason==='timeout')synth.cancel();}catch(_){}
    }
    endJob(session,reason);
  };
  session.speechFinish=finish;
  speechFinish=finish;
  utterance.onstart=()=>{started=true;};
  utterance.onend=()=>finish('end');
  utterance.onerror=()=>finish('error');
  try{
    if(synth.paused&&synth.resume)synth.resume();
    synth.speak(utterance);
  }catch(_){finish('error');return;}
  speechGuard=setTimeout(()=>{
    if(finished||session.done||currentJob!==session)return;
    if(synth.paused&&synth.resume){try{synth.resume();}catch(_){}}
    if(started||synth.speaking)return;
    if(!retried){
      retried=true;
      try{synth.speak(utterance);}catch(_){finish('error');return;}
      speechGuard=setTimeout(()=>{
        if(finished||session.done||currentJob!==session)return;
        if(!started&&!synth.speaking){try{synth.cancel();}catch(_){}
          finish('timeout');}
      },1800);
    }
  },1200);
  speechEndTimer=setTimeout(()=>{
    if(finished||session.done||currentJob!==session)return;
    try{synth.cancel();}catch(_){}
    finish('timeout');
  },limit);
  if(!session.countdown)prefetchQueued();
}
function startSupertonicAudio(session,blob){
  if(!session||session.done||currentJob!==session)return;
  clearFetchTimer(session);
  clearAudioTimer(session);
  session.mode='audio';
  let url='';
  try{
    if(!(window.URL&&typeof window.URL.createObjectURL==='function')||
       typeof window.Audio!=='function')throw new Error('audio unavailable');
    url=window.URL.createObjectURL(blob);
    const player=new window.Audio(url);
    session.audio=player;session.audioUrl=url;
    activeAudio=player;activeAudioUrl=url;
    player.volume=1;
    player.onended=()=>{
      if(session.done||currentJob!==session||session.mode!=='audio')return;
      endJob(session,'end');
    };
    player.onerror=()=>{
      if(session.done||currentJob!==session||session.mode!=='audio')return;
      startBrowserSpeech(session);
    };
    session.audioTimer=setTimeout(()=>{
      if(session.done||currentJob!==session||session.mode!=='audio')return;
      startBrowserSpeech(session);
    },SUPERTONIC_AUDIO_TIMEOUT_MS);
    const played=player.play();
    if(played&&typeof played.catch==='function'){
      played.catch(()=>{
        if(session.done||currentJob!==session||session.mode!=='audio')return;
        startBrowserSpeech(session);
      });
    }
    prefetchQueued();
  }catch(_){
    try{if(url&&window.URL&&window.URL.revokeObjectURL)window.URL.revokeObjectURL(url);}catch(__){}
    session.audio=null;session.audioUrl=null;
    startBrowserSpeech(session);
  }
}
function startSupertonicFetch(session,job){
  if(!session||session.done||currentJob!==session)return;
  session.mode='fetch';
  speechFinish=null;
  session.fetchTimer=setTimeout(()=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    startBrowserSpeech(session);
  },SUPERTONIC_FETCH_TIMEOUT_MS);
  fetchTtsBlob(job).then(blob=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    clearFetchTimer(session);
    startSupertonicAudio(session,blob);
  }).catch(()=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    clearFetchTimer(session);
    startBrowserSpeech(session);
  });
}
function drain(){
  if(speaking||countdownActive||!queue.length)return;
  const job=queue.shift();
  job.language=canonicalTtsLanguage(job.language);
  job.rate=clampRate(job.rate);
  if(!job.voice)job.voice=selectedVoiceId();
  speaking=true;
  const session={token:++speechToken,job,done:false,mode:'speech',fetchTimer:null,audioTimer:null,audio:null,audioUrl:null};
  currentJob=session;
  speechFinish=null;
  if(typeof window.fetch!=='function'){
    startBrowserSpeech(session);
    return;
  }
  const key=ttsCacheKey(job);
  const cached=ttsCache.get(key);
  if(cached){startSupertonicAudio(session,cached);return;}
  startSupertonicFetch(session,job);
}
function speechWatchdog(){
  const synth=window.speechSynthesis;
  if(speaking&&speechFinish){
    const elapsed=Date.now()-speechStartedAt;
    if(elapsed>speechLimit+1000){
      try{synth&&synth.cancel&&synth.cancel();}catch(_){}
      speechFinish('timeout');
    }else if(synth){
      if(synth.paused&&synth.resume){try{synth.resume();}catch(_){}}
      if(synth.speaking===false&&!synth.pending&&elapsed>2500)speechFinish('timeout');
    }
  }else if(!speaking&&queue.length)drain();
}
setInterval(speechWatchdog,1000);
function say(text,language){
  if(!text)return;
  const message=String(text);
  if(!message)return;
  const job={text:message,
    language:canonicalTtsLanguage(language===undefined?settings.tts_language:language),
    voice:selectedVoiceId(),
    rate:clampRate(settings.tts_rate)};
  while(queue.length>=MAX_QUEUE)queue.shift();
  queue.push(job);
  drain();
  if(speaking&&currentJob&&currentJob.mode!=='fetch'&&!countdownActive)prefetchQueued();
}
function testPassingBeep(){beep(false);}
function testIgnoredBeep(){beep(true);}
function testCountdown(){playCountdownNumber(3,currentTtsLanguage(),{hold:false});}
function testHorn(){playHorn();}
function testSpeech(){say(testPhrase(currentTtsLanguage()),currentTtsLanguage());}
function enqueue(job){
  if(job?.type==='beep')beep(!!job.ignore);
  else if(job?.type==='horn')playHorn();
  else if(job?.type==='tts')say(job.text,job.language);
}

/* ---------- event announcements ------------------------------------- */
function practiceAnnouncement(e){
  const language=currentTtsLanguage();
  if(!settings.announce_practice_lap||e.source!=='practice'||!e.result?.accepted||e.result?.origin)return;
  const lap=Number(e.result.lap_ms);
  if(!Number.isFinite(lap)||lap<=0)return;
  const name=String(e.result.driver?.tts_name||'').trim()||'Transponder '+String(e.transponder_id);
  say(practiceLapText(name,lap,language),language);
}
function bestAnnouncement(e,language=currentTtsLanguage()){
  const name=ttsName(e);
  if(!name)return;
  const lang=canonicalTtsLanguage(language);
  say(bestLapText(name,e.lap_ms,lang),lang);
}
function resetRaceSession(sid){
  sessionId=sid;
  lastEvent=0;
  pendingBest=null;
  lastRaceStatus=null;
  stopCountdownPlayback({release:true,drain:false});
  queue.length=0;
  preemptNormalSpeech();
}
function applyRaceContext(status,cfg,practice){
  const previous=lastRaceStatus;
  if(cfg&&typeof cfg==='object')raceCfg=cfg;
  if(status!==undefined)lastRaceStatus=status;
  raceActive=['live','countdown','paused'].includes(lastRaceStatus);
  if(practice!==undefined)racePractice=!!practice;
  if(previous==='countdown'&&lastRaceStatus!=='countdown'){
    stopCountdownPlayback({release:true,drain:true});
  }
}
function handleRaceEvent(e,language){
  if(!e||typeof e!=='object')return;
  if(e.kind==='go'||e.kind==='finish')stopCountdownPlayback({release:true,drain:true});
  if(racePractice)return;
  if(raceCfg.sound===0||raceCfg.sound===false)return;
  const name=ttsName(e),pos=settings.announce_position_mode,best=settings.announce_best_lap_mode;
  const staggered=raceCfg.start_mode==='staggered';
  const livePosition=!staggered&&pos!=='off';
  if(e.kind==='countdown'){
    if(settings.sound_countdown)playCountdownNumber(e.value,language,{hold:lastRaceStatus==='countdown'});
  }else if(e.kind==='go'){
    if(settings.sound_countdown&&e.horn!==false)playHorn();
  }else if(e.kind==='stagger_call'&&settings.announce_driver&&name){
    say(name,language);
  }else if(e.kind==='driver_passing'&&name){
    if(e.origin){
      if(staggered&&raceCfg.stagger_mode!=='auto')say(name,language);
      return;
    }
    if(e.finished||e.last_lap)return;
    const parts=[];
    if(e.position&&pos==='passing'&&livePosition)parts.push((isEnglish(language)?'position ':'posisi ')+spellNumber(e.position,language));
    if(settings.announce_lap&&!e.origin&&e.lap!=null)parts.push('lap '+spellNumber(e.lap,language));
    if(parts.length)say(name+' '+parts.join(' '),language);
  }else if(e.kind==='position_change'&&livePosition&&pos==='changed'&&name){
    say(positionPhrase(name,e.position,language),language);
  }else if(e.kind==='best_lap'){
    if(best==='immediate')bestAnnouncement(e,language);
    else if(best==='interval')pendingBest=e;
  }else if(e.kind==='lap'){
    if(pendingBest&&best==='interval'&&e.global_lap>0&&e.global_lap%settings.announce_best_lap_every===0){
      bestAnnouncement(pendingBest,language);pendingBest=null;
    }
  }else if(e.kind==='last_lap'&&settings.announce_last_lap&&name){
    say(lastLapPhrase(name,livePosition&&e.position?e.position:'',language),language);
  }else if(e.kind==='driver_finish'&&settings.announce_finish&&name){
    say(finishPhrase(name,language),language);
  }else if(e.kind==='time_up'&&settings.announce_time_up){
    say(timeUpPhrase(name,language),language);
  }else if(e.kind==='time_remaining'&&settings.announce_remaining_scope!=='off'){
    if(staggered&&settings.announce_remaining_scope==='first'&&!e.first_started)return;
    const words=remainingWords(e.threshold_ms??e.remaining_ms,language);
    say(`${name?name+' ':''}${words}`,language);
  }else if(e.kind==='finish'&&settings.announce_finish){
    say(raceFinishPhrase(language),language);
    for(const row of e.results||[]){
      if(ttsName(row)&&row.position){
        say(positionPhrase(ttsName(row),row.position,language),language);
      }
    }
  }
}
function processEvents(race,activeEvent){
  if(!race||typeof race!=='object')return;
  const sid=race.session_id;
  const practice=!!(activeEvent&&activeEvent.mode==='practice');
  if(sid!=null&&sid!==sessionId)resetRaceSession(sid);
  applyRaceContext(race.status,race.cfg,practice);
  const language=currentTtsLanguage();
  for(const e of race.events||[]){
    if(!e)continue;
    const id=Number(e.id);
    if(!Number.isFinite(id)||id<=lastEvent)continue;
    lastEvent=id;
    handleRaceEvent(e,language);
  }
}
function notifyRaceUi(env){
  if(typeof raceUiHandler!=='function')return;
  try{raceUiHandler(env);}catch(_){}
}
function notifyDecoderNoise(env){
  if(typeof decoderNoiseHandler!=='function')return;
  try{decoderNoiseHandler(env);}catch(_){}
}
function applySseRaceEvent(env){
  const sid=env.session_id;
  if(sid!=null&&sid!==sessionId)resetRaceSession(sid);
  const event=env.event||{};
  const id=Number(event.id);
  if(!Number.isFinite(id)||id<=lastEvent)return;
  applyRaceContext(env.status,env.cfg,!!env.practice);
  if(lastEvent===0||id===lastEvent+1){
    lastEvent=id;
    handleRaceEvent(event,currentTtsLanguage());
  }else{
    pollQueued=true;
    if(!pollBusy)poll();
  }
}
function handleRaceEnvelope(env){
  if(!env||env.kind!=='race_event')return;
  if(!ready){
    bufferedRaceEvents.push(env);
    while(bufferedRaceEvents.length>200)bufferedRaceEvents.shift();
    return;
  }
  notifyRaceUi(env);
  applySseRaceEvent(env);
}

/* ---------- settings UI and Supertonic voices ------------------------ */
function catalogVoices(){
  if(supertonicStatus){
    const list=Array.isArray(supertonicStatus.voices)?supertonicStatus.voices:[];
    return list.map(voice=>({
      id:String(voice.id||''),
      name:String(voice.name||voice.id||''),
      gender:String(voice.gender||''),
      default:!!voice.default
    })).filter(voice=>voice.id);
  }
  return FALLBACK_VOICES.map(voice=>Object.assign({},voice));
}
function selectedVoiceId(){
  const voices=catalogVoices();
  if(!voices.length)return '';
  const wanted=String(settings.tts_voice||'').trim();
  if(wanted&&voices.some(voice=>voice.id===wanted))return wanted;
  const statusSelected=String(supertonicStatus&&supertonicStatus.selected||'').trim();
  if(statusSelected&&voices.some(voice=>voice.id===statusSelected))return statusSelected;
  const statusDefault=String(supertonicStatus&&supertonicStatus.default_voice||'').trim();
  if(statusDefault&&voices.some(voice=>voice.id===statusDefault))return statusDefault;
  const fallback=voices.find(voice=>voice.default);
  if(fallback)return fallback.id;
  if(voices.some(voice=>voice.id===DEFAULT_VOICE))return DEFAULT_VOICE;
  return voices[0]?voices[0].id:'';
}
function renderSupertonicStatus(){
  const status=$('supertonicStatus');if(!status)return;
  if(!supertonicStatus){
    status.textContent='Status Supertonic tidak tersedia';
    return;
  }
  const runtime=supertonicStatus.runtime||{};
  if(!runtime.available){
    status.textContent=String(runtime.detail||'Supertonic belum siap');
    return;
  }
  const count=catalogVoices().length;
  status.textContent='Supertonic siap · '+count+' suara';
}
function renderSupertonicVoices(){
  const select=$('soundVoice');
  if(select){
    const voices=catalogVoices();
    if(typeof select.replaceChildren==='function')select.replaceChildren();
    const add=(value,label)=>{
      const option=document.createElement('option');
      option.value=value;option.textContent=label;
      if(typeof select.appendChild==='function')select.appendChild(option);
    };
    if(!voices.length)add('','Belum ada suara Supertonic');
    else voices.forEach(voice=>add(voice.id,voice.name+' · '+voice.id));
    const chosen=selectedVoiceId();
    select.value=chosen;
    select.disabled=!voices.length;
    if(chosen)settings.tts_voice=chosen;
  }
  renderSupertonicStatus();
}
async function refreshSupertonicStatus(){
  try{
    const status=await api('/api/tts/status');
    supertonicStatus=(status&&Array.isArray(status.voices))?status:null;
  }catch(_){
    supertonicStatus=null;
  }
  renderSupertonicVoices();
}
function renderSettings(){
  const checks={soundCountdown:'sound_countdown',soundDriver:'announce_driver',soundPracticeLap:'announce_practice_lap',soundLap:'announce_lap',soundLastLap:'announce_last_lap',soundFinish:'announce_finish',soundTimeUp:'announce_time_up'};
  Object.entries(checks).forEach(([id,key])=>{const el=$(id);if(el)el.checked=!!settings[key];});
  if($('soundPositionMode'))$('soundPositionMode').value=settings.announce_position_mode;
  if($('soundBestMode'))$('soundBestMode').value=settings.announce_best_lap_mode;
  if($('soundBestEvery'))$('soundBestEvery').value=settings.announce_best_lap_every;
  if($('soundRemainingScope'))$('soundRemainingScope').value=settings.announce_remaining_scope;
  if($('soundRate'))$('soundRate').value=settings.tts_rate;
  if($('soundLanguage'))$('soundLanguage').value=canonicalTtsLanguage(settings.tts_language);
  if($('soundVolume'))$('soundVolume').value=settings.beep_volume;
  if($('soundBeepMs'))$('soundBeepMs').value=settings.beep_duration_ms||80;
  if($('hornEnabled'))$('hornEnabled').checked=!!settings.horn_enabled;
  if($('hornFileName'))$('hornFileName').textContent=settings.horn_file==='custom'?'Horn MP3 kustom tersimpan':'Horn bawaan YurLaps';
  renderSupertonicVoices();
  formState();
}
async function load(){
  try{
    const r=await api('/api/sound/settings'),saved=(r&&r.settings)||{};
    settings=Object.assign(settings,saved);
    if(!saved.announce_position_mode)settings.announce_position_mode=saved.announce_position_change?'changed':'off';
    if(!saved.announce_best_lap_mode)settings.announce_best_lap_mode=saved.announce_best_lap?'interval':'off';
    delete settings.tts_voice_map;
    settings.tts_language=canonicalTtsLanguage(settings.tts_language);
    if(!settings.tts_voice)settings.tts_voice=DEFAULT_VOICE;
    settings.tts_rate=clampRate(settings.tts_rate);
    invalidateTtsCache();
  }catch(e){
    setText('soundSaved','Gagal memuat pengaturan');
  }
  await refreshSupertonicStatus();
  renderSettings();
  setText('soundSaved','tersimpan');
  prewarmCountdown();
}
let saveChain=Promise.resolve();
function save(){
  formState();
  const n=Number($('soundBestEvery')?.value),rate=Number($('soundRate')?.value),volume=Number($('soundVolume')?.value),beepMs=Number($('soundBeepMs')?.value);
  if(!Number.isInteger(n)||n<1||n>999||!Number.isFinite(rate)||rate<.7||rate>1||!Number.isInteger(beepMs)||beepMs<20||beepMs>300){
    setText('soundSaved','Periksa interval, durasi beep, dan kecepatan suara');return;
  }
  const language=canonicalTtsLanguage($('soundLanguage')?.value||settings.tts_language);
  const voiceId=selectedVoiceId()||DEFAULT_VOICE;
  const body={sound_passing:true,sound_ignore:true,sound_countdown:$('soundCountdown')?.checked,
    horn_enabled:$('hornEnabled')?.checked,horn_file:settings.horn_file,
    announce_driver:$('soundDriver')?.checked,announce_practice_lap:$('soundPracticeLap')?.checked,
    announce_position_mode:$('soundPositionMode')?.value,
    announce_position_change:$('soundPositionMode')?.value==='changed',announce_lap:$('soundLap')?.checked,
    announce_best_lap_mode:$('soundBestMode')?.value,announce_best_lap:$('soundBestMode')?.value!=='off',
    announce_best_lap_every:n,announce_last_lap:$('soundLastLap')?.checked,announce_finish:$('soundFinish')?.checked,
    announce_time_up:$('soundTimeUp')?.checked,announce_remaining_scope:$('soundRemainingScope')?.value,
    tts_rate:rate,tts_voice:voiceId,tts_language:language,
    beep_volume:volume,beep_duration_ms:beepMs};
  setText('soundSaved','menyimpan…');
  saveChain=saveChain.then(async()=>{
    try{
      await api('/api/settings',body);
      settings={...settings,...body};
      invalidateTtsCache();
      setText('soundSaved','tersimpan');
      renderSupertonicVoices();
      prewarmCountdown();
    }catch(e){
      setText('soundSaved','Gagal: '+e.message);
    }
  });
  return saveChain;
}
function formState(){
  const field=$('soundBestEveryField'),mode=$('soundBestMode');
  if(field&&mode)field.hidden=mode.value!=='interval';
}
async function saveSelectedVoice(){
  const select=$('soundVoice');if(!select)return;
  const voiceId=String(select.value||'').trim()||DEFAULT_VOICE;
  if(!catalogVoices().some(voice=>voice.id===voiceId))return;
  try{
    await api('/api/settings',{tts_voice:voiceId});
    settings.tts_voice=voiceId;
    invalidateTtsCache();
    setText('soundSaved','tersimpan');
    renderSupertonicVoices();
    prewarmCountdown();
  }catch(e){
    setText('soundSaved','Gagal: '+e.message);
  }
}

renderSupertonicVoices();
['soundCountdown','hornEnabled','soundDriver','soundPracticeLap','soundPositionMode','soundLap','soundBestMode','soundLastLap','soundFinish','soundBestEvery','soundTimeUp','soundRemainingScope','soundRate','soundLanguage','soundVolume','soundBeepMs'].forEach(id=>{
  const el=$(id);if(el&&el.addEventListener)el.addEventListener('change',save);
});
const soundVoiceSelect=$('soundVoice');
if(soundVoiceSelect&&soundVoiceSelect.addEventListener)soundVoiceSelect.addEventListener('change',saveSelectedVoice);
const soundTests={
  soundTestPassing:testPassingBeep,
  soundTestIgnore:testIgnoredBeep,
  soundTestCountdown:testCountdown,
  soundTestHorn:testHorn,
  soundTestTts:testSpeech,
};
for(const [id,handler] of Object.entries(soundTests)){
  const button=$(id);
  if(button&&button.addEventListener)button.addEventListener('click',handler);
}
const hornBuiltin=$('hornBuiltin');
if(hornBuiltin&&hornBuiltin.addEventListener)hornBuiltin.addEventListener('click',()=>{settings.horn_file='builtin';save();renderSettings();});
const hornFile=$('hornFile');
if(hornFile&&hornFile.addEventListener)hornFile.addEventListener('change',async()=>{
  const file=hornFile.files[0];if(!file)return;
  if(!/\.mp3$/i.test(file.name)){setText('hornFileName','Pilih file MP3');return;}
  if(file.size>5*1024*1024){setText('hornFileName','Ukuran maksimal 5 MB');return;}
  const reader=new FileReader();reader.onload=async()=>{try{
    setText('hornFileName','Mengunggah…');
    const b64=String(reader.result).split(',')[1]||'';
    await api('/api/sound/horn/upload',{data:b64,name:file.name});
    settings.horn_file='custom';renderSettings();setText('soundSaved','Horn tersimpan');
  }catch(e){setText('hornFileName','Gagal: '+e.message);}};reader.readAsDataURL(file);
});
const unlock=()=>{
  const ctx=audioContext();
  setText('soundAudioState',ctx?'Audio mengikuti output perangkat aktif. Beep setiap passing, TTS bergantian.':'Audio Web tidak tersedia pada perangkat ini.');
  const synth=window.speechSynthesis;
  if(synth){try{if(synth.paused&&synth.resume)synth.resume();}catch(_){}}
  if(!speaking&&queue.length)drain();
};
if(typeof document.addEventListener==='function'){
  document.addEventListener('pointerdown',unlock,{once:true});
  document.addEventListener('keydown',unlock,{once:true});
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden)return;
    const synth=window.speechSynthesis;
    if(synth){try{if(synth.paused&&synth.resume)synth.resume();}catch(_){}}
    if(!speaking&&queue.length)drain();
  });
}
let source=null;
function connectEvents(){
  if(typeof EventSource!=='function')return;
  source=new EventSource('/api/events');
  source.onmessage=ev=>{try{const e=JSON.parse(ev.data);if(e.kind==='race_event'){
    handleRaceEnvelope(e);
  }else if(e.kind==='race_passing'){
    if(!raceActive||(raceCfg.sound!==0&&raceCfg.sound!==false))beep(!e.result?.diterima);
    practiceAnnouncement(e);
  }else if(e.kind==='event_practice_end'){
    if(e.auto!==false&&settings.announce_time_up){
      const language=currentTtsLanguage();
      say(practiceEndPhrase(language),language);
    }
  }else if(e.kind==='decoder_noise'){
    notifyDecoderNoise(e);
  }}catch(_){}};
}
let ready=false;
const poll=async()=>{
  if(pollBusy){pollQueued=true;return;}
  pollBusy=true;pollQueued=false;
  try{
    const r=await api('/api/race/state');const race=r.race||{};
    if(!ready){
      const sid=race.session_id;
      if(sid!=null&&sid!==sessionId)resetRaceSession(sid);
      let max=0;for(const e of race.events||[]){const id=Number(e&&e.id);if(Number.isFinite(id)&&id>max)max=id;}
      lastEvent=max;
      applyRaceContext(race.status,race.cfg,!!(r.active_event&&r.active_event.mode==='practice'));
      ready=true;
      const replay=bufferedRaceEvents.splice(0);
      for(const env of replay)handleRaceEnvelope(env);
    }else{
      processEvents(race,r.active_event);
    }
  }catch(_){}finally{
    pollBusy=false;
    if(pollQueued){pollQueued=false;poll();}
  }
};
window.YurLapsSound={enqueue,say,testPassingBeep,testIgnoredBeep,testCountdown,testHorn,testSpeech,load,processEvents,refreshSupertonicStatus};
window.YurLapsEvents={
  race:(race,activeEvent)=>{if(ready)processEvents(race,activeEvent);},
  onRaceEvent:handler=>{raceUiHandler=typeof handler==='function'?handler:null;return()=>{if(raceUiHandler===handler)raceUiHandler=null;};},
  onDecoderNoise:handler=>{decoderNoiseHandler=typeof handler==='function'?handler:null;return()=>{if(decoderNoiseHandler===handler)decoderNoiseHandler=null;};}
};
const startSounds=()=>{connectEvents();load().then(poll);setInterval(poll,250);};
const pendingAuth=whenAuth();
if(pendingAuth)pendingAuth.then(startSounds);else startSounds();
})();
