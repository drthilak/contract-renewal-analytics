# Build the renewal dashboard in Power BI Desktop

This handoff contains an import query, eight measures and a report layout for the fictional sample. It uses a local CSV snapshot. No PBIX file or live connection is included. The sample totals were independently checked in Python. The M query and DAX measures have not been run in Power BI.

## Import the snapshot

1. Extract the project ZIP. Locate `contracts.csv` in the project root, or use `outputs/contracts.csv` after running the pipeline.
2. In Power BI Desktop, choose **Home → Transform data**. In Power Query Editor choose **Home → Manage Parameters → New Parameter**. Name it `ContractsPath`, set **Type** to **Text** and **Current Value** to the full local path of your CSV, including the filename. Omit quotation marks.
3. Choose **New Source → Blank Query**. Rename it `Contracts`. Open **Advanced Editor**, replace the contents with [PowerBI.pq](PowerBI.pq) and choose **Done**. Check that the sample has 24 rows and 16 fields, then select **Close & Apply**.
4. Select the **Contracts** table. Use **New measure** once for each definition in [Measures.dax](Measures.dax). Paste the measure name, equals sign and expression together. The examples use comma separators.
5. Format the three value measures as GBP, counts as whole numbers, **Snapshot Date** as a date and **Share At Risk** as a percentage with one decimal place.

## Arrange one report page

- **Header** — Show “Contract renewals · Synthetic data” and **Snapshot Date**. Add an `owner` slicer that filters the page.
- **Cards** — Show **Contracts Due**, **Annual Value Due**, **Contracts At Risk**, **Annual Value At Risk** and **Share At Risk**. Show **Overdue Contracts** and **Overdue Annual Value** separately.
- **Clustered bar chart** — Use `bucket` on the category axis and both annual value measures for due and at-risk contracts. Apply `in_window = 1` to this visual only. Sort by bucket ascending. The risk amount is part of the total, so stacking would double-count it.
- **Review queue** — Use a table with `contract_id`, `supplier`, `owner`, `notice_date`, `priority`, `renewal_date`, `payment_terms` and `annual_gbp`. Choose the date fields directly instead of date hierarchies. Filter this table to `at_risk = 1` and sort by notice date ascending.

## Check the first refresh

Clear the owner slicer. For **31 December 2026**, the expected results are below.

| Days to renewal | Contracts due | Annual value due | Contracts at risk | Annual value at risk |
| --- | ---: | ---: | ---: | ---: |
| 0–30 | 7 | £156,000 | 5 | £102,000 |
| 31–60 | 5 | £142,800 | 2 | £78,000 |
| 61–90 | 4 | £158,400 | 1 | £72,000 |
| **Total** | **16** | **£457,200** | **8** | **£252,000** |

**55.1%** of the annual value due needs review. Two more open contracts worth **£28,200** have passed their renewal date. These stay outside the 90-day totals.

The snapshot uses calendar days and includes both endpoints. At risk means an open contract due in 0–90 days whose notice deadline falls on or before 7 January 2027, including deadlines already missed. This measures annual exposure. The share stays blank if no annual value is due.

The query checks required fields, types, unique IDs, one snapshot date, deadlines, bands and risk flags. Each refresh replaces the imported snapshot. To change the reporting date, regenerate the CSV, check **ContractsPath** points to the regenerated file and select **Refresh**. The measures use the file's date rather than the computer clock.

Microsoft Learn references · [Query parameters](https://learn.microsoft.com/en-us/power-query/power-query-query-parameters) · [Measures in Power BI Desktop](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-measures)
