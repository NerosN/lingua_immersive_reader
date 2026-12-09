/** Backend API client for Lingua Polyglot Reader (dictionaries, NLP, translation, persistent library & bookmarks). */
import { state } from './state.js';

const lookupCache = new Map();
const translateCache = new Map();

function aiHeaders() {
  const headers = { 'Content-Type': 'application/json' };
  const prov = state.settings.aiProvider;
  if (prov && prov !== 'auto') headers['X-AI-Provider'] = prov;
  if (state.settings.aiKey) headers['X-AI-Key'] = state.settings.aiKey;
  if (state.settings.aiModel) headers['X-AI-Model'] = state.settings.aiModel;
  return headers;
}

async function fetchJson(path, options = {}) {
  const resp = await fetch(path, options);
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) detail = data.detail;
    } catch {}
    throw new Error(detail);
  }
  return resp.json();
}

export async function fetchHealth() {
  return fetchJson('/api/health');
}

export async function pullAppUpdates() {
  return fetchJson('/api/update', { method: 'POST' });
}

export async function segmentText(lang, text) {
  return fetchJson('/api/segment', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, text }),
  });
}

export async function lookupWord(lang, word, sentence = '') {
  const key = `${lang}|${word}|${sentence.slice(0, 120)}`;
  if (lookupCache.has(key)) return lookupCache.get(key);
  const data = await fetchJson('/api/lookup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, word, sentence }),
  });
  if (lookupCache.size > 400) lookupCache.clear();
  lookupCache.set(key, data);
  return data;
}

export async function conjugateWord(lang, word, surface = '') {
  return fetchJson('/api/conjugate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, word, surface }),
  });
}

export async function translateSentence(lang, text, target = 'en') {
  const key = `${lang}|${target}|${text.trim()}`;
  if (translateCache.has(key)) return translateCache.get(key);
  const data = await fetchJson('/api/translate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, text, target }),
  });
  if (data.translation) {
    if (translateCache.size > 300) translateCache.clear();
    translateCache.set(key, data);
  }
  return data;
}

export async function translateBatch(lang, sentences, target = 'en') {
  const data = await fetchJson('/api/translate-batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, sentences, target }),
  });
  (data.translations || []).forEach((tr, idx) => {
    const s = (sentences[idx] || '').trim();
    if (s && tr) translateCache.set(`${lang}|${target}|${s}`, { translation: tr, source: 'batch', cacheHit: true });
  });
  return data;
}

export async function explainGrammar(lang, word, sentence) {
  return fetchJson('/api/explain', {
    method: 'POST',
    headers: aiHeaders(),
    body: JSON.stringify({ lang, word, sentence }),
  });
}

export async function scanBookChunk(lang, text) {
  return fetchJson('/api/scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, text }),
  });
}

// --- Persistent Bookshelf Library, PDF/EPUB Storage, Reading Progress & Bookmarks ---

export async function fetchLibrary(lang = 'all') {
  const q = lang && lang !== 'all' ? `?lang=${encodeURIComponent(lang)}` : '';
  return fetchJson(`/api/library${q}`);
}

export async function uploadBookFile(file, lang, title = '', author = '') {
  const form = new FormData();
  form.append('file', file);
  form.append('lang', lang);
  if (title) form.append('title', title);
  if (author) form.append('author', author);
  return fetchJson('/api/library/upload', { method: 'POST', body: form });
}

export async function createTextBook(lang, title, text, author = '') {
  return fetchJson('/api/library/text', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, title, text, author }),
  });
}

export async function fetchBookPage(bookId, pageNum) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/page/${pageNum}`);
}

export async function fetchPdfToc(bookId) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/toc`);
}

export async function fetchBookBinary(bookId) {
  const resp = await fetch(`/api/library/${encodeURIComponent(bookId)}/file`);
  if (!resp.ok) throw new Error('Could not load book file');
  return resp.arrayBuffer();
}

export async function saveBookProgress(bookId, payload) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/progress`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function deleteLibraryBook(bookId) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}`, { method: 'DELETE' });
}

export async function restoreStarterBooks() {
  return fetchJson('/api/library/restore-samples', { method: 'POST' });
}

export async function scanFullLibraryBook(bookId, force = false) {
  const q = force ? '?force=true' : '';
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/scan${q}`, { method: 'POST' });
}

export async function fetchEncounters(lang) {
  return fetchJson(`/api/encounters/${encodeURIComponent(lang)}`);
}

export async function recordServerEncounter(lang, lemma) {
  return fetchJson('/api/encounters', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, lemma }),
  });
}

export async function fetchWordFamily(lang, key) {
  return fetchJson(`/api/family?lang=${encodeURIComponent(lang)}&key=${encodeURIComponent(key)}`);
}

export async function fetchKnownWords(lang) {
  return fetchJson(`/api/known/${encodeURIComponent(lang)}`);
}

export async function markKnownBatch(lang, lemmas, wordsRead = 0) {
  return fetchJson('/api/known/batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, lemmas, wordsRead }),
  });
}

export async function fetchImmersionStats() {
  return fetchJson('/api/stats/immersion');
}

export async function fetchTtsVoices() {
  return fetchJson('/api/tts/voices');
}

export async function fetchBookmarks(bookId) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/bookmarks`);
}

export async function createBookmark(bookId, payload) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/bookmarks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function removeBookmark(bookId, bookmarkId) {
  return fetchJson(`/api/library/${encodeURIComponent(bookId)}/bookmarks/${encodeURIComponent(bookmarkId)}`, {
    method: 'DELETE',
  });
}
