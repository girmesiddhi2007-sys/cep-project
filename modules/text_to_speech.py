"""
modules/text_to_speech.py
----------------------------------------------------------------------
Generates a playable audio file for one explanation's text.

Live path: gTTS (Google Text-to-Speech), which supports English,
Marathi and Hindi voices and needs an internet connection.
A strict timeout (3 s per call) prevents this from blocking the
entire API response — the frontend already uses the browser's own
speechSynthesis API as a complete, always-available fallback.

Fallback path: if gTTS isn't installed, the network call fails, or
the timeout fires, returns success=False with audio_file=None.
The frontend handles this gracefully and uses browser TTS instead,
so the "Listen" button always works even fully offline.
"""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from config.settings import OUTPUT_DIR

_LANG_MAP = {"en": "en", "mr": "mr", "hi": "hi"}

# Maximum seconds we'll wait for a gTTS network call before giving up
# and falling back to browser speechSynthesis.
_GTTS_TIMEOUT_S = 10

_MR_UNIT_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bcells/cumm\b", re.IGNORECASE), "पेशी प्रति क्युबिक मिलिमीटर"),
    (re.compile(r"\bmillion/cumm\b", re.IGNORECASE), "दशलक्ष पेशी प्रति क्युबिक मिलिमीटर"),
    (re.compile(r"(?<!\w)/cumm\b", re.IGNORECASE), "प्रति क्युबिक मिलिमीटर"),
    (re.compile(r"\bmg/dL\b"), "मिलीग्रॅम प्रति डेसिलिटर"),
    (re.compile(r"\bg/dL\b"), "ग्रॅम प्रति डेसिलिटर"),
    (re.compile(r"\b(?:mcg|µg|ug)/dL\b"), "मायक्रोग्रॅम प्रति डेसिलिटर"),
    (re.compile(r"\bng/mL\b"), "नॅनोग्रॅम प्रति मिलिलिटर"),
    (re.compile(r"\bpg/mL\b"), "पिकोग्रॅम प्रति मिलिलिटर"),
    (re.compile(r"\bmEq/L\b"), "मिलीइक्विव्हॅलंट प्रति लिटर"),
    (re.compile(r"\bmmol/L\b"), "मिलीमोल प्रति लिटर"),
    (re.compile(r"\bmIU/L\b"), "मिली युनिट्स प्रति लिटर"),
    (re.compile(r"\b(?:µIU|uIU)/mL\b"), "मायक्रो युनिट्स प्रति मिलिलिटर"),
    (re.compile(r"\b(?:IU|U)/mL\b"), "युनिट्स प्रति मिलिलिटर"),
    (re.compile(r"\bmIU/mL\b"), "मिली युनिट्स प्रति मिलिलिटर"),
    (re.compile(r"\bIU/L\b"), "आंतरराष्ट्रीय युनिट्स प्रति लिटर"),
    (re.compile(r"\bU/L\b"), "युनिट्स प्रति लिटर"),
    (re.compile(r"\bg/L\b"), "ग्रॅम प्रति लिटर"),
    (re.compile(r"\bmg/L\b"), "मिलीग्रॅम प्रति लिटर"),
    (re.compile(r"\bpmol/L\b"), "पिकोमोल प्रति लिटर"),
    (re.compile(r"\b(?:µmol|umol)/L\b"), "मायक्रोमोल प्रति लिटर"),
    (re.compile(r"\bng/dL\b"), "नॅनोग्रॅम प्रति डेसिलिटर"),
    (re.compile(r"\b(?:cells|K)/[µu]L\b"), "पेशी प्रति मायक्रोलिटर"),
    (re.compile(r"\bfL\b"), "फेम्टोलिटर"),
    (re.compile(r"(\d)\s*%"), r"\1 टक्के"),
]

_MR_ACRONYMS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bhs-CRP\b"), "एचएस सीआरपी"),
    (re.compile(r"\bNT-proBNP\b"), "एनटी प्रो बीएनपी"),
    (re.compile(r"\bBeta-hCG\b"), "बीटा एचसीजी"),
    (re.compile(r"\bCOVID-19\b"), "कोविड एकोणीस"),
    (re.compile(r"\bAnti-TPO\b"), "अँटी टीपीओ"),
    (re.compile(r"\bAnti-CCP\b"), "अँटी सीसीपी"),
    (re.compile(r"\bAnti-dsDNA\b"), "अँटी डीएस डीएनए"),
    (re.compile(r"\bD-Dimer\b"), "डी डायमर"),
    (re.compile(r"\bHbA1c\b"), "एचबीए वन सी"),
    (re.compile(r"\beGFR\b"), "ईजीएफआर"),
    (re.compile(r"\bWBC\b"), "डब्ल्यूबीसी"),
    (re.compile(r"\bRBC\b"), "आरबीसी"),
    (re.compile(r"\bCBC\b"), "सीबीसी"),
    (re.compile(r"\bPCV\b"), "पीसीव्ही"),
    (re.compile(r"\bMCV\b"), "एमसीव्ही"),
    (re.compile(r"\bMCHC\b"), "एमसीएचसी"),
    (re.compile(r"\bMCH\b"), "एमसीएच"),
    (re.compile(r"\bRDW\b"), "आरडीडब्ल्यू"),
    (re.compile(r"\bMPV\b"), "एमपीव्ही"),
    (re.compile(r"\bESR\b"), "ईएसआर"),
    (re.compile(r"\bRBS\b"), "आरबीएस"),
    (re.compile(r"\bHDL\b"), "एचडीएल"),
    (re.compile(r"\bLDL\b"), "एलडीएल"),
    (re.compile(r"\bVLDL\b"), "व्हीएलडीएल"),
    (re.compile(r"\bALT\b"), "एएलटी"),
    (re.compile(r"\bSGPT\b"), "एसजीपीटी"),
    (re.compile(r"\bAST\b"), "एएसटी"),
    (re.compile(r"\bSGOT\b"), "एसजीओटी"),
    (re.compile(r"\bGGT\b"), "जीजीटी"),
    (re.compile(r"\bBUN\b"), "बीयूएन"),
    (re.compile(r"\bTSH\b"), "टीएसएच"),
    (re.compile(r"\bCRP\b"), "सीआरपी"),
    (re.compile(r"\bCPK-MB\b"), "सीपीके एमबी"),
    (re.compile(r"\bCPK\b"), "सीपीके"),
    (re.compile(r"\bLDH\b"), "एलडीएच"),
    (re.compile(r"\bBNP\b"), "बीएनपी"),
    (re.compile(r"\bINR\b"), "आयएनआर"),
    (re.compile(r"\bAPTT\b"), "एपीटीटी"),
    (re.compile(r"\bDNA\b"), "डीएनए"),
    (re.compile(r"\bTIBC\b"), "टीआयबीसी"),
    (re.compile(r"\bPSA\b"), "पीएसए"),
    (re.compile(r"\bHIV\b"), "एचआयव्ही"),
    (re.compile(r"\bHBsAg\b"), "एचबीएसएजी"),
    (re.compile(r"\bHBsAb\b"), "एचबीएसएबी"),
    (re.compile(r"\bHCV\b"), "एचसीव्ही"),
    (re.compile(r"\bANA\b"), "एएनए"),
    (re.compile(r"\bANCA\b"), "एएनसीए"),
    (re.compile(r"\bIgG\b"), "आयजीजी"),
    (re.compile(r"\bIgA\b"), "आयजीए"),
    (re.compile(r"\bIgM\b"), "आयजीएम"),
    (re.compile(r"\bIgE\b"), "आयजीई"),
    (re.compile(r"\bG6PD\b"), "जी६पीडी"),
    (re.compile(r"\bpH\b"), "पीएच"),
    (re.compile(r"\bB12\b"), "बी बारा"),
    (re.compile(r"\bB9\b"), "बी नऊ"),
    (re.compile(r"\bT3\b"), "टी तीन"),
    (re.compile(r"\bT4\b"), "टी चार"),
    (re.compile(r"\bLH\b"), "एलएच"),
    (re.compile(r"\bFSH\b"), "एफएसएच"),
    (re.compile(r"\bPTH\b"), "पीटीएच"),
    (re.compile(r"\bAMH\b"), "एएमएच"),
    (re.compile(r"\bACTH\b"), "एसीटीएच"),
    (re.compile(r"\bDHEA-S\b"), "डीएचईए एस"),
    (re.compile(r"\bDHEA\b"), "डीएचईए"),
    (re.compile(r"\bIGF-1\b"), "आयजीएफ एक"),
    (re.compile(r"\bNon-HDL\b"), "नॉन एचडीएल"),
    (re.compile(r"\bVDRL\b"), "व्हीडीआरएल"),
    (re.compile(r"\bRPR\b"), "आरपीआर"),
    (re.compile(r"\bS100\b"), "एस शंभर"),
    (re.compile(r"\bNS1\b"), "एनएस एक"),
    (re.compile(r"व्हिटॅमिन\s+A\b"), "व्हिटॅमिन ए"),
    (re.compile(r"व्हिटॅमिन\s+C\b"), "व्हिटॅमिन सी"),
    (re.compile(r"व्हिटॅमिन\s+D\b"), "व्हिटॅमिन डी"),
    (re.compile(r"व्हिटॅमिन\s+E\b"), "व्हिटॅमिन ई"),
    (re.compile(r"व्हिटॅमिन\s+K\b"), "व्हिटॅमिन के"),
]


def prepare_tts_text(text: str, lang: str) -> str:
    """Normalizes punctuation, numeric ranges, units, and acronyms for natural TTS."""
    if lang != "mr":
        return text

    spoken = text
    # Convert numeric reference ranges like "12-15" or "12 - 15" into "12 ते 15"
    spoken = re.sub(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", r"\1 ते \2", spoken)
    # Replace em-dashes and slashes between test codes for smooth phrasing
    spoken = spoken.replace("—", ", ")
    for pattern, repl in _MR_UNIT_REPLACEMENTS:
        spoken = pattern.sub(repl, spoken)
    for pattern, repl in _MR_ACRONYMS:
        spoken = pattern.sub(repl, spoken)
    spoken = re.sub(r"([A-Za-z\u0900-\u097F]+)/([A-Za-z\u0900-\u097F]+)", r"\1 आणि \2", spoken)
    spoken = re.sub(r"\s+", " ", spoken).strip()
    return spoken


@dataclass
class TTSResult:
    success: bool
    audio_file: str | None = None  # relative path under outputs/, or None
    error: str | None = None
    cached: bool = False


_CACHE_LOCK = threading.Lock()
_INFLIGHT: dict[str, threading.Event] = {}
_INFLIGHT_RESULTS: dict[str, TTSResult] = {}


def synthesize(text: str, lang: str) -> TTSResult:
    if not text.strip():
        return TTSResult(success=False, error="No text to speak.")

    try:
        from gtts import gTTS
    except ImportError:
        return TTSResult(success=False, error="gTTS not installed; using browser voice instead.")

    gtts_lang = _LANG_MAP.get(lang, "en")
    spoken_text = prepare_tts_text(text, lang)

    # Cache separately per language + normalized text hash.
    digest = hashlib.sha256(f"v2:{gtts_lang}:{spoken_text}".encode("utf-8")).hexdigest()[:16]
    filename = f"tts_{gtts_lang}_{digest}.mp3"
    out_path: Path = OUTPUT_DIR / filename

    is_owner = False
    ev: threading.Event | None = None
    with _CACHE_LOCK:
        if out_path.exists() and out_path.stat().st_size > 0:
            return TTSResult(success=True, audio_file=filename, cached=True)
        existing_ev = _INFLIGHT.get(filename)
        if existing_ev is not None:
            ev = existing_ev
        else:
            ev = threading.Event()
            _INFLIGHT[filename] = ev
            _INFLIGHT_RESULTS.pop(filename, None)
            is_owner = True

    if not is_owner and ev is not None:
        ev.wait(timeout=_GTTS_TIMEOUT_S + 1)
        if out_path.exists() and out_path.stat().st_size > 0:
            return TTSResult(success=True, audio_file=filename, cached=True)
        shared_res = _INFLIGHT_RESULTS.get(filename)
        if shared_res is not None:
            return shared_res
        return TTSResult(success=False, error="TTS timed out; using browser voice instead.")

    # Run gTTS in a thread with a strict timeout so we never block
    # the Flask response for more than _GTTS_TIMEOUT_S seconds.
    result: list[TTSResult] = []
    tmp_path: Path = OUTPUT_DIR / f".tmp_{filename}_{threading.get_ident()}"
    final_res = TTSResult(success=False, error="TTS synthesis failed.")

    def _run() -> None:
        try:
            tts = gTTS(text=spoken_text, lang=gtts_lang)
            tts.save(str(tmp_path))
            tmp_path.replace(out_path)
            result.append(TTSResult(success=True, audio_file=filename, cached=False))
        except Exception as exc:  # noqa: BLE001
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            result.append(TTSResult(
                success=False,
                error=f"TTS service unavailable ({exc}); using browser voice instead.",
            ))

    try:
        t = threading.Thread(target=_run, daemon=True)
        t.start()
        t.join(timeout=_GTTS_TIMEOUT_S)

        if result:
            final_res = result[0]
        else:
            final_res = TTSResult(
                success=False,
                error="TTS timed out; using browser voice instead.",
            )
    finally:
        with _CACHE_LOCK:
            if not final_res.success and out_path.exists() and out_path.stat().st_size > 0:
                final_res = TTSResult(success=True, audio_file=filename, cached=True)
            _INFLIGHT_RESULTS[filename] = final_res
            _INFLIGHT.pop(filename, None)
            if ev is not None:
                ev.set()

    return final_res
