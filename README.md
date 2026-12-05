# T-SQL Compat Check

**Catch SQL Server compatibility surprises before deployment.** An offline .NET CLI that tells you whether selected T-SQL features require a newer SQL Server engine or a higher database compatibility level. No connection string, no database changes, and no query execution.

SQL Server 2022 can host a database at compatibility level 110. A migration that uses `STRING_SPLIT` can still fail there, even though the instance is modern. This tool checks both inputs independently.

## 60-second demo

Prerequisite: [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0). Once the source is downloaded:

```sh
dotnet restore src/TsqlCompatCheck --locked-mode
dotnet run --project src/TsqlCompatCheck --no-restore -- --server 2022 --compat 110 examples
```

```text
migration.sql:2:19: TSC102 STRING_SPLIT: Requires database compatibility level 130+; target is 110.
migration.sql:3:26: TSC101 OPENJSON: Requires database compatibility level 130+; target is 110.
migration.sql:4:19: TSC103 GENERATE_SERIES: Requires database compatibility level 160+; target is 110.
Scanned 1 SQL file(s): 3 finding(s), 0 error(s).
```

Run the same demo with `--compat 160` and the findings disappear. **This is not a recommendation to change production compatibility levels.** Set the flags to the target you actually deploy to.

## Use in CI

```sh
dotnet build src/TsqlCompatCheck -c Release --no-restore
dotnet src/TsqlCompatCheck/bin/Release/net10.0/TsqlCompatCheck.dll \
  --server 2019 --compat 130 --format json ./db/migrations > sql-compat.json
```

One file or a directory of `.sql` files is accepted. Directory scans are recursive, skip links encountered inside the directory, and report paths relative to the scan root; a single-file scan reports the basename. JSON uses `schemaVersion: 1` and separates `findings` from analysis `errors`. Reports show rule, location and reference link, not SQL text or server credentials.

| Exit | Meaning |
| --- | --- |
| 0 | All scanned files parsed; no supported rule matched |
| 1 | At least one compatibility finding |
| 2 | Invalid input or incomplete scan, including parse/read errors or an empty input directory |

Global failures (invalid options, unusable path, or no SQL files) write an error to stderr instead of emitting a JSON report.

## Rules in v0.1

| Rule | Feature | Requirement |
| --- | --- | --- |
| TSC101 | [OPENJSON](https://learn.microsoft.com/sql/t-sql/functions/openjson-transact-sql) | Compatibility 130+ |
| TSC102 | [STRING_SPLIT](https://learn.microsoft.com/sql/t-sql/functions/string-split-transact-sql) | Compatibility 130+ |
| TSC103/203 | [GENERATE_SERIES](https://learn.microsoft.com/sql/t-sql/functions/generate-series-transact-sql) | SQL Server 2022 and compatibility 160 |
| TSC104 | [STRING_AGG WITHIN GROUP](https://learn.microsoft.com/sql/t-sql/functions/string-agg-transact-sql) | Compatibility 110+ on a supported engine |
| TSC201 | [STRING_AGG](https://learn.microsoft.com/sql/t-sql/functions/string-agg-transact-sql) | SQL Server 2017+; unordered form has no additional level restriction |
| TSC202 | [STRING_SPLIT with enable_ordinal](https://learn.microsoft.com/sql/t-sql/functions/string-split-transact-sql) | SQL Server 2022; the base function still has its own level requirement |
| TSC204 | [DATETRUNC](https://learn.microsoft.com/sql/t-sql/functions/datetrunc-transact-sql) | SQL Server 2022 within the supported matrix |

The target matrix covers boxed SQL Server 2016, 2017, 2019 and 2022 and [valid engine/level combinations](https://learn.microsoft.com/sql/t-sql/statements/alter-database-transact-sql-compatibility-level). SQL Server 2025+, Azure SQL, Synapse and Fabric are out of scope. In particular, settings that can relax some compatibility requirements in newer products are not modeled.

### What this does not do

- It parses using [Microsoft ScriptDom](https://github.com/microsoft/SqlScriptDOM) and inspects syntax-tree nodes, rather than matching feature names in text. Comments, ordinary string literals and schema-qualified lookalikes are not treated as built-in invocations.
- It is not an engine emulator, general linter, schema validator or replacement for a staging deployment. It does not resolve object names, run SQL, inspect database settings or infer target context from `USE` statements. Split scripts by target context and run the tool on each set.
- It does not expand SQLCMD directives, traverse included files, or analyze SQL assembled at runtime. Scan plain T-SQL; bespoke script preprocessors must run separately.
- A zero-finding result covers **only** the rules above. Treat SQL scripts and their filenames as potentially sensitive when handling CI artifacts.

## Build, test and package

```sh
dotnet restore src/TsqlCompatCheck --locked-mode
dotnet build src/TsqlCompatCheck -c Release --no-restore
python3 tests/cli_tests.py -v
dotnet pack src/TsqlCompatCheck -c Release --no-build -o artifacts
dotnet tool install --global --add-source ./artifacts --version 0.1.0 TsqlCompatCheck
tsql-compat-check --server 2022 --compat 110 examples
```

The tests exercise the real executable, including parse failures, compatibility boundaries, false positives, exit codes, UTF-16 inputs, and stable file locations. Python is used only for the test runner; users of the built tool don't need it. The repository includes a GitHub Actions workflow for Linux and Windows.

For a useful new rule, bring a short, synthetic repro, a positive and negative test, and a primary reference establishing whether it is an engine requirement, a compatibility requirement, or both. Don't include customer scripts or credentials.

License: MIT.
