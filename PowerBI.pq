// Blank query named Contracts. ContractsPath is a required Text parameter.
let
    Source = Csv.Document(File.Contents(ContractsPath),
        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Names = {"contract_id", "supplier", "owner", "renewal_date", "notice_days",
             "annual_gbp", "payment_terms", "status", "notice_date", "days_to_renewal",
             "bucket", "priority", "as_of", "in_window", "at_risk", "at_risk_gbp"},
    Selected = Table.SelectColumns(Headers, Names, MissingField.Error),
    Types = Table.TransformColumnTypes(Selected, {
        {"contract_id", type text}, {"supplier", type text}, {"owner", type text},
        {"payment_terms", type text}, {"status", type text}, {"bucket", type text},
        {"priority", type text}, {"annual_gbp", Currency.Type}, {"at_risk_gbp", Currency.Type}
    }, "en-GB"),
    IsoDate = (s as text) as date =>
        Date.FromText(s, [Format = "yyyy-MM-dd", Culture = "en-GB"]),
    Integer = (s as text) as number =>
        let n = Number.FromText(s, "en-GB")
        in if Number.RoundDown(n) = n then Int64.From(n) else error "Expected an integer.",
    Typed = Table.TransformColumns(Types, {
        {"as_of", IsoDate, type date}, {"renewal_date", IsoDate, type date},
        {"notice_date", IsoDate, type date}, {"notice_days", Integer, Int64.Type},
        {"days_to_renewal", Integer, Int64.Type}, {"in_window", Integer, Int64.Type},
        {"at_risk", Integer, Int64.Type}
    }),
    Clean = Table.Buffer(Table.TransformColumns(Typed, {
        {"contract_id", Text.Trim, type text}, {"owner", Text.Trim, type text},
        {"supplier", Text.Trim, type text}, {"payment_terms", Text.Trim, type text}
    })),
    CheckRow = (r as record) as logical =>
        let
            d = Duration.Days(r[renewal_date] - r[as_of]),
            notice = Date.AddDays(r[renewal_date], -r[notice_days]),
            remaining = Duration.Days(notice - r[as_of]),
            active = r[status] = "Open",
            due = active and d >= 0 and d <= 90,
            risk = due and remaining <= 7,
            band = if not active then "Closed" else if d < 0 then "Overdue"
                   else if d <= 30 then "0-30" else if d <= 60 then "31-60"
                   else if d <= 90 then "61-90" else "Later",
            urgency = if not active then "Closed" else if remaining < 0 then "Missed"
                      else if remaining = 0 then "Today"
                      else if remaining <= 7 then "Next 7 days" else "Upcoming",
            values = Record.FieldValues(r)
        in
            not List.Contains(values, null) and not List.Contains(values, "")
            and List.Contains({"Open", "Renewed", "Cancelled"}, r[status])
            and r[annual_gbp] > 0 and r[notice_days] >= 0 and r[notice_days] <= 365
            and r[notice_date] = notice and r[days_to_renewal] = d
            and r[bucket] = band and r[priority] = urgency
            and r[in_window] = (if due then 1 else 0)
            and r[at_risk] = (if risk then 1 else 0)
            and r[at_risk_gbp] = (if risk then r[annual_gbp] else 0),
    Checked =
        if Table.IsEmpty(Clean) then error "The snapshot is empty."
        else if not Table.IsEmpty(Table.SelectRowsWithErrors(Clean)) then error "Invalid field type."
        else if List.Count(List.Distinct(Clean[as_of])) <> 1 then error "Use one snapshot date."
        else if List.Count(List.Distinct(Clean[contract_id], Comparer.OrdinalIgnoreCase)) <> Table.RowCount(Clean)
            then error "Duplicate contract ID."
        else if not Table.IsEmpty(Table.SelectRows(Clean, each not CheckRow(_)))
            then error "Missing or inconsistent fields. Regenerate contracts.csv."
        else Clean
in
    Checked
