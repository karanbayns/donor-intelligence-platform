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
```

`scripts/profile_data.py` uses only the Python standard library. Two further one-off checks compared the learning and validation headers and, in the learning file only, examined the two halves of date values, the target value counts, and gift dates relative to the 97NK mailing date. Their results are recorded below. The documentation consulted is the data dictionary (`cup98dic.txt`) and the readme for the validation targets (`valtargt.readme`), both downloaded to `data/raw/docs/`.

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

## 2. Record key

- The dictionary describes `CONTROLN` as a unique record identifier. It is unique in all three files, with 0 duplicates. Status: Confirmed.
- The learning and validation files share 0 `CONTROLN` values. Status: Observed.
- The validation file and the validation targets file share all 96,367 `CONTROLN` values. The readme names `CONTROLN` as the key for merging the targets into the validation file. Status: Confirmed.

## 3. Date formats

| Fields | Documented | Observed | Status |
|---|---|---|---|
| `ODATEDW`, `MAXADATE` | YYMM | Four digits in every row | Confirmed |
| `DOB` | YYMM | See below | Differs |
| `ADATE_*`, `RDATE_*`, `MINRDATE`, `MAXRDATE`, `LASTDATE`, `FISTDATE`, `NEXTDATE` | Not stated | Four digits when present | Observed |

- For `ADATE_2`, `ADATE_3`, `RDATE_3`, `RDATE_24`, and `LASTDATE`, the first two digits range from 93 to 98 and the last two digits range from 01 to 12. These fields are YYMM. The remaining date fields have the same four-digit shape but were not checked this way. Status: Observed for the five fields named.
- `ADATE_2` (the 97NK mailing) is never blank, and its values are April 1997 or June 1997 (9704 or 9706). Status: Observed.
- The dictionary maps promotion codes to field suffixes (for example, 97NK to `_2` and 96NK to `_3`) and states that the 97NK mailing was used to construct the target fields. `ADATE_2` is always 1997 and `ADATE_3` is always 1996, which agrees with this map. Status: Confirmed.
- `DOB` in the learning file: 68,912 values have four digits, 23,661 are `0`, 45 are one digit from 1 to 9, 14 are two digits (10 to 12), and 2,780 are three digits whose last two digits range from 01 to 12. Every non-zero value shorter than four digits is therefore consistent with a YYMM value whose leading zeros were removed (for example, `501` is `0501`). The four-digit values were not checked digit by digit. Status: Differs. The values are stored without leading zeros, although they appear to follow YYMM.
- The century of `DOB` values with years 00 to 09 is not stated. Years 2000 to 2009 are impossible in data from 1997, which leaves 1900 to 1909. Status: Deduced.
- The field is named `FISTDATE` (not `FIRSTDATE`) in both the files and the dictionary. Status: Observed.

## 4. Missing-value conventions

The profiling script counted blanks and the literal value `0` only. Other codes that might mean missing were not searched for.

| Field | Documented | Observed (learning / validation) | Status |
|---|---|---|---|
| `AGE` | `0` means missing | 0 zeros in both files; 23,665 / 24,016 blanks | Differs: missing ages are blank |
| `DOB` | No missing code stated | `0` in 23,661 learning rows | Unresolved: meaning of `0` |
| `FISTDATE` | No missing code stated | `0` in 2 learning rows | Unresolved: meaning of `0` |
| `RDATE_n` and `RAMNT_n` | Blank not defined | Blank in identical counts for each suffix (for example, 95,170 / 96,152 for suffix 3) | Observed; blank likely means no gift, but the dictionary does not say so |
| `NEXTDATE` | Blank not defined | 9,973 / 10,122 blanks | Unresolved |
| `NOEXCH` | Values `_` and `X` | `0` in 95,085 / 96,044 rows | Differs: `0` is not a documented value |
| `RECPGVG`, `MAJOR` | Values `_` and `X` | Blank in 95,298 and 95,118 learning rows | Observed; whether the dictionary's `_` stands for blank is not stated |
| `SOLP3` | Blank means can be mailed (default) | Blank in 95,232 / 96,205 rows | Confirmed |
| `HOMEE`, `CARDS`, `PLATES` | Values Y/N | Blank in 94,525, 94,371, and 94,852 learning rows | Unresolved: blank not defined |
| `CHILD03` | Values B, F, M | Blank in 94,266 / 95,158 rows | Unresolved: blank not defined |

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
- `LASTDATE` and `MAXRDATE` are never in the same month as, or after, the row's `ADATE_2`. `LASTGIFT` and `MAXRAMNT` are the amounts associated with these dates, so they refer to gifts before the 97NK mailing month. Status: Observed for these two amounts only.
- No check so far shows whether `RAMNTALL`, `NGIFTALL`, `CARDGIFT`, `MINRAMNT`, or `AVGGIFT` exclude the 97NK gift. Status: Unresolved.
- 28 learning rows (26 with `TARGET_B` = 0 and 2 with `TARGET_B` = 1) have at least one `RDATE_n` after that row's `ADATE_2`. This is 0.03% of rows. For the 26 rows that did not respond, these dates cannot be the 97NK gift. For the 2 rows that did respond, the check does not show whether they are. In all 28 rows, the dates are after the point of prediction. Status: Observed.

## Decisions carried forward

These follow from the findings and are made in later issues, not here.

- Treat blank `AGE` as missing, and decide how to treat `DOB` = `0` (M1-04).
- Convert `DOB` to a four-digit YYMM value by restoring leading zeros (M1-06 or M1-07).
- Exclude any gift dated after `ADATE_2` from history features, and decide whether to use the unresolved giving summaries (M1-09 and M2).
- Expose `TARGET_B` and `TARGET_D` only through the labels view (M1-09).

## Unresolved items

1. The meaning of `0` in `DOB` and `FISTDATE`.
2. The meaning of blank in `NEXTDATE`, the Y/N interest fields, and the child presence fields.
3. Whether the dictionary's `_` in flag fields stands for a blank, and what `0` in `NOEXCH` means.
4. Whether the giving summaries other than `LASTGIFT` and `MAXRAMNT` include the 97NK gift.
5. The date formats of the date fields not checked digit by digit in section 3, and the four-digit `DOB` values.
