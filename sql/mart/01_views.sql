-- Mart views read by the model (M2) and the AI agent (M3). Issue M1-09.
-- Leakage rules (docs/data_profile.md):
--   1. History features use only promotions with field_suffix 3 or higher; 97NK (suffix 2) built the targets.
--   2. History features use only gifts dated before the donor's 97NK mailing month, the point of prediction.
-- mart.training_labels is the only view that exposes target_b and target_d.
USE [donor_intelligence];
GO

-- One row per donor: attributes, plus the summary fields that refer only to the period before
-- the 97NK mailing month. For the date fields and the amounts tied to them (LASTGIFT, MAXRAMNT,
-- MINRAMNT), every date was checked against each donor's 97NK mailing month in the raw files.
-- TIMELAG is derived from FISTDATE and NEXTDATE, both checked. CARDPM12 and NUMPRM12 cover
-- 9603 to 9702 according to the dictionary.
-- Excluded: RAMNTALL, NGIFTALL, CARDGIFT, and AVGGIFT, because it is not known whether they
-- include the 97NK gift; NUMPROM and CARDPROM, because their period is not defined.
-- mart.donor_rfa_asof recomputes equivalents from mart.gift_history.
CREATE OR ALTER VIEW mart.donor_profile
AS
SELECT d.controln,
       d.sample,
       d.origin_date,
       d.osource,
       d.tcode,
       d.state,
       d.zip,
       d.mailcode,
       d.chapter_region_code,
       d.birth_date,
       d.noexch,
       d.recinhse,
       d.recp3,
       d.recpgvg,
       d.recsweep,
       d.mdmaud,
       d.domain,
       d.cluster,
       d.age,
       d.ageflag,
       d.homeownr,
       d.child03,
       d.child07,
       d.child12,
       d.child18,
       d.numchld,
       d.income,
       d.gender,
       d.wealth1,
       d.hit,
       d.datasrce,
       d.solp3,
       d.solih,
       d.major,
       d.wealth2,
       d.geocode,
       d.pepstrfl,
       d.hphone_d,
       d.cluster2,
       d.geocode2,
       s.first_gift_date,
       s.second_gift_date,
       s.timelag,
       s.last_gift_date,
       s.last_gift_amount,
       s.max_gift_date,
       s.max_gift_amount,
       s.min_gift_date,
       s.min_gift_amount,
       s.last_promotion_date,
       s.cardpm12,
       s.numprm12
FROM core.donor AS d
JOIN core.donor_summary AS s ON s.controln = d.controln;
GO

-- One row per gift dated before the donor's 97NK mailing month, from promotions with suffix 3 or higher.
CREATE OR ALTER VIEW mart.gift_history
AS
SELECT g.controln,
       g.promotion_code,
       p.promotion_year,
       p.promotion_type,
       g.gift_date,
       g.gift_amount,
       dp.mail_date AS prediction_date
FROM core.gift AS g
JOIN core.promotion AS p
  ON p.promotion_code = g.promotion_code
 AND p.field_suffix >= 3                                   -- rule 1
JOIN core.donor_promotion AS dp
  ON dp.controln = g.controln
 AND dp.promotion_code = '97NK'                            -- the donor's point of prediction
WHERE g.gift_date < dp.mail_date;                          -- rule 2
GO

-- One row per donor: recency, frequency, and amount features as of the 97NK mailing.
CREATE OR ALTER VIEW mart.donor_rfa_asof
AS
WITH prediction AS (
    -- Each donor's point of prediction, and the RFA status the dictionary documents as of that date.
    SELECT d.controln, d.sample, dp.mail_date AS prediction_date, dp.rfa_code AS rfa_2
    FROM core.donor AS d
    JOIN core.donor_promotion AS dp
      ON dp.controln = d.controln
     AND dp.promotion_code = '97NK'
),
ordered AS (
    -- Window functions over each donor's gifts: the latest gift, and the gap since the previous gift.
    -- Gift dates are months, so two gifts can share the latest month; promotion_code breaks the tie,
    -- which makes last_gift_amount_asof the amount of the alphabetically first of those promotions.
    SELECT h.controln, h.gift_date, h.gift_amount, h.prediction_date,
           ROW_NUMBER() OVER (PARTITION BY h.controln ORDER BY h.gift_date DESC, h.promotion_code) AS recency_rank,
           LAG(h.gift_date) OVER (PARTITION BY h.controln ORDER BY h.gift_date, h.promotion_code) AS previous_gift_date
    FROM mart.gift_history AS h
),
totals AS (
    SELECT controln,
        COUNT(*) AS gifts_total,
        SUM(gift_amount) AS amount_total,
        AVG(gift_amount) AS avg_gift_amount,
        MIN(gift_amount) AS min_gift_amount_asof,
        -- Windows: the 12, 24, or 36 months before the mailing month. The upper bound is already
        -- enforced by mart.gift_history (gift_date < prediction_date).
        SUM(CASE WHEN gift_date >= DATEADD(month, -12, prediction_date) THEN 1 ELSE 0 END) AS gifts_12m,
        SUM(CASE WHEN gift_date >= DATEADD(month, -12, prediction_date) THEN gift_amount ELSE 0 END) AS amount_12m,
        SUM(CASE WHEN gift_date >= DATEADD(month, -24, prediction_date) THEN 1 ELSE 0 END) AS gifts_24m,
        SUM(CASE WHEN gift_date >= DATEADD(month, -24, prediction_date) THEN gift_amount ELSE 0 END) AS amount_24m,
        SUM(CASE WHEN gift_date >= DATEADD(month, -36, prediction_date) THEN 1 ELSE 0 END) AS gifts_36m,
        SUM(CASE WHEN gift_date >= DATEADD(month, -36, prediction_date) THEN gift_amount ELSE 0 END) AS amount_36m,
        MAX(CASE WHEN recency_rank = 1 THEN gift_date END) AS last_gift_date_asof,
        MAX(CASE WHEN recency_rank = 1 THEN gift_amount END) AS last_gift_amount_asof,
        -- AVG ignores the NULL gap of each donor's first gift.
        AVG(CAST(DATEDIFF(month, previous_gift_date, gift_date) AS decimal(9, 2))) AS avg_months_between_gifts
    FROM ordered
    GROUP BY controln
),
exposure AS (
    -- Promotions with suffix 3 or higher mailed before the donor's point of prediction.
    -- 565 gifts in the source files have no recorded mail date for their promotion, so
    -- response_rate is gifts per recorded promotion, not responses to individual mailings.
    SELECT dp.controln, COUNT(*) AS promotions_received
    FROM core.donor_promotion AS dp
    JOIN core.promotion AS p
      ON p.promotion_code = dp.promotion_code
     AND p.field_suffix >= 3
    JOIN prediction AS pr ON pr.controln = dp.controln
    WHERE dp.mail_date < pr.prediction_date
    GROUP BY dp.controln
)
SELECT pr.controln,
       pr.sample,
       pr.prediction_date,
       pr.rfa_2,
       COALESCE(t.gifts_total, 0) AS gifts_total,
       COALESCE(t.amount_total, 0) AS amount_total,
       t.avg_gift_amount,
       t.min_gift_amount_asof,
       COALESCE(t.gifts_12m, 0) AS gifts_12m,
       COALESCE(t.amount_12m, 0) AS amount_12m,
       COALESCE(t.gifts_24m, 0) AS gifts_24m,
       COALESCE(t.amount_24m, 0) AS amount_24m,
       COALESCE(t.gifts_36m, 0) AS gifts_36m,
       COALESCE(t.amount_36m, 0) AS amount_36m,
       t.last_gift_date_asof,
       t.last_gift_amount_asof,
       DATEDIFF(month, t.last_gift_date_asof, pr.prediction_date) AS months_since_last_gift,
       t.avg_months_between_gifts,
       COALESCE(e.promotions_received, 0) AS promotions_received,
       CASE WHEN COALESCE(e.promotions_received, 0) = 0 THEN NULL
            ELSE CAST(COALESCE(t.gifts_total, 0) AS decimal(9, 4)) / e.promotions_received END AS response_rate
FROM prediction AS pr
LEFT JOIN totals AS t ON t.controln = pr.controln
LEFT JOIN exposure AS e ON e.controln = pr.controln;
GO

-- The only view that exposes the targets. Train on sample = 'learning'; evaluate on sample = 'validation'.
CREATE OR ALTER VIEW mart.training_labels
AS
SELECT t.controln, d.sample, t.target_b, t.target_d
FROM core.donor_target AS t
JOIN core.donor AS d ON d.controln = t.controln;
GO
