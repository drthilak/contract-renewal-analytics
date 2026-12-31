# Optional PostgreSQL and AWS workflow

The local demo runs without cloud access. This optional adapter is designed for one complete PDF per reporting date. It has been tested with offline substitutes only. No AWS resources or delivery schedules are included.

## What happens in one invocation

1. The caller provides a reporting date, exact allowed object location and expected contract count. The function reads one PDF from S3 and applies the same parser as the local demo.
2. The importer checks the number of contracts and rejects duplicate IDs. It calculates a fingerprint from the validated fields sorted by contract ID, so reordering records does not create a new snapshot.
3. A PostgreSQL transaction reserves the date, adds the complete snapshot and queues reminder drafts. A failed write rolls back the transaction. Replaying identical records for the same date returns `unchanged`. A different set of records for an existing date raises an error. Corrections require a separately reviewed data change.
4. Each contract ID, renewal date and window can create only one draft. The review queue shows the latest snapshot’s open items within 90 days. Older drafts remain available for audit. No emails or notifications leave the application.

## Run the offline checks

From the project directory, run `python -B -m unittest -v test_cloud`. The tests use the standard library, local project modules and fictional records. SQLite 3.35 or later supports the transaction checks. Earlier versions skip that group.

The test adapter translates schema names and placeholders and represents calendar dates as day numbers. The tests exercise SQL window boundaries, replay, rollback, new windows and comparison with Python across six dates. They also use a fake S3 client. Integration with PostgreSQL types, live permissions, cloud networking and database concurrency still requires a separate test environment.

## Requirements for an authorised deployment

- Apply [postgres.sql](postgres.sql) to an isolated PostgreSQL database as its schema owner. Use a separate application role with schema usage, table reads and inserts, and read access to the views.
- Package [lambda_function.py](lambda_function.py) and [renewals.py](renewals.py) with compatible Python builds of `pypdf`, `boto3` and `psycopg` 3, including its PostgreSQL client library. Use the handler `lambda_function.lambda_handler`.
- Supply the configuration below outside source control. The runtime needs read access to the configured object and database secret, a trusted CA bundle, and network access to the relevant AWS services and RDS endpoint.
- Limit invocation to a trusted caller. Test with the synthetic PDF before considering real information. This reader accepts the project's text template only, up to 10 MiB and 100 pages.

| Environment variable | Required value |
| --- | --- |
| `SNAPSHOT_BUCKET` | Exact source bucket name |
| `SNAPSHOT_KEY` | Exact key of the complete PDF |
| `DATABASE_SECRET_ID` | AWS Secrets Manager identifier for a JSON secret with host, dbname, username, password and optional port |
| `RDS_CA_FILE` | Readable path to a trusted CA file for the RDS endpoint |

The following is a fictional event for an explicit invocation. A standard S3 notification has a different structure.

```json
{
  "bucket": "example-portfolio-bucket",
  "key": "demo/sample_contracts.pdf",
  "as_of": "2026-12-31",
  "expected_count": 24
}
```

A first load of the sample should queue 16 drafts. A repeat should queue zero. If a call fails or times out, check the snapshot before retrying. The handler withholds underlying exceptions because they may contain document or connection details.

## Review queries

```sql
SELECT * FROM renewal.summary ORDER BY as_of DESC;

SELECT owner, contract_id, renewal_date, notice_date, annual_gbp, priority
FROM renewal.review_queue
WHERE at_risk
ORDER BY notice_date, contract_id;
```

For the supplied reporting date, the synthetic example has 16 open contracts worth £457,200 annually in the next 90 days, including today. Eight of those contracts, worth £252,000, have a notice deadline within seven days or already in the past. This is annual contract value requiring review. It is not a forecast of loss.
