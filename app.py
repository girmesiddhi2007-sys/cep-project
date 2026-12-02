"""
app.py
----------------------------------------------------------------------
MediExplain AI — Flask backend.

Serves the frontend (templates/index.html + static/) and a small JSON
API that runs the full pipeline:

    upload -> OCR -> extraction (C++) -> analysis (C) ->
    explanation (LLM or template) -> translation -> on-demand TTS

Run:
    python app.py
Then open http://127.0.0.1:5000
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

from config.settings import (
    ALLOWED_EXTENSIONS,
    MAX_UPLOAD_MB,
    OUTPUT_DIR,
    PLANNED_LANGUAGES,
    SAFETY_DISCLAIMER,
    SUPPORTED_LANGUAGES,
    UPLOAD_DIR,
)
from database import db
from modules import ai_explanation, analysis, extraction, ocr, text_to_speech, translation
from modules.analysis import AnalyzedTest
from modules.medical_terms import build_explanation, build_report_summary
from modules.translation import translate_status, translate_test_name

logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

_API_ERRORS: dict[str, dict[str, str]] = {
    "unsupported_lang": {
        "en": "Unsupported target language.",
        "mr": "असमर्थित भाषा निवडली आहे.",
        "hi": "असमर्थित भाषा चुनी गई है।",
    },
    "no_tests": {
        "en": "No analyzed tests provided.",
        "mr": "भाषांतरासाठी कोणतीही चाचणी माहिती उपलब्ध नाही.",
        "hi": "अनुवाद के लिए कोई जाँच डेटा उपलब्ध नहीं है।",
    },
    "invalid_test_row": {
        "en": "Invalid test item format in request.",
        "mr": "अहवालातील चाचणी माहितीचे स्वरूप चुकीचे आहे.",
        "hi": "अनुरोध में जाँच डेटा का प्रारूप अमान्य है।",
    },
    "translate_server_error": {
        "en": "Could not translate report right now. Please try again.",
        "mr": "सध्या अहवालाचे मराठी भाषांतर करताना तांत्रिक अडचण आली. कृपया पुन्हा प्रयत्न करा.",
        "hi": "रिपोर्ट का अनुवाद करते समय तकनीकी समस्या आई। कृपया पुनः प्रयास करें।",
    },
    "analyze_server_error": {
        "en": "An unexpected error occurred while analyzing the report.",
        "mr": "अहवालाचे विश्लेषण करताना अनपेक्षित तांत्रिक अडचण आली. कृपया पुन्हा प्रयत्न करा.",
        "hi": "रिपोर्ट का विश्लेषण करते समय अप्रत्याशित त्रुटि हुई। कृपया पुनः प्रयास करें।",
    },
    "tts_server_error": {
        "en": "Could not generate audio right now.",
        "mr": "सध्या ऑडिओ तयार करता आला नाही.",
        "hi": "अभी ऑडियो तैयार नहीं किया जा सका।",
    },
}


def _err_msg(key: str, lang: str = "en") -> str:
    table = _API_ERRORS.get(key, {})
    return table.get(lang) or table.get("en") or "Request failed."


def _allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _format_test_payload(test: AnalyzedTest, translated_text: str, lang: str, source: str) -> dict:
    return {
        "test_name":          test.test_name,
        "display_test_name":  translate_test_name(test.test_name, lang),
        "value":              test.value,
        "unit":               test.unit,
        "reference_low":      test.reference_low,
        "reference_high":     test.reference_high,
        "reference_text":     test.reference_text,
        "status":             test.status,
        "display_status":     translate_status(test.status, lang),
        "explanation":        translated_text,
        "explanation_source": source,
        "audio_file":         None,
        "audio_error":        None,
    }


def _finalize_test_payload(
    test: AnalyzedTest,
    expl: ai_explanation.Explanation,
    lang: str,
    warnings_out: list[str],
) -> dict:
    """
    Ensures the final explanation is genuinely in `lang` and preserves numbers,
    falling back cleanly to template generation when AI/translation fails.
    """
    text = translation.strip_markdown(translation.normalize_ascii_digits(expl.text))
    source = expl.source

    if expl.error:
        logger.warning("[MediExplain] Explanation fallback for %s (%s): %s", test.test_name, lang, expl.error)

    if source == "llm":
        valid_lang = translation.is_valid_target_language(text, lang, require_sentence=True)
        valid_nums = translation.preserves_medical_numbers(
            text, test.value, test.reference_low, test.reference_high, test.reference_text
        )
        if not valid_lang and lang != "en":
            tr_res = translation.translate_result(text, lang, require_sentence=True)
            if tr_res.success and translation.preserves_medical_numbers(
                tr_res.text, test.value, test.reference_low, test.reference_high, test.reference_text
            ):
                text = tr_res.text
                valid_lang = True
                valid_nums = True
            elif tr_res.error:
                warnings_out.append(f"{test.test_name}: {tr_res.error}")

        if not (valid_lang and valid_nums):
            text = build_explanation(
                test.test_name, lang, test.status,
                test.value, test.unit, test.reference_text,
            )
            source = "demo_template"

    if lang != "en" and not translation.is_valid_target_language(text, lang, require_sentence=True):
        text = build_explanation(
            test.test_name, lang, test.status,
            test.value, test.unit, test.reference_text,
        )
        source = "demo_template"

    return _format_test_payload(test, text, lang, source)


@app.get("/")
def index():
    return render_template(
        "index.html",
        languages=SUPPORTED_LANGUAGES,
        planned_languages=PLANNED_LANGUAGES,
        demo_mode=ai_explanation.DEMO_MODE,
        safety_disclaimer=SAFETY_DISCLAIMER,
    )


@app.get("/api/config")
def api_config():
    return jsonify({
        "languages": SUPPORTED_LANGUAGES,
        "planned_languages": PLANNED_LANGUAGES,
        "demo_mode": ai_explanation.DEMO_MODE,
        "safety_disclaimer": SAFETY_DISCLAIMER,
        "max_upload_mb": MAX_UPLOAD_MB,
    })


@app.post("/api/analyze")
def api_analyze():
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file was included in the request."}), 400

    file = request.files["file"]
    lang = request.form.get("language", "en")
    if lang not in SUPPORTED_LANGUAGES:
        lang = "en"

    if file.filename == "":
        return jsonify({"success": False, "error": "No file was selected."}), 400
    if not _allowed_file(file.filename):
        return jsonify({
            "success": False,
            "error": "Unsupported file type. Please upload a PDF, JPG, JPEG, or PNG.",
        }), 400

    ext = file.filename.rsplit(".", 1)[1].lower()
    saved_name = f"{uuid.uuid4().hex}.{ext}"
    saved_path: Path = UPLOAD_DIR / saved_name
    file.save(saved_path)

    try:
        ocr_result = ocr.extract_text(saved_path)
        if not ocr_result.success:
            return jsonify({"success": False, "error": ocr_result.error}), 422

        rows = extraction.extract_rows(ocr_result.text)
        if not rows:
            return jsonify({
                "success": False,
                "error": (
                    "No recognizable test rows were found in this report. "
                    "Try a clearer scan, or a report with a simple table layout."
                ),
                "raw_text_preview": ocr_result.text[:800],
            }), 422

        analyzed = analysis.analyze_rows(rows)
        explanations = ai_explanation.explain_all(analyzed, lang)

        translation_warnings: list[str] = []
        tests_payload = [
            _finalize_test_payload(test, expl, lang, translation_warnings)
            for test, expl in zip(analyzed, explanations)
        ]

        localized_ocr_warnings = [
            translation.translate_ocr_warning(w, lang)
            for w in (ocr_result.warnings or [])
        ]

        return jsonify({
            "success": True,
            "language": lang,
            "demo_mode": ai_explanation.DEMO_MODE,
            "safety_notice": translation.translate_safety_notice(lang),
            "report_summary": build_report_summary(analyzed, lang),
            "ocr_warnings": localized_ocr_warnings,
            "raw_ocr_warnings": ocr_result.warnings or [],
            "translation_warnings": translation_warnings,
            "tests": tests_payload,
        })
    except Exception as exc:
        logger.exception("[MediExplain] Unexpected error in /api/analyze: %s", exc)
        return jsonify({"success": False, "error": _err_msg("analyze_server_error", lang)}), 500
    finally:
        # Uploaded file bytes are never kept longer than one request.
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            pass


@app.post("/api/translate")
def api_translate():
    """
    Translates already-analyzed report rows into a new language without
    re-uploading the file or repeating OCR/analysis.
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": _err_msg("invalid_test_row", "en")}), 400

    lang = payload.get("language", "en")
    if not isinstance(lang, str) or lang not in SUPPORTED_LANGUAGES:
        return jsonify({"success": False, "error": _err_msg("unsupported_lang", "en")}), 400

    raw_tests = payload.get("tests")
    if not isinstance(raw_tests, list) or not raw_tests:
        return jsonify({"success": False, "error": _err_msg("no_tests", lang)}), 400

    try:
        analyzed_tests: list[AnalyzedTest] = []
        for item in raw_tests:
            if not isinstance(item, dict) or not str(item.get("test_name", "")).strip():
                return jsonify({"success": False, "error": _err_msg("invalid_test_row", lang)}), 400
            analyzed_tests.append(AnalyzedTest(
                test_name=str(item.get("test_name", "")),
                value=str(item.get("value", "")),
                unit=str(item.get("unit", "")),
                reference_low=str(item.get("reference_low", "")),
                reference_high=str(item.get("reference_high", "")),
                reference_text=str(item.get("reference_text", "")),
                status=str(item.get("status", "Unable to determine")),
            ))

        explanations = ai_explanation.explain_all(analyzed_tests, lang)

        translation_warnings: list[str] = []
        translated_tests = [
            _finalize_test_payload(test, expl, lang, translation_warnings)
            for test, expl in zip(analyzed_tests, explanations)
        ]

        raw_warnings = payload.get("raw_ocr_warnings") or payload.get("ocr_warnings") or []
        if not isinstance(raw_warnings, list):
            raw_warnings = []
        localized_ocr_warnings = [
            translation.translate_ocr_warning(str(w), lang)
            for w in raw_warnings if w
        ]

        return jsonify({
            "success": True,
            "language": lang,
            "demo_mode": ai_explanation.DEMO_MODE,
            "safety_notice": translation.translate_safety_notice(lang),
            "report_summary": build_report_summary(analyzed_tests, lang),
            "ocr_warnings": localized_ocr_warnings,
            "raw_ocr_warnings": raw_warnings,
            "translation_warnings": translation_warnings,
            "tests": translated_tests,
        })
    except Exception as exc:
        logger.exception("[MediExplain] Unexpected error in /api/translate: %s", exc)
        return jsonify({"success": False, "error": _err_msg("translate_server_error", lang)}), 500


@app.post("/api/tts")
def api_tts():
    """
    Generates or returns cached TTS audio on demand when the user clicks Listen.
    """
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "Invalid request payload."}), 400

    lang = payload.get("language", "en")
    if not isinstance(lang, str) or lang not in SUPPORTED_LANGUAGES:
        lang = "en"

    text = str(payload.get("text", "")).strip()
    if not text:
        return jsonify({"success": False, "error": "No text provided."}), 400

    try:
        tts_result = text_to_speech.synthesize(text, lang)
        return jsonify({
            "success": tts_result.success,
            "language": lang,
            "audio_file": tts_result.audio_file,
            "audio_url": f"/outputs/{tts_result.audio_file}" if tts_result.audio_file else None,
            "cached": tts_result.cached,
            "error": tts_result.error,
        })
    except Exception as exc:
        logger.exception("[MediExplain] Unexpected error in /api/tts: %s", exc)
        return jsonify({"success": False, "error": _err_msg("tts_server_error", lang)}), 500


@app.get("/outputs/<path:filename>")
def serve_audio(filename: str):
    return send_from_directory(OUTPUT_DIR, filename)


@app.post("/api/reports")
def api_save_report():
    payload = request.get_json(force=True)
    report_id = db.save_report(payload.get("language", "en"), payload.get("summary", {}))
    return jsonify({"success": True, "id": report_id})


@app.get("/api/reports")
def api_list_reports():
    return jsonify({"success": True, "reports": db.list_reports()})


@app.get("/api/reports/<int:report_id>")
def api_get_report(report_id: int):
    report = db.get_report(report_id)
    if not report:
        return jsonify({"success": False, "error": "Report not found."}), 404
    return jsonify({"success": True, "report": report})


@app.delete("/api/reports/<int:report_id>")
def api_delete_report(report_id: int):
    deleted = db.delete_report(report_id)
    return jsonify({"success": deleted})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
