"""Offline contract renewal review. No messages, network calls or credentials required."""
import argparse
import csv
from datetime import date, timedelta
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parent
FIELDS = ("contract_id", "supplier", "owner", "renewal_date", "notice_days",
          "annual_gbp", "payment_terms", "status")
WINDOWS = ("0-30", "31-60", "61-90")
PRIORITIES = ("Missed", "Today", "Next 7 days")
MAX_BYTES = 10 * 1024 * 1024


def iso(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


def validate(rows):
    if not rows:
        raise ValueError("No complete contracts found")
    seen = set()
    for n, row in enumerate(rows, 1):
        if set(row) != set(FIELDS):
            raise ValueError(f"Contract {n}: unexpected or missing fields")
        cid = row["contract_id"]
        if not re.fullmatch(r"CR-[0-9]{3,8}", cid) or cid in seen:
            raise ValueError(f"Contract {n}: invalid or duplicate contract ID")
        seen.add(cid)
        for name in ("owner", "supplier"):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'()/,-]{0,79}", row[name]):
                raise ValueError(f"Contract {n}: unsafe or invalid {name}")
        if row["status"] not in {"Open", "Renewed", "Cancelled"}:
            raise ValueError(f"Contract {n}: invalid status")
        if not re.fullmatch(r"Net [1-9][0-9]{0,2}", row["payment_terms"]):
            raise ValueError(f"Contract {n}: expected payment terms such as Net 30")
        for name, lo, hi in (("notice_days", 0, 365), ("annual_gbp", 1, 10**9)):
            if type(row[name]) is not int or not lo <= row[name] <= hi:
                raise ValueError(f"Contract {n}: invalid {name}")
        try:
            iso(row["renewal_date"]) - timedelta(days=row["notice_days"])
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Contract {n}: invalid renewal or notice date") from exc


def parse_pdf(data: bytes):
    """Read the documented text template, rejecting incomplete pages or records."""
    from pypdf import PdfReader
    if not 0 < len(data) <= MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("Expected a PDF of at most 10 MiB")
    try:
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 100:
            raise ValueError("Unsupported PDF")
        pages = [page.extract_text() or "" for page in pdf.pages]
    except Exception as exc:
        raise ValueError("Expected a readable, unencrypted PDF of 1 to 100 pages") from exc
    rows = []
    for i, text in enumerate(pages, 1):
        start = len(rows)
        current = {}
        for raw in text.splitlines():
            line = raw.strip()
            if (not line or line in ("Contract renewal schedule",
                                     "Fictional contract summaries for portfolio testing only")
                    or re.fullmatch(r"Sheet \d+", line)):
                continue
            label, sep, value = line.partition(":")
            field = label.strip().lower().replace(" ", "_")
            if not sep or field != FIELDS[len(current)]:
                raise ValueError(f"Page {i}: expected {FIELDS[len(current)]} in template order")
            value = value.strip()
            if field in ("annual_gbp", "notice_days"):
                if not re.fullmatch(r"[0-9]{1,10}", value):
                    raise ValueError(f"Page {i}: expected a whole number for {field}")
                value = int(value)
            current[field] = value
            if len(current) == len(FIELDS):
                rows.append(current)
                current = {}
        if current or len(rows) == start:
            raise ValueError(f"Page {i}: incomplete or missing contract. Scans require OCR.")
    validate(rows)
    return rows


def analyse(records, as_of):
    """Use calendar dates, mutually exclusive buckets and separate notice urgency."""
    validate(records)
    rows = []
    for row in records:
        renewal = iso(row["renewal_date"])
        deadline = renewal - timedelta(days=row["notice_days"])
        d = (renewal - as_of).days
        left = (deadline - as_of).days
        if row["status"] != "Open":
            bucket = priority = "Closed"
        else:
            bucket = ("Overdue" if d < 0 else "0-30" if d <= 30 else "31-60" if d <= 60
                      else "61-90" if d <= 90 else "Later")
            priority = ("Missed" if left < 0 else "Today" if left == 0
                        else "Next 7 days" if left <= 7 else "Upcoming")
        rows.append(dict(row, notice_date=deadline.isoformat(), days_to_renewal=d,
                         bucket=bucket, priority=priority))
    return sorted(rows, key=lambda r: (r["notice_date"], r["contract_id"]))


def summary(rows):
    groups = {
        "all": rows,
        "within_90": [r for r in rows if r["bucket"] in WINDOWS],
        "at_risk": [r for r in rows if r["bucket"] in WINDOWS and r["priority"] in PRIORITIES],
    }
    for band in ("Overdue", *WINDOWS, "Later", "Closed"):
        groups[band] = [r for r in rows if r["bucket"] == band]
    return {key: {"count": len(group), "annual_gbp": sum(r["annual_gbp"] for r in group)}
            for key, group in groups.items()}


def persist(db, rows, as_of):
    """Store one current snapshot and a separate history of queued drafts."""
    stamp = as_of.isoformat()
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS contracts (
            contract_id TEXT PRIMARY KEY, supplier TEXT NOT NULL, owner TEXT NOT NULL,
            renewal_date TEXT NOT NULL, notice_days INTEGER, annual_gbp INTEGER,
            payment_terms TEXT, status TEXT, notice_date TEXT, days_to_renewal INTEGER,
            bucket TEXT, priority TEXT, as_of TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS drafts (
            contract_id TEXT, renewal_date TEXT, bucket TEXT, first_seen TEXT,
            PRIMARY KEY(contract_id, renewal_date, bucket))""")
        db.execute("DELETE FROM contracts")
        db.executemany("""INSERT INTO contracts VALUES (
            :contract_id,:supplier,:owner,:renewal_date,:notice_days,:annual_gbp,
            :payment_terms,:status,:notice_date,:days_to_renewal,:bucket,:priority,:as_of)""",
                       [dict(r, as_of=stamp) for r in rows])
        db.execute("""CREATE VIEW IF NOT EXISTS renewal_queue AS
            SELECT *, CASE WHEN priority IN ('Missed','Today','Next 7 days')
                      THEN annual_gbp ELSE 0 END AS at_risk_gbp
            FROM contracts WHERE status='Open' AND days_to_renewal BETWEEN 0 AND 90""")
        cur = db.execute("""INSERT OR IGNORE INTO drafts
            SELECT contract_id, renewal_date, bucket, as_of FROM renewal_queue""")
        created = cur.rowcount
        totals = db.execute("""SELECT count(*),coalesce(sum(annual_gbp),0),
                             coalesce(sum(at_risk_gbp),0) FROM renewal_queue""").fetchone()
        stats = summary(rows)
        if totals != (stats["within_90"]["count"], stats["within_90"]["annual_gbp"],
                      stats["at_risk"]["annual_gbp"]):
            raise RuntimeError("SQL totals do not match the parsed portfolio")
        return created


def write_rows(path, columns, data):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(data)


def run(source, output, as_of, expected_count=None):
    source, output = Path(source), Path(output)
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("PDF exceeds the 10 MiB limit")
    rows = analyse(parse_pdf(source.read_bytes()), as_of)
    if expected_count is not None and len(rows) != expected_count:
        raise ValueError(f"Expected {expected_count} rows, received {len(rows)}")
    stamp = as_of.isoformat()
    page = (ROOT / "dashboard_template.html").read_text(encoding="utf-8")
    if page.count("__RENEWAL_DATA__") != 1:
        raise ValueError("The dashboard template needs one data placeholder")
    payload = json.dumps({"as_of": stamp, "rows": rows}, ensure_ascii=True).replace("<", "\\u003c")
    output.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(output / "portfolio.sqlite")
    try:
        created = persist(db, rows, as_of)
        history = {tuple(row[:3]): row[3] for row in db.execute("SELECT * FROM drafts")}
    finally:
        db.close()
    export, queue = [], []
    for row in rows:
        active = row["bucket"] in WINDOWS
        exposed = active and row["priority"] in PRIORITIES
        export.append(dict(row, as_of=stamp, in_window=int(active), at_risk=int(exposed),
                           at_risk_gbp=row["annual_gbp"] if exposed else 0))
        if active:
            key = (row["contract_id"], row["renewal_date"], row["bucket"])
            message = (f"Review {row['supplier']} with {row['owner']}. "
                       f"Notice deadline {row['notice_date']}. "
                       f"Renewal date {row['renewal_date']}. Confirm the decision and record the outcome.")
            queue.append(dict(contract_id=key[0], renewal_date=key[1], bucket=key[2],
                              first_seen=history[key], owner=row["owner"], priority=row["priority"],
                              notice_date=row["notice_date"], annual_gbp=row["annual_gbp"],
                              draft=message))
    write_rows(output / "contracts.csv", list(export[0]), export)
    write_rows(output / "reminders.csv", ["contract_id", "renewal_date", "bucket", "first_seen",
               "owner", "priority", "notice_date", "annual_gbp", "draft"], queue)
    stats = dict(as_of=stamp, **summary(rows))
    (output / "summary.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    (output / "dashboard.html").write_text(page.replace("__RENEWAL_DATA__", payload), encoding="utf-8")
    return stats, created


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=ROOT / "sample_contracts.pdf")
    parser.add_argument("--as-of", type=iso, default=date(2026, 12, 31), metavar="YYYY-MM-DD")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs")
    parser.add_argument("--expected-count", type=int, help="Abort if the portfolio size differs")
    args = parser.parse_args()
    try:
        stats, created = run(args.pdf, args.output, args.as_of, args.expected_count)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(stats, indent=2))
    print(f"{created} new draft(s). No messages sent. Open {args.output / 'dashboard.html'}")


if __name__ == "__main__":
    main()
