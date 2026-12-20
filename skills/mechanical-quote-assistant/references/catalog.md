# Catalogue and selection guide

## From a forwarded photo to a decision

Read nameplates at native scale. Check for glare, missing suffixes, multiple plates and ambiguous characters such as 0/O, 1/I and 5/S. Record the exact string and the evidence for each critical field privately. An old unit's rating may be different from the customer's actual demand. Respect the operator's source restrictions. Use only the non-sensitive model identifier for permitted external manufacturer searches. Never upload a customer photo to an unrelated lookup service.

| Equipment | Confirm before a firm replacement recommendation |
| --- | --- |
| Water pump | Pump type, application, liquid and solids, suction or priming, power supply, frequency, required flow at required head, curve and operating limits, ports, connection standard, mounting and clearances. Review materials, seal, temperature and special risks when applicable. |
| Household booster | Water source, tank location, simultaneous demand, height, pipework and expected pressure. Check the budget only if it changes the choice. |
| Motor | Supply, winding connection, phase, frequency, rated output, speed, duty, frame, flange/foot mount, shaft dimensions, enclosure and load. |
| Reducer, compressor, generator or other | Identify the actual function first. Check the relevant load, ratio, torque, pressure at delivered flow, continuous vs peak capacity, interfaces and operating conditions. Use the correct equipment documents and manual review. |

Never combine independent maximum flow and maximum head. Keep original units, distinguish working pressure from differential head, and preserve the speed and impeller version of a curve. A flange needs the right standard, drilling, elevation and centre distances. A thread and a flange are different installations. Where the site cannot be verified, identify a performance candidate and the specific measurements still needed. Do not instruct users to open live housings.

If an old brand is not sold, verify the original from the nameplate or a reliable source, then compare the shop's own options. Do not give a generic online item as a stocked product. Do not treat a file timestamp or an old chat as current commercial evidence.

## Optional local helper

Resolve paths relative to this skill's folder. Python 3.10+ with only the standard library. All catalogues, evidence, cases and replies belong in a **private directory outside the repository**. The agent prepares the case so staff do not have to fill out JSON. Use an already verified worksheet or inspect the relevant product rows and source documents. Keep the original files unchanged.

```sh
python scripts/quote.py --demo
python scripts/quote.py --catalog /private/products.csv --brand "Example Works" --model FP-20A
python scripts/quote.py --catalog /private/products.json --find "voltage=230 V" "kind=pump"
python scripts/quote.py --catalog /private/checked.json --case /private/enquiry.json
python scripts/quote.py --catalog /private/checked.json --case /private/enquiry.json --text-out /private/new-reply.txt
```

- The catalogue is a UTF-8 JSON array or a CSV with headers. Each product needs `brand` and `model`. Check warnings about skipped malformed rows. Lookup ignores case and whitespace, retaining punctuation. Resolve duplicate identities against source pages before quoting. `--find` uses exact field filters ignoring spaces and case and returns up to twelve leads. It never approves fit.
- See [fictional products](../examples/catalog.json), [a replacement case](../examples/replacement.json) and [missing details](../examples/incomplete.json). The sample approval date is deliberately expired. Only `--demo` refreshes it in memory. Do not use demo values in real cases.
- `kind` must be `pump` or `motor` for structured replacement screening. If older tables lack that field, use exact lookups or filters to find relevant leads. Build a small private, checked array of candidates with fields verified from the original documents. Keep unknown fields empty. Do not turn an unmapped table into a claim of no supply.
- Common replacement fields are `voltage`, `phase`, `frequency` and `mounting`. Pumps add `pumpType`, `medium`, `port`, `connection` and required `duty` as [L/min, m]. `power` and `speed` are optional pump constraints if the application requires them. Store paired, verified curve points in `dutyPoints` as a JSON list of pairs, also inside a quoted CSV cell. The helper only matches an explicitly listed point, never interpolates or infers it from ranges. Missing point means review, not proven incompatibility. Motors add `power`, `speed`, `frame`, `shaft` and `dutyClass`.
- Use consistent units and wording. The script compares text conservatively. Have the operator or a qualified person verify conditions the schema cannot express and any required modifications. No script override substitutes for that check.
- For an exact item, start with `{"mode":"exact","brand":"Example Works","model":"FP-20A"}`. For a replacement, start with `mode` and `requirements` in the example. Omit `offer` during discovery. Once checked, add an `offer` for one selected brand and model with `specsVerified: true`, and `fitVerified: true` for a replacement. These are recorded decisions, never defaults.
- Populate `offer.unitPrice` from an approved selling price, `currency` as a three-letter code or RM, and `validUntil` as the last confirmed local date (YYYY-MM-DD) for using that price. For an operator-approved one-off current price, use today's date internally. Do not infer a customer validity promise. Optional fields are integer `quantity` and verified `warranty`. Prices support up to two decimal places. A catalogue's generic price, stock, warranty, notes and internal cost fields are never automatically forwarded.
- Inspect the result. `identify` or `need_details` asks the customer for facts. `map_catalog`, `ambiguous`, `review` or `shortlist` require staff review. `no_match` covers the supplied data only. `draft` is suitable for final human review. The JSON result is internal. Only `reply` goes in a new text file. Make sure the wording matches the evidence and the requested language, including translations of free-text values. The optional `artwork` contains facts for an image brief, not an image file.
