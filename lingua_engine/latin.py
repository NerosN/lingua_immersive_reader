"""Latin morphological de-inflector, Whitaker's Words lookup, full Conjugation (I-IV) & Noun Declension (1-5) teacher."""
from __future__ import annotations

import re
from typing import Any

from .db import lookup_exact, lookup_many

LATIN_WORD_RE = re.compile(r"([A-Za-zĀĒĪŌŪȲāēīōūȳÆŒæœ]+)")
LATIN_MACRON_TRANS = str.maketrans("āēīōūȳĀĒĪŌŪȲ", "aeiouyAEIOUY")


def norm_la(text: str) -> str:
    s = text.translate(LATIN_MACRON_TRANS).casefold()
    s = s.replace("j", "i").replace("v", "u")
    return re.sub(r"[^a-z]", "", s)


# --- Latin Noun Declension Tables (Declensions 1–5) ---

DECLENSION_ENDINGS = {
    (1, "F"): [("Nominative", "a", "ae"), ("Genitive", "ae", "ārum"), ("Dative", "ae", "īs"), ("Accusative", "am", "ās"), ("Ablative", "ā", "īs"), ("Vocative", "a", "ae")],
    (2, "M"): [("Nominative", "us", "ī"), ("Genitive", "ī", "ōrum"), ("Dative", "ō", "īs"), ("Accusative", "um", "ōs"), ("Ablative", "ō", "īs"), ("Vocative", "e", "ī")],
    (2, "N"): [("Nominative", "um", "a"), ("Genitive", "ī", "ōrum"), ("Dative", "ō", "īs"), ("Accusative", "um", "a"), ("Ablative", "ō", "īs"), ("Vocative", "um", "a")],
    (3, "M"): [("Nominative", "—", "ēs"), ("Genitive", "is", "um"), ("Dative", "ī", "ibus"), ("Accusative", "em", "ēs"), ("Ablative", "e", "ibus"), ("Vocative", "—", "ēs")],
    (3, "N"): [("Nominative", "—", "a"), ("Genitive", "is", "um"), ("Dative", "ī", "ibus"), ("Accusative", "—", "a"), ("Ablative", "e", "ibus"), ("Vocative", "—", "a")],
    (4, "M"): [("Nominative", "us", "ūs"), ("Genitive", "ūs", "uum"), ("Dative", "uī", "ibus"), ("Accusative", "um", "ūs"), ("Ablative", "ū", "ibus"), ("Vocative", "us", "ūs")],
    (4, "N"): [("Nominative", "ū", "ua"), ("Genitive", "ūs", "uum"), ("Dative", "ū", "ibus"), ("Accusative", "ū", "ua"), ("Ablative", "ū", "ibus"), ("Vocative", "ū", "ua")],
    (5, "F"): [("Nominative", "ēs", "ēs"), ("Genitive", "eī", "ērum"), ("Dative", "eī", "ēbus"), ("Accusative", "em", "ēs"), ("Ablative", "ē", "ēbus"), ("Vocative", "ēs", "ēs")],
}

CASE_USES = {
    "Nominative": "Subject of the sentence or predicate nominative.",
    "Genitive": "Possession ('of…') or partitive ('of the…').",
    "Dative": "Indirect object ('to / for…').",
    "Accusative": "Direct object or motion toward (after ad, in, per).",
    "Ablative": "Means/instrument ('by/with'), separation ('from'), location ('in').",
    "Vocative": "Direct address ('O…!').",
}


def build_latin_declension(entry: dict[str, Any], surface: str = "") -> dict[str, Any] | None:
    extra = entry.get("extra") or {}
    decl = int(extra.get("decl") or 0)
    if decl not in (1, 2, 3, 4, 5):
        return None
    gender = (extra.get("gender") or ("F" if decl in (1, 5) else "M")).upper()
    g_key = "N" if gender == "N" else ("F" if decl in (1, 5) else "M")
    pattern = DECLENSION_ENDINGS.get((decl, g_key))
    if not pattern:
        return None

    stems = extra.get("stems") or []
    nom_stem = stems[0] if len(stems) > 0 and stems[0] else entry["headword"]
    obl_stem = stems[1] if len(stems) > 1 and stems[1] else nom_stem
    wanted = norm_la(surface)

    sg_rows = []
    pl_rows = []
    matched = []
    for case_name, sg_end, pl_end in pattern:
        sg_form = nom_stem if sg_end == "—" else f"{obl_stem}{sg_end}"
        if decl == 2 and extra.get("var") in (3, 4) and case_name in ("Nominative", "Vocative"):
            sg_form = nom_stem
        pl_form = f"{obl_stem}{pl_end}"
        sg_m = bool(wanted) and norm_la(sg_form) == wanted
        pl_m = bool(wanted) and norm_la(pl_form) == wanted
        sg_rows.append({"pronoun": case_name, "form": sg_form, "use": CASE_USES[case_name], "matched": sg_m})
        pl_rows.append({"pronoun": case_name, "form": pl_form, "use": CASE_USES[case_name], "matched": pl_m})
        if sg_m:
            matched.append({"tense": f"{case_name} Singular", "nativeTense": f"Declension {decl}", "pronoun": gender, "form": sg_form, "use": CASE_USES[case_name]})
        if pl_m:
            matched.append({"tense": f"{case_name} Plural", "nativeTense": f"Declension {decl}", "pronoun": gender, "form": pl_form, "use": CASE_USES[case_name]})

    ord_lbl = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}.get(decl, f"{decl}th")
    return {
        "lemma": entry.get("reading") or entry["headword"],
        "verbClass": f"Declension {decl} Noun ({gender})",
        "matched": matched[:3],
        "tenses": [
            {"id": "la:sg", "title": "Singular", "nativeTitle": "Singulāris", "use": f"Singular cases ({ord_lbl} declension).", "matched": any(r["matched"] for r in sg_rows), "rows": sg_rows},
            {"id": "la:pl", "title": "Plural", "nativeTitle": "Plūrālis", "use": f"Plural cases ({ord_lbl} declension).", "matched": any(r["matched"] for r in pl_rows), "rows": pl_rows},
        ],
    }


# --- Latin Verb Conjugation Engine (Conjugations 1–4 + Irregular sum/esse) ---

LA_PERSONS = ["ego (I)", "tū (you sg.)", "is/ea/id (he/she/it)", "nōs (we)", "vōs (you pl.)", "eī/eae/ea (they)"]

SUM_CONJ = {
    "Present": ["sum", "es", "est", "sumus", "estis", "sunt"],
    "Imperfect": ["eram", "erās", "erat", "erāmus", "erātis", "erant"],
    "Future": ["erō", "eris", "erit", "erimus", "eritis", "erunt"],
    "Perfect": ["fuī", "fuistī", "fuit", "fuimus", "fuistis", "fuērunt"],
    "Pluperfect": ["fueram", "fuerās", "fuerat", "fuerāmus", "fuerātis", "fuerant"],
    "Present Subjunctive": ["sim", "sīs", "sit", "sīmus", "sītis", "sint"],
    "Imperfect Subjunctive": ["essem", "essēs", "esset", "essēmus", "essētis", "essent"],
}


def build_latin_conjugation(entry: dict[str, Any], surface: str = "") -> dict[str, Any] | None:
    extra = entry.get("extra") or {}
    head_norm = norm_la(entry["headword"])
    wanted = norm_la(surface)

    # Irregular sum, esse
    if head_norm in {"sum", "esse"}:
        tenses = []
        matched = []
        for title, forms in SUM_CONJ.items():
            rows = []
            for p, f in zip(LA_PERSONS, forms):
                is_m = bool(wanted) and norm_la(f) == wanted
                rows.append({"pronoun": p, "form": f, "matched": is_m})
                if is_m:
                    matched.append({"tense": title, "nativeTense": "esse", "pronoun": p, "form": f, "use": "Irregular verb 'to be'."})
            tenses.append({"id": f"la:sum:{title}", "title": title, "nativeTitle": "", "use": "Irregular paradigm of sum, esse, fuī.", "matched": any(r["matched"] for r in rows), "rows": rows})
        return {"lemma": "sum, esse, fuī, futūrus", "verbClass": "Irregular Latin verb", "matched": matched[:3], "tenses": tenses}

    conj = int(extra.get("decl") or 0)
    var = int(extra.get("var") or 0)
    if conj == 3 and var == 4:
        conj = 4
    stems = extra.get("stems") or []
    s1 = stems[0] if len(stems) > 0 and stems[0] else ""
    s2 = stems[1] if len(stems) > 1 and stems[1] else s1
    s3 = stems[2] if len(stems) > 2 and stems[2] else ""
    s4 = stems[3] if len(stems) > 3 and stems[3] else ""
    if conj == 4 and s1.endswith("i") and s2 and s1 == s2 + "i":
        s1 = s2

    if conj not in (1, 2, 3, 4) or not s1:
        # Fallback inference from infinitive
        hw = entry["headword"].lower()
        if hw.endswith("are"):
            conj, s1, s2 = 1, hw[:-3], hw[:-3]
        elif hw.endswith("ire"):
            conj, s1, s2 = 4, hw[:-3], hw[:-3]
        elif hw.endswith("ere"):
            conj, s1, s2 = 2, hw[:-3], hw[:-3]
        else:
            return None

    if conj == 1:
        pres = [f"{s1}ō", f"{s2}ās", f"{s2}at", f"{s2}āmus", f"{s2}ātis", f"{s2}ant"]
        impf = [f"{s2}ābam", f"{s2}ābās", f"{s2}ābat", f"{s2}ābāmus", f"{s2}ābātis", f"{s2}ābant"]
        fut = [f"{s2}ābō", f"{s2}ābis", f"{s2}ābit", f"{s2}ābimus", f"{s2}ābitis", f"{s2}ābunt"]
        psub = [f"{s2}em", f"{s2}ēs", f"{s2}et", f"{s2}ēmus", f"{s2}ētis", f"{s2}ent"]
        inf = f"{s2}āre"
        imp_forms = [f"{s2}ā", f"{s2}āte"]
    elif conj == 2:
        pres = [f"{s1}eō", f"{s2}ēs", f"{s2}et", f"{s2}ēmus", f"{s2}ētis", f"{s2}ent"]
        impf = [f"{s2}ēbam", f"{s2}ēbās", f"{s2}ēbat", f"{s2}ēbāmus", f"{s2}ēbātis", f"{s2}ēbant"]
        fut = [f"{s2}ēbō", f"{s2}ēbis", f"{s2}ēbit", f"{s2}ēbimus", f"{s2}ēbitis", f"{s2}ēbunt"]
        psub = [f"{s2}eam", f"{s2}eās", f"{s2}eat", f"{s2}eāmus", f"{s2}eātis", f"{s2}eant"]
        inf = f"{s2}ēre"
        imp_forms = [f"{s2}ē", f"{s2}ēte"]
    elif conj == 3:
        pres = [f"{s1}ō", f"{s2}is", f"{s2}it", f"{s2}imus", f"{s2}itis", f"{s2}unt"]
        impf = [f"{s2}ēbam", f"{s2}ēbās", f"{s2}ēbat", f"{s2}ēbāmus", f"{s2}ēbātis", f"{s2}ēbant"]
        fut = [f"{s2}am", f"{s2}ēs", f"{s2}et", f"{s2}ēmus", f"{s2}ētis", f"{s2}ent"]
        psub = [f"{s2}am", f"{s2}ās", f"{s2}at", f"{s2}āmus", f"{s2}ātis", f"{s2}ant"]
        inf = f"{s2}ere"
        imp_forms = [f"{s2}e", f"{s2}ite"]
    else:  # conj 4
        pres = [f"{s1}iō", f"{s2}īs", f"{s2}it", f"{s2}īmus", f"{s2}ītis", f"{s2}iunt"]
        impf = [f"{s2}iēbam", f"{s2}iēbās", f"{s2}iēbat", f"{s2}iēbāmus", f"{s2}iēbātis", f"{s2}iēbant"]
        fut = [f"{s2}iam", f"{s2}iēs", f"{s2}iet", f"{s2}iēmus", f"{s2}iētis", f"{s2}ient"]
        psub = [f"{s2}iam", f"{s2}iās", f"{s2}iat", f"{s2}iāmus", f"{s2}iātis", f"{s2}iant"]
        inf = f"{s2}īre"
        imp_forms = [f"{s2}ī", f"{s2}īte"]

    isub = [f"{inf}m", f"{inf}s", f"{inf}t", f"{inf}mus", f"{inf}tis", f"{inf}nt"]
    tense_specs = [
        ("Present Indicative", "Praesēns", "Present action ('I do / am doing').", pres),
        ("Imperfect Indicative", "Imperfectum", "Ongoing or repeated past action ('was doing / used to do').", impf),
        ("Future Indicative", "Futūrum", "Future action ('will do').", fut),
    ]
    if s3:
        perf = [f"{s3}ī", f"{s3}istī", f"{s3}it", f"{s3}imus", f"{s3}istis", f"{s3}ērunt"]
        plup = [f"{s3}eram", f"{s3}erās", f"{s3}erat", f"{s3}erāmus", f"{s3}erātis", f"{s3}erant"]
        tense_specs.append(("Perfect Indicative", "Perfectum", "Completed past action ('did / has done').", perf))
        tense_specs.append(("Pluperfect Indicative", "Plūsquamperfectum", "Action completed before another past event ('had done').", plup))
    tense_specs.append(("Present Subjunctive", "Coniūnctīvus Praesēns", "Wishes, purpose (ut/nē), indirect commands, and potential clauses.", psub))
    tense_specs.append(("Imperfect Subjunctive", "Coniūnctīvus Imperfectum", "Secondary-sequence purpose/result clauses and contrary-to-fact conditions.", isub))

    tenses = []
    matched = []
    for title, native, use_note, forms in tense_specs:
        rows = []
        for p, f in zip(LA_PERSONS, forms):
            is_m = bool(wanted) and norm_la(f) == wanted
            rows.append({"pronoun": p, "form": f, "matched": is_m})
            if is_m:
                matched.append({"tense": title, "nativeTense": native, "pronoun": p, "form": f, "use": use_note})
        tenses.append({"id": f"la:{title}", "title": title, "nativeTitle": native, "use": use_note, "matched": any(r["matched"] for r in rows), "rows": rows})

    tenses.append({
        "id": "la:imperative",
        "title": "Imperative",
        "nativeTitle": "Imperātīvus",
        "use": "Direct commands (singular & plural).",
        "matched": any(wanted and norm_la(f) == wanted for f in imp_forms),
        "rows": [
            {"pronoun": "tū (sg.)", "form": imp_forms[0], "matched": bool(wanted and norm_la(imp_forms[0]) == wanted)},
            {"pronoun": "vōs (pl.)", "form": imp_forms[1], "matched": bool(wanted and norm_la(imp_forms[1]) == wanted)},
        ],
    })

    gerund_v = {1: "a", 2: "e", 3: "e", 4: "ie"}.get(conj, "e")
    return {
        "lemma": extra.get("principalParts") or entry["headword"],
        "verbClass": f"Conjugation {conj} Latin verb",
        "nonFinite": {"infinitive": inf, "gerund": f"{s2}{gerund_v}ndī", "participle": f"{s4}us" if s4 else f"{s2}{gerund_v}ns"},
        "matched": matched[:3],
        "tenses": tenses,
    }


# --- Latin Enclitic & Inflectional Ending De-Inflector ---

LATIN_ENDINGS_ORDERED = [
    # Longer verb & noun endings first
    ("abamus", "verb impf. 1pl"), ("abatis", "verb impf. 2pl"), ("ebamus", "verb impf. 1pl"), ("ebatis", "verb impf. 2pl"),
    ("eramus", "verb plup. 1pl"), ("eratis", "verb plup. 2pl"), ("abimus", "verb fut. 1pl"), ("ebimus", "verb fut. 1pl"),
    ("averunt", "verb perf. 3pl"), ("erunt", "verb perf. 3pl"), ("abant", "verb impf. 3pl"), ("ebant", "verb impf. 3pl"),
    ("erant", "verb plup. 3pl"), ("isset", "verb plup. subj."), ("issent", "verb plup. subj."),
    ("arum", "1st decl. gen. pl."), ("orum", "2nd decl. gen. pl."), ("erum", "5th decl. gen. pl."),
    ("ibus", "3rd/4th decl. dat./abl. pl."), ("ebus", "5th decl. dat./abl. pl."), ("istis", "verb perf. 2pl"),
    ("imus", "verb 1pl"), ("itis", "verb 2pl"), ("amus", "verb 1pl"), ("atis", "verb 2pl"), ("emus", "verb 1pl"), ("etis", "verb 2pl"),
    ("abat", "verb impf. 3sg"), ("ebat", "verb impf. 3sg"), ("abam", "verb impf. 1sg"), ("ebam", "verb impf. 1sg"),
    ("abit", "verb fut. 3sg"), ("ebit", "verb fut. 3sg"), ("erat", "verb plup. 3sg"), ("eram", "verb plup. 1sg"),
    ("isti", "verb perf. 2sg"), ("ntur", "verb pass. 3pl"), ("atur", "verb pass. 3sg"), ("etur", "verb pass. 3sg"), ("itur", "verb pass. 3sg"),
    ("ant", "verb 3pl"), ("ent", "verb 3pl"), ("unt", "verb 3pl"), ("int", "verb 3pl"),
    ("are", "1st conj. inf."), ("ere", "2nd/3rd conj. inf."), ("ire", "4th conj. inf."),
    ("tur", "verb pass. 3sg"), ("mus", "verb 1pl"), ("tis", "verb 2pl"), ("ium", "3rd decl. gen. pl."), ("uum", "4th decl. gen. pl."),
    ("ae", "1st decl. gen./dat. sg. or nom. pl."), ("am", "1st decl. acc. sg."), ("as", "1st decl. acc. pl."),
    ("us", "2nd/4th decl. nom. sg."), ("um", "2nd decl. acc./nom. sg."), ("os", "2nd decl. acc. pl."),
    ("is", "gen. sg. / dat.-abl. pl. / verb 2sg"), ("em", "3rd/5th decl. acc. sg."), ("es", "3rd/5th decl. pl. / verb 2sg"),
    ("at", "verb 3sg"), ("et", "verb 3sg"), ("it", "verb 3sg"), ("nt", "verb 3pl"),
    ("a", "1st decl. / neut. pl."), ("o", "2nd decl. dat./abl. sg. / verb 1sg"), ("i", "gen. sg. / nom. pl. / perf. 1sg"),
    ("e", "3rd decl. abl. sg. / voc. sg."), ("u", "4th decl. abl. sg."), ("s", "ending"), ("t", "verb 3sg"), ("m", "acc. sg. / verb 1sg"),
]


def _rank_latin_entries(entries: list[dict[str, Any]], query_norm: str, expected_pos: str = "") -> list[dict[str, Any]]:
    def score(e: dict[str, Any]) -> tuple[int, int, int, int]:
        pos_code = (e.get("extra") or {}).get("posCode", "")
        pos_str = (e.get("pos") or "").lower()
        freq = int(e.get("freq") or 0)
        is_core = 1 if freq >= 95 else 0
        exact_hw = 1 if (norm_la(e.get("headword") or "") == query_norm and (pos_str or pos_code)) else 0
        if expected_pos == "V":
            pos_match = 2 if (pos_code == "V" or "verb" in pos_str) else 0
        elif expected_pos == "N":
            pos_match = 2 if (pos_code in ("N", "ADJ") or "noun" in pos_str or "adj" in pos_str) else 0
        else:
            pos_match = 1 if (pos_code or pos_str) else 0
        return (is_core, pos_match, exact_hw, freq)
    return sorted(entries, key=score, reverse=True)


def _lookup_latin_with_morphology(word_norm: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    entries = lookup_exact("la", word_norm, limit=10)
    morphs: list[dict[str, str]] = []
    if entries:
        return _rank_latin_entries(entries, word_norm)[:6], morphs

    # Check enclitics: -que (and), -ne (question), -ve (or)
    working = word_norm
    for enc, note in [("que", "-que ('and' — attached to the second word)"), ("ne", "-ne (yes/no question particle)"), ("ve", "-ve ('or')")]:
        if working.endswith(enc) and len(working) - len(enc) >= 2:
            base = working[: -len(enc)]
            morphs.append({"part": f"-{enc}", "type": "enclitic", "note": note})
            found = lookup_exact("la", base, limit=10)
            if found:
                return _rank_latin_entries(found, base)[:6], morphs
            working = base
            break

    # Irregular sum/esse forms
    if working in {norm_la(f) for forms in SUM_CONJ.values() for f in forms}:
        found = lookup_exact("la", "sum", limit=6)
        if found:
            return _rank_latin_entries(found, "sum", "V")[:6], morphs

    # Strip Latin case/verb endings against Whitaker stems (matching POS!)
    for end, note in LATIN_ENDINGS_ORDERED:
        if working.endswith(end) and len(working) - len(end) >= 2:
            stem = working[: -len(end)]
            found = lookup_exact("la", stem, limit=10)
            if found:
                has_verb = "verb" in note or "conj." in note
                has_noun = "decl." in note or "gen." in note or "acc." in note or "abl." in note or "dat." in note
                exp = "V" if (has_verb and not has_noun) else ("N" if (has_noun and not has_verb) else "")
                ranked = _rank_latin_entries(found, stem, exp)
                # Only accept stem match if expected POS actually exists among candidates (prevents verb endings matching nouns!)
                if exp == "V" and not any(((e.get("extra") or {}).get("posCode") == "V" or "verb" in (e.get("pos") or "").lower()) for e in ranked):
                    continue
                if exp == "N" and not any(((e.get("extra") or {}).get("posCode") in ("N", "ADJ") or "noun" in (e.get("pos") or "").lower() or "adj" in (e.get("pos") or "").lower()) for e in ranked):
                    continue
                morphs.append({"part": f"-{end}", "type": "inflection", "note": note})
                return ranked[:6], morphs
    return [], morphs


def segment_latin(text: str) -> list[dict[str, Any]]:
    parts = LATIN_WORD_RE.split(text)
    norms = [norm_la(p) for p in parts if p and LATIN_WORD_RE.fullmatch(p)]
    batch = lookup_many("la", norms, limit_per_term=4)
    tokens: list[dict[str, Any]] = []
    for part in parts:
        if not part:
            continue
        if LATIN_WORD_RE.fullmatch(part):
            sn = norm_la(part)
            entries = _rank_latin_entries(batch.get(sn, []), sn)
            lemma = entries[0]["headword"] if entries else sn
            tokens.append({"text": part, "isWord": True, "lemma": lemma, "reading": "", "pos": entries[0]["pos"] if entries else ""})
        else:
            tokens.append({"text": part, "isWord": False})
    return tokens


LA_PARTICLES = {
    "ut": ("Conjunction ut", "With Indicative: 'as / when'. With Subjunctive: 'in order that' (purpose) or 'so that' (result)!"),
    "cum": ("Preposition / Conjunction cum", "With Ablative noun: 'with'. With Subjunctive verb: 'when / since / although'."),
    "in": ("Preposition in", "With Accusative: 'into / onto / against' (motion). With Ablative: 'in / on' (location)."),
    "ad": ("Preposition ad", "Always takes Accusative: 'to / toward / near / for the purpose of'."),
    "ab": ("Preposition ā / ab", "Always takes Ablative: 'away from / by' (agent of passive verbs)."),
    "ex": ("Preposition ē / ex", "Always takes Ablative: 'out of / from'."),
    "ne": ("Conjunction nē", "Triggers Subjunctive for negative purpose ('lest / so that… not') or negative commands."),
    "et": ("Conjunction et", "'And'; 'et… et…' means 'both… and…'."),
    "sed": ("Conjunction sed", "'But / however'."),
    "quod": ("Conjunction / Pronoun quod", "'Because' (conjunction) or neuter relative pronoun 'which / that'."),
}


def lookup_latin(word: str, sentence: str = "") -> dict[str, Any]:
    sn = norm_la(word)
    entries, morphs = _lookup_latin_with_morphology(sn)
    primary = entries[0] if entries else None
    lemma = primary["headword"] if primary else sn
    principal = primary.get("reading", "") if primary else ""
    pos = primary["pos"] if primary else "word"

    conjugation = None
    for cand in entries[:3]:
        c_pos_code = (cand.get("extra") or {}).get("posCode", "")
        c_pos = (cand.get("pos") or "").lower()
        if c_pos_code == "V" or "verb" in c_pos:
            conjugation = build_latin_conjugation(cand, word)
            if conjugation:
                break
        elif c_pos_code == "N" or "noun" in c_pos:
            conjugation = build_latin_declension(cand, word)
            if conjugation:
                break

    hints: list[dict[str, str]] = []
    if morphs:
        hints.append({
            "title": "Morphological Analysis",
            "text": " + ".join(f"{m['part']} ({m['note']})" for m in morphs),
        })
    if conjugation and conjugation.get("matched"):
        m = conjugation["matched"][0]
        hints.append({
            "title": f"Inflection · {m['tense']} ({m['nativeTense']})",
            "text": f"“{word}” matches {m['pronoun']} ({m['form']}). {m['use']}",
        })
    if sn in LA_PARTICLES:
        t, d = LA_PARTICLES[sn]
        hints.append({"title": t, "text": d})

    return {
        "lang": "la",
        "surface": word,
        "lemma": lemma,
        "reading": principal,
        "pos": pos,
        "entries": entries[:6],
        "morphology": morphs,
        "conjugation": conjugation,
        "grammarHints": hints[:4],
    }


def scan_latin(text: str) -> dict[str, Any]:
    words = [norm_la(m.group(0)) for m in LATIN_WORD_RE.finditer(text)]
    unique = list(dict.fromkeys(w for w in words if w))
    batch = lookup_many("la", unique, limit_per_term=1)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for w in unique:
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
