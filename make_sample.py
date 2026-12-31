"""Build a deterministic, text-based PDF portfolio of fictional service contracts."""
from datetime import date, timedelta
from pathlib import Path

REFERENCE = date(2026, 12, 31)
# Fictional supplier, team, days until renewal, notice period, annual GBP, payment term, status.
SAMPLE = [
    ("Asterfield Cloud", "Technology", 0, 30, 24000, 30, "Open"),
    ("Finchgrove Print", "Operations", 6, 14, 7800, 14, "Open"),
    ("Kestrel Lane Media", "Marketing", 12, 7, 15600, 30, "Open"),
    ("Slatehaven Systems", "Technology", 15, 15, 42000, 30, "Open"),
    ("Briarloop Services", "Operations", 21, 14, 12600, 45, "Open"),
    ("Mossfield Studio", "Marketing", 23, 15, 18000, 30, "Open"),
    ("Alderquay Freight", "Operations", 30, 14, 36000, 45, "Open"),
    ("Orchard Link Data", "Technology", 31, 30, 48000, 30, "Open"),
    ("Redfern Ledger", "Finance", 38, 30, 14400, 30, "Open"),
    ("Thornbay Facilities", "Operations", 45, 60, 30000, 60, "Open"),
    ("Riverfern Creative", "Marketing", 50, 30, 21600, 30, "Open"),
    ("Juniper Vale Audit", "Finance", 60, 30, 28800, 45, "Open"),
    ("Harbourlight Compute", "Technology", 61, 60, 72000, 30, "Open"),
    ("Oakmist Fulfilment", "Operations", 67, 30, 43200, 45, "Open"),
    ("Birchpath Learning", "People", 75, 30, 9600, 30, "Open"),
    ("Mapleforge Benefits", "People", 90, 60, 33600, 30, "Open"),
    ("Ridgepath Advisory", "Finance", -1, 30, 8400, 30, "Open"),
    ("Larkshore Storage", "Operations", -12, 30, 19800, 45, "Open"),
    ("Seaflint Networks", "Technology", 91, 60, 60000, 30, "Open"),
    ("Birchway Insight", "Marketing", 125, 30, 25200, 30, "Open"),
    ("Fablecross Events", "People", 165, 45, 11400, 14, "Open"),
    ("Westcairn Accounts", "Finance", 19, 30, 12000, 45, "Renewed"),
    ("Fernstone Mobility", "Operations", 42, 60, 18000, 30, "Cancelled"),
    ("Sparrowmere Labs", "Technology", 88, 60, 54000, 30, "Renewed"),
]


def records():
    for i, (vendor, team, offset, notice, amount, net, status) in enumerate(SAMPLE, 1):
        yield dict(contract_id=f"CR-{i:03}", supplier=vendor, owner=team,
                   renewal_date=(REFERENCE + timedelta(days=offset)).isoformat(),
                   notice_days=notice, annual_gbp=amount, payment_terms=f"Net {net}", status=status)


def generate(path):
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas
    c = Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("Contract renewal schedule | Synthetic data")
    c.setAuthor("")
    c.setCreator("Contract renewal analytics")
    for i, row in enumerate(records()):
        if i % 6 == 0:
            if i:
                c.showPage()
            c.setFillColor(HexColor("#102D40"))
            c.setFont("Helvetica-Bold", 22)
            c.drawString(36, 785, "Contract renewal schedule")
            c.setFont("Helvetica", 10)
            c.drawString(36, 760, "Fictional contract summaries for portfolio testing only")
            c.drawRightString(558, 785, f"Sheet {i // 6 + 1}")
        y = 730 - (i % 6) * 115
        c.setStrokeColor(HexColor("#99B5B8"))
        c.line(36, y, 558, y)
        for j, (key, value) in enumerate(row.items()):
            c.setFont("Helvetica-Bold" if j == 0 else "Helvetica", 11)
            c.setFillColor(HexColor("#006A64" if j == 0 else "#102D40"))
            label = key.replace("_", " ").title().replace(" Gbp", " GBP").replace(" Id", " ID")
            c.drawString(36 + 271 * (j // 4), y - 23 - 20 * (j % 4), f"{label}: {value}")
    c.save()


if __name__ == "__main__":
    generate(Path(__file__).with_name("sample_contracts.pdf"))
