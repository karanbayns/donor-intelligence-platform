# Data

## Source

The project uses the KDD Cup 1998 dataset from the UCI Machine Learning Repository.

- Dataset page: https://archive.ics.uci.edu/dataset/129/kdd+cup+1998+data
- Original files: https://kdd.ics.uci.edu/databases/kddcup98/epsilon_mirror/

Citation: Parsa, I. (1998). KDD Cup 1998 [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5401H

## Description

The data contains donor records from a national veterans organization. The targets, `TARGET_B` and `TARGET_D`, come from the 97NK mailing.

| File | Content | Records | Fields |
|---|---|---|---|
| `cup98lrn.zip` | Learning data | 95,412 | 481 |
| `cup98val.zip` | Validation data | 96,367 | 479 |
| `valtargt.txt` | Target values for the validation data | Checked in M1-03 | Checked in M1-03 |

The counts above come from the dataset documentation. They are confirmed against the downloaded files in issue M1-03.

## How to obtain the data

The raw data is not stored in this repository. From the repository root, run:

```
uv python scripts/download_data.py
```

The script requires Python 3.8 or later and uses only the standard library. It does the following:

- Saves the three data files to `data/raw/`, which `.gitignore` excludes, and extracts the two archives.
- Saves `cup98dic.txt`, `valtargt.readme`, and `instruct.txt` to `data/raw/docs/` for local reference.
- Writes `data/raw/SHA256SUMS.txt` with a checksum for each data file.
- Skips files that are already present, so repeated runs are safe. The `--force` option downloads and extracts everything again.

## Terms of use

- The UCI dataset page states that the dataset is licensed under Creative Commons Attribution 4.0 International (CC BY 4.0). The citation above provides attribution.
- The original dataset documentation asks users to notify the providers when results are produced from the data.
- The original dataset documentation asks that the sponsor's name not be revealed when the data is used for training or educational purposes. This project describes the source as "a national veterans organization".

## Open items

- [ ] Send the notification to the dataset providers once the project has results. Use the contact details on the original dataset page. Record the date sent here.
- [ ] Re-read the exact wording of the notification and sponsor-name terms on the original dataset page and correct the paraphrases above if needed.
- [ ] Read `valtargt.readme` after download to confirm the key and layout of the validation targets file (M1-03).
