"""Human-like Neural Audiobook Narration powered by edge-tts (Microsoft Azure Neural Voices) with local MP3 disk cache."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from .db import get_app_root

ROOT = get_app_root()
AUDIO_CACHE_DIR = Path(os.environ.get("LINGUA_AUDIO_CACHE_DIR", str(ROOT / "data" / "audio_cache")))

VOICE_CATALOG: dict[str, list[dict[str, str]]] = {
    "es": [
        {"id": "es-MX-DaliaNeural", "label": "Dalia · Mexican Spanish (Warm Female)"},
        {"id": "es-ES-AlvaroNeural", "label": "Álvaro · Spain Spanish (Warm Male)"},
        {"id": "es-ES-ElviraNeural", "label": "Elvira · Spain Spanish (Expressive Female)"},
        {"id": "es-MX-JorgeNeural", "label": "Jorge · Mexican Spanish (Storyteller Male)"},
        {"id": "es-CL-CatalinaNeural", "label": "Catalina · Chilean Spanish (Female)"},
    ],
    "fr": [
        {"id": "fr-FR-DeniseNeural", "label": "Denise · France French (Warm Female)"},
        {"id": "fr-FR-HenriNeural", "label": "Henri · France French (Storyteller Male)"},
        {"id": "fr-FR-EloiseNeural", "label": "Éloïse · France French (Expressive Female)"},
        {"id": "fr-CA-SylvieNeural", "label": "Sylvie · Québec French (Female)"},
    ],
    "la": [
        {"id": "it-IT-DiegoNeural", "label": "Diego · Classical/Ecclesiastical Latin (Male)"},
        {"id": "it-IT-ElsaNeural", "label": "Elsa · Classical/Ecclesiastical Latin (Female)"},
    ],
    "zh": [
        {"id": "zh-CN-XiaoxiaoNeural", "label": "Xiaoxiao · Mandarin (Warm Audiobook Female)"},
        {"id": "zh-CN-YunxiNeural", "label": "Yunxi · Mandarin (Storyteller Male)"},
        {"id": "zh-CN-YunjianNeural", "label": "Yunjian · Mandarin (Deep Male)"},
        {"id": "zh-TW-HsiaoChenNeural", "label": "HsiaoChen · Taiwanese Mandarin (Female)"},
    ],
    "ja": [
        {"id": "ja-JP-NanamiNeural", "label": "Nanami · Japanese (Natural Female)"},
        {"id": "ja-JP-KeitaNeural", "label": "Keita · Japanese (Warm Male)"},
    ],
    "ar": [
        {"id": "ar-SA-ZariyahNeural", "label": "Zariyah · MSA / Saudi (Natural Female)"},
        {"id": "ar-SA-HamedNeural", "label": "Hamed · MSA / Saudi (Deep Male)"},
        {"id": "ar-EG-SalmaNeural", "label": "Salma · Egyptian Arabic (Warm Female)"},
    ],
}

VALID_VOICES = {v["id"] for voices in VOICE_CATALOG.values() for v in voices}


def default_voice(lang: str) -> str:
    return VOICE_CATALOG.get(lang, VOICE_CATALOG["es"])[0]["id"]


def rate_to_edge_str(rate: float) -> str:
    """Convert decimal speed (e.g. 0.85) into edge-tts percentage string (e.g. '-15%')."""
    clamped = max(0.55, min(1.5, float(rate or 0.85)))
    pct = round((clamped - 1.0) * 100)
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


async def synthesize_mp3(text: str, lang: str = "es", voice: str = "", rate: float = 0.85) -> bytes:
    """Return MP3 bytes for the given text, serving from local disk cache when available."""
    clean = " ".join(text.split()).strip()
    if not clean:
        raise ValueError("Empty text")

    chosen_voice = voice if voice in VALID_VOICES else default_voice(lang)
    rate_str = rate_to_edge_str(rate)

    cache_key = hashlib.sha256(f"{chosen_voice}|{rate_str}|{clean}".encode("utf-8")).hexdigest()
    AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = AUDIO_CACHE_DIR / f"{cache_key}.mp3"

    if cache_file.exists() and cache_file.stat().st_size > 256:
        return cache_file.read_bytes()

    import asyncio
    import socket
    import aiohttp
    import edge_tts

    audio_bytes = b""
    last_exc: Exception | None = None
    for attempt in range(2):
        connector = aiohttp.TCPConnector(family=socket.AF_INET)
        try:
            communicate = edge_tts.Communicate(clean, chosen_voice, rate=rate_str, connector=connector)
            chunks: list[bytes] = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            audio_bytes = b"".join(chunks)
            if audio_bytes:
                break
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.35)
        finally:
            await connector.close()

    if not audio_bytes:
        raise RuntimeError(f"Neural TTS failed: {last_exc or 'empty audio'}")

    try:
        cache_file.write_bytes(audio_bytes)
    except Exception:
        pass
    return audio_bytes


def list_voices() -> dict[str, Any]:
    return {"voices": VOICE_CATALOG}
