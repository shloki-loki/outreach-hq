import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outreach import ats, resume, send

JD = """Program Manager, Supply Chain. Own S&OP, demand forecasting and inventory planning. Work with
cross-functional stakeholders, build dashboards in Power BI and SQL, drive process improvement.
Strong communication. SAP is a plus. Working capital and forecasting accuracy are your KPIs."""


class CheckTests(unittest.TestCase):
    ORIGINAL = ("Owned S&OP production planning, managing **₹200 Cr** inventory across India and partnering with "
                "cross-functional teams to build 3-month rolling production plans and reducing **working capital by "
                "40%** over a span of 2.5 months.")

    def test_a_faithful_reword_passes(self):
        rewrite = ("Owned **S&OP** production planning and demand forecasting for **₹200 Cr** inventory across India, "
                   "partnering with cross-functional stakeholders on 3-month rolling plans; cut **working capital by "
                   "40%** in 2.5 months.")
        self.assertEqual(resume.check_bullet(self.ORIGINAL, rewrite, set()), "")

    def test_a_new_number_is_refused(self):
        self.assertIn("adds numbers", resume.check_bullet(self.ORIGINAL, self.ORIGINAL.replace("40%", "45%"), set()))

    def test_a_new_tool_is_refused(self):
        rewrite = self.ORIGINAL.replace("Owned S&OP", "Owned S&OP in Power BI")
        self.assertTrue(resume.check_bullet(self.ORIGINAL, rewrite, set()))

    def test_a_claim_he_never_made_is_refused(self):
        rewrite = self.ORIGINAL.replace("Owned S&OP", "As a consultant, owned S&OP")
        self.assertIn("never did", resume.check_bullet(self.ORIGINAL, rewrite, set()))

    def test_a_much_longer_bullet_is_refused(self):
        self.assertIn("longer", resume.check_bullet(self.ORIGINAL, self.ORIGINAL + " " + self.ORIGINAL[:80], set()))

    def test_plan_keeps_skills_to_the_bank_and_ids_to_the_resume(self):
        plan = {"skills": {"Business Tools": ["SQL", "Power BI", "Tableau"]},
                "bullets": {"ola-99": "made up", "achievements-1": "JEE AIR 1"},
                "headline": "Program Management | Blockchain"}
        clean, notes = resume.check_plan(plan)
        self.assertEqual(clean["skills"], {"Business Tools": ["SQL", "Tableau"]})
        self.assertEqual(clean["bullets"], {})
        self.assertEqual(clean["headline"], "")
        self.assertTrue(any("Power BI" in n for n in notes))
        self.assertTrue(any("headline left out" in n for n in notes))

    def test_no_resume_gets_a_headline(self):
        # Shlok, 2026-11-30: "drop the headline everywhere"
        clean, notes = resume.check_plan({"headline": "Program Management | S&OP"})
        self.assertEqual(clean["headline"], "")
        self.assertNotIn("Headline", resume.PROMPT.read_text(encoding="utf-8").split("Return JSON")[1])

    def test_confirmed_framings_reach_the_prompt(self):
        # Shlok, 2026-11-30: MSL = product strategy, S&OP = forecasting, IPL model = forecasting, for every job
        framings = resume.framings()
        self.assertIn("product strategy", framings["ola-1"])
        self.assertIn("forecasting", framings["superr-1"])
        text = resume.prompt("We need product strategy and forecasting.", "Product Manager", "Acme")
        self.assertIn("ola-1: product strategy", text)
        bullet = next(b for blk in resume.parse()["blocks"] for b in blk["bullets"] if b["id"] == "ola-3")
        rewrite = bullet["text"].replace("Owned S&OP production planning", "Owned S&OP demand forecasting and production planning")
        self.assertEqual(resume.check_bullet(bullet["text"], rewrite, set()), "")

    def test_confirmed_skills_go_on_one_at_a_time_and_only_when_the_jd_names_them(self):
        plan = {"skills": {"Business Tools": ["SQL", "Power BI", "JIRA", "Figma"]}}
        clean, notes = resume.check_plan(plan, jd="You will build Power BI and JIRA dashboards.")
        self.assertEqual(clean["skills"], {"Business Tools": ["SQL", "Power BI"]})
        self.assertTrue(any("JIRA" in n and "already used Power BI" in n for n in notes))
        self.assertTrue(any("Figma" in n for n in notes))
        clean, _ = resume.check_plan(plan, jd="Strong SQL.")
        self.assertEqual(clean["skills"], {"Business Tools": ["SQL"]})

    def test_a_confirmed_tool_never_goes_inside_a_bullet(self):
        parsed = resume.parse()
        ola = next(b for b in parsed["blocks"] if b["slug"] == "ola")["bullets"][0]
        plan = {"bullets": {ola["id"]: ola["text"].replace("program", "program in Power BI", 1)}}
        clean, notes = resume.check_plan(plan, jd="Power BI")
        self.assertEqual(clean["bullets"], {})


class ChangeListTests(unittest.TestCase):
    def test_change_list_names_each_change_in_plain_words(self):
        parsed = resume.parse()
        ola = next(b for b in parsed["blocks"] if b["slug"] == "ola")["bullets"]
        plan = {"headline": "Program Management | S&OP",
                "bullets": {ola[2]["id"]: ola[2]["text"] + " demand"},
                "order": {"ola": [ola[2]["id"]] + [b["id"] for b in ola if b["id"] != ola[2]["id"]]},
                "skills": {"Business Tools": ["SQL", "Power BI"]}}
        out = resume.describe_changes(parsed, plan, {"matched": []}, {"matched": ["sql"]})
        self.assertIn("Headline added", out[0])
        self.assertTrue(any(c.startswith("Ola: reworded") and "demand" in c for c in out))
        self.assertTrue(any("moved to the top" in c for c in out))
        self.assertTrue(any("added Power BI" in c for c in out))
        self.assertTrue(any(c.startswith("New skill you confirmed: Power BI") for c in out))
        self.assertTrue(any("left out SAP ERP (MM, PP), SAP Ariba" in c for c in out))  # one item, not two
        self.assertEqual(resume.describe_changes(parsed, {}, {}, {}), ["No changes: your base resume already fits this job best."])


class RenderTests(unittest.TestCase):
    def test_plain_and_latex_round_trip(self):
        plain = "Built a **₹200 Cr** buffer, 70% serviceability & S&OP — 10× growth"
        latex = resume.to_latex(plain)
        self.assertIn(r"\textbf{INR~200 Cr}", latex)
        self.assertIn(r"\%", latex)
        self.assertIn(r"$\times$", latex)

    def test_glyph_fix_leaves_commands_and_links_alone(self):
        line = r"\href{https://example.com/offers}{Office} \hfill staff"
        fixed = resume.fix_glyphs(line)
        self.assertIn("https://example.com/offers", fixed)
        self.assertIn(r"\hfill", fixed)
        self.assertIn(r"Of\kern0pt fice", fixed)

    def test_render_reorders_without_losing_anything(self):
        parsed = resume.parse()
        ola = next(b for b in parsed["blocks"] if b["slug"] == "ola")
        order = [b["id"] for b in reversed(ola["bullets"])]
        tex = resume.render({"order": {"ola": order}, "projects": ["superr", "mirrorbot", "cate", "outreach"],
                             "bullets": {"ola-1": "Designed the MSL program with a **₹200 Cr** buffer, **70%** serviceability."}})
        self.assertEqual(tex.count(r"\item"), resume.base_tex().count(r"\item"))
        self.assertLess(tex.index("SupeRR"), tex.index(r"\project{Outreach HQ}"))
        self.assertLess(tex.index("Bharat Cell"), tex.index("Designed the MSL program"))
        self.assertNotIn(r"\rupee", tex.split(r"\begin{document}")[1])
        self.assertNotIn(r"\fontfamily{cmr}", tex)

    @unittest.skipUnless(shutil.which("tectonic"), "tectonic not installed")
    def test_build_is_one_page_and_scores_higher(self):
        plan = {"headline": "Program Management | S&OP | Supply Chain | Inventory Planning",
                "skills": {"Strategy and Operations": ["S&OP", "Demand Planning", "Program Management",
                                                       "Process Improvement", "Working capital"]}}
        result = resume.build(plan, JD, "Program Manager, Supply Chain")
        self.assertEqual(result["pages"], 1)
        self.assertGreater(result["score"], result["base_score"])
        self.assertTrue(result["pdf"].startswith(b"%PDF"))


class AtsTests(unittest.TestCase):
    def test_score_rewards_the_jd_terms_and_title(self):
        good = ats.score("Program Manager. S&OP, demand forecasting, inventory planning, SQL, dashboards, "
                         "stakeholder management, working capital, communication. Experience Education Skills "
                         "a@b.com +91 9343806463", JD, "Program Manager, Supply Chain", 1)
        poor = ats.score("Chef. Cooking, plating. Experience Education Skills a@b.com +91 9343806463", JD,
                         "Program Manager, Supply Chain", 1)
        self.assertGreater(good["score"], poor["score"] + 30)
        self.assertIn("power bi", good["missing"])

    def test_broken_glyphs_cost_format_points(self):
        checks = ats.format_checks("Founder's Oﬀice |200 Cr experience education skills", 1)
        self.assertFalse(checks["no broken glyphs"])


class AttachTests(unittest.TestCase):
    def test_first_job_email_carries_that_jobs_resume_and_follow_ups_carry_none(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(resume.store, "DATA_DIR", Path(tmp)):
            pdf = resume.pdf_path("L-1")
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.5")
            self.assertEqual(send.resume_for({"kind": "cold", "lead_id": "L-1"}), pdf)
            self.assertIsNone(send.resume_for({"kind": "followup", "lead_id": "L-1"}))
            # no tailored PDF for this job: the base resume goes instead (Shlok, 2026-11-30)
            self.assertEqual(send.resume_for({"kind": "cold", "lead_id": "L-2"}), send.RESUME)


if __name__ == "__main__":
    unittest.main()
