# Inputs, data quality and output_contract

## 1. Input discovery

`prepare_case.py` defaults to `/input` and uses the real files there (`case.json`, `task.md`, dictionaries, data, contract documents). It also records candidate data paths and selection reasons. Nothing is downloaded.

Data sources are tried in this order:

1. An explicit CLI `--data`/`--table`;
2. Case-declared paths (recursively extracted from case fields such as `datasets`, `data`, `data_file`, `db`, `sqlite`, `files`, ...);
3. SQLite when the case has a database/table hint;
4. First declared data reference, then first discovered data file.

Supported data extensions: `.csv`, `.tsv`, `.txt`, `.data`, `.xls`, `.xlsx`, `.json`, `.db`, `.sqlite`, `.sqlite3`. The selected source, SHA-256, kind, loader metadata, row/column counts, header evidence and table evidence are recorded in `bootstrap.json` and later in `result.json.input_provenance`.

`prepare_case.py` never drops rows. It writes `data_snapshot.csv` (all loaded rows, including invalid/duplicate rows) for inspection. Rules and counts are applied later by the plan executor.

### Header policy

- The adapter evaluates numeric-dominant columns and the first row to infer `header` vs `no_header`.
- Headerless `.data`/`.txt` files are supported; the first row is never silently consumed.
- If inference is ambiguous, the template uses `header_policy: "ambiguous"`. The Agent must inspect the actual data (e.g., `data_snapshot.csv`) and set `data.header_policy` to `header` or `no_header`.
- If the plan/header remains ambiguous, inferential questions are blocked with an explicit failure; the loader does not silently choose.
- For SQLite the header policy is the table's named columns. Excel/JSON headers are handled structurally.

### SQLite table selection

- Read-only (`mode=ro`), never modifies the database.
- Declared explicit table names take priority; then task/column semantics, numeric columns and row counts; notes/readme/metadata/provenance-like tables are skipped.
- Selection candidates, scores and status are stored in `bootstrap.data.sqlite_table_selection` and in `input_provenance`.
- If selection is ambiguous, the template sets `data.table` to `null`; the Agent must set it. If unresolved, inference is blocked.
- SQLite column names are preserved; numeric coercion happens per analysis and never deletes rows.

### Dictionaries, units, missing codes

- Dictionaries can be structured case fields or files whose names match dictionary/codebook/variables/fields/column-description patterns.
- Column names, units and column metadata are extracted. Units are reported in descriptive tables and attached to output; they are never inferred from dataset names or value magnitudes.
- Missing codes are collected from explicit case keys (`missing_codes`, `missing_values`, `na_values`, `missing_code`, ...), column metadata, and explicit statements in a dictionary file (e.g., “Missing value code: -99”, “缺失值编码：-99”).
- Common NA tokens (blank, NA, N/A, NaN, null, none, nil, missing, ?, ., -, --, not available, not measured, Chinese 空/缺失/无) are also treated as missing. Missing codes are only taken from explicit declarations; arbitrary numbers are not guessed.
- No imputation. Each question uses complete cases on its required variables, with `n_rows_excluded_missing` recorded.
- Duplicate rows: exact duplicates are preserved and reported by default. `exclude_exact_rows` may be set at the top level or per question only when task/design justifies it; the removal count is recorded. Duplicate rows are not silently removed to inflate n.
- Outliers: IQR 1.5× and MAD robust z > 3.5 are flagged with counts, sample values and fences in `data_quality.outlier_scan`. Rows are retained; the report explains that flags are not deletions.

### Public-dataset provenance

Known public schemas (Iris 150×5, Wine 178×14, Concrete 1030×9) may be recognized for **column naming/provenance** when raw headerless files lack dictionary names, including the explicit UCI Iris `bezdek` variant. This is schema/provenance metadata only: no observations, answers, statistics or scores are embedded, and the adapter still reads the actual file. The dataset family and evidence are recorded; this does not replace real input checks.

## 2. output_contract discovery

The contract source is selected from:

1. An explicit case field: `output_contract`, `outputContract`, or top-level `contract`; also path/file references (`output_contract_file`, `output_contract_path`, `contract_file`, `contract_path`);
2. Explicit named contract files in `/input` or nested folders: `output_contract.json/.md/.txt`, `output-contract.json/.md/.txt`, `output-contract` and `output_contract` without extension, plus `contract.json/.md/.txt`.
3. The parser does not guess contract fields from arbitrary prose in `task.md`. A contract must be explicit; a missing contract is reported honestly.

The raw source is recorded; the normalized contract is stored under `bootstrap.contract` with `required_fields`, `optional_fields`, `fields` specs, nested specs and `raw_type`.

### Supported contract forms

- JSON Schema object: `properties` and `required`; properties without `required` are optional;
- `required_fields` / `required` and `optional_fields` / `optional`, with optional `properties`;
- `fields` as a list (strings and/or objects, optional `required: false`) or a mapping (all fields required unless explicit `required`/`optional` is given);
- Plain field mapping;
- A JSON string containing any of the above;
- Comma/newline field list;
- Markdown/plain tables with header columns such as `field/字段`, `type/类型`, `required/必填`, `description/说明`. Required and type cells are parsed; a fenced JSON block is preferred when present;
- No-extension explicit files are parsed by content;
- Nested JSON Schema objects and array `items` retain their `properties`, `required` and item specs.

Unsupported JSON-schema features (e.g. `oneOf`, `$ref`, `anyOf`) are not interpreted; affected required fields may remain unresolved and be reported.

### Contract fill rules

- Required fields are written at the root with their original names. Optional fields are filled when resolvable.
- System/root fields (e.g. `case_id`, `status`, `n_rows`, `variables`, `key_findings`, `outputs`, `n_columns`, `evidence`, `data_dictionary`, `code_paths`, `logs`, `environment`) are protected: a contract collision does not silently overwrite system truth and is recorded.
- Computed fields are resolved from the primary result and canonical evidence: p (raw/adjusted), statistic, df, test/method, effect value/name, CI low/high, n/sample size, mean difference, alpha, conclusion/interpretation, primary result, results list, evidence, etc.
- English and Chinese field aliases are supported (e.g. `P值`→p, `置信区间`→CI, `效应量`→numeric effect or, if the contract type is string, effect name). Selection is type-aware using the contract spec. Unknown or ambiguous names fall back to Agent values only when non-computed.
- Nested objects/arrays are adapted recursively: existing object fields are preserved, required nested property names are filled by exact/normalized keys or semantic aliases, arrays of objects are adapted per item, and nested required/type failures are recorded. Nested required paths look like `primary_result.p_value` or `results[0].effect_name`.
- Required fields that cannot be mapped become `null` with a `missing_reason` / nested missing path. The contract is marked partial; the scripts never invent scientific values.
- Agent values: `contract_values` (in the plan or `/app/work/contract_values.json`) are accepted only for declared, non-computed fields. Computed/system fields are rejected and recorded in `agent_values_rejected`. Narrative or artifact-only required fields should be provided this way when the semantic mapper cannot fill them.
- Lifecycle aliases (e.g. Chinese 状态, 验证, 合同报告, 状态详情) are synchronized after verification, so a staged status does not stay stale.

The `contract_report` in `result.json` records contract source, raw type, required/optional lists, present/missing fields, field provenance, type issues, root-key protections, Agent used/rejected values, nested missing/type issues, contract status and status details.

`contract_status`:

- `complete`: no required top-level or nested missing/type issue;
- `partial`: one or more required fields/values unresolved or type-invalid, including nested;
- `unverified`: no explicit contract was provided (the analysis can still be complete, but contract satisfaction is not claimed).

## 3. Status model

`analysis_status`: `complete` (all planned questions ok), `partial` (some blocked or no questions/no plan), `failed` (no usable data).

`verification_status`: `passed`, `failed`, `unverified`. The verifier marks a case unverified rather than passed if there are blocked questions, unsupported methods, missing contract facts, an unresolved ambiguous input, or absent independent evidence.

Root `status`: a contract-aware overall status. Pending verification makes it partial; after complete analysis/contract and passed verification it becomes `ok` (or a contract-enum synonym). A failed verification leaves it partial/failed.

## 4. Strict output and no fabrication

`result.json` is written with `allow_nan=False`; the verifier parses with a JSON constant hook that rejects `NaN`/`Infinity`. Files listed in `outputs` must exist. The report's conclusions are compared with the result. Numeric fields are generated by the engine; Agent narrative values are limited to declared non-computed fields. Missing, blocked, unsupported and unverified states are explicit.
