/** Word Bank, Sentence-Mining Spaced Repetition (SM-2) Reviewer, and rich Anki TSV export. */
import { escapeHtml, LANGUAGES, removeCard, saveState, speakText, state, toast } from './state.js';

let reviewQueue = [];
let reviewIndex = 0;

function activeCards() {
  return Object.values(state.cards[state.activeLang] || {}).sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
}

function dueCards() {
  const now = Date.now();
  return activeCards().filter(c => !c.reviewDue || c.reviewDue <= now);
}

export function renderWordBank() {
  const lang = state.activeLang;
  const cards = activeCards();
  const due = dueCards();

  const navBadge = document.querySelector('#nav-due-badge');
  if (navBadge) {
    navBadge.textContent = due.length;
    navBadge.hidden = due.length === 0;
  }

  const countEl = document.querySelector('#bank-count');
  const dueEl = document.querySelector('#bank-due-count');
  const startBtn = document.querySelector('#start-review');
  const listEl = document.querySelector('#bank-list');
  const searchVal = (document.querySelector('#bank-search')?.value || '').trim().toLowerCase();

  if (countEl) countEl.textContent = cards.length;
  if (dueEl) dueEl.textContent = due.length;
  if (startBtn) startBtn.disabled = due.length === 0;

  if (!listEl) return;
  const filtered = searchVal
    ? cards.filter(c =>
        (c.word || '').toLowerCase().includes(searchVal) ||
        (c.lemma || '').toLowerCase().includes(searchVal) ||
        (c.reading || '').toLowerCase().includes(searchVal) ||
        (c.meaning || '').toLowerCase().includes(searchVal) ||
        (c.sentence || '').toLowerCase().includes(searchVal)
      )
    : cards;

  if (!filtered.length) {
    listEl.innerHTML = `<p class="empty-deck">${cards.length ? 'No matching cards found.' : `No ${LANGUAGES[lang].name} cards mined yet. Click any word while reading and press “＋ Mine Card”.`}</p>`;
    return;
  }

  listEl.innerHTML = filtered.map(c => {
    const dueNow = !c.reviewDue || c.reviewDue <= Date.now();
    const dueLabel = dueNow ? 'Due now' : `Next: ${new Date(c.reviewDue).toLocaleDateString()}`;
    return `
      <article class="bank-card">
        <div class="bank-card-main">
          <div class="bank-card-top">
            <strong class="bank-word ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(c.word)}</strong>
            ${c.reading ? `<span class="bank-reading">${escapeHtml(c.reading)}</span>` : ''}
            ${c.pos ? `<span class="pos-pill small">${escapeHtml(c.pos)}</span>` : ''}
            <button type="button" class="mini-speak-btn" data-speak-word="${escapeHtml(c.word)}" title="Listen">🔊</button>
          </div>
          <p class="bank-meaning">${escapeHtml(c.meaning)}</p>
          ${c.sentence ? `<p class="bank-sentence ${lang === 'ar' ? 'rtl-text' : ''}">${escapeHtml(c.sentence)}</p>` : ''}
          ${c.sentenceTranslation ? `<p class="bank-sent-trans">${escapeHtml(c.sentenceTranslation)}</p>` : ''}
          ${c.grammarNote ? `<p class="bank-grammar-note">${escapeHtml(c.grammarNote)}</p>` : ''}
          <small class="bank-meta">${escapeHtml(dueLabel)} · Ease ${(c.easeFactor || 2.5).toFixed(1)}</small>
        </div>
        <button type="button" class="remove-word" data-remove-card="${escapeHtml(c.lemma)}" title="Delete card">×</button>
      </article>
    `;
  }).join('');

  listEl.querySelectorAll('[data-speak-word]').forEach(btn => {
    btn.onclick = () => speakText(btn.dataset.speakWord, lang);
  });
  listEl.querySelectorAll('[data-remove-card]').forEach(btn => {
    btn.onclick = () => {
      removeCard(lang, btn.dataset.removeCard);
      toast('Removed card from word bank');
    };
  });
}

function renderReviewCard() {
  const lang = state.activeLang;
  const session = document.querySelector('#review-session');
  const card = state.cards[lang]?.[reviewQueue[reviewIndex]];
  const revealBtn = document.querySelector('#review-reveal');
  const answerEl = document.querySelector('#review-answer');
  const gradesEl = document.querySelector('#review-grades');

  answerEl.hidden = true;
  gradesEl.hidden = true;
  revealBtn.hidden = false;

  if (!card) {
    document.querySelector('#review-progress').textContent = 'Review session complete!';
    document.querySelector('#review-prompt-word').textContent = '🎉 Nice work';
    document.querySelector('#review-prompt-sentence').innerHTML = '';
    revealBtn.hidden = true;
    renderWordBank();
    return;
  }

  document.querySelector('#review-progress').textContent = `Card ${reviewIndex + 1} of ${reviewQueue.length} · ${LANGUAGES[lang].name}`;
  const wordEl = document.querySelector('#review-prompt-word');
  wordEl.textContent = card.word;
  wordEl.className = lang === 'ar' ? 'rtl-text' : '';

  const sentEl = document.querySelector('#review-prompt-sentence');
  if (card.sentence) {
    const safeSent = escapeHtml(card.sentence);
    const safeWord = escapeHtml(card.word);
    sentEl.innerHTML = `<span class="${lang === 'ar' ? 'rtl-text' : ''}">${safeSent.replace(safeWord, `<mark>${safeWord}</mark>`)}</span>`;
  } else {
    sentEl.textContent = 'Try to recall the reading and meaning.';
  }

  const audioBtn = document.querySelector('#review-audio');
  if (audioBtn) audioBtn.onclick = () => speakText(card.sentence || card.word, lang);

  if (session) session.hidden = false;
}

function revealAnswer() {
  const lang = state.activeLang;
  const card = state.cards[lang]?.[reviewQueue[reviewIndex]];
  if (!card) return;
  const answerEl = document.querySelector('#review-answer');
  answerEl.innerHTML = `
    ${card.reading ? `<p class="review-reading">${escapeHtml(card.reading)}</p>` : ''}
    <p class="review-meaning">${escapeHtml(card.meaning || 'No saved meaning.')}</p>
    ${card.sentenceTranslation ? `<p class="review-sent-trans">“${escapeHtml(card.sentenceTranslation)}”</p>` : ''}
    ${card.grammarNote ? `<p class="review-grammar-note">${escapeHtml(card.grammarNote)}</p>` : ''}
  `;
  answerEl.hidden = false;
  document.querySelector('#review-reveal').hidden = true;
  document.querySelector('#review-grades').hidden = false;
  speakText(card.word, lang);
}

function gradeCard(grade) {
  const lang = state.activeLang;
  const key = reviewQueue[reviewIndex];
  const card = state.cards[lang]?.[key];
  if (!card) return;

  let ease = Number(card.easeFactor) || 2.5;
  let interval = Number(card.intervalDays) || 0;
  let reps = Number(card.reviewRepetitions) || 0;

  if (grade === 'again') {
    reps = 0;
    card.reviewDue = Date.now() + 10 * 60 * 1000;
  } else if (grade === 'hard') {
    interval = Math.max(1, interval * 1.2);
    ease = Math.max(1.3, ease - 0.15);
    reps += 1;
    card.reviewDue = Date.now() + interval * 86400000;
  } else if (grade === 'good') {
    interval = reps === 0 ? 1 : reps === 1 ? 3 : Math.max(1, interval * ease);
    reps += 1;
    card.reviewDue = Date.now() + interval * 86400000;
  } else {
    interval = reps === 0 ? 4 : Math.max(2, interval * (ease + 0.3));
    ease += 0.15;
    reps += 1;
    card.reviewDue = Date.now() + interval * 86400000;
  }

  card.easeFactor = ease;
  card.intervalDays = Math.round(interval * 10) / 10;
  card.reviewRepetitions = reps;
  card.lastReviewed = Date.now();
  reviewIndex += 1;
  saveState();
  renderReviewCard();
}

export function initWordBank() {
  document.querySelector('#bank-search')?.addEventListener('input', renderWordBank);
  document.querySelector('#start-review')?.addEventListener('click', () => {
    reviewQueue = dueCards().map(c => c.lemma);
    reviewIndex = 0;
    document.querySelector('#review-session').hidden = false;
    renderReviewCard();
  });
  document.querySelector('#review-close')?.addEventListener('click', () => {
    document.querySelector('#review-session').hidden = true;
  });
  document.querySelector('#review-reveal')?.addEventListener('click', revealAnswer);
  document.querySelectorAll('#review-grades [data-grade]').forEach(btn => {
    btn.onclick = () => gradeCard(btn.dataset.grade);
  });

  document.querySelector('#export-anki')?.addEventListener('click', () => {
    const lang = state.activeLang;
    const cards = activeCards();
    if (!cards.length) { toast('Mine some flashcards first!'); return; }
    const clean = s => String(s || '').replace(/[\t\r\n]+/g, ' ').trim();
    const header = 'Word\tLemma\tReading\tPOS\tMeaning\tSentence\tSentenceTranslation\tGrammarNote';
    const rows = cards.map(c =>
      [c.word, c.lemma, c.reading, c.pos, c.meaning, c.sentence, c.sentenceTranslation, c.grammarNote].map(clean).join('\t')
    );
    const blob = new Blob([[header, ...rows].join('\n')], { type: 'text/tab-separated-values;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `lingua-${lang}-anki.tsv`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast(`Exported ${cards.length} rich ${LANGUAGES[lang].name} cards for Anki!`);
  });
}
