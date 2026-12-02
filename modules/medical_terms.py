"""
modules/medical_terms.py
----------------------------------------------------------------------
Universal medical terminology, normalization, and translation.

Architecture (layered):
    OCR text
      → normalize_test_name()          ← fixes OCR garbage, finds canonical name
      → translated_test_name()         ← local dict first, Gemini fallback
      → build_explanation()            ← local templates first, Gemini fallback
      → TTS uses the final translated text

Local dictionary covers 80+ canonical tests across:
  Haematology, Biochemistry, Lipid Profile, LFT, KFT, Thyroid,
  Diabetes, Vitamins, Minerals, Electrolytes, Cardiac, Coagulation,
  Immunology/Serology, Urine, Hormones, Tumour Markers, Microbiology.

For any test NOT in the local dictionary, dynamic_translation.py calls
Gemini to generate translated name + full explanation on-the-fly.

IMPORTANT: This module never changes result values, units, or reference
ranges. Only labels and prose are translated.
"""

from __future__ import annotations

import re

# ─────────────────────────────────────────────────────────────────────────────
# 1.  OCR alias dictionary  (lowercase OCR variant → canonical English name)
#     Covers abbreviations, alternative spellings, OCR noise, fused words.
#     Add new entries here to expand recognition without touching any other file.
# ─────────────────────────────────────────────────────────────────────────────

_OCR_ALIASES: dict[str, str] = {

    # ── Haematology ──────────────────────────────────────────────────────────
    # Hemoglobin
    "hemoglobin":                 "Hemoglobin",
    "haemoglobin":                "Hemoglobin",
    "hb":                         "Hemoglobin",
    "hgb":                        "Hemoglobin",
    "hgb.":                       "Hemoglobin",
    "hb.":                        "Hemoglobin",

    # Platelet Count
    "platelet count":             "Platelet Count",
    "plateletcount":              "Platelet Count",
    "platelets count":            "Platelet Count",
    "plateletscount":             "Platelet Count",
    "platelet":                   "Platelet Count",
    "platelets":                  "Platelet Count",
    "plt":                        "Platelet Count",
    "thrombocyte count":          "Platelet Count",
    "thrombocytes":               "Platelet Count",

    # WBC / TLC
    "wbc count":                  "WBC Count",
    "wbccount":                   "WBC Count",
    "wbc":                        "WBC Count",
    "white blood cell count":     "WBC Count",
    "white blood cells":          "WBC Count",
    "white blood cell":           "WBC Count",
    "white blood count":          "WBC Count",
    "leucocyte count":            "WBC Count",
    "leukocyte count":            "WBC Count",
    "total leucocyte count":      "WBC Count",
    "total leukocyte count":      "WBC Count",
    "tlc":                        "WBC Count",
    "total wbc":                  "WBC Count",

    # RBC
    "rbc count":                  "RBC Count",
    "rbccount":                   "RBC Count",
    "rbc":                        "RBC Count",
    "red blood cell count":       "RBC Count",
    "red blood cells":            "RBC Count",
    "red blood cell":             "RBC Count",
    "erythrocyte count":          "RBC Count",
    "erythrocytes":               "RBC Count",
    "total rbc":                  "RBC Count",

    # Hematocrit / PCV
    "hematocrit":                 "Hematocrit",
    "haematocrit":                "Hematocrit",
    "hct":                        "Hematocrit",
    "pcv":                        "Hematocrit",
    "packed cell volume":         "Hematocrit",

    # MCV
    "mcv":                        "MCV",
    "mean corpuscular volume":    "MCV",

    # MCH
    "mch":                        "MCH",
    "mean corpuscular hemoglobin": "MCH",
    "mean corpuscular haemoglobin": "MCH",

    # MCHC
    "mchc":                       "MCHC",
    "mean corpuscular hemoglobin concentration": "MCHC",
    "mean corpuscular haemoglobin concentration": "MCHC",

    # RDW
    "rdw":                        "RDW",
    "red cell distribution width": "RDW",
    "red blood cell distribution width": "RDW",

    # MPV
    "mpv":                        "MPV",
    "mean platelet volume":       "MPV",

    # Neutrophils
    "neutrophils":                "Neutrophils",
    "neutrophil":                 "Neutrophils",
    "neut":                       "Neutrophils",
    "neu":                        "Neutrophils",
    "poly":                       "Neutrophils",
    "polymorphs":                 "Neutrophils",
    "segs":                       "Neutrophils",
    "segmented neutrophils":      "Neutrophils",

    # Lymphocytes
    "lymphocytes":                "Lymphocytes",
    "lymphocyte":                 "Lymphocytes",
    "lymphs":                     "Lymphocytes",
    "lymp":                       "Lymphocytes",

    # Monocytes
    "monocytes":                  "Monocytes",
    "monocyte":                   "Monocytes",
    "mono":                       "Monocytes",

    # Eosinophils
    "eosinophils":                "Eosinophils",
    "eosinophil":                 "Eosinophils",
    "eos":                        "Eosinophils",
    "eosino":                     "Eosinophils",

    # Basophils
    "basophils":                  "Basophils",
    "basophil":                   "Basophils",
    "baso":                       "Basophils",

    # ESR
    "esr":                        "ESR",
    "erythrocyte sedimentation rate": "ESR",
    "sedimentation rate":         "ESR",
    "sed rate":                   "ESR",

    # CBC / Complete Blood Count
    "cbc":                        "CBC",
    "complete blood count":       "CBC",
    "complete blood picture":     "CBC",
    "full blood count":           "CBC",
    "fbc":                        "CBC",
    "cbp":                        "CBC",

    # ── Glucose / Diabetes ────────────────────────────────────────────────────
    "blood glucose":              "Blood Glucose",
    "glucose":                    "Blood Glucose",
    "blood sugar":                "Blood Glucose",
    "random blood sugar":         "Random Blood Sugar",
    "rbs":                        "Random Blood Sugar",
    "random blood glucose":       "Random Blood Sugar",
    "fasting blood sugar":        "Fasting Blood Sugar",
    "fasting blood glucose":      "Fasting Blood Sugar",
    "fbs":                        "Fasting Blood Sugar",
    "fbg":                        "Fasting Blood Sugar",
    "ppbs":                       "Post-Prandial Blood Sugar",
    "postprandial blood sugar":   "Post-Prandial Blood Sugar",
    "post prandial blood sugar":  "Post-Prandial Blood Sugar",
    "2 hour ppbs":                "Post-Prandial Blood Sugar",
    "hba1c":                      "HbA1c",
    "hb a1c":                     "HbA1c",
    "a1c":                        "HbA1c",
    "hemoglobin a1c":             "HbA1c",
    "haemoglobin a1c":            "HbA1c",
    "glycated hemoglobin":        "HbA1c",
    "glycosylated hemoglobin":    "HbA1c",
    "glycohemoglobin":            "HbA1c",

    # ── Lipid Profile ─────────────────────────────────────────────────────────
    "total cholesterol":          "Total Cholesterol",
    "cholesterol total":          "Total Cholesterol",
    "cholesterol":                "Total Cholesterol",
    "serum cholesterol":          "Total Cholesterol",
    "triglycerides":              "Triglycerides",
    "triglyceride":               "Triglycerides",
    "tg":                         "Triglycerides",
    "trigs":                      "Triglycerides",
    "hdl cholesterol":            "HDL Cholesterol",
    "hdl":                        "HDL Cholesterol",
    "hdl-c":                      "HDL Cholesterol",
    "hdl chol":                   "HDL Cholesterol",
    "high density lipoprotein":   "HDL Cholesterol",
    "ldl cholesterol":            "LDL Cholesterol",
    "ldl":                        "LDL Cholesterol",
    "ldl-c":                      "LDL Cholesterol",
    "ldl chol":                   "LDL Cholesterol",
    "low density lipoprotein":    "LDL Cholesterol",
    "vldl":                       "VLDL Cholesterol",
    "vldl cholesterol":           "VLDL Cholesterol",
    "very low density lipoprotein": "VLDL Cholesterol",
    "non hdl cholesterol":        "Non-HDL Cholesterol",
    "non-hdl":                    "Non-HDL Cholesterol",

    # ── Liver Function Tests (LFT) ────────────────────────────────────────────
    "alt":                        "ALT/SGPT",
    "sgpt":                       "ALT/SGPT",
    "alt/sgpt":                   "ALT/SGPT",
    "alt sgpt":                   "ALT/SGPT",
    "alanine aminotransferase":   "ALT/SGPT",
    "alanine transaminase":       "ALT/SGPT",
    "ast":                        "AST/SGOT",
    "sgot":                       "AST/SGOT",
    "ast/sgot":                   "AST/SGOT",
    "ast sgot":                   "AST/SGOT",
    "aspartate aminotransferase": "AST/SGOT",
    "aspartate transaminase":     "AST/SGOT",
    "bilirubin":                  "Bilirubin",
    "total bilirubin":            "Bilirubin",
    "t. bilirubin":               "Bilirubin",
    "t.bilirubin":                "Bilirubin",
    "serum bilirubin":            "Bilirubin",
    "tbil":                       "Bilirubin",
    "direct bilirubin":           "Direct Bilirubin",
    "bilirubin direct":           "Direct Bilirubin",
    "dbil":                       "Direct Bilirubin",
    "indirect bilirubin":         "Indirect Bilirubin",
    "bilirubin indirect":         "Indirect Bilirubin",
    "ibil":                       "Indirect Bilirubin",
    "alkaline phosphatase":       "Alkaline Phosphatase",
    "alp":                        "Alkaline Phosphatase",
    "alkphos":                    "Alkaline Phosphatase",
    "ggt":                        "GGT",
    "gamma gt":                   "GGT",
    "gamma glutamyl transferase": "GGT",
    "gamma glutamyltransferase":  "GGT",
    "gamma-gt":                   "GGT",
    "albumin":                    "Albumin",
    "serum albumin":              "Albumin",
    "globulin":                   "Globulin",
    "total protein":              "Total Protein",
    "serum total protein":        "Total Protein",
    "a/g ratio":                  "A/G Ratio",
    "albumin globulin ratio":     "A/G Ratio",

    # ── Kidney Function Tests (KFT) ───────────────────────────────────────────
    "creatinine":                 "Creatinine",
    "creatinin":                  "Creatinine",
    "serum creatinine":           "Creatinine",
    "s creatinine":               "Creatinine",
    "urea":                       "Urea",
    "blood urea":                 "Urea",
    "serum urea":                 "Urea",
    "blood urea nitrogen":        "Blood Urea Nitrogen",
    "bun":                        "Blood Urea Nitrogen",
    "uric acid":                  "Uric Acid",
    "serum uric acid":            "Uric Acid",
    "sua":                        "Uric Acid",
    "egfr":                       "eGFR",
    "estimated gfr":              "eGFR",
    "glomerular filtration rate": "eGFR",
    "gfr":                        "eGFR",

    # ── Thyroid Function Tests ─────────────────────────────────────────────────
    "tsh":                        "TSH",
    "thyroid stimulating hormone": "TSH",
    "thyroid stimulatinghormone": "TSH",
    "thyrotropin":                "TSH",
    "t3":                         "T3",
    "triiodothyronine":           "T3",
    "total t3":                   "T3",
    "t4":                         "T4",
    "thyroxine":                  "T4",
    "total t4":                   "T4",
    "free t3":                    "Free T3",
    "ft3":                        "Free T3",
    "free triiodothyronine":      "Free T3",
    "free t4":                    "Free T4",
    "ft4":                        "Free T4",
    "free thyroxine":             "Free T4",

    # ── Vitamins ─────────────────────────────────────────────────────────────
    "vitamin b12":                "Vitamin B12",
    "vit b12":                    "Vitamin B12",
    "b12":                        "Vitamin B12",
    "cobalamin":                  "Vitamin B12",
    "cyanocobalamin":             "Vitamin B12",
    "vitamin d":                  "Vitamin D",
    "vit d":                      "Vitamin D",
    "25-oh vitamin d":            "Vitamin D",
    "25 oh vitamin d":            "Vitamin D",
    "25-hydroxyvitamin d":        "Vitamin D",
    "25(oh)d":                    "Vitamin D",
    "25 hydroxyvitamin d":        "Vitamin D",
    "vitamin d total":            "Vitamin D",
    "vitamin d3":                 "Vitamin D",
    "cholecalciferol":            "Vitamin D",
    "vitamin b9":                 "Folate",
    "folic acid":                 "Folate",
    "folate":                     "Folate",
    "vitamin c":                  "Vitamin C",
    "ascorbic acid":              "Vitamin C",
    "vitamin a":                  "Vitamin A",
    "retinol":                    "Vitamin A",
    "vitamin e":                  "Vitamin E",
    "tocopherol":                 "Vitamin E",
    "vitamin k":                  "Vitamin K",

    # ── Minerals / Electrolytes ───────────────────────────────────────────────
    "calcium":                    "Calcium",
    "serum calcium":              "Calcium",
    "ca":                         "Calcium",
    "ca++":                       "Calcium",
    "phosphorus":                 "Phosphorus",
    "serum phosphorus":           "Phosphorus",
    "phosphate":                  "Phosphorus",
    "inorganic phosphorus":       "Phosphorus",
    "p":                          "Phosphorus",
    "sodium":                     "Sodium",
    "serum sodium":               "Sodium",
    "na":                         "Sodium",
    "na+":                        "Sodium",
    "potassium":                  "Potassium",
    "serum potassium":            "Potassium",
    "k":                          "Potassium",
    "k+":                         "Potassium",
    "chloride":                   "Chloride",
    "serum chloride":             "Chloride",
    "cl":                         "Chloride",
    "cl-":                        "Chloride",
    "bicarbonate":                "Bicarbonate",
    "serum bicarbonate":          "Bicarbonate",
    "hco3":                       "Bicarbonate",
    "co2":                        "Bicarbonate",
    "magnesium":                  "Magnesium",
    "serum magnesium":            "Magnesium",
    "mg":                         "Magnesium",
    "mg++":                       "Magnesium",
    "iron":                       "Iron",
    "serum iron":                 "Iron",
    "s. iron":                    "Iron",
    "fe":                         "Iron",
    "tibc":                       "TIBC",
    "total iron binding capacity": "TIBC",
    "transferrin":                "Transferrin",
    "ferritin":                   "Ferritin",
    "serum ferritin":             "Ferritin",
    "zinc":                       "Zinc",
    "serum zinc":                 "Zinc",
    "copper":                     "Copper",
    "serum copper":               "Copper",

    # ── Cardiac Markers ───────────────────────────────────────────────────────
    "crp":                        "CRP",
    "c reactive protein":         "CRP",
    "c-reactive protein":         "CRP",
    "hs crp":                     "hs-CRP",
    "hs-crp":                     "hs-CRP",
    "high sensitivity crp":       "hs-CRP",
    "hscrp":                      "hs-CRP",
    "troponin":                   "Troponin",
    "troponin i":                 "Troponin I",
    "troponin t":                 "Troponin T",
    "tnti":                       "Troponin I",
    "tnt":                        "Troponin T",
    "cpk":                        "CPK",
    "creatine phosphokinase":     "CPK",
    "creatine kinase":            "CPK",
    "ck":                         "CPK",
    "cpk mb":                     "CPK-MB",
    "ck mb":                      "CPK-MB",
    "ck-mb":                      "CPK-MB",
    "ldh":                        "LDH",
    "lactate dehydrogenase":      "LDH",
    "bnp":                        "BNP",
    "brain natriuretic peptide":  "BNP",
    "nt pro bnp":                 "NT-proBNP",
    "nt-probnp":                  "NT-proBNP",
    "homocysteine":               "Homocysteine",

    # ── Coagulation / Clotting ─────────────────────────────────────────────────
    "pt":                         "Prothrombin Time",
    "prothrombin time":           "Prothrombin Time",
    "inr":                        "INR",
    "international normalised ratio": "INR",
    "international normalized ratio": "INR",
    "aptt":                       "APTT",
    "activated partial thromboplastin time": "APTT",
    "ptt":                        "APTT",
    "fibrinogen":                 "Fibrinogen",
    "d dimer":                    "D-Dimer",
    "d-dimer":                    "D-Dimer",
    "ddimer":                     "D-Dimer",
    "bleeding time":              "Bleeding Time",
    "bt":                         "Bleeding Time",
    "clotting time":              "Clotting Time",
    "ct":                         "Clotting Time",

    # ── Hormones ─────────────────────────────────────────────────────────────
    "testosterone":               "Testosterone",
    "total testosterone":         "Testosterone",
    "free testosterone":          "Free Testosterone",
    "estradiol":                  "Estradiol",
    "e2":                         "Estradiol",
    "oestradiol":                 "Estradiol",
    "progesterone":               "Progesterone",
    "lh":                         "LH",
    "luteinizing hormone":        "LH",
    "luteinising hormone":        "LH",
    "fsh":                        "FSH",
    "follicle stimulating hormone": "FSH",
    "follicle-stimulating hormone": "FSH",
    "prolactin":                  "Prolactin",
    "prl":                        "Prolactin",
    "cortisol":                   "Cortisol",
    "serum cortisol":             "Cortisol",
    "insulin":                    "Insulin",
    "fasting insulin":            "Insulin",
    "acth":                       "ACTH",
    "adrenocorticotropic hormone": "ACTH",
    "dhea":                       "DHEA",
    "dheas":                      "DHEA-S",
    "dhea sulfate":               "DHEA-S",
    "igf 1":                      "IGF-1",
    "igf-1":                      "IGF-1",
    "growth hormone":             "Growth Hormone",
    "gh":                         "Growth Hormone",
    "pth":                        "PTH",
    "parathyroid hormone":        "PTH",
    "parathormone":               "PTH",
    "amh":                        "AMH",
    "anti mullerian hormone":     "AMH",
    "anti-mullerian hormone":     "AMH",

    # ── Immunology / Serology ─────────────────────────────────────────────────
    "ana":                        "ANA",
    "antinuclear antibody":       "ANA",
    "antinuclear antibodies":     "ANA",
    "rf":                         "Rheumatoid Factor",
    "rheumatoid factor":          "Rheumatoid Factor",
    "ra factor":                  "Rheumatoid Factor",
    "anti ccp":                   "Anti-CCP",
    "anti-ccp":                   "Anti-CCP",
    "anticitrullinated peptide":  "Anti-CCP",
    "aso":                        "ASO Titre",
    "aslo":                       "ASO Titre",
    "antistreptolysin o":         "ASO Titre",
    "hiv":                        "HIV Antibody",
    "hiv 1 and 2":                "HIV Antibody",
    "hbsag":                      "HBsAg",
    "hepatitis b surface antigen": "HBsAg",
    "hcv":                        "HCV Antibody",
    "hepatitis c":                "HCV Antibody",
    "hbs ab":                     "HBsAb",
    "hepatitis b surface antibody": "HBsAb",
    "igg":                        "IgG",
    "immunoglobulin g":           "IgG",
    "iga":                        "IgA",
    "immunoglobulin a":           "IgA",
    "igm":                        "IgM",
    "immunoglobulin m":           "IgM",
    "ige":                        "IgE",
    "immunoglobulin e":           "IgE",
    "total ige":                  "IgE",
    "complement c3":              "Complement C3",
    "c3":                         "Complement C3",
    "complement c4":              "Complement C4",
    "c4":                         "Complement C4",
    "vdrl":                       "VDRL",
    "syphilis":                   "VDRL",
    "rpr":                        "RPR",
    "widal":                      "Widal Test",
    "widal test":                 "Widal Test",

    # ── Tumour Markers ─────────────────────────────────────────────────────────
    "psa":                        "PSA",
    "prostate specific antigen":  "PSA",
    "total psa":                  "PSA",
    "free psa":                   "Free PSA",
    "cea":                        "CEA",
    "carcinoembryonic antigen":   "CEA",
    "afp":                        "AFP",
    "alpha fetoprotein":          "AFP",
    "ca 125":                     "CA-125",
    "ca-125":                     "CA-125",
    "ca125":                      "CA-125",
    "ca 19 9":                    "CA 19-9",
    "ca 19-9":                    "CA 19-9",
    "ca199":                      "CA 19-9",
    "ca 15 3":                    "CA 15-3",
    "ca15-3":                     "CA 15-3",
    "beta hcg":                   "Beta-hCG",
    "hcg":                        "Beta-hCG",
    "human chorionic gonadotropin": "Beta-hCG",
    "s100":                       "S100",
    "s-100":                      "S100",

    # ── Urine Analysis ─────────────────────────────────────────────────────────
    "urine protein":              "Urine Protein",
    "urine glucose":              "Urine Glucose",
    "urine sugar":                "Urine Glucose",
    "urine ketones":              "Urine Ketones",
    "ketones":                    "Urine Ketones",
    "urine ph":                   "Urine pH",
    "urine specific gravity":     "Urine Specific Gravity",
    "specific gravity":           "Urine Specific Gravity",
    "sg":                         "Urine Specific Gravity",
    "urine bilirubin":            "Urine Bilirubin",
    "urine urobilinogen":         "Urobilinogen",
    "urobilinogen":               "Urobilinogen",
    "urine wbc":                  "Urine WBC",
    "urine rbc":                  "Urine RBC",
    "urine pus cells":            "Urine Pus Cells",
    "pus cells":                  "Urine Pus Cells",
    "microalbumin":               "Microalbumin",
    "urine microalbumin":         "Microalbumin",
    "urine creatinine":           "Urine Creatinine",
    "urine urea":                 "Urine Urea",
    "urine sodium":               "Urine Sodium",
    "urine potassium":            "Urine Potassium",
    "24 hour protein":            "24-Hour Urine Protein",
    "24h protein":                "24-Hour Urine Protein",

    # ── Miscellaneous / Other Common Tests ────────────────────────────────────
    "glucose tolerance":          "Glucose Tolerance Test",
    "ogtt":                       "Glucose Tolerance Test",
    "oral glucose tolerance":     "Glucose Tolerance Test",
    "glucose tolerance test":     "Glucose Tolerance Test",
    "hemoglobin electrophoresis": "Hemoglobin Electrophoresis",
    "hb electrophoresis":         "Hemoglobin Electrophoresis",
    "sickle cell":                "Sickle Cell Screen",
    "g6pd":                       "G6PD",
    "glucose 6 phosphate dehydrogenase": "G6PD",
    "amylase":                    "Amylase",
    "serum amylase":              "Amylase",
    "lipase":                     "Lipase",
    "serum lipase":               "Lipase",
    "blood culture":              "Blood Culture",
    "urine culture":              "Urine Culture",
    "stool culture":              "Stool Culture",
    "stool occult blood":         "Fecal Occult Blood",
    "fecal occult blood":         "Fecal Occult Blood",
    "occult blood":               "Fecal Occult Blood",
    "procalcitonin":              "Procalcitonin",
    "pct":                        "Procalcitonin",
    "interleukin 6":              "Interleukin-6",
    "il-6":                       "Interleukin-6",
    "il6":                        "Interleukin-6",
    "anti tpo":                   "Anti-TPO",
    "anti-tpo":                   "Anti-TPO",
    "thyroid peroxidase antibody": "Anti-TPO",
    "tpo antibody":               "Anti-TPO",
    "anti thyroglobulin":         "Anti-Thyroglobulin",
    "tg antibody":                "Anti-Thyroglobulin",
    "peripheral smear":           "Peripheral Blood Smear",
    "blood smear":                "Peripheral Blood Smear",
    "reticulocyte count":         "Reticulocyte Count",
    "retic count":                "Reticulocyte Count",
    "reticulocytes":              "Reticulocyte Count",
    "stool routine":              "Stool Examination",
    "stool examination":          "Stool Examination",
    "dengue ns1":                 "Dengue NS1 Antigen",
    "dengue ns1 antigen":         "Dengue NS1 Antigen",
    "malaria":                    "Malaria Parasite",
    "malaria parasite":           "Malaria Parasite",
    "mp":                         "Malaria Parasite",
    "typhoid":                    "Typhoid Test",
    "leptospira":                 "Leptospira IgM",
    "covid":                      "COVID-19 Antigen",
    "covid antigen":              "COVID-19 Antigen",
    "covid antibody":             "COVID-19 Antibody",
    "sars cov 2":                 "COVID-19 Antigen",
    "acetylcholine receptor":     "AChR Antibody",
    "anca":                       "ANCA",
    "anti neutrophil cytoplasmic": "ANCA",
    "ds dna":                     "Anti-dsDNA",
    "anti ds dna":                "Anti-dsDNA",
    "anti-ds-dna":                "Anti-dsDNA",
    "double stranded dna":        "Anti-dsDNA",
    "oxalic acid":                "Urine Oxalate",
    "urine oxalate":              "Urine Oxalate",
}


# ─────────────────────────────────────────────────────────────────────────────
# 2.  OCR Normalization
# ─────────────────────────────────────────────────────────────────────────────

def normalize_test_name(raw_name: str) -> str:
    """
    Normalizes an OCR-extracted test name to its canonical English form.

    Strategy (in order):
    1. Exact lowercase match against _OCR_ALIASES.
    2. Exact match after stripping non-alphanumeric characters.
    3. Progressive left-prefix scan: try successively shorter substrings
       (removing rightmost tokens) — catches OCR garbage like
       "PLATELETCOUNT 3s fawn" → strips "fawn", "3s", tries "PLATELETCOUNT".
    4. Substring scan: if any alias is found as a contiguous substring of
       the cleaned key, use it (handles fused OCR like "PLATELETCOUNTfawn").
    5. Fall back to title-cased alphabetic tokens (strips numeric OCR junk).
    """
    raw_stripped = re.sub(r"\s+", " ", raw_name.strip())
    key = raw_stripped.lower()

    # Strategy 1: exact
    if key in _OCR_ALIASES:
        return _OCR_ALIASES[key]

    # Strategy 2: strip punctuation
    key_clean = re.sub(r"[^a-z0-9 ]", "", key).strip()
    if key_clean in _OCR_ALIASES:
        return _OCR_ALIASES[key_clean]

    # Strategy 3: progressive prefix (drop rightmost garbage tokens one-by-one)
    tokens = key_clean.split()
    for end in range(len(tokens) - 1, 0, -1):
        candidate = " ".join(tokens[:end])
        if candidate in _OCR_ALIASES:
            return _OCR_ALIASES[candidate]
        fused = candidate.replace(" ", "")
        if fused in _OCR_ALIASES:
            return _OCR_ALIASES[fused]

    # Strategy 4: any alias is a substring of the cleaned key
    for alias in sorted(_OCR_ALIASES.keys(), key=len, reverse=True):
        alias_fused = alias.replace(" ", "")
        if alias_fused and len(alias_fused) >= 3 and alias_fused in key_clean.replace(" ", ""):
            return _OCR_ALIASES[alias]

    # Strategy 5: title-case of alphabetic tokens only (strips numeric OCR garbage)
    clean_tokens = [t for t in raw_stripped.split() if re.search(r"[A-Za-z]", t)]
    if clean_tokens:
        return " ".join(clean_tokens).title()
    return raw_stripped.title()


# ─────────────────────────────────────────────────────────────────────────────
# 3.  Test name translations  (local dictionary — fast, offline)
# ─────────────────────────────────────────────────────────────────────────────

_TEST_NAMES: dict[str, dict[str, str]] = {
    # ── Core haematology ──────────────────────────────────────────────────────
    "Hemoglobin":       {"en": "Hemoglobin",       "hi": "हीमोग्लोबिन",                          "mr": "हिमोग्लोबिन"},
    "Platelet Count":   {"en": "Platelet Count",   "hi": "प्लेटलेट्स की संख्या",                  "mr": "प्लेटलेट्सची संख्या"},
    "WBC Count":        {"en": "WBC Count",        "hi": "WBC संख्या (श्वेत रक्त कोशिकाएँ)",     "mr": "पांढऱ्या रक्तपेशींची संख्या (WBC)"},
    "RBC Count":        {"en": "RBC Count",        "hi": "RBC संख्या (लाल रक्त कोशिकाएँ)",       "mr": "लाल रक्तपेशींची संख्या (RBC)"},
    "Hematocrit":       {"en": "Hematocrit",       "hi": "हेमाटोक्रिट (PCV)",                    "mr": "हेमॅटोक्रिट (PCV)"},
    "MCV":              {"en": "MCV",              "hi": "MCV (लाल रक्त कोशिकाओं का औसत आकार)",   "mr": "लाल रक्तपेशींचा सरासरी आकार (MCV)"},
    "MCH":              {"en": "MCH",              "hi": "MCH (औसत कोशिका हीमोग्लोबिन)",          "mr": "सरासरी पेशी हिमोग्लोबिन (MCH)"},
    "MCHC":             {"en": "MCHC",             "hi": "MCHC (औसत कोशिका हीमोग्लोबिन सांद्रता)","mr": "सरासरी पेशी हिमोग्लोबिन घनता (MCHC)"},
    "RDW":              {"en": "RDW",              "hi": "RDW (लाल रक्त कोशिका वितरण चौड़ाई)",   "mr": "लाल रक्तपेशी आकार भिन्नता (RDW)"},
    "MPV":              {"en": "MPV",              "hi": "MPV (औसत प्लेटलेट आकार)",               "mr": "सरासरी प्लेटलेट आकार (MPV)"},
    "Neutrophils":      {"en": "Neutrophils",      "hi": "न्यूट्रोफिल्स",                         "mr": "न्यूट्रोफिल्स"},
    "Lymphocytes":      {"en": "Lymphocytes",      "hi": "लिम्फोसाइट्स",                          "mr": "लिम्फोसाइट्स"},
    "Monocytes":        {"en": "Monocytes",        "hi": "मोनोसाइट्स",                            "mr": "मोनोसाइट्स"},
    "Eosinophils":      {"en": "Eosinophils",      "hi": "ईओसिनोफिल्स",                           "mr": "इओसिनोफिल्स"},
    "Basophils":        {"en": "Basophils",        "hi": "बेसोफिल्स",                             "mr": "बेसोफिल्स"},
    "ESR":              {"en": "ESR",              "hi": "ESR (अवसादन दर)",                       "mr": "रक्तपेशी बसण्याचा वेग (ESR)"},
    "CBC":              {"en": "CBC",              "hi": "CBC (पूर्ण रक्त गणना)",                 "mr": "संपूर्ण रक्त तपासणी (CBC)"},
    # ── Glucose / Diabetes ───────────────────────────────────────────────────
    "Blood Glucose":         {"en": "Blood Glucose",         "hi": "रक्त शर्करा",                            "mr": "रक्तातील साखर (ग्लुकोज)"},
    "Random Blood Sugar":    {"en": "Random Blood Sugar",    "hi": "यादृच्छिक रक्त शर्करा",                 "mr": "कोणत्याही वेळची रक्त शर्करा (RBS)"},
    "Fasting Blood Sugar":   {"en": "Fasting Blood Sugar",   "hi": "उपवास रक्त शर्करा",                     "mr": "उपाशीपोटी रक्त शर्करा"},
    "Post-Prandial Blood Sugar": {"en": "Post-Prandial Blood Sugar", "hi": "भोजनोपरांत रक्त शर्करा",       "mr": "जेवणानंतरची रक्त शर्करा"},
    "HbA1c":                 {"en": "HbA1c",                 "hi": "HbA1c (ग्लाइकेटेड हीमोग्लोबिन)",        "mr": "ग्लायकेटेड हिमोग्लोबिन (HbA1c)"},
    "Glucose Tolerance Test":{"en": "Glucose Tolerance Test","hi": "ग्लूकोज़ टॉलरेंस टेस्ट",               "mr": "ग्लुकोज सहनशीलता चाचणी"},
    # ── Lipid profile ────────────────────────────────────────────────────────
    "Total Cholesterol":  {"en": "Total Cholesterol",  "hi": "कुल कोलेस्ट्रॉल",                   "mr": "एकूण कोलेस्टेरॉल"},
    "Triglycerides":      {"en": "Triglycerides",      "hi": "ट्राइग्लिसराइड्स",                  "mr": "ट्रायग्लिसराइड्स"},
    "HDL Cholesterol":    {"en": "HDL Cholesterol",    "hi": "HDL कोलेस्ट्रॉल (अच्छा)",           "mr": "चांगले कोलेस्टेरॉल (HDL)"},
    "LDL Cholesterol":    {"en": "LDL Cholesterol",    "hi": "LDL कोलेस्ट्रॉल (खराब)",            "mr": "वाईट कोलेस्टेरॉल (LDL)"},
    "VLDL Cholesterol":   {"en": "VLDL Cholesterol",   "hi": "VLDL कोलेस्ट्रॉल",                  "mr": "व्हीएलडीएल कोलेस्टेरॉल (VLDL)"},
    "Non-HDL Cholesterol":{"en": "Non-HDL Cholesterol","hi": "नॉन-HDL कोलेस्ट्रॉल",              "mr": "एचडीएल-व्यतिरिक्त कोलेस्टेरॉल (Non-HDL)"},
    # ── LFT ──────────────────────────────────────────────────────────────────
    "ALT/SGPT":          {"en": "ALT/SGPT",          "hi": "ALT/SGPT (यकृत एंजाइम)",              "mr": "यकृत एन्झाइम (ALT/SGPT)"},
    "AST/SGOT":          {"en": "AST/SGOT",          "hi": "AST/SGOT (यकृत एंजाइम)",              "mr": "यकृत एन्झाइम (AST/SGOT)"},
    "Bilirubin":         {"en": "Bilirubin",         "hi": "बिलीरुबिन (कुल)",                      "mr": "एकूण बिलिरुबिन"},
    "Direct Bilirubin":  {"en": "Direct Bilirubin",  "hi": "प्रत्यक्ष बिलीरुबिन",                 "mr": "प्रत्यक्ष बिलिरुबिन"},
    "Indirect Bilirubin":{"en": "Indirect Bilirubin","hi": "अप्रत्यक्ष बिलीरुबिन",               "mr": "अप्रत्यक्ष बिलिरुबिन"},
    "Alkaline Phosphatase":{"en":"Alkaline Phosphatase","hi":"क्षारीय फॉस्फेटेज़",                "mr": "अल्कलाईन फॉस्फेटेज"},
    "GGT":               {"en": "GGT",               "hi": "GGT (गामा-ग्लूटामिल ट्रांसफेरेज़)",   "mr": "गामा-ग्लुटामिल ट्रान्सफेरेज (GGT)"},
    "Albumin":           {"en": "Albumin",           "hi": "एल्बुमिन",                             "mr": "अल्ब्युमिन"},
    "Globulin":          {"en": "Globulin",          "hi": "ग्लोब्युलिन",                          "mr": "ग्लोब्युलिन"},
    "Total Protein":     {"en": "Total Protein",     "hi": "कुल प्रोटीन",                          "mr": "एकूण प्रथिने"},
    "A/G Ratio":         {"en": "A/G Ratio",         "hi": "एल्बुमिन-ग्लोब्युलिन अनुपात",         "mr": "अल्ब्युमिन-ग्लोब्युलिन गुणोत्तर"},
    # ── KFT ──────────────────────────────────────────────────────────────────
    "Creatinine":        {"en": "Creatinine",        "hi": "क्रिएटिनिन",                           "mr": "क्रिएटिनिन"},
    "Urea":              {"en": "Urea",              "hi": "यूरिया",                                "mr": "युरिया"},
    "Blood Urea Nitrogen":{"en":"Blood Urea Nitrogen","hi":"रक्त यूरिया नाइट्रोजन (BUN)",          "mr": "रक्तातील युरिया नायट्रोजन (BUN)"},
    "Uric Acid":         {"en": "Uric Acid",         "hi": "यूरिक एसिड",                           "mr": "युरिक अॅसिड"},
    "eGFR":              {"en": "eGFR",              "hi": "eGFR (अनुमानित ग्लोमेरुलर फिल्टरेशन दर)", "mr": "मूत्रपिंड गाळण क्षमता (eGFR)"},
    # ── Thyroid ──────────────────────────────────────────────────────────────
    "TSH":               {"en": "TSH",               "hi": "TSH (थायरॉइड उत्तेजक हार्मोन)",        "mr": "थायरॉइड उत्तेजक संप्रेरक (TSH)"},
    "T3":                {"en": "T3",                "hi": "T3 (ट्राईआयोडोथायरोनिन)",              "mr": "ट्रायआयडोथायरोनिन (T3)"},
    "T4":                {"en": "T4",                "hi": "T4 (थायरोक्सिन)",                      "mr": "थायरॉक्सिन (T4)"},
    "Free T3":           {"en": "Free T3",           "hi": "फ्री T3",                              "mr": "मुक्त T3"},
    "Free T4":           {"en": "Free T4",           "hi": "फ्री T4",                              "mr": "मुक्त T4"},
    "Anti-TPO":          {"en": "Anti-TPO",          "hi": "एंटी-TPO एंटीबॉडी",                    "mr": "अँटी-TPO अँटीबॉडी"},
    "Anti-Thyroglobulin":{"en": "Anti-Thyroglobulin","hi": "एंटी-थायरोग्लोब्युलिन",               "mr": "अँटी-थायरोग्लोब्युलिन"},
    # ── Vitamins ─────────────────────────────────────────────────────────────
    "Vitamin B12":       {"en": "Vitamin B12",       "hi": "विटामिन B12",                          "mr": "व्हिटॅमिन B12"},
    "Vitamin D":         {"en": "Vitamin D",         "hi": "विटामिन D",                            "mr": "व्हिटॅमिन D"},
    "Folate":            {"en": "Folate",            "hi": "फोलेट (विटामिन B9)",                   "mr": "फोलेट (व्हिटॅमिन B9)"},
    "Vitamin C":         {"en": "Vitamin C",         "hi": "विटामिन C",                            "mr": "व्हिटॅमिन C"},
    "Vitamin A":         {"en": "Vitamin A",         "hi": "विटामिन A",                            "mr": "व्हिटॅमिन A"},
    "Vitamin E":         {"en": "Vitamin E",         "hi": "विटामिन E",                            "mr": "व्हिटॅमिन E"},
    "Vitamin K":         {"en": "Vitamin K",         "hi": "विटामिन K",                            "mr": "व्हिटॅमिन K"},
    # ── Minerals / Electrolytes ───────────────────────────────────────────────
    "Calcium":           {"en": "Calcium",           "hi": "कैल्शियम",                             "mr": "कॅल्शियम"},
    "Phosphorus":        {"en": "Phosphorus",        "hi": "फॉस्फोरस",                             "mr": "फॉस्फरस"},
    "Sodium":            {"en": "Sodium",            "hi": "सोडियम",                                "mr": "सोडियम"},
    "Potassium":         {"en": "Potassium",         "hi": "पोटैशियम",                             "mr": "पोटॅशियम"},
    "Chloride":          {"en": "Chloride",          "hi": "क्लोराइड",                             "mr": "क्लोराइड"},
    "Bicarbonate":       {"en": "Bicarbonate",       "hi": "बाइकार्बोनेट",                          "mr": "बायकार्बोनेट"},
    "Magnesium":         {"en": "Magnesium",         "hi": "मैग्नीशियम",                            "mr": "मॅग्नेशियम"},
    "Iron":              {"en": "Iron",              "hi": "आयरन",                                  "mr": "आयर्न (लोह)"},
    "TIBC":              {"en": "TIBC",              "hi": "TIBC (कुल आयरन बाइंडिंग क्षमता)",       "mr": "एकूण आयर्न बाइंडिंग क्षमता (TIBC)"},
    "Transferrin":       {"en": "Transferrin",       "hi": "ट्रांसफेरिन",                           "mr": "ट्रान्सफेरिन"},
    "Ferritin":          {"en": "Ferritin",          "hi": "फेरिटिन",                               "mr": "फेरिटिन"},
    "Zinc":              {"en": "Zinc",              "hi": "जिंक",                                  "mr": "झिंक"},
    "Copper":            {"en": "Copper",            "hi": "कॉपर",                                  "mr": "कॉपर"},
    # ── Cardiac markers ──────────────────────────────────────────────────────
    "CRP":               {"en": "CRP",               "hi": "CRP (C-प्रतिक्रियाशील प्रोटीन)",        "mr": "सी-रिअॅक्टिव्ह प्रथिन (CRP)"},
    "hs-CRP":            {"en": "hs-CRP",            "hi": "hs-CRP (उच्च-संवेदनशीलता CRP)",         "mr": "उच्च-संवेदनशीलता CRP (hs-CRP)"},
    "Troponin":          {"en": "Troponin",          "hi": "ट्रोपोनिन",                             "mr": "ट्रोपोनिन"},
    "Troponin I":        {"en": "Troponin I",        "hi": "ट्रोपोनिन I",                           "mr": "ट्रोपोनिन I"},
    "Troponin T":        {"en": "Troponin T",        "hi": "ट्रोपोनिन T",                           "mr": "ट्रोपोनिन T"},
    "CPK":               {"en": "CPK",               "hi": "CPK (क्रिएटिन फॉस्फोकाइनेज़)",           "mr": "क्रिएटिन फॉस्फोकायनेज (CPK)"},
    "CPK-MB":            {"en": "CPK-MB",            "hi": "CPK-MB (हृदय एंजाइम)",                  "mr": "हृदय एन्झाइम (CPK-MB)"},
    "LDH":               {"en": "LDH",               "hi": "LDH (लैक्टेट डिहाइड्रोजनेज़)",           "mr": "लॅक्टेट डिहायड्रोजनेज (LDH)"},
    "BNP":               {"en": "BNP",               "hi": "BNP (मस्तिष्क नैट्रियूरेटिक पेप्टाइड)", "mr": "ब्रेन नॅट्रियुरेटिक पेप्टाइड (BNP)"},
    "NT-proBNP":         {"en": "NT-proBNP",         "hi": "NT-proBNP",                             "mr": "एनटी-प्रोबीएनपी (NT-proBNP)"},
    "Homocysteine":      {"en": "Homocysteine",      "hi": "होमोसिस्टीन",                           "mr": "होमोसिस्टीन"},
    # ── Coagulation ──────────────────────────────────────────────────────────
    "Prothrombin Time":  {"en": "Prothrombin Time",  "hi": "प्रोथ्रॉम्बिन समय (PT)",               "mr": "प्रोथ्रॉम्बिन वेळ (PT)"},
    "INR":               {"en": "INR",               "hi": "INR (अंतर्राष्ट्रीय सामान्यीकृत अनुपात)", "mr": "रक्त गोठण्याचे गुणोत्तर (INR)"},
    "APTT":              {"en": "APTT",              "hi": "APTT (सक्रिय आंशिक थ्रॉम्बोप्लास्टिन समय)", "mr": "सक्रिय आंशिक थ्रॉम्बोप्लास्टिन वेळ (APTT)"},
    "Fibrinogen":        {"en": "Fibrinogen",        "hi": "फाइब्रिनोजेन",                          "mr": "फायब्रिनोजेन"},
    "D-Dimer":           {"en": "D-Dimer",           "hi": "D-डाइमर",                               "mr": "डी-डायमर (D-Dimer)"},
    "Bleeding Time":     {"en": "Bleeding Time",     "hi": "रक्तस्राव समय",                         "mr": "रक्तस्राव वेळ"},
    "Clotting Time":     {"en": "Clotting Time",     "hi": "थक्का जमने का समय",                     "mr": "रक्त गोठण्याचा वेळ"},
    # ── Hormones ─────────────────────────────────────────────────────────────
    "Testosterone":      {"en": "Testosterone",      "hi": "टेस्टोस्टेरोन",                         "mr": "टेस्टोस्टेरॉन"},
    "Free Testosterone": {"en": "Free Testosterone", "hi": "फ्री टेस्टोस्टेरोन",                   "mr": "मुक्त टेस्टोस्टेरॉन"},
    "Estradiol":         {"en": "Estradiol",         "hi": "एस्ट्राडिओल",                           "mr": "एस्ट्राडिओल"},
    "Progesterone":      {"en": "Progesterone",      "hi": "प्रोजेस्टेरोन",                         "mr": "प्रोजेस्टेरॉन"},
    "LH":                {"en": "LH",                "hi": "LH (ल्यूटिनाइजिंग हार्मोन)",            "mr": "ल्युटिनायझिंग संप्रेरक (LH)"},
    "FSH":               {"en": "FSH",               "hi": "FSH (कूप उत्तेजक हार्मोन)",             "mr": "फॉलिकल स्टिम्युलेटिंग संप्रेरक (FSH)"},
    "Prolactin":         {"en": "Prolactin",         "hi": "प्रोलैक्टिन",                           "mr": "प्रोलॅक्टिन"},
    "Cortisol":          {"en": "Cortisol",          "hi": "कॉर्टिसोल",                             "mr": "कॉर्टिसॉल"},
    "Insulin":           {"en": "Insulin",           "hi": "इंसुलिन",                               "mr": "इन्सुलिन"},
    "ACTH":              {"en": "ACTH",              "hi": "ACTH (एड्रीनोकॉर्टिकोट्रोपिक हार्मोन)", "mr": "अ‍ॅड्रेनोकॉर्टिकोट्रॉपिक संप्रेरक (ACTH)"},
    "DHEA":              {"en": "DHEA",              "hi": "DHEA",                                  "mr": "डीएचईए संप्रेरक (DHEA)"},
    "DHEA-S":            {"en": "DHEA-S",            "hi": "DHEA-S",                                "mr": "डीएचईए-सल्फेट संप्रेरक (DHEA-S)"},
    "IGF-1":             {"en": "IGF-1",             "hi": "IGF-1 (इंसुलिन-जैसा विकास कारक-1)",    "mr": "इन्सुलिनसारखा वाढ घटक-1 (IGF-1)"},
    "Growth Hormone":    {"en": "Growth Hormone",    "hi": "वृद्धि हार्मोन (GH)",                   "mr": "वाढ संप्रेरक (GH)"},
    "PTH":               {"en": "PTH",               "hi": "PTH (पैराथायरॉइड हार्मोन)",             "mr": "पॅराथायरॉइड संप्रेरक (PTH)"},
    "AMH":               {"en": "AMH",               "hi": "AMH (एंटी-मुलेरियन हार्मोन)",            "mr": "अँटी-म्यूलेरियन संप्रेरक (AMH)"},
    # ── Immunology / Serology ─────────────────────────────────────────────────
    "ANA":               {"en": "ANA",               "hi": "ANA (एंटीन्यूक्लियर एंटीबॉडी)",         "mr": "अँटिन्यूक्लियर अँटीबॉडी (ANA)"},
    "Rheumatoid Factor": {"en": "Rheumatoid Factor", "hi": "रूमेटॉइड फैक्टर (RF)",                  "mr": "र्युमेटॉइड फॅक्टर (RF)"},
    "Anti-CCP":          {"en": "Anti-CCP",          "hi": "एंटी-CCP एंटीबॉडी",                     "mr": "अँटी-CCP अँटीबॉडी"},
    "ASO Titre":         {"en": "ASO Titre",         "hi": "ASO टाइटर",                             "mr": "एएसओ टायटर (ASO)"},
    "HIV Antibody":      {"en": "HIV Antibody",      "hi": "HIV एंटीबॉडी",                          "mr": "एचआयव्ही अँटीबॉडी (HIV)"},
    "HBsAg":             {"en": "HBsAg",             "hi": "HBsAg (हेपेटाइटिस B सतह एंटीजन)",       "mr": "हिपॅटायटिस B पृष्ठभाग प्रतिजन (HBsAg)"},
    "HBsAb":             {"en": "HBsAb",             "hi": "HBsAb (हेपेटाइटिस B सतह एंटीबॉडी)",    "mr": "हिपॅटायटिस B अँटीबॉडी (HBsAb)"},
    "HCV Antibody":      {"en": "HCV Antibody",      "hi": "HCV एंटीबॉडी (हेपेटाइटिस C)",           "mr": "हिपॅटायटिस C अँटीबॉडी (HCV)"},
    "IgG":               {"en": "IgG",               "hi": "IgG (इम्युनोग्लोब्युलिन G)",             "mr": "इम्युनोग्लोब्युलिन G (IgG)"},
    "IgA":               {"en": "IgA",               "hi": "IgA (इम्युनोग्लोब्युलिन A)",             "mr": "इम्युनोग्लोब्युलिन A (IgA)"},
    "IgM":               {"en": "IgM",               "hi": "IgM (इम्युनोग्लोब्युलिन M)",             "mr": "इम्युनोग्लोब्युलिन M (IgM)"},
    "IgE":               {"en": "IgE",               "hi": "IgE (कुल इम्युनोग्लोब्युलिन E)",          "mr": "एकूण इम्युनोग्लोब्युलिन E (IgE)"},
    "Complement C3":     {"en": "Complement C3",     "hi": "कॉम्प्लीमेंट C3",                       "mr": "कॉम्प्लिमेंट C3"},
    "Complement C4":     {"en": "Complement C4",     "hi": "कॉम्प्लीमेंट C4",                       "mr": "कॉम्प्लिमेंट C4"},
    "VDRL":              {"en": "VDRL",              "hi": "VDRL (सिफलिस परीक्षण)",                  "mr": "सिफलिस चाचणी (VDRL)"},
    "RPR":               {"en": "RPR",               "hi": "RPR (सिफलिस परीक्षण)",                   "mr": "सिफलिस चाचणी (RPR)"},
    "Widal Test":        {"en": "Widal Test",        "hi": "विडाल परीक्षण (टायफॉइड)",               "mr": "विडाल चाचणी (टायफॉइड)"},
    # ── Tumour markers ────────────────────────────────────────────────────────
    "PSA":               {"en": "PSA",               "hi": "PSA (प्रोस्टेट-विशिष्ट एंटीजन)",        "mr": "प्रोस्टेट-विशिष्ट प्रतिजन (PSA)"},
    "Free PSA":          {"en": "Free PSA",          "hi": "फ्री PSA",                              "mr": "मुक्त PSA"},
    "CEA":               {"en": "CEA",               "hi": "CEA (कार्सिनोएम्ब्रियोनिक एंटीजन)",    "mr": "कार्सिनोएम्ब्रायोनिक प्रतिजन (CEA)"},
    "AFP":               {"en": "AFP",               "hi": "AFP (अल्फा-फेटोप्रोटीन)",               "mr": "अल्फा-फेटोप्रोटीन (AFP)"},
    "CA-125":            {"en": "CA-125",            "hi": "CA-125 (डिम्बग्रंथि ट्यूमर मार्कर)",    "mr": "अंडाशय ट्यूमर मार्कर (CA-125)"},
    "CA 19-9":           {"en": "CA 19-9",           "hi": "CA 19-9 (अग्नाशय ट्यूमर मार्कर)",      "mr": "स्वादुपिंड ट्यूमर मार्कर (CA 19-9)"},
    "CA 15-3":           {"en": "CA 15-3",           "hi": "CA 15-3 (स्तन ट्यूमर मार्कर)",          "mr": "स्तन ट्यूमर मार्कर (CA 15-3)"},
    "Beta-hCG":          {"en": "Beta-hCG",          "hi": "Beta-hCG (गर्भावस्था / ट्यूमर मार्कर)", "mr": "गर्भधारणा / ट्यूमर मार्कर (Beta-hCG)"},
    "S100":              {"en": "S100",              "hi": "S100 (ट्यूमर मार्कर)",                  "mr": "एस-100 ट्यूमर मार्कर (S100)"},
    # ── Other common ─────────────────────────────────────────────────────────
    "Amylase":           {"en": "Amylase",           "hi": "एमिलेज़",                               "mr": "अॅमायलेज"},
    "Lipase":            {"en": "Lipase",            "hi": "लाइपेज़",                               "mr": "लायपेज"},
    "Procalcitonin":     {"en": "Procalcitonin",     "hi": "प्रोकैल्सिटोनिन",                      "mr": "प्रोकॅल्सिटोनिन"},
    "Interleukin-6":     {"en": "Interleukin-6",     "hi": "इंटरल्यूकिन-6 (IL-6)",                 "mr": "इंटरल्युकिन-6 (IL-6)"},
    "G6PD":              {"en": "G6PD",              "hi": "G6PD (ग्लूकोज़-6-फॉस्फेट डिहाइड्रोजनेज़)", "mr": "ग्लुकोज-6-फॉस्फेट डिहायड्रोजनेज (G6PD)"},
    "Reticulocyte Count":{"en": "Reticulocyte Count","hi": "रेटिकुलोसाइट गणना",                   "mr": "रेटिक्युलोसाइट गणना"},
    "Peripheral Blood Smear":{"en":"Peripheral Blood Smear","hi":"परिधीय रक्त स्मीयर",            "mr": "परिधीय रक्त स्मीअर"},
    "Hemoglobin Electrophoresis":{"en":"Hemoglobin Electrophoresis","hi":"हीमोग्लोबिन इलेक्ट्रोफोरेसिस","mr":"हिमोग्लोबिन इलेक्ट्रोफोरेसिस"},
    "Fecal Occult Blood":{"en": "Fecal Occult Blood","hi": "मल में गुप्त रक्त परीक्षण",            "mr": "मलातील गुप्त रक्त चाचणी"},
    "Blood Culture":     {"en": "Blood Culture",     "hi": "रक्त संस्कृति",                         "mr": "रक्त संवर्धन चाचणी"},
    "Urine Culture":     {"en": "Urine Culture",     "hi": "मूत्र संस्कृति",                        "mr": "लघवी संवर्धन चाचणी"},
    "Stool Examination": {"en": "Stool Examination", "hi": "मल परीक्षण",                            "mr": "मल तपासणी"},
    "Dengue NS1 Antigen":{"en": "Dengue NS1 Antigen","hi": "डेंगू NS1 एंटीजन",                     "mr": "डेंग्यू NS1 प्रतिजन"},
    "Malaria Parasite":  {"en": "Malaria Parasite",  "hi": "मलेरिया परजीवी",                        "mr": "मलेरिया परजीवी"},
    "Typhoid Test":      {"en": "Typhoid Test",      "hi": "टायफॉइड परीक्षण",                       "mr": "टायफॉइड चाचणी"},
    "COVID-19 Antigen":  {"en": "COVID-19 Antigen",  "hi": "COVID-19 एंटीजन",                       "mr": "कोविड-19 प्रतिजन"},
    "COVID-19 Antibody": {"en": "COVID-19 Antibody", "hi": "COVID-19 एंटीबॉडी",                    "mr": "कोविड-19 अँटीबॉडी"},
    "ANCA":              {"en": "ANCA",              "hi": "ANCA एंटीबॉडी",                         "mr": "अँका अँटीबॉडी (ANCA)"},
    "Anti-dsDNA":        {"en": "Anti-dsDNA",        "hi": "एंटी-dsDNA एंटीबॉडी",                  "mr": "अँटी-dsDNA अँटीबॉडी"},
    "Microalbumin":      {"en": "Microalbumin",      "hi": "माइक्रोएल्बुमिन",                       "mr": "मायक्रोअल्ब्युमिन"},
    "24-Hour Urine Protein":{"en":"24-Hour Urine Protein","hi":"24 घंटे मूत्र प्रोटीन",            "mr": "24 तासांतील लघवीतील प्रथिने"},
    "Urine Protein":     {"en": "Urine Protein",     "hi": "मूत्र प्रोटीन",                         "mr": "लघवीतील प्रथिने"},
    "Urine Glucose":     {"en": "Urine Glucose",     "hi": "मूत्र शर्करा",                          "mr": "लघवीतील साखर"},
    "Urine pH":          {"en": "Urine pH",          "hi": "मूत्र pH",                              "mr": "लघवीचा pH"},
    "Urine Specific Gravity":{"en":"Urine Specific Gravity","hi":"मूत्र विशिष्ट गुरुत्व",          "mr": "लघवीची विशिष्ट घनता"},
    "Urine Pus Cells":   {"en": "Urine Pus Cells",   "hi": "मूत्र में पस कोशिकाएँ",                "mr": "लघवीतील पस पेशी"},
    "Urine WBC":         {"en": "Urine WBC",         "hi": "मूत्र श्वेत रक्त कोशिकाएँ",            "mr": "लघवीतील पांढऱ्या रक्तपेशी"},
    "Urine RBC":         {"en": "Urine RBC",         "hi": "मूत्र लाल रक्त कोशिकाएँ",              "mr": "लघवीतील लाल रक्तपेशी"},
    "Urobilinogen":      {"en": "Urobilinogen",      "hi": "यूरोबिलिनोजेन",                         "mr": "युरोबिलिनोजेन"},
    "Urine Ketones":     {"en": "Urine Ketones",     "hi": "मूत्र कीटोन",                           "mr": "लघवीतील किटोन"},
}


def translated_test_name(canonical: str, lang: str) -> str:
    """
    Returns the translated test name.
    Local dictionary first → dynamic Gemini translation for unknown tests.
    """
    if lang == "en":
        return canonical
    entry = _TEST_NAMES.get(canonical)
    if entry:
        return entry.get(lang, canonical)
    # Unknown test: try Gemini
    try:
        from modules.dynamic_translation import translate_test_name_dynamic
        return translate_test_name_dynamic(canonical, lang)
    except Exception:
        return canonical


# ─────────────────────────────────────────────────────────────────────────────
# 4.  Test descriptions (what does this test measure?)
# ─────────────────────────────────────────────────────────────────────────────

# Generic "what it measures" snippets per language for known tests.
# For unknown tests, build_explanation() falls through to dynamic_translation.
_TEST_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "Hemoglobin":     {"en": "the amount of hemoglobin — a protein in red blood cells that carries oxygen — in your blood", "hi": "आपके रक्त में हीमोग्लोबिन — लाल रक्त कोशिकाओं में ऑक्सीजन वाहक प्रोटीन — की मात्रा", "mr": "तुमच्या रक्तातील ऑक्सिजन वाहून नेणाऱ्या हिमोग्लोबिन प्रथिनाचे प्रमाण"},
    "Platelet Count": {"en": "the number of platelets — tiny cells that help your blood clot — in your blood", "hi": "आपके रक्त में प्लेटलेट्स — छोटी कोशिकाएँ जो खून जमाने में मदद करती हैं — की संख्या", "mr": "रक्त गोठण्यास मदत करणाऱ्या रक्तातील सूक्ष्म पेशींचे प्रमाण"},
    "WBC Count":      {"en": "the number of white blood cells — your immune system's defenders — in your blood", "hi": "आपके रक्त में श्वेत रक्त कोशिकाओं — प्रतिरक्षा प्रणाली के रक्षकों — की संख्या", "mr": "रोगप्रतिकारक शक्तीचे रक्षण करणाऱ्या रक्तातील पेशींचे प्रमाण"},
    "RBC Count":      {"en": "the number of red blood cells — which carry oxygen from your lungs to your body — in your blood", "hi": "आपके रक्त में लाल रक्त कोशिकाओं — जो फेफड़ों से शरीर में ऑक्सीजन पहुँचाती हैं — की संख्या", "mr": "फुफ्फुसातून शरीराच्या सर्व भागांत ऑक्सिजन पोहोचवणाऱ्या पेशींचे प्रमाण"},
    "Hematocrit":     {"en": "the percentage of your blood volume made up of red blood cells", "hi": "आपके रक्त की कुल मात्रा में लाल रक्त कोशिकाओं का प्रतिशत", "mr": "तुमच्या रक्ताच्या एकूण प्रमाणामध्ये लाल रक्तपेशींची टक्केवारी"},
    "MCV":            {"en": "the average size of your red blood cells", "hi": "आपकी लाल रक्त कोशिकाओं का औसत आकार", "mr": "तुमच्या लाल रक्तपेशींचा सरासरी आकार"},
    "MCH":            {"en": "the average amount of hemoglobin in each red blood cell", "hi": "प्रत्येक लाल रक्त कोशिका में हीमोग्लोबिन की औसत मात्रा", "mr": "प्रत्येक लाल रक्तपेशीमधील हिमोग्लोबिनचे सरासरी प्रमाण"},
    "MCHC":           {"en": "the average concentration of hemoglobin in red blood cells", "hi": "लाल रक्त कोशिकाओं में हीमोग्लोबिन की औसत सांद्रता", "mr": "लाल रक्तपेशींमधील हिमोग्लोबिनची सरासरी घनता"},
    "RDW":            {"en": "the variation in size of your red blood cells", "hi": "आपकी लाल रक्त कोशिकाओं के आकार में भिन्नता", "mr": "तुमच्या लाल रक्तपेशींच्या आकारातील फरक"},
    "MPV":            {"en": "the average size of your platelets", "hi": "आपके प्लेटलेट्स का औसत आकार", "mr": "तुमच्या रक्तातील प्लेटलेट्सचा सरासरी आकार"},
    "Neutrophils":    {"en": "the percentage or count of neutrophils, a type of white blood cell that fights infection", "hi": "न्यूट्रोफिल्स (संक्रमण से लड़ने वाली श्वेत रक्त कोशिकाओं) का स्तर", "mr": "संसर्गाशी लढणाऱ्या न्यूट्रोफिल्स पांढऱ्या रक्तपेशींचे प्रमाण"},
    "Lymphocytes":    {"en": "the percentage or count of lymphocytes, white blood cells involved in immune defence", "hi": "लिम्फोसाइट्स (रोग प्रतिरोधक श्वेत रक्त कोशिकाओं) का स्तर", "mr": "रोगप्रतिकारक यंत्रणेशी संबंधित लिम्फोसाइट्स पांढऱ्या रक्तपेशींचे प्रमाण"},
    "Monocytes":      {"en": "the percentage or count of monocytes, white blood cells that help clear cellular debris", "hi": "मोनोसाइट्स (श्वेत रक्त कोशिकाओं के एक प्रकार) का स्तर", "mr": "मोनोसाइट्स नावाच्या पांढऱ्या रक्तपेशींचे प्रमाण"},
    "Eosinophils":    {"en": "the percentage or count of eosinophils, white blood cells linked to allergies and parasites", "hi": "ईओसिनोफिल्स (श्वेत रक्त कोशिकाओं के एक प्रकार) का स्तर", "mr": "इओसिनोफिल्स नावाच्या पांढऱ्या रक्तपेशींचे प्रमाण"},
    "Basophils":      {"en": "the percentage or count of basophils, a rare type of white blood cell", "hi": "बेसोफिल्स (श्वेत रक्त कोशिकाओं के एक प्रकार) का स्तर", "mr": "बेसोफिल्स नावाच्या पांढऱ्या रक्तपेशींचे प्रमाण"},
    "ESR":            {"en": "how quickly red blood cells settle to the bottom of a tube — used as a general marker of inflammation", "hi": "लाल रक्त कोशिकाएँ एक ट्यूब में कितनी जल्दी नीचे बैठती हैं — सामान्य सूजन का एक संकेतक", "mr": "लाल रक्तपेशी तपासणीच्या नळीत किती वेगाने तळाशी बसतात हे"},
    "CBC":            {"en": "an overall summary of your red blood cells, white blood cells, and platelets", "hi": "लाल रक्त कोशिकाओं, श्वेत रक्त कोशिकाओं और प्लेटलेट्स की संपूर्ण जानकारी", "mr": "रक्तातील लाल पेशी, पांढऱ्या पेशी आणि प्लेटलेट्सचे एकूण प्रमाण"},
    "Blood Glucose":  {"en": "the amount of sugar (glucose) in your blood", "hi": "आपके रक्त में शर्करा (ग्लूकोज़) की मात्रा", "mr": "तुमच्या रक्तातील साखरेचे (ग्लुकोजचे) प्रमाण"},
    "Random Blood Sugar": {"en": "the sugar level in your blood at the time of the test, regardless of when you last ate", "hi": "परीक्षण के समय आपके रक्त में शर्करा का स्तर, भोजन की परवाह किए बिना", "mr": "जेवणाच्या वेळेचा विचार न करता, तपासणीच्या वेळी रक्तातील साखरेची पातळी"},
    "Fasting Blood Sugar": {"en": "the sugar level in your blood after at least 8 hours without eating", "hi": "कम से कम 8 घंटे बिना खाए आपके रक्त में शर्करा का स्तर", "mr": "किमान 8 तास काहीही न खाल्ल्यानंतर रक्तातील साखरेची पातळी"},
    "Post-Prandial Blood Sugar": {"en": "the sugar level in your blood after eating a meal", "hi": "भोजन करने के बाद आपके रक्त में शर्करा का स्तर", "mr": "जेवण झाल्यानंतर रक्तातील साखरेची पातळी"},
    "HbA1c":          {"en": "your average blood sugar level over the past 2-3 months", "hi": "पिछले 2-3 महीनों में आपके औसत रक्त शर्करा स्तर", "mr": "मागील 2-3 महिन्यांतील रक्तातील साखरेची सरासरी पातळी"},
    "Glucose Tolerance Test": {"en": "how well your body processes sugar after drinking a glucose solution", "hi": "ग्लूकोज़ पीने के बाद आपका शरीर शर्करा को कितनी अच्छी तरह संसाधित करता है", "mr": "ग्लुकोज घेतल्यानंतर शरीर साखर कशी पचवते याचे प्रमाण"},
    "Total Cholesterol": {"en": "the total amount of cholesterol — a fat-like substance — in your blood", "hi": "आपके रक्त में कोलेस्ट्रॉल — एक वसा जैसे पदार्थ — की कुल मात्रा", "mr": "तुमच्या रक्तातील चरबीसारख्या घटकाचे एकूण प्रमाण"},
    "Triglycerides":  {"en": "the level of triglycerides — a type of fat stored in your blood", "hi": "ट्राइग्लिसराइड्स — एक प्रकार की वसा — का स्तर", "mr": "रक्तातील ट्रायग्लिसराइड्स नावाच्या चरबीची पातळी"},
    "HDL Cholesterol": {"en": "HDL ('good') cholesterol — which helps remove other forms of cholesterol from the bloodstream", "hi": "HDL ('अच्छा') कोलेस्ट्रॉल — जो अन्य प्रकार के कोलेस्ट्रॉल को रक्त से हटाने में मदद करता है", "mr": "रक्तातील अतिरिक्त कोलेस्टेरॉल काढून टाकण्यास मदत करणाऱ्या चांगल्या कोलेस्टेरॉलची (HDL) पातळी"},
    "LDL Cholesterol": {"en": "LDL ('bad') cholesterol — which can build up in blood vessel walls", "hi": "LDL ('खराब') कोलेस्ट्रॉल — जो रक्त वाहिकाओं की दीवारों में जमा हो सकता है", "mr": "रक्तवाहिन्यांच्या भिंतींमध्ये साचू शकणाऱ्या वाईट कोलेस्टेरॉलची (LDL) पातळी"},
    "VLDL Cholesterol": {"en": "very low-density lipoprotein cholesterol, which carries triglycerides in the blood", "hi": "VLDL कोलेस्ट्रॉल का स्तर, जो रक्त में ट्राइग्लिसराइड्स ले जाता है", "mr": "रक्तात ट्रायग्लिसराइड्स वाहून नेणाऱ्या VLDL कोलेस्टेरॉलची पातळी"},
    "Non-HDL Cholesterol": {"en": "all cholesterol in your blood except the protective HDL cholesterol", "hi": "HDL को छोड़कर आपके रक्त में मौजूद सभी कोलेस्ट्रॉल का स्तर", "mr": "चांगल्या HDL कोलेस्टेरॉलशिवाय रक्तातील इतर सर्व कोलेस्टेरॉलची पातळी"},
    "ALT/SGPT":       {"en": "ALT — an enzyme mainly found in the liver, used to assess liver health", "hi": "ALT — मुख्यतः यकृत में पाया जाने वाला एंजाइम, यकृत के स्वास्थ्य का आकलन करता है", "mr": "मुख्यतः यकृतामध्ये आढळणाऱ्या आणि यकृताचे आरोग्य दर्शवणाऱ्या ALT एन्झाइमचे प्रमाण"},
    "AST/SGOT":       {"en": "AST — an enzyme in the liver and other tissues, used to assess liver and muscle health", "hi": "AST — यकृत और अन्य ऊतकों में पाया जाने वाला एंजाइम, यकृत और मांसपेशियों का आकलन करता है", "mr": "यकृत आणि स्नायूंचे आरोग्य दर्शवणाऱ्या AST एन्झाइमचे प्रमाण"},
    "Bilirubin":      {"en": "bilirubin — a yellow pigment produced when red blood cells break down, processed by the liver", "hi": "बिलीरुबिन — लाल रक्त कोशिकाओं के टूटने पर बनने वाला पीला वर्णक, यकृत द्वारा प्रसंस्कृत", "mr": "लाल रक्तपेशी तुटताना तयार होणाऱ्या आणि यकृताद्वारे प्रक्रिया केल्या जाणाऱ्या बिलिरुबिनचे प्रमाण"},
    "Direct Bilirubin": {"en": "the water-soluble form of bilirubin processed by the liver", "hi": "यकृत द्वारा प्रसंस्कृत प्रत्यक्ष बिलीरुबिन का स्तर", "mr": "यकृताद्वारे प्रक्रिया केलेल्या प्रत्यक्ष बिलिरुबिनचे प्रमाण"},
    "Indirect Bilirubin": {"en": "unconjugated bilirubin in the blood before it is processed by the liver", "hi": "यकृत में प्रसंस्करण से पहले रक्त में अप्रत्यक्ष बिलीरुबिन का स्तर", "mr": "यकृताकडे जाण्यापूर्वी रक्तातील अप्रत्यक्ष बिलिरुबिनचे प्रमाण"},
    "Alkaline Phosphatase": {"en": "alkaline phosphatase — an enzyme linked to liver and bone health", "hi": "क्षारीय फॉस्फेटेज़ — यकृत और हड्डियों के स्वास्थ्य से जुड़ा एंजाइम", "mr": "यकृत आणि हाडांचे आरोग्य दर्शवणाऱ्या अल्कलाईन फॉस्फेटेज एन्झाइमचे प्रमाण"},
    "GGT":            {"en": "gamma-glutamyl transferase, an enzyme linked to liver and bile duct function", "hi": "GGT — यकृत और पित्त नली के कार्य से जुड़ा एंजाइम", "mr": "यकृत आणि पित्ताशयाच्या नलिकांचे कार्य दर्शवणाऱ्या GGT एन्झाइमचे प्रमाण"},
    "Albumin":        {"en": "albumin, an important protein made by the liver that keeps fluid balanced in blood vessels", "hi": "एल्बुमिन — यकृत द्वारा बनाया जाने वाला एक प्रमुख प्रोटीन", "mr": "यकृताद्वारे तयार होणाऱ्या अल्ब्युमिन प्रथिनाचे प्रमाण"},
    "Globulin":       {"en": "globulin proteins in the blood that support immunity and transport substances", "hi": "ग्लोब्युलिन — प्रतिरक्षा और परिवहन में सहायक रक्त प्रोटीन", "mr": "रोगप्रतिकारक शक्तीला मदत करणाऱ्या ग्लोब्युलिन प्रथिनांचे प्रमाण"},
    "Total Protein":  {"en": "the combined amount of albumin and globulin proteins in your blood", "hi": "आपके रक्त में एल्बुमिन और ग्लोब्युलिन प्रोटीन की कुल मात्रा", "mr": "तुमच्या रक्तातील एकूण प्रथिनांचे (अल्ब्युमिन आणि ग्लोब्युलिन) प्रमाण"},
    "A/G Ratio":      {"en": "the balance between albumin and globulin proteins in your blood", "hi": "रक्त में एल्बुमिन और ग्लोब्युलिन प्रोटीन का अनुपात", "mr": "रक्तातील अल्ब्युमिन आणि ग्लोब्युलिन प्रथिनांमधील गुणोत्तर"},
    "Creatinine":     {"en": "creatinine — a waste product of muscles, filtered out by the kidneys, used to assess kidney function", "hi": "क्रिएटिनिन — मांसपेशियों का अपशिष्ट उत्पाद, किडनी द्वारा छाना जाता है, किडनी के कार्य का आकलन करता है", "mr": "मूत्रपिंडाचे कार्य दर्शवणाऱ्या आणि स्नायूंच्या वापरातून तयार होणाऱ्या क्रिएटिनिनचे प्रमाण"},
    "Urea":           {"en": "urea — a waste product formed when the body breaks down protein, normally removed by the kidneys", "hi": "यूरिया — प्रोटीन टूटने पर बनने वाला अपशिष्ट, आमतौर पर किडनी द्वारा हटाया जाता है", "mr": "प्रथिनांच्या पचनातून तयार होणाऱ्या आणि मूत्रपिंडाद्वारे बाहेर टाकल्या जाणाऱ्या युरियाचे प्रमाण"},
    "Blood Urea Nitrogen": {"en": "the amount of nitrogen in your blood from urea — reflecting kidney health", "hi": "यूरिया से रक्त में नाइट्रोजन की मात्रा — किडनी के स्वास्थ्य को दर्शाता है", "mr": "मूत्रपिंडाचे आरोग्य दर्शवणारे रक्तातील युरिया नायट्रोजनचे प्रमाण"},
    "Uric Acid":      {"en": "uric acid — a waste product from the breakdown of purines, normally excreted by the kidneys", "hi": "यूरिक एसिड — प्यूरिन के टूटने से बनने वाला अपशिष्ट, सामान्यतः किडनी द्वारा बाहर निकाला जाता है", "mr": "शरीरातील प्युरिनच्या विघटनातून तयार होणाऱ्या युरिक अॅसिडचे प्रमाण"},
    "eGFR":           {"en": "an estimate of how well your kidneys are filtering waste from your blood", "hi": "यह अनुमान कि आपकी किडनी रक्त से अपशिष्ट कितनी अच्छी तरह छान रही है", "mr": "तुमची मूत्रपिंडे रक्तातील टाकाऊ घटक किती कार्यक्षमतेने गाळत आहेत हे"},
    "TSH":            {"en": "TSH (thyroid-stimulating hormone) — a hormone that controls how the thyroid gland works", "hi": "TSH (थायरॉइड-उत्तेजक हार्मोन) — एक हार्मोन जो थायरॉइड ग्रंथि के कार्य को नियंत्रित करता है", "mr": "थायरॉइड ग्रंथीचे कार्य नियंत्रित करणाऱ्या TSH संप्रेरकाची पातळी"},
    "T3":             {"en": "T3 (triiodothyronine) — a thyroid hormone that regulates metabolism and energy", "hi": "T3 (ट्राईआयोडोथायरोनिन) — एक थायरॉइड हार्मोन जो चयापचय और ऊर्जा को नियंत्रित करता है", "mr": "शरीराची चयापचय क्रिया आणि ऊर्जा नियंत्रित करणाऱ्या T3 थायरॉइड संप्रेरकाची पातळी"},
    "T4":             {"en": "T4 (thyroxine) — the main hormone produced by the thyroid gland", "hi": "T4 (थायरोक्सिन) — थायरॉइड ग्रंथि द्वारा उत्पादित मुख्य हार्मोन", "mr": "थायरॉइड ग्रंथीद्वारे तयार होणाऱ्या मुख्य T4 संप्रेरकाची पातळी"},
    "Free T3":        {"en": "the unbound, active portion of T3 thyroid hormone in your blood", "hi": "आपके रक्त में सक्रिय फ्री T3 थायरॉइड हार्मोन का स्तर", "mr": "रक्तातील सक्रिय मुक्त T3 थायरॉइड संप्रेरकाची पातळी"},
    "Free T4":        {"en": "the unbound, active portion of T4 thyroid hormone in your blood", "hi": "आपके रक्त में सक्रिय फ्री T4 थायरॉइड हार्मोन का स्तर", "mr": "रक्तातील सक्रिय मुक्त T4 थायरॉइड संप्रेरकाची पातळी"},
    "Anti-TPO":       {"en": "antibodies directed against a thyroid enzyme called thyroid peroxidase", "hi": "थायरॉइड एंजाइम के विरुद्ध बनने वाली एंटी-TPO एंटीबॉडी का स्तर", "mr": "थायरॉइड ग्रंथीशी संबंधित अँटी-TPO अँटीबॉडीचे प्रमाण"},
    "Anti-Thyroglobulin": {"en": "antibodies directed against thyroglobulin, a protein made by the thyroid gland", "hi": "थायरोग्लोब्युलिन प्रोटीन के विरुद्ध बनने वाली एंटीबॉडी का स्तर", "mr": "थायरॉइड ग्रंथीच्या प्रथिनाविरुद्ध असणाऱ्या अँटीबॉडीचे प्रमाण"},
    "Vitamin B12":    {"en": "Vitamin B12 — essential for nerve function, red blood cell production, and DNA synthesis", "hi": "विटामिन B12 — तंत्रिका कार्य, लाल रक्त कोशिका उत्पादन और DNA संश्लेषण के लिए आवश्यक", "mr": "मज्जातंतूंचे कार्य आणि लाल रक्तपेशी निर्मितीसाठी आवश्यक असलेल्या व्हिटॅमिन B12 चे प्रमाण"},
    "Vitamin D":      {"en": "Vitamin D — important for bone strength, immune function, and muscle health", "hi": "विटामिन D — हड्डियों की मजबूती, प्रतिरक्षा कार्य और मांसपेशियों के स्वास्थ्य के लिए महत्वपूर्ण", "mr": "हाडांची मजबुती, स्नायूंचे आरोग्य आणि रोगप्रतिकारक शक्तीसाठी महत्त्वाच्या व्हिटॅमिन D चे प्रमाण"},
    "Folate":         {"en": "folate (Vitamin B9) — essential for cell growth and formation of DNA, especially important during pregnancy", "hi": "फोलेट (विटामिन B9) — कोशिका वृद्धि और DNA निर्माण के लिए आवश्यक, गर्भावस्था में विशेष रूप से महत्वपूर्ण", "mr": "पेशींची वाढ आणि DNA निर्मितीसाठी आवश्यक असलेल्या फोलेटचे (व्हिटॅमिन B9) प्रमाण"},
    "Vitamin C":      {"en": "Vitamin C, an antioxidant important for tissue repair and immunity", "hi": "विटामिन C — ऊतक मरम्मत और प्रतिरक्षा के लिए महत्वपूर्ण विटामिन", "mr": "रोगप्रतिकारक शक्ती आणि पेशींच्या दुरुस्तीसाठी आवश्यक व्हिटॅमिन C चे प्रमाण"},
    "Vitamin A":      {"en": "Vitamin A, important for vision, skin health, and immunity", "hi": "विटामिन A — दृष्टि और प्रतिरक्षा के लिए महत्वपूर्ण विटामिन", "mr": "डोळ्यांचे आरोग्य आणि रोगप्रतिकारक शक्तीसाठी आवश्यक व्हिटॅमिन A चे प्रमाण"},
    "Vitamin E":      {"en": "Vitamin E, an antioxidant that helps protect cells from damage", "hi": "विटामिन E — कोशिकाओं की रक्षा करने वाला एंटीऑक्सीडेंट विटामिन", "mr": "पेशींचे संरक्षण करणाऱ्या व्हिटॅमिन E चे प्रमाण"},
    "Vitamin K":      {"en": "Vitamin K, needed for normal blood clotting and bone health", "hi": "विटामिन K — रक्त के थक्के बनने और हड्डियों के लिए आवश्यक विटामिन", "mr": "रक्त गोठण्यासाठी आणि हाडांच्या आरोग्यासाठी आवश्यक व्हिटॅमिन K चे प्रमाण"},
    "Calcium":        {"en": "calcium — a mineral essential for strong bones, muscle contraction, and nerve signaling", "hi": "कैल्शियम — मजबूत हड्डियों, मांसपेशियों के संकुचन और तंत्रिका संकेतन के लिए आवश्यक खनिज", "mr": "मजबूत हाडे, स्नायू आणि मज्जातंतूंच्या कार्यासाठी आवश्यक कॅल्शियमचे प्रमाण"},
    "Phosphorus":     {"en": "phosphorus, a mineral that works with calcium to support bones and energy", "hi": "फॉस्फोरस — हड्डियों और ऊर्जा के लिए आवश्यक खनिज", "mr": "हाडे आणि ऊर्जेसाठी आवश्यक असलेल्या फॉस्फरस खनिजाचे प्रमाण"},
    "Sodium":         {"en": "sodium — an electrolyte that regulates fluid balance and nerve function in the body", "hi": "सोडियम — एक इलेक्ट्रोलाइट जो शरीर में तरल संतुलन और तंत्रिका कार्य को नियंत्रित करता है", "mr": "शरीरातील पाण्याचे संतुलन आणि मज्जातंतूंचे कार्य नियंत्रित करणाऱ्या सोडियमचे प्रमाण"},
    "Potassium":      {"en": "potassium — an electrolyte essential for heart rhythm, muscle function, and fluid balance", "hi": "पोटैशियम — हृदय की लय, मांसपेशी कार्य और तरल संतुलन के लिए आवश्यक इलेक्ट्रोलाइट", "mr": "हृदयाची गती, स्नायूंचे कार्य आणि द्रव संतुलनासाठी आवश्यक पोटॅशियमचे प्रमाण"},
    "Chloride":       {"en": "chloride, an electrolyte that helps maintain fluid and acid-base balance", "hi": "क्लोराइड — शरीर में तरल और अम्ल-क्षार संतुलन बनाए रखने वाला इलेक्ट्रोलाइट", "mr": "शरीरातील द्रव आणि आम्ल संतुलन राखणाऱ्या क्लोराइडचे प्रमाण"},
    "Bicarbonate":    {"en": "bicarbonate, an electrolyte that helps maintain the blood's pH balance", "hi": "बाइकार्बोनेट — रक्त के pH संतुलन को बनाए रखने वाला इलेक्ट्रोलाइट", "mr": "रक्तातील आम्ल-अल्कली संतुलन राखणाऱ्या बायकार्बोनेटचे प्रमाण"},
    "Magnesium":      {"en": "magnesium, a mineral important for nerve function, muscles, and heart rhythm", "hi": "मैग्नीशियम — तंत्रिका, मांसपेशियों और हृदय के लिए आवश्यक खनिज", "mr": "मज्जातंतू, स्नायू आणि हृदयाच्या कार्यासाठी आवश्यक मॅग्नेशियमचे प्रमाण"},
    "Iron":           {"en": "iron — a mineral needed to produce hemoglobin and carry oxygen throughout the body", "hi": "आयरन — हीमोग्लोबिन बनाने और शरीर में ऑक्सीजन पहुँचाने के लिए आवश्यक खनिज", "mr": "हिमोग्लोबिन तयार करण्यासाठी आणि शरीरात ऑक्सिजन पोहोचवण्यासाठी आवश्यक आयर्नचे प्रमाण"},
    "TIBC":           {"en": "how much iron your blood proteins can carry", "hi": "रक्त प्रोटीन द्वारा आयरन ले जाने की कुल क्षमता", "mr": "रक्तातील प्रथिनांची आयर्न वाहून नेण्याची एकूण क्षमता"},
    "Transferrin":    {"en": "transferrin, the main protein that transports iron in the blood", "hi": "ट्रांसफेरिन — रक्त में आयरन ले जाने वाला मुख्य प्रोटीन", "mr": "रक्तात आयर्न वाहून नेणाऱ्या ट्रान्सफेरिन प्रथिनाचे प्रमाण"},
    "Ferritin":       {"en": "ferritin — a protein that stores iron in the body, reflecting your iron reserves", "hi": "फेरिटिन — एक प्रोटीन जो शरीर में आयरन संग्रहीत करता है, आपके आयरन भंडार को दर्शाता है", "mr": "शरीरातील आयर्नचा साठा दर्शवणाऱ्या फेरिटिन प्रथिनाचे प्रमाण"},
    "Zinc":           {"en": "zinc, a mineral that supports immunity, healing, and metabolism", "hi": "जिंक — प्रतिरक्षा और चयापचय के लिए आवश्यक खनिज", "mr": "रोगप्रतिकारक शक्ती आणि चयापचयासाठी आवश्यक झिंकचे प्रमाण"},
    "Copper":         {"en": "copper, a trace mineral needed for enzymes, nerves, and red blood cells", "hi": "कॉपर — एंजाइम और तंत्रिका कार्य के लिए आवश्यक खनिज", "mr": "मज्जातंतू आणि एन्झाइमच्या कार्यासाठी आवश्यक कॉपरचे प्रमाण"},
    "CRP":            {"en": "CRP (C-reactive protein) — a marker of inflammation produced by the liver", "hi": "CRP (C-प्रतिक्रियाशील प्रोटीन) — यकृत द्वारा उत्पन्न सूजन का एक मार्कर", "mr": "शरीरातील जळजळ किंवा सूज दर्शवणाऱ्या सी-रिअॅक्टिव्ह प्रथिनाचे (CRP) प्रमाण"},
    "hs-CRP":         {"en": "low levels of inflammation in the body using a high-sensitivity C-reactive protein test", "hi": "शरीर में सूजन के सूक्ष्म स्तर की जाँच", "mr": "शरीरातील सूक्ष्म जळजळीची पातळी"},
    "Troponin":       {"en": "troponin — a protein released into the blood when heart muscle is damaged", "hi": "ट्रोपोनिन — हृदय की मांसपेशी क्षतिग्रस्त होने पर रक्त में छोड़ा जाने वाला प्रोटीन", "mr": "हृदयाच्या स्नायूंचे आरोग्य दर्शवणाऱ्या ट्रोपोनिन प्रथिनाचे प्रमाण"},
    "Troponin I":     {"en": "troponin I, a heart muscle protein released into the blood when heart cells are stressed", "hi": "ट्रोपोनिन I — हृदय की मांसपेशी से जुड़ा प्रोटीन", "mr": "हृदयाच्या स्नायूंचे आरोग्य दर्शवणाऱ्या ट्रोपोनिन I प्रथिनाचे प्रमाण"},
    "Troponin T":     {"en": "troponin T, a heart muscle protein released into the blood when heart cells are stressed", "hi": "ट्रोपोनिन T — हृदय की मांसपेशी से जुड़ा प्रोटीन", "mr": "हृदयाच्या स्नायूंचे आरोग्य दर्शवणाऱ्या ट्रोपोनिन T प्रथिनाचे प्रमाण"},
    "CPK":            {"en": "creatine phosphokinase, an enzyme found in muscles, the heart, and the brain", "hi": "क्रिएटिन फॉस्फोकाइनेज़ — मांसपेशियों और हृदय में पाया जाने वाला एंजाइम", "mr": "स्नायू आणि हृदयामध्ये आढळणाऱ्या CPK एन्झाइमचे प्रमाण"},
    "CPK-MB":         {"en": "the heart-specific form of creatine kinase enzyme", "hi": "हृदय की मांसपेशियों से जुड़ा CPK-MB एंजाइम", "mr": "हृदयाच्या स्नायूंशी संबंधित CPK-MB एन्झाइमचे प्रमाण"},
    "LDH":            {"en": "lactate dehydrogenase, an enzyme present in many body tissues", "hi": "लैक्टेट डिहाइड्रोजनेज़ — शरीर के विभिन्न ऊतकों में पाया जाने वाला एंजाइम", "mr": "शरीरातील विविध पेशींमध्ये आढळणाऱ्या LDH एन्झाइमचे प्रमाण"},
    "BNP":            {"en": "B-type natriuretic peptide, a hormone released by the heart", "hi": "BNP — हृदय द्वारा स्रावित हार्मोन का स्तर", "mr": "हृदयाच्या कार्याशी संबंधित BNP संप्रेरकाचे प्रमाण"},
    "NT-proBNP":      {"en": "NT-proBNP, a marker related to heart pumping workload", "hi": "NT-proBNP — हृदय के कार्य से जुड़ा संकेतक", "mr": "हृदयाच्या कार्याचा ताण दर्शवणाऱ्या NT-proBNP चे प्रमाण"},
    "Homocysteine":   {"en": "homocysteine, an amino acid in the blood linked to vitamin B levels and blood vessel health", "hi": "होमोसिस्टीन — रक्त में मौजूद एक एमिनो एसिड का स्तर", "mr": "रक्तातील होमोसिस्टीन या अमिनो अॅसिडचे प्रमाण"},
    "Prothrombin Time": {"en": "how many seconds it takes for a clot to form in a blood sample", "hi": "रक्त का थक्का जमने में लगने वाला समय", "mr": "रक्त गोठण्यासाठी लागणारा वेळ"},
    "INR":            {"en": "INR — a measure of how long it takes your blood to clot, used to monitor blood-thinning treatment", "hi": "INR — यह मापता है कि आपके खून को जमने में कितना समय लगता है, रक्त पतला करने के उपचार की निगरानी के लिए", "mr": "तुमचे रक्त गोठण्यास किती वेळ लागतो याचे मानक गुणोत्तर (INR)"},
    "APTT":           {"en": "how long it takes blood to clot along a specific clotting pathway", "hi": "रक्त के थक्के जमने की प्रक्रिया में लगने वाला समय", "mr": "रक्त गोठण्याच्या प्रक्रियेला लागणारा वेळ"},
    "Fibrinogen":     {"en": "fibrinogen, a protein essential for forming blood clots", "hi": "फाइब्रिनोजेन — रक्त का थक्का जमाने वाला प्रोटीन", "mr": "रक्त गोठण्यासाठी आवश्यक असलेल्या फायब्रिनोजेन प्रथिनाचे प्रमाण"},
    "D-Dimer":        {"en": "D-Dimer — a protein fragment produced when blood clots dissolve, used to evaluate clotting disorders", "hi": "D-डाइमर — रक्त के थक्के घुलने पर बनने वाला प्रोटीन टुकड़ा, थक्के विकारों का मूल्यांकन करता है", "mr": "रक्ताच्या गाठी विरघळताना तयार होणाऱ्या D-Dimer प्रथिन घटकाचे प्रमाण"},
    "Bleeding Time":  {"en": "how quickly small blood vessels close to stop minor bleeding", "hi": "छोटे रक्तस्राव को रुकने में लगने वाला समय", "mr": "लहान रक्तस्राव थांबण्यासाठी लागणारा वेळ"},
    "Clotting Time":  {"en": "how long it takes for blood to form a clot", "hi": "रक्त का थक्का जमने में लगने वाला समय", "mr": "रक्त गोठण्यासाठी लागणारा एकूण वेळ"},
    "Testosterone":   {"en": "the total level of testosterone hormone in your blood", "hi": "रक्त में टेस्टोस्टेरोन हार्मोन का स्तर", "mr": "रक्तातील टेस्टोस्टेरॉन संप्रेरकाची एकूण पातळी"},
    "Free Testosterone": {"en": "the unbound, active portion of testosterone hormone in your blood", "hi": "रक्त में सक्रिय फ्री टेस्टोस्टेरोन का स्तर", "mr": "रक्तातील सक्रिय मुक्त टेस्टोस्टेरॉनची पातळी"},
    "Estradiol":      {"en": "estradiol, an important estrogen hormone", "hi": "एस्ट्राडिओल — एक प्रमुख एस्ट्रोजन हार्मोन का स्तर", "mr": "एस्ट्राडिओल या इस्ट्रोजेन संप्रेरकाची पातळी"},
    "Progesterone":   {"en": "progesterone, a hormone involved in reproductive health and menstrual cycles", "hi": "प्रोजेस्टेरोन हार्मोन का स्तर", "mr": "प्रोजेस्टेरॉन संप्रेरकाची पातळी"},
    "LH":             {"en": "luteinizing hormone, which regulates reproductive hormone signaling", "hi": "ल्यूटिनाइजिंग हार्मोन (LH) का स्तर", "mr": "प्रजनन प्रणालीशी संबंधित LH संप्रेरकाची पातळी"},
    "FSH":            {"en": "follicle-stimulating hormone, which supports reproductive function", "hi": "कूप उत्तेजक हार्मोन (FSH) का स्तर", "mr": "प्रजनन कार्याशी संबंधित FSH संप्रेरकाची पातळी"},
    "Prolactin":      {"en": "prolactin, a hormone produced by the pituitary gland", "hi": "प्रोलैक्टिन — पीयूष ग्रंथि द्वारा निर्मित हार्मोन", "mr": "पिट्युटरी ग्रंथीद्वारे तयार होणाऱ्या प्रोलॅक्टिन संप्रेरकाची पातळी"},
    "Cortisol":       {"en": "cortisol, a hormone produced by the adrenal glands that helps regulate stress and metabolism", "hi": "कॉर्टिसोल — तनाव और चयापचय को नियंत्रित करने वाला हार्मोन", "mr": "ताण आणि चयापचय नियंत्रित करणाऱ्या कॉर्टिसॉल संप्रेरकाची पातळी"},
    "Insulin":        {"en": "insulin, a hormone that helps move sugar from the blood into cells for energy", "hi": "इंसुलिन — रक्त शर्करा को नियंत्रित करने वाला हार्मोन", "mr": "रक्तातील साखरेचे नियंत्रण करणाऱ्या इन्सुलिन संप्रेरकाची पातळी"},
    "ACTH":           {"en": "ACTH, a pituitary hormone that stimulates the adrenal glands", "hi": "ACTH हार्मोन का स्तर", "mr": "अ‍ॅड्रेनल ग्रंथीचे कार्य नियंत्रित करणाऱ्या ACTH संप्रेरकाची पातळी"},
    "DHEA":           {"en": "DHEA, a hormone made by the adrenal glands", "hi": "DHEA हार्मोन का स्तर", "mr": "अ‍ॅड्रेनल ग्रंथीद्वारे तयार होणाऱ्या DHEA संप्रेरकाची पातळी"},
    "DHEA-S":         {"en": "DHEA-S, a form of adrenal hormone in the blood", "hi": "DHEA-S हार्मोन का स्तर", "mr": "रक्तातील DHEA-S संप्रेरकाची पातळी"},
    "IGF-1":          {"en": "IGF-1, a hormone that reflects growth hormone activity", "hi": "IGF-1 हार्मोन का स्तर", "mr": "वाढ संप्रेरकाचे कार्य दर्शवणाऱ्या IGF-1 ची पातळी"},
    "Growth Hormone": {"en": "growth hormone, which supports growth and tissue repair", "hi": "वृद्धि हार्मोन का स्तर", "mr": "शरीराची वाढ आणि दुरुस्ती करणाऱ्या वाढ संप्रेरकाची पातळी"},
    "PTH":            {"en": "parathyroid hormone, which regulates calcium balance in the blood and bones", "hi": "पैराथायरॉइड हार्मोन — कैल्शियम संतुलन नियंत्रित करता है", "mr": "रक्तातील आणि हाडांमधील कॅल्शियमचे संतुलन राखणाऱ्या PTH संप्रेरकाची पातळी"},
    "AMH":            {"en": "anti-Mullerian hormone, a reproductive hormone marker", "hi": "AMH हार्मोन का स्तर", "mr": "प्रजनन आरोग्याशी संबंधित AMH संप्रेरकाची पातळी"},
    "ANA":            {"en": "antinuclear antibodies produced by the immune system", "hi": "एंटीन्यूक्लियर एंटीबॉडी (ANA) का स्तर", "mr": "रोगप्रतिकारक यंत्रणेद्वारे तयार होणाऱ्या अँटिन्यूक्लियर अँटीबॉडीचे (ANA) प्रमाण"},
    "Rheumatoid Factor": {"en": "rheumatoid factor antibodies in the blood", "hi": "रूमेटॉइड फैक्टर एंटीबॉडी का स्तर", "mr": "रक्तातील र्युमेटॉइड फॅक्टर अँटीबॉडीचे प्रमाण"},
    "Anti-CCP":       {"en": "anti-CCP antibodies in the blood", "hi": "एंटी-CCP एंटीबॉडी का स्तर", "mr": "रक्तातील अँटी-CCP अँटीबॉडीचे प्रमाण"},
    "ASO Titre":      {"en": "antibodies produced after a streptococcal bacterial exposure", "hi": "ASO एंटीबॉडी का स्तर", "mr": "जीवाणू संसर्गानंतर तयार होणाऱ्या ASO अँटीबॉडीचे प्रमाण"},
    "HIV Antibody":   {"en": "antibodies related to HIV screening", "hi": "HIV एंटीबॉडी का स्तर", "mr": "HIV तपासणीशी संबंधित अँटीबॉडीचे प्रमाण"},
    "HBsAg":          {"en": "hepatitis B surface antigen in the blood", "hi": "हेपेटाइटिस B सतह एंटीजन का स्तर", "mr": "रक्तातील हिपॅटायटिस B पृष्ठभाग प्रतिजनाचे (HBsAg) प्रमाण"},
    "HBsAb":          {"en": "protective antibodies against hepatitis B", "hi": "हेपेटाइटिस B सतह एंटीबॉडी का स्तर", "mr": "हिपॅटायटिस B विरुद्धच्या संरक्षक अँटीबॉडीचे प्रमाण"},
    "HCV Antibody":   {"en": "antibodies related to hepatitis C screening", "hi": "हेपेटाइटिस C एंटीबॉडी का स्तर", "mr": "हिपॅटायटिस C तपासणीशी संबंधित अँटीबॉडीचे प्रमाण"},
    "IgG":            {"en": "immunoglobulin G antibodies, which provide long-term immune protection", "hi": "इम्युनोग्लोब्युलिन G (IgG) एंटीबॉडी का स्तर", "mr": "दीर्घकालीन रोगप्रतिकारक शक्ती देणाऱ्या IgG अँटीबॉडीचे प्रमाण"},
    "IgA":            {"en": "immunoglobulin A antibodies, which protect mucosal surfaces", "hi": "इम्युनोग्लोब्युलिन A (IgA) एंटीबॉडी का स्तर", "mr": "श्लेष्मल त्वचा आणि अवयवांचे रक्षण करणाऱ्या IgA अँटीबॉडीचे प्रमाण"},
    "IgM":            {"en": "immunoglobulin M antibodies, the body's early immune response", "hi": "इम्युनोग्लोब्युलिन M (IgM) एंटीबॉडी का स्तर", "mr": "सुरुवातीच्या रोगप्रतिकारक प्रतिक्रियेतील IgM अँटीबॉडीचे प्रमाण"},
    "IgE":            {"en": "immunoglobulin E antibodies, often linked to allergic responses", "hi": "इम्युनोग्लोब्युलिन E (IgE) एंटीबॉडी का स्तर", "mr": "अॅलर्जीशी संबंधित असणाऱ्या IgE अँटीबॉडीचे प्रमाण"},
    "Complement C3":  {"en": "complement C3, an immune system protein", "hi": "कॉम्प्लीमेंट C3 प्रतिरक्षा प्रोटीन का स्तर", "mr": "रोगप्रतिकारक यंत्रणेतील कॉम्प्लिमेंट C3 प्रथिनाचे प्रमाण"},
    "Complement C4":  {"en": "complement C4, an immune system protein", "hi": "कॉम्प्लीमेंट C4 प्रतिरक्षा प्रोटीन का स्तर", "mr": "रोगप्रतिकारक यंत्रणेतील कॉम्प्लिमेंट C4 प्रथिनाचे प्रमाण"},
    "VDRL":           {"en": "antibody screening markers checked in the VDRL test", "hi": "VDRL जाँच का परिणाम", "mr": "VDRL तपासणीतील अँटीबॉडीचे प्रमाण"},
    "RPR":            {"en": "antibody screening markers checked in the RPR test", "hi": "RPR जाँच का परिणाम", "mr": "RPR तपासणीतील अँटीबॉडीचे प्रमाण"},
    "Widal Test":     {"en": "antibody titres checked in the Widal test", "hi": "विडाल जाँच का स्तर", "mr": "विडाल चाचणीतील अँटीबॉडीचे प्रमाण"},
    "PSA":            {"en": "PSA (prostate-specific antigen) — a protein produced by the prostate gland", "hi": "PSA (प्रोस्टेट-विशिष्ट एंटीजन) — प्रोस्टेट ग्रंथि द्वारा उत्पादित एक प्रोटीन", "mr": "प्रोस्टेट ग्रंथीद्वारे तयार होणाऱ्या PSA प्रथिनाचे प्रमाण"},
    "Free PSA":       {"en": "the unbound fraction of prostate-specific antigen (PSA)", "hi": "फ्री PSA का स्तर", "mr": "रक्तातील मुक्त PSA प्रथिनाचे प्रमाण"},
    "CEA":            {"en": "carcinoembryonic antigen, a blood protein marker", "hi": "CEA प्रोटीन मार्कर का स्तर", "mr": "रक्तातील CEA प्रथिन निर्देशकाचे प्रमाण"},
    "AFP":            {"en": "alpha-fetoprotein, a protein measured for monitoring", "hi": "अल्फा-फेटोप्रोटीन (AFP) का स्तर", "mr": "रक्तातील अल्फा-फेटोप्रोटीनचे (AFP) प्रमाण"},
    "CA-125":         {"en": "CA-125 protein marker levels in the blood", "hi": "CA-125 मार्कर का स्तर", "mr": "रक्तातील CA-125 निर्देशकाचे प्रमाण"},
    "CA 19-9":        {"en": "CA 19-9 protein marker levels in the blood", "hi": "CA 19-9 मार्कर का स्तर", "mr": "रक्तातील CA 19-9 निर्देशकाचे प्रमाण"},
    "CA 15-3":        {"en": "CA 15-3 protein marker levels in the blood", "hi": "CA 15-3 मार्कर का स्तर", "mr": "रक्तातील CA 15-3 निर्देशकाचे प्रमाण"},
    "Beta-hCG":       {"en": "beta-hCG hormone levels in the blood", "hi": "Beta-hCG हार्मोन का स्तर", "mr": "रक्तातील Beta-hCG संप्रेरकाची पातळी"},
    "S100":           {"en": "S100 protein levels in the blood", "hi": "S100 प्रोटीन का स्तर", "mr": "रक्तातील S100 प्रथिनाचे प्रमाण"},
    "Amylase":        {"en": "amylase, a digestive enzyme produced mainly by the pancreas and salivary glands", "hi": "एमिलेज़ — पाचन से जुड़ा एंजाइम", "mr": "स्वादुपिंड आणि लाळ ग्रंथींद्वारे तयार होणाऱ्या अॅमायलेज एन्झाइमचे प्रमाण"},
    "Lipase":         {"en": "lipase, a digestive enzyme produced by the pancreas to help break down fats", "hi": "लाइपेज़ — वसा पचाने वाला अग्नाशय एंजाइम", "mr": "चरबी पचनासाठी स्वादुपिंडाद्वारे तयार होणाऱ्या लायपेज एन्झाइमचे प्रमाण"},
    "Procalcitonin":  {"en": "procalcitonin, a protein marker that rises during significant systemic inflammation", "hi": "प्रोकैल्सिटोनिन — शरीर में सूजन का संकेतक", "mr": "शरीरातील तीव्र जळजळ दर्शवणाऱ्या प्रोकॅल्सिटोनिन प्रथिनाचे प्रमाण"},
    "Interleukin-6":  {"en": "interleukin-6, an immune signaling protein involved in inflammation", "hi": "इंटरल्यूकिन-6 — सूजन से जुड़ा प्रतिरक्षा प्रोटीन", "mr": "रोगप्रतिकारक आणि जळजळ प्रक्रियेशी संबंधित इंटरल्युकिन-6 प्रथिनाचे प्रमाण"},
    "G6PD":           {"en": "G6PD enzyme activity, which helps protect red blood cells from stress", "hi": "G6PD एंजाइम की सक्रियता", "mr": "लाल रक्तपेशींचे संरक्षण करणाऱ्या G6PD एन्झाइमची कार्यक्षमता"},
    "Reticulocyte Count": {"en": "the proportion of young, newly formed red blood cells in your blood", "hi": "रक्त में नई बनी लाल रक्त कोशिकाओं का प्रतिशत", "mr": "रक्तातील नवीन तयार झालेल्या तरुण लाल रक्तपेशींचे प्रमाण"},
    "Peripheral Blood Smear": {"en": "the appearance, size, and shape of blood cells under a microscope", "hi": "माइक्रोस्कोप द्वारा रक्त कोशिकाओं के आकार और रूप की जाँच", "mr": "सूक्ष्मदर्शकाखाली तपासलेल्या रक्तपेशींचा आकार आणि स्वरूप"},
    "Hemoglobin Electrophoresis": {"en": "the different types of hemoglobin present in your blood", "hi": "रक्त में मौजूद विभिन्न प्रकार के हीमोग्लोबिन का अनुपात", "mr": "रक्तातील हिमोग्लोबिनच्या विविध प्रकारांचे प्रमाण"},
    "Fecal Occult Blood": {"en": "the presence of hidden (microscopic) blood in a stool sample", "hi": "मल के नमूने में छिपे हुए रक्त की उपस्थिति", "mr": "मलाच्या नमुन्यातील सूक्ष्म रक्ताचे प्रमाण"},
    "Blood Culture":  {"en": "whether microorganisms grow from a blood sample", "hi": "रक्त के नमूने में सूक्ष्मजीवों की उपस्थिति", "mr": "रक्ताच्या नमुन्यातील सूक्ष्मजीवांची वाढ"},
    "Urine Culture":  {"en": "whether microorganisms grow from a urine sample", "hi": "मूत्र के नमूने में सूक्ष्मजीवों की उपस्थिति", "mr": "लघवीच्या नमुन्यातील सूक्ष्मजीवांची वाढ"},
    "Stool Examination": {"en": "the physical and microscopic characteristics of a stool sample", "hi": "मल के नमूने की सामान्य जाँच", "mr": "मलाच्या नमुन्याची सामान्य तपासणी"},
    "Dengue NS1 Antigen": {"en": "dengue NS1 viral antigen levels in a blood sample", "hi": "डेंगू NS1 एंटीजन का स्तर", "mr": "रक्तातील डेंग्यू NS1 प्रतिजनाचे प्रमाण"},
    "Malaria Parasite": {"en": "the presence of malaria parasites in a blood sample", "hi": "रक्त में मलेरिया परजीवी की उपस्थिति", "mr": "रक्तातील मलेरिया परजीवींची उपस्थिती"},
    "Typhoid Test":   {"en": "markers checked for typhoid screening", "hi": "टायफॉइड जाँच का स्तर", "mr": "टायफॉइड तपासणीतील घटकांचे प्रमाण"},
    "COVID-19 Antigen": {"en": "viral antigen markers checked in a COVID-19 test", "hi": "कोविड-19 एंटीजन जाँच का परिणाम", "mr": "कोविड-19 प्रतिजन तपासणीतील प्रमाण"},
    "COVID-19 Antibody": {"en": "antibodies developed against COVID-19", "hi": "कोविड-19 एंटीबॉडी का स्तर", "mr": "कोविड-19 विरुद्धच्या अँटीबॉडीचे प्रमाण"},
    "ANCA":           {"en": "ANCA antibodies in the blood", "hi": "ANCA एंटीबॉडी का स्तर", "mr": "रक्तातील ANCA अँटीबॉडीचे प्रमाण"},
    "Anti-dsDNA":     {"en": "anti-dsDNA antibodies in the blood", "hi": "एंटी-dsDNA एंटीबॉडी का स्तर", "mr": "रक्तातील अँटी-dsDNA अँटीबॉडीचे प्रमाण"},
    "Microalbumin":   {"en": "small amounts of albumin protein in the urine", "hi": "मूत्र में एल्बुमिन प्रोटीन की सूक्ष्म मात्रा", "mr": "लघवीतील अल्ब्युमिन प्रथिनाचे सूक्ष्म प्रमाण"},
    "24-Hour Urine Protein": {"en": "total protein passed in the urine over 24 hours", "hi": "24 घंटे में मूत्र में निकलने वाले कुल प्रोटीन की मात्रा", "mr": "24 तासांत लघवीतून बाहेर पडणाऱ्या एकूण प्रथिनांचे प्रमाण"},
    "Urine Protein":  {"en": "the level of protein in a urine sample", "hi": "मूत्र के नमूने में प्रोटीन का स्तर", "mr": "लघवीच्या नमुन्यातील प्रथिनांचे प्रमाण"},
    "Urine Glucose":  {"en": "the level of glucose (sugar) in a urine sample", "hi": "मूत्र के नमूने में शर्करा का स्तर", "mr": "लघवीच्या नमुन्यातील साखरेचे प्रमाण"},
    "Urine pH":       {"en": "how acidic or alkaline your urine sample is", "hi": "मूत्र के नमूने का pH (अम्लीयता या क्षारीयता)", "mr": "लघवीच्या नमुन्याची आम्लता किंवा अल्कधर्मी पातळी"},
    "Urine Specific Gravity": {"en": "how concentrated your urine sample is compared to water", "hi": "मूत्र की सांद्रता (विशिष्ट गुरुत्व)", "mr": "लघवीच्या नमुन्याची घनता"},
    "Urine Pus Cells": {"en": "the number of pus cells (white blood cells) seen in a urine sample", "hi": "मूत्र के नमूने में पस कोशिकाओं की संख्या", "mr": "लघवीच्या नमुन्यातील पस पेशींची संख्या"},
    "Urine WBC":      {"en": "the number of white blood cells in a urine sample", "hi": "मूत्र में श्वेत रक्त कोशिकाओं की संख्या", "mr": "लघवीतील पांढऱ्या रक्तपेशींची संख्या"},
    "Urine RBC":      {"en": "the number of red blood cells in a urine sample", "hi": "मूत्र में लाल रक्त कोशिकाओं की संख्या", "mr": "लघवीतील लाल रक्तपेशींची संख्या"},
    "Urobilinogen":   {"en": "urobilinogen, a substance formed from bilirubin breakdown in the urine", "hi": "मूत्र में यूरोबिलिनोजेन का स्तर", "mr": "लघवीतील युरोबिलिनोजेनचे प्रमाण"},
    "Urine Ketones":  {"en": "ketones in the urine, which form when the body uses fat for energy", "hi": "मूत्र में कीटोन का स्तर", "mr": "लघवीतील किटोन घटकांचे प्रमाण"},
}


def _get_description(canonical: str, lang: str) -> str:
    """Returns the description of what the test measures in the target language."""
    entry = _TEST_DESCRIPTIONS.get(canonical)
    if entry:
        return entry.get(lang) or entry.get("en", "")
    # Generic fallback (used when Gemini is not available and test is unknown)
    generic = {
        "en": "a value measured in this laboratory test",
        "hi": "इस प्रयोगशाला जाँच में मापा गया एक मान",
        "mr": "या प्रयोगशाळा चाचणीत तपासले जाणारे प्रमाण",
    }
    return generic.get(lang, generic["en"])


# ─────────────────────────────────────────────────────────────────────────────
# 5.  Status label translations
# ─────────────────────────────────────────────────────────────────────────────

STATUS_LABELS: dict[str, dict[str, str]] = {
    "Low":                 {"en": "Low",                          "hi": "कम",                                    "mr": "कमी"},
    "Normal":              {"en": "Normal",                       "hi": "सामान्य",                               "mr": "सामान्य"},
    "High":                {"en": "High",                         "hi": "अधिक",                                  "mr": "जास्त"},
    "Unable to determine": {"en": "Unable to determine",          "hi": "निर्धारित नहीं किया जा सकता",           "mr": "निर्धारित करता येत नाही"},
}


def translated_status(status: str, lang: str) -> str:
    entry = STATUS_LABELS.get(status)
    if not entry:
        return status
    return entry.get(lang, status)


# ─────────────────────────────────────────────────────────────────────────────
# 6.  Safety notices
# ─────────────────────────────────────────────────────────────────────────────

SAFETY_NOTICES: dict[str, str] = {
    "en": (
        "For educational/report-understanding purposes only. This does not "
        "provide diagnosis or treatment. Consult a qualified healthcare professional."
    ),
    "hi": (
        "केवल शैक्षिक/रिपोर्ट समझने के उद्देश्य से। यह निदान या उपचार प्रदान "
        "नहीं करता। कृपया किसी योग्य स्वास्थ्य विशेषज्ञ से सलाह लें।"
    ),
    "mr": (
        "केवळ शैक्षणिक आणि अहवाल समजून घेण्याच्या उद्देशाने. ही माहिती कोणतेही "
        "निदान किंवा उपचार देत नाही. कृपया पात्र डॉक्टरांचा सल्ला घ्या."
    ),
}


# ─────────────────────────────────────────────────────────────────────────────
# 7.  Build complete patient-friendly explanations
# ─────────────────────────────────────────────────────────────────────────────

def _normalize_status_label(status: str) -> str:
    s = str(status or "").strip().lower()
    if s == "low":
        return "Low"
    if s == "normal":
        return "Normal"
    if s == "high":
        return "High"
    return "Unable to determine"


def _join_summary_parts(parts: list[str], conj: str) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} {conj} {parts[1]}"
    return f"{', '.join(parts[:-1])} {conj} {parts[-1]}"


def build_report_summary(tests: list, lang: str) -> str:
    """Builds a patient-friendly summary of analyzed test counts in the target language."""
    total = len(tests)
    counts = {"Low": 0, "Normal": 0, "High": 0, "Unable to determine": 0}
    for t in tests:
        raw_st = t.get("status") if isinstance(t, dict) else getattr(t, "status", "")
        counts[_normalize_status_label(raw_st)] += 1

    low = counts["Low"]
    normal = counts["Normal"]
    high = counts["High"]
    uncertain = counts["Unable to determine"]

    if lang == "mr":
        total_noun = "चाचणीचे" if total == 1 else "चाचण्यांचे"
        parts = []
        if normal:
            parts.append(f"{normal} सामान्य")
        if low:
            parts.append(f"{low} कमी")
        if high:
            parts.append(f"{high} जास्त")
        if uncertain:
            uncertain_noun = "चाचणीची" if uncertain == 1 else "चाचण्यांची"
            parts.append(f"{uncertain} {uncertain_noun} संदर्भ श्रेणी निश्चित करता आली नाही")
        if total > 0 and normal == total:
            return (
                f"या अहवालात एकूण {total} {total_noun} विश्लेषण केले आहे आणि सर्व निकाल अहवालातील संदर्भ श्रेणीत (सामान्य) आहेत. "
                "अधिक माहितीसाठी पात्र डॉक्टरांचा सल्ला घ्या."
            )
        breakdown = _join_summary_parts(parts, "आणि")
        advice = (
            "कृपया संदर्भ श्रेणीबाहेरील किंवा अनिश्चित निकालांबद्दल पात्र डॉक्टरांचा सल्ला घ्या."
            if (low or high or uncertain)
            else "अधिक माहितीसाठी पात्र डॉक्टरांचा सल्ला घ्या."
        )
        return f"या अहवालात एकूण {total} {total_noun} विश्लेषण केले आहे: {breakdown}. {advice}".strip()

    if lang == "hi":
        total_noun = "जाँच" if total == 1 else "जाँचों"
        parts = []
        if normal:
            parts.append(f"{normal} सामान्य")
        if low:
            parts.append(f"{low} कम")
        if high:
            parts.append(f"{high} अधिक")
        if uncertain:
            parts.append(f"{uncertain} की संदर्भ सीमा निर्धारित नहीं की जा सकी")
        if total > 0 and normal == total:
            return (
                f"इस रिपोर्ट में कुल {total} {total_noun} का विश्लेषण किया गया है और सभी परिणाम रिपोर्ट की संदर्भ सीमा के भीतर (सामान्य) हैं। "
                "अधिक जानकारी के लिए कृपया किसी योग्य स्वास्थ्य विशेषज्ञ से सलाह लें।"
            )
        breakdown = _join_summary_parts(parts, "और")
        advice = (
            "कृपया सीमा से बाहर या अनिश्चित परिणामों के बारे में किसी योग्य स्वास्थ्य विशेषज्ञ से चर्चा करें।"
            if (low or high or uncertain)
            else "अधिक जानकारी के लिए कृपया किसी योग्य स्वास्थ्य विशेषज्ञ से सलाह लें।"
        )
        return f"इस रिपोर्ट में कुल {total} {total_noun} का विश्लेषण किया गया है: {breakdown}। {advice}".strip()

    test_noun = "test" if total == 1 else "tests"
    if total > 0 and normal == total:
        return (
            f"Analyzed {total} {test_noun}: all results are within the printed reference ranges (Normal). "
            "Please discuss any questions with a qualified healthcare professional."
        )
    parts = []
    if normal:
        parts.append(f"{normal} Normal")
    if low:
        parts.append(f"{low} Low")
    if high:
        parts.append(f"{high} High")
    if uncertain:
        parts.append(f"{uncertain} Unable to determine")
    breakdown = _join_summary_parts(parts, "and")
    advice = (
        "Please discuss out-of-range or undetermined results with a qualified healthcare professional."
        if (low or high or uncertain)
        else "Please discuss these results with a qualified healthcare professional."
    )
    return f"Analyzed {total} {test_noun}: {breakdown}. {advice}".strip()


def build_explanation(
    canonical: str,
    lang: str,
    status: str,
    value: str,
    unit: str,
    reference_text: str,
) -> str:
    """
    Builds a complete patient-friendly explanation in the target language.

    For tests in the local dictionary → instant template-based generation.
    For unknown tests → falls through to dynamic_translation (Gemini).
    Never changes value, unit, reference_text, or status.
    Never diagnoses or prescribes.
    """
    norm_status = _normalize_status_label(status)
    # If test is known locally, use templates (fast, always works offline)
    is_known = canonical in _TEST_NAMES or canonical in _TEST_DESCRIPTIONS

    if is_known:
        t_name = translated_test_name(canonical, lang)
        description = _get_description(canonical, lang)
        if lang == "hi":
            return _build_hi(t_name, description, norm_status, value, unit, reference_text)
        elif lang == "mr":
            return _build_mr(t_name, description, norm_status, value, unit, reference_text)
        else:
            return _build_en(t_name, description, norm_status, value, unit, reference_text)

    # Unknown test → use dynamic Gemini-based generation
    try:
        from modules.dynamic_translation import translate_unknown_test
        result = translate_unknown_test(canonical, lang, norm_status, value, unit, reference_text)
        return result.explanation
    except Exception:
        desc = _get_description(canonical, lang)
        if lang == "mr":
            return _build_mr("ही प्रयोगशाळा चाचणी", desc, norm_status, value, unit, reference_text)
        if lang == "hi":
            return _build_hi("यह प्रयोगशाला जाँच", desc, norm_status, value, unit, reference_text)
        return _build_en(canonical, desc, norm_status, value, unit, reference_text)


def _build_en(name: str, desc: str, status: str, value: str, unit: str, ref: str) -> str:
    unit_str = f" {unit}" if unit else ""
    has_ref = bool(ref and str(ref).strip() and str(ref).strip() != "Not printed on report")
    ref_str = f" ({ref})" if has_ref else ""
    base = f"{name} measures {desc}."
    suffix = " This result alone does not determine the cause. Please discuss this with a qualified healthcare professional."
    if status == "Normal":
        return f"{base} Your result of {value}{unit_str} is within the reference range on your report{ref_str}.{suffix}"
    if status == "Low":
        return f"{base} Your result of {value}{unit_str} is below the reference range on your report{ref_str}.{suffix}"
    if status == "High":
        return f"{base} Your result of {value}{unit_str} is above the reference range on your report{ref_str}.{suffix}"
    return (
        f"{base} Your result is {value}{unit_str}. "
        "We could not reliably determine the reference range for this test from your report. "
        "Please check this with a qualified healthcare professional."
    )


def _build_hi(name: str, desc: str, status: str, value: str, unit: str, ref: str) -> str:
    unit_str = f" {unit}" if unit else ""
    has_ref = bool(ref and str(ref).strip() and str(ref).strip() != "Not printed on report")
    ref_str = f" ({ref})" if has_ref else ""
    base = f"{name} की जाँच {desc} को मापती है।"
    suffix = " केवल इस परिणाम से कारण निर्धारित नहीं किया जा सकता। कृपया इस परिणाम के बारे में किसी योग्य स्वास्थ्य विशेषज्ञ से चर्चा करें।"
    if status == "Normal":
        return f"{base} आपका परिणाम {value}{unit_str} है, जो आपकी रिपोर्ट पर छपी संदर्भ सीमा{ref_str} के भीतर है।{suffix}"
    if status == "Low":
        return f"{base} आपका परिणाम {value}{unit_str} है, जो आपकी रिपोर्ट पर छपी संदर्भ सीमा{ref_str} से कम है।{suffix}"
    if status == "High":
        return f"{base} आपका परिणाम {value}{unit_str} है, जो आपकी रिपोर्ट पर छपी संदर्भ सीमा{ref_str} से अधिक है।{suffix}"
    return (
        f"{base} आपका परिणाम {value}{unit_str} है। "
        "हम आपकी रिपोर्ट से इस जाँच की संदर्भ सीमा विश्वसनीय रूप से नहीं पढ़ सके। "
        "कृपया किसी योग्य स्वास्थ्य विशेषज्ञ से इसकी जाँच कराएँ।"
    )


def _build_mr(name: str, desc: str, status: str, value: str, unit: str, ref: str) -> str:
    unit_str = f" {unit}" if unit else ""
    has_ref = bool(ref and str(ref).strip() and str(ref).strip() != "Not printed on report")
    ref_str = f" ({ref})" if has_ref else ""
    desc_clean = desc.strip()
    verb = (
        "तपासते"
        if desc_clean.endswith(("उपस्थिती", "वाढ", "तपासणी", "आकार आणि स्वरूप"))
        else "मोजते"
    )
    base = f"{name} ही चाचणी {desc_clean} {verb}."
    suffix = " केवळ या निकालावरून कारण निश्चित करता येत नाही. कृपया या निकालाबद्दल पात्र डॉक्टरांशी चर्चा करा."
    if status == "Normal":
        return f"{base} तुमचा निकाल {value}{unit_str} आहे, जो तुमच्या अहवालातील संदर्भ श्रेणीत{ref_str} येतो.{suffix}"
    if status == "Low":
        return f"{base} तुमचा निकाल {value}{unit_str} आहे, जो तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा{ref_str} कमी आहे.{suffix}"
    if status == "High":
        return f"{base} तुमचा निकाल {value}{unit_str} आहे, जो तुमच्या अहवालातील संदर्भ श्रेणीपेक्षा{ref_str} जास्त आहे.{suffix}"
    return (
        f"{base} तुमचा निकाल {value}{unit_str} आहे. "
        "तुमच्या अहवालातून या चाचणीची संदर्भ श्रेणी अचूकपणे वाचता आली नाही. "
        "कृपया पात्र डॉक्टरांकडून याची तपासणी करून घ्या."
    )
