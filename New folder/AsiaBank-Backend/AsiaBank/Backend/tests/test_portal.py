import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sandbox=tempfile.TemporaryDirectory()
os.environ["BANK_DATA"]=sandbox.name
os.environ.pop("OLLAMA_MODEL",None)
os.environ.pop("HTTPS_ONLY",None)
os.environ["BANK_HOSTS"]="testserver"
from fastapi.testclient import TestClient
from main import app
from storage import create_user, DB, database
from checks import verify
from reading import read_document,extract
from helper import answer

EX=Path(__file__).resolve().parents[1]/"examples"
def example(i):
    return json.loads((EX/f"case{i}.json").read_text())
def session(name,role="merchant"):
    if role=="officer": create_user(name,"long-Example-123",role)
    c=TestClient(app,headers={"X-Portal":"1"})
    path="login" if role=="officer" else "register"
    res=c.post("/api/auth/"+path,json=dict(username=name,password="long-Example-123"))
    assert res.status_code==200,res.text
    return c

class Flow(unittest.TestCase):
    def test_flow(self):
        m=session("merchant")
        other=session("another")
        a=session("reviewer1","officer")
        b=session("reviewer2","officer")
        sample=example(0)
        data=sample["data"]
        def case(): return m.get("/api/case").json()
        def update(values,agree=True,revision=None):
            rev=case()["revision"] if revision is None else revision
            return m.post("/api/case/submit",json=dict(revision=rev,data=values,declaration=agree))
        self.assertEqual(m.get("/api/queue").status_code,403)
        self.assertEqual(a.get("/api/case").status_code,403)
        self.assertEqual(TestClient(app).get("/api/case").status_code,401)
        self.assertEqual(TestClient(app).post("/api/logout").status_code,403)
        self.assertEqual(update({**data,"ticket":"injected"}).status_code,422)
        self.assertEqual(update({**data,"directors":42}).status_code,422)
        self.assertFalse(update(data).json()["report"]["ok"])
        self.assertEqual(update(data,revision=0).status_code,409)
        self.assertIsNone(case()["ticket"])
        self.assertEqual(m.put("/api/files/nicDocument?revision=1",content=b"invalid").status_code,422)
        for slot,f in sample["files"].items():
            r=m.put(f"/api/files/{slot}?revision="+str(case()["revision"]),content=(EX/f).read_bytes())
            self.assertEqual(r.status_code,200,r.text)
        for key,value in [("nic","123456789123"),("merchantName","Other Applicant"),("residentialAddress","Other address"),("accountNumber","01234"),("branchName","Other town"),("accountHolder","Other person")]:
            r=update({**data,key:value}).json()
            self.assertTrue(any(x["field"]==key for x in r["report"]["issues"]))
            self.assertIsNone(case()["ticket"])
        self.assertEqual(update(data,False).status_code,400)
        ticket=update(data).json()["ticket"]
        self.assertEqual(update(data).status_code,409)
        self.assertFalse(other.get("/api/case").json()["docs"])
        url="/api/queue/"+ticket
        self.assertEqual(a.get(url+"/bankDocument/1").headers["content-type"],"image/png")
        self.assertEqual(b.get(url).status_code,404)
        self.assertEqual(b.get(url+"/bankDocument/1").status_code,404)
        self.assertEqual(other.get(url).status_code,403)
        self.assertEqual(m.delete("/api/files/nicDocument?revision="+str(case()["revision"])).status_code,409)
        decision=dict(revision=case()["revision"],decision="Changes requested",note="")
        self.assertEqual(a.post(url,json=decision).status_code,400)
        decision["note"]="Check your address."
        self.assertEqual(a.post(url,json=decision).status_code,200)
        self.assertEqual(a.get(url).status_code,404)
        self.assertFalse(update({**data,"accountNumber":"123"}).json()["report"]["ok"])
        self.assertEqual(update(data).json()["ticket"],ticket)
        self.assertEqual(a.post(url,json=decision).status_code,409)
        decision.update(revision=case()["revision"],decision="Approved",note="Checked")
        self.assertEqual(a.post(url,json=decision).status_code,200)
        self.assertEqual(case()["state"],"Approved")
        self.assertEqual(a.post(url,json=decision).status_code,409)
        self.assertNotIn(data["nic"].encode(),DB.read_bytes())
        m.post("/api/logout",json={})
        self.assertEqual(m.get("/api/me").status_code,401)

    def test_types(self):
        for i in (1,2):
            sample=example(i)
            data=sample["data"]
            docs={slot:read_document(slot,(EX/f).read_bytes()) for slot,f in sample["files"].items()}
            self.assertTrue(verify(data,docs)["ok"])
            self.assertFalse(verify({**data,"registrationNumber":"ABC"},docs)["ok"])
            self.assertFalse(verify({**data,"businessAddress":"Elsewhere"},docs)["ok"])
            self.assertFalse(verify({**data,"registrationDate":"2000-01-01"},docs)["ok"])
            if i==2:
                docs["boardResolution"]["title"]=False
                self.assertFalse(verify(data,docs)["ok"])
                docs["boardResolution"]["title"]=True
                docs["director_1"]=docs["director_0"]
                self.assertFalse(verify(data,docs)["ok"])
            docs.pop("director_0")
            self.assertFalse(verify(data,docs)["ok"])

    def test_confidence(self):
        d=extract("nicDocument",[("Full Name: A",88),("Full Name: B",95),("NIC Number: 199512345678",23)])
        self.assertIn("merchantName",d["conflicts"])
        r=verify(example(0)["data"],{"nicDocument":d})
        self.assertTrue(any(x["field"]=="nic" and "reliably" in x["message"] for x in r["issues"]))

    def test_guide(self):
        def ask(q): return answer(q,"Private Limited",2,"en")["answer"]
        self.assertIn("Form 1",ask("What documents do I need?"))
        self.assertIn("12 digits",ask("nic"))
        self.assertIn("14 digits",ask("account number"))
        self.assertIn("ගිණු",ask("බැංකු ගිණුම"))
        self.assertIn("ஆவணங்கள்",ask("ஆவணங்கள்"))
        with patch.dict(os.environ,{"OLLAMA_MODEL":"example"}),patch("helper.httpx.post") as mock:
            mock.return_value.raise_for_status.return_value.json.return_value={"message":{"content":"Model reply"}}
            self.assertEqual(ask("NIC"),"Model reply")

    def test_remove(self):
        client=session("removal")
        self.assertEqual(client.put("/api/files/nicDocument?revision=0",content=(EX/"person1.png").read_bytes()).status_code,200)
        self.assertEqual(client.delete("/api/files/nicDocument?revision=1").status_code,200)
        self.assertEqual(client.get("/api/case").json()["docs"],{})

    def test_unassigned(self):
        client=session("noofficer")
        sample=example(0)
        for i,(slot,name) in enumerate(sample["files"].items()):
            client.put(f"/api/files/{slot}?revision={i}",content=(EX/name).read_bytes())
        with database(True) as db: db.execute("UPDATE users SET role='merchant' WHERE role='officer'")
        r=client.post("/api/case/submit",json=dict(revision=2,data=sample["data"],declaration=True))
        self.assertEqual(r.status_code,503)
        self.assertIsNone(client.get("/api/case").json()["ticket"])

    def test_types_and_custom_options(self):
        sample=example(2)
        data=sample["data"]
        docs={slot:read_document(slot,(EX/f).read_bytes()) for slot,f in sample["files"].items()}
        self.assertTrue(verify({**data,"businessType":"Public Limited"},docs)["ok"])
        for s in ("form1Document","articlesDocument","boardResolution"):
            del docs[s]
        self.assertFalse(verify({**data,"businessType":"Public Limited"},docs)["ok"])
        for kind in ("Partnership","Nonprofit","Cooperative"):
            self.assertTrue(verify({**data,"businessType":kind,"facilityType":"Mobile POS"},docs)["ok"])
        custom={**data,"businessType":"Other","facilityType":"Other"}
        self.assertFalse(verify(custom,docs)["ok"])
        self.assertTrue(verify({**custom,"customBusinessType":"Community trust","customFacility":"Recurring payments"},docs)["ok"])
        self.assertFalse(verify({**custom,"customBusinessType":"Private Limited","customFacility":"Recurring payments"},docs)["ok"])
        self.assertIn("Registration certificate",answer("What documents do I need?","Partnership",0,"en")["answer"])

    def test_merchant_previews(self):
        client=session("previewer")
        other=session("previewer2")
        r=client.put("/api/files/nicDocument?revision=0",headers={"X-Filename":"Owner%20copy.png"},content=(EX/"person1.png").read_bytes())
        self.assertEqual(r.json()["doc"]["file"],"Owner copy.png")
        self.assertEqual(client.get("/api/my-file/nicDocument/1").headers["content-type"],"image/png")
        self.assertEqual(other.get("/api/my-file/nicDocument/1").status_code,404)
        self.assertEqual(client.get("/api/my-file/nicDocument/2").status_code,404)
        self.assertEqual(TestClient(app).get("/api/my-file/nicDocument/1").status_code,401)

    def test_entrypoint(self):
        c=TestClient(app)
        home=c.get("/")
        self.assertEqual(home.status_code,200)
        self.assertIn('src="/portal.js"',home.text)
        self.assertNotIn("Apply for a card terminal",home.text)
        script=c.get("/portal.js")
        self.assertIn("Add documents",script.text)
        self.assertNotIn("Offline demo",script.text)

    def test_bank_names(self):
        from banks import bank_key
        for alias,name in [("HNB","Hatton National Bank"),("Commercial Bank","Commercial Bank of Ceylon"),("Amãna Bank PLC","Amana Bank")]:
            self.assertEqual(bank_key(alias),bank_key(name))
        self.assertNotEqual(bank_key("Commercial Bank"),bank_key("Bank of Ceylon"))
        self.assertNotEqual(bank_key("HNB Finance"),bank_key("HNB"))
        name=extract("bankDocument",[("HNB",95),("Bank Name: Hatton National Bank PLC",96)])
        self.assertFalse(name["conflicts"])
        conflict=extract("bankDocument",[("HNB",95),("Bank Name: Amana Bank",97)])
        self.assertIn("bankName",conflict["conflicts"])

    def test_uploaded_bank_proofs(self):
        sample=example(0)["data"]
        docs={"nicDocument":read_document("nicDocument",(EX/"person1.png").read_bytes())}
        for name,proof in [("HNB","hnb.pdf"),("Amana Bank","amana.png"),("Commercial Bank","commercial.jpg")]:
            docs["bankDocument"]=read_document("bankDocument",(EX/proof).read_bytes())
            self.assertTrue(verify({**sample,"bankName":name},docs)["ok"])
            self.assertFalse(verify({**sample,"bankName":"People's Bank"},docs)["ok"])
