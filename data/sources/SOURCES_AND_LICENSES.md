# Dataset Sources, Licensing, and Attribution Register

This register records every external dataset investigated for the **Suraksha Health Insurance — Planner–Executor Cashless Claim Processing** project, including its official source URL, verified license and redistribution terms, actual sample counts, clinical/OCR relevance, and local acquisition status.

> [!IMPORTANT]
> **Compliance Rule:** US Medicare (CMS DE-SynPUF) and US synthetic EHR (Synthea) records are used strictly as structural/clinical reference seeds (stay duration patterns, multi-diagnosis/procedure co-occurrence, LOINC lab test structure, SNOMED/ICD-10 medical terminology). **US Medicare payment rules are never applied.** All generated Suraksha documents use fictional Indian patients, fictional Indian hospitals, INR billing formats, and IRDAI-aligned Indian health insurance policy rules.
>
> **Label Separation Rule:** Supplementary OCR benchmark samples (e.g., CORD v2 receipts) are kept completely separate from Suraksha claim ground truth and are never merged into medical insurance evaluation labels.

---

## 1. Source Inventory & License Matrix

| # | Dataset | Category | Source URL | Verified License / Terms | Official Sample Count | Redistribution / Repo Status | Local Path / Notes |
|---|---------|----------|------------|--------------------------|-----------------------|------------------------------|--------------------|
| 1 | **Synthea Sample Synthetic Patient Records (CSV)** | Synthetic EHR & Claims | https://synthetichealth.github.io/downloads.html (generator: https://github.com/synthetichealth/synthea) | Generator: **Apache License 2.0**. SyntheticMass sample data: free from cost, privacy, and security restrictions; unrestricted secondary use for academia, research, industry, and government with citation. | 100-patient latest CSV bundle (contains 112 patients, 7,548 encounters including 148 inpatient / 220 emergency, 4,017 conditions, 19,245 procedures, 6,468 medications, 86,168 observations, 14,016 claims, 141,300 claim transactions) | **Permitted — Downloaded** (CSV sample used as synthetic clinical seed material; archive excluded from git commits) | `data/raw/permitted_public_datasets/synthea_100_csv/` |
| 2 | **CMS 2008–2010 DE-SynPUF (Sample 1 Inpatient Claims)** | Synthetic Healthcare Claims | https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files | **CMS Public Use Data** — free public download subject to CMS Data Disclaimer & User Agreement (no re-identification attempts, review User Manual/DUG before analysis, cite CMS, do not misrepresent altered derivatives as official CMS releases). | Full DE-SynPUF: 20 subsamples (~2.3M synthetic beneficiaries across 2008–2010). Downloaded **Sample 1 Inpatient Claims**: 66,773 claim rows (81 columns) + Data Users Document (`synpuf_dug.pdf`, 34 pages). | **Permitted — Downloaded** (public-use synthetic reference only; archive excluded from git commits) | `data/raw/permitted_public_datasets/cms_de_synpuf_sample1/` |
| 3 | **CORD v2 (Consolidated Receipt Dataset)** | OCR & Document Parsing Benchmark | https://github.com/clovaai/cord (`naver-clova-ix/cord-v2` on Hugging Face) | **Creative Commons Attribution 4.0 International (CC BY 4.0)** | 1,000 Indonesian receipt images with word boxes and semantic parse annotations (800 train / 100 validation / 100 test; full internal collection >11,000 receipts). | **Permitted — Subset Downloaded** (50 test samples downloaded via public Hugging Face Datasets Server API with CC-BY-4.0 attribution for supplementary OCR/receipt testing only) | `data/raw/permitted_public_datasets/cord_v2_sample/` |
| 4 | **ICDAR 2019 SROIE** | OCR & Receipt IE Benchmark | https://rrc.cvc.uab.es/?ch=13 | Requires user account registration on the ICDAR Robust Reading Competition (RRC) portal to access downloads; no open redistribution grant on public overview/download gate. | 1,000 scanned receipt images (600 trainval / 400 test) with bounding boxes, transcripts, and 4 key fields (`company`, `date`, `address`, `total`). | **Not Downloaded / Not Redistributed** (download gated behind portal registration; no login/access bypass performed and no unauthorized mirrors copied) | Obtain manually after registering at https://rrc.cvc.uab.es/?ch=13&com=downloads |
| 5 | **FUNSD (Form Understanding in Noisy Scanned Documents)** | Noisy Form OCR & Understanding | https://guillaumejaume.github.io/FUNSD/ | **EPFL-LTS5 Terms of Use:** non-commercial, research, and educational use only (18+); images originate from RVL-CDIP and remain governed by third-party copyright where licensee is solely responsible for clearances. | 199 noisy scanned form pages (149 train / 50 test), 31,485 words, 9,707 semantic entities, 5,304 relations. | **Not Copied / Not Redistributed** (copyrighted RVL-CDIP source imagery & EPFL terms make redistribution in repository inappropriate) | Obtain directly from https://guillaumejaume.github.io/FUNSD/download after reviewing https://guillaumejaume.github.io/FUNSD/work |
| 6 | **Suraksha Synthetic Health Insurance Claims Dataset (Primary)** | Indian Cashless Health Insurance Document Packages | Generated locally by `scripts/build_dataset.py` (this repository) | Project synthetic data generated cleanly with reproducible seeds (`seed=20261206`) using fictional Indian names, hospitals, policies, and INR figures. | **250 claim packages × 5 documents = 1,250 documents** (175 train / 37 validation / 38 test) + **1 separate preserved case study (`C-7781`, 5 documents)**. | **Primary Project Dataset** (stored locally under `data/generated/` and `data/annotations/`, reproducible from code) | `data/generated/`, `data/annotations/`, `data/case_studies/C-7781/` |

---

## 2. Detailed Provenance, Relevance & Usage Rules

### A. Healthcare Claims & Synthetic Medical Data

#### 1. Synthea (`synthetichealth/synthea` & `downloads.html`)
- **URL:** https://github.com/synthetichealth/synthea and https://synthetichealth.github.io/downloads.html
- **License & Redistribution:** Software under **Apache License 2.0**. Pre-generated SyntheticMass data is explicitly documented as free from cost, privacy, and security restrictions and usable without restriction for academia, research, industry, and government with citation.
- **How Used:** We downloaded the official 100-patient latest CSV archive (`synthea_sample_data_csv_latest.zip`, 8,986,435 bytes) to inspect authentic clinical encounter distributions (inpatient/emergency stays, SNOMED-CT/ICD-style diagnoses, procedure descriptions, LOINC lab observations, and prescription medications). These clinical motifs inform realistic diagnosis–procedure–medication–lab coherence in our Indian inpatient claim scenarios.
- **Required Citation:**
  > Jason Walonoski, Mark Kramer, Joseph Nichols, Andre Quina, Chris Moesel, Dylan Hall, Carlton Duffett, Kudakwashe Dube, Thomas Gallagher, Scott McLachlan, *"Synthea: An approach, method, and software mechanism for generating synthetic patients and the synthetic electronic health care record"*, Journal of the American Medical Informatics Association (JAMIA), Volume 25, Issue 3, March 2018, Pages 230–238, https://doi.org/10.1093/jamia/ocx079.

#### 2. CMS 2008–2010 Data Entrepreneurs' Synthetic Public Use File (DE-SynPUF)
- **URL:** https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files
- **Sample Page:** https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files/cms-2008-2010-data-entrepreneurs-synthetic-public-use-file-de-synpuf/de10-sample-1
- **License & Terms:** Public Use Data provided free of charge by CMS under the CMS Data Disclaimer – User Agreement – Public Use Data. Users must read `synpuf_dug.pdf`, must not attempt re-identification, must cite CMS as source, and must not represent altered/reprocessed files as official CMS releases.
- **How Used:** Downloaded `de1_0_2008_to_2010_inpatient_claims_sample_1.zip` (4,162,147 bytes; 66,773 inpatient claim rows) and `synpuf_dug.pdf` (1,012,165 bytes; 34 pages). Used solely as reference for inpatient length-of-stay (`CLM_UTLZTN_DAY_CNT`: median 4 days in first 5,000 rows) and multi-diagnosis / multi-procedure claim structure. US Medicare DRGs, deductibles, and USD figures are **not** used.
- **Required Attribution:**
  > Centers for Medicare & Medicaid Services (CMS), *2008–2010 Data Entrepreneurs' Synthetic Public Use File (DE-SynPUF), Sample 1 Inpatient Claims*, U.S. Department of Health and Human Services.

---

### B. OCR & Document Understanding Benchmarks (Supplementary Only)

#### 3. CORD v2 (`clovaai/cord` / `naver-clova-ix/cord-v2`)
- **URL:** https://github.com/clovaai/cord and https://huggingface.co/datasets/naver-clova-ix/cord-v2
- **License & Redistribution:** **Creative Commons Attribution 4.0 International (CC BY 4.0)** (`LICENSE` / `README.md` in `clovaai/cord`). Permits copying, redistribution, and adaptation with attribution.
- **Relevance & Boundary:** Real-world photographed retail/restaurant receipts in Indonesia with multi-level line item totals and OCR bounding boxes. Useful purely as a supplementary OCR/receipt-layout stress test (`char/word` OCR robustness on photographed receipts); **not** medical bills and **never** mixed into Suraksha insurance labels or evaluation splits.
- **Required Citation:**
  > Park, Seunghyun et al., *"CORD: A Consolidated Receipt Dataset for Post-OCR Parsing"*, Document Intelligence Workshop at NeurIPS, 2019 (CC BY 4.0).

#### 4. ICDAR 2019 SROIE (Not Redistributed)
- **URL:** https://rrc.cvc.uab.es/?ch=13
- **Access & Terms:** Official download section (`?ch=13&com=downloads`) requires registering an account on the RRC portal. Because automated downloads would bypass the registration gate and community mirrors vary in license claims, **no SROIE files are stored in this repository**.
- **Manual Acquisition Instructions:** Register an account at https://rrc.cvc.uab.es/, navigate to Challenges → SROIE 2019 → Downloads, and download `trainval` (600 receipts) and `test` (400 receipts) under RRC competition terms.

#### 5. FUNSD (Not Redistributed)
- **URL:** https://guillaumejaume.github.io/FUNSD/
- **License & Terms:** EPFL-LTS5 Terms of Use restrict usage to **non-commercial, research, and educational purposes** (users 18+) and state that underlying scanned images come from RVL-CDIP and remain governed by copyright requiring user clearance responsibility. Accordingly, **FUNSD files are not copied into this repository**.
- **Manual Acquisition Instructions:** Review https://guillaumejaume.github.io/FUNSD/work and, if eligible under those non-commercial research terms, download `dataset.zip` (199 forms: 149 train / 50 test) directly from https://guillaumejaume.github.io/FUNSD/download into an external scratch folder outside git tracking.
