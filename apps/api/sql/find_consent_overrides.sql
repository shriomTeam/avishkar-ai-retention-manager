-- READ ONLY. Finds existing clients whose "no consent" the old "clients agreed" tick may have turned into consent.
-- Returns ids only, no names or contact details. Changes nothing.
--
-- The override happened in Nurture's column-matching import (from 17 Dec 2026): with the box ticked, a client the
-- clinic already had got consent on any channel the file had no answer for. STOP and unsubscribe were never undone.
-- No per-client record was kept of who was in each file, so this is a list to check, not proof.

BEGIN TRANSACTION READ ONLY;

-- 1. Which clinics ticked the box on such an upload. No rows means nobody is affected.
SELECT t.name AS clinic, i.tenant_id, i.created_at, i.created_by, i.filename, i.stats ->> 'clients' AS clients_in_file
FROM retention.nurture_imports i JOIN retention.tenants t ON t.id = i.tenant_id
WHERE i.signature <> '' AND i.options ->> 'consent' = 'true'
ORDER BY i.tenant_id, i.created_at;

-- 2. Clients who existed before such an upload and can be messaged now.
--    likely   = our records show they lacked consent before an upload, and they have it now
--    possible = no such record either way
WITH ticked AS (
    SELECT tenant_id, min(created_at) AS first_at, max(created_at) AS last_at
    FROM retention.nurture_imports
    WHERE signature <> '' AND options ->> 'consent' = 'true'
    GROUP BY tenant_id),
who AS (
    SELECT p.tenant_id, p.id, p.external_id, ticked.first_at, ticked.last_at,
           p.sms_opt_in AND p.sms_opted_out_at IS NULL AS sms_now,
           p.email_opt_in AND p.email_opted_out_at IS NULL AS email_now
    FROM retention.patients p JOIN ticked ON ticked.tenant_id = p.tenant_id
    -- 5 minutes: clients created by the upload itself are stored a little before its record
    WHERE p.source = 'csv' AND p.created_at < ticked.last_at - interval '5 minutes'),
checked AS (
    SELECT who.*,
           EXISTS (SELECT 1 FROM retention.audit_events e
                   WHERE e.tenant_id = who.tenant_id AND e.patient_id = who.id AND e.event_type = 'blocked'
                     AND e.meta ->> 'reason' = 'no_sms_consent' AND e.ts < who.last_at) AS sms_was_refused,
           EXISTS (SELECT 1 FROM retention.audit_events e
                   WHERE e.tenant_id = who.tenant_id AND e.patient_id = who.id AND e.event_type = 'blocked'
                     AND e.meta ->> 'reason' = 'no_email_consent' AND e.ts < who.last_at) AS email_was_refused,
           EXISTS (SELECT 1 FROM retention.actions a
                   WHERE a.patient_id = who.id AND a.kind = 'nurture_call' AND a.created_at < who.last_at
                     AND a.context LIKE '%no consent for messages%') AS had_no_consent_call,
           (SELECT count(*) FROM retention.messages m
            WHERE m.patient_id = who.id AND m.direction = 'out' AND m.status IN ('sent', 'delivered')
              AND m.created_at > who.first_at) AS messages_sent_since
    FROM who
    WHERE who.sms_now OR who.email_now)
SELECT CASE WHEN (sms_now AND sms_was_refused) OR (email_now AND email_was_refused) OR had_no_consent_call
            THEN 'likely' ELSE 'possible' END AS finding,
       tenant_id, id AS patient_id, external_id AS client_id_in_file, sms_now, email_now,
       sms_was_refused, email_was_refused, had_no_consent_call, messages_sent_since
FROM checked
ORDER BY finding, tenant_id, messages_sent_since DESC;

ROLLBACK;
