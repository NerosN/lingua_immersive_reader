/** Interactive Conjugation Matrix, De-inflection / Root Breakdown, AI Grammar Coach & Conjugation Drill Lab. */
import { conjugateWord, explainGrammar, fetchWordFamily, lookupWord, translateSentence } from './api.js';
import { escapeHtml, getWordStatus, LANGUAGES, mineCard, setWordStatus, speakText, state, toast } from './state.js';

/** Render a rich interactive multi-tense Conjugation Matrix inside a container. */
export function renderConjugationMatrix(container, conjugation, lang) {
  container.replaceChildren();
  if (!conjugation || !conjugation.tenses?.length) return;

  const wrapper = document.createElement('div');
  wrapper.className = 'conj-widget';

  const header = document.createElement('div');
  header.className = 'conj-header';
  header.innerHTML = `
    <div>
      <span class="eyebrow">CONJUGATION &amp; FORMS</span>
      <div class="conj-title-row">
        <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(conjugation.lemma || '')}</strong>
        <span class="conj-class">${escapeHtml(conjugation.verbClass || '')}</span>
      </div>
      ${conjugation.root ? `<div class="conj-root">Root (جذر): <strong class="rtl-text">${escapeHtml(conjugation.root)}</strong></div>` : ''}
    </div>
  `;
  wrapper.append(header);

  if (conjugation.matched?.length) {
    const m = conjugation.matched[0];
    const banner = document.createElement('div');
    banner.className = 'conj-matched-banner';
    banner.innerHTML = `
      <span class="badge-accent">Form in book</span>
      <strong>${escapeHtml(m.tense)}</strong>
      <span>${escapeHtml(m.pronoun)} · <b class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(m.form)}</b></span>
      <p>${escapeHtml(m.use || '')}</p>
    `;
    wrapper.append(banner);
  }

  if (conjugation.nonFinite) {
    const nf = conjugation.nonFinite;
    const strip = document.createElement('div');
    strip.className = 'nonfinite-strip';
    strip.innerHTML = `
      <span><small>Infinitive</small><b>${escapeHtml(nf.infinitive)}</b></span>
      <span><small>Gerund</small><b>${escapeHtml(nf.gerund)}</b></span>
      <span><small>Participle</small><b>${escapeHtml(nf.participle)}</b></span>
    `;
    wrapper.append(strip);
  }

  // Tense switcher tabs (when more than 1 tense)
  let activeIndex = Math.max(0, conjugation.tenses.findIndex(t => t.matched));
  const tabBar = document.createElement('div');
  tabBar.className = 'conj-tabs';
  const tableBox = document.createElement('div');
  tableBox.className = 'conj-table-box';

  function drawActiveTense() {
    const t = conjugation.tenses[activeIndex] || conjugation.tenses[0];
    tabBar.querySelectorAll('button').forEach((btn, idx) => btn.classList.toggle('active', idx === activeIndex));
    tableBox.innerHTML = `
      <div class="conj-tense-meta">
        <strong>${escapeHtml(t.title)}</strong>
        ${t.nativeTitle ? `<span class="conj-native ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(t.nativeTitle)}</span>` : ''}
        <p>${escapeHtml(t.use || '')}</p>
      </div>
      <div class="conj-rows">
        ${(t.rows || []).map(r => `
          <div class="conj-row ${r.matched ? 'is-matched' : ''}" data-speak="${escapeHtml(r.form.split(' (')[0])}">
            <span class="conj-pronoun ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(r.pronoun)}</span>
            <span class="conj-form-col">
              <strong class="conj-form ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(r.form)}</strong>
              ${r.translit ? `<small class="conj-translit">${escapeHtml(r.translit)}</small>` : ''}
              ${r.use ? `<small class="conj-row-use">${escapeHtml(r.use)}</small>` : ''}
            </span>
            <button type="button" class="mini-speak-btn" title="Listen">🔊</button>
          </div>
        `).join('')}
      </div>
    `;
    tableBox.querySelectorAll('.conj-row').forEach(rowEl => {
      rowEl.querySelector('.mini-speak-btn')?.addEventListener('click', ev => {
        ev.stopPropagation();
        speakText(rowEl.dataset.speak, lang);
      });
    });
  }

  if (conjugation.tenses.length > 1) {
    conjugation.tenses.forEach((t, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `conj-tab ${t.matched ? 'has-match' : ''}`;
      btn.textContent = t.title.split(' (')[0];
      btn.onclick = () => { activeIndex = idx; drawActiveTense(); };
      tabBar.append(btn);
    });
    wrapper.append(tabBar);
  }

  wrapper.append(tableBox);
  container.append(wrapper);
  drawActiveTense();
}

/** Render the full Word & Grammar Inspector inside the right sidebar. */
export function renderInspector(data, sentence, { previousEncounters = 0, onStatusUpdated } = {}) {
  const emptyEl = document.querySelector('#lookup-empty');
  const resultEl = document.querySelector('#lookup-result');
  if (!resultEl) return;
  emptyEl.hidden = true;
  resultEl.hidden = false;

  const lang = data.lang || state.activeLang;
  const lemma = data.lemma || data.surface;
  const status = getWordStatus(lang, lemma);
  const primary = data.entries?.[0];
  const allMeanings = primary?.meanings?.length ? primary.meanings : [];
  const primaryMeaning = allMeanings.slice(0, 3).join('; ') || 'No dictionary gloss found.';
  const isMined = Boolean(state.cards[lang]?.[lemma]);
  const askRecall = Boolean(state.settings.recallOnRepeat && previousEncounters > 0);

  resultEl.innerHTML = `
    <div class="insp-header">
      <div>
        <div class="insp-word-row">
          <h2 class="word-title ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(data.vocalized || data.surface)}</h2>
          <button type="button" class="icon-btn" id="insp-speak" title="Pronounce">🔊</button>
          <button type="button" class="icon-btn" id="insp-speak-slow" title="Slow pronunciation">🐢</button>
        </div>
        ${data.reading ? `<p class="insp-reading">${escapeHtml(data.reading)}${data.traditional ? ` · Trad: ${escapeHtml(data.traditional)}` : ''}</p>` : ''}
        ${data.frequency?.stars ? `<div class="pop-meta-badges" style="margin-top:4px;"><span class="freq-badge freq-${data.frequency.stars}"><span class="freq-stars">${'★'.repeat(data.frequency.stars)}${'☆'.repeat(5 - data.frequency.stars)}</span> ${escapeHtml(data.frequency.label || '')}</span></div>` : ''}
        ${lemma !== data.surface ? `<p class="insp-base">Dictionary form: <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(lemma)}</strong></p>` : ''}
      </div>
      <span class="pos-pill">${escapeHtml(data.pos || 'word')}</span>
    </div>

    <div class="status-pills" id="insp-status-pills" aria-label="Word knowledge status">
      ${['new', 'learning', 'known', 'ignored'].map(st => `
        <button type="button" class="status-pill st-${st} ${status === st ? 'active' : ''}" data-status="${st}">${st[0].toUpperCase() + st.slice(1)}</button>
      `).join('')}
    </div>

    ${askRecall ? `
      <div class="recall-prompt-box" id="insp-recall-box">
        <div class="recall-head">
          <strong>You've encountered this word ${previousEncounters} time${previousEncounters === 1 ? '' : 's'} before</strong>
          <span>Try to recall its meaning before revealing.</span>
        </div>
        <button type="button" class="action-button primary recall-reveal-btn" id="insp-reveal-btn">👁 Reveal definition</button>
      </div>
    ` : ''}

    <div class="insp-entries" id="insp-entries-box" ${askRecall ? 'hidden' : ''}>
      ${data.entries?.length
        ? data.entries.slice(0, 4).map((e, idx) => `
            <div class="dict-entry ${idx === 0 ? 'primary' : ''}">
              <div class="dict-entry-head">
                <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(e.headword)}</strong>
                ${e.reading ? `<span class="dict-entry-reading">${escapeHtml(e.reading)}</span>` : ''}
                ${e.pos ? `<span class="dict-entry-pos">${escapeHtml(e.pos)}</span>` : ''}
              </div>
              <p class="dict-entry-gloss">${escapeHtml((e.meanings || []).slice(0, 4).join('; '))}</p>
            </div>
          `).join('')
        : `<p class="meaning-muted">No exact local dictionary match — click <b>Translate sentence</b> or <b>AI Grammar Coach</b> below.</p>`
      }
    </div>

    ${data.characters?.length ? `
      <div class="char-breakdown">
        <span class="eyebrow">CHARACTER BREAKDOWN</span>
        <div class="char-grid">
          ${data.characters.map(c => `
            <div class="char-tile tone-${c.tone || 5}">
              <strong class="char-glyph">${escapeHtml(c.char)}</strong>
              <span class="char-py">${escapeHtml(c.reading)}</span>
              <small>${escapeHtml(c.meaning || '—')}</small>
            </div>
          `).join('')}
        </div>
      </div>
    ` : ''}

    ${data.deinflection?.length ? `
      <div class="morph-breakdown">
        <span class="eyebrow">DE-INFLECTION CHAIN</span>
        <div class="morph-steps">
          ${data.deinflection.map(step => `
            <div class="morph-step">
              <strong>${escapeHtml(step.part)}</strong>
              <span>${escapeHtml(step.label)}</span>
              <small>${escapeHtml(step.explanation)}</small>
            </div>
          `).join('')}
        </div>
      </div>
    ` : ''}

    ${data.morphology?.length ? `
      <div class="morph-breakdown">
        <span class="eyebrow">CLITICS &amp; AFFIXES</span>
        <div class="morph-steps">
          ${data.morphology.map(m => `
            <div class="morph-step">
              <strong class="rtl-text">${escapeHtml(m.part)}</strong>
              <span>${escapeHtml(m.type)}</span>
              <small>${escapeHtml(m.note)}</small>
            </div>
          `).join('')}
        </div>
      </div>
    ` : ''}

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
          <button type="button" class="family-chip ${lang === 'ar' ? 'rtl-text' : ''}" data-insp-fam="${escapeHtml(fk.key)}">${escapeHtml(fk.label)}</button>
        `).join('')}
      </div>
      <div class="family-panel" id="insp-family-panel" hidden></div>
    ` : ''}

    <div id="insp-conjugation"></div>

    ${sentence ? `
      <div class="insp-sentence-box">
        <div class="insp-sentence-top">
          <span class="eyebrow">SENTENCE CONTEXT</span>
          <div class="insp-sentence-btns">
            <button type="button" class="mini-btn" id="insp-speak-sent">🔊 Listen</button>
            <button type="button" class="mini-btn" id="insp-translate-sent">文A Translate</button>
          </div>
        </div>
        <p class="insp-sentence-text ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(sentence)}</p>
        <p class="insp-sentence-trans" id="insp-sent-trans" hidden></p>
      </div>
    ` : ''}

    <div class="lookup-actions">
      <button type="button" class="action-button primary" id="insp-mine-card">
        ${isMined ? '✓ Mined in Word Bank' : '＋ Mine Sentence Card'}
      </button>
      <button type="button" class="action-button" id="insp-explain-btn">🎓 Explain Grammar</button>
    </div>

    ${data.grammarHints?.length ? `
      <div class="grammar-hints-box">
        <span class="eyebrow">GRAMMAR TEACHER NOTES</span>
        ${data.grammarHints.map(h => `
          <div class="grammar-hint-item">
            <strong>${escapeHtml(h.title)}</strong>
            <p>${escapeHtml(h.text)}</p>
          </div>
        `).join('')}
      </div>
    ` : ''}

    <div class="grammar-explanation" id="insp-ai-panel" hidden></div>
  `;

  if (data.conjugation) {
    renderConjugationMatrix(resultEl.querySelector('#insp-conjugation'), data.conjugation, lang);
  }

  resultEl.querySelectorAll('[data-insp-fam]').forEach(chip => {
    chip.onclick = async () => {
      const fKey = chip.dataset.inspFam;
      const panel = resultEl.querySelector('#insp-family-panel');
      if (!panel) return;
      if (panel.dataset.activeKey === fKey && !panel.hidden) {
        panel.hidden = true;
        chip.classList.remove('active');
        return;
      }
      resultEl.querySelectorAll('[data-insp-fam]').forEach(c => c.classList.toggle('active', c === chip));
      panel.hidden = false;
      panel.dataset.activeKey = fKey;
      panel.innerHTML = '<p class="grammar-explanation-loading">Loading word family…</p>';
      try {
        const res = await fetchWordFamily(lang, fKey);
        panel.innerHTML = res.items?.length
          ? `<div class="family-list">${res.items.slice(0, 14).map(it => `
              <div class="family-item">
                <div class="family-item-main">
                  <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(it.headword)}</strong>
                  ${it.reading ? `<span class="family-read">${escapeHtml(it.reading)}</span>` : ''}
                  ${it.known ? `<span class="fam-tag known">Known</span>` : (it.seen ? `<span class="fam-tag seen">Seen</span>` : '')}
                  <small>${escapeHtml(it.meaning)}</small>
                </div>
                <button type="button" class="mini-speak-btn" data-fam-speak="${escapeHtml(it.headword)}">🔊</button>
              </div>
            `).join('')}</div>`
          : '<p class="meaning-muted">No related family words found.</p>';
        panel.querySelectorAll('[data-fam-speak]').forEach(b => {
          b.onclick = () => speakText(b.dataset.famSpeak, lang);
        });
      } catch (err) {
        panel.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
      }
    };
  });

  resultEl.querySelector('#insp-speak').onclick = () => speakText(data.vocalized || data.surface, lang, false);
  resultEl.querySelector('#insp-speak-slow').onclick = () => speakText(data.vocalized || data.surface, lang, true);
  resultEl.querySelector('#insp-reveal-btn')?.addEventListener('click', () => {
    const rb = resultEl.querySelector('#insp-recall-box');
    const eb = resultEl.querySelector('#insp-entries-box');
    if (rb) rb.hidden = true;
    if (eb) eb.hidden = false;
  });

  resultEl.querySelectorAll('#insp-status-pills .status-pill').forEach(btn => {
    btn.onclick = () => {
      const st = btn.dataset.status;
      setWordStatus(lang, lemma, st);
      resultEl.querySelectorAll('#insp-status-pills .status-pill').forEach(b => b.classList.toggle('active', b.dataset.status === st));
      onStatusUpdated?.();
    };
  });

  let cachedSentenceTrans = '';
  const transBtn = resultEl.querySelector('#insp-translate-sent');
  const transOut = resultEl.querySelector('#insp-sent-trans');
  async function runInspectorTranslation() {
    if (!transBtn || !sentence) return;
    transBtn.disabled = true;
    transBtn.textContent = 'Translating…';
    transOut.hidden = false;
    transOut.textContent = 'Translating sentence…';
    try {
      const res = await translateSentence(lang, sentence);
      cachedSentenceTrans = res.translation || '';
      transOut.textContent = res.translation || res.error || 'Translation unavailable.';
      transOut.hidden = false;
    } catch (err) {
      transOut.textContent = err.message;
      transOut.hidden = false;
    } finally {
      transBtn.disabled = false;
      transBtn.textContent = '文A Re-translate';
    }
  }
  if (transBtn && sentence) {
    resultEl.querySelector('#insp-speak-sent').onclick = () => speakText(sentence, lang, false);
    transBtn.onclick = runInspectorTranslation;
    if (state.settings.autoTranslateSentence) runInspectorTranslation();
  }

  resultEl.querySelector('#insp-mine-card').onclick = async ev => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    // Automatically grab sentence translation if missing so mined flashcards are rich!
    if (sentence && !cachedSentenceTrans) {
      try {
        const res = await translateSentence(lang, sentence);
        cachedSentenceTrans = res.translation || '';
        if (transOut && cachedSentenceTrans) {
          transOut.textContent = cachedSentenceTrans;
          transOut.hidden = false;
        }
      } catch {}
    }
    const hintText = data.grammarHints?.[0] ? `${data.grammarHints[0].title}: ${data.grammarHints[0].text}` : '';
    mineCard({
      lang,
      word: data.vocalized || data.surface,
      lemma,
      reading: data.reading || '',
      pos: data.pos || '',
      meaning: primaryMeaning,
      sentence: sentence || '',
      sentenceTranslation: cachedSentenceTrans,
      grammarNote: hintText,
    });
    btn.disabled = false;
    btn.textContent = '✓ Mined in Word Bank';
    onStatusUpdated?.();
    toast('Mined flashcard with sentence context!');
  };

  resultEl.querySelector('#insp-explain-btn').onclick = async ev => {
    const btn = ev.currentTarget;
    const panel = resultEl.querySelector('#insp-ai-panel');
    if (panel.dataset.loaded === 'true') {
      panel.hidden = !panel.hidden;
      btn.textContent = panel.hidden ? '🎓 Explain Grammar' : 'Hide Grammar Explanation';
      return;
    }
    btn.disabled = true;
    btn.textContent = 'Analyzing…';
    panel.hidden = false;
    panel.innerHTML = '<p class="grammar-explanation-loading">Consulting Grammar Teacher…</p>';
    try {
      const res = await explainGrammar(lang, data.surface, sentence || data.surface);
      const sourceText = res.cacheHit ? '⚡ Cached · 0 tokens used' : `Source: ${res.source || 'local'}`;
      panel.innerHTML = `
        ${res.naturalTranslation ? `<div class="grammar-explanation-item"><h3>Natural Sentence Translation</h3><p>${escapeHtml(res.naturalTranslation)}</p></div>` : ''}
        ${(res.explanations || []).map(item => `
          <div class="grammar-explanation-item">
            <h3>${escapeHtml(item.title)}</h3>
            <p>${escapeHtml(item.text)}</p>
          </div>
        `).join('')}
        <p class="grammar-explanation-source">${escapeHtml(sourceText)}${res.aiNotice ? ` — ${escapeHtml(res.aiNotice)}` : ''}</p>
      `;
      panel.dataset.loaded = 'true';
      btn.textContent = 'Hide Grammar Explanation';
    } catch (err) {
      panel.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
      btn.textContent = 'Retry Grammar Explanation';
    } finally {
      btn.disabled = false;
    }
  };
}

// --- Standalone Conjugation & Grammar Teacher Lab + Interactive Drill Mode ---

let currentDrill = null;
let drillScore = { correct: 0, total: 0 };

export function initGrammarLab() {
  const form = document.querySelector('#lab-search-form');
  const input = document.querySelector('#lab-verb-input');
  const resultBox = document.querySelector('#lab-result');
  const chipsBox = document.querySelector('#lab-example-chips');
  const drillBtn = document.querySelector('#lab-start-drill');
  const drillPanel = document.querySelector('#lab-drill-panel');

  async function inspectLabVerb(verb) {
    const lang = state.activeLang;
    if (!verb.trim()) return;
    input.value = verb.trim();
    resultBox.innerHTML = '<p class="lab-loading">Building conjugation matrix…</p>';
    try {
      const res = await conjugateWord(lang, verb.trim());
      if (res.conjugation) {
        resultBox.innerHTML = '';
        const meta = document.createElement('div');
        meta.className = 'lab-verb-summary';
        const gloss = res.entries?.[0]?.meanings?.slice(0, 3).join('; ') || '';
        meta.innerHTML = `
          <div>
            <h3 class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(verb.trim())}</h3>
            ${res.reading ? `<span class="insp-reading">${escapeHtml(res.reading)}</span>` : ''}
            ${gloss ? `<p>${escapeHtml(gloss)}</p>` : ''}
          </div>
          <button type="button" class="action-button" id="lab-speak-verb">🔊 Pronounce</button>
        `;
        resultBox.append(meta);
        meta.querySelector('#lab-speak-verb').onclick = () => speakText(verb.trim(), lang);
        const matrixWrap = document.createElement('div');
        resultBox.append(matrixWrap);
        renderConjugationMatrix(matrixWrap, res.conjugation, lang);
      } else {
        // Fallback to general lookup for grammar/particles/nouns
        const info = await lookupWord(lang, verb.trim());
        resultBox.innerHTML = `
          <div class="lab-fallback">
            <h3>${escapeHtml(info.lemma || verb)}</h3>
            <p>${escapeHtml(info.entries?.[0]?.meanings?.slice(0, 4).join('; ') || 'No conjugation paradigm found for this word. Try a verb in base/dictionary form.')}</p>
          </div>
        `;
      }
    } catch (err) {
      resultBox.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
    }
  }

  form?.addEventListener('submit', ev => {
    ev.preventDefault();
    inspectLabVerb(input.value);
  });

  async function nextDrillQuestion() {
    const lang = state.activeLang;
    const pool = LANGUAGES[lang].drillExamples;
    const verb = pool[Math.floor(Math.random() * pool.length)];
    drillPanel.hidden = false;
    drillPanel.innerHTML = '<p class="lab-loading">Preparing conjugation challenge…</p>';
    try {
      const res = await conjugateWord(lang, verb);
      const tenses = res.conjugation?.tenses || [];
      if (!tenses.length) {
        drillPanel.innerHTML = '<p>No drill available for this verb. Click Next to try another.</p>';
        return;
      }
      const tense = tenses[Math.floor(Math.random() * tenses.length)];
      const rows = tense.rows || [];
      const targetRow = rows[Math.floor(Math.random() * rows.length)];
      const answerClean = targetRow.form.split(' (')[0].split(' / ')[0].trim();
      currentDrill = { lang, verb, tense, targetRow, answerClean };

      // Build 4 multiple-choice options from other rows in the paradigm
      const distractors = rows
        .map(r => r.form.split(' (')[0].split(' / ')[0].trim())
        .filter(f => f !== answerClean);
      const shuffledDistractors = [...new Set(distractors)].sort(() => Math.random() - 0.5).slice(0, 3);
      const choices = [answerClean, ...shuffledDistractors].sort(() => Math.random() - 0.5);

      drillPanel.innerHTML = `
        <div class="drill-header">
          <span class="eyebrow" id="drill-score-label">CONJUGATION DRILL · ${drillScore.correct} / ${drillScore.total} CORRECT</span>
          <button type="button" class="quiet-button" id="drill-close">Close drill</button>
        </div>
        <div class="drill-prompt">
          <div class="drill-verb ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(verb)}</div>
          <div class="drill-target">
            <span>Form: <strong>${escapeHtml(tense.title)}</strong></span>
            <span>Target: <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(targetRow.pronoun)}</strong></span>
          </div>
          <p class="drill-hint">${escapeHtml(tense.use || '')}</p>
        </div>
        <div class="drill-choices">
          ${choices.map(ch => `<button type="button" class="drill-choice ${lang === 'ar' ? 'rtl-text' : ''}" data-choice="${escapeHtml(ch)}">${escapeHtml(ch)}</button>`).join('')}
        </div>
        <div class="drill-feedback" id="drill-feedback" hidden></div>
        <div class="drill-actions">
          <button type="button" class="action-button" id="drill-next">Next Verb →</button>
        </div>
      `;

      drillPanel.querySelector('#drill-close').onclick = () => { drillPanel.hidden = true; };
      drillPanel.querySelector('#drill-next').onclick = nextDrillQuestion;
      drillPanel.querySelectorAll('.drill-choice').forEach(btn => {
        btn.onclick = () => {
          if (drillPanel.dataset.answered === 'true') return;
          drillPanel.dataset.answered = 'true';
          drillScore.total += 1;
          const picked = btn.dataset.choice;
          const ok = picked === currentDrill.answerClean;
          if (ok) drillScore.correct += 1;
          const scoreEl = drillPanel.querySelector('#drill-score-label');
          if (scoreEl) scoreEl.textContent = `CONJUGATION DRILL · ${drillScore.correct} / ${drillScore.total} CORRECT`;
          btn.classList.add(ok ? 'correct' : 'wrong');
          drillPanel.querySelectorAll('.drill-choice').forEach(b => {
            if (b.dataset.choice === currentDrill.answerClean) b.classList.add('correct');
          });
          speakText(currentDrill.answerClean, lang);
          const fb = drillPanel.querySelector('#drill-feedback');
          fb.hidden = false;
          fb.className = `drill-feedback ${ok ? 'ok' : 'err'}`;
          fb.innerHTML = ok
            ? `✓ Correct! <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(currentDrill.answerClean)}</strong>`
            : `Not quite — the answer is <strong class="${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(currentDrill.answerClean)}</strong>.`;
        };
      });
      drillPanel.dataset.answered = 'false';
    } catch (err) {
      drillPanel.innerHTML = `<p class="grammar-explanation-error">${escapeHtml(err.message)}</p>`;
    }
  }

  drillBtn?.addEventListener('click', nextDrillQuestion);

  return {
    refreshForLang() {
      const lang = state.activeLang;
      const cfg = LANGUAGES[lang];
      if (input) {
        input.placeholder = `Enter a ${cfg.name} verb (e.g. ${cfg.drillExamples.slice(0, 3).join(', ')})…`;
        input.dir = cfg.dir;
      }
      if (chipsBox) {
        chipsBox.replaceChildren();
        cfg.drillExamples.forEach(ex => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = `example-chip ${lang === 'ar' ? 'rtl-text' : ''}`;
          btn.textContent = ex;
          btn.onclick = () => inspectLabVerb(ex);
          chipsBox.append(btn);
        });
      }
      if (drillPanel) drillPanel.hidden = true;
      inspectLabVerb(cfg.drillExamples[0]);
    },
    inspectLabVerb,
  };
}
