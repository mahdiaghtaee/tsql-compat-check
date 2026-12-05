"""Black-box tests against the compiled .NET executable, no database needed."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src/TsqlCompatCheck/bin/Release/net10.0/TsqlCompatCheck.dll"


class CliTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory(prefix="tsql check ")
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)

    def run_cli(self, *args):
        return subprocess.run(
            ["dotnet", str(APP), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )

    def scan(self, sql, *, server=2022, compat=110, code=1, name="sample.sql"):
        file = self.root / name
        file.write_text(sql, encoding="utf-8")
        r = self.run_cli("--server", server, "--compat", compat, "--format", "json", file)
        self.assertEqual(code, r.returncode, r.stdout + r.stderr)
        self.assertEqual("", r.stderr)
        return json.loads(r.stdout)

    def test_demo_detects_three_features_and_filenames(self):
        r = self.run_cli("--server", 2022, "--compat", 110, "--format", "json", ROOT / "examples")
        self.assertEqual(1, r.returncode)
        report = json.loads(r.stdout)
        self.assertEqual(1, report["schemaVersion"])
        self.assertEqual({"server": 2022, "compatibility": 110}, report["target"])
        self.assertEqual([("TSC102", 2, 19), ("TSC101", 3, 26), ("TSC103", 4, 19)],
                         [(x["rule"], x["line"], x["column"]) for x in report["findings"]])
        self.assertEqual({"migration.sql"}, {x["file"] for x in report["findings"]})

    def test_demo_runs_clean_at_level_160(self):
        r = self.run_cli("--server", 2022, "--compat", 160, ROOT / "examples")
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertIn("0 finding(s)", r.stdout)

    def test_json_and_split_start_at_130(self):
        stmt = "SELECT * FROM OPENJSON(N'[]'); SELECT * FROM STRING_SPLIT('a,b', ',');"
        self.assertEqual(["TSC101", "TSC102"], [x["rule"] for x in self.scan(stmt, compat=120)["findings"]])
        self.assertEqual([], self.scan(stmt, server=2016, compat=130, code=0)["findings"])

    def test_series_reports_engine_or_level(self):
        stmt = "SELECT * FROM GENERATE_SERIES(1, 3);"
        self.assertEqual(["TSC203"], [x["rule"] for x in self.scan(stmt, server=2019, compat=150)["findings"]])
        self.assertEqual(["TSC103"], [x["rule"] for x in self.scan(stmt, compat=150)["findings"]])

    def test_split_ordinal_is_an_engine_constraint(self):
        stmt = "SELECT * FROM STRING_SPLIT('x,y', ',', 1);"
        self.assertEqual(["TSC202"], [x["rule"] for x in self.scan(stmt, server=2019, compat=150)["findings"]])
        self.assertEqual([], self.scan(stmt, compat=130, code=0)["findings"])

    def test_plain_string_agg_does_not_require_compat_110(self):
        stmt = "SELECT STRING_AGG(c, ',') FROM t;"
        self.assertEqual([], self.scan(stmt, server=2017, compat=100, code=0)["findings"])
        self.assertEqual(["TSC201"], [x["rule"] for x in self.scan(stmt, server=2016, compat=130)["findings"]])

    def test_ordered_string_agg_does_require_compat_110(self):
        stmt = "SELECT STRING_AGG(c, ',') WITHIN GROUP (ORDER BY c) FROM t;"
        self.assertEqual(["TSC104"], [x["rule"] for x in self.scan(stmt, server=2017, compat=100)["findings"]])
        self.assertEqual([], self.scan(stmt, server=2017, compat=110, code=0)["findings"])

    def test_datetrunc_uses_engine_not_compat_level(self):
        stmt = "SELECT DATETRUNC(day, '20220101');"
        self.assertEqual(["TSC204"], [x["rule"] for x in self.scan(stmt, server=2019, compat=150)["findings"]])
        self.assertEqual([], self.scan(stmt, compat=100, code=0)["findings"])

    def test_comments_dynamic_sql_object_names_and_user_defined_functions(self):
        stmt = ("""/* SELECT * FROM OPENJSON('[]'); /* nested */ */
        -- SELECT * FROM STRING_SPLIT('a,b', ',');
        SELECT N'SELECT * FROM OPENJSON(N''[]'')';
        EXEC(N'SELECT * FROM GENERATE_SERIES(1, 2)');
        SELECT [OPENJSON] FROM dbo.GENERATE_SERIES;
        SELECT * FROM dbo.STRING_SPLIT('a,b', ',');
        SELECT dbo.DATETRUNC(1);""")
        self.assertEqual([], self.scan(stmt, server=2016, compat=100, code=0)["findings"])

    def test_nested_procedure_and_apply_across_go(self):
        stmt = """SET QUOTED_IDENTIFIER ON;
GO
CREATE PROCEDURE dbo.Demo AS
SELECT t.Id FROM dbo.T AS t CROSS APPLY openjson(t.Doc) AS j
OUTER APPLY string_split(j.value, N',') AS s;
GO
SELECT 1;"""
        self.assertEqual(["TSC101", "TSC102"], [x["rule"] for x in self.scan(stmt)["findings"]])

    def test_invalid_syntax_is_distinct_from_rules_and_omits_source(self):
        report = self.scan("SELECT 'private_sql_literal", code=2)
        self.assertEqual([], report["findings"])
        self.assertEqual("TSC002", report["errors"][0]["rule"])
        self.assertNotIn("private_sql_literal", json.dumps(report))

    def test_invalid_file_does_not_hide_findings_from_other_files(self):
        (self.root / "a.sql").write_text("SELECT 'unterminated", encoding="utf-8")
        (self.root / "b.sql").write_text("SELECT * FROM OPENJSON(N'[]');", encoding="utf-8")
        r = self.run_cli("--server", 2022, "--compat", 110, "--format", "json", self.root)
        self.assertEqual(2, r.returncode)
        report = json.loads(r.stdout)
        self.assertEqual("a.sql", report["errors"][0]["file"])
        self.assertEqual("b.sql", report["findings"][0]["file"])

    def test_unicode_bom_and_relative_paths(self):
        sub = self.root / "sub"
        sub.mkdir()
        (sub / "نمونه.SQL").write_text("SELECT * FROM OPENJSON(N'[]');", encoding="utf-16")
        r = self.run_cli("--server", 2022, "--compat", 110, "--format", "json", self.root)
        self.assertEqual(1, r.returncode)
        self.assertEqual("sub/نمونه.SQL", json.loads(r.stdout)["findings"][0]["file"])

    def test_invalid_utf8_is_read_error(self):
        (self.root / "in.sql").write_bytes(b"SELECT '\xff';")
        r = self.run_cli("--server", 2022, "--compat", 110, "--format", "json", self.root)
        self.assertEqual(2, r.returncode)
        self.assertEqual("TSC001", json.loads(r.stdout)["errors"][0]["rule"])

    @unittest.skipIf(os.name == "nt", "Symbolic link creation may require privileges on Windows")
    def test_directory_does_not_follow_symbolic_links(self):
        other = self.root / "outside"
        other.mkdir()
        scan_dir = self.root / "inside"
        scan_dir.mkdir()
        (other / "should_not_read.sql").write_text("SELECT * FROM OPENJSON(N'[]');", encoding="utf-8")
        (scan_dir / "symlink").symlink_to(other, target_is_directory=True)
        (scan_dir / "safe.sql").write_text("SELECT 1;", encoding="utf-8")
        r = self.run_cli("--server", 2022, "--compat", 110, "--format", "json", scan_dir)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertEqual(1, json.loads(r.stdout)["files"])

    def test_empty_directory_is_not_a_false_green(self):
        r = self.run_cli("--server", 2022, "--compat", 110, self.root)
        self.assertEqual(2, r.returncode)
        self.assertIn("No .sql", r.stderr)

    def test_impossible_server_level_is_invalid(self):
        r = self.run_cli("--server", 2019, "--compat", 160, self.root)
        self.assertEqual(2, r.returncode)
        self.assertIn("supported server/compatibility pair", r.stderr)

    def test_help(self):
        r = self.run_cli("--help")
        self.assertEqual(0, r.returncode)
        self.assertIn("Usage:", r.stdout)


if __name__ == "__main__":
    unittest.main()
