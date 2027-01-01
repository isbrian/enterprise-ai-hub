"""NL2SQL 驗證器把關規則單元測試。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.genai import nl2sql


class TestNl2SqlGuard(unittest.TestCase):
    def test_rejects_quoted_identifiers(self):
        cases = [
            'SELECT * FROM demand_daily d JOIN "pg_authid" a ON true LIMIT 5',
            "SELECT * FROM demand_daily d JOIN `pg_authid` a ON true LIMIT 5",
            "SELECT * FROM demand_daily d JOIN [pg_authid] a ON true LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("禁止引號識別字", result["reasons"])

    def test_rejects_comma_join(self):
        cases = [
            "SELECT * FROM sku, pg_shadow LIMIT 5",
            "SELECT * FROM (SELECT sku FROM sku LIMIT 5) s, pg_shadow LIMIT 5",
            "SELECT * FROM sku JOIN branch b ON true, pg_shadow LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("禁止逗號 join，請改用 JOIN … ON", result["reasons"])

    def test_rejects_non_whitelist_functions(self):
        cases = [
            ("SELECT pg_read_file('/etc/passwd') FROM sku LIMIT 5", "pg_read_file"),
            ("SELECT lo_import('/etc/passwd') FROM sku LIMIT 5", "lo_import"),
            ("SELECT current_setting('data_directory') FROM sku LIMIT 5", "current_setting"),
            ("SELECT pg_catalog.pg_read_file('x') FROM sku LIMIT 5", "pg_read_file"),
            ("SELECT pg_read_file\t('/etc/passwd') FROM sku LIMIT 5", "pg_read_file"),
            ("SELECT pg_read_file\n('/etc/passwd') FROM sku LIMIT 5", "pg_read_file"),
        ]
        for sql, fn_name in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn(f"函式不在白名單：{fn_name}", result["reasons"])

    def test_rejects_missing_limit(self):
        cases = [
            "SELECT * FROM demand_daily",
            "SELECT * FROM (SELECT sku FROM sku LIMIT 5) s",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("必須指定 LIMIT（防全表掃描）", result["reasons"])

    def test_rejects_non_integer_and_over_max_limit(self):
        non_int_cases = [
            "SELECT * FROM demand_daily LIMIT 1_000_000",
            "SELECT * FROM demand_daily LIMIT 1e9",
            "SELECT * FROM demand_daily LIMIT 0x7fffffff",
            "SELECT * FROM demand_daily LIMIT ALL",
        ]
        for sql in non_int_cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("LIMIT 必須是整數常數", result["reasons"])

        over_max = nl2sql.validate_sql(f"SELECT * FROM demand_daily LIMIT {nl2sql.MAX_LIMIT + 1}")
        self.assertFalse(over_max["valid"])
        self.assertIn(f"LIMIT 不可超過 {nl2sql.MAX_LIMIT}", over_max["reasons"])

    def test_rejects_non_whitelist_tables_and_schema(self):
        subquery_cases = [
            "SELECT * FROM demand_daily WHERE sku IN (SELECT usename FROM pg_user) LIMIT 5",
            "SELECT (SELECT usename FROM pg_user LIMIT 1) FROM sku LIMIT 5",
        ]
        for sql in subquery_cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("資料表不在白名單：pg_user", result["reasons"])

        schema_res = nl2sql.validate_sql("SELECT * FROM public.sku LIMIT 5")
        self.assertFalse(schema_res["valid"])
        self.assertIn("禁止 schema 限定名稱：public", schema_res["reasons"])

    def test_rejects_backslash_and_dollar(self):
        cases = [
            "SELECT E'" + chr(92) + "'', pg_read_file('/etc/passwd') FROM sku LIMIT 5",
            "SELECT $$x$$ FROM sku LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("禁止反斜線與 $（跳脫字串、dollar-quoted 字串）", result["reasons"])

    def test_rejects_non_ascii_outside_string(self):
        cases = [
            "SELECT * FROM demand_daily WHERE sku = 台北 LIMIT 5",
            "SELECT * FROM demand_daily " + chr(7) + "LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("字串以外只允許 ASCII 字元", result["reasons"])

    def test_rejects_unclosed_string(self):
        result = nl2sql.validate_sql("SELECT * FROM demand_daily WHERE sku = 'abc LIMIT 5")
        self.assertFalse(result["valid"])
        self.assertIn("字串未閉合", result["reasons"])

    def test_rejects_parenthesized_join(self):
        cases = [
            "SELECT * FROM (pg_shadow CROSS JOIN sku) LIMIT 5",
            "SELECT * FROM (pg_shadow JOIN sku ON true) LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("FROM／JOIN 後的括號只允許子查詢（SELECT …）", result["reasons"])

    def test_rejects_table_command(self):
        cases = [
            "SELECT * FROM sku WHERE EXISTS (TABLE pg_shadow) LIMIT 5",
            "SELECT * FROM sku WHERE sku IN (TABLE pg_user) LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("禁止 TABLE 指令", result["reasons"])

    def test_rejects_unbalanced_parentheses(self):
        cases = [
            "SELECT * FROM sku) , pg_shadow LIMIT 5",
            "SELECT * FROM sku WHERE (sku = 'A' LIMIT 5",
        ]
        for sql in cases:
            with self.subTest(sql=sql):
                result = nl2sql.validate_sql(sql)
                self.assertFalse(result["valid"])
                self.assertIn("括號不成對", result["reasons"])

    def test_allows_valid_queries(self):
        cases = [
            ("A1", "SELECT d.sku, s.name FROM demand_daily d JOIN sku s ON d.sku = s.sku LIMIT 20"),
            ("A2", "SELECT sku, ROUND(AVG(qty), 2) AS avg_qty FROM demand_daily GROUP BY sku ORDER BY avg_qty DESC LIMIT 10"),
            ("A3", "SELECT sku, COALESCE(SUM(qty), 0) AS total FROM demand_daily GROUP BY sku LIMIT 10"),
            ("A4", "SELECT * FROM demand_daily WHERE sku IN (SELECT sku FROM sku WHERE category = 'A') LIMIT 50"),
            ("A5", "SELECT branch, CASE WHEN (qty > 5) THEN 'high' ELSE 'low' END AS level FROM demand_daily LIMIT 10"),
            ("A6", "SELECT * FROM inventory_daily WHERE branch = '台北一店' LIMIT 10"),
            ("A7", "SELECT d.sku, s.name\n\tFROM demand_daily d\n\tJOIN sku s ON d.sku = s.sku\n\tLIMIT 20"),
        ]
        for label, sql in cases:
            with self.subTest(case=label):
                result = nl2sql.validate_sql(sql)
                self.assertTrue(result["valid"], result["reasons"])

    def test_generate_sql_all_rule_branches(self):
        questions = [
            "上個月哪個據點缺貨最嚴重？",
            "哪個 SKU 需求最高？",
            "哪個據點工單逾時最多？",
        ]
        for question in questions:
            with self.subTest(question=question):
                result = nl2sql.generate_sql(question)
                self.assertTrue(result["valid"], result)


if __name__ == "__main__":
    unittest.main()
