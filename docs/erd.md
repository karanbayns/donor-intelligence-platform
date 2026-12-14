# Database design

This document describes the schemas, tables, and design decisions for the SQL Server database (issue M1-04). The field-by-field mapping is in [`field_mapping.csv`](field_mapping.csv), which is generated from the data dictionary and the file headers:

```
uv run scripts/map_fields.py
```

## Schemas

| Schema | Purpose | Built in |
|---|---|---|
| `stg` | The three raw files loaded as text, one table per file, with the source column names unchanged | M1-05 |
| `core` | Typed and cleaned tables, with keys and constraints | M1-06 and M1-07, and M2 for `zip_state` |
| `mart` | Views used by the model and the AI agent | M1-09 |

```mermaid
flowchart LR
    F1[cup98LRN.txt] --> S1[stg.learning]
    F2[cup98VAL.txt] --> S2[stg.validation]
    F3[valtargt.txt] --> S3[stg.validation_targets]
    S1 --> C[core tables]
    S2 --> C
    S3 --> C
    C --> M1[mart.donor_profile]
    C --> M2[mart.gift_history]
    M2 --> M3[mart.donor_rfa_asof]
    C --> M4[mart.training_labels]
```

## Core tables

| Table | One row per | Primary key | Source fields |
|---|---|---|---|
| `donor` | donor | `controln` | Donor attributes, solicitation limits and flags, cluster codes, and a `sample` column recording the source file |
| `donor_neighbourhood` | donor | `controln` | 1990 Census neighbourhood fields and neighbourhood percentages |
| `donor_lifestyle` | donor | `controln` | Donor interests and mail order responses |
| `donor_summary` | donor | `controln` | Promotion summaries and giving summaries |
| `promotion` | promotion | `promotion_code` | The dictionary's list of 23 promotion codes, not the data files |
| `donor_promotion` | donor and promotion mailed | `controln`, `promotion_code` | `ADATE_n` and `RFA_n` |
| `gift` | donor and promotion with a gift | `controln`, `promotion_code` | `RDATE_n` and `RAMNT_n` |
| `donor_target` | donor with a known target | `controln` | `TARGET_B` and `TARGET_D` from the learning file and from `valtargt.txt` |
| `load_log` | file loaded in a load run | `load_id` | Written by the load procedures |
| `zip_state` | US ZIP code | `zip_code` | None of the three data files. The state and an active flag for each ZIP code, loaded from `data/reference/zip_state.csv` (D7) |

The number of source fields assigned to each table is printed by `scripts/map_fields.py`.

```mermaid
erDiagram
    DONOR ||--|| DONOR_NEIGHBOURHOOD : "has"
    DONOR ||--|| DONOR_LIFESTYLE : "has"
    DONOR ||--|| DONOR_SUMMARY : "has"
    DONOR ||--o| DONOR_TARGET : "has"
    DONOR ||--o{ DONOR_PROMOTION : "receives"
    PROMOTION ||--o{ DONOR_PROMOTION : "mailed as"
    DONOR ||--o{ GIFT : "gives"
    PROMOTION ||--o{ GIFT : "responds to"

    DONOR {
        int controln PK
        string sample
        string chapter_region_code
        date birth_date
        date origin_date
        int age
    }
    DONOR_NEIGHBOURHOOD {
        int controln PK
    }
    DONOR_LIFESTYLE {
        int controln PK
    }
    DONOR_SUMMARY {
        int controln PK
        date first_gift_date
        date last_gift_date
        decimal last_gift_amount
    }
    PROMOTION {
        string promotion_code PK
        int field_suffix
        int promotion_year
        string promotion_type
    }
    DONOR_PROMOTION {
        int controln PK
        string promotion_code PK
        date mail_date
        string rfa_code
    }
    GIFT {
        int controln PK
        string promotion_code PK
        date gift_date
        decimal gift_amount
    }
    DONOR_TARGET {
        int controln PK
        int target_b
        decimal target_d
    }
    LOAD_LOG {
        int load_id PK
        string table_name
        string source_file
        int row_count
        datetime loaded_at
    }
    ZIP_STATE {
        string zip_code PK
        string state
        boolean is_active
    }
```

The diagram shows keys and a few example columns only. The full column list is in `field_mapping.csv`. In `donor_neighbourhood`, `donor_lifestyle`, `donor_summary`, `donor_promotion`, `gift`, and `donor_target`, `controln` is also a foreign key to `donor`. In `donor_promotion` and `gift`, `promotion_code` is also a foreign key to `promotion`. `load_log` and `zip_state` have no foreign keys. The data types in the diagram are simplified; the actual type of every column in the other nine tables, chosen from the observed values in M1-06, is listed in `docs/core_types.csv`. The three columns of `zip_state` are defined in `sql/donor_entry/01_zip_state.sql`.

## Mart views

The model (M2) and the AI agent (M3) read the `mart` views, not the core tables. The views apply two leakage rules recorded in `docs/data_profile.md`:

1. History features use only promotions with `field_suffix` 3 or higher, because the 97NK mailing (suffix 2) was used to construct the targets.
2. History features use only gifts dated before the donor's 97NK mailing month, which is the point of prediction.

| View | One row per | Contents |
|---|---|---|
| `mart.donor_profile` | donor | The 40 columns of `core.donor`, and 12 summary fields that refer only to the period before the 97NK mailing month |
| `mart.gift_history` | gift dated before the donor's 97NK mailing month | Donor, promotion code, year, and type, gift date and amount, and the donor's `prediction_date` |
| `mart.donor_rfa_asof` | donor | Recency, frequency, and amount features as of the 97NK mailing, built with common table expressions and window functions, and `sample` |
| `mart.training_labels` | donor | `controln`, `sample`, `target_b`, and `target_d` |

- `mart.training_labels` is the only view that exposes the targets. It holds both samples, so model training must use `sample = 'learning'` and evaluation must use `sample = 'validation'`.
- `RAMNTALL`, `NGIFTALL`, `CARDGIFT`, and `AVGGIFT` are excluded from the views because it is not known whether they include the 97NK gift. `mart.donor_rfa_asof` recomputes equivalent features from `mart.gift_history`.
- `NUMPROM` and `CARDPROM` are lifetime counts whose date is not defined. `mart.donor_rfa_asof` recomputes `promotions_received` from promotions with suffix 3 or higher.
- The frequency and amount windows cover the 12, 24, and 36 months before the 97NK mailing month.
- Donors with no gift before the mailing have a row in `mart.donor_rfa_asof`, with counts of 0 and an empty `months_since_last_gift`.
- `response_rate` divides gifts by promotions received. 565 gifts in the source files have no recorded mailing date for their promotion, so the ratio counts gifts per recorded promotion, not responses to individual mailings.

The views and their checks are in `sql/mart/` and are created by `scripts/create_mart.sh`.

## Naming convention

- Table and column names are lowercase `snake_case`, and table names are singular.
- The donor key keeps the source name, `controln`.
- The fields in `donor_neighbourhood` and `donor_lifestyle` keep their source names in lowercase (for example, `POP901` becomes `pop901`). The data dictionary remains their reference.
- Fields that are used often, or whose source name is unclear, receive descriptive names. The renames are listed in the `RENAMES` table in `scripts/map_fields.py`.
- Every source field stored in YYMM format is named with the suffix `_date` and stored as a date on the first day of the month. The day is not part of the source data.
- The source name of every field is kept in the `source_field` column of `field_mapping.csv`.

## Decisions

### Rows in `donor_promotion` and `gift`

`donor_promotion` has one row for each non-blank `ADATE_n`, and `gift` has one row for each non-blank `RDATE_n`. The data dictionary does not define a blank in these fields. These rules are decisions, not documented facts. `docs/data_profile.md` (section 4) records that `RDATE_n` and `RAMNT_n` are blank in identical counts for each suffix.

### Learning and validation files in one set of tables

The learning and validation files share 0 `CONTROLN` values (`docs/data_profile.md`, section 2), so `controln` stays unique when both files are loaded into the same tables. The `sample` column in `donor` records which file each donor came from.

### Renaming `PVASTATE`

The source column `PVASTATE` is renamed `chapter_region_code` in `core`, because its name contains the sponsor's abbreviation, and the dataset terms ask that the sponsor's name not be revealed when the data is used for educational purposes. The staging table keeps the source name, and `field_mapping.csv` records it.

### Blank `AGE`

Blank `AGE` values are stored as `NULL`. `docs/data_profile.md` (section 4) records that missing ages are blank, and that no `AGE` value is `0`, although the dictionary states that `0` means missing.

### `DOB` equal to `0`

`DOB` values of `0` are stored as `NULL`. A value of `0` is not a valid YYMM date. This decision is D2 in `docs/decisions.md`. D4 also stores the 2 validation values with month `00` as `NULL`.

### First-gift date

`ODATEDW` and `FISTDATE` are both documented as the date of the first gift, but their year ranges differ (`docs/data_profile.md`, section 3), and they fall in the same month for only about 17% of donors (unresolved item 8). Both are kept, as `origin_date` and `first_gift_date`, and the choice between them for modelling is made in M2.

### ZIP reference table

`core.zip_state` is not built from the three data files. `scripts/create_donor_entry.sh` loads it at every rebuild from `data/reference/zip_state.csv`, which `scripts/generate_zip_reference.py` generated from the `zipcodes` package. The donor-entry procedures use it to check that a ZIP code exists, is active, and belongs to the given state. This is decision D7 in `docs/decisions.md`. The checks apply to entered donors only; donors from the files keep their ZIP codes as supplied, so `core.donor.zip` has no foreign key to this table. `scripts/create_core.sh` drops only the tables it creates, so it leaves `zip_state` in place.

### Derived fields not loaded to `core`

`RFA_2R`, `RFA_2F`, `RFA_2A`, `MDMAUD_R`, `MDMAUD_F`, and `MDMAUD_A` are not loaded to `core`. `scripts/check_derived.py` found that each field equals the matching character of `RFA_2` or `MDMAUD` in every row of both files (0 differences), so the values can be derived in a mart view when needed. The staging tables keep the source columns. `RFA_2R` has a single value (`L`) in both files, so it carries no information for modelling.
