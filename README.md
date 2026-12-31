# Contract renewal analytics

**Which contracts need a decision before their renewal month?** This portfolio demonstration reads a fictional PDF schedule, calculates notice deadlines and builds a review queue. It includes a working local dashboard, PostgreSQL and AWS integration code, and a Power BI import guide.

[Final report (PDF)](Contract-Renewal-Final-Report.pdf) · [PowerPoint slides](Contract-Renewal-Presentation.pptx) · [A3 poster (PDF)](Contract-Renewal-Poster.pdf) · [Source PDF](sample_contracts.pdf)

## Explore the dashboard

Download the project ZIP, extract it and open **[dashboard.html](dashboard.html)** in a browser. The included dashboard works offline, with no installation or sign-in. The GitHub file viewer displays the HTML source.

Choose **At risk within 90 days**, filter **Owner** to **Technology**, then sort by **Annual value**. Four contracts worth £186,000 need review. Look up **CR-013**. It renews on 2 March 2027, but its 60-day notice period puts the deadline on 1 January.

## Findings from 24 fictional contracts

The snapshot date is **31 December 2026**. All amounts are annual fees in GBP.

| Days to renewal | Open contracts | Annual value | Flagged contracts | Flagged value |
| --- | ---: | ---: | ---: | ---: |
| 0–30 | 7 | £156,000 | 5 | £102,000 |
| 31–60 | 5 | £142,800 | 2 | £78,000 |
| 61–90 | 4 | £158,400 | 1 | £72,000 |
| **Total** | **16** | **£457,200** | **8** | **£252,000** |

The eight flagged contracts account for **55.1%** of the annual value due. Three of those agreements, worth **£150,000**, renew more than 30 days away. A list limited to next month's renewals would miss them. The flag measures annual exposure requiring review. It does not predict a loss or savings.

- **Deadline** equals renewal date minus the contractual notice period in calendar days.
- **Flagged** means an open contract due from day 0 through day 90 with a notice deadline no later than day 7, including missed deadlines.
- **Excluded** are two past-due renewals worth £28,200, three later agreements worth £96,600 and three renewed or cancelled agreements worth £84,000.
- **Drafts** cover every open renewal in the 90-day window. A unique contract ID, renewal date and window prevent repeat drafts. Nothing sends email.

## Reproduce the analysis

The local workflow uses Python 3.11 or later with the two packages in [requirements.txt](requirements.txt). Python includes SQLite. Use SQLite 3.35 or newer for all cloud-adapter tests. From the extracted project directory, run the following commands.

```sh
python renewals.py --expected-count 24
python -m unittest -v
```

The first run in a fresh output directory creates 16 drafts. Repeat the command to check that zero **new** drafts appear. The current queue still has 16 entries. The script uses a fixed date, so the example stays reproducible. To check the next day without changing the first run, use a separate output directory.

```sh
python renewals.py --as-of 2027-01-01 --expected-count 24 --output outputs-next
```

[make_sample.py](make_sample.py) contains the fictional records and rebuilds the four-page PDF. [renewals.py](renewals.py) validates the text, calculates renewal windows, saves the current snapshot and draft history in SQLite, and exports fresh files to `outputs/`. The copies at the repository root preserve the reference run.

| Output | How to use it |
| --- | --- |
| [contracts.csv](contracts.csv) | Inspect the 24 records and calculated fields or import into Power BI. |
| [reminders.csv](reminders.csv) | Review proposed messages ordered by notice deadline. |
| [summary.json](summary.json) | Reconcile counts and annual values across the windows. |
| [dashboard.html](dashboard.html) | Search suppliers and filter the register. The top summary stays fixed. |
| `outputs/portfolio.sqlite` | Query the local contracts, drafts and renewal_queue view after running the pipeline. |

## Technical scope

- **Local workflow** · [Python tests](test_renewals.py) check PDF extraction, bad inputs, window edges, notice cutoffs, replay and day changes. The reader expects the labelled, text-based [sample format](sample_contracts.pdf), with eight fields in order and a whole number of GBP per year. It does not interpret arbitrary legal clauses or scanned pages.
- **Power BI** · [Power Query, eight DAX measures and setup](PowerBI.md) use the CSV snapshot. No PBIX is included. The calculations were reconciled in Python and have not been executed in Power BI Desktop.
- **Optional cloud workflow** · [Design and invocation](CLOUD.md), [Lambda handler](lambda_function.py) and [PostgreSQL schema](postgres.sql) cover an S3 input, an immutable snapshot on RDS and a draft queue. [Offline tests](test_cloud.py) use simulated clients and SQLite. No live AWS resources or PostgreSQL instance were used.

This is a newly built portfolio demonstration. The data, organisations and outcomes are fictional. Keep real contracts and generated records out of public repositories.
