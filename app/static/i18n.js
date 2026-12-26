/* ============================================================================
   UI language presentation layer
   ----------------------------------------------------------------------------
   Indonesian is the source language.  English never changes data: only text
   nodes and user-facing attributes are translated.  An observer keeps dynamic
   renders (race tower, toasts, dialogs) in the selected language without
   touching driver, track, or class names unless the whole string is a known
   label.
   ========================================================================== */
(function(){
'use strict';
const ATTRS = ['title', 'placeholder', 'aria-label', 'alt'];
const SKIP_TAGS = {SCRIPT:1, STYLE:1, TEXTAREA:1, CODE:1, PRE:1};
const state = {
  language: 'id',
  exact: Object.create(null),
  patterns: [],
  observer: null,
  ready: false
};
const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

function normalizeLanguage(value){
  return String(value || '').trim().toLowerCase().startsWith('en') ? 'en' : 'id';
}
const MAX_DEPTH = 16;
const DATE_MONTHS = {Mei: 'May', Agu: 'Aug', Okt: 'Oct', Des: 'Dec'};
function translateDates(text){
  return String(text).replace(/\b([0-9]{1,2}) (Mei|Agu|Okt|Des) ([0-9]{4})\b/g,
    (whole, day, month, year) => DATE_MONTHS[month] ? day + ' ' + DATE_MONTHS[month] + ' ' + year : whole);
}
function expand(template, match, depth){
  depth = depth || 0;
  return String(template).replace(/\{(\??)([0-9]+)\}/g, (whole, nested, index) => {
    const value = match[Number(index)];
    if(value == null) return '';
    if(nested && depth < MAX_DEPTH) return translateKey(String(value).replace(/\s+/g, ' ').trim(), depth + 1);
    return value;
  });
}
function translateKey(key, depth){
  depth = depth || 0;
  if(hasOwn(state.exact, key)) return state.exact[key];
  if(depth >= MAX_DEPTH) return key;
  for(let i = 0; i < state.patterns.length; i++){
    const rule = state.patterns[i];
    let regex = rule.__regex;
    if(!regex){
      try{ regex = rule.__regex = new RegExp(rule[0]); }
      catch(_){ continue; }
    }
    const found = regex.exec(key);
    if(found) return expand(rule[1], found, depth + 1);
  }
  return key;
}
function translate(text){
  if(state.language !== 'en' || typeof text !== 'string' || !text) return text;
  const parts = /^(\s*)([\s\S]*?)(\s*)$/.exec(text);
  const leading = parts ? parts[1] : '';
  const core = parts ? parts[2] : text;
  const trailing = parts ? parts[3] : '';
  if(!core) return text;
  const key = core.replace(/\s+/g, ' ').trim();
  const result = translateDates(translateKey(key, 0));
  return result === key ? text : leading + result + trailing;
}
function skipNode(node){
  const parent = node && node.parentElement;
  if(!parent || SKIP_TAGS[parent.tagName]) return true;
  if(parent.isContentEditable) return true;
  if(parent.closest && parent.closest('[data-i18n-skip]')) return true;
  return false;
}
function translateTextNode(node){
  if(!node || node.nodeType !== 3 || skipNode(node)) return;
  const before = node.nodeValue;
  const after = translate(before);
  if(after !== before) node.nodeValue = after;
}
function translateAttribute(element, name){
  if(!element || element.nodeType !== 1 || !element.getAttribute) return;
  if(element.closest && element.closest('[data-i18n-skip]')) return;
  const before = element.getAttribute(name);
  if(before == null) return;
  const after = translate(before);
  if(after !== before) element.setAttribute(name, after);
}
function translateTree(root){
  if(!root) return;
  if(root.nodeType === 3){ translateTextNode(root); return; }
  if(root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
  if(root.nodeType === 1 && !SKIP_TAGS[root.tagName] && !root.isContentEditable){
    for(const name of ATTRS) translateAttribute(root, name);
  }
  if(typeof document !== 'undefined' && document.createTreeWalker && typeof NodeFilter !== 'undefined'){
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    const nodes = [];
    let current = walker.nextNode();
    while(current){ nodes.push(current); current = walker.nextNode(); }
    nodes.forEach(translateTextNode);
  }
  if(root.querySelectorAll){
    for(const name of ATTRS){
      const found = root.querySelectorAll('[' + name + ']');
      for(let i = 0; i < found.length; i++) translateAttribute(found[i], name);
    }
  }
}
function startObserver(){
  if(state.observer || typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.body) return;
  state.observer = new MutationObserver(records => {
    if(state.language !== 'en') return;
    for(const record of records){
      if(record.type === 'childList'){
        for(const node of record.addedNodes) translateTree(node);
      }else if(record.type === 'characterData'){
        translateTextNode(record.target);
      }else if(record.type === 'attributes'){
        translateAttribute(record.target, record.attributeName);
      }
    }
  });
  state.observer.observe(document.body, {
    subtree: true, childList: true, characterData: true,
    attributes: true, attributeFilter: ATTRS
  });
}
function whenAuth(){
  const auth = typeof window !== 'undefined' && window.YurLapsAuth;
  if(auth && auth.ready && typeof auth.ready.then === 'function'){
    return Promise.resolve(auth.ready).catch(() => {});
  }
  return null;
}
function apiUrl(path){ return path; }
function bindSelector(){
  if(typeof document === 'undefined') return;
  const selects = document.querySelectorAll
    ? document.querySelectorAll('select[data-ui-language]')
    : [];
  for(let i = 0; i < selects.length; i++){
    const select = selects[i];
    select.value = state.language;
    if(select.__yurlapsLangBound) continue;
    select.__yurlapsLangBound = true;
    select.addEventListener('change', () => setLanguage(select.value));
  }
}
async function saveLanguage(language){
  const pending = whenAuth();
  if(pending) await pending;
  const response = await fetch(apiUrl('/api/settings'), {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ui_language: language})
  });
  let data = {};
  try{ data = await response.json(); }catch(_){}
  if(!response.ok || data.ok === false){
    throw new Error(data.error || 'Gagal menyimpan bahasa');
  }
}
async function setLanguage(value){
  const language = normalizeLanguage(value);
  const selects = typeof document !== 'undefined' && document.querySelectorAll
    ? document.querySelectorAll('select[data-ui-language]') : [];
  if(language === state.language){
    for(let i = 0; i < selects.length; i++) selects[i].value = language;
    return language;
  }
  for(let i = 0; i < selects.length; i++) selects[i].disabled = true;
  try{
    await saveLanguage(language);
    if(typeof window !== 'undefined' && window.location && window.location.reload){
      window.location.reload();
    }
  }catch(error){
    for(let i = 0; i < selects.length; i++){
      selects[i].value = state.language;
      selects[i].disabled = false;
    }
    if(window.YurLapsUI && typeof window.YurLapsUI.toast === 'function'){
      window.YurLapsUI.toast(error && error.message ? error.message : 'Gagal menyimpan bahasa');
    }
  }
  return language;
}
function setTables(language, exact, patterns){
  state.language = normalizeLanguage(language);
  state.exact = Object.assign(Object.create(null), exact || {});
  state.patterns = (patterns || []).map(rule => Array.isArray(rule) ? [String(rule[0]), String(rule[1])] : rule);
  if(state.language !== 'en') return;
  if(typeof document !== 'undefined'){
    if(document.documentElement) document.documentElement.lang = 'en';
    if(document.title) document.title = translate(document.title);
    translateTree(document.body);
    startObserver();
  }
}
async function boot(){
  const pending = whenAuth();
  if(pending) await pending;
  try{
    const response = await fetch(apiUrl('/api/i18n'));
    const data = await response.json();
    if(!response.ok || data.ok === false) throw new Error(data.error || 'i18n');
    setTables(data.language, data.exact, data.patterns);
  }catch(_){
    bindSelector();
    return state.language;
  }
  bindSelector();
  state.ready = true;
  return state.language;
}

const api = {translate, normalizeLanguage, setTables, boot, setLanguage,
  get language(){ return state.language; },
  get ready(){ return state.ready; },
  translateTree, bindSelector};
if(typeof window !== 'undefined') window.YurLapsI18n = api;
if(typeof module !== 'undefined' && module.exports) module.exports = api;

if(typeof document !== 'undefined' && document.body && typeof fetch === 'function'){
  boot();
}
})();
