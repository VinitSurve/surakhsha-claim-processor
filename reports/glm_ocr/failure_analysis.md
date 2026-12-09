# GLM-OCR & Pipeline Failure Analysis

## OCR Backend `tesseract`: 10 / 189 scans had OCR/field misses
- `CLM-0186_claim_form.pdf` (`clean_scan`): ok=True cer=0.1944 wer=0.2657 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0177_claim_form.pdf` (`noisy_blurred_scan`): ok=True cer=0.1963 wer=0.2657 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0192_claim_form.pdf` (`skewed_scan`): ok=True cer=0.1963 wer=0.2695 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0202_hospital_bill.pdf` (`low_res_scan`): ok=True cer=0.2743 wer=0.345 cls_ok=True missed_fields=['printed_bill_total'] err=None
- `CLM-0207_claim_form.pdf` (`clean_scan`): ok=True cer=0.1982 wer=0.2746 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0211_claim_form.pdf` (`noisy_blurred_scan`): ok=True cer=0.1819 wer=0.25 cls_ok=True missed_fields=['patient_id'] err=None
- `CLM-0212_claim_form.pdf` (`low_res_scan`): ok=True cer=0.1988 wer=0.2714 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0237_claim_form.pdf` (`noisy_blurred_scan`): ok=True cer=0.1986 wer=0.2878 cls_ok=True missed_fields=['claimed_total'] err=None
- `CLM-0240_discharge_summary.pdf` (`faint_text_scan`): ok=True cer=0.1576 wer=0.2294 cls_ok=True missed_fields=['policy_id'] err=None
- `CLM-0247_claim_form.pdf` (`noisy_blurred_scan`): ok=True cer=0.1837 wer=0.2609 cls_ok=True missed_fields=['doctor_nursing'] err=None

## OCR Backend `glm_ocr`: 22 / 189 scans had OCR/field misses
- `CLM-0198_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.358 wer=0.5891 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0187_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.3619 wer=0.5862 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0205_hospital_bill.pdf` (`clean_scan`): ok=True cer=0.3531 wer=0.5833 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0177_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.358 wer=0.5862 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0184_hospital_bill.pdf` (`clean_scan`): ok=True cer=0.3635 wer=0.5891 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0185_prescription_or_lab.pdf` (`noisy_blurred_scan`): ok=True cer=0.685 wer=0.8182 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0192_hospital_bill.pdf` (`clean_scan`): ok=True cer=0.3705 wer=0.5941 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0193_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.361 wer=0.5862 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0195_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.3669 wer=0.5891 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0202_hospital_bill.pdf` (`low_res_scan`): ok=True cer=0.3706 wer=0.6 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0204_prescription_or_lab.pdf` (`noisy_blurred_scan`): ok=True cer=0.7239 wer=0.85 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0207_prescription_or_lab.pdf` (`low_res_scan`): ok=True cer=0.6872 wer=0.8182 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0209_hospital_bill.pdf` (`noisy_blurred_scan`): ok=True cer=0.3624 wer=0.5862 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0211_prescription_or_lab.pdf` (`clean_scan`): ok=True cer=0.688 wer=0.8333 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0217_hospital_bill.pdf` (`clean_scan`): ok=True cer=0.3649 wer=0.5891 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0218_prescription_or_lab.pdf` (`skewed_scan`): ok=True cer=0.69 wer=0.835 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0227_hospital_bill.pdf` (`noisy_blurred_scan`): ok=True cer=0.3694 wer=0.5911 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0227_hospital_bill_duplicate.pdf` (`noisy_blurred_scan`): ok=True cer=0.3917 wer=0.5517 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0228_hospital_bill.pdf` (`clean_scan`): ok=True cer=0.3683 wer=0.598 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0240_hospital_bill.pdf` (`faint_text_scan`): ok=True cer=0.3904 wer=0.549 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None
- `CLM-0247_prescription_or_lab.pdf` (`faint_text_scan`): ok=True cer=0.6623 wer=0.79 cls_ok=True missed_fields=['claim_id', 'patient_id'] err=None
- `CLM-0250_hospital_bill.pdf` (`low_res_scan`): ok=True cer=0.3599 wer=0.5891 cls_ok=True missed_fields=['claim_id', 'patient_id', 'policy_id', 'stay_days'] err=None

## Pipeline `tesseract + Qwen3:8B`: 0 / 11 claims flagged

## Pipeline `glm_ocr + Qwen3:8B`: 0 / 11 claims flagged

