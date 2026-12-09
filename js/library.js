/** Bookshelf grid, continue-reading hero, and EPUB/PDF upload handling. */
import { createTextBook, deleteLibraryBook, fetchLibrary, scanFullLibraryBook, uploadBookFile } from './api.js';
import { escapeHtml, LANGUAGES, state, toast } from './state.js';

let cachedBooks = [];
let cachedStats = { streakDays: 0, activeDays: 0, recentPages: 0 };
let shelfFilterLang = 'all';
let shelfSearch = '';
let manageMode = false;
let openBookCallback = null;

async function confirmAndDeleteBook(book) {
  if (!confirm(`Remove “${book.title}” and its bookmarks from your bookshelf?`)) return;
  try {
    await deleteLibraryBook(book.id);
    toast(`Removed “${book.title}” from bookshelf`);
    await reloadBookshelf();
  } catch (err) {
    toast(`Could not remove: ${err.message}`);
  }
}

function renderBookCoverHtml(book, large = false) {
  const langCfg = LANGUAGES[book.lang] || LANGUAGES.es;
  const [c1, c2, c3] = book.palette || ['#2f523b', '#4e7a5a', '#e8dfc8'];
  const fmtBadge = (book.format || 'book').toUpperCase();
  const isRtl = book.lang === 'ar';

  if (book.hasCover && book.coverUrl) {
    return `
      <div class="book-cover has-img ${large ? 'large' : ''}">
        <img src="${escapeHtml(book.coverUrl)}" alt="${escapeHtml(book.title)}" loading="lazy" />
        <div class="book-spine-sheen"></div>
        <span class="cover-pill">${escapeHtml(langCfg.short)} · ${escapeHtml(fmtBadge)}</span>
        ${book.bookmarkCount > 0 ? `<span class="cover-bm-ribbon" title="${book.bookmarkCount} bookmark(s)">🔖 ${book.bookmarkCount}</span>` : ''}
        <div class="cover-progress-track"><span style="width:${Math.min(100, book.progressPct || 0)}%"></span></div>
      </div>
    `;
  }

  return `
    <div class="book-cover generated ${large ? 'large' : ''}" style="--c1:${c1};--c2:${c2};--c3:${c3};">
      <div class="book-spine-sheen"></div>
      <span class="cover-pill">${escapeHtml(langCfg.short)} · ${escapeHtml(fmtBadge)}</span>
      ${book.bookmarkCount > 0 ? `<span class="cover-bm-ribbon" title="${book.bookmarkCount} bookmark(s)">🔖 ${book.bookmarkCount}</span>` : ''}
      <div class="cover-typo">
        ${book.level ? `<span class="cover-level">${escapeHtml(book.level)}</span>` : ''}
        <strong class="cover-title ${isRtl ? 'rtl-text' : ''}">${escapeHtml(book.title)}</strong>
        ${book.author ? `<span class="cover-author">${escapeHtml(book.author)}</span>` : ''}
      </div>
      <div class="cover-progress-track"><span style="width:${Math.min(100, book.progressPct || 0)}%"></span></div>
    </div>
  `;
}

function formatProgressLabel(book) {
  if (!book.lastOpenedAt && !book.progressPct) return 'Unread';
  if (book.format === 'pdf') return `Page ${book.currentPage} of ${book.totalPages} · ${Math.round(book.progressPct)}%`;
  if (book.format === 'epub') return `${Math.round(book.progressPct || 0)}% read`;
  return book.progressPct >= 95 ? 'Finished' : `${Math.round(book.progressPct || 0)}% read`;
}

function renderContinueReadingHero() {
  const hero = document.querySelector('#continue-hero');
  if (!hero) return;

  const recent = cachedBooks.find(b => b.lastOpenedAt > 0) || cachedBooks[0];
  if (!recent) {
    hero.innerHTML = `
      <div class="hero-empty">
        <p class="eyebrow">YOUR LIBRARY</p>
        <h2>Upload your first EPUB or PDF to start reading</h2>
        <p>Every book saves your exact reading spot, bookmarks, and mined vocabulary automatically.</p>
      </div>
    `;
    return;
  }

  const langCfg = LANGUAGES[recent.lang] || LANGUAGES.es;
  const pct = Math.round(recent.progressPct || 0);
  hero.innerHTML = `
    <div class="hero-book-wrap">
      ${renderBookCoverHtml(recent, true)}
      <div class="hero-meta">
        <div class="hero-badges">
          <span class="eyebrow">${recent.lastOpenedAt > 0 ? 'CONTINUE READING' : 'FEATURED ON YOUR SHELF'}</span>
          <span class="streak-pill" title="Days you've read in a row">🔥 ${cachedStats.streakDays || 0} day streak</span>
        </div>
        <h2 class="hero-book-title ${recent.lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(recent.title)}</h2>
        <p class="hero-book-sub">
          ${recent.author ? `${escapeHtml(recent.author)} · ` : ''}${escapeHtml(langCfg.name)} (${escapeHtml(langCfg.native)}) · ${escapeHtml(recent.format.toUpperCase())}
        </p>
        ${recent.scanned ? `
          <div class="hero-vocab-strip">
            <span><strong>${(recent.uniqueWords || 0).toLocaleString()}</strong> unique words</span>
            <span>·</span>
            <span><strong>${(recent.seenBefore || 0).toLocaleString()}</strong> seen before</span>
            <span>·</span>
            <span class="readiness-pill tier-${escapeHtml(recent.readinessTier || 'intensive')}">${Math.round(recent.readinessPct || 0)}% · ${escapeHtml(recent.readinessLabel || 'Intensive')}</span>
          </div>
        ` : ''}
        <div class="hero-progress-row">
          <div class="hero-progress-bar"><span style="width:${pct}%"></span></div>
          <span>${escapeHtml(formatProgressLabel(recent))}</span>
        </div>
        <div class="hero-actions">
          <button type="button" class="action-button primary hero-cta" id="hero-continue-btn">
            ${recent.lastOpenedAt > 0 ? 'Resume Reading →' : 'Start Reading →'}
          </button>
          <button type="button" class="action-button danger-subtle" id="hero-remove-btn" title="Remove from bookshelf">Remove</button>
          ${recent.bookmarkCount > 0 ? `<span class="hero-bm-meta">🔖 ${recent.bookmarkCount} saved bookmark${recent.bookmarkCount === 1 ? '' : 's'}</span>` : ''}
        </div>
      </div>
    </div>
  `;

  hero.querySelector('#hero-continue-btn')?.addEventListener('click', () => {
    openBookCallback?.(recent);
  });
  hero.querySelector('#hero-remove-btn')?.addEventListener('click', () => {
    confirmAndDeleteBook(recent);
  });
}

function renderBookshelfGrid() {
  const grid = document.querySelector('#bookshelf-grid');
  const countEl = document.querySelector('#shelf-count');
  if (!grid) return;

  const filtered = cachedBooks.filter(b => {
    if (shelfFilterLang !== 'all' && b.lang !== shelfFilterLang) return false;
    if (shelfSearch) {
      const q = shelfSearch.toLowerCase();
      return (
        (b.title || '').toLowerCase().includes(q) ||
        (b.author || '').toLowerCase().includes(q) ||
        (b.format || '').toLowerCase().includes(q)
      );
    }
    return true;
  });

  if (countEl) countEl.textContent = `${filtered.length} book${filtered.length === 1 ? '' : 's'}`;
  grid.replaceChildren();

  if (!filtered.length) {
    grid.innerHTML = `<div class="shelf-empty">No books match this filter yet. Drag &amp; drop a <b>.pdf</b> or <b>.epub</b> above to add one!</div>`;
    return;
  }

  grid.classList.toggle('manage-mode', manageMode);
  for (const book of filtered) {
    const card = document.createElement('article');
    card.className = 'shelf-book';
    card.innerHTML = `
      <div class="shelf-cover-wrap">
        <div class="shelf-cover-hit" role="button" tabindex="0" aria-label="Open ${escapeHtml(book.title)}">
          ${renderBookCoverHtml(book, false)}
        </div>
        <button type="button" class="cover-remove-btn" title="Remove “${escapeHtml(book.title)}” from bookshelf" aria-label="Remove ${escapeHtml(book.title)}">×</button>
      </div>
      <div class="shelf-book-info">
        <strong class="shelf-book-title ${book.lang === 'ar' ? 'rtl-text' : ''}" title="${escapeHtml(book.title)}">${escapeHtml(book.title)}</strong>
        <div class="shelf-book-vocab">
          ${book.scanned
            ? `<b>${(book.uniqueWords || 0).toLocaleString()}</b> words · <b>${(book.seenBefore || 0).toLocaleString()}</b> seen`
            : 'Scanning vocabulary…'}
        </div>
        ${book.scanned ? `<div class="shelf-readiness"><span class="readiness-pill small tier-${escapeHtml(book.readinessTier || 'intensive')}">${Math.round(book.readinessPct || 0)}% ${escapeHtml(book.readinessLabel || '')}</span></div>` : ''}
        <div class="shelf-book-foot">
          <span class="shelf-book-prog">${escapeHtml(formatProgressLabel(book))}</span>
          <button type="button" class="shelf-del-btn" title="Remove from bookshelf">Remove</button>
        </div>
      </div>
    `;

    const hit = card.querySelector('.shelf-cover-hit');
    hit.addEventListener('click', () => openBookCallback?.(book));
    hit.addEventListener('keydown', ev => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        openBookCallback?.(book);
      }
    });

    const onRemove = ev => {
      ev.stopPropagation();
      confirmAndDeleteBook(book);
    };
    card.querySelector('.cover-remove-btn')?.addEventListener('click', onRemove);
    card.querySelector('.shelf-del-btn')?.addEventListener('click', onRemove);

    grid.append(card);
  }
}

let backgroundScanRunning = false;

async function scanUnscannedBooksInBackground() {
  if (backgroundScanRunning) return;
  const pending = cachedBooks.filter(b => !b.scanned);
  if (!pending.length) return;
  backgroundScanRunning = true;
  try {
    for (const book of pending) {
      await scanFullLibraryBook(book.id).catch(() => {});
    }
    const data = await fetchLibrary('all');
    cachedBooks = data.books || [];
    cachedStats = data.stats || cachedStats;
    renderContinueReadingHero();
    renderBookshelfGrid();
  } finally {
    backgroundScanRunning = false;
  }
}

export async function reloadBookshelf() {
  try {
    const data = await fetchLibrary('all');
    cachedBooks = data.books || [];
    cachedStats = data.stats || { streakDays: 0, activeDays: 0, recentPages: 0 };
  } catch (err) {
    console.warn('Could not load library:', err);
  }
  renderContinueReadingHero();
  renderBookshelfGrid();
  if (cachedBooks.some(b => !b.scanned)) {
    scanUnscannedBooksInBackground();
  }
  return cachedBooks;
}

export function getLibraryBooks() {
  return cachedBooks;
}

async function handleUploadFiles(files, lang) {
  const list = [...(files || [])].filter(f => /\.(epub|pdf)$/i.test(f.name));
  if (!list.length) {
    toast('Please choose a .pdf or .epub file');
    return;
  }
  const statusEl = document.querySelector('#upload-status');
  for (const file of list) {
    if (statusEl) statusEl.textContent = `Importing “${file.name}” (${LANGUAGES[lang].name})…`;
    try {
      const res = await uploadBookFile(file, lang);
      await reloadBookshelf();
      toast(`Added “${res.book.title}” to your bookshelf!`);
      if (list.length === 1 && res.book) {
        openBookCallback?.(res.book);
      }
    } catch (err) {
      toast(`Upload failed: ${err.message}`);
    }
  }
  if (statusEl) statusEl.textContent = 'Drop .epub or .pdf books here — covers, pages & bookmarks are saved automatically.';
}

export function initBookshelf({ onOpenBook }) {
  openBookCallback = onOpenBook;

  // Language filter pills
  document.querySelectorAll('#shelf-filters [data-shelf-lang]').forEach(btn => {
    btn.addEventListener('click', () => {
      shelfFilterLang = btn.dataset.shelfLang;
      document.querySelectorAll('#shelf-filters [data-shelf-lang]').forEach(b =>
        b.classList.toggle('active', b.dataset.shelfLang === shelfFilterLang)
      );
      renderBookshelfGrid();
    });
  });

  document.querySelector('#shelf-search')?.addEventListener('input', ev => {
    shelfSearch = ev.target.value.trim();
    renderBookshelfGrid();
  });

  const manageBtn = document.querySelector('#shelf-manage-toggle');
  manageBtn?.addEventListener('click', () => {
    manageMode = !manageMode;
    manageBtn.classList.toggle('active', manageMode);
    manageBtn.textContent = manageMode ? '✓ Done Managing' : '🗑 Manage Books';
    renderBookshelfGrid();
  });

  // Upload file input + drag-and-drop zone
  const uploadLangSel = document.querySelector('#upload-lang-select');
  const fileInput = document.querySelector('#shelf-file-input');
  const dropzone = document.querySelector('#upload-dropzone');

  if (uploadLangSel) uploadLangSel.value = state.activeLang;

  fileInput?.addEventListener('change', async ev => {
    const lang = uploadLangSel?.value || state.activeLang;
    await handleUploadFiles(ev.target.files, lang);
    ev.target.value = '';
  });

  if (dropzone) {
    ['dragenter', 'dragover'].forEach(evt => {
      dropzone.addEventListener(evt, ev => {
        ev.preventDefault();
        dropzone.classList.add('dragover');
      });
    });
    ['dragleave', 'drop'].forEach(evt => {
      dropzone.addEventListener(evt, ev => {
        ev.preventDefault();
        dropzone.classList.remove('dragover');
      });
    });
    dropzone.addEventListener('drop', async ev => {
      const lang = uploadLangSel?.value || state.activeLang;
      await handleUploadFiles(ev.dataTransfer?.files, lang);
    });
  }

  // Paste text modal/panel -> saves persistently to the bookshelf!
  const pasteToggle = document.querySelector('#shelf-paste-toggle');
  const pastePanel = document.querySelector('#paste-panel');
  pasteToggle?.addEventListener('click', () => {
    pastePanel.hidden = !pastePanel.hidden;
    if (!pastePanel.hidden) document.querySelector('#paste-text')?.focus();
  });
  document.querySelector('#paste-cancel')?.addEventListener('click', () => { pastePanel.hidden = true; });
  document.querySelector('#paste-open')?.addEventListener('click', async () => {
    const text = document.querySelector('#paste-text').value.trim();
    if (!text) { toast('Paste some text first'); return; }
    const title = document.querySelector('#paste-title').value.trim() || `${LANGUAGES[state.activeLang].name} Passage`;
    const lang = uploadLangSel?.value || state.activeLang;
    try {
      const res = await createTextBook(lang, title, text);
      document.querySelector('#paste-text').value = '';
      document.querySelector('#paste-title').value = '';
      pastePanel.hidden = true;
      await reloadBookshelf();
      toast(`Saved “${res.book.title}” to your bookshelf`);
      openBookCallback?.(res.book);
    } catch (err) {
      toast(`Could not save passage: ${err.message}`);
    }
  });
}
