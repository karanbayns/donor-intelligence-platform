# Indexes

This document records every index added to the core tables for performance, with the measurements that justify it (issue M1-08). The clustered indexes created by the primary keys in M1-06 are not listed here; they enforce the keys.

## ix_donor_promotion_promotion_code

```sql
CREATE NONCLUSTERED INDEX ix_donor_promotion_promotion_code
    ON core.donor_promotion (promotion_code)
    INCLUDE (mail_date);
```

Decision: kept.

### The query it serves

For every donor, the query counts and sums the gifts dated before the donor's 97NK mailing date, which is the point of prediction, and finds the latest such gift. These are the gift history features that the mart views (M1-09) and the model (M2) need. The query is in `sql/indexes/measure_gift_history.sql`.

`core.donor_promotion` has 3,325,709 rows and is stored in `controln` and `promotion_code` order by its primary key. Without another index, finding each donor's 97NK row means reading the whole table. The candidate index is sorted by `promotion_code` and includes `mail_date`, so the query can read the 97NK rows directly without visiting the table.

### Method

`scripts/measure_index.sh` drops the index, runs the query, creates the index, and runs the query again. Each measurement runs the query once without statistics, so that compilation and reading pages from disk are not counted, and then once with `SET STATISTICS IO`, `SET STATISTICS TIME`, and `SET STATISTICS PROFILE` switched on. The full outputs, including the actual execution plans, are saved in `docs/plans/gift_history_before.txt` and `docs/plans/gift_history_after.txt`.

### Results

| Measure | Without the index | With the index | Change |
|---|---|---|---|
| Logical reads, `donor_promotion` | 11,377 | 408 | 96.4% fewer |
| Logical reads, `gift` | 1,823 | 1,737 | 4.7% fewer |
| Total logical reads | 13,200 | 2,145 | 83.8% fewer |
| Scan count per table | 9 | 1 | Parallel plan replaced by a single-threaded plan |
| CPU time | 615 ms | 136 ms | 77.9% less |
| Elapsed time | 157 ms | 143 ms | 8.9% less |

The query result was identical in both runs (189,128 donors, 557,939 gifts, and a total of 7,655,453.83), and equal to the values computed from the raw files.

### Interpretation

- Logical reads are the main measure, because they do not depend on other activity on the computer. The reads of `donor_promotion` fell from 11,377 pages to 408.
- Without the index, the scan count of 9 shows that SQL Server spread the work across parallel threads, which is why its CPU time (summed across threads) is about four times its elapsed time. With the index, the query ran on one thread and used 77.9% less CPU in total.
- Elapsed time changed little. Each measurement is a single run, and differences of a few milliseconds are within normal variation, so this document makes no claim about elapsed time.
- `gift` is read in full in both runs, because every donor's gifts are needed.

### Limitations

- Each measurement is a single run on one computer, a Mac running SQL Server under x86-64 emulation.
- The cost of the index during loading was not measured. Every load writes 3,325,709 rows to `core.donor_promotion`, and the index must be updated for each of them.
- `scripts/create_core.sh` drops and recreates the core tables, which removes the index. `sql/indexes/create_indexes.sql` must run after the tables are created; the one-command rebuild (M1-12) includes it.

## How to reproduce

From the repository root, with the core tables loaded:

```
./scripts/measure_index.sh
```
