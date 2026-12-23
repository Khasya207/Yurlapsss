/* Passing beeps are immediate. TTS uses a separate FIFO queue. */
(function(){
'use strict';
const api=window.YurLapsUI.api;
const $=id=>document.getElementById(id);
const queue=[];
let speaking=false,audio=null,hornAudio=null,sessionId=null,lastEvent=0,pendingBest=null,pollBusy=false,raceCfg={},raceActive=false;
let speechToken=0,speechLimit=0,speechStartedAt=0,speechFinish=null,speechGuard=null,speechEndTimer=null;
let settings={sound_passing:true,sound_ignore:true,sound_countdown:true,announce_driver:false,announce_practice_lap:true,
  announce_position_mode:'off',announce_lap:false,announce_best_lap_mode:'off',announce_best_lap_every:3,
  announce_last_lap:false,announce_finish:true,announce_time_up:true,announce_remaining_scope:'off',
  tts_rate:1,tts_voice:'',tts_language:'id-ID',beep_volume:.6,beep_duration_ms:80,
  horn_enabled:true,horn_file:'builtin'};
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
  // Short WebAudio tones stay aligned with the one-second countdown even when
  // speech synthesis is busy. The spoken number remains queued separately.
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
function speechMs(text){
  const rate=Math.max(.5,Math.min(2,Number(settings.tts_rate)||1));
  return Math.max(5000,Math.min(60000,4000+String(text||'').length*240/rate));
}
function clearSpeechTimers(){
  clearTimeout(speechGuard);speechGuard=null;
  clearTimeout(speechEndTimer);speechEndTimer=null;
}
function drain(){
  if(speaking||!queue.length)return;
  const text=queue.shift();
  const synth=window.speechSynthesis,Utterance=window.SpeechSynthesisUtterance;
  if(!synth||!Utterance){setTimeout(drain,0);return;}
  speaking=true;
  const token=++speechToken;
  const limit=speechMs(text);
  speechLimit=limit;speechStartedAt=Date.now();
  let finished=false,started=false,retried=false;
  const utterance=new Utterance(text);
  utterance.lang=settings.tts_language;utterance.rate=settings.tts_rate;
  try{
    const voices=synth.getVoices?synth.getVoices():[];
    const voice=(voices||[]).find(v=>v.name===settings.tts_voice);
    if(voice)utterance.voice=voice;
  }catch(_){}
  const finish=reason=>{
    if(finished||token!==speechToken)return;
    finished=true;
    clearSpeechTimers();
    if(speechFinish===finish)speechFinish=null;
    if(reason==='timeout'||reason==='error'){
      try{if(reason==='timeout')synth.cancel();}catch(_){}
    }
    speaking=false;
    drain();
  };
  speechFinish=finish;
  utterance.onstart=()=>{started=true;};
  utterance.onend=()=>finish('end');
  utterance.onerror=()=>finish('error');
  try{
    if(synth.paused&&synth.resume)synth.resume();
    synth.speak(utterance);
  }catch(_){finish('error');return;}
  speechGuard=setTimeout(()=>{
    if(finished||token!==speechToken)return;
    if(synth.paused&&synth.resume){try{synth.resume();}catch(_){}}
    if(started||synth.speaking)return;
    if(!retried){
      retried=true;
      try{synth.speak(utterance);}catch(_){finish('error');return;}
      speechGuard=setTimeout(()=>{
        if(finished||token!==speechToken)return;
        if(!started&&!synth.speaking){try{synth.cancel();}catch(_){}
          finish('timeout');}
      },1800);
    }
  },1200);
  speechEndTimer=setTimeout(()=>{
    if(finished||token!==speechToken)return;
    try{synth.cancel();}catch(_){}
    finish('timeout');
  },limit);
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
function say(text){if(text){queue.push(String(text));drain();}}
function enqueue(job){
  if(job?.type==='beep')beep(!!job.ignore);
  else if(job?.type==='horn')playHorn();
  else if(job?.type==='tts')say(job.text);
}
function ttsName(e){return String(e.tts_name||'').trim();}
function practiceAnnouncement(e){
  if(!settings.announce_practice_lap||e.source!=='practice'||!e.result?.accepted||e.result.origin)return;
  const lap=Number(e.result.lap_ms);
  if(!Number.isFinite(lap)||lap<=0)return;
  const name=String(e.result.driver?.tts_name||'').trim()||'Transponder '+String(e.transponder_id);
  const time=(lap/1000).toFixed(3);
  say(name+' lap '+(settings.tts_language.startsWith('id')?time.replace('.',',')+' detik':time+' seconds'));
}
function bestAnnouncement(e){if(ttsName(e))say(`${ttsName(e)} best lap ${(Number(e.lap_ms)/1000).toFixed(3)}`);}
function remainingWords(threshold){
  const ms=Number(threshold);
  if(settings.tts_language.startsWith('id')){
    if(ms>=60000)return Math.round(ms/60000)+' menit';
    return Math.round(ms/1000)+' detik';
  }
  if(ms>=60000)return Math.round(ms/60000)+(Math.round(ms/60000)===1?' minute':' minutes');
  return Math.round(ms/1000)+(Math.round(ms/1000)===1?' second':' seconds');
}
function processEvents(race,activeEvent){
  const sid=race.session_id;
  if(sid!==sessionId){sessionId=sid;pendingBest=null;}
  raceCfg=race.cfg||raceCfg||{};
  raceActive=['live','countdown','paused'].includes(race.status);
  const practice=activeEvent&&activeEvent.mode==='practice';
  const staggered=raceCfg.start_mode==='staggered';
  // IDs are monotonic for the engine lifetime, even across Reset. Never reset
  // this cursor while iterating old events or announcements would replay.
  for(const e of race.events||[]){
    if(!Number.isFinite(e.id)||e.id<=lastEvent)continue;
    lastEvent=e.id;
    // Event practice reuses the timing engine, but its laps never become race
    // announcements. Practice beeps and lap TTS arrive through the dedicated
    // practice snapshot and SSE stream instead.
    if(practice)continue;
    // Per-preset master switch. Keep the event cursor above so re-enabling
    // later never replays old announcements.
    if(raceCfg.sound===0||raceCfg.sound===false)continue;
    const name=ttsName(e),pos=settings.announce_position_mode,best=settings.announce_best_lap_mode;
    const livePosition=!staggered&&pos!=='off';
    if(e.kind==='countdown'&&settings.sound_countdown){countdownTone(e.value);const words=['nol','satu','dua','tiga','empat','lima','enam','tujuh','delapan','sembilan','sepuluh'];say(settings.tts_language.startsWith('id')?(words[e.value]||String(e.value)):String(e.value));}
    else if(e.kind==='go'&&settings.sound_countdown&&e.horn!==false)playHorn();
    else if(e.kind==='stagger_call'&&settings.announce_driver&&name)say(name);
    else if(e.kind==='driver_passing'&&name){
      if(e.origin){
        // Grid: the passing only opens the clock, so beep is enough.
        // Staggered manual: the driver has not been called yet.
        // Staggered auto: the trigger already called the name.
        if(staggered&&raceCfg.stagger_mode!=='auto')say(name);
        continue;
      }
      if(e.finished||e.last_lap)continue;
      const parts=[];
      // `changed` is announced by the separate position_change event, so a
      // single passing cannot produce the same position announcement twice.
      if(e.position&&pos==='passing'&&livePosition)parts.push('posisi '+e.position);
      if(settings.announce_lap&&!e.origin)parts.push('lap '+e.lap);
      if(parts.length)say(name+' '+parts.join(' '));
    }
    else if(e.kind==='position_change'&&livePosition&&pos==='changed'&&name){
      say(`${name} posisi ${e.position}`);
    }
    else if(e.kind==='best_lap'){
      if(best==='immediate')bestAnnouncement(e);
      else if(best==='interval')pendingBest=e;
    }else if(e.kind==='lap'){
      if(pendingBest&&best==='interval'&&e.global_lap>0&&e.global_lap%settings.announce_best_lap_every===0){bestAnnouncement(pendingBest);pendingBest=null;}
    }else if(e.kind==='last_lap'&&settings.announce_last_lap&&name){
      say(`${name}${livePosition&&e.position?' posisi '+e.position:''} last lap`);
    }else if(e.kind==='driver_finish'&&settings.announce_finish&&name){
      // The packet can arrive after another packet with an earlier decoder
      // timestamp. Its live position is provisional; announce final positions
      // once from the session-level `finish` event below.
      say(`${name} finish`);
    }else if(e.kind==='time_up'&&settings.announce_time_up){
      say(name?`${name} waktu habis`:'Waktu habis');
    }else if(e.kind==='time_remaining'&&settings.announce_remaining_scope!=='off'){
      if(staggered&&settings.announce_remaining_scope==='first'&&!e.first_started)continue;
      const words=remainingWords(e.threshold_ms??e.remaining_ms);
      say(`${name?name+' ':''}sisa ${words}`);
    }else if(e.kind==='finish'&&settings.announce_finish){
      say('Race selesai');
      for(const row of e.results||[])if(ttsName(row)&&row.position)say(`${ttsName(row)} posisi ${row.position}`);
    }
  }
}
function formState(){
  $('soundBestEveryField').hidden=$('soundBestMode').value!=='interval';
}
function refreshVoices(){
  const select=$('soundVoice');if(!select)return;
  select.replaceChildren();
  const add=(value,label)=>{const option=document.createElement('option');option.value=value;option.textContent=label;select.appendChild(option);};
  add('','Suara perangkat (default)');
  if(window.speechSynthesis)speechSynthesis.getVoices().forEach(v=>add(v.name,v.name+' · '+v.lang));
  select.value=settings.tts_voice;
}
function renderSettings(){
  const checks={soundCountdown:'sound_countdown',soundDriver:'announce_driver',soundPracticeLap:'announce_practice_lap',soundLap:'announce_lap',soundLastLap:'announce_last_lap',soundFinish:'announce_finish',soundTimeUp:'announce_time_up'};
  Object.entries(checks).forEach(([id,key])=>$(id).checked=!!settings[key]);
  $('soundPositionMode').value=settings.announce_position_mode;
  $('soundBestMode').value=settings.announce_best_lap_mode;
  $('soundBestEvery').value=settings.announce_best_lap_every;
  $('soundRemainingScope').value=settings.announce_remaining_scope;
  $('soundRate').value=settings.tts_rate;$('soundLanguage').value=settings.tts_language;$('soundVolume').value=settings.beep_volume;
  $('soundBeepMs').value=settings.beep_duration_ms||80;
  $('hornEnabled').checked=!!settings.horn_enabled;
  $('hornFileName').textContent=settings.horn_file==='custom'?'Horn MP3 kustom tersimpan':'Horn bawaan YurLaps';
  refreshVoices();formState();
}
async function load(){
  try{
    const r=await api('/api/sound/settings'),saved=r.settings||{};
    settings=Object.assign(settings,saved);
    if(!saved.announce_position_mode)settings.announce_position_mode=saved.announce_position_change?'changed':'off';
    if(!saved.announce_best_lap_mode)settings.announce_best_lap_mode=saved.announce_best_lap?'interval':'off';
    renderSettings();$('soundSaved').textContent='tersimpan';
  }catch(e){$('soundSaved').textContent='Gagal memuat pengaturan';}
}
let saveChain=Promise.resolve();
function save(){
  formState();
  const n=Number($('soundBestEvery').value),rate=Number($('soundRate').value),volume=Number($('soundVolume').value),beepMs=Number($('soundBeepMs').value);
  if(!Number.isInteger(n)||n<1||n>999||!Number.isFinite(rate)||rate<.5||rate>2||!Number.isInteger(beepMs)||beepMs<20||beepMs>300){$('soundSaved').textContent='Periksa interval, durasi beep, dan kecepatan suara';return;}
  const body={sound_passing:true,sound_ignore:true,sound_countdown:$('soundCountdown').checked,
    horn_enabled:$('hornEnabled').checked,horn_file:settings.horn_file,
    announce_driver:$('soundDriver').checked,announce_practice_lap:$('soundPracticeLap').checked,announce_position_mode:$('soundPositionMode').value,
    announce_position_change:$('soundPositionMode').value==='changed',announce_lap:$('soundLap').checked,
    announce_best_lap_mode:$('soundBestMode').value,announce_best_lap:$('soundBestMode').value!=='off',
    announce_best_lap_every:n,announce_last_lap:$('soundLastLap').checked,announce_finish:$('soundFinish').checked,
    announce_time_up:$('soundTimeUp').checked,announce_remaining_scope:$('soundRemainingScope').value,
    tts_rate:rate,tts_voice:$('soundVoice').value,tts_language:$('soundLanguage').value,beep_volume:volume,beep_duration_ms:beepMs};
  $('soundSaved').textContent='menyimpan…';
  saveChain=saveChain.then(async()=>{try{await api('/api/settings',body);settings={...settings,...body};pendingBest=null;$('soundSaved').textContent='tersimpan';}catch(e){$('soundSaved').textContent='Gagal: '+e.message;}});
}
['soundCountdown','hornEnabled','soundDriver','soundPracticeLap','soundPositionMode','soundLap','soundBestMode','soundLastLap','soundFinish','soundBestEvery','soundTimeUp','soundRemainingScope','soundLanguage','soundRate','soundVoice','soundVolume','soundBeepMs'].forEach(id=>$(id).addEventListener('change',save));
$('soundTest').addEventListener('click',()=>{beep(false);playHorn();say('Tes suara YurLaps');});
$('hornBuiltin').addEventListener('click',()=>{settings.horn_file='builtin';save();renderSettings();});
$('hornFile').addEventListener('change',async()=>{
  const file=$('hornFile').files[0];if(!file)return;
  if(!/\.mp3$/i.test(file.name)){ $('hornFileName').textContent='Pilih file MP3'; return; }
  if(file.size>5*1024*1024){ $('hornFileName').textContent='Ukuran maksimal 5 MB'; return; }
  const reader=new FileReader();reader.onload=async()=>{try{
    $('hornFileName').textContent='Mengunggah…';
    const b64=String(reader.result).split(',')[1]||'';
    await api('/api/sound/horn/upload',{data:b64,name:file.name});
    settings.horn_file='custom';renderSettings();$('soundSaved').textContent='Horn tersimpan';
  }catch(e){$('hornFileName').textContent='Gagal: '+e.message;}};reader.readAsDataURL(file);
});
const unlock=()=>{const c=audioContext();$('soundAudioState').textContent=c?'Audio mengikuti output perangkat aktif. Beep setiap passing, TTS bergantian.':'Audio Web tidak tersedia pada perangkat ini.';
  const synth=window.speechSynthesis;
  if(synth){try{if(synth.paused&&synth.resume)synth.resume();}catch(_){}}
  if(!speaking&&queue.length)drain();};
document.addEventListener('pointerdown',unlock,{once:true});document.addEventListener('keydown',unlock,{once:true});
document.addEventListener('visibilitychange',()=>{
  if(document.hidden)return;
  const synth=window.speechSynthesis;
  if(synth){try{if(synth.paused&&synth.resume)synth.resume();}catch(_){}}
  if(!speaking&&queue.length)drain();
});
if(window.speechSynthesis)speechSynthesis.onvoiceschanged=refreshVoices;
const token=new URLSearchParams(window.location.search).get('t');
const source=new EventSource('/api/events'+(token?'?t='+encodeURIComponent(token):''));
source.onmessage=ev=>{try{const e=JSON.parse(ev.data);if(e.kind==='race_passing'){
  // Practice keeps its own beep; only a live race respects the preset mute.
  if(!raceActive||(raceCfg.sound!==0&&raceCfg.sound!==false))beep(!e.result?.diterima);
  practiceAnnouncement(e);}else if(e.kind==='event_practice_end'){
  // The backend already suppresses race announcements while practice runs.
  // Only the automatic deadline is spoken; a manual stop stays silent.
  if(e.auto !== false && settings.announce_time_up)
    say(e.message||'Waktu latihan habis');}}catch(_) {}};
// One warm-up snapshot avoids replaying already spoken events after reopening
// the window. Subsequent snapshots can be consumed by the main UI as well.
let ready=false;
const poll=async()=>{if(pollBusy)return;pollBusy=true;try{const r=await api('/api/race/state');const race=r.race||{};if(!ready){sessionId=race.session_id;lastEvent=Math.max(0,...(race.events||[]).map(e=>e.id));ready=true;}else processEvents(race,r.active_event);}catch(_){}finally{pollBusy=false;}};
window.YurLapsSound={enqueue,say,load,processEvents};
window.YurLapsEvents={race:(race,activeEvent)=>{if(ready)processEvents(race,activeEvent);}};
load().then(poll);setInterval(poll,250);
})();
