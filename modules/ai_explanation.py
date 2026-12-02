"""
modules/ai_explanation.py
----------------------------------------------------------------------
Turns one AnalyzedTest into a short, patient-friendly explanation.

Two modes:
- Live mode (GEMINI_API_KEY or ANTHROPIC_API_KEY set): calls the active Gemini
  model directly in the target language, validating that output is actually in
  the target language and preserves numerical values, units, and reference ranges.
- Demo/fallback mode (no key, or the API call fails): uses the centralized
  medical_terms.build_explanation() which generates complete, grammatically
  correct Hindi / Marathi / English explanations with no mixing of languages.
"""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass

from config.settings import DEMO_MODE, GEMINI_API_KEY, LLM_MODEL, SYSTEM_PROMPT
from modules.analysis import AnalyzedTest
from modules.medical_terms import (
    _TEST_NAMES,
    _get_description,
    build_explanation,
    translated_status,
    translated_test_name,
)
from modules.translation import (
    call_gemini_text,
    is_valid_target_language,
    normalize_ascii_digits,
    preserves_medical_numbers,
    strip_markdown,
    translate_result,
)


@dataclass
class Explanation:
    text: str
    source: str  # "llm" | "demo_template"
    error: str | None = None


def _call_gemini(test: AnalyzedTest, lang: str = "en") -> tuple[str | None, str | None]:
    if not GEMINI_API_KEY:
        return None, "GEMINI_API_KEY is not configured."

    canonical = test.test_name
    target_name = translated_test_name(canonical, lang) if lang != "en" else canonical
    desc = _get_description(canonical, lang) or _get_description(canonical, "en")
    target_status = translated_status(test.status, lang)
    has_printed_ref = bool(
        test.reference_text
        and str(test.reference_text).strip()
        and str(test.reference_text).strip() != "Not printed on report"
    )
    ref_display = test.reference_text if has_printed_ref else (
        "अहवालावर दिलेली नाही" if lang == "mr" else
        "रिपोर्ट पर नहीं छपी" if lang == "hi" else
        "Not printed on report"
    )
    result_display = f"{test.value} {test.unit}".strip()

    lang_instruction = {
        "en": (
            "Write a 2-3 sentence patient-friendly explanation in plain English. "
            "Use plain text only (no markdown like **). Do not diagnose diseases or prescribe treatment."
        ),
        "hi": (
            "रोगी के लिए 2-3 वाक्यों में सरल, व्याकरणिक रूप से शुद्ध हिंदी में स्पष्टीकरण लिखें। "
            "पूरा उत्तर केवल हिंदी में होना चाहिए — कोई भी अंग्रेज़ी वाक्य या अनावश्यक अंग्रेज़ी शब्द न लिखें। "
            f"संख्याएँ ('{test.value}', संदर्भ सीमा '{ref_display}') हमेशा 0-9 (अंग्रेज़ी अंकों, देवनागरी ०-९ नहीं) और इकाइयों ('{test.unit}') के साथ ज्यों की त्यों रखें। "
            "कोई मार्कडाउन (** या *) न लगाएँ। बीमारी का नाम या दवा न लिखें और अंत में योग्य डॉक्टर से सलाह लेने को कहें।"
        ),
        "mr": (
            "रुग्णासाठी 2-3 वाक्यांत सोप्या, नैसर्गिक आणि व्याकरणदृष्ट्या अचूक मराठीत स्पष्टीकरण लिहा. "
            "संपूर्ण उत्तर फक्त मराठीत असावे — कोणतेही अनावश्यक इंग्रजी वाक्य किंवा इंग्रजी शब्द वापरू नका. "
            f"अत्यंत महत्त्वाचे: निकाल '{test.value}', एकक '{test.unit}' आणि संदर्भ श्रेणी '{ref_display}' यांमधील मूळ अंक 0-9 स्वरूपात (देवनागरी ०-९ नव्हे) जसेच्या तसे अचूक ठेवा. "
            "'ही चाचणी' (स्त्रीलिंगी योग्य वापर) आणि 'कृपया पात्र डॉक्टरांचा सल्ला घ्या' अशी सोपी नैसर्गिक मराठी भाषा वापरा, मार्कडाउन (** किंवा *) वापरू नका. "
            "कोणत्याही आजाराचे निदान करू नका आणि कोणतेही औषध सुचवू नका."
        ),
    }

    name_line = (
        f"Test name: {target_name}"
        if (lang != "en" and target_name != canonical)
        else f"Test name: {canonical}"
    )

    user_message = (
        f"{SYSTEM_PROMPT}\n\n"
        f"{name_line}\n"
        f"What it measures: {desc}\n"
        f"Result: {result_display}\n"
        f"Reference range on report: {ref_display}\n"
        f"Status (do not recompute): {target_status}\n\n"
        f"{lang_instruction.get(lang, lang_instruction['en'])}"
    )

    res = call_gemini_text(user_message, timeout=6, temperature=0.1, max_output_tokens=360)
    if not res.text:
        return None, res.error

    cleaned = strip_markdown(normalize_ascii_digits(res.text))
    if not is_valid_target_language(cleaned, lang, require_sentence=True):
        return None, f"{res.model} produced non-{lang} or English-mixed explanation."

    if not preserves_medical_numbers(
        cleaned, test.value, test.reference_low, test.reference_high, test.reference_text
    ):
        return None, f"{res.model} altered or omitted extracted numeric values/reference bounds."

    return cleaned, None


def _call_anthropic(test: AnalyzedTest) -> str | None:
    try:
        import anthropic
    except ImportError:
        return None
    try:
        client = anthropic.Anthropic()
        en_desc = _get_description(test.test_name, "en")
        user_message = (
            f"Test name: {test.test_name}\n"
            f"What it measures: {en_desc}\n"
            f"Result: {test.value} {test.unit}\n"
            f"Reference range: {test.reference_text}\n"
            f"Status (pre-computed, do not recompute): {test.status}\n\n"
            "Write a 2-3 sentence patient-friendly explanation following "
            "your system instructions exactly. Do not diagnose or prescribe."
        )
        response = client.messages.create(
            model=LLM_MODEL,
            max_tokens=250,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )
        parts = [b.text for b in response.content if getattr(b, "type", "") == "text"]
        return "".join(parts).strip() or None
    except Exception:
        return None


def explain(test: AnalyzedTest, lang: str = "en") -> Explanation:
    """
    Returns a patient-friendly Explanation in the target language.
    Tries active Gemini model first (validated in target script with exact numbers),
    then Anthropic + translation if configured, then falls back cleanly to
    medical_terms.build_explanation() while preserving any API error details.
    """
    err_notes: list[str] = []
    if not DEMO_MODE:
        if lang != "en" and test.test_name not in _TEST_NAMES:
            try:
                from modules.dynamic_translation import translate_unknown_test
                dyn = translate_unknown_test(
                    test.test_name, lang, test.status,
                    test.value, test.unit, test.reference_text,
                )
                return Explanation(
                    text=dyn.explanation,
                    source="llm" if dyn.source == "gemini" else "demo_template",
                )
            except Exception as exc:
                err_notes.append(f"dynamic_translation: {exc}")

        gemini_text, gemini_err = _call_gemini(test, lang)
        if gemini_text:
            return Explanation(text=gemini_text, source="llm")
        if gemini_err:
            err_notes.append(gemini_err)

        anthropic_text = _call_anthropic(test)
        if anthropic_text:
            if lang == "en":
                cleaned = strip_markdown(normalize_ascii_digits(anthropic_text))
                return Explanation(text=cleaned, source="llm")
            tr_res = translate_result(anthropic_text, lang, require_sentence=True)
            if tr_res.success and preserves_medical_numbers(
                tr_res.text, test.value, test.reference_low, test.reference_high, test.reference_text
            ):
                return Explanation(text=tr_res.text, source="llm")
            if tr_res.error:
                err_notes.append(tr_res.error)

    # Demo mode or all API calls failed — use validated local/dynamic fallback
    fallback_text = build_explanation(
        test.test_name, lang, test.status,
        test.value, test.unit, test.reference_text,
    )
    return Explanation(
        text=fallback_text,
        source="demo_template",
        error="; ".join(err_notes) if err_notes else None,
    )


def explain_all(tests: list[AnalyzedTest], lang: str = "en") -> list[Explanation]:
    """Generates explanations for all tests, parallelizing live LLM requests."""
    if DEMO_MODE or len(tests) <= 1:
        return [explain(t, lang) for t in tests]

    workers = min(4, len(tests))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda t: explain(t, lang), tests))
