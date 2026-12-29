import unittest

from bidnow_cli.parse import js_var, pagination


class JsVarTest(unittest.TestCase):
    def test_object(self):
        html = 'x <script>var ap = {"id": 1, "name": "A"};</script>'
        self.assertEqual(js_var(html, "ap"), {"id": 1, "name": "A"})

    def test_array(self):
        html = "var aps = {\"data\": [{\"id\": 1}, {\"id\": 2}]};"
        self.assertEqual(js_var(html, "aps")["data"][1]["id"], 2)

    def test_braces_and_quotes_inside_strings(self):
        html = 'var ap = {"title": "Unit {A} \\"quoted\\" } ]", "n": 2};'
        self.assertEqual(js_var(html, "ap")["title"], 'Unit {A} "quoted" } ]')

    def test_escaped_backslash_before_quote(self):
        html = 'var ap = {"path": "a\\\\", "n": 1};'
        self.assertEqual(js_var(html, "ap"), {"path": "a\\", "n": 1})

    def test_unicode_escape(self):
        html = 'var ap = {"name": "Melaka \\u0026 Co"};'
        self.assertEqual(js_var(html, "ap")["name"], "Melaka & Co")

    def test_missing_variable(self):
        self.assertIsNone(js_var("<html></html>", "ap"))

    def test_nested_objects(self):
        html = 'var ap = {"a": {"b": {"c": [1, {"d": 2}]}}};'
        self.assertEqual(js_var(html, "ap")["a"]["b"]["c"][1]["d"], 2)


class PaginationTest(unittest.TestCase):
    def test_normalises_laravel_payload(self):
        blob = {
            "current_page": 2,
            "last_page": 9,
            "per_page": 12,
            "total": 100,
            "data": [{"id": 5}],
        }
        result = pagination(blob)
        self.assertEqual(result["current_page"], 2)
        self.assertEqual(result["items"], [{"id": 5}])

    def test_tolerates_empty(self):
        self.assertEqual(pagination(None), {})
        self.assertEqual(pagination({"data": None})["items"], [])


if __name__ == "__main__":
    unittest.main()
