"""Frequency star ratings, multi-word idiom detector, and Root / Kanji / Stem Word Family explorer."""
from __future__ import annotations

import json
import re
from typing import Any

from .db import _dict_conn

# --- 1. Frequency Star Ratings (1–5) ---

SPANISH_TOP_COMMON = {
    "de", "la", "que", "el", "en", "y", "a", "los", "se", "del", "las", "un", "por", "con", "no",
    "una", "su", "para", "es", "al", "lo", "como", "más", "pero", "sus", "le", "ya", "o", "este",
    "ser", "haber", "estar", "tener", "hacer", "poder", "decir", "ir", "ver", "dar", "saber",
    "querer", "llegar", "pasar", "deber", "poner", "parecer", "quedar", "creer", "hablar", "llevar",
    "dejar", "seguir", "encontrar", "llamar", "venir", "pensar", "salir", "volver", "tomar", "conocer",
    "vivir", "sentir", "tratar", "mirar", "contar", "empezar", "esperar", "buscar", "existir", "entrar",
    "trabajar", "escribir", "perder", "producir", "ocurrir", "entender", "pedir", "recibir", "recordar",
    "terminar", "permitir", "aparecer", "conseguir", "comenzar", "servir", "sacar", "necesitar", "mantener",
    "leer", "abrir", "cerrar", "oír", "comer", "beber", "dormir", "caminar", "correr", "amar", "día",
    "vez", "año", "tiempo", "vida", "mano", "parte", "mundo", "casa", "hombre", "mujer", "niño", "noche",
    "agua", "libro", "ciudad", "país", "lugar", "persona", "hora", "cosa", "momento", "forma", "trabajo",
    "todo", "mucho", "poco", "muy", "bien", "mal", "siempre", "nunca", "ahora", "antes", "después",
    "aquí", "allí", "grande", "pequeño", "nuevo", "viejo", "bueno", "malo", "primero", "último", "mismo",
}


def compute_frequency_badge(entries: list[dict[str, Any]], lang: str, lemma: str = "") -> dict[str, Any]:
    """Compute a 1–5 star frequency rating and label from dictionary metadata."""
    if not entries:
        return {"stars": 1, "label": "Rare / Unlisted"}
    top = entries[0]
    freq = int(top.get("freq") or 0)
    meanings_count = len(top.get("meanings") or [])
    head = top.get("headword") or lemma

    if lang == "ja":
        if freq >= 92:
            return {"stars": 5, "label": "Essential (Top 1k)"}
        if freq >= 78:
            return {"stars": 4, "label": "Very Common"}
        if freq >= 55:
            return {"stars": 3, "label": "Common"}
        if freq >= 25:
            return {"stars": 2, "label": "Intermediate"}
        return {"stars": 1, "label": "Literary / Rare"}

    if lang == "zh":
        # CC-CEDICT freq is scored 0..100 based on non-proper, non-variant, length
        score = freq + min(meanings_count * 4, 16)
        if score >= 100 and len(head) <= 2:
            return {"stars": 5, "label": "Essential"}
        if score >= 88:
            return {"stars": 4, "label": "Very Common"}
        if score >= 70:
            return {"stars": 3, "label": "Common"}
        if score >= 45:
            return {"stars": 2, "label": "Intermediate"}
        return {"stars": 1, "label": "Literary / Rare"}

    if lang == "ar":
        score = freq + min(meanings_count * 4, 16)
        if score >= 95:
            return {"stars": 5, "label": "Essential"}
        if score >= 82:
            return {"stars": 4, "label": "Very Common"}
        if score >= 68:
            return {"stars": 3, "label": "Common"}
        if score >= 52:
            return {"stars": 2, "label": "Intermediate"}
        return {"stars": 1, "label": "Literary / Rare"}

    if lang in ("la", "fr"):
        if freq >= 92:
            return {"stars": 5, "label": "Essential (Top 500)"}
        if freq >= 80:
            return {"stars": 4, "label": "Very Common"}
        if freq >= 65:
            return {"stars": 3, "label": "Common"}
        if freq >= 48:
            return {"stars": 2, "label": "Intermediate"}
        return {"stars": 1, "label": "Literary / Rare"}

    # Spanish
    low = (lemma or head).casefold()
    if low in SPANISH_TOP_COMMON:
        return {"stars": 5, "label": "Essential (Top 1k)"}
    if meanings_count >= 6:
        return {"stars": 4, "label": "Very Common"}
    if meanings_count >= 3:
        return {"stars": 3, "label": "Common"}
    if meanings_count >= 2:
        return {"stars": 2, "label": "Intermediate"}
    return {"stars": 1, "label": "Literary / Rare"}


# --- 2. Multi-Word Expressions & Idioms Detector (All 4 Languages) ---

IDIOMS: dict[str, list[tuple[str, str, str]]] = {
    "es": [
        (r"\bech\w*\s+de\s+menos\b", "echar de menos", "to miss (someone or something)"),
        (r"\bdar\w*\s+cuenta\b|\bme\s+di\s+cuenta\b|\bse\s+dio\s+cuenta\b|\bte\s+das\s+cuenta\b", "darse cuenta (de)", "to realize / become aware of"),
        (r"\btener\s+ganas\s+de\b|\btengo\s+ganas\b|\btenía\s+ganas\b|\btuvo\s+ganas\b", "tener ganas de", "to feel like / want to"),
        (r"\ba\s+pesar\s+de\b", "a pesar de", "in spite of / despite"),
        (r"\bsin\s+embargo\b", "sin embargo", "however / nevertheless"),
        (r"\bde\s+repente\b", "de repente", "suddenly / all of a sudden"),
        (r"\bde\s+pronto\b", "de pronto", "suddenly / all at once"),
        (r"\ben\s+cuanto\b", "en cuanto", "as soon as (+ subjunctive for future)"),
        (r"\bpor\s+supuesto\b", "por supuesto", "of course / naturally"),
        (r"\ba\s+menudo\b", "a menudo", "often / frequently"),
        (r"\bde\s+vez\s+en\s+cuando\b", "de vez en cuando", "from time to time / occasionally"),
        (r"\bpor\s+lo\s+tanto\b", "por lo tanto", "therefore / consequently"),
        (r"\bal\s+fin\s+y\s+al\s+cabo\b", "al fin y al cabo", "after all / at the end of the day"),
        (r"\bllevar\w*\s+a\s+cabo\b", "llevar a cabo", "to carry out / accomplish"),
        (r"\bhacer\w*\s+caso\b|\bhizo\s+caso\b|\bhago\s+caso\b", "hacer caso (a)", "to pay attention to / listen to"),
        (r"\ben\s+busca\s+de\b", "en busca de", "in search of"),
        (r"\bhace\s+mucho\s+tiempo\b", "hace mucho tiempo", "a long time ago"),
        (r"\bacab\w*\s+de\b", "acabar de + inf.", "to have just done something"),
        (r"\bvolv\w*\s+a\b|\bvuelv\w*\s+a\b", "volver a + inf.", "to do something again"),
        (r"\bdej\w*\s+de\b", "dejar de + inf.", "to stop doing something"),
        (r"\ben\s+lugar\s+de\b|\ben\s+vez\s+de\b", "en lugar de / en vez de", "instead of"),
        (r"\btal\s+vez\b", "tal vez", "perhaps / maybe (often triggers subjunctive)"),
        (r"\bni\s+siquiera\b", "ni siquiera", "not even"),
    ],
    "fr": [
        (r"\bil\s+y\s+a\b|\bil\s+y\s+avait\b|\bil\s+y\s+aura\b", "il y a", "there is / there are (or 'ago' before a time period)"),
        (r"\ben\s+train\s+de\b", "être en train de", "to be in the middle of doing something"),
        (r"\btout\s+de\s+suite\b", "tout de suite", "right away / immediately"),
        (r"\btout\s+à\s+coup\b", "tout à coup", "suddenly / all of a sudden"),
        (r"\bquand\s+même\b", "quand même", "even so / still / anyway"),
        (r"\bse\s+rend\w*\s+compte\b|\brend\w*\s+compte\b", "se rendre compte (de)", "to realize"),
        (r"\bavoir\s+envie\s+de\b|\benvie\s+de\b", "avoir envie de", "to feel like / want to"),
        (r"\bavoir\s+besoin\s+de\b|\bbesoin\s+de\b", "avoir besoin de", "to need"),
        (r"\bà\s+peine\b", "à peine", "hardly / barely"),
        (r"\bpeut-être\b", "peut-être", "perhaps / maybe"),
        (r"\bpar\s+exemple\b", "par exemple", "for example"),
        (r"\bmalgré\s+tout\b", "malgré tout", "despite everything / after all"),
        (r"\bau\s+lieu\s+de\b", "au lieu de", "instead of"),
        (r"\bpetit\s+à\s+petit\b", "petit à petit", "little by little / gradually"),
    ],
    "la": [
        (r"\bquā\s+dē\s+causā\b|\bqua\s+de\s+causa\b", "quā dē causā", "for this reason / wherefore"),
        (r"\bin\s+primis\b|\bin\s+prīmīs\b", "in prīmīs", "above all / especially"),
        (r"\bsine\s+dubio\b|\bsine\s+dubiō\b", "sine dubiō", "without doubt"),
        (r"\bres\s+publica\b|\brēs\s+pūblica\b|\brei\s+publicae\b", "rēs pūblica", "the republic / the state / commonwealth"),
        (r"\bnon\s+solum.+sed\s+etiam\b|\bnōn\s+sōlum.+sed\s+etiam\b", "nōn sōlum… sed etiam…", "not only… but also…"),
        (r"\bante\s+omnia\b", "ante omnia", "before all else / above all"),
        (r"\bex\s+parte\b", "ex parte", "in part / partly"),
        (r"\bmagna\s+cum\s+laude\b|\bmagna\s+voce\b", "magnā vōce", "in a loud voice"),
        (r"\binter\s+se\b|\binter\s+sē\b", "inter sē", "among themselves / with one another"),
        (r"\btertia\s+pars\b|\buna\s+ex\s+parte\b", "ex parte", "on one side / in part"),
    ],
    "zh": [
        (r"突如其来", "突如其来 (tū rú qí lái)", "occurring unexpectedly / sudden (chengyu)"),
        (r"一边.+一边", "一边…一边… (yībiān… yībiān…)", "doing two actions simultaneously ('while…')"),
        (r"越.+越", "越…越… (yuè… yuè…)", "the more A, the more B"),
        (r"不得不", "不得不 (bùdébù)", "to have no choice but to / cannot help but"),
        (r"来不及", "来不及 (láibují)", "too late / not enough time to"),
        (r"差不多", "差不多 (chàbuduō)", "almost / more or less / roughly"),
        (r"没关系", "没关系 (méi guānxi)", "it doesn't matter / never mind"),
        (r"无论如何", "无论如何 (wúlùn rúhé)", "no matter what / in any case"),
        (r"不由自主", "不由自主 (bùyóuzìzhǔ)", "involuntarily / cannot help oneself (chengyu)"),
        (r"迫不及待", "迫不及待 (pòbùjídài)", "impatient / cannot wait (chengyu)"),
        (r"总而言之", "总而言之 (zǒng'éryánzhī)", "in short / all in all (chengyu)"),
        (r"顺其自然", "顺其自然 (shùnqízìrán)", "let nature take its course (chengyu)"),
        (r"浑身湿透", "浑身湿透 (húnshēn shītòu)", "soaked from head to toe"),
        (r"只好", "只好 (zhǐhǎo)", "to have no choice but to"),
    ],
    "ja": [
        (r"ため息をつく|ため息をつい", "ため息をつく", "to let out a sigh"),
        (r"目の前に", "目の前に (めのまえに)", "right in front of one's eyes"),
        (r"気がつ|気付", "気がつく (きがつく)", "to notice / become aware of"),
        (r"気にす|気にし", "気にする (きにする)", "to worry about / mind"),
        (r"仕方がない|仕方ない|しょうがない", "仕方がない", "it can't be helped / there's no choice"),
        (r"に違いない", "〜に違いない", "must be / no doubt that…"),
        (r"わけにはいかない", "〜わけにはいかない", "cannot afford to / must not…"),
        (r"にもかかわらず", "〜にもかかわらず", "in spite of / despite…"),
        (r"思わず", "思わず (おもわず)", "unintentionally / reflexively / without thinking"),
        (r"立ち上が", "立ち上がる (たちあがる)", "to stand up / rise to one's feet"),
        (r"ページをめくる|ページをめくっ", "ページをめくる", "to turn a page"),
    ],
    "ar": [
        (r"على\s+الرغم\s+من|بالرغم\s+من", "على الرغم من", "in spite of / despite"),
        (r"من\s+أجل", "من أجل", "for the sake of / in order to"),
        (r"في\s+الحقيقة", "في الحقيقة", "in fact / actually"),
        (r"بالإضافة\s+إلى", "بالإضافة إلى", "in addition to"),
        (r"لا\s+بد\s+من", "لا بدّ من", "it is necessary / must"),
        (r"من\s+ناحية\s+أخرى", "من ناحية أخرى", "on the other hand"),
        (r"في\s+نهاية\s+المطاف", "في نهاية المطاف", "at the end of the day / eventually"),
        (r"لا\s+سيما", "لا سيّما", "especially / particularly"),
        (r"في\s+قلب", "في قلب", "in the heart of (figurative: center of)"),
        (r"قبل\s+قرون", "قبل قرون", "centuries ago"),
        (r"على\s+الأقل", "على الأقل", "at least"),
        (r"بشكل\s+عام", "بشكل عام", "in general / generally"),
    ],
}


def detect_idioms(lang: str, sentence: str, word: str = "") -> list[dict[str, str]]:
    if not sentence:
        return []
    # Normalize Arabic diacritics for matching
    haystack = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", sentence) if lang == "ar" else sentence
    found: list[dict[str, str]] = []
    for pattern, expr, meaning in IDIOMS.get(lang, []):
        m = re.search(pattern, haystack, flags=re.IGNORECASE)
        if m:
            matched_text = m.group(0)
            # Prioritize idioms that involve the clicked word (or still include if prominent in the sentence)
            involves_word = not word or (word.casefold() in matched_text.casefold()) or (matched_text.casefold() in word.casefold())
            found.append({
                "expression": expr,
                "meaning": meaning,
                "matched": matched_text,
                "direct": involves_word,
            })
    found.sort(key=lambda x: (not x["direct"], x["expression"]))
    return found[:3]


# --- 3. Word Family Explorer (Kanji / Hanzi / Arabic 3-Letter Root / Spanish Stem) ---

CJK_CHAR_RE = re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF]")


def extract_family_keys(lang: str, lemma: str, conjugation: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Return clickable family keys (Kanji/Hanzi chars, Arabic trilateral root, or Spanish stem)."""
    keys: list[dict[str, str]] = []
    if lang in ("zh", "ja"):
        seen: set[str] = set()
        for ch in CJK_CHAR_RE.findall(lemma or ""):
            if ch not in seen:
                seen.add(ch)
                keys.append({"key": ch, "label": f"{'Kanji' if lang == 'ja' else 'Char'} {ch}"})
        return keys[:5]
    if lang == "ar":
        root = (conjugation or {}).get("root", "")
        bare = re.sub(r"[^\u0621-\u064A]", "", root)
        if len(bare) == 3:
            keys.append({"key": bare, "label": f"Root {root}"})
        else:
            # Try heuristic 3-consonant core for common Arabic nouns (stripping ال/م/ت/ة/ا/و/ي)
            norm = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", lemma or "")
            norm = re.sub(r"^ال", "", norm)
            norm = re.sub(r"[ةاوىي]$", "", norm)
            if norm.startswith(("م", "ت", "ا")) and len(norm) >= 4:
                norm = norm[1:]
            bare2 = re.sub(r"[^\u0621-\u064A]", "", norm)
            if len(bare2) == 3:
                keys.append({"key": bare2, "label": f"Root {' - '.join(bare2)}"})
        return keys
    # Romance / Latin stem (first 4-6 letters before ending)
    clean = re.sub(r"[^a-zàâäçéèêëîïôöùûüÿœæáíóúñāēīōū]", "", (lemma or "").casefold())
    if len(clean) >= 5:
        if lang == "fr":
            stem = re.sub(r"(ement|tion|sion|able|ible|ique|ment|eur|euse|oir|re|er|ir|[es])$", "", clean)
        elif lang == "la":
            stem = re.sub(r"(āre|ēre|ere|īre|are|ire|tio|tās|tas|tus|ium|us|um|is|em|ae|a)$", "", clean)
            if len(stem) >= 3:
                keys.append({"key": stem, "label": f"Stem “{stem}-”"})
            return keys
        else:
            stem = re.sub(r"(arse|erse|irse|ar|er|ir|ción|sión|mente|dad|tad|aje|ero|era|oso|osa|able|ible|ito|ita|[aoes])$", "", clean)
        if len(stem) >= 4:
            keys.append({"key": stem, "label": f"Stem “{stem}-”"})
    return keys


def lookup_word_family(lang: str, key: str, limit: int = 18) -> dict[str, Any]:
    """Find related words sharing a Kanji, Hanzi, Arabic trilateral root (جذر), or Spanish stem."""
    conn = _dict_conn()
    if conn is None or not key.strip():
        return {"lang": lang, "key": key, "items": []}

    clean_key = key.strip()
    items: list[dict[str, Any]] = []
    seen_heads: set[str] = set()

    try:
        if lang in ("zh", "ja"):
            rows = conn.execute(
                """
                SELECT headword, reading, pos, meanings_json, freq
                FROM entries
                WHERE lang = ? AND headword LIKE ?
                ORDER BY freq DESC, length(headword) ASC
                LIMIT ?
                """,
                (lang, f"%{clean_key}%", limit * 3),
            ).fetchall()
        elif lang == "ar":
            # Arabic root pattern: r1 ... r2 ... r3 in order (classic Semitic consonantal root match!)
            bare = re.sub(r"[^\u0621-\u064A]", "", clean_key)
            if len(bare) == 3:
                like_pat = f"%{bare[0]}%{bare[1]}%{bare[2]}%"
                rows = conn.execute(
                    """
                    SELECT headword, reading, pos, meanings_json, freq, normalized
                    FROM entries
                    WHERE lang = 'ar' AND normalized LIKE ? AND length(normalized) <= 8
                    ORDER BY freq DESC, length(normalized) ASC
                    LIMIT ?
                    """,
                    (like_pat, limit * 4),
                ).fetchall()
            else:
                rows = []
        else:
            # Spanish / French / Latin stem family
            stem = clean_key.casefold()
            rows = conn.execute(
                """
                SELECT headword, reading, pos, meanings_json, freq
                FROM entries
                WHERE lang = ? AND normalized LIKE ? AND length(normalized) <= 18
                ORDER BY freq DESC, length(normalized) ASC
                LIMIT ?
                """,
                (lang, f"{stem}%", limit * 3),
            ).fetchall()

        for r in rows:
            head = r["headword"]
            if head in seen_heads:
                continue
            try:
                meanings = json.loads(r["meanings_json"])
            except Exception:
                meanings = []
            if not meanings:
                continue
            seen_heads.add(head)
            items.append({
                "headword": head,
                "reading": r["reading"] or "",
                "pos": r["pos"] or "",
                "meaning": "; ".join(meanings[:2]),
                "freq": int(r["freq"] or 0),
            })
            if len(items) >= limit:
                break
    finally:
        conn.close()

    return {
        "lang": lang,
        "key": clean_key,
        "displayKey": " - ".join(clean_key) if lang == "ar" and len(clean_key) == 3 else clean_key,
        "items": items,
    }
