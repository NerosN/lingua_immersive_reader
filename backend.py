"""Lingua API — 6-language dictionaries, morphology, conjugations, translation, neural TTS & library."""
from __future__ import annotations

import logging
import os
import subprocess
import threading
from collections import defaultdict, deque
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from lingua_engine.arabic import build_arabic_conjugation, lookup_arabic, scan_arabic, segment_arabic
from lingua_engine.chinese import lookup_chinese, scan_chinese, segment_chinese
from lingua_engine.db import dictionary_stats, get_app_root, lookup_exact
from lingua_engine.families import compute_frequency_badge, detect_idioms, extract_family_keys, lookup_word_family
from lingua_engine.french import build_french_conjugation, lookup_french, scan_french, segment_french
from lingua_engine.japanese import lookup_japanese, scan_japanese, segment_japanese
from lingua_engine.latin import lookup_latin, scan_latin, segment_latin
from lingua_engine.library import (
    add_bookmark,
    delete_book,
    delete_bookmark,
    get_book,
    get_book_raw,
    get_encounters,
    get_immersion_stats,
    get_known_words,
    get_pdf_page_png,
    get_pdf_page_text,
    get_pdf_toc,
    list_bookmarks,
    list_books,
    mark_words_known_batch,
    record_encounter,
    restore_starter_stories,
    save_text_book,
    save_uploaded_book,
    scan_full_book,
    set_known_word,
    update_book_progress,
)
from lingua_engine.samples import SAMPLES
from lingua_engine.spanish import build_conjugation_matrix as build_spanish_conjugation
from lingua_engine.spanish import lookup_spanish, scan_spanish, segment_spanish
from lingua_engine.translate import ai_grammar_coach, resolve_ai_config, translate_sentence_free
from lingua_engine.tts import list_voices, synthesize_mp3

LangCode = Literal["es", "fr", "la", "zh", "ja", "ar"]

app = FastAPI(title="Lingua Polyglot Reader API", version="1.0.0")
logger = logging.getLogger(__name__)
PROJECT_DIR = get_app_root()


def _warmup_engines() -> None:
    """Pre-load NLP models and SQLite page cache in the background so first word clicks are instant."""
    try:
        from lingua_engine.japanese import _tagger
        _tagger()
    except Exception:
        pass
    try:
        from lingua_engine.spanish import _verbecc_conjugator
        _verbecc_conjugator()
    except Exception:
        pass
    try:
        from lingua_engine.french import _verbecc_fr
        _verbecc_fr()
    except Exception:
        pass


@app.on_event("startup")
def _on_startup() -> None:
    threading.Thread(target=_warmup_engines, name="lingua-warmup", daemon=True).start()

LOCAL_ORIGINS = [
    "http://127.0.0.1:8765",
    "http://localhost:8765",
    "http://127.0.0.1:8766",
    "http://localhost:8766",
]
CONFIGURED_ORIGINS = [o.strip() for o in os.environ.get("LINGUA_ALLOWED_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[*LOCAL_ORIGINS, *CONFIGURED_ORIGINS],
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-AI-Provider", "X-AI-Key", "X-AI-Model"],
)

RATE_LIMITS = {
    "/api/explain": (20, 60),
    "/api/translate": (60, 60),
    "/api/lookup": (240, 60),
    "/api/segment": (120, 60),
    "/api/scan": (180, 60),
}
request_times: dict[tuple[str, str], deque[float]] = defaultdict(deque)


@app.middleware("http")
async def limit_api_requests(request: Request, call_next):
    limit = RATE_LIMITS.get(request.url.path)
    if limit:
        maximum, window_seconds = limit
        client = request.client.host if request.client else "unknown"
        bucket = request_times[(request.url.path, client)]
        now = monotonic()
        while bucket and now - bucket[0] >= window_seconds:
            bucket.popleft()
        if len(bucket) >= maximum:
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Please wait a moment."})
        bucket.append(now)
    return await call_next(request)


# --- Request schemas ---

class SegmentRequest(BaseModel):
    lang: LangCode = "es"
    text: str = Field(min_length=1, max_length=60000)


class LookupRequest(BaseModel):
    lang: LangCode = "es"
    word: str = Field(min_length=1, max_length=120)
    sentence: str = Field(default="", max_length=4000)


class ConjugateRequest(BaseModel):
    lang: LangCode = "es"
    word: str = Field(min_length=1, max_length=120)
    surface: str = Field(default="", max_length=120)


class TranslateRequest(BaseModel):
    lang: LangCode = "es"
    text: str = Field(min_length=1, max_length=4000)
    target: str = Field(default="en", max_length=12)


class TranslateBatchRequest(BaseModel):
    lang: LangCode = "es"
    sentences: list[str] = Field(min_length=1, max_length=40)
    target: str = Field(default="en", max_length=12)


class ExplainRequest(BaseModel):
    lang: LangCode = "es"
    word: str = Field(min_length=1, max_length=120)
    sentence: str = Field(min_length=1, max_length=4000)


class ScanRequest(BaseModel):
    lang: LangCode = "es"
    text: str = Field(min_length=1, max_length=60000)


class TextBookRequest(BaseModel):
    lang: LangCode = "es"
    title: str = Field(default="", max_length=200)
    author: str = Field(default="", max_length=120)
    text: str = Field(min_length=1, max_length=250000)


class ProgressRequest(BaseModel):
    currentPage: int | None = None
    totalPages: int | None = None
    lastCfi: str | None = None
    progressPct: float | None = None


class BookmarkRequest(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    pageNum: int = Field(default=1, ge=1)
    cfi: str = Field(default="", max_length=500)
    excerpt: str = Field(default="", max_length=400)
    note: str = Field(default="", max_length=500)


class EncounterRequest(BaseModel):
    lang: LangCode = "es"
    lemma: str = Field(min_length=1, max_length=120)


class KnownWordRequest(BaseModel):
    lang: LangCode = "es"
    lemma: str = Field(min_length=1, max_length=120)
    known: bool = True


class KnownBatchRequest(BaseModel):
    lang: LangCode = "es"
    lemmas: list[str] = Field(min_length=1, max_length=4000)
    wordsRead: int = Field(default=0, ge=0, le=50000)


class TtsRequest(BaseModel):
    lang: LangCode = "es"
    text: str = Field(min_length=1, max_length=2000)
    voice: str = Field(default="", max_length=80)
    rate: float = Field(default=0.85, ge=0.55, le=1.5)


# --- Endpoints ---

@app.get("/api/health")
def health() -> dict[str, Any]:
    provider, _, model = resolve_ai_config()
    return {
        "status": "ok",
        "version": "1.2.0",
        "languages": ["es", "fr", "la", "zh", "ar", "ja"],
        "dictionaries": dictionary_stats(),
        "aiConfigured": bool(provider),
        "aiProvider": provider or "",
        "aiModel": model or "",
    }


@app.post("/api/update")
def pull_latest_updates() -> dict[str, Any]:
    """Pull latest updates from Git remote (when configured) for live-updating Lingua.exe."""
    git_dir = PROJECT_DIR / ".git"
    if not git_dir.exists():
        return {"updated": False, "message": "This folder is not a Git repository."}
    try:
        remotes = subprocess.run(
            ["git", "remote"], cwd=str(PROJECT_DIR), capture_output=True, text=True, timeout=10
        )
        if not remotes.stdout.strip():
            return {
                "updated": False,
                "message": "No Git remote configured yet. Local edits in this folder are already live immediately — just press F5 or reopen Lingua.exe!",
            }
        res = subprocess.run(
            ["git", "pull", "--ff-only"], cwd=str(PROJECT_DIR), capture_output=True, text=True, timeout=45
        )
        output = (res.stdout + "\n" + res.stderr).strip()
        if res.returncode != 0:
            return {"updated": False, "message": f"Git pull returned an error: {output[:300]}"}
        already = "already up to date" in output.lower()
        return {
            "updated": not already,
            "message": "Already up to date!" if already else f"Updated successfully! Restart Lingua.exe to apply backend changes.\n{output[:300]}",
        }
    except Exception as exc:
        return {"updated": False, "message": f"Update check failed: {exc}"}


@app.get("/api/samples")
def get_samples(lang: LangCode | None = None) -> dict[str, Any]:
    items = [s for s in SAMPLES if not lang or s["lang"] == lang]
    return {"samples": items}


@app.post("/api/segment")
def segment_text(req: SegmentRequest) -> dict[str, Any]:
    if req.lang == "zh":
        tokens = segment_chinese(req.text)
    elif req.lang == "ja":
        tokens = segment_japanese(req.text)
    elif req.lang == "ar":
        tokens = segment_arabic(req.text)
    elif req.lang == "fr":
        tokens = segment_french(req.text)
    elif req.lang == "la":
        tokens = segment_latin(req.text)
    else:
        tokens = segment_spanish(req.text)
    return {"lang": req.lang, "tokens": tokens}


@app.post("/api/lookup")
def lookup_word(req: LookupRequest) -> dict[str, Any]:
    if req.lang == "zh":
        result = lookup_chinese(req.word, req.sentence)
    elif req.lang == "ja":
        result = lookup_japanese(req.word, req.sentence)
    elif req.lang == "ar":
        result = lookup_arabic(req.word, req.sentence)
    elif req.lang == "fr":
        result = lookup_french(req.word, req.sentence)
    elif req.lang == "la":
        result = lookup_latin(req.word, req.sentence)
    else:
        result = lookup_spanish(req.word, req.sentence)

    # Enrich with Frequency Stars, Idiom Detection & Root/Kanji Family Keys
    word_clean = req.word.strip()
    phrase_idioms = detect_idioms(req.lang, word_clean, word_clean) if (" " in word_clean or len(word_clean) >= 2) else []
    sent_idioms = detect_idioms(req.lang, req.sentence, word_clean)
    merged_idioms = list(phrase_idioms)
    seen_expr = {x["expression"] for x in merged_idioms}
    for it in sent_idioms:
        if it["expression"] not in seen_expr:
            merged_idioms.append(it)
            seen_expr.add(it["expression"])

    # If user highlighted a multi-word phrase or idiom, check exact phrase match and promote matched idioms
    entries = list(result.get("entries") or [])
    if " " in word_clean and not entries:
        phrase_hits = lookup_exact(req.lang, word_clean.casefold(), limit=4)
        if phrase_hits:
            entries = phrase_hits
            result["lemma"] = phrase_hits[0]["headword"]
        else:
            result["lemma"] = word_clean
    if phrase_idioms:
        top_id = phrase_idioms[0]
        if not entries or entries[0].get("headword", "").casefold() != top_id["expression"].casefold():
            entries.insert(0, {
                "id": -1,
                "lang": req.lang,
                "headword": top_id["expression"],
                "reading": "",
                "normalized": top_id["expression"].casefold(),
                "pos": "expression / idiom",
                "meanings": [top_id["meaning"]],
                "extra": {},
                "freq": 90,
            })
            if not result.get("entries"):
                result["lemma"] = top_id["expression"]
                result["pos"] = "expression"

    result["entries"] = entries[:6]
    result["frequency"] = compute_frequency_badge(result["entries"], req.lang, result.get("lemma", req.word))
    result["idioms"] = merged_idioms[:3]
    fam_seed = f"{req.word}{result.get('lemma', '')}" if req.lang in ("zh", "ja") else result.get("lemma", req.word)
    result["familyKeys"] = [] if (" " in word_clean and req.lang in ("es", "fr", "la")) else extract_family_keys(req.lang, fam_seed, result.get("conjugation"))
    return result


@app.get("/api/family")
def api_word_family(lang: LangCode = "es", key: str = "") -> dict[str, Any]:
    fam = lookup_word_family(lang, key, limit=18)
    enc = get_encounters(lang).get("encounters", {})
    known = set(get_known_words(lang))
    for item in fam["items"]:
        hw = item["headword"]
        item["known"] = hw in known
        item["seen"] = hw in enc or hw in known
    return fam


@app.post("/api/conjugate")
def conjugate_word(req: ConjugateRequest) -> dict[str, Any]:
    if req.lang == "es":
        matrix = build_spanish_conjugation(req.word, req.surface)
        return {"lang": "es", "conjugation": matrix}
    if req.lang == "fr":
        matrix = build_french_conjugation(req.word, req.surface)
        return {"lang": "fr", "conjugation": matrix}
    if req.lang == "la":
        info = lookup_latin(req.word)
        return {"lang": "la", "conjugation": info.get("conjugation"), "reading": info.get("reading", ""), "entries": info.get("entries", [])[:2]}
    if req.lang == "ja":
        info = lookup_japanese(req.word)
        return {"lang": "ja", "conjugation": info.get("conjugation"), "reading": info.get("reading", ""), "entries": info.get("entries", [])[:2]}
    if req.lang == "ar":
        matrix = build_arabic_conjugation(req.word, req.surface)
        return {"lang": "ar", "conjugation": matrix}
    info = lookup_chinese(req.word)
    return {"lang": "zh", "conjugation": info.get("conjugation"), "reading": info.get("reading", ""), "entries": info.get("entries", [])[:2]}


@app.post("/api/translate")
async def translate_text(req: TranslateRequest) -> dict[str, Any]:
    return await translate_sentence_free(req.text, req.lang, req.target)


@app.post("/api/translate-batch")
async def translate_batch(req: TranslateBatchRequest) -> dict[str, Any]:
    import asyncio
    results = await asyncio.gather(
        *(translate_sentence_free(s[:1200], req.lang, req.target) for s in req.sentences)
    )
    return {"lang": req.lang, "translations": [r.get("translation", "") for r in results]}


@app.post("/api/explain")
async def explain_grammar(
    req: ExplainRequest,
    x_ai_provider: str | None = Header(default=None),
    x_ai_key: str | None = Header(default=None),
    x_ai_model: str | None = Header(default=None),
) -> dict[str, Any]:
    # 1. Always gather instant local linguistic & conjugation analysis
    if req.lang == "zh":
        local = lookup_chinese(req.word, req.sentence)
    elif req.lang == "ja":
        local = lookup_japanese(req.word, req.sentence)
    elif req.lang == "ar":
        local = lookup_arabic(req.word, req.sentence)
    elif req.lang == "fr":
        local = lookup_french(req.word, req.sentence)
    elif req.lang == "la":
        local = lookup_latin(req.word, req.sentence)
    else:
        local = lookup_spanish(req.word, req.sentence)

    local_notes = local.get("grammarHints", [])

    # 2. Enhance with optional OpenAI or Gemini coach (if configured)
    ai = await ai_grammar_coach(
        lang=req.lang,
        word=req.word,
        sentence=req.sentence,
        local_notes=local_notes,
        provider_override=x_ai_provider,
        api_key_override=x_ai_key,
        model_override=x_ai_model,
    )

    explanations = list(local_notes)
    if ai.get("available"):
        if ai.get("contextual_meaning"):
            explanations.append({"title": "In this sentence (AI Coach)", "text": ai["contextual_meaning"]})
        if ai.get("conjugation_or_grammar"):
            explanations.append({"title": "Grammar & Form Breakdown (AI Coach)", "text": ai["conjugation_or_grammar"]})
        if ai.get("reusable_rule"):
            explanations.append({"title": "Reusable Grammar Rule", "text": ai["reusable_rule"]})

    return {
        "status": "ok",
        "lang": req.lang,
        "word": req.word,
        "lemma": local.get("lemma", req.word),
        "reading": local.get("reading", ""),
        "explanations": explanations,
        "conjugation": local.get("conjugation"),
        "naturalTranslation": ai.get("natural_translation", ""),
        "source": ai.get("source", "local"),
        "cacheHit": ai.get("cacheHit", False),
        "aiNotice": ai.get("notice", ""),
    }


@app.post("/api/scan")
def scan_vocabulary(req: ScanRequest) -> dict[str, Any]:
    if req.lang == "zh":
        return scan_chinese(req.text)
    if req.lang == "ja":
        return scan_japanese(req.text)
    if req.lang == "ar":
        return scan_arabic(req.text)
    if req.lang == "fr":
        return scan_french(req.text)
    if req.lang == "la":
        return scan_latin(req.text)
    return scan_spanish(req.text)


# --- Persistent Bookshelf Library, PDF/EPUB Storage, Reading Progress & Bookmarks ---

@app.get("/api/library")
def api_list_library(lang: str | None = None) -> dict[str, Any]:
    return list_books(lang)


@app.post("/api/library/upload")
async def api_upload_book(
    file: UploadFile = File(...),
    lang: LangCode = Form("es"),
    title: str = Form(""),
    author: str = Form(""),
) -> dict[str, Any]:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > 120 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 120 MB limit.")
    try:
        book = save_uploaded_book(content, file.filename or "book.epub", lang, title, author)
        return {"book": book}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Book upload failed")
        raise HTTPException(status_code=500, detail=f"Could not process book: {exc}") from exc


@app.post("/api/library/text")
def api_save_text_book(req: TextBookRequest) -> dict[str, Any]:
    book = save_text_book(req.title, req.text, req.lang, req.author)
    return {"book": book}


@app.get("/api/library/{book_id}")
def api_get_book(book_id: str) -> dict[str, Any]:
    book = get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return {"book": book}


@app.get("/api/library/{book_id}/file")
def api_get_book_file(book_id: str):
    raw = get_book_raw(book_id)
    if not raw or not raw.get("file_path") or not Path(raw["file_path"]).exists():
        raise HTTPException(status_code=404, detail="Book file not found")
    media = "application/pdf" if raw["format"] == "pdf" else "application/epub+zip"
    return FileResponse(raw["file_path"], media_type=media, filename=raw.get("filename") or f"{book_id}.{raw['format']}")


@app.get("/api/library/{book_id}/cover")
def api_get_book_cover(book_id: str):
    raw = get_book_raw(book_id)
    if not raw or not raw.get("cover_path") or not Path(raw["cover_path"]).exists():
        raise HTTPException(status_code=404, detail="Cover not found")
    p = Path(raw["cover_path"])
    media = "image/png" if p.suffix.lower() == ".png" else ("image/webp" if p.suffix.lower() == ".webp" else "image/jpeg")
    return FileResponse(p, media_type=media)


@app.get("/api/library/{book_id}/toc")
def api_get_pdf_toc(book_id: str) -> dict[str, Any]:
    return {"toc": get_pdf_toc(book_id)}


@app.get("/api/library/{book_id}/page/{page_num}")
def api_get_book_page(book_id: str, page_num: int) -> dict[str, Any]:
    try:
        return get_pdf_page_text(book_id, page_num)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/library/{book_id}/page/{page_num}/image")
def api_get_pdf_page_image(book_id: str, page_num: int):
    try:
        png = get_pdf_page_png(book_id, page_num)
        return Response(content=png, media_type="image/png")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/library/{book_id}/progress")
def api_update_progress(book_id: str, req: ProgressRequest) -> dict[str, Any]:
    book = update_book_progress(book_id, req.currentPage, req.totalPages, req.lastCfi, req.progressPct)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return {"book": book}


@app.delete("/api/library/{book_id}")
def api_delete_book(book_id: str) -> dict[str, Any]:
    if not delete_book(book_id):
        raise HTTPException(status_code=404, detail="Book not found")
    return {"deleted": True}


@app.post("/api/library/restore-samples")
def api_restore_samples() -> dict[str, Any]:
    return {"books": restore_starter_stories()}


@app.post("/api/library/{book_id}/scan")
def api_scan_full_book(book_id: str, force: bool = False) -> dict[str, Any]:
    try:
        return scan_full_book(book_id, force=force)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Full-book scan failed")
        raise HTTPException(status_code=500, detail=f"Could not scan book: {exc}") from exc


@app.get("/api/encounters/{lang}")
def api_get_encounters(lang: LangCode) -> dict[str, Any]:
    return get_encounters(lang)


@app.post("/api/encounters")
def api_record_encounter(req: EncounterRequest) -> dict[str, Any]:
    return record_encounter(req.lang, req.lemma)


@app.get("/api/known/{lang}")
def api_get_known(lang: LangCode) -> dict[str, Any]:
    return {"lang": lang, "lemmas": get_known_words(lang)}


@app.post("/api/known/set")
def api_set_known(req: KnownWordRequest) -> dict[str, Any]:
    return set_known_word(req.lang, req.lemma, req.known)


@app.post("/api/known/batch")
def api_mark_known_batch(req: KnownBatchRequest) -> dict[str, Any]:
    return mark_words_known_batch(req.lang, req.lemmas, req.wordsRead)


@app.get("/api/stats/immersion")
def api_immersion_stats() -> dict[str, Any]:
    return get_immersion_stats()


@app.get("/api/tts/voices")
def api_tts_voices() -> dict[str, Any]:
    return list_voices()


@app.post("/api/tts")
async def api_tts_speak(req: TtsRequest):
    try:
        mp3 = await synthesize_mp3(req.text, req.lang, req.voice, req.rate)
        return Response(content=mp3, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})
    except Exception as exc:
        logger.warning("Neural TTS failed: %s", exc)
        raise HTTPException(status_code=503, detail=f"Neural TTS unavailable: {exc}") from exc


@app.get("/api/library/{book_id}/bookmarks")
def api_list_bookmarks(book_id: str) -> dict[str, Any]:
    return {"bookmarks": list_bookmarks(book_id)}


@app.post("/api/library/{book_id}/bookmarks")
def api_add_bookmark(book_id: str, req: BookmarkRequest) -> dict[str, Any]:
    if not get_book(book_id):
        raise HTTPException(status_code=404, detail="Book not found")
    bm = add_bookmark(book_id, req.label, req.pageNum, req.cfi, req.excerpt, req.note)
    return {"bookmark": bm}


@app.delete("/api/library/{book_id}/bookmarks/{bookmark_id}")
def api_delete_bookmark(book_id: str, bookmark_id: str) -> dict[str, Any]:
    if not delete_bookmark(book_id, bookmark_id):
        raise HTTPException(status_code=404, detail="Bookmark not found")
    return {"deleted": True}


# --- Static frontend serving (single-origin mode) ---

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#42634c"/><text x="16" y="23" text-anchor="middle" font-family="Georgia,serif" font-size="20" fill="#fff">L</text></svg>'
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/", include_in_schema=False)
def reader_index():
    return FileResponse(PROJECT_DIR / "index.html", media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/js/{filename}", include_in_schema=False)
def reader_js(filename: str):
    allowed = {"app.js", "api.js", "state.js", "library.js", "reader.js", "popover.js", "grammar.js", "srs.js", "dashboard.js"}
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Not found")
    path = PROJECT_DIR / "js" / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type="application/javascript", headers={"Cache-Control": "no-store"})


@app.get("/{asset_name}", include_in_schema=False)
def reader_asset(asset_name: str):
    public_assets = {"styles.css"}
    if asset_name not in public_assets:
        raise HTTPException(status_code=404, detail="Not found")
    path = PROJECT_DIR / asset_name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, headers={"Cache-Control": "no-store"})
