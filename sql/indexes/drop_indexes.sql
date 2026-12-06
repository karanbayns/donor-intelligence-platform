-- Removes the candidate index, so the "before" measurement runs without it.
USE [donor_intelligence];
GO
DROP INDEX IF EXISTS ix_donor_promotion_promotion_code ON core.donor_promotion;
GO
