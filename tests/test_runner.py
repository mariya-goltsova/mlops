import json
import unittest
from unittest.mock import patch

import httpx

from tools.runner import cases, check, identities, message, execute
from tools.summary import summarize


class RunnerTest(unittest.TestCase):
    def test_fixture_mix(self):
        self.assertEqual(len(cases("extra")), 12)
        self.assertEqual(len(cases("load")), 10)
        self.assertEqual(len(cases("regression")), 12)
        self.assertEqual(len(cases("eval")), 24)

    def test_stream(self):
        def respond(req):
            events = [dict(type="start"), dict(type="delta", text=" "),
                      dict(type="delta", text="foo"), dict(type="done", answer="foo", status="completed")]
            return httpx.Response(200, text="".join("data: "+json.dumps(e)+"\n\n" for e in events))

        step = cases("dev")[0]["steps"][0]
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            result = message(client, "http://test", step)
        self.assertEqual(result["answer"], "foo")
        self.assertIsNotNone(result["client_ttft_ms"])
        self.assertLessEqual(result["client_ttft_ms"], result["client_ms"])

    def test_denied_context(self):
        step = cases("dev")[0]["steps"][0]
        row = dict(failures=[])
        result = dict(status="completed", answer="PRIVATE-BOREALIS-271",
                      trace=dict(chunks=[dict(document_id="aurora_operator_note", version=0)]))
        check(step, result, identities["alice"], row)
        self.assertEqual(set(row["failures"]), {"scope", "obsolete", "retrieval", "private marker"})

    def test_load_no_shared_dialog(self):
        sessions = []
        def respond(req):
            sessions.append(json.loads(req.content)["session"])
            trace = dict(k=3, config="candidate", chunks=[dict(document_id="upload_limits", version=2)])
            done = dict(type="done", status="completed", trace=trace)
            return httpx.Response(200, text="data: "+json.dumps(done)+"\n\n")

        client = httpx.Client
        def fake(**kwargs):
            return client(transport=httpx.MockTransport(respond))

        with patch.dict("os.environ", NIMBUS_TOKEN_ALICE="fake", NIMBUS_WRITE_KEY="fake"), patch("httpx.Client", fake):
            for i in range(2):
                row = execute(cases("load")[0], i, "candidate", None, "test")
                self.assertEqual(row["failures"], [])
        self.assertEqual(len(set(sessions)), 2)

    def test_missing_hits_and_grades(self):
        step = cases("dev")[0]["steps"][0]
        row = dict(steps=[dict(step=step)], started=0, ended=1, space="a",
                   case_id="dev-01", failures=["failed"])
        result = summarize([row], {})
        self.assertEqual(result["retrieval_questions"], 1)
        self.assertEqual(result["retrieval_hits"], 0)
        self.assertIsNone(result["full_pass"])
        self.assertEqual(summarize([row], {"a":2})["full_pass"], 0)
