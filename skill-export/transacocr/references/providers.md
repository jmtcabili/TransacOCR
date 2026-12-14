# Philippine E-Wallet & Bank Provider Rules

Use these rules when reading receipts in Quick Mode (vision) or interpreting
edge cases from offline OCR.

## Provider Identification (Sender's Issuing App/Bank)

Always identify the app/bank that **issued** the receipt (the sender's side),
not the recipient's bank or wallet:

1. Prefer an explicit sender anchor: `"Sent via ..."`, `"Sent money via ..."`, or `"From ..."`.
2. **GCash trap**: Many bank transfers (BPI, BDO, MariBank, GoTyme, Maya) are sent
   *to* a GCash account and print `"G-Xchange Inc. / GCash"` or `"To ... GCASH"`.
   **Never** classify a receipt as `GCash` solely because `"GCash"` appears on the
   recipient side. Classify as `GCash` only if `"Sent via GCash"` appears or it has
   GCash layout signatures (`Express Send`, `Ref No`, `Transfer from ... to`).
3. Layout signatures when the app name isn't printed verbatim:
   - **MariBank**: `"Transfer Result"`, `"Transfer Method"`, `"Realtime"`
   - **BDO**: `"Invoice No"`, `"Created on"`
   - **Maya**: `"Reference ID"`, `"Sent money via"`, `"Bank transfer to"`, `"Source My Wallet"`, `"Gateway"`
   - **GCash**: `"Express Send"`, `"Ref No"`, `"Transfer from <acct> to"`
4. If none of the 7 known providers match, set `provider` to `"other"`.

## Reference Number Formats & Quirks

Normalize all reference numbers to **uppercase alphanumeric only** (remove spaces,
dashes, colons, `#`).

| Provider | Expected Format | Common Quirks |
| --- | --- | --- |
| **GCash** | **13 digits** (`dddd ddd dddddd`) | Often wraps onto the next line; sometimes shares a row with the date (`Ref No. 9041 620 530721 Jun 07, 2026`). Cut before the date and join wrapped digits. |
| **BDO** | **`BN` + 16 digits** (`BN-YYYYMMDD-NNNNNNNN`) | Strip hyphens → `BN2026072319728424`. Watch for neighbouring row text glued onto the end. |
| **BPI** | **6 digits** | Ignore trailing page/UI numbers glued on the same row (e.g., `"464438 14"` → `"464438"`). |
| **GoTyme** | **`ITO` + 15 digits** | OCR frequently misreads the letter `O` as zero (`IT0...`) — normalize leading `IT0` to `ITO`. |
| **MariBank** | **6 digits** | Trailing words from adjacent rows can bleed in; keep only the 6-digit reference. |
| **Maya** | Alphanumeric / numeric after `Reference ID` | Often 12+ characters; ignore `Trace No` if `Reference ID` is present. |
| **Wise** | Alphanumeric transfer ID | Watch currency carefully — non-PHP transfers must be recorded with their actual 3-letter currency code (triggers `non_php` review). |

## Amount, Fee, Total & Date Rules

- **Amount vs Fee vs Total**: Extract the **transfer amount** into `amount`, not the
  service fee. `"Free"` for a fee maps to `"0.00"`.
- **Currency**: `₱`, `PHP`, or `P` before digits = `"PHP"`. Any foreign currency
  (`USD`, `EUR`, `GBP`, `SGD`, `AUD`, `JPY`, `HKD`, `CAD`) must be preserved in
  `currency` so `store.py` flags `non_php`.
- **Dates**: Philippine numeric dates use **`dd/mm/yyyy`** (day first). Convert all
  dates to ISO **`YYYY-MM-DD`**.
- **Times**: Convert 12-hour AM/PM times to 24-hour **`HH:MM`**. Watch for OCR
  misreading `"PM"` as `"FM"`.
- **Status**: Only completed transfers should have `txn_status = "successful"`.
  Pending, processing, failed, or cancelled receipts must use `"pending"` or `"failed"`
  so they are flagged `not_successful` and excluded from daily totals.
