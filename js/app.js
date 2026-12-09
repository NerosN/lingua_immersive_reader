/** Lingua frontend entry point. */
import { fetchEncounters, fetchHealth, fetchKnownWords, fetchTtsVoices, pullAppUpdates, restoreStarterBooks } from './api.js';
import { renderImmersionDashboard } from './dashboard.js';
import { initGrammarLab } from './grammar.js';
import { getLibraryBooks, initBookshelf, reloadBookshelf } from './library.js';
import { getActivePopoverState, hidePopover, revealActivePopoverMeaning } from './popover.js?v=20261209-6';
import {
  getActiveBook,
  isActiveBookRtl,
  jumpToPage,
  markCurrentPageKnown,
  navigateBookPage,
  openBook,
  refreshWordDecorations,
  renderComprehensionStats,
  reopenActiveEpubWithFlow,
  saveCurrentBookmark,
  stepReadAloud,
  stopReadAloud,
  syncEpubThemeAndFont,
  toggleParallelTranslations,
  togglePdfOriginalView,
  toggleReadAloud,
} from './reader.js?v=20261209-6';
import { initWordBank, renderWordBank } from './srs.js';
import {
  applyTheme,
  escapeHtml,
  LANGUAGES,
  mergeServerEncounters,
  mergeServerKnown,
  onStateChange,
  saveState,
  setWordStatus,
  speakText,
  state,
  toast,
} from './state.js';

let grammarLab = null;

function switchView(viewName) {
  document.querySelectorAll('.nav-tab').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });
  document.querySelectorAll('.app-view').forEach(sec => {
    sec.hidden = sec.id !== `view-${viewName}`;
  });
  hidePopover();
  if (viewName !== 'reader') stopReadAloud();
  if (viewName === 'library') reloadBookshelf();
  if (viewName === 'lab') grammarLab?.refreshForLang();
  if (viewName === 'bank') renderWordBank();
  if (viewName === 'progress') renderImmersionDashboard();
}

function updateReadingAidControls() {
  const lang = state.activeLang;
  const furiWrap = document.querySelector('#ctrl-furigana-wrap');
  const jaDirWrap = document.querySelector('#ctrl-ja-dir-wrap');
  const pyWrap = document.querySelector('#ctrl-pinyin-wrap');
  const toneWrap = document.querySelector('#ctrl-tone-wrap');
  const rtlBadge = document.querySelector('#ctrl-rtl-badge');

  if (furiWrap) furiWrap.hidden = lang !== 'ja';
  if (jaDirWrap) jaDirWrap.hidden = lang !== 'ja' && lang !== 'zh';
  if (pyWrap) pyWrap.hidden = lang !== 'zh';
  if (toneWrap) toneWrap.hidden = lang !== 'zh';
  if (rtlBadge) rtlBadge.hidden = lang !== 'ar';

  const setVal = (sel, val) => { const el = document.querySelector(sel); if (el) el.value = val; };
  const setChk = (sel, val) => { const el = document.querySelector(sel); if (el) el.checked = Boolean(val); };
  setVal('#furigana-select', state.settings.furiganaMode);
  setVal('#ja-vertical-select', state.settings.jaVertical || 'auto');
  setVal('#pinyin-select', state.settings.pinyinMode);
  setVal('#epub-flow-select', state.settings.epubFlow || 'scrolled');
  setChk('#tone-colors-toggle', state.settings.toneColors);
  setChk('#highlights-toggle', state.settings.showHighlights);
  setChk('#autotrans-toggle', state.settings.autoTranslateSentence);
  setChk('#recall-toggle', state.settings.recallOnRepeat);

  const speedBtn = document.querySelector('#audio-speed-btn');
  if (speedBtn) speedBtn.textContent = `${Number(state.settings.ttsRate || 0.85).toFixed(2)}×`;
}

function syncLanguageUI(lang) {
  if (!LANGUAGES[lang]) return;
  state.activeLang = lang;
  saveState();
  applyTheme();
  document.querySelectorAll('.lang-tab').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.lang === lang);
  });
  const uploadLang = document.querySelector('#upload-lang-select');
  if (uploadLang) uploadLang.value = lang;
  const pasteText = document.querySelector('#paste-text');
  if (pasteText) {
    pasteText.placeholder = LANGUAGES[lang].placeholder;
    pasteText.dir = LANGUAGES[lang].dir;
  }
  updateReadingAidControls();
  renderWordBank();
  if (!document.querySelector('#view-lab').hidden) grammarLab?.refreshForLang();
  if (!document.querySelector('#view-progress').hidden) renderImmersionDashboard();
}

async function handleOpenBookFromShelf(book) {
  syncLanguageUI(book.lang || state.activeLang);
  switchView('reader');
  await openBook(book);
  updateReadingAidControls();
}

async function refreshHealthBanner() {
  const el = document.querySelector('#settings-health');
  const pill = document.querySelector('#dict-status-pill');
  try {
    const h = await fetchHealth();
    const d = h.dictionaries || {};
    const total = (d.es || 0) + (d.fr || 0) + (d.la || 0) + (d.zh || 0) + (d.ja || 0) + (d.ar || 0);
    if (pill) {
      pill.textContent = `${Math.round(total / 1000)}k dicts`;
      pill.title = `ES: ${(d.es || 0).toLocaleString()} · FR: ${(d.fr || 0).toLocaleString()} · LA: ${(d.la || 0).toLocaleString()} · ZH: ${(d.zh || 0).toLocaleString()} · JA: ${(d.ja || 0).toLocaleString()} · AR: ${(d.ar || 0).toLocaleString()}`;
    }
    if (el) {
      el.innerHTML = `
        <div class="health-grid">
          <div><span>Spanish</span><strong>${(d.es || 0).toLocaleString()}</strong></div>
          <div><span>French</span><strong>${(d.fr || 0).toLocaleString()}</strong></div>
          <div><span>Latin</span><strong>${(d.la || 0).toLocaleString()}</strong></div>
          <div><span>Chinese</span><strong>${(d.zh || 0).toLocaleString()}</strong></div>
          <div><span>Japanese</span><strong>${(d.ja || 0).toLocaleString()}</strong></div>
          <div><span>Arabic</span><strong>${(d.ar || 0).toLocaleString()}</strong></div>
        </div>
        <p class="health-note">Backend online · SQLite bookshelf &amp; bookmarks active · ${h.aiConfigured ? `AI Coach ready (${escapeHtml(h.aiProvider)})` : 'Add optional OpenAI/Gemini key above'}</p>
      `;
    }
  } catch {
    if (pill) pill.textContent = 'Offline';
    if (el) el.innerHTML = '<p class="grammar-explanation-error">Backend unreachable. Start Lingua with Start Lingua.bat.</p>';
  }
}

function initSettingsModal() {
  const modal = document.querySelector('#settings-modal');
  const openBtn = document.querySelector('#settings-open');
  const closeBtn = document.querySelector('#settings-close');
  const saveBtn = document.querySelector('#settings-save');

  const provSel = document.querySelector('#set-ai-provider');
  const keyInput = document.querySelector('#set-ai-key');
  const modelInput = document.querySelector('#set-ai-model');
  const ttsInput = document.querySelector('#set-tts-rate');
  const ttsVal = document.querySelector('#set-tts-val');
  const voiceSel = document.querySelector('#set-tts-voice');
  const voiceLangLbl = document.querySelector('#set-voice-lang');
  let voiceCatalog = {};

  fetchTtsVoices().then(res => { voiceCatalog = res.voices || {}; }).catch(() => {});

  function syncForm() {
    const lang = state.activeLang;
    provSel.value = state.settings.aiProvider || 'auto';
    keyInput.value = state.settings.aiKey || '';
    modelInput.value = state.settings.aiModel || '';
    ttsInput.value = String(state.settings.ttsRate || 0.85);
    ttsVal.textContent = `${Number(ttsInput.value).toFixed(2)}×`;
    if (voiceLangLbl) voiceLangLbl.textContent = LANGUAGES[lang]?.name || lang;
    if (voiceSel) {
      const list = voiceCatalog[lang] || [];
      voiceSel.replaceChildren();
      for (const v of list) {
        const opt = document.createElement('option');
        opt.value = v.id;
        opt.textContent = v.label;
        voiceSel.append(opt);
      }
      if (state.settings.ttsVoices?.[lang]) voiceSel.value = state.settings.ttsVoices[lang];
    }
    document.querySelectorAll('#settings-themes [data-theme-pick]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.themePick === state.settings.theme);
    });
  }

  document.querySelector('#set-voice-test')?.addEventListener('click', () => {
    const lang = state.activeLang;
    state.settings.ttsVoices ??= {};
    if (voiceSel?.value) state.settings.ttsVoices[lang] = voiceSel.value;
    state.settings.ttsRate = Number(ttsInput.value) || 0.85;
    const samples = {
      es: 'Hola, esta es tu nueva voz natural para leer libros en español.',
      fr: 'Bonjour, voici votre nouvelle voix naturelle pour lire vos livres en français.',
      la: 'Salvē! Haec est vōx nova ad librōs Latīnōs legendōs.',
      zh: '你好，这是为你朗读中文书籍的自然人声。',
      ja: 'こんにちは。これは本を自然に読み上げる音声です。',
      ar: 'مرحباً، هذا هو الصوت الطبيعي الجديد لقراءة الكتب العربية.',
    };
    speakText(samples[lang] || samples.es, lang, false);
  });

  openBtn?.addEventListener('click', () => { syncForm(); refreshHealthBanner(); modal.hidden = false; });
  closeBtn?.addEventListener('click', () => { modal.hidden = true; });
  modal?.addEventListener('click', ev => { if (ev.target === modal) modal.hidden = true; });
  ttsInput?.addEventListener('input', () => { ttsVal.textContent = `${Number(ttsInput.value).toFixed(2)}×`; });

  document.querySelectorAll('#settings-themes [data-theme-pick]').forEach(btn => {
    btn.onclick = () => {
      state.settings.theme = btn.dataset.themePick;
      saveState();
      applyTheme();
      syncEpubThemeAndFont();
      syncForm();
    };
  });

  saveBtn?.addEventListener('click', () => {
    state.settings.aiProvider = provSel.value;
    state.settings.aiKey = keyInput.value.trim();
    state.settings.aiModel = modelInput.value.trim();
    state.settings.ttsRate = Number(ttsInput.value) || 0.85;
    state.settings.ttsVoices ??= {};
    if (voiceSel?.value) state.settings.ttsVoices[state.activeLang] = voiceSel.value;
    saveState();
    updateReadingAidControls();
    modal.hidden = true;
    toast('Settings saved');
  });

  document.querySelector('#settings-pull-updates')?.addEventListener('click', async ev => {
    const btn = ev.currentTarget;
    const msg = document.querySelector('#settings-update-msg');
    btn.disabled = true;
    if (msg) msg.textContent = 'Checking for updates…';
    try {
      const res = await pullAppUpdates();
      if (msg) msg.textContent = res.message || 'Checked.';
      if (res.updated) toast('Updates pulled! Reloading…');
    } catch (err) {
      if (msg) msg.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  document.querySelector('#settings-restore-samples')?.addEventListener('click', async () => {
    try {
      await restoreStarterBooks();
      await reloadBookshelf();
      toast('Starter stories restored to your bookshelf');
    } catch (err) {
      toast(`Could not restore: ${err.message}`);
    }
  });
}

function initKeyboardShortcuts() {
  document.addEventListener('keydown', ev => {
    const tag = document.activeElement?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

    if (ev.key === 'Escape') {
      hidePopover();
      document.querySelector('#settings-modal').hidden = true;
      document.querySelector('#toc-drawer').hidden = true;
      document.querySelector('#bookmarks-drawer').hidden = true;
      document.querySelector('#aids-popover').hidden = true;
      return;
    }

    const popState = getActivePopoverState();
    if (popState && (ev.key === ' ' || ev.key.toLowerCase() === 'r')) {
      const revealBtn = document.querySelector('#pop-reveal-btn');
      if (revealBtn && !revealBtn.hidden) {
        ev.preventDefault();
        revealActivePopoverMeaning();
        return;
      }
    }
    if (popState && popState.lemma && ['1', '2', '3', '4'].includes(ev.key)) {
      const map = { '1': 'new', '2': 'learning', '3': 'known', '4': 'ignored' };
      setWordStatus(popState.lang, popState.lemma, map[ev.key]);
      popState.onStatusUpdated?.();
      document.querySelectorAll('#word-popover .status-pill').forEach(b => b.classList.toggle('active', b.dataset.status === map[ev.key]));
      toast(`Marked “${popState.lemma}” as ${map[ev.key]}`);
      return;
    }

    if (!document.querySelector('#view-reader').hidden) {
      const rtl = isActiveBookRtl();
      if (ev.key === 'ArrowRight') { ev.preventDefault(); navigateBookPage(rtl ? 'prev' : 'next'); }
      if (ev.key === 'ArrowLeft') { ev.preventDefault(); navigateBookPage(rtl ? 'next' : 'prev'); }
    }
  });
}

async function boot() {
  applyTheme();
  grammarLab = initGrammarLab();
  initWordBank();
  initSettingsModal();
  initKeyboardShortcuts();
  initBookshelf({ onOpenBook: handleOpenBookFromShelf });

  onStateChange(() => {
    renderWordBank();
    renderComprehensionStats();
  });

  // Top navigation tabs
  document.querySelectorAll('.nav-tab').forEach(btn => {
    btn.onclick = async () => {
      if (btn.dataset.view === 'reader' && !getActiveBook()) {
        const books = getLibraryBooks();
        if (books.length) {
          await handleOpenBookFromShelf(books[0]);
          return;
        }
      }
      switchView(btn.dataset.view);
    };
  });

  // Back to Bookshelf button in Reader header
  document.querySelector('#back-to-shelf')?.addEventListener('click', () => switchView('library'));

  // Language quick switcher
  document.querySelectorAll('.lang-tab').forEach(btn => {
    btn.onclick = () => syncLanguageUI(btn.dataset.lang);
  });

  // Theme cycle button
  const themes = ['paper', 'sepia', 'dark', 'midnight'];
  document.querySelector('#theme-cycle')?.addEventListener('click', () => {
    const idx = themes.indexOf(state.settings.theme);
    state.settings.theme = themes[(idx + 1) % themes.length];
    saveState();
    applyTheme();
    syncEpubThemeAndFont();
    toast(`Theme: ${state.settings.theme}`);
  });

  // Display & reading aids popover
  const aidsPop = document.querySelector('#aids-popover');
  document.querySelector('#aids-toggle-btn')?.addEventListener('click', ev => {
    ev.stopPropagation();
    aidsPop.hidden = !aidsPop.hidden;
    document.querySelector('#bookmarks-drawer').hidden = true;
    document.querySelector('#toc-drawer').hidden = true;
  });
  document.addEventListener('click', ev => {
    if (aidsPop && !aidsPop.hidden && !aidsPop.contains(ev.target) && !ev.target.closest('#aids-toggle-btn')) {
      aidsPop.hidden = true;
    }
  });

  // Display / Reading Aids controls
  document.querySelector('#furigana-select')?.addEventListener('change', ev => { state.settings.furiganaMode = ev.target.value; saveState(); refreshWordDecorations(); });
  document.querySelector('#ja-vertical-select')?.addEventListener('change', async ev => {
    state.settings.jaVertical = ev.target.value;
    saveState();
    await reopenActiveEpubWithFlow();
    updateReadingAidControls();
  });
  document.querySelector('#ja-vertical-quick')?.addEventListener('click', async () => {
    const next = state.settings.jaVertical === 'vertical' ? 'horizontal' : 'vertical';
    state.settings.jaVertical = next;
    saveState();
    await reopenActiveEpubWithFlow();
    updateReadingAidControls();
    toast(next === 'vertical' ? 'Vertical (RTL) mode' : 'Horizontal (LTR) mode');
  });
  document.querySelector('#epub-flow-quick')?.addEventListener('click', async () => {
    const next = state.settings.epubFlow === 'paginated' ? 'scrolled' : 'paginated';
    state.settings.epubFlow = next;
    saveState();
    await reopenActiveEpubWithFlow();
    updateReadingAidControls();
    toast(next === 'paginated' ? 'Paginated page-by-page mode' : 'Continuous scroll mode');
  });
  document.querySelector('#pinyin-select')?.addEventListener('change', ev => { state.settings.pinyinMode = ev.target.value; saveState(); refreshWordDecorations(); });
  document.querySelector('#epub-flow-select')?.addEventListener('change', async ev => {
    state.settings.epubFlow = ev.target.value;
    saveState();
    await reopenActiveEpubWithFlow();
    updateReadingAidControls();
  });
  document.querySelector('#tone-colors-toggle')?.addEventListener('change', ev => { state.settings.toneColors = ev.target.checked; saveState(); refreshWordDecorations(); });
  document.querySelector('#highlights-toggle')?.addEventListener('change', ev => { state.settings.showHighlights = ev.target.checked; saveState(); refreshWordDecorations(); });
  document.querySelector('#autotrans-toggle')?.addEventListener('change', ev => { state.settings.autoTranslateSentence = ev.target.checked; saveState(); });
  document.querySelector('#recall-toggle')?.addEventListener('change', ev => { state.settings.recallOnRepeat = ev.target.checked; saveState(); });
  document.querySelector('#font-down')?.addEventListener('click', () => { state.settings.fontSize = Math.max(15, state.settings.fontSize - 1); saveState(); refreshWordDecorations(); });
  document.querySelector('#font-up')?.addEventListener('click', () => { state.settings.fontSize = Math.min(30, state.settings.fontSize + 1); saveState(); refreshWordDecorations(); });
  document.querySelectorAll('#aids-themes [data-theme-quick]').forEach(btn => {
    btn.onclick = () => { state.settings.theme = btn.dataset.themeQuick; saveState(); applyTheme(); syncEpubThemeAndFont(); };
  });

  // Reader toolbar actions
  document.querySelector('#parallel-toggle')?.addEventListener('click', () => toggleParallelTranslations());
  document.querySelector('#pdf-orig-toggle')?.addEventListener('click', () => togglePdfOriginalView());
  document.querySelector('#inspector-toggle-btn')?.addEventListener('click', () => {
    const col = document.querySelector('#reader-inspector-col');
    if (col) col.hidden = !col.hidden;
  });

  // TOC drawer
  document.querySelector('#toc-toggle')?.addEventListener('click', () => {
    const d = document.querySelector('#toc-drawer');
    d.hidden = !d.hidden;
    document.querySelector('#bookmarks-drawer').hidden = true;
  });
  document.querySelector('#toc-close')?.addEventListener('click', () => { document.querySelector('#toc-drawer').hidden = true; });

  // Persistent Bookmarks drawer
  const bmDrawer = document.querySelector('#bookmarks-drawer');
  document.querySelector('#bookmark-toggle-btn')?.addEventListener('click', () => {
    bmDrawer.hidden = !bmDrawer.hidden;
    document.querySelector('#toc-drawer').hidden = true;
  });
  document.querySelector('#bm-close')?.addEventListener('click', () => { bmDrawer.hidden = true; });
  document.querySelector('#bm-save-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const noteEl = document.querySelector('#bm-note-input');
    await saveCurrentBookmark(noteEl?.value || '');
    if (noteEl) noteEl.value = '';
  });

  // Bottom audio bar and page navigation
  document.querySelector('#audio-play-btn')?.addEventListener('click', toggleReadAloud);
  document.querySelector('#audio-prev-btn')?.addEventListener('click', () => stepReadAloud(-1));
  document.querySelector('#audio-next-btn')?.addEventListener('click', () => stepReadAloud(1));
  const speeds = [0.70, 0.85, 0.95, 1.10];
  document.querySelector('#audio-speed-btn')?.addEventListener('click', () => {
    const cur = Number(state.settings.ttsRate) || 0.85;
    const next = speeds.find(s => s > cur + 0.02) || speeds[0];
    state.settings.ttsRate = next;
    saveState();
    updateReadingAidControls();
  });

  document.querySelector('#mark-page-known-btn')?.addEventListener('click', () => markCurrentPageKnown());
  document.querySelector('#page-prev-btn')?.addEventListener('click', () => navigateBookPage('prev'));
  document.querySelector('#page-next-btn')?.addEventListener('click', () => navigateBookPage('next'));
  document.querySelector('#epub-chap-prev')?.addEventListener('click', () => navigateBookPage('prev'));
  document.querySelector('#epub-chap-next')?.addEventListener('click', () => navigateBookPage('next'));
  document.querySelector('#page-jump-input')?.addEventListener('change', ev => jumpToPage(ev.target.value));

  syncLanguageUI(state.activeLang);
  refreshHealthBanner();
  // Hydrate persistent cross-book encounter & known-word memory from SQLite
  Promise.all(
    Object.keys(LANGUAGES).flatMap(code => [
      fetchEncounters(code).then(res => mergeServerEncounters(code, res.encounters)).catch(() => {}),
      fetchKnownWords(code).then(res => mergeServerKnown(code, res.lemmas)).catch(() => {}),
    ])
  ).then(() => renderComprehensionStats());
  await reloadBookshelf();
  switchView('library');
}

boot();
