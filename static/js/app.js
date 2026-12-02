/* MediExplain AI — frontend application logic with full features.
 * Features: Visual Result Charts, Search Tests, PDF Summary Export,
 * Report Comparison, User History, Listen to Full Report. */

(() => {
  const CONFIG = window.MEDIEXPLAIN_CONFIG || { languages: { en: "English" }, demoMode: true };
  let currentLang = "en";
  let selectedFile = null;
  let lastResults = null;
  let _reportTranslations = {};
  let _inflightTranslate = {};
  let _translateSeq = 0;
  let _resultsFilter = "all";
  let _resultsSearchQuery = "";

  // ---------------------------------------------------------------- router
  const views = document.querySelectorAll(".view");
  const navButtons = document.querySelectorAll("#nav-links button");

  function goto(viewName) {
    if (viewName !== "results") {
      _stopActiveTest();
      stopFullSpeech();
    }
    views.forEach(v => v.classList.toggle("active", v.id === `view-${viewName}`));
    navButtons.forEach(b => b.classList.toggle("active", b.dataset.view === viewName));
    window.scrollTo({ top: 0, behavior: "smooth" });

    if (viewName === "history") {
      loadHistory();
    }
  }

  document.querySelectorAll("[data-goto]").forEach(el => {
    el.addEventListener("click", () => goto(el.dataset.goto));
  });
  navButtons.forEach(b => b.addEventListener("click", () => goto(b.dataset.view)));

  let _lastComparisonPair = null;

  function parseJsonResponse(res) {
    return res.text().then(raw => {
      let data = null;
      if (raw) {
        try {
          data = JSON.parse(raw);
        } catch (e) {
          data = null;
        }
      }
      if (!res.ok) {
        const msg = (data && data.error) ? data.error : `Server error (HTTP ${res.status})`;
        const err = new Error(msg);
        err.data = data;
        throw err;
      }
      if (!data) {
        throw new Error("Invalid server response.");
      }
      return data;
    });
  }

  function formatReportDate(lang, dateInput) {
    const dt = dateInput ? new Date(dateInput) : new Date();
    const locale = lang === "mr" ? "mr-IN-u-nu-latn" : lang === "hi" ? "hi-IN-u-nu-latn" : undefined;
    try {
      return dt.toLocaleString(locale);
    } catch (e) {
      return dt.toLocaleString();
    }
  }

  // ------------------------------------------------------------ language
  function setLanguage(lang, opts = {}) {
    if (!lang) return;
    currentLang = lang;
    document.querySelectorAll("#lang-pill button").forEach(b => b.classList.toggle("active", b.dataset.lang === lang));
    document.querySelectorAll("#upload-lang-row .chip[data-lang]").forEach(b => b.classList.toggle("active", b.dataset.lang === lang));

    if (!opts.skipSwitch && lastResults) {
      const resultsView = document.getElementById("view-results");
      if (resultsView && resultsView.classList.contains("active")) {
        switchResultsLanguage(lang);
      }
    }
    if (!opts.skipSwitch) {
      const histView = document.getElementById("view-history");
      if (histView && histView.classList.contains("active")) {
        loadHistory();
      }
      const compView = document.getElementById("view-comparison");
      if (compView && compView.classList.contains("active") && _lastComparisonPair) {
        const pair = { ..._lastComparisonPair };
        pair.curr = { ...pair.curr, language: lang };
        renderComparison(pair.curr, pair.old);
      }
    }
  }
  document.querySelectorAll("#lang-pill button").forEach(b => b.addEventListener("click", () => setLanguage(b.dataset.lang)));
  document.querySelectorAll("#upload-lang-row .chip[data-lang]").forEach(b => b.addEventListener("click", () => setLanguage(b.dataset.lang)));

  async function switchResultsLanguage(targetLang) {
    if (!lastResults || !lastResults.tests) return;

    // Stop any speech playing or preparing in the previous language
    _stopActiveTest();
    stopFullSpeech();

    const errBanner = document.getElementById("translate-error-holder");
    if (errBanner) errBanner.innerHTML = "";

    const cached = _reportTranslations[targetLang];
    if (cached) {
      lastResults = cached;
      renderResults(lastResults);
      return;
    }

    const seq = ++_translateSeq;
    let promise = _inflightTranslate[targetLang];
    if (!promise) {
      promise = fetch("/api/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          language: targetLang,
          demo_mode: lastResults.demo_mode,
          ocr_warnings: lastResults.ocr_warnings || [],
          raw_ocr_warnings: lastResults.raw_ocr_warnings || lastResults.ocr_warnings || [],
          tests: lastResults.tests,
        }),
      })
        .then(parseJsonResponse)
        .then(resp => {
          if (resp && resp.success) {
            _reportTranslations[targetLang] = resp;
            return { ok: true, data: resp };
          }
          return { ok: false, error: (resp && resp.error) || uiText(targetLang).translateFailed() };
        })
        .catch(err => {
          console.error("[MediExplain] Language switch failed:", err);
          return { ok: false, error: err.message || uiText(targetLang).translateFailed() };
        })
        .finally(() => {
          delete _inflightTranslate[targetLang];
        });
      _inflightTranslate[targetLang] = promise;
    }

    const holder = document.getElementById("results-holder");
    if (holder) holder.style.opacity = "0.65";

    const outcome = await promise;
    if (holder && seq === _translateSeq) holder.style.opacity = "1";
    if (!outcome || !outcome.ok) {
      if (seq === _translateSeq) {
        const fallbackLang = lastResults.language || "en";
        setLanguage(fallbackLang, { skipSwitch: true });
        const box = document.getElementById("translate-error-holder");
        if (box) {
          const msg = (outcome && outcome.error) || uiText(targetLang).translateFailed();
          box.innerHTML = `<div class="error-box" role="alert">${msg}</div>`;
        }
      }
      return;
    }
    if (seq !== _translateSeq || currentLang !== targetLang) return;

    lastResults = outcome.data;
    renderResults(lastResults);
  }

  // ------------------------------------------------------- hero animation
  const HERO_FRAMES = [
    { jargon: "Hemoglobin  9.5 g/dL   Ref 12–15", status: "low", statusLabel: "Low", text: "Your hemoglobin is a little below the range printed on your report. Worth discussing with your doctor." },
    { jargon: "हिमोग्लोबिन  9.5 g/dL   संदर्भ 12–15", status: "low", statusLabel: "कमी", text: "तुमचे हिमोग्लोबिन अहवालातील संदर्भ श्रेणीपेक्षा थोडे कमी आहे. कृपया डॉक्टरांशी चर्चा करा." },
    { jargon: "हीमोग्लोबिन  9.5 g/dL   संदर्भ 12–15", status: "low", statusLabel: "कम", text: "आपका हीमोग्लोबिन रिपोर्ट पर छपी सीमा से थोड़ा कम है। डॉक्टर से चर्चा करें।" },
  ];
  let heroIndex = 0;
  function cycleHero() {
    const el = HERO_FRAMES[heroIndex];
    const jargonEl = document.getElementById("hero-jargon");
    const plainEl = document.getElementById("hero-plain-text");
    const chipEl = document.querySelector("#hero-plain .status-chip");
    if (!jargonEl) return;
    jargonEl.style.opacity = 0;
    plainEl.style.opacity = 0;
    setTimeout(() => {
      jargonEl.textContent = el.jargon;
      plainEl.textContent = el.text;
      chipEl.className = `status-chip ${el.status}`;
      chipEl.innerHTML = `<span class="dot"></span> ${el.statusLabel}`;
      jargonEl.style.opacity = 1;
      plainEl.style.opacity = 1;
    }, 260);
    heroIndex = (heroIndex + 1) % HERO_FRAMES.length;
  }
  document.querySelectorAll(".transform-line, .transform-plain").forEach(el => {
    el.style.transition = "opacity 260ms ease";
  });
  setInterval(cycleHero, 3600);

  // --------------------------------------------------------------- upload
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const chipHolder = document.getElementById("file-chip-holder");
  const analyzeBtn = document.getElementById("analyze-btn");
  const errorHolder = document.getElementById("upload-error-holder");

  function formatSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function setFile(file) {
    selectedFile = file;
    errorHolder.innerHTML = "";
    if (!file) {
      chipHolder.innerHTML = "";
      analyzeBtn.disabled = true;
      return;
    }
    const ext = file.name.split(".").pop().toLowerCase();
    if (!["pdf", "jpg", "jpeg", "png"].includes(ext)) {
      errorHolder.innerHTML = `<div class="error-box">Unsupported file type ".${ext}". Please upload a PDF, JPG, JPEG, or PNG.</div>`;
      selectedFile = null;
      analyzeBtn.disabled = true;
      return;
    }
    chipHolder.innerHTML = `
      <div class="file-chip">
        <div class="meta">
          <div class="name">${file.name}</div>
          <div class="size">${formatSize(file.size)}</div>
        </div>
        <button id="remove-file">Remove</button>
      </div>`;
    document.getElementById("remove-file").addEventListener("click", () => { setFile(null); fileInput.value = ""; });
    analyzeBtn.disabled = false;
  }

  if (dropzone) {
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") fileInput.click(); });
    fileInput.addEventListener("change", () => setFile(fileInput.files[0] || null));

    ["dragover", "dragenter"].forEach(evt =>
      dropzone.addEventListener(evt, e => { e.preventDefault(); dropzone.classList.add("drag-over"); })
    );
    ["dragleave", "drop"].forEach(evt =>
      dropzone.addEventListener(evt, e => { e.preventDefault(); dropzone.classList.remove("drag-over"); })
    );
    dropzone.addEventListener("drop", e => {
      const file = e.dataTransfer.files[0];
      if (file) setFile(file);
    });
  }

  // ------------------------------------------------------------ processing
  const PIPELINE_STEPS = [
    ["Uploading", "Sending your file securely"],
    ["OCR", "Reading the text on the report"],
    ["Extracting", "Finding test names, values and ranges"],
    ["Comparing", "Checking each value against its reference range"],
    ["Explaining", "Writing a plain-language explanation"],
    ["Translating", "Converting to your selected language"],
    ["Preparing voice", "Getting the Listen buttons ready"],
  ];

  function renderStepper(activeIndex, done) {
    const list = document.getElementById("stepper-list");
    if (!list) return;
    list.innerHTML = PIPELINE_STEPS.map(([title, desc], i) => {
      let cls = "";
      if (done) cls = "done";
      else if (i < activeIndex) cls = "done";
      else if (i === activeIndex) cls = "active";
      const dotContent = cls === "done" ? "✓" : (i + 1);
      return `<div class="stepper-item ${cls}">
        <div class="stepper-dot">${dotContent}</div>
        <div class="stepper-label"><strong>${title}</strong><span>${desc}</span></div>
      </div>`;
    }).join("");
  }

  let stepperTimer = null;
  function startStepperAnimation() {
    let i = 0;
    renderStepper(0, false);
    // Advance every 300 ms — fast enough that all 7 steps finish in
    // ~2 s, well before any real API response arrives.
    stepperTimer = setInterval(() => {
      i = Math.min(i + 1, PIPELINE_STEPS.length - 1);
      renderStepper(i, false);
    }, 300);
  }
  function stopStepperAnimation() {
    clearInterval(stepperTimer);
    stepperTimer = null;
    renderStepper(PIPELINE_STEPS.length, true); // mark all steps done
  }

  // ---------------------------------------------------------------- analyze
  if (analyzeBtn) {
    analyzeBtn.addEventListener("click", async () => {
      if (!selectedFile) return;
      goto("processing");
      startStepperAnimation();

      const formData = new FormData();
      formData.append("file", selectedFile);
      formData.append("language", currentLang);

      let data;
      try {
        const res = await fetch("/api/analyze", { method: "POST", body: formData });
        data = await parseJsonResponse(res);
      } catch (err) {
        stopStepperAnimation();
        setTimeout(() => {
          goto("upload");
          errorHolder.innerHTML = `<div class="error-box">${err.message || "Could not analyze this report."}</div>`;
        }, 200);
        return;
      }

      // Always stop the stepper and navigate — never leave the user stuck.
      stopStepperAnimation();

      if (!data.success) {
        setTimeout(() => {
          goto("upload");
          errorHolder.innerHTML = `<div class="error-box">${data.error || "Something went wrong analyzing this report."}</div>`;
        }, 200);
        return;
      }

      lastResults = data;
      _reportTranslations = { [data.language || currentLang]: data };
      _inflightTranslate = {};
      _resultsFilter = "all";
      _resultsSearchQuery = "";
      // Short pause so the user sees all steps marked "done", then switch.
      // renderResults is wrapped in try/catch — any JS error in rendering
      // still shows the results view so the user is never left on the
      // processing screen.
      setTimeout(() => {
        try {
          renderResults(data);
        } catch (renderErr) {
          console.error("[MediExplain] renderResults error:", renderErr);
        }
        goto("results");
      }, 350);
    });
  }

  // ================================================================
  //  UI LOCALIZATION FOR REPORT RESULTS, SPEECH, SUMMARY & PDF
  // ================================================================

  const UI_STRINGS = {
    en: {
      langDisplay: "English",
      reportAnalyzed: "Report analyzed",
      explainedIn: "Explained in",
      demoMode: "Demo mode",
      listen: "🔊 Listen",
      preparingAudio: "⏳ Preparing audio...",
      pause: "⏸ Pause",
      resume: "▶ Resume",
      stop: "⏹ Stop",
      listenFull: "🔊 Listen to Full Report",
      clickFull: "Click to play entire audio summary",
      playingFull: "Playing full report…",
      pausedFull: "Paused — click Resume to continue",
      searchPlaceholder: "Search for a test (e.g., Hemoglobin, Glucose, WBC)...",
      noMatching: q => `No matching tests found for "${q}".`,
      all: "All",
      low: "Low",
      normal: "Normal",
      high: "High",
      normalRange: "Normal Range",
      notPrinted: "Not printed on report",
      thTestName: "Test Name",
      thResult: "Result",
      thUnit: "Unit",
      thRangeGauge: "Visual Range Gauge",
      thStatus: "Status",
      thVoice: "Voice",
      saveReport: "💾 Save Report to History",
      saving: "Saving…",
      saved: "✓ Saved to History",
      downloadPdf: "📑 Download PDF Summary",
      compareReport: "📈 Compare Report",
      uploadAnother: "Upload another",
      pdfTitle: "MediExplain AI — Lab Report Summary",
      pdfGenerated: "Generated",
      pdfLanguage: "Language",
      pdfSafety: "Safety Notice",
      pdfRefRange: "Ref Range",
      pdfExplanation: "Plain Language Explanation",
      pdfFooter: "MediExplain AI — Multilingual Medical Report Simplifier. Educational reference only.",
      fullSpeechIntro: n => `MediExplain AI. Total tests: ${n}.`,
      valueLabel: "Value",
      compTitle: "📈 Report Comparison",
      compSubtitle: (c, o) => `Comparing Current Analysis (${c}) vs. Previous Report (${o})`,
      compBack: "← Back to Results",
      compOlder: d => `Older Report (${d})`,
      compCurrent: d => `Current Report (${d})`,
      compTrend: "Change / Trend",
      compNoChange: "No Change",
      compImproved: "Improved 🟢",
      compAttention: "Attention 🔴",
      compNew: "New Test 🆕",
      reportSummaryFallback: tests => {
        const n = tests.length;
        const lo = tests.filter(t => t.status === "Low").length;
        const ok = tests.filter(t => t.status === "Normal").length;
        const hi = tests.filter(t => t.status === "High").length;
        return `Analyzed ${n} ${n === 1 ? "test" : "tests"}: ${ok} Normal, ${lo} Low, ${hi} High. Please discuss out-of-range results with a qualified healthcare professional.`;
      },
      translateFailed: () => "Could not switch report language right now. Please try again.",
      ttsUnsupported: "Voice playback isn't supported in this browser.",
      saveFailed: "Could not save report.",
      noHistoryToCompare: "No previous saved reports found in history to compare with. Please save at least one past report first.",
      compareFetchError: "Could not fetch saved history for comparison.",
      modalCompareTitle: "📈 Compare with an Older Report",
      modalCompareDesc: "Select a saved past report from your history to compare side-by-side:",
      modalCancel: "Cancel",
      histTests: n => `${n} Tests`,
      histLow: n => `${n} Low`,
      histNorm: n => `${n} Normal`,
      histHigh: n => `${n} High`,
      histLang: "Language",
      histView: "👁️ View",
      histCompare: "📈 Compare",
      histDelete: "🗑️ Delete",
      histDeleteConfirm: "Are you sure you want to delete this saved report?",
      histLoading: "Loading saved reports…",
      histEmptyTitle: "No saved reports yet",
      histEmptyDesc: 'When you analyze a lab report, click "Save Report to History" to store it securely for future reference and trend comparison.',
      histEmptyBtn: "Analyze your first report",
    },
    mr: {
      langDisplay: "मराठी",
      reportAnalyzed: "अहवाल विश्लेषण पूर्ण",
      explainedIn: "स्पष्टीकरणाची भाषा:",
      demoMode: "टेम्पलेट मोड",
      listen: "🔊 ऐका",
      preparingAudio: "⏳ ऑडिओ तयार होत आहे...",
      pause: "⏸ थांबवा",
      resume: "▶ पुन्हा सुरू करा",
      stop: "⏹ बंद करा",
      listenFull: "🔊 संपूर्ण अहवाल ऐका",
      clickFull: "संपूर्ण अहवाल ऐकण्यासाठी येथे क्लिक करा",
      playingFull: "संपूर्ण अहवालाचे वाचन सुरू आहे…",
      pausedFull: "थांबवले आहे — पुढे ऐकण्यासाठी 'पुन्हा सुरू करा' दाबा",
      searchPlaceholder: "चाचणी शोधा (उदा. हिमोग्लोबिन, साखर, कोलेस्टेरॉल)...",
      noMatching: q => `"${q}" साठी कोणतीही चाचणी आढळली नाही.`,
      all: "सर्व",
      low: "कमी",
      normal: "सामान्य",
      high: "जास्त",
      normalRange: "सामान्य श्रेणी",
      notPrinted: "अहवालावर दिलेली नाही",
      thTestName: "चाचणीचे नाव",
      thResult: "निकाल",
      thUnit: "एकक",
      thRangeGauge: "संदर्भ श्रेणी दर्शक",
      thStatus: "स्थिती",
      thVoice: "आवाज",
      saveReport: "💾 अहवाल इतिहासात जतन करा",
      saving: "जतन करत आहे…",
      saved: "✓ इतिहासात जतन झाले",
      downloadPdf: "📑 PDF सारांश डाउनलोड करा",
      compareReport: "📈 अहवाल तुलना करा",
      uploadAnother: "दुसरा अहवाल अपलोड करा",
      pdfTitle: "MediExplain AI — प्रयोगशाळा अहवाल सारांश",
      pdfGenerated: "तयार केलेली वेळ",
      pdfLanguage: "भाषा",
      pdfSafety: "सुरक्षा सूचना",
      pdfRefRange: "संदर्भ श्रेणी",
      pdfExplanation: "सोप्या मराठीतील स्पष्टीकरण",
      pdfFooter: "MediExplain AI — बहुभाषिक वैद्यकीय अहवाल स्पष्टीकरण. केवळ शैक्षणिक माहितीसाठी.",
      fullSpeechIntro: n => `मेडीएक्सप्लेन एआय. एकूण चाचण्या: ${n}.`,
      valueLabel: "मूल्य",
      compTitle: "📈 अहवाल तुलना",
      compSubtitle: (c, o) => `सध्याचा अहवाल (${c}) आणि मागील अहवाल (${o}) यांची तुलना`,
      compBack: "← निकालांवर परत जा",
      compOlder: d => `मागील अहवाल (${d})`,
      compCurrent: d => `सध्याचा अहवाल (${d})`,
      compTrend: "बदल / कल",
      compNoChange: "बदल नाही",
      compImproved: "सुधारणा 🟢",
      compAttention: "लक्ष आवश्यक 🔴",
      compNew: "नवीन चाचणी 🆕",
      reportSummaryFallback: tests => {
        const n = tests.length;
        const lo = tests.filter(t => t.status === "Low").length;
        const ok = tests.filter(t => t.status === "Normal").length;
        const hi = tests.filter(t => t.status === "High").length;
        return `या अहवालात एकूण ${n} ${n === 1 ? "चाचणीचे" : "चाचण्यांचे"} विश्लेषण केले आहे: ${ok} सामान्य, ${lo} कमी, ${hi} जास्त. कृपया संदर्भ श्रेणीबाहेरील निकालांबद्दल पात्र डॉक्टरांचा सल्ला घ्या.`;
      },
      translateFailed: () => "सध्या मराठी भाषांतर करताना अडचण आली. कृपया पुन्हा प्रयत्न करा.",
      ttsUnsupported: "या ब्राउझरमध्ये आवाज प्लेबॅक उपलब्ध नाही.",
      saveFailed: "अहवाल जतन करता आला नाही.",
      noHistoryToCompare: "तुलना करण्यासाठी इतिहासात जतन केलेला मागील अहवाल आढळला नाही. कृपया आधी किमान एक अहवाल जतन करा.",
      compareFetchError: "तुलनेसाठी जतन केलेला इतिहास आणता आला नाही.",
      modalCompareTitle: "📈 मागील अहवालाशी तुलना करा",
      modalCompareDesc: "जवळून तुलना करण्यासाठी इतिहासातील एक मागील अहवाल निवडा:",
      modalCancel: "रद्द करा",
      histTests: n => `${n} चाचण्या`,
      histLow: n => `${n} कमी`,
      histNorm: n => `${n} सामान्य`,
      histHigh: n => `${n} जास्त`,
      histLang: "भाषा",
      histView: "👁️ पहा",
      histCompare: "📈 तुलना करा",
      histDelete: "🗑️ हटवा",
      histDeleteConfirm: "तुम्हाला हा जतन केलेला अहवाल नक्की हटवायचा आहे का?",
      histLoading: "जतन केलेले अहवाल लोड होत आहेत…",
      histEmptyTitle: "अद्याप कोणतेही अहवाल जतन केलेले नाहीत",
      histEmptyDesc: "अहवालाचे विश्लेषण केल्यानंतर, भविष्यातील संदर्भासाठी आणि तुलनेसाठी 'अहवाल इतिहासात जतन करा' वर क्लिक करा.",
      histEmptyBtn: "पहिला अहवाल तपासा",
    },
    hi: {
      langDisplay: "हिन्दी",
      reportAnalyzed: "रिपोर्ट विश्लेषण पूर्ण",
      explainedIn: "भाषा:",
      demoMode: "डेमो मोड",
      listen: "🔊 सुनें",
      preparingAudio: "⏳ ऑडियो तैयार हो रहा है...",
      pause: "⏸ रोकें",
      resume: "▶ फिर से चलाएँ",
      stop: "⏹ बंद करें",
      listenFull: "🔊 पूरी रिपोर्ट सुनें",
      clickFull: "पूरी रिपोर्ट का ऑडियो सुनने के लिए क्लिक करें",
      playingFull: "पूरी रिपोर्ट चल रही है…",
      pausedFull: "रोका गया — जारी रखने के लिए 'फिर से चलाएँ' दबाएँ",
      searchPlaceholder: "जाँच खोजें (जैसे हीमोग्लोबिन, शुगर, WBC)...",
      noMatching: q => `"${q}" के लिए कोई जाँच नहीं मिली।`,
      all: "सभी",
      low: "कम",
      normal: "सामान्य",
      high: "अधिक",
      normalRange: "सामान्य सीमा",
      notPrinted: "रिपोर्ट पर नहीं छपी",
      thTestName: "जाँच का नाम",
      thResult: "परिणाम",
      thUnit: "इकाई",
      thRangeGauge: "संदर्भ सीमा गेज",
      thStatus: "स्थिति",
      thVoice: "आवाज़",
      saveReport: "💾 रिपोर्ट इतिहास में सहेजें",
      saving: "सहेजा जा रहा है…",
      saved: "✓ इतिहास में सहेजा गया",
      downloadPdf: "📑 PDF सारांश डाउनलोड करें",
      compareReport: "📈 रिपोर्ट तुलना करें",
      uploadAnother: "दूसरी रिपोर्ट अपलोड करें",
      pdfTitle: "MediExplain AI — प्रयोगशाला रिपोर्ट सारांश",
      pdfGenerated: "बनाया गया",
      pdfLanguage: "भाषा",
      pdfSafety: "सुरक्षा सूचना",
      pdfRefRange: "संदर्भ सीमा",
      pdfExplanation: "सरल भाषा में स्पष्टीकरण",
      pdfFooter: "MediExplain AI — बहुभाषी चिकित्सा रिपोर्ट सरलक। केवल शैक्षिक संदर्भ के लिए।",
      fullSpeechIntro: n => `मेडीएक्सप्लेन एआई. कुल जाँच: ${n}.`,
      valueLabel: "मान",
      compTitle: "📈 रिपोर्ट तुलना",
      compSubtitle: (c, o) => `वर्तमान विश्लेषण (${c}) बनाम पिछली रिपोर्ट (${o})`,
      compBack: "← परिणामों पर वापस जाएँ",
      compOlder: d => `पिछली रिपोर्ट (${d})`,
      compCurrent: d => `वर्तमान रिपोर्ट (${d})`,
      compTrend: "बदलाव / रुझान",
      compNoChange: "कोई बदलाव नहीं",
      compImproved: "सुधार 🟢",
      compAttention: "ध्यान दें 🔴",
      compNew: "नई जाँच 🆕",
      reportSummaryFallback: tests => {
        const n = tests.length;
        const lo = tests.filter(t => t.status === "Low").length;
        const ok = tests.filter(t => t.status === "Normal").length;
        const hi = tests.filter(t => t.status === "High").length;
        return `इस रिपोर्ट में कुल ${n} जाँचों का विश्लेषण किया गया है: ${ok} सामान्य, ${lo} कम, ${hi} अधिक। कृपया सीमा से बाहर के परिणामों के लिए योग्य डॉक्टर से चर्चा करें।`;
      },
      translateFailed: () => "इस समय भाषा बदलते समय समस्या आई। कृपया पुनः प्रयास करें।",
      ttsUnsupported: "इस ब्राउज़र में वॉइस प्लेबैक समर्थित नहीं है।",
      saveFailed: "रिपोर्ट सहेजी नहीं जा सकी।",
      noHistoryToCompare: "तुलना के लिए इतिहास में कोई पिछली रिपोर्ट नहीं मिली। कृपया पहले कम से कम एक रिपोर्ट सहेजें।",
      compareFetchError: "तुलना के लिए इतिहास प्राप्त नहीं हो सका।",
      modalCompareTitle: "📈 पिछली रिपोर्ट से तुलना करें",
      modalCompareDesc: "साथ-साथ तुलना करने के लिए इतिहास से एक रिपोर्ट चुनें:",
      modalCancel: "रद्द करें",
      histTests: n => `${n} जाँच`,
      histLow: n => `${n} कम`,
      histNorm: n => `${n} सामान्य`,
      histHigh: n => `${n} अधिक`,
      histLang: "भाषा",
      histView: "👁️ देखें",
      histCompare: "📈 तुलना करें",
      histDelete: "🗑️ हटाएँ",
      histDeleteConfirm: "क्या आप वाकई इस सहेजी गई रिपोर्ट को हटाना चाहते हैं?",
      histLoading: "सहेजी गई रिपोर्ट लोड हो रही हैं…",
      histEmptyTitle: "अभी कोई सहेजी गई रिपोर्ट नहीं है",
      histEmptyDesc: "रिपोर्ट का विश्लेषण करने के बाद, भविष्य के संदर्भ और तुलना के लिए 'रिपोर्ट इतिहास में सहेजें' पर क्लिक करें।",
      histEmptyBtn: "पहली रिपोर्ट जांचें",
    },
  };

  function uiText(lang) {
    return UI_STRINGS[lang] || UI_STRINGS.en;
  }

  // ================================================================
  //  SPEECH ENGINE — voice selection, Pause/Resume/Stop
  // ================================================================

  const LANG_MAP = { en: "en-IN", mr: "mr-IN", hi: "hi-IN" };

  // Cache of loaded voices — populated eagerly and on onvoiceschanged.
  // Voice loading is NEVER awaited; it's opportunistic. If voices aren't
  // loaded when speakTest() is called, _pickVoice falls back gracefully.
  let _voices = [];
  function _loadVoices() {
    if (!("speechSynthesis" in window)) return;
    const v = window.speechSynthesis.getVoices();
    if (v.length) _voices = v; // only update if browser returned voices
  }
  if ("speechSynthesis" in window) {
    _loadVoices(); // might return [] on first call in some browsers
    window.speechSynthesis.onvoiceschanged = _loadVoices;
    // Safety timeout: if onvoiceschanged never fires (some browsers),
    // retry once after 1 second. The results page is already open by then.
    setTimeout(_loadVoices, 1000);
  }

  /**
   * Choose the best available voice for a BCP-47 lang tag.
   * Priority: exact lang match (mr-IN) → language prefix match (mr) → name match → null.
   */
  function _pickVoice(bcp47) {
    if (!_voices.length) _loadVoices();
    const target = (bcp47 || "en-IN").toLowerCase().replace("_", "-");
    const prefix = target.split("-")[0];
    const norm = v => (v.lang || "").toLowerCase().replace("_", "-");

    const exacts = _voices.filter(v => norm(v) === target);
    if (exacts.length) {
      return exacts.find(v => /google|natural|online|microsoft/i.test(v.name)) || exacts[0];
    }
    const prefixed = _voices.filter(v => norm(v) === prefix || norm(v).startsWith(`${prefix}-`));
    if (prefixed.length) {
      return prefixed.find(v => /google|natural|online|microsoft/i.test(v.name)) || prefixed[0];
    }
    if (prefix === "mr") {
      return _voices.find(v => /marathi|मराठी/i.test(v.name)) || null;
    }
    if (prefix === "hi") {
      return _voices.find(v => /hindi|हिन्दी|हिंदी/i.test(v.name)) || null;
    }
    return null;
  }

  /**
   * Prepare Marathi text for browser speechSynthesis fallback pronunciation.
   */
  function _prepareBrowserTtsText(text, lang) {
    if (lang !== "mr" || !text) return text;
    let spoken = text
      .replace(/(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)/g, "$1 ते $2")
      .replace(/—/g, ", ")
      .replace(/\bcells\/cumm\b/gi, "पेशी प्रति क्युबिक मिलिमीटर")
      .replace(/\bmillion\/cumm\b/gi, "दशलक्ष पेशी प्रति क्युबिक मिलिमीटर")
      .replace(/(^|\s)\/cumm\b/gi, "$1प्रति क्युबिक मिलिमीटर")
      .replace(/\bmg\/dL\b/g, "मिलीग्रॅम प्रति डेसिलिटर")
      .replace(/\bg\/dL\b/g, "ग्रॅम प्रति डेसिलिटर")
      .replace(/\b(?:mcg|µg|ug)\/dL\b/g, "मायक्रोग्रॅम प्रति डेसिलिटर")
      .replace(/\bng\/mL\b/g, "नॅनोग्रॅम प्रति मिलिलिटर")
      .replace(/\bpg\/mL\b/g, "पिकोग्रॅम प्रति मिलिलिटर")
      .replace(/\bmEq\/L\b/g, "मिलीइक्विव्हॅलंट प्रति लिटर")
      .replace(/\bmmol\/L\b/g, "मिलीमोल प्रति लिटर")
      .replace(/\bmIU\/L\b/g, "मिली युनिट्स प्रति लिटर")
      .replace(/\b(?:µIU|uIU)\/mL\b/g, "मायक्रो युनिट्स प्रति मिलिलिटर")
      .replace(/\bIU\/L\b/g, "आंतरराष्ट्रीय युनिट्स प्रति लिटर")
      .replace(/\bU\/L\b/g, "युनिट्स प्रति लिटर")
      .replace(/\bg\/L\b/g, "ग्रॅम प्रति लिटर")
      .replace(/\bmg\/L\b/g, "मिलीग्रॅम प्रति लिटर")
      .replace(/(\d)\s*%/g, "$1 टक्के");

    const acronyms = [
      [/\bhs-CRP\b/g, "एचएस सीआरपी"], [/\bNT-proBNP\b/g, "एनटी प्रो बीएनपी"],
      [/\bBeta-hCG\b/g, "बीटा एचसीजी"], [/\bCOVID-19\b/g, "कोविड एकोणीस"],
      [/\bD-Dimer\b/g, "डी डायमर"], [/\bHbA1c\b/g, "एचबीए वन सी"],
      [/\beGFR\b/g, "ईजीएफआर"], [/\bWBC\b/g, "डब्ल्यूबीसी"],
      [/\bRBC\b/g, "आरबीसी"], [/\bCBC\b/g, "सीबीसी"], [/\bPCV\b/g, "पीसीव्ही"],
      [/\bMCV\b/g, "एमसीव्ही"], [/\bMCHC\b/g, "एमसीएचसी"], [/\bMCH\b/g, "एमसीएच"],
      [/\bRDW\b/g, "आरडीडब्ल्यू"], [/\bMPV\b/g, "एमपीव्ही"], [/\bESR\b/g, "ईएसआर"],
      [/\bRBS\b/g, "आरबीएस"], [/\bHDL\b/g, "एचडीएल"], [/\bLDL\b/g, "एलडीएल"],
      [/\bVLDL\b/g, "व्हीएलडीएल"], [/\bALT\b/g, "एएलटी"], [/\bSGPT\b/g, "एसजीपीटी"],
      [/\bAST\b/g, "एएसटी"], [/\bSGOT\b/g, "एसजीओटी"], [/\bGGT\b/g, "जीजीटी"],
      [/\bBUN\b/g, "बीयूएन"], [/\bTSH\b/g, "टीएसएच"], [/\bCRP\b/g, "सीआरपी"],
      [/\bCPK-MB\b/g, "सीपीके एमबी"], [/\bCPK\b/g, "सीपीके"], [/\bLDH\b/g, "एलडीएच"],
      [/\bBNP\b/g, "बीएनपी"], [/\bINR\b/g, "आयएनआर"], [/\bAPTT\b/g, "एपीटीटी"],
      [/\bDNA\b/g, "डीएनए"], [/\bTIBC\b/g, "टीआयबीसी"], [/\bPSA\b/g, "पीएसए"],
      [/\bHIV\b/g, "एचआयव्ही"], [/\bHBsAg\b/g, "एचबीएसएजी"], [/\bHBsAb\b/g, "एचबीएसएबी"],
      [/\bHCV\b/g, "एचसीव्ही"], [/\bANA\b/g, "एएनए"], [/\bANCA\b/g, "एएनसीए"],
      [/\bIgG\b/g, "आयजीजी"], [/\bIgA\b/g, "आयजीए"], [/\bIgM\b/g, "आयजीएम"],
      [/\bIgE\b/g, "आयजीई"], [/\bG6PD\b/g, "जी६पीडी"], [/\bpH\b/g, "पीएच"],
      [/\bB12\b/g, "बी बारा"], [/\bB9\b/g, "बी नऊ"], [/\bT3\b/g, "टी तीन"], [/\bT4\b/g, "टी चार"],
      [/व्हिटॅमिन\s+A\b/g, "व्हिटॅमिन ए"], [/व्हिटॅमिन\s+C\b/g, "व्हिटॅमिन सी"],
      [/व्हिटॅमिन\s+D\b/g, "व्हिटॅमिन डी"], [/व्हिटॅमिन\s+E\b/g, "व्हिटॅमिन ई"],
      [/व्हिटॅमिन\s+K\b/g, "व्हिटॅमिन के"],
    ];
    for (const [re, rep] of acronyms) spoken = spoken.replace(re, rep);
    return spoken.replace(/([A-Za-z\u0900-\u097F]+)\/([A-Za-z\u0900-\u097F]+)/g, "$1 आणि $2").replace(/\s+/g, " ").trim();
  }

  // ---- On-demand TTS audio cache & request deduplication -----------------
  const _audioCache = new Map();          // `${lang}::${text}` -> audio_file
  const _inflightTtsRequests = new Map(); // `${lang}::${text}` -> Promise<string|null>

  function _ttsCacheKey(text, lang) {
    return `${lang || "en"}::${text}`;
  }

  function requestTtsAudio(text, lang) {
    const key = _ttsCacheKey(text, lang);
    if (_audioCache.has(key)) {
      return Promise.resolve(_audioCache.get(key));
    }
    if (_inflightTtsRequests.has(key)) {
      return _inflightTtsRequests.get(key);
    }

    const promise = fetch("/api/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, language: lang }),
    })
      .then(res => res.json())
      .then(resp => {
        if (resp && resp.success && resp.audio_file) {
          _audioCache.set(key, resp.audio_file);
          return resp.audio_file;
        }
        return null;
      })
      .catch(err => {
        console.warn("[MediExplain] /api/tts failed, falling back to browser TTS:", err);
        return null;
      })
      .finally(() => {
        _inflightTtsRequests.delete(key);
      });

    _inflightTtsRequests.set(key, promise);
    return promise;
  }

  // ---- Per-test speech state -------------------------------------------
  // We track one active test utterance at a time.
  let _activeSpeechBtn   = null;   // the btn wrapper element
  let _activeSpeechState = "idle"; // idle | loading | playing | paused
  let _testSpeechSeq     = 0;

  function _resetTestBtn(wrapper) {
    if (!wrapper) return;
    const t = uiText(wrapper._lang || currentLang);
    wrapper.innerHTML = `<button class="listen-btn listen-play">${t.listen}</button>`;
    const pb = wrapper.querySelector(".listen-play");
    if (pb && wrapper._clickHandler) pb.addEventListener("click", wrapper._clickHandler);
  }

  function _stopActiveTest() {
    _testSpeechSeq += 1;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    // Also stop HTML5 Audio if playing server-generated MP3
    if (_activeSpeechBtn && _activeSpeechBtn._audioEl) {
      try {
        _activeSpeechBtn._audioEl.onended = null;
        _activeSpeechBtn._audioEl.onerror = null;
        _activeSpeechBtn._audioEl.pause();
        _activeSpeechBtn._audioEl.currentTime = 0;
      } catch (e) {}
      _activeSpeechBtn._audioEl = null;
    }
    if (_activeSpeechBtn) _resetTestBtn(_activeSpeechBtn);
    _activeSpeechBtn   = null;
    _activeSpeechState = "idle";
  }

  function _setTestBtnLoading(wrapper, lang) {
    const t = uiText(lang || wrapper._lang || currentLang);
    wrapper.innerHTML = `<button class="listen-btn listen-loading" disabled aria-busy="true" title="${t.preparingAudio}">${t.preparingAudio}</button>`;
  }

  /**
   * Attach Pause/Resume/Stop controls to a button wrapper after speech starts.
   */
  function _setTestBtnPlaying(wrapper, lang) {
    const t = uiText(lang || wrapper._lang || currentLang);
    wrapper.innerHTML = `
      <button class="listen-btn listen-pause">${t.pause}</button>
      <button class="listen-btn listen-stop">${t.stop}</button>
    `;
    wrapper.querySelector(".listen-pause").addEventListener("click", () => {
      if (_activeSpeechState === "playing") {
        if (wrapper._audioEl) {
          wrapper._audioEl.pause();
        } else if ("speechSynthesis" in window) {
          window.speechSynthesis.pause();
        }
        _activeSpeechState = "paused";
        _setTestBtnPaused(wrapper, lang);
      }
    });
    wrapper.querySelector(".listen-stop").addEventListener("click", _stopActiveTest);
  }

  function _setTestBtnPaused(wrapper, lang) {
    const t = uiText(lang || wrapper._lang || currentLang);
    wrapper.innerHTML = `
      <button class="listen-btn listen-resume">${t.resume}</button>
      <button class="listen-btn listen-stop">${t.stop}</button>
    `;
    wrapper.querySelector(".listen-resume").addEventListener("click", () => {
      if (_activeSpeechState === "paused") {
        if (wrapper._audioEl) {
          wrapper._audioEl.play();
        } else if ("speechSynthesis" in window) {
          window.speechSynthesis.resume();
        }
        _activeSpeechState = "playing";
        _setTestBtnPlaying(wrapper, lang);
      }
    });
    wrapper.querySelector(".listen-stop").addEventListener("click", _stopActiveTest);
  }

  function _playCachedAudioForTest(audioFile, text, lang, wrapper, seq) {
    if (seq !== _testSpeechSeq || _activeSpeechBtn !== wrapper) return;

    const audio = new Audio(`/outputs/${audioFile}`);
    wrapper._audioEl = audio;
    _activeSpeechState = "playing";
    _setTestBtnPlaying(wrapper, lang);

    audio.onended = () => {
      if (_activeSpeechBtn === wrapper && seq === _testSpeechSeq) {
        wrapper._audioEl = null;
        _activeSpeechState = "idle";
        _resetTestBtn(wrapper);
        _activeSpeechBtn = null;
      }
    };
    audio.onerror = () => {
      console.warn("[MediExplain] Server audio failed, falling back to browser TTS");
      wrapper._audioEl = null;
      if (_activeSpeechBtn === wrapper && seq === _testSpeechSeq) {
        _speakWithBrowser(text, lang, wrapper);
      }
    };

    audio.play().catch(() => {
      wrapper._audioEl = null;
      if (_activeSpeechBtn === wrapper && seq === _testSpeechSeq) {
        _speakWithBrowser(text, lang, wrapper);
      }
    });
  }

  /**
   * Speak text for an individual test.
   * Generates audio on demand when Listen is clicked, caches per language,
   * prevents duplicate requests, and reuses cached audio immediately.
   * @param {string} text  - translated explanation text
   * @param {string} lang  - en / hi / mr
   * @param {Element} wrapper - the .listen-btn-wrapper element
   * @param {string|null} existingAudioFile - previously cached audio filename, if any
   */
  function speakTest(text, lang, wrapper, existingAudioFile) {
    // Prevent duplicate requests if already generating on this button
    if (_activeSpeechBtn === wrapper && _activeSpeechState === "loading") {
      return;
    }

    const cacheKey = _ttsCacheKey(text, lang);
    if (existingAudioFile && !_audioCache.has(cacheKey)) {
      _audioCache.set(cacheKey, existingAudioFile);
    }

    // Stop any currently playing/loading speech (per-test or full report) first
    stopFullSpeech();
    _stopActiveTest();

    const seq = ++_testSpeechSeq;
    wrapper._lang    = lang;
    _activeSpeechBtn = wrapper;

    // ── 1. Reuse per-language cache immediately without regenerating ──
    const cachedFile = _audioCache.get(cacheKey);
    if (cachedFile) {
      _playCachedAudioForTest(cachedFile, text, lang, wrapper, seq);
      return;
    }

    // ── 2. Generate on demand via /api/tts with "Preparing audio..." state ──
    _activeSpeechState = "loading";
    _setTestBtnLoading(wrapper, lang);

    requestTtsAudio(text, lang).then(audioFile => {
      if (seq !== _testSpeechSeq || _activeSpeechBtn !== wrapper || _activeSpeechState !== "loading") {
        return;
      }
      if (audioFile) {
        _playCachedAudioForTest(audioFile, text, lang, wrapper, seq);
      } else {
        _activeSpeechState = "playing";
        _setTestBtnPlaying(wrapper, lang);
        _speakWithBrowser(text, lang, wrapper);
      }
    });
  }

  /**
   * Internal: speak using browser speechSynthesis API.
   */
  function _speakWithBrowser(text, lang, wrapper) {
    if (!("speechSynthesis" in window)) {
      alert(uiText(lang).ttsUnsupported);
      _activeSpeechState = "idle";
      _resetTestBtn(wrapper);
      _activeSpeechBtn = null;
      return;
    }

    const bcp47  = LANG_MAP[lang] || "en-IN";
    const utter  = new SpeechSynthesisUtterance(_prepareBrowserTtsText(text, lang));
    const voice  = _pickVoice(bcp47);
    utter.lang   = (voice && voice.lang) ? voice.lang : bcp47;
    utter.rate   = 0.92;
    if (voice) utter.voice = voice;

    utter.onend = utter.onerror = () => {
      if (_activeSpeechBtn === wrapper) {
        _activeSpeechState = "idle";
        _resetTestBtn(wrapper);
        _activeSpeechBtn = null;
      }
    };
    window.speechSynthesis.speak(utter);
  }

  // ---- Full-report speech state ----------------------------------------
  let _fullSpeechState = "idle"; // idle | loading | playing | paused
  let _fullSpeechLang  = "en";
  let _fullAudioEl     = null;
  let _fullSessionId   = 0;

  function _updateFullSpeechUI() {
    const playBtn  = document.getElementById("full-speech-play");
    const pauseBtn = document.getElementById("full-speech-pause");
    const stopBtn  = document.getElementById("full-speech-stop");
    const statusEl = document.getElementById("full-speech-status");
    if (!playBtn) return;

    const t = uiText(_fullSpeechLang);
    if (_fullSpeechState === "idle") {
      playBtn.style.display  = "";
      playBtn.disabled       = false;
      pauseBtn.style.display = "none";
      stopBtn.style.display  = "none";
      playBtn.innerHTML = t.listenFull;
      stopBtn.innerHTML = t.stop;
      if (statusEl) statusEl.textContent = t.clickFull;
    } else if (_fullSpeechState === "loading") {
      playBtn.style.display  = "";
      playBtn.disabled       = true;
      pauseBtn.style.display = "none";
      stopBtn.style.display  = "";
      playBtn.innerHTML = t.preparingAudio;
      stopBtn.innerHTML = t.stop;
      if (statusEl) statusEl.textContent = t.preparingAudio;
    } else if (_fullSpeechState === "playing") {
      playBtn.style.display  = "none";
      playBtn.disabled       = false;
      pauseBtn.style.display = "";
      stopBtn.style.display  = "";
      pauseBtn.innerHTML = t.pause;
      stopBtn.innerHTML  = t.stop;
      if (statusEl) statusEl.textContent = t.playingFull;
    } else if (_fullSpeechState === "paused") {
      playBtn.style.display  = "none";
      playBtn.disabled       = false;
      pauseBtn.style.display = "";
      stopBtn.style.display  = "";
      pauseBtn.innerHTML = t.resume;
      stopBtn.innerHTML  = t.stop;
      if (statusEl) statusEl.textContent = t.pausedFull;
    }
  }

  function stopFullSpeech() {
    _fullSessionId += 1;
    if (_fullAudioEl) {
      try {
        _fullAudioEl.onended = null;
        _fullAudioEl.onerror = null;
        _fullAudioEl.pause();
        _fullAudioEl.currentTime = 0;
      } catch (e) {}
      _fullAudioEl = null;
    }
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    _fullSpeechState = "idle";
    _updateFullSpeechUI();
  }

  function _bindFullSpeechButtons(data) {
    const playBtn  = document.getElementById("full-speech-play");
    const pauseBtn = document.getElementById("full-speech-pause");
    const stopBtn  = document.getElementById("full-speech-stop");
    if (!playBtn) return;

    _fullSpeechLang = data.language || "en";
    const t = uiText(_fullSpeechLang);
    const summaryText = data.report_summary || t.reportSummaryFallback(data.tests || []);
    const speechItems = [
      ...(summaryText ? [{ explanation: summaryText, audio_file: null }] : []),
      ...(data.tests || []),
    ];

    function playTestItemAt(idx, sessionId) {
      if (sessionId !== _fullSessionId) return;
      if (idx >= speechItems.length) {
        stopFullSpeech();
        return;
      }
      const item = speechItems[idx];
      const lang = data.language || "en";
      const cacheKey = _ttsCacheKey(item.explanation, lang);
      if (item.audio_file && !_audioCache.has(cacheKey)) {
        _audioCache.set(cacheKey, item.audio_file);
      }

      function speakItemBrowser() {
        if (sessionId !== _fullSessionId) return;
        if (!("speechSynthesis" in window)) {
          stopFullSpeech();
          return;
        }
        _fullSpeechState = "playing";
        _updateFullSpeechUI();
        const bcp47 = LANG_MAP[lang] || "en-IN";
        const voice = _pickVoice(bcp47);
        const rawLine = item.explanation;
        const utter = new SpeechSynthesisUtterance(_prepareBrowserTtsText(rawLine, lang));
        utter.lang = (voice && voice.lang) ? voice.lang : bcp47;
        utter.rate = 0.92;
        if (voice) utter.voice = voice;

        utter.onend = () => {
          if (sessionId === _fullSessionId && _fullSpeechState === "playing") {
            playTestItemAt(idx + 1, sessionId);
          }
        };
        utter.onerror = () => {
          if (sessionId === _fullSessionId) stopFullSpeech();
        };
        window.speechSynthesis.speak(utter);
      }

      function playAudioFile(audioFile) {
        if (sessionId !== _fullSessionId) return;
        _fullSpeechState = "playing";
        _updateFullSpeechUI();
        const audio = new Audio(`/outputs/${audioFile}`);
        _fullAudioEl = audio;
        audio.onended = () => {
          _fullAudioEl = null;
          if (sessionId === _fullSessionId && _fullSpeechState === "playing") {
            playTestItemAt(idx + 1, sessionId);
          }
        };
        audio.onerror = () => {
          _fullAudioEl = null;
          speakItemBrowser();
        };
        audio.play().catch(() => {
          _fullAudioEl = null;
          speakItemBrowser();
        });
      }

      const cachedFile = _audioCache.get(cacheKey);
      if (cachedFile) {
        playAudioFile(cachedFile);
        return;
      }

      _fullSpeechState = "loading";
      _updateFullSpeechUI();
      requestTtsAudio(item.explanation, lang).then(audioFile => {
        if (sessionId !== _fullSessionId) return;
        if (audioFile) {
          playAudioFile(audioFile);
        } else {
          speakItemBrowser();
        }
      });
    }

    playBtn.addEventListener("click", () => {
      if (_fullSpeechState === "loading") return;
      _stopActiveTest();
      stopFullSpeech();

      if (!data.tests || !data.tests.length) return;

      _fullSpeechLang  = data.language || "en";
      _fullSpeechState = "loading";
      _updateFullSpeechUI();
      const sessionId  = _fullSessionId;
      playTestItemAt(0, sessionId);
    });

    pauseBtn.addEventListener("click", () => {
      if (_fullSpeechState === "playing") {
        if (_fullAudioEl) {
          _fullAudioEl.pause();
        } else if ("speechSynthesis" in window) {
          window.speechSynthesis.pause();
        }
        _fullSpeechState = "paused";
        _updateFullSpeechUI();
      } else if (_fullSpeechState === "paused") {
        if (_fullAudioEl) {
          _fullAudioEl.play();
        } else if ("speechSynthesis" in window) {
          window.speechSynthesis.resume();
        }
        _fullSpeechState = "playing";
        _updateFullSpeechUI();
      }
    });

    stopBtn.addEventListener("click", stopFullSpeech);
  }

  // ------------------------------------------------ Feature 1: Visual Result Charts
  function statusClass(status) {
    return { "Low": "low", "Normal": "normal", "High": "high" }[status] || "uncertain";
  }

  function renderVisualChart(test, lang = "en") {
    const val = parseFloat(test.value);
    const low = parseFloat(test.reference_low);
    const high = parseFloat(test.reference_high);
    const st = statusClass(test.status);
    const ui = uiText(lang);

    let posPercent = 50;
    const hasNumericBounds = !isNaN(val) && !isNaN(low) && !isNaN(high) && low < high;

    if (hasNumericBounds) {
      if (val < low) {
        posPercent = Math.max(5, Math.min(30, (val / low) * 30));
      } else if (val >= low && val <= high) {
        posPercent = 33 + Math.min(34, ((val - low) / (high - low)) * 34);
      } else {
        const overflow = (val - high) / (high || 1);
        posPercent = 67 + Math.min(28, Math.max(5, overflow * 25));
      }
    } else {
      if (st === "low") posPercent = 16.5;
      else if (st === "normal") posPercent = 50;
      else if (st === "high") posPercent = 83.5;
      else posPercent = 50;
    }

    const lowLabel = test.reference_low ? `< ${test.reference_low}` : ui.low;
    const rangeLabel = test.reference_low && test.reference_high ? `${test.reference_low} – ${test.reference_high} ${test.unit || ''}` : ui.normalRange;
    const highLabel = test.reference_high ? `> ${test.reference_high}` : ui.high;
    const dispStatus = test.display_status || test.status;

    return `
      <div class="visual-chart-cell">
        <div class="chart-container">
          <div class="chart-track">
            <div class="chart-zone low ${st === 'low' ? 'active-zone' : ''}"></div>
            <div class="chart-zone normal ${st === 'normal' ? 'active-zone' : ''}"></div>
            <div class="chart-zone high ${st === 'high' ? 'active-zone' : ''}"></div>
            <div class="chart-marker-wrap" style="left: ${posPercent.toFixed(1)}%;">
              <div class="chart-pin ${st}" title="${ui.valueLabel}: ${test.value} (${dispStatus})"></div>
            </div>
          </div>
          <div class="chart-labels">
            <span>${lowLabel}</span>
            <span>${rangeLabel}</span>
            <span>${highLabel}</span>
          </div>
        </div>
      </div>
    `;
  }

  // ------------------------------------------------ Results View & Filtering
  function renderResults(data) {
    _stopActiveTest();
    stopFullSpeech();
    const holder = document.getElementById("results-holder");
    const lang = data.language || "en";
    const ui = uiText(lang);
    const now = formatReportDate(lang);
    const langName = ui.langDisplay || CONFIG.languages[lang] || lang;
    const reportSummary = data.report_summary || ui.reportSummaryFallback(data.tests || []);

    let activeFilter = _resultsFilter || "all";
    let searchQuery = _resultsSearchQuery || "";

    function filterAndRenderRows() {
      const tbody = document.getElementById("results-tbody");
      if (!tbody) return;

      const filtered = data.tests.filter(t => {
        const q = searchQuery.toLowerCase();
        const matchesSearch = !q ||
          (t.display_test_name || t.test_name).toLowerCase().includes(q) ||
          t.test_name.toLowerCase().includes(q) ||
          (t.display_status || t.status).toLowerCase().includes(q) ||
          t.status.toLowerCase().includes(q) ||
          t.value.toString().toLowerCase().includes(q) ||
          t.explanation.toLowerCase().includes(q);
        const matchesFilter = activeFilter === "all" || statusClass(t.status) === activeFilter;
        return matchesSearch && matchesFilter;
      });

      if (filtered.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding: 24px; color:var(--stone);">${ui.noMatching(searchQuery)}</td></tr>`;
        return;
      }

      tbody.innerHTML = filtered.map((t, idx) => `
        <tr class="test-row-item" data-name="${t.test_name}">
          <td><strong>${t.display_test_name || t.test_name}</strong></td>
          <td><strong>${t.value}</strong></td>
          <td>${t.unit || "—"}</td>
          <td>${renderVisualChart(t, lang)}</td>
          <td><span class="status-chip ${statusClass(t.status)}"><span class="dot"></span> ${t.display_status || t.status}</span></td>
          <td style="vertical-align: middle; text-align: right;">
            <div class="listen-btn-wrapper" data-idx="${data.tests.indexOf(t)}">
              <button class="listen-btn listen-play">${ui.listen}</button>
            </div>
          </td>
        </tr>
        <tr class="explanation-row">
          <td colspan="6">
            <div class="explanation-box">
              <p>${t.explanation}</p>
            </div>
          </td>
        </tr>
      `).join("");

      // Attach speakTest to each listen button wrapper (store handler on wrapper so _resetTestBtn preserves it)
      tbody.querySelectorAll(".listen-btn-wrapper").forEach(wrapper => {
        const idx  = Number(wrapper.dataset.idx);
        const t    = data.tests[idx];
        wrapper._lang = lang;
        wrapper._clickHandler = () => speakTest(t.explanation, lang, wrapper, t.audio_file || null);
        const btn  = wrapper.querySelector(".listen-play");
        if (btn) {
          btn.addEventListener("click", wrapper._clickHandler);
        }
      });
    }

    holder.innerHTML = `
      <div id="translate-error-holder"></div>
      <div class="summary-bar">
        <div>
          <strong>${ui.reportAnalyzed}</strong>
          <div class="meta">${now} · ${ui.explainedIn} ${langName}${data.demo_mode ? ` · ${ui.demoMode}` : ""}</div>
          <div style="margin-top:6px; font-size:0.93rem; color:var(--ink-soft); line-height:1.45;">${reportSummary}</div>
        </div>
        <div class="disclaimer">${data.safety_notice}</div>
      </div>

      ${data.ocr_warnings && data.ocr_warnings.length ? `<div class="error-box">${data.ocr_warnings.join(" ")}</div>` : ""}

      <!-- Full Report Speech Controls -->
      <div class="full-speech-bar">
        <button class="btn-speech" id="full-speech-play">${ui.listenFull}</button>
        <button class="btn-speech btn-speech-pause" id="full-speech-pause" style="display:none">${ui.pause}</button>
        <button class="btn-speech btn-speech-stop"  id="full-speech-stop"  style="display:none">${ui.stop}</button>
        <span class="speech-status" id="full-speech-status">${ui.clickFull}</span>
      </div>

      <!-- Feature 2: Search Tests & Filter Toolbar -->
      <div class="results-toolbar">
        <div class="search-box">
          <span class="search-icon">🔍</span>
          <input type="text" id="test-search-input" placeholder="${ui.searchPlaceholder}" value="${searchQuery.replace(/"/g, "&quot;")}">
        </div>
        <div class="filter-pills" id="filter-pills-container">
          <button class="filter-pill ${activeFilter === 'all' ? 'active' : ''}" data-filter="all">${ui.all} (${data.tests.length})</button>
          <button class="filter-pill ${activeFilter === 'low' ? 'active' : ''}" data-filter="low">${ui.low} (${data.tests.filter(t => statusClass(t.status)==='low').length})</button>
          <button class="filter-pill ${activeFilter === 'normal' ? 'active' : ''}" data-filter="normal">${ui.normal} (${data.tests.filter(t => statusClass(t.status)==='normal').length})</button>
          <button class="filter-pill ${activeFilter === 'high' ? 'active' : ''}" data-filter="high">${ui.high} (${data.tests.filter(t => statusClass(t.status)==='high').length})</button>
        </div>
      </div>

      <!-- Feature 1: Visual Result Table -->
      <table class="results-table">
        <thead>
          <tr>
            <th>${ui.thTestName}</th>
            <th>${ui.thResult}</th>
            <th>${ui.thUnit}</th>
            <th>${ui.thRangeGauge}</th>
            <th>${ui.thStatus}</th>
            <th style="text-align: right;">${ui.thVoice}</th>
          </tr>
        </thead>
        <tbody id="results-tbody"></tbody>
      </table>

      <!-- Action Buttons -->
      <div class="results-actions">
        <button class="btn btn-primary" id="save-report-btn">${ui.saveReport}</button>
        <button class="btn btn-ghost" id="download-pdf-btn">${ui.downloadPdf}</button>
        <button class="btn btn-ghost" id="compare-report-btn">${ui.compareReport}</button>
        <button class="btn btn-ghost" id="analyze-another">${ui.uploadAnother}</button>
      </div>
      <div id="save-status-holder" style="margin-top: 10px;"></div>
    `;

    filterAndRenderRows();
    _bindFullSpeechButtons(data);

    // Event listeners for Toolbar
    const searchInput = document.getElementById("test-search-input");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        searchQuery = e.target.value.trim();
        _resultsSearchQuery = searchQuery;
        filterAndRenderRows();
      });
    }

    document.querySelectorAll("#filter-pills-container .filter-pill").forEach(pill => {
      pill.addEventListener("click", () => {
        document.querySelectorAll("#filter-pills-container .filter-pill").forEach(p => p.classList.remove("active"));
        pill.classList.add("active");
        activeFilter = pill.dataset.filter;
        _resultsFilter = activeFilter;
        filterAndRenderRows();
      });
    });

    // Save to History
    document.getElementById("save-report-btn").addEventListener("click", async () => {
      const btn = document.getElementById("save-report-btn");
      btn.disabled = true;
      btn.textContent = ui.saving;
      try {
        const res = await fetch("/api/reports", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ language: data.language, summary: data })
        });
        const resp = await res.json();
        if (resp.success) {
          btn.textContent = ui.saved;
          btn.style.background = "var(--teal)";
          btn.style.color = "#fff";
        } else {
          btn.disabled = false;
          btn.textContent = ui.saveReport;
          alert(resp.error || ui.saveFailed);
        }
      } catch (err) {
        btn.disabled = false;
        btn.textContent = ui.saveReport;
        alert(`${ui.saveFailed} (${err.message})`);
      }
    });

    // Feature 3: Download PDF
    document.getElementById("download-pdf-btn").addEventListener("click", () => downloadPDFSummary(data));

    // Feature 4: Compare Report
    document.getElementById("compare-report-btn").addEventListener("click", async () => {
      try {
        const res = await fetch("/api/reports");
        const resp = await res.json();
        if (resp.success && resp.reports.length > 0) {
          showComparisonSelectionModal(data, resp.reports);
        } else {
          alert(ui.noHistoryToCompare);
        }
      } catch (e) {
        alert(ui.compareFetchError);
      }
    });

    document.getElementById("analyze-another").addEventListener("click", () => {
      _stopActiveTest();
      stopFullSpeech();
      setFile(null); if (fileInput) fileInput.value = "";
      goto("upload");
    });
  }

  // ------------------------------------------------ Feature 3: Download PDF Summary
  function downloadPDFSummary(data) {
    const lang = data.language || "en";
    const ui = uiText(lang);
    const langName = ui.langDisplay || CONFIG.languages[lang] || lang;
    const now = formatReportDate(lang);
    const reportSummary = data.report_summary || ui.reportSummaryFallback(data.tests || []);

    // Create a styled temporary HTML container for PDF rendering
    const container = document.createElement("div");
    container.style.position = "absolute";
    container.style.left = "-9999px";
    container.style.top = "0";
    container.style.width = "780px";
    container.style.padding = "30px";
    container.style.background = "#ffffff";
    container.style.color = "#16233F";
    container.style.fontFamily = "'Noto Sans Devanagari', 'Inter', -apple-system, sans-serif";

    container.innerHTML = `
      <div style="border-bottom: 2px solid #E2992F; padding-bottom: 12px; margin-bottom: 16px;">
        <h1 style="font-family: 'Fraunces', Georgia, serif; font-size: 22px; color: #16233F; margin: 0 0 6px 0;">${ui.pdfTitle}</h1>
        <div style="font-size: 13px; color: #6E6858;">
          ${ui.pdfGenerated}: ${now} | ${ui.pdfLanguage}: ${langName}
        </div>
        <div style="margin-top: 8px; font-size: 13px; color: #16233F; line-height: 1.45;">
          ${reportSummary}
        </div>
        <div style="margin-top: 10px; padding: 10px 12px; background: #FBEAE6; border-left: 3px solid #BC4A3C; color: #BC4A3C; font-size: 12px; border-radius: 4px; line-height: 1.4;">
          <strong>${ui.pdfSafety}:</strong> ${data.safety_notice}
        </div>
      </div>

      <table style="width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 14px;">
        <thead>
          <tr style="background: #E2992F; color: #ffffff;">
            <th style="padding: 10px; text-align: left; width: 20%; font-weight: bold;">${ui.thTestName}</th>
            <th style="padding: 10px; text-align: left; width: 14%; font-weight: bold;">${ui.thResult}</th>
            <th style="padding: 10px; text-align: left; width: 16%; font-weight: bold;">${ui.pdfRefRange}</th>
            <th style="padding: 10px; text-align: left; width: 12%; font-weight: bold;">${ui.thStatus}</th>
            <th style="padding: 10px; text-align: left; font-weight: bold;">${ui.pdfExplanation}</th>
          </tr>
        </thead>
        <tbody>
          ${data.tests.map(t => {
            let stBg = '#E3F2EA', stCol = '#2B7A5B';
            if (t.status === 'Low') { stBg = '#E8EFF9'; stCol = '#2F5FA0'; }
            else if (t.status === 'High') { stBg = '#FBEAE6'; stCol = '#BC4A3C'; }
            else if (t.status === 'Unable to determine') { stBg = '#FBEEDA'; stCol = '#B87415'; }
            const refText = (t.reference_text === "Not printed on report" && lang !== "en")
              ? ui.notPrinted
              : (t.reference_text || ui.notPrinted);

            return `
              <tr style="border-bottom: 1px solid #E4DECF;">
                <td style="padding: 10px; font-weight: bold; vertical-align: top; color: #16233F;">${t.display_test_name || t.test_name}</td>
                <td style="padding: 10px; vertical-align: top;">${t.value} ${t.unit || ''}</td>
                <td style="padding: 10px; vertical-align: top; color: #6E6858;">${refText}</td>
                <td style="padding: 10px; vertical-align: top;">
                  <span style="display:inline-block; padding: 3px 8px; border-radius: 12px; background: ${stBg}; color: ${stCol}; font-weight: bold; font-size: 11px;">
                    ${t.display_status || t.status}
                  </span>
                </td>
                <td style="padding: 10px; vertical-align: top; line-height: 1.45; color: #3E4A63;">${t.explanation}</td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>

      <div style="margin-top: 24px; padding-top: 12px; border-top: 1px solid #E4DECF; font-size: 11px; color: #6E6858; text-align: center;">
        ${ui.pdfFooter}
      </div>
    `;

    document.body.appendChild(container);

    if (window.html2pdf) {
      const opt = {
        margin:       8,
        filename:     `MediExplain-Summary-${data.language}-${new Date().toISOString().slice(0,10)}.pdf`,
        image:        { type: 'jpeg', quality: 0.98 },
        html2canvas:  { scale: 2, useCORS: true, logging: false },
        jsPDF:        { unit: 'mm', format: 'a4', orientation: 'portrait' }
      };

      window.html2pdf().set(opt).from(container).save().then(() => {
        if (container.parentNode) container.parentNode.removeChild(container);
      }).catch(err => {
        console.error("html2pdf failed, printing:", err);
        if (container.parentNode) container.parentNode.removeChild(container);
        window.print();
      });
    } else {
      if (container.parentNode) container.parentNode.removeChild(container);
      window.print();
    }
  }

  // ------------------------------------------------ Feature 5: User History
  async function loadHistory() {
    const holder = document.getElementById("history-holder");
    if (!holder) return;
    const ui = uiText(currentLang);

    holder.innerHTML = `<div style="text-align:center; padding: 40px;"><span class="spin"></span> ${ui.histLoading}</div>`;

    try {
      const res = await fetch("/api/reports");
      const data = await res.json();

      if (!data.success || !data.reports || data.reports.length === 0) {
        holder.innerHTML = `
          <div class="panel" style="text-align:center; padding: 48px 24px;">
            <div style="font-size: 2.4rem; margin-bottom: 12px;">📁</div>
            <h3>${ui.histEmptyTitle}</h3>
            <p style="color:var(--ink-soft); max-width:40ch; margin:8px auto 20px;">
              ${ui.histEmptyDesc}
            </p>
            <button class="btn btn-primary" data-goto="upload">${ui.histEmptyBtn}</button>
          </div>
        `;
        holder.querySelectorAll("[data-goto]").forEach(el => el.addEventListener("click", () => goto(el.dataset.goto)));
        return;
      }

      const cardsHtml = data.reports.map(rep => {
        const dateStr = formatReportDate(currentLang, rep.created_at);
        const tests = rep.summary && rep.summary.tests ? rep.summary.tests : [];
        const lowCnt = tests.filter(t => statusClass(t.status) === 'low').length;
        const normCnt = tests.filter(t => statusClass(t.status) === 'normal').length;
        const highCnt = tests.filter(t => statusClass(t.status) === 'high').length;
        const langUi = uiText(rep.language);
        const langName = (langUi && langUi.langDisplay) || CONFIG.languages[rep.language] || rep.language;

        return `
          <div class="history-card" data-id="${rep.id}">
            <div>
              <div class="date">${dateStr}</div>
              <div class="meta-row">
                <span class="status-chip normal">${ui.histTests(tests.length)}</span>
                <span class="status-chip low">${ui.histLow(lowCnt)}</span>
                <span class="status-chip normal">${ui.histNorm(normCnt)}</span>
                <span class="status-chip high">${ui.histHigh(highCnt)}</span>
              </div>
              <div style="margin-top: 10px; font-size: 0.85rem; color: var(--stone);">
                ${ui.histLang}: ${langName}
              </div>
            </div>
            <div class="actions">
              <button class="btn btn-primary view-report-btn" data-id="${rep.id}">${ui.histView}</button>
              <button class="btn btn-ghost compare-hist-btn" data-id="${rep.id}">${ui.histCompare}</button>
              <button class="btn btn-ghost delete-hist-btn" data-id="${rep.id}" style="color:var(--coral);">${ui.histDelete}</button>
            </div>
          </div>
        `;
      }).join("");

      holder.innerHTML = `<div class="history-grid">${cardsHtml}</div>`;

      // Event handlers
      holder.querySelectorAll(".view-report-btn").forEach(btn => {
        btn.addEventListener("click", async () => {
          const preferredLang = currentLang;
          const repId = btn.dataset.id;
          const rRes = await fetch(`/api/reports/${repId}`);
          const rData = await rRes.json();
          if (rData.success && rData.report && rData.report.summary) {
            const repSummary = rData.report.summary;
            const repLang = repSummary.language || rData.report.language || "en";
            repSummary.language = repLang;
            lastResults = repSummary;
            _reportTranslations = { [repLang]: repSummary };
            _inflightTranslate = {};
            _resultsFilter = "all";
            _resultsSearchQuery = "";
            setLanguage(repLang, { skipSwitch: true });
            renderResults(repSummary);
            goto("results");
            if (preferredLang && preferredLang !== repLang) {
              setLanguage(preferredLang);
            }
          }
        });
      });

      holder.querySelectorAll(".compare-hist-btn").forEach(btn => {
        btn.addEventListener("click", async () => {
          const repId = btn.dataset.id;
          const selectedRep = data.reports.find(r => r.id == repId);
          if (selectedRep && selectedRep.summary) {
            if (lastResults) {
              renderComparison(lastResults, selectedRep.summary);
              goto("comparison");
            } else {
              // compare against another history item
              const otherRep = data.reports.find(r => r.id != repId);
              if (otherRep && otherRep.summary) {
                renderComparison(selectedRep.summary, otherRep.summary);
                goto("comparison");
              } else {
                alert(ui.noHistoryToCompare);
              }
            }
          }
        });
      });

      holder.querySelectorAll(".delete-hist-btn").forEach(btn => {
        btn.addEventListener("click", async () => {
          if (!confirm(ui.histDeleteConfirm)) return;
          const repId = btn.dataset.id;
          await fetch(`/api/reports/${repId}`, { method: "DELETE" });
          loadHistory();
        });
      });

    } catch (err) {
      holder.innerHTML = `<div class="error-box">${err.message}</div>`;
    }
  }

  // ------------------------------------------------ Feature 4: Report Comparison
  function showComparisonSelectionModal(currentData, reports) {
    const lang = currentData.language || currentLang || "en";
    const ui = uiText(lang);
    const modalHtml = `
      <div style="position:fixed; top:0; left:0; right:0; bottom:0; background:rgba(0,0,0,0.5); z-index:100; display:flex; align-items:center; justify-content:center;">
        <div class="panel" style="max-width:500px; width:90%;">
          <h3>${ui.modalCompareTitle}</h3>
          <p style="color:var(--ink-soft); font-size:0.9rem; margin-bottom:16px;">${ui.modalCompareDesc}</p>
          <div style="max-height:260px; overflow-y:auto; border:1px solid var(--line); border-radius:6px; margin-bottom:20px;">
            ${reports.map(r => {
              const rLangUi = uiText(r.language);
              const rLangName = (rLangUi && rLangUi.langDisplay) || r.language;
              return `
              <div class="select-rep-item" data-id="${r.id}" style="padding:12px; border-bottom:1px solid var(--line); cursor:pointer; font-size:0.9rem;">
                <strong>${formatReportDate(lang, r.created_at)}</strong>
                <div style="color:var(--stone); font-size:0.8rem;">${ui.histLang}: ${rLangName} · ${ui.histTests(r.summary && r.summary.tests ? r.summary.tests.length : 0)}</div>
              </div>
            `;
            }).join("")}
          </div>
          <div style="display:flex; justify-content:flex-end; gap:10px;">
            <button class="btn btn-ghost" id="close-modal-btn">${ui.modalCancel}</button>
          </div>
        </div>
      </div>
    `;

    const div = document.createElement("div");
    div.innerHTML = modalHtml;
    document.body.appendChild(div);

    div.querySelectorAll(".select-rep-item").forEach(item => {
      item.addEventListener("click", async () => {
        const repId = item.dataset.id;
        const rRes = await fetch(`/api/reports/${repId}`);
        const rData = await rRes.json();
        document.body.removeChild(div);
        if (rData.success && rData.report && rData.report.summary) {
          renderComparison(currentData, rData.report.summary);
          goto("comparison");
        }
      });
    });

    document.getElementById("close-modal-btn").addEventListener("click", () => {
      document.body.removeChild(div);
    });
  }

  function renderComparison(curr, old) {
    _lastComparisonPair = { curr, old };
    const holder = document.getElementById("comparison-holder");
    if (!holder) return;

    const lang = curr.language || currentLang || "en";
    const ui = uiText(lang);
    const currDate = formatReportDate(lang).split(",")[0];
    const oldDate = old.created_at ? formatReportDate(lang, old.created_at).split(",")[0] : (lang === "mr" ? "मागील अहवाल" : lang === "hi" ? "पिछली रिपोर्ट" : "Previous Report");

    const allNames = Array.from(new Set([
      ...curr.tests.map(t => t.test_name),
      ...old.tests.map(t => t.test_name)
    ]));

    const rowsHtml = allNames.map(name => {
      const cTest = curr.tests.find(t => t.test_name === name);
      const oTest = old.tests.find(t => t.test_name === name);
      const dispName = (cTest && cTest.display_test_name) || (oTest && oTest.display_test_name) || name;

      const cVal = cTest ? `${cTest.value} ${cTest.unit || ''}` : "—";
      const oVal = oTest ? `${oTest.value} ${oTest.unit || ''}` : "—";

      const cSt = cTest ? cTest.status : "—";
      const oSt = oTest ? oTest.status : "—";
      const cDispSt = cTest ? (cTest.display_status || cSt) : "—";
      const oDispSt = oTest ? (oTest.display_status || oSt) : "—";

      let trendBadge = `<span class="trend-chip stable">${ui.compNoChange}</span>`;
      let diffStr = "";

      if (cTest && oTest) {
        const cNum = parseFloat(cTest.value);
        const oNum = parseFloat(oTest.value);

        if (!isNaN(cNum) && !isNaN(oNum)) {
          const diff = (cNum - oNum).toFixed(1);
          const sign = diff > 0 ? "+" : "";
          diffStr = `${sign}${diff} ${cTest.unit || ''}`;

          if (oSt === "Low" && cSt === "Normal") {
            trendBadge = `<span class="trend-chip improved">${ui.compImproved}</span>`;
          } else if (oSt === "High" && cSt === "Normal") {
            trendBadge = `<span class="trend-chip improved">${ui.compImproved}</span>`;
          } else if (cSt === "Low" || cSt === "High") {
            trendBadge = `<span class="trend-chip degraded">${ui.compAttention}</span>`;
          } else {
            trendBadge = `<span class="trend-chip stable">${diffStr}</span>`;
          }
        }
      } else if (cTest && !oTest) {
        trendBadge = `<span class="trend-chip stable">${ui.compNew}</span>`;
      }

      return `
        <tr>
          <td><strong>${dispName}</strong></td>
          <td>${oVal} ${oSt !== '—' ? `<span class="status-chip ${statusClass(oSt)}" style="font-size:0.75rem;">${oDispSt}</span>` : ''}</td>
          <td>${cVal} ${cSt !== '—' ? `<span class="status-chip ${statusClass(cSt)}" style="font-size:0.75rem;">${cDispSt}</span>` : ''}</td>
          <td>${trendBadge}</td>
        </tr>
      `;
    }).join("");

    holder.innerHTML = `
      <div class="comparison-container">
        <div class="comparison-header">
          <div>
            <h2 style="font-family:var(--font-display); font-size:1.5rem;">${ui.compTitle}</h2>
            <p style="color:var(--ink-soft); font-size:0.9rem;">${ui.compSubtitle(currDate, oldDate)}</p>
          </div>
          <div>
            <button class="btn btn-ghost" id="back-to-results-btn">${ui.compBack}</button>
          </div>
        </div>

        <table class="results-table">
          <thead>
            <tr>
              <th>${ui.thTestName}</th>
              <th>${ui.compOlder(oldDate)}</th>
              <th>${ui.compCurrent(currDate)}</th>
              <th>${ui.compTrend}</th>
            </tr>
          </thead>
          <tbody>
            ${rowsHtml}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById("back-to-results-btn").addEventListener("click", () => goto("results"));
  }

})();
