'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const root=path.join(__dirname,'../app/static');
function element(tag='div'){
 const el={tagName:String(tag).toUpperCase(),value:'',checked:false,hidden:false,disabled:false,textContent:'',
  style:{},dataset:{},options:[],handlers:{},attrs:{},className:'',__children:[],__parent:null,__html:'',__useChildren:false,
  addEventListener(k,fn){this.handlers[k]=fn;},
  setAttribute(k,v){this.attrs[k]=String(v);},getAttribute(k){return this.attrs[k];},
  hasAttribute(k){return Object.prototype.hasOwnProperty.call(this.attrs,k);},
  removeAttribute(k){delete this.attrs[k];},
  appendChild(child){
   if(!child)return child;
   if(child.__parent&&child.__parent!==this&&child.__parent.removeChild)child.__parent.removeChild(child);
   child.__parent=this;this.__children.push(child);this.__useChildren=true;return child;
  },
  removeChild(child){const i=this.__children.indexOf(child);if(i>=0){this.__children.splice(i,1);child.__parent=null;this.__useChildren=true;}return child;},
  replaceChildren(...kids){this.__children=[];this.__useChildren=true;kids.forEach(k=>this.appendChild(k));},
  remove(){if(this.__parent)this.__parent.removeChild(this);},
  querySelectorAll(sel){
   if(sel==='.row'||sel==='tr.row'||sel==='[data-uid]'){
    if(this.__useChildren)return this.__children.filter(c=>String(c.className||'').split(/\s+/).includes('row'));
    const html=String(this.__html||''),out=[];
    for(const m of html.matchAll(/<(?:tr|article|div)[^>]*class="([^"]*\brow\b[^"]*)"[^>]*data-uid="([^"]+)"/g)){
     const row=element('article');row.className=m[1];row.dataset.uid=m[2];out.push(row);
    }
    return out;
   }
   if(this.__useChildren){
    const cls=/^\.([A-Za-z0-9_-]+)$/.exec(sel);
    if(cls)return this.__children.filter(c=>String(c.className||'').split(/\s+/).includes(cls[1]));
   }
   return [];
  },
  querySelector(){return null;},focus(){},scrollIntoView(){},animate(){},
  getBoundingClientRect(){return {top:0,left:0,width:0,height:0,bottom:0,right:0};},
  classList:{
   add(...names){const set=new Set(String(el.className||'').split(/\s+/).filter(Boolean));names.forEach(n=>set.add(n));el.className=[...set].join(' ');},
   remove(...names){const set=new Set(String(el.className||'').split(/\s+/).filter(Boolean));names.forEach(n=>set.delete(n));el.className=[...set].join(' ');},
   toggle(name,force){const has=el.classList.contains(name),on=force===undefined?!has:!!force;if(on)el.classList.add(name);else el.classList.remove(name);return on;},
   contains(name){return String(el.className||'').split(/\s+/).includes(name);}
  }};
 Object.defineProperty(el,'innerHTML',{enumerable:true,configurable:true,
  get(){return el.__useChildren?el.__children.map(c=>c.outerHTML).join(''):el.__html;},
  set(v){el.__html=String(v);el.__children=[];el.__useChildren=false;}});
 Object.defineProperty(el,'outerHTML',{enumerable:true,configurable:true,
  get(){const cls=el.className?` class="${el.className}"`:'';const uid=el.dataset&&el.dataset.uid?` data-uid="${el.dataset.uid}"`:'';return `<${tag}${cls}${uid}>${el.innerHTML}</${tag}>`;}});
 return el;
}
function harness(settings={},options={}){
 const nodes=new Map(),intervals=[],spoken=[],tones=[],requests=[],sources=[];
 const get=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 class AC{constructor(){this.state='running';this.currentTime=0;this.destination={};}createOscillator(){const o={frequency:{value:0},connect(){},disconnect(){},start(){tones.push(o);},stop(){}};return o;}createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}}
 class ES{constructor(){sources.push(this);}}
 const context={console,URLSearchParams,Map,Set,Date,Promise,Number,Math,Error,SpeechSynthesisUtterance:class{constructor(text){this.text=text;}},EventSource:ES,
  document:{getElementById:get,createElement:element,addEventListener(){},querySelectorAll(){return [];}},setInterval(fn){intervals.push(fn);},setTimeout(fn){return 1;},clearInterval(){},clearTimeout(){}};
 context.window={location:{search:''},AudioContext:AC,SpeechSynthesisUtterance:context.SpeechSynthesisUtterance,speechSynthesis:{getVoices:()=>[{name:'Indo ID',lang:'id-ID'},{name:'English US',lang:'en-US'}],speak:u=>spoken.push(u)},YurLapsUI:{api:async(url,body)=>{requests.push([url,body]);return url==='/api/sound/settings'?{settings}:{race:{session_id:'warmup',events:[]}};}}};
 if(options.auth)context.window.YurLapsAuth=options.auth;
 context.speechSynthesis=context.window.speechSynthesis;
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'sounds.js'),'utf8'),context);
 const drain=()=>{let n=0;while(n<spoken.length){const utterance=spoken[n++];if(!utterance._ended){utterance._ended=true;utterance.onend();}}return spoken.map(u=>u.text);};
 return {context,nodes,get,intervals,spoken,tones,requests,sources,drain,sound:context.window.YurLapsSound};
}
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
function speechHarness(settings={}){
 let now=1000000,seq=0,timerId=0;
 const timers=new Map(),intervals=new Map(),nodes=new Map(),spoken=[],requests=[],sources=[],tones=[];
 const get=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 class AC{constructor(){this.state='running';this.currentTime=0;this.destination={};}createOscillator(){const o={frequency:{value:0},connect(){},disconnect(){},start(){tones.push(o);},stop(){}};return o;}createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}}
 class ES{constructor(){sources.push(this);}}
 const synth={speaking:false,pending:false,paused:false,spoken,cancelCalls:0,resumeCalls:0,onSpeak:null,
  getVoices(){return [{name:'Indo ID',lang:'id-ID'},{name:'English US',lang:'en-US'}];},
  speak(u){spoken.push(u);if(synth.onSpeak)synth.onSpeak(u);},
  cancel(){this.cancelCalls++;this.speaking=false;this.pending=false;},
  resume(){this.resumeCalls++;this.paused=false;}};
 const context={console,URLSearchParams,Map,Set,Promise,Number,Math,Error,String,Date:{now:()=>now},
  SpeechSynthesisUtterance:class{constructor(text){this.text=text;}},EventSource:ES,
  document:{getElementById:get,createElement:element,addEventListener(){},querySelectorAll(){return [];}},
  setTimeout(fn,delay){const id=++timerId;timers.set(id,{id,at:now+Math.max(0,Number(delay)||0),seq:seq++,fn});return id;},
  clearTimeout(id){timers.delete(id);},
  setInterval(fn,ms){const id=++timerId,every=Math.max(1,Number(ms)||1);intervals.set(id,{id,every,next:now+every,seq:seq++,fn});return id;},
  clearInterval(id){intervals.delete(id);}};
 context.window={location:{search:''},AudioContext:AC,SpeechSynthesisUtterance:context.SpeechSynthesisUtterance,speechSynthesis:synth,YurLapsUI:{api:async(url,body)=>{requests.push([url,body]);return url==='/api/sound/settings'?{settings}:{race:{session_id:'warmup',events:[]}};}}};
 context.speechSynthesis=synth;
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'sounds.js'),'utf8'),context);
 const advance=ms=>{
  const target=now+Math.max(0,Number(ms)||0);
  let guard=0;
  while(true){
   let due=null;
   for(const t of timers.values())if(t.at<=target&&(!due||t.at<due.at||(t.at===due.at&&t.seq<due.seq)))due={kind:'timeout',ref:t,at:t.at,seq:t.seq};
   for(const it of intervals.values())if(it.next<=target&&(!due||it.next<due.at||(it.next===due.at&&it.seq<due.seq)))due={kind:'interval',ref:it,at:it.next,seq:it.seq};
   if(!due)break;
   now=Math.max(now,due.at);
   if(due.kind==='timeout'){timers.delete(due.ref.id);due.ref.fn();}
   else{due.ref.next=now+due.ref.every;due.ref.fn();}
   if(++guard>5000)throw new Error('timer loop');
  }
  now=target;
 };
 return {context,nodes,get,synth,spoken,requests,sources,tones,timers,intervals,advance,now:()=>now,sound:context.window.YurLapsSound};
}
test('TTS FIFO does not delay simultaneous passing beeps; raw event never doubles beep',async()=>{
 const h=harness();await settle();h.sound.say('Irul lap 1');h.sound.say('Budi lap 1');assert.equal(h.spoken.length,1);
 const send=e=>h.sources[0].onmessage({data:JSON.stringify(e)});
 send({kind:'race_passing',result:{diterima:true}});send({kind:'race_passing',result:{diterima:false}});send({kind:'passing'});
 assert.equal(h.tones.length,2);assert.equal(h.tones[0].frequency.value,1450);assert.equal(h.tones[1].frequency.value,520);
 assert.deepEqual(h.drain(),['Irul lap 1','Budi lap 1']);
});
test('repeated snapshots do not replay countdown, laps or finish',async()=>{
 const h=harness({tts_language:'en-US',announce_lap:true});await settle();
 const race={session_id:'one',events:[{id:1,kind:'countdown',value:5},{id:2,kind:'driver_passing',tts_name:'Irul',lap:1},{id:3,kind:'driver_finish',tts_name:'Irul',position:1}]};
 h.sound.processEvents(race);h.sound.processEvents(race);h.sound.processEvents(race);
 assert.deepEqual(h.drain(),['five','Irul lap one','Irul finished']);
 h.sound.processEvents({session_id:'two',events:[{id:4,kind:'countdown',value:3}]});assert.equal(h.drain().filter(x=>x==='three').length,1);
});
test('new global record is retained until Nth global lap even when that lap is not best',async()=>{
 const h=harness({tts_language:'en-US',announce_best_lap_mode:'interval',announce_best_lap_every:3});await settle();
 const events=[{id:1,kind:'best_lap',tts_name:'Irul',lap_ms:10500,global_lap:1},{id:2,kind:'lap',global_lap:1},{id:3,kind:'lap',global_lap:2}];
 h.sound.processEvents({session_id:'one',events});assert.equal(h.spoken.length,0);
 events.push({id:4,kind:'lap',global_lap:3});h.sound.processEvents({session_id:'one',events});assert.deepEqual(h.drain(),['Irul best lap ten point five seconds']);
 events.push({id:5,kind:'lap',global_lap:6});h.sound.processEvents({session_id:'one',events});assert.equal(h.drain().length,1);
});
test('last lap and finish suppress normal lap speech and GO sounds a horn',async()=>{
 const h=harness({tts_language:'en-US',announce_lap:true,announce_last_lap:true});await settle();
 h.sound.processEvents({session_id:'one',events:[{id:1,kind:'go'},{id:2,kind:'last_lap',tts_name:'Irul'},{id:3,kind:'lap',tts_name:'Irul',lap:9,last_lap:true},{id:4,kind:'driver_finish',tts_name:'Irul'},{id:5,kind:'lap',tts_name:'Irul',lap:10,finished:true}]});
 assert.equal(h.tones.length,3);assert.deepEqual(h.drain(),['Irul last lap','Irul finished']);
});
test('position mode uses only crossing driver; missing TTS is never fabricated',async()=>{
 const h=harness({tts_language:'en-US',announce_position_mode:'passing'});await settle();
 h.sound.processEvents({session_id:'one',events:[{id:1,kind:'driver_passing',tts_name:'Irul',position:2},{id:2,kind:'position_change',tts_name:'Budi',position:3},{id:3,kind:'driver_finish',name:'Account without TTS',position:1}]});
 assert.deepEqual(h.drain(),['Irul position two']);
});
test('first passing announces only for staggered manual, never for grid or staggered auto',async()=>{
 const grid=harness();await settle();
 grid.sound.processEvents({session_id:'g',cfg:{start_mode:'grid'},events:[{id:1,kind:'driver_passing',origin:true,tts_name:'Irul'}]});
 assert.deepEqual(grid.drain(),[]);
 const manual=harness();await settle();
 manual.sound.processEvents({session_id:'m',cfg:{start_mode:'staggered',stagger_mode:'manual'},events:[{id:1,kind:'driver_passing',origin:true,tts_name:'Irul'}]});
 assert.deepEqual(manual.drain(),['Irul']);
 const auto=harness();await settle();
 auto.sound.processEvents({session_id:'a',cfg:{start_mode:'staggered',stagger_mode:'auto'},events:[{id:1,kind:'driver_passing',origin:true,tts_name:'Irul'}]});
 assert.deepEqual(auto.drain(),[]);
});
test('per-preset sound switch mutes race speech and live passing beeps',async()=>{
 const h=harness({sound_countdown:true,announce_lap:true,announce_finish:true});await settle();
 h.sound.processEvents({session_id:'mute',status:'live',cfg:{start_mode:'grid',sound:0},events:[
  {id:1,kind:'go'},{id:2,kind:'driver_passing',tts_name:'Irul',lap:1,position:1},
  {id:3,kind:'driver_finish',tts_name:'Irul',position:1}]});
 assert.deepEqual(h.drain(),[]);assert.equal(h.tones.length,0);
 const send=e=>h.sources[0].onmessage({data:JSON.stringify(e)});
 send({kind:'race_passing',result:{diterima:true}});assert.equal(h.tones.length,0);
 h.sound.processEvents({session_id:'idle',status:'idle',cfg:{start_mode:'grid',sound:0},events:[]});
 send({kind:'race_passing',result:{diterima:false}});assert.equal(h.tones.length,1);
});
test('time up and remaining scope respect first-started filter and disabled state',async()=>{
 const h=harness({tts_language:'en-US',announce_time_up:true,announce_remaining_scope:'first'});await settle();
 h.sound.processEvents({session_id:'one',cfg:{start_mode:'staggered'},events:[
  {id:1,kind:'time_remaining',tts_name:'Irul',threshold_ms:60000,first_started:true},
  {id:2,kind:'time_remaining',tts_name:'Budi',threshold_ms:60000,first_started:false},
  {id:3,kind:'time_up',tts_name:'Budi'}]});
 assert.deepEqual(h.drain(),['Irul one minute remaining','Budi time is up']);
 const off=harness({announce_time_up:false,announce_remaining_scope:'off'});await settle();
 off.sound.processEvents({session_id:'one',cfg:{start_mode:'grid'},events:[
  {id:1,kind:'time_remaining',tts_name:'Irul',threshold_ms:10000},{id:2,kind:'time_up'}]});
 assert.deepEqual(off.drain(),[]);
});
test('TTS stalled speak is retried, times out, and advances the queue',async()=>{
 const h=speechHarness();await settle();
 h.sound.say('satu');h.sound.say('dua');
 assert.equal(h.spoken.length,1);
 assert.equal(h.spoken[0].text,'satu');
 h.advance(1100);
 assert.equal(h.spoken.length,1);
 h.advance(200);
 assert.equal(h.spoken.length,2);
 assert.equal(h.spoken[1],h.spoken[0]);
 h.advance(1800);
 assert.ok(h.synth.cancelCalls>=1);
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','satu','dua']);
});
test('TTS ignores late or duplicate end callbacks and never double-advances',async()=>{
 const h=speechHarness();await settle();
 h.sound.say('satu');h.sound.say('dua');h.sound.say('tiga');
 assert.equal(h.spoken.length,1);
 const u1=h.spoken[0];
 u1.onend();
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','dua']);
 u1.onend();
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','dua']);
 const u2=h.spoken[1];
 u2.onend();u2.onend();
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','dua','tiga']);
 const u3=h.spoken[2];
 u3.onend();u3.onend();
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','dua','tiga']);
});
test('TTS stuck speaking utterance times out at its limit and advances',async()=>{
 const h=speechHarness();await settle();
 h.synth.onSpeak=()=>{h.synth.speaking=true;};
 h.sound.say('satu');h.sound.say('dua');
 assert.equal(h.spoken.length,1);
 h.advance(4900);
 assert.equal(h.spoken.length,1);
 assert.equal(h.synth.speaking,true);
 h.advance(200);
 assert.ok(h.synth.cancelCalls>=1);
 assert.deepEqual(h.spoken.map(u=>u.text),['satu','dua']);
});
test('TTS resumes a paused speech engine on drain and from the watchdog',async()=>{
 const h=speechHarness();await settle();
 h.synth.paused=true;
 h.sound.say('satu');
 assert.equal(h.synth.resumeCalls,1);
 assert.equal(h.synth.paused,false);
 assert.equal(h.spoken.length,1);
 h.synth.paused=true;
 h.synth.speaking=true;
 h.advance(1000);
 assert.equal(h.synth.resumeCalls,2);
 assert.equal(h.synth.paused,false);
});
const settleLong=async()=>{for(let i=0;i<80;i++)await Promise.resolve();};
test('Indonesian TTS mode localizes all announcements with no mixed English phrases',async()=>{
 const h=harness({tts_language:'id-ID',announce_lap:true,announce_position_mode:'passing',
  announce_best_lap_mode:'immediate',announce_last_lap:true,announce_finish:true,
  announce_time_up:true,announce_remaining_scope:'all',announce_practice_lap:true});await settle();
 h.sound.processEvents({session_id:'id',cfg:{start_mode:'grid'},events:[
  {id:1,kind:'countdown',value:5},
  {id:2,kind:'driver_passing',tts_name:'Budi',lap:1,position:2},
  {id:4,kind:'best_lap',tts_name:'Budi',lap_ms:10500},
  {id:5,kind:'last_lap',tts_name:'Budi',position:1},
  {id:6,kind:'driver_finish',tts_name:'Budi',position:1},
  {id:7,kind:'time_up',tts_name:'Budi'},
  {id:8,kind:'time_remaining',tts_name:'Budi',threshold_ms:60000},
  {id:9,kind:'finish',results:[{tts_name:'Budi',position:1},{tts_name:'Irul',position:2}]}
 ]});
 const lines=h.drain();
 assert.deepEqual(lines,['lima','Budi posisi dua lap satu','Budi lap terbaik sepuluh koma lima detik',
  'Budi posisi satu lap terakhir','Budi selesai','Budi waktu habis','Budi sisa waktu satu menit',
  'Balapan selesai','Budi posisi satu','Irul posisi dua']);
 for(const line of lines)assert.doesNotMatch(line,/\b(five|position|finished|time is up|minute|remaining|Race finished|best lap|seconds)\b/,line);
 const changed=harness({tts_language:'id-ID',announce_position_mode:'changed'});await settle();
 changed.sound.processEvents({session_id:'c',cfg:{start_mode:'grid'},events:[{id:1,kind:'position_change',tts_name:'Budi',position:3}]});
 assert.deepEqual(changed.drain(),['Budi posisi tiga']);
 const practice=harness({tts_language:'id-ID'});await settle();
 practice.sources[0].onmessage({data:JSON.stringify({kind:'race_passing',source:'practice',result:{accepted:true,lap_ms:10500,driver:{tts_name:'Budi'}}})});
 practice.sources[0].onmessage({data:JSON.stringify({kind:'event_practice_end',auto:true})});
 assert.deepEqual(practice.drain(),['Budi lap sepuluh koma lima detik','Waktu latihan habis']);
});
test('English TTS mode stays fully English with no mixed Indonesian phrases',async()=>{
 const h=harness({tts_language:'en-US',announce_lap:true,announce_position_mode:'passing',
  announce_best_lap_mode:'immediate',announce_last_lap:true,announce_finish:true,
  announce_time_up:true,announce_remaining_scope:'all',announce_practice_lap:true});await settle();
 h.sound.processEvents({session_id:'en',cfg:{start_mode:'grid'},events:[
  {id:1,kind:'countdown',value:5},
  {id:2,kind:'driver_passing',tts_name:'Budi',lap:1,position:2},
  {id:4,kind:'best_lap',tts_name:'Budi',lap_ms:10500},
  {id:5,kind:'last_lap',tts_name:'Budi',position:1},
  {id:6,kind:'driver_finish',tts_name:'Budi',position:1},
  {id:7,kind:'time_up',tts_name:'Budi'},
  {id:8,kind:'time_remaining',tts_name:'Budi',threshold_ms:60000},
  {id:9,kind:'finish',results:[{tts_name:'Budi',position:1},{tts_name:'Irul',position:2}]}
 ]});
 const lines=h.drain();
 assert.deepEqual(lines,['five','Budi position two lap one','Budi best lap ten point five seconds',
  'Budi position one last lap','Budi finished','Budi time is up','Budi one minute remaining',
  'Race finished','Budi position one','Irul position two']);
 const changed=harness({tts_language:'en-US',announce_position_mode:'changed'});await settle();
 changed.sound.processEvents({session_id:'c',cfg:{start_mode:'grid'},events:[{id:1,kind:'position_change',tts_name:'Budi',position:3}]});
 assert.deepEqual(changed.drain(),['Budi position three']);
 for(const line of lines)assert.doesNotMatch(line,/\b(detik|tercepat|posisi|finis|selesai|habis|sisa|menit|nol|satu|dua|tiga|empat|lima)\b/i,line);
 const practice=harness({tts_language:'en-US'});await settle();
 practice.sources[0].onmessage({data:JSON.stringify({kind:'race_passing',source:'practice',result:{accepted:true,lap_ms:10500,driver:{tts_name:'Budi'}}})});
 practice.sources[0].onmessage({data:JSON.stringify({kind:'event_practice_end',auto:true})});
 assert.deepEqual(practice.drain(),['Budi lap ten point five seconds','Practice time is up']);
});
test('localized TTS phrases cover countdown, remaining, time up and finish boundaries',async()=>{
 const id=harness({tts_language:'id-ID',announce_time_up:true,announce_remaining_scope:'all',announce_finish:true});await settle();
 id.sound.processEvents({session_id:'b',cfg:{start_mode:'grid'},events:[
  {id:1,kind:'countdown',value:0},
  {id:2,kind:'countdown',value:11},
  {id:3,kind:'countdown',value:20},
  {id:4,kind:'time_remaining',tts_name:'Budi',threshold_ms:1000},
  {id:5,kind:'time_remaining',tts_name:'Budi',threshold_ms:2000},
  {id:6,kind:'time_remaining',tts_name:'Budi',threshold_ms:120000},
  {id:7,kind:'time_up'},
  {id:8,kind:'finish',results:[]}
 ]});
 assert.deepEqual(id.drain(),['nol','sebelas','dua puluh','Budi sisa waktu satu detik',
  'Budi sisa waktu dua detik','Budi sisa waktu dua menit','Waktu habis','Balapan selesai']);
 const en=harness({tts_language:'en-US',announce_time_up:true,announce_remaining_scope:'all',announce_finish:true});await settle();
 en.sound.processEvents({session_id:'b',cfg:{start_mode:'grid'},events:[
  {id:1,kind:'countdown',value:0},
  {id:2,kind:'countdown',value:11},
  {id:3,kind:'countdown',value:20},
  {id:4,kind:'time_remaining',tts_name:'Budi',threshold_ms:1000},
  {id:5,kind:'time_remaining',tts_name:'Budi',threshold_ms:2000},
  {id:6,kind:'time_remaining',tts_name:'Budi',threshold_ms:120000},
  {id:7,kind:'time_up'},
  {id:8,kind:'finish',results:[]}
 ]});
 assert.deepEqual(en.drain(),['zero','eleven','twenty','Budi one second remaining',
  'Budi two seconds remaining','Budi two minutes remaining','Time is up','Race finished']);
});
const TEST_BANK_VERSION='supertonic-3-bc1ccad98fce';
function supertonicVoices(){
 const ids=['F1','F2','M1','M2'];
 return ids.map((id,index)=>({id,name:(index<2?'Wanita ':'Pria ')+String((index%2)+1),
  gender:index<2?'female':'male',default:id==='M1'}));
}
function supertonicHarness(options={}){
 const nodes=new Map(),spoken=[],tones=[],ttsRequests=[],audioCreated=[],apiCalls=[],intervals=[],revoked=[];
 const get=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 class AC{constructor(){this.state='running';this.currentTime=0;this.destination={};}createOscillator(){const o={frequency:{value:0},connect(){},disconnect(){},start(){tones.push(o);},stop(){}};return o;}createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}}
 class ES{constructor(){this.onmessage=null;}}
 const settings=Object.assign({sound_passing:true,sound_ignore:true,sound_countdown:true,announce_driver:false,announce_practice_lap:true,
  announce_position_mode:'off',announce_lap:false,announce_best_lap_mode:'off',announce_best_lap_every:3,
  announce_last_lap:false,announce_finish:true,announce_time_up:true,announce_remaining_scope:'off',
  tts_rate:1,tts_voice:'M1',tts_language:'id-ID',beep_volume:.6,beep_duration_ms:80,
  horn_enabled:true,horn_file:'builtin'},options.settings||{});
 const voices=options.voicesList||supertonicVoices();
 const bankVersion=options.bankVersion||TEST_BANK_VERSION;
 const bankReady=options.bankReady!==false;
 const status=options.status||{language:'id-ID',
  runtime:{available:true,detail:'Supertonic siap dipakai'},
  voices,default_voice:'M1',selected:voices.some(v=>v.id===settings.tts_voice)?settings.tts_voice:'M1',
  bank_version:bankVersion,bank_ready:bankReady,
  bank:{ready:bankReady,version:bankVersion,total:options.bankTotal??54,
   present:options.bankPresent??(bankReady?54:0),language:'id-ID',voice:'M1'}};
 const browserVoices=options.browserVoices||[];
 const synth={speaking:false,pending:false,paused:false,getVoices:()=>browserVoices,
  speak(u){spoken.push(u);this.speaking=true;},cancel(){this.speaking=false;},resume(){this.paused=false;}};
 const fetchImpl=options.fetchImpl||(async(url,init)=>{
  ttsRequests.push({url,init});
  return {ok:true,status:200,blob:async()=>({size:9000,type:'audio/wav'})};
 });
 const realFetch=async(url,init)=>{if(String(url).startsWith('/api/tts/assemble'))return fetchImpl(url,init);throw new Error('unexpected fetch '+url);};
 class FakeAudio{constructor(src){this.src=String(src);this.volume=1;this.played=0;this.playbackRate=1;this.preservesPitch=false;audioCreated.push(this);}
  play(){this.played++;return Promise.resolve();}pause(){}}
 const URLStub={createObjectURL(){return 'blob:supertonic-'+(audioCreated.length+1);},revokeObjectURL(url){revoked.push(url);}};
 const context={console,URLSearchParams,Map,Set,Promise,Number,Math,Error,String,Date,Array,Object,
  SpeechSynthesisUtterance:class{constructor(text){this.text=text;}},EventSource:ES,
  document:{getElementById:get,createElement:element,addEventListener(){},querySelectorAll(){return [];}},
  setTimeout(){return 1;},clearTimeout(){},setInterval(fn,ms){intervals.push({fn,ms});return intervals.length;},clearInterval(){}};
 context.window={location:{search:''},AudioContext:AC,SpeechSynthesisUtterance:context.SpeechSynthesisUtterance,
  speechSynthesis:synth,Audio:FakeAudio,URL:URLStub,fetch:realFetch,
  YurLapsUI:{api:async(url,body)=>{apiCalls.push([url,body]);
   if(url==='/api/sound/settings')return {settings};
   if(url==='/api/tts/status'){if(options.statusError)throw new Error('status offline');return status;}
   if(url==='/api/settings')return {ok:true};
   return {race:{session_id:'warmup',events:[]}};
  }}};
 context.speechSynthesis=synth;
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'sounds.js'),'utf8'),context);
 return {context,nodes,get,ttsRequests,audioCreated,apiCalls,spoken,tones,status,revoked,intervals,sound:context.window.YurLapsSound};
}
test('Supertonic TTS uses four voices, assembles bank parts at normal speed, and saves voice and language',async()=>{
 const h=supertonicHarness({settings:{tts_voice:'F3'}});await settleLong();
 assert.equal(h.nodes.get('supertonicStatus').textContent,'Supertonic siap · 4 suara · bank siap');
 assert.equal(h.nodes.get('soundLanguage').value,'id-ID');
 const voiceSelect=h.nodes.get('soundVoice');
 assert.equal(voiceSelect.value,'F1','legacy F3 migrates to F1');
 assert.deepEqual(voiceSelect.__children.map(o=>o.value),['F1','F2','M1','M2']);
 assert.equal(voiceSelect.__children[0].textContent,'Wanita 1 · F1');
 assert.equal(voiceSelect.__children[1].textContent,'Wanita 2 · F2');
 assert.equal(voiceSelect.__children[2].textContent,'Pria 1 · M1');
 assert.equal(voiceSelect.__children[3].textContent,'Pria 2 · M2');
 voiceSelect.value='M2';
 await voiceSelect.handlers.change();
 assert.deepEqual(h.apiCalls.filter(([url])=>url==='/api/settings').map(([,body])=>JSON.parse(JSON.stringify(body))),
  [{tts_voice:'M2'}]);
 assert.equal(voiceSelect.value,'M2');
 h.sound.say('Budi lap 1');
 await settleLong();
 assert.equal(h.ttsRequests.length,1);
 assert.equal(h.ttsRequests[0].url,'/api/tts/assemble');
 assert.deepEqual(JSON.parse(h.ttsRequests[0].init.body),
  {parts:[{kind:'text',text:'Budi lap 1'}],language:'id-ID',voice:'M2'});
 assert.equal(h.audioCreated.length,1);
 assert.equal(h.audioCreated[0].played,1);
 assert.equal(h.audioCreated[0].playbackRate,1);
 h.sound.say('Budi lap 1');
 await settleLong();
 assert.equal(h.ttsRequests.length,1,'second copy waits in the FIFO queue');
 assert.equal(h.audioCreated.length,1);
 h.audioCreated[0].onended();
 await settleLong();
 assert.equal(h.audioCreated.length,2);
 assert.equal(h.ttsRequests.length,1,'cached Supertonic WAV avoids a second request');
 assert.equal(h.spoken.length,0,'Supertonic playback never uses browser speech');
 h.audioCreated[1].onended();
 await settleLong();
 assert.ok(h.revoked.length>=2);
 h.nodes.get('soundTestTts').handlers.click();
 await settleLong();
 assert.equal(h.ttsRequests.length,2);
 assert.equal(h.ttsRequests[1].url,'/api/tts/assemble');
 assert.deepEqual(JSON.parse(h.ttsRequests[1].init.body),
  {parts:[{kind:'phrase',key:'sound_test'}],language:'id-ID',voice:'M2'});
 h.audioCreated[2].onended();
 await settleLong();
 h.nodes.get('soundLanguage').value='en-US';
 await h.nodes.get('soundLanguage').handlers.change();
 const languages=h.apiCalls.filter(([url])=>url==='/api/settings').map(([,body])=>JSON.parse(JSON.stringify(body)));
 assert.equal(languages.length,2);
 assert.equal(languages[1].tts_language,'en-US');
 assert.equal(languages[1].tts_voice,'M2');
 assert.equal(languages[1].tts_rate,1);
 h.nodes.get('soundTestTts').handlers.click();
 await settleLong();
 assert.equal(h.ttsRequests.length,3);
 assert.deepEqual(JSON.parse(h.ttsRequests[2].init.body),
  {parts:[{kind:'phrase',key:'sound_test'}],language:'en-US',voice:'M2'});
});
test('TTS speed applies at playback only and never enters bank requests',async()=>{
 const h=supertonicHarness({settings:{tts_rate:0.8}});await settleLong();
 h.sound.say('Budi selesai');
 await settleLong();
 assert.equal(h.ttsRequests.length,1);
 assert.equal(h.ttsRequests[0].url,'/api/tts/assemble');
 const body=JSON.parse(h.ttsRequests[0].init.body);
 assert.equal('rate' in body,false,'bank request never contains playback speed');
 assert.equal('tts_rate' in body,false);
 assert.deepEqual(body,{parts:[{kind:'text',text:'Budi selesai'}],language:'id-ID',voice:'M1'});
 assert.equal(h.audioCreated.length,1);
 assert.equal(h.audioCreated[0].playbackRate,0.8);
 assert.equal(h.audioCreated[0].preservesPitch,true);
 assert.equal(h.nodes.get('soundRate').value,0.8);
});
test('sound tests are separate: passing beep, ignored beep, countdown, horn, and TTS',async()=>{
 const h=supertonicHarness();await settleLong();
 const runs=()=>h.audioCreated.length;
 h.nodes.get('soundTestPassing').handlers.click();
 assert.equal(h.tones.length,1);assert.equal(h.tones[0].frequency.value,1450);
 assert.equal(h.ttsRequests.length,0);assert.equal(runs(),0);
 h.nodes.get('soundTestIgnore').handlers.click();
 assert.equal(h.tones.length,2);assert.equal(h.tones[1].frequency.value,520);
 assert.equal(h.ttsRequests.length,0);assert.equal(runs(),0);
 h.nodes.get('soundTestHorn').handlers.click();
 assert.equal(runs(),1);assert.match(h.audioCreated[0].src,/air-horn\.mp3$/);
 assert.equal(h.tones.length,2);assert.equal(h.ttsRequests.length,0);
 h.nodes.get('soundTestTts').handlers.click();
 await settleLong();
 assert.equal(h.ttsRequests.length,1);assert.equal(h.ttsRequests[0].url,'/api/tts/assemble');
 assert.deepEqual(JSON.parse(h.ttsRequests[0].init.body),{parts:[{kind:'phrase',key:'sound_test'}],language:'id-ID',voice:'M1'});
 assert.equal(runs(),2);assert.equal(h.tones.length,2);
 h.audioCreated[1].onended();
 await settleLong();
 h.nodes.get('soundTestCountdown').handlers.click();
 await settleLong();
 assert.equal(h.tones.length,3);assert.equal(h.tones[2].frequency.value,650+3*28);
 assert.equal(h.ttsRequests.length,2);
 assert.deepEqual(JSON.parse(h.ttsRequests[1].init.body),{parts:[{kind:'countdown',value:3}],language:'id-ID',voice:'M1'});
});
test('Supertonic failure falls back to matching-locale browser speech only',async()=>{
 let calls=0;
 const h=supertonicHarness({browserVoices:[{name:'Indo ID',lang:'id-ID'},{name:'Indo generic',lang:'id'},{name:'English US',lang:'en_US'},{name:'English UK',lang:'en-GB'}],
  settings:{tts_voice:'',tts_language:'id-ID',tts_voice_map:{'id-ID':'legacy'},tts_rate:5},
  fetchImpl:async()=>{calls++;throw new Error('offline');}});
 await settleLong();
 assert.equal(h.nodes.get('soundVoice').value,'M1');
 assert.equal(h.nodes.get('soundLanguage').value,'id-ID');
 h.sound.say('halo');
 await settleLong();
 assert.equal(calls,1);
 assert.equal(h.spoken.length,1);
 assert.equal(h.spoken[0].text,'halo');
 assert.equal(h.spoken[0].lang,'id-ID');
 assert.equal(h.spoken[0].voice.name,'Indo ID');
 h.nodes.get('soundRate').value='1.2';
 await h.nodes.get('soundRate').handlers.change();
 let saved=h.apiCalls.filter(([url])=>url==='/api/settings');
 assert.equal(saved.length,0,'speed above 1.0 is rejected');
 assert.match(h.nodes.get('soundSaved').textContent,/Periksa/);
 h.nodes.get('soundRate').value='0.8';
 await h.nodes.get('soundRate').handlers.change();
 saved=h.apiCalls.filter(([url])=>url==='/api/settings');
 assert.equal(saved.length,1);
 assert.equal(saved[0][1].tts_language,'id-ID');
 assert.equal(saved[0][1].tts_voice,'M1');
 assert.equal(saved[0][1].tts_rate,0.8);
 assert.equal('tts_voice_map' in saved[0][1],false);
 const wrongLocale=supertonicHarness({browserVoices:[{name:'English UK',lang:'en-GB'}],
  settings:{tts_language:'id-ID'},fetchImpl:async()=>{throw new Error('down');}});
 await settleLong();
 wrongLocale.sound.say('halo');
 await settleLong();
 assert.equal(wrongLocale.spoken.length,0,'no matching-locale voice means silent skip, never a wrong accent');
 assert.equal(wrongLocale.audioCreated.length,0);
 // Bare language prefix (for example "id") is accepted for the same language.
 const prefix=supertonicHarness({browserVoices:[{name:'Indo generic',lang:'id'}],
  settings:{tts_language:'id-ID'},fetchImpl:async()=>{throw new Error('down');}});
 await settleLong();
 prefix.sound.say('halo');
 await settleLong();
 assert.equal(prefix.spoken.length,1);
 assert.equal(prefix.spoken[0].lang,'id-ID');
 assert.equal(prefix.spoken[0].voice.name,'Indo generic');
 // en-US never accepts an en-GB voice even though both start with "en".
 const wrongAccent=supertonicHarness({browserVoices:[{name:'English UK',lang:'en-GB'}],
  settings:{tts_language:'en-US'},fetchImpl:async()=>{throw new Error('down');}});
 await settleLong();
 wrongAccent.sound.say('hello');
 await settleLong();
 assert.equal(wrongAccent.spoken.length,0,'en-GB voice is not used for en-US');
 const english=supertonicHarness({browserVoices:[{name:'English UK',lang:'en-GB'},{name:'English US',lang:'en_US'}],
  settings:{tts_language:'en-US'},fetchImpl:async()=>{throw new Error('down');}});
 await settleLong();
 english.sound.say('hello');
 await settleLong();
 assert.equal(english.spoken.length,1);
 assert.equal(english.spoken[0].lang,'en-US');
 assert.equal(english.spoken[0].voice.name,'English US');
});
test('Supertonic unavailable status is plain and keeps Indonesian browser fallback',async()=>{
 const voices=supertonicVoices();
 const h=supertonicHarness({status:{language:'id-ID',
  runtime:{available:false,detail:'Mesin Supertonic belum terpasang'},
  voices,default_voice:'M1',selected:'M1'}});
 await settleLong();
 assert.equal(h.nodes.get('supertonicStatus').textContent,'Mesin Supertonic belum terpasang');
 assert.equal(h.nodes.get('soundLanguage').value,'id-ID');
 assert.equal(h.nodes.get('soundVoice').value,'M1');
 assert.equal(h.nodes.get('soundVoice').disabled,false);
 const missing=supertonicHarness({statusError:true});
 await settleLong();
 assert.equal(missing.nodes.get('supertonicStatus').textContent,'Status Supertonic tidak tersedia');
 assert.equal(missing.nodes.get('soundVoice').value,'M1');
 assert.deepEqual(missing.nodes.get('soundVoice').__children.map(o=>o.value),
  ['F1','F2','M1','M2']);
 const notReady=supertonicHarness({status:{language:'id-ID',
  runtime:{available:false,detail:''},voices,default_voice:'M1',selected:'M1'}});
 await settleLong();
 assert.equal(notReady.nodes.get('supertonicStatus').textContent,'Supertonic belum siap');
 // Bank labels: partial pack reports present/total; empty bank reports not ready.
 const partial=supertonicHarness({bankReady:false,bankPresent:12,bankTotal:54});
 await settleLong();
 assert.equal(partial.nodes.get('supertonicStatus').textContent,'Supertonic siap · 4 suara · bank 12/54');
 const empty=supertonicHarness({bankReady:false,bankPresent:0,bankTotal:0});
 await settleLong();
 assert.equal(empty.nodes.get('supertonicStatus').textContent,'Supertonic siap · 4 suara · bank belum siap');
 const legacy=supertonicHarness({status:{language:'id-ID',
  runtime:{available:true,detail:'Supertonic siap dipakai'},voices,default_voice:'M1',selected:'M1'}});
 await settleLong();
 assert.equal(legacy.nodes.get('supertonicStatus').textContent,'Supertonic siap · 4 suara · bank belum siap',
  'status without bank fields is treated as bank not ready');
});
test('sound page exposes separate sound tests and Supertonic voice controls without legacy voice management',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['supertonicStatus','soundVoice','soundLanguage','soundTestPassing','soundTestIgnore',
  'soundTestCountdown','soundTestHorn','soundTestTts','soundAudioState','soundSaved'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.doesNotMatch(html,/id="soundTest"/);
 assert.match(html,/Beep passing/);
 assert.match(html,/Beep diabaikan/);
 assert.match(html,/Horn GO/);
 assert.match(html,/Bahasa TTS/);
 assert.match(html,/Suara Supertonic/);
 assert.match(html,/Supertonic 3 TTS lokal/);
 assert.match(html,/id="soundLanguage"[^>]*>[\s\S]*?<option value="id-ID">Indonesia \(id-ID\)<\/option><option value="en-US">English \(en-US\)<\/option>/);
 assert.doesNotMatch(html,/id="soundLanguage"[^>]*readonly/);
 assert.match(html,/id="soundRate"[^>]*min="0\.7"/);
 assert.match(html,/id="soundRate"[^>]*max="1"/);
 assert.match(html,/Kecepatan di atas 1\.0 membuat pelafalan Supertonic kurang jelas\./);
 assert.match(html,/Kalimat uji sesuai bahasa TTS lewat Supertonic atau cadangan browser\./);
 assert.match(html,/Empat suara bawaan Supertonic 3 \(F1–F2 wanita, M1–M2 pria\)/);
 assert.match(html,/4 suara Supertonic 3 \(F1–F2 wanita, M1–M2 pria\)/);
 assert.match(html,/dirender pada kecepatan normal; kecepatan bicara diterapkan saat pemutaran dengan nada suara tetap terjaga\./);
 assert.match(html,/dirender sekali ke bank suara lalu dipakai ulang; hanya nama pembalap yang disintesis/);
 assert.match(html,/Jika tidak ada suara browser dengan bahasa tersebut, pengumuman dilewati tanpa memakai suara beraksen lain\./);
 for(const bad of ['10 suara','F1–F5 wanita','M1–M5 pria','Suara F3','voice_styles/F3'])
  assert.doesNotMatch(html,new RegExp(bad),bad);
 for(const id of ['piperStatus','piperModelFile','piperConfigFile','piperUploadBtn','piperVoiceList','piperMessage'])
  assert.doesNotMatch(html,new RegExp(`id="${id}"`));
 assert.doesNotMatch(html,/Kokoro|Piper|af_heart|am_michael|espeak/i);
});
function functionText(source,name){let start=source.indexOf('function '+name+'(');assert.ok(start>=0,name);if(start>=6&&source.slice(start-6,start)==='async ')start-=6;const body=source.indexOf('{',start);let depth=1,index=body+1;for(;depth&&index<source.length;index++){if(source[index]==='{')depth++;else if(source[index]==='}')depth--;}return source.slice(start,index);}
const quick=fs.readFileSync(path.join(root,'quickrace.js'),'utf8');
function pure(names,extra={}){const context={Math,Number,Map,Set,Date,console,...extra};vm.createContext(context);vm.runInContext(names.map(name=>functionText(quick,name)).join('\n'),context);return context;}
test('practice flattens session drivers and uses immutable names, real top speed, three full laps for top3',()=>{
 const p=pure(['rata','sigma','practiceStats','sessionLapsByTp','practiceRows']);
 const session={drivers:[{transponder:12,name:'Original owner',nickname:'Irul',laps_ms:[10000,11000],passings:[{speed_kmh:26.4}]}]};
 const rows=p.practiceRows(session);assert.equal(rows[0].name,'Irul');assert.equal(rows[0].topSpeed,26.4);assert.equal(rows[0].top3,null);assert.equal(rows[0].laps,2);
 session.drivers[0].laps_ms.push(9000);assert.equal(p.practiceRows(session)[0].top3,10000);
});
test('signal quality renders decoder dB values and never a percent score',()=>{
 const p=pure(['finiteDb','signalInfo','signalDb','dbText','signalCell','strengthCell','noiseStability','numeric'],{esc:s=>String(s==null?'':s)});
 const mer={signal:{mer_db:24,rssi_dbfs:-40,snr_db:25,noise_dbfs:-65,label:'Sangat baik',level:'good'}};
 assert.match(p.signalCell(mer),/MER 24\.0 dB/);
 assert.match(p.signalCell(mer),/signal-score good/);
 assert.match(p.signalCell({signal:{snr_db:26,label:'Sangat baik',level:'good'}}),/SNR 26\.0 dB/);
 assert.match(p.signalCell({signal:{rssi_dbfs:-41,label:'—',level:'unknown'}}),/RSSI -41\.0 dBFS/);
 assert.match(p.signalCell({rssi:-25,hit_count:6}),/RSSI -25\.0 dBFS/,'raw RSSI fallback stays in dBFS');
 assert.doesNotMatch(p.signalCell(mer),/%/);
 assert.equal(p.signalCell({signal:{percent:80,label:'Sangat baik',level:'good'}}),'—','legacy percent is never shown');
 assert.equal(p.signalCell({signal:null}),'—');
 assert.match(p.strengthCell(mer),/RSSI -40\.0 dBFS/,'latest passings use raw RSSI');
 assert.doesNotMatch(p.strengthCell(mer),/MER|SNR/,'latest passings never use MER/SNR');
 assert.match(p.strengthCell({rssi:-25,mer:18}),/RSSI -25\.0 dBFS/);
 assert.equal(p.strengthCell({signal:{mer_db:24,snr_db:30}}),'—','no RSSI shows a dash');
 assert.equal(p.strengthCell({signal:{rssi:null,mer_db:24}}),'—');
 assert.equal(p.strengthCell({signal:null}),'—');
 assert.equal(p.noiseStability([-70,-69,-70]),'Stabil');
 assert.equal(p.noiseStability([-70,-61,-69]),'Berubah');
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['decSignal','decSignalLabel','decNoise','decNoiseMeta'])
  assert.match(html,new RegExp(`id="${id}"`));
 for(const id of ['decSignalSource','decRssi','decMer','decSnr','decNoiseStable','decGainState','gainHealth'])
  assert.doesNotMatch(html,new RegExp(`id="${id}"`));
 assert.doesNotMatch(html,/id="decSignalBar"/);
 assert.doesNotMatch(html,/signal-meter"><i id="decSignal/);
 assert.match(html,/Kualitas sinyal/);
 assert.doesNotMatch(html,/<span>RSSI<\/span>|<span>MER<\/span>|<span>SNR<\/span>/);
});
test('decoder overview omits technical details, restores 0–49 dB gain controls, and keeps realtime noise',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const quick=fs.readFileSync(path.join(root,'quickrace.js'),'utf8');
 for(const id of ['decoderDetails','decDiagnostic','noiseChart','decTimingBody','decSelectedSerial',
   'driverService','decGainState','gainHealth'])
  assert.doesNotMatch(html,new RegExp(`id="${id}"`),`${id} is removed from the UI`);
 for(const id of ['decGain','gainRange','gainVal','gainStatus','gainDev'])
  assert.ok(html.includes(`id="${id}"`),`${id} is restored for configurable gain`);
 assert.doesNotMatch(html,/Detail teknis decoder/);
 assert.match(html,/Gain penerima/);
 assert.match(html,/Gain tuner/);
 assert.match(quick,/decoder\/gain/);
 assert.match(quick,/gainRange/);
 assert.doesNotMatch(quick,/decGainState|gainHealth/);
 const range=html.match(/<input[^>]*id="gainRange"[^>]*>/);
 assert.ok(range,'gainRange slider exists');
 assert.match(range[0],/type="range"/);
 assert.match(range[0],/min="0"/);
 assert.match(range[0],/max="49"/);
 assert.match(range[0],/step="0\.1"/);
 assert.match(range[0],/value="20"/);
 for(const id of ['decLed','decSignal','decSignalLabel','decNoise','decNoiseMeta','decRate'])
  assert.ok(html.includes(`id="${id}"`),`${id} stays in the plain overview`);
 const logBody=html.indexOf('id="decLogBody"');
 const mainTable=logBody<0?'':html.slice(html.lastIndexOf('<table',logBody),html.indexOf('</table>',logBody)+8);
 assert.ok(mainTable,'main passing table exists');
 const mainHeads=[...mainTable.matchAll(/<th(?=\s|>)[^>]*>([\s\S]*?)<\/th>/g)].map(m=>m[1].trim());
 assert.deepEqual(mainHeads,['Transponder','Pembalap','Kekuatan sinyal']);
 assert.doesNotMatch(mainTable,/RSSI|Hit|Timestamp/);
 const card=html.slice(html.indexOf('id="driverCard"'),html.indexOf('id="decSerialList"'));
 assert.match(card,/id="driverTitle"/);
 assert.match(card,/id="driverMessage"/);
 assert.match(card,/id="btnDriverCheck"/);
 assert.match(card,/id="btnDriverInstall"[^>]*hidden/);
 assert.doesNotMatch(card,/id="driverService"/);
});
test('decoder gain slider confirms, saves 0–49 dB via /api/decoder/gain, and locks during a live session',async()=>{
 const decoder={online:true,selected_serial:'SN1',gain:20,status:{},counters:{},passes:[],
  devices:[{serial:'SN1',active:true,selectable:true,gain:20}]};
 const h=appHarness({status:'idle',session_id:'gain-s1',cfg:{start_mode:'grid',cd:5}},{decoder});
 for(let i=0;i<16;i++)await settle();
 assert.equal(h.nodes.get('decGain').textContent,'20.0 dB');
 assert.equal(h.nodes.get('gainVal').textContent,'20.0 dB');
 assert.equal(Number(h.nodes.get('gainRange').value),20);
 assert.equal(h.nodes.get('gainRange').disabled,false);
 const range=h.nodes.get('gainRange');
 range.value='37.5';
 range.oninput({target:range});
 assert.equal(h.nodes.get('gainVal').textContent,'37.5 dB');
 assert.equal(h.nodes.get('gainStatus').textContent,'belum disimpan');
 const change=range.onchange({target:range});
 assert.equal(h.nodes.get('modalConfirm').hidden,false,'gain change asks for confirmation first');
 assert.match(h.nodes.get('confirmMessage').textContent,/37\.5 dB/);
 assert.equal(h.gainPosts.length,0,'nothing is saved before confirmation');
 h.nodes.get('confirmOk').onclick();
 await change;
 assert.deepEqual(h.gainPosts,[{gain:37.5}]);
 assert.equal(h.nodes.get('gainStatus').textContent,'disimpan · decoder tidak sedang dikelola YurLaps');
 const live=appHarness({status:'live',session_id:'gain-s2',cfg:{start_mode:'grid',cd:5}},{decoder});
 for(let i=0;i<16;i++)await settle();
 assert.equal(live.nodes.get('gainRange').disabled,true,'gain slider is locked while a session is running');
});
test('decoder page shows realtime status noise and raw RSSI strength only',async()=>{
 const decoder={online:true,status:{noise_power:-65,dc_offset:1.25,jitter_p95_ms:2.5},
  counters:{P:2},passes:[
   {transponder_id:11,driver:'Alpha',rssi:-42,mer:24,signal:{rssi_dbfs:-42,mer_db:24},hit_count:3},
   {transponder_id:22,driver:'Beta',signal:{mer_db:20,snr_db:28},hit_count:2}]};
 let onDecoderNoise=null;
 const events={onDecoderNoise(fn){onDecoderNoise=fn;return()=>{};},onRaceEvent(){return()=>{};}};
 const h=appHarness({},{events,decoder});
 for(let i=0;i<12;i++)await settle();
 assert.equal(typeof onDecoderNoise,'function','quickrace subscribes to SSE decoder noise');
 assert.equal(h.nodes.get('decNoise').textContent,'-65.0 dBFS','state fallback seeds decoder noise');
 assert.match(h.nodes.get('decNoiseMeta').textContent,/Realtime dari status decoder/);
 assert.match(h.nodes.get('decNoiseMeta').textContent,/DC 1\.25/);
 assert.match(h.nodes.get('decLogBody').innerHTML,/RSSI -42\.0 dBFS/,'raw RSSI shown in latest passings');
 assert.doesNotMatch(h.nodes.get('decLogBody').innerHTML,/MER 24\.0 dB/,'MER is not shown in latest passings');
 assert.doesNotMatch(h.nodes.get('decLogBody').innerHTML,/RSSI -38/, 'missing RSSI is not guessed');
 const rows=[...h.nodes.get('decLogBody').innerHTML.matchAll(/<tr>[\s\S]*?<\/tr>/g)].map(m=>m[0]);
 assert.equal(rows.length,2);
 assert.match(rows[0],/>—</,'passing without RSSI shows a dash');
 onDecoderNoise({noise_power:-71.5,dc_offset:0.5,jitter_p95_ms:1.5,frames_received:9});
 assert.equal(h.nodes.get('decNoise').textContent,'-71.5 dBFS','SSE noise updates every status message');
 assert.match(h.nodes.get('decNoiseMeta').textContent,/DC 0\.50/);
 assert.match(h.nodes.get('decNoiseMeta').textContent,/jitter 1\.5 ms/);
});
test('race log shows the dB signal instead of a percent column',async()=>{
 const h=appHarness({log:[{nama:'Irul',transponder:12,lap:1,status:'lap',rssi:-25,
  signal:{mer_db:18,rssi_dbfs:-42,snr_db:20,noise_dbfs:-62,label:'Baik',level:'good'},hit_count:6,dur_us:90000,decoder_timecode:1234}]});
 for(let i=0;i<12;i++)await settle();
 const html=h.nodes.get('pLog').innerHTML;
 const main=html.slice(html.indexOf('<tbody>'), html.indexOf('</tbody>'));
 assert.match(html,/Sinyal/);
 assert.match(main,/MER 18\.0 dB/);
 assert.match(main,/signal-score good/);
 assert.doesNotMatch(main,/%/);
});
test('race controls enforce finish then explicit reset and lock paused settings',()=>{
 const nodes=new Map();const $=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 const p=pure(['renderTombol'],{$,sesi:{status:'live'},state:{presetId:'p',peserta:[{}]},trackAktif:()=>({id:'t'}),SVG_PLAY:''});
 p.renderTombol();assert.equal($('btnStart').style.display,'none');assert.equal($('btnFinish').style.display,'');assert.equal($('btnReset').style.display,'none');
 p.sesi={status:'paused',start_decoder_ts:0};p.renderTombol();assert.equal($('btnPeserta').disabled,true);assert.equal($('selTrack').disabled,true);
 p.sesi={status:'done',can_reset:false};p.renderTombol();assert.equal($('btnReset').style.display,'none');assert.equal($('btnReview').style.display,'');
 p.sesi={status:'done',can_reset:true,saved_id:'saved'};p.renderTombol();assert.equal($('btnReset').style.display,'');assert.equal($('btnStart').style.display,'none');
});
function appHarness(overrides={},options={}){
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8'),ids=[...html.matchAll(/id="([^"]+)"/g)].map(m=>m[1]);
 const nodes=new Map(ids.map(id=>[id,element()]));
 const intervals=[],calls=[],failures=[],lapBodies=[],listeners={},bodies=[],gainPosts=[];
 let now={status:'live',session_id:'one',cfg:{name:'Final',nama:'Final',target:'laps',value:10,start_mode:'grid',rank:'position',cd:5},track_id:'t',track:{id:'t',name:'Real track',min_lap_ms:1500},peserta:[],klasemen:[],log:[{nama:'Irul',transponder:12,lap:1,status:'lap',rssi:-25,hit_count:6,dur_us:90000,decoder_timecode:1234}],events:[],elapsed_ms:1000};
 Object.assign(now,JSON.parse(JSON.stringify(overrides)));
 const practice={active:true,idle_seconds:120,session:{track_name:'Real track'},active_sessions:[{id:'s',track_name:'Real track',started_at:100,drivers:[{driver_id:'owner',transponder:12,name:'Irul original',nickname:'Irul',laps_ms:[10000,11000,9000],passings:[{seq:1,lap_ms:10000,rssi:-26,hit_count:5,pass_duration_us:90000,speed_kmh:12}]}]}]};
 const clone=x=>JSON.parse(JSON.stringify(x));
 const driverDefault={present:true,status:'ok',driver_ok:true,can_install:true,
  install_reason:'siap',message:'Driver WinUSB siap.',service:'WinUSB'};
 let currentDevice=clone(options.device||driverDefault);
 const driverInstalls=[],redetects=[],stageLapCalls=[];
 const fetch=async(url,opts={})=>{const route=url.split('?')[0];calls.push(route);let data={ok:true};
  const body=opts.body?JSON.parse(opts.body):{};
  if(opts.body)bodies.push([route,body]);
  if(route==='/api/club/bootstrap')Object.assign(data,{club:{name:'Club'},tracks:[now.track],members:[],presets:[{id:'p',name:'Final'}],race:clone(now)});
  else if(route==='/api/race/state'){data.race=clone(now);
   if(options.activeEvent)data.active_event=clone(options.activeEvent);}
  else if(route==='/api/practice/state')data.practice=clone(practice);
  else if(route==='/api/practice/history')data.sessions=[];
  else if(route==='/api/cloud/status')data.cloud={online:true,clubs:[]};
  else if(route==='/api/races')data.races=[];
  else if(route==='/api/state')data.decoder={online:true,status:{noise_power:-65},counters:{},passes:[],device:clone(currentDevice),...(options.decoder||{})};
  else if(route==='/api/event/stage-laps'){stageLapCalls.push(url);
   const fixture=typeof options.stageLaps==='function'?options.stageLaps(url):options.stageLaps;
   data=clone(fixture||{ok:true,laps:[],board:[],warnings:[],can_correct:false,can_undo:false,reason:''});}
  else if(route==='/api/device/install-driver'){driverInstalls.push(body);
   if(options.installError){data={ok:false,error:options.installError,message:options.installError,device:clone(currentDevice)};}
   else{currentDevice=clone(options.afterInstall||driverDefault);
    data={ok:true,message:'Driver WinUSB berhasil dipasang.',device:clone(currentDevice)};}}
  else if(route==='/api/device/redetect'){redetects.push(route);
   currentDevice=clone(options.afterRedetect||options.device||driverDefault);
   data={ok:true,device:clone(currentDevice)};}
  else if(route==='/api/race/finish'){now.status='done';data.race=clone(now);}
  else if(route==='/api/race/lap'){lapBodies.push(body);
   if(body.action==='review')now.warnings=(now.warnings||[]).map(w=>String(w.lap_id)===String(body.lap_id)?{...w,reviewed:true}:w);
   else now.corrections=[...(now.corrections||[]),{action:body.action,uid:body.uid}];
   data.race=clone(now);}
  else if(route==='/api/race/lock'){data.error='Rute lock sudah dihapus';data.ok=false;}
  else if(route==='/api/race/discard'){now.discarded=true;now.can_reset=true;data.race=clone(now);}
  else if(route==='/api/race/save'){now.saved_id='saved';now.can_reset=true;data.tersimpan={nama:'Final'};}
  else if(route==='/api/race/reset'){now.status='idle';now.can_reset=false;data.race=clone(now);}
  else if(route==='/api/race/log/clear'){now.log=[];data.race=clone(now);}
  else if(route==='/api/decoder/gain'){gainPosts.push(body);
   data={ok:true,gain:Number(body.gain),restarted:!!options.gainRestarted,state:clone(now),
    message:'Gain '+Number(body.gain).toFixed(1)+' dB disimpan'};}
  return {ok:true,status:200,json:async()=>data};};
 const document={getElementById:id=>nodes.get(id)||null,createElement:tag=>element(tag),querySelectorAll:()=>[],querySelector:()=>null,addEventListener(k,fn){(listeners[k]||(listeners[k]=[])).push(fn);},activeElement:null,body:{classList:{add(){},remove(){}},insertAdjacentHTML:(_where,text)=>failures.push(text)}};
 const context={console,document,fetch,URLSearchParams,Map,Set,Date,Math,Number,Promise,Error,setTimeout:()=>1,clearTimeout(){},setInterval(fn,ms){intervals.push({fn,ms});},clearInterval(){},navigator:{onLine:true}};
 context.window={location:{search:''},scrollTo(){},addEventListener(){},
  matchMedia:()=>({matches:options.reducedMotion===undefined?true:!!options.reducedMotion}),innerWidth:1280,innerHeight:800};
 if(options.auth)context.window.YurLapsAuth=options.auth;
 if(options.events)context.window.YurLapsEvents=options.events;
 vm.createContext(context);vm.runInContext(options.source||quick,context);
 return {nodes,calls,bodies,failures,intervals,lapBodies,listeners,driverInstalls,redetects,stageLapCalls,gainPosts,getRace:()=>now,context};
}
test('production UI boots from actual session payload, finish cancel stays live, save waits for explicit Reset, clear log works',async()=>{
 const h=appHarness();for(let i=0;i<12;i++)await settle();assert.deepEqual(h.failures,[]);
 assert.match(h.nodes.get('practiceBody').innerHTML,/Irul/);assert.match(h.nodes.get('practiceBody').innerHTML,/12.00 km\/h/);
 h.nodes.get('btnFinish').onclick();assert.equal(h.nodes.get('modalFinish').hidden,false);
 h.nodes.get('finishCancel').onclick();assert.equal(h.getRace().status,'live');assert.ok(!h.calls.includes('/api/race/finish'));
 await h.nodes.get('finishSave').onclick();assert.equal(h.getRace().status,'done');assert.equal(h.nodes.get('modalSave').hidden,false);
 const saveClick=h.nodes.get('saveOk').onclick();
 assert.equal(h.nodes.get('modalConfirm').hidden,false);
 assert.match(h.nodes.get('confirmMessage').textContent,/Tetap simpan sesi kosong/);
 h.nodes.get('confirmOk').onclick();
 await saveClick;
 assert.equal(h.getRace().status,'done');assert.equal(h.nodes.get('btnReset').style.display,'');assert.ok(!h.calls.includes('/api/race/reset'));
 await h.nodes.get('btnClearLog').onclick();assert.ok(h.calls.includes('/api/race/log/clear'));assert.match(h.nodes.get('pLog').innerHTML,/Belum ada passing/);
 await h.nodes.get('btnReset').onclick();assert.equal(h.getRace().status,'idle');assert.ok(h.calls.includes('/api/race/reset'));
});
const lapRow=(extra={})=>({uid:'u1',no:1,name:'One',nick:'One',transponder:11,pos:1,change:0,
 n_lap:5,real_laps:4,synthetic_laps:1,classification:'FIN',result_status:'FIN',
 laps:[10000,10000,10000,10000,20000],
 lap_meta:[{id:1,source:'decoder'},{id:2,source:'decoder'},{id:3,source:'decoder'},
  {id:4,source:'estimated'},{id:5,source:'decoder'}],
 best_ms:10000,top3_ms:10000,top5_ms:10000,consecutive_ms:10000,consecutive5_ms:null,
 total_ms:60000,gap_leader:null,gap_previous:null,consistency:100,top_speed_kmh:20,
 ...extra});
test('timing tower uses the active rank, medals, stats, and tags NC plus estimated laps',async()=>{
 const row=lapRow({classification:'NC',result_status:'DNF',synthetic_laps:1});
 const h=appHarness({status:'done',cfg:{name:'Final',nama:'Final',target:'laps',value:5,
  start_mode:'grid',rank:'top5',cd:5},klasemen:[row]});
 for(let i=0;i<12;i++)await settle();
 assert.deepEqual(h.failures,[]);
 assert.equal(h.nodes.get('boardMode').textContent,'Peringkat: Rata-rata 5 lap terbaik');
 const tower=h.nodes.get('boardBody').innerHTML;
 assert.match(tower,/rank-badge gold/);
 assert.match(tower,/Rata5/);
 assert.match(tower,/5 berurut/);
 assert.match(tower,/Konsistensi/);
 assert.match(tower,/100\.0%/);
 assert.match(tower,/Gap <b>Leader<\/b>/);
 assert.match(tower,/Int <b>—<\/b>/);
 assert.match(tower,/NC/);
 assert.match(tower,/DNF/);
 assert.match(tower,/\+1 est/);
 assert.match(h.nodes.get('boardHint').textContent,/Klik baris driver/);
 assert.equal(h.nodes.get('detailCard').hidden,true);
 const first=h.nodes.get('boardBody').querySelectorAll('.row')[0];
 first.onclick();
 assert.equal(h.nodes.get('detailCard').hidden,false);
 assert.match(h.nodes.get('dStatus').textContent,/NC · DNF/);
 assert.match(h.nodes.get('dCons').textContent,/100\.0%/);
 assert.equal(h.nodes.get('dTotal').textContent,'1:00.000');
 assert.match(h.nodes.get('dGraph').innerHTML,/lap-bars/);
 assert.match(h.nodes.get('dGraph').innerHTML,/lap-bar-wrap best/);
 assert.match(h.nodes.get('dLapList').innerHTML,/Δ best/);
 assert.match(h.nodes.get('dLapList').innerHTML,/L5/);
 first.onclick();
 assert.equal(h.nodes.get('detailCard').hidden,true);
 first.onclick();
 h.listeners.keydown[0]({key:'Escape'});
 assert.equal(h.nodes.get('detailCard').hidden,true);
});
test('timing tower switches the stat pair for 3-lap ranks and shows dual gaps',async()=>{
 const one=lapRow({uid:'u1',pos:1,gap_leader:null,gap_previous:null,consistency:96.4});
 const two=lapRow({uid:'u2',no:2,nick:'Two',pos:2,gap_leader:{ms:1234},gap_previous:{ms:1234},
  best_ms:10500,top3_ms:10600,top5_ms:10700,consecutive_ms:10800,consecutive5_ms:10900,
  consistency:88.25,change:-1});
 const h=appHarness({status:'live',cfg:{name:'Final',nama:'Final',target:'laps',value:5,
  start_mode:'grid',rank:'top3',cd:5},klasemen:[one,two]});
 for(let i=0;i<12;i++)await settle();
 const tower=h.nodes.get('boardBody').innerHTML;
 assert.equal(h.nodes.get('boardMode').textContent,'Peringkat: Rata-rata 3 lap terbaik');
 assert.match(tower,/Rata3/);
 assert.match(tower,/3 berurut/);
 assert.doesNotMatch(tower,/Rata5/);
 assert.match(tower,/Gap <b>Leader<\/b>/);
 assert.match(tower,/Gap <b>\+1\.234<\/b>/);
 assert.match(tower,/Int <b>\+1\.234<\/b>/);
 assert.match(tower,/88\.3%/);
 assert.match(tower,/rank-badge silver/);
});
test('timing tower shows live statuses and moves rows from the previous snapshot',async()=>{
 const a=lapRow({uid:'a',no:1,pos:1,change:0,result_status:'FIN'});
 const b=lapRow({uid:'b',no:2,nick:'B',pos:2,change:0,result_status:'LIVE'});
 const c=lapRow({uid:'c',no:3,nick:'C',pos:3,change:0,result_status:''});
 const h=appHarness({status:'live',cfg:{name:'Final',nama:'Final',target:'laps',value:5,
  start_mode:'grid',rank:'result',cd:5},klasemen:[a,b,c]});
 for(let i=0;i<12;i++)await settle();
 let tower=h.nodes.get('boardBody').innerHTML;
 assert.match(tower,/rank-badge gold/);
 assert.match(tower,/rank-badge silver/);
 assert.match(tower,/rank-badge bronze/);
 assert.match(tower,/FIN<\/span>/);
 assert.match(tower,/LIVE<\/span>/);
 assert.doesNotMatch(tower,/DNS|DNF/);
 assert.doesNotMatch(tower,/▲|▼/);
 h.getRace().klasemen=[{...b,pos:1},{...a,pos:2},{...c,pos:3}];
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll,'race poll interval');
 await poll.fn();await settle();
 tower=h.nodes.get('boardBody').innerHTML;
 assert.match(tower,/▲1/);
 assert.match(tower,/▼1/);
 assert.match(tower,/B/);
});
test('warning strip persists until the reviewed snapshot and opens the correction modal',async()=>{
 const warning={uid:'u1',name:'One',no:1,index:3,lap:4,lap_id:'7',kind:'long',
  lap_ms:30000,median_ms:10000,reviewed:false};
 const h=appHarness({status:'live',can_correct:true,warnings:[warning],klasemen:[lapRow()]});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('warnStrip').hidden,false);
 assert.match(h.nodes.get('warnText').textContent,/1 lap perlu diperiksa/);
 h.nodes.get('warnOpen').onclick();
 assert.equal(h.nodes.get('modalLap').hidden,false);
 const rows=h.nodes.get('lapRows').innerHTML;
 assert.match(rows,/data-lap-plus="3"/);
 assert.match(rows,/Lap benar/);
 assert.ok(rows.indexOf('L1<')<rows.indexOf('L5<'),'laps stay chronological');
 assert.match(rows,/focus-row/);
 assert.match(rows,/Pecah/);
 assert.match(rows,/Gabung/);
 assert.match(h.nodes.get('lapState').innerHTML,/Koreksi sebelum disimpan/);
 assert.equal(h.nodes.get('lapNext').textContent,'Tinjau berikutnya (1)');
 h.getRace().warnings[0].reviewed=true;
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll,'race poll interval');
 await poll.fn();await settle();
 assert.equal(h.nodes.get('warnStrip').hidden,true);
});
test('saved Quick Race closes correction and points the operator to read-only History',async()=>{
 const h=appHarness({status:'done',can_correct:false,can_reset:true,saved_id:'saved',
  klasemen:[lapRow()]});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('warnStrip').hidden,true);
 assert.equal(h.nodes.get('lockStrip').hidden,false);
 assert.match(h.nodes.get('lockText').textContent,/tersimpan & terkunci/);
 assert.equal(h.nodes.get('btnLapCorrect').disabled,true);
 assert.match(h.nodes.get('btnLapCorrect').title,/terkunci/);
 assert.equal(h.nodes.get('lockHistory').hidden,false);
});
test('lap review queue moves focus across warnings and resets focus when the driver changes',async()=>{
 const warnings=[
  {uid:'u1',name:'One',no:1,index:1,lap:2,lap_id:'2',kind:'short',
   lap_ms:5000,median_ms:10000,reviewed:false},
  {uid:'u1',name:'One',no:1,index:3,lap:4,lap_id:'7',kind:'long',
   lap_ms:30000,median_ms:10000,reviewed:false},
  {uid:'u2',name:'Two',no:2,index:0,lap:1,lap_id:'9',kind:'long',
   lap_ms:40000,median_ms:10000,reviewed:false}];
 const h=appHarness({status:'live',can_correct:true,warnings,
  klasemen:[lapRow(),{...lapRow(),uid:'u2',no:2,name:'Two',nick:'Two',transponder:22,pos:2}]});
 for(let i=0;i<12;i++)await settle();
 h.nodes.get('warnOpen').onclick();
 assert.equal(h.nodes.get('lapNext').textContent,'Tinjau berikutnya (3)');
 assert.match(h.nodes.get('lapRows').innerHTML,/focus-row" data-lap-index="1"/);
 h.nodes.get('lapNext').onclick();
 assert.match(h.nodes.get('lapRows').innerHTML,/focus-row" data-lap-index="3"/);
 h.nodes.get('lapNext').onclick();
 assert.equal(h.nodes.get('lapDriver').value,'u2');
 assert.match(h.nodes.get('lapRows').innerHTML,/focus-row" data-lap-index="0"/);
 h.nodes.get('lapDriver').value='u1';
 h.nodes.get('lapDriver').onchange();
 assert.match(h.nodes.get('lapRows').innerHTML,/focus-row" data-lap-index="1"/);
});
test('correction modal sends plus/minus/review and the detail panel closes explicitly',async()=>{
 const row=lapRow();
 const h=appHarness({status:'live',can_correct:true,
  cfg:{name:'Final',nama:'Final',target:'laps',value:5,start_mode:'staggered',
   stagger_mode:'manual',rank:'best',cd:5},
  klasemen:[row,{...lapRow(),uid:'u2',no:2,name:'Two',nick:'Two',transponder:22,pos:2}]});
 for(let i=0;i<12;i++)await settle();
 const plus={dataset:{lapPlus:'3'}},minus={dataset:{lapMinus:'1'}},review={dataset:{lapReview:'7'}};
 h.nodes.get('lapRows').querySelectorAll=sel=>sel.includes('plus')?[plus]:
  sel.includes('minus')?[minus]:[review];
 h.nodes.get('dCorrect').onclick();
 plus.onclick();await settle();
 assert.deepEqual(h.lapBodies[0],{action:'plus',uid:'u1',index:3});
 minus.onclick();await settle();
 assert.deepEqual(h.lapBodies[1],{action:'minus',uid:'u1',index:1});
 review.onclick();await settle();
 assert.deepEqual(h.lapBodies[2],{action:'review',uid:'u1',lap_id:'7'});
 const first=h.nodes.get('boardBody').querySelectorAll('tr.row')[0];
 first.onclick();
 assert.equal(h.nodes.get('detailCard').hidden,false);
 h.nodes.get('dClose').onclick();
 assert.equal(h.nodes.get('detailCard').hidden,true);
});
test('saved Event correction posts to the Event API and refreshes its lap caches',async()=>{
 const calls=[];
 const DATA={eventCurrent:{id:'ev',name:'Event',stages:[{id:'st',name:'Q1A'}]},
  eventStageLaps:{},eventLapBoard:{},eventLapWarnings:{},
  eventLapCanCorrect:{},eventLapCanUndo:{},eventLapReason:{},
  eventTimingRenderKey:'stale'};
 const p=pure(['applyEventLapBoard','savedLapAction'],{
  DATA,lapModalStageId:'st',lapModalUid:'e1',
  api:async(url,body)=>{calls.push([url,body]);return {ok:true,
   laps:[{entry_id:'e1',lap_no:1,lap_ms:9000}],
   board:[{uid:'e1',n_lap:6}],warnings:[{uid:'e1',reviewed:false}],
   can_correct:true,can_undo:true,reason:''};},
  toast(){},gagal(e){throw e;},renderEventDetail(){},renderLapModal(){},
  $:()=>({hidden:false})});
 await p.savedLapAction('plus',{index:2});
 assert.equal(calls[0][0],'/api/event/lap');
 assert.deepEqual(JSON.parse(JSON.stringify(calls[0][1])),
  {event_id:'ev',stage_id:'st',action:'plus',entry_id:'e1',index:2});
 assert.equal(DATA.eventLapCanCorrect.st,true);
 assert.equal(DATA.eventLapCanUndo.st,true);
 assert.deepEqual(JSON.parse(JSON.stringify(DATA.eventLapBoard.st)),
  [{uid:'e1',n_lap:6}]);
 assert.equal(DATA.eventStageLaps.st.length,1);
 assert.equal(DATA.eventTimingRenderKey,'');
});
test('Event finalization unlocks only when every stage is saved and posts publish',async()=>{
 const calls=[],drafts=[];
 const DATA={eventBusy:false,eventDirty:false,
  eventCurrent:{id:'ev',stages:[{id:'a',status:'saved'},{id:'b',status:'saved'}]},
  eventResults:[],eventStandings:[],eventQualifying:[]};
 const p=pure(['eventAllStagesSaved','finalizeEvent'],{
  DATA,eventFinal:event=>!!event.published_at,
  api:async(url,body)=>{calls.push([url,body]);
   return {ok:true,event:{...DATA.eventCurrent,published_at:1,
    results_state:'final'},results:[],standings:[],qualifying:[]};},
  saveEventDraft:async silent=>{drafts.push(silent);return true;},
  uiConfirm:async()=>true,clearEventLapCache(){},muatEventList:async()=>{},
  renderEventDetail(){},toast(){},gagal(e){throw e;},updateEventHeader(){}});
 assert.equal(p.eventAllStagesSaved(DATA.eventCurrent),true);
 DATA.eventCurrent.stages[1].status='review';
 assert.equal(p.eventAllStagesSaved(DATA.eventCurrent),false);
 await p.finalizeEvent();
 assert.deepEqual(calls,[]);
 assert.deepEqual(drafts,[]);
 DATA.eventCurrent.stages[1].status='saved';
 DATA.eventDirty=true;
 await p.finalizeEvent();
 assert.deepEqual(drafts,[true]);
 assert.deepEqual(JSON.parse(JSON.stringify(calls)),
  [['/api/event/publish',{event_id:'ev'}]]);
 assert.equal(DATA.eventCurrent.results_state,'final');
});
test('lap correction and manual finalization are present in both timing consoles',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['btnLapCorrect','eventFinalize'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/id="btnLapCorrect"[^>]*disabled/);
 assert.match(quick,/\/api\/event\/lap/);
 assert.match(quick,/function openEventLapModal\(/);
 assert.match(quick,/function openSavedLapModal\(/);
 assert.match(quick,/lapModalMode==='saved'/);
 assert.match(quick,/data-ev-lap/);
 assert.match(quick,/data-ev-finalize/);
 assert.match(quick,/function finalizeEvent\(/);
 assert.match(quick,/Simpan tanpa meninjau lap/);
 assert.match(quick,/data-ev-save-race[^>]*>Simpan sesi</);
 assert.match(quick,/Finalisasi Event/);
});
test('Event stage cards explain when each session can still be corrected',()=>{
 const p=pure(['eventStageCorrectionText','eventFinal']);
 const event={stages:[],results_state:'live'};
 assert.equal(p.eventStageCorrectionText(event,{status:'saved'}).tone,'open');
 assert.match(p.eventStageCorrectionText(event,{status:'saved'}).text,/sesi berikutnya/);
 assert.equal(p.eventStageCorrectionText(event,{status:'locked'}).tone,'locked');
 assert.match(p.eventStageCorrectionText(event,{status:'locked'}).text,/Terkunci/);
 assert.match(p.eventStageCorrectionText({...event,published_at:1},{status:'published'}).text,/Event final/);
 assert.match(quick,/ev-stage-correction/);
 const css=fs.readFileSync(path.join(root,'yurlaps-ui.css'),'utf8');
 assert.match(css,/\.ev-stage-correction\.open/);
 assert.match(css,/\.ev-stage-correction\.locked/);
});
test('Event Sesi stored stages expose per-driver lap drilldown without exposing active or review stages',async()=>{
 const event={id:'ev-sesi',name:'Smoke Event',status:'running',results_state:'live',
  classes:[{id:'c1',name:'1/10 Buggy'}],
  entries:[
   {id:'e1',class_id:'c1',name:'Driver One',nick:'Irul',transponder:'101',status:'checked_in'},
   {id:'e2',class_id:'c1',name:'Driver Two',nick:'Budi',transponder:'102',status:'checked_in'}
  ],
  format:{phases:[{id:'q',kind:'qualifying',name:'Kualifikasi',groups:{count:1,max:6,min:1}}]},
  stages:[
   {id:'st-saved',phase_id:'q',kind:'qualifying',round:1,group:'A',sequence:1,
    class_id:'c1',name:'Kualifikasi 1',status:'saved',entry_ids:['e1','e2']},
   {id:'st-locked',phase_id:'q',kind:'qualifying',round:2,group:'A',sequence:2,
    class_id:'c1',name:'Kualifikasi 2',status:'locked',entry_ids:['e1','e2']},
   {id:'st-review',phase_id:'q',kind:'qualifying',round:3,group:'A',sequence:3,
    class_id:'c1',name:'Kualifikasi 3',status:'review',entry_ids:['e1','e2']},
   {id:'st-active',phase_id:'q',kind:'qualifying',round:4,group:'A',sequence:4,
    class_id:'c1',name:'Kualifikasi 4',status:'active',entry_ids:['e1','e2']}
  ]};
 const board=[
  {uid:'e1',nick:'Irul',name:'Driver One',laps:[10500,11000],
   lap_meta:[{id:1,source:'decoder',valid:true,reviewed:false},
             {id:2,source:'estimated',valid:false,reviewed:true}],
   n_lap:2,real_laps:1,synthetic_laps:1,best_ms:10500,pos:1,no:1},
  {uid:'e2',nick:'Budi',name:'Driver Two',laps:[],lap_meta:[],
   n_lap:0,real_laps:0,synthetic_laps:0,best_ms:null,pos:2,no:2}
 ];
 const stageLaps={ok:true,laps:[
  {id:1,event_id:'ev-sesi',stage_id:'st-saved',entry_id:'e1',lap_no:1,lap_ms:10500,
   source:'decoder',valid:1,reviewed:0},
  {id:2,event_id:'ev-sesi',stage_id:'st-saved',entry_id:'e1',lap_no:2,lap_ms:11000,
   source:'estimated',valid:0,reviewed:1}
 ],board,warnings:[],can_correct:true,can_undo:false,reason:''};
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__EVENT_SESI_TEST__={DATA,renderEventSesi,handleEventClick};\n})();');
 const h=appHarness({},{source,stageLaps});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__EVENT_SESI_TEST__;
 api.DATA.eventCurrent=event;
 api.DATA.eventTab='sesi';
 api.renderEventSesi();
 const markup=h.nodes.get('eventTab-sesi').innerHTML;
 assert.match(markup,/4 sesi · 2 tersimpan/);
 assert.match(markup,/data-ev-sesi-stage="st-saved"/);
 assert.match(markup,/data-ev-sesi-stage="st-locked"/);
 assert.doesNotMatch(markup,/data-ev-sesi-stage="st-review"/);
 assert.doesNotMatch(markup,/data-ev-sesi-stage="st-active"/);
 assert.match(markup,/data-ev-sesi-stage="st-saved" data-ev-sesi-entry="e1"/);
 assert.match(markup,/data-ev-sesi-stage="st-saved" data-ev-sesi-entry="e2"/);
 assert.match(markup,/Lap tersimpan per driver/);

 const click=(stage,entry)=>api.handleEventClick({target:{closest:()=>({
  dataset:{evSesiStage:stage,evSesiEntry:entry}})}});
 click('st-saved','e1');
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.stageLapCalls.length,1);
 assert.match(h.stageLapCalls[0],/^\/api\/event\/stage-laps\?event_id=ev-sesi&stage_id=st-saved$/);
 assert.equal(h.nodes.get('modalSesiLaps').hidden,false);
 assert.equal(h.nodes.get('sesiLapsTitle').textContent,'Lap tersimpan · Irul');
 assert.equal(h.nodes.get('sesiLapsSub').textContent,'Smoke Event · Kualifikasi 1');
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/Irul/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/TP 101/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/2 lap/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/Best 10\.500/);
 const rows=h.nodes.get('sesiLapsRows').innerHTML;
 assert.match(rows,/L1/);
 assert.match(rows,/10\.500/);
 assert.match(rows,/decoder/);
 assert.ok(rows.includes('<td>Ya</td>')&&rows.includes('>Belum<'));
 assert.match(rows,/class="est-row"/);
 assert.match(rows,/L2/);
 assert.match(rows,/11\.000/);
 assert.match(rows,/estimated/);
 assert.ok(rows.includes('<td>Tidak</td>')&&rows.includes('>Sudah<'));
 assert.equal(h.nodes.get('sesiLapsNote').textContent,
  'Hanya baca. Gunakan Koreksi lap di tab Timing untuk mengubah hasil tersimpan.');
 h.nodes.get('sesiLapsClose').onclick();
 assert.equal(h.nodes.get('modalSesiLaps').hidden,true);

 click('st-saved','e2');
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.stageLapCalls.length,1,'cached stage board serves the next driver');
 assert.equal(h.nodes.get('modalSesiLaps').hidden,false);
 assert.equal(h.nodes.get('sesiLapsTitle').textContent,'Lap tersimpan · Budi');
 assert.match(h.nodes.get('sesiLapsRows').innerHTML,
  /Belum ada lap tersimpan untuk driver ini\./);
 for(const id of ['modalSetting','modalRegulations','modalStageEntries'])
  h.nodes.get(id).hidden=true;
 h.listeners.keydown[0]({key:'Escape'});
 assert.equal(h.nodes.get('modalSesiLaps').hidden,true);

 click('st-review','e1');
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('modalSesiLaps').hidden,true);
 assert.equal(h.nodes.get('toast').textContent,
  'Lap tersimpan tersedia setelah sesi disimpan');
 assert.equal(h.stageLapCalls.length,1,'active/review stages never fetch stored laps');
});
test('Event timing tower and standings rows open per-driver lap and stats detail',async()=>{
 const entry=(id,nick,name,transponder)=>({id,class_id:'c1',name,nick,transponder,status:'checked_in'});
 const event={id:'ev-lap',name:'GS Autowork Event',status:'running',results_state:'live',
  classes:[{id:'c1',name:'1/10 Buggy'}],
  entries:[entry('e1','Irul','Driver One','101'),entry('e2','Budi','Driver Two','102')],
  format:{phases:[
   {id:'q-phase',kind:'qualifying',name:'Kualifikasi',enabled:false,sessions:1,
    groups:{count:1,min:1},points:{winner:0,dnq_mode:'last'},drop:{worst:0},
    seed:{tiebreak:['points']},rank:'result',start_mode:'grid',stagger_gap_ms:10000},
   {id:'f-phase',kind:'final',name:'Final',enabled:true,sessions:1,
    groups:{count:1,min:1},points:{winner:0,dnq_mode:'last'},drop:{worst:0},
    seed:{tiebreak:['best_finish','best_finish_time']},rank:'result',start_mode:'grid',
    stagger_gap_ms:10000,bump_up:{enabled:false}}
  ]},
  stages:[
   {id:'st-final',phase_id:'f-phase',kind:'final',round:1,group:'A',sequence:1,
    class_id:'c1',name:'Final A',status:'saved',entry_ids:['e1','e2']},
   {id:'st-review',phase_id:'f-phase',kind:'final',round:1,group:'A',sequence:1,
    class_id:'c1',name:'Final A',status:'review',entry_ids:['e1','e2']}
  ]};
 const results=[{stage_id:'st-final',rows:[
  {entry_id:'e1',position:1,scored_position:1,status:'FIN',classification:'FIN',points:0,
   dropped:false,best_ms:10000,total_ms:45750,laps:4,top3_ms:10100,top5_ms:null,
   consecutive_ms:null,consecutive5_ms:null},
  {entry_id:'e2',position:2,scored_position:2,status:'FIN',classification:'FIN',points:2,
   dropped:false,best_ms:11000,total_ms:46300,laps:4,top3_ms:11433,top5_ms:null,
   consecutive_ms:11433,consecutive5_ms:null}
 ]}];
 const summary=(row)=>healthRound(row);
 function healthRound(row){
  return {entry_id:row.entry_id,class_id:'c1',phase_id:'f-phase',position:row.position,
   points:row.points,dropped:0,best_lap:row.best_ms,total_ms:row.total_ms,laps:row.laps,
   wins:row.position===1?1:0,best_finish:row.position,best_finish_time:row.total_ms,
   results:[{stage_id:'st-final',round:1,group:'A',stage_name:'Final A',kind:'final',
    position:row.position,scored_position:row.scored_position,status:'FIN',
    points:row.points,best_ms:row.best_ms,total_ms:row.total_ms,laps:row.laps,
    top3_ms:row.top3_ms,dropped:false}]};
 }
 const board=[
  {uid:'e1',name:'Driver One',nick:'Irul',no:1,pos:1,
   laps:[10000,10250,15000,10500],
   lap_meta:[{id:1,source:'decoder',valid:true,reviewed:false},
             {id:2,source:'decoder',valid:true,reviewed:true},
             {id:3,source:'estimated',valid:false,reviewed:false},
             {id:4,source:'decoder',valid:true,reviewed:false}],
   n_lap:4,real_laps:3,synthetic_laps:1,best_ms:10000,total_ms:45750,
   top3_ms:10100,top5_ms:null,consecutive_ms:null,consecutive5_ms:null,
   result_status:'FIN',classification:'FIN',points:10,dropped:false},
  {uid:'e2',name:'Driver Two',nick:'Budi',no:2,pos:2,
   laps:[12000,11500,11800,11000],
   lap_meta:[{id:5,source:'decoder',valid:true,reviewed:false},
             {id:6,source:'decoder',valid:true,reviewed:false},
             {id:7,source:'decoder',valid:true,reviewed:false},
             {id:8,source:'decoder',valid:true,reviewed:false}],
   n_lap:4,real_laps:4,synthetic_laps:0,best_ms:null,total_ms:null,
   top3_ms:null,top5_ms:null,consecutive_ms:null,consecutive5_ms:null,
   result_status:'FIN',classification:'FIN',points:8,dropped:false}
 ];
 const stageLaps={ok:true,laps:[
  {id:1,entry_id:'e1',lap_no:1,lap_ms:10000,source:'decoder',valid:1,reviewed:0},
  {id:2,entry_id:'e1',lap_no:2,lap_ms:10250,source:'decoder',valid:1,reviewed:1},
  {id:3,entry_id:'e1',lap_no:3,lap_ms:15000,source:'estimated',valid:0,reviewed:0},
  {id:4,entry_id:'e1',lap_no:4,lap_ms:10500,source:'decoder',valid:1,reviewed:0},
  {id:5,entry_id:'e2',lap_no:1,lap_ms:12000,source:'decoder',valid:1,reviewed:0},
  {id:6,entry_id:'e2',lap_no:2,lap_ms:11500,source:'decoder',valid:1,reviewed:0},
  {id:7,entry_id:'e2',lap_no:3,lap_ms:11800,source:'decoder',valid:1,reviewed:0},
  {id:8,entry_id:'e2',lap_no:4,lap_ms:11000,source:'decoder',valid:1,reviewed:0}
 ],board,warnings:[],can_correct:true,can_undo:false,reason:''};
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__EVENT_LAP_DETAIL_TEST__={DATA,renderEventTiming,renderEventStandings,handleEventClick,handleEventKeydown};\n})();');
 const h=appHarness({},{source,stageLaps});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__EVENT_LAP_DETAIL_TEST__;
 Object.assign(api.DATA,{eventCurrent:event,eventResults:results,
  eventStandings:results[0].rows.map(summary),eventQualifying:[],
  activeEvent:null,eventTab:'timing',eventTimingStage:'st-final',eventTimingRenderKey:''});
 api.renderEventTiming(true);
 let timing=h.nodes.get('eventTab-timing').innerHTML;
 assert.match(timing,/data-ev-sesi-stage="st-final" data-ev-sesi-entry="e1"/);
 assert.match(timing,/class="tower-row row" role="button" tabindex="0"/);
 assert.match(timing,/data-ev-sesi-entry="e2"/);
 assert.match(timing,/Rata3/);
 assert.match(timing,/10\.100/);
 assert.match(timing,/11\.433/);
 assert.match(timing,/11\.000/);

 api.DATA.eventTimingStage='st-review';
 api.DATA.eventTimingRenderKey='';
 api.renderEventTiming(true);
 timing=h.nodes.get('eventTab-timing').innerHTML;
 assert.doesNotMatch(timing,/data-ev-sesi-entry/);

 api.DATA.eventTimingStage='st-final';
 api.DATA.eventTimingRenderKey='';
 api.renderEventTiming(true);
 const click=dataset=>api.handleEventClick({target:{closest:()=>({dataset})}});
 click({evSesiStage:'st-final',evSesiEntry:'e1'});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.stageLapCalls.length,1);
 assert.match(h.stageLapCalls[0],/^\/api\/event\/stage-laps\?event_id=ev-lap&stage_id=st-final$/);
 assert.equal(h.nodes.get('modalSesiLaps').hidden,false);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/Irul/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/TP 101/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/4 lap/);
 assert.match(h.nodes.get('sesiLapsSummary').innerHTML,/Best 10\.000/);
 const metaHtml=h.nodes.get('sesiLapsMeta').innerHTML;
 assert.match(metaHtml,/Status <b>FIN<\/b>/);
 assert.match(metaHtml,/Klasifikasi <b>FIN<\/b>/);
 assert.match(metaHtml,/Poin <b>10<\/b>/);
 const statsHtml=h.nodes.get('sesiLapsStats').innerHTML;
 assert.match(statsHtml,/data-lap-stat="best"><span>Best<\/span><b>10\.000<\/b>/);
 assert.match(statsHtml,/data-lap-stat="total"><span>Total<\/span><b>45\.750<\/b>/);
 assert.match(statsHtml,/data-lap-stat="top3"><span>Top 3<\/span><b>10\.100<\/b>/);
 assert.match(statsHtml,/data-lap-stat="consecutive"><span>3 lap berurutan<\/span><b>—<\/b>/);
 assert.match(statsHtml,/data-lap-stat="average"><span>Rata-rata<\/span><b>11\.438<\/b>/);
 const rows=h.nodes.get('sesiLapsRows').innerHTML;
 assert.ok(!rows.includes('Δ best'),'table header carries the delta label');
 assert.match(rows,/class="num delta"/);
 assert.match(rows,/<td>L1<\/td>\s*<td class="num best">10\.000<\/td>\s*<td class="num delta">Best<\/td>/);
 assert.match(rows,/<td>L2<\/td>\s*<td class="num">10\.250<\/td>\s*<td class="num delta">\+0\.250<\/td>/);
 assert.match(rows,/<tr class="est-row">\s*<td>L3<\/td>\s*<td class="num">15\.000<\/td>\s*<td class="num delta">—<\/td>/);
 assert.match(rows,/<td>L4<\/td>\s*<td class="num">10\.500<\/td>\s*<td class="num delta">\+0\.500<\/td>/);
 assert.ok(rows.includes('<td>Ya</td>')&&rows.includes('<td>Tidak</td>'));
 assert.ok(rows.includes('>Sudah<')&&rows.includes('>Belum<'));
 h.nodes.get('sesiLapsClose').onclick();
 assert.equal(h.nodes.get('modalSesiLaps').hidden,true);

 // Keyboard activation on row/table targets opens the same detail; typing in
 // controls and pressing Enter inside a button is never hijacked.
 const keyTarget=(dataset,blocked=false)=>({
  dataset,preventDefault(){},closest:sel=>blocked?{}:(sel==='[data-ev-sesi-entry]'?{dataset}:null)});
 api.handleEventKeydown({key:'Enter',preventDefault(){},target:keyTarget({evSesiStage:'st-final',evSesiEntry:'e2'})});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('modalSesiLaps').hidden,false);
 assert.equal(h.stageLapCalls.length,1,'cached board serves keyboard detail');
 assert.equal(h.nodes.get('sesiLapsTitle').textContent,'Lap tersimpan · Budi');
 const budiStats=h.nodes.get('sesiLapsStats').innerHTML;
 assert.match(budiStats,/data-lap-stat="best"><span>Best<\/span><b>11\.000<\/b>/);
 assert.match(budiStats,/data-lap-stat="total"><span>Total<\/span><b>46\.300<\/b>/);
 assert.match(budiStats,/data-lap-stat="top3"><span>Top 3<\/span><b>11\.433<\/b>/);
 assert.match(budiStats,/data-lap-stat="consecutive"><span>3 lap berurutan<\/span><b>11\.433<\/b>/);
 assert.match(budiStats,/data-lap-stat="average"><span>Rata-rata<\/span><b>11\.575<\/b>/);
 assert.match(h.nodes.get('sesiLapsRows').innerHTML,/\+1\.000/);
 h.nodes.get('sesiLapsClose').onclick();
 api.handleEventKeydown({key:'Enter',preventDefault(){},target:keyTarget({evSesiStage:'st-final',evSesiEntry:'e1'},true)});
 api.handleEventKeydown({key:' ',preventDefault(){},target:keyTarget({evSesiStage:'st-final',evSesiEntry:'e1'})});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('sesiLapsTitle').textContent,'Lap tersimpan · Irul');
 h.nodes.get('sesiLapsClose').onclick();

 Object.assign(api.DATA,{eventTab:'klasemen',
  eventStandingsView:{classId:'c1',qualifyingOpen:false,blocks:{}}});
 api.renderEventStandings();
 const standings=h.nodes.get('eventTab-klasemen').innerHTML;
 assert.match(standings,/Klik baris driver untuk melihat lap dan statistik\./);
 assert.match(standings,/class="[^"]*ev-lap-row[^"]*" data-ev-sesi-stage="st-final" data-ev-sesi-entry="e1"/);
 assert.match(standings,/data-ev-sesi-stage="st-final" data-ev-sesi-entry="e2"/);
 assert.match(standings,/data-ev-std-open-stage="st-final"/);
 click({evSesiStage:'st-final',evSesiEntry:'e2'});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('modalSesiLaps').hidden,false);
 assert.equal(h.nodes.get('sesiLapsTitle').textContent,'Lap tersimpan · Budi');
 assert.equal(h.stageLapCalls.length,1,'standings row reuses the cached stage board');
});
test('finishing with an unresolved warning does not auto-open the save dialog',async()=>{
 const warning={uid:'u1',name:'One',no:1,index:3,lap:4,lap_id:'7',kind:'long',
  lap_ms:30000,median_ms:10000,reviewed:false};
 const h=appHarness({status:'live',can_correct:true,warnings:[warning],klasemen:[lapRow()]});
 for(let i=0;i<12;i++)await settle();
 h.nodes.get('modalSave').hidden=true;
 h.nodes.get('btnFinish').onclick();
 await h.nodes.get('finishSave').onclick();await settle();
 assert.equal(h.getRace().status,'done');
 assert.equal(h.nodes.get('modalSave').hidden,true);
 assert.equal(h.nodes.get('warnStrip').hidden,false);
});
test('preset form exposes six ranks and forces all laps for staggered lap races',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const rank of ['result','best','top3','top5','consecutive3','consecutive5'])
  assert.match(html,new RegExp(`value="${rank}"`));
 const p=pure(['presetConfig'],{RANK_META:{result:{},best:{},top3:{},top5:{},
  consecutive3:{},consecutive5:{}}});
 const cfg=p.presetConfig({target:'laps',start_mode:'staggered',
  lap_finish_mode:'current_lap',rank:'top5'});
 assert.equal(cfg.lap_finish_mode,'all_laps');
 assert.equal(cfg.rank,'top5');
});
test('preset editor uses a timer, lap stepper, and click-to-open help',async()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['setHours','setMinutes','setSeconds','lapStepper','lapMinus','lapPlus','helpTip','dClose'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/Tutup detail/);
 const helpCount=[...html.matchAll(/class="help"[^>]*data-help="[^"]+"/g)].length;
 assert.ok(helpCount>=10,'setiap opsi punya tombol bantuan');
 assert.ok(!quick.includes('/api/race/lock'),'rute lock driver sudah dihapus');
 assert.doesNotMatch(html,/lockChip|Tarik driver|Lepas/);
 const p=pure(['durasiDetik']);
 assert.equal(p.durasiDetik(1,2,3),3723);
 const h=appHarness();for(let i=0;i<12;i++)await settle();
 h.nodes.get('helpTip').hidden=true;
 const btn={dataset:{help:'Penjelasan singkat'},classList:{add(){},remove(){}},
  getBoundingClientRect:()=>({left:100,top:80,width:18,height:18,bottom:98})};
 h.listeners.click[0]({target:{closest:()=>btn},preventDefault(){},stopPropagation(){}});
 assert.equal(h.nodes.get('helpTip').hidden,false);
 assert.equal(h.nodes.get('helpTip').textContent,'Penjelasan singkat');
 h.nodes.get('setCancel').onclick();
 assert.equal(h.nodes.get('modalSetting').hidden,true);
 assert.equal(h.nodes.get('helpTip').hidden,true);
 h.nodes.get('modalSetting').hidden=false;
 h.listeners.keydown[0]({key:'Escape'});
 assert.equal(h.nodes.get('modalSetting').hidden,true);
});
test('driver card shows a ready plain-language state without an install action',async()=>{
 const h=appHarness({status:'idle'});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('driverCard').dataset.state,'ok');
 assert.equal(h.nodes.get('driverTitle').textContent,'Decoder siap dipakai');
 assert.equal(h.nodes.get('driverMessage').textContent,'Decoder siap menerima data passing.');
 assert.equal(h.nodes.get('driverService'),undefined,'technical driver service details stay removed');
 assert.equal(h.nodes.get('btnDriverInstall').hidden,true);
 assert.equal(h.nodes.get('btnDriverCheck').disabled,false);
});
test('driver card installs the decoder driver with one click and rechecks the device',async()=>{
 const noDriver={present:true,status:'no_driver',driver_ok:false,can_install:true,
  install_reason:'siap',message:'Driver WinUSB belum terpasang.'};
 const h=appHarness({status:'idle'},{device:noDriver});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('driverCard').dataset.state,'warn');
 assert.equal(h.nodes.get('driverTitle').textContent,'Driver decoder belum terpasang');
 assert.match(h.nodes.get('driverMessage').textContent,/belum terpasang/);
 assert.equal(h.nodes.get('btnDriverInstall').hidden,false);
 assert.equal(h.nodes.get('btnDriverInstall').disabled,false);
 assert.match(h.nodes.get('btnDriverInstall').title,/administrator/);
 const install=h.nodes.get('btnDriverInstall').onclick();
 assert.equal(h.nodes.get('modalConfirm').hidden,false);
 assert.match(h.nodes.get('confirmMessage').textContent,/UAC/);
 assert.equal(h.nodes.get('confirmTitle').textContent,'Pasang driver decoder');
 h.nodes.get('confirmOk').onclick();
 await install;
 assert.deepEqual(h.driverInstalls,[{}]);
 assert.equal(h.nodes.get('toast').textContent,'Driver WinUSB berhasil dipasang.');
 assert.equal(h.nodes.get('driverCard').dataset.state,'ok');
 assert.equal(h.nodes.get('btnDriverInstall').hidden,true);
 await h.nodes.get('btnDriverCheck').onclick();
 assert.deepEqual(h.redetects,['/api/device/redetect']);
});
test('driver card explains a disconnected decoder and manual Zadig fallback',async()=>{
 const disconnected={present:false,status:'not_plugged',driver_ok:null,can_install:true,
  message:'YurLaps Decoder tidak terdeteksi. Hubungkan ke port USB dan coba lagi.'};
 const h=appHarness({status:'idle'},{device:disconnected});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('driverCard').dataset.state,'idle');
 assert.equal(h.nodes.get('driverTitle').textContent,'Decoder belum terhubung');
 assert.equal(h.nodes.get('btnDriverInstall').hidden,true);
 assert.match(h.nodes.get('driverMessage').textContent,/Hubungkan/);

 const zadigOnly={present:true,status:'no_driver',driver_ok:false,can_install:false,
  install_reason:'Zadig tersedia sebagai alat manual.',message:'Driver WinUSB belum terpasang.'};
 const manual=appHarness({status:'idle'},{device:zadigOnly});
 for(let i=0;i<12;i++)await settle();
 assert.equal(manual.nodes.get('driverCard').dataset.state,'warn');
 assert.equal(manual.nodes.get('btnDriverInstall').hidden,true);
 assert.match(manual.nodes.get('driverMessage').textContent,/Zadig tersedia/);
 assert.match(manual.nodes.get('btnDriverInstall').title,/Zadig tersedia/);
});
test('driver install is disabled while a race is running',async()=>{
 const noDriver={present:true,status:'no_driver',driver_ok:false,can_install:true,
  install_reason:'siap',message:'Driver WinUSB belum terpasang.'};
 const h=appHarness({status:'live'},{device:noDriver});
 for(let i=0;i<12;i++)await settle();
 assert.equal(h.nodes.get('btnDriverInstall').hidden,false);
 assert.equal(h.nodes.get('btnDriverInstall').disabled,true);
});
test('driver install failure shows the backend message on the card and toast',async()=>{
 const noDriver={present:true,status:'no_driver',driver_ok:false,can_install:true,
  install_reason:'siap',message:'Driver WinUSB belum terpasang.'};
 const msg='Katalog driver (usb_device.cat) tidak ditemukan atau tidak valid, sehingga Windows tidak dapat memverifikasi driver. Setujui dialog izin administrator (UAC) saat pemasangan, lalu coba lagi.';
 const h=appHarness({status:'idle'},{device:noDriver,installError:msg});
 for(let i=0;i<12;i++)await settle();
 h.nodes.get('errorBanner').hidden=true;
 const install=h.nodes.get('btnDriverInstall').onclick();
 h.nodes.get('confirmOk').onclick();
 await install;
 assert.deepEqual(h.driverInstalls,[{}]);
 assert.equal(h.nodes.get('toast').textContent,msg);
 assert.equal(h.nodes.get('driverMessage').textContent,msg);
 assert.equal(h.nodes.get('driverCard').dataset.state,'warn');
 assert.equal(h.nodes.get('errorBanner').hidden,true);
 assert.equal(h.nodes.get('btnDriverInstall').disabled,false);
 assert.equal(h.nodes.get('btnDriverInstall').textContent,'Pasang driver');
 assert.doesNotMatch(h.nodes.get('driverMessage').textContent.toLowerCase(),/colok/);
});
test('driver install notice clears after a successful recheck',async()=>{
 const noDriver={present:true,status:'no_driver',driver_ok:false,can_install:true,
  install_reason:'siap',message:'Driver WinUSB belum terpasang.'};
 const ready={present:true,status:'ok',driver_ok:true,can_install:true,
  install_reason:'siap',message:'Driver WinUSB siap.',service:'WinUSB'};
 const msg='Pemasangan driver dibatalkan. Setujui dialog izin administrator (UAC), lalu coba lagi.';
 const h=appHarness({status:'idle'},{device:noDriver,installError:msg,afterRedetect:ready});
 for(let i=0;i<12;i++)await settle();
 const install=h.nodes.get('btnDriverInstall').onclick();
 h.nodes.get('confirmOk').onclick();
 await install;
 assert.equal(h.nodes.get('driverMessage').textContent,msg);
 await h.nodes.get('btnDriverCheck').onclick();
 assert.equal(h.nodes.get('driverCard').dataset.state,'ok');
 assert.equal(h.nodes.get('driverTitle').textContent,'Decoder siap dipakai');
 assert.equal(h.nodes.get('driverMessage').textContent,'Decoder siap menerima data passing.');
 assert.equal(h.nodes.get('btnDriverInstall').hidden,true);
});

test('Event redesign exposes class catalog, five tabs, sensor check-in, and modern timing without legacy heat UI',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const order=['practice','quickrace','event','championship','history','member','guest','track','class','decoder','settings']
  .map(v=>html.indexOf(`data-view="${v}"`));
 assert.ok(order.every(i=>i>=0),'semua menu utama ada');
 assert.deepEqual([...order].sort((a,b)=>a-b),order,'Class berada tepat setelah Track');
 const pos=v=>html.indexOf(`data-view="${v}"`);
 assert.ok(pos('championship')>pos('event')&&pos('championship')<pos('history'),'Championship berada setelah Event');
 for(const id of ['view-class','btnClassAdd','classList',
   'eventTab-setup','eventTab-peserta','eventTab-sesi','eventTab-timing','eventTab-klasemen',
   'modalGenerate','genClasses','modalEntry','entryForm','entryMode','entryCar'])
  assert.match(html,new RegExp(`id="${id}"`));
 // Class authoring lives on the website; the desktop catalog is read-only.
 assert.doesNotMatch(html,/id="(modalClass|classForm|clsName)"/);
 for(const tab of ['setup','peserta','sesi','timing','klasemen'])
  assert.match(html,new RegExp(`data-etab="${tab}"`));
 assert.doesNotMatch(html,/data-etab="(babak|driver|stages|standings)"/);
 assert.doesNotMatch(html,/>Babak</i);
 assert.doesNotMatch(html,/>Race Day</i);
 assert.match(html,/id="modalStageEntries"/);
 assert.match(html,/id="modalStageEntries"[\s\S]*id="stageEntriesBody"[\s\S]*id="stageEntriesSave"/);
 assert.match(quick,/eventCanEditStageEntries/);
 assert.match(quick,/data-ev-stage-entries/);
 assert.match(quick,/Atur peserta manual hanya tersedia untuk kualifikasi/);
 assert.match(quick,/Peserta Final dihasilkan otomatis dari kualifikasi/);
 assert.match(quick,/Satu pembalap hanya boleh berada di 1 grup pada ronde yang sama/);
 const ranks=['result','best','top3','top5','consecutive3','consecutive5'];
 const select=html.match(/<select id="setRank">([\s\S]*?)<\/select>/)[1];
 assert.deepEqual([...select.matchAll(/value="([^"]+)"/g)].map(m=>m[1]),ranks);
 assert.ok((quick.match(/evHelp\(/g)||[]).length>=15,'bantuan hanya untuk pengaturan yang membingungkan');
 for(const hint of ['IFMAR','Hanya ronde kedua','Posisi terakhir','Drop worst','Seeding scope'])
  assert.ok(quick.includes(hint),`bantuan ${hint} tersedia`);
 assert.doesNotMatch(quick,/Pengaturan lanjutan/);
 assert.doesNotMatch(quick,/publishCurrentEvent/);
 assert.doesNotMatch(html,/eventLiveBar/);
 assert.match(html,/id="eventLocked"/);
 assert.doesNotMatch(html,/Publikasikan/);
 assert.match(quick,/Jumlah ronde/);
 assert.match(quick,/Jumlah leg/);
 assert.match(quick,/Pembagian grup/);
 assert.match(quick,/function attachPresetToPhase/);
 assert.match(quick,/runStatus === 'done'/);
 assert.match(quick,/data-ev-view-stage/);
 assert.match(quick,/eventNextReadyStage/);
 assert.match(quick,/stage-laps/);
 assert.match(quick,/attachPresetToPhase\(saved, presetEditContext\.phase\)/,
  'preset baru dari fase Event menempel ke fase itu');
 assert.match(quick,/function applyPresetToEvent/);
 for(const route of ['/api/event/activate','/api/event/start','/api/event/stop',
   '/api/event/result','/api/event/reset','/api/event/conflict',
   '/api/event/checkin/arm','/api/event/checkin/stop','/api/event/registration'])
  assert.ok(quick.includes(route),`rute ${route} dipakai UI`);
 assert.ok(quick.includes('stopActiveEventTiming'));
 assert.match(quick,/Aktifkan/);assert.match(quick,/Nonaktifkan/);
 assert.doesNotMatch(quick,/eventStageEdit|data-stage-edit|startEventPractice|eventPractice/);
 assert.doesNotMatch(quick,/\/api\/race\/lock/);
 assert.doesNotMatch(quick,/Babak Event|babak selesai|batalkan babak/i);
});

test('Event setup exposes group sizing, points basis, and a custom points table editor',()=>{
 const p=pure(['eventIfmarTable','eventPointsMode','eventPointsDirection','eventPointsDirectionText','eventPointsSummary']);
 assert.deepEqual([...p.eventIfmarTable(0,5)],[0,2,3,4,5]);
 assert.deepEqual([...p.eventIfmarTable(1,5)],[1,2,3,4,5]);
 assert.equal(p.eventPointsMode({winner:0,table:[]}),'ifmar0');
 assert.equal(p.eventPointsMode({winner:1,table:[]}),'ifmar1');
 assert.equal(p.eventPointsMode({winner:0,table:[100,90]}),'custom');
 assert.equal(p.eventPointsDirection({table:[10,15,20]}),'low');
 assert.equal(p.eventPointsDirection({table:[100,90,80]}),'high');
 assert.equal(p.eventPointsDirection({table:[100,90,95]}),'');
 assert.equal(p.eventPointsDirection({table:[10,10,10]}),'');
 assert.match(p.eventPointsDirectionText({table:[100,90]}),/Poin besar menang/);
 assert.match(p.eventPointsSummary({points:{winner:0,table:[100,90]}}),/poin besar menang/);
 assert.match(quick,/Pembagian grup/);
 assert.match(quick,/Isi grup teratas dulu/);
 assert.match(quick,/Bagi rata/);
 assert.match(quick,/Basis poin/);
 assert.match(quick,/Gabungan per ronde/);
 assert.match(quick,/Per grup/);
 assert.match(quick,/juara tiap grup mendapat poin juara/i);
 assert.match(quick,/\+ 5 posisi/);
 assert.match(quick,/− 5 posisi/);
 assert.match(quick,/Isi ulang IFMAR/);
 assert.match(quick,/data-ev-points-add/);
 assert.match(quick,/data-ev-points-mode/);
});
test('Event points matrix and drop follow the table direction',()=>{
 const p=pure(['eventSafePosition','eventBuildMatrix','eventCountingSum']);
 const rows=[
  {entry_id:'a',position:1,points:200,results:[]},
  {entry_id:'b',position:2,points:180,results:[]}
 ];
 const matrix=p.eventBuildMatrix(rows,[],new Map(),'high');
 assert.deepEqual(matrix.map(row=>row.gap),[0,20]);
 assert.equal(p.eventCountingSum([100,100,70],1,'high'),200);
 assert.equal(p.eventCountingSum([10,15,20],1,'low'),25);
});
test('Event page refreshes website registrations without closing the Event',()=>{ assert.match(quick,/async function refreshOpenEvent\(/);
 assert.match(quick,/setInterval\(refreshOpenEvent,10000\)/);
 assert.match(quick,/DATA\.eventDirty \|\| DATA\.eventBusy/);
 assert.match(quick,/querySelector\('\.modal:not\(\[hidden\]\)'\)/);
 assert.match(quick,/DATA\.eventTab === 'timing'/);
 assert.match(quick,/visibilitychange/);
});

test('Event archive list and restore controls stay local to the app',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['eventArchiveWrap','eventArchivedList','eventArchiveCount','eventDelete'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/Hasil Event yang diarsip tidak muncul di website dan tidak dihitung ke rekor/);
 assert.match(html,/Arsipkan Event/);
 assert.match(quick,/DATA\.archivedEvents/);
 assert.match(quick,/data-event-restore/);
 assert.match(quick,/function eventCardMarkup/);
 assert.match(quick,/\/api\/event\/archive/);
 assert.match(quick,/Pulihkan Event/);
 assert.doesNotMatch(quick,/updatePracticeVisibility|practice.*visibility/i);
});

test('Event format picker, bump-up controls, regulations sheet, and recovery UI are wired',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const css=fs.readFileSync(path.join(root,'yurlaps-ui.css'),'utf8');
 for(const id of ['errorBanner','errorBannerText','errorBannerClose',
   'modalRegulations','regTitle','regBody','regClose','regPrint','eventRegulations'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/id="errorBanner"[^>]*role="alert"/);
 assert.match(html,/id="toast"[^>]*role="status"/);
 assert.match(html,/id="eventRegulations"[^>]*aria-haspopup="dialog"/);
 assert.match(html,/id="modalRegulations"[\s\S]*?role="dialog"[\s\S]*?aria-modal="true"/);

 assert.match(quick,/function showError\(/);
 assert.match(quick,/function clearError\(/);
 assert.match(quick,/function gagal\(/);
 assert.match(quick,/showError\(/);
 assert.match(quick,/clearError\(\)/);

 assert.match(quick,/function eventTemplateCards\(/);
 assert.match(quick,/data-ev-template=/);
 assert.match(quick,/function applyEventTemplate\(/);
 assert.match(quick,/role="radiogroup"/);
 assert.match(quick,/function eventFormatPreview\(/);
 assert.match(quick,/function evPhasePreview\(/);
 assert.match(quick,/function evBumpLayout\(/);
 for(const label of ['3 ronde kualifikasi','Standar IFMAR','final bertingkat'])
  assert.ok(quick.includes(label),`deskripsi template ${label}`);
 for(const legacy of ['2h-final','Klasemen Heat','Format lama','phase.kind === \'heat\''])
  assert.ok(!quick.includes(legacy),`UI tidak lagi memuat format/fase lama ${legacy}`);
 assert.match(quick,/Format terkunci karena jadwal sudah dibuat/);

 assert.match(quick,/function eventBumpControls\(/);
 assert.match(quick,/bump_up\.enabled/);
 assert.match(quick,/bump_up\.count/);
 assert.match(quick,/Final bertingkat \(bump-up\)/);
 assert.match(quick,/C → B → A, start bumper di belakang/);
 assert.match(quick,/stage\.bumpers/);
 assert.match(quick,/ev-stage-bump/);
 assert.match(quick,/event-tier/);
 assert.match(quick,/menunggu final/);
 assert.match(quick,/class="event-tier"/);

 assert.match(quick,/\/api\/event\/regulations/);
 assert.match(quick,/function openEventRegulations\(/);
 assert.match(quick,/function renderEventRegulations\(/);
 assert.match(quick,/window\.print\(\)/);
 assert.ok(quick.includes('if(DATA.eventDirty && !(await saveEventDraft(true))) return;'),
  'regulasi menyimpan setup yang belum tersimpan');
 assert.match(quick,/data-ev-regulations/);
 assert.match(html,/Cetak \/ PDF/);

 assert.doesNotMatch(quick,/schedule_cleared/);
 assert.doesNotMatch(quick,/Jadwal lama dikosongkan/);
 assert.doesNotMatch(quick,/toast\([^)]*6500\)/);

 assert.match(css,/\.ev-template-grid/);
 assert.match(css,/\.ev-template\.on/);
 assert.match(css,/\.ev-preview-grid/);
 assert.match(css,/\.ev-bump-box\.on/);
 assert.match(css,/\.ev-stage-bump/);
 assert.match(css,/\.event-tier/);
 assert.match(css,/@media print/);
 assert.match(css,/body > #modalRegulations/);
 assert.match(css,/#modalRegulations \.foot \{ display: none; \}/);
});
test('status help, Stop dialog, and bump rule avoid time-target DNF and stale DSQ',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const quick=fs.readFileSync(path.join(root,'quickrace.js'),'utf8');
 const helps=[...html.matchAll(/class="help"[^>]*data-help="([^"]+)"/g)]
  .map(match=>match[1]).filter(text=>/^FIN:/.test(text));
 assert.equal(helps.length,2);
 for(const text of helps){
  assert.match(text,/target waktu/);
  assert.match(text,/DNS: tidak pernah start/);
  assert.match(text,/DNF: khusus target jumlah lap/);
  assert.match(text,/DNQ/);
  assert.match(text,/NC/);
  assert.doesNotMatch(text,/sudah melewati garis finis/);
 }
 const stop=html.match(/id="modalFinish"[\s\S]*?<div class="sub">([\s\S]*?)<\/div>/);
 assert.ok(stop,'Stop dialog copy exists');
 assert.match(stop[1],/Pada target waktu/);
 assert.match(stop[1],/Pada target jumlah lap/);
 assert.match(stop[1],/DNF \(atau DNQ bila lap kurang\)/);
 assert.match(quick,/DNS dan DNQ tidak naik/);
 assert.doesNotMatch(quick,/DNS, DNQ, dan DSQ/);
});
test('Event standings renderer mirrors classes, bump-up rounds, matrix, charts, and rules',async()=>{
 const entry=(id,class_id,name,nick,transponder)=>({id,class_id,name,nick,transponder,status:'checked_in'});
 const event={id:'ev-std',name:'Smoke Event',status:'running',
  classes:[{id:'c1',name:'1/10 Buggy'},{id:'c2',name:'Truck'}],
  entries:[entry('e1','c1','Driver One','Buggy One','101'),entry('e2','c1','Driver Two','Buggy Two','102'),
   entry('e3','c1','Driver Three','Buggy Three','103'),entry('e4','c1','Driver Four','Buggy Four','104'),
   entry('e5','c2','Truck One','Truck One','201'),entry('e6','c2','Truck Two','Truck Two','202')],
  format:{phases:[
   {id:'q-phase',kind:'qualifying',name:'Kualifikasi',enabled:true,sessions:2,
    groups:{count:1,min:1},points:{winner:0,dnq_mode:'last'},drop:{worst:1},
    seed:{tiebreak:['points','best_lap']},rank:'result',start_mode:'grid',stagger_gap_ms:10000},
   {id:'f-phase',kind:'final',name:'Final',enabled:true,sessions:1,
    groups:{count:1,min:1},points:{winner:0,dnq_mode:'last'},drop:{worst:0},
    seed:{tiebreak:['best_finish','best_finish_time']},rank:'result',start_mode:'grid',
    stagger_gap_ms:10000,bump_up:{enabled:true,count:1,grid:'rear'}}
  ]},
  stages:[
   {id:'q1',phase_id:'q-phase',kind:'qualifying',round:1,group:'A',sequence:1,
    class_id:'c1',name:'Kualifikasi 1',status:'saved',entry_ids:['e1','e2','e3','e4']},
   {id:'q2',phase_id:'q-phase',kind:'qualifying',round:2,group:'A',sequence:2,
    class_id:'c1',name:'Kualifikasi 2',status:'saved',entry_ids:['e1','e2','e3','e4']},
   {id:'fa',phase_id:'f-phase',kind:'final',round:1,group:'A',sequence:10,
    class_id:'c1',name:'Final A',status:'saved',entry_ids:['e1','e2','e3']},
   {id:'fb',phase_id:'f-phase',kind:'final',round:1,group:'B',sequence:11,
    class_id:'c1',name:'Final B',status:'saved',entry_ids:['e4']},
   {id:'q1c2',phase_id:'q-phase',kind:'qualifying',round:1,group:'A',sequence:3,
    class_id:'c2',name:'Kualifikasi 1',status:'saved',entry_ids:['e5','e6']},
   {id:'fa2',phase_id:'f-phase',kind:'final',round:1,group:'A',sequence:12,
    class_id:'c2',name:'Final A',status:'saved',entry_ids:['e5','e6']}
  ]};
 const round=(stage_id,round,group,position,points,best_ms,extra={})=>({
  stage_id,round,group,position,scored_position:position,status:'FIN',points,
  best_ms,total_ms:best_ms*10,laps:10,top3_ms:best_ms,top5_ms:best_ms,
  consecutive_ms:best_ms,consecutive5_ms:best_ms,...extra});
 const summary=(entry_id,class_id,phase_id,position,points,extra={})=>({
  entry_id,class_id,phase_id,position,points,dropped:extra.dropped||0,
  best_lap:extra.best_lap||null,total_ms:extra.total_ms||null,laps:extra.laps||16,
  wins:extra.wins||0,best_finish:extra.best_finish||null,
  best_finish_time:extra.best_finish_time||null,
  results:extra.results||[]});
 const qRows=[
  summary('e1','c1','q-phase',2,2,{dropped:0,best_lap:18120,total_ms:303293,wins:1,
   best_finish:1,best_finish_time:303293,results:[
    round('q1',1,'A',1,0,18120,{dropped:false}),
    round('q2',2,'A',2,2,18200,{dropped:false})]}),
  summary('e2','c1','q-phase',1,0,{best_lap:18010,total_ms:301900,wins:1,
   best_finish:1,best_finish_time:301900,results:[
    round('q1',1,'A',2,2,18100,{dropped:false}),
    round('q2',2,'A',1,0,18010,{dropped:false})]}),
  summary('e3','c1','q-phase',3,3,{best_lap:18250,total_ms:305000,best_finish:3,
   results:[round('q1',1,'A',3,3,18250,{dropped:false}),
    round('q2',2,'A',4,4,18350,{dropped:true})]}),
  summary('e4','c1','q-phase',4,3,{best_lap:18300,total_ms:305500,best_finish:4,
   results:[round('q1',1,'A',4,4,18400,{dropped:true}),
    round('q2',2,'A',3,3,18300,{dropped:false})]})
 ];
 const fRows=[
  summary('e1','c1','f-phase',1,0,{best_lap:17900,total_ms:301000,wins:1,best_finish:1,
   best_finish_time:301000,results:[round('fa',1,'A',1,0,17900)]}),
  summary('e2','c1','f-phase',2,2,{best_lap:17950,total_ms:302000,best_finish:2,
   best_finish_time:302000,results:[round('fa',1,'A',2,2,17950)]}),
  summary('e3','c1','f-phase',3,3,{best_lap:18050,total_ms:303000,best_finish:3,
   best_finish_time:303000,results:[round('fa',1,'A',3,3,18050)]}),
  summary('e4','c1','f-phase',4,0,{best_lap:18100,total_ms:303500,wins:1,best_finish:1,
   best_finish_time:303500,results:[round('fb',1,'B',4,0,18100)]})
 ];
 const q2Rows=[
  summary('e5','c2','q-phase',1,0,{best_lap:19000,total_ms:320000,wins:1,best_finish:1,
   results:[round('q1c2',1,'A',1,0,19000)]}),
  summary('e6','c2','q-phase',2,2,{best_lap:19100,total_ms:322000,best_finish:2,
   results:[round('q1c2',1,'A',2,2,19100)]})
 ];
 const f2Rows=[
  summary('e5','c2','f-phase',1,0,{best_lap:18900,total_ms:318000,wins:1,best_finish:1,
   results:[round('fa2',1,'A',1,0,18900)]}),
  summary('e6','c2','f-phase',2,2,{best_lap:19000,total_ms:319000,best_finish:2,
   results:[round('fa2',1,'A',2,2,19000)]})
 ];
 const raw=(rows,ids)=>rows.map((row,index)=>({entry_id:ids[index],position:row.position,
  status:'FIN',best_ms:row.best_ms,total_ms:row.total_ms,laps:row.laps}));
 const ids=rows=>rows.map(row=>row.entry_id);
 const results=[
  {stage_id:'q1',rows:raw(qRows.map(row=>row.results[0]),ids(qRows))},
  {stage_id:'q2',rows:raw(qRows.map(row=>row.results[1]),ids(qRows))},
  {stage_id:'fa',rows:raw(fRows.slice(0,3).map(row=>row.results[0]),ids(fRows.slice(0,3)))},
  {stage_id:'fb',rows:raw([fRows[3].results[0]],[fRows[3].entry_id])},
  {stage_id:'q1c2',rows:raw(q2Rows.map(row=>row.results[0]),ids(q2Rows))},
  {stage_id:'fa2',rows:raw(f2Rows.map(row=>row.results[0]),ids(f2Rows))}
 ];
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__EVENT_STANDINGS_TEST__={DATA,renderEventStandings,handleEventClick};\n})();');
 const h=appHarness({},{source});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__EVENT_STANDINGS_TEST__;
 Object.assign(api.DATA,{eventCurrent:event,eventStandings:[...fRows,...f2Rows],
  eventQualifying:[...qRows,...q2Rows],eventResults:results,
  eventStandingsView:{classId:null,qualifyingOpen:false,blocks:{}}});
 api.renderEventStandings();
 const click=dataset=>api.handleEventClick({target:{closest:()=>({dataset})}});
 const pane=()=>h.nodes.get('eventTab-klasemen').innerHTML;
 let html=pane();
 assert.match(html,/1\/10 Buggy/);assert.match(html,/Truck/);
 assert.match(html,/data-ev-std-class="c1"/);assert.match(html,/data-ev-std-class="c2"/);
 assert.match(html,/Klasemen Event/);assert.match(html,/FINAL/);
 assert.match(html,/data-ev-std-round="final\|g:A"/);
 assert.match(html,/data-ev-std-round="final\|g:B"/);
 assert.match(html,/Final A/);assert.match(html,/event-tier/);
 assert.match(html,/Klasemen Poin/);assert.match(html,/ev-std-matrix/);
 assert.match(html,/Pemimpin klasemen/);
 assert.match(html,/data-ev-std-matrix-sort="final\|total"/);
 assert.match(html,/data-ev-std-round-sort="final\|best"/);
 assert.match(html,/ev-std-chartcard/);assert.match(html,/ev-std-heattable/);
 assert.match(html,/data-ev-std-chart="final\|position"/);
 assert.match(html,/data-ev-std-heatmap="final\|points"/);
 assert.match(html,/Bump-up/);assert.match(html,/Best lap Event/);
 assert.doesNotMatch(html,/undefined|NaN/);

 click({evStdClass:'c2'});
 html=pane();
 assert.match(html,/class="ev-std-class on"[^>]*data-ev-std-class="c2"|data-ev-std-class="c2"[^>]*class="ev-std-class on"/);
 assert.match(html,/Klasemen Poin/);assert.match(html,/Truck One/);
 assert.doesNotMatch(html,/Buggy One/);

 click({evStdClass:'c1'});
 click({evStdQualToggle:'1'});
 html=pane();
 assert.match(html,/Kualifikasi \(TQ\)/);
 assert.match(html,/data-ev-std-round="qualifying\|r:1"/);
 assert.match(html,/data-ev-std-round="qualifying\|r:2"/);
 assert.match(html,/ev-std-qual-body/);

 click({evStdChart:'qualifying|position'});
 html=pane();
 assert.match(html,/ev-std-linechart/);assert.match(html,/<svg/);
 assert.match(html,/<polyline/);assert.match(html,/ev-std-legend-item/);

 click({evStdHeatmap:'qualifying|points'});
 click({evStdChart:'qualifying|heatmap'});
 html=pane();
 assert.match(html,/ev-std-heatmap/);assert.match(html,/ev-std-heattile/);
 assert.match(html,/data-ev-std-heatmap="qualifying\|position"/);

 click({evStdMatrixSort:'final|total'});
 html=pane();
 assert.match(html,/Urutan tampilan:/);assert.match(html,/Urutan resmi/);
 assert.match(html,/data-ev-std-matrix-reset="final"/);
 click({evStdMatrixReset:'final'});
 assert.doesNotMatch(pane(),/Urutan tampilan:/);

 click({evStdRoundSort:'qualifying|best'});
 assert.match(pane(),/Urutan tampilan:/);
 click({evStdRoundReset:'qualifying'});
 assert.doesNotMatch(pane(),/Urutan tampilan:/);

 click({evStdRound:'qualifying|r:2'});
 html=pane();
 assert.match(html,/Kualifikasi 2/);
 assert.match(html,/data-ev-std-open-stage="q2"/);
 const migrated=JSON.stringify(api.DATA.eventStandingsView);
 assert.match(migrated,/"classId":"c1"/);
 assert.match(migrated,/"qualifyingOpen":true/);
});
test('Event standings lock group priority and offer per-group standings and round detail',async()=>{
 const entry=(id,name,nick)=>({id,class_id:'c1',name,nick,transponder:'100',status:'checked_in'});
 const stage=(id,round,group,sequence)=>({id,phase_id:'f-phase',kind:'final',round,group,
  sequence,class_id:'c1',name:`Final ${round} ${group}`,status:'saved',
  entry_ids:group==='A'?['e1','e2']:['e3','e4']});
 const event={id:'ev-grouped',name:'Grouped Final',status:'running',
  classes:[{id:'c1',name:'1/10 Buggy'}],
  entries:[entry('e1','Driver One','Buggy One'),entry('e2','Driver Two','Buggy Two'),
   entry('e3','Driver Three','Buggy Three'),entry('e4','Driver Four','Buggy Four')],
  format:{phases:[{id:'f-phase',kind:'final',name:'Final',enabled:true,sessions:2,
   groups:{count:2,min:2,max:4,sizing:'fill',distribution:'block',reseed:'none'},
   points:{winner:0,dnq_mode:'last',basis:'group'},drop:{worst:0},
   seed:{tiebreak:['best_finish','best_finish_time'],mode:'standings'},rank:'result',
   start_mode:'grid',stagger_gap_ms:10000,bump_up:{enabled:false}}]},
  stages:[stage('f1a',1,'A',1),stage('f1b',1,'B',2),
   stage('f2a',2,'A',3),stage('f2b',2,'B',4)]};
 const round=(stage_id,round,group,position,points,best_ms)=>({
  stage_id,round,group,position,scored_position:position,status:'FIN',points,
  best_ms,total_ms:best_ms*10,laps:10});
 const summary=(entry_id,position,group,group_position,points,extra={})=>({
  entry_id,class_id:'c1',phase_id:'f-phase',position,group,
  group_position,group_size:2,points,dropped:0,
  best_lap:extra.best_lap,total_ms:extra.total_ms,laps:16,
  wins:extra.wins||0,best_finish:extra.best_finish,best_finish_time:extra.best_finish_time,
  results:extra.results});
 const rows=[
  summary('e1',1,'A',1,0,{best_lap:17900,total_ms:301000,wins:2,best_finish:1,best_finish_time:301000,
   results:[round('f1a',1,'A',1,0,17900),round('f2a',2,'A',1,0,17950)]}),
  summary('e2',2,'A',2,4,{best_lap:18000,total_ms:302000,best_finish:2,best_finish_time:302000,
   results:[round('f1a',1,'A',2,2,18000),round('f2a',2,'A',2,2,18010)]}),
  summary('e3',3,'B',1,2,{best_lap:18050,total_ms:303000,wins:1,best_finish:1,best_finish_time:302500,
   results:[round('f1b',1,'B',1,0,18050),round('f2b',2,'B',2,2,18100)]}),
  summary('e4',4,'B',2,2,{best_lap:18100,total_ms:303500,wins:1,best_finish:1,best_finish_time:303500,
   results:[round('f1b',1,'B',2,2,18100),round('f2b',2,'B',1,0,18120)]})
 ];
 const raw=stageRows=>stageRows.map((row,index)=>({entry_id:row.entry_id,position:row.position,
  status:'FIN',best_ms:row.best_ms,total_ms:row.best_ms*10,laps:10}));
 const results=[
  {stage_id:'f1a',rows:raw(rows.slice(0,2).map(row=>row.results[0]))},
  {stage_id:'f1b',rows:raw(rows.slice(2).map(row=>row.results[0]))},
  {stage_id:'f2a',rows:raw(rows.slice(0,2).map(row=>row.results[1]))},
  {stage_id:'f2b',rows:raw(rows.slice(2).map(row=>row.results[1]))}
 ];
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__EVENT_GROUPED_TEST__={DATA,renderEventStandings,handleEventClick};\n})();');
 const h=appHarness({},{source});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__EVENT_GROUPED_TEST__;
 Object.assign(api.DATA,{eventCurrent:event,eventStandings:rows,eventQualifying:[],
  eventResults:results,eventStandingsView:{classId:null,qualifyingOpen:false,blocks:{}}});
 api.renderEventStandings();
 const click=dataset=>api.handleEventClick({target:{closest:()=>({dataset})}});
 const pane=()=>h.nodes.get('eventTab-klasemen').innerHTML;
 let html=pane();
 assert.match(html,/data-ev-std-view="final\|event"/);
 assert.match(html,/data-ev-std-view="final\|group"/);
 assert.match(html,/Klasemen Event/);
 assert.match(html,/Urutan resmi: Grup A → B → C/);
 assert.match(html,/data-ev-std-round="final\|g:A"/);
 assert.match(html,/data-ev-std-round="final\|g:B"/);
 assert.match(html,/Grup A/);assert.match(html,/Grup B/);
 // Round columns are legs across groups (F1, F2), not one column per group.
 assert.match(html,/data-ev-std-matrix-sort="final\|col:r:1"/);
 assert.match(html,/data-ev-std-matrix-sort="final\|col:r:2"/);
 // Active group A shows both of its legs, not another group's leg.
 assert.match(html,/data-ev-std-open-stage="f1a"/);
 assert.match(html,/data-ev-std-open-stage="f2a"/);
 assert.doesNotMatch(html,/data-ev-std-open-stage="f1b"/);
 assert.match(html,/Final 1/);assert.match(html,/Final 2/);
 // Event matrix keeps official A → B order even though A2 has more points than B1.
 const matrixAt=html.indexOf('<table class="ev-std-table ev-std-matrix"');
 const matrixHtml=html.slice(matrixAt,html.indexOf('</table>',matrixAt));
 const order=['Buggy One','Buggy Two','Buggy Three','Buggy Four']
  .map(name=>matrixHtml.indexOf(name));
 assert.ok(order.every(index=>index>=0)&&order.every((value,index)=>!index||value>order[index-1]),
  'Event standings keep group priority A → B → C');
 assert.match(matrixHtml,/Grup A/);assert.match(matrixHtml,/Grup B/);
 assert.doesNotMatch(html,/undefined|NaN/);

 click({evStdRound:'final|g:B'});
 html=pane();
 assert.match(html,/data-ev-std-open-stage="f1b"/);
 assert.match(html,/data-ev-std-open-stage="f2b"/);
 assert.doesNotMatch(html,/data-ev-std-open-stage="f1a"/);

 click({evStdView:'final|group'});
 html=pane();
 assert.match(html,/Klasemen Grup/);
 assert.match(html,/data-ev-std-group="final\|A"/);
 assert.match(html,/data-ev-std-group="final\|B"/);
 assert.match(html,/Klasemen Poin · Grup A/);
 assert.match(html,/Pemimpin grup/);
 // Group matrix only contains group A and uses local group positions.
 const groupMatrixAt=html.indexOf('<table class="ev-std-table ev-std-matrix"');
 const groupMatrix=html.slice(groupMatrixAt,html.indexOf('</table>',groupMatrixAt));
 assert.match(groupMatrix,/Buggy One/);assert.match(groupMatrix,/Buggy Two/);
 assert.doesNotMatch(groupMatrix,/Buggy Three/);
 assert.ok(groupMatrix.indexOf('Buggy One')<groupMatrix.indexOf('Buggy Two'));
 assert.doesNotMatch(html,/undefined|NaN/);

 click({evStdGroup:'final|B'});
 html=pane();
 assert.match(html,/Klasemen Poin · Grup B/);
 assert.match(html,/data-ev-std-open-stage="f1b"/);
 assert.match(html,/data-ev-std-open-stage="f2b"/);
 assert.doesNotMatch(html,/data-ev-std-open-stage="f1a"/);
 const groupBAt=html.indexOf('<table class="ev-std-table ev-std-matrix"');
 const groupBMatrix=html.slice(groupBAt,html.indexOf('</table>',groupBAt));
 assert.match(groupBMatrix,/Buggy Three/);assert.match(groupBMatrix,/Buggy Four/);
 assert.doesNotMatch(groupBMatrix,/Buggy One/);
 assert.ok(groupBMatrix.indexOf('Buggy Three')<groupBMatrix.indexOf('Buggy Four'),
  'Group B uses its own local tie-break');
 assert.doesNotMatch(html,/undefined|NaN/);
});

test('Championship app menu, authoring editor, publish, flyer, and Event link are wired',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const css=fs.readFileSync(path.join(root,'yurlaps-ui.css'),'utf8');
 for(const id of ['championshipBadge','view-championship','championshipListPane',
   'championshipNew','championshipSummary','championshipList','championshipDetailPane',
   'championshipBack','championshipTitle','championshipMeta','championshipStatus',
   'championshipDelete','championshipSave','championshipSetup'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/data-view="championship"/);
 for(const route of ['/api/championship/save','/api/championship/delete',
   '/api/championship/publish','/api/championship/flyer','/api/event/pause',
   '/api/event/resume','/api/event/archive'])
  assert.ok(quick.includes(route),`rute ${route} dipakai UI`);
 for(const marker of ['function champDefaultRules','function champNormalizeRuleForUi',
   'function prepareChampionshipDocument','function champRuleEditorHtml',
   'function champStandingsPreviewHtml','function renderChampionshipDetail',
   'function renderChampionshipList','function renderChampionshipBadge',
   'function ensureChampionshipOptions','function muatChampionshipPage',
   'function openChampionship','function newChampionship','function saveChampionshipDraft',
   'function publishChampionshipClass','function deleteCurrentChampionship',
   'function uploadChampionshipFlyer','function handleChampionshipEdit',
   'function handleChampionshipClick','data-champ-override','data-champ-publish',
   'data-champ-class-add','data-champ-class-remove','data-champ-flyer-remove',
   'data-champ-rule="points_mode"','data-champ-points-index',
   'data-champ-points-add','data-champ-points-remove','data-champ-points-reset',
   'function champTableDirection',
   'data-champ-rule="missing_points"','data-champ-rule="drop_worst"',
   'data-champ-rule="drop_missing"','data-champ-rule="direction"'])
  assert.ok(quick.includes(marker),`Championship UI: ${marker}`);
 assert.match(quick,/published_classes.*published_standings/s);
 assert.match(css,/\.champ-class-card\.published/);
 assert.match(css,/\.champ-rules/);
 assert.match(css,/\.event-status\.paused/);
 assert.match(css,/\.event-back\.back-champ/);
 // Event Setup links at most one Championship and Championship detail opens Events back.
 assert.match(quick,/data-evt="championship_id"/);
 assert.match(quick,/data-ev-open-championship/);
 assert.match(quick,/Kembali ke Championship/);
 assert.match(quick,/eventBackChampionship/);
 assert.ok(quick.includes("if(path === 'championship_id') value = value || null;"));
 assert.equal([...quick.matchAll(/path === 'championship_id'\) value = value \|\| null;/g)].length,1);
});
test('Championship scoring UI normalizes rules and builds save payloads correctly',async()=>{
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__CHAMP_TEST__={DATA,prepareChampionshipDocument,champNormalizeRuleForUi,champRulePayload,champRuleEditorHtml,champDirectionHint,champTableDirection};\n})();');
 const h=appHarness({},{source});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__CHAMP_TEST__;
 const normalized=api.champNormalizeRuleForUi({points_mode:'event_points',direction:'low',drop_worst:99,drop_missing:'false',
  tie_break:['wins','bogus','wins'],points_table:'100, 90, 80',missing_points:-4});
 assert.equal(normalized.points_mode,'event_points');
 assert.equal(normalized.direction,'low');
 assert.deepEqual([...normalized.points_table],[100,90,80]);
 assert.equal(normalized.drop_worst,50);
 assert.equal(normalized.drop_missing,false);
 assert.equal(normalized.missing_points,0);
 assert.deepEqual([...normalized.tie_break],['wins']);
 const empty=api.champNormalizeRuleForUi({});
 assert.deepEqual([...empty.tie_break],['points','wins','best_finish','best_lap']);
 assert.equal(empty.points_mode,'event_position');
 // event_position derives direction from the table; event_points keeps the select.
 const low=api.champNormalizeRuleForUi({points_mode:'event_position',points_table:[10,20,30]});
 assert.equal(low.direction,'low');
 const payload=api.prepareChampionshipDocument({
  id:'champ-1',name:'Sumatera Series',flyer_url:null,
  classes:[{id:'c1',name:'1/10 Buggy'},{id:'c2',name:'Truck'}],
  rules:{default:{points_mode:'event_position',points_table:[10,20,30],
    missing_points:2,drop_worst:1,drop_missing:false,
    tie_break:['points','best_lap'],direction:'low'},
   classes:{c1:{points_mode:'event_points',points_table:[],missing_points:0,
    drop_worst:0,drop_missing:true,tie_break:['wins'],direction:'low'}}}
 });
 assert.deepEqual(Object.keys(payload).sort(),['classes','flyer_url','id','name','rules']);
 assert.equal(payload.rules.default.direction,'low');
 assert.equal(payload.rules.classes.c1.direction,'low');
 assert.equal(payload.rules.classes.c2,undefined);
 assert.equal(payload.published_standings,undefined);
 assert.equal(payload.published_classes,undefined);
 const html=api.champRuleEditorHtml({},'default',payload.rules.default);
 assert.match(html,/data-champ-rule="points_mode"/);
 assert.match(html,/data-champ-points-index="default:0"[^>]*value="10"/);
 assert.match(html,/data-champ-points-index="default:2"[^>]*value="30"/);
 assert.match(html,/data-champ-points-add="default"/);
 assert.match(html,/data-champ-points-remove="default"/);
 assert.match(html,/data-champ-points-reset="default"/);
 assert.match(html,/data-champ-rule="drop_missing"/);
 assert.match(html,/data-champ-tb-add="default"/);
 assert.match(html,/Poin kecil menang|poin kecil menang/);
 assert.match(html,/Posisi setelah P3 memakai poin terakhir \(30\)/);
 assert.doesNotMatch(html,/data-champ-rule="points_table"/);
 const pointsHtml=api.champRuleEditorHtml({},'default',payload.rules.classes.c1);
 assert.match(pointsHtml,/data-champ-rule="direction"/);
 assert.match(pointsHtml,/Tabel poin hanya dipakai pada mode Posisi klasemen akhir Event/);
 assert.doesNotMatch(pointsHtml,/data-champ-points-index/);
 // Auto direction validation mirrors the backend monotonic rule.
 assert.equal(api.champTableDirection([10,8,6,5]),'high');
 assert.equal(api.champTableDirection([0,2,3,4]),'low');
 assert.equal(api.champTableDirection([10,5,8]),'');
 assert.equal(api.champTableDirection([5,5,5]),'');
 const invalidHtml=api.champRuleEditorHtml({},'default',{points_mode:'event_position',
  points_table:[10,5,8],tie_break:['points'],drop_missing:true});
 assert.match(invalidHtml,/Tabel belum valid/);
 assert.match(invalidHtml,/Tabel harus berurutan naik/);
});

test('Championship points table editor edits, adds, removes, and resets positions',async()=>{
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__CHAMP_EDIT_TEST__={DATA,renderChampionshipDetail,handleChampionshipEdit,handleChampionshipClick};\n})();');
 const h=appHarness({},{source});for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__CHAMP_EDIT_TEST__;
 const doc={id:'champ-1',name:'Series',flyer_url:null,
  classes:[{id:'c1',name:'Buggy'}],published_classes:{},published_standings:{},
  rules:{default:{points_mode:'event_position',
   points_table:[10,8,6,5,4,3,2,1],missing_points:0,drop_worst:0,
   drop_missing:true,tie_break:['points'],direction:'high'},classes:{}},
  revision:0};
 Object.assign(api.DATA,{championshipCurrent:doc,championships:[],
  championshipLinked:[],championshipStandings:{},classes:[],championshipDirty:false});
 api.renderChampionshipDetail();
 const rules=()=>doc.rules.default;
 const click=d=>api.handleChampionshipClick({target:{closest:()=>({dataset:d})}});
 const edit=(value,opts={})=>api.handleChampionshipEdit({
  type:opts.type||'change',
  target:{value:String(value),dataset:{champPointsIndex:opts.index||'default:0'},
   matches:()=>false}});
 // Edit one position and derive direction automatically.
 edit(20);
 assert.deepEqual([...rules().points_table],[20,8,6,5,4,3,2,1]);
 assert.equal(rules().direction,'high');
 // Add 5 positions continues the descending table with zero points.
 await click({champPointsAdd:'default'});
 assert.equal(rules().points_table.length,13);
 assert.deepEqual([...rules().points_table.slice(8)], [0,0,0,0,0]);
 assert.equal(rules().points_table[8],0);
 assert.equal(rules().direction,'high');
 // Remove 5 positions trims back to 8.
 await click({champPointsRemove:'default'});
 assert.equal(rules().points_table.length,8);
 // Reset restores the default table.
 rules().points_table=[20,25,30];
 await click({champPointsReset:'default'});
 assert.deepEqual([...rules().points_table],[10,8,6,5,4,3,2,1]);
 assert.equal(rules().direction,'high');
 // A rising (low-point) table flips direction and appends upward.
 rules().points_table=[0,2,3];
 edit(3,{type:'input',index:'default:2'});
 assert.deepEqual([...rules().points_table],[0,2,3]);
 assert.equal(rules().direction,'low');
 await click({champPointsAdd:'default'});
 assert.equal(rules().points_table.length,10);
 assert.deepEqual([...rules().points_table],[0,2,3,4,5,6,7,8,9,10]);
 assert.equal(rules().direction,'low');
 assert.match(h.nodes.get('championshipSetup').innerHTML,
  /data-champ-points-index="default:2"[^>]*value="3"/);
});

test('Championship list/detail renderer shows publish state, preview matrix, and Event links',()=>{
 const source=quick.replace(/\}\)\(\);\s*$/,
  'window.__CHAMP_RENDER_TEST__={DATA,renderChampionshipList,renderChampionshipDetail};\n})();');
 const h=appHarness({},{source});
 const api=h.context.window.__CHAMP_RENDER_TEST__;
 api.DATA.championships=[{id:'champ-1',name:'Sumatera Series',status:'published',
  class_count:2,published_class_count:1,event_count:2,official_event_count:1,flyer_url:'https://x/f.jpg'}];
 api.DATA.classes=[{id:'c1',name:'1/10 Buggy'},{id:'c2',name:'Truck'},{id:'c3',name:'Mini'}];
 api.DATA.championshipCurrent={id:'champ-1',name:'Sumatera Series',flyer_url:null,
  classes:[{id:'c1',name:'1/10 Buggy'},{id:'c2',name:'Truck'}],
  published_classes:{c1:true},published_standings:{c1:{}},
  rules:{default:{points_mode:'event_position',points_table:[10,8,6,5,4,3,2,1],
    missing_points:0,drop_worst:0,drop_missing:true,
    tie_break:['points','wins','best_finish','best_lap'],direction:'high'},classes:{}},
  status:'published',revision:2};
 api.DATA.championshipLinked=[
  {id:'ev1',name:'Round 1',date:'2026-01-01',status:'completed',results_state:'final',
   track:'Track A',entry_count:12,published_at:123},
  {id:'ev2',name:'Round 2',date:'2026-02-01',status:'running',track:'Track B',entry_count:8}
 ];
 api.DATA.championshipStandings={c1:{
  columns:[{key:'ev1',label:'Round 1',shortLabel:'R1'}],
  matrix:[{position:1,name:'Alpha',nick:'A',guest:false,points:10,
    cells:{ev1:{points:10,missing:false,dropped:false}}},
   {position:2,name:'Beta',nick:'B',guest:true,points:0,
    cells:{ev1:{points:0,missing:true,dropped:false}}}],
  events:[{id:'ev1',name:'Round 1'}]
 }};
 api.DATA.championshipDirty=true;
 api.renderChampionshipList();
 const list=h.nodes.get('championshipList').innerHTML;
 assert.match(list,/data-championship-open="champ-1"/);
 assert.match(list,/Sebagian terbit/);
 assert.match(list,/1 dari 2 kelas terbit/);
 api.renderChampionshipDetail();
 const header=h.nodes.get('championshipSetup').innerHTML;
 assert.match(header,/champNameInput/);
 assert.match(header,/champFlyerInput/);
 assert.match(header,/data-champ-class-add/);
 assert.match(header,/data-champ-override="c1"/);
 assert.match(header,/data-champ-publish="c1" data-champ-published="1"/);
 assert.match(header,/Tarik dari website/);
 assert.match(header,/data-champ-publish="c2" data-champ-published="0"/);
 assert.match(header,/Publikasikan kelas/);
 assert.match(header,/champ-preview-table/);
 assert.match(header,/Alpha/);
 assert.match(header,/DNS/);
 assert.match(header,/Round 1/);
 assert.match(header,/data-champ-event-open="ev1"/);
 assert.match(header,/data-champ-event-open="ev2"/);
 assert.match(header,/Belum dihitung/);
 assert.match(header,/Perubahan Championship belum disimpan/);
 assert.equal(h.nodes.get('championshipTitle').textContent,'Sumatera Series');
 assert.equal(h.nodes.get('championshipStatus').textContent,'Sebagian terbit');
});
test('Event pause, resume, and archive controls are present in list and detail without running lock',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['eventPause','eventResume','eventDelete','eventArchiveWrap','eventArchivedList'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(quick,/paused:'Dijeda'/);
 assert.match(quick,/data-event-pause/);
 assert.match(quick,/data-event-resume/);
 assert.match(quick,/data-event-archive/);
 assert.match(quick,/function pauseEventById/);
 assert.match(quick,/function resumeEventById/);
 assert.match(quick,/function archiveEventById/);
 assert.match(quick,/timing dihentikan sementara/);
 assert.doesNotMatch(quick,/Event yang sedang berjalan tidak dapat diarsipkan/);
 assert.match(quick,/Sesi timing aktif Event ini akan dihentikan dan decoder dilepas/);
});

test('confirm dialog replaces native Windows dialogs and restores focus',async()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 for(const id of ['modalConfirm','confirmTitle','confirmMessage','confirmMark','confirmInputField',
  'confirmInputLabel','confirmInput','confirmInputHint','confirmError','confirmCancel','confirmOk'])
  assert.match(html,new RegExp(`id="${id}"`));
 assert.match(html,/role="alertdialog"/);
 assert.doesNotMatch(quick,/(^|[^.\w])(confirm|prompt)\s*\(/m,'tidak ada dialog native di quickrace.js');
 const updates=fs.readFileSync(path.join(root,'updates.js'),'utf8');
 assert.doesNotMatch(updates,/(^|[^.\w])(confirm|prompt)\s*\(/m,'tidak ada dialog native di updates.js');
 assert.match(updates,/ui\.confirm\(/);
 assert.match(quick,/function uiConfirm\(/);
 assert.match(quick,/function uiPrompt\(/);

 const h=appHarness();for(let i=0;i<12;i++)await settle();
 const ui=h.context.window.YurLapsUI;
 const answer=ui.confirm('Hapus data ini?',{title:'Hapus?',okLabel:'Hapus',danger:true});
 assert.equal(h.nodes.get('modalConfirm').hidden,false);
 assert.equal(h.nodes.get('confirmTitle').textContent,'Hapus?');
 assert.equal(h.nodes.get('confirmMark').textContent,'!');
 assert.equal(h.nodes.get('confirmOk').textContent,'Hapus');
 assert.ok(h.nodes.get('confirmOk').classList.contains('danger'));
 h.nodes.get('confirmCancel').onclick();
 assert.equal(await answer,false);
 assert.equal(h.nodes.get('modalConfirm').hidden,true);

 const prompted=ui.prompt('Berapa menit?', '10', {label:'Durasi',inputType:'number',min:1,max:240,
  validate:value => Number(value)>=1&&Number(value)<=240?'':'Isi 1 sampai 240 menit.'});
 h.nodes.get('confirmInput').value='0';
 h.nodes.get('confirmOk').onclick();
 assert.equal(h.nodes.get('confirmError').hidden,false);
 assert.match(h.nodes.get('confirmError').textContent,/1 sampai 240/);
 assert.equal(h.nodes.get('modalConfirm').hidden,false);
 h.nodes.get('confirmInput').value='15';
 h.nodes.get('confirmOk').onclick();
 assert.equal(await prompted,'15');
 assert.equal(h.nodes.get('modalConfirm').hidden,true);

 const escaped=ui.confirm('Lanjut?');
 h.listeners.keydown[0]({key:'Escape',preventDefault(){}});
 assert.equal(await escaped,false);
});
test('club refresh respects every modal and the shell exposes safe recovery',()=>{
 assert.match(quick,/function modalOpen\(/);
 assert.match(quick,/MODAL_IDS[\s\S]*'modalTrack'[\s\S]*'modalConfirm'/);
 assert.match(quick,/if\(clubRefreshBusy\|\|modalOpen\(\)\)return;/);
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 assert.match(html,/id="menuReload"/);
 assert.match(quick,/\$\('menuReload'\)\.onclick=/);
 assert.match(quick,/window\.location\.reload\(\)/);
 assert.match(quick,/function refocusWindow\(/);
 assert.match(quick,/setTimeout\(refocusWindow, 350\)/);
 assert.match(quick,/visibilitychange/);
 const main=fs.readFileSync(path.join(__dirname,'../desktop/src/main/index.js'),'utf8');
 assert.match(main,/ipcMain\.on\('yurlaps:refocus'/);
 assert.match(main,/input\.shift && k === 'r'/);
 assert.match(main,/win\.webContents\.reload\(\)/);
 const preload=fs.readFileSync(path.join(__dirname,'../desktop/src/preload/index.js'),'utf8');
 assert.match(preload,/refocus: \(\) => ipcRenderer\.send\('yurlaps:refocus'\)/);
});

function i18nHarness(fetchImpl, extraWindow={}){
 const selects=[element('select'),element('select')];
 const requests=[],reloads=[],toasts=[];
 const context={console,Object,Array,String,Number,RegExp,Promise,Error,JSON,URLSearchParams,
  encodeURIComponent,decodeURIComponent,
  document:{querySelectorAll:sel=>sel==='select[data-ui-language]'?selects:[],documentElement:{},title:'YurLaps',body:null},
  window:Object.assign({location:{search:'',reload(){reloads.push(true);}},YurLapsUI:{toast:text=>toasts.push(text)}},extraWindow),
  fetch:fetchImpl||(async(url,options)=>{requests.push([url,options]);return {ok:true,json:async()=>({ok:true})};}),
  module:{exports:{}}};
 context.window.window=context.window;context.window.document=context.document;
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'i18n.js'),'utf8'),context);
 return {context,selects,requests,reloads,toasts,i18n:context.module.exports};
}
test('i18n engine translates exact labels, patterns and leaves data alone',()=>{
 const h=i18nHarness();
 assert.equal(h.i18n.normalizeLanguage('EN-us'),'en');
 assert.equal(h.i18n.normalizeLanguage('fr'),'id');
 h.i18n.setTables('en',{Hapus:'Delete','Simpan sesi':'Save session'},
  [['^([0-9]+) putaran$','{1} laps'],['^Best sesi (.+)$','Session best {1}']]);
 assert.equal(h.i18n.translate('Hapus'),'Delete');
 assert.equal(h.i18n.translate('  Simpan sesi  '),'  Save session  ');
 assert.equal(h.i18n.translate('12 putaran'),'12 laps');
 assert.equal(h.i18n.translate('Best sesi 1:02.334'),'Session best 1:02.334');
 assert.equal(h.i18n.translate('Budi'),'Budi');
 assert.equal(h.i18n.translate('Hapus', 'id'),'Delete');
 h.i18n.setTables('id',{Hapus:'Delete'},[['^([0-9]+) putaran$','{1} laps']]);
 assert.equal(h.i18n.translate('Hapus'),'Hapus');
 assert.equal(h.i18n.language,'id');
});
test('i18n selectors bind everywhere, save once and reload',async()=>{
 const h=i18nHarness();
 h.i18n.setTables('en',{Hapus:'Delete'},[]);
 h.i18n.bindSelector();
 assert.equal(h.selects[0].value,'en');
 assert.equal(h.selects[1].value,'en');
 assert.equal(h.selects[0].__yurlapsLangBound,true);
 h.i18n.bindSelector();
 h.selects[0].value='id';
 h.selects[0].handlers.change();
 await settle();
 assert.equal(h.requests.length,1);
 assert.equal(h.requests[0][0],'/api/settings');
 assert.deepEqual(JSON.parse(h.requests[0][1].body),{ui_language:'id'});
 assert.equal(h.reloads.length,1);
});
test('i18n save failure restores the select and shows a toast',async()=>{
 const h=i18nHarness(async(url,options)=>({ok:false,json:async()=>({ok:false,error:'Gagal menyimpan bahasa'})}));
 h.i18n.bindSelector();
 h.selects[1].value='en';
 h.selects[1].handlers.change();
 await settle();
 assert.equal(h.selects[1].value,'id');
 assert.equal(h.selects[1].disabled,false);
 assert.deepEqual(h.toasts,['Gagal menyimpan bahasa']);
 assert.equal(h.reloads.length,0);
});
test('language controls exist in the shell and load before quickrace.js',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 assert.match(html,/id="uiLanguage"[^>]*data-ui-language/);
 assert.doesNotMatch(html,/id="uiLanguagePage"/, 'satu kontrol bahasa di Pengaturan → Umum');
 assert.match(html,/data-settings-tab="umum"/);
 assert.match(html,/data-settings-panel="umum"[\s\S]*id="uiLanguage"/);
 assert.match(html,/Bahasa antarmuka/);
 assert.match(html,/Bahasa TTS/);
 assert.ok(html.indexOf('/static/i18n.js')>=0);
 assert.ok(html.indexOf('/static/i18n.js')<html.indexOf('/static/quickrace.js'));
});
test('i18n recursive patterns preserve raw names, bound depth and translate dates',()=>{
 const h=i18nHarness();
 const exact={
  'Simpan sesi':'Save session',
  'Tanggal':'Date',
  'Poin':'Points',
  'Kelas':'Class',
  'Final':'Final',
  'Kualifikasi':'Qualifying',
  'Nama Event maksimal 120 karakter':'Event name must be at most 120 characters',
  'Jumlah final maksimal 26':'Maximum number of finals is 26',
  'Total poin':'Total points',
  'Poin ronde terbaik':'Best round points',
  'Jumlah kemenangan':'Wins',
  'Layanan lokal tidak tersedia':'Local service is unavailable',
  'Status Supertonic tidak tersedia':'Supertonic status is unavailable',
  'Supertonic siap dipakai':'Supertonic is ready to use',
  'Belum ada suara Supertonic':'No Supertonic voices yet',
  'Decoder siap dipakai':'Decoder is ready to use',
  'Driver decoder belum terpasang':'Decoder driver is not installed yet',
  'Decoder belum terhubung':'Decoder not connected',
  'Detail teknis decoder':'Decoder technical details',
  'Jadwal sesi':'Session schedule',
  'Belum ada sesi':'No sessions yet',
  'Tidak ada sesi pada filter ini.':'No sessions in this filter.',
  'Lap tersimpan per driver':'Saved laps per driver',
  'Lihat semua lap tersimpan':'View all saved laps',
  'Poin menurun':'Points descending',
  'Poin menaik':'Points ascending',
  'menurun':'descending',
  'menaik':'ascending',
  'Termasuk hasil yang di-drop.':'Including dropped results.'
 };
 const patterns=[
  ['^Kualifikasi ([0-9]+)$','Qualifying {1}'],
  ['^Kelas ([0-9]+)$','Class {1}'],
  ['^Supertonic siap · 1 suara$','Supertonic ready · 1 voice'],
  ['^Supertonic siap · ([0-9]+) suara$','Supertonic ready · {1} voices'],
  ['^Menerima data passing \\(([0-9]+) terbaca\\)$','Receiving passing data ({1} read)'],
  ['^Lap tersimpan · (.+)$','Saved laps · {1}'],
  ['^Gagal: (.+)$','Failed: {?1}'],
  ['^Supertonic gagal dimuat: (.+)$','Supertonic failed to load: {1}'],
  ['^([0-9]+) sesi$','{1} sessions'],
  ['^([0-9]+) tersimpan$','{1} saved'],
  ['^([0-9]+ sesi) · ([0-9]+ tersimpan)$','{?1} · {?2}'],
  ['^([0-9]+) peserta$','{1} entrants'],
  ['^([0-9]+) bumper$','{1} bumpers'],
  ['^(.+) · (Kualifikasi|Final) · ([0-9]+ peserta) · ([0-9]+ bumper) · menunggu final (.+)$','{?1} · {?2} · {?3} · {?4} · waiting for final {5}'],
  ['^([0-9]+) Championship$','{1} Championships'],
  ['^([0-9]+) draft$','{1} drafts'],
  ['^([0-9]+) kelas$','{1} classes'],
  ['^1 kelas terbit$','1 published class'],
  ['^([0-9]+) kelas terbit$','{1} published classes'],
  ['^([0-9]+) Event final tertaut$','{1} linked final Events'],
  ['^([0-9]+ kelas) · ([0-9]+ kelas terbit)$','{?1} · {?2}'],
  ['^([0-9]+ kelas) · ([0-9]+ kelas terbit) · ([0-9]+ Event final tertaut)$','{?1} · {?2} · {?3}'],
  ['^Urutan tampilan: (.+) (menurun|menaik)\\. Posisi resmi tidak berubah\\.$','Display order: {?1} {?2}. Official positions do not change.'],
  ['^(.+) (menurun|menaik)$','{?1} {?2}'],
  ['^Bahan tie-breaker memakai semua ([0-9]+) hasil, termasuk yang di-drop\\.$','Tie-breaker material uses all {1} results, including dropped ones.'],
  ['^Termasuk hasil yang di-drop\\. (.+)$','Including dropped results. {?1}'],
  ['^Tidak ikut ronde = poin ronde terlewat: ([0-9]+(?:\\.[0-9]+)?)$','Missed round = {1} points'],
  ['^(.+) → (.+)$','{?1} → {?2}'],
  ['^([^:]+): (.+)$','{?1}: {?2}'],
  ['^(.+) maksimal ([0-9]+) karakter$','{?1} must be at most {2} characters'],
  ['^(.+) dan ([0-9]+) sesi lain$','{?1} and {2} more sessions'],
  ['^(.+), (.+)$','{?1}, {?2}'],
  ['^(.+) · (.+)$','{?1} · {?2}']
 ];
 h.i18n.setTables('en',exact,patterns);
 const cases={
  'Kelas 2: Nama Event maksimal 120 karakter':'Class 2: Event name must be at most 120 characters',
  'Kelas 2: Jumlah final maksimal 26':'Class 2: Maximum number of finals is 26',
  'Kelas 2: Budi, Sari':'Class 2: Budi, Sari',
  'Budi: Sari':'Budi: Sari',
  'Kualifikasi 1, Kualifikasi 2, Final A dan 3 sesi lain':'Qualifying 1, Qualifying 2, Final A and 3 more sessions',
  'Kualifikasi 1 → Final A → Final B':'Qualifying 1 → Final A → Final B',
  'Total poin → Poin ronde terbaik → Jumlah kemenangan':'Total points → Best round points → Wins',
  'Budi → Sari → Irul':'Budi → Sari → Irul',
  'Tidak ikut ronde = poin ronde terlewat: 4.0':'Missed round = 4.0 points',
  'Tanggal: 17 Agu 2026':'Date: 17 Aug 2026',
  '5 Mei 2026':'5 May 2026',
  '12 Okt 2026':'12 Oct 2026',
  '25 Des 2026':'25 Dec 2026',
  '17 Agustus 2026':'17 Agustus 2026',
  'Supertonic siap · 2 suara':'Supertonic ready · 2 voices',
  'Gagal: Layanan lokal tidak tersedia':'Failed: Local service is unavailable',
  'Gagal: Supertonic gagal dimuat: boom':'Failed: Supertonic failed to load: boom',
  'Menerima data passing (5 terbaca)':'Receiving passing data (5 read)',
  'Lap tersimpan · Budi':'Saved laps · Budi',
  '3 sesi · 1 tersimpan':'3 sessions · 1 saved',
  'Kelas 1 · Final · 6 peserta · 2 bumper · menunggu final B':'Class 1 · Final · 6 entrants · 2 bumpers · waiting for final B',
  'Kualifikasi 1 · Kelas 1 · 8 peserta':'Qualifying 1 · Class 1 · 8 entrants',
  'Urutan tampilan: Poin menurun. Posisi resmi tidak berubah.':'Display order: Points descending. Official positions do not change.',
  'Urutan tampilan: Poin menaik. Posisi resmi tidak berubah.':'Display order: Points ascending. Official positions do not change.',
  '2 Championship':'2 Championships',
  '2 draft':'2 drafts',
  '2 kelas · 1 kelas terbit · 2 Event final tertaut':'2 classes · 1 published class · 2 linked final Events',
  'Termasuk hasil yang di-drop. Bahan tie-breaker memakai semua 4 hasil, termasuk yang di-drop.':'Including dropped results. Tie-breaker material uses all 4 results, including dropped ones.'
 };
 const forbidden=/\b(Gagal|Simpan|Kelas|Poin|ronde|terbaik|kemenangan|Layanan|Hapus|Memutar|Tanggal|Mei|Agu|Okt|Des|sesi|lain|peserta|belum|tidak|wajib|maksimal|karakter|Kualifikasi|bumper|tersimpan)\b/;
 for(const [source,expected] of Object.entries(cases)){
  const translated=h.i18n.translate(source);
  assert.equal(translated,expected,source);
  assert.doesNotMatch(translated,forbidden,source+' must not mix Indonesian app text');
 }
 const shallow='a: '.repeat(5)+'Simpan sesi';
 assert.equal(h.i18n.translate(shallow),'a: '.repeat(5)+'Save session');
 const deep='a: '.repeat(20)+'Simpan sesi';
 assert.equal(h.i18n.translate(deep),deep);
 h.i18n.setTables('id',exact,patterns);
 assert.equal(h.i18n.translate('Kelas 2: Nama Event maksimal 120 karakter'),'Kelas 2: Nama Event maksimal 120 karakter');
 assert.equal(h.i18n.translate('17 Agu 2026'),'17 Agu 2026');
});
test('i18n translates Supertonic and shared sound status and error strings',()=>{
 const h=i18nHarness();
 h.i18n.setTables('en',{
  'Status Supertonic tidak tersedia':'Supertonic status is unavailable',
  'Supertonic belum siap':'Supertonic is not ready yet',
  'Supertonic siap dipakai':'Supertonic is ready to use',
  'Belum ada suara Supertonic':'No Supertonic voices yet',
  'Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan Inggris (en-US)':'TTS language only supports Indonesian (id-ID) and English (en-US)',
  'Suara Supertonic tidak ditemukan':'Supertonic voice not found',
  'Supertonic tidak menghasilkan audio WAV yang valid':'Supertonic did not produce valid WAV audio',
  'Mesin Supertonic belum terpasang':'The Supertonic engine is not installed yet',
  'Model Supertonic belum tersedia':'Supertonic model is not available yet',
  'File suara Supertonic belum tersedia':'Supertonic voice file is not available yet',
  'Supertonic gagal':'Supertonic failed',
  'Supertonic gagal dimuat':'Supertonic failed to load',
  'Supertonic gagal membuat suara':'Supertonic failed to generate speech',
  'Supertonic audio kosong':'Supertonic audio is empty',
  'Indonesia (id-ID)':'Indonesian (id-ID)',
  'English (en-US)':'English (en-US)',
  'Wanita 1':'Female 1',
  'Wanita 5':'Female 5',
  'Pria 1':'Male 1',
  'Pria 5':'Male 5',
  'Teks TTS kosong':'TTS text is empty',
  'Teks TTS terlalu panjang':'TTS text is too long',
  'Tes':'Test',
  'Horn MP3 kustom tersimpan':'Custom horn MP3 saved',
  'Layanan lokal tidak tersedia':'Local service is unavailable',
  'Gagal memutar tes voice':'Failed to play voice test',
  'Tes suara YurLaps':'YurLaps sound test',
  'Waktu latihan habis':'Practice time is up',
  'Nilai pengaturan tidak valid':'Invalid settings value'
 },[
  ['^Supertonic siap · 1 suara · bank siap$','Supertonic ready · 1 voice · bank ready'],
  ['^Supertonic siap · ([0-9]+) suara · bank siap$','Supertonic ready · {1} voices · bank ready'],
  ['^Supertonic siap · 1 suara · bank ([0-9]+)/([0-9]+)$','Supertonic ready · 1 voice · bank {1}/{2}'],
  ['^Supertonic siap · ([0-9]+) suara · bank ([0-9]+)/([0-9]+)$','Supertonic ready · {1} voices · bank {2}/{3}'],
  ['^Supertonic siap · 1 suara · bank belum siap$','Supertonic ready · 1 voice · bank not ready'],
  ['^Supertonic siap · ([0-9]+) suara · bank belum siap$','Supertonic ready · {1} voices · bank not ready'],
  ['^Supertonic siap · 1 suara$','Supertonic ready · 1 voice'],
  ['^Supertonic siap · ([0-9]+) suara$','Supertonic ready · {1} voices'],
  ['^Gagal: (.+)$','Failed: {?1}'],
  ['^Supertonic gagal dimuat: (.+)$','Supertonic failed to load: {1}'],
  ['^Supertonic gagal membuat suara: (.+)$','Supertonic failed to generate speech: {1}'],
  ['^Unggah gagal \\(([0-9]+)\\)$','Upload failed ({1})']
 ]);
 const expected={
  'Status Supertonic tidak tersedia':'Supertonic status is unavailable',
  'Supertonic belum siap':'Supertonic is not ready yet',
  'Supertonic siap dipakai':'Supertonic is ready to use',
  'Belum ada suara Supertonic':'No Supertonic voices yet',
  'Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan Inggris (en-US)':'TTS language only supports Indonesian (id-ID) and English (en-US)',
  'Suara Supertonic tidak ditemukan':'Supertonic voice not found',
  'Supertonic tidak menghasilkan audio WAV yang valid':'Supertonic did not produce valid WAV audio',
  'Mesin Supertonic belum terpasang':'The Supertonic engine is not installed yet',
  'Model Supertonic belum tersedia':'Supertonic model is not available yet',
  'File suara Supertonic belum tersedia':'Supertonic voice file is not available yet',
  'Supertonic gagal':'Supertonic failed',
  'Supertonic gagal dimuat':'Supertonic failed to load',
  'Supertonic gagal membuat suara':'Supertonic failed to generate speech',
  'Supertonic audio kosong':'Supertonic audio is empty',
  'Indonesia (id-ID)':'Indonesian (id-ID)',
  'English (en-US)':'English (en-US)',
  'Wanita 1':'Female 1',
  'Wanita 5':'Female 5',
  'Pria 1':'Male 1',
  'Pria 5':'Male 5',
  'Teks TTS kosong':'TTS text is empty',
  'Teks TTS terlalu panjang':'TTS text is too long',
  'Tes':'Test',
  'Horn MP3 kustom tersimpan':'Custom horn MP3 saved',
  'Layanan lokal tidak tersedia':'Local service is unavailable',
  'Gagal memutar tes voice':'Failed to play voice test',
  'Tes suara YurLaps':'YurLaps sound test',
  'Waktu latihan habis':'Practice time is up',
  'Nilai pengaturan tidak valid':'Invalid settings value',
  'Supertonic siap · 1 suara':'Supertonic ready · 1 voice',
  'Supertonic siap · 2 suara':'Supertonic ready · 2 voices',
  'Supertonic siap · 4 suara · bank siap':'Supertonic ready · 4 voices · bank ready',
  'Supertonic siap · 4 suara · bank belum siap':'Supertonic ready · 4 voices · bank not ready',
  'Supertonic siap · 4 suara · bank 12/54':'Supertonic ready · 4 voices · bank 12/54',
  'Supertonic gagal dimuat: boom':'Supertonic failed to load: boom',
  'Supertonic gagal membuat suara: boom':'Supertonic failed to generate speech: boom',
  'Gagal: Supertonic gagal dimuat: boom':'Failed: Supertonic failed to load: boom',
  'Gagal: Mesin Supertonic belum terpasang':'Failed: The Supertonic engine is not installed yet',
  'Gagal: Layanan lokal tidak tersedia':'Failed: Local service is unavailable',
  'Unggah gagal (500)':'Upload failed (500)'
 };
 for(const [source,translated] of Object.entries(expected)){
  assert.equal(h.i18n.translate(source),translated,source);
  assert.doesNotMatch(translated,/\b(Gagal|Unggah|Layanan|Supertonic siap|Belum ada|Teks TTS|Mesin Supertonic|Model Supertonic|File suara|Nilai pengaturan|tidak valid|harus)\b/,source);
 }
});
test('i18n translates Decoder and Event Sesi drilldown and stage strings',()=>{
 const h=i18nHarness();
 h.i18n.setTables('en',{
  'Decoder siap dipakai':'Decoder is ready to use',
  'Decoder siap menerima data passing.':'Decoder is ready to receive passing data.',
  'Driver decoder belum terpasang. Pasang driver agar YurLaps Decoder dapat dipakai.':'Decoder driver is not installed yet. Install the driver so YurLaps Decoder can be used.',
  'Driver decoder belum terpasang':'Decoder driver is not installed yet',
  'Decoder belum terhubung':'Decoder not connected',
  'Decoder belum terhubung. Hubungkan YurLaps Decoder ke port USB lalu periksa ulang.':'Decoder is not connected yet. Connect YurLaps Decoder to a USB port and check again.',
  'Status decoder belum dapat dipastikan':'Decoder status cannot be determined yet',
  'Periksa sambungan YurLaps Decoder lalu coba lagi.':'Check the YurLaps Decoder connection and try again.',
  'Memeriksa decoder…':'Checking decoder…',
  'Memeriksa sambungan YurLaps Decoder…':'Checking the YurLaps Decoder connection…',
  'Detail teknis decoder':'Decoder technical details',
  'Perangkat decoder':'Decoder device',
  'Waktu passing, nomor decoder, dan status teknis lain ada di Detail teknis decoder.':'Passing times, decoder numbers, and other technical status are in Decoder technical details.',
  'Terdeteksi, belum aktif':'Detected, not active',
  'Aktif otomatis saat tersambung':'Activates automatically when connected',
  'Aktifkan decoder':'Activate decoder',
  'Nonaktifkan':'Deactivate',
  'ID belum terbaca':'ID not read yet',
  'Belum dipilih':'Not selected',
  'Decoder aktif, menunggu passing.':'Decoder active, waiting for a passing.',
  'Decoder belum berjalan. Periksa perangkat dan sambungan USB.':'Decoder is not running yet. Check the device and USB connection.',
  'Jadwal sesi':'Session schedule',
  'Belum ada sesi':'No sessions yet',
  'Belum ada sesi.':'No sessions yet.',
  'Tidak ada sesi pada filter ini.':'No sessions in this filter.',
  'Lap tersimpan per driver':'Saved laps per driver',
  'Lihat semua lap tersimpan':'View all saved laps',
  'Semua lap yang tersimpan untuk driver ini.':'All laps saved for this driver.',
  'Belum ada lap tersimpan untuk driver ini.':'No saved laps for this driver yet.',
  'Lap tersimpan tersedia setelah sesi disimpan':'Saved laps are available after the session is saved',
  'Hanya baca. Gunakan Koreksi lap di tab Timing untuk mengubah hasil tersimpan.':'Read-only. Use Lap corrections on the Timing tab to change saved results.',
  'Kualifikasi':'Qualifying',
  'Belum siap':'Not ready',
  'Siap':'Ready',
  'Aktif':'Active',
  'Tersimpan':'Saved',
  'Terkunci':'Locked',
  'Publik':'Public',
  'Dibatalkan':'Cancelled',
  'Terdaftar':'Registered',
  'Disetujui':'Approved',
  'Hadir':'Check in',
  'Mundur':'Withdrawn',
  'Ditolak':'Rejected',
  'Arsip · koreksi ditutup':'Archived · corrections closed',
  'Event final · koreksi ditutup':'Event final · corrections closed',
  'Bisa dikoreksi sampai sesi berikutnya dimulai':'Can be corrected until the next session starts',
  'Terkunci · sesi berikutnya sudah dimulai':'Locked · the next session has started',
  'Terkunci · Event sudah final':'Locked · the Event is final',
  'Koreksi lap tersedia sebelum disimpan':'Lap correction is available before saving',
  'Siap dijalankan':'Ready to run',
  'Belum ada hasil':'No result yet',
  'Ya':'Yes',
  'Tidak':'No',
  'Sudah':'Reviewed',
  'Belum':'Not yet',
  'Ditinjau':'Reviewed',
  'Sumber':'Source',
  'Waktu':'Time',
  'Diabaikan':'Ignored'
 },[
  ['^Menerima data passing \\(([0-9]+) terbaca\\)$','Receiving passing data ({1} read)'],
  ['^Lap tersimpan · (.+)$','Saved laps · {1}'],
  ['^([0-9]+) sesi$','{1} sessions'],
  ['^([0-9]+) tersimpan$','{1} saved'],
  ['^([0-9]+ sesi) · ([0-9]+ tersimpan)$','{?1} · {?2}'],
  ['^([0-9]+) peserta$','{1} entrants'],
  ['^([0-9]+) bumper$','{1} bumpers'],
  ['^([0-9]+) lap$','{1} laps'],
  ['^([0-9]+) lap dihitung$','{1} laps counted'],
  ['^([0-9]+) lap nyata$','{1} real lap'],
  ['^([0-9]+) estimasi$','{1} estimated'],
  ['^Kualifikasi ([0-9]+)$','Qualifying {1}'],
  ['^Kelas ([0-9]+)$','Class {1}'],
  ['^(Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+) · Kelas (.+) · ([0-9]+ peserta)$','{?1} · Class {2} · {?3}'],
  ['^(.+) · (Kualifikasi|Final) · ([0-9]+ peserta) · ([0-9]+ bumper) · menunggu final (.+)$','{?1} · {?2} · {?3} · {?4} · waiting for final {5}'],
  ['^(.+) · (Kualifikasi|Final) · ([0-9]+ peserta) · menunggu final (.+)$','{?1} · {?2} · {?3} · waiting for final {4}'],
  ['^(.+) · (Kualifikasi|Final) · ([0-9]+ peserta) · ([0-9]+ bumper)$','{?1} · {?2} · {?3} · {?4}'],
  ['^(.+) · (Kualifikasi|Final) · ([0-9]+ peserta)$','{?1} · {?2} · {?3}'],
  ['^(.+) · (.+)$','{?1} · {?2}']
 ]);
 const expected={
  'Decoder siap dipakai':'Decoder is ready to use',
  'Decoder siap menerima data passing.':'Decoder is ready to receive passing data.',
  'Driver decoder belum terpasang':'Decoder driver is not installed yet',
  'Driver decoder belum terpasang. Pasang driver agar YurLaps Decoder dapat dipakai.':'Decoder driver is not installed yet. Install the driver so YurLaps Decoder can be used.',
  'Decoder belum terhubung':'Decoder not connected',
  'Decoder belum terhubung. Hubungkan YurLaps Decoder ke port USB lalu periksa ulang.':'Decoder is not connected yet. Connect YurLaps Decoder to a USB port and check again.',
  'Status decoder belum dapat dipastikan':'Decoder status cannot be determined yet',
  'Periksa sambungan YurLaps Decoder lalu coba lagi.':'Check the YurLaps Decoder connection and try again.',
  'Memeriksa decoder…':'Checking decoder…',
  'Memeriksa sambungan YurLaps Decoder…':'Checking the YurLaps Decoder connection…',
  'Detail teknis decoder':'Decoder technical details',
  'Perangkat decoder':'Decoder device',
  'Waktu passing, nomor decoder, dan status teknis lain ada di Detail teknis decoder.':'Passing times, decoder numbers, and other technical status are in Decoder technical details.',
  'Terdeteksi, belum aktif':'Detected, not active',
  'Aktif otomatis saat tersambung':'Activates automatically when connected',
  'Aktifkan decoder':'Activate decoder',
  'Nonaktifkan':'Deactivate',
  'ID belum terbaca':'ID not read yet',
  'Belum dipilih':'Not selected',
  'Menerima data passing (5 terbaca)':'Receiving passing data (5 read)',
  'Menerima data passing (0 terbaca)':'Receiving passing data (0 read)',
  'Decoder aktif, menunggu passing.':'Decoder active, waiting for a passing.',
  'Decoder belum berjalan. Periksa perangkat dan sambungan USB.':'Decoder is not running yet. Check the device and USB connection.',
  'Jadwal sesi':'Session schedule',
  'Belum ada sesi':'No sessions yet',
  'Belum ada sesi.':'No sessions yet.',
  'Tidak ada sesi pada filter ini.':'No sessions in this filter.',
  '3 sesi · 1 tersimpan':'3 sessions · 1 saved',
  'Kelas 1 · Kualifikasi · 8 peserta':'Class 1 · Qualifying · 8 entrants',
  'Kelas 1 · Final · 6 peserta · 2 bumper':'Class 1 · Final · 6 entrants · 2 bumpers',
  'Kelas 1 · Final · 6 peserta · menunggu final B':'Class 1 · Final · 6 entrants · waiting for final B',
  'Kelas 1 · Kualifikasi · 8 peserta · 2 bumper · menunggu final B':'Class 1 · Qualifying · 8 entrants · 2 bumpers · waiting for final B',
  'Kualifikasi 1 · Kelas 1 · 8 peserta':'Qualifying 1 · Class 1 · 8 entrants',
  'Final A · Kelas 1 · 6 peserta':'Final A · Class 1 · 6 entrants',
  'Lap tersimpan per driver':'Saved laps per driver',
  'Lihat semua lap tersimpan':'View all saved laps',
  'Semua lap yang tersimpan untuk driver ini.':'All laps saved for this driver.',
  'Lap tersimpan · Budi':'Saved laps · Budi',
  'Belum ada lap tersimpan untuk driver ini.':'No saved laps for this driver yet.',
  'Lap tersimpan tersedia setelah sesi disimpan':'Saved laps are available after the session is saved',
  'Hanya baca. Gunakan Koreksi lap di tab Timing untuk mengubah hasil tersimpan.':'Read-only. Use Lap corrections on the Timing tab to change saved results.',
  'Driver A · TP 11 · 2 lap · 2 lap dihitung · 1 lap nyata · 1 estimasi · Best 1:23.456':'Driver A · TP 11 · 2 laps · 2 laps counted · 1 real lap · 1 estimated · Best 1:23.456',
  '2 lap':'2 laps',
  '2 lap dihitung':'2 laps counted',
  '1 lap nyata':'1 real lap',
  '1 estimasi':'1 estimated',
  'Belum siap':'Not ready',
  'Siap':'Ready',
  'Aktif':'Active',
  'Tersimpan':'Saved',
  'Terkunci':'Locked',
  'Publik':'Public',
  'Dibatalkan':'Cancelled',
  'Terdaftar':'Registered',
  'Disetujui':'Approved',
  'Hadir':'Check in',
  'Mundur':'Withdrawn',
  'Ditolak':'Rejected',
  'Arsip · koreksi ditutup':'Archived · corrections closed',
  'Event final · koreksi ditutup':'Event final · corrections closed',
  'Bisa dikoreksi sampai sesi berikutnya dimulai':'Can be corrected until the next session starts',
  'Terkunci · sesi berikutnya sudah dimulai':'Locked · the next session has started',
  'Terkunci · Event sudah final':'Locked · the Event is final',
  'Koreksi lap tersedia sebelum disimpan':'Lap correction is available before saving',
  'Siap dijalankan':'Ready to run',
  'Belum ada hasil':'No result yet',
  'Ya':'Yes',
  'Tidak':'No',
  'Sudah':'Reviewed',
  'Belum':'Not yet',
  'Ditinjau':'Reviewed',
  'Sumber':'Source',
  'Waktu':'Time',
  'Diabaikan':'Ignored'
 };
 for(const [source,translated] of Object.entries(expected)){
  assert.equal(h.i18n.translate(source),translated,source);
  assert.doesNotMatch(translated,/\b(Gagal|Kelas|Kualifikasi|peserta|bumper|tersimpan|Jadwal|sesi|koreksi|ditutup|Terkunci|Disetujui|Terdaftar|Mundur|Ditolak|Hadir|Memeriksa|Menerima|Diabaikan|Sumber|Waktu|Belum|Tidak|Atur|Perangkat|Aktifkan|Nonaktifkan)\b/,source);
 }
});
test('i18n translates Championship sort, chips and tie-break strings',()=>{
 const h=i18nHarness();
 h.i18n.setTables('en',{
  'Poin':'Points',
  'menurun':'descending',
  'menaik':'ascending',
  'Poin menurun':'Points descending',
  'Poin menaik':'Points ascending',
  'Urutan resmi':'Official order',
  'Poin ronde':'Round points',
  'Klasemen Poin':'Points Standings',
  'Klasifikasi 1 Hasil Terbaik':'1 Best Result Classification',
  'Panggilan':'Call',
  'Peta':'Heatmap',
  'Klasifikasi':'Classification',
  'Fase':'Phase',
  'Rata3':'Avg3',
  'Rata5':'Avg5',
  'Termasuk hasil yang di-drop.':'Including dropped results.',
  'rata-rata 3 lap terbaik':'average of the best 3 laps',
  'rata-rata 5 lap terbaik':'average of the best 5 laps',
  'poin kecil menang':'lower points win',
  'Tabel poin harus berurutan naik (poin kecil menang) atau turun (poin besar menang)':'The points table must increase (lower points win) or decrease (higher points win)',
  'Tabel poin harus daftar angka':'The points table must be a list of numbers'
 },[
  ['^([0-9]+) Championship$','{1} Championships'],
  ['^([0-9]+) terbit$','{1} published'],
  ['^([0-9]+) draft$','{1} drafts'],
  ['^([0-9]+) Event final$','{1} final Events'],
  ['^([0-9]+) Event tertaut$','{1} linked Events'],
  ['^([0-9]+) kelas di website$','{1} classes on the website'],
  ['^([0-9]+) kelas$','{1} classes'],
  ['^1 kelas terbit$','1 published class'],
  ['^([0-9]+) kelas terbit$','{1} published classes'],
  ['^1 Event final tertaut$','1 linked final Event'],
  ['^([0-9]+) Event final tertaut$','{1} linked final Events'],
  ['^1 kelas · 1 kelas terbit · 1 Event final tertaut$','1 class · 1 published class · 1 linked final Event'],
  ['^1 dari 1 kelas terbit$','1 of 1 class published'],
  ['^([0-9]+) dari ([0-9]+) kelas terbit$','{1} of {2} classes published'],
  ['^([0-9]+ kelas) · ([0-9]+ kelas terbit)$','{?1} · {?2}'],
  ['^([0-9]+ kelas) · ([0-9]+ kelas terbit) · ([0-9]+ Event final tertaut)$','{?1} · {?2} · {?3}'],
  ['^(.+) · Perubahan belum disimpan$','{?1} · Unsaved changes'],
  ['^Tabel kustom · ([0-9]+ posisi)$','Custom table · {?1}'],
  ['^([0-9]+) posisi$','{1} positions'],
  ['^Tabel kustom \\((poin kecil menang|poin besar menang)\\): (.+)$','Custom table ({?1}): {2}'],
  ['^Urutan tampilan: (.+) (menurun|menaik)\\. Posisi resmi tidak berubah\\.$','Display order: {?1} {?2}. Official positions do not change.'],
  ['^(.+) (menurun|menaik)$','{?1} {?2}'],
  ['^Urutan ronde memakai 3 lap berurutan tercepat\\.$','Round order uses the 3 fastest consecutive laps.'],
  ['^Urutan ronde memakai 5 lap berurutan tercepat\\.$','Round order uses the 5 fastest consecutive laps.'],
  ['^Urutan ronde memakai (.+)\\.$','Round order uses {?1}.'],
  ['^Bahan tie-breaker memakai semua 1 hasil, termasuk yang di-drop\\.$','Tie-breaker material uses the 1 result, including dropped results.'],
  ['^Bahan tie-breaker memakai semua ([0-9]+) hasil, termasuk yang di-drop\\.$','Tie-breaker material uses all {1} results, including dropped ones.'],
  ['^Hanya 1 hasil terhitung yang dipakai; hasil yang di-drop tidak ikut\\.$','Only 1 counted result is used; dropped results are not included.'],
  ['^Hanya ([0-9]+) hasil terhitung yang dipakai; hasil yang di-drop tidak ikut\\.$','Only the {1} counted results are used; dropped results are not included.'],
  ['^Bahan tie-breaker memakai 1 hasil\\.$','Tie-breaker material uses 1 result.'],
  ['^Bahan tie-breaker memakai ([0-9]+) hasil\\.$','Tie-breaker material uses {1} results.'],
  ['^Termasuk hasil yang di-drop\\. (.+)$','Including dropped results. {?1}'],
  ['^Pemimpin = (.+) · ([0-9]+(?:\\.[0-9]+)?) poin\\.$','Leader = {1} · {2} points.'],
  ['^Pemimpin = (.+) · (.+)\\.$','Leader = {1} · {?2}.'],
  ['^= (.+) · ([0-9]+(?:\\.[0-9]+)?) poin\\.$','= {1} · {2} points.'],
  ['^= (.+) · (.+)\\.$','= {1} · {?2}.'],
  ['^Poin posisi ([0-9]+) harus angka$','Position {1} points must be a number'],
  ['^Poin posisi ([0-9]+) tidak boleh negatif$','Position {1} points must not be negative'],
  ['^Poin posisi ([0-9]+)$','Position {1} points'],
  ['^(.+) di luar batas yang diizinkan$','{?1} is outside the allowed range'],
  ['^Posisi setelah P([0-9]+) memakai poin terakhir \\(([^)]+)\\)\\. (.+)\\.$','Positions after P{1} use the last score ({2}). {?3}.'],
  ['^Tabel maksimal ([0-9]+) posisi$','The table is capped at {1} positions']
 ]);
 const expected={
  'Urutan tampilan: Poin menurun. Posisi resmi tidak berubah.':'Display order: Points descending. Official positions do not change.',
  'Urutan tampilan: Poin menaik. Posisi resmi tidak berubah.':'Display order: Points ascending. Official positions do not change.',
  'Poin menurun':'Points descending',
  'Poin menaik':'Points ascending',
  'Urutan resmi':'Official order',
  'Poin ronde':'Round points',
  'Klasemen Poin':'Points Standings',
  'Klasifikasi 1 Hasil Terbaik':'1 Best Result Classification',
  'Panggilan':'Call',
  'Peta':'Heatmap',
  'Klasifikasi':'Classification',
  'Fase':'Phase',
  '2 Championship':'2 Championships',
  '0 Championship':'0 Championships',
  '2 terbit':'2 published',
  '2 draft':'2 drafts',
  '2 Event final':'2 final Events',
  '2 Event tertaut':'2 linked Events',
  '2 kelas di website':'2 classes on the website',
  '1 kelas · 1 kelas terbit · 1 Event final tertaut':'1 class · 1 published class · 1 linked final Event',
  '2 kelas · 1 kelas terbit · 2 Event final tertaut':'2 classes · 1 published class · 2 linked final Events',
  '2 kelas · 2 kelas terbit':'2 classes · 2 published classes',
  '1 dari 2 kelas terbit':'1 of 2 classes published',
  'Series · Perubahan belum disimpan':'Series · Unsaved changes',
  'Tabel kustom · 10 posisi':'Custom table · 10 positions',
  'Tabel kustom (poin kecil menang): 10, 8, 6':'Custom table (lower points win): 10, 8, 6',
  'Rata3':'Avg3',
  'Rata5':'Avg5',
  'Urutan ronde memakai rata-rata 3 lap terbaik.':'Round order uses average of the best 3 laps.',
  'Urutan ronde memakai rata-rata 5 lap terbaik.':'Round order uses average of the best 5 laps.',
  'Urutan ronde memakai 3 lap berurutan tercepat.':'Round order uses the 3 fastest consecutive laps.',
  'Urutan ronde memakai 5 lap berurutan tercepat.':'Round order uses the 5 fastest consecutive laps.',
  'Termasuk hasil yang di-drop.':'Including dropped results.',
  'Bahan tie-breaker memakai semua 1 hasil, termasuk yang di-drop.':'Tie-breaker material uses the 1 result, including dropped results.',
  'Bahan tie-breaker memakai semua 4 hasil, termasuk yang di-drop.':'Tie-breaker material uses all 4 results, including dropped ones.',
  'Bahan tie-breaker memakai 1 hasil.':'Tie-breaker material uses 1 result.',
  'Termasuk hasil yang di-drop. Bahan tie-breaker memakai semua 4 hasil, termasuk yang di-drop.':'Including dropped results. Tie-breaker material uses all 4 results, including dropped ones.',
  'Hanya 1 hasil terhitung yang dipakai; hasil yang di-drop tidak ikut.':'Only 1 counted result is used; dropped results are not included.',
  'Hanya 3 hasil terhitung yang dipakai; hasil yang di-drop tidak ikut.':'Only the 3 counted results are used; dropped results are not included.',
  'Pemimpin = Budi · 25 poin.':'Leader = Budi · 25 points.',
  'Pemimpin = Budi · 01:23.456.':'Leader = Budi · 01:23.456.',
  '= Budi · 25 poin.':'= Budi · 25 points.',
  'Poin posisi 10 di luar batas yang diizinkan':'Position 10 points is outside the allowed range',
  'Poin posisi 10 harus angka':'Position 10 points must be a number',
  'Poin posisi 2 tidak boleh negatif':'Position 2 points must not be negative',
  'Tabel poin harus berurutan naik (poin kecil menang) atau turun (poin besar menang)':'The points table must increase (lower points win) or decrease (higher points win)',
  'Tabel poin harus daftar angka':'The points table must be a list of numbers',
  'Posisi setelah P10 memakai poin terakhir (1.0). Tabel maksimal 100 posisi.':'Positions after P10 use the last score (1.0). The table is capped at 100 positions.'
 };
 for(const [source,translated] of Object.entries(expected)){
  assert.equal(h.i18n.translate(source),translated,source);
  assert.doesNotMatch(translated,/\b(Championship|terbit|tertaut|kelas|posisi|tie-breaker memakai|dihitung|Poin posisi|Tabel poin|Pemimpin|menurun|menaik|Perubahan|Panggilan|Klasemen)\b/,source);
 }
});

function authHarness({hash='',search='',pathname='/',fetchImpl}={}){
 const requests=[],replaced=[];
 const location={pathname,hash,search};
 const window={location,history:{replaceState(_state,_title,url){
  replaced.push(url);
  const next=new URL(url,'http://127.0.0.1');
  location.pathname=next.pathname;location.search=next.search;location.hash=next.hash;
 }},fetch:fetchImpl};
 window.window=window;
 const context={console,URLSearchParams,Promise,JSON,Object,String,encodeURIComponent,window};
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'auth.js'),'utf8'),context);
 return {window,auth:window.YurLapsAuth,requests,replaced,location};
}
test('auth exchanges the fragment token for a session cookie and strips it from the URL',async()=>{
 const requests=[];
 const h=authHarness({hash:'#t=abc%2F123',search:'?x=1&t=legacy&y=2',
  fetchImpl:async(url,init)=>{requests.push([url,init]);return {ok:true};}});
 assert.equal(h.auth.tokenPresent,true);
 assert.deepEqual(h.replaced,['/?x=1&y=2']);
 assert.equal(h.location.hash,'');
 assert.equal(h.location.search,'?x=1&y=2');
 assert.equal(await h.auth.ready,true);
 assert.equal(h.auth.exchanged,true);
 assert.equal(requests.length,1);
 assert.equal(requests[0][0],'/api/session');
 assert.equal(requests[0][1].method,'POST');
 assert.equal(requests[0][1].credentials,'same-origin');
 assert.equal(requests[0][1].headers['Content-Type'],'application/json');
 assert.deepEqual(JSON.parse(requests[0][1].body),{token:'abc/123'});
});
test('auth accepts a legacy query token when no fragment token is present',async()=>{
 const requests=[];
 const h=authHarness({hash:'#section',search:'?t=old+token',
  fetchImpl:async(url,init)=>{requests.push([url,init]);return {ok:true};}});
 assert.deepEqual(h.replaced,['/#section']);
 assert.equal(await h.auth.ready,true);
 assert.deepEqual(JSON.parse(requests[0][1].body),{token:'old token'});
});
test('auth failure still resolves ready without claiming a session cookie',async()=>{
 const h=authHarness({hash:'#t=bad',fetchImpl:async()=>{throw new Error('offline');}});
 assert.equal(await h.auth.ready,true);
 assert.equal(h.auth.exchanged,false);
 assert.deepEqual(h.replaced,['/']);
 const denied=authHarness({hash:'#t=bad',fetchImpl:async()=>({ok:false,status:403})});
 assert.equal(await denied.auth.ready,true);
 assert.equal(denied.auth.exchanged,false);
});
test('auth without a token leaves the URL alone and makes no API call',async()=>{
 let calls=0;
 const h=authHarness({hash:'#results',search:'?view=events',
  fetchImpl:async()=>{calls++;return {ok:true};}});
 assert.equal(h.auth.tokenPresent,false);
 assert.equal(await h.auth.ready,true);
 assert.equal(h.auth.exchanged,false);
 assert.equal(calls,0);
 assert.deepEqual(h.replaced,[]);
 const empty=authHarness({search:'?t=',fetchImpl:async()=>{calls++;return {ok:true};}});
 assert.equal(empty.auth.tokenPresent,false);
 assert.equal(await empty.auth.ready,true);
 assert.equal(calls,0);
 assert.deepEqual(empty.replaced,['/']);
});
test('i18n waits for browser auth before reading or saving settings',async()=>{
 let release;const gate=new Promise(resolve=>{release=resolve;});
 const h=i18nHarness(undefined,{YurLapsAuth:{ready:gate}});
 const booting=h.i18n.boot();
 await settle();
 assert.equal(h.requests.length,0);
 release();
 await booting;
 assert.equal(h.requests.length,1);
 assert.equal(h.requests[0][0],'/api/i18n');

 let releaseSave;const saveGate=new Promise(resolve=>{releaseSave=resolve;});
 const saver=i18nHarness(undefined,{YurLapsAuth:{ready:saveGate}});
 const saving=saver.i18n.setLanguage('en');
 await settle();
 assert.equal(saver.requests.length,0);
 releaseSave();
 await saving;
 assert.equal(saver.requests.length,1);
 assert.equal(saver.requests[0][0],'/api/settings');
 assert.equal(saver.reloads.length,1);
});
test('sounds waits for browser auth before loading settings and opening SSE',async()=>{
 let release;const gate=new Promise(resolve=>{release=resolve;});
 const h=harness({}, {auth:{ready:gate}});
 await settle();
 assert.equal(h.sources.length,0);
 assert.equal(h.requests.length,0);
 release();
 await settle();
 assert.equal(h.sources.length,1);
 assert.ok(h.requests.some(r=>r[0]==='/api/sound/settings'));
 assert.ok(!h.requests.some(r=>String(r[0]).includes('t=')));
});
test('quickrace waits for browser auth before bootstrapping API calls',async()=>{
 let release;const gate=new Promise(resolve=>{release=resolve;});
 const h=appHarness({}, {auth:{ready:gate}});
 await settle();
 assert.equal(h.calls.length,0);
 release();
 for(let i=0;i<12;i++)await settle();
 assert.ok(h.calls.includes('/api/club/bootstrap'));
});
test('browser auth script loads before UI consumers and tokens stay out of query strings',()=>{
 const html=fs.readFileSync(path.join(root,'quickrace.html'),'utf8');
 const authAt=html.indexOf('/static/auth.js');
 assert.ok(authAt>=0);
 assert.ok(authAt<html.indexOf('/static/i18n.js'));
 assert.ok(html.indexOf('/static/i18n.js')<html.indexOf('/static/quickrace.js'));
 const auth=fs.readFileSync(path.join(root,'auth.js'),'utf8');
 assert.match(auth,/\/api\/session/);
 assert.match(auth,/credentials: 'same-origin'/);
 assert.match(auth,/history\.replaceState/);
 for(const name of ['i18n.js','quickrace.js','sounds.js']){
  const source=fs.readFileSync(path.join(root,name),'utf8');
  assert.match(source,/YurLapsAuth/);
  assert.doesNotMatch(source,/location\.search\)\.get\('t'\)/);
  assert.doesNotMatch(source,/\?t=/);
 }
 assert.doesNotMatch(fs.readFileSync(path.join(root,'quickrace.js'),'utf8'),/ACCESS_QUERY/);
 assert.doesNotMatch(fs.readFileSync(path.join(root,'sounds.js'),'utf8'),/ACCESS_TOKEN/);
});
test('Electron passes the token in the fragment and header and blocks foreign navigation',()=>{
 const main=fs.readFileSync(path.join(__dirname,'../desktop/src/main/index.js'),'utf8');
 const smoke=fs.readFileSync(path.join(__dirname,'../desktop/test/smoke.js'),'utf8');
 assert.match(main,/engineToken/);
 assert.match(main,/#t=' \+ encodeURIComponent\(engineToken\)/);
 assert.match(main,/headers\['X-YurLaps-Token'\] = engineToken/);
 assert.match(main,/will-navigate/);
 assert.match(main,/will-redirect/);
 assert.match(main,/will-attach-webview/);
 assert.match(main,/setWindowOpenHandler/);
 assert.match(main,/isSafeExternalUrl/);
 assert.doesNotMatch(main,/win\.loadURL\(engineUrl\)/);
 assert.match(smoke,/access_token: smokeToken/);
 assert.match(smoke,/#t=/);
 assert.match(smoke,/YurLapsAuth\.ready/);
});

const nextTurn=()=>new Promise(resolve=>setImmediate(resolve));
const ID_COUNTDOWN_WORDS=['lima','empat','tiga','dua','satu','enam','tujuh','delapan','sembilan','sepuluh',
 'sebelas','dua belas','tiga belas','empat belas','lima belas'];
const EN_COUNTDOWN_WORDS=['five','four','three','two','one','six','seven','eight','nine','ten',
 'eleven','twelve','thirteen','fourteen','fifteen'];
const ID_COUNTDOWN_BY_VALUE={1:'satu',2:'dua',3:'tiga',4:'empat',5:'lima',6:'enam',7:'tujuh',8:'delapan',9:'sembilan',10:'sepuluh',11:'sebelas',12:'dua belas',13:'tiga belas',14:'empat belas',15:'lima belas'};
const EN_COUNTDOWN_BY_VALUE={1:'one',2:'two',3:'three',4:'four',5:'five',6:'six',7:'seven',8:'eight',9:'nine',10:'ten',11:'eleven',12:'twelve',13:'thirteen',14:'fourteen',15:'fifteen'};
function partsLabel(body){
 const parts=Array.isArray(body&&body.parts)?body.parts:[];
 const words=body&&body.language==='en-US'?EN_COUNTDOWN_BY_VALUE:ID_COUNTDOWN_BY_VALUE;
 return parts.map(part=>{
  if(!part)return '';
  const kind=String(part.kind||part.type||'');
  if(kind==='text'||kind==='name')return String(part.text||'');
  if(kind==='countdown')return words[Number(part.value)]||String(part.value);
  if(kind==='phrase')return String(part.key||'');
  if(kind==='number'||kind==='time'||kind==='remaining')return String(part.value);
  return '';
 }).join(' ');
}
function audioHarness(options={}){
 let now=1000000,seq=0,timerId=0,urlSeq=0;
 const timers=new Map(),intervals=new Map(),nodes=new Map(),spoken=[],tones=[],oscillators=[];
 const sources=[],audioCreated=[],revoked=[],fetchCalls=[],apiCalls=[],decodeCalls=[],bufferSources=[],audioContexts=[];
 const blobText=new WeakMap(),urlBlobs=new Map();
 const get=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};
 const makeBlob=text=>{
  const value=String(text);
  return {size:1000,type:'audio/wav',__text:value,
   arrayBuffer:async()=>{const buffer=new ArrayBuffer(8);blobText.set(buffer,value);return buffer;}};
 };
 class AC{
  constructor(){
   this.state='running';this.destination={};
   this.currentTime=options.audioTime!==undefined?options.audioTime:12.5;
   audioContexts.push(this);
  }
  createOscillator(){
   const osc={type:'sine',frequency:{value:0,setValueAtTime(v){this.value=v;},setValueAtTime(v){this.value=v;}},
    connect(){},disconnect(){},start(when){this.startAt=when;tones.push(osc);},stop(when){this.stopAt=when;}};
   return osc;
  }
  createGain(){return {gain:{value:1,setValueAtTime(v){this.value=v;},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}
  createBufferSource(){
   const source={buffer:null,connected:false,disconnected:false,stopped:false,startAt:null,onended:null,playbackRate:{value:1},
    connect(){source.connected=true;},disconnect(){source.disconnected=true;},
    start(when){source.startAt=when;bufferSources.push(source);},stop(){source.stopped=true;}};
   return source;
  }
 }
 if(!options.noDecode){
  AC.prototype.decodeAudioData=function(buffer,ok,fail){
   decodeCalls.push(buffer);
   const text=blobText.get(buffer)||'';
   if(options.decodeFails){const error=new Error('decode');if(typeof fail==='function'){fail(error);return;}return Promise.reject(error);}
   const decoded={__text:text,duration:0.6};
   if(typeof ok==='function'){ok(decoded);return;}
   return Promise.resolve(decoded);
  };
 }
 const synth={speaking:false,pending:false,paused:false,cancelCalls:0,resumeCalls:0,
  voices:options.browserVoices||[{name:'Indo ID',lang:'id-ID'},{name:'English US',lang:'en-US'}],getVoices(){return synth.voices;},
  speak(u){spoken.push(u);synth.speaking=true;if(options.onSpeak)options.onSpeak(u);},
  cancel(){synth.cancelCalls++;synth.speaking=false;synth.pending=false;},
  resume(){synth.resumeCalls++;synth.paused=false;}};
 class FakeAudio{
  constructor(src){this.src=src===undefined?'':String(src);this.volume=1;this.played=0;this.paused=false;
   this.playbackRate=1;this.preservesPitch=false;this.webkitPreservesPitch=false;
   this.currentTime=0;this.onended=null;this.onerror=null;audioCreated.push(this);}
  play(){this.played++;return options.playReject?Promise.reject(new Error('play')):Promise.resolve();}
  pause(){this.paused=true;}
 }
 const URLStub={
  createObjectURL(blob){const url='blob:audio-'+(++urlSeq);urlBlobs.set(url,blob);return url;},
  revokeObjectURL(url){revoked.push(url);}
 };
 class ES{constructor(url){this.url=url;sources.push(this);}}
 const settings=Object.assign({sound_passing:true,sound_ignore:true,sound_countdown:true,announce_driver:false,announce_practice_lap:true,
  announce_position_mode:'off',announce_lap:false,announce_best_lap_mode:'off',announce_best_lap_every:3,
  announce_last_lap:false,announce_finish:true,announce_time_up:true,announce_remaining_scope:'off',
  tts_rate:1,tts_voice:'M1',tts_language:'id-ID',beep_volume:.6,beep_duration_ms:80,
  horn_enabled:true,horn_file:'builtin'},options.settings||{});
 const voices=options.voicesList||supertonicVoices();
 const status=options.status||{language:'id-ID',runtime:{available:true,detail:'Supertonic siap dipakai'},
  voices,default_voice:'M1',selected:voices.some(v=>v.id===settings.tts_voice)?settings.tts_voice:'M1',
  bank_version:TEST_BANK_VERSION,bank_ready:true,
  bank:{ready:true,version:TEST_BANK_VERSION,total:54,present:54,language:'id-ID',voice:'M1'}};
 let currentRace=options.race||{race:{session_id:'audio-warmup',status:'idle',cfg:{start_mode:'grid',cd:5},events:[]},active_event:null};
 let raceQueue=Array.isArray(options.raceQueue)?options.raceQueue.slice():null;
 const realFetch=(url,init)=>{
  const body=init&&init.body?JSON.parse(init.body):{};
  const record={url:String(url),body,at:now};
  fetchCalls.push(record);
  let out;
  try{out=options.fetchImpl?options.fetchImpl(url,init,body,record):makeBlob(partsLabel(body));}
  catch(error){out=Promise.reject(error);}
  return Promise.resolve(out).then(value=>{
   if(value&&typeof value.blob==='function'&&value.ok!==undefined)return value;
   const blob=value||makeBlob(partsLabel(body));
   return {ok:true,status:200,blob:async()=>blob};
  });
 };
 const api=async(url,body)=>{
  apiCalls.push([url,body]);
  if(url==='/api/sound/settings')return {settings};
  if(url==='/api/tts/status'){
   if(options.statusError)throw new Error('status offline');
   return status;
  }
  if(url==='/api/settings'){
   if(options.saveError)throw new Error(options.saveError);
   return {ok:true};
  }
  if(url==='/api/race/state'){
   if(raceQueue&&raceQueue.length)return raceQueue.shift();
   return typeof currentRace==='function'?currentRace():currentRace;
  }
  return {ok:true};
 };
 const Utterance=class{constructor(text){this.text=text;}};
 const context={console,URLSearchParams,Map,Set,WeakMap,Promise,Number,Math,Error,String,Array,Object,
  SpeechSynthesisUtterance:Utterance,EventSource:ES,
  document:{getElementById:get,createElement:element,addEventListener(){},querySelectorAll(){return [];}},
  Date:{now:()=>now},
  setTimeout(fn,delay){const id=++timerId;timers.set(id,{id,at:now+Math.max(0,Number(delay)||0),seq:seq++,fn});return id;},
  clearTimeout(id){timers.delete(id);},
  setInterval(fn,ms){const id=++timerId,every=Math.max(1,Number(ms)||1);
   intervals.set(id,{id,every,next:now+every,seq:seq++,fn});return id;},
  clearInterval(id){intervals.delete(id);}};
 const windowObj={location:{search:''},AudioContext:AC,SpeechSynthesisUtterance:Utterance,
  speechSynthesis:synth,Audio:FakeAudio,URL:URLStub,YurLapsUI:{api}};
 if(options.fetch!==false)windowObj.fetch=realFetch;
 if(options.auth)windowObj.YurLapsAuth=options.auth;
 context.window=windowObj;
 context.speechSynthesis=synth;
 vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'sounds.js'),'utf8'),context);
 const advance=ms=>{
  const target=now+Math.max(0,Number(ms)||0);
  let guard=0;
  while(true){
   let due=null;
   for(const t of timers.values())if(t.at<=target&&(!due||t.at<due.at||(t.at===due.at&&t.seq<due.seq)))due={kind:'timeout',ref:t,at:t.at,seq:t.seq};
   for(const it of intervals.values())if(it.next<=target&&(!due||it.next<due.at||(it.next===due.at&&it.seq<due.seq)))due={kind:'interval',ref:it,at:it.next,seq:it.seq};
   if(!due)break;
   now=Math.max(now,due.at);
   if(due.kind==='timeout'){timers.delete(due.ref.id);due.ref.fn();}
   else{due.ref.next=now+due.ref.every;due.ref.fn();}
   if(++guard>5000)throw new Error('timer loop');
  }
  now=target;
 };
 return {context,window:windowObj,nodes,get,synth,spoken,tones,oscillators,bufferSources,audioCreated,
  revoked,fetchCalls,apiCalls,decodeCalls,sources,intervals,timers,audioContexts,urlBlobs,makeBlob,
  sound:windowObj.YurLapsSound,events:windowObj.YurLapsEvents,advance,now:()=>now,
  setRace(value){currentRace=value;}};
}
test('spelled announcements handle decimal lap times and spare driver names',async()=>{
 const events=[
  {id:1,kind:'countdown',value:15},
  {id:2,kind:'best_lap',tts_name:'Budi 3',lap_ms:10500},
  {id:3,kind:'best_lap',tts_name:'Budi 3',lap_ms:10505},
  {id:4,kind:'best_lap',tts_name:'Budi 3',lap_ms:10050},
  {id:5,kind:'best_lap',tts_name:'Budi 3',lap_ms:10000},
  {id:6,kind:'best_lap',tts_name:'Budi 3',lap_ms:10001},
  {id:7,kind:'driver_passing',tts_name:'Budi 3',lap:12,position:11},
  {id:8,kind:'driver_passing',tts_name:'Budi 3',lap:101,position:101}
 ];
 const id=harness({tts_language:'id-ID',announce_lap:true,announce_position_mode:'passing',announce_best_lap_mode:'immediate'});
 await settle();
 id.sound.processEvents({session_id:'id-num',cfg:{start_mode:'grid'},events});
 assert.deepEqual(id.drain(),[
  'lima belas',
  'Budi 3 lap terbaik sepuluh koma lima detik',
  'Budi 3 lap terbaik sepuluh koma lima nol lima detik',
  'Budi 3 lap terbaik sepuluh koma nol lima detik',
  'Budi 3 lap terbaik sepuluh detik',
  'Budi 3 lap terbaik sepuluh koma nol nol satu detik',
  'Budi 3 posisi sebelas lap dua belas',
  'Budi 3 posisi seratus satu lap seratus satu'
 ]);
 const en=harness({tts_language:'en-US',announce_lap:true,announce_position_mode:'passing',announce_best_lap_mode:'immediate'});
 await settle();
 en.sound.processEvents({session_id:'en-num',cfg:{start_mode:'grid'},events});
 assert.deepEqual(en.drain(),[
  'fifteen',
  'Budi 3 best lap ten point five seconds',
  'Budi 3 best lap ten point five zero five seconds',
  'Budi 3 best lap ten point zero five seconds',
  'Budi 3 best lap ten seconds',
  'Budi 3 best lap ten point zero zero one seconds',
  'Budi 3 position eleven lap twelve',
  'Budi 3 position one hundred one lap one hundred one'
 ]);
});
test('countdown prewarm synthesizes and decodes 15 numbers in order, then serves countdown from cache',async()=>{
 const h=audioHarness({settings:{tts_language:'id-ID',tts_voice:'M1'}});
 await nextTurn();
 assert.equal(h.sources.length,1);
 assert.equal(h.fetchCalls.length,0,'prewarm waits for a task after load');
 h.advance(0);await nextTurn();
 assert.deepEqual(h.fetchCalls.map(r=>partsLabel(r.body)),ID_COUNTDOWN_WORDS);
 assert.ok(h.fetchCalls.every(r=>r.url==='/api/tts/assemble'&&r.body.language==='id-ID'&&r.body.voice==='M1'));
 assert.ok(h.fetchCalls.every(r=>r.body.parts.length===1&&r.body.parts[0].kind==='countdown'));
 assert.deepEqual(h.fetchCalls.map(r=>r.body.parts[0].value),[5,4,3,2,1,6,7,8,9,10,11,12,13,14,15]);
 assert.equal(h.decodeCalls.length,15);
 const before=h.fetchCalls.length;
 h.sound.processEvents({session_id:'cd',status:'countdown',cfg:{start_mode:'grid',cd:5},events:[{id:1,kind:'countdown',value:5}]});
 assert.equal(h.tones.length,1);
 assert.equal(h.tones[0].frequency.value,650+5*28);
 assert.equal(h.bufferSources.length,1);
 assert.equal(h.bufferSources[0].buffer.__text,'lima');
 assert.ok(Math.abs(h.bufferSources[0].startAt-12.64)<1e-9,'number scheduled 140 ms after the tone');
 assert.equal(h.fetchCalls.length,before,'prewarmed decoded buffer avoids a countdown fetch');
 assert.equal(h.spoken.length,0);
});
test('countdown prewarm pauses while the race is active and stops after a synthesis failure',async()=>{
 const race={race:{session_id:'active',status:'live',cfg:{start_mode:'grid'},events:[]}};
 let calls=0,h;
 h=audioHarness({race,fetchImpl:(url,init,body)=>{
  calls++;
  if(calls===3)throw new Error('tts down');
  return h.makeBlob(partsLabel(body));
 }});
 await nextTurn();
 h.advance(0);await nextTurn();
 assert.equal(h.fetchCalls.length,0,'prewarm waits while the race is active');
 race.race.status='idle';
 h.sound.processEvents({session_id:'active',status:'idle',cfg:{start_mode:'grid'},events:[]});
 h.advance(300);await nextTurn();
 assert.equal(h.fetchCalls.length,3,'prewarm stops at the first synthesis failure');
 assert.deepEqual(h.fetchCalls.map(r=>partsLabel(r.body)),['lima','empat','tiga']);
 assert.equal(h.decodeCalls.length,2);
 h.advance(5000);await nextTurn();
 assert.equal(h.fetchCalls.length,3,'no background retry after failure');
});
test('changing TTS language or voice invalidates cached countdown audio and prewarms anew',async()=>{
 const h=audioHarness({settings:{tts_language:'id-ID',tts_voice:'M1'}});
 await nextTurn();
 h.advance(0);await nextTurn();
 assert.deepEqual(h.fetchCalls.map(r=>partsLabel(r.body)),ID_COUNTDOWN_WORDS);
 assert.ok(h.fetchCalls.every(r=>r.url==='/api/tts/assemble'));
 assert.equal(h.decodeCalls.length,15);
 const lang=h.nodes.get('soundLanguage');
 assert.equal(lang.value,'id-ID');
 lang.value='en-US';
 await lang.handlers.change();
 h.advance(0);await nextTurn();
 assert.equal(h.fetchCalls.length,30);
 assert.deepEqual(h.fetchCalls.slice(15).map(r=>partsLabel(r.body)),EN_COUNTDOWN_WORDS);
 assert.ok(h.fetchCalls.slice(15).every(r=>r.body.language==='en-US'&&r.body.voice==='M1'));
 assert.equal(h.decodeCalls.length,30);
 const voice=h.nodes.get('soundVoice');
 voice.value='F2';
 await voice.handlers.change();
 h.advance(0);await nextTurn();
 assert.equal(h.fetchCalls.length,45);
 assert.deepEqual(h.fetchCalls.slice(30).map(r=>partsLabel(r.body)),EN_COUNTDOWN_WORDS);
 assert.ok(h.fetchCalls.slice(30).every(r=>r.body.language==='en-US'&&r.body.voice==='F2'));
 assert.equal(h.decodeCalls.length,45);
 const saves=h.apiCalls.filter(([url])=>url==='/api/settings').map(([,body])=>body);
 assert.equal(saves.length,2);
 assert.equal(saves[0].tts_language,'en-US');
 assert.equal(saves[1].tts_voice,'F2');
});
test('normal speech prefetch overlaps playback but never runs while the current job is still fetching',async()=>{
 const pending=[];
 let h;
 h=audioHarness({fetchImpl:(url,init,body)=>new Promise((resolve,reject)=>{
  pending.push({body,resolve:value=>resolve(h.makeBlob(value)),reject});
 })});
 await nextTurn();
 const texts=()=>h.fetchCalls.map(r=>partsLabel(r.body));
 h.sound.say('satu');
 h.sound.say('dua');
 assert.deepEqual(texts(),['satu'],'prefetch never starts while the current job is fetching');
 pending[0].resolve('satu');await nextTurn();
 assert.deepEqual(texts(),['satu','dua'],'next queued phrase prefetches once playback starts');
 assert.equal(h.audioCreated.length,1);
 h.sound.say('tiga');
 assert.deepEqual(texts(),['satu','dua'],'queued prefetch is not duplicated while already in flight');
 pending[1].resolve('dua');await nextTurn();
 assert.deepEqual(texts(),['satu','dua']);
 h.audioCreated[0].onended();await nextTurn();
 assert.deepEqual(texts(),['satu','dua','tiga'],'following phrase prefetches when the cached phrase starts playing');
 assert.equal(h.audioCreated.length,2);
 pending[2].resolve('tiga');await nextTurn();
 h.audioCreated[1].onended();await nextTurn();
 assert.equal(h.audioCreated.length,3);
 assert.equal(h.spoken.length,0);
 assert.equal(h.audioCreated.every(a=>a.played===1),true);
});
test('countdown number preempts normal audio and schedules on WebAudio after the tone gap',async()=>{
 let h;
 h=audioHarness({settings:{tts_language:'id-ID'},race:{race:{session_id:'cd',status:'live',cfg:{start_mode:'grid',cd:5},events:[]}}});
 await nextTurn();
 const events=h.events;
 const notes=()=>h.audioCreated.filter(a=>a.src.startsWith('blob:audio-'));
 h.sound.say('satu');
 await nextTurn();
 assert.equal(h.audioCreated.length,1);
 const normal=h.audioCreated[0];
 assert.equal(normal.played,1);
 assert.equal(h.spoken.length,0);
 h.sound.processEvents({session_id:'cd',status:'countdown',cfg:{start_mode:'grid',cd:5},events:[{id:1,kind:'countdown',value:2}]});
 assert.equal(normal.paused,true,'countdown preempts current normal audio');
 assert.equal(h.tones.length,1);
 assert.equal(h.tones[0].frequency.value,650+2*28);
 await nextTurn();
 const src=h.bufferSources[0];
 assert.ok(src,'decoded buffer source used for countdown');
 assert.equal(src.buffer.__text,'dua');
 assert.ok(Math.abs(src.startAt-12.64)<1e-9,'number starts 140 ms after the tone');
 h.sound.say('tiga');
 assert.equal(notes().length,1,'normal speech waits while countdown is active');
 assert.equal(h.fetchCalls.some(r=>partsLabel(r.body)==='tiga'),false);
 src.onended();
 assert.equal(notes().length,1,'held countdown keeps the queue blocked until GO');
 h.sound.processEvents({session_id:'cd',status:'live',cfg:{start_mode:'grid',cd:5},events:[{id:2,kind:'go'}]});
 await nextTurn();
 assert.equal(notes().length,2,'queued phrase plays once GO releases countdown hold');
 assert.equal(h.fetchCalls.some(r=>partsLabel(r.body)==='tiga'),true);
 assert.ok(h.audioCreated.some(a=>/air-horn\.mp3$/.test(a.src)),'GO horn plays');
 src.onended();
 assert.equal(h.spoken.length,0);
 assert.equal(typeof events.onRaceEvent,'function');
});
test('countdown HTMLAudio fallback waits for the remaining tone gap and holds until GO',async()=>{
 const h=audioHarness({noDecode:true,settings:{tts_language:'en-US',tts_voice:'M2'}});
 await nextTurn();
 h.advance(0);await nextTurn();
 assert.deepEqual(h.fetchCalls.map(r=>partsLabel(r.body)),EN_COUNTDOWN_WORDS);
 assert.equal(h.decodeCalls.length,0);
 const before=h.audioCreated.length;
 h.sound.processEvents({session_id:'gc',status:'countdown',cfg:{start_mode:'grid',cd:5},events:[{id:1,kind:'countdown',value:4}]});
 assert.equal(h.tones.length,1);
 assert.equal(h.audioCreated.length,before,'no HTMLAudio before the 140 ms gap');
 await nextTurn();
 assert.equal(h.audioCreated.length,before,'no decoder available: gap timer still pending');
 h.advance(139);
 assert.equal(h.audioCreated.length,before);
 h.advance(1);
 assert.equal(h.audioCreated.length,before+1);
 const player=h.audioCreated[h.audioCreated.length-1];
 assert.equal(player.played,1);
 assert.equal(player.src,'blob:audio-1');
 assert.equal(h.fetchCalls.length,15,'prewarmed blob served from cache');
 player.onended();
 assert.ok(h.revoked.includes('blob:audio-1'));
 h.sound.say('enam');
 assert.equal(h.audioCreated.length,before+1,'held countdown keeps normal speech queued');
 assert.equal(h.fetchCalls.length,15);
 h.sound.processEvents({session_id:'gc',status:'live',cfg:{start_mode:'grid',cd:5},events:[{id:2,kind:'go'}]});
 await nextTurn();
 assert.equal(h.fetchCalls.length,16,'normal speech resumes after GO');
 assert.equal(partsLabel(h.fetchCalls[15].body),'enam');
});
test('countdown synthesis failure falls back to a synthetic browser-speech job without blocking normal status',async()=>{
 let h;
 h=audioHarness({fetchImpl:()=>{throw new Error('tts down');},settings:{tts_language:'en-US',tts_voice:'F1'},
  browserVoices:[{name:'English US',lang:'en-US'}]});
 await nextTurn();
 h.advance(0);await nextTurn();
 assert.equal(h.fetchCalls.length,1,'prewarm stops after its first failed request');
 h.sound.processEvents({session_id:'fb',status:'countdown',cfg:{start_mode:'grid',cd:5},events:[{id:1,kind:'countdown',value:2}]});
 await nextTurn();
 assert.equal(h.tones.length,1);
 assert.equal(h.fetchCalls.length,2);
 assert.equal(h.spoken.length,0,'browser-speech fallback still waits for the tone gap');
 h.advance(139);
 assert.equal(h.spoken.length,0);
 h.advance(1);
 assert.equal(h.spoken.length,1);
 assert.equal(h.spoken[0].text,'two');
 assert.equal(h.spoken[0].lang,'en-US');
 assert.equal(h.spoken[0].rate,1);
 assert.equal(h.spoken[0].voice.name,'English US');
 assert.equal(h.bufferSources.length,0);
 assert.equal(h.audioCreated.length,0);
 h.sound.say('Budi selesai');
 assert.equal(h.spoken.length,1,'normal speech waits behind countdown browser fallback');
 h.spoken[0].onend();
 assert.equal(h.spoken.length,1,'held countdown keeps the queue blocked after the utterance ends');
 h.sound.processEvents({session_id:'fb',status:'live',cfg:{start_mode:'grid',cd:5},events:[]});
 await nextTurn();
 assert.equal(h.spoken.length,2,'leaving countdown releases the queued phrase');
 assert.equal(h.spoken[1].text,'Budi selesai');
 assert.equal(h.spoken[1].lang,'en-US');
 assert.equal(h.spoken[1].voice.name,'English US');
 h.spoken[1].onend();
});
test('SSE race events buffer until the first poll baseline, notify the UI, and skip stale replay',async()=>{
 let releaseState;
 const pending=new Promise(resolve=>{releaseState=resolve;});
 const h=audioHarness({fetch:false,raceQueue:[pending]});
 const uiCalls=[];
 const unregister=h.events.onRaceEvent(env=>uiCalls.push(env));
 await nextTurn();
 assert.equal(h.sources.length,1);
 assert.equal(typeof h.events.race,'function');
 const send=env=>h.sources[0].onmessage({data:JSON.stringify(env)});
 const stale={kind:'race_event',session_id:'sess',status:'countdown',cfg:{start_mode:'grid',cd:5},practice:false,
  event:{id:3,kind:'countdown',value:5}};
 const fresh={kind:'race_event',session_id:'sess',status:'live',cfg:{start_mode:'grid',cd:5},practice:false,
  event:{id:6,kind:'driver_finish',tts_name:'Budi'}};
 send(stale);send(fresh);
 assert.equal(uiCalls.length,0,'no UI notification before the baseline poll finishes');
 assert.equal(h.spoken.length,0);
 assert.equal(h.tones.length,0);
 releaseState({race:{session_id:'sess',status:'live',cfg:{start_mode:'grid',cd:5},
  events:[{id:5,kind:'driver_finish',tts_name:'Old'}]},active_event:null});
 await nextTurn();
 assert.deepEqual(uiCalls.map(env=>env.event.id),[3,6]);
 assert.deepEqual(h.spoken.map(u=>u.text),['Budi selesai'],'baseline event is skipped; adjacent newer SSE event speaks');
 assert.equal(h.tones.length,0,'stale countdown envelope is ignored after the baseline');
 h.spoken[0].onend();
 send(stale);send(fresh);
 assert.deepEqual(uiCalls.map(env=>env.event.id),[3,6,3,6],'ready envelopes reach the UI even when stale');
 assert.deepEqual(h.spoken.map(u=>u.text),['Budi selesai']);
 assert.equal(h.tones.length,0);
 assert.equal(typeof unregister,'function');
 unregister();
 send({kind:'race_event',session_id:'sess',status:'live',cfg:{start_mode:'grid',cd:5},practice:false,
  event:{id:7,kind:'driver_finish',tts_name:'Sari'}});
 assert.equal(uiCalls.length,4,'handler removed');
 assert.deepEqual(h.spoken.map(u=>u.text),['Budi selesai','Sari selesai']);
});
test('SSE gap triggers a state poll and a new session resets watermark, queue, and playback',async()=>{
 const snapshots=[
  {race:{session_id:'s1',status:'live',cfg:{start_mode:'grid',sound:1},events:[{id:2,kind:'go'}]},active_event:null},
  {race:{session_id:'s1',status:'live',cfg:{start_mode:'grid',sound:1},events:[
   {id:3,kind:'driver_finish',tts_name:'Budi'},
   {id:4,kind:'driver_finish',tts_name:'Sari'},
   {id:6,kind:'driver_finish',tts_name:'Irul'}]},active_event:null}
 ];
 const h=audioHarness({fetch:false,raceQueue:snapshots});
 await nextTurn();
 const ui=[];h.events.onRaceEvent(env=>ui.push(env));
 const send=env=>h.sources[0].onmessage({data:JSON.stringify(env)});
 const texts=()=>h.spoken.map(u=>u.text);
 const finishAllSpeech=()=>{for(let i=0;i<h.spoken.length;i++){const u=h.spoken[i];if(!u._done){u._done=true;if(u.onend)u.onend();}}};
 const raceStateCalls=()=>h.apiCalls.filter(([url])=>url==='/api/race/state').length;
 assert.equal(raceStateCalls(),1);
 assert.deepEqual(texts(),[],'baseline go event is not replayed');
 send({kind:'race_event',session_id:'s1',status:'live',cfg:{start_mode:'grid',sound:1},practice:false,
  event:{id:3,kind:'driver_finish',tts_name:'Budi'}});
 assert.deepEqual(texts(),['Budi selesai'],'adjacent SSE event applies directly');
 finishAllSpeech();
 send({kind:'race_event',session_id:'s1',status:'live',cfg:{start_mode:'grid',sound:1},practice:false,
  event:{id:3,kind:'driver_finish',tts_name:'Budi'}});
 assert.deepEqual(texts(),['Budi selesai'],'duplicate SSE id is ignored');
 send({kind:'race_event',session_id:'s1',status:'live',cfg:{start_mode:'grid',sound:1},practice:false,
  event:{id:6,kind:'driver_finish',tts_name:'Irul'}});
 await nextTurn();
 finishAllSpeech();
 assert.deepEqual(texts(),['Budi selesai','Sari selesai','Irul selesai'],'gap poll fills missing ids before Irul');
 assert.equal(ui.length,3,'SSE envelopes including duplicate and gap reach the UI handler');
 assert.equal(raceStateCalls(),2,'gap triggered one extra /api/race/state poll');
 h.sound.say('Pending satu');
 h.sound.say('Pending dua');
 assert.deepEqual(texts().slice(-1),['Pending satu']);
 const cancels=h.synth.cancelCalls;
 send({kind:'race_event',session_id:'s2',status:'live',cfg:{start_mode:'grid',sound:1},practice:false,
  event:{id:1,kind:'driver_finish',tts_name:'New'}});
 assert.equal(h.synth.cancelCalls,cancels+1,'session change cancels active normal speech');
 assert.deepEqual(texts(),['Budi selesai','Sari selesai','Irul selesai','Pending satu','New selesai'],
  'new session restarts the watermark at id 1 and clears queued speech');
 finishAllSpeech();
 assert.equal(texts().includes('Pending dua'),false,'queued normal speech is cleared on session change');
 assert.equal(ui.length,4);
});
test('quickrace UI applies SSE countdown updates immediately and keeps them over stale HTTP snapshots',async()=>{
 let uiHandler=null;
 const events={onRaceEvent(fn){uiHandler=fn;return()=>{};},race(){}};
 const cfg={name:'Final',nama:'Final',target:'laps',value:10,start_mode:'grid',rank:'position',cd:5,sound:1};
 const h=appHarness({status:'idle',session_id:'ui-s1',cfg,events:[]},{events});
 for(let i=0;i<24;i++)await settle();
 assert.equal(typeof uiHandler,'function');
 assert.equal(h.nodes.get('cdLayer').hidden,true);
 assert.match(h.nodes.get('liveTag').innerHTML,/SIAP/);
 const env=(event,status='countdown',extra={})=>Object.assign({kind:'race_event',session_id:'ui-s1',status,cfg,practice:false,event},extra);
 assert.equal(uiHandler(env({id:1,kind:'countdown',value:5})),true);
 assert.equal(h.nodes.get('cdLayer').hidden,false);
 assert.equal(h.nodes.get('cdNum').textContent,'5');
 assert.match(h.nodes.get('liveTag').innerHTML,/COUNTDOWN/);
 assert.equal(h.nodes.get('btnFinish').style.display,'');
 assert.equal(h.nodes.get('btnStart').style.display,'none');
 assert.equal(uiHandler(env({id:2,kind:'countdown',value:4})),true);
 assert.equal(h.nodes.get('cdNum').textContent,'4');
 assert.equal(uiHandler(env({id:2,kind:'countdown',value:4})),false,'duplicate SSE event is ignored');
 const now=h.getRace();
 now.status='countdown';now.countdown_value=5;now.events=[{id:1,kind:'countdown',value:5}];
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll,'race poll interval');
 await poll.fn();await settle();
 assert.equal(h.nodes.get('cdNum').textContent,'4','stale HTTP snapshot cannot roll the countdown back');
 assert.equal(h.nodes.get('cdLayer').hidden,false);
 assert.equal(uiHandler(env({id:3,kind:'go'},'live')),true);
 assert.equal(h.nodes.get('cdLayer').hidden,true);
 assert.match(h.nodes.get('liveTag').innerHTML,/LIVE/);
 now.status='countdown';now.countdown_value=4;now.events=[{id:2,kind:'countdown',value:4}];
 await poll.fn();await settle();
 assert.equal(h.nodes.get('cdLayer').hidden,true,'stale snapshot cannot revive countdown after GO');
 assert.match(h.nodes.get('liveTag').innerHTML,/LIVE/);
 now.session_id='ui-s2';now.status='countdown';now.countdown_value=4;
 now.events=[{id:1,kind:'countdown',value:4}];
 await poll.fn();await settle();
 assert.equal(h.nodes.get('cdLayer').hidden,false,'new session snapshot resets the UI state');
 assert.equal(h.nodes.get('cdNum').textContent,'4');
 assert.equal(uiHandler({kind:'race_event',session_id:'ui-s1',status:'live',cfg,practice:false,event:{id:9,kind:'go'}}),false,
  'envelope from the previous session is ignored');
 assert.match(h.nodes.get('liveTag').innerHTML,/COUNTDOWN/);
 assert.equal(uiHandler({kind:'race_event',session_id:'ui-s2',status:'countdown',cfg,practice:false,event:{id:2,kind:'countdown',value:3}}),true);
 assert.equal(h.nodes.get('cdNum').textContent,'3');
});
test('stale snapshots preserve newer SSE status, countdown, and cfg until a newer snapshot arrives',()=>{
 const p=pure(['raceEventMaxId','adoptRaceUiSnapshot','reconcileRaceUi','applyRaceUiEvent'],{
  sesi:{session_id:'s',status:'idle',cfg:{cd:5,sound:1},countdown_value:null,events:[]},
  raceUiState:{sessionId:null,eventId:0,status:null,countdownValue:null,cfg:null,hasStatus:false,hasCountdown:false,hasCfg:false},
  renderRaceStatus(){},renderTombol(){}
 });
 p.adoptRaceUiSnapshot(p.sesi,0);
 assert.equal(p.applyRaceUiEvent({kind:'race_event',session_id:'s',status:'countdown',cfg:{cd:5,sound:1},practice:false,
  event:{id:2,kind:'countdown',value:4}}),true);
 const stale=p.reconcileRaceUi({session_id:'s',status:'countdown',countdown_value:5,cfg:{cd:9,sound:0},
  events:[{id:1,kind:'countdown',value:5}]});
 assert.equal(stale.status,'countdown');
 assert.equal(stale.countdown_value,4);
 assert.equal(stale.cfg.cd,5);
 assert.equal(stale.cfg.sound,1);
 assert.equal(p.raceUiState.eventId,2);
 const newer=p.reconcileRaceUi({session_id:'s',status:'live',countdown_value:null,cfg:{cd:7,sound:1},
  events:[{id:2,kind:'go'}]});
 assert.equal(newer.status,'live');
 assert.equal(newer.cfg.cd,7);
 assert.equal(p.raceUiState.status,'live');
 assert.equal(p.raceUiState.hasCountdown,false);
 p.sesi=p.reconcileRaceUi({session_id:'s2',status:'idle',countdown_value:null,cfg:{cd:5},events:[]});
 assert.equal(p.raceUiState.sessionId,'s2');
 assert.equal(p.raceUiState.eventId,0);
 assert.equal(p.applyRaceUiEvent({kind:'race_event',session_id:'s',status:'live',cfg:{cd:5},practice:false,
  event:{id:9,kind:'go'}}),false,'old session envelope is ignored after a session switch');
});
test('SSE finish still triggers the finish notice once and reload on a done session stays quiet',async()=>{
 let uiHandler=null;
 const events={onRaceEvent(fn){uiHandler=fn;return()=>{};},race(){}};
 const cfg={name:'Final',nama:'Final',target:'laps',value:10,start_mode:'grid',rank:'position',cd:5,sound:1};
 const h=appHarness({status:'live',session_id:'done-s1',cfg,events:[]},{events});
 for(let i=0;i<24;i++)await settle();
 assert.equal(typeof uiHandler,'function');
 h.nodes.get('modalSave').hidden=true;
 assert.equal(uiHandler({kind:'race_event',session_id:'done-s1',status:'done',cfg,practice:false,
  event:{id:4,kind:'finish'}}),true);
 assert.match(h.nodes.get('liveTag').innerHTML,/SELESAI/);
 assert.equal(h.nodes.get('cdLayer').hidden,true);
 assert.equal(h.nodes.get('modalSave').hidden,true,'save dialog opens on the refresh pass, not inside the SSE handler');
 const now=h.getRace();
 now.status='done';now.events=[{id:4,kind:'finish'}];now.alasan_selesai='selesai uji';
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll,'race poll interval');
 await poll.fn();await settle();
 assert.equal(h.nodes.get('modalSave').hidden,false,'finish transition opens save for an unsaved session');
 assert.match(h.nodes.get('liveTag').innerHTML,/SELESAI/);
 h.nodes.get('modalSave').hidden=true;
 await poll.fn();await settle();
 assert.equal(h.nodes.get('modalSave').hidden,true,'finish notice is not repeated on later polls');

 const done=appHarness({status:'done',session_id:'done-boot',cfg,events:[],alasan_selesai:'lama'},{events});
 for(let i=0;i<24;i++)await settle();
 done.nodes.get('modalSave').hidden=true;
 const donePoll=done.intervals.find(x=>x.ms===300);assert.ok(donePoll,'race poll interval');
 await donePoll.fn();await settle();
 assert.equal(done.nodes.get('modalSave').hidden,true,'already done at boot does not auto-open save');
 assert.match(done.nodes.get('liveTag').innerHTML,/SELESAI/);
});

/* ============================================================================
   Overlay canvas / Layar Live / preview / MP4 motion regressions
   ========================================================================== */
const OV=require(path.join(root,'overlay-canvas.js'));
function canvasStub(){
 const calls={fills:[],text:[],rects:[],saves:0,restores:0,clips:0,gradients:0};
 const ctx={globalAlpha:1,fillStyle:'',font:'',textAlign:'',textBaseline:'',
  save(){calls.saves++;},restore(){calls.restores++;},
  beginPath(){},closePath(){},moveTo(){},lineTo(){},arcTo(){},
  rect(...a){calls.rects.push(a);},clip(){calls.clips++;},fill(){},
  fillRect(...a){calls.fills.push({style:ctx.fillStyle,rect:a,alpha:ctx.globalAlpha});},
  clearRect(){},
  fillText(text,x,y){calls.text.push({text:String(text),x,y,alpha:ctx.globalAlpha,font:ctx.font,style:ctx.fillStyle});},
  measureText(text){return {width:String(text).length*10};},
  createLinearGradient(){calls.gradients++;return {addColorStop(){}};}};
 return {ctx,calls};
}
test('overlay panels anchor at the top and Layar Live full width fills 1920 while preview/MP4 stay capped',()=>{
 const sample=OV.samplePayload('id');
 const state=OV.resolveLiveState(sample,sample.server_time,'quick');
 const caps={broadcast:1200,minimal:1080,motorsport:1260};
 for(const preset of ['broadcast','minimal','motorsport']){
  const settings=OV.normalizeSettings({preset});
  const layout=OV.computeLayout(settings,state,{});
  assert.equal(layout.x,56);
  assert.equal(layout.y,44,preset+' panel starts at the top margin, never bottom-anchored');
  assert.ok(layout.y+layout.h<=1080-52);
  assert.equal(layout.w,caps[preset]);
  assert.equal(layout.fullWidth,false);
  const many=OV.resolveLiveState({...sample,rows:Array.from({length:20},(_,i)=>({key:'r'+i,pos:i+1,name:'D'+i,laps:i,best_ms:10000+i}))},sample.server_time,'quick');
  const tall=OV.computeLayout(settings,many,{});
  assert.equal(tall.y,44);
  assert.ok(tall.y+tall.h<=1080-52,'panel height is clamped to the canvas');
  assert.ok(tall.rowH>=34);
 }
 const settings=OV.normalizeSettings({preset:'broadcast'});
 const full=OV.computeLayout(settings,state,{fullWidth:true});
 assert.equal(full.fullWidth,true);
 assert.equal(full.w,1808,'full width spans 1920 minus equal side margins');
 assert.equal(full.x,56);
 assert.equal(full.y,44);
 assert.equal(full.x+full.w+full.x,1920);
 const {ctx,calls}=canvasStub();
 const rendered=OV.render(ctx,settings,state,{background:OV.GREEN,fullWidth:true});
 assert.equal(rendered.w,1808);assert.equal(rendered.y,44);
 assert.deepEqual(calls.fills[0],{style:'#00b140',rect:[0,0,1920,1080],alpha:1});
 assert.deepEqual(calls.fills[1].rect.slice(0,2),[56,44],'panel body starts at the top anchor');
 assert.equal(calls.fills[1].rect[2],1808);
 const {ctx:ctx2}=canvasStub();
 const capped=OV.render(ctx2,settings,state,{background:OV.GREEN});
 assert.equal(capped.w,1200,'without fullWidth the preview/MP4 panel stays capped');
});
test('full-width leaderboard shares extra width across capped columns instead of inflating the driver name only',()=>{
 const settings=OV.normalizeSettings({preset:'broadcast',columns:{pos:true,name:true,laps:true,last:true,best:true,gap:true,total:true,status:true}});
 const sample=OV.samplePayload('id'),state=OV.resolveLiveState(sample,sample.server_time,'quick');
 const full=OV.computeLayout(settings,state,{fullWidth:true});
 const capped=OV.computeLayout(settings,state,{});
 const byKey=l=>Object.fromEntries(l.columns.map(c=>[c.key,c]));
 const f=byKey(full),c=byKey(capped);
 assert.ok(Math.abs(full.columns.reduce((s,col)=>s+col.w,0)-full.innerWidth)<1e-6);
 assert.ok(Math.abs(capped.columns.reduce((s,col)=>s+col.w,0)-capped.innerWidth)<1e-6);
 let x=0;for(const col of full.columns){assert.ok(Math.abs(col.x-x)<1e-6);x+=col.w;}
 let extra=0;
 for(const def of OV.COLUMN_DEFS.filter(d=>!d.flex)){
  assert.ok(f[def.key].w>def.width,def.key+' grows with full width');
  assert.ok(f[def.key].w<=def.max+1e-6,def.key+' respects its max cap');
  extra+=f[def.key].w-def.width;
 }
 assert.ok(extra>300,'fixed columns receive the majority of the horizontal budget');
 assert.ok(f.name.w>OV.COLUMN_DEFS.find(d=>d.flex).min);
 assert.ok(f.name.w<520,'driver name does not swallow the whole extra width: '+f.name.w);
 assert.ok(f.name.w>c.name.w*1.8,'full width still gives the name more room than capped');
 assert.ok(c.name.w<260,'capped layout keeps the compact name column');
 assert.ok(OV.COLUMN_GROW_SHARE>0.5&&OV.COLUMN_GROW_SHARE<1);
 const narrow=OV.columnLayout(settings,500);
 assert.ok(narrow.reduce((s,col)=>s+col.w,0)<=500+1e-6);
});
test('overlay countdown preserves the engine countdown_value and only derives legacy payloads',()=>{
 assert.equal(OV.COUNTDOWN_STEP_MS,1500);
 const base={status:'countdown',server_time:100,countdown_value:5,countdown_remaining_ms:9000,name:'Final',target:{type:'laps',value:5}};
 const live=OV.resolveLiveState(base,100,'quick');
 assert.equal(live.countdown_value,5,'9000 ms remaining at 1.5 s per number must not turn 5 into 6');
 assert.equal(live.countdown_remaining_ms,9000);
 const later=OV.resolveLiveState(base,102.5,'quick');
 assert.equal(later.countdown_value,5,'engine value is held between events');
 assert.equal(later.countdown_remaining_ms,6500);
 const legacy=OV.resolveLiveState({...base,countdown_value:null},100,'quick');
 assert.equal(legacy.countdown_value,6,'legacy fallback derives from remaining with the 1.5 s step');
 assert.equal(OV.resolveLiveState({...base,countdown_value:undefined,countdown_remaining_ms:1500},100,'quick').countdown_value,1);
 assert.equal(OV.resolveLiveState({...base,countdown_value:null,countdown_remaining_ms:0},100,'quick').countdown_value,0);
 const timeline={kind:'quick',frames:[{...base,t:0}]};
 assert.equal(OV.stateAt(timeline,0).countdown_value,5);
 assert.equal(OV.stateAt(timeline,3000).countdown_value,5);
 assert.equal(OV.stateAt(timeline,3000).countdown_remaining_ms,6000);
 const legacyTimeline={kind:'quick',frames:[{...base,countdown_value:null,t:0,countdown_remaining_ms:12000}]};
 assert.equal(OV.stateAt(legacyTimeline,0).countdown_value,8);
 assert.equal(OV.stateAt(legacyTimeline,3001).countdown_value,6);
 const {ctx,calls}=canvasStub();
 OV.render(ctx,OV.normalizeSettings({}),OV.resolveLiveState(base,100,'quick'),{background:OV.GREEN});
 const texts=calls.text.map(t=>t.text);
 assert.ok(texts.includes('5'));
 assert.ok(!texts.includes('6')&&!texts.includes('7'));
});
test('MP4 stateAt motion is deterministic from timeline frames, with smooth moves, ghosts and retargeting',()=>{
 const row=(key,pos,best)=>({key,pos,name:key.toUpperCase(),laps:3,best_ms:best,last_lap_ms:best+500,gap_ms:pos===1?0:(pos-1)*1000,status:'LIVE'});
 const timeline={kind:'quick',frames:[
  {t:0,status:'live',rows:[row('a',1,10000),row('b',2,10100),row('c',3,10200)],elapsed_ms:1000},
  {t:1000,status:'live',rows:[row('b',1,10100),row('c',2,10200),row('d',3,10300)],elapsed_ms:2000},
 ]};
 const at=ms=>OV.stateAt(timeline,ms);
 assert.equal(at(0).motion.rows.a.slot,0);
 assert.equal(at(999).motion.ghosts.length,0);
 const start=at(1000).motion;
 assert.equal(start.rows.b.slot,1);assert.equal(start.rows.c.slot,2);
 assert.equal(start.rows.d.slot,2);assert.equal(start.rows.d.alpha,0);
 assert.equal(start.ghosts.length,1);assert.equal(start.ghosts[0].row.key,'a');assert.equal(start.ghosts[0].slot,0);assert.equal(start.ghosts[0].alpha,1);
 const half=at(1180).motion;
 assert.ok(Math.abs(half.rows.b.slot-(1-0.875))<1e-9);
 assert.ok(Math.abs(half.rows.c.slot-(2-0.875))<1e-9);
 assert.ok(Math.abs(half.rows.d.alpha-(180/220))<1e-9);
 assert.ok(Math.abs(half.ghosts[0].alpha-(1-180/220))<1e-9);
 const done=at(1400).motion;
 assert.equal(done.rows.b.slot,0);assert.equal(done.rows.c.slot,1);assert.equal(done.rows.d.slot,2);assert.equal(done.rows.d.alpha,1);
 assert.equal(done.ghosts.length,0);
 assert.deepEqual(JSON.parse(JSON.stringify(at(1180).motion)),JSON.parse(JSON.stringify(half)),'sampling is pure/cached');
 assert.deepEqual(JSON.parse(JSON.stringify(at(1000).motion)),JSON.parse(JSON.stringify(start)));
 const retarget={kind:'quick',frames:[
  {t:0,status:'live',rows:[row('a',1,10000),row('b',2,10100)],elapsed_ms:0},
  {t:1000,status:'live',rows:[row('b',1,10100),row('a',2,10000)],elapsed_ms:1000},
  {t:1180,status:'live',rows:[row('a',1,10000),row('b',2,10100)],elapsed_ms:1180},
 ]};
 const before=OV.stateAt(retarget,1179).motion;
 const after=OV.stateAt(retarget,1180).motion;
 assert.ok(Math.abs(before.rows.a.slot-0.875)<0.01,'approaching mid-move position');
 assert.ok(Math.abs(after.rows.a.slot-0.875)<1e-9,'retarget starts at the displayed position without jumping');
 assert.ok(Math.abs(after.rows.b.slot-0.125)<1e-9);
 const mid=OV.stateAt(retarget,1360).motion;
 assert.ok(Math.abs(mid.rows.a.slot-0.109375)<1e-9);
 assert.ok(Math.abs(mid.rows.b.slot-0.890625)<1e-9);
 const settled=OV.stateAt(retarget,1540).motion;
 assert.equal(settled.rows.a.slot,0);assert.equal(settled.rows.b.slot,1);
});
test('live row motion retargets without jumps, fades new/removed rows, and honours reduced motion',()=>{
 const rows=[{key:'a',name:'A'},{key:'b',name:'B'},{key:'c',name:'C'}];
 const m=OV.createRowMotion();
 let s=m.update(rows,0);
 assert.deepEqual(Object.keys(s.rows).sort(),['a','b','c']);
 assert.equal(s.rows.b.slot,1);assert.equal(s.rows.b.alpha,1);assert.equal(s.ghosts.length,0);
 const t=1000;
 s=m.update([{key:'b',name:'B'},{key:'c',name:'C'},{key:'d',name:'D'}],t);
 assert.equal(s.rows.b.slot,1,'moves start from the old slot');
 assert.equal(s.rows.d.alpha,0);
 assert.deepEqual(s.ghosts.map(g=>[g.row.key,g.slot,g.alpha]),[['a',0,1]]);
 s=m.update([{key:'b',name:'B'},{key:'c',name:'C'},{key:'d',name:'D'}],t+180);
 assert.ok(Math.abs(s.rows.b.slot-0.125)<1e-9);
 assert.ok(Math.abs(s.rows.c.slot-1.125)<1e-9);
 assert.ok(Math.abs(s.rows.d.alpha-(180/220))<1e-9);
 assert.ok(Math.abs(s.ghosts[0].alpha-(1-180/220))<1e-9);
 s=m.update(rows,t+200);
 assert.ok(!s.ghosts.some(g=>g.row.key==='a'),'re-entering row cancels its ghost');
 assert.ok(s.ghosts.some(g=>g.row.key==='d'),'removed row exits with a ghost');
 s=m.update(rows,t+800);
 assert.equal(s.ghosts.length,0);
 assert.equal(s.rows.a.slot,0);assert.equal(s.rows.a.alpha,1);
 const m2=OV.createRowMotion();
 m2.update([{key:'a'},{key:'b'}],0);
 m2.update([{key:'b'},{key:'a'}],900);
 const moving=m2.snapshot(1080);
 assert.ok(Math.abs(moving.rows.a.slot-0.875)<1e-9);assert.ok(Math.abs(moving.rows.b.slot-0.125)<1e-9);
 const retarget=m2.update([{key:'a'},{key:'b'}],1080);
 assert.ok(Math.abs(retarget.rows.a.slot-0.875)<1e-9,'retarget does not jump');
 assert.ok(Math.abs(retarget.rows.b.slot-0.125)<1e-9);
 const settled=m2.snapshot(1440);
 assert.equal(settled.rows.a.slot,0);assert.equal(settled.rows.b.slot,1);
 const m3=OV.createRowMotion();
 m3.update([{key:'a'},{key:'b'}],500);
 const rewound=m3.update([{key:'b'},{key:'a'}],100);
 assert.equal(rewound.rows.b.slot,0);assert.equal(rewound.rows.a.slot,1);assert.equal(rewound.ghosts.length,0);
 const flag={reducedMotion:false};
 const m4=OV.createRowMotion(flag);
 m4.update([{key:'a'},{key:'b'}],0);
 flag.reducedMotion=true;
 const instant=m4.update([{key:'b'},{key:'a'},{key:'c'}],1000);
 assert.equal(instant.rows.b.slot,0);assert.equal(instant.rows.a.slot,1);assert.equal(instant.rows.c.slot,2);
 assert.equal(instant.rows.c.alpha,1);assert.equal(instant.ghosts.length,0);
 const reduced=OV.createRowMotion({reducedMotion:true});
 reduced.update([{key:'a'},{key:'b'}],0);
 const r=reduced.update([{key:'b'},{key:'a'},{key:'c'}],1000);
 assert.equal(r.rows.c.alpha,1);assert.equal(r.ghosts.length,0);
 const dup=OV.createRowMotion();
 const d=dup.update([{key:'a',name:'first'},{key:'a',name:'second'}],0);
 assert.equal(dup.size,1);assert.deepEqual(Object.keys(d.rows),['a']);
 assert.equal(OV.rowKey({key:'opaque'},5),'opaque');
 assert.equal(OV.rowKey({name:'Alice'},0),'Alice');
 assert.equal(OV.rowKey({pos:3},0),'row:3');
 assert.equal(OV.rowKey({},2),'row:2');
 assert.equal(OV.rowKey(null,0),'row:0');
 assert.equal(OV.prefersReducedMotion({matchMedia:q=>({matches:q.indexOf('reduce')>=0})}),true);
 assert.equal(OV.prefersReducedMotion({matchMedia:()=>({matches:false})}),false);
 assert.equal(OV.prefersReducedMotion({matchMedia(){throw new Error('no');}}),false);
 assert.equal(OV.prefersReducedMotion(null),false);
});
test('overlay renderer draws row motion and ghosts inside the clipped rows viewport',()=>{
 const settings=OV.normalizeSettings({preset:'broadcast',columns:{pos:true,name:true,laps:true,last:true,best:true,gap:true,total:false,status:true}});
 const state={mode:'quick',status:'live',name:'Final',track:{name:'Track'},target:{type:'laps',value:5},elapsed_ms:1000,rows:[
  {key:'a',pos:1,name:'Alpha',laps:2,best_ms:10000,last_lap_ms:10200,gap_ms:0,status:'LIVE'},
  {key:'b',pos:2,name:'Bravo',laps:2,best_ms:10300,last_lap_ms:10400,gap_ms:300,status:'LIVE'},
 ],motion:{rows:{a:{slot:1,alpha:0.5},b:{slot:0,alpha:1}},ghosts:[{row:{key:'old',pos:3,name:'Ghost',laps:1,best_ms:11000},slot:1,alpha:0.25}]}};
 const {ctx,calls}=canvasStub();
 const layout=OV.render(ctx,settings,state,{background:OV.GREEN,motion:state.motion});
 const byText=t=>calls.text.filter(x=>x.text===t);
 assert.equal(byText('Alpha')[0].alpha,0.5);
 assert.equal(byText('Bravo')[0].alpha,1);
 assert.equal(byText('Ghost')[0].alpha,0.25);
 const rowsTop=layout.y+layout.headerH+layout.colH;
 assert.ok(calls.rects.some(r=>r[0]===layout.x&&r[1]===rowsTop&&r[2]===layout.w&&Math.abs(r[3]-layout.shown*layout.rowH)<1e-9),'row motion is clipped to the rows area');
 assert.ok(calls.saves>=2&&calls.restores>=2);
 assert.ok(calls.clips>=2);
 const order=['Bravo','Alpha'].map(n=>calls.text.findIndex(x=>x.text===n));
 assert.ok(order[0]>=0&&order[0]<order[1],'animated slot order controls drawing order');
 const plain=canvasStub();
 OV.render(plain.ctx,settings,state,{background:OV.GREEN,motion:false});
 assert.equal(plain.calls.text.filter(x=>x.text==='Ghost').length,0,'motion:false hides ghosts even if state carries motion');
 const alphaA=plain.calls.text.filter(x=>x.text==='Alpha')[0];
 assert.equal(alphaA.alpha,1);
 assert.ok(plain.calls.text.findIndex(x=>x.text==='Alpha')<plain.calls.text.findIndex(x=>x.text==='Bravo'),'static order follows row order');
});
test('overlay preview rotates sample rows with motion and falls back to static when reduced motion is requested',()=>{
 const client=fs.readFileSync(path.join(root,'overlay-client.js'),'utf8');
 const consts=client.slice(client.indexOf('const PREVIEW_SWAP_MS'),client.indexOf('function previewRows'));
 const c={};vm.createContext(c);vm.runInContext(consts+'\n'+functionText(client,'previewRows'),c);
 const sample=OV.samplePayload('id');
 const base=c.previewRows(sample,0,false);
 assert.deepEqual(base.map(r=>r.key),['sample-1','sample-2','sample-3','sample-4','sample-5','sample-6']);
 assert.deepEqual(c.previewRows(sample,4199,false).map(r=>r.key),base.map(r=>r.key));
 const rotated=c.previewRows(sample,4200,false);
 assert.deepEqual(rotated.map(r=>r.key),['sample-3','sample-4','sample-5','sample-6','sample-1','sample-2']);
 assert.deepEqual(rotated.map(r=>r.pos),[1,2,3,4,5,6]);
 assert.deepEqual(c.previewRows(sample,4200,true).map(r=>r.key),base.map(r=>r.key),'reduced motion never rotates');
 assert.deepEqual(c.previewRows(sample,25200,false).map(r=>r.key),base.map(r=>r.key),'rotation wraps back to the start');
 const calls=[];
 const draw={reduced:false};
 const fakeOV=Object.assign({},OV,{prefersReducedMotion:()=>draw.reduced,
  render:(ctx,settings,stateArg,opts)=>{calls.push({state:stateArg,opts});return {w:1200};}});
 const state={settings:{preset:'broadcast'},language:'id',previewCtx:{},previewSample:OV.samplePayload('id'),previewTracker:null};
 const hooks={state,overlayModule:()=>fakeOV,$:()=>null};
 hooks.$=id=>id==='ovPreviewCanvas'?{getContext:()=>({})}:null;
 vm.createContext(hooks);
 vm.runInContext(consts+'\n'+functionText(client,'previewRows')+functionText(client,'ensurePreviewSample')+functionText(client,'drawPreview'),hooks);
 hooks.drawPreview(0);
 assert.equal(calls.length,1);
 assert.equal(calls[0].opts.background,OV.GREEN);
 assert.equal('fullWidth' in calls[0].opts,false,'preview keeps the capped panel width');
 assert.ok(calls[0].opts.motion&&calls[0].opts.motion.rows['sample-1'],'tracker produces motion metadata');
 assert.equal(calls[0].state.rows[0].key,'sample-1');
 hooks.drawPreview(4200);
 assert.deepEqual(calls[1].state.rows.map(r=>r.key),['sample-3','sample-4','sample-5','sample-6','sample-1','sample-2']);
 assert.equal(calls[1].opts.motion.rows['sample-3'].slot,2,'new order starts from the old slot');
 hooks.drawPreview(4380);
 assert.ok(Math.abs(calls[2].opts.motion.rows['sample-3'].slot-0.25)<1e-9,'mid-move slot interpolates');
 assert.ok(state.previewTracker,'tracker retained across frames');
 draw.reduced=true;
 hooks.drawPreview(4380);
 assert.equal(state.previewTracker,null,'reduced motion drops the tracker');
 assert.equal(calls[3].opts.motion,false);
 assert.deepEqual(calls[3].state.rows.map(r=>r.key),base.map(r=>r.key));
});
test('Layar Live and the MP4 renderer pass full-width and deterministic motion wiring',()=>{
 const live=fs.readFileSync(path.join(root,'live.js'),'utf8');
 assert.match(live,/fullWidth:\s*true/);
 assert.match(live,/motion:\s*motion/);
 assert.match(live,/reducedMotion\(\)\{\s*return OV\.prefersReducedMotion\(\);\s*\}/);
 assert.match(live,/rowMotion\.update\(state\.rows,\s*nowMs\)/);
 assert.match(live,/rowMotion\.reset\(state\.rows,\s*nowMs\)/);
 const render=fs.readFileSync(path.join(root,'overlay-render.js'),'utf8');
 assert.match(render,/motion:\s*frameState\.motion/);
 assert.doesNotMatch(render,/prefersReducedMotion|reduced-motion/,'MP4 motion ignores OS motion prefs so output is reproducible');
 assert.match(render,/stateAt\(script\.timeline \|\| \{\},\s*tMs\)/);
 const html=fs.readFileSync(path.join(root,'live.html'),'utf8');
 assert.match(html,/overlay-canvas\.js/);assert.match(html,/live\.js/);
});

/* ============================================================================
   Leaderboard flicker / keyed DOM regressions
   ========================================================================== */
test('Quick Race leaderboard reuses keyed row nodes and skips DOM writes when nothing changed',async()=>{
 const a=lapRow({uid:'a',no:1,nick:'Alpha',name:'Alpha',transponder:11,pos:1,n_lap:3,terakhir_ms:10100,best_ms:10000,gap_leader:null,gap_previous:null});
 const b=lapRow({uid:'b',no:2,nick:'Bravo',name:'Bravo',transponder:22,pos:2,n_lap:3,terakhir_ms:10200,best_ms:10100,gap_leader:{ms:200},gap_previous:{ms:200}});
 const c=lapRow({uid:'c',no:3,nick:'Charlie',name:'Charlie',transponder:33,pos:3,n_lap:3,terakhir_ms:10300,best_ms:10200,gap_leader:{ms:400},gap_previous:{ms:200}});
 const cfg={name:'Final',nama:'Final',target:'laps',value:10,start_mode:'grid',rank:'position',cd:5,sound:1};
 const h=appHarness({status:'live',session_id:'qr-keyed',cfg,klasemen:[a,b,c]},{reducedMotion:false});
 for(let i=0;i<12;i++)await settle();
 const body=h.nodes.get('boardBody');
 assert.equal(body.__children.length,3);
 const [ra,rb,rc]=body.__children;
 assert.deepEqual(body.__children.map(r=>r.dataset.uid),['a','b','c']);
 assert.ok(ra.classList.contains('row-enter'),'new rows animate in when motion is allowed');
 let replaceCalls=0;
 const originalReplace=body.replaceChildren.bind(body);
 body.replaceChildren=(...kids)=>{replaceCalls++;return originalReplace(...kids);};
 const anim=[];
 [ra,rb,rc].forEach(row=>{row.animate=(...args)=>anim.push([row.dataset.uid,args]);});
 ra.__html='SENTINEL';
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll);
 await poll.fn();await settle();
 assert.equal(replaceCalls,0,'unchanged snapshot does not touch DOM order');
 assert.deepEqual(body.__children,[ra,rb,rc]);
 assert.equal(ra.__html,'SENTINEL','unchanged row HTML was not rewritten');
 const now=h.getRace();
 now.klasemen=[a,{...b,n_lap:6,terakhir_ms:9800,best_ms:9800,total_ms:52000},c];
 await poll.fn();await settle();
 assert.equal(replaceCalls,0);
 assert.deepEqual(body.__children,[ra,rb,rc]);
 assert.equal(ra.__html,'SENTINEL');
 assert.match(rb.__html,/9\.800/);
 assert.ok(rb.classList.contains('lap-flash'),'new lap flashes in place on the same node');
 [ra,rb,rc].forEach(row=>{row.getBoundingClientRect=()=>({top:body.__children.indexOf(row)*60});});
 now.klasemen=[{...b,pos:1,n_lap:6,terakhir_ms:9800,best_ms:9800},{...a,pos:2},{...c,pos:3}];
 await poll.fn();await settle();
 assert.equal(replaceCalls,1,'order change reuses rows through replaceChildren');
 assert.deepEqual(body.__children,[rb,ra,rc]);
 assert.equal(new Set(body.querySelectorAll('.row')).size,3,'no duplicate nodes');
 assert.deepEqual(anim.map(x=>x[0]),['b','a']);
 assert.match(anim[0][1][0][0].transform,/translateY\(60px\)/);
 assert.match(anim[1][1][0][0].transform,/translateY\(-60px\)/);
});
test('Event Timing board and log patch keyed nodes in place with FLIP motion and reduced-motion fallback',()=>{
 const timers=[];
 const logState={html:'<table>0</table>'};
 const mk=reduced=>{
  const nodes={evLog:element('div'),evLogN:element('span')};
  const DATA={eventStageLaps:{st:[{id:1},{id:2}]},eventLapWarnings:{st:[]},eventCurrent:{id:'ev'}};
  const ctx=pure(['patchEventTimingBoard','patchEventTimingLog','eventTimingLogCount','setEvRowAttr'],{
   DATA,sesi:{log:[]},board:null,$:id=>nodes[id]||null,logState,
   towerRowHtml:(p,i)=>`<b>${p.uid}:${p.pos||i+1}:${p.best_ms==null?'':p.best_ms}</b>`,
   rectTop:row=>Math.max(0,ctx.board.__children.indexOf(row))*60,
   reducedMotion:()=>reduced,document:{createElement:tag=>element(tag)},
   setTimeout:(fn,ms)=>{timers.push({fn,ms});return timers.length;},
   eventTimingLog:()=>logState.html,
  });
  ctx.nodes=nodes;
  return ctx;
 };
 const c=mk(false);
 const board=element('div');c.board=board;
 const rows=[
  {uid:'e1',pos:1,best_ms:10000,_stored:true,nick:'Alpha',name:'Alpha',transponder:11,n_lap:2,total_ms:20000},
  {uid:'e2',pos:2,best_ms:10100,_stored:true,nick:'Bravo',name:'Bravo',transponder:22,n_lap:2,total_ms:20200}];
 c.patchEventTimingBoard(board,{id:'st'},rows,true);
 assert.equal(board.__children.length,2);
 const [r1,r2]=board.__children;
 assert.equal(r1.getAttribute('data-ev-sesi-entry'),'e1');
 assert.equal(r1.getAttribute('role'),'button');
 assert.equal(r1.getAttribute('tabindex'),'0');
 assert.match(r1.className,/row-enter/);assert.match(r2.className,/row-enter/);
 assert.equal(timers.length,2);
 timers.splice(0).forEach(t=>t.fn());
 assert.equal(r1.className,'tower-row row');
 let replaces=0;const origReplace=board.replaceChildren.bind(board);
 board.replaceChildren=(...kids)=>{replaces++;return origReplace(...kids);};
 const anim=[];
 [r1,r2].forEach(r=>{r.animate=(...args)=>anim.push([r,args]);});
 r2.__html='SENTINEL';
 c.patchEventTimingBoard(board,{id:'st'},[{...rows[0],best_ms:9900},rows[1]],true);
 assert.equal(replaces,0);
 assert.deepEqual(board.__children,[r1,r2]);
 assert.match(r1.__html,/e1:1:9900/);
 assert.equal(r2.__html,'SENTINEL','unchanged row html untouched');
 assert.doesNotMatch(r1.className,/row-enter/);
 assert.equal(anim.length,0);
 c.patchEventTimingBoard(board,{id:'st'},[{...rows[0],best_ms:9800,_stored:false},{...rows[1],best_ms:9700,_stored:false}],false);
 assert.equal(r1.hasAttribute('role'),false,'live rows drop stored-detail attributes');
 assert.equal(r1.hasAttribute('tabindex'),false);
 assert.equal(replaces,0);
 c.patchEventTimingBoard(board,{id:'st'},[{...rows[1],pos:1},{...rows[0],pos:2}],true);
 assert.equal(replaces,1);
 assert.deepEqual(board.__children,[r2,r1]);
 assert.deepEqual(anim.map(x=>x[0]),[r2,r1]);
 assert.match(anim[0][1][0][0].transform,/translateY\(60px\)/);
 assert.match(anim[1][1][0][0].transform,/translateY\(-60px\)/);
 const reduced=mk(true);
 const rboard=element('div');reduced.board=rboard;
 const rrows=[{uid:'e1',pos:1,best_ms:10000,nick:'Alpha'},{uid:'e2',pos:2,best_ms:10100,nick:'Bravo'}];
 reduced.patchEventTimingBoard(rboard,{id:'st'},rrows,false);
 assert.equal(timers.length,0,'reduced motion schedules no timers');
 rboard.__children.forEach(r=>assert.equal(r.className,'tower-row row'));
 const ranim=[];rboard.__children.forEach(r=>{r.animate=(...a)=>ranim.push(a);});
 reduced.patchEventTimingBoard(rboard,{id:'st'},[rrows[1],rrows[0]],false);
 assert.equal(rboard.__children.length,2);
 assert.equal(ranim.length,0,'reduced motion skips FLIP animations');
 const log=c.nodes.evLog,logN=c.nodes.evLogN;
 let logWrites=0;
 Object.defineProperty(log,'innerHTML',{configurable:true,get(){return this.__html||'';},set(v){logWrites++;this.__html=String(v);}});
 c.sesi.log=[{nama:'Alpha'}];
 c.patchEventTimingLog({id:'st'},true);
 assert.equal(logWrites,1);
 assert.equal(log.__html,'<table>0</table>');
 assert.equal(log.dataset.sig,'1');
 assert.equal(logN.textContent,'1 lintasan');
 c.patchEventTimingLog({id:'st'},true);
 assert.equal(logWrites,1,'unchanged log HTML is not rewritten');
 logState.html='<table>1</table>';
 c.sesi.log.push({nama:'Bravo'});
 c.patchEventTimingLog({id:'st'},true);
 assert.equal(logWrites,2);
 assert.equal(logN.textContent,'2 lintasan');
 c.sesi.log.push({nama:'Charlie'});
 c.patchEventTimingLog({id:'st'},false);
 assert.equal(logN.textContent,'2 lintasan','inactive stage counts stored laps');
});
test('Event Timing tab keeps the console shell and reuses keyed rows and log on live polls',async()=>{
 const entries=[{id:'e1',class_id:'c1',name:'Driver One',nick:'Irul',transponder:'101',status:'checked_in'},
  {id:'e2',class_id:'c1',name:'Driver Two',nick:'Budi',transponder:'102',status:'checked_in'}];
 const event={id:'ev-patch',name:'Patch Event',status:'running',results_state:'live',
  classes:[{id:'c1',name:'1/10 Buggy'}],entries,
  format:{phases:[{id:'f-phase',kind:'final',name:'Final',enabled:true,sessions:1,groups:{count:1,min:1},points:{winner:0,dnq_mode:'last'},drop:{worst:0},seed:{tiebreak:['best_finish']},rank:'result',start_mode:'grid',stagger_gap_ms:10000,bump_up:{enabled:false}}]},
  stages:[{id:'st-live',phase_id:'f-phase',kind:'final',round:1,group:'A',sequence:1,class_id:'c1',name:'Final A',status:'active',entry_ids:['e1','e2']}]};
 const row1=lapRow({uid:'e1',no:1,nick:'Irul',name:'Driver One',transponder:101,pos:1,n_lap:3,terakhir_ms:10100,best_ms:10000,total_ms:30300,gap_leader:null,gap_previous:null,consistency:100,result_status:'LIVE',classification:''});
 const row2=lapRow({uid:'e2',no:2,nick:'Budi',name:'Driver Two',transponder:102,pos:2,n_lap:3,terakhir_ms:10200,best_ms:10100,total_ms:30500,gap_leader:{ms:200},gap_previous:{ms:200},consistency:99,result_status:'LIVE',classification:''});
 const cfg={name:'Final',nama:'Final',target:'laps',value:10,start_mode:'grid',rank:'result',cd:5,sound:1};
 const logEntry={nama:'Irul',transponder:101,lap:1,status:'lap',rssi:-25,hit_count:6,dur_us:90000,decoder_timecode:1234};
 const source=quick.replace(/\}\)\(\);\s*$/,'window.__EV_PATCH__={DATA,renderEventTiming,tickEventTimingClock,get sesi(){return sesi;}};\n})();');
 const activeEvent={event_id:'ev-patch',stage_id:'st-live'};
 const h=appHarness({status:'live',session_id:'ev-sess',cfg,klasemen:[row1,row2],log:[logEntry]},{source,reducedMotion:false,activeEvent});
 for(let i=0;i<12;i++)await settle();
 const api=h.context.window.__EV_PATCH__;
 Object.assign(api.DATA,{eventCurrent:event,activeEvent:{...activeEvent},
  eventTab:'timing',eventTimingStage:'st-live',eventTimingRenderKey:'',eventTimingShellKey:'',
  eventResults:[],eventStandings:[],eventQualifying:[],eventStageLaps:{},eventLapWarnings:{},eventLapCanCorrect:{},eventLapReason:{}});
 const host=h.nodes.get('eventTab-timing');
 let hostWrites=0;
 Object.defineProperty(host,'innerHTML',{configurable:true,get(){return this.__html||'';},set(v){hostWrites++;this.__html=String(v);}});
 api.renderEventTiming(true);
 assert.equal(hostWrites,1);
 assert.match(host.__html,/id="evBoard"/);
 const board=element('div'),log=element('div'),logN=element('span');
 let replaces=0;const origReplace=board.replaceChildren.bind(board);
 board.replaceChildren=(...kids)=>{replaces++;return origReplace(...kids);};
 h.nodes.set('evBoard',board);h.nodes.set('evLog',log);h.nodes.set('evLogN',logN);
 api.renderEventTiming(true);
 assert.equal(hostWrites,1,'same shell is patched, not rebuilt');
 assert.equal(board.__children.length,2);
 assert.deepEqual(board.__children.map(r=>r.__evKey),['e1','e2']);
 assert.ok(board.__children.every(r=>r.className.includes('row-enter')));
 assert.equal(logN.textContent,'1 lintasan');
 let logWrites=0;Object.defineProperty(log,'innerHTML',{configurable:true,get(){return this.__html||'';},set(v){logWrites++;this.__html=String(v);}});
 const [r1,r2]=board.__children;
 r2.__html='SENTINEL';
 const poll=h.intervals.find(x=>x.ms===300);assert.ok(poll);
 h.getRace().klasemen=[{...row1,best_ms:9500,terakhir_ms:9500},{...row2}];
 await poll.fn();await settle();
 assert.equal(hostWrites,1,'live value update does not rebuild the timing shell');
 assert.equal(replaces,1);
 assert.deepEqual(board.__children,[r1,r2]);
 assert.match(r1.__html,/9\.500/);
 assert.equal(r2.__html,'SENTINEL');
 assert.equal(logWrites,0,'unchanged passing log is not rewritten');
 r1.__html='KEEP';
 h.getRace().log=[logEntry,{...logEntry,nama:'Budi',transponder:102,lap:2}];
 await poll.fn();await settle();
 assert.equal(hostWrites,1);
 assert.equal(replaces,1);
 assert.equal(r1.__html,'KEEP','unchanged board rows are untouched when only the log changes');
 assert.equal(logWrites,1);
 assert.equal(logN.textContent,'2 lintasan');
 assert.match(log.__html,/Budi/);
 const anim=[];
 [r1,r2].forEach(r=>{r.animate=(...args)=>anim.push([r,args]);r.getBoundingClientRect=()=>({top:board.__children.indexOf(r)*60});});
 h.getRace().klasemen=[{...row2,pos:1,gap_leader:null},{...row1,pos:2,gap_leader:{ms:200}}];
 await poll.fn();await settle();
 assert.equal(hostWrites,1);
 assert.equal(replaces,2);
 assert.deepEqual(board.__children,[r2,r1]);
 assert.deepEqual(anim.map(x=>x[0]),[r2,r1]);
 assert.match(anim[0][1][0][0].transform,/translateY\(60px\)/);
 assert.match(anim[1][1][0][0].transform,/translateY\(-60px\)/);
});

/* ============================================================================
   Finalized Event metadata editing + TTS rate cap UI
   ========================================================================== */
test('finalized Event setup keeps only metadata editable while archived Events stay fully locked',()=>{
 const setup=()=>{
  const node=element('div');
  const DATA={eventCurrent:null,activeEvent:null,eventDirty:false,classes:[],track:[],championships:[{id:'champ-1',name:'Series'}]};
  const p=pure(['eventFinal','eventLocked','eventMetadataOnly','eventLockedMessage','renderEventSetup'],{
   DATA,eventActiveEntries:e=>(e.entries||[]),
   eventFormatPreview:()=>'',eventTemplateCards:()=>'',
   renderEventPhase:(event,phase,index,lock)=>`<div class="phase-stub" data-lock="${lock?1:0}">${phase.name}</div>`,
   evHelp:()=>'',
   esc:s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
   $:id=>id==='eventTab-setup'?node:{classList:{add(){},remove(){}},textContent:''},
  });
  return {p,DATA,html:()=>node.innerHTML};
 };
 const base={id:'ev-final',name:'Final Round',date:'2027-01-02',status:'completed',results_state:'final',published_at:100,
  track:{local_id:'t1',name:'Track',location:{city:'Bandung'}},classes:[{id:'c1',name:'Buggy'}],
  entries:[{id:'e1',class_id:'c1',status:'checked_in'}],
  championship_id:'champ-1',flyer_url:'https://cdn.example.test/flyer.png',
  format:{phases:[{id:'p1',kind:'final',name:'Final',enabled:true}]},stages:[{id:'s1',class_id:'c1'}]};
 const a=setup();a.DATA.eventCurrent={...base};a.p.renderEventSetup();const finalHtml=a.html();
 const tag=(html,re)=>{const m=html.match(re);assert.ok(m,'tag not found: '+re);return m[0];};
 const finalName=tag(finalHtml,/<input id="eventNameInput"[^>]*>/);
 assert.doesNotMatch(finalName,/disabled/,'final name stays editable');
 assert.match(finalName,/value="Final Round"/);
 const finalDate=tag(finalHtml,/<input type="date"[^>]*data-evt="date"[^>]*>/);
 assert.doesNotMatch(finalDate,/disabled/,'final date stays editable');
 const finalChamp=tag(finalHtml,/<select[^>]*data-evt="championship_id"[^>]*>/);
 assert.doesNotMatch(finalChamp,/disabled/,'final Championship link stays editable');
 const finalTrack=tag(finalHtml,/<select[^>]*data-evt="track\.local_id"[^>]*>/);
 assert.match(finalTrack,/disabled/,'track stays locked after finalization');
 const finalFlyer=tag(finalHtml,/<input type="file" id="eventFlyerInput"[^>]*>/);
 assert.doesNotMatch(finalFlyer,/disabled/,'final flyer stays editable');
 assert.match(finalHtml,/data-ev-flyer-remove>Hapus flyer</);
 assert.match(finalHtml,/class="phase-stub" data-lock="1"/,'format phases stay locked');
 assert.match(finalHtml,/Simpan metadata<\/button>/);
 assert.doesNotMatch(finalHtml,/Simpan setup<\/button>/);
 assert.match(finalHtml,/Event sudah final\. Hasil dan pengaturan lomba terkunci; hanya nama, tanggal, Championship, dan flyer yang dapat diubah\./);
 assert.doesNotMatch(finalHtml,/Seluruh setup dan peserta dikunci/);
 const d=setup();d.DATA.eventCurrent={...base,published_at:null,results_state:'live',status:'draft'};d.p.renderEventSetup();const draftHtml=d.html();
 assert.doesNotMatch(tag(draftHtml,/<input id="eventNameInput"[^>]*>/),/disabled/);
 assert.doesNotMatch(tag(draftHtml,/<select[^>]*data-evt="track\.local_id"[^>]*>/),/disabled/);
 assert.doesNotMatch(tag(draftHtml,/<select[^>]*data-evt="championship_id"[^>]*>/),/disabled/);
 assert.match(draftHtml,/class="phase-stub" data-lock="0"/);
 assert.match(draftHtml,/Simpan setup<\/button>/);
 assert.doesNotMatch(draftHtml,/Event sudah final\./);
 const r=setup();r.DATA.eventCurrent={...base,archived_at:1700000000};r.p.renderEventSetup();const archHtml=r.html();
 for(const re of [/<input id="eventNameInput"[^>]*>/,/<input type="date"[^>]*data-evt="date"[^>]*>/,/<select[^>]*data-evt="championship_id"[^>]*>/,/<select[^>]*data-evt="track\.local_id"[^>]*>/,/<input type="file" id="eventFlyerInput"[^>]*>/])
  assert.match(tag(archHtml,re),/disabled/,'archived metadata stays locked: '+re);
 assert.doesNotMatch(archHtml,/data-ev-save/);
 assert.doesNotMatch(archHtml,/data-ev-flyer-remove/);
 assert.match(archHtml,/data-lock="1"/);
 assert.match(archHtml,/Seluruh setup dan peserta dikunci/);
 assert.match(archHtml,/Event diarsipkan/);
});
test('saveEventDraft posts only whitelisted metadata for final Events and keeps archived Events locked',async()=>{
 const calls=[],toasts=[];
 const finalEvent={id:'ev-final',name:'Final Round',date:'2027-01-02',status:'completed',results_state:'final',published_at:100,
  flyer_url:'https://cdn.example.test/flyer.png',championship_id:'champ-1',
  track:{local_id:'t1',name:'Track'},entries:[{id:'e1'}],format:{phases:[]},stages:[{id:'s1'}],stale:'should not be sent'};
 const DATA={eventCurrent:{...finalEvent},eventDirty:true,eventBusy:false,failNext:false};
 const p=pure(['eventFinal','eventLocked','eventMetadataOnly','eventLockedMessage','saveEventDraft'],{
  DATA,
  api:async(url,body)=>{
   if(DATA.failNext)throw new Error('Event sudah dipublikasikan');
   calls.push([url,JSON.parse(JSON.stringify(body))]);
   if(url==='/api/event/metadata')return {ok:true,event:{...DATA.eventCurrent,...body}};
   return {ok:true,event:{...body.event}};
  },
  cloneEvent:e=>JSON.parse(JSON.stringify(e)),
  muatEventList:async()=>{},updateEventHeader(){},renderEventTabContent(){},
  toast:m=>toasts.push(m),gagal(e){throw e;},
  $:()=>({textContent:'',classList:{add(){},remove(){}}}),
 });
 assert.equal(p.eventMetadataOnly(DATA.eventCurrent),true);
 assert.equal(p.eventLocked(DATA.eventCurrent),true);
 assert.equal(await p.saveEventDraft(false),true);
 assert.equal(calls.length,1);
 assert.equal(calls[0][0],'/api/event/metadata');
 assert.deepEqual(calls[0][1],{event_id:'ev-final',name:'Final Round',date:'2027-01-02',
  flyer_url:'https://cdn.example.test/flyer.png',championship_id:'champ-1'});
 for(const forbidden of ['track','entries','format','stages','stale','results_state','published_at','status'])
  assert.equal(forbidden in calls[0][1],false,forbidden+' is not sent to the metadata endpoint');
 assert.equal(DATA.eventDirty,false);
 assert.equal(toasts[0],'Metadata Event disimpan');
 DATA.eventDirty=true;DATA.eventCurrent={...finalEvent,flyer_url:null,championship_id:null};
 calls.length=0;toasts.length=0;
 assert.equal(await p.saveEventDraft(true),true);
 assert.deepEqual(calls[0][1],{event_id:'ev-final',name:'Final Round',date:'2027-01-02',flyer_url:null,championship_id:null});
 assert.equal(toasts.length,0,'silent save shows no toast');
 DATA.eventDirty=true;DATA.eventCurrent={...finalEvent,published_at:null,results_state:'live',status:'draft'};
 calls.length=0;toasts.length=0;
 assert.equal(await p.saveEventDraft(false),true);
 assert.equal(calls[0][0],'/api/event/save');
 assert.equal(calls[0][1].event.id,'ev-final');
 assert.equal(calls[0][1].event.track.local_id,'t1');
 assert.equal(toasts[0],'Setup Event disimpan');
 DATA.eventDirty=true;DATA.eventCurrent={...finalEvent,archived_at:1700000000};
 calls.length=0;toasts.length=0;
 assert.equal(await p.saveEventDraft(false),false);
 assert.equal(calls.length,0,'archived Event never posts metadata or setup');
 assert.match(toasts[0],/diarsipkan/);
 DATA.eventCurrent={...finalEvent};DATA.eventDirty=true;DATA.eventBusy=false;DATA.failNext=true;
 await assert.rejects(()=>p.saveEventDraft(false),/dipublikasikan/);
 assert.equal(DATA.eventDirty,true,'failed metadata save keeps the dirty flag');
 assert.equal(DATA.eventBusy,false);
});
