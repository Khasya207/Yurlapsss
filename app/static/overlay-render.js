/* ============================================================================
   Hidden post-race overlay renderer (v2).
   ----------------------------------------------------------------------------
   Runs inside a hidden Electron BrowserWindow or a hidden browser iframe.
   1. polls /api/overlay/job/<id>/script until the backend has prepared the TTS
      audio track and published the render script,
   2. draws every frame on a 1920x1080 canvas with YurLapsOverlay,
   3. encodes H.264 Annex-B with WebCodecs VideoEncoder and POSTs raw chunks
      back to /api/overlay/job/<id>/video,
   4. reports progress and finalizes (or fails) the job.

   The backend muxes the Annex-B stream + AAC TTS audio into an MP4 with the
   bundled ffmpeg.  No network upload ever happens here.
   ========================================================================== */
(function(){
'use strict';

const WIDTH = 1920;
const HEIGHT = 1080;
const FPS = 30;
const state = {
  jobId:'', state:'starting', done:false, progress:0, total:0, error:'',
  reason:''
};
window.yurlapsRender = state;

const params = new URLSearchParams(String(window.location.search || ''));
const jobId = String(params.get('job') || '').trim();
state.jobId = jobId;

const canvas = document.getElementById('ovRenderCanvas');
const ctx = canvas ? canvas.getContext('2d', {alpha:false}) : null;

function authReady(){
  const auth = window.YurLapsAuth;
  if(auth && auth.ready && typeof auth.ready.then === 'function')
    return Promise.resolve(auth.ready).catch(() => {});
  return Promise.resolve();
}

async function request(path, options){
  const response = await fetch(path, Object.assign({credentials:'same-origin'}, options || {}));
  let data = null;
  try { data = await response.json(); } catch (_) { data = null; }
  if(!response.ok || (data && data.ok === false)){
    throw new Error((data && data.error) || ('Permintaan gagal (HTTP ' + response.status + ')'));
  }
  return data || {};
}

function jobPath(suffix){
  return '/api/overlay/job/' + encodeURIComponent(jobId) + suffix;
}

function notifyDone(error){
  if(state.done) return;
  state.done = true;
  state.error = String(error || '');
  state.state = state.error ? 'error' : 'done';
  try {
    const shell = window.yurlapsShell;
    if(shell && typeof shell.overlayDone === 'function'){
      shell.overlayDone({jobId:jobId, error:state.error});
    }
  } catch (_) {}
  // Browser iframe fallback: tell the parent page the job is finished so it
  // can remove the hidden iframe and refresh any visible overlay widgets.
  try {
    if(window.parent && window.parent !== window){
      window.parent.postMessage({type:'yurlaps:overlay-done', jobId:jobId, error:state.error},
        window.location.origin || '*');
    }
  } catch (_) {}
}

async function reportFail(message){
  const text = String(message || 'Render overlay gagal').slice(0, 480);
  try {
    await request(jobPath('/fail'), {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({error:text})
    });
  } catch (_) {}
  notifyDone(text);
}

function sleep(ms){ return new Promise(resolve => setTimeout(resolve, ms)); }

function yieldToEventLoop(){
  return new Promise(resolve => setTimeout(resolve, 0));
}

async function waitForScript(){
  let networkErrors = 0;
  while(true){
    let data;
    try {
      data = await request(jobPath('/script'));
      networkErrors = 0;
    } catch (err) {
      networkErrors += 1;
      if(networkErrors >= 20) throw err;
      await sleep(400);
      continue;
    }
    if(data.ready && data.script) return data.script;
    const jobState = String(data.state || '');
    if(jobState === 'error'){
      throw new Error(data.error || 'Render overlay gagal disiapkan');
    }
    if(jobState === 'ready') throw new Error('Job render sudah selesai');
    state.state = 'waiting';
    if(data.progress != null) state.progress = Number(data.progress) || 0;
    await sleep(220);
  }
}

async function pickEncoderConfig(){
  if(typeof window.VideoEncoder === 'undefined' || typeof window.VideoFrame === 'undefined'){
    throw new Error('Browser ini tidak mendukung encoder video H.264 (WebCodecs). '
      + 'Gunakan YurLaps desktop atau Chrome/Edge terbaru.');
  }
  const base = {
    width:WIDTH, height:HEIGHT, bitrate:6_000_000, framerate:FPS,
    latencyMode:'quality', avc:{format:'annexb'},
    hardwareAcceleration:'no-preference'
  };
  const codecs = ['avc1.640028', 'avc1.4d0028', 'avc1.420028', 'avc1.640020', 'avc1.4d0020'];
  const candidates = codecs.map(codec => Object.assign({codec:codec}, base));
  if(typeof window.VideoEncoder.isConfigSupported === 'function'){
    for(const config of candidates){
      try {
        const result = await window.VideoEncoder.isConfigSupported(config);
        if(result && result.supported) return config;
      } catch (_) { /* try next profile */ }
    }
    throw new Error('Encoder H.264 1920x1080 30fps tidak didukung di lingkungan ini.');
  }
  return candidates[0];
}

function createChunkSender(){
  const queue = [];
  let queuedBytes = 0;
  let sending = false;
  let sendError = null;
  const BATCH_BYTES = 1024 * 1024;

  function pump(){
    if(sending || sendError) return;
    sending = true;
    (async () => {
      try {
        while(queue.length && !sendError){
          const parts = [];
          let total = 0;
          while(queue.length && (parts.length === 0 || total + queue[0].byteLength <= BATCH_BYTES)){
            const next = queue.shift();
            parts.push(next);
            total += next.byteLength;
            queuedBytes -= next.byteLength;
            if(total >= BATCH_BYTES) break;
          }
          const body = new Uint8Array(total);
          let offset = 0;
          for(const part of parts){
            body.set(part, offset);
            offset += part.byteLength;
          }
          const response = await fetch(jobPath('/video'), {
            method:'POST', credentials:'same-origin',
            headers:{'Content-Type':'application/octet-stream'},
            body:body
          });
          if(!response.ok){
            let detail = '';
            try { const data = await response.json(); detail = data && data.error ? data.error : ''; } catch (_) {}
            throw new Error(detail || ('Gagal mengirim stream video (HTTP ' + response.status + ')'));
          }
        }
      } catch (err) {
        sendError = err;
        queue.length = 0;
        queuedBytes = 0;
      } finally {
        sending = false;
        if(queue.length && !sendError) pump();
      }
    })();
  }

  return {
    push(chunk){
      const bytes = new Uint8Array(chunk.byteLength);
      chunk.copyTo(bytes);
      queue.push(bytes);
      queuedBytes += bytes.byteLength;
      pump();
    },
    get error(){ return sendError; },
    get queuedBytes(){ return queuedBytes; },
    async drain(){
      while(sending || queue.length){
        if(sendError) throw sendError;
        pump();
        if(!sending && !queue.length) break;
        await sleep(8);
      }
      if(sendError) throw sendError;
    }
  };
}

async function renderJob(script){
  const jobIdValue = String(script.job_id || jobId);
  const fps = Math.max(1, Number(script.fps) || FPS);
  const total = Math.max(1, Number(script.total_frames) || 1);
  const width = Math.max(1, Number(script.width) || WIDTH);
  const height = Math.max(1, Number(script.height) || HEIGHT);
  state.total = total;
  state.state = 'rendering';

  canvas.width = width;
  canvas.height = height;
  if(!ctx) throw new Error('Canvas renderer tidak tersedia');

  const config = await pickEncoderConfig();
  const sender = createChunkSender();
  let encoderError = null;
  let encoder = null;

  function handleOutput(chunk){
    try {
      sender.push(chunk);
    } catch (err) {
      encoderError = err;
    }
  }
  encoder = new window.VideoEncoder({
    output:(chunk) => handleOutput(chunk),
    error:(err) => { encoderError = err instanceof Error ? err : new Error(String(err || 'Encoder error')); }
  });
  encoder.configure(config);
  if(encoder.state !== 'configured'){
    throw new Error('Encoder H.264 gagal dikonfigurasi (state: ' + encoder.state + ')');
  }

  const frameDurationUs = Math.round(1000000 / fps);
  const keyEvery = Math.max(1, Math.round(fps * 2));
  let lastProgressAt = 0;

  for(let index = 0; index < total; index++){
    if(encoderError) throw encoderError;
    if(sender.error) throw sender.error;
    const tMs = index * 1000 / fps;
    const frameState = window.YurLapsOverlay.stateAt(script.timeline || {}, tMs);
    const opts = {
      language:String(script.language || 'id'),
      background:window.YurLapsOverlay.GREEN,
      // Deterministic row motion comes from the timeline (stateAt).
      motion:frameState.motion
    };
    window.YurLapsOverlay.render(ctx, script.settings || {}, frameState, opts);

    const frame = new window.VideoFrame(canvas, {
      timestamp:Math.round(index * 1000000 / fps),
      duration:frameDurationUs
    });
    try {
      encoder.encode(frame, {keyFrame:index % keyEvery === 0});
    } finally {
      frame.close();
    }

    // Keep encoder + HTTP queues bounded so long videos do not exhaust RAM.
    while(encoder.encodeQueueSize > 6){
      if(encoderError) throw encoderError;
      await sleep(4);
    }
    while(sender.queuedBytes > 12 * 1024 * 1024 && !sender.error){
      await sleep(8);
    }

    const now = Date.now();
    if(index === 0 || now - lastProgressAt >= 400 || index === total - 1){
      lastProgressAt = now;
      const progress = await request(jobPath('/progress'), {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({frame:index + 1, total:total})
      });
      state.progress = Math.round(((index + 1) / total) * 100);
      if(String(progress.state || '') === 'error'){
        throw new Error('Render dihentikan oleh server');
      }
    }
    if(index % 12 === 0) await yieldToEventLoop();
  }

  while(encoder.encodeQueueSize > 0){
    if(encoderError) throw encoderError;
    await sleep(5);
  }
  await encoder.flush();
  if(encoderError) throw encoderError;
  if(sender.error) throw sender.error;
  try { encoder.close(); } catch (_) {}
  await sender.drain();
  if(encoderError) throw encoderError;

  await request(jobPath('/finalize'), {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({frames:total})
  });
  state.progress = 100;
  notifyDone('');
}

async function main(){
  if(!jobId){
    state.error = 'Job render tidak ditemukan';
    state.done = true;
    state.state = 'error';
    return;
  }
  await authReady();
  const script = await waitForScript();
  if(script.job_id && String(script.job_id) !== jobId){
    throw new Error('Script render bukan untuk job ini');
  }
  // Make sure the project's overlay canvas module is loaded.
  if(!window.YurLapsOverlay) throw new Error('Modul renderer overlay belum termuat');
  await renderJob(script);
}

main().catch(err => {
  const message = err && err.message ? err.message : String(err || 'Render overlay gagal');
  reportFail(message);
});
})();
