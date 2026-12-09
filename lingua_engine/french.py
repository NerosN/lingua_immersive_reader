"""French tokenizer (with elision handling), dictionary lookup, 9-tense Verbecc conjugator & grammar teacher."""
from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import Any

from .db import lookup_exact, lookup_many

# Split French elisions cleanly so l'arbre -> [l', arbre], j'avais -> [j', avais]
ELISION_RE = re.compile(r"\b([cdjlmnst]|qu)['’]([A-Za-zÀ-ÖØ-öø-ÿœŒæÆ]+)", flags=re.IGNORECASE)
FR_WORD_RE = re.compile(r"([A-Za-zÀ-ÖØ-öø-ÿœŒæÆ]+(?:-[A-Za-zÀ-ÖØ-öø-ÿœŒæÆ]+)*)")

_VERBECC_FR_LOCK = threading.Lock()
_VERBECC_FR_INSTANCE = None


def norm_fr(text: str) -> str:
    return re.sub(r"[^\wàâäæçéèêëîïôœùûüÿ]", "", text.casefold(), flags=re.UNICODE)


def _verbecc_fr():
    global _VERBECC_FR_INSTANCE
    if _VERBECC_FR_INSTANCE is not None:
        return _VERBECC_FR_INSTANCE
    with _VERBECC_FR_LOCK:
        if _VERBECC_FR_INSTANCE is None:
            try:
                from verbecc import CompleteConjugator
                _VERBECC_FR_INSTANCE = CompleteConjugator("fr")
            except Exception:
                return None
    return _VERBECC_FR_INSTANCE


@lru_cache(maxsize=256)
def _conjugate_verbecc_fr(lemma: str):
    conj = _verbecc_fr()
    if conj is None:
        return None
    try:
        return conj.conjugate(lemma)
    except Exception:
        return None


FRENCH_TENSE_SPECS = [
    ("indicatif", "présent", "Present Indicative", "Présent", "Present facts, ongoing actions, and habits."),
    ("indicatif", "passé-composé", "Passé Composé", "Passé composé", "Completed past actions in everyday spoken and modern written French."),
    ("indicatif", "imparfait", "Imperfect", "Imparfait", "Past habits, descriptions, and ongoing background states."),
    ("indicatif", "passé-simple", "Passé Simple (Literary)", "Passé simple", "Completed narrative past tense used extensively in French novels and literature."),
    ("indicatif", "futur-simple", "Future", "Futur simple", "Future actions and predictions ('will…')."),
    ("conditionnel", "présent", "Conditional", "Conditionnel présent", "Hypothetical outcomes ('would…') and polite requests."),
    ("subjonctif", "présent", "Present Subjunctive", "Subjonctif présent", "Used after 'que' for wishes, doubt, emotion, necessity (il faut que…)."),
    ("subjonctif", "imparfait", "Imperfect Subjunctive", "Subjonctif imparfait", "Formal / literary subjunctive found in classic French novels."),
    ("imperatif", "imperatif-présent", "Imperative", "Impératif", "Direct commands and suggestions."),
]

FR_PRONOUNS = ["je", "tu", "il/elle", "nous", "vous", "ils/elles"]
FR_REG_ER = {
    ("indicatif", "présent"): ["e", "es", "e", "ons", "ez", "ent"],
    ("indicatif", "imparfait"): ["ais", "ais", "ait", "ions", "iez", "aient"],
    ("indicatif", "passé-simple"): ["ai", "as", "a", "âmes", "âtes", "èrent"],
    ("indicatif", "futur-simple"): ["erai", "eras", "era", "erons", "erez", "eront"],
    ("conditionnel", "présent"): ["erais", "erais", "erait", "erions", "eriez", "eraient"],
    ("subjonctif", "présent"): ["e", "es", "e", "ions", "iez", "ent"],
}


def _extract_verbecc_fr_rows(data: Any, mood_val: str, tense_val: str) -> list[dict[str, str]]:
    try:
        moods = data.get_data()["moods"] if hasattr(data, "get_data") else data["moods"]
        mood_table = next((v for k, v in moods.items() if getattr(k, "value", str(k)) == mood_val), None)
        if not mood_table:
            return []
        tense_table = next((v for k, v in mood_table.items() if getattr(k, "value", str(k)) == tense_val), None)
        if not tense_table:
            return []
        rows = []
        for entry in tense_table:
            choices = entry.get("c") if isinstance(entry, dict) else []
            if not choices:
                continue
            raw_pr = entry.get("pr") if isinstance(entry, dict) else ""
            pronoun = getattr(raw_pr, "value", str(raw_pr or ""))
            form = str(choices[0])
            if pronoun:
                form = re.sub(rf"^(?:{re.escape(pronoun)}\s+|j['’]|que\s+{re.escape(pronoun)}\s+|qu['’]{re.escape(pronoun)}\s+|que\s+j['’])", "", form, flags=re.IGNORECASE)
            rows.append({"pronoun": pronoun, "form": form.strip()})
        return rows
    except Exception:
        return []


def build_french_conjugation(lemma: str, surface: str = "") -> dict[str, Any] | None:
    clean_lemma = norm_fr(lemma)
    if not clean_lemma:
        return None
    reflexive = clean_lemma.startswith(("se ", "s'"))
    base_inf = re.sub(r"^(?:se\s+|s['’])", "", lemma.strip().lower())
    if not base_inf.endswith(("er", "ir", "re", "oir")):
        return None

    data = _conjugate_verbecc_fr(lemma.strip().lower()) or _conjugate_verbecc_fr(base_inf)
    wanted = norm_fr(surface)
    tenses: list[dict[str, Any]] = []
    matched_forms: list[dict[str, str]] = []

    for mood_val, tense_val, title, fr_title, note in FRENCH_TENSE_SPECS:
        rows = _extract_verbecc_fr_rows(data, mood_val, tense_val) if data is not None else []
        if not rows and base_inf.endswith("er") and (mood_val, tense_val) in FR_REG_ER:
            stem = base_inf[:-2]
            rows = [{"pronoun": p, "form": stem + end} for p, end in zip(FR_PRONOUNS, FR_REG_ER[(mood_val, tense_val)])]
        if not rows:
            continue
        t_matched = False
        for row in rows:
            parts = [norm_fr(tok) for tok in re.split(r"[\s'’]+", row["form"]) if tok]
            is_match = bool(wanted) and wanted in parts
            row["matched"] = is_match
            if is_match:
                t_matched = True
                matched_forms.append({
                    "tense": title,
                    "nativeTense": fr_title,
                    "pronoun": row["pronoun"],
                    "form": row["form"],
                    "use": note,
                })
        tenses.append({
            "id": f"fr:{mood_val}:{tense_val}",
            "title": title,
            "nativeTitle": fr_title,
            "use": note,
            "matched": t_matched,
            "rows": rows,
        })

    if not tenses:
        return None

    ending_grp = "1st group (-er)" if base_inf.endswith("er") and base_inf != "aller" else (
        "2nd/3rd group (-ir)" if base_inf.endswith("ir") else "3rd group (-re/-oir)"
    )
    return {
        "lemma": lemma.strip().lower(),
        "verbClass": f"French verb · {ending_grp}" + (" (pronominal)" if reflexive else ""),
        "matched": matched_forms[:3],
        "tenses": tenses,
    }


def segment_french(text: str) -> list[dict[str, Any]]:
    """Segment French text, cleanly separating elisions like l'arbre -> l' + arbre so every word is clickable."""
    # Split preserving elided clitics (l', d', j', qu', s', n', c', m', t') as separate clickable tokens
    tokens_raw: list[tuple[str, bool]] = []
    pos = 0
    for m in re.finditer(r"([cdjlmnst]|qu)['’]|([A-Za-zÀ-ÖØ-öø-ÿœŒæÆ]+(?:-[A-Za-zÀ-ÖØ-öø-ÿœŒæÆ]+)*)", text, flags=re.IGNORECASE):
        if m.start() > pos:
            tokens_raw.append((text[pos : m.start()], False))
        tokens_raw.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        tokens_raw.append((text[pos:], False))

    norms = [norm_fr(t) for t, is_w in tokens_raw if is_w]
    batch = lookup_many("fr", norms, limit_per_term=2)

    out: list[dict[str, Any]] = []
    for tok, is_w in tokens_raw:
        if not is_w:
            out.append({"text": tok, "isWord": False})
            continue
        sn = norm_fr(tok)
        entries = batch.get(sn, [])
        lemma = entries[0]["headword"] if entries else sn
        out.append({
            "text": tok,
            "isWord": True,
            "lemma": lemma,
            "reading": "",
            "pos": entries[0]["pos"] if entries else "",
        })
    return out


FR_GRAMMAR_NOTES = {
    "au": ("Contraction au (à + le)", "Mandatory contraction of à + le ('to the / at the' before a masculine singular noun)."),
    "aux": ("Contraction aux (à + les)", "Mandatory contraction of à + les ('to the / at the' before a plural noun)."),
    "du": ("Contraction / Partitive du (de + le)", "Means 'of the / from the' OR partitive 'some' before a masculine singular noun."),
    "des": ("Contraction / Partitive des (de + les)", "Means 'of the' OR plural indefinite article 'some'."),
    "en": ("Preposition / Pronoun en", "As preposition: 'in/by/while (+ -ant)'. As pronoun: replaces 'de + noun' ('some of it / about it')."),
    "y": ("Pronoun y", "Replaces 'à + place/thing' ('there / about it'); in 'il y a' means 'there is / there are'."),
    "ne": ("Negation Frame ne…", "Pairs with pas (not), plus (no longer), jamais (never), rien (nothing), personne (nobody)."),
    "dont": ("Relative Pronoun dont", "Replaces 'de + antecedent' ('whose / of which / about whom')."),
    "où": ("Relative / Question Word où", "'Where' (location) or 'when' (in expressions of time like 'le jour où')."),
}


def lookup_french(word: str, sentence: str = "") -> dict[str, Any]:
    clean_surface = re.sub(r"^(?:[cdjlmnst]|qu)['’]", "", word.strip(), flags=re.IGNORECASE) or word.strip()
    s_norm = norm_fr(clean_surface)
    entries = lookup_exact("fr", s_norm, limit=6)

    # Heuristic regular -er/-ir/-re stem recovery if surface form not directly indexed
    if not entries and len(s_norm) > 3:
        for suf, repls in [
            ("aient", ["er", "ir", "re"]), ("ions", ["er", "ir", "re"]), ("iez", ["er", "ir", "re"]),
            ("ais", ["er", "ir", "re"]), ("ait", ["er", "ir", "re"]), ("èrent", ["er"]),
            ("ons", ["er", "ir", "re"]), ("ez", ["er", "ir", "re"]), ("ent", ["er", "ir", "re"]),
            ("ant", ["er", "ir", "re"]), ("ées", ["er"]), ("ée", ["er"]), ("és", ["er"]), ("é", ["er"]),
            ("es", ["", "er"]), ("s", [""]), ("e", ["", "er"]),
        ]:
            if s_norm.endswith(suf) and len(s_norm) - len(suf) >= 2:
                stem = s_norm[: -len(suf)]
                for r in repls:
                    found = lookup_exact("fr", stem + r, limit=4)
                    if found:
                        entries = found
                        break
                if entries:
                    break

    primary = entries[0] if entries else None
    lemma = primary["headword"] if primary else s_norm
    pos = primary["pos"] if primary else ""

    verb_entry = next((e for e in entries if "verb" in e["pos"].lower() or e["pos"].lower() == "v"), None)
    conjugation = None
    if verb_entry:
        conjugation = build_french_conjugation(verb_entry["headword"], clean_surface)
    elif lemma.endswith(("er", "ir", "re", "oir")):
        conjugation = build_french_conjugation(lemma, clean_surface)

    hints: list[dict[str, str]] = []
    if conjugation and conjugation.get("matched"):
        m = conjugation["matched"][0]
        hints.append({
            "title": f"Conjugation · {m['tense']} ({m['nativeTense']})",
            "text": f"“{clean_surface}” is the {m['pronoun']} form of {conjugation['lemma']}. {m['use']}",
        })
    if s_norm in FR_GRAMMAR_NOTES:
        t, d = FR_GRAMMAR_NOTES[s_norm]
        hints.append({"title": t, "text": d})

    return {
        "lang": "fr",
        "surface": word,
        "lemma": lemma,
        "reading": "",
        "pos": pos or ("verb" if conjugation else "word"),
        "entries": entries[:6],
        "conjugation": conjugation,
        "grammarHints": hints[:4],
    }


def scan_french(text: str) -> dict[str, Any]:
    tokens = segment_french(text)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for tok in tokens:
        if not tok.get("isWord"):
            continue
        sn = norm_fr(tok["text"])
        lem = tok.get("lemma") or sn
        if lem:
            lemmas.add(lem)
            forms[sn] = lem
            if tok.get("pos"):
                pos_map[sn] = tok["pos"]
    return {"lemmas": sorted(lemmas), "forms": forms, "pos": pos_map, "count": len(lemmas)}
