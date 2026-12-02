"""
modules/translation.py
----------------------------------------------------------------------
Translation utilities and shared Gemini client helpers for MediExplain AI.

Primary responsibility:
- Provide translate_safety_notice() for the safety banner
- Provide translate_status() for status badge labels
- Provide translate_test_name() for the test name column
- Provide translate_ocr_warning() for OCR warning banners
- Provide translate() / translate_result() for free-form English text
- Provide shared call_gemini_text(), validation, and numeral-preservation
  helpers so translation, AI explanation, and dynamic translation use active
  Gemini models without duplicating HTTP/retry logic.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import NamedTuple

from config.settings import GEMINI_API_KEY, LLM_MODEL, SUPPORTED_LANGUAGES
from modules.medical_terms import (
    SAFETY_NOTICES,
    STATUS_LABELS,
    translated_test_name as _medical_translated_name,
    translated_status as _medical_translated_status,
)

logger = logging.getLogger(__name__)

# Models that are deprecated or known unavailable on the v1beta endpoint
_DEPRECATED_MODELS = frozenset({
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
})
_DEFAULT_GEMINI_MODELS = (
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite-preview",
    "gemini-flash-latest",
)
_UNAVAILABLE_MODELS: set[str] = set()
_MODEL_COOLDOWNS: dict[str, float] = {}
_MODEL_LOCK = threading.Lock()

_DEVANAGARI_LETTER_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")
_ASCII_DIGIT_TRANSLATION = str.maketrans("०१२३४५६७८९", "0123456789")

_ENGLISH_PROSE_STOPWORDS = frozenset({
    "the", "your", "this", "that", "these", "those", "with", "from", "which",
    "within", "below", "above", "measures", "measure", "result", "results",
    "reference", "range", "printed", "report", "please", "consult", "discuss",
    "qualified", "healthcare", "professional", "doctor", "patient", "alone",
    "determine", "cause", "unable", "could", "reliably", "laboratory", "test",
    "explained", "explanation", "summary", "level", "levels", "normal", "low",
    "high", "check", "blood", "sample", "value", "values", "translated",
    "translation", "missing", "unavailable",
})

_KNOWN_OCR_WARNINGS: dict[str, dict[str, str]] = {
    "Tesseract OCR binary is not installed on this system. Using demo report text fallback so analysis can be completed.": {
        "mr": "या प्रणालीवर Tesseract OCR उपलब्ध नसल्याने विश्लेषणासाठी नमुना अहवालाचा मजकूर वापरला आहे.",
        "hi": "इस सिस्टम पर Tesseract OCR उपलब्ध न होने के कारण विश्लेषण के लिए नमूना रिपोर्ट टेक्स्ट का उपयोग किया गया है।",
    },
    "Very little text was found. The image may be blurred, too dark, or the file may not contain a lab report.": {
        "mr": "अहवालातून खूप कमी मजकूर वाचता आला. प्रतिमा धूसर किंवा अंधुक असू शकते किंवा हा प्रयोगशाळा अहवाल नसू शकतो.",
        "hi": "रिपोर्ट से बहुत कम पाठ पढ़ा जा सका। छवि धुंधली या बहुत गहरी हो सकती है, या यह प्रयोगशाला रिपोर्ट नहीं हो सकती है।",
    },
}


class TranslationError(RuntimeError):
    """Raised when strict translation fails across all providers."""


class GeminiCallResult(NamedTuple):
    text: str | None
    model: str | None
    error: str | None


class TranslationResult(NamedTuple):
    text: str
    success: bool
    provider: str
    error: str | None = None


# ─── Text normalization & validation helpers ────────────────────────────────

def normalize_ascii_digits(text: str) -> str:
    """Converts Devanagari numerals (०-९) back into ASCII digits (0-9)."""
    if not text:
        return ""
    return text.translate(_ASCII_DIGIT_TRANSLATION)


def strip_markdown(text: str) -> str:
    """Removes markdown bold/italic/backtick markers from generated prose."""
    if not text:
        return ""
    cleaned = re.sub(r"\*\*(.*?)\*\*", r"\1", text, flags=re.DOTALL)
    cleaned = re.sub(r"__(.*?)__", r"\1", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"\1", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_numeric_tokens(raw: str) -> list[str]:
    if not raw:
        return []
    return re.findall(r"\d+(?:\.\d+)?", normalize_ascii_digits(raw))


def preserves_medical_numbers(
    text: str,
    value: str,
    reference_low: str = "",
    reference_high: str = "",
    reference_text: str = "",
) -> bool:
    """Checks that the test result value and printed reference bounds remain intact."""
    norm_text = normalize_ascii_digits(text)
    found_nums = set(_extract_numeric_tokens(norm_text))

    val_tokens = _extract_numeric_tokens(value)
    if val_tokens and not all(tok in found_nums for tok in val_tokens):
        return False

    has_printed_ref = bool(
        reference_text
        and str(reference_text).strip()
        and str(reference_text).strip() != "Not printed on report"
    )
    if has_printed_ref:
        ref_tokens = (
            _extract_numeric_tokens(f"{reference_low} {reference_high}")
            or _extract_numeric_tokens(reference_text)
        )
        if ref_tokens and not all(tok in found_nums for tok in ref_tokens):
            return False

    return True


def is_valid_target_language(
    text: str,
    lang: str,
    *,
    require_sentence: bool = True,
) -> bool:
    """
    Validates that translated text actually matches the requested target language
    and does not leave untranslated English prose sentences in mr/hi output.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if lang not in ("mr", "hi"):
        return True

    dev_count = len(_DEVANAGARI_LETTER_RE.findall(cleaned))
    if not require_sentence:
        if dev_count < 2:
            return False
        # Remove parenthesized acronyms like (WBC), (Beta-hCG) before scanning for English prose
        no_parens = re.sub(r"\([^)]*\)", " ", cleaned)
        words = [w.lower() for w in _LATIN_WORD_RE.findall(no_parens)]
        if any(w in _ENGLISH_PROSE_STOPWORDS for w in words):
            return False
        return True

    if dev_count < 8:
        return False

    latin_chars = sum(len(w) for w in _LATIN_WORD_RE.findall(cleaned))
    total_alpha = dev_count + latin_chars
    if total_alpha == 0 or (dev_count / total_alpha) < 0.45:
        return False

    words = [w.lower() for w in _LATIN_WORD_RE.findall(cleaned)]
    english_hits = [w for w in words if w in _ENGLISH_PROSE_STOPWORDS]
    if english_hits:
        return False
    return True


# ─── Shared Gemini HTTP helper ──────────────────────────────────────────────

def _gemini_model_candidates(preferred_model: str | None = None) -> list[str]:
    ordered: list[str] = []
    explicit_env = os.environ.get("MEDIEXPLAIN_LLM_MODEL", "").strip()
    custom_env = explicit_env if (explicit_env and explicit_env != "gemini-flash-latest") else None
    for candidate in (
        preferred_model,
        custom_env,
        *_DEFAULT_GEMINI_MODELS,
        LLM_MODEL,
    ):
        if (
            candidate
            and candidate not in ordered
            and candidate.startswith("gemini")
            and candidate not in _DEPRECATED_MODELS
        ):
            ordered.append(candidate)

    now = time.monotonic()
    with _MODEL_LOCK:
        available = [
            m for m in ordered
            if m not in _UNAVAILABLE_MODELS and _MODEL_COOLDOWNS.get(m, 0.0) <= now
        ]
    return available or ["gemini-flash-lite-latest"]


def _mark_model_issue(model: str, status_code: int, body_preview: str) -> None:
    lower = body_preview.lower()
    with _MODEL_LOCK:
        if status_code == 404 or (status_code == 400 and "no longer available" in lower):
            _UNAVAILABLE_MODELS.add(model)
        elif status_code in (429, 500, 503):
            _MODEL_COOLDOWNS[model] = time.monotonic() + 30.0


def call_gemini_text(
    prompt: str,
    *,
    timeout: int = 10,
    temperature: float = 0.1,
    max_output_tokens: int = 450,
    preferred_model: str | None = None,
) -> GeminiCallResult:
    """
    Calls active Gemini generateContent models with fallback when a model returns
    404/503/timeout. Never uses hardcoded deprecated gemini-2.0-flash.
    """
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or GEMINI_API_KEY
    if not api_key:
        return GeminiCallResult(None, None, "GEMINI_API_KEY is not configured.")

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }).encode("utf-8")

    errors: list[str] = []
    for model in _gemini_model_candidates(preferred_model):
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={api_key}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates") or []
                if not candidates:
                    errors.append(f"{model}: empty candidates in response")
                    continue
                parts = candidates[0].get("content", {}).get("parts") or []
                raw_text = "".join(str(p.get("text", "")) for p in parts).strip()
                if not raw_text:
                    errors.append(f"{model}: empty text in candidate response")
                    continue
                return GeminiCallResult(normalize_ascii_digits(raw_text), model, None)
        except urllib.error.HTTPError as exc:
            body_preview = ""
            try:
                body_preview = exc.read().decode("utf-8", errors="ignore")[:180]
            except Exception:
                pass
            _mark_model_issue(model, exc.code, body_preview)
            err_msg = f"{model}: HTTP {exc.code}"
            if body_preview:
                err_msg = f"{err_msg} ({body_preview})"
            errors.append(err_msg)
            logger.warning("[MediExplain Gemini] %s", err_msg)
        except Exception as exc:
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                with _MODEL_LOCK:
                    _MODEL_COOLDOWNS[model] = time.monotonic() + 30.0
            err_msg = f"{model}: {type(exc).__name__}: {exc}"
            errors.append(err_msg)
            logger.warning("[MediExplain Gemini] %s", err_msg)

    return GeminiCallResult(None, None, "; ".join(errors) or "Gemini call failed.")


# ─── Public API ─────────────────────────────────────────────────────────────

def translate_safety_notice(lang: str) -> str:
    """Returns the safety disclaimer in the target language."""
    return SAFETY_NOTICES.get(lang, SAFETY_NOTICES["en"])


def translate_status(status: str, lang: str) -> str:
    """Translates a status label (Low/Normal/High/Unable to determine)."""
    return _medical_translated_status(status, lang)


def translate_test_name(canonical: str, lang: str) -> str:
    """Translates a canonical English test name to the target language."""
    return _medical_translated_name(canonical, lang)


def translate_ocr_warning(warning: str, lang: str) -> str:
    """Translates known OCR warning messages into the target language."""
    if not warning or lang == "en" or lang not in SUPPORTED_LANGUAGES:
        return warning
    known = _KNOWN_OCR_WARNINGS.get(warning)
    if known and lang in known:
        return known[lang]
    res = translate_result(warning, lang, require_sentence=True)
    if res.success:
        return res.text
    if lang == "mr":
        return "अहवाल वाचताना काही भागांमध्ये तांत्रिक मर्यादा आढळल्या; कृपया मूळ अहवालाशी निकाल तपासून घ्या."
    if lang == "hi":
        return "रिपोर्ट पढ़ते समय कुछ भागों में सीमाएँ आईं; कृपया मूल रिपोर्ट से परिणाम मिला लें।"
    return warning


def translate_result(
    text: str,
    lang: str,
    *,
    require_sentence: bool = True,
) -> TranslationResult:
    """
    Translates English text into the target language and reports status + errors.
    Falls back cleanly through: active Gemini model → deep-translator.
    Validates target language output and preserves ASCII digits (0-9).
    """
    cleaned_input = (text or "").strip()
    if not cleaned_input:
        return TranslationResult("", False, "none", "No text provided for translation.")

    if lang not in SUPPORTED_LANGUAGES:
        return TranslationResult(
            cleaned_input,
            False,
            "none",
            f"Unsupported target language: {lang}",
        )

    if lang == "en":
        return TranslationResult(cleaned_input, True, "identity", None)

    if is_valid_target_language(cleaned_input, lang, require_sentence=require_sentence):
        return TranslationResult(
            strip_markdown(normalize_ascii_digits(cleaned_input)),
            True,
            "already_target",
            None,
        )

    errors: list[str] = []

    # 1. Try active Gemini model(s)
    gemini_text, model_used, gemini_err = _gemini_translate(
        cleaned_input, lang, require_sentence=require_sentence
    )
    if gemini_text:
        return TranslationResult(gemini_text, True, f"gemini:{model_used}", None)
    if gemini_err:
        errors.append(f"Gemini: {gemini_err}")

    # 2. Fallback to deep-translator (Google Translate)
    try:
        from deep_translator import GoogleTranslator
        raw_gt = GoogleTranslator(source="en", target=lang).translate(cleaned_input)
        gt_clean = strip_markdown(normalize_ascii_digits(str(raw_gt or "")))
        if gt_clean and is_valid_target_language(gt_clean, lang, require_sentence=require_sentence):
            return TranslationResult(gt_clean, True, "deep_translator", None)
        errors.append("deep_translator returned non-target or incomplete translation")
    except Exception as exc:
        errors.append(f"deep_translator: {type(exc).__name__}: {exc}")

    return TranslationResult(
        cleaned_input,
        False,
        "failed",
        "; ".join(errors) or "Translation unavailable.",
    )


def translate(text: str, lang: str, *, raise_on_error: bool = False) -> str:
    """
    Translates free-form English text into the target language.
    Tries active Gemini model(s) first, then deep-translator.
    Set raise_on_error=True to raise TranslationError if all providers fail.
    """
    res = translate_result(text, lang, require_sentence=True)
    if not res.success and raise_on_error:
        raise TranslationError(res.error or "Translation failed.")
    return res.text


# ─── Internal helpers ────────────────────────────────────────────────────────

def _gemini_translate(
    text: str,
    lang: str,
    *,
    require_sentence: bool = True,
) -> tuple[str | None, str | None, str | None]:
    lang_name = SUPPORTED_LANGUAGES.get(lang, lang)
    marathi_note = (
        "Use simple, natural, grammatically correct Marathi only. "
        "Do NOT leave unnecessary English sentences or words. "
        "Always write numbers using standard ASCII digits 0-9 (e.g. 9.5, 12-15), NEVER Devanagari numerals ०-९. "
        "Do NOT use markdown formatting like ** or *. "
        if lang == "mr"
        else (
            "Write strictly in natural target script with standard ASCII digits 0-9 and no markdown formatting. "
        )
    )
    prompt = (
        f"Translate the following patient-friendly medical text from English into fluent, simple {lang_name}. "
        f"{marathi_note}"
        f"Preserve all numerical values, units, and reference ranges exactly as they appear. "
        f"Output only the translation with no extra commentary:\n\n{text}"
    )
    res = call_gemini_text(prompt, timeout=6, temperature=0.1, max_output_tokens=450)
    if not res.text:
        return None, res.model, res.error

    cleaned = strip_markdown(normalize_ascii_digits(res.text))
    if not is_valid_target_language(cleaned, lang, require_sentence=require_sentence):
        return None, res.model, f"{res.model} returned mixed or non-{lang_name} output."

    return cleaned, res.model, None
