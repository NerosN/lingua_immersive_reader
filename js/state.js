/** Persistent client state, vocabulary tracking, and neural/browser TTS helpers. */

export const LANGUAGES = {
  es: {
    code: 'es',
    name: 'Spanish',
    native: 'Español',
    short: 'ES',
    dir: 'ltr',
    ttsLang: 'es-ES',
    fontClass: 'font-es',
    placeholder: 'Paste a Spanish passage here…',
    drillExamples: ['hablar', 'comer', 'vivir', 'tener', 'ser', 'estar', 'ir', 'hacer', 'poder', 'saber', 'querer', 'decir', 'levantarse', 'leer'],
  },
  fr: {
    code: 'fr',
    name: 'French',
    native: 'Français',
    short: 'FR',
    dir: 'ltr',
    ttsLang: 'fr-FR',
    fontClass: 'font-fr',
    placeholder: 'Collez un passage en français ici…',
    drillExamples: ['être', 'avoir', 'aller', 'faire', 'pouvoir', 'vouloir', 'savoir', 'prendre', 'lire', 'écrire', 'parler', 'finir', 'venir', 'voir'],
  },
  la: {
    code: 'la',
    name: 'Latin',
    native: 'Latina',
    short: 'LA',
    dir: 'ltr',
    ttsLang: 'it-IT',
    fontClass: 'font-la',
    placeholder: 'Scrībe vel impōne textum Latīnum hīc…',
    drillExamples: ['amare', 'videre', 'ducere', 'audire', 'sum', 'puella', 'bellum', 'rex', 'corpus', 'manus'],
  },
  zh: {
    code: 'zh',
    name: 'Chinese',
    native: '中文',
    short: 'ZH',
    dir: 'ltr',
    ttsLang: 'zh-CN',
    fontClass: 'font-zh',
    placeholder: '在此粘贴中文文章或故事…',
    drillExamples: ['看', '吃', '喝', '去', '学习', '听', '写', '喜欢', '发现', '忘记'],
  },
  ar: {
    code: 'ar',
    name: 'Arabic',
    native: 'العربية',
    short: 'AR',
    dir: 'rtl',
    ttsLang: 'ar-SA',
    fontClass: 'font-ar',
    placeholder: 'الصق نصاً عربياً هنا…',
    drillExamples: ['كتب', 'قرأ', 'دخل', 'فتح', 'ذهب', 'علم', 'سمع', 'سافر', 'اكتشف', 'استخدم'],
  },
  ja: {
    code: 'ja',
    name: 'Japanese',
    native: '日本語',
    short: 'JA',
    dir: 'ltr',
    ttsLang: 'ja-JP',
    fontClass: 'font-ja',
    placeholder: '日本語の文章をここに貼り付けてください…',
    drillExamples: ['読む', '食べる', '行く', '来る', 'する', '書く', '見る', '聞く', '話す', '座る', '続ける', '美しい'],
  },
};

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const STORAGE_KEY = 'lingua-polyglot-v2';

function loadRawState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    if (saved && typeof saved === 'object') return saved;
  } catch {}
  return {};
}

export const state = loadRawState();
state.activeLang ??= 'es';
if (!LANGUAGES[state.activeLang]) state.activeLang = 'es';
state.wordStatus ??= {};
state.encounters ??= {};
state.cards ??= {};
state.bookmarks ??= {};
state.bookScans ??= {};
state.activeEpubByLang ??= {};
for (const code of Object.keys(LANGUAGES)) {
  state.wordStatus[code] ??= {};
  state.encounters[code] ??= {};
  state.cards[code] ??= {};
  state.activeEpubByLang[code] ??= '';
}
state.settings ??= {};
state.settings.theme ??= 'paper';        // paper | sepia | dark | midnight
state.settings.fontSize ??= 20;
state.settings.lineHeight ??= 1.95;
state.settings.showHighlights ??= true;
state.settings.recallOnRepeat ??= true;
state.settings.autoTranslateSentence ??= false;
state.settings.epubFlow ??= 'scrolled';
state.settings.jaVertical ??= 'auto';      // auto | vertical | horizontal
state.settings.furiganaMode ??= 'unknown'; // off | unknown | all
state.settings.pinyinMode ??= 'unknown';   // off | unknown | all
state.settings.toneColors ??= true;
state.settings.ttsVoices ??= {};
state.settings.ttsRate ??= 0.85;
state.settings.aiProvider ??= 'auto';      // auto | openai | gemini | none
state.settings.aiKey ??= '';
state.settings.aiModel ??= '';

const listeners = new Set();
export function onStateChange(fn) { listeners.add(fn); }

export function saveState() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch (err) {
    console.warn('Could not persist state:', err);
  }
  listeners.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });
}

export function getWordStatus(lang, lemma) {
  if (!lemma) return 'new';
  return state.wordStatus[lang]?.[lemma] || 'new';
}

export function setWordStatus(lang, lemma, status) {
  if (!lemma) return;
  state.wordStatus[lang] ??= {};
  const prev = state.wordStatus[lang][lemma] || 'new';
  if (status === 'new') delete state.wordStatus[lang][lemma];
  else state.wordStatus[lang][lemma] = status;
  saveState();
  // Keep SQLite known_words synced when Known status toggles (for bookshelf readiness & milestones!)
  if (status === 'known' || prev === 'known') {
    fetch('/api/known/set', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lang, lemma, known: status === 'known' }),
    }).catch(() => {});
  }
}

export function mergeServerKnown(lang, lemmas) {
  state.wordStatus[lang] ??= {};
  for (const lem of lemmas || []) {
    if (!state.wordStatus[lang][lem]) state.wordStatus[lang][lem] = 'known';
  }
  saveState();
}

export function getEncounterCount(lang, lemma) {
  if (!lemma) return 0;
  return Number(state.encounters[lang]?.[lemma] || 0);
}

export function mergeServerEncounters(lang, mapping) {
  state.encounters[lang] ??= {};
  for (const [lem, cnt] of Object.entries(mapping || {})) {
    state.encounters[lang][lem] = Math.max(Number(state.encounters[lang][lem] || 0), Number(cnt || 0));
  }
  saveState();
}

export function bumpLocalEncounter(lang, lemma) {
  if (!lemma) return 0;
  state.encounters[lang] ??= {};
  const prev = Number(state.encounters[lang][lemma] || 0);
  state.encounters[lang][lemma] = prev + 1;
  saveState();
  return prev;
}

export function mineCard(cardData) {
  const lang = cardData.lang || state.activeLang;
  const key = cardData.lemma || cardData.word;
  if (!key) return null;
  state.cards[lang] ??= {};
  const existing = state.cards[lang][key] || {};
  const card = {
    id: `${lang}:${key}`,
    lang,
    word: cardData.word || key,
    lemma: key,
    reading: cardData.reading || existing.reading || '',
    pos: cardData.pos || existing.pos || '',
    meaning: cardData.meaning || existing.meaning || '',
    sentence: cardData.sentence || existing.sentence || '',
    sentenceTranslation: cardData.sentenceTranslation || existing.sentenceTranslation || '',
    grammarNote: cardData.grammarNote || existing.grammarNote || '',
    reviewDue: existing.reviewDue || Date.now(),
    easeFactor: existing.easeFactor || 2.5,
    intervalDays: existing.intervalDays || 0,
    reviewRepetitions: existing.reviewRepetitions || 0,
    createdAt: existing.createdAt || Date.now(),
  };
  state.cards[lang][key] = card;
  if (getWordStatus(lang, key) === 'new') {
    state.wordStatus[lang][key] = 'learning';
  }
  saveState();
  return card;
}

export function removeCard(lang, key) {
  if (state.cards[lang]?.[key]) {
    delete state.cards[lang][key];
    saveState();
  }
}

export function applyTheme() {
  document.documentElement.dataset.theme = state.settings.theme || 'paper';
  document.documentElement.dataset.lang = state.activeLang;
}

// --- Neural TTS (edge-tts MP3 + client Blob cache + offline Web Speech fallback) ---

const audioBlobCache = new Map();
const audioInflight = new Map();
let activeAudioEl = null;
let cachedVoices = [];
let activeSingleUtterance = null;
if ('speechSynthesis' in window) {
  const loadVoices = () => { cachedVoices = window.speechSynthesis.getVoices() || []; };
  loadVoices();
  window.speechSynthesis.onvoiceschanged = loadVoices;
}

export function stopAllAudio() {
  if (activeAudioEl) {
    try {
      activeAudioEl.onended = null;
      activeAudioEl.onerror = null;
      activeAudioEl.pause();
      activeAudioEl.src = '';
    } catch {}
    activeAudioEl = null;
  }
  if ('speechSynthesis' in window) {
    try { window.speechSynthesis.cancel(); } catch {}
  }
}

export function pickBestVoice(lang = state.activeLang) {
  if (!('speechSynthesis' in window)) return null;
  const voices = cachedVoices.length ? cachedVoices : (window.speechSynthesis.getVoices() || []);
  const targetLang = (LANGUAGES[lang]?.ttsLang || 'es-ES').toLowerCase();
  const prefix = targetLang.slice(0, 2);
  const matching = voices.filter(v => (v.lang || '').toLowerCase().startsWith(prefix));
  if (!matching.length) return null;
  const score = v => {
    const n = (v.name || '').toLowerCase();
    let s = 0;
    if (n.includes('natural')) s += 40;
    if (n.includes('neural')) s += 35;
    if (n.includes('online')) s += 25;
    if (n.includes('google')) s += 20;
    if ((v.lang || '').toLowerCase() === targetLang) s += 10;
    return s;
  };
  matching.sort((a, b) => score(b) - score(a));
  return matching[0];
}

export async function fetchNeuralAudioUrl(text, lang = state.activeLang, rateOverride = null) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  if (!clean) throw new Error('Empty text');
  const rate = Number(rateOverride ?? state.settings.ttsRate ?? 0.85);
  const voice = state.settings.ttsVoices?.[lang] || '';
  const key = `${lang}|${voice}|${rate.toFixed(2)}|${clean}`;
  if (audioBlobCache.has(key)) return audioBlobCache.get(key);
  if (audioInflight.has(key)) return audioInflight.get(key);

  const req = fetch('/api/tts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, text: clean.slice(0, 1800), voice, rate }),
  })
    .then(async resp => {
      if (!resp.ok) throw new Error(`TTS HTTP ${resp.status}`);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      if (audioBlobCache.size > 160) {
        const firstKey = audioBlobCache.keys().next().value;
        URL.revokeObjectURL(audioBlobCache.get(firstKey));
        audioBlobCache.delete(firstKey);
      }
      audioBlobCache.set(key, url);
      return url;
    })
    .finally(() => audioInflight.delete(key));

  audioInflight.set(key, req);
  return req;
}

export function prefetchNeuralAudio(text, lang = state.activeLang, rateOverride = null) {
  if (!text || !text.trim()) return;
  fetchNeuralAudioUrl(text, lang, rateOverride).catch(() => {});
}

export function playAudioUrl(url, { onEnded, onError } = {}) {
  stopAllAudio();
  const audio = new Audio(url);
  audio.preload = 'auto';
  activeAudioEl = audio;
  audio.onended = () => { if (activeAudioEl === audio) onEnded?.(); };
  audio.onerror = err => { if (activeAudioEl === audio) onError?.(err); };
  const p = audio.play();
  if (p && typeof p.catch === 'function') {
    p.catch(err => { if (activeAudioEl === audio) onError?.(err); });
  }
  return audio;
}

function speakBrowserFallback(text, lang = state.activeLang, slow = false) {
  if (!text || !('speechSynthesis' in window)) return false;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const targetLang = LANGUAGES[lang]?.ttsLang || 'es-ES';
    utter.lang = targetLang;
    utter.rate = slow ? 0.65 : (Number(state.settings.ttsRate) || 0.85);
    const preferred = pickBestVoice(lang);
    if (preferred) utter.voice = preferred;
    activeSingleUtterance = utter;
    window.speechSynthesis.speak(utter);
    return true;
  } catch {
    return false;
  }
}

export function speakText(text, lang = state.activeLang, slow = false) {
  if (!text || !text.trim()) return false;
  const rate = slow ? 0.68 : (Number(state.settings.ttsRate) || 0.85);
  stopAllAudio();
  fetchNeuralAudioUrl(text, lang, rate)
    .then(url => playAudioUrl(url))
    .catch(() => speakBrowserFallback(text, lang, slow));
  return true;
}

let toastTimer = null;
export function toast(message) {
  const el = document.querySelector('#toast');
  if (!el) return;
  el.textContent = message;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2300);
}
