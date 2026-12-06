-- Indexes kept after a measured improvement (docs/indexes.md). Safe to run repeatedly.
USE [donor_intelligence];
GO
-- Lets queries find each donor's 97NK mailing date without scanning all 3.3 million rows.
IF NOT EXISTS (SELECT 1 FROM sys.indexes
               WHERE name = N'ix_donor_promotion_promotion_code'
                 AND object_id = OBJECT_ID(N'core.donor_promotion'))
    CREATE NONCLUSTERED INDEX ix_donor_promotion_promotion_code
        ON core.donor_promotion (promotion_code)
        INCLUDE (mail_date);
GO
