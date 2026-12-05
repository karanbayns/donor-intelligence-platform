# Decisions

## D1: Local environment (M1-01)

| Item | Command | Value |
|---|---|---|
| Machine architecture | `uname -m` | `arm64` |
| Container runtime and version | `docker --version` | `Docker version 28.0.1, build 068a01e` |
| Docker Compose version | `docker compose version` | `Docker Compose version v2.33.1-desktop.1` |

## D2: Missing and invalid DOB values (M1-03 finding, applied in M1-07)

- Decision: store DOB as `NULL` in the core schema when the source value is 0.
- Evidence: the dictionary states YYMM format, and 0 is not a valid YYMM value because its month would be 00. Counts are in `docs/data_profile.md`, section 3.
- Not decided here: the treatment of the 2 validation values whose month is 00.
- The staging schema keeps the source value unchanged.

## D3: Staging load method (M1-05)

- Decision: load the raw files with BULK INSERT run inside the container, after copying them in with `docker compose cp`.
- Reason: BULK INSERT runs on the server and is part of T-SQL, so the load is defined in SQL. Copying the files into the container avoids a bind mount, so compose.yaml is unchanged.
- Database name: donor_intelligence.
- Staging tables keep the source column names and store every value as text.
- Empty fields load as NULL: the NULL counts of AGE equal its blank counts in docs/data_profile.md (23,665 learning and 24,016 validation).
- Space-only fields load as a space, not as NULL. In each data file, 65 columns contain space-only values (docs/data_profile.md, section 4).
- The row terminator is detected per file: LF for cup98LRN.txt and cup98VAL.txt, and CR LF for valtargt.txt.