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
    def test_verified_spans_retain_source_format_and_only_supported_citations(self):
        source = "Header. Tray\tcapacity:\n  eight   vials."
        contexts = [dict(source="17.txt",page=3,text=source),
                    dict(source="84.txt",page=1,text="Eight modules per crate.")]
        claims = {"claims":[{"text":"A tray holds eight vials.","evidence":[1,2]}]}
        proofs = {"proofs":[{"claim":1,"spans":[2,2]}]}
        with patch.object(answer,"completion",side_effect=[(claims,{},0),(proofs,{},0)]):
            result=answer.generate("What is the tray capacity?",contexts)
        self.assertEqual(result["answer"],"A tray holds eight vials. [1]")
        self.assertEqual(result["citations"],[dict(source="17.txt",page=3,number=1,
                                                   quotes=["Tray\tcapacity:\n  eight   vials."])])

    def test_cross_source_or_duplicate_claim_proof_abstains(self):
        contexts=[dict(source="17.txt",page=3,text="Rinse with cold water."),
                  dict(source="84.txt",page=1,text="Use a dry brush.")]
        claims={"claims":[{"text":c["text"],"evidence":[i]} for i,c in enumerate(contexts,1)]}
        for proofs,reason in [
            ([{"claim":1,"spans":[2]},{"claim":2,"spans":[2]}],"verifier_invalid_citation"),
            ([{"claim":1,"spans":[1]},{"claim":1,"spans":[1]}],"verifier_invalid_claim"),
            ([{"claim":1,"spans":[True]},{"claim":2,"spans":[2]}],"verifier_invalid_span"),
        ]:
            with self.subTest(reason=reason), patch.object(answer,"completion",
                    side_effect=[(claims,{},0),({"proofs":proofs},{},0)]):
                result=answer.generate("Compare the cleaning instructions.",contexts)
            self.assertEqual(result["abstention_reason"],reason)
            self.assertEqual(result["citations"],[])

    def test_long_unpunctuated_support_is_bounded_and_recoverable(self):
        paragraph=("long filler "*85)+"x"*1200+" more material"
        spans=list(answer.source_spans(paragraph))
        self.assertTrue(all(s and len(s)<=600 and s in paragraph for s in spans))
        self.assertEqual("".join(paragraph.split()),"".join("".join(spans).split()))

    def test_document_answer_preserves_linked_duties(self):
        clause="Give immediate notice and thereafter the insured shall supply the requested information."
        ctx=[dict(source="Motor.pdf",page=2,text=clause+" Forward all legal papers.")]
        response={"claims":[{"text":"Give notice.","evidence":[1]}]}
        proof={"proofs":[{"claim":1,"spans":[1]}]}
        with patch.object(answer,"completion",side_effect=[(response,{},0),(proof,{},0)]):
            result=answer.generate("What documents are required for a motor claim?",ctx)
        self.assertEqual(result["citations"][0]["quotes"],[clause])
        self.assertEqual(result["citations"][0]["page"],2)

    def test_two_source_answer_keeps_each_proof_with_its_source(self):
        ctx=[dict(source="A.pdf",page=7,text="Submit expense receipts."),
             dict(source="B.pdf",page=4,text="Submit original invoices.")]
        claims={"claims":[{"text":c["text"],"evidence":[i]} for i,c in enumerate(ctx,1)]}
        proofs={"proofs":[{"claim":i,"spans":[i]} for i,c in enumerate(ctx,1)]}
        with patch.object(answer,"completion",side_effect=[(claims,{},0),(proofs,{},0)]):
            result=answer.generate("Compare the evidence requirements.",ctx)
        self.assertEqual([c["quotes"] for c in result["citations"]],[[c["text"]] for c in ctx])

    def test_opaque_filenames_do_not_imply_product_identity(self):
        self.assertEqual(product_revisions("international travel",{"a":"ScheduleEx.pdf"}),[])
        hits=[dict(id="a",revision="r",score=.83,text="Local maintenance procedures."),
              dict(id="b",revision="r",score=.82,text="Ferrite inspection interval.")]
        self.assertEqual(order("ferrite inspection interval",hits,[],1)[0]["id"],"b")

    def test_personal_value_needs_more_than_schedule_reference(self):
        q="What is my vehicle's agreed value?"
        ctx=[dict(source="Motor.pdf",page=1,text="The agreed value is listed in the schedule.")]
        claim={"claims":[{"text":ctx[0]["text"],"evidence":[1]}]}
        with patch.object(answer,"completion",side_effect=[(claim,{},0),({"proofs":[]},{},0)]):
            result=answer.generate(q,ctx)
        self.assertEqual(result["abstention_reason"],"verifier_no_support")

    def test_related_membership_list_requires_definition_proof(self):
        context=[dict(source="Policy.pdf",page=4,text="A close relative includes nieces and nephews.")]
        claim={"claims":[{"text":"Immediate family includes nieces and nephews.","evidence":[1]}]}
        with patch.object(answer,"completion",side_effect=[(claim,{},0),({"proofs":[]},{},0)]) as llm:
            result=answer.generate("Who counts as immediate family?",context)
        self.assertEqual(result["abstention_reason"],"verifier_no_support")
        self.assertTrue(llm.call_args.kwargs["verify"])

    def test_paraphrased_duration_still_requires_matching_proof(self):
        clause="The duration of a covered trip must not exceed 7 days."
        ctx=[dict(source="Domestic Travel.pdf",page=1,text=clause)]
        claim={"claims":[{"text":"A domestic journey cannot last longer than 7 days.","evidence":[1]}]}
        for span,expected in [(1,None),(99,"verifier_invalid_span")]:
            proof={"proofs":[{"claim":1,"spans":[span]}]}
            with patch.object(answer,"completion",side_effect=[(claim,{},0),(proof,{},0)]):
                result=answer.generate("How long can a domestic journey last?",ctx)
            self.assertEqual(result.get("abstention_reason"),expected)
            self.assertEqual(result["abstained"],expected is not None)

    def test_provider_receives_claim_and_proof_schemas(self):
        settings={"LLM_BASE_URL":"https://api.groq.com/openai/v1",
                  "LLM_MODEL":"openai/gpt-oss-20b","LLM_API_KEY":"test"}
        for verify, field in [(False,"claims"),(True,"proofs")]:
            response={"choices":[{"message":{"content":json.dumps({field:[]})}}]}
            formats=[]
            def provider(method,url,body,**kwargs):
                formats.append(body["response_format"])
                return response
            with patch.dict(answer.os.environ,settings), patch.object(answer,"call",side_effect=provider):
                obj,_,_=answer.completion([],verify=verify)
            self.assertEqual(obj,{field:[]})
            self.assertEqual(len(formats),1)
            self.assertTrue(formats[0]["json_schema"]["strict"])
            self.assertEqual(formats[0]["json_schema"]["schema"]["required"],[field])

    def test_unmentioned_property_cannot_be_declared_excluded(self):
        claim={"claims":[{"text":"Survey equipment is not covered.","evidence":[1]}]}
        context=[dict(source="travel.pdf",page=1,text="Checked baggage is insured during flights.")]
        with patch.object(answer,"completion",side_effect=[(claim,{},0),({"proofs":[]},{},0)]) as llm:
            self.assertTrue(answer.generate("Does the policy cover survey equipment?",context)["abstained"])
            self.assertEqual(llm.call_count,2)

    def test_explicit_exclusion_can_be_verified(self):
        quote="Cash is excluded from baggage cover."
        context=[dict(source="travel.pdf",page=1,text=quote)]
        claim={"claims":[{"text":quote,"evidence":[1]}]}
        proof={"proofs":[{"claim":1,"spans":[1]}]}
        with patch.object(answer,"completion",side_effect=[(claim,{},0),(proof,{},0)]):
            self.assertFalse(answer.generate("Is cash covered?",context)["abstained"])
    def test_provider_evidence_gap_sets_abstention_flag(self):
        context=[dict(source="policy.pdf",page=1,text="Medical expenses.")]
        gap={"claims":[{"text":"The provided excerpts do not specify the requested amount.","evidence":[1]}]}
        with patch.object(answer,"completion",side_effect=[(gap,{},0),({"proofs":[]},{},0)]):
            self.assertTrue(answer.generate("What is my limit?",context)["abstained"])
    def test_policy_comparison_keeps_distinct_evidence(self):
        names={"d":"Domestic-Air-Travel-Policy-Wording.pdf","i":"International-Travel-Policy-Wording.pdf"}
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

