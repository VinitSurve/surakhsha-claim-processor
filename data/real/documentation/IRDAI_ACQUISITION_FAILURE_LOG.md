# IRDAI India Official Sample Data Acquisition & Failure Log

- **Official Portal Audited:** `https://irdaindia.org/sampledata.html`
- **Alternate Portal Checked:** `https://irdai.gov.in/sampledata.html` / `https://irdai.gov.in/motor_health/F15C_1.zip`
- **Audit Timestamp (UTC):** `2026-12-14T14:55:48Z`
- **Local Preserved HTML Snapshot:** `data/real/raw/irdai/sampledata.html` (`8,328` bytes, SHA-256 `405dbda01cb117e76485a8f558960902c034cb97993848908c2ee933623aaf2c`)

## Attempt Results

| Code | Listed Table Name | Attempted Official URL | HTTP Result | Claim-Level? | Records Acquired |
|---|---|---|---|---|---:|
| `F15A_1` | Health Policy Data – Part I (`F15A_1`) | `https://irdaindia.org/motor_health/F15A_1.zip` | `404 Not Found` | No (Policy table) | `0` |
| `F15A_2` | Health Policy Data – Part II (`F15A_2`) | `https://irdaindia.org/motor_health/F15A_2.zip` | `404 Not Found` | No (Policy table) | `0` |
| `F15B_1` | Health Member Data – Part I (`F15B_1`) | `https://irdaindia.org/motor_health/F15B_1.zip` | `404 Not Found` | No (Member table) | `0` |
| `F15B_2` | Health Member Data – Part II (`F15B_2`) | `https://irdaindia.org/motor_health/F15B_2.zip` | `404 Not Found` | No (Member table) | `0` |
| `F15C_1` | Health Claims Data – Part I (`F15C_1`) | `https://irdaindia.org/motor_health/F15C_1.zip` | `404 Not Found` | Would be Claim Tx | `0` |
| `F15C_2` | Health Claims Data – Part II (`F15C_2`) | `https://irdaindia.org/motor_health/F15C_2.zip` | `404 Not Found` | Would be Claim Tx | `0` |

## Additional Official Indian Portals Investigated
- `https://irdai.gov.in/motor_health/F15C_1.zip` and `https://www.irdai.gov.in/sampledata.html`: Azure WAF returned `HTTP/2 403` to CLI clients (`curl`) and Python TLS verification reported certificate-chain errors.
- Insurance Information Bureau of India (`iib.gov.in`) & Open Government Data Portal India (`data.gov.in`): Publish aggregated industry/state reports (`REAL_AGGREGATED`), not downloadable de-identified individual claim CSVs.
- Third-party Kaggle datasets claiming *"Indian Health Insurance Claims Data"*: Synthetically generated mock data without verifiable IRDAI/TPA provenance -> **rejected**.

**Conclusion:** `0` Indian real-world health insurance claim records could be legally and verifiably acquired. No unverified mirrors or synthetic substitutes were added to `data/real/processed/indian_irdai/`. See [download_log.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/download_log.json).
