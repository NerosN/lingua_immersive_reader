/** Reader view for EPUB, PDF, and text passages with bookmarks, progress sync, and read-along audio. */
import {
  createBookmark,
  fetchBookBinary,
  fetchBookmarks,
  fetchBookPage,
  fetchPdfToc,
  lookupWord,
  markKnownBatch,
  recordServerEncounter,
  removeBookmark,
  saveBookProgress,
  scanBookChunk,
  scanFullLibraryBook,
  segmentText,
  translateBatch,
  translateSentence,
} from './api.js';
import { renderInspector } from './grammar.js';
import { reloadBookshelf } from './library.js';
import { hidePopover, showLoadingPopover, showSelectionTranslationPopover, showWordPopover } from './popover.js?v=20261209-6';
import {
  bumpLocalEncounter,
  escapeHtml,
  fetchNeuralAudioUrl,
  getEncounterCount,
  getWordStatus,
  LANGUAGES,
  pickBestVoice,
  playAudioUrl,
  prefetchNeuralAudio,
  saveState,
  speakText,
  state,
  stopAllAudio,
  toast,
} from './state.js';

let activeBook = null; // Full server book record { id, title, author, lang, format, totalPages, currentPage, lastCfi, progressPct }
let currentPageNum = 1;
let currentTotalPages = 1;
let currentTokensByPara = [];
let currentBookmarks = [];
let epubRendition = null;
let epubBook = null;
let activeEpubDoc = null;
let epubIsRtl = false;
let epubIsVertical = false;
let epubAutoVertReopened = false;
let lastSelectionLookupAt = 0;
let relocationSaveTimer = null;
let lookupSeq = 0;
let parallelModeActive = false;
let pdfOriginalMode = false;

// Read-aloud audio state
let audioPlaying = false;
let audioSentenceIdx = 0;
let audioUnits = [];
let epubAudioSentences = [];
let epubAudioDocRef = null;
let activeUtterance = null;
let audioSessionToken = 0;

export function getActiveBook() {
  return activeBook;
}

export function isActiveBookRtl() {
  if (epubRendition) return epubIsRtl;
  if ((state.activeLang === 'ja' || state.activeLang === 'zh') && state.settings.jaVertical === 'vertical') return true;
  return LANGUAGES[state.activeLang]?.dir === 'rtl';
}

function getActiveBookId() {
  return activeBook?.id || '';
}

/** Mark every unclicked / non-learning word on the current page as Known. */
export async function markCurrentPageKnown() {
  if (!activeBook) return;
  const lang = state.activeLang;
  let candidateLemmas = [];
  let wordCount = 0;

  if (epubRendition) {
    const doc = getVisibleEpubDoc();
    const raw = (doc?.body?.innerText || '').trim();
    if (!raw) {
      toast('No readable text on this chapter to mark known.');
      return;
    }
    wordCount = raw.split(/\s+/).filter(Boolean).length;
    try {
      const scan = await scanBookChunk(lang, raw.slice(0, 40000));
      candidateLemmas = scan.lemmas || [];
    } catch (err) {
      toast(`Could not scan chapter: ${err.message}`);
      return;
    }
  } else {
    const spans = [...document.querySelectorAll('#book-content .word')];
    wordCount = spans.length;
    candidateLemmas = [...new Set(spans.map(s => s.dataset.lemma || s.dataset.surface || '').filter(Boolean))];
  }

  // Only mark words that are NOT currently marked as 'learning' or 'ignored'
  const toMark = candidateLemmas.filter(lem => {
    const st = getWordStatus(lang, lem);
    return st !== 'learning' && st !== 'ignored';
  });

  if (!toMark.length) {
    toast('All words on this page are already accounted for!');
    return;
  }

  state.wordStatus[lang] ??= {};
  state.encounters[lang] ??= {};
  let localAdded = 0;
  for (const lem of toMark) {
    if (state.wordStatus[lang][lem] !== 'known') {
      state.wordStatus[lang][lem] = 'known';
      localAdded++;
    }
    if (!state.encounters[lang][lem]) state.encounters[lang][lem] = 1;
  }
  saveState();
  refreshWordDecorations();

  try {
    const res = await markKnownBatch(lang, toMark, wordCount);
    toast(`✓ Marked ${res.newlyKnown || localAdded} new words Known (${res.totalKnown.toLocaleString()} total in ${LANGUAGES[lang].name})!`);
    reloadBookshelf();
  } catch (err) {
    toast(`Marked ${localAdded} words Known locally.`);
  }
}

function getVisibleEpubDoc() {
  if (!epubRendition) return activeEpubDoc;
  try {
    const contents = epubRendition.getContents?.() || [];
    const container = document.querySelector('#book-content');
    const cRect = container?.getBoundingClientRect();
    let bestDoc = null;
    let bestOverlap = -1;
    for (const c of contents) {
      const iframe = c.document?.defaultView?.frameElement;
      if (!iframe || !cRect) {
        bestDoc = bestDoc || c.document;
        continue;
      }
      const r = iframe.getBoundingClientRect();
      const overlap = Math.min(r.bottom, cRect.bottom) - Math.max(r.top, cRect.top);
      if (overlap > bestOverlap && (c.document.body?.innerText || '').trim().length > 10) {
        bestOverlap = overlap;
        bestDoc = c.document;
      }
    }
    return bestDoc || activeEpubDoc;
  } catch {
    return activeEpubDoc;
  }
}

function clearEpubAudioHighlight() {
  try {
    epubAudioDocRef?.querySelectorAll('.lingua-audio-para').forEach(el => {
      el.classList.remove('lingua-audio-para');
      el.style.removeProperty('background-color');
      el.style.removeProperty('border-radius');
    });
  } catch {}
}

function extractEpubSentences(doc) {
  if (!doc?.body) return [];
  const items = [];
  const blocks = [...doc.body.querySelectorAll('p, li, h1, h2, h3, h4, blockquote, div')].filter(el => {
    // Only take leaf-ish text containers so we don't duplicate nested divs
    if (el.tagName === 'DIV' && el.querySelector('p, div, li')) return false;
    return (el.innerText || '').trim().length > 1;
  });
  const sources = blocks.length ? blocks : [doc.body];
  for (const el of sources) {
    const raw = (el.innerText || '').replace(/\s+/g, ' ').trim();
    if (!raw) continue;
    const parts = raw.split(/(?<=[.!?。！？؟])\s+/).map(s => s.trim()).filter(s => s.length > 1);
    for (const part of parts) {
      items.push({ text: part, el });
    }
  }
  return items;
}

export function stopReadAloud() {
  audioSessionToken++;
  audioPlaying = false;
  activeUtterance = null;
  stopAllAudio();
  document.querySelectorAll('#book-content .sentence-unit.audio-active').forEach(el => el.classList.remove('audio-active'));
  clearEpubAudioHighlight();
  const playBtn = document.querySelector('#audio-play-btn');
  if (playBtn) playBtn.textContent = '▶ Listen';
}

async function speakItem(text, onDone, token, nextText = '') {
  if (!text) {
    stopReadAloud();
    return;
  }
  const lang = state.activeLang;
  const rate = Number(state.settings.ttsRate) || 0.85;
  // Pre-fetch the next sentence in parallel so transitions between sentences are gapless!
  if (nextText) prefetchNeuralAudio(nextText, lang, rate);

  try {
    const url = await fetchNeuralAudioUrl(text, lang, rate);
    if (!audioPlaying || token !== audioSessionToken) return;
    playAudioUrl(url, {
      onEnded: () => {
        if (audioPlaying && token === audioSessionToken) onDone();
      },
      onError: () => {
        if (audioPlaying && token === audioSessionToken) stopReadAloud();
      },
    });
    return;
  } catch {
    // Graceful offline fallback to local browser speechSynthesis
    if (!audioPlaying || token !== audioSessionToken) return;
    if (!('speechSynthesis' in window)) {
      stopReadAloud();
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const langCfg = LANGUAGES[lang] || LANGUAGES.es;
    utter.lang = langCfg.ttsLang;
    utter.rate = rate;
    const pref = pickBestVoice(lang);
    if (pref) utter.voice = pref;
    utter.onend = () => { if (audioPlaying && token === audioSessionToken) onDone(); };
    utter.onerror = ev => {
      if (ev?.error === 'canceled' || ev?.error === 'interrupted') return;
      if (token === audioSessionToken) stopReadAloud();
    };
    activeUtterance = utter;
    window.speechSynthesis.speak(utter);
  }
}

function speakSentenceAt(idx) {
  const token = audioSessionToken;

  // EPUB sentence-by-sentence neural audiobook read-along
  if (epubRendition) {
    const doc = getVisibleEpubDoc();
    if (doc !== epubAudioDocRef || !epubAudioSentences.length) {
      clearEpubAudioHighlight();
      epubAudioDocRef = doc;
      epubAudioSentences = extractEpubSentences(doc);
      if (idx >= epubAudioSentences.length) idx = 0;
    }
    if (!epubAudioSentences.length) {
      toast('No readable text on this EPUB chapter — scroll to a text chapter first.');
      stopReadAloud();
      return;
    }
    if (idx < 0) idx = 0;
    if (idx >= epubAudioSentences.length) {
      stopReadAloud();
      toast('Finished reading chapter');
      return;
    }
    audioSentenceIdx = idx;
    const item = epubAudioSentences[idx];
    const nextItem = epubAudioSentences[idx + 1];
    try {
      doc.querySelectorAll('.lingua-audio-para').forEach(el => {
        el.classList.remove('lingua-audio-para');
        el.style.removeProperty('background-color');
        el.style.removeProperty('border-radius');
      });
      if (item.el && item.el !== doc.body) {
        item.el.classList.add('lingua-audio-para');
        item.el.style.backgroundColor = 'rgba(119, 181, 140, 0.22)';
        item.el.style.borderRadius = '6px';
        item.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    } catch {}
    speakItem(item.text, () => speakSentenceAt(audioSentenceIdx + 1), token, nextItem?.text || '');
    return;
  }

  // Segmented PDF / Story neural audiobook read-along
  audioUnits = [...document.querySelectorAll('#book-content .sentence-unit')];
  if (!audioUnits.length) {
    toast('No text on this page to read aloud.');
    stopReadAloud();
    return;
  }
  if (idx < 0) idx = 0;
  if (idx >= audioUnits.length) {
    stopReadAloud();
    return;
  }
  audioSentenceIdx = idx;
  audioUnits.forEach((el, i) => el.classList.toggle('audio-active', i === idx));
  const target = audioUnits[idx];
  const nextTarget = audioUnits[idx + 1];
  target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  speakItem(target.dataset.sentence || '', () => speakSentenceAt(audioSentenceIdx + 1), token, nextTarget?.dataset?.sentence || '');
}

export function toggleReadAloud() {
  if (audioPlaying) {
    stopReadAloud();
    return;
  }
  audioSessionToken++;
  audioPlaying = true;
  const playBtn = document.querySelector('#audio-play-btn');
  if (playBtn) playBtn.textContent = '⏸ Pause';
  speakSentenceAt(audioSentenceIdx);
}

export function stepReadAloud(delta) {
  if (epubRendition) {
    const doc = getVisibleEpubDoc();
    if (doc !== epubAudioDocRef || !epubAudioSentences.length) {
      epubAudioDocRef = doc;
      epubAudioSentences = extractEpubSentences(doc);
    }
    if (!epubAudioSentences.length) return;
    audioSentenceIdx = Math.max(0, Math.min(epubAudioSentences.length - 1, audioSentenceIdx + delta));
    if (audioPlaying) {
      audioSessionToken++;
      speakSentenceAt(audioSentenceIdx);
    } else {
      epubAudioSentences[audioSentenceIdx]?.el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    return;
  }
  audioUnits = [...document.querySelectorAll('#book-content .sentence-unit')];
  if (!audioUnits.length) return;
  audioSentenceIdx = Math.max(0, Math.min(audioUnits.length - 1, audioSentenceIdx + delta));
  if (audioPlaying) {
    audioSessionToken++;
    speakSentenceAt(audioSentenceIdx);
  } else {
    audioUnits.forEach((el, i) => el.classList.toggle('audio-active', i === audioSentenceIdx));
    audioUnits[audioSentenceIdx].scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}

// --- Page Navigation (Works for BOTH PDF & EPUB!) ---

export async function navigateBookPage(dir) {
  stopReadAloud();
  if (!activeBook) return;
  if (epubRendition) {
    const before = epubRendition.currentLocation();
    const beforeCfi = before?.start?.cfi || '';
    const beforeIdx = typeof before?.start?.index === 'number' ? before.start.index : -1;
    const beforePage = before?.start?.displayed?.page || 0;
    const beforeTotal = before?.start?.displayed?.total || 0;

    if (dir === 'next') {
      // Work around epub.js RTL pagination stalling on the final page of a spine section
      if (epubIsRtl && beforeIdx >= 0 && beforeTotal > 0 && beforePage >= beforeTotal) {
        const nextSection = epubBook?.spine?.get(beforeIdx + 1);
        if (nextSection) {
          await epubRendition.display(nextSection.href);
          return;
        }
      }
      await epubRendition.next();
      const after = epubRendition.currentLocation();
      if (after?.start?.cfi === beforeCfi && beforeIdx >= 0) {
        const nextSection = epubBook?.spine?.get(beforeIdx + 1);
        if (nextSection) {
          await epubRendition.display(nextSection.href);
        } else {
          toast('You reached the end of the book');
        }
      }
    } else {
      await epubRendition.prev();
      const after = epubRendition.currentLocation();
      if (after?.start?.cfi === beforeCfi && beforeIdx > 0) {
        const prevSection = epubBook?.spine?.get(beforeIdx - 1);
        if (prevSection) {
          await epubRendition.display(prevSection.href);
        }
      }
    }
    if (state.settings.epubFlow !== 'paginated' && !epubIsVertical) {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
    return;
  }
  if (activeBook.format === 'pdf') {
    const nextPg = dir === 'next' ? currentPageNum + 1 : currentPageNum - 1;
    if (nextPg < 1 || nextPg > currentTotalPages) {
      toast(nextPg < 1 ? 'Already on page 1' : 'You reached the last page!');
      return;
    }
    await loadPdfOrTextPage(nextPg);
  }
}

export async function reopenActiveEpubWithFlow() {
  if (!activeBook) return;
  if (activeBook.format !== 'epub') {
    applyReaderStyles();
    return;
  }
  const cfi = epubRendition?.currentLocation()?.start?.cfi || activeBook.lastCfi || '';
  activeBook = { ...activeBook, lastCfi: cfi };
  await openBook(activeBook);
}

export async function jumpToPage(pageNum) {
  if (!activeBook || activeBook.format !== 'pdf') return;
  const clamped = Math.max(1, Math.min(currentTotalPages, Number(pageNum) || 1));
  await loadPdfOrTextPage(clamped);
}

function updateReaderLocationUI(pageNum, totalPages, pct) {
  currentPageNum = pageNum;
  currentTotalPages = totalPages;
  const locEl = document.querySelector('#reader-location-label');
  const pageInput = document.querySelector('#page-jump-input');
  const pageTotal = document.querySelector('#page-total-label');
  const scrubber = document.querySelector('#reader-scrubber-fill');
  const pctLabel = document.querySelector('#reader-pct-label');

  const rounded = Math.round(pct || 0);
  if (locEl) {
    if (activeBook?.format === 'pdf') {
      locEl.textContent = `Page ${pageNum} of ${totalPages} · ${rounded}%`;
    } else if (activeBook?.format === 'epub') {
      const dirTag = epubIsVertical ? (state.activeLang === 'zh' ? ' · 直排 RTL' : ' · 縦書き RTL') : (epubIsRtl ? ' · RTL' : '');
      locEl.textContent = totalPages > 1
        ? `Page ${pageNum} of ${totalPages} · ${rounded}%${dirTag}`
        : `${rounded}% read${dirTag}`;
    } else {
      locEl.textContent = `${LANGUAGES[state.activeLang].name} Story`;
    }
  }
  if (pageInput) {
    pageInput.value = String(pageNum);
    pageInput.max = String(totalPages);
  }
  if (pageTotal) pageTotal.textContent = `/ ${totalPages}`;
  if (scrubber) scrubber.style.width = `${Math.min(100, Math.max(0, rounded))}%`;
  if (pctLabel) pctLabel.textContent = `${rounded}%`;

  const prevBtn = document.querySelector('#page-prev-btn');
  const nextBtn = document.querySelector('#page-next-btn');
  const chapNav = document.querySelector('#epub-chapter-nav');
  const chapPrev = document.querySelector('#epub-chap-prev');
  const chapNext = document.querySelector('#epub-chap-next');
  const jumpWrap = document.querySelector('#page-jump-wrap');
  const showPaging = activeBook && (activeBook.format === 'pdf' || activeBook.format === 'epub');
  const rtlBook = isActiveBookRtl();
  const isPaginatedEpub = activeBook?.format === 'epub' && (state.settings.epubFlow === 'paginated' || epubIsVertical);

  if (prevBtn) {
    prevBtn.hidden = !showPaging;
    prevBtn.textContent = rtlBook ? 'Prev →' : '← Prev';
  }
  if (nextBtn) {
    nextBtn.hidden = !showPaging;
    nextBtn.textContent = rtlBook ? '← Next' : 'Next →';
  }
  if (chapNav) chapNav.classList.toggle('rtl-nav', rtlBook);
  if (chapPrev) {
    chapPrev.textContent = rtlBook
      ? (isPaginatedEpub ? 'Previous Page →' : 'Previous Section →')
      : (isPaginatedEpub ? '← Previous Page' : '← Previous Page / Section');
  }
  if (chapNext) {
    chapNext.textContent = rtlBook
      ? (isPaginatedEpub ? '← Next Page' : '← Next Section')
      : (isPaginatedEpub ? 'Next Page →' : 'Next Page / Section →');
  }
  if (jumpWrap) jumpWrap.hidden = activeBook?.format !== 'pdf';

  const flowQuick = document.querySelector('#epub-flow-quick');
  if (flowQuick) {
    flowQuick.hidden = activeBook?.format !== 'epub' || epubIsVertical;
    flowQuick.textContent = state.settings.epubFlow === 'paginated' ? '📜 Scroll' : '📄 Pages';
    flowQuick.classList.toggle('active', state.settings.epubFlow === 'paginated');
  }
  const jaVertQuick = document.querySelector('#ja-vertical-quick');
  if (jaVertQuick) {
    const isCjk = state.activeLang === 'ja' || state.activeLang === 'zh';
    jaVertQuick.hidden = !isCjk;
    const vertOn = epubRendition ? epubIsVertical : state.settings.jaVertical === 'vertical';
    jaVertQuick.textContent = state.activeLang === 'zh'
      ? (vertOn ? '橫 Horizontal' : '豎 Vertical')
      : (vertOn ? '横 Horizontal' : '縦 Vertical');
    jaVertQuick.classList.toggle('active', vertOn);
  }

  updateBookmarkRibbonState();
}

// --- Persistent Bookmarks (SQLite-backed) ---

function updateBookmarkRibbonState() {
  const btn = document.querySelector('#bookmark-toggle-btn');
  if (!btn || !activeBook) return;
  const currentCfi = epubRendition?.currentLocation()?.start?.cfi || '';
  const isHere = currentBookmarks.some(bm =>
    (currentCfi && bm.cfi === currentCfi) || (!currentCfi && bm.pageNum === currentPageNum)
  );
  btn.classList.toggle('bookmarked', isHere);
  btn.innerHTML = `${isHere ? '🔖' : '🏷'} Bookmarks${currentBookmarks.length ? ` (${currentBookmarks.length})` : ''}`;
}

async function refreshBookmarks() {
  if (!activeBook) {
    currentBookmarks = [];
    renderBookmarksDrawer();
    return;
  }
  try {
    const res = await fetchBookmarks(activeBook.id);
    currentBookmarks = res.bookmarks || [];
  } catch {
    currentBookmarks = [];
  }
  updateBookmarkRibbonState();
  renderBookmarksDrawer();
}

function renderBookmarksDrawer() {
  const list = document.querySelector('#bookmarks-drawer-list');
  if (!list) return;
  list.replaceChildren();

  if (!currentBookmarks.length) {
    list.innerHTML = '<p class="empty-bookmarks">No bookmarks saved in this book yet. Click <b>＋ Bookmark Current Spot</b> above to remember where you read until.</p>';
    return;
  }

  for (const bm of currentBookmarks) {
    const item = document.createElement('div');
    item.className = 'bm-card';
    const dateStr = bm.createdAt ? new Date(bm.createdAt * 1000).toLocaleDateString() : '';
    item.innerHTML = `
      <div class="bm-card-body">
        <div class="bm-card-top">
          <strong>${escapeHtml(bm.label)}</strong>
          <small>${escapeHtml(dateStr)}</small>
        </div>
        ${bm.excerpt ? `<p class="bm-excerpt ${activeBook?.lang === 'ar' ? 'rtl-text' : ''}">“${escapeHtml(bm.excerpt)}”</p>` : ''}
        ${bm.note ? `<p class="bm-note">📝 ${escapeHtml(bm.note)}</p>` : ''}
      </div>
      <div class="bm-card-actions">
        <button type="button" class="mini-btn bm-jump">Jump →</button>
        <button type="button" class="remove-bookmark bm-del" title="Delete bookmark">×</button>
      </div>
    `;
    item.querySelector('.bm-jump').onclick = async () => {
      if (epubRendition && bm.cfi) {
        await epubRendition.display(bm.cfi);
      } else if (activeBook?.format === 'pdf') {
        await loadPdfOrTextPage(bm.pageNum);
      }
      document.querySelector('#bookmarks-drawer').hidden = true;
      toast(`Jumped to ${bm.label}`);
    };
    item.querySelector('.bm-del').onclick = async () => {
      try {
        await removeBookmark(activeBook.id, bm.id);
        await refreshBookmarks();
        reloadBookshelf();
        toast('Bookmark removed');
      } catch (err) {
        toast(`Error: ${err.message}`);
      }
    };
    list.append(item);
  }
}

export async function saveCurrentBookmark(note = '') {
  if (!activeBook) return;
  let label = `Page ${currentPageNum} of ${currentTotalPages}`;
  let cfi = '';
  let excerpt = '';

  if (epubRendition) {
    const loc = epubRendition.currentLocation();
    const start = loc?.start;
    cfi = start?.cfi || '';
    if (start?.displayed?.page && start?.displayed?.total) {
      label = `Chapter page ${start.displayed.page} of ${start.displayed.total}`;
    } else {
      label = start?.href?.split('/').pop()?.replace(/\.\w+$/, '') || 'Saved spot';
    }
    excerpt = (activeEpubDoc?.body?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 140);
  } else {
    const firstSent = document.querySelector('#book-content .sentence-unit')?.dataset?.sentence || '';
    excerpt = firstSent.slice(0, 140);
    if (activeBook.format !== 'pdf') label = activeBook.title;
  }

  try {
    await createBookmark(activeBook.id, {
      label,
      pageNum: currentPageNum,
      cfi,
      excerpt,
      note: note.trim(),
    });
    await refreshBookmarks();
    reloadBookshelf();
    toast(`Bookmarked: ${label}`);
  } catch (err) {
    toast(`Could not save bookmark: ${err.message}`);
  }
}

// --- Parallel Translation ---

export async function toggleParallelTranslations() {
  const btn = document.querySelector('#parallel-toggle');
  const epubDrawer = document.querySelector('#epub-parallel-drawer');
  const lang = state.activeLang;

  if (epubRendition) {
    if (epubDrawer && !epubDrawer.hidden) {
      epubDrawer.hidden = true;
      parallelModeActive = false;
      btn?.classList.remove('active');
      return;
    }
    const raw = (activeEpubDoc?.body?.innerText || '').trim();
    if (!raw) { toast('Open a page with text first.'); return; }
    const sentences = raw.split(/(?<=[.!?。！？؟])\s+|\n+/).map(s => s.trim()).filter(s => s.length > 2).slice(0, 24);
    if (!sentences.length) { toast('No translatable sentences found on this page.'); return; }

    parallelModeActive = true;
    btn?.classList.add('active');
    if (epubDrawer) {
      epubDrawer.hidden = false;
      epubDrawer.innerHTML = '<div class="parallel-head"><strong>⇄ Page Parallel Translation</strong><button type="button" class="quiet-button" id="close-epub-parallel">Hide</button></div><p class="lab-loading">Translating page sentences…</p>';
      epubDrawer.querySelector('#close-epub-parallel').onclick = () => {
        epubDrawer.hidden = true;
        parallelModeActive = false;
        btn?.classList.remove('active');
      };
    }
    try {
      const res = await translateBatch(lang, sentences);
      const trans = res.translations || [];
      if (epubDrawer) {
        epubDrawer.innerHTML = `
          <div class="parallel-head">
            <strong>⇄ Page Parallel Translation (${sentences.length} sentences)</strong>
            <button type="button" class="quiet-button" id="close-epub-parallel">Hide</button>
          </div>
          <div class="parallel-rows">
            ${sentences.map((s, i) => `
              <div class="parallel-row">
                <p class="parallel-orig ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(s)}</p>
                <p class="parallel-en">${escapeHtml(trans[i] || '—')}</p>
              </div>
            `).join('')}
          </div>
        `;
        epubDrawer.querySelector('#close-epub-parallel').onclick = () => {
          epubDrawer.hidden = true;
          parallelModeActive = false;
          btn?.classList.remove('active');
        };
      }
    } catch (err) {
      if (epubDrawer) epubDrawer.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
    }
    return;
  }

  const units = [...document.querySelectorAll('#book-content .sentence-unit')];
  if (!units.length) { toast('No text loaded to translate.'); return; }

  parallelModeActive = !parallelModeActive;
  btn?.classList.toggle('active', parallelModeActive);

  if (!parallelModeActive) {
    units.forEach(u => {
      const box = u.querySelector('.inline-translation');
      if (box) box.hidden = true;
      u.querySelector('.sent-trans-btn')?.classList.remove('active');
    });
    return;
  }

  const toTranslate = [];
  const targets = [];
  units.forEach(u => {
    const box = u.querySelector('.inline-translation');
    if (!box) return;
    box.hidden = false;
    u.querySelector('.sent-trans-btn')?.classList.add('active');
    if (box.dataset.loaded !== 'true') {
      box.textContent = 'Translating…';
      toTranslate.push(u.dataset.sentence || '');
      targets.push(box);
    }
  });
  if (!toTranslate.length) return;
  try {
    for (let i = 0; i < toTranslate.length; i += 25) {
      const res = await translateBatch(lang, toTranslate.slice(i, i + 25));
      (res.translations || []).forEach((tr, idx) => {
        targets[i + idx].textContent = tr || 'Translation unavailable.';
        targets[i + idx].dataset.loaded = 'true';
      });
    }
  } catch (err) {
    targets.forEach(box => { if (box.dataset.loaded !== 'true') box.textContent = err.message; });
  }
}

// --- Styling, Ruby, Highlights & Word Clicks ---

function splitParagraphs(text) {
  return text.split(/\n\s*\n+/).map(p => p.trim()).filter(Boolean);
}

function splitIntoSentences(tokens) {
  const sentences = [];
  let cur = [];
  const endRe = /[.!?。！？؟]+/;
  for (const tok of tokens) {
    cur.push(tok);
    if (!tok.isWord && endRe.test(tok.text)) {
      sentences.push(cur);
      cur = [];
    }
  }
  if (cur.length) sentences.push(cur);
  return sentences;
}

function extractSentenceAround(text, word) {
  if (!text) return word;
  const clean = text.replace(/\s+/g, ' ').trim();
  const pos = clean.indexOf(word);
  if (pos < 0) return clean.slice(0, 260);
  const boundaryRe = /[.!?。！？؟\n]/;
  let start = pos;
  while (start > 0 && pos - start < 240 && !boundaryRe.test(clean[start - 1])) start--;
  let end = pos + word.length;
  while (end < clean.length && end - pos < 260 && !boundaryRe.test(clean[end])) end++;
  if (end < clean.length && boundaryRe.test(clean[end])) end++;
  return clean.slice(start, end).trim();
}

function applyReaderStyles() {
  const content = document.querySelector('#book-content');
  if (!content) return;
  const cfg = LANGUAGES[state.activeLang];
  content.dir = cfg.dir;
  content.classList.remove('font-es', 'font-fr', 'font-la', 'font-zh', 'font-ar', 'font-ja');
  content.classList.add(cfg.fontClass);
  content.classList.toggle('ja-vertical', (state.activeLang === 'ja' || state.activeLang === 'zh') && state.settings.jaVertical === 'vertical');
  content.style.fontSize = `${state.settings.fontSize}px`;
  content.style.lineHeight = String(state.settings.lineHeight);
  content.classList.toggle('show-highlights', Boolean(state.settings.showHighlights));
  content.classList.toggle('show-tone-colors', Boolean(state.settings.toneColors));
  if (epubRendition) syncEpubThemeAndFont();
}

export function syncEpubThemeAndFont() {
  if (!epubRendition) return;
  const themeColors = {
    paper: { bg: '#fffdf9', fg: '#2b332d' },
    sepia: { bg: '#f7f0df', fg: '#3b2e1e' },
    dark: { bg: '#1c221e', fg: '#e3e9e3' },
    midnight: { bg: '#12161e', fg: '#dce3f0' },
  };
  const pal = themeColors[state.settings.theme] || themeColors.paper;
  const cfg = LANGUAGES[state.activeLang];
  const fontMap = {
    es: "'Literata', Georgia, serif",
    fr: "'Literata', Georgia, serif",
    la: "'Literata', Georgia, serif",
    zh: "'Noto Serif SC', 'Microsoft YaHei', serif",
    ja: "'Noto Serif JP', 'Yu Mincho', serif",
    ar: "'Amiri', 'Traditional Arabic', serif",
  };

  const bodyRules = {
    background: `${pal.bg} !important`,
    color: `${pal.fg} !important`,
    'font-family': `${fontMap[cfg.code] || fontMap.es} !important`,
    'line-height': `${state.settings.lineHeight} !important`,
    padding: '16px 20px !important',
  };
  const htmlRules = {
    background: `${pal.bg} !important`,
  };

  if (epubIsVertical) {
    htmlRules['writing-mode'] = 'vertical-rl !important';
    htmlRules['-webkit-writing-mode'] = 'vertical-rl !important';
    bodyRules['writing-mode'] = 'vertical-rl !important';
    bodyRules['-webkit-writing-mode'] = 'vertical-rl !important';
    bodyRules['text-orientation'] = 'mixed !important';
  } else if ((cfg.code === 'ja' || cfg.code === 'zh') && state.settings.jaVertical === 'horizontal') {
    htmlRules['writing-mode'] = 'horizontal-tb !important';
    bodyRules['writing-mode'] = 'horizontal-tb !important';
    bodyRules.direction = 'ltr !important';
  } else if (!epubIsRtl) {
    bodyRules.direction = `${cfg.dir} !important`;
  }

  epubRendition.themes.default({
    html: htmlRules,
    body: bodyRules,
    'p, span, div, li': { color: `${pal.fg} !important` },
  });
  epubRendition.themes.fontSize(`${state.settings.fontSize}px`);
}

export function refreshWordDecorations() {
  const lang = state.activeLang;
  applyReaderStyles();
  const furiMode = state.settings.furiganaMode;
  const pyMode = state.settings.pinyinMode;

  document.querySelectorAll('#book-content .word').forEach(span => {
    const lemma = span.dataset.lemma || '';
    const st = getWordStatus(lang, lemma);
    span.dataset.status = st;
    if (lang === 'ja') {
      const showRt = furiMode === 'all' || (furiMode === 'unknown' && (st === 'new' || st === 'learning'));
      span.classList.toggle('hide-ruby', !showRt);
    } else if (lang === 'zh') {
      const showRt = pyMode === 'all' || (pyMode === 'unknown' && (st === 'new' || st === 'learning'));
      span.classList.toggle('hide-ruby', !showRt);
    }
  });
  renderComprehensionStats();
}

function buildWordElement(tok, lang, sentenceText) {
  const span = document.createElement('span');
  span.className = 'word';
  const lemma = tok.lemma || tok.text;
  const st = getWordStatus(lang, lemma);
  span.dataset.lemma = lemma;
  span.dataset.surface = tok.text;
  span.dataset.status = st;

  if (lang === 'ja' && tok.ruby?.length) {
    const furiMode = state.settings.furiganaMode;
    const showRt = furiMode === 'all' || (furiMode === 'unknown' && (st === 'new' || st === 'learning'));
    if (!showRt) span.classList.add('hide-ruby');
    for (const part of tok.ruby) {
      if (part.r) {
        const ruby = document.createElement('ruby');
        ruby.append(document.createTextNode(part.t));
        const rt = document.createElement('rt');
        rt.textContent = part.r;
        ruby.append(rt);
        span.append(ruby);
      } else {
        span.append(document.createTextNode(part.t));
      }
    }
  } else if (lang === 'zh') {
    const pyMode = state.settings.pinyinMode;
    const showRt = pyMode === 'all' || (pyMode === 'unknown' && (st === 'new' || st === 'learning'));
    if (!showRt) span.classList.add('hide-ruby');
    const tones = tok.tones || [];
    const chars = [...tok.text];
    if (tok.reading) {
      const ruby = document.createElement('ruby');
      chars.forEach((ch, idx) => {
        const chSpan = document.createElement('span');
        chSpan.className = `zh-ch tone-${tones[idx] || 5}`;
        chSpan.textContent = ch;
        ruby.append(chSpan);
      });
      const rt = document.createElement('rt');
      rt.textContent = tok.reading;
      ruby.append(rt);
      span.append(ruby);
    } else {
      span.textContent = tok.text;
    }
  } else {
    span.textContent = tok.text;
  }

  span.addEventListener('click', ev => {
    ev.stopPropagation();
    if (performance.now() - lastSelectionLookupAt < 260) return;
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed && sel.toString().trim().length >= 1) return;
    let query = tok.text;
    if ((lang === 'ja' || lang === 'zh') && tok.text.length > 1 && document.caretRangeFromPoint) {
      const r = document.caretRangeFromPoint(ev.clientX, ev.clientY);
      if (r && r.startContainer.nodeType === 3 && !r.startContainer.parentElement?.closest('rt')) {
        const t = r.startContainer.textContent || '';
        const off = r.startOffset;
        const ch = (off < t.length && /[\u4E00-\u9FFF\u3400-\u4DBF]/.test(t[off])) ? t[off]
          : (off > 0 && /[\u4E00-\u9FFF\u3400-\u4DBF]/.test(t[off - 1])) ? t[off - 1] : '';
        if (ch) query = ch;
      }
    }
    handleWordClick(query, sentenceText, span.getBoundingClientRect(), span);
  });
  return span;
}

function handleTextSelection(rawText, rect, blockText = '') {
  const lang = state.activeLang;
  const isCjk = lang === 'zh' || lang === 'ja';
  const cleaned = isCjk
    ? String(rawText || '').replace(/\s+/g, '').trim()
    : String(rawText || '').replace(/\s+/g, ' ').trim();
  if (!cleaned) return false;

  lastSelectionLookupAt = performance.now();
  const hasSentencePunct = /[。！？.!?]/.test(cleaned);
  const wordCount = cleaned.split(/\s+/).filter(Boolean).length;
  const isDictSelection = isCjk
    ? (cleaned.length >= 1 && cleaned.length <= 12 && !hasSentencePunct)
    : (wordCount >= 1 && wordCount <= 3 && cleaned.length <= 32 && !hasSentencePunct);

  if (isDictSelection) {
    const sentence = blockText ? extractSentenceAround(blockText, cleaned) : cleaned;
    handleWordClick(cleaned, sentence, rect, null, { isHighlight: true });
  } else {
    showSelectionTranslationPopover(rect, cleaned, lang, { autoSearch: true });
  }
  return true;
}

async function handleWordClick(word, sentence, rect, activeSpan = null, { isHighlight = false } = {}) {
  const reqId = ++lookupSeq;
  const lang = state.activeLang;
  document.querySelectorAll('#book-content .word.looked-up').forEach(el => el.classList.remove('looked-up'));
  if (activeSpan) activeSpan.classList.add('looked-up');

  const loadTimer = rect ? setTimeout(() => {
    if (reqId === lookupSeq) showLoadingPopover(rect, word, lang);
  }, 55) : null;

  try {
    const data = await lookupWord(lang, word, sentence);
    if (loadTimer) clearTimeout(loadTimer);
    if (reqId !== lookupSeq) return;
    const lemma = data.lemma || word;
    document.querySelectorAll(`#book-content .word[data-lemma="${CSS.escape(lemma)}"]`).forEach(el => el.classList.add('looked-up'));

    // Check previous encounter count BEFORE incrementing so 1st click shows meaning & 2nd+ asks you to recall
    const previousEncounters = bumpLocalEncounter(lang, lemma);
    recordServerEncounter(lang, lemma).catch(() => {});

    const onUpdated = () => refreshWordDecorations();
    renderInspector(data, sentence, { previousEncounters, onStatusUpdated: onUpdated });
    renderComprehensionStats();

    if (rect) {
      showWordPopover(rect, data, sentence, {
        previousEncounters,
        isHighlight,
        onStatusUpdated: onUpdated,
        onOpenInspector: () => {
          const insp = document.querySelector('#reader-inspector-col');
          if (insp) insp.hidden = false;
          document.querySelector('#lookup-card')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        },
      });
    }
  } catch (err) {
    if (loadTimer) clearTimeout(loadTimer);
    toast(`Lookup error: ${err.message}`);
  }
}

export function renderComprehensionStats() {
  const lang = state.activeLang;
  const key = getActiveBookId();
  const scan = key ? state.bookScans[key] : null;
  const lemmas = scan?.lemmas || [];

  let known = 0; let seenBefore = 0; let ignored = 0; let unseen = 0;
  for (const lem of lemmas) {
    const st = getWordStatus(lang, lem);
    const enc = getEncounterCount(lang, lem);
    if (st === 'known') known++;
    if (st === 'ignored') ignored++;
    if (enc > 0 || st === 'known' || st === 'learning') seenBefore++;
    else if (st !== 'ignored') unseen++;
  }
  const activeTotal = Math.max(0, lemmas.length - ignored);
  const compPct = activeTotal ? Math.round((seenBefore / activeTotal) * 100) : 0;

  const setText = (sel, val) => { const el = document.querySelector(sel); if (el) el.textContent = val; };
  setText('#stat-unique', lemmas.length.toLocaleString());
  setText('#stat-seen', seenBefore.toLocaleString());
  setText('#stat-known', known.toLocaleString());
  setText('#stat-unknown', unseen.toLocaleString());
  setText('#coverage', `${compPct}%`);
  const topVocab = document.querySelector('#reader-vocab-pill');
  if (topVocab) {
    topVocab.hidden = lemmas.length === 0;
    topVocab.textContent = `${lemmas.length.toLocaleString()} unique · ${seenBefore.toLocaleString()} seen`;
  }
  const covBar = document.querySelector('#coverage-bar');
  if (covBar) covBar.style.width = `${compPct}%`;
}

async function ensureFullBookScan(book) {
  if (!book?.id) return;
  try {
    const res = await scanFullLibraryBook(book.id);
    if (Array.isArray(res.lemmas)) {
      state.bookScans[book.id] = { lang: book.lang, lemmas: res.lemmas, updatedAt: Date.now() };
      saveState();
      renderComprehensionStats();
    }
  } catch (err) {
    console.warn('Whole-book scan skipped:', err);
  }
}

// --- Open Any Book (PDF, EPUB, or Story/Text) from the Persistent Library ---

function destroyEpub() {
  stopReadAloud();
  if (epubRendition) {
    try { epubRendition.destroy(); } catch {}
    epubRendition = null;
  }
  epubBook = null;
  activeEpubDoc = null;
  epubIsRtl = false;
  epubIsVertical = false;
  epubAutoVertReopened = false;
  parallelModeActive = false;
  pdfOriginalMode = false;
  document.querySelector('#parallel-toggle')?.classList.remove('active');
  document.querySelector('#pdf-orig-toggle')?.classList.remove('active');
  const epubDrawer = document.querySelector('#epub-parallel-drawer');
  if (epubDrawer) epubDrawer.hidden = true;
}

export function togglePdfOriginalView() {
  if (!activeBook || activeBook.format !== 'pdf') return;
  pdfOriginalMode = !pdfOriginalMode;
  document.querySelector('#pdf-orig-toggle')?.classList.toggle('active', pdfOriginalMode);
  const origWrap = document.querySelector('#pdf-original-wrap');
  const origImg = document.querySelector('#pdf-original-img');
  if (origWrap && origImg) {
    origWrap.hidden = !pdfOriginalMode;
    if (pdfOriginalMode) {
      origImg.src = `/api/library/${encodeURIComponent(activeBook.id)}/page/${currentPageNum}/image`;
    }
  }
}

async function loadPdfOrTextPage(pageNum) {
  if (!activeBook) return;
  stopReadAloud();
  hidePopover();
  parallelModeActive = false;
  document.querySelector('#parallel-toggle')?.classList.remove('active');

  const content = document.querySelector('#book-content');
  content.classList.remove('epub-mode', 'epub-scrolled', 'epub-paginated');
  const epubNav = document.querySelector('#epub-chapter-nav');
  if (epubNav) epubNav.hidden = true;
  applyReaderStyles();
  content.innerHTML = `<div class="reader-empty"><strong>Loading page ${pageNum}…</strong><span>Extracting &amp; segmenting interactive text…</span></div>`;

  try {
    const pageData = await fetchBookPage(activeBook.id, pageNum);
    currentPageNum = pageData.page;
    currentTotalPages = pageData.totalPages;
    const pct = Math.round((currentPageNum / Math.max(1, currentTotalPages)) * 100);
    updateReaderLocationUI(currentPageNum, currentTotalPages, pct);

    // Refresh original PDF image if toggled ON
    if (pdfOriginalMode && activeBook.format === 'pdf') {
      const origImg = document.querySelector('#pdf-original-img');
      if (origImg) origImg.src = `/api/library/${encodeURIComponent(activeBook.id)}/page/${currentPageNum}/image`;
    }

    const rawText = (pageData.text || '').trim();
    if (!rawText) {
      content.innerHTML = `
        <div class="reader-empty">
          <strong>No selectable text found on page ${currentPageNum}</strong>
          <span>This PDF page may be a cover or scanned image. Click <b>🖼 Original Page</b> in the toolbar to view it!</span>
        </div>
      `;
    } else {
      const paragraphs = splitParagraphs(rawText);
      const segRes = await segmentText(activeBook.lang, paragraphs.join('\n\n'));
      const allTokens = segRes.tokens || [];
      currentTokensByPara = [];
      let curPara = [];
      for (const tok of allTokens) {
        if (!tok.isWord && /\n\s*\n/.test(tok.text)) {
          if (curPara.length) currentTokensByPara.push(curPara);
          curPara = [];
        } else {
          curPara.push(tok);
        }
      }
      if (curPara.length) currentTokensByPara.push(curPara);
      renderSegmentedParagraphs();

      // Update book vocabulary stats
      const existing = new Set(state.bookScans[activeBook.id]?.lemmas || []);
      for (const para of currentTokensByPara) {
        for (const t of para) {
          if (t.isWord && (t.lemma || t.text)) existing.add(t.lemma || t.text);
        }
      }
      state.bookScans[activeBook.id] = { lang: activeBook.lang, lemmas: [...existing], updatedAt: Date.now() };
      saveState();
      renderComprehensionStats();
    }

    // Persist reading position to SQLite!
    saveBookProgress(activeBook.id, {
      currentPage: currentPageNum,
      totalPages: currentTotalPages,
      progressPct: pct,
    }).then(() => reloadBookshelf()).catch(() => {});

    window.scrollTo({ top: 0, behavior: 'smooth' });
  } catch (err) {
    content.innerHTML = `<div class="reader-empty"><strong>Could not load page</strong><span>${escapeHtml(err.message)}</span></div>`;
  }
}

function renderSegmentedParagraphs() {
  const content = document.querySelector('#book-content');
  const lang = state.activeLang;
  content.replaceChildren();
  applyReaderStyles();
  audioSentenceIdx = 0;

  for (const paraTokens of currentTokensByPara) {
    const pWrap = document.createElement('div');
    pWrap.className = 'reader-paragraph';
    const sentences = splitIntoSentences(paraTokens);

    for (const sentTokens of sentences) {
      const sentText = sentTokens.map(t => t.text).join('').trim();
      if (!sentText) continue;

      const sentWrap = document.createElement('span');
      sentWrap.className = 'sentence-unit';
      sentWrap.dataset.sentence = sentText;

      for (const tok of sentTokens) {
        if (tok.isWord) sentWrap.append(buildWordElement(tok, lang, sentText));
        else sentWrap.append(document.createTextNode(tok.text));
      }

      const tools = document.createElement('span');
      tools.className = 'sentence-tools';

      const listenBtn = document.createElement('button');
      listenBtn.type = 'button';
      listenBtn.className = 'sent-micro-btn';
      listenBtn.title = 'Listen to sentence';
      listenBtn.textContent = '🔊';
      listenBtn.onclick = ev => { ev.stopPropagation(); speakText(sentText, lang); };

      const transBtn = document.createElement('button');
      transBtn.type = 'button';
      transBtn.className = 'sent-micro-btn sent-trans-btn';
      transBtn.title = 'Translate this sentence inline';
      transBtn.textContent = '文A Translate';

      const inlineTrans = document.createElement('span');
      inlineTrans.className = 'inline-translation';
      inlineTrans.hidden = true;

      transBtn.onclick = async ev => {
        ev.stopPropagation();
        if (inlineTrans.dataset.loaded === 'true') {
          inlineTrans.hidden = !inlineTrans.hidden;
          transBtn.classList.toggle('active', !inlineTrans.hidden);
          return;
        }
        transBtn.disabled = true;
        inlineTrans.hidden = false;
        inlineTrans.textContent = 'Translating sentence…';
        try {
          const res = await translateSentence(lang, sentText);
          inlineTrans.textContent = res.translation || res.error || 'Translation unavailable.';
          inlineTrans.dataset.loaded = 'true';
          transBtn.classList.add('active');
        } catch (err) {
          inlineTrans.textContent = err.message;
        } finally {
          transBtn.disabled = false;
        }
      };

      tools.append(listenBtn, transBtn);
      sentWrap.append(tools, inlineTrans);
      pWrap.append(sentWrap);
    }
    content.append(pWrap);
  }
}

async function handleEpubClick(doc, iframeEl, event) {
  const range = doc.caretRangeFromPoint?.(event.clientX, event.clientY);
  if (!range || range.startContainer.nodeType !== 3) {
    hidePopover();
    return;
  }
  const textNode = range.startContainer;
  const text = textNode.textContent || '';
  const offset = range.startOffset;
  const lang = state.activeLang;

  let clickedWord = '';
  let wordStart = offset;
  let wordEnd = offset;

  if (lang === 'zh' || lang === 'ja') {
    const cjkCharRe = /[\u4E00-\u9FFF\u3400-\u4DBF々]/;
    const hitCharAt = idx => {
      if (idx < 0 || idx >= text.length) return null;
      const r = doc.createRange();
      r.setStart(textNode, idx);
      r.setEnd(textNode, idx + 1);
      const hit = [...r.getClientRects()].find(
        rc => rc.width > 0 && rc.height > 0 &&
          event.clientX >= rc.left - 2 && event.clientX <= rc.right + 2 &&
          event.clientY >= rc.top - 2 && event.clientY <= rc.bottom + 2
      );
      return hit ? { idx, ch: text[idx] } : null;
    };
    const exactChar = hitCharAt(offset) || hitCharAt(offset - 1);
    if (exactChar && cjkCharRe.test(exactChar.ch)) {
      // Single kanji/hanzi click -> instant lookup of that exact character (highlight XY for compounds)
      clickedWord = exactChar.ch;
      wordStart = exactChar.idx;
      wordEnd = exactChar.idx + 1;
    } else {
      const winStart = Math.max(0, offset - 10);
      const winEnd = Math.min(text.length, offset + 12);
      const snippet = text.slice(winStart, winEnd);
      const relOffset = offset - winStart;
      try {
        const seg = await segmentText(lang, snippet);
        let cursor = 0;
        for (const tok of seg.tokens || []) {
          const end = cursor + tok.text.length;
          if (relOffset >= cursor && relOffset <= end && tok.isWord) {
            clickedWord = tok.text;
            wordStart = winStart + cursor;
            wordEnd = winStart + end;
            break;
          }
          cursor = end;
        }
      } catch {}
      if (!clickedWord && exactChar) {
        clickedWord = exactChar.ch;
        wordStart = exactChar.idx;
        wordEnd = exactChar.idx + 1;
      }
    }
  } else {
    const left = text.slice(0, offset).match(/[\p{L}\p{M}'’-]+$/u)?.[0] || '';
    const right = text.slice(offset).match(/^[\p{L}\p{M}'’-]+/u)?.[0] || '';
    clickedWord = left + right;
    wordStart = offset - left.length;
    wordEnd = offset + right.length;
  }

  clickedWord = clickedWord.trim();
  if (!clickedWord || wordEnd <= wordStart) {
    hidePopover();
    return;
  }

  // Strictly verify the pointer landed directly ON the word's rendered bounding box
  // (prevents caretRangeFromPoint from snapping to nearby words when clicking margins or blank space!)
  const wordRange = doc.createRange();
  wordRange.setStart(textNode, Math.max(0, wordStart));
  wordRange.setEnd(textNode, Math.min(text.length, wordEnd));
  const rects = [...wordRange.getClientRects()];
  const hitRect = rects.find(
    r =>
      r.width > 0 &&
      r.height > 0 &&
      event.clientX >= r.left - 2 &&
      event.clientX <= r.right + 2 &&
      event.clientY >= r.top - 2 &&
      event.clientY <= r.bottom + 2
  );
  if (!hitRect) {
    hidePopover();
    return;
  }

  const blockText = textNode.parentElement?.innerText || text;
  const sentence = extractSentenceAround(blockText, clickedWord);
  const iframeRect = iframeEl.getBoundingClientRect();
  handleWordClick(clickedWord, sentence, {
    left: iframeRect.left + hitRect.left,
    right: iframeRect.left + hitRect.right,
    top: iframeRect.top + hitRect.top,
    bottom: iframeRect.top + hitRect.bottom,
    width: hitRect.width,
    height: hitRect.height,
  }, null);
}

function renderTocList(items, isPdf = false) {
  const list = document.querySelector('#toc-list');
  const tocBtn = document.querySelector('#toc-toggle');
  if (!list) return;
  list.replaceChildren();
  if (!items?.length) {
    if (tocBtn) tocBtn.hidden = true;
    list.innerHTML = '<p class="empty-bookmarks">No Table of Contents in this book.</p>';
    return;
  }
  if (tocBtn) tocBtn.hidden = false;

  const add = (entries, depth = 0) => {
    for (const item of entries) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'toc-item';
      const indent = isPdf ? Math.max(0, (item.level || 1) - 1) : depth;
      btn.style.paddingLeft = `${12 + indent * 14}px`;
      btn.textContent = isPdf ? `${item.label} (p. ${item.page})` : (item.label || 'Chapter').trim();
      btn.onclick = () => {
        if (isPdf) loadPdfOrTextPage(item.page);
        else if (item.href && epubRendition) epubRendition.display(item.href);
        document.querySelector('#toc-drawer').hidden = true;
      };
      list.append(btn);
      if (!isPdf && item.subitems?.length) add(item.subitems, depth + 1);
    }
  };
  add(items);
}

export async function openBook(book) {
  destroyEpub();
  hidePopover();
  activeBook = book;

  if (book.lang && LANGUAGES[book.lang] && state.activeLang !== book.lang) {
    state.activeLang = book.lang;
    saveState();
  }

  document.querySelector('#book-name').textContent = book.title || 'Untitled';
  document.querySelector('#pdf-orig-toggle').hidden = book.format !== 'pdf';
  document.querySelector('#pdf-original-wrap').hidden = true;
  document.querySelector('#toc-drawer').hidden = true;
  document.querySelector('#bookmarks-drawer').hidden = true;

  await refreshBookmarks();
  // Always scan the entire EPUB / PDF / Story in background so Unique Words & Seen Before are exact!
  ensureFullBookScan(book);

  if (book.format === 'epub') {
    const content = document.querySelector('#book-content');
    content.innerHTML = '<div class="reader-empty"><strong>Opening your EPUB…</strong></div>';
    if (!window.ePub) {
      content.innerHTML = '<div class="reader-empty"><strong>epub.js failed to load</strong><span>Check your internet connection.</span></div>';
      return;
    }
    try {
      const buffer = await fetchBookBinary(book.id);
      epubBook = window.ePub();
      await epubBook.open(buffer, 'binary');
      epubBook.locations.generate(1200).catch(() => {});

      const metaDir = (epubBook.packaging?.metadata?.direction || '').toLowerCase();
      const jaPref = state.settings.jaVertical || 'auto';
      const isCjkLang = state.activeLang === 'ja' || state.activeLang === 'zh';
      epubIsVertical = isCjkLang && (jaPref === 'vertical' || (jaPref === 'auto' && metaDir === 'rtl'));
      epubIsRtl = epubIsVertical || metaDir === 'rtl' || LANGUAGES[state.activeLang]?.dir === 'rtl';

      // Vertical RTL Japanese books MUST paginate horizontally RTL (scrolled-doc breaks vertical-rl!)
      const isPaginated = state.settings.epubFlow === 'paginated' || epubIsVertical;
      content.classList.add('epub-mode');
      content.classList.toggle('epub-scrolled', !isPaginated);
      content.classList.toggle('epub-paginated', isPaginated);
      content.classList.toggle('epub-vertical-rtl', epubIsVertical);
      const epubNav = document.querySelector('#epub-chapter-nav');
      if (epubNav) epubNav.hidden = false;

      const renderOpts = isPaginated
        ? { width: '100%', height: '100%', flow: 'paginated', spread: 'none' }
        : { width: '100%', flow: 'scrolled-doc', manager: 'default' };
      epubRendition = epubBook.renderTo(content, renderOpts);
      let wheelLock = 0;
      epubRendition.on('rendered', (_, view) => {
        content.querySelector('.reader-empty')?.remove();
        activeEpubDoc = view.document;

        // Auto-detect vertical-rl CSS in Japanese & Chinese EPUBs that omitted package direction="rtl"
        if ((state.activeLang === 'ja' || state.activeLang === 'zh') && (state.settings.jaVertical || 'auto') === 'auto' && !epubIsVertical && !epubAutoVertReopened) {
          try {
            const win = view.document.defaultView;
            const wm = (win?.getComputedStyle(view.document.documentElement)?.writingMode || '') + ' '
              + (win?.getComputedStyle(view.document.body)?.writingMode || '');
            if (wm.includes('vertical')) {
              epubAutoVertReopened = true;
              state.settings.jaVertical = 'vertical';
              reopenActiveEpubWithFlow();
              return;
            }
          } catch {}
        }

        syncEpubThemeAndFont();
        const iframe = view.iframe || content.querySelector('iframe');
        if (isPaginated) {
          view.document.addEventListener('wheel', ev => {
            const now = performance.now();
            const delta = Math.abs(ev.deltaY) >= Math.abs(ev.deltaX) ? ev.deltaY : ev.deltaX;
            if (Math.abs(delta) > 22 && now - wheelLock > 240) {
              ev.preventDefault();
              wheelLock = now;
              navigateBookPage(delta > 0 ? 'next' : 'prev');
            }
          }, { passive: false });
        }
        view.document.addEventListener('mouseup', () => {
          if (!iframe) return;
          const sel = view.document.getSelection();
          if (!sel || sel.isCollapsed || !sel.rangeCount) return;
          const range = sel.getRangeAt(0);
          const frag = range.cloneContents();
          frag.querySelectorAll('rt').forEach(el => el.remove());
          const txt = (frag.textContent || '').trim();
          if (!txt) return;
          const r = range.getBoundingClientRect();
          if (!r || (r.width === 0 && r.height === 0)) return;
          const ir = iframe.getBoundingClientRect();
          const blockText = range.startContainer?.parentElement?.innerText || '';
          handleTextSelection(txt, {
            left: ir.left + r.left, right: ir.left + r.right,
            top: ir.top + r.top, bottom: ir.top + r.bottom,
            width: r.width, height: r.height,
          }, blockText);
        });
        view.document.addEventListener('click', ev => {
          if (performance.now() - lastSelectionLookupAt < 260) return;
          const sel = view.document.getSelection();
          if (sel && !sel.isCollapsed && sel.toString().trim().length >= 1) return;
          if (iframe) handleEpubClick(view.document, iframe, ev);
        });
      });

      let relocateRaf = 0;
      epubRendition.on('relocated', loc => {
        if (!activeBook || !loc?.start?.cfi) return;
        const pct = typeof loc.start.percentage === 'number'
          ? Math.round(loc.start.percentage * 100)
          : (epubBook?.locations?.percentageFromCfi ? Math.round((epubBook.locations.percentageFromCfi(loc.start.cfi) || 0) * 100) : activeBook.progressPct || 0);
        const pg = loc.start.displayed?.page || 1;
        const tot = loc.start.displayed?.total || activeBook.totalPages || 1;
        cancelAnimationFrame(relocateRaf);
        relocateRaf = requestAnimationFrame(() => updateReaderLocationUI(pg, tot, pct));
        clearTimeout(relocationSaveTimer);
        relocationSaveTimer = setTimeout(() => {
          saveBookProgress(activeBook.id, {
            currentPage: pg,
            totalPages: tot,
            lastCfi: loc.start.cfi,
            progressPct: pct,
          }).catch(() => {});
        }, 1200);
      });

      const nav = await epubBook.loaded.navigation;
      renderTocList(nav?.toc || [], false);
      await epubRendition.display(book.lastCfi || undefined);
      updateReaderLocationUI(book.currentPage || 1, book.totalPages || 1, book.progressPct || 0);
      renderComprehensionStats();
    } catch (err) {
      content.classList.remove('epub-mode');
      content.innerHTML = `<div class="reader-empty"><strong>Could not open EPUB</strong><span>${escapeHtml(err.message)}</span></div>`;
    }
    return;
  }

  // PDF or Story / Text book -> load saved page directly!
  if (book.format === 'pdf') {
    fetchPdfToc(book.id).then(res => renderTocList(res.toc || [], true)).catch(() => renderTocList([], true));
  } else {
    renderTocList([], false);
  }
  await loadPdfOrTextPage(book.currentPage || 1);
}

// Highlight-to-lookup (single kanji/word or compound XY) and phrase translation for PDF & Story text mode
document.addEventListener('mouseup', () => {
  const content = document.querySelector('#book-content');
  if (!content || content.classList.contains('epub-mode')) return;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return;
  const range = sel.getRangeAt(0);
  if (!content.contains(range.commonAncestorContainer)) return;
  const frag = range.cloneContents();
  frag.querySelectorAll('rt, .sentence-tools, .inline-translation').forEach(el => el.remove());
  const selected = (frag.textContent || '').trim();
  if (!selected) return;
  const rect = range.getBoundingClientRect();
  if (rect.width > 0 || rect.height > 0) {
    const unit = range.startContainer?.parentElement?.closest?.('.sentence-unit');
    const blockText = unit?.dataset?.sentence || range.startContainer?.parentElement?.innerText || '';
    handleTextSelection(selected, rect, blockText);
  }
});
