"""Arabic morphological analyzer, clitic segmenter, root/Form I-X detector, 13-person verb conjugator & grammar teacher."""
from __future__ import annotations

import re
from typing import Any

from .db import lookup_exact, lookup_many

AR_WORD_RE = re.compile(r"([\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+)")
AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")

SUN_LETTERS = set("تثدذرزسشصضطظلن")

# Ordered proclitics (prefixes attached directly to Arabic words)
PROCLITICS = [
    ("وبال", "و (and) + بـ (by/with) + ال (the)"),
    ("فبال", "فـ (so/then) + بـ (by/with) + ال (the)"),
    ("وكال", "و (and) + كـ (like) + ال (the)"),
    ("ولل", "و (and) + لـ (to/for) + ال (the)"),
    ("فلل", "فـ (so/then) + لـ (to/for) + ال (the)"),
    ("وال", "و (and) + ال (the)"),
    ("فال", "فـ (so/then) + ال (the)"),
    ("بال", "بـ (by/with/in) + ال (the)"),
    ("كال", "كـ (like/as) + ال (the)"),
    ("لل", "لـ (to/for) + ال (the)"),
    ("وس", "و (and) + سـ (will — future)"),
    ("فس", "فـ (so) + سـ (will — future)"),
    ("وب", "و (and) + بـ (by/with)"),
    ("ول", "و (and) + لـ (to/for)"),
    ("ال", "ال (definite article 'the')"),
    ("و", "و (conjunction 'and')"),
    ("ف", "فـ (conjunction 'so / then')"),
    ("ب", "بـ (preposition 'with / by / in')"),
    ("ك", "كـ (preposition 'like / as')"),
    ("ل", "لـ (preposition 'to / for / belonging to')"),
    ("س", "سـ (future marker 'will')"),
]

# Attached pronoun & plural/dual suffixes
ENCLITICS = [
    ("هما", "ـهما (their/them — dual)"),
    ("كما", "ـكما (your/you — dual)"),
    ("هم", "ـهم (their/them — masc. pl.)"),
    ("هن", "ـهنّ (their/them — fem. pl.)"),
    ("كم", "ـكم (your/you — masc. pl.)"),
    ("كن", "ـكنّ (your/you — fem. pl.)"),
    ("ها", "ـها (her / its — fem. sg.)"),
    ("نا", "ـنا (our / us)"),
    ("ني", "ـني (me — verb object)"),
    ("ون", "ـون (masc. plural / verb ending)"),
    ("ين", "ـين (masc. plural / dual oblique)"),
    ("ات", "ـات (fem. plural)"),
    ("ان", "ـان (dual nominative)"),
    ("تم", "ـتم (you pl. — past verb)"),
    ("وا", "ـوا (they masc. — past verb)"),
    ("ت", "ـت (past verb ending / fem.)"),
    ("ه", "ـه (his / him / it)"),
    ("ك", "ـك (your / you sg.)"),
    ("ي", "ـي (my / me)"),
    ("ا", "ـا (accusative tanwin / dual)"),
]

AR_TRANSLIT = {
    "ا": "ā", "أ": "ʾa", "إ": "ʾi", "آ": "ʾā", "ء": "ʾ", "ؤ": "ʾ", "ئ": "ʾ",
    "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "ḥ", "خ": "kh",
    "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "ṣ", "ض": "ḍ", "ط": "ṭ", "ظ": "ẓ", "ع": "ʿ", "غ": "gh",
    "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    "ه": "h", "ة": "a(t)", "و": "w", "ي": "y", "ى": "ā",
    "\u064E": "a", "\u064F": "u", "\u0650": "i", "\u064B": "an",
    "\u064C": "un", "\u064D": "in", "\u0652": "", "\u0651": "",
}


def strip_tashkeel(text: str) -> str:
    return AR_DIACRITICS_RE.sub("", text)


def normalize_ar(text: str) -> str:
    text = strip_tashkeel(text)
    text = text.replace("\u0622", "\u0627").replace("\u0623", "\u0627").replace("\u0625", "\u0627").replace("\u0671", "\u0627")
    text = text.replace("\u0649", "\u064A").replace("\u0629", "\u0647")
    return re.sub(r"[^\u0621-\u064A]", "", text)


def transliterate_ar(text: str) -> str:
    out: list[str] = []
    for i, ch in enumerate(text):
        if ch == "\u0651" and out:  # shadda doubles previous consonant
            out.append(out[-1])
        else:
            out.append(AR_TRANSLIT.get(ch, ch))
    return "".join(out)


def _strip_clitics_with_dict(word_norm: str) -> tuple[list[dict[str, Any]], list[dict[str, str]], str]:
    """Try exact match first, then peel proclitics/enclitics and verb prefixes against the dictionary."""
    entries = lookup_exact("ar", word_norm, limit=6)
    if entries:
        return entries, [], word_norm

    # Try single-affix candidates FIRST (enclitic-only or proclitic-only), then prefix+suffix combos,
    # preferring longer remaining stems so e.g. كتبها -> كتب + ها beats ك + تب + ها!
    single_candidates: list[tuple[str, list[dict[str, str]]]] = []
    double_candidates: list[tuple[str, list[dict[str, str]]]] = []

    for suf, suf_note in ENCLITICS:
        if word_norm.endswith(suf) and len(word_norm) - len(suf) >= 3:
            stem = word_norm[: -len(suf)]
            single_candidates.append((stem, [{"part": suf, "type": "suffix", "note": suf_note}]))
            if stem.endswith("ت"):
                single_candidates.append((stem[:-1] + "ه", [{"part": suf, "type": "suffix", "note": suf_note}]))

    for pre, pre_note in PROCLITICS:
        if word_norm.startswith(pre) and len(word_norm) - len(pre) >= 3:
            stem = word_norm[len(pre):]
            single_candidates.append((stem, [{"part": pre, "type": "prefix", "note": pre_note}]))
            if pre.endswith("لل"):
                single_candidates.append(("ل" + stem, [{"part": pre, "type": "prefix", "note": pre_note}]))
            for suf, suf_note in ENCLITICS:
                if stem.endswith(suf) and len(stem) - len(suf) >= 3:
                    s2 = stem[: -len(suf)]
                    double_candidates.append((s2, [
                        {"part": pre, "type": "prefix", "note": pre_note},
                        {"part": suf, "type": "suffix", "note": suf_note},
                    ]))

    # Imperfect verb prefix stripping (ي، ت، أ، ن) e.g. يقرأ -> قرأ
    if len(word_norm) >= 4 and word_norm[0] in {"ي", "ت", "ا", "ن"}:
        v_stem = word_norm[1:]
        prefix_meaning = {"ي": "يـ (he/they — present)", "ت": "تـ (you/she — present)", "ا": "أـ (I — present)", "ن": "نـ (we — present)"}[word_norm[0]]
        single_candidates.append((v_stem, [{"part": word_norm[0], "type": "verb-prefix", "note": prefix_meaning}]))
        for suf, suf_note in ENCLITICS:
            if v_stem.endswith(suf) and len(v_stem) - len(suf) >= 3:
                double_candidates.append((v_stem[: -len(suf)], [
                    {"part": word_norm[0], "type": "verb-prefix", "note": prefix_meaning},
                    {"part": suf, "type": "suffix", "note": suf_note},
                ]))

    single_candidates.sort(key=lambda item: -len(item[0]))
    double_candidates.sort(key=lambda item: -len(item[0]))

    for stem, morphs in [*single_candidates, *double_candidates]:
        found = lookup_exact("ar", stem, limit=6)
        if found:
            return found, morphs, stem

    return [], [], word_norm


# --- Arabic Root (جذر) & Verb Form (وزن I–X) Analyzer + 13-Person Conjugator ---

VERB_FORMS_INFO = {
    "I": ("Form I (فَعَلَ)", "Basic trilateral root meaning."),
    "II": ("Form II (فَعَّلَ)", "Intensive or causative of Form I (doubled middle consonant)."),
    "III": ("Form III (فَاعَلَ)", "Associative / reciprocal action done with someone else."),
    "IV": ("Form IV (أَفْعَلَ)", "Causative / transitive ('to make/cause to do')."),
    "V": ("Form V (تَفَعَّلَ)", "Reflexive / passive of Form II."),
    "VI": ("Form VI (تَفَاعَلَ)", "Mutual / reciprocal action ('to do to each other')."),
    "VII": ("Form VII (اِنْفَعَلَ)", "Passive / reflexive ('to become …ed')."),
    "VIII": ("Form VIII (اِفْتَعَلَ)", "Reflexive or deliberate action (infixed ت after 1st root letter)."),
    "X": ("Form X (اِسْتَفْعَلَ)", "Seeking, requesting, or considering something to be… (prefix استـ)."),
}


def detect_root_and_form(bare_verb: str) -> tuple[str, str] | None:
    """Detect the trilateral root (3 consonants) and Arabic Verb Form (I–X) from a past-tense 3ms verb."""
    s = strip_tashkeel(bare_verb).strip()
    s = re.sub(r"[^\u0621-\u064A]", "", s)
    if len(s) == 3:
        return s, "I"
    if len(s) == 6 and s.startswith(("است", "إست", "أست")):
        return s[3:], "X"
    if len(s) == 5 and s.startswith(("ان", "إن")) and s[2] != "ت":
        return s[2:], "VII"
    if len(s) == 5 and s[0] in {"ا", "إ"} and s[2] == "ت":
        return s[1] + s[3] + s[4], "VIII"
    if len(s) == 5 and s[0] == "ت" and s[2] == "ا":
        return s[1] + s[3] + s[4], "VI"
    if len(s) == 4 and s[0] in {"أ", "ا"}:
        return s[1:], "IV"
    if len(s) == 4 and s[1] == "ا":
        return s[0] + s[2] + s[3], "III"
    if len(s) == 4 and s[0] == "ت":
        return s[1:], "V"
    # Form II has shadda on 2nd letter in vocalized form
    if "\u0651" in bare_verb and len(s) == 3:
        return s, "II"
    return None


def _conjugate_arabic_sound_trilateral(root: str, form_num: str = "I", middle_pres_vowel: str = "\u064F") -> dict[str, Any]:
    """Generate full 13-person Arabic verb conjugation tables across Past, Present Indicative, Subjunctive, Jussive & Imperative."""
    r1, r2, r3 = root[0], root[1], root[2]
    F, D, K, S, SH = "\u064E", "\u064F", "\u0650", "\u0652", "\u0651"  # fatha, damma, kasra, sukun, shadda

    # Build stems by Arabic Verb Form (وزن)
    if form_num == "II":
        past_base = f"{r1}{F}{r2}{SH}{F}{r3}"
        pres_pre_v = D
        pres_stem = f"{r1}{F}{r2}{SH}{K}{r3}"
        imp_stem = f"{r1}{F}{r2}{SH}{K}{r3}"
    elif form_num == "III":
        past_base = f"{r1}{F}ا{r2}{F}{r3}"
        pres_pre_v = D
        pres_stem = f"{r1}{F}ا{r2}{K}{r3}"
        imp_stem = f"{r1}{F}ا{r2}{K}{r3}"
    elif form_num == "IV":
        past_base = f"أ{F}{r1}{S}{r2}{F}{r3}"
        pres_pre_v = D
        pres_stem = f"{r1}{S}{r2}{K}{r3}"
        imp_stem = f"أ{F}{r1}{S}{r2}{K}{r3}"
    elif form_num == "V":
        past_base = f"ت{F}{r1}{F}{r2}{SH}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"ت{F}{r1}{F}{r2}{SH}{F}{r3}"
        imp_stem = f"ت{F}{r1}{F}{r2}{SH}{F}{r3}"
    elif form_num == "VI":
        past_base = f"ت{F}{r1}{F}ا{r2}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"ت{F}{r1}{F}ا{r2}{F}{r3}"
        imp_stem = f"ت{F}{r1}{F}ا{r2}{F}{r3}"
    elif form_num == "VII":
        past_base = f"ا{K}ن{S}{r1}{F}{r2}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"ن{S}{r1}{F}{r2}{K}{r3}"
        imp_stem = f"ا{K}ن{S}{r1}{F}{r2}{K}{r3}"
    elif form_num == "VIII":
        past_base = f"ا{K}{r1}{S}ت{F}{r2}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"{r1}{S}ت{F}{r2}{K}{r3}"
        imp_stem = f"ا{K}{r1}{S}ت{F}{r2}{K}{r3}"
    elif form_num == "X":
        past_base = f"ا{K}س{S}ت{F}{r1}{S}{r2}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"س{S}ت{F}{r1}{S}{r2}{K}{r3}"
        imp_stem = f"ا{K}س{S}ت{F}{r1}{S}{r2}{K}{r3}"
    else:  # Form I
        past_base = f"{r1}{F}{r2}{F}{r3}"
        pres_pre_v = F
        pres_stem = f"{r1}{S}{r2}{middle_pres_vowel}{r3}"
        imp_v = D if middle_pres_vowel == D else K
        imp_stem = f"ا{imp_v}{r1}{S}{r2}{middle_pres_vowel}{r3}"

    past_rows = [
        ("أنا (I)", f"{past_base}{S}ت{D}"),
        ("أنتَ (you m.sg)", f"{past_base}{S}ت{F}"),
        ("أنتِ (you f.sg)", f"{past_base}{S}ت{K}"),
        ("هو (he)", f"{past_base}{F}"),
        ("هي (she)", f"{past_base}{F}ت{S}"),
        ("نحن (we)", f"{past_base}{S}ن{F}ا"),
        ("أنتما (you dual)", f"{past_base}{S}ت{D}م{F}ا"),
        ("هما (they m.dual)", f"{past_base}{F}ا"),
        ("أنتم (you m.pl)", f"{past_base}{S}ت{D}م{S}"),
        ("أنتنّ (you f.pl)", f"{past_base}{S}ت{D}ن{SH}{F}"),
        ("هم (they m.pl)", f"{past_base}{D}وا"),
        ("هنّ (they f.pl)", f"{past_base}{S}ن{F}"),
    ]

    pres_ind_rows = [
        ("أنا (I)", f"أ{pres_pre_v}{pres_stem}{D}"),
        ("أنتَ (you m.sg)", f"ت{pres_pre_v}{pres_stem}{D}"),
        ("أنتِ (you f.sg)", f"ت{pres_pre_v}{pres_stem}{K}ين{F}"),
        ("هو (he)", f"ي{pres_pre_v}{pres_stem}{D}"),
        ("هي (she)", f"ت{pres_pre_v}{pres_stem}{D}"),
        ("نحن (we)", f"ن{pres_pre_v}{pres_stem}{D}"),
        ("أنتما (you dual)", f"ت{pres_pre_v}{pres_stem}{F}ان{K}"),
        ("هما (they m.dual)", f"ي{pres_pre_v}{pres_stem}{F}ان{K}"),
        ("أنتم (you m.pl)", f"ت{pres_pre_v}{pres_stem}{D}ون{F}"),
        ("أنتنّ (you f.pl)", f"ت{pres_pre_v}{pres_stem}{S}ن{F}"),
        ("هم (they m.pl)", f"ي{pres_pre_v}{pres_stem}{D}ون{F}"),
        ("هنّ (they f.pl)", f"ي{pres_pre_v}{pres_stem}{S}ن{F}"),
    ]

    subj_rows = [
        ("أنا (I)", f"أ{pres_pre_v}{pres_stem}{F}"),
        ("أنتَ (you m.sg)", f"ت{pres_pre_v}{pres_stem}{F}"),
        ("أنتِ (you f.sg)", f"ت{pres_pre_v}{pres_stem}{K}ي"),
        ("هو (he)", f"ي{pres_pre_v}{pres_stem}{F}"),
        ("هي (she)", f"ت{pres_pre_v}{pres_stem}{F}"),
        ("نحن (we)", f"ن{pres_pre_v}{pres_stem}{F}"),
        ("أنتم (you m.pl)", f"ت{pres_pre_v}{pres_stem}{D}وا"),
        ("هم (they m.pl)", f"ي{pres_pre_v}{pres_stem}{D}وا"),
    ]

    juss_rows = [
        ("أنا (I)", f"أ{pres_pre_v}{pres_stem}{S}"),
        ("أنتَ (you m.sg)", f"ت{pres_pre_v}{pres_stem}{S}"),
        ("أنتِ (you f.sg)", f"ت{pres_pre_v}{pres_stem}{K}ي"),
        ("هو (he)", f"ي{pres_pre_v}{pres_stem}{S}"),
        ("هي (she)", f"ت{pres_pre_v}{pres_stem}{S}"),
        ("نحن (we)", f"ن{pres_pre_v}{pres_stem}{S}"),
        ("أنتم (you m.pl)", f"ت{pres_pre_v}{pres_stem}{D}وا"),
        ("هم (they m.pl)", f"ي{pres_pre_v}{pres_stem}{D}وا"),
    ]

    imp_rows = [
        ("أنتَ (you m.sg)", f"{imp_stem}{S}"),
        ("أنتِ (you f.sg)", f"{imp_stem}{K}ي"),
        ("أنتما (you dual)", f"{imp_stem}{F}ا"),
        ("أنتم (you m.pl)", f"{imp_stem}{D}وا"),
        ("أنتنّ (you f.pl)", f"{imp_stem}{S}ن{F}"),
    ]

    def fmt(rows):
        return [{"pronoun": p, "form": f, "translit": transliterate_ar(f), "matched": False} for p, f in rows]

    form_title, form_note = VERB_FORMS_INFO.get(form_num, ("Form I (فَعَلَ)", "Basic trilateral pattern."))
    return {
        "lemma": f"{past_base}{F}",
        "root": " - ".join(list(root)),
        "verbClass": form_title,
        "formNote": form_note,
        "tenses": [
            {"id": "ar:past", "title": "Past (Perfect)", "nativeTitle": "الماضي", "use": "Completed past actions.", "rows": fmt(past_rows)},
            {"id": "ar:present", "title": "Present (Indicative)", "nativeTitle": "المضارع المرفوع", "use": "Present, habitual, and future (with سـ/سوف) actions.", "rows": fmt(pres_ind_rows)},
            {"id": "ar:subjunctive", "title": "Subjunctive", "nativeTitle": "المضارع المنصوب", "use": "After أن (that), لن (will not), لِـ (in order to), كي.", "rows": fmt(subj_rows)},
            {"id": "ar:jussive", "title": "Jussive", "nativeTitle": "المضارع المجزوم", "use": "After لم (did not), لا الناهية (don't!), and conditional إنْ.", "rows": fmt(juss_rows)},
            {"id": "ar:imperative", "title": "Imperative", "nativeTitle": "الأمر", "use": "Direct commands to second-person subjects.", "rows": fmt(imp_rows)},
        ],
    }


def build_arabic_conjugation(verb_word: str, surface: str = "") -> dict[str, Any] | None:
    detected = detect_root_and_form(verb_word)
    if not detected:
        return None
    root, form_num = detected
    if len(root) != 3:
        return None
    matrix = _conjugate_arabic_sound_trilateral(root, form_num)
    wanted = normalize_ar(surface)
    matched: list[dict[str, str]] = []
    for t in matrix["tenses"]:
        t_matched = False
        for row in t["rows"]:
            if wanted and normalize_ar(row["form"]) == wanted:
                row["matched"] = True
                t_matched = True
                matched.append({
                    "tense": t["title"],
                    "nativeTense": t["nativeTitle"],
                    "pronoun": row["pronoun"],
                    "form": row["form"],
                    "use": t["use"],
                })
        t["matched"] = t_matched
    matrix["matched"] = matched[:3]
    return matrix


AR_GRAMMAR_PARTICLES = {
    "في": ("Preposition في (fī)", "'In / at / during' — puts the following noun in the genitive case (مجرور, ending in kasra)."),
    "من": ("Preposition مِنْ (min)", "'From / of / than' — puts the following noun in the genitive case."),
    "إلى": ("Preposition إلى (ʾilā)", "'To / toward' — marks direction or destination; takes genitive case."),
    "الى": ("Preposition إلى (ʾilā)", "'To / toward' — marks direction or destination; takes genitive case."),
    "على": ("Preposition على (ʿalā)", "'On / upon / against / obliged to' — takes genitive case."),
    "عن": ("Preposition عن (ʿan)", "'About / concerning / away from' — takes genitive case."),
    "لم": ("Past Negation لَمْ (lam)", "Negates a past action and puts the following present-tense verb into the Jussive mood (المجزوم)!"),
    "لن": ("Future Negation لَنْ (lan)", "Negates a future action ('will never') and puts the following verb into the Subjunctive mood (المنصوب)."),
    "لا": ("Negation لا (lā)", "Negates present-tense verbs or forms negative commands (with Jussive)."),
    "ما": ("Particle ما (mā)", "Can negate past-tense verbs ('did not'), act as a question word ('what?'), or relative pronoun ('that which')."),
    "أن": ("Subjunctive Particle أنْ (ʾan)", "Introduces a verb clause ('to / that') and triggers the Subjunctive mood (المنصوب)."),
    "ان": ("Particle إنّ / أنْ", "إِنَّ ('indeed') takes an accusative subject; أَنْ ('that/to') triggers the subjunctive verb mood."),
    "كان": ("Verb كانَ (kāna)", "'Was / used to be' — keeps its subject nominative and puts its predicate in the accusative (منصوب)."),
    "كانت": ("Verb كانَتْ (kānat)", "3rd-person feminine singular past of كان ('she/it was') — also used for non-human plural subjects in Arabic!"),
    "التي": ("Relative Pronoun الّتي (allatī)", "'Who / which / that' — feminine singular AND used for all non-human plurals!"),
    "الذي": ("Relative Pronoun الّذي (alladhī)", "'Who / which / that' — masculine singular."),
    "كلما": ("Conjunction كلّما (kullamā)", "'Whenever / every time that…' — followed by past-tense verbs."),
}


def segment_arabic(text: str) -> list[dict[str, Any]]:
    parts = AR_WORD_RE.split(text)
    raw_norms = [normalize_ar(p) for p in parts if p and AR_WORD_RE.fullmatch(p)]
    batch = lookup_many("ar", raw_norms, limit_per_term=1)

    tokens: list[dict[str, Any]] = []
    for part in parts:
        if not part:
            continue
        if AR_WORD_RE.fullmatch(part):
            s_norm = normalize_ar(part)
            entries = batch.get(s_norm, [])
            lemma = entries[0]["headword"] if entries else strip_tashkeel(part)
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


def lookup_arabic(word: str, sentence: str = "") -> dict[str, Any]:
    s_norm = normalize_ar(word)
    entries, morphs, matched_stem = _strip_clitics_with_dict(s_norm)

    primary = entries[0] if entries else None
    vocalized = (primary.get("extra", {}).get("vocalized") if primary else None) or (primary["headword"] if primary else word)
    raw_lemma = (primary.get("extra", {}).get("lemma") if primary else None) or vocalized
    lemma = re.sub(r"-[\u064B-\u065F\w]+$", "", raw_lemma).strip() or vocalized
    pos = primary["pos"] if primary else "word"

    # Build conjugation matrix if any entry is a verb or stem matches a verb pattern
    verb_entry = next((e for e in entries if "verb" in e["pos"].lower()), None)
    conjugation = None
    if verb_entry:
        v_lemma = verb_entry.get("extra", {}).get("lemma") or verb_entry["headword"]
        conjugation = build_arabic_conjugation(v_lemma, matched_stem)
        if not conjugation:
            conjugation = build_arabic_conjugation(matched_stem, matched_stem)

    # Grammar hints
    hints: list[dict[str, str]] = []
    if morphs:
        breakdown = " + ".join(f"{m['part']} ({m['note']})" for m in morphs)
        hints.append({
            "title": "Clitic & Affix Breakdown",
            "text": f"Root/stem “{matched_stem}” combined with: {breakdown}.",
        })
    if s_norm.startswith("ال") and len(s_norm) > 2:
        first_after = s_norm[2]
        if first_after in SUN_LETTERS:
            hints.append({
                "title": "Definite Article · Sun Letter (حرف شمسي)",
                "text": f"Because “{first_after}” is a sun letter, the ‘ل’ of ال assimilates into it (pronounced doubled with a shadda, e.g. ash-shams).",
            })
        else:
            hints.append({
                "title": "Definite Article · Moon Letter (حرف قمري)",
                "text": f"Because “{first_after}” is a moon letter, the ‘ل’ of ال is pronounced clearly (al-).",
            })
    if conjugation:
        hints.append({
            "title": f"Root {conjugation['root']} · {conjugation['verbClass']}",
            "text": conjugation.get("formNote", "Arabic verbs derive their meaning from a 3-letter consonantal root placed into a morphological pattern (وزن)."),
        })
    if s_norm in AR_GRAMMAR_PARTICLES:
        p_title, p_desc = AR_GRAMMAR_PARTICLES[s_norm]
        hints.append({"title": p_title, "text": p_desc})
    if "لم " in strip_tashkeel(sentence):
        hints.append({
            "title": "Sentence Pattern · لَمْ + Jussive",
            "text": "The particle لَمْ negates past tense using a present-tense verb in the Jussive mood (المجزوم).",
        })

    return {
        "lang": "ar",
        "surface": word,
        "lemma": lemma,
        "reading": transliterate_ar(vocalized),
        "vocalized": vocalized,
        "pos": pos,
        "entries": entries[:6],
        "morphology": morphs,
        "conjugation": conjugation,
        "grammarHints": hints[:4],
    }


def scan_arabic(text: str) -> dict[str, Any]:
    words = [normalize_ar(m.group(0)) for m in AR_WORD_RE.finditer(text)]
    unique_forms = list(dict.fromkeys(w for w in words if w))
    batch = lookup_many("ar", unique_forms, limit_per_term=1)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for w in unique_forms:
        entries = batch.get(w, [])
        if entries:
            lem = normalize_ar(entries[0].get("extra", {}).get("lemma") or entries[0]["headword"]) or w
            lemmas.add(lem)
            forms[w] = lem
            pos_map[w] = entries[0]["pos"]
        else:
            lemmas.add(w)
            forms[w] = w
    return {"lemmas": sorted(lemmas), "forms": forms, "pos": pos_map, "count": len(lemmas)}
