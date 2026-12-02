"""
modules/dynamic_translation.py
----------------------------------------------------------------------
Dynamic translation engine for medical test names and explanations.

When a test name is NOT found in the local medical_terms dictionary,
this module uses the active Gemini model (via modules/translation.py) to:
1. Translate the test name into the target language
2. Generate a complete patient-friendly explanation in the target language

Safety rules (enforced in every prompt & post-check):
- Never diagnose a disease
- Never prescribe medicines or treatment
- Never claim certainty about a medical condition
- Preserve all numerical values, units, and reference ranges exactly (0-9)
- Use only the supplied result and reference range
"""

from __future__ import annotations

import json
import re
import threading
from typing import NamedTuple

from config.settings import GEMINI_API_KEY, SYSTEM_PROMPT
from modules.translation import (
    call_gemini_text,
    is_valid_target_language,
    normalize_ascii_digits,
    preserves_medical_numbers,
    strip_markdown,
    translate_result,
)

_LANG_NAMES = {
    "en": "English",
    "hi": "Hindi",
    "mr": "Marathi",
}

_DYNAMIC_NAME_CACHE: dict[tuple[str, str], str] = {}
_CACHE_LOCK = threading.Lock()

# ── Status phrase templates in each language (used to build safe explanations)
_STATUS_PHRASES: dict[str, dict[str, str]] = {
    "Low": {
        "en": "below the reference range printed on your report",
        "hi": "आपकी रिपोर्ट पर छपी संदर्भ सीमा से कम",
        "mr": "तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा कमी",
    },
    "Normal": {
        "en": "within the reference range printed on your report",
        "hi": "आपकी रिपोर्ट पर छपी संदर्भ सीमा के भीतर",
        "mr": "तुमच्या अहवालातील संदर्भ श्रेणीत",
    },
    "High": {
        "en": "above the reference range printed on your report",
        "hi": "आपकी रिपोर्ट पर छपी संदर्भ सीमा से अधिक",
        "mr": "तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा जास्त",
    },
}

_SAFETY_SUFFIX: dict[str, str] = {
    "en": (
        "This result alone does not determine the cause. "
        "Please discuss this with a qualified healthcare professional."
    ),
    "hi": (
        "केवल इस परिणाम से कारण निर्धारित नहीं किया जा सकता। "
        "कृपया इसके बारे में किसी योग्य स्वास्थ्य विशेषज्ञ से चर्चा करें।"
    ),
    "mr": (
        "केवळ या निकालावरून कारण निश्चित करता येत नाही. "
        "कृपया याबद्दल पात्र डॉक्टरांशी चर्चा करा."
    ),
}

_UNABLE_SUFFIX: dict[str, str] = {
    "en": (
        "We could not reliably read the reference range for this test "
        "from your report. Please check this with a qualified healthcare professional."
    ),
    "hi": (
        "हम आपकी रिपोर्ट से इस जाँच की संदर्भ सीमा विश्वसनीय रूप से नहीं पढ़ सके। "
        "कृपया किसी योग्य स्वास्थ्य विशेषज्ञ से इसकी जाँच कराएँ।"
    ),
    "mr": (
        "तुमच्या अहवालातून या चाचणीची संदर्भ श्रेणी अचूकपणे वाचता आली नाही. "
        "कृपया पात्र डॉक्टरांकडून याची तपासणी करून घ्या."
    ),
}


class DynamicResult(NamedTuple):
    translated_name: str       # test name in target language
    explanation: str           # complete explanation in target language
    source: str                # "gemini" | "template"


def _extract_json(raw: str) -> dict | None:
    """Extracts the first JSON object from a string (handles markdown fences)."""
    clean = re.sub(r"```(?:json)?", "", raw).strip()
    m = re.search(r"\{.*\}", clean, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def translate_unknown_test(
    canonical: str,
    lang: str,
    status: str,
    value: str,
    unit: str,
    reference_text: str,
) -> DynamicResult:
    """
    For a medical test name not in the local dictionary, uses active Gemini
    model(s) to translate the test name and generate a complete explanation
    in the target language. Validates language script and numeric fidelity.
    """
    lang_name = _LANG_NAMES.get(lang, lang)
    unit_str = f" {unit}" if unit else ""
    has_ref = bool(
        reference_text
        and str(reference_text).strip()
        and str(reference_text).strip() != "Not printed on report"
    )
    ref_str = f" ({reference_text})" if has_ref else ""

    if GEMINI_API_KEY:
        prompt = f"""{SYSTEM_PROMPT}

You are given a medical laboratory test result. Return ONLY valid JSON with exactly these two fields:
{{
  "translated_name": "<test name translated into {lang_name}>",
  "explanation": "<complete patient-friendly explanation in {lang_name}>"
}}

Rules:
- "translated_name": Translate "{canonical}" into natural, simple {lang_name}. Keep standard medical abbreviations in parentheses only if helpful.
- "explanation": Write 2-3 sentences in simple, grammatically correct {lang_name} only (do NOT include unnecessary English words or markdown **). Explain what this test measures in simple words, state that the result is {value}{unit_str}, which is {_STATUS_PHRASES.get(status, {}).get(lang, f"reported status: {status}")}{ref_str}, and end with: "{_SAFETY_SUFFIX.get(lang, _SAFETY_SUFFIX['en'])}"
- Always write numbers using standard ASCII digits 0-9 (e.g. {value}), NEVER Devanagari digits ०-९.
- Do NOT diagnose any disease or prescribe medicines.
- Preserve exact numbers and units: {value}{unit_str}{ref_str}.
- Output only the JSON object, no extra text.

Test name: {canonical}
Result: {value}{unit_str}
Reference range from report: {reference_text if has_ref else "not available"}
Status (pre-computed, do not change): {status}
"""
        res = call_gemini_text(prompt, timeout=6, temperature=0.1, max_output_tokens=450)
        if res.text:
            parsed = _extract_json(res.text)
            if parsed and "translated_name" in parsed and "explanation" in parsed:
                t_name = strip_markdown(normalize_ascii_digits(str(parsed["translated_name"]).strip())) or canonical
                expl = strip_markdown(normalize_ascii_digits(str(parsed["explanation"]).strip()))
                if (
                    expl
                    and is_valid_target_language(expl, lang, require_sentence=True)
                    and preserves_medical_numbers(expl, value, reference_text=reference_text if has_ref else "")
                ):
                    if lang != "en" and is_valid_target_language(t_name, lang, require_sentence=False):
                        with _CACHE_LOCK:
                            _DYNAMIC_NAME_CACHE[(canonical, lang)] = t_name
                    return DynamicResult(
                        translated_name=t_name,
                        explanation=expl,
                        source="gemini",
                    )

    # ── Fallback: translate test name via translator if available + safe template
    t_name = translate_test_name_dynamic(canonical, lang) if lang != "en" else canonical
    has_translated_name = (
        lang == "en"
        or is_valid_target_language(t_name, lang, require_sentence=False)
    )
    lang_or_en = lang if lang in ("en", "hi", "mr") else "en"

    _INTRO: dict[str, str] = {
        "en": "{name} is a laboratory test. Your result is {value}{unit_str}, which is {status_phrase}{ref_str}. {safety}",
        "hi": (
            f"{t_name} एक प्रयोगशाला जाँच है।"
            if (lang == "hi" and has_translated_name)
            else "यह एक प्रयोगशाला जाँच है।"
        ) + " आपका परिणाम {value}{unit_str} है, जो {status_phrase}{ref_str} है। {safety}",
        "mr": (
            f"{t_name} ही एक प्रयोगशाळा चाचणी आहे."
            if (lang == "mr" and has_translated_name)
            else "ही एक प्रयोगशाळा चाचणी आहे."
        ) + " तुमचा निकाल {value}{unit_str} आहे, जो {mr_status_clause}. {safety}",
    }
    _INTRO_UNABLE: dict[str, str] = {
        "en": "{name} is a laboratory test. Your result is {value}{unit_str}. {safety}",
        "hi": (
            f"{t_name} एक प्रयोगशाला जाँच है।"
            if (lang == "hi" and has_translated_name)
            else "यह एक प्रयोगशाला जाँच है।"
        ) + " आपका परिणाम {value}{unit_str} है। {safety}",
        "mr": (
            f"{t_name} ही एक प्रयोगशाळा चाचणी आहे."
            if (lang == "mr" and has_translated_name)
            else "ही एक प्रयोगशाळा चाचणी आहे."
        ) + " तुमचा निकाल {value}{unit_str} आहे. {safety}",
    }

    mr_clauses = {
        "Normal": f"तुमच्या अहवालातील संदर्भ श्रेणीत{ref_str} येतो",
        "Low": f"तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा{ref_str} कमी आहे",
        "High": f"तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा{ref_str} जास्त आहे",
    }

    if status in _STATUS_PHRASES and lang_or_en in _STATUS_PHRASES[status]:
        expl = _INTRO.get(lang_or_en, _INTRO["en"]).format(
            name=canonical,
            value=value,
            unit_str=unit_str,
            status_phrase=_STATUS_PHRASES[status][lang_or_en],
            mr_status_clause=mr_clauses.get(status, ""),
            ref_str=ref_str,
            safety=_SAFETY_SUFFIX.get(lang_or_en, _SAFETY_SUFFIX["en"]),
        )
    else:
        expl = _INTRO_UNABLE.get(lang_or_en, _INTRO_UNABLE["en"]).format(
            name=canonical,
            value=value,
            unit_str=unit_str,
            safety=_UNABLE_SUFFIX.get(lang_or_en, _UNABLE_SUFFIX["en"]),
        )

    return DynamicResult(
        translated_name=t_name,
        explanation=expl,
        source="template",
    )


def translate_test_name_dynamic(canonical: str, lang: str) -> str:
    """
    Translates a test name not in the local dictionary using Gemini or
    deep-translator fallback. Caches successful translations per (name, lang).
    """
    if lang == "en" or not canonical:
        return canonical

    with _CACHE_LOCK:
        cached = _DYNAMIC_NAME_CACHE.get((canonical, lang))
    if cached:
        return cached

    lang_name = _LANG_NAMES.get(lang, lang)
    if GEMINI_API_KEY:
        prompt = (
            f"Translate the medical laboratory test name \"{canonical}\" into natural {lang_name}. "
            f"If it is a known medical abbreviation (e.g. TSH, HbA1c, C-Peptide), give the {lang_name} meaning "
            f"and keep standard digits 0-9. Output only the translated test name on one line, nothing else."
        )
        res = call_gemini_text(prompt, timeout=5, temperature=0.1, max_output_tokens=100)
        if res.text:
            cand = strip_markdown(normalize_ascii_digits(res.text)).splitlines()[0].strip()
            if (
                cand
                and len(cand) < 160
                and not cand.startswith("{")
                and is_valid_target_language(cand, lang, require_sentence=False)
            ):
                with _CACHE_LOCK:
                    _DYNAMIC_NAME_CACHE[(canonical, lang)] = cand
                return cand

    # Secondary fallback via translation.translate_result (Google Translate if online)
    tr = translate_result(canonical, lang, require_sentence=False)
    if tr.success and is_valid_target_language(tr.text, lang, require_sentence=False):
        with _CACHE_LOCK:
            _DYNAMIC_NAME_CACHE[(canonical, lang)] = tr.text
        return tr.text

    return canonical
