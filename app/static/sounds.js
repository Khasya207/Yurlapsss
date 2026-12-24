/* Passing beeps are immediate. Piper TTS uses a separate FIFO queue.
   Every announcement is built in one language only (id-ID or en-US).
   Browser speech is a last-resort fallback with a locale-matched voice. */
(function(){
'use strict';
const $=id=>document.getElementById(id);
const API_BASE=(window.__YURLAPS_CFG__&&window.__YURLAPS_CFG__.base)||'';
const ACCESS_TOKEN=(()=>{try{
  return new URLSearchParams(window.location.search).get('t')||'';
}catch(_){return '';}})();
const queue=[];
const MAX_QUEUE=60;
const PIPER_FETCH_TIMEOUT_MS=12000;
const PIPER_AUDIO_TIMEOUT_MS=30000;
const TTS_CACHE_LIMIT=120;
const ttsCache=new Map();
let speaking=false,audio=null,hornAudio=null,sessionId=null,lastEvent=0,pendingBest=null,pollBusy=false,raceCfg={},raceActive=false;
let speechToken=0,speechLimit=0,speechStartedAt=0,speechFinish=null,speechGuard=null,speechEndTimer=null;
let currentJob=null,activeAudioUrl=null,activeAudio=null;
let ttsGeneration=0;
let piperStatus=null;
let settings={sound_passing:true,sound_ignore:true,sound_countdown:true,announce_driver:false,announce_practice_lap:true,
  announce_position_mode:'off',announce_lap:false,announce_best_lap_mode:'off',announce_best_lap_every:3,
  announce_last_lap:false,announce_finish:true,announce_time_up:true,announce_remaining_scope:'off',
  tts_rate:1,tts_voice:'',tts_voice_map:{},tts_language:'id-ID',beep_volume:.6,beep_duration_ms:80,
  horn_enabled:true,horn_file:'builtin'};

function api(path,body){
  const ui=window.YurLapsUI;
  if(ui&&typeof ui.api==='function')return ui.api(path,body);
  return Promise.reject(new Error('Layanan lokal tidak tersedia'));
}
function ttsUrl(path){
  let url=API_BASE+path;
  if(ACCESS_TOKEN)url+=(path.includes('?')?'&':'?')+'t='+encodeURIComponent(ACCESS_TOKEN);
  return url;
}
function canonicalTtsLanguage(value){
  const text=String(value||'').trim().toLowerCase().replace(/_/g,'-');
  if(text.startsWith('en'))return 'en-US';
  return 'id-ID';
}
function isEnglish(value){return canonicalTtsLanguage(value)==='en-US';}
function setText(id,text){
  const el=$(id);if(el)el.textContent=text;
}
function escapeHtml(value){
  return String(value==null?'':value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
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
  const ctx=audioContext();if(!ctx)return;
  const now=ctx.currentTime,osc=ctx.createOscillator(),gain=ctx.createGain();
  osc.type='sine';
  if(osc.frequency.setValueAtTime)osc.frequency.setValueAtTime(650+Number(value)*28,now);
  else osc.frequency.value=650+Number(value)*28;
  gain.gain.setValueAtTime(Math.max(.01,settings.beep_volume*.28),now);
  gain.gain.exponentialRampToValueAtTime(.001,now+.12);
  osc.connect(gain);gain.connect(ctx.destination);osc.start(now);osc.stop(now+.12);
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
    hornAudio=hornAudio||new Audio();
    hornAudio.src=hornUrl();hornAudio.currentTime=0;
    hornAudio.volume=Math.max(0,Math.min(1,Number(settings.beep_volume)||.6));
    const p=hornAudio.play();
    if(p&&p.catch)p.catch(()=>horn());
  }catch(_){horn();}
}

/* ---------- language-pure announcement phrases ------------------------ */
function ttsName(e){return String(e.tts_name||'').trim();}
function timeSeconds(lapMs,language){
  const time=(Number(lapMs)/1000).toFixed(3);
  return isEnglish(language)?time:time.replace('.',',');
}
function practiceLapText(name,lapMs,language){
  const time=timeSeconds(lapMs,language);
  return isEnglish(language)?`${name} lap ${time} seconds`:`${name} lap ${time} detik`;
}
function bestLapText(name,lapMs,language){
  const time=timeSeconds(lapMs,language);
  return isEnglish(language)?`${name} best lap ${time} seconds`:`${name} lap tercepat ${time} detik`;
}
function remainingWords(threshold,language){
  const ms=Number(threshold);
  if(isEnglish(language)){
    if(ms>=60000){
      const count=Math.round(ms/60000);
      return count+(count===1?' minute':' minutes');
    }
    const count=Math.round(ms/1000);
    return count+(count===1?' second':' seconds');
  }
  if(ms>=60000)return Math.round(ms/60000)+' menit';
  return Math.round(ms/1000)+' detik';
}
function countdownWords(value,language){
  const id=['nol','satu','dua','tiga','empat','lima','enam','tujuh','delapan','sembilan','sepuluh',
    'sebelas','dua belas','tiga belas','empat belas','lima belas','enam belas','tujuh belas','delapan belas','sembilan belas','dua puluh'];
  const en=['zero','one','two','three','four','five','six','seven','eight','nine','ten',
    'eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen','twenty'];
  const index=Number(value);
  const words=isEnglish(language)?en:id;
  if(Number.isInteger(index)&&index>=0&&index<words.length)return words[index];
  return String(value);
}
function testPhrase(language){
  return isEnglish(language)?'YurLaps sound test':'Tes suara YurLaps';
}
function practiceEndPhrase(language){
  return isEnglish(language)?'Practice time is up':'Waktu latihan habis';
}

/* ---------- Piper audio cache and playback ---------------------------- */
function invalidateTtsCache(){ttsGeneration++;ttsCache.clear();}
function ttsCacheKey(job){
  return ttsGeneration+'|'+job.language+'|'+Number(job.rate).toFixed(2)+'|'+job.text;
}
function cachePut(key,blob){
  ttsCache.set(key,blob);
  while(ttsCache.size>TTS_CACHE_LIMIT){
    const first=ttsCache.keys().next().value;
    ttsCache.delete(first);
  }
}
function fetchPiperBlob(job,voiceId){
  if(typeof window.fetch!=='function')return Promise.reject(new Error('fetch unavailable'));
  const body={text:job.text,language:job.language};
  if(voiceId)body.voice=voiceId;
  return window.fetch(ttsUrl('/api/tts/synthesize'),{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }).then(res=>{
    if(!res||!res.ok)throw new Error('Piper HTTP '+(res?res.status:'error'));
    return res.blob();
  }).then(blob=>{
    if(!blob||!(Number(blob.size)>44))throw new Error('Piper audio kosong');
    return blob;
  });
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

/* ---------- browser speech fallback ----------------------------------- */
function speechMs(text,rate){
  const speed=Math.max(.5,Math.min(2,Number(rate)||1));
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
  const canonical=canonicalTtsLanguage(language);
  const primary=canonical.split('-')[0].toLowerCase();
  const matches=voice=>{
    const lang=String(voice&&voice.lang||'').trim().toLowerCase().replace(/_/g,'-');
    if(!lang.startsWith(primary))return false;
    if(primary==='en')return lang.startsWith('en');
    return lang.startsWith('id');
  };
  const preferred=String(settings.tts_voice||'').trim();
  if(preferred){
    const exact=voices.find(voice=>voice.name===preferred&&matches(voice));
    if(exact)return exact;
  }
  return voices.find(matches)||null;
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
  utterance.lang=job.language;utterance.rate=job.rate;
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
}
function startPiperAudio(session,blob){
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
    },PIPER_AUDIO_TIMEOUT_MS);
    const played=player.play();
    if(played&&typeof played.catch==='function'){
      played.catch(()=>{
        if(session.done||currentJob!==session||session.mode!=='audio')return;
        startBrowserSpeech(session);
      });
    }
  }catch(_){
    try{if(url&&window.URL&&window.URL.revokeObjectURL)window.URL.revokeObjectURL(url);}catch(__){}
    session.audio=null;session.audioUrl=null;
    startBrowserSpeech(session);
  }
}
function startPiperFetch(session,key){
  if(!session||session.done||currentJob!==session)return;
  session.mode='fetch';
  speechFinish=null;
  const job=session.job;
  session.fetchTimer=setTimeout(()=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    startBrowserSpeech(session);
  },PIPER_FETCH_TIMEOUT_MS);
  fetchPiperBlob(job).then(blob=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    clearFetchTimer(session);
    cachePut(key,blob);
    startPiperAudio(session,blob);
  }).catch(()=>{
    if(session.done||currentJob!==session||session.mode!=='fetch')return;
    clearFetchTimer(session);
    startBrowserSpeech(session);
  });
}
function drain(){
  if(speaking||!queue.length)return;
  const job=queue.shift();
  job.language=canonicalTtsLanguage(job.language);
  job.rate=Math.max(.5,Math.min(2,Number(job.rate)||1));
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
  if(cached){startPiperAudio(session,cached);return;}
  startPiperFetch(session,key);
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
  const job={text:message,language:canonicalTtsLanguage(language||settings.tts_language),
    rate:Math.max(.5,Math.min(2,Number(settings.tts_rate)||1))};
  while(queue.length>=MAX_QUEUE)queue.shift();
  queue.push(job);
  drain();
}
function sayTest(){
  beep(false);playHorn();
  say(testPhrase(settings.tts_language),settings.tts_language);
}
function enqueue(job){
  if(job?.type==='beep')beep(!!job.ignore);
  else if(job?.type==='horn')playHorn();
  else if(job?.type==='tts')say(job.text,job.language);
}

/* ---------- event announcements --------------------------------------- */
function practiceAnnouncement(e){
  if(!settings.announce_practice_lap||e.source!=='practice'||!e.result?.accepted||e.result.origin)return;
  const lap=Number(e.result.lap_ms);
  if(!Number.isFinite(lap)||lap<=0)return;
  const language=canonicalTtsLanguage(settings.tts_language);
  const name=String(e.result.driver?.tts_name||'').trim()||'Transponder '+String(e.transponder_id);
  say(practiceLapText(name,lap,language),language);
}
function bestAnnouncement(e){
  const name=ttsName(e);
  if(!name)return;
  const language=canonicalTtsLanguage(settings.tts_language);
  say(bestLapText(name,e.lap_ms,language),language);
}
function processEvents(race,activeEvent){
  const sid=race.session_id;
  if(sid!==sessionId){sessionId=sid;pendingBest=null;}
  raceCfg=race.cfg||raceCfg||{};
  raceActive=['live','countdown','paused'].includes(race.status);
  const practice=activeEvent&&activeEvent.mode==='practice';
  const staggered=raceCfg.start_mode==='staggered';
  const language=canonicalTtsLanguage(settings.tts_language);
  const en=isEnglish(language);
  for(const e of race.events||[]){
    if(!Number.isFinite(e.id)||e.id<=lastEvent)continue;
    lastEvent=e.id;
    if(practice)continue;
    if(raceCfg.sound===0||raceCfg.sound===false)continue;
    const name=ttsName(e),pos=settings.announce_position_mode,best=settings.announce_best_lap_mode;
    const livePosition=!staggered&&pos!=='off';
    if(e.kind==='countdown'&&settings.sound_countdown){
      countdownTone(e.value);
      say(countdownWords(e.value,language),language);
    }else if(e.kind==='go'&&settings.sound_countdown&&e.horn!==false)playHorn();
    else if(e.kind==='stagger_call'&&settings.announce_driver&&name)say(name,language);
    else if(e.kind==='driver_passing'&&name){
      if(e.origin){
        if(staggered&&raceCfg.stagger_mode!=='auto')say(name,language);
        continue;
      }
      if(e.finished||e.last_lap)continue;
      const parts=[];
      if(e.position&&pos==='passing'&&livePosition)parts.push((en?'position ':'posisi ')+e.position);
      if(settings.announce_lap&&!e.origin)parts.push('lap '+e.lap);
      if(parts.length)say(name+' '+parts.join(' '),language);
    }
    else if(e.kind==='position_change'&&livePosition&&pos==='changed'&&name){
      say(`${name} ${en?'position':'posisi'} ${e.position}`,language);
    }
    else if(e.kind==='best_lap'){
      if(best==='immediate')bestAnnouncement(e);
      else if(best==='interval')pendingBest=e;
    }else if(e.kind==='lap'){
      if(pendingBest&&best==='interval'&&e.global_lap>0&&e.global_lap%settings.announce_best_lap_every===0){
        bestAnnouncement(pendingBest);pendingBest=null;
      }
    }else if(e.kind==='last_lap'&&settings.announce_last_lap&&name){
      const where=livePosition&&e.position?(en?' position ':' posisi ')+e.position:'';
      say(`${name}${where} ${en?'last lap':'lap terakhir'}`,language);
    }else if(e.kind==='driver_finish'&&settings.announce_finish&&name){
      say(en?`${name} finished`:`${name} finis`,language);
    }else if(e.kind==='time_up'&&settings.announce_time_up){
      if(en)say(name?`${name} time is up`:'Time is up',language);
      else say(name?`${name} waktu habis`:'Waktu habis',language);
    }else if(e.kind==='time_remaining'&&settings.announce_remaining_scope!=='off'){
      if(staggered&&settings.announce_remaining_scope==='first'&&!e.first_started)continue;
      const words=remainingWords(e.threshold_ms??e.remaining_ms,language);
      if(en)say(`${name?name+' ':''}${words} remaining`,language);
      else say(`${name?name+' ':''}sisa ${words}`,language);
    }else if(e.kind==='finish'&&settings.announce_finish){
      say(en?'Race finished':'Balapan selesai',language);
      for(const row of e.results||[]){
        if(ttsName(row)&&row.position){
          say(`${ttsName(row)} ${en?'position':'posisi'} ${row.position}`,language);
        }
      }
    }
  }
}

/* ---------- settings UI and Piper voice management -------------------- */
function configuredVoiceMap(){
  const map=(settings.tts_voice_map&&typeof settings.tts_voice_map==='object')?settings.tts_voice_map:{};
  return {
    'id-ID':String(map['id-ID']||map.id||'').trim(),
    'en-US':String(map['en-US']||map.en||'').trim()
  };
}
function activeTtsLanguage(){
  const select=$('soundLanguage');
  return canonicalTtsLanguage(select?select.value:settings.tts_language);
}
function voicesFor(language){
  const lang=canonicalTtsLanguage(language);
  if(piperStatus&&piperStatus.languages&&piperStatus.languages[lang]){
    return piperStatus.languages[lang].voices||[];
  }
  const all=(piperStatus&&Array.isArray(piperStatus.voices))?piperStatus.voices:[];
  return all.filter(voice=>canonicalTtsLanguage(voice.language)===lang);
}
function selectedVoiceFor(language){
  const lang=canonicalTtsLanguage(language);
  const voices=voicesFor(lang);
  const map=configuredVoiceMap();
  if(map[lang]&&voices.some(voice=>voice.id===map[lang]))return map[lang];
  const effective=piperStatus&&piperStatus.selected&&piperStatus.selected[lang];
  if(effective&&voices.some(voice=>voice.id===effective))return effective;
  return voices[0]?voices[0].id:'';
}
function renderPiperStatus(){
  const status=$('piperStatus');if(!status)return;
  if(!piperStatus){
    status.textContent='Status Piper tidak tersedia';
    return;
  }
  const runtime=piperStatus.runtime||{};
  if(!runtime.available){
    status.textContent='Piper belum terpasang';
    return;
  }
  const count=Array.isArray(piperStatus.voices)?piperStatus.voices.length:0;
  status.textContent='Piper siap · '+count+' voice';
}
function renderPiperVoices(){
  const select=$('soundVoice');
  if(select){
    const language=activeTtsLanguage();
    const voices=voicesFor(language);
    if(typeof select.replaceChildren==='function')select.replaceChildren();
    const add=(value,label)=>{
      const option=document.createElement('option');
      option.value=value;option.textContent=label;
      if(typeof select.appendChild==='function')select.appendChild(option);
    };
    if(!voices.length)add('','Belum ada voice Piper untuk bahasa ini');
    else voices.forEach(voice=>add(voice.id,voice.name+' · '+(voice.language_name||voice.language||'')));
    select.value=voices.length?selectedVoiceFor(language):'';
    select.disabled=!voices.length;
  }
  renderPiperStatus();
  const list=$('piperVoiceList');
  if(list){
    const payload=piperStatus&&Array.isArray(piperStatus.voices)?piperStatus.voices:[];
    if(!payload.length){
      list.innerHTML='<p class="note">Belum ada voice Piper. Tambahkan pasangan file .onnx dan .onnx.json.</p>';
      return;
    }
    const map=configuredVoiceMap();
    const html=[];
    for(const language of ['id-ID','en-US']){
      const voices=payload.filter(voice=>canonicalTtsLanguage(voice.language)===language);
      if(!voices.length)continue;
      html.push('<div class="piper-group"><div class="piper-group-title">'+escapeHtml(language)+'</div>');
      for(const voice of voices){
        const active=(map[language]||selectedVoiceFor(language))===voice.id;
        const size=Number(voice.size||0);
        const sizeText=size>=1048576?(size/1048576).toFixed(1)+' MB':Math.max(1,Math.round(size/1024))+' KB';
        const rate=voice.sample_rate?(' · '+voice.sample_rate+' Hz'):'';
        html.push('<div class="piper-row" data-voice-id="'+escapeHtml(voice.id)+'">'+
          '<span class="piper-name">'+escapeHtml(voice.name)+'</span>'+
          '<span class="note">'+escapeHtml(sizeText+rate)+'</span>'+
          (active?'<span class="chip">Aktif</span>':'')+
          '<button class="btn sm" type="button" data-voice-preview="'+escapeHtml(voice.id)+'">Tes</button>'+
          '<button class="btn sm danger" type="button" data-voice-delete="'+escapeHtml(voice.id)+'">Hapus</button>'+
          '</div>');
      }
      html.push('</div>');
    }
    list.innerHTML=html.join('');
  }
}
async function refreshPiperStatus(){
  try{
    const status=await api('/api/tts/status');
    piperStatus=(status&&Array.isArray(status.voices))?status:null;
  }catch(_){
    piperStatus=null;
  }
  renderPiperVoices();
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
  renderPiperVoices();
  formState();
}
async function load(){
  try{
    const r=await api('/api/sound/settings'),saved=(r&&r.settings)||{};
    settings=Object.assign(settings,saved);
    if(!saved.announce_position_mode)settings.announce_position_mode=saved.announce_position_change?'changed':'off';
    if(!saved.announce_best_lap_mode)settings.announce_best_lap_mode=saved.announce_best_lap?'interval':'off';
    if(!settings.tts_voice_map||typeof settings.tts_voice_map!=='object')settings.tts_voice_map={};
    settings.tts_language=canonicalTtsLanguage(settings.tts_language);
    invalidateTtsCache();
  }catch(e){
    setText('soundSaved','Gagal memuat pengaturan');
  }
  await refreshPiperStatus();
  renderSettings();
  setText('soundSaved','tersimpan');
}
let saveChain=Promise.resolve();
function save(){
  formState();
  const n=Number($('soundBestEvery')?.value),rate=Number($('soundRate')?.value),volume=Number($('soundVolume')?.value),beepMs=Number($('soundBeepMs')?.value);
  if(!Number.isInteger(n)||n<1||n>999||!Number.isFinite(rate)||rate<.5||rate>2||!Number.isInteger(beepMs)||beepMs<20||beepMs>300){
    setText('soundSaved','Periksa interval, durasi beep, dan kecepatan suara');return;
  }
  const body={sound_passing:true,sound_ignore:true,sound_countdown:$('soundCountdown')?.checked,
    horn_enabled:$('hornEnabled')?.checked,horn_file:settings.horn_file,
    announce_driver:$('soundDriver')?.checked,announce_practice_lap:$('soundPracticeLap')?.checked,
    announce_position_mode:$('soundPositionMode')?.value,
    announce_position_change:$('soundPositionMode')?.value==='changed',announce_lap:$('soundLap')?.checked,
    announce_best_lap_mode:$('soundBestMode')?.value,announce_best_lap:$('soundBestMode')?.value!=='off',
    announce_best_lap_every:n,announce_last_lap:$('soundLastLap')?.checked,announce_finish:$('soundFinish')?.checked,
    announce_time_up:$('soundTimeUp')?.checked,announce_remaining_scope:$('soundRemainingScope')?.value,
    tts_rate:rate,tts_voice_map:configuredVoiceMap(),tts_language:activeTtsLanguage(),
    beep_volume:volume,beep_duration_ms:beepMs};
  setText('soundSaved','menyimpan…');
  saveChain=saveChain.then(async()=>{
    try{
      await api('/api/settings',body);
      settings={...settings,...body};
      invalidateTtsCache();
      setText('soundSaved','tersimpan');
      renderPiperVoices();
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
  const language=activeTtsLanguage(),voiceId=String(select.value||'');
  try{
    const result=await api('/api/tts/voice',{language,voice:voiceId});
    const map=configuredVoiceMap();map[language]=voiceId;
    settings.tts_voice_map=map;
    if(result&&Array.isArray(result.voices))piperStatus=result;
    invalidateTtsCache();
    setText('soundSaved','tersimpan');
    renderPiperVoices();
  }catch(e){
    setText('soundSaved','Gagal: '+e.message);
  }
}
function setPiperMessage(text){
  setText('piperMessage',text);
}
async function uploadVoicePart(uploadId,kind,file){
  if(typeof window.fetch!=='function')throw new Error('Unggah voice membutuhkan layanan lokal.');
  const query=new URLSearchParams({upload_id:uploadId,kind,name:file.name}).toString();
  const response=await window.fetch(ttsUrl('/api/tts/voices/upload/part?'+query),{
    method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file
  });
  let data={};try{data=await response.json();}catch(_){}
  if(!response.ok||data.ok===false)throw new Error(data.error||('Unggah gagal ('+response.status+')'));
  return data;
}
async function uploadVoiceFiles(){
  const modelInput=$('piperModelFile'),configInput=$('piperConfigFile');
  const modelFile=modelInput&&modelInput.files&&modelInput.files[0];
  const configFile=configInput&&configInput.files&&configInput.files[0];
  if(!modelFile||!configFile){setPiperMessage('Pilih file .onnx dan .onnx.json terlebih dahulu');return;}
  if(!/\.onnx$/i.test(modelFile.name)){setPiperMessage('File model harus berekstensi .onnx');return;}
  if(!/\.onnx\.json$/i.test(configFile.name)){setPiperMessage('File konfigurasi harus berekstensi .onnx.json');return;}
  if(configFile.name!==modelFile.name+'.json'){
    setPiperMessage('Nama file .onnx dan .onnx.json harus sama');return;
  }
  let uploadId='';
  try{
    setPiperMessage('Mengunggah voice Piper…');
    const start=await api('/api/tts/voices/upload/start',{});
    uploadId=String(start&&start.upload_id||'');
    if(!uploadId)throw new Error('ID unggahan tidak diterima');
    await uploadVoicePart(uploadId,'model',modelFile);
    await uploadVoicePart(uploadId,'config',configFile);
    const result=await api('/api/tts/voices/upload/finish',{upload_id:uploadId});
    uploadId='';
    if(result&&Array.isArray(result.voices))piperStatus=result;
    invalidateTtsCache();
    if(modelInput)modelInput.value='';
    if(configInput)configInput.value='';
    renderPiperVoices();
    const voiceName=result&&result.voice&&result.voice.name?result.voice.name:'';
    setPiperMessage(voiceName?'Voice Piper ditambahkan: '+voiceName:'Voice Piper ditambahkan');
  }catch(e){
    if(uploadId){try{await api('/api/tts/voices/upload/cancel',{upload_id:uploadId});}catch(_){}}
    setPiperMessage('Gagal menambah voice: '+(e&&e.message?e.message:String(e)));
  }
}
async function deleteVoice(voiceId){
  const voice=(piperStatus&&piperStatus.voices||[]).find(item=>item.id===voiceId);
  const name=voice?voice.name:voiceId;
  if(window.YurLapsUI&&typeof window.YurLapsUI.confirm==='function'){
    let confirmed=false;
    try{confirmed=await window.YurLapsUI.confirm('Hapus voice Piper "'+name+'"?');}catch(_){confirmed=false;}
    if(!confirmed)return;
  }
  try{
    const result=await api('/api/tts/voices/delete',{voice_id:voiceId});
    if(result&&Array.isArray(result.voices))piperStatus=result;
    invalidateTtsCache();
    const map=configuredVoiceMap();
    if(map['id-ID']===voiceId)map['id-ID']='';
    if(map['en-US']===voiceId)map['en-US']='';
    settings.tts_voice_map=map;
    renderPiperVoices();
    setPiperMessage('Voice Piper dihapus');
  }catch(e){
    setPiperMessage('Gagal menghapus voice: '+(e&&e.message?e.message:String(e)));
  }
}
async function previewVoice(voice){
  if(!voice)return;
  const language=canonicalTtsLanguage(voice.language);
  const text=testPhrase(language);
  try{
    if(typeof window.fetch!=='function')throw new Error('audio unavailable');
    const blob=await fetchPiperBlob({text,language,rate:1},voice.id);
    if(!(window.URL&&typeof window.URL.createObjectURL==='function')||typeof window.Audio!=='function')throw new Error('audio unavailable');
    const url=window.URL.createObjectURL(blob);
    const player=new window.Audio(url);
    player.volume=1;
    const clean=()=>{try{if(window.URL&&window.URL.revokeObjectURL)window.URL.revokeObjectURL(url);}catch(_){}};
    player.onended=clean;
    player.onerror=()=>{clean();previewFallback(text,language);};
    try{
      const played=player.play();
      if(played&&typeof played.catch==='function')played.catch(()=>{clean();previewFallback(text,language);});
    }catch(_){clean();previewFallback(text,language);}
    setPiperMessage('Memutar tes voice: '+voice.name);
  }catch(e){
    previewFallback(text,language);
  }
}
function previewFallback(text,language){
  const synth=window.speechSynthesis,Utterance=window.SpeechSynthesisUtterance;
  if(!synth||!Utterance){setPiperMessage('Gagal memutar tes voice');return;}
  try{
    const utterance=new Utterance(text);
    utterance.lang=canonicalTtsLanguage(language);
    const voice=pickBrowserVoice(language);
    if(voice)utterance.voice=voice;
    synth.speak(utterance);
    setPiperMessage('Piper gagal; tes memakai suara browser');
  }catch(_){setPiperMessage('Gagal memutar tes voice');}
}

renderPiperVoices();
['soundCountdown','hornEnabled','soundDriver','soundPracticeLap','soundPositionMode','soundLap','soundBestMode','soundLastLap','soundFinish','soundBestEvery','soundTimeUp','soundRemainingScope','soundLanguage','soundRate','soundVolume','soundBeepMs'].forEach(id=>{
  const el=$(id);if(el&&el.addEventListener)el.addEventListener('change',save);
});
const soundVoiceSelect=$('soundVoice');
if(soundVoiceSelect&&soundVoiceSelect.addEventListener)soundVoiceSelect.addEventListener('change',saveSelectedVoice);
const soundLanguageSelect=$('soundLanguage');
if(soundLanguageSelect&&soundLanguageSelect.addEventListener)soundLanguageSelect.addEventListener('change',()=>renderPiperVoices());
const soundTest=$('soundTest');
if(soundTest&&soundTest.addEventListener)soundTest.addEventListener('click',sayTest);
const piperUploadBtn=$('piperUploadBtn');
if(piperUploadBtn&&piperUploadBtn.addEventListener)piperUploadBtn.addEventListener('click',uploadVoiceFiles);
const piperVoiceList=$('piperVoiceList');
if(piperVoiceList&&piperVoiceList.addEventListener){
  piperVoiceList.addEventListener('click',async event=>{
    const target=event.target;
    const button=target&&target.closest?target.closest('button[data-voice-preview],button[data-voice-delete]'):null;
    if(!button)return;
    const preview=button.getAttribute('data-voice-preview');
    if(preview){
      const voice=(piperStatus&&piperStatus.voices||[]).find(item=>item.id===preview);
      await previewVoice(voice||{id:preview,language:'id-ID',name:preview});
      return;
    }
    const remove=button.getAttribute('data-voice-delete');
    if(remove)await deleteVoice(remove);
  });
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
if(window.speechSynthesis)window.speechSynthesis.onvoiceschanged=renderPiperVoices;
const token=new URLSearchParams(window.location.search).get('t');
const source=new EventSource('/api/events'+(token?'?t='+encodeURIComponent(token):''));
source.onmessage=ev=>{try{const e=JSON.parse(ev.data);if(e.kind==='race_passing'){
  if(!raceActive||(raceCfg.sound!==0&&raceCfg.sound!==false))beep(!e.result?.diterima);
  practiceAnnouncement(e);
}else if(e.kind==='event_practice_end'){
  if(e.auto!==false&&settings.announce_time_up){
    const language=canonicalTtsLanguage(settings.tts_language);
    say(practiceEndPhrase(language),language);
  }
}}catch(_){}};
let ready=false;
const poll=async()=>{
  if(pollBusy)return;pollBusy=true;
  try{
    const r=await api('/api/race/state');const race=r.race||{};
    if(!ready){sessionId=race.session_id;lastEvent=Math.max(0,...(race.events||[]).map(e=>e.id));ready=true;}
    else processEvents(race,r.active_event);
  }catch(_){}finally{pollBusy=false;}
};
window.YurLapsSound={enqueue,say,sayTest,load,processEvents,refreshPiperStatus,previewVoice};
window.YurLapsEvents={race:(race,activeEvent)=>{if(ready)processEvents(race,activeEvent);}};
load().then(poll);
setInterval(poll,250);
})();
