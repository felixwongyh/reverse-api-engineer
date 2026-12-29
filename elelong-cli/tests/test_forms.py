import unittest

from elelong_cli import forms

PAGE = """
<html><head><title>e-Lelong : Carian</title></head>
<body>
<form name="aspnetForm" method="post" action="./Search.aspx?id=1" id="aspnetForm">
  <input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="dDwtMTIzNDU2Nzg5Ozs+" />
  <input type="hidden" name="__VIEWSTATEGENERATOR" id="__VIEWSTATEGENERATOR" value="CA0B0334" />
  <input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="abc/def+ghi=" />
  <input type="text" name="txtKeyword" value="" />
  <select name="ddlNegeri" id="ddlNegeri">
    <option value="">-- Semua --</option>
    <option value="10">SELANGOR</option>
    <option value="07">JOHOR</option>
  </select>
  <table id="gvAuction">
    <tr><th>No.</th><th>No. Kes</th><th>Harga</th></tr>
    <tr><td>1</td><td>BA/0123/2026</td><td>RM 250,000.00</td></tr>
    <tr><td>2</td><td>BA/0124/2026</td><td>RM 310,500.00</td></tr>
  </table>
</form>
</body></html>
"""


class HiddenFieldsTest(unittest.TestCase):
    def test_collects_only_hidden_inputs(self):
        fields = forms.hidden_fields(PAGE)
        self.assertEqual(fields["__VIEWSTATEGENERATOR"], "CA0B0334")
        self.assertEqual(fields["__EVENTVALIDATION"], "abc/def+ghi=")
        self.assertNotIn("txtKeyword", fields)

    def test_form_action(self):
        self.assertEqual(forms.form_action(PAGE), "./Search.aspx?id=1")

    def test_missing_form(self):
        self.assertIsNone(forms.form_action("<html></html>"))

    def test_select_options(self):
        options = forms.select_options(PAGE, "ddlNegeri")
        self.assertEqual(options, [("", "-- Semua --"), ("10", "SELANGOR"), ("07", "JOHOR")])

    def test_unknown_select(self):
        self.assertEqual(forms.select_options(PAGE, "ddlMissing"), [])

    def test_grid_rows(self):
        rows = forms.grid_rows(PAGE, "gvAuction")
        self.assertEqual(rows[0], ["No.", "No. Kes", "Harga"])
        self.assertEqual(rows[1], ["1", "BA/0123/2026", "RM 250,000.00"])

    def test_postback_payload(self):
        payload = forms.postback(
            {"__VIEWSTATE": "x", "__EVENTVALIDATION": "y"},
            event_target="btnSearch",
            txtKeyword="rumah",
            ddlNegeri="10",
            skip=None,
        )
        self.assertEqual(payload["__EVENTTARGET"], "btnSearch")
        self.assertEqual(payload["txtKeyword"], "rumah")
        self.assertEqual(payload["ddlNegeri"], "10")
        self.assertNotIn("skip", payload)
        self.assertEqual(payload["__VIEWSTATE"], "x")

    def test_postback_defaults_event_fields(self):
        payload = forms.postback({"__VIEWSTATE": "x"})
        self.assertEqual(payload["__EVENTTARGET"], "")
        self.assertEqual(payload["__EVENTARGUMENT"], "")


if __name__ == "__main__":
    unittest.main()
