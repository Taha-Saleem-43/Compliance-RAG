import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
import httpx

from fastapi import HTTPException
from fastapi.testclient import TestClient

from rag import answer, index, common, service
from rag.documents import chunks
from rag.ranking import order, product_revisions


class PipelineTests(unittest.TestCase):
    def test_document_answer_preserves_linked_duties(self):
        clause="Give immediate notice and thereafter the insured shall supply the requested information."
        ctx=[dict(source="Motor.pdf",page=2,text=clause+" Forward all legal papers.")]
        response={"claims":[{"text":"Give notice.","evidence":[1]}]}
        with patch.object(answer,"completion",return_value=(response,{},0)):
            result=answer.generate("What documents are required for a motor claim?",ctx)
        self.assertIn(clause,result["answer"])
        self.assertEqual(result["citations"][0]["page"],2)

    def test_claim_documents_are_isolated_by_policy(self):
        ctx=[dict(source="Domestic-Air-Travel.pdf",page=7,text="Submit expense receipts."),
             dict(source="Policy-Wording-ScheduleEx.-Countries.pdf",page=4,text="Submit original invoices.")]
        def extract(messages):
            request=json.loads(messages[1]["content"])
            self.assertEqual(len(request["excerpts"]),1)
            passage=request["excerpts"][0]
            return {"claims":[{"text":passage["text"],"evidence":[passage["number"]]}]}, {}, 0
        with patch.object(answer,"completion",side_effect=extract):
            result=answer.generate("What evidence supports domestic and international delay claims?",ctx)
        self.assertFalse(result["abstained"])
        self.assertEqual([c["page"] for c in result["citations"]],[7,4])

    def test_definition_outranks_incidental_mention(self):
        hits=[dict(id="a",revision="r",score=.83,text="Visit by an immediate family member."),
              dict(id="b",revision="r",score=.67,text="Immediate family member shall mean spouse or dependent child.")]
        self.assertEqual(order("Who are immediate family members?",hits,["r"],1)[0]["id"],"b")

    def test_personal_value_needs_more_than_schedule_reference(self):
        q="What is my vehicle's agreed value?"
        ctx=[dict(source="Motor.pdf",page=1,text="The agreed value is listed in the schedule.")]
        claim={"claims":[{"text":ctx[0]["text"],"evidence":[1]}]}
        with patch.object(answer,"completion",return_value=(claim,{},0)):
            result=answer.generate(q,ctx)
        self.assertEqual(result["abstention_reason"],"schedule_amount_missing")

    def test_related_membership_list_requires_definition_proof(self):
        context=[dict(source="Policy.pdf",page=4,text="A close relative includes nieces and nephews.")]
        claim={"claims":[{"text":"Immediate family includes nieces and nephews.","evidence":[1]}]}
        with patch.object(answer,"completion",side_effect=[(claim,{},0),({"proofs":[]},{},0)]) as llm:
            result=answer.generate("Who counts as immediate family?",context)
        self.assertEqual(result["abstention_reason"],"verifier_no_support")
        self.assertIn("different label",llm.call_args.args[0][0]["content"])

    def test_paraphrased_duration_still_requires_matching_proof(self):
        clause="The duration of a covered trip must not exceed 7 days."
        ctx=[dict(source="Domestic Travel.pdf",page=1,text=clause)]
        claim={"claims":[{"text":"A domestic journey cannot last longer than 7 days.","evidence":[1]}]}
        for quote,expected in [(clause,None),("must not exceed 30 days","verifier_quote_mismatch")]:
            proof={"proofs":[{"evidence":1,"quote":quote}]}
            with patch.object(answer,"completion",side_effect=[(claim,{},0),(proof,{},0)]):
                result=answer.generate("How long can a domestic journey last?",ctx)
            self.assertEqual(result.get("abstention_reason"),expected)
            self.assertEqual(result["abstained"],expected is not None)

    def test_provider_json_recovery_preserves_claim_and_proof_schemas(self):
        settings={"LLM_BASE_URL":"https://api.groq.com/openai/v1",
                  "LLM_MODEL":"openai/gpt-oss-20b","LLM_API_KEY":"test"}
        for verify, field in [(False,"claims"),(True,"proofs")]:
            response={"choices":[{"message":{"content":json.dumps({field:[]})}}]}
            formats=[]
            def provider(method,url,body,**kwargs):
                formats.append(body["response_format"])
                if len(formats)==1:
                    raise common.InvalidProviderJSON()
                return response
            with patch.dict(answer.os.environ,settings), patch.object(answer,"call",side_effect=provider):
                obj,_,_=answer.completion([],verify=verify)
            self.assertEqual(obj,{field:[]})
            self.assertEqual(formats[0],{"type":"json_object"})
            self.assertTrue(formats[1]["json_schema"]["strict"])
            self.assertEqual(formats[1]["json_schema"]["schema"]["required"],[field])

    def test_unmentioned_property_cannot_be_declared_excluded(self):
        claim={"claims":[{"text":"Survey equipment is not covered.","evidence":[1]}]}
        context=[dict(source="travel.pdf",page=1,text="Checked baggage is insured during flights.")]
        with patch.object(answer,"completion",return_value=(claim,{},0)) as llm:
            self.assertTrue(answer.generate("Does the policy cover survey equipment?",context)["abstained"])
            self.assertEqual(llm.call_count,1)

    def test_explicit_exclusion_can_be_verified(self):
        quote="Cash is excluded from baggage cover."
        context=[dict(source="travel.pdf",page=1,text=quote)]
        claim={"claims":[{"text":quote,"evidence":[1]}]}
        proof={"proofs":[{"quote":quote,"evidence":1}]}
        with patch.object(answer,"completion",side_effect=[(claim,{},0),(proof,{},0)]):
            self.assertFalse(answer.generate("Is cash covered?",context)["abstained"])
    def test_provider_evidence_gap_sets_abstention_flag(self):
        context=[dict(source="policy.pdf",page=1,text="Medical expenses.")]
        gap={"claims":[{"text":"The provided excerpts do not specify the requested amount.","evidence":[1]}]}
        with patch.object(answer,"completion",return_value=(gap,{},0)):
            self.assertTrue(answer.generate("What is my limit?",context)["abstained"])
    def test_policy_comparison_keeps_distinct_evidence(self):
        names={"d":"Domestic-Air-Travel-Policy-Wording.pdf","i":"Policy-Wording-ScheduleEx.-Countries.pdf"}
        question="Compare domestic and international maximum trip duration"
        groups=product_revisions(question,names)
        self.assertCountEqual(groups,["d","i"])
        passages=[dict(id=1,revision="d",score=.88,text="Maximum trip duration is seven days."),
                  dict(id=2,revision="d",score=.87,text="Trip duration starts at home."),
                  dict(id=3,revision="i",score=.69,text="Maximum international trip duration depends on the programme.")]
        ranked=order(question,passages+[passages[0]],groups,2)
        self.assertEqual({p["revision"] for p in ranked},{"d","i"})

    def test_provider_unavailable_has_bounded_retries(self):
        calls = []
        def unavailable(req):
            calls.append(req)
            return httpx.Response(503,json={"error":"temporarily unavailable"})
        with httpx.Client(transport=httpx.MockTransport(unavailable)) as client:
            with patch.object(common,"client",client), patch.object(common.time,"sleep"):
                with self.assertRaises(HTTPException) as caught:
                    common.call("POST","https://provider.invalid/example",{})
        self.assertEqual(caught.exception.status_code,503)
        self.assertEqual(len(calls),2)

    def test_invalid_pdf_is_never_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"broken.pdf"
            path.write_bytes(b"invalid PDF")
            with patch.object(common,"STATE",root),patch.object(index,"DATA",root):
                with self.assertRaises(RuntimeError):
                    index.index(path)
                self.assertEqual(service.catalog(),[])

    def test_token_coverage_and_overlap(self):
        for size in (256,512,1024):
            for fraction in (0,.1,.2):
                source = "flood "*1200
                parts = list(chunks(source,size,fraction,index.TOKENIZER))
                self.assertEqual(len(parts[0][1].split()),size)
                self.assertEqual(sum(len(t.split()) for _,t in parts)-(len(parts)-1)*int(size*fraction),1200)

    def test_invalid_citations_fail_closed(self):
        with patch.object(answer,"completion",return_value=({"claims":[{"text":"wrong","evidence":[0]}]}, {}, 0)):
            with self.assertRaises(HTTPException):
                answer.generate("coverage?",[dict(source="a",page=1,text="evidence")])

    def test_missing_context_abstains_without_provider(self):
        with patch.object(answer,"completion",side_effect=AssertionError):
            self.assertTrue(answer.generate("no match?",[])["abstained"])

    def test_gateway_response(self):
        context=dict(source="motor.pdf",page=1,text="Flood covered",document_id="abc")
        with patch.object(service,"internal",side_effect=[{"contexts":[context]},
                 {"answer":"Flood is covered [1]","citations":[{"number":1}],"abstained":False}]):
            res=TestClient(service.app).post("/query",json={"question":"Flood?","include_context":True})
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.json()["request_id"],res.headers["X-Request-ID"])
        self.assertEqual(res.json()["contexts"],[context])
        self.assertGreaterEqual(res.json()["latency_seconds"],0)

    def test_gateway_rejects_empty_question(self):
        self.assertEqual(TestClient(service.app).post("/query",json={"question":"  "}).status_code,422)

    def test_duplicate_and_failed_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"policy.txt"
            path.write_text("An approved flood policy.")
            with patch.object(common,"STATE",root),patch.object(index,"DATA",root),patch.object(index,"internal",return_value={"vectors":[[1]]}),patch.object(index,"call") as upsert:
                index.index(path)
                old=service.catalog()
                index.index(path)
                duplicate=root/"alias.txt"
                duplicate.write_bytes(path.read_bytes())
                index.index(duplicate)
                self.assertEqual(upsert.call_count,1)
                self.assertEqual(len(service.catalog()),1)
                path.write_text("A changed policy.")
                upsert.side_effect=RuntimeError()
                with self.assertRaises(RuntimeError):
                    index.index(path)
                self.assertEqual(service.catalog()[0][0],old[0][0])

    def test_reference_set(self):
        rows=[json.loads(s) for s in Path("eval/questions.jsonl").read_text(encoding="utf8").splitlines()]
        self.assertEqual(Counter(r["category"] for r in rows),dict(simple=15,conditional=10,cross=10,exclusions=5,unanswerable=5,irrelevant=5))
        import pymupdf
        for r in rows:
            if r["category"]=="cross":
                self.assertGreaterEqual(len({s["source"] for s in r["sources"]}),2)
            for s in r["sources"]:
                with pymupdf.open(Path("data/candidate")/s["source"]) as pdf:
                    self.assertTrue(1<=s["page"]<=len(pdf))

