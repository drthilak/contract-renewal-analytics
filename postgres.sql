-- Optional PostgreSQL implementation. Apply once as the schema owner.
-- One complete, immutable portfolio snapshot per reporting date.
BEGIN;
CREATE SCHEMA IF NOT EXISTS renewal;

CREATE TABLE IF NOT EXISTS renewal.snapshots (
    as_of date PRIMARY KEY,
    records_sha256 text NOT NULL CHECK (length(records_sha256) = 64),
    contract_count integer NOT NULL CHECK (contract_count > 0),
    loaded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS renewal.contracts (
    as_of date NOT NULL REFERENCES renewal.snapshots (as_of),
    contract_id text NOT NULL CHECK (length(trim(contract_id)) > 0),
    supplier text NOT NULL CHECK (length(trim(supplier)) > 0),
    owner text NOT NULL CHECK (length(trim(owner)) > 0),
    renewal_date date NOT NULL,
    notice_days integer NOT NULL CHECK (notice_days >= 0),
    annual_gbp bigint NOT NULL CHECK (annual_gbp > 0),
    payment_terms text NOT NULL,
    status text NOT NULL CHECK (status IN ('Open', 'Renewed', 'Cancelled')),
    PRIMARY KEY (as_of, contract_id)
);

CREATE TABLE IF NOT EXISTS renewal.reminder_drafts (
    contract_id text NOT NULL,
    renewal_date date NOT NULL,
    bucket text NOT NULL CHECK (bucket IN ('0-30', '31-60', '61-90')),
    source_date date NOT NULL,
    PRIMARY KEY (contract_id, renewal_date, bucket),
    FOREIGN KEY (source_date, contract_id) REFERENCES renewal.contracts (as_of, contract_id)
);

-- All dates are calendar dates. A seven-day threshold includes the seventh day.
CREATE OR REPLACE VIEW renewal.analysis AS
WITH dated AS (
    SELECT c.*, renewal_date - notice_days AS notice_date,
           renewal_date - as_of AS days_to_renewal
    FROM renewal.contracts AS c
), classified AS (
    SELECT dated.*,
           CASE WHEN status <> 'Open' THEN 'Closed'
                WHEN days_to_renewal < 0 THEN 'Overdue'
                WHEN days_to_renewal <= 30 THEN '0-30'
                WHEN days_to_renewal <= 60 THEN '31-60'
                WHEN days_to_renewal <= 90 THEN '61-90'
                ELSE 'Later' END AS bucket,
           CASE WHEN status <> 'Open' THEN 'Closed'
                WHEN notice_date < as_of THEN 'Missed'
                WHEN notice_date = as_of THEN 'Today'
                WHEN notice_date <= as_of + 7 THEN 'Next 7 days'
                ELSE 'Upcoming' END AS priority,
           (status = 'Open' AND days_to_renewal BETWEEN 0 AND 90) AS in_window
    FROM dated
)
SELECT classified.*,
       (in_window AND notice_date <= as_of + 7) AS at_risk
FROM classified;

CREATE OR REPLACE VIEW renewal.summary AS
SELECT as_of,
       count(*) AS contracts,
       count(*) FILTER (WHERE in_window) AS upcoming_count,
       coalesce(sum(annual_gbp) FILTER (WHERE in_window), 0) AS upcoming_gbp,
       count(*) FILTER (WHERE at_risk) AS risk_count,
       coalesce(sum(annual_gbp) FILTER (WHERE at_risk), 0) AS risk_gbp,
       count(*) FILTER (WHERE bucket = 'Overdue') AS overdue_count
FROM renewal.analysis
GROUP BY as_of;

-- Only show current open items. Old drafts remain in the audit history.
CREATE OR REPLACE VIEW renewal.review_queue AS
SELECT a.as_of, a.contract_id, a.supplier, a.owner, a.renewal_date, a.notice_date,
       a.annual_gbp, a.bucket, a.priority, a.at_risk, d.source_date
FROM renewal.analysis AS a
JOIN renewal.reminder_drafts AS d
  ON (a.contract_id, a.renewal_date, a.bucket) = (d.contract_id, d.renewal_date, d.bucket)
WHERE a.as_of = (SELECT max(as_of) FROM renewal.snapshots)
  AND a.in_window;
COMMIT;
