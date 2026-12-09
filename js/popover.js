/** Floating word and selection popovers with active recall, conjugations, and on-demand translation. */
import { explainGrammar, fetchWordFamily, translateSentence } from './api.js';
import { renderConjugationMatrix } from './grammar.js';
import { escapeHtml, getWordStatus, mineCard, setWordStatus, speakText, state, toast } from './state.js';

function renderStarsHtml(freq) {
  if (!freq || !freq.stars) return '';
  const n = Math.max(1, Math.min(5, Number(freq.stars)));
  const stars = '★'.repeat(n) + '☆'.repeat(5 - n);
  return `<span class="freq-badge freq-${n}" title="Word frequency: ${escapeHtml(freq.label || '')}"><span class="freq-stars">${stars}</span> ${escapeHtml(freq.label || '')}</span>`;
}

let activePopoverState = null;

export function hidePopover() {
  const pop = document.querySelector('#word-popover');
  if (pop) pop.hidden = true;
  activePopoverState = null;
}

export function getActivePopoverState() {
  return activePopoverState;
}

export function revealActivePopoverMeaning() {
  const btn = document.querySelector('#pop-reveal-btn');
  if (btn && !btn.hidden) btn.click();
}

export function showLoadingPopover(anchorRect, word, lang = state.activeLang) {
  const pop = document.querySelector('#word-popover');
  if (!pop || !anchorRect) return;
  pop.innerHTML = `
    <div class="pop-top">
      <div class="pop-title-block">
        <div class="pop-word-row">
          <strong class="pop-word ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(word)}</strong>
        </div>
      </div>
      <div class="pop-top-btns">
        <button type="button" class="icon-btn" id="pop-close" title="Close (Esc)">×</button>
      </div>
    </div>
    <p class="meaning-muted" style="margin:4px 0 0;">Looking up…</p>
  `;
  pop.hidden = false;
  pop.querySelector('#pop-close').onclick = hidePopover;
  positionPopover(pop, anchorRect, 340);
}

function positionPopover(pop, anchorRect, maxWidth = 410) {
  const popWidth = Math.min(maxWidth, window.innerWidth - 20);
  pop.style.width = `${popWidth}px`;
  const maxHeight = Math.max(240, window.innerHeight - 92);
  pop.style.maxHeight = `${maxHeight}px`;
  const popHeight = Math.min(pop.offsetHeight || 260, maxHeight);
  let left = anchorRect.left + anchorRect.width / 2 - popWidth / 2;
  left = Math.max(10, Math.min(window.innerWidth - popWidth - 10, left));
  const bottomLimit = window.innerHeight - 76;
  let top = anchorRect.bottom + 10;
  if (top + popHeight > bottomLimit) {
    const aboveTop = anchorRect.top - popHeight - 10;
    top = aboveTop >= 12 ? aboveTop : Math.max(12, bottomLimit - popHeight);
  }
  pop.style.left = `${Math.round(left)}px`;
  pop.style.top = `${Math.round(Math.max(12, top))}px`;
}

export function showWordPopover(
  anchorRect,
  data,
  sentence,
  { previousEncounters = 0, isHighlight = false, onStatusUpdated, onOpenInspector } = {}
) {
  const pop = document.querySelector('#word-popover');
  if (!pop) return;

  const lang = data.lang || state.activeLang;
  const lemma = data.lemma || data.surface;
  const status = getWordStatus(lang, lemma);
  const primary = data.entries?.[0];
  const hasDictMatch = Boolean(primary?.meanings?.length);
  const meanings = hasDictMatch ? primary.meanings.slice(0, 3).join('; ') : (isHighlight ? 'Searching phrase meaning…' : 'No local dictionary entry found.');
  const isMined = Boolean(state.cards[lang]?.[lemma]);
  const autoTrans = Boolean(state.settings.autoTranslateSentence && sentence);
  const askRecall = Boolean(state.settings.recallOnRepeat && previousEncounters > 0 && hasDictMatch);
  const hasConj = Boolean(data.conjugation?.tenses?.length);

  activePopoverState = { lang, lemma, data, sentence, onStatusUpdated };

  const matchBadge = data.conjugation?.matched?.[0]
    ? `<div class="pop-conj-badge">${escapeHtml(data.conjugation.matched[0].tense)} · ${escapeHtml(data.conjugation.matched[0].pronoun)}</div>`
    : data.deinflection?.length
      ? `<div class="pop-conj-badge">${escapeHtml(data.deinflection.map(d => d.label.split(' ')[0]).join(' + '))}</div>`
      : data.conjugation?.root
        ? `<div class="pop-conj-badge">Root: ${escapeHtml(data.conjugation.root)} · ${escapeHtml(data.conjugation.verbClass || '')}</div>`
        : '';

  const meaningBlock = askRecall
    ? `
      <div class="recall-prompt-box" id="pop-recall-box">
        <div class="recall-head">
          <strong>Seen ${previousEncounters} time${previousEncounters === 1 ? '' : 's'} before</strong>
          <span>Try to recall the meaning</span>
        </div>
        <button type="button" class="action-button primary recall-reveal-btn" id="pop-reveal-btn">👁 Reveal meaning (Space)</button>
      </div>
      <p class="pop-meaning" id="pop-meaning-text" hidden>${escapeHtml(meanings)}</p>
    `
    : `<p class="pop-meaning" id="pop-meaning-text">${escapeHtml(meanings)}</p>`;

  pop.innerHTML = `
    <div class="pop-top">
      <div class="pop-title-block">
        <div class="pop-word-row">
          <strong class="pop-word ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(data.vocalized || data.surface)}</strong>
          ${data.reading ? `<span class="pop-reading">${escapeHtml(data.reading)}</span>` : ''}
        </div>
        <div class="pop-meta-badges">
          ${renderStarsHtml(data.frequency)}
          ${lemma !== data.surface ? `<span class="pop-lemma">Base: <b class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(lemma)}</b></span>` : ''}
        </div>
      </div>
      <div class="pop-top-btns">
        <button type="button" class="icon-btn" id="pop-speak" title="Pronounce">🔊</button>
        <button type="button" class="icon-btn" id="pop-speak-slow" title="Slow">🐢</button>
        <button type="button" class="icon-btn" id="pop-close" title="Close (Esc)">×</button>
      </div>
    </div>

    ${matchBadge}
    ${meaningBlock}

    ${data.idioms?.length ? `
      <div class="idiom-box">
        <span class="eyebrow">✨ EXPRESSION / IDIOM IN SENTENCE</span>
        ${data.idioms.map(id => `
          <div class="idiom-row">
            <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(id.expression)}</strong>
            <span>${escapeHtml(id.meaning)}</span>
          </div>
        `).join('')}
      </div>
    ` : ''}

    ${data.familyKeys?.length ? `
      <div class="family-chips-row">
        <span class="family-lbl">🌳 Family:</span>
        ${data.familyKeys.map(fk => `
          <button type="button" class="family-chip ${lang === 'ar' ? 'rtl-text' : ''}" data-family-key="${escapeHtml(fk.key)}">${escapeHtml(fk.label)}</button>
        `).join('')}
      </div>
      <div class="family-panel" id="pop-family-panel" hidden></div>
    ` : ''}

    ${sentence ? `
      <div class="pop-sent-box" id="pop-sent-box" ${autoTrans ? '' : 'hidden'}>
        <div class="pop-sent-head">
          <span>SENTENCE TRANSLATION</span>
          <button type="button" class="mini-speak-btn" id="pop-speak-sent" title="Listen to sentence">🔊</button>
        </div>
        <div class="pop-sent-trans" id="pop-sent-trans">${autoTrans ? 'Translating sentence…' : ''}</div>
      </div>
    ` : ''}

    <div class="pop-conj-panel" id="pop-conj-panel" hidden></div>
    <div class="pop-ai-breakdown" id="pop-ai-panel" hidden></div>

    <div class="pop-status-row" aria-label="Knowledge status (keys 1-4)">
      ${[
        ['new', '1 New'],
        ['learning', '2 Learning'],
        ['known', '3 Known'],
        ['ignored', '4 Ignore'],
      ].map(([st, label]) => `
        <button type="button" class="status-pill st-${st} ${status === st ? 'active' : ''}" data-status="${st}">${label}</button>
      `).join('')}
    </div>

    <div class="pop-actions">
      <button type="button" class="action-button primary" id="pop-mine">${isMined ? '✓ Mined' : '＋ Flashcard'}</button>
      ${hasConj ? `<button type="button" class="action-button" id="pop-conj-btn">${/declension/i.test(data.conjugation?.verbClass || '') ? 'All Declensions' : 'All Conjugations'}</button>` : ''}
      <button type="button" class="action-button" id="pop-explain-btn">🎓 Explain</button>
      ${sentence && !autoTrans ? `<button type="button" class="action-button" id="pop-translate">文A Sentence</button>` : ''}
    </div>
  `;

  pop.hidden = false;
  positionPopover(pop, anchorRect, 420);

  let resolvedMeaning = hasDictMatch ? meanings : '';
  if (isHighlight && !hasDictMatch && data.surface) {
    translateSentence(lang, data.surface).then(res => {
      if (activePopoverState?.lemma !== lemma || activePopoverState?.data?.surface !== data.surface) return;
      const tr = res.translation || '';
      resolvedMeaning = tr || 'No local dictionary entry found.';
      const mEl = pop.querySelector('#pop-meaning-text');
      if (mEl) mEl.textContent = resolvedMeaning;
      positionPopover(pop, anchorRect, 420);
    }).catch(() => {
      const mEl = pop.querySelector('#pop-meaning-text');
      if (mEl && mEl.textContent === 'Searching phrase meaning…') mEl.textContent = 'No local dictionary entry found.';
    });
  }

  pop.querySelector('#pop-close').onclick = hidePopover;
  pop.querySelector('#pop-speak').onclick = () => speakText(data.vocalized || data.surface, lang, false);
  pop.querySelector('#pop-speak-slow').onclick = () => speakText(data.vocalized || data.surface, lang, true);
  pop.querySelector('#pop-speak-sent')?.addEventListener('click', () => speakText(sentence, lang, false));

  pop.querySelector('#pop-reveal-btn')?.addEventListener('click', () => {
    const rb = pop.querySelector('#pop-recall-box');
    const mt = pop.querySelector('#pop-meaning-text');
    if (rb) rb.hidden = true;
    if (mt) mt.hidden = false;
    positionPopover(pop, anchorRect, 420);
  });

  pop.querySelectorAll('.pop-status-row .status-pill').forEach(btn => {
    btn.onclick = () => {
      const st = btn.dataset.status;
      setWordStatus(lang, lemma, st);
      pop.querySelectorAll('.pop-status-row .status-pill').forEach(b => b.classList.toggle('active', b.dataset.status === st));
      onStatusUpdated?.();
    };
  });

  // Word Family Explorer (Kanji / Hanzi / Arabic Root / Spanish Stem) right inside popover!
  pop.querySelectorAll('.family-chip').forEach(chip => {
    chip.addEventListener('click', async () => {
      const fKey = chip.dataset.familyKey;
      const panel = pop.querySelector('#pop-family-panel');
      if (!panel) return;
      if (panel.dataset.activeKey === fKey && !panel.hidden) {
        panel.hidden = true;
        chip.classList.remove('active');
        positionPopover(pop, anchorRect, 420);
        return;
      }
      pop.querySelectorAll('.family-chip').forEach(c => c.classList.toggle('active', c === chip));
      panel.hidden = false;
      panel.dataset.activeKey = fKey;
      panel.innerHTML = '<p class="grammar-explanation-loading">Loading related words…</p>';
      try {
        const res = await fetchWordFamily(lang, fKey);
        if (activePopoverState?.data !== data) return;
        if (!res.items?.length) {
          panel.innerHTML = '<p class="meaning-muted">No related family words found.</p>';
        } else {
          panel.innerHTML = `
            <div class="family-list-head">
              <span>Related words for <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(res.displayKey || fKey)}</strong></span>
            </div>
            <div class="family-list">
              ${res.items.slice(0, 12).map(it => `
                <div class="family-item">
                  <div class="family-item-main">
                    <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(it.headword)}</strong>
                    ${it.reading ? `<span class="family-read">${escapeHtml(it.reading)}</span>` : ''}
                    ${it.known ? `<span class="fam-tag known">Known</span>` : (it.seen ? `<span class="fam-tag seen">Seen</span>` : '')}
                    <small>${escapeHtml(it.meaning)}</small>
                  </div>
                  <button type="button" class="mini-speak-btn" data-fam-speak="${escapeHtml(it.headword)}">🔊</button>
                </div>
              `).join('')}
            </div>
          `;
          panel.querySelectorAll('[data-fam-speak]').forEach(b => {
            b.onclick = () => speakText(b.dataset.famSpeak, lang);
          });
        }
        positionPopover(pop, anchorRect, 460);
      } catch (err) {
        panel.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
      }
    });
  });

  // Expandable full conjugation table right inside popover!
  pop.querySelector('#pop-conj-btn')?.addEventListener('click', ev => {
    const btn = ev.currentTarget;
    const panel = pop.querySelector('#pop-conj-panel');
    if (!panel) return;
    if (panel.dataset.loaded === 'true') {
      panel.hidden = !panel.hidden;
      btn.classList.toggle('active', !panel.hidden);
      positionPopover(pop, anchorRect, 460);
      return;
    }
    panel.hidden = false;
    renderConjugationMatrix(panel, data.conjugation, lang);
    panel.dataset.loaded = 'true';
    btn.classList.add('active');
    positionPopover(pop, anchorRect, 460);
  });

  // Cached AI Contextual Grammar Explanation right inside popover!
  pop.querySelector('#pop-explain-btn')?.addEventListener('click', async ev => {
    const btn = ev.currentTarget;
    const panel = pop.querySelector('#pop-ai-panel');
    if (!panel) return;
    if (panel.dataset.loaded === 'true') {
      panel.hidden = !panel.hidden;
      btn.classList.toggle('active', !panel.hidden);
      positionPopover(pop, anchorRect, 450);
      return;
    }
    btn.disabled = true;
    btn.textContent = 'Analyzing…';
    panel.hidden = false;
    panel.innerHTML = '<p class="grammar-explanation-loading">Consulting Grammar Coach…</p>';
    try {
      const res = await explainGrammar(lang, data.surface, sentence || data.surface);
      if (activePopoverState?.data !== data) return;
      const cacheBadge = res.cacheHit ? '⚡ Cached · 0 tokens used' : `Source: ${res.source || 'local'}`;
      panel.innerHTML = `
        ${res.naturalTranslation ? `<div class="grammar-explanation-item"><h3>Sentence Meaning</h3><p>${escapeHtml(res.naturalTranslation)}</p></div>` : ''}
        ${(res.explanations || []).map(item => `
          <div class="grammar-explanation-item">
            <h3>${escapeHtml(item.title)}</h3>
            <p>${escapeHtml(item.text)}</p>
          </div>
        `).join('')}
        <p class="grammar-explanation-source">${escapeHtml(cacheBadge)}${res.aiNotice ? ` — ${escapeHtml(res.aiNotice)}` : ''}</p>
      `;
      panel.dataset.loaded = 'true';
      btn.classList.add('active');
      positionPopover(pop, anchorRect, 450);
    } catch (err) {
      panel.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
    } finally {
      btn.disabled = false;
      btn.textContent = '🎓 Explain';
    }
  });

  let cachedTrans = '';
  const sentBox = pop.querySelector('#pop-sent-box');
  const transBox = pop.querySelector('#pop-sent-trans');

  async function loadSentenceTranslation() {
    if (!sentence || !transBox || !sentBox) return;
    sentBox.hidden = false;
    transBox.textContent = 'Translating sentence…';
    try {
      const res = await translateSentence(lang, sentence);
      if (activePopoverState?.data !== data) return;
      cachedTrans = res.translation || '';
      transBox.textContent = cachedTrans || res.error || 'Translation unavailable.';
      positionPopover(pop, anchorRect, 420);
    } catch (err) {
      if (activePopoverState?.data !== data) return;
      transBox.textContent = err.message;
    }
  }

  if (autoTrans) loadSentenceTranslation();
  pop.querySelector('#pop-translate')?.addEventListener('click', loadSentenceTranslation);

  pop.querySelector('#pop-mine').onclick = async ev => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const hintText = data.grammarHints?.[0] ? `${data.grammarHints[0].title}: ${data.grammarHints[0].text}` : '';
    mineCard({
      lang,
      word: data.vocalized || data.surface,
      lemma,
      reading: data.reading || '',
      pos: data.pos || '',
      meaning: resolvedMeaning || meanings,
      sentence: sentence || '',
      sentenceTranslation: cachedTrans,
      grammarNote: hintText,
    });
    btn.disabled = false;
    btn.textContent = '✓ Mined';
    onStatusUpdated?.();
    toast('Added to your flashcard bank!');
  };
}

/** Selection popover: highlight any phrase or sentence across all 6 languages to search its meaning. */
export function showSelectionTranslationPopover(anchorRect, selectedText, lang = state.activeLang, { autoSearch = true } = {}) {
  const pop = document.querySelector('#word-popover');
  const clean = selectedText.replace(/\s+/g, ' ').trim();
  if (!pop || !clean) return;

  activePopoverState = { lang, selection: clean };

  pop.innerHTML = `
    <div class="pop-top">
      <div class="pop-title-block">
        <span class="eyebrow">PHRASE LOOKUP</span>
      </div>
      <div class="pop-top-btns">
        <button type="button" class="icon-btn" id="sel-speak" title="Listen">🔊</button>
        <button type="button" class="icon-btn" id="sel-speak-slow" title="Slow">🐢</button>
        <button type="button" class="icon-btn" id="sel-close" title="Close (Esc)">×</button>
      </div>
    </div>
    <p class="sel-source ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(clean)}</p>
    <div class="pop-sent-box" id="sel-trans-box" ${autoSearch ? '' : 'hidden'}>
      <div class="pop-sent-head"><span>PHRASE MEANING</span></div>
      <div class="pop-sent-trans" id="sel-trans-out">${autoSearch ? 'Looking up phrase…' : ''}</div>
    </div>
    <div class="pop-ai-breakdown" id="sel-ai-out" hidden></div>
    <div class="pop-actions">
      <button type="button" class="action-button primary" id="sel-translate">文A Translate</button>
      <button type="button" class="action-button" id="sel-explain">🎓 Explain</button>
      <button type="button" class="action-button" id="sel-mine">＋ Save Phrase</button>
    </div>
  `;

  pop.hidden = false;
  positionPopover(pop, anchorRect, 430);

  pop.querySelector('#sel-close').onclick = hidePopover;
  pop.querySelector('#sel-speak').onclick = () => speakText(clean, lang, false);
  pop.querySelector('#sel-speak-slow').onclick = () => speakText(clean, lang, true);

  let translated = '';
  const transBox = pop.querySelector('#sel-trans-box');
  const outEl = pop.querySelector('#sel-trans-out');
  const transBtn = pop.querySelector('#sel-translate');

  async function runPhraseLookup() {
    transBtn.disabled = true;
    transBtn.textContent = 'Looking up…';
    transBox.hidden = false;
    outEl.textContent = 'Looking up phrase…';
    try {
      const res = await translateSentence(lang, clean);
      if (activePopoverState?.selection !== clean) return;
      translated = res.translation || '';
      outEl.textContent = translated || res.error || 'Translation unavailable.';
      positionPopover(pop, anchorRect, 430);
    } catch (err) {
      if (activePopoverState?.selection !== clean) return;
      outEl.textContent = err.message;
    } finally {
      transBtn.disabled = false;
      transBtn.textContent = '文A Re-translate';
    }
  }

  transBtn.onclick = runPhraseLookup;
  if (autoSearch) runPhraseLookup();

  pop.querySelector('#sel-mine').onclick = () => {
    mineCard({
      lang,
      word: clean.length > 60 ? `${clean.slice(0, 57)}…` : clean,
      lemma: clean.slice(0, 80),
      reading: '',
      pos: 'phrase',
      meaning: translated || 'Saved phrase',
      sentence: clean,
      sentenceTranslation: translated,
      grammarNote: '',
    });
    toast('Saved sentence card to your Word Bank!');
    hidePopover();
  };

  pop.querySelector('#sel-explain').onclick = async ev => {
    const btn = ev.currentTarget;
    const aiOut = pop.querySelector('#sel-ai-out');
    btn.disabled = true;
    btn.textContent = 'Analyzing…';
    aiOut.hidden = false;
    aiOut.innerHTML = '<p class="grammar-explanation-loading">Breaking down grammar…</p>';
    try {
      const res = await explainGrammar(lang, clean.slice(0, 60), clean);
      const cacheBadge = res.cacheHit ? '⚡ Cached · 0 tokens used' : `Source: ${res.source || 'local'}`;
      aiOut.innerHTML = (res.explanations || []).map(item => `
        <div class="grammar-explanation-item">
          <h3>${escapeHtml(item.title)}</h3>
          <p>${escapeHtml(item.text)}</p>
        </div>
      `).join('') + `<p class="grammar-explanation-source">${escapeHtml(cacheBadge)}</p>`;
      positionPopover(pop, anchorRect, 430);
    } catch (err) {
      aiOut.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
    } finally {
      btn.disabled = false;
      btn.textContent = '🎓 Explain';
    }
  };
}

// Dismiss popover on outside click
document.addEventListener('pointerdown', ev => {
  const pop = document.querySelector('#word-popover');
  if (!pop || pop.hidden) return;
  if (!pop.contains(ev.target) && !ev.target.closest?.('.word')) {
    hidePopover();
  }
});
