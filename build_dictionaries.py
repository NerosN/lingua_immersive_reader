"""Build the unified 6-language SQLite dictionary (es, fr, la, zh, ja, ar) for Lingua.

Data sources (all open-source / CC-licensed):
- Spanish (es): doozan/spanish_data (Wiktionary, CC BY-SA 4.0) + hermitdave FrequencyWords.
- French (fr): FreeDict `fra-eng.tei` + curated high-frequency irregular verbs & function words.
- Latin (la): Whitaker's Words `DICTLINE.GEN` + FreeDict `lat-eng.tei` + core paradigms.
- Chinese (zh): CC-CEDICT (MDBG, CC BY-SA 4.0) — Simplified/Traditional entries with Pinyin & tones.
- Japanese (ja): JMdict English (EDRDG, CC BY-SA 4.0) — Kanji/Kana entries with POS & priority.
- Arabic (ar): Buckwalter AraMorph `dictStems` + FreeDict `ara-eng.tei` — vocalized stems & glosses.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import sqlite3
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "lingua_dict.sqlite3"

SPANISH_DATA_URLS = [
    "https://raw.githubusercontent.com/doozan/spanish_data/master/es-en.data",
]

SPANISH_FREQ_URLS = [
    "https://raw.githubusercontent.com/doozan/spanish_data/master/frequency.csv",
]

CC_CEDICT_URLS = [
    "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz",
]

JMDICT_URLS = [
    "http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
    "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
]

BUCKWALTER_URLS = [
    "https://raw.githubusercontent.com/runehol/kindlearadict/master/dictstems.txt",
    "https://raw.githubusercontent.com/akhiar/aramorph/master/dictStems",
]

FREEDICT_AR_URLS = [
    "https://raw.githubusercontent.com/freedict/fd-dictionaries/master/ara-eng/ara-eng.tei",
]

FREEDICT_FR_URLS = [
    "https://raw.githubusercontent.com/freedict/fd-dictionaries/master/fra-eng/fra-eng.tei",
]

WHITAKER_LA_URLS = [
    "https://raw.githubusercontent.com/mk270/whitakers-words/master/DICTLINE.GEN",
]

FREEDICT_LA_URLS = [
    "https://raw.githubusercontent.com/freedict/fd-dictionaries/master/lat-eng/lat-eng.tei",
]

# --- Arabic normalization & Buckwalter decoding ---

AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")

BUCKWALTER_TO_ARABIC = {
    "'": "\u0621", "|": "\u0622", ">": "\u0623", "&": "\u0624", "<": "\u0625",
    "}": "\u0626", "A": "\u0627", "b": "\u0628", "p": "\u0629", "t": "\u062A",
    "v": "\u062B", "j": "\u062C", "H": "\u062D", "x": "\u062E", "d": "\u062F",
    "*": "\u0630", "r": "\u0631", "z": "\u0632", "s": "\u0633", "$": "\u0634",
    "S": "\u0635", "D": "\u0636", "T": "\u0637", "Z": "\u0638", "E": "\u0639",
    "g": "\u063A", "_": "\u0640", "f": "\u0641", "q": "\u0642", "k": "\u0643",
    "l": "\u0644", "m": "\u0645", "n": "\u0646", "h": "\u0647", "w": "\u0648",
    "Y": "\u0649", "y": "\u064A", "F": "\u064B", "N": "\u064C", "K": "\u064D",
    "a": "\u064E", "u": "\u064F", "i": "\u0650", "~": "\u0651", "o": "\u0652",
    "`": "\u0670", "{": "\u0671",
}


def decode_buckwalter(text: str) -> str:
    return "".join(BUCKWALTER_TO_ARABIC.get(ch, ch) for ch in text)


def normalize_ar(text: str) -> str:
    text = AR_DIACRITICS_RE.sub("", text)
    text = text.replace("\u0622", "\u0627").replace("\u0623", "\u0627").replace("\u0625", "\u0627").replace("\u0671", "\u0627")
    text = text.replace("\u0649", "\u064A").replace("\u0629", "\u0647")
    return re.sub(r"[^\u0621-\u064A]", "", text)


def normalize_es(text: str) -> str:
    return re.sub(r"[^\wáéíóúüñ]", "", text.casefold(), flags=re.UNICODE)


def normalize_fr(text: str) -> str:
    return re.sub(r"[^\wàâäæçéèêëîïôœùûüÿ]", "", text.casefold(), flags=re.UNICODE)


LATIN_MACRON_TRANS = str.maketrans("āēīōūȳĀĒĪŌŪȲ", "aeiouyAEIOUY")


def normalize_la(text: str) -> str:
    s = text.translate(LATIN_MACRON_TRANS).casefold()
    s = s.replace("j", "i").replace("v", "u")
    return re.sub(r"[^a-z]", "", s)


# --- Pinyin tone conversion ---

TONE_MARKS = {
    "a": "āáǎàa",
    "e": "ēéěèe",
    "i": "īíǐìi",
    "o": "ōóǒòo",
    "u": "ūúǔùu",
    "ü": "ǖǘǚǜü",
}


def numbered_syllable_to_marked(syl: str) -> tuple[str, int]:
    raw = syl.strip().replace("u:", "ü").replace("v", "ü")
    if not raw:
        return "", 5
    tone = 5
    if raw[-1] in "12345":
        tone = int(raw[-1])
        body = raw[:-1]
    else:
        body = raw
    lower = body.lower()
    if tone == 5 or not any(ch in TONE_MARKS for ch in lower):
        return body, tone

    # Standard pinyin tone placement rule: a/e > ou(o) > last vowel
    idx = -1
    if "a" in lower:
        idx = lower.index("a")
    elif "e" in lower:
        idx = lower.index("e")
    elif "ou" in lower:
        idx = lower.index("o")
    else:
        for i in range(len(lower) - 1, -1, -1):
            if lower[i] in TONE_MARKS:
                idx = i
                break
    if idx < 0:
        return body, tone
    orig_ch = body[idx]
    marked = TONE_MARKS[orig_ch.lower()][tone - 1]
    if orig_ch.isupper():
        marked = marked.upper()
    return body[:idx] + marked + body[idx + 1 :], tone


def convert_pinyin(numbered: str) -> tuple[str, list[int]]:
    marked_parts: list[str] = []
    tones: list[int] = []
    for part in numbered.split():
        m, t = numbered_syllable_to_marked(part)
        if m:
            marked_parts.append(m)
            tones.append(t)
    return " ".join(marked_parts), tones


# --- HTTP helper ---

def fetch_bytes(urls: list[str], label: str) -> bytes | None:
    headers = {"User-Agent": "LinguaReader/1.0 (+https://github.com/)"}
    for url in urls:
        try:
            print(f"  Downloading {label} from {url} ...", flush=True)
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = resp.read()
                print(f"  Downloaded {len(data):,} bytes for {label}.", flush=True)
                return data
        except Exception as exc:
            print(f"  Warning: failed {url}: {exc}", flush=True)
    return None


# --- Database initialization ---

def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lang TEXT NOT NULL,
            headword TEXT NOT NULL,
            reading TEXT NOT NULL DEFAULT '',
            normalized TEXT NOT NULL,
            pos TEXT NOT NULL DEFAULT '',
            meanings_json TEXT NOT NULL,
            extra_json TEXT NOT NULL DEFAULT '{}',
            freq INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS forms (
            lang TEXT NOT NULL,
            surface_norm TEXT NOT NULL,
            entry_id INTEGER NOT NULL,
            form_note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )


def create_indexes(conn: sqlite3.Connection) -> None:
    print("Creating SQLite indexes...", flush=True)
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_entries_lang_norm ON entries(lang, normalized);
        CREATE INDEX IF NOT EXISTS idx_entries_lang_head ON entries(lang, headword);
        CREATE INDEX IF NOT EXISTS idx_forms_lang_surface ON forms(lang, surface_norm);
        """
    )
    conn.commit()


def clear_lang(conn: sqlite3.Connection, lang: str) -> None:
    conn.execute("DELETE FROM forms WHERE lang = ?", (lang,))
    conn.execute("DELETE FROM entries WHERE lang = ?", (lang,))
    conn.commit()


# --- 1. Spanish importer (doozan/spanish_data Wiktionary + FrequencyWords) ---

def import_spanish(conn: sqlite3.Connection) -> int:
    print("Importing Spanish dictionary (doozan/spanish_data)...", flush=True)
    raw_entries = fetch_bytes(SPANISH_DATA_URLS, "Spanish es-en.data")
    if not raw_entries:
        print("  Warning: could not download Spanish es-en.data.", flush=True)
        return 0

    lemmas: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"meanings": [], "pos": []})
    block: list[str] = []

    def consume(lines: list[str]) -> None:
        if not lines:
            return
        headword = lines[0].strip().lower()
        if not headword:
            return
        current_pos = ""
        for line in lines[1:]:
            if line.startswith("pos: "):
                current_pos = line[5:].strip()
            elif line.startswith("  gloss: "):
                gloss = line[len("  gloss: "):].strip()
                if gloss and gloss not in lemmas[headword]["meanings"]:
                    lemmas[headword]["meanings"].append(gloss)
                if current_pos and current_pos not in lemmas[headword]["pos"]:
                    lemmas[headword]["pos"].append(current_pos)

    for line in raw_entries.decode("utf-8", errors="replace").splitlines():
        if line == "_____":
            consume(block)
            block = []
        else:
            block.append(line)
    consume(block)

    forms_map: dict[str, set[str]] = defaultdict(set)
    raw_freq = fetch_bytes(SPANISH_FREQ_URLS, "Spanish frequency.csv")
    if raw_freq:
        reader = csv.DictReader(io.StringIO(raw_freq.decode("utf-8", errors="replace")))
        for row in reader:
            lemma = (row.get("spanish") or "").strip().lower()
            if lemma not in lemmas:
                continue
            forms_map[lemma].add(lemma)
            for item in (row.get("usage") or "").split("|"):
                if ":" in item:
                    surface = item.split(":", 1)[1].strip().lower()
                    if surface:
                        forms_map[surface].add(lemma)
    for lemma in lemmas:
        forms_map[lemma].add(lemma)

    clear_lang(conn, "es")
    cur = conn.cursor()
    id_map: dict[str, int] = {}
    count = 0
    for lemma, entry in lemmas.items():
        if not entry["meanings"]:
            continue
        pos_str = " / ".join(entry["pos"][:3])
        norm_head = normalize_es(lemma)
        freq = 10 if len(entry["meanings"]) >= 3 else 5
        cur.execute(
            "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("es", lemma, "", norm_head, pos_str, json.dumps(entry["meanings"][:8], ensure_ascii=False), "{}", freq),
        )
        id_map[lemma] = cur.lastrowid
        count += 1

    form_rows: list[tuple[str, str, int, str]] = []
    for surface, candidates in forms_map.items():
        s_norm = normalize_es(surface)
        if not s_norm:
            continue
        for lemma in sorted(candidates)[:4]:
            eid = id_map.get(lemma)
            if eid is not None:
                form_rows.append(("es", s_norm, eid, ""))
    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  Spanish: imported {count:,} entries and {len(form_rows):,} surface forms.", flush=True)
    return count


# --- 2. Chinese importer (CC-CEDICT) ---

CEDICT_LINE_RE = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]+)\]\s+/(.+)/\s*$")


def import_chinese(conn: sqlite3.Connection) -> int:
    print("Importing Chinese dictionary (CC-CEDICT)...", flush=True)
    raw_gz = fetch_bytes(CC_CEDICT_URLS, "CC-CEDICT")
    if not raw_gz:
        print("  Warning: could not download CC-CEDICT.", flush=True)
        return 0
    text = gzip.decompress(raw_gz).decode("utf-8", errors="replace")

    clear_lang(conn, "zh")
    cur = conn.cursor()
    count = 0
    form_rows: list[tuple[str, str, int, str]] = []

    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = CEDICT_LINE_RE.match(line)
        if not m:
            continue
        trad, simp, py_num, gloss_str = m.groups()
        meanings = [g.strip() for g in gloss_str.split("/") if g.strip()]
        if not meanings:
            continue
        py_marked, tones = convert_pinyin(py_num)
        # Heuristic frequency: prefer lowercase pinyin (not proper nouns) and non-variant entries
        is_proper = py_num[0].isupper() if py_num else False
        is_variant = meanings[0].startswith(("variant of ", "old variant of ", "surname "))
        freq = 100 - (40 if is_proper else 0) - (35 if is_variant else 0) - min(len(simp) * 5, 25)
        extra = json.dumps({"traditional": trad, "pinyin_num": py_num, "tones": tones}, ensure_ascii=False)
        cur.execute(
            "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("zh", simp, py_marked, simp, "", json.dumps(meanings[:8], ensure_ascii=False), extra, freq),
        )
        eid = cur.lastrowid
        form_rows.append(("zh", simp, eid, ""))
        if trad != simp:
            form_rows.append(("zh", trad, eid, "traditional"))
        count += 1

    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  Chinese: imported {count:,} entries and {len(form_rows):,} forms.", flush=True)
    return count


# --- 3. Japanese importer (JMdict_e.gz) ---

JMDICT_PRI_SCORE = {
    "ichi1": 100, "news1": 95, "spec1": 90, "gai1": 85,
    "ichi2": 70, "news2": 65, "spec2": 60, "gai2": 55,
}


def jmdict_priority(pris: list[str]) -> int:
    best = 10
    for p in pris:
        if p in JMDICT_PRI_SCORE:
            best = max(best, JMDICT_PRI_SCORE[p])
        elif p.startswith("nf"):
            try:
                rank = int(p[2:])
                best = max(best, max(20, 98 - rank))
            except ValueError:
                pass
    return best


def clean_jmdict_pos(raw_pos: str) -> str:
    # JMdict entity expansions become full strings like "Ichidan verb", "Godan verb with 'u' ending"
    return raw_pos.strip()


def import_japanese(conn: sqlite3.Connection) -> int:
    print("Importing Japanese dictionary (JMdict)...", flush=True)
    raw_gz = fetch_bytes(JMDICT_URLS, "JMdict_e.gz")
    if not raw_gz:
        print("  Warning: could not download JMdict_e.gz.", flush=True)
        return 0
    xml_bytes = gzip.decompress(raw_gz)

    clear_lang(conn, "ja")
    cur = conn.cursor()
    count = 0
    form_rows: list[tuple[str, str, int, str]] = []

    context = ET.iterparse(io.BytesIO(xml_bytes), events=("end",))
    for _, elem in context:
        if elem.tag != "entry":
            continue
        kebs = [e.text for e in elem.findall("./k_ele/keb") if e.text]
        rebs = [e.text for e in elem.findall("./r_ele/reb") if e.text]
        pris = [e.text for e in elem.findall("./k_ele/ke_pri") if e.text] + [
            e.text for e in elem.findall("./r_ele/re_pri") if e.text
        ]
        pos_list: list[str] = []
        meanings: list[str] = []
        for sense in elem.findall("./sense"):
            for p in sense.findall("./pos"):
                if p.text:
                    cp = clean_jmdict_pos(p.text)
                    if cp and cp not in pos_list:
                        pos_list.append(cp)
            sense_glosses = [g.text.strip() for g in sense.findall("./gloss") if g.text and g.text.strip()]
            if sense_glosses:
                meanings.append(", ".join(sense_glosses[:3]))
        if not meanings or (not kebs and not rebs):
            elem.clear()
            continue

        headword = kebs[0] if kebs else rebs[0]
        reading = rebs[0] if rebs else ""
        freq = jmdict_priority(pris)
        extra = json.dumps(
            {"kanji": kebs[:4], "readings": rebs[:4], "pos_tags": pos_list[:4], "common": freq >= 55},
            ensure_ascii=False,
        )
        pos_str = " / ".join(pos_list[:2])
        cur.execute(
            "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("ja", headword, reading, headword, pos_str, json.dumps(meanings[:8], ensure_ascii=False), extra, freq),
        )
        eid = cur.lastrowid
        seen_forms: set[str] = set()
        for k in kebs:
            if k not in seen_forms:
                form_rows.append(("ja", k, eid, "kanji"))
                seen_forms.add(k)
        for r in rebs:
            if r not in seen_forms:
                form_rows.append(("ja", r, eid, "kana"))
                seen_forms.add(r)
        count += 1
        elem.clear()

    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  Japanese: imported {count:,} entries and {len(form_rows):,} forms.", flush=True)
    return count


# --- 4. Arabic importer (Buckwalter dictStems + FreeDict ara-eng.tei) ---

BW_POS_MAP = {
    "PV": "verb (past stem)",
    "PV_Pass": "verb (passive past)",
    "IV": "verb (present stem)",
    "IV_Pass": "verb (passive present)",
    "CV": "verb (imperative)",
    "N": "noun",
    "Nprop": "proper noun",
    "Ndu": "noun (dual)",
    "Nap": "noun",
    "Nall": "noun",
    "ADJ": "adjective",
    "ADV": "adverb",
    "PREP": "preposition",
    "CONJ": "conjunction",
    "PRON": "pronoun",
    "DEM": "demonstrative",
    "REL": "relative pronoun",
    "PART": "particle",
    "INTERJ": "interjection",
    "NUM": "number",
}


def map_bw_pos(cat: str) -> str:
    for prefix, label in sorted(BW_POS_MAP.items(), key=lambda kv: -len(kv[0])):
        if cat.startswith(prefix):
            return label
    if cat.startswith("PV"):
        return "verb"
    if cat.startswith("IV"):
        return "verb"
    if cat.startswith("N"):
        return "noun"
    return cat.lower()


def import_arabic(conn: sqlite3.Connection) -> int:
    print("Importing Arabic dictionary (Buckwalter dictStems + FreeDict ara-eng)...", flush=True)
    clear_lang(conn, "ar")
    cur = conn.cursor()
    count = 0
    form_rows: list[tuple[str, str, int, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    # Source A: Buckwalter dictStems (rich vocalized stems + POS + English glosses!)
    bw_bytes = fetch_bytes(BUCKWALTER_URLS, "Buckwalter Arabic dictStems")
    if bw_bytes:
        text = bw_bytes.decode("utf-8", errors="replace")
        current_lemma_ar = ""
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(";; "):
                lemma_bw = line[3:].strip().split("_", 1)[0]
                current_lemma_ar = decode_buckwalter(lemma_bw)
                continue
            if line.startswith(";"):
                continue
            parts = raw_line.split("\t")
            if len(parts) < 4:
                continue
            unvoc_bw, voc_bw, cat, gloss_raw = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
            if not unvoc_bw or not gloss_raw:
                continue
            # Clean Buckwalter glosses: often "write; record <pos>..."
            gloss_clean = re.sub(r"<pos>.*?</pos>", "", gloss_raw).strip()
            gloss_clean = re.sub(r"\s+", " ", gloss_clean)
            meanings = [g.strip() for g in re.split(r"[;]", gloss_clean) if g.strip() and not g.strip().startswith("+")]
            if not meanings:
                continue
            voc_ar = decode_buckwalter(voc_bw)
            unvoc_ar = decode_buckwalter(unvoc_bw)
            norm_form = normalize_ar(unvoc_ar or voc_ar)
            if not norm_form:
                continue
            pos = map_bw_pos(cat)
            dedup_key = (norm_form, meanings[0].lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            # Prioritize common non-proper entries and verbs/nouns
            is_prop = "proper" in pos
            freq = 40 if is_prop else (85 if "verb" in pos or pos in ("preposition", "conjunction", "pronoun", "particle") else 70)
            extra = json.dumps(
                {"vocalized": voc_ar, "lemma": current_lemma_ar or voc_ar, "bw_cat": cat},
                ensure_ascii=False,
            )
            cur.execute(
                "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("ar", voc_ar, "", norm_form, pos, json.dumps(meanings[:8], ensure_ascii=False), extra, freq),
            )
            eid = cur.lastrowid
            form_rows.append(("ar", norm_form, eid, cat))
            if current_lemma_ar:
                lemma_norm = normalize_ar(current_lemma_ar)
                if lemma_norm and lemma_norm != norm_form:
                    form_rows.append(("ar", lemma_norm, eid, "lemma"))
            count += 1

    # Source B: FreeDict ara-eng.tei (broad modern vocabulary coverage)
    fd_bytes = fetch_bytes(FREEDICT_AR_URLS, "FreeDict ara-eng.tei")
    if fd_bytes:
        try:
            root = ET.fromstring(fd_bytes)
            for entry in root.iter():
                if not entry.tag.endswith("entry"):
                    continue
                orths = [e.text.strip() for e in entry.iter() if e.tag.endswith("orth") and e.text and e.text.strip()]
                quotes = [e.text.strip() for e in entry.iter() if e.tag.endswith("quote") and e.text and e.text.strip()]
                if not orths or not quotes:
                    continue
                headword = orths[0]
                norm_form = normalize_ar(headword)
                if not norm_form:
                    continue
                dedup_key = (norm_form, quotes[0].lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                extra = json.dumps({"vocalized": headword, "source": "freedict"}, ensure_ascii=False)
                cur.execute(
                    "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ar", headword, "", norm_form, "", json.dumps(quotes[:8], ensure_ascii=False), extra, 55),
                )
                eid = cur.lastrowid
                for orth in orths:
                    onorm = normalize_ar(orth)
                    if onorm:
                        form_rows.append(("ar", onorm, eid, ""))
                count += 1
        except Exception as exc:
            print(f"  Warning: could not parse FreeDict ara-eng.tei: {exc}", flush=True)

    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  Arabic: imported {count:,} entries and {len(form_rows):,} forms.", flush=True)
    return count


# --- 5. French importer (FreeDict fra-eng.tei + common French inflections) ---

FR_CORE_ENTRIES = [
    ("être", "verb", ["to be"], 100, ["suis", "es", "est", "sommes", "êtes", "sont", "étais", "était", "étions", "étiez", "étaient", "fus", "fut", "serai", "sera", "seront", "sois", "soit", "soient", "serais", "serait", "été", "étant"]),
    ("avoir", "verb", ["to have", "there is (il y a)"], 100, ["ai", "as", "a", "avons", "avez", "ont", "avais", "avait", "avions", "aviez", "avaient", "eus", "eut", "aurai", "aura", "auront", "aie", "ait", "aient", "aurais", "aurait", "eu", "ayant"]),
    ("aller", "verb", ["to go"], 98, ["vais", "vas", "va", "allons", "allez", "vont", "allais", "allait", "allions", "allaient", "irai", "ira", "iront", "aille", "aillent", "allé", "allée", "allés"]),
    ("faire", "verb", ["to do", "to make"], 98, ["fais", "fait", "faisons", "faites", "font", "faisais", "faisait", "faisaient", "fis", "fit", "ferai", "fera", "fasse", "fassent", "faisant"]),
    ("pouvoir", "verb", ["to be able to", "can"], 97, ["peux", "puis", "peut", "pouvons", "pouvez", "peuvent", "pouvais", "pouvait", "pu", "pourrai", "pourra", "pourrait", "puisse", "puissent"]),
    ("vouloir", "verb", ["to want", "to wish"], 96, ["veux", "veut", "voulons", "voulez", "veulent", "voulais", "voulait", "voulu", "voudrais", "voudrait", "veuille"]),
    ("savoir", "verb", ["to know (a fact / how to)"], 96, ["sais", "sait", "savons", "savez", "savent", "savais", "savait", "su", "saurai", "saura", "sache", "sachant"]),
    ("devoir", "verb", ["must", "to have to", "to owe"], 95, ["dois", "doit", "devons", "devez", "doivent", "devais", "devait", "dû", "due", "devrais", "devrait"]),
    ("venir", "verb", ["to come"], 95, ["viens", "vient", "venons", "venez", "viennent", "venais", "venait", "vins", "vint", "venu", "venue", "viendrai", "viendra"]),
    ("voir", "verb", ["to see"], 95, ["vois", "voit", "voyons", "voyez", "voient", "voyais", "voyait", "vis", "vit", "vu", "vue", "verrai", "verra"]),
    ("dire", "verb", ["to say", "to tell"], 95, ["dis", "dit", "disons", "dites", "disent", "disais", "disait", "dirai", "dira", "disant"]),
    ("prendre", "verb", ["to take"], 95, ["prends", "prend", "prenons", "prenez", "prennent", "prenais", "prenait", "pris", "prise", "prendrai"]),
    ("lire", "verb", ["to read"], 94, ["lis", "lit", "lisons", "lisez", "lisent", "lisais", "lisait", "lu", "lue", "lisez", "lisant"]),
    ("écrire", "verb", ["to write"], 94, ["écris", "écrit", "écrivons", "écrivez", "écrivent", "écrivais", "écrivait", "écrite", "écrivant"]),
    ("le", "article", ["the (masc. sg.)", "him / it (direct object)"], 100, ["la", "les", "l"]),
    ("un", "article", ["a / an (masc.)", "one"], 100, ["une", "des"]),
    ("de", "preposition", ["of", "from", "about", "some"], 100, ["du", "des", "d"]),
    ("à", "preposition", ["to", "at", "in"], 100, ["au", "aux"]),
    ("ne", "adverb", ["not (with pas / plus / jamais / rien)"], 100, ["n"]),
    ("ce", "determiner", ["this / that", "it (c'est)"], 99, ["cet", "cette", "ces", "c"]),
    ("se", "pronoun", ["oneself / himself / herself / themselves"], 99, ["s"]),
    ("je", "pronoun", ["I"], 100, ["j", "me", "moi"]),
    ("que", "conjunction", ["that", "which / whom", "than"], 100, ["qu"]),
    ("il", "pronoun", ["he", "it"], 100, ["elle", "ils", "elles"]),
]


def import_french(conn: sqlite3.Connection) -> int:
    print("Importing French dictionary (FreeDict fra-eng + core inflections)...", flush=True)
    clear_lang(conn, "fr")
    cur = conn.cursor()
    count = 0
    form_rows: list[tuple[str, str, int, str]] = []
    seen_heads: set[str] = set()

    # 1. Seed essential French verbs & function words with full irregular surface forms
    for head, pos, meanings, freq, inflections in FR_CORE_ENTRIES:
        hn = normalize_fr(head)
        cur.execute(
            "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("fr", head, "", hn, pos, json.dumps(meanings, ensure_ascii=False), "{}", freq),
        )
        eid = cur.lastrowid
        seen_heads.add(hn)
        form_rows.append(("fr", hn, eid, "headword"))
        for inf in inflections:
            inorm = normalize_fr(inf)
            if inorm:
                form_rows.append(("fr", inorm, eid, "inflected"))
        count += 1

    # 2. Import FreeDict fra-eng.tei
    fd_bytes = fetch_bytes(FREEDICT_FR_URLS, "FreeDict fra-eng.tei")
    if fd_bytes:
        try:
            root = ET.fromstring(fd_bytes)
            for entry in root.iter():
                if not entry.tag.endswith("entry"):
                    continue
                orths = [e.text.strip() for e in entry.iter() if e.tag.endswith("orth") and e.text and e.text.strip()]
                quotes = [e.text.strip() for e in entry.iter() if e.tag.endswith("quote") and e.text and e.text.strip()]
                pos_els = [e.text.strip() for e in entry.iter() if e.tag.endswith("pos") and e.text and e.text.strip()]
                if not orths or not quotes:
                    continue
                headword = orths[0]
                hn = normalize_fr(headword)
                if not hn:
                    continue
                pos = pos_els[0].lower() if pos_els else ""
                if pos == "v":
                    pos = "verb"
                elif pos == "n":
                    pos = "noun"
                elif pos == "adj":
                    pos = "adjective"
                elif pos == "adv":
                    pos = "adverb"
                freq = 78 if len(quotes) >= 3 else 62
                if hn in seen_heads:
                    freq = 50
                seen_heads.add(hn)
                cur.execute(
                    "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("fr", headword, "", hn, pos, json.dumps(quotes[:8], ensure_ascii=False), "{}", freq),
                )
                eid = cur.lastrowid
                for orth in orths:
                    onorm = normalize_fr(orth)
                    if onorm:
                        form_rows.append(("fr", onorm, eid, ""))
                # Index regular -er verb / plural / feminine simple forms for fast lookup
                if pos == "verb" and headword.endswith("er") and len(headword) > 3:
                    stem = hn[:-2]
                    for end in ("e", "es", "ons", "ez", "ent", "ais", "ait", "ions", "iez", "aient", "é", "ée", "és", "ées", "ant", "erai", "era", "eront"):
                        form_rows.append(("fr", stem + end, eid, "verb-form"))
                elif pos in ("noun", "adjective") and len(hn) > 2:
                    if not hn.endswith(("s", "x", "z")):
                        form_rows.append(("fr", hn + "s", eid, "plural"))
                    if pos == "adjective" and not hn.endswith("e"):
                        form_rows.append(("fr", hn + "e", eid, "fem"))
                        form_rows.append(("fr", hn + "es", eid, "fem-pl"))
                count += 1
        except Exception as exc:
            print(f"  Warning: could not parse FreeDict fra-eng.tei: {exc}", flush=True)

    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  French: imported {count:,} entries and {len(form_rows):,} forms.", flush=True)
    return count


# --- 6. Latin importer (Whitaker's Words DICTLINE.GEN + FreeDict lat-eng.tei) ---

WHITAKER_FREQ = {"A": 98, "B": 88, "C": 76, "D": 64, "E": 50, "F": 38, "I": 30, "M": 28, "N": 22, "X": 45}
WHITAKER_POS_MAP = {
    "N": "noun", "V": "verb", "ADJ": "adjective", "ADV": "adverb",
    "PREP": "preposition", "CONJ": "conjunction", "PRON": "pronoun",
    "NUM": "number", "INTERJ": "interjection", "PACK": "pronoun",
}


def _whitaker_headword(stems: list[str], pos: str, decl: int, var: int) -> tuple[str, str]:
    """Reconstruct readable Latin dictionary headword & principal parts from Whitaker's stems."""
    s1 = stems[0] if len(stems) > 0 and stems[0] != "zzz" else ""
    s2 = stems[1] if len(stems) > 1 and stems[1] != "zzz" else ""
    s3 = stems[2] if len(stems) > 2 and stems[2] != "zzz" else ""
    s4 = stems[3] if len(stems) > 3 and stems[3] != "zzz" else ""
    if pos == "V":
        real_conj = 4 if (decl == 3 and var == 4) else decl
        inf_end = {1: "are", 2: "ere", 3: "ere", 4: "ire"}.get(real_conj, "ere")
        if s1 in {"sum", "possum", "volo", "nolo", "malo", "eo", "fero", "fio"}:
            p1 = s1
        elif real_conj == 2:
            p1 = f"{s1}eo" if s1 and not s1.endswith("o") else s1
        elif real_conj == 4:
            p1 = f"{s1}io" if s1 and not s1.endswith("o") else s1
        else:
            p1 = f"{s1}o" if s1 and not s1.endswith("o") else s1
        p2 = f"{s2}{inf_end}" if s2 else ""
        p3 = f"{s3}i" if s3 else ""
        p4 = f"{s4}us" if s4 else ""
        parts = [p for p in (p1, p2, p3, p4) if p]
        return (p1 or p2 or s1), ", ".join(parts)
    if pos == "N":
        if decl == 1:
            return f"{s1}a", f"{s1}a, {s2 or s1}ae"
        if decl == 2:
            nom = s1 if var in (3, 4) else (f"{s1}um" if var == 2 else f"{s1}us")
            return nom, f"{nom}, {s2 or s1}i"
        if decl == 3:
            return s1, f"{s1}, {s2}is" if s2 else s1
        if decl == 4:
            nom = f"{s1}u" if var == 2 else f"{s1}us"
            return nom, f"{nom}, {s2 or s1}us"
        if decl == 5:
            return f"{s1}es", f"{s1}es, {s2 or s1}ei"
    if pos == "ADJ":
        if decl == 1:
            return f"{s1}us", f"{s1}us, -a, -um"
        if decl == 3:
            return s1, f"{s1}, {s2}is" if s2 else s1
    return s1, s1


LA_CORE_ENTRIES = [
    ("sum", "sum, esse, fuī, futūrus", "verb", ["to be", "to exist"], 100, {"posCode": "V", "decl": 5, "var": 1, "stems": ["sum", "es", "fu", "futur"]}, ["sum", "es", "est", "sumus", "estis", "sunt", "esse", "eram", "eras", "erat", "eramus", "eratis", "erant", "ero", "eris", "erit", "erimus", "eritis", "erunt", "fui", "fuisti", "fuit", "fuimus", "fuistis", "fuerunt", "sim", "sis", "sit", "simus", "sitis", "sint", "essem", "esses", "esset", "essent"]),
    ("amo", "amō, amāre, amāvī, amātus", "verb", ["to love", "to like", "to be fond of"], 99, {"posCode": "V", "decl": 1, "var": 1, "stems": ["am", "am", "amav", "amat"]}, ["amo", "amare", "amavi", "amatus", "am"]),
    ("video", "videō, vidēre, vīdī, vīsus", "verb", ["to see", "to look at", "to understand"], 99, {"posCode": "V", "decl": 2, "var": 1, "stems": ["vid", "vid", "vid", "vis"]}, ["video", "videre", "vidi", "visus", "vid"]),
    ("duco", "dūcō, dūcere, dūxī, ductus", "verb", ["to lead", "to guide", "to consider"], 99, {"posCode": "V", "decl": 3, "var": 1, "stems": ["duc", "duc", "dux", "duct"]}, ["duco", "ducere", "duxi", "ductus", "duc"]),
    ("audio", "audiō, audīre, audīvī, audītus", "verb", ["to hear", "to listen to", "to heed"], 99, {"posCode": "V", "decl": 4, "var": 1, "stems": ["aud", "aud", "audiv", "audit"]}, ["audio", "audire", "audivi", "auditus", "aud"]),
    ("in", "", "preposition", ["in, on, at (+ abl.)", "into, onto, against (+ acc.)"], 100, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["in"]}, ["in"]),
    ("et", "", "conjunction", ["and", "also, even", "both… and… (et… et…)"], 100, {"posCode": "CONJ", "decl": 0, "var": 0, "stems": ["et"]}, ["et"]),
    ("ad", "", "preposition", ["to, toward, near (+ acc.)", "for the purpose of"], 100, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["ad"]}, ["ad"]),
    ("cum", "", "preposition / conjunction", ["with (+ abl.)", "when, since, although (+ subj.)"], 100, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["cum"]}, ["cum"]),
    ("ut", "", "conjunction", ["in order that, so that (+ subj.)", "as, when (+ ind.)"], 100, {"posCode": "CONJ", "decl": 0, "var": 0, "stems": ["ut"]}, ["ut"]),
    ("non", "", "adverb", ["not"], 100, {"posCode": "ADV", "decl": 0, "var": 0, "stems": ["non"]}, ["non"]),
    ("sed", "", "conjunction", ["but", "however", "yet"], 99, {"posCode": "CONJ", "decl": 0, "var": 0, "stems": ["sed"]}, ["sed"]),
    ("ab", "", "preposition", ["from, away from (+ abl.)", "by (agent)"], 99, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["ab"]}, ["ab", "a"]),
    ("ex", "", "preposition", ["out of, from (+ abl.)"], 99, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["ex"]}, ["ex", "e"]),
    ("inter", "", "preposition", ["between, among (+ acc.)"], 98, {"posCode": "PREP", "decl": 0, "var": 0, "stems": ["inter"]}, ["inter"]),
    ("se", "suī, sibi, sē, sē", "pronoun", ["himself, herself, itself, themselves (reflexive)"], 99, {"posCode": "PRON", "decl": 0, "var": 0, "stems": ["se"]}, ["se", "sibi", "sui"]),
    ("qui", "quī, quae, quod", "pronoun", ["who, which, that (relative pronoun)"], 100, {"posCode": "PRON", "decl": 0, "var": 0, "stems": ["qu"]}, ["qui", "quae", "quod", "cuius", "cui", "quem", "quam", "quo", "qua", "quorum", "quarum", "quibus", "quos", "quas"]),
    ("hic", "hic, haec, hoc", "pronoun", ["this, these", "he, she, it"], 99, {"posCode": "PRON", "decl": 0, "var": 0, "stems": ["h"]}, ["hic", "haec", "hoc", "huius", "huic", "hunc", "hanc", "hac", "hi", "hae", "horum", "harum", "his", "hos", "has"]),
    ("omnis", "omnis, omne", "adjective", ["all, every, whole"], 99, {"posCode": "ADJ", "decl": 3, "var": 2, "stems": ["omn", "omn"]}, ["omnis", "omne", "omnes", "omnia", "omnium", "omnibus", "omnem", "omni"]),
    ("rex", "rēx, rēgis", "noun (m.)", ["king", "ruler"], 98, {"posCode": "N", "decl": 3, "var": 1, "gender": "M", "stems": ["rex", "reg"]}, ["rex", "regis", "regi", "regem", "rege", "reges", "regum", "regibus", "reg"]),
    ("corpus", "corpus, corporis", "noun (n.)", ["body", "corpse", "substance"], 98, {"posCode": "N", "decl": 3, "var": 2, "gender": "N", "stems": ["corpus", "corpor"]}, ["corpus", "corporis", "corpori", "corpore", "corpora", "corporum", "corporibus", "corpor"]),
    ("manus", "manus, manūs", "noun (f.)", ["hand", "band of soldiers, troop"], 98, {"posCode": "N", "decl": 4, "var": 1, "gender": "F", "stems": ["man", "man"]}, ["manus", "manui", "manum", "manu", "manuum", "manibus"]),
]


def import_latin(conn: sqlite3.Connection) -> int:
    print("Importing Latin dictionary (Whitaker's Words DICTLINE.GEN + FreeDict lat-eng)...", flush=True)
    clear_lang(conn, "la")
    cur = conn.cursor()
    count = 0
    form_rows: list[tuple[str, str, int, str]] = []
    seen_entries: set[tuple[str, str]] = set()

    # 0. Seed core Classical Latin function words, irregulars & paradigm models at highest frequency
    for hw, principal, pos, meanings, freq, extra_dict, forms_list in LA_CORE_ENTRIES:
        hn = normalize_la(hw)
        extra_full = dict(extra_dict)
        extra_full["principalParts"] = principal or hw
        cur.execute(
            "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("la", hw, principal, hn, pos, json.dumps(meanings, ensure_ascii=False), json.dumps(extra_full, ensure_ascii=False), freq),
        )
        eid = cur.lastrowid
        seen_entries.add((hn, meanings[0][:40].lower()))
        seen_f: set[str] = set()
        for f in [hw, *forms_list]:
            fn = normalize_la(f)
            if fn and fn not in seen_f:
                form_rows.append(("la", fn, eid, "core"))
                seen_f.add(fn)
        count += 1

    # Source A: Whitaker's Words DICTLINE.GEN (~39,000 fixed-column Classical & Medieval Latin stems!)
    wh_bytes = fetch_bytes(WHITAKER_LA_URLS, "Whitaker's Words DICTLINE.GEN")
    if wh_bytes:
        text = wh_bytes.decode("latin-1", errors="replace")
        for line in text.splitlines():
            if len(line) < 112:
                continue
            stems_raw = [line[0:19].strip(), line[19:38].strip(), line[38:57].strip(), line[57:76].strip()]
            stems = [s for s in stems_raw if s and s != "zzz"]
            if not stems:
                continue
            meta_chunk = line[76:110].strip().split()
            gloss_raw = line[110:].strip()
            if not meta_chunk or not gloss_raw:
                continue
            pos_code = meta_chunk[0]
            pos = WHITAKER_POS_MAP.get(pos_code, pos_code.lower())
            decl = int(meta_chunk[1]) if len(meta_chunk) > 1 and meta_chunk[1].isdigit() else 0
            var = int(meta_chunk[2]) if len(meta_chunk) > 2 and meta_chunk[2].isdigit() else 0
            gender = next((tok for tok in meta_chunk[2:5] if tok in {"M", "F", "N", "C"}), "")
            freq_code = next((tok for tok in reversed(meta_chunk) if len(tok) == 1 and tok in WHITAKER_FREQ), "X")
            freq = WHITAKER_FREQ.get(freq_code, 45)

            meanings = [m.strip() for m in re.split(r"[;]", gloss_raw) if m.strip()]
            if not meanings:
                continue

            headword, principal = _whitaker_headword(stems_raw, pos_code, decl, var)
            headword = headword.strip() or stems[0]
            hn = normalize_la(headword)
            if not hn:
                continue

            dedup = (hn, meanings[0][:40].lower())
            if dedup in seen_entries:
                continue
            seen_entries.add(dedup)

            extra = json.dumps({
                "principalParts": principal,
                "stems": [s for s in stems_raw if s != "zzz"],
                "posCode": pos_code,
                "decl": decl,
                "var": var,
                "gender": gender,
                "freqCode": freq_code,
            }, ensure_ascii=False)
            pos_display = f"{pos} ({gender.lower()}.)" if gender and pos == "noun" else pos
            cur.execute(
                "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("la", headword, principal if principal != headword else "", hn, pos_display, json.dumps(meanings[:8], ensure_ascii=False), extra, freq),
            )
            eid = cur.lastrowid
            seen_f: set[str] = set()
            for candidate in [headword, *stems]:
                cn = normalize_la(candidate)
                if cn and cn not in seen_f:
                    form_rows.append(("la", cn, eid, "stem"))
                    seen_f.add(cn)
            # Also index primary infinitive for verbs so lookup by infinitive (amare, videre) is instant
            if pos_code == "V" and stems_raw[1] and stems_raw[1] != "zzz":
                real_conj = 4 if (decl == 3 and var == 4) else decl
                inf_end = {1: "are", 2: "ere", 3: "ere", 4: "ire"}.get(real_conj, "ere")
                inf_n = normalize_la(stems_raw[1] + inf_end)
                if inf_n and inf_n not in seen_f:
                    form_rows.append(("la", inf_n, eid, "infinitive"))
                    seen_f.add(inf_n)
            count += 1

    # Source B: FreeDict lat-eng.tei supplemental entries
    fd_bytes = fetch_bytes(FREEDICT_LA_URLS, "FreeDict lat-eng.tei")
    if fd_bytes:
        try:
            root = ET.fromstring(fd_bytes)
            for entry in root.iter():
                if not entry.tag.endswith("entry"):
                    continue
                orths = [e.text.strip() for e in entry.iter() if e.tag.endswith("orth") and e.text and e.text.strip()]
                quotes = [e.text.strip() for e in entry.iter() if e.tag.endswith("quote") and e.text and e.text.strip()]
                if not orths or not quotes:
                    continue
                hw = orths[0]
                hn = normalize_la(hw)
                if not hn or (hn, quotes[0][:40].lower()) in seen_entries:
                    continue
                seen_entries.add((hn, quotes[0][:40].lower()))
                cur.execute(
                    "INSERT INTO entries (lang, headword, reading, normalized, pos, meanings_json, extra_json, freq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("la", hw, "", hn, "", json.dumps(quotes[:6], ensure_ascii=False), "{}", 42),
                )
                eid = cur.lastrowid
                for orth in orths:
                    onorm = normalize_la(orth)
                    if onorm:
                        form_rows.append(("la", onorm, eid, ""))
                count += 1
        except Exception as exc:
            print(f"  Warning: could not parse FreeDict lat-eng.tei: {exc}", flush=True)

    cur.executemany("INSERT INTO forms (lang, surface_norm, entry_id, form_note) VALUES (?, ?, ?, ?)", form_rows)
    conn.commit()
    print(f"  Latin: imported {count:,} entries and {len(form_rows):,} forms.", flush=True)
    return count


def main() -> None:
    requested = set(sys.argv[1:]) if len(sys.argv) > 1 else {"es", "fr", "la", "zh", "ja", "ar"}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    totals: dict[str, int] = {}
    if "es" in requested:
        totals["es"] = import_spanish(conn)
    if "fr" in requested:
        totals["fr"] = import_french(conn)
    if "la" in requested:
        totals["la"] = import_latin(conn)
    if "zh" in requested:
        totals["zh"] = import_chinese(conn)
    if "ja" in requested:
        totals["ja"] = import_japanese(conn)
    if "ar" in requested:
        totals["ar"] = import_arabic(conn)

    create_indexes(conn)
    for lang, n in totals.items():
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (f"count_{lang}", str(n)))
    conn.commit()
    conn.close()
    print(f"\nDictionary database ready at {DB_PATH} ({DB_PATH.stat().st_size / (1024*1024):.1f} MB)")
    for lang, n in totals.items():
        print(f"  {lang}: {n:,} entries")


if __name__ == "__main__":
    main()
