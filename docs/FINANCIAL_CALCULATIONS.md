# Deterministic Financial Calculations & `C-7781` Reference Verification

All monetary figures in Suraksha are computed deterministically in INR using `decimal.Decimal` (`ROUND_HALF_EVEN`) inside [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py) — **never** by LLM arithmetic.

## 1. Exact Calculation & Cascading Order (`calculate_payout`)

1. **Input Validation:** `stay_days > 0` (`int`); non-negative monetary fields (`room_rent_per_day`, `doctor_nursing`, `medicines`, `consumables`, `sum_insured`, `room_rent_limit`, `prior_utilized_sum_insured`, `deductible`, optional `icu_limit_per_day`/`icu_days`/`icu_charge_per_day`/`disease_sublimit`); `0 <= co_payment_pct <= 100` (`parse_percentage` handles `0%`–`100%`); gross bill `> 0`. Ambiguous/missing amounts (`parse_inr_amount` -> `None`) trigger holds rather than fabricated guesses.
2. **Room Rent Excess & Proportionate Deduction:** When `room_rent_limit > 0` and `room_rent_per_day > room_rent_limit`:
   - `room_rent_excess_deduction = (room_rent_per_day - room_rent_limit) * stay_days`
   - `proportionate_deduction = doctor_nursing * ((room_rent_per_day - room_rent_limit) / room_rent_per_day)`
3. **Consumables, ICU Sub-Limit Excess & Explicit Exclusions:** Subtract `excluded_consumables_deduction` (`consumables_covered == False`), `icu_excess_deduction` (`icu_days * (icu_charge_per_day - icu_limit_per_day)` when over limit), and `other_exclusions_deduction` from reconciled gross to get `raw_eligible` *(stored in `eligible_amount_before_copay` legacy dict key alongside `expected_eligible_amount`)*.
4. **Deductible, Disease Sub-Limit & Remaining Sum-Insured Cap:**
   - Subtract `min(raw_eligible, deductible)` -> `after_deductible`
   - Apply `min(after_deductible, disease_sublimit)` (if `disease_sublimit` set) -> `after_sublimit`
   - Cap at `remaining_sum_insured = max(0, sum_insured - prior_utilized_sum_insured)` -> `capped_eligible` (`expected_eligible_amount`)
5. **Co-Payment & Authority Hold:**
   - `co_payment_deduction = capped_eligible * (co_payment_pct / 100)`
   - `net_calculated_payout = capped_eligible - co_payment_deduction`
   - When `policy_status != "active"` or `hold_or_reject=True`, `expected_payout = 0.0` (top-level `res["provisional_payout"]` reflects provisional amount only when not held, and `TASK-005["expected_payout"]` always remains `0.0` until `HumanDecisionAuditLog` sign-off).

## 2. Exact `C-7781` Case-Study Verification

| Line Item / Metric | Calculation | Amount (INR) |
|---|---|---:|
| Sum Insured & Room Rent Limit | 1% of ₹5,00,000/day | ₹5,00,000.00 / ₹5,000.00/day |
| Billed Room Rent (`4 days @ ₹8,000`) | `4 × 8,000` | ₹32,000.00 |
| Billed Doctor & Nursing Charges | — | ₹40,000.00 |
| Billed Medicines & Consumables | `25,000 + 6,000` | ₹31,000.00 |
| **Gross Claimed Total** | `32,000 + 40,000 + 25,000 + 6,000` | **₹1,03,000.00** |
| Room Rent Excess Deduction | `4 × (8,000 - 5,000)` | -₹12,000.00 |
| Proportionate Deduction (`5,000 / 8,000 = 0.625` allowed) | `40,000 × (3,000 / 8,000)` | -₹15,000.00 |
| Excluded Consumables | Not covered per policy | -₹6,000.00 |
| Deductible / ICU / Sub-Limit / SI Cap | `0` / None / None / `₹70,000 <= ₹5,00,000` | ₹0.00 |
| **Eligible Amount (`expected_eligible_amount`)** | `1,03,000 - 33,000` | **₹70,000.00** |
| Co-Payment (`10%`) | `70,000 × 0.10` | -₹7,000.00 |
| **Final Provisional Payable Amount** | `70,000 - 7,000` (`PENDING_HUMAN_DECISION`) | **₹63,000.00** |

Sequential shared-policy exhaustion is also verified in `calculate_shared_policy_payouts(...)` against `fractions.Fraction` inside [test_financials_cost_and_security.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_financials_cost_and_security.py).
