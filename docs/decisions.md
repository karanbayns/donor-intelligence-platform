# Decisions

## D1: Local environment (M1-01)

| Item | Command | Value |
|---|---|---|
| Machine architecture | `uname -m` | `arm64` |
| Container runtime and version | `docker --version` | `Docker version 28.0.1, build 068a01e` |
| Docker Compose version | `docker compose version` | `Docker Compose version v2.33.1-desktop.1` |

## D2: Missing and invalid DOB values (M1-03 finding, applied in M1-07)

- Decision: store DOB as `NULL` in the core schema when the source value is 0 or has a month outside 01 to 12.
- Evidence: the dictionary states YYMM format; 0 and month 00 are not valid YYMM values. Counts are in `docs/data_profile.md`, section 3.
- The staging schema keeps the source value unchanged.
