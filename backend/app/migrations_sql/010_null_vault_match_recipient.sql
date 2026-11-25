-- Migration 010: Saved trace reports of a visual match to an unwatermarked vault original
-- were stored with the worker's display placeholder as recipient_email. Such a match has no
-- delivery and no recipient: store NULL, so the reports list and the admin leak count
-- don't present it as a traced leak.
UPDATE trace_reports SET recipient_email = NULL
WHERE recipient_email = 'None (unwatermarked vault original)';
