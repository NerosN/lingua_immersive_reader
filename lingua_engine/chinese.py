"""Chinese word segmentation (jieba), Pinyin + tone coloring (pypinyin), character breakdown & grammar teacher."""
from __future__ import annotations

import logging
import re
from typing import Any

from .db import lookup_exact, lookup_many

CJK_RE = re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF]+")

_jieba_ready = False


def _ensure_jieba():
    global _jieba_ready
    if _jieba_ready:
        return True
    try:
        import jieba
        jieba.setLogLevel(logging.WARNING)
        _jieba_ready = True
        return True
    except Exception:
        return False


def get_pinyin_and_tones(word: str) -> tuple[str, list[int]]:
    """Return tone-marked Pinyin string and per-character tone numbers (1..5) for tone coloring."""
    try:
        from pypinyin import Style, pinyin
        marked = [item[0] for item in pinyin(word, style=Style.TONE, errors="default")]
        num_list = [item[0] for item in pinyin(word, style=Style.TONE3, neutral_tone_with_five=True, errors="default")]
        tones: list[int] = []
        for s in num_list:
            if s and s[-1] in "12345":
                tones.append(int(s[-1]))
            else:
                tones.append(5)
        return " ".join(marked), tones
    except Exception:
        return "", [5] * len(word)


def segment_chinese(text: str) -> list[dict[str, Any]]:
    """Segment Chinese text into words with Pinyin, tone numbers (for tone coloring), and dictionary lemmas."""
    use_jieba = _ensure_jieba()
    raw_tokens: list[tuple[str, bool]] = []

    if use_jieba:
        import jieba
        for seg in re.split(r"(\n+)", text):
            if not seg:
                continue
            if seg.startswith("\n"):
                raw_tokens.append((seg, False))
                continue
            for tok in jieba.cut(seg, cut_all=False):
                is_cjk = bool(CJK_RE.fullmatch(tok))
                raw_tokens.append((tok, is_cjk))
    else:
        for m in re.finditer(r"[\u4E00-\u9FFF]|[^\u4E00-\u9FFF]+", text):
            tok = m.group(0)
            raw_tokens.append((tok, bool(CJK_RE.fullmatch(tok))))

    cjk_words = [t for t, is_w in raw_tokens if is_w]
    batch = lookup_many("zh", cjk_words, limit_per_term=1)

    result: list[dict[str, Any]] = []
    for tok, is_w in raw_tokens:
        if not is_w:
            result.append({"text": tok, "isWord": False})
            continue
        entries = batch.get(tok, [])
        if entries:
            reading = entries[0]["reading"]
            tones = entries[0].get("extra", {}).get("tones") or []
            if len(tones) != len(tok):
                _, tones = get_pinyin_and_tones(tok)
        else:
            reading, tones = get_pinyin_and_tones(tok)
        result.append({
            "text": tok,
            "isWord": True,
            "lemma": tok,
            "reading": reading,
            "tones": tones,
            "pos": entries[0]["pos"] if entries else "",
        })
    return result


# --- Chinese Grammar Pattern Teacher ---

ZH_PARTICLE_GUIDES = {
    "了": ("Aspect / Change-of-State 了 (le)", "After a verb (V了), marks a completed action; at sentence end (…了), marks a new situation or change of state."),
    "着": ("Continuous State 着 (zhe)", "Attached after a verb to show an ongoing state or posture (e.g., 坐着 'sitting', 飘着 'floating')."),
    "过": ("Experiential Aspect 过 (guo)", "Placed after a verb to express past life experience ('have ever done…')."),
    "把": ("Disposal Construction 把 (bǎ)", "Moves the object BEFORE the verb (S + 把 + O + V + result) to highlight what happens to the object."),
    "被": ("Passive Construction 被 (bèi)", "Marks the passive voice (Patient + 被 + Agent + V), often for unexpected or adverse events."),
    "的": ("Attributive Particle 的 (de)", "Links modifiers/possessors to nouns ('my book' 我的书, 'quiet teahouse' 安静的茶馆)."),
    "地": ("Adverbial Particle 地 (de)", "Turns an adjective/phrase into an adverb before a verb (热情地倒茶 'warmly poured tea')."),
    "得": ("Complement Particle 得 (de)", "Follows a verb/adjective to introduce a degree or manner complement (说得很好 'speaks very well')."),
    "比": ("Comparison 比 (bǐ)", "A + 比 + B + Adjective ('A is more [adj] than B')."),
    "在": ("Location / Progressive 在 (zài)", "Before a place = 'at/in'; before a verb (在/正在 + V) = action in progress ('is doing')."),
    "正": ("Progressive 正 (zhèng)", "‘Right now / in the middle of…’ (正坐在窗边 'was right then sitting by the window')."),
    "就": ("Consequence / Immediacy 就 (jiù)", "Marks quickness, natural consequence ('then right away'), or emphasis ('only / just')."),
    "才": ("Lateness / Condition 才 (cái)", "Marks that something happened later than expected, or 'only then' after a necessary condition."),
    "都": ("Inclusiveness 都 (dōu)", "‘All / both / even’ — always placed BEFORE the verb."),
}

ZH_SENTENCE_PATTERNS = [
    (r"把.+[在到给成完掉去来了]", "把 (bǎ) Structure (HSK 3)", "Subject + 把 + Object + Verb + Complement — focuses on the result or final placement of the object."),
    (r"虽然.+但是", "虽然…但是… (HSK 3)", "‘Although…, (still)…’ — unlike English, Chinese normally uses BOTH 虽然 and 但是 together."),
    (r"因为.+所以", "因为…所以… (HSK 2)", "‘Because…, therefore…’ — standard Chinese cause-and-effect pair."),
    (r"一边.+一边", "一边…一边… (HSK 3)", "‘While doing A, also doing B’ — two simultaneous actions."),
    (r"越.+越", "越…越… (HSK 3)", "‘The more A, the more B’ (e.g., 雨越下越大 'the rain fell harder and harder')."),
    (r"不但.+而且", "不但…而且… (HSK 3)", "‘Not only…, but also…’ — adds escalating emphasis."),
    (r"如果.+就", "如果…就… (HSK 3)", "‘If…, then…’ — standard conditional sentence frame."),
    (r"是.+的", "是…的 Emphasis (HSK 2–3)", "Highlights the time, place, manner, or agent of a past action."),
    (r"极了", "Adj + 极了 (HSK 3)", "‘Extremely / awfully [adj]’ (e.g., 暖和极了 'extremely warm')."),
    (r"[一二两三四五六七八九十百千万几这那每][个位杯本张件条只家场口封篇]", "Number/Demonstrative + Classifier (Measure Word)", "Chinese requires a measure word (classifier) between a number/this/that and a noun (e.g., 一杯茶, 一家茶馆, 一位老爷爷)."),
]

# Reference table for Chinese aspect & key verb modifiers (acts like Chinese's conjugation counterpart!)
ZH_ASPECT_GUIDE = [
    {"pronoun": "Completed (V + 了)", "form": "{w}了", "use": "Action completed (past or sequential)."},
    {"pronoun": "Ongoing (正在 + V)", "form": "正在{w}", "use": "Action happening right now."},
    {"pronoun": "Continuous State (V + 着)", "form": "{w}着", "use": "Sustained state or background action."},
    {"pronoun": "Past Experience (V + 过)", "form": "{w}过", "use": "Have done before at least once."},
    {"pronoun": "Negation · Present/Habit (不 + V)", "form": "不{w}", "use": "Do not / will not (habitual or intention)."},
    {"pronoun": "Negation · Past (没 / 没有 + V)", "form": "没{w}", "use": "Did not happen (replaces 了!)."},
    {"pronoun": "Potential · Can (V + 得了)", "form": "{w}得了", "use": "Able to accomplish the action."},
    {"pronoun": "Attempt · Try (V + 一下)", "form": "{w}一下", "use": "Softens the action ('give it a quick try')."},
]


def lookup_chinese(word: str, sentence: str = "") -> dict[str, Any]:
    entries = lookup_exact("zh", word, limit=6)
    if entries:
        reading = entries[0]["reading"]
        tones = entries[0].get("extra", {}).get("tones") or []
        traditional = entries[0].get("extra", {}).get("traditional", word)
        if len(tones) != len(word):
            _, tones = get_pinyin_and_tones(word)
    else:
        reading, tones = get_pinyin_and_tones(word)
        traditional = word

    # Character-by-character breakdown for multi-character compounds
    characters: list[dict[str, Any]] = []
    if len(word) > 1 and CJK_RE.fullmatch(word):
        char_batch = lookup_many("zh", list(word), limit_per_term=1)
        for idx, ch in enumerate(word):
            ch_entries = char_batch.get(ch, [])
            ch_py, ch_t = (ch_entries[0]["reading"], ch_entries[0].get("extra", {}).get("tones", [5])[0]) if ch_entries else (get_pinyin_and_tones(ch)[0], tones[idx] if idx < len(tones) else 5)
            characters.append({
                "char": ch,
                "reading": ch_py,
                "tone": ch_t,
                "meaning": "; ".join(ch_entries[0]["meanings"][:2]) if ch_entries else "",
            })

    # Detect if it's likely a verb (from CC-CEDICT "to ..." glosses) -> offer Chinese Aspect & Negation Matrix!
    is_verb = any(m.lower().startswith("to ") for e in entries[:2] for m in e.get("meanings", []))
    conjugation = None
    if is_verb and CJK_RE.fullmatch(word) and len(word) <= 3:
        conjugation = {
            "lemma": word,
            "verbClass": "Chinese Verb (Aspect & Negation Patterns)",
            "tenses": [{
                "id": "zh:aspect",
                "title": "Aspect & Negation",
                "nativeTitle": "体貌与否定",
                "use": "Chinese verbs don't conjugate for person or tense — instead they combine with aspect particles (了/着/过) and negators (不/没).",
                "matched": False,
                "rows": [
                    {"pronoun": r["pronoun"], "form": r["form"].format(w=word), "use": r["use"], "matched": (r["form"].format(w=word) in sentence)}
                    for r in ZH_ASPECT_GUIDE
                ],
            }],
        }

    # Grammar hints
    hints: list[dict[str, str]] = []
    if word in ZH_PARTICLE_GUIDES:
        title, desc = ZH_PARTICLE_GUIDES[word]
        hints.append({"title": title, "text": desc})
    for pat, title, desc in ZH_SENTENCE_PATTERNS:
        if sentence and re.search(pat, sentence):
            if len(hints) < 3:
                hints.append({"title": title, "text": desc})

    return {
        "lang": "zh",
        "surface": word,
        "lemma": word,
        "reading": reading,
        "tones": tones,
        "traditional": traditional if traditional != word else "",
        "pos": "verb" if is_verb else (entries[0]["pos"] if entries else "word"),
        "entries": entries[:6],
        "characters": characters,
        "conjugation": conjugation,
        "grammarHints": hints[:4],
    }


def scan_chinese(text: str) -> dict[str, Any]:
    tokens = segment_chinese(text)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for tok in tokens:
        if not tok.get("isWord"):
            continue
        w = tok["text"]
        lemmas.add(w)
        forms[w] = w
        if tok.get("pos"):
            pos_map[w] = tok["pos"]
    return {"lemmas": sorted(lemmas), "forms": forms, "pos": pos_map, "count": len(lemmas)}
