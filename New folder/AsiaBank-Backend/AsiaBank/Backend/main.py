import hmac
from urllib.parse import unquote
import io
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict,deque
from typing import Literal
from contextlib import contextmanager

from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field,ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from storage import ROOT, database, hash_password, digest, create_user, seal, reveal, vault
from reading import MAX_FILE,read_document,pages
from checks import Application, Director, DOCS, verify
from helper import answer

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=os.getenv("BANK_HOSTS","localhost,127.0.0.1,testserver").split(","))
SAFE=os.getenv("HTTPS_ONLY")=="1"
SESSION=8*3600
DUMMY=hash_password(secrets.token_hex(20))
attempts=defaultdict(deque)
rate_lock=threading.Lock()

def enforce(request,area,cap):
    key=(request.client.host if request.client else "local",area)
    now=time.monotonic()
    with rate_lock:
        q=attempts[key]
        while q and q[0]<now-60: q.popleft()
        if len(q)>=cap: raise HTTPException(429,"Too many requests. Wait one minute.")
        q.append(now)

@app.middleware("http")
async def guard(request,call_next):
    if request.method not in ("GET","HEAD"):
        if request.headers.get("x-portal")!="1" or request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"detail":"Use the portal to make changes."},403)
        length=request.headers.get("content-length","0" if request.method=="DELETE" else "")
        limit=MAX_FILE if request.url.path.startswith("/api/files/") else 100_000
        if not length.isdigit() or int(length)>limit or "transfer-encoding" in request.headers:
            return JSONResponse({"detail":"Missing size or oversized upload. Maximum 10 MB per document."},413)
    res=await call_next(request)
    res.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
      "Referrer-Policy":"no-referrer","X-Frame-Options":"DENY",
      "Content-Security-Policy":"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"})
    return res

def current(req:Request):
    with database() as db:
        user=db.execute("""SELECT id,role,username FROM users JOIN sessions ON users.id=sessions.user
                     WHERE hash=? AND expiry>?""",(digest(req.cookies.get("portal","")),time.time())).fetchone()
    if not user: raise HTTPException(401,"Sign in to continue.")
    return dict(user)

def role(required):
    def ensure(user=Depends(current)):
        if user["role"]!=required: raise HTTPException(403,"Access denied.")
        return user["id"]
    return ensure

merchant=role("merchant")
officer=role("officer")

class Body(BaseModel):
    model_config=ConfigDict(extra="forbid")

class Auth(Body):
    username:str=Field(max_length=40)
    password:str=Field(max_length=128)

@app.post("/api/auth/{action}")
def auth(action:Literal["register","login"],body:Auth,req:Request,res:Response):
    enforce(req,"auth",15)
    user=body.username.strip().lower()
    if action=="register":
        try: create_user(user,body.password)
        except ValueError as e: raise HTTPException(400,str(e))
        except sqlite3.IntegrityError: raise HTTPException(409,"Username unavailable.")
    with database() as db:
        row=db.execute("SELECT * FROM users WHERE username=?",(user,)).fetchone()
    stored=row["password"] if row else DUMMY
    if not hmac.compare_digest(hash_password(body.password,stored.split(".")[0]),stored) or not row:
        raise HTTPException(401,"Invalid username or password.")
    token=secrets.token_urlsafe(36)
    with database(True) as db:
        db.execute("DELETE FROM sessions WHERE expiry<=? OR hash=?",(time.time(),digest(req.cookies.get("portal",""))))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),row["id"],int(time.time()+SESSION)))
    res.set_cookie("portal",token,max_age=SESSION,secure=SAFE,httponly=True,samesite="strict")
    return dict(username=user,role=row["role"])

@app.post("/api/logout")
def logout(req:Request,res:Response):
    with database(True) as db: db.execute("DELETE FROM sessions WHERE hash=?",(digest(req.cookies.get("portal","")),))
    res.delete_cookie("portal")
    return {"ok":True}

@app.get("/api/me")
def me(user=Depends(current)): return user

def readings(db,uid):
    return {r["slot"]:reveal(r["reading"]) for r in db.execute("SELECT slot,reading FROM evidence WHERE owner=?",(uid,))}

def event(db,uid,actor,action,note=""):
    db.execute("INSERT INTO history(owner,actor,action,note) VALUES(?,?,?,?)",(uid,actor,action,seal(note)))

def snapshot(db,uid):
    c=db.execute("SELECT c.*,u.username assigned FROM cases c LEFT JOIN users u ON c.reviewer=u.id WHERE c.owner=?",(uid,)).fetchone()
    return dict(state=c["state"],revision=c["revision"],ticket=c["ticket"],updated=c["updated"],
      assigned=c["assigned"],data=reveal(c["data"]) if c["data"] else {},docs=readings(db,uid),
      report=reveal(c["report"]) if c["report"] else None,
      history=[dict(action=r["action"],at=r["at"],note=reveal(r["note"])) for r in
               db.execute("SELECT * FROM history WHERE owner=? ORDER BY id DESC",(uid,))])

@app.get("/api/case")
def own(uid=Depends(merchant)):
    with database() as db: return snapshot(db,uid)

@contextmanager
def editable(uid,revision):
    with database(True) as db:
        c=db.execute("SELECT * FROM cases WHERE owner=?",(uid,)).fetchone()
        if c["state"] not in ("Draft","Changes requested"): raise HTTPException(409,"Application is locked.")
        if c["revision"]!=revision: raise HTTPException(409,"This draft changed. Reload before editing.")
        yield db,c
        db.execute("UPDATE cases SET revision=revision+1, updated=CURRENT_TIMESTAMP WHERE owner=?",(uid,))

@app.put("/api/files/{slot}")
async def upload(slot:str,revision:int,req:Request,uid=Depends(merchant)):
    from starlette.concurrency import run_in_threadpool
    if slot not in DOCS: raise HTTPException(404,"Unknown document.")
    enforce(req,"upload",45)
    raw=await req.body()
    def process():
        try: info=read_document(slot,raw)
        except ValueError as e: raise HTTPException(422,str(e))
        name=unquote(req.headers.get("x-filename","")).replace("\\","/").split("/")[-1]
        info["file"]="".join(c for c in name if c.isprintable())[:180] or DOCS[slot]
        info["size"]=len(raw)
        encrypted=vault.encrypt(raw)
        with editable(uid,revision) as (db,c):
            db.execute("INSERT OR REPLACE INTO evidence VALUES(?,?,?,?)",(uid,slot,encrypted,seal(info)))
            db.execute("UPDATE cases SET report=NULL WHERE owner=?",(uid,))
            event(db,uid,uid,"Uploaded "+DOCS[slot])
        return dict(doc=info,revision=revision+1)
    return await run_in_threadpool(process)

@app.delete("/api/files/{slot}")
def remove(slot:str,revision:int,uid=Depends(merchant)):
    if slot not in DOCS: raise HTTPException(404,"Unknown document.")
    with editable(uid,revision) as (db,c):
        db.execute("DELETE FROM evidence WHERE owner=? AND slot=?",(uid,slot))
        db.execute("UPDATE cases SET report=NULL WHERE owner=?",(uid,))
        event(db,uid,uid,"Removed "+DOCS[slot])
    return dict(revision=revision+1)

class Draft(Body):
    revision:int
    data:dict
    declaration:bool=Field(default=False,strict=True)

    def validate_draft(self):
        # Incomplete records can be saved, but cannot carry status, ticket or nested arbitrary objects.
        def strings(obj, schema, skip=()):
            return isinstance(obj,dict) and all(k in schema.model_fields and
                (k in skip or isinstance(v,str) and len(v)<=500) for k,v in obj.items())
        people=self.data.get("directors",[])
        if (not strings(self.data,Application,("directors",)) or
            not isinstance(people,list) or len(people)>20 or
            not all(strings(person,Director) for person in people)):
            raise HTTPException(422,"Check the draft fields, lengths and director count.")

@app.post("/api/case/{action}")
def update(action:Literal["save","check","submit"],body:Draft,uid=Depends(merchant)):
    body.validate_draft()
    with editable(uid,body.revision) as (db,c):
        report=None
        if action!="save": report=verify(body.data,readings(db,uid))
        db.execute("UPDATE cases SET data=?,report=? WHERE owner=?",(seal(body.data),seal(report) if report else None,uid))
        if action=="submit" and report["ok"]:
            if not body.declaration: raise HTTPException(400,"Accept the declaration first.")
            reviewer=c["reviewer"]
            if reviewer is None:
                row=db.execute("""SELECT u.id FROM users u LEFT JOIN cases c ON c.reviewer=u.id
                  AND c.state IN ('In review','Changes requested') WHERE role='officer'
                  GROUP BY u.id ORDER BY count(c.owner),u.id LIMIT 1""").fetchone()
                if not row: raise HTTPException(503,"No officer available. Ask the operator to create an officer account.")
                reviewer=row[0]
            ticket=c["ticket"] or "ASB-MER-"+secrets.token_hex(7).upper()
            db.execute("UPDATE cases SET ticket=?,reviewer=?,state='In review' WHERE owner=?",(ticket,reviewer,uid))
            for slot in set(readings(db,uid))-set(report["slots"]):
                db.execute("DELETE FROM evidence WHERE owner=? AND slot=?",(uid,slot))
            event(db,uid,uid,"Resubmitted" if c["ticket"] else "Submitted","Declaration accepted. Assigned for review.")
            return dict(ticket=ticket,revision=body.revision+1,report=report)
        return dict(revision=body.revision+1,report=report)

@app.get("/api/queue")
def queue(oid=Depends(officer)):
    with database() as db:
        return [dict(ticket=r["ticket"],state=r["state"],updated=r["updated"],
                     business=reveal(r["data"]).get("businessName",""),attention=reveal(r["report"])["attention"])
                for r in db.execute("""SELECT * FROM cases WHERE reviewer=? AND state!='Changes requested'
                         ORDER BY (state='In review') DESC,updated""",(oid,))]

def assigned(db,ticket,oid):
    c=db.execute("SELECT * FROM cases WHERE ticket=? AND reviewer=? AND state!='Changes requested'",(ticket,oid)).fetchone()
    if not c: raise HTTPException(404,"Ticket unavailable.")
    return c

@app.get("/api/queue/{ticket}")
def review(ticket:str,oid=Depends(officer)):
    with database() as db: return snapshot(db,assigned(db,ticket,oid)["owner"])

@app.get("/api/my-file/{slot}/{page}")
def own_preview(slot:str,page:int,uid=Depends(merchant)):
    return render_page(uid,slot,page)

@app.get("/api/queue/{ticket}/{slot}/{page}")
def preview(ticket:str,slot:str,page:int,oid=Depends(officer)):
    with database() as db:
        c=assigned(db,ticket,oid)
    return render_page(c["owner"],slot,page)

def render_page(uid,slot,page):
    with database() as db:
        row=db.execute("SELECT original FROM evidence WHERE owner=? AND slot=?",(uid,slot)).fetchone()
    if row and 1<=page<=5:
        for n,(image,_) in enumerate(pages(vault.decrypt(row[0])),1):
            if n==page:
                buf=io.BytesIO()
                image.save(buf,"PNG")
                return Response(buf.getvalue(),media_type="image/png")
    raise HTTPException(404,"Page unavailable.")

class Decision(Body):
    revision:int
    decision:Literal["Approved","Rejected","Changes requested"]
    note:str=Field(max_length=1000)

@app.post("/api/queue/{ticket}")
def decide(ticket:str,body:Decision,oid=Depends(officer)):
    if body.decision!="Approved" and not body.note.strip(): raise HTTPException(400,"Give the merchant a reason.")
    with database(True) as db:
        c=assigned(db,ticket,oid)
        if c["state"]!="In review" or body.revision!=c["revision"]: raise HTTPException(409,"Review already changed. Reload.")
        db.execute("UPDATE cases SET state=?,revision=revision+1,updated=CURRENT_TIMESTAMP WHERE owner=?",(body.decision,c["owner"]))
        event(db,c["owner"],oid,body.decision,body.note.strip())
        return snapshot(db,c["owner"])

class Chat(Body):
    question:str=Field(min_length=1,max_length=500)
    kind:Literal["Individual","Sole Proprietor","Private Limited","Partnership","Public Limited","Cooperative","Nonprofit","Other"]
    step:int=Field(ge=0,le=3)
    lang:Literal["en","si","ta"]="en"

@app.post("/api/help")
def help_chat(msg:Chat,req:Request,uid=Depends(merchant)):
    enforce(req,"chat",30)
    return answer(msg.question,msg.kind,msg.step,msg.lang)

# Serve exactly the same single-file client in server mode. Split the script
# out here so that the browser can keep its same-origin script policy.
CLIENT=ROOT.parent/"Frontend"/"AsiaBank-Frontend.html"
def split_client():
    text=CLIENT.read_text(encoding="utf-8")
    text=text.split("<!--LOCAL-ASSETS-->")[0]+"</body></html>" if "<!--LOCAL-ASSETS-->" in text else text
    before,rest=text.split("<script>",1)
    code,after=rest.split("</script>",1)
    return before+'<script src="/portal.js"></script>'+after,code

@app.get("/")
def home():
    if not CLIENT.exists():
        return HTMLResponse("<h1>Frontend missing</h1><p>Put AsiaBank-Frontend.html in the Frontend folder beside Backend, then reload.</p>",503)
    return HTMLResponse(split_client()[0])

@app.get("/portal.js")
def frontend_script():
    return Response(split_client()[1],media_type="text/javascript")

app.mount("/examples",StaticFiles(directory=ROOT/"examples"),name="examples")
