# Database design

This document describes the schemas, tables, and design decisions for the SQL Server database (issue M1-04). The field-by-field mapping is in [`field_mapping.csv`](field_mapping.csv), which is generated from the data dictionary and the file headers:

```
uv run scripts/map_fields.py
```

## Schemas

| Schema | Purpose | Built in |
|---|---|---|
| `stg` | The three raw files loaded as text, one table per file, with the source column names unchanged | M1-05 |
| `core` | Typed and cleaned tables, with keys and constraints | M1-06 and M1-07 |
| `mart` | Views used by the model and the AI agent | M1-09 |

```mermaid
flowchart LR
    F1[cup98LRN.txt] --> S1[stg.learning]
    F2[cup98VAL.txt] --> S2[stg.validation]
    F3[valtargt.txt] --> S3[stg.validation_targets]
    S1 --> C[core tables]
    S2 --> C
    S3 --> C
    C --> M1[mart.donor_features]
    C --> M2[mart.donor_labels]
```

The staging table names and the mart view names are proposals. M1-05 and M1-09 confirm them.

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
        int suffix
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
        string file_name
        int row_count
        datetime loaded_at
    }
```

The diagram shows keys and a few example columns only. The full column list is in `field_mapping.csv`. In `donor_neighbourhood`, `donor_lifestyle`, `donor_summary`, `donor_promotion`, `gift`, and `donor_target`, `controln` is also a foreign key to `donor`. In `donor_promotion` and `gift`, `promotion_code` is also a foreign key to `promotion`. Data types are placeholders, and M1-06 sets them.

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

`DOB` values of `0` are stored as `NULL`. A value of `0` is not a valid YYMM date. This decision is recorded in `docs/data_profile.md`.

### First-gift date

`ODATEDW` and `FISTDATE` are both documented as the date of the first gift, but their year ranges differ (`docs/data_profile.md`, section 3). Both are kept, as `origin_date` and `first_gift_date`, and the choice between them for modelling is made in M2.

### Derived fields not loaded to `core`

`RFA_2R`, `RFA_2F`, `RFA_2A`, `MDMAUD_R`, `MDMAUD_F`, and `MDMAUD_A` are not loaded to `core`. `scripts/check_derived.py` found that each field equals the matching character of `RFA_2` or `MDMAUD` in every row of both files (0 differences), so the values can be derived in a mart view when needed. The staging tables keep the source columns. `RFA_2R` has a single value (`L`) in both files, so it carries no information for modelling.
