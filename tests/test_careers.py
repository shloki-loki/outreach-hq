import unittest
from unittest import mock

from outreach import careers, live


class CareersTests(unittest.TestCase):
    def test_same_role(self):
        self.assertTrue(careers.same_role("Strategy & Operations Associate", "Strategy and Operations Associate - Bengaluru"))
        self.assertTrue(careers.same_role("Founder's Office - BizOps", "Founder's Office (BizOps)"))
        self.assertFalse(careers.same_role("Product Manager", "Senior Software Engineer"))
        self.assertFalse(careers.same_role("Program Manager", "Program Manager, Data Platform Engineering Infrastructure"))

    def test_found_on_board_counts_as_live_but_missing_never_bins(self):
        lead = {"id": "L0001", "company": "Airbound", "title": "Strategy & Operations Associate", "stage": "qualified",
                "source": "instahyre", "source_url": "https://instahyre.example/job", "type": "job"}
        board = {"jobs": [{"title": "Strategy & Operations Associate"}]}
        with mock.patch.object(careers, "http_json", lambda url, **k: board if "ashby" in url else (_ for _ in ()).throw(careers.HttpError(404, url))):
            self.assertIn("Ashby board 'airbound'", careers.confirm(lead))
        with mock.patch.object(careers, "http_json", lambda url, **k: {"jobs": [{"title": "Designer"}]}), \
                mock.patch.object(careers, "http_get", lambda url, **k: b"<h3>Designer</h3>"):
            self.assertEqual(careers.confirm(lead), "")


if __name__ == "__main__":
    unittest.main()
