# Data profile

This document records what was observed in the raw KDD Cup 1998 files (issue M1-03). Each item compares the dataset documentation with the files themselves. It contains summary counts only and no record-level values.

Status labels:

- **Confirmed**: the files agree with the documentation.
- **Differs**: the files do not match the documentation.
- **Observed**: the documentation does not state it, and the value comes from the files.
- **Documented**: the documentation states it, and the files were not checked against it.
- **Deduced**: it follows logically from observed facts, but the documentation does not state it.
- **Unresolved**: neither the documentation nor the checks so far settle it.

## How the profile was produced

```
uv run scripts/profile_data.py --out report.txt
uv run scripts/check_dates.py
```

Both scripts use only the Python standard library. `scripts/profile_data.py` counts records, fields, keys, blanks, and zeros. `scripts/check_dates.py` checks the year and month of every date field. Two further one-off checks compared the learning and validation headers and, in the learning file only, examined the two halves of date values, the target value counts, and gift dates relative to the 97NK mailing date. Their results are recorded below. Later findings came from the scripts of later issues (`scripts/generate_staging_sql.py` for line endings and `scripts/generate_load_sql.py` for NUL characters) and from one-off checks of the raw files (the `PVASTATE` values, the space-only values, and the comparison of `ODATEDW` with `FISTDATE`); the one-off checks are not kept as scripts in this repository. The documentation consulted is the data dictionary (`cup98dic.txt`) and the readme for the validation targets (`valtargt.readme`), both downloaded to `data/raw/docs/`.

## 1. Records, fields, delimiter, and header

| File | Documented | Observed | Status |
|---|---|---|---|
| `cup98LRN.txt` (learning) | 95,412 records, 481 fields | 95,412 records, 481 fields | Confirmed |
| `cup98VAL.txt` (validation) | 96,367 records, 479 fields | 96,367 records, 479 fields | Confirmed |
| `valtargt.txt` (validation targets) | 96,367 records, 3 fields | 96,367 records, 3 fields | Confirmed |

- All three files are comma delimited and start with a header row of field names. Status: Confirmed.
- No row in any file has a different number of fields from its header. Status: Observed.
- The only fields in the learning file that are not in the validation file are `TARGET_B` and `TARGET_D`. Status: Observed.
- The learning header contains no duplicate field names. Status: Observed.
- `CONTROLN` is field 470 of 481 in the learning file, not the first field. The first field is `ODATEDW`. Status: Observed.
- The learning and validation files use LF line endings, and `valtargt.txt` uses CR LF line endings. Status: Observed.
- The non-ASCII check in `scripts/generate_staging_sql.py` counts bytes 128 and above, so it does not detect control characters such as NUL (byte 0). Status: Observed.

## 2. Record key

- The dictionary describes `CONTROLN` as a unique record identifier. It is unique in all three files, with 0 duplicates. Status: Confirmed.
- The learning and validation files share 0 `CONTROLN` values. Status: Observed.
- The validation file and the validation targets file share all 96,367 `CONTROLN` values. The readme names `CONTROLN` as the key for merging the targets into the validation file. Status: Confirmed.

## 3. Date formats

`scripts/check_dates.py` checked every field whose name contains `DATE`, plus `DOB`, in both files. For each value that is not blank and not zero, it checked that the value has four digits and that the last two digits are a month from 01 to 12. `DOB` values shorter than four digits were padded with leading zeros before the check.

| Fields | Documented | Observed in both files | Status |
|---|---|---|---|
| `ODATEDW`, `MAXADATE` | YYMM | Four digits in every row; months 01 to 12 | Confirmed |
| `DOB` | YYMM | Stored without leading zeros; after padding, months 01 to 12, except 2 validation values with month 00 | Differs |
| `ADATE_*`, `RDATE_*`, `MINRDATE`, `MAXRDATE`, `LASTDATE`, `FISTDATE`, `NEXTDATE` | Not stated | Four digits when present; months 01 to 12 | Observed: YYMM |

- No date field in either file contains a non-digit character or a value of another length. Status: Observed.
- `DOB` in the learning file: 23,661 values are `0`, and 2,839 values are shorter than four digits (45 with one digit, 14 with two, and 2,780 with three). In the validation file: 24,016 values are `0`, and 2,823 values are shorter than four digits. Status: Differs. The values are stored without leading zeros, although they follow YYMM after padding.
- 2 `DOB` values in the validation file have the month `00`. The learning file has none. Status: Unresolved.
- `DOB` years range from 00 to 97 in both files, so some donors are recorded as born in the 1990s. The check reports ranges only, so the number of these values is not known. Status: Unresolved.
- The century of `DOB` values with years 00 to 09 is not stated. Years 2000 to 2009 are impossible in data from 1997, which leaves 1900 to 1909. Status: Deduced.
- `ADATE_2` (the 97NK mailing) is never blank, and its values are April 1997 to June 1997 (months 04 to 06). Status: Observed.
- The dictionary maps promotion codes to field suffixes (for example, 97NK to `_2` and 96NK to `_3`) and states that the 97NK mailing was used to construct the target fields. In both files, every `ADATE_n` year is either the year in its promotion code or the year before (for example, `ADATE_23` for 94FS has years 93 to 94). Status: Confirmed.
- Some `RDATE_n` years are earlier than the year of their promotion's mailing. For example, `RDATE_3` (96NK) includes 1993 in the validation file, and `RDATE_14` (95NK) includes 1994 in the learning file. The number of affected rows is not known. Status: Unresolved.
- `ODATEDW` and `FISTDATE` are both documented as the date of the first gift, but their years differ: 83 to 97 for `ODATEDW` and 49 to 96 for `FISTDATE`, in both files. Status: Unresolved.
- The field is named `FISTDATE` (not `FIRSTDATE`) in both the files and the dictionary. Status: Observed.

## 4. Missing-value conventions

The profiling script counted blanks and the literal value `0` only. Other codes that might mean missing were not searched for.

| Field | Documented | Observed (learning / validation) | Status |
|---|---|---|---|
| `AGE` | `0` means missing | 0 zeros in both files; 23,665 / 24,016 blanks | Differs: missing ages are blank |
| `DOB` | No missing code stated | `0` in 23,661 / 24,016 rows | Unresolved: meaning of `0` |
| `FISTDATE` | No missing code stated | `0` in 2 / 2 rows | Unresolved: meaning of `0` |
| `RDATE_n` and `RAMNT_n` | Blank not defined | Blank in identical counts for each suffix (for example, 95,170 / 96,152 for suffix 3) | Observed; blank likely means no gift, but the dictionary does not say so |
| `NEXTDATE` | Blank not defined | 9,973 / 10,122 blanks | Unresolved |
| `NOEXCH` | Values `_` and `X` | `0` in 95,085 / 96,044 rows | Differs: `0` is not a documented value |
| `RECPGVG`, `MAJOR` | Values `_` and `X` | Blank in 95,298 and 95,118 learning rows | Observed; whether the dictionary's `_` stands for blank is not stated |
| `SOLP3` | Blank means can be mailed (default) | Blank in 95,232 / 96,205 rows | Confirmed |
| `HOMEE`, `CARDS`, `PLATES` | Values Y/N | Blank in 94,525, 94,371, and 94,852 learning rows | Unresolved: blank not defined |
| `CHILD03` | Values B, F, M | Blank in 94,266 / 95,158 rows | Unresolved: blank not defined |
| `PVASTATE` | Values `E` and `P` | `P` in 1,453 / 1,473 rows, `E` in 5 / 3 rows, a single space in all other rows | Unresolved: meaning of the space |

The blank counts above include two different raw representations: an empty field and a field containing only spaces. In each data file, 65 columns use space-only values (for example, `PVASTATE`, `MAILCODE`, `RECPGVG`, and `SOLP3`). No column has spaces around a non-blank value, and `valtargt.txt` has no space-only values. `BULK INSERT` loads an empty field as `NULL` but a space-only field as a space, so the staging tables keep both representations. The dictionary defines a space in `MAILCODE` as "Address is OK". Status: Observed.

`GEOCODE2` contains a NUL character (byte 0) as its whole value in 132 learning rows and 128 validation rows. No other column in the three files contains a NUL character. Status: Observed.

## 5. Validation targets file

The readme states that the file is comma delimited, contains 96,367 records and the fields `CONTROLN`, `TARGET_B`, and `TARGET_D`, has a header row, and uses `CONTROLN` as the key to merge the targets into `cup98VAL.txt`. Every part of this agrees with sections 1 and 2. Status: Confirmed.

## 6. Targets

- `TARGET_B` indicates a response to the 97NK mailing, and `TARGET_D` is the donation amount in dollars associated with that response. Status: Documented.
- In the learning file, `TARGET_B` takes only the values 0 (90,569 rows) and 1 (4,843 rows), with no blanks. Status: Observed.
- `TARGET_D` is greater than 0 in exactly the rows where `TARGET_B` is 1 and equal to 0 in every other row. Status: Observed.
- The response rate in the learning file is 4,843 / 95,412 = 5.08%. Status: Observed.

## 7. Information from the target period (leakage)

The 97NK mailing date (`ADATE_2`) is the point of prediction. A feature that includes information from on or after that date would leak the outcome.

- `RFA_2` is documented as the donor's status as of the 97NK promotion date, so by definition it is not after the point of prediction. Status: Documented.
- The dictionary defines the 12-month promotion counts (`CARDPM12`, `NUMPRM12`) as covering 9603 to 9702, which ends before the 97NK mailing. Status: Documented.
- The giving summaries (`RAMNTALL`, `NGIFTALL`, `CARDGIFT`, `MINRAMNT`, `MAXRAMNT`, `LASTGIFT`, `AVGGIFT`) are described as "to date" or "most recent", and the dictionary does not define the date. Status: Unresolved.
- `LASTDATE`, `MAXRDATE`, and `MINRDATE` are never in the same month as, or after, the row's `ADATE_2`, in either file. `LASTGIFT`, `MAXRAMNT`, and `MINRAMNT` are the amounts associated with these dates, so they refer to gifts before the 97NK mailing month. `ODATEDW`, `FISTDATE`, `NEXTDATE`, and `MAXADATE` are also never in the same month as, or after, `ADATE_2`. Status: Observed.
- No check so far shows whether `RAMNTALL`, `NGIFTALL`, `CARDGIFT`, or `AVGGIFT` exclude the 97NK gift. Status: Unresolved.
- 28 learning rows (26 with `TARGET_B` = 0 and 2 with `TARGET_B` = 1) have at least one `RDATE_n` after that row's `ADATE_2`. This is 0.03% of rows. For the 26 rows that did not respond, these dates cannot be the 97NK gift. For the 2 rows that did respond, the check does not show whether they are. In all 28 rows, the dates are after the point of prediction. Status: Observed.

## 8. ZIP codes compared with a reference (M2)

In M2, the `ZIP` values in the learning and validation files were compared with `data/reference/zip_state.csv`, generated from the zipcodes package 3.0.1 (42,788 ZIP codes, 41,748 of them active). The comparison used the first five characters of each value. It was a one-off check and is not kept as a script. The reference describes ZIP codes as recorded in the package, not as they were in 1997.

- Every donor has a `ZIP` value. Each value is 5 digits, or 5 digits followed by a hyphen (5,282 learning and 5,254 validation values). Status: Observed.
- 343 donors (120 distinct ZIP codes) have a ZIP code that is not in the reference. Status: Observed.
- 249 donors (66 distinct ZIP codes) have a ZIP code that the reference marks as inactive. Status: Observed.
- 25 donors (25 distinct ZIP codes) have a ZIP code that the reference places in a different state from the donor's `STATE`. Status: Observed.
- These donors are kept as supplied. The reference rules apply only to donors entered through the agent (`docs/decisions.md`, D7). Status: Observed.

## Decisions carried forward

These follow from the findings. All have been decided.

- Decided: `DOB` = `0` is stored as `NULL` in the core schema (`docs/decisions.md`, D2). The meaning of `0` remains unresolved (item 1 below).
- Decided: blank `AGE` values are stored as `NULL` (`docs/erd.md`).
- Decided: `DOB` is converted directly from YYMM to a date, which handles the missing leading zeros, and the 2 values with month `00` are stored as `NULL` (`docs/decisions.md`, D4).
- Decided: both `ODATEDW` and `FISTDATE` are kept in the core schema, as `origin_date` and `first_gift_date` (`docs/erd.md`), and the model uses both (`docs/decisions.md`, D9).
- Decided: history features use only gifts dated before the donor's 97NK mailing month, the point of prediction, and `RAMNTALL`, `NGIFTALL`, `CARDGIFT`, and `AVGGIFT` are excluded from the mart views, because it is not known whether they include the 97NK gift (M1-09, `sql/mart/01_views.sql`).
- Decided: history features use only promotions with suffix 3 or higher, because the 97NK mailing (suffix 2) was used to construct the targets (section 3; M1-09, `sql/mart/01_views.sql`).
- Decided: `TARGET_B` and `TARGET_D` are exposed only through `mart.training_labels` (M1-09, `sql/mart/01_views.sql`).

## Unresolved items

1. The meaning of `0` in `DOB` and `FISTDATE`.
2. The meaning of blank in `NEXTDATE`, the Y/N interest fields, and the child presence fields.
3. Whether the dictionary's `_` in flag fields stands for a blank, and what `0` in `NOEXCH` means.
4. Whether `RAMNTALL`, `NGIFTALL`, `CARDGIFT`, and `AVGGIFT` include the 97NK gift. The four fields are excluded from the mart views, and `mart.donor_rfa_asof` recomputes equivalent features from `mart.gift_history` (M1-09), so the model does not use them.
5. What the 2 validation `DOB` values with month `00` mean.
6. How many `DOB` values have years in the 1990s.
7. Why some `RDATE_n` years are earlier than their promotion's mailing year, and how many rows are affected.
8. Why `ODATEDW` and `FISTDATE`, both documented as the date of the first gift, differ. In the learning file they fall in the same month for 16,620 donors (17%); `ODATEDW` is earlier for 61,159 and later for 17,631. Of the donors whose dates differ, 72,897 differ by 12 months or less. The validation file shows the same pattern. The model uses both (`docs/decisions.md`, D9).
9. The meaning of a space-only value in each of the 65 columns that contain one, except `MAILCODE`.
10. Why 361 promotion slots, across the learning and validation files, have a mail date (`ADATE_n`) but no RFA code (`RFA_n`).
11. Why `HHP1` and `HHP2` (median and average persons per household) have values above 255, which is not plausible as a literal count of persons.
12. Why 565 gifts, across the learning and validation files, have a gift date (`RDATE_n`) but no mail date (`ADATE_n`) for the same promotion.
13. `MINRAMNT` is 0 for 1,202 donors (584 learning, 618 validation), even though every recorded gift amount (`RAMNT_3` to `RAMNT_24`) is greater than 0. For 807 of these donors, `LASTGIFT` is also 0, and 255 of them have no recorded gift in `RDATE_3` to `RDATE_24`. It is not known what an amount of 0 represents in these fields. The rule that the minimum is less than or equal to the last gift amount, which is less than or equal to the maximum, still holds for these donors. The model keeps `min_gift_amount` as supplied and adds the flag `min_gift_amount_is_zero` for these donors (`docs/decisions.md`, D9).
14. Whether the ZIP codes of the 343 donors that are missing from the reference, the 249 that are inactive, and the 25 that belong to another state were valid in 1997, or are errors in the files.
