# Minimal demo (synthetic, illustrative)

This directory is a **synthetic** end-to-end example. It is not one of the official
fixed cases, not a hidden input, and not a prepared formal answer.

Input structure:

```
input/case.json             case_id + datasets + explicit missing code -99
input/demo.csv              17 synthetic rows (group A/B, value)
input/task.md               synthetic question
input/output_contract.json  discovered explicit contract (6 required fields)
plan.json                   a predeclared Agent plan (Mann-Whitney U)
```

`-99` in `value` is declared missing in `case.json`; the row is retained in
`raw_snapshot.csv`, excluded from the test, and counted in `n_rows_excluded_missing`.
`notes` is a narrative contract field supplied through the plan's `contract_values`.

## Run

Using the installed skill path (`/skills/weekly-skill`); with a local checkout,
replace it with the checkout's path.

```bash
cd examples/minimal_demo
python /skills/weekly-skill/scripts/prepare_case.py --input-dir input --work /tmp/demo_work
cp plan.json /tmp/demo_work/analysis_plan.json     # in real use the Agent writes the plan
python /skills/weekly-skill/scripts/run_case.py --work /tmp/demo_work --output /tmp/demo_out
```

Expected key facts for this synthetic run: 17 raw rows; 1 declared missing
value; n = 16 in the test (8 A + 8 B); `p_value = 0.0001554001554001554`;
`effect_name = "rank-biserial r"`; `sample_size = 16`; verification passed.
The exact values are illustrative and may round differently in display only.

See `expected_illustrative/result_excerpt.json` for a labeled excerpt.
