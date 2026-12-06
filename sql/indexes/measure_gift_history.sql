-- Measures the per-donor gift history query (M1-08).
-- For every donor, counts and sums the gifts dated before that donor's 97NK
-- mailing date (the point of prediction), and finds the latest such gift.
-- The outer query summarises the result in one row, so the output stays short;
-- the plan of the inner query is the one being measured.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
GO
-- Warm-up run without statistics, so the measured run does not include the
-- one-time cost of compiling the query or reading pages from disk.
WITH mail AS (
    SELECT controln, mail_date
    FROM core.donor_promotion
    WHERE promotion_code = '97NK'
),
history AS (
    SELECT g.controln, COUNT(*) AS gifts_before, SUM(g.gift_amount) AS amount_before,
           MAX(g.gift_date) AS last_gift_before
    FROM core.gift AS g
    JOIN mail AS m ON m.controln = g.controln
    WHERE g.gift_date < m.mail_date
    GROUP BY g.controln
)
SELECT COUNT(*) AS donors_with_history FROM history;
GO
SET STATISTICS IO ON;
SET STATISTICS TIME ON;
SET STATISTICS PROFILE ON;
GO
WITH mail AS (
    SELECT controln, mail_date
    FROM core.donor_promotion
    WHERE promotion_code = '97NK'
),
history AS (
    SELECT g.controln, COUNT(*) AS gifts_before, SUM(g.gift_amount) AS amount_before,
           MAX(g.gift_date) AS last_gift_before
    FROM core.gift AS g
    JOIN mail AS m ON m.controln = g.controln
    WHERE g.gift_date < m.mail_date
    GROUP BY g.controln
)
SELECT COUNT(*) AS donors_with_history,
       SUM(gifts_before) AS gifts_before,
       SUM(amount_before) AS amount_before
FROM history;
GO
SET STATISTICS PROFILE OFF;
SET STATISTICS TIME OFF;
SET STATISTICS IO OFF;
GO
