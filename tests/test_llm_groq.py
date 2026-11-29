import io
import unittest
import urllib.error
from unittest import mock

from outreach import llm


class GroqFallbackTests(unittest.TestCase):
    def setUp(self):
        llm._SPENT.clear()
        llm._MODELS = None
        self.addCleanup(llm._SPENT.clear)
        self.addCleanup(setattr, llm, "_MODELS", None)
        env = mock.patch.dict("os.environ", {"GEMINI_API_KEY": "g", "GROQ_API_KEY": "q"})
        env.start()
        self.addCleanup(env.stop)
        pace = mock.patch.object(llm, "load_config", lambda name: {"llm": {"seconds_between_calls": 0}})
        pace.start()
        self.addCleanup(pace.stop)

    def fake(self, url, body, timeout=120):
        if url.endswith("/models?pageSize=200"):
            return {"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]}
        if url == f"{llm.GROQ_API}/models":
            return {"data": [{"id": "openai/gpt-oss-120b", "active": True}]}
        if "generativelanguage" in url:
            raise urllib.error.HTTPError(url, 429, "quota", {}, io.BytesIO(b'{"error": "quota PerDay exceeded"}'))
        self.assertEqual(body["model"], "openai/gpt-oss-120b")
        return {"choices": [{"message": {"content": "<think>hmm</think>{\"ok\": true}"}}]}

    def test_gemini_out_of_quota_falls_through_to_groq(self):
        with mock.patch.object(llm, "_request", self.fake), mock.patch.object(llm, "_meter", lambda *a: None):
            names = llm.chain(["gemini-3.8-flash", "groq:openai/gpt-oss-120b", "groq:not-offered"])
            self.assertEqual(names, ["gemini-3.8-flash", "groq:openai/gpt-oss-120b"])
            reply = llm.generate("x", model=names, json_mode=True)
        self.assertEqual(reply.model, "groq:openai/gpt-oss-120b")
        self.assertEqual(llm.parse_json(reply.text), {"ok": True})

    def test_groq_never_used_for_web_search(self):
        with mock.patch.object(llm, "_request", self.fake):
            with self.assertRaises(llm.LlmUnavailable):
                llm.generate("x", model=["groq:openai/gpt-oss-120b"], search=True)
        self.assertNotIn("groq:openai/gpt-oss-120b", llm._SPENT)  # still usable for calls without search


if __name__ == "__main__":
    unittest.main()
