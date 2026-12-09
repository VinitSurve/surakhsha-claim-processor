# Deterministic Financial Calculations & `C-7781` Reference Verification

All monetary figures in Suraksha are computed deterministically in INR using `decimal.Decimal` (`ROUND_HALF_EVEN`) inside [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py) — **never** by LLM arithmetic.

## 1. Calculation Rules

1. **Validation:** `stay_days` must be a positive integer; all monetary fields (`room_rent_per_day`, `doctor_nursing`, `medicines`, `consumables`, `sum_insured`, `room_rent_limit`, `prior_utilized_sum_insured`) must be non-negative; `0 <= co_payment_pct <= 100`; gross bill total must exceed `0`. Missing or ambiguous fields (`parse_inr_amount` returns `None`) raise errors and escalate rather than inventing values.
2. **Room Rent Excess & Proportionate Deduction:** When `room_rent_limit > 0` and `room_rent_per_day > room_rent_limit`:
   - `room_rent_excess_deduction = (room_rent_per_day - room_rent_limit) * stay_days`
   - `proportionate_deduction = doctor_nursing * ((room_rent_per_day - room_rent_limit) / room_rent_per_day)`
3. **Exclusions & Sum-Insured Cap:** Non-payable `consumables` (when `consumables_covered=False`) and `other_exclusions_deduction` are deducted before capping at `remaining_sum_insured = max(0, sum_insured - prior_utilized_sum_insured)`.
4. **Co-Payment & Final Hold:** `co_payment_deduction = capped_eligible * (co_payment_pct / 100)`, yielding `net_calculated_payout = capped_eligible - co_payment_deduction`. When `policy_status != "active"` or `hold_or_reject=True`, payable payout is held at `₹0.00`.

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
| **Eligible Amount** | `20,000 + 25,000 + 25,000` | **₹70,000.00** |
| Co-Payment (`10%`) | `70,000 × 0.10` | -₹7,000.00 |
| **Final Provisional Payable Amount** | `70,000 - 7,000` | **₹63,000.00** |

Multi-claim sequential exhaustion on a shared policy is supported deterministically via `calculate_shared_policy_payouts(...)` and cross-checked against `fractions.Fraction` in [test_financials_cost_and_security.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_financials_cost_and_security.py).
