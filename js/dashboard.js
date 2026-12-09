/** Immersion Milestones & Reading Analytics Dashboard (CEFR / HSK / JLPT, 14-day chart, 4-language overview). */
import { fetchImmersionStats } from './api.js';
import { escapeHtml, LANGUAGES, state } from './state.js';

export async function renderImmersionDashboard() {
  const root = document.querySelector('#dashboard-content');
  if (!root) return;
  root.innerHTML = '<p class="lab-loading">Loading immersion milestones…</p>';

  try {
    const data = await fetchImmersionStats();
    const lang = state.activeLang;
    const cfg = LANGUAGES[lang];
    const langStats = data.languages?.[lang] || {
      knownWords: 0,
      encounteredWords: 0,
      books: 0,
      milestone: { currentLevel: 'Beginner', nextLevel: 'A1', nextGoal: 500, remaining: 500, progressPct: 0, tiers: [] },
    };
    const ms = langStats.milestone;
    const minedCount = Object.keys(state.cards[lang] || {}).length;
    const maxDayActivity = Math.max(1, ...(data.dailyActivity || []).map(d => Math.max(d.words, d.pages * 150)));

    root.innerHTML = `
      <section class="dash-hero-card">
        <div class="dash-hero-top">
          <div>
            <p class="eyebrow">${escapeHtml(cfg.name.toUpperCase())} IMMERSION MILESTONE</p>
            <h2>Current Level: <span class="accent-text">${escapeHtml(ms.currentLevel)}</span></h2>
            <p class="subhead">
              <strong>${langStats.knownWords.toLocaleString()}</strong> known words ·
              ${ms.remaining > 0 ? `<strong>${ms.remaining.toLocaleString()}</strong> more to reach <b>${escapeHtml(ms.nextLevel)}</b> (${ms.nextGoal.toLocaleString()})` : 'Top tier achieved!'}
            </p>
          </div>
          <div class="dash-streak-badge">
            <span>🔥</span>
            <div>
              <strong>${data.streak?.streakDays || 0} days</strong>
              <small>reading streak</small>
            </div>
          </div>
        </div>

        <div class="milestone-track">
          <span style="width:${ms.progressPct || 0}%"></span>
        </div>

        <div class="milestone-tiers">
          ${(ms.tiers || []).map(t => `
            <div class="tier-pill ${t.reached ? 'reached' : ''}">
              <strong>${escapeHtml(t.label)}</strong>
              <span>${t.goal.toLocaleString()}</span>
            </div>
          `).join('')}
        </div>
      </section>

      <section class="dash-kpi-grid">
        <div class="kpi-card">
          <span class="eyebrow">KNOWN WORDS (${escapeHtml(cfg.short)})</span>
          <strong>${langStats.knownWords.toLocaleString()}</strong>
          <small>Marked Known or via Mark Page Known</small>
        </div>
        <div class="kpi-card">
          <span class="eyebrow">ENCOUNTERED (${escapeHtml(cfg.short)})</span>
          <strong>${langStats.encounteredWords.toLocaleString()}</strong>
          <small>Unique base words seen across books</small>
        </div>
        <div class="kpi-card">
          <span class="eyebrow">TOTAL WORDS READ</span>
          <strong>${(data.totalWordsRead || 0).toLocaleString()}</strong>
          <small>${(data.totalPagesRead || 0).toLocaleString()} pages logged</small>
        </div>
        <div class="kpi-card">
          <span class="eyebrow">MINED FLASHCARDS (${escapeHtml(cfg.short)})</span>
          <strong>${minedCount.toLocaleString()}</strong>
          <small>Ready for SRS &amp; Anki export</small>
        </div>
      </section>

      <section class="dash-chart-card">
        <div class="dash-card-head">
          <div>
            <p class="eyebrow">LAST 14 DAYS</p>
            <h3>Daily Reading Activity</h3>
          </div>
          <span class="health-note">Tip: click “✓ Mark Page Known” when you finish a page to log words read!</span>
        </div>
        <div class="activity-bars">
          ${(data.dailyActivity || []).map(d => {
            const metric = Math.max(d.words, d.pages * 150);
            const hPct = metric > 0 ? Math.max(10, Math.round((metric / maxDayActivity) * 100)) : 4;
            return `
              <div class="act-col" title="${escapeHtml(d.day)}: ${d.pages} page(s), ${d.words.toLocaleString()} words">
                <div class="act-bar-wrap">
                  <div class="act-bar ${metric > 0 ? 'active' : ''}" style="height:${hPct}%"></div>
                </div>
                <span class="act-lbl">${escapeHtml(d.label)}</span>
              </div>
            `;
          }).join('')}
        </div>
      </section>

      <section class="dash-polyglot-card">
        <p class="eyebrow">POLYGLOT OVERVIEW</p>
        <h3>All 6 Languages Side-by-Side</h3>
        <div class="poly-grid">
          ${Object.values(LANGUAGES).map(l => {
            const s = data.languages?.[l.code] || { knownWords: 0, encounteredWords: 0, books: 0, milestone: { currentLevel: 'Beginner', nextGoal: 500 } };
            const cards = Object.keys(state.cards[l.code] || {}).length;
            return `
              <div class="poly-tile ${l.code === lang ? 'current' : ''}">
                <div class="poly-head">
                  <strong>${escapeHtml(l.name)} <span>${escapeHtml(l.native)}</span></strong>
                  <span class="pos-pill small">${escapeHtml(s.milestone.currentLevel)}</span>
                </div>
                <div class="poly-metrics">
                  <div><b>${s.knownWords.toLocaleString()}</b><span>known</span></div>
                  <div><b>${s.encounteredWords.toLocaleString()}</b><span>seen</span></div>
                  <div><b>${cards}</b><span>cards</span></div>
                  <div><b>${s.books}</b><span>books</span></div>
                </div>
              </div>
            `;
          }).join('')}
        </div>
      </section>
    `;
  } catch (err) {
    root.innerHTML = `<p class="grammar-explanation-error">Could not load immersion stats: ${escapeHtml(err.message)}</p>`;
  }
}
