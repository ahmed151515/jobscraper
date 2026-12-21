# Generalize domain model and glossary for multi-source jobs

Type: grilling
Status: open
Blocked by: 08

## Question

How should `GLOSSARY.md` and the unified single-pipeline domain model evolve to represent both WhatsApp Channels and the external job sources chosen in [Select v1 job sources and risk boundaries](08-grill-job-source-selection-and-risk.md) inside one `js fetch` command, one native OS schedule, and one Review UI?

Resolve:

1. Canonical vocabulary updates in `GLOSSARY.md` (currently `Channel` = WhatsApp newsletter, `Source` = a Channel carrying a Post, `Post` = WhatsApp text/caption, `First seen` = fetch time, `Post hash` = normalized-text SHA-256, `Fetch` = WhatsApp-only fetch).
2. What optional structured metadata a collected item carries (e.g., title, company, URL, location, remote flag, published timestamp, external ID) and how existing WhatsApp Posts fit with nullable fields.
3. Deduplication identity when the same job appears both in a WhatsApp Channel and on Wuzzuf/LinkedIn/a public board (and across re-fetches of the same board listing).
4. Per-source enable/disable, error isolation, optional `js fetch --source ...`, and whether source search configurations live in `config.json` (respecting `ADR-0007`) vs SQLite tables.
5. Which ADR updates/additions are needed (`ADR-0001`, `ADR-0005`, `ADR-0008`).
