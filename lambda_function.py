"""Optional single-PDF snapshot import. The handler queues review items only."""

from contextlib import closing
from hashlib import sha256
import json
import os

from renewals import FIELDS, MAX_BYTES, iso, parse_pdf


RESERVE = """
    INSERT INTO renewal.snapshots (as_of, records_sha256, contract_count)
    VALUES (%s, %s, %s) ON CONFLICT (as_of) DO NOTHING
    RETURNING as_of
"""
READ_EXISTING = """
    SELECT records_sha256 FROM renewal.snapshots WHERE as_of = %s
"""
INSERT_CONTRACT = """
    INSERT INTO renewal.contracts
        (as_of, contract_id, supplier, owner, renewal_date, notice_days,
         annual_gbp, payment_terms, status)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
DRAFT = """
    INSERT INTO renewal.reminder_drafts (contract_id, renewal_date, bucket, source_date)
    SELECT contract_id, renewal_date, bucket, as_of FROM renewal.analysis
    WHERE as_of = %s AND in_window
    ON CONFLICT (contract_id, renewal_date, bucket) DO NOTHING
"""


def validate_request(event, env):
    """Restrict imports to the configured object and an explicit reporting date."""
    if not isinstance(event, dict) or set(event) != {"bucket", "key", "as_of", "expected_count"}:
        raise ValueError("Expected bucket, key, as_of and expected_count")
    for field, variable in (("bucket", "SNAPSHOT_BUCKET"), ("key", "SNAPSHOT_KEY")):
        if not env.get(variable) or event[field] != env[variable]:
            raise ValueError("Source is outside the configured location")
    if type(event["expected_count"]) is not int or event["expected_count"] <= 0:
        raise ValueError("Supply a positive integer record count")
    return iso(event["as_of"])


def extract(event, s3, parse):
    response = s3.get_object(Bucket=event["bucket"], Key=event["key"])
    with closing(response["Body"]) as stream:
        if response.get("ContentLength", 0) > MAX_BYTES:
            raise ValueError("PDF is larger than the import limit")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("Expected a supported PDF")
    rows = parse(data)
    if (len(rows) != event["expected_count"] or
            len({row["contract_id"] for row in rows}) != len(rows)):
        raise ValueError("Incomplete snapshot or duplicate contract ID")
    return rows


def save_snapshot(connect, day, rows):
    """Reserve the date and write every row and draft in one database transaction."""
    values = sorted(tuple(row[field] for field in FIELDS) for row in rows)
    digest = sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()
    result = {"as_of": day.isoformat(), "contracts": len(rows), "drafts_created": 0}
    with connect() as db, db.cursor() as cursor:
        cursor.execute(RESERVE, (day, digest, len(rows)))
        if cursor.fetchone() is None:
            cursor.execute(READ_EXISTING, (day,))
            if cursor.fetchone() != (digest,):
                raise ValueError("A different snapshot already exists for this date")
            result["result"] = "unchanged"
        else:
            cursor.executemany(INSERT_CONTRACT, [(day, *row) for row in values])
            cursor.execute(DRAFT, (day,))
            result.update(result="loaded", drafts_created=cursor.rowcount)
    return result


def connect_rds():
    """Resolve the database secret at invocation time, never from the event."""
    import boto3
    import psycopg

    secret = boto3.client("secretsmanager").get_secret_value(
        SecretId=os.environ["DATABASE_SECRET_ID"]
    )
    config = json.loads(secret["SecretString"])
    return psycopg.connect(
        host=config["host"], port=int(config.get("port", 5432)),
        dbname=config["dbname"], user=config["username"], password=config["password"],
        sslmode="verify-full", sslrootcert=os.environ["RDS_CA_FILE"],
        connect_timeout=10, options="-c statement_timeout=30000",
    )


def lambda_handler(event, context):
    """Process one explicitly requested portfolio PDF. No resources are provisioned."""
    try:
        day = validate_request(event, os.environ)
        import boto3

        records = extract(event, boto3.client("s3"), parse_pdf)
        return save_snapshot(connect_rds, day, records)
    except Exception:
        # Parser and database diagnostics can include record contents or connection details.
        raise RuntimeError("Snapshot import failed. Check input, date and configuration.") from None
