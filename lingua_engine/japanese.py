"""Japanese morphological analyzer (fugashi/UniDic), Furigana generator, de-inflector, conjugator & JLPT grammar teacher."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .db import lookup_exact

KANJI_RE = re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF々]")
JP_WORD_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ー]+")


@lru_cache(maxsize=1)
def _tagger():
    try:
        from fugashi import Tagger
        return Tagger()
    except Exception:
        return None


def kata_to_hira(text: str) -> str:
    if not text:
        return ""
    try:
        import jaconv
        return jaconv.kata2hira(text)
    except Exception:
        out = []
        for ch in text:
            code = ord(ch)
            out.append(chr(code - 0x60) if 0x30A1 <= code <= 0x30F6 else ch)
        return "".join(out)


def has_kanji(text: str) -> bool:
    return bool(KANJI_RE.search(text))


def _pos_label_ja(pos1: str, pos2: str = "") -> str:
    mapping = {
        "名詞": "noun",
        "動詞": "verb",
        "形容詞": "i-adjective",
        "形状詞": "na-adjective",
        "副詞": "adverb",
        "助詞": "particle",
        "助動詞": "auxiliary",
        "接続詞": "conjunction",
        "連体詞": "pre-noun adjectival",
        "感動詞": "interjection",
        "代名詞": "pronoun",
        "接頭辞": "prefix",
        "接尾辞": "suffix",
    }
    return mapping.get(pos1, pos1 or "")


def _build_ruby_pairs(surface: str, reading_hira: str) -> list[dict[str, str]]:
    """Split surface into kanji/kana chunks with aligned furigana (e.g. 食べて -> [{t:'食',r:'た'},{t:'べて',r:''}])."""
    if not reading_hira or not has_kanji(surface) or surface == reading_hira:
        return [{"t": surface, "r": ""}]
    # Trim matching hiragana prefix & suffix
    s_start, r_start = 0, 0
    while s_start < len(surface) and r_start < len(reading_hira) and surface[s_start] == reading_hira[r_start]:
        s_start += 1
        r_start += 1
    s_end, r_end = len(surface), len(reading_hira)
    while s_end > s_start and r_end > r_start and surface[s_end - 1] == reading_hira[r_end - 1]:
        s_end -= 1
        r_end -= 1
    pairs: list[dict[str, str]] = []
    if s_start > 0:
        pairs.append({"t": surface[:s_start], "r": ""})
    if s_end > s_start:
        pairs.append({"t": surface[s_start:s_end], "r": reading_hira[r_start:r_end]})
    if s_end < len(surface):
        pairs.append({"t": surface[s_end:], "r": ""})
    return pairs


def segment_japanese(text: str) -> list[dict[str, Any]]:
    """Segment Japanese text into words/morphemes with Furigana readings, lemmas, and merged verb chains."""
    tagger = _tagger()
    if tagger is None:
        # Fallback regex split
        tokens = []
        for m in re.finditer(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF々ー]+|[^\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF々ー]+", text):
            chunk = m.group(0)
            is_w = bool(JP_WORD_RE.fullmatch(chunk))
            tokens.append({"text": chunk, "isWord": is_w, "lemma": chunk, "reading": "", "pos": ""})
        return tokens

    # Process line-by-line to preserve newlines/spaces cleanly
    tokens: list[dict[str, Any]] = []
    for seg in re.split(r"(\n+|\s+)", text):
        if not seg:
            continue
        if seg.isspace():
            tokens.append({"text": seg, "isWord": False})
            continue
        raw_nodes = list(tagger(seg))
        i = 0
        while i < len(raw_nodes):
            node = raw_nodes[i]
            surf = node.surface
            feat = node.feature
            pos1 = getattr(feat, "pos1", "") or ""
            pos2 = getattr(feat, "pos2", "") or ""
            if pos1 in {"補助記号", "記号", "空白"} or not JP_WORD_RE.search(surf):
                tokens.append({"text": surf, "isWord": False})
                i += 1
                continue

            lemma = getattr(feat, "lemma", None) or surf
            # UniDic lemmas sometimes include "-reading" like "来る-くる" or "為る-する"
            if "-" in lemma:
                lemma = lemma.split("-", 1)[0]
            kana_read = kata_to_hira(getattr(feat, "kana", None) or getattr(feat, "pron", None) or "")
            c_type = getattr(feat, "cType", "") or ""
            c_form = getattr(feat, "cForm", "") or ""

            # Merge verb/adjective + immediately following inflectional auxiliaries (e.g., 読んでいた, 食べさせられた, 諦めずに)
            merged_surf = surf
            merged_read = kana_read or surf
            chain = [{"surface": surf, "lemma": lemma, "pos": _pos_label_ja(pos1, pos2), "cForm": c_form}]
            j = i + 1
            if pos1 in {"動詞", "形容詞"}:
                while j < len(raw_nodes):
                    nxt = raw_nodes[j]
                    nf = nxt.feature
                    npos1 = getattr(nf, "pos1", "") or ""
                    npos2 = getattr(nf, "pos2", "") or ""
                    nsurf = nxt.surface
                    nlemma = (getattr(nf, "lemma", None) or nsurf).split("-", 1)[0]
                    nkana = kata_to_hira(getattr(nf, "kana", None) or "") or nsurf
                    # Attach auxiliaries (た/ない/ます/られる/させる/たい/う/よう), conjunctive て/で, and auxiliary verbs (いる/しまう/おく/くる/いく after て)
                    attach = (
                        npos1 == "助動詞"
                        or (npos1 == "助詞" and npos2 == "接続助詞" and nsurf in {"て", "で", "ば", "ながら", "つつ"})
                        or (npos1 == "動詞" and npos2 == "非自立可能" and chain[-1]["surface"] in {"て", "で"})
                    )
                    if not attach:
                        break
                    merged_surf += nsurf
                    merged_read += nkana
                    chain.append({"surface": nsurf, "lemma": nlemma, "pos": _pos_label_ja(npos1, npos2), "cForm": getattr(nf, "cForm", "") or ""})
                    j += 1

            ruby = _build_ruby_pairs(merged_surf, merged_read) if has_kanji(merged_surf) else []
            tokens.append({
                "text": merged_surf,
                "isWord": True,
                "lemma": lemma,
                "reading": merged_read if merged_read != merged_surf else "",
                "ruby": ruby,
                "pos": _pos_label_ja(pos1, pos2),
                "cType": c_type,
                "chain": chain if len(chain) > 1 else None,
            })
            i = j
    return tokens


# --- Japanese Verb & Adjective Conjugation Engine ---

GODAN_MAP = {
    "う": ("わ", "い", "う", "え", "お", "って", "った"),
    "く": ("か", "き", "く", "け", "こ", "いて", "いた"),
    "ぐ": ("が", "ぎ", "ぐ", "げ", "ご", "いで", "いだ"),
    "す": ("さ", "し", "す", "せ", "そ", "して", "した"),
    "つ": ("た", "ち", "つ", "て", "と", "って", "った"),
    "ぬ": ("な", "に", "ぬ", "ね", "の", "んで", "んだ"),
    "ぶ": ("ば", "び", "ぶ", "べ", "ぼ", "んで", "んだ"),
    "む": ("ま", "み", "む", "め", "も", "んで", "んだ"),
    "る": ("ら", "り", "る", "れ", "ろ", "って", "った"),
}

AUX_EXPLANATIONS = {
    "ます": ("Polite (-masu)", "Makes the verb polite/formal for everyday conversation."),
    "た": ("Past / Completed (-ta)", "Marks a completed or past action (plain past tense)."),
    "だ": ("Past / Copula (-da)", "Marks past tense (after voiced sound) or plain copula."),
    "ない": ("Negative (-nai)", "Negates the verb ('does not…')."),
    "ず": ("Literary Negative (-zu)", "Formal/literary negative ('without doing…')."),
    "ぬ": ("Literary Negative (-nu)", "Classical/literary negative equivalent to ない."),
    "て": ("Te-form (-te)", "Connects clauses ('and…'), expresses manner, or leads into auxiliary verbs like ている."),
    "で": ("Te-form (-de)", "Voiced te-form connecting clauses or leading into auxiliaries."),
    "いる": ("Progressive / State (-te iru)", "Ongoing action ('is doing') or resulting state ('has done and remains so')."),
    "居る": ("Progressive / State (-te iru)", "Ongoing action ('is doing') or resulting state."),
    "しまう": ("Completion / Regret (-te shimau)", "Action done completely or regrettably/unintentionally."),
    "仕舞う": ("Completion / Regret (-te shimau)", "Action done completely or regrettably."),
    "いく": ("Continuing forward (-te iku)", "Change or action continuing onward into the future."),
    "行く": ("Continuing forward (-te iku)", "Change or action progressing onward."),
    "くる": ("Coming into being (-te kuru)", "Change/action developing up to the present moment."),
    "来る": ("Coming into being (-te kuru)", "Change/action developing up to now."),
    "られる": ("Passive / Potential (-rareru)", "Expresses passive voice ('is done') or ability ('can do') for Ichidan verbs."),
    "れる": ("Passive / Potential (-reru)", "Expresses passive voice or spontaneous/respectful meaning."),
    "させる": ("Causative (-saseru)", "Expresses making or letting someone do the action."),
    "せる": ("Causative (-seru)", "Expresses making or letting someone do the action."),
    "たい": ("Desiderative (-tai)", "Expresses the speaker's desire ('want to…')."),
    "う": ("Volitional (-ou/-you)", "Expresses intention ('let's…', 'I think I'll…')."),
    "よう": ("Volitional (-you)", "Expresses intention ('let's…', 'I'll…')."),
    "ば": ("Conditional (-ba)", "Provisional 'if…' condition."),
    "ながら": ("Simultaneous (-nagara)", "Doing two actions at the same time ('while…')."),
}


def build_japanese_conjugation(lemma: str, pos_tags: list[str], c_type: str = "", surface: str = "") -> dict[str, Any] | None:
    if not lemma:
        return None
    joined = " ".join(pos_tags).lower() + " " + c_type

    # Detect verb/adj class
    is_suru = lemma in {"する", "為る"} or lemma.endswith("する") or "サ行変格" in c_type or "suru" in joined
    is_kuru = lemma in {"来る", "くる"} or "カ行変格" in c_type or "kuru" in joined
    is_ichidan = "ichidan" in joined or "一段" in c_type
    is_godan = "godan" in joined or "五段" in c_type
    is_iadj = "adjective (keiyoushi)" in joined or "形容詞" in c_type or "i-adjective" in joined

    forms: list[dict[str, str]] = []
    verb_class = ""

    if is_suru:
        prefix = lemma[:-2] if lemma.endswith("する") else ""
        verb_class = "Suru irregular verb (サ変)"
        forms = [
            {"name": "Dictionary (Plain)", "jp": "辞書形", "form": f"{prefix}する", "use": "Plain present / future."},
            {"name": "Polite (-masu)", "jp": "丁寧形", "form": f"{prefix}します", "use": "Polite present / future."},
            {"name": "Negative (Plain)", "jp": "否定形", "form": f"{prefix}しない", "use": "Plain 'do not…'."},
            {"name": "Past (Plain)", "jp": "過去形", "form": f"{prefix}した", "use": "Plain past ('did')."},
            {"name": "Te-form", "jp": "て形", "form": f"{prefix}して", "use": "Connects actions; +いる for progressive."},
            {"name": "Potential", "jp": "可能形", "form": f"{prefix}できる", "use": "'Can do…'."},
            {"name": "Passive", "jp": "受身形", "form": f"{prefix}される", "use": "'Be done…'."},
            {"name": "Causative", "jp": "使役形", "form": f"{prefix}させる", "use": "'Make / let someone do…'."},
            {"name": "Volitional", "jp": "意向形", "form": f"{prefix}しよう", "use": "'Let's… / I will…'."},
            {"name": "Conditional (-ba)", "jp": "仮定形", "form": f"{prefix}すれば", "use": "'If…'."},
            {"name": "Imperative", "jp": "命令形", "form": f"{prefix}しろ / {prefix}せよ", "use": "Direct command."},
        ]
    elif is_kuru:
        verb_class = "Kuru irregular verb (カ変)"
        forms = [
            {"name": "Dictionary (Plain)", "jp": "辞書形", "form": "来る (くる)", "use": "Plain present / future."},
            {"name": "Polite (-masu)", "jp": "丁寧形", "form": "来ます (きます)", "use": "Polite present / future."},
            {"name": "Negative (Plain)", "jp": "否定形", "form": "来ない (こない)", "use": "Plain 'do not come'."},
            {"name": "Past (Plain)", "jp": "過去形", "form": "来た (きた)", "use": "Plain past ('came')."},
            {"name": "Te-form", "jp": "て形", "form": "来て (きて)", "use": "Connective / progressive stem."},
            {"name": "Potential", "jp": "可能形", "form": "来られる (こられる)", "use": "'Can come'."},
            {"name": "Passive", "jp": "受身形", "form": "来られる (こられる)", "use": "Suffering passive."},
            {"name": "Causative", "jp": "使役形", "form": "来させる (こさせる)", "use": "'Make / let come'."},
            {"name": "Volitional", "jp": "意向形", "form": "来よう (こよう)", "use": "'Let's come'."},
            {"name": "Conditional (-ba)", "jp": "仮定形", "form": "来れば (くれば)", "use": "'If one comes'."},
            {"name": "Imperative", "jp": "命令形", "form": "来い (こい)", "use": "Direct command."},
        ]
    elif is_ichidan and lemma.endswith("る"):
        stem = lemma[:-1]
        verb_class = "Ichidan verb (一段 / -ru verb)"
        forms = [
            {"name": "Dictionary (Plain)", "jp": "辞書形", "form": lemma, "use": "Plain present / future."},
            {"name": "Polite (-masu)", "jp": "丁寧形", "form": f"{stem}ます", "use": "Polite present / future."},
            {"name": "Negative (Plain)", "jp": "否定形", "form": f"{stem}ない", "use": "Plain negative."},
            {"name": "Past (Plain)", "jp": "過去形", "form": f"{stem}た", "use": "Plain past."},
            {"name": "Past Negative", "jp": "過去否定", "form": f"{stem}なかった", "use": "Plain 'did not…'."},
            {"name": "Te-form", "jp": "て形", "form": f"{stem}て", "use": "Connective form; +いる = ongoing/state."},
            {"name": "Potential", "jp": "可能形", "form": f"{stem}られる", "use": "'Can…' (spoken often shortens to -れる)."},
            {"name": "Passive", "jp": "受身形", "form": f"{stem}られる", "use": "'Be …ed'."},
            {"name": "Causative", "jp": "使役形", "form": f"{stem}させる", "use": "'Make / let someone…'."},
            {"name": "Causative-Passive", "jp": "使役受身", "form": f"{stem}させられる", "use": "'Be made to…'."},
            {"name": "Volitional", "jp": "意向形", "form": f"{stem}よう", "use": "'Let's… / I'll…'."},
            {"name": "Conditional (-ba)", "jp": "仮定形", "form": f"{stem}れば", "use": "'If…'."},
            {"name": "Imperative", "jp": "命令形", "form": f"{stem}ろ / {stem}よ", "use": "Direct command."},
        ]
    elif is_godan and lemma[-1] in GODAN_MAP:
        stem = lemma[:-1]
        last = lemma[-1]
        a, i, u, e, o, te, ta = GODAN_MAP[last]
        if lemma in {"行く", "いく"}:
            te, ta = "って", "った"
        neg = "ない" if lemma in {"ある", "有る"} else f"{stem}{a}ない"
        verb_class = f"Godan verb (五段 / -{last} verb)"
        forms = [
            {"name": "Dictionary (Plain)", "jp": "辞書形", "form": lemma, "use": "Plain present / future."},
            {"name": "Polite (-masu)", "jp": "丁寧形", "form": f"{stem}{i}ます", "use": "Polite present / future."},
            {"name": "Negative (Plain)", "jp": "否定形", "form": neg, "use": "Plain negative."},
            {"name": "Past (Plain)", "jp": "過去形", "form": f"{stem}{ta}", "use": "Plain past."},
            {"name": "Past Negative", "jp": "過去否定", "form": neg[:-1] + "かった", "use": "Plain 'did not…'."},
            {"name": "Te-form", "jp": "て形", "form": f"{stem}{te}", "use": "Connective form; +いる = ongoing/state."},
            {"name": "Potential", "jp": "可能形", "form": f"{stem}{e}る", "use": "'Can…'."},
            {"name": "Passive", "jp": "受身形", "form": f"{stem}{a}れる", "use": "'Be …ed'."},
            {"name": "Causative", "jp": "使役形", "form": f"{stem}{a}せる", "use": "'Make / let someone…'."},
            {"name": "Volitional", "jp": "意向形", "form": f"{stem}{o}う", "use": "'Let's… / I think I'll…'."},
            {"name": "Conditional (-ba)", "jp": "仮定形", "form": f"{stem}{e}ば", "use": "'If…'."},
            {"name": "Imperative", "jp": "命令形", "form": f"{stem}{e}", "use": "Direct command."},
        ]
    elif is_iadj and lemma.endswith("い"):
        stem = "よ" if lemma in {"いい", "良い"} else lemma[:-1]
        verb_class = "i-Adjective (い形容詞)"
        forms = [
            {"name": "Plain Present", "jp": "基本形", "form": lemma, "use": "Modifies nouns or ends plain sentences."},
            {"name": "Negative", "jp": "否定形", "form": f"{stem}くない", "use": "'Is not…'."},
            {"name": "Past", "jp": "過去形", "form": f"{stem}かった", "use": "'Was…'."},
            {"name": "Past Negative", "jp": "過去否定", "form": f"{stem}くなかった", "use": "'Was not…'."},
            {"name": "Te-form (And)", "jp": "て形", "form": f"{stem}くて", "use": "Chains adjectives or gives a reason."},
            {"name": "Adverbial (-ku)", "jp": "連用形", "form": f"{stem}く", "use": "Modifies verbs ('-ly')."},
            {"name": "Conditional (-kereba)", "jp": "仮定形", "form": f"{stem}ければ", "use": "'If it is…'."},
        ]
    else:
        return None

    for f in forms:
        base_f = f["form"].split(" ")[0]
        f["matched"] = bool(surface) and (surface == base_f or (len(base_f) > 1 and surface.startswith(base_f)))

    return {
        "lemma": lemma,
        "verbClass": verb_class,
        "tenses": [{
            "id": "ja:all",
            "title": "All Inflections",
            "nativeTitle": "活用表",
            "use": f"{verb_class} paradigm for {lemma}.",
            "matched": any(f["matched"] for f in forms),
            "rows": [{"pronoun": f"{f['name']} ({f['jp']})", "form": f["form"], "use": f["use"], "matched": f["matched"]} for f in forms],
        }],
    }


JP_PARTICLES = {
    "は": ("Topic Marker (は / wa)", "Marks the topic of the sentence ('as for…') and often contrasts it with other possibilities."),
    "が": ("Subject Marker (が / ga)", "Marks the grammatical subject, new information, or the object of desires/abilities (〜がほしい, 〜ができる)."),
    "を": ("Direct Object Marker (を / o)", "Marks the direct object of a transitive verb, or the space moved through (空を飛ぶ)."),
    "に": ("Target / Time / Location (に / ni)", "Marks destination, specific time, indirect object ('to/for'), existence location, or passive/causative agent."),
    "で": ("Location of Action / Means (で / de)", "Marks where an action takes place ('at/in'), the tool/means ('by/with'), or a cause."),
    "へ": ("Direction Marker (へ / e)", "Highlights direction toward a goal ('toward…')."),
    "と": ("Quotation / Partner / 'And' (と / to)", "Connects nouns exhaustively ('and'), marks accompaniment ('with'), quotes speech/thought (と思う), or 'when/whenever'."),
    "の": ("Possessive / Nominalizer (の / no)", "Links nouns ('A's B' / 'B of A'), or turns a verb clause into a noun."),
    "も": ("Inclusive Marker (も / mo)", "Means 'also / too / even', replacing は, が, or を."),
    "から": ("Starting Point / Because (から / kara)", "Marks 'from' in time/space, or 'because' after a clause."),
    "まで": ("Until / Up To (まで / made)", "Marks an endpoint in time, space, or degree ('until / as far as')."),
    "より": ("Comparison Marker (より / yori)", "'Than…' in comparisons, or formal 'from'."),
    "けれど": ("Contrast ('But / Although')", "Softly connects contrasting clauses."),
    "けど": ("Contrast ('But / Although')", "Conversational contrast connector."),
}

JP_PATTERNS = [
    (r"たびに", "〜たびに (JLPT N3)", "‘Every time / whenever…’ — shows that B always happens whenever A occurs."),
    (r"ながら", "〜ながら (JLPT N4)", "‘While doing…’ — two simultaneous actions performed by the same subject."),
    (r"ようだった|ようだ|ような", "〜ようだ (JLPT N4–N3)", "‘It seems / appears as if…’ — expresses resemblance or sensory impression."),
    (r"ずに", "〜ずに (JLPT N3)", "‘Without doing…’ — literary/formal equivalent of 〜ないで."),
    (r"ている|ていた|ていて|でいる|でいた", "〜ている (JLPT N5)", "Expresses an action in progress (‘is doing’) or a resulting ongoing state."),
    (r"ていく|っていく|でいく", "〜ていく (JLPT N4)", "Indicates a change or action continuing forward into the future or moving away."),
    (r"てくる|ってくる|でくる", "〜てくる (JLPT N4)", "Indicates a change developing up to now, or doing something and coming back."),
    (r"てしまう|てしまった|ちゃう|じゃう", "〜てしまう (JLPT N4)", "Action done completely, or unintentionally / with regret."),
    (r"なければならない|なければいけない", "〜なければならない (JLPT N4)", "‘Must / have to…’ — expresses obligation."),
    (r"ことができる|ことができた", "〜ことができる (JLPT N4)", "‘Can / be able to…’ — expresses ability or possibility."),
    (r"ようと思|おうと思", "Volitional + と思う (JLPT N4)", "‘I think I will… / I intend to…’ — expresses a personal intention or plan."),
]


def lookup_japanese(word: str, sentence: str = "") -> dict[str, Any]:
    clean = word.strip()
    lemma = clean
    reading = ""
    c_type = ""
    pos_label = ""
    deinflection: list[dict[str, str]] = []

    # 1. Check exact dictionary match FIRST so single kanji (図) AND compounds (図書, 図書館)
    #    resolve directly without fugashi splitting them into pieces!
    exact_entries = lookup_exact("ja", clean, limit=8)
    if exact_entries:
        exact_entries.sort(key=lambda e: (1 if e["headword"] == clean else 0, int(e.get("freq") or 0)), reverse=True)
    entries = list(exact_entries)

    if exact_entries:
        top = exact_entries[0]
        lemma = top["headword"] or clean
        reading = top["reading"] or ""
        pos_label = top["pos"] or ""
    else:
        tagger = _tagger()
        if tagger is not None:
            nodes = list(tagger(clean))
            if nodes:
                first = nodes[0]
                ff = first.feature
                lemma = (getattr(ff, "lemma", None) or first.surface).split("-", 1)[0]
                c_type = getattr(ff, "cType", "") or ""
                pos_label = _pos_label_ja(getattr(ff, "pos1", "") or "", getattr(ff, "pos2", "") or "")
                reading = "".join(kata_to_hira(getattr(n.feature, "kana", None) or "") or n.surface for n in nodes)
                if len(nodes) > 1:
                    deinflection.append({
                        "part": first.surface,
                        "base": lemma,
                        "label": f"Root ({pos_label})",
                        "explanation": f"Base dictionary form: {lemma}",
                    })
                    for aux in nodes[1:]:
                        af = aux.feature
                        alemma = (getattr(af, "lemma", None) or aux.surface).split("-", 1)[0]
                        title, desc = AUX_EXPLANATIONS.get(
                            alemma,
                            AUX_EXPLANATIONS.get(aux.surface, (_pos_label_ja(getattr(af, "pos1", "") or ""), f"Grammatical element ({alemma}).")),
                        )
                        deinflection.append({
                            "part": aux.surface,
                            "base": alemma,
                            "label": title,
                            "explanation": desc,
                        })
        if lemma != clean:
            entries = lookup_exact("ja", lemma, limit=6)

    # Reading from dictionary if tagger didn't produce one
    if not reading and entries:
        reading = entries[0]["reading"]

    pos_tags = []
    for e in entries[:3]:
        pos_tags.extend(e.get("extra", {}).get("pos_tags", []))
        if e["pos"]:
            pos_tags.append(e["pos"])

    conj_lemma = lemma
    # If dictionary entry has kanji form matching lemma/word, prefer it
    if entries and entries[0]["headword"] == lemma:
        conj_lemma = entries[0]["headword"]

    conjugation = build_japanese_conjugation(conj_lemma, pos_tags, c_type, surface=word)

    # Grammar hints
    hints: list[dict[str, str]] = []
    if deinflection:
        chain_str = " + ".join(f"{step['part']} ({step['label']})" for step in deinflection)
        hints.append({
            "title": "De-inflection Breakdown",
            "text": f"{word} → {chain_str}",
        })
    if word in JP_PARTICLES:
        p_title, p_desc = JP_PARTICLES[word]
        hints.append({"title": p_title, "text": p_desc})
    for pat, title, desc in JP_PATTERNS:
        if re.search(pat, word) or (sentence and re.search(pat, sentence) and (word in sentence)):
            if re.search(pat, word) or len(hints) < 3:
                hints.append({"title": title, "text": desc})

    return {
        "lang": "ja",
        "surface": word,
        "lemma": lemma,
        "reading": reading if reading != word else "",
        "pos": pos_label or (entries[0]["pos"] if entries else "word"),
        "entries": entries[:6],
        "deinflection": deinflection,
        "conjugation": conjugation,
        "grammarHints": hints[:4],
    }


def scan_japanese(text: str) -> dict[str, Any]:
    tokens = segment_japanese(text)
    lemmas: set[str] = set()
    forms: dict[str, str] = {}
    pos_map: dict[str, str] = {}
    for tok in tokens:
        if not tok.get("isWord"):
            continue
        surf = tok["text"]
        lem = tok.get("lemma") or surf
        lemmas.add(lem)
        forms[surf] = lem
        if tok.get("pos"):
            pos_map[surf] = tok["pos"]
    return {"lemmas": sorted(lemmas), "forms": forms, "pos": pos_map, "count": len(lemmas)}
