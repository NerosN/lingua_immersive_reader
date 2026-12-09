"""Spanish tokenizer, dictionary lookup, full multi-tense conjugator, and grammar teacher."""
from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import Any

from .db import lookup_exact, lookup_many

_VERBECC_LOCK = threading.Lock()
_VERBECC_INSTANCE = None

WORD_RE = re.compile(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?:['’-][A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*)")
CLITIC_PRONOUNS = ("melo", "mela", "melos", "melas", "telo", "tela", "telos", "telas", "selo", "sela", "selos", "selas", "noslo", "nosla", "noslos", "noslas", "me", "te", "se", "nos", "os", "lo", "la", "los", "las", "le", "les")

ACCENT_STRIP = str.maketrans("áéíóúÁÉÍÓÚ", "aeiouAEIOU")


def norm_es(text: str) -> str:
    return re.sub(r"[^\wáéíóúüñ]", "", text.casefold(), flags=re.UNICODE)


def strip_accents(text: str) -> str:
    return text.translate(ACCENT_STRIP)


def _verbecc_conjugator():
    global _VERBECC_INSTANCE
    if _VERBECC_INSTANCE is not None:
        return _VERBECC_INSTANCE
    with _VERBECC_LOCK:
        if _VERBECC_INSTANCE is None:
            try:
                from verbecc import CompleteConjugator
                _VERBECC_INSTANCE = CompleteConjugator("es")
            except Exception:
                return None
    return _VERBECC_INSTANCE


@lru_cache(maxsize=256)
def _conjugate_verbecc(lemma: str):
    conj = _verbecc_conjugator()
    if conj is None:
        return None
    try:
        return conj.conjugate(lemma)
    except Exception:
        return None


# Mood/tense catalog shown in the interactive Conjugation Teacher
SPANISH_TENSE_SPECS = [
    ("indicative", "present", "Present Indicative", "Presente", "Present facts, habits, and ongoing actions."),
    ("indicative", "past-simple", "Preterite (Past Simple)", "Pretérito indefinido", "Completed past actions and main events in a narrative."),
    ("indicative", "imperfect", "Imperfect", "Pretérito imperfecto", "Habitual past actions, descriptions, and background context."),
    ("indicative", "future", "Future", "Futuro simple", "Future events, predictions, and probability."),
    ("conditional", "present", "Conditional", "Condicional simple", "Hypothetical outcomes ('would…') and polite requests."),
    ("subjunctive", "present", "Present Subjunctive", "Presente de subjuntivo", "Wishes, doubt, emotion, recommendations, and uncertainty."),
    ("subjunctive", "imperfect", "Imperfect Subjunctive", "Imperfecto de subjuntivo", "Hypothetical 'if' clauses ('si tuviera…') and past-tense triggers."),
    ("imperative", "affirmative", "Affirmative Imperative", "Imperativo afirmativo", "Direct commands and instructions."),
    ("imperative", "negative", "Negative Imperative", "Imperativo negativo", "Negative commands ('no hables')."),
]

# Regular conjugation fallback if Verbecc lacks a verb
REGULAR_ENDINGS = {
    "ar": {
        ("indicative", "present"): ["o", "as", "a", "amos", "áis", "an"],
        ("indicative", "past-simple"): ["é", "aste", "ó", "amos", "asteis", "aron"],
        ("indicative", "imperfect"): ["aba", "abas", "aba", "ábamos", "abais", "aban"],
        ("indicative", "future"): ["aré", "arás", "ará", "aremos", "aréis", "arán"],
        ("conditional", "present"): ["aría", "arías", "aría", "aríamos", "aríais", "arían"],
        ("subjunctive", "present"): ["e", "es", "e", "emos", "éis", "en"],
        ("subjunctive", "imperfect"): ["ara", "aras", "ara", "áramos", "arais", "aran"],
    },
    "er": {
        ("indicative", "present"): ["o", "es", "e", "emos", "éis", "en"],
        ("indicative", "past-simple"): ["í", "iste", "ió", "imos", "isteis", "ieron"],
        ("indicative", "imperfect"): ["ía", "ías", "ía", "íamos", "íais", "ían"],
        ("indicative", "future"): ["eré", "erás", "erá", "eremos", "eréis", "erán"],
        ("conditional", "present"): ["ería", "erías", "ería", "eríamos", "eríais", "erían"],
        ("subjunctive", "present"): ["a", "as", "a", "amos", "áis", "an"],
        ("subjunctive", "imperfect"): ["iera", "ieras", "iera", "iéramos", "ierais", "ieran"],
    },
    "ir": {
        ("indicative", "present"): ["o", "es", "e", "imos", "ís", "en"],
        ("indicative", "past-simple"): ["í", "iste", "ió", "imos", "isteis", "ieron"],
        ("indicative", "imperfect"): ["ía", "ías", "ía", "íamos", "íais", "ían"],
        ("indicative", "future"): ["iré", "irás", "irá", "iremos", "iréis", "irán"],
        ("conditional", "present"): ["iría", "irías", "iría", "iríamos", "iríais", "irían"],
        ("subjunctive", "present"): ["a", "as", "a", "amos", "áis", "an"],
        ("subjunctive", "imperfect"): ["iera", "ieras", "iera", "iéramos", "ierais", "ieran"],
    },
}
PRONOUNS = ["yo", "tú", "él/ella/Ud.", "nosotros", "vosotros", "ellos/ellas/Uds."]
REFLEXIVE_CLITICS = ["me", "te", "se", "nos", "os", "se"]


VERBECC_MOOD_MAP = {
    "indicative": "indicativo",
    "subjunctive": "subjuntivo",
    "conditional": "condicional",
    "imperative": "imperativo",
    "infinitive": "infinitivo",
    "gerund": "gerundio",
    "participle": "participo",
}

VERBECC_TENSE_MAP = {
    ("indicative", "present"): "presente",
    ("indicative", "past-simple"): "pretérito-perfecto-simple",
    ("indicative", "imperfect"): "pretérito-imperfecto",
    ("indicative", "future"): "futuro",
    ("conditional", "present"): "presente",
    ("subjunctive", "present"): "presente",
    ("subjunctive", "imperfect"): "pretérito-imperfecto-1",
    ("imperative", "affirmative"): "afirmativo",
    ("imperative", "negative"): "negativo",
    ("gerund", "gerund"): "gerundio",
    ("participle", "past-participle"): "participo",
}


def _extract_verbecc_rows(data: Any, mood_name: str, tense_name: str) -> list[dict[str, str]]:
    try:
        moods = data.get_data()["moods"] if hasattr(data, "get_data") else data["moods"]
        wanted_mood = VERBECC_MOOD_MAP.get(mood_name, mood_name)
        wanted_tense = VERBECC_TENSE_MAP.get((mood_name, tense_name), tense_name)
        mood_table = next((v for k, v in moods.items() if getattr(k, "value", str(k)) == wanted_mood), None)
        if not mood_table:
            return []
        tense_table = next((v for k, v in mood_table.items() if getattr(k, "value", str(k)) == wanted_tense), None)
        if not tense_table:
            return []
        rows = []
        for entry in tense_table:
            choices = entry.get("c") if isinstance(entry, dict) else (entry.get_conjugations() if hasattr(entry, "get_conjugations") else [])
            if not choices:
                continue
            raw_pr = entry.get("pr") if isinstance(entry, dict) else (entry.get_pronoun() if hasattr(entry, "get_pronoun") else "")
            pronoun = getattr(raw_pr, "value", str(raw_pr or ""))
            form = str(choices[0])
            if pronoun:
                form = re.sub(rf"^{re.escape(pronoun)}\s+", "", form, flags=re.IGNORECASE)
            rows.append({"pronoun": pronoun, "form": form})
        return rows
    except Exception:
        return []


def build_conjugation_matrix(lemma: str, surface: str = "") -> dict[str, Any] | None:
    """Build a full multi-tense Spanish conjugation matrix and pinpoint the clicked form."""
    clean_lemma = norm_es(lemma)
    if not clean_lemma:
        return None
    reflexive = clean_lemma.endswith("se") and len(clean_lemma) > 4
    base_inf = clean_lemma[:-2] if reflexive else clean_lemma
    if not base_inf.endswith(("ar", "er", "ir", "ír")):
        return None

    data = _conjugate_verbecc(clean_lemma) or (reflexive and _conjugate_verbecc(base_inf))
    wanted = norm_es(surface)
    wanted_no_acc = strip_accents(wanted)

    tenses: list[dict[str, Any]] = []
    matched_forms: list[dict[str, str]] = []

    for mood, tense, title, es_title, note in SPANISH_TENSE_SPECS:
        rows: list[dict[str, str]] = []
        if data is not None:
            rows = _extract_verbecc_rows(data, mood, tense)
        if not rows:
            ending_type = "ir" if base_inf.endswith(("ir", "ír")) else base_inf[-2:]
            endings = REGULAR_ENDINGS.get(ending_type, {}).get((mood, tense))
            if endings:
                stem = base_inf[:-2]
                for i, (p, end) in enumerate(zip(PRONOUNS, endings)):
                    f = f"{REFLEXIVE_CLITICS[i]} {stem}{end}" if reflexive else f"{stem}{end}"
                    rows.append({"pronoun": p, "form": f})
        if not rows:
            continue

        tense_matched = False
        for row in rows:
            parts = [norm_es(tok) for tok in row["form"].split()]
            is_match = bool(wanted) and (wanted in parts or (len(wanted) > 2 and any(strip_accents(p) == wanted_no_acc for p in parts)))
            row["matched"] = is_match
            if is_match:
                tense_matched = True
                matched_forms.append({
                    "tense": title,
                    "nativeTense": es_title,
                    "mood": mood,
                    "pronoun": row["pronoun"],
                    "form": row["form"],
                    "use": note,
                })
        tenses.append({
            "id": f"{mood}:{tense}",
            "mood": mood,
            "tense": tense,
            "title": title,
            "nativeTitle": es_title,
            "use": note,
            "matched": tense_matched,
            "rows": rows,
        })

    if not tenses:
        return None

    # Non-finite forms
    stem = base_inf[:-2]
    gerund = stem + ("ando" if base_inf.endswith("ar") else "iendo")
    participle = stem + ("ado" if base_inf.endswith("ar") else "ido")
    if data is not None:
        g_rows = _extract_verbecc_rows(data, "gerund", "gerund")
        if g_rows:
            gerund = g_rows[0]["form"]
        p_rows = _extract_verbecc_rows(data, "participle", "past-participle")
        if p_rows:
            participle = p_rows[0]["form"]

    # Check if surface matches gerund, participle, or infinitive
    if wanted:
        if wanted == norm_es(gerund) or wanted.startswith(strip_accents(norm_es(gerund))):
            matched_forms.insert(0, {
                "tense": "Gerund (-ndo)", "nativeTense": "Gerundio", "mood": "non-finite",
                "pronoun": "—", "form": gerund, "use": "Used with 'estar' for progressive actions ('estoy leyendo') or manner."
            })
        elif wanted in {norm_es(participle), norm_es(participle)[:-1] + "a", norm_es(participle) + "s", norm_es(participle)[:-1] + "as"}:
            matched_forms.insert(0, {
                "tense": "Past Participle", "nativeTense": "Participio", "mood": "non-finite",
                "pronoun": "—", "form": participle, "use": "Used with 'haber' for compound tenses ('he comido') or as an adjective."
            })
        elif wanted == clean_lemma or wanted == base_inf:
            matched_forms.insert(0, {
                "tense": "Infinitive", "nativeTense": "Infinitivo", "mood": "non-finite",
                "pronoun": "—", "form": clean_lemma, "use": "The unconjugated dictionary form; used after modal verbs and prepositions."
            })

    return {
        "lemma": clean_lemma,
        "verbClass": f"-{base_inf[-2:]} verb" + (" (reflexive)" if reflexive else ""),
        "nonFinite": {"infinitive": clean_lemma, "gerund": gerund, "participle": participle},
        "matched": matched_forms[:3],
        "tenses": tenses,
    }


def _strip_enclitic(word_norm: str) -> tuple[str, str | None]:
    """Handle Spanish attached object/reflexive pronouns like acordarme, dárselo, diciéndome."""
    for clitic in CLITIC_PRONOUNS:
        if word_norm.endswith(clitic) and len(word_norm) > len(clitic) + 2:
            stem = word_norm[: -len(clitic)]
            candidates = [stem, strip_accents(stem)]
            for cand in candidates:
                if cand.endswith(("ar", "er", "ir", "ando", "iendo", "yendo")):
                    return cand, clitic
    return word_norm, None


def segment_spanish(text: str) -> list[dict[str, Any]]:
    """Tokenize Spanish text into clickable words and punctuation with lemma lookup."""
    parts = WORD_RE.split(text)
    raw_words = [norm_es(p) for p in parts if p and WORD_RE.fullmatch(p)]
    batch = lookup_many("es", raw_words, limit_per_term=2)

    tokens: list[dict[str, Any]] = []
    for part in parts:
        if not part:
            continue
        if WORD_RE.fullmatch(part):
            s_norm = norm_es(part)
            entries = batch.get(s_norm, [])
            lemma = entries[0]["headword"] if entries else s_norm
            pos = entries[0]["pos"] if entries else ""
            tokens.append({
                "text": part,
                "isWord": True,
                "lemma": lemma,
                "reading": "",
                "pos": pos,
            })
        else:
            tokens.append({"text": part, "isWord": False})
    return tokens


def lookup_spanish(word: str, sentence: str = "") -> dict[str, Any]:
    s_norm = norm_es(word)
    entries = lookup_exact("es", s_norm, limit=6)
    clitic_used = None

    if not entries:
        stripped, clitic = _strip_enclitic(s_norm)
        if clitic:
            clitic_used = clitic
            entries = lookup_exact("es", stripped, limit=6)
            if not entries and stripped.endswith(("ando", "iendo")):
                for inf_end in ("ar", "er", "ir"):
                    cand = stripped[: -4 if stripped.endswith("ando") else -5] + inf_end
                    entries = lookup_exact("es", cand, limit=4)
                    if entries:
                        break

    # Detect reflexive pronoun preceding the verb in sentence (e.g. "se levantaba")
    sent_lower = sentence.casefold()
    preceding_clitic = None
    m = re.search(rf"\b(me|te|se|nos|os)\s+{re.escape(word.casefold())}\b", sent_lower)
    if m:
        preceding_clitic = m.group(1)

    primary = entries[0] if entries else None
    lemma = primary["headword"] if primary else s_norm
    pos = primary["pos"] if primary else ""

    # Check if any candidate is a verb
    verb_entry = next(
        (e for e in entries if any(tag in e["pos"].lower() for tag in ("verb", "v"))),
        None,
    )
    conjugation = None
    if verb_entry:
        conj_lemma = verb_entry["headword"]
        if (preceding_clitic or clitic_used in {"me", "te", "se", "nos", "os"}) and not conj_lemma.endswith("se"):
            conj_lemma = conj_lemma + "se"
        conjugation = build_conjugation_matrix(conj_lemma, word)
    elif lemma.endswith(("ar", "er", "ir", "se")):
        conjugation = build_conjugation_matrix(lemma, word)

    return {
        "lang": "es",
        "surface": word,
        "lemma": lemma,
        "reading": "",
        "pos": pos or ("verb" if conjugation else "word"),
        "entries": entries,
        "clitic": clitic_used or preceding_clitic,
        "conjugation": conjugation,
        "grammarHints": _spanish_grammar_hints(word, lemma, sentence, conjugation, clitic_used or preceding_clitic),
    }


SPANISH_PREPOSITIONS = {
    "por": "Cause, means, route, duration, or exchange ('because of', 'through', 'for').",
    "para": "Purpose, destination, recipient, or deadline ('in order to', 'toward', 'for').",
    "a": "Direction/destination, time, indirect object, or the 'personal a' before a specific human direct object.",
    "de": "Possession, origin, material, or linking two nouns ('of', 'from').",
    "en": "Location inside/on, time frame, or means of transport ('in', 'on', 'at').",
    "con": "Accompaniment, instrument, or manner ('with').",
    "sin": "Absence or lack ('without').",
    "hacia": "Direction or approximate time ('toward').",
    "mientras": "Simultaneous action ('while') — often pairs with the imperfect tense.",
}


def _spanish_grammar_hints(
    word: str, lemma: str, sentence: str, conjugation: dict[str, Any] | None, clitic: str | None
) -> list[dict[str, str]]:
    hints: list[dict[str, str]] = []
    w_low = norm_es(word)

    if conjugation and conjugation.get("matched"):
        top = conjugation["matched"][0]
        hints.append({
            "title": f"Conjugation · {top['tense']} ({top['nativeTense']})",
            "text": f"“{word}” is the {top['pronoun']} form of {conjugation['lemma']}. {top['use']}",
        })
    if clitic:
        hints.append({
            "title": f"Clitic / Reflexive Pronoun (“{clitic}”)",
            "text": f"The pronoun “{clitic}” pairs with the verb (reflexive, reciprocal, or object pronoun). Spanish attaches clitics to the end of infinitives, gerunds, and affirmative commands.",
        })
    if w_low in SPANISH_PREPOSITIONS:
        hints.append({
            "title": f"Preposition / Connector “{word}”",
            "text": SPANISH_PREPOSITIONS[w_low],
        })
    if w_low in {"ser", "es", "son", "era", "fue", "sea", "sido"} or lemma == "ser":
        hints.append({
            "title": "Ser vs. Estar",
            "text": "‘Ser’ expresses identity, origin, inherent characteristics, time, and passive voice; ‘estar’ expresses location, states, emotions, and ongoing actions (-ndo).",
        })
    elif w_low in {"estar", "está", "están", "estaba", "estuvo", "esté", "estado"} or lemma == "estar":
        hints.append({
            "title": "Estar vs. Ser",
            "text": "‘Estar’ expresses physical location, temporary states/feelings, results of actions, and progressive tenses (estar + gerund).",
        })
    if re.search(r"\bsi\s+\w+(ara|aras|áramos|aran|iera|ieras|iéramos|ieran|ese|eses|esen)\b", sentence.casefold()):
        hints.append({
            "title": "Hypothetical Si-Clause",
            "text": "‘Si’ + imperfect subjunctive expresses a contrary-to-fact or hypothetical condition, usually paired with the conditional tense.",
        })
    return hints


def scan_spanish(text: str) -> dict[str, Any]:
    words = [norm_es(m.group(0)) for m in WORD_RE.finditer(text)]
    unique_forms = list(dict.fromkeys(w for w in words if w))
    batch = lookup_many("es", unique_forms, limit_per_term=1)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for w in unique_forms:
        entries = batch.get(w, [])
        if entries:
            lem = entries[0]["headword"]
            lemmas.add(lem)
            forms[w] = lem
            pos_map[w] = entries[0]["pos"]
        else:
            lemmas.add(w)
            forms[w] = w
    return {"lemmas": sorted(lemmas), "forms": forms, "pos": pos_map, "count": len(lemmas)}
