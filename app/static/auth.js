/* ============================================================================
   Browser session bootstrap.
   ----------------------------------------------------------------------------
   LAN/Electron launches may carry a one-time access token in the URL
   fragment (#t=...) or, for old links, in the query string (?t=...).  This
   script exchanges that token for an HttpOnly SameSite=Lax session cookie via
   POST /api/session and removes it from the address bar before any other UI
   script starts its API calls.  window.YurLapsAuth.ready resolves once the
   exchange is finished (or immediately when no token is present).
   ========================================================================== */
(function(){
'use strict';
const BASE = (window.__YURLAPS_CFG__ && window.__YURLAPS_CFG__.base) || '';

function params(text){
  try{ return new URLSearchParams(String(text || '').replace(/^[?#]/, '')); }
  catch(_){ return null; }
}

function readToken(){
  try{
    const hash = String(window.location.hash || '');
    if(hash.length > 1){
      const fromHash = params(hash);
      const value = fromHash && fromHash.get('t');
      if(value) return value;
    }
    const search = String(window.location.search || '');
    if(search.length > 1){
      const fromQuery = params(search);
      const value = fromQuery && fromQuery.get('t');
      if(value) return value;
    }
  }catch(_){}
  return '';
}

function hasTokenParam(){
  try{
    const hash = String(window.location.hash || '');
    if(hash.length > 1){
      const fromHash = params(hash);
      if(fromHash && (fromHash.has('t') || fromHash.get('t'))) return true;
    }
    const search = String(window.location.search || '');
    if(search.length > 1){
      const fromQuery = params(search);
      if(fromQuery && (fromQuery.has('t') || fromQuery.get('t'))) return true;
    }
  }catch(_){}
  return false;
}

function cleanPart(text){
  const parsed = params(text);
  if(!parsed || !parsed.has('t')) return String(text || '');
  parsed.delete('t');
  const rest = parsed.toString();
  return rest ? (String(text || '').charAt(0) || '?') + rest : '';
}

function stripToken(){
  try{
    const loc = window.location || {};
    const pathname = String(loc.pathname || '/');
    const search = cleanPart(String(loc.search || ''));
    const hash = cleanPart(String(loc.hash || ''));
    const clean = pathname + (search && search !== '?' ? search : '')
      + (hash && hash !== '#' ? hash : '');
    const history = window.history;
    if(history && typeof history.replaceState === 'function'){
      history.replaceState(null, '', clean);
    }
  }catch(_){}
}

function exchange(token){
  if(!token || typeof window.fetch !== 'function') return Promise.resolve(false);
  try{
    return window.fetch(BASE + '/api/session', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token: token})
    }).then(response => !!(response && response.ok)).catch(() => false);
  }catch(_){
    return Promise.resolve(false);
  }
}

let token = '';
try{ token = readToken(); }catch(_){ token = ''; }
if(token || hasTokenParam()) stripToken();
let exchanged = false;
const ready = token
  ? exchange(token).then(ok => { exchanged = ok; return true; })
  : Promise.resolve(true);
window.YurLapsAuth = {
  ready: ready,
  get tokenPresent(){ return !!token; },
  get exchanged(){ return exchanged; }
};
})();
