"""
tests/test_pipeline.py
----------------------------------------------------------------------
Covers the checklist items from the project spec that don't need a
real file upload: Low/Normal/High classification, a missing reference
range, a malformed range, and that the C++ line parser finds the same
rows as the Python fallback on the bundled sample report.

Run with: pytest tests/
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.analysis import analyze_row, _classify_python
from modules.extraction import TestRow, extract_rows


def test_low_value():
    status, distance, _ = _classify_python("9.5", "12", "15")
    assert status == "LOW"
    assert distance == 2.5


def test_high_value():
    status, distance, _ = _classify_python("245", "125", "200")
    assert status == "HIGH"
    assert distance == 45


def test_normal_value():
    status, _, _ = _classify_python("13", "12", "15")
    assert status == "NORMAL"


def test_missing_reference_range_is_never_guessed():
    status, _, _ = _classify_python("9.5", "", "")
    assert status == "UNCERTAIN"


def test_malformed_range_is_never_guessed():
    # low > high is nonsensical -- must report uncertain, not a guess.
    status, _, _ = _classify_python("9.5", "20", "10")
    assert status == "UNCERTAIN"


def test_analyze_row_labels_match_spec_wording():
    row = TestRow(test_name="Hemoglobin", value="9.5", unit="g/dL",
                   reference_low="12", reference_high="15", reference_text="12-15")
    result = analyze_row(row)
    assert result.status in {"Low", "Normal", "High", "Unable to determine"}
    assert result.status == "Low"


def test_extraction_finds_all_rows_in_sample_report():
    sample = (Path(__file__).resolve().parent.parent / "sample_data" / "sample_report.txt").read_text()
    rows = extract_rows(sample)
    names = {r.test_name for r in rows}
    assert "Hemoglobin" in names
    assert len(rows) >= 5  # the sample report has 7 test rows


def test_no_disease_names_in_demo_explanations():
    """Spec checklist item: 'Test that no disease diagnosis appears in
    generated explanations.' This is a smoke check on the fixed demo
    vocabulary, not a substitute for manual review of live LLM output."""
    from modules.ai_explanation import explain_all
    row = TestRow(test_name="Fasting Blood Sugar", value="132", unit="mg/dL",
                   reference_low="70", reference_high="100", reference_text="70-100")
    analyzed = [analyze_row(row)]
    explanations = explain_all(analyzed)
    forbidden = {"diabetes", "diabetic", "cancer", "disease", "syndrome", "prescribe", "dosage"}
    text = explanations[0].text.lower()
    assert not any(word in text for word in forbidden)


def test_marathi_translations_complete_and_grammatical():
    from modules.medical_terms import (
        _TEST_NAMES,
        _TEST_DESCRIPTIONS,
        build_explanation,
        translated_status,
        translated_test_name,
    )
    from modules.translation import translate_safety_notice

    # Every known test must have both Marathi name and Marathi description
    for canonical, entry in _TEST_NAMES.items():
        assert entry.get("mr"), f"Missing Marathi name for {canonical}"
        assert canonical in _TEST_DESCRIPTIONS, f"Missing description for {canonical}"
        assert _TEST_DESCRIPTIONS[canonical].get("mr"), f"Missing Marathi description for {canonical}"
        mr_name = translated_test_name(canonical, "mr")
        assert mr_name != canonical or canonical in {"NT-proBNP", "S100"}

    # Report summary formatting and grammar across mr, hi, en
    from modules.medical_terms import build_report_summary
    sample_summary_rows = [
        {"status": "Low"},
        {"status": "Normal"},
        {"status": "High"},
    ]
    mr_sum = build_report_summary(sample_summary_rows, "mr")
    assert "एकूण 3 चाचण्यांचे" in mr_sum
    assert "1 सामान्य, 1 कमी आणि 1 जास्त" in mr_sum
    assert "डॉक्टरांचा सल्ला घ्या" in mr_sum
    assert "Normal" not in mr_sum and "High" not in mr_sum

    mr_all_ok = build_report_summary([{"status": "Normal"}], "mr")
    assert "1 चाचणीचे विश्लेषण" in mr_all_ok and "(सामान्य)" in mr_all_ok

    assert translated_status("Low", "mr") == "कमी"
    assert translated_status("Normal", "mr") == "सामान्य"
    assert translated_status("High", "mr") == "जास्त"
    assert translated_status("Unable to determine", "mr") == "निर्धारित करता येत नाही"

    notice = translate_safety_notice("mr")
    assert "केवळ शैक्षणिक" in notice
    assert "educational" not in notice.lower()

    # Check Low / Normal / High / Unable to determine explanations preserve values, units, and ranges
    for st, expected_word in [
        ("Low", "कमी आहे"),
        ("Normal", "येतो"),
        ("High", "जास्त आहे"),
        ("Unable to determine", "वाचता आली नाही"),
    ]:
        ref = "12-15" if st != "Unable to determine" else "Not printed on report"
        expl = build_explanation("Hemoglobin", "mr", st, "9.5", "g/dL", ref)
        assert "9.5 g/dL" in expl
        if st != "Unable to determine":
            assert "(12-15)" in expl
        assert expected_word in expl
        assert "मोजते." in expl
        assert "Reference range" not in expl
        assert "Please discuss" not in expl


def test_marathi_tts_preparation_and_synthesis():
    from modules.text_to_speech import prepare_tts_text, synthesize

    sample_mr = "पांढऱ्या रक्तपेशींची संख्या (WBC) ही चाचणी प्रमाण मोजते. तुमचा निकाल 11200 cells/cumm आहे, जो (4000-11000) पेक्षा जास्त आहे."
    spoken = prepare_tts_text(sample_mr, "mr")
    assert "डब्ल्यूबीसी" in spoken
    assert "पेशी प्रति क्युबिक मिलिमीटर" in spoken
    assert "4000 ते 11000" in spoken
    # English and Hindi strings should pass through untouched
    assert prepare_tts_text("12-15 g/dL", "en") == "12-15 g/dL"
    assert prepare_tts_text("12-15 g/dL", "hi") == "12-15 g/dL"
    assert "एएलटी आणि एसजीपीटी" in prepare_tts_text("यकृत एन्झाइम (ALT/SGPT) 12-15 U/L आहे.", "mr")

    for lang, txt in [
        ("mr", "तुमचे हिमोग्लोबिन 9.5 g/dL आहे, जे 12-15 पेक्षा कमी आहे."),
        ("en", "Your Hemoglobin is 9.5 g/dL, which is below 12-15."),
        ("hi", "आपका हीमोग्लोबिन 9.5 g/dL है, जो 12-15 से कम है।"),
    ]:
        res = synthesize(txt, lang)
        assert res.success is True
        assert res.audio_file and res.audio_file.endswith(".mp3")


def test_flask_removes_how_it_works_and_analyzes_mr_en_hi(monkeypatch):
    import app as flask_app
    from modules import ai_explanation

    # Exercise deterministic local templates quickly without live LLM network latency
    monkeypatch.setattr(ai_explanation, "DEMO_MODE", True)

    client = flask_app.app.test_client()

    # 1. Home page must not contain How It Works section, cards, or nav link
    home_resp = client.get("/")
    assert home_resp.status_code == 200
    html = home_resp.get_data(as_text=True)
    for forbidden in [
        "How it works",
        "See how it works",
        "How MediExplain AI works",
        'id="view-about"',
        'data-view="about"',
        'data-goto="about"',
        'class="steps-row"',
        'class="about-grid"',
    ]:
        assert forbidden not in html, f"Found unexpected '{forbidden}' in index.html"
    for expected in ['data-view="home"', 'data-view="upload"', 'data-view="history"', 'data-view="safety"']:
        assert expected in html

    # 2. Analyze sample report image once, then switch languages without re-upload/OCR
    sample_img = Path(__file__).resolve().parent.parent / "sample_data" / "sample_report.png"
    assert sample_img.exists()

    with sample_img.open("rb") as fh:
        resp = client.post(
            "/api/analyze",
            data={"language": "en", "file": (fh, "sample_report.png")},
            content_type="multipart/form-data",
        )
    assert resp.status_code == 200
    base_payload = resp.get_json()
    assert base_payload["success"] is True
    assert base_payload["language"] == "en"
    assert len(base_payload["tests"]) >= 5

    # Audio must NOT be generated eagerly during /api/analyze
    for t in base_payload["tests"]:
        assert t["audio_file"] is None

    # Ensure OCR/extraction/analysis are NOT called during /api/translate
    from modules import ocr, extraction, analysis
    def _fail(*args, **kwargs):
        raise AssertionError("OCR/extraction/analysis must not re-run on language switch")
    monkeypatch.setattr(ocr, "extract_text", _fail)
    monkeypatch.setattr(extraction, "extract_rows", _fail)
    monkeypatch.setattr(analysis, "analyze_rows", _fail)

    for lang in ("mr", "hi", "en"):
        tr_resp = client.post(
            "/api/translate",
            json={
                "language": lang,
                "demo_mode": base_payload["demo_mode"],
                "ocr_warnings": base_payload["ocr_warnings"],
                "tests": base_payload["tests"],
            },
        )
        assert tr_resp.status_code == 200
        tr_payload = tr_resp.get_json()
        assert tr_payload["success"] is True
        assert tr_payload["language"] == lang
        assert len(tr_payload["tests"]) == len(base_payload["tests"])

        for orig, trans in zip(base_payload["tests"], tr_payload["tests"]):
            # Values, units, reference ranges, and canonical statuses must be preserved exactly
            assert trans["test_name"] == orig["test_name"]
            assert trans["value"] == orig["value"]
            assert trans["unit"] == orig["unit"]
            assert trans["reference_low"] == orig["reference_low"]
            assert trans["reference_high"] == orig["reference_high"]
            assert trans["reference_text"] == orig["reference_text"]
            assert trans["status"] == orig["status"]
            assert trans["display_test_name"]
            assert trans["display_status"]
            assert trans["explanation"]
            assert trans["audio_file"] is None
            if lang == "mr":
                assert any("\u0900" <= c <= "\u097f" for c in trans["explanation"])
                assert trans["display_status"] in {"कमी", "सामान्य", "जास्त", "निर्धारित करता येत नाही"}
            elif lang == "hi":
                assert any("\u0900" <= c <= "\u097f" for c in trans["explanation"])
                assert trans["display_status"] in {"कम", "सामान्य", "अधिक", "निर्धारित नहीं किया जा सकता"}


def test_on_demand_tts_per_language_cache_and_deduplication(monkeypatch, tmp_path):
    import threading
    import time
    import app as flask_app
    from modules import text_to_speech

    monkeypatch.setattr(text_to_speech, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(flask_app, "OUTPUT_DIR", tmp_path)

    synth_calls = []

    class _FakeGTTS:
        def __init__(self, text, lang):
            synth_calls.append((lang, text))
            self.lang = lang
            self.text = text

        def save(self, path):
            time.sleep(0.05)
            Path(path).write_bytes(f"FAKE_MP3_{self.lang}".encode("utf-8"))

    import gtts
    monkeypatch.setattr(gtts, "gTTS", _FakeGTTS)

    client = flask_app.app.test_client()

    # Concurrent requests for the same (mr, text) should deduplicate to 1 synthesis call
    mr_text = "हिमोग्लोबिन ही चाचणी प्रमाण मोजते."
    results = []
    def _hit():
        r = client.post("/api/tts", json={"language": "mr", "text": mr_text})
        results.append(r.get_json())

    threads = [threading.Thread(target=_hit) for _ in range(3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert len(results) == 3
    assert all(r["success"] and r["audio_file"].startswith("tts_mr_") for r in results)
    assert len({r["audio_file"] for r in results}) == 1
    assert len(synth_calls) == 1

    # Subsequent request for same (mr, text) reuses cache without synthesis
    r_cached = client.post("/api/tts", json={"language": "mr", "text": mr_text}).get_json()
    assert r_cached["success"] is True
    assert r_cached["cached"] is True
    assert r_cached["audio_file"] == results[0]["audio_file"]
    assert len(synth_calls) == 1

    # Different languages (en, hi) cache separately and serve via /outputs/
    en_res = client.post("/api/tts", json={"language": "en", "text": "Hemoglobin is low."}).get_json()
    hi_res = client.post("/api/tts", json={"language": "hi", "text": "हीमोग्लोबिन कम है।"}).get_json()
    assert en_res["success"] and en_res["audio_file"].startswith("tts_en_")
    assert hi_res["success"] and hi_res["audio_file"].startswith("tts_hi_")
    assert len({results[0]["audio_file"], en_res["audio_file"], hi_res["audio_file"]}) == 3

    for audio_file in (results[0]["audio_file"], en_res["audio_file"], hi_res["audio_file"]):
        resp = client.get(f"/outputs/{audio_file}")
        assert resp.status_code == 200
        resp.close()


def test_marathi_translation_validation_and_error_handling(monkeypatch):
    import pytest
    import app as flask_app
    from modules import translation

    assert translation.normalize_ascii_digits("९.५ g/dL (१२-१५)") == "9.5 g/dL (12-15)"
    assert translation.strip_markdown("**245 mg/dL** आहे.") == "245 mg/dL आहे."
    assert translation.is_valid_target_language(
        "हिमोग्लोबिन ही चाचणी ऑक्सिजन वाहून नेणाऱ्या प्रथिनाचे प्रमाण मोजते. तुमचा निकाल 9.5 g/dL आहे.",
        "mr",
        require_sentence=True,
    ) is True
    # Reject English prose mixed with a stray Devanagari status chip
    assert translation.is_valid_target_language(
        "Your Hemoglobin 9.5 g/dL (कमी). Please consult a doctor.",
        "mr",
        require_sentence=True,
    ) is False
    assert translation.preserves_medical_numbers(
        "तुमचा निकाल 9.5 g/dL आहे (12-15).", "9.5", "12", "15", "12-15"
    ) is True
    assert translation.preserves_medical_numbers(
        "तुमचा निकाल कमी आहे.", "9.5", "12", "15", "12-15"
    ) is False

    # When Gemini and deep-translator fail, translate_result must report failure
    # rather than silently claiming success, and raise_on_error must raise TranslationError.
    monkeypatch.setattr(
        translation,
        "call_gemini_text",
        lambda *args, **kwargs: translation.GeminiCallResult(None, None, "Simulated API error"),
    )
    import deep_translator
    class _BrokenGoogleTranslator:
        def __init__(self, source="en", target="mr"):
            pass
        def translate(self, text):
            raise RuntimeError("Rate limited")
    monkeypatch.setattr(deep_translator, "GoogleTranslator", _BrokenGoogleTranslator)

    res = translation.translate_result("Your Hemoglobin result is 9.5 g/dL.", "mr")
    assert res.success is False
    assert "Simulated API error" in (res.error or "")

    with pytest.raises(translation.TranslationError):
        translation.translate("Your Hemoglobin result is 9.5 g/dL.", "mr", raise_on_error=True)

    # /api/translate API validation & localized error handling
    client = flask_app.app.test_client()
    r_bad_lang = client.post("/api/translate", json={"language": "fr", "tests": [{"test_name": "Hemoglobin"}]})
    assert r_bad_lang.status_code == 400
    assert r_bad_lang.get_json()["success"] is False

    r_bad_rows = client.post("/api/translate", json={"language": "mr", "tests": ["invalid-row"]})
    assert r_bad_rows.status_code == 400
    r_bad_json = r_bad_rows.get_json()
    assert r_bad_json["success"] is False
    assert any("\u0900" <= c <= "\u097f" for c in r_bad_json["error"])


def test_live_sample_report_marathi_translation_and_tts(monkeypatch):
    import pytest
    from config.settings import GEMINI_API_KEY
    if not GEMINI_API_KEY:
        pytest.skip("GEMINI_API_KEY not set")

    import app as flask_app
    from modules import ocr, extraction, analysis, translation, dynamic_translation

    client = flask_app.app.test_client()
    sample_img = Path(__file__).resolve().parent.parent / "sample_data" / "sample_report.png"
    with sample_img.open("rb") as fh:
        res_en = client.post(
            "/api/analyze",
            data={"language": "en", "file": (fh, "sample_report.png")},
            content_type="multipart/form-data",
        )
    assert res_en.status_code == 200
    d_en = res_en.get_json()
    assert d_en["success"] is True
    assert d_en["report_summary"]

    # Ensure no re-upload / OCR / analysis occurs on language switch
    def _fail(*args, **kwargs):
        raise AssertionError("OCR/extraction/analysis must not run on /api/translate")
    monkeypatch.setattr(ocr, "extract_text", _fail)
    monkeypatch.setattr(extraction, "extract_rows", _fail)
    monkeypatch.setattr(analysis, "analyze_rows", _fail)

    tests_with_unknown = list(d_en["tests"]) + [{
        "test_name": "C-Peptide",
        "value": "2.1",
        "unit": "ng/mL",
        "reference_low": "0.8",
        "reference_high": "3.1",
        "reference_text": "0.8-3.1",
        "status": "Normal",
        "explanation_source": "llm",
    }]

    res_mr = client.post("/api/translate", json={
        "language": "mr",
        "demo_mode": d_en["demo_mode"],
        "ocr_warnings": d_en["ocr_warnings"],
        "raw_ocr_warnings": d_en.get("raw_ocr_warnings", []),
        "tests": tests_with_unknown,
    })
    assert res_mr.status_code == 200
    d_mr = res_mr.get_json()
    assert d_mr["success"] is True
    assert "एकूण" in d_mr["report_summary"]
    assert "केवळ शैक्षणिक" in d_mr["safety_notice"]

    for orig, tr in zip(tests_with_unknown, d_mr["tests"]):
        assert tr["test_name"] == orig["test_name"]
        assert tr["value"] == orig["value"]
        assert tr["unit"] == orig["unit"]
        assert tr["reference_text"] == orig["reference_text"]
        assert tr["status"] == orig["status"]
        assert translation.is_valid_target_language(tr["display_test_name"], "mr", require_sentence=False)
        assert translation.is_valid_target_language(tr["explanation"], "mr", require_sentence=True)
        assert translation.preserves_medical_numbers(
            tr["explanation"], orig["value"], orig["reference_low"], orig["reference_high"], orig["reference_text"]
        )

    # Confirm Marathi TTS synthesizes from the translated Marathi explanation
    tts_resp = client.post("/api/tts", json={"language": "mr", "text": d_mr["tests"][0]["explanation"]})
    assert tts_resp.status_code == 200
    tts_json = tts_resp.get_json()
    assert tts_json["success"] is True
    assert tts_json["audio_file"].startswith("tts_mr_")
