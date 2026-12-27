"""Application schema, document requirements and deterministic consistency checks."""
import re
from banks import bank_key
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal

class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1, str_max_length=500)

class Director(Fields):
    name: str = Field(max_length=120)
    address: str
    phone: str = Field(pattern=r"^0[0-9]{9}$")
    nic: str = Field(pattern=r"^[0-9]{12}$")

class Application(Fields):
    businessType: Literal["Individual","Sole Proprietor","Private Limited","Partnership","Public Limited","Cooperative","Nonprofit","Other"]
    customBusinessType: str | None = Field(default=None,max_length=100)
    customFacility: str | None = Field(default=None,max_length=100)
    businessName: str = Field(max_length=150)
    businessCategory: str
    facilityType: Literal["POS","QR","IPG","Payment link","Mobile POS","Other"]
    tradingName: str | None = None
    registrationNumber: str | None = Field(default=None,pattern=r"^[A-Za-z0-9][A-Za-z0-9 ./-]{0,59}$")
    registrationDate: date | None = None
    businessAddress: str
    district: str
    merchantName: str = Field(max_length=120)
    nic: str = Field(pattern=r"^[0-9]{12}$")
    phone: str = Field(pattern=r"^0[0-9]{9}$")
    email: str = Field(pattern=r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$",max_length=254)
    residentialAddress: str
    directors: list[Director] = Field(max_length=20)
    bankName: str
    branchName: str
    accountHolder: str
    accountType: Literal["Savings","Current"]
    accountNumber: str = Field(pattern=r"^[0-9]{1,14}$")

IDENTITY=["merchantName","nic","residentialAddress"]
BANK=["bankName","branchName","accountHolder","accountNumber"]
REG=["businessName","registrationNumber","registrationDate","businessAddress"]
COMPANY=["form1Document","articlesDocument","boardResolution"]
DOCS={"nicDocument":"Merchant NIC","bankDocument":"Bank proof","registrationDocument":"Registration certificate",
      "form1Document":"Form 1","articlesDocument":"Articles of Association","boardResolution":"Board resolution",
      **{f"director_{i}":f"Owner/director {i+1} NIC" for i in range(20)}}
def normal(k,v):
    if k=="bankName": return bank_key(v)
    s = " ".join(str(v).casefold().split())
    if k in ("registrationNumber","accountNumber","phone","nic"): return s
    return re.sub(r"\s+"," ",re.sub(r"[.,]"," ",s)).strip()

def verify(data,docs):
    errors=[]; passed=[]; reasons=[]
    def problem(field,message,slot=None):
        errors.append(dict(field=field,message=message,slot=slot))
    def result():
        level = "High" if errors or len(reasons)>1 else "Medium" if reasons else "Low"
        return dict(ok=not errors,issues=errors,matches=passed,attention=level,
                    reasons=reasons or (["Resolve all flagged fields."] if errors else ["All required document fields matched."]))
    try: a=Application.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            problem(".".join(map(str,err["loc"])),err["msg"])
        return result()
    data=a.model_dump(mode="json")
    for selection,field in [(a.businessType,"customBusinessType"),(a.facilityType,"customFacility")]:
        detail=data.get(field)
        if selection=="Other" and not detail:
            problem(field,"Type the option you want to request.")
        if selection!="Other" and detail:
            problem(field,"Clear this field or select Other.")
    if a.customBusinessType and normal("businessType",a.customBusinessType) in ("individual","sole proprietor","private limited","public limited"):
        problem("businessType","Choose this business type from the list to see the correct documents.")
    if a.customBusinessType or a.customFacility:
        reasons.append("Confirm eligibility for the custom business type or payment facility.")
    individual=a.businessType=="Individual"
    sole=a.businessType=="Sole Proprietor"
    expected={"nicDocument":IDENTITY,"bankDocument":BANK}
    if individual:
        if a.directors or a.registrationNumber or a.registrationDate:
            problem("businessType","Remove registration and director details for an individual.")
    else:
        if not a.registrationNumber: problem("registrationNumber","Enter the registration number.")
        if not a.registrationDate or a.registrationDate>date.today(): problem("registrationDate","Enter a registration date up to today.")
        if not a.directors or (sole and len(a.directors)!=1): problem("directors","Check the number of owners or directors.")
        if len({d.nic for d in a.directors})!=len(a.directors): problem("directors","Each director needs a different NIC.")
        if sole and a.directors:
            for k,key in zip(["name","nic","address","phone"],["merchantName","nic","residentialAddress","phone"]):
                if normal(key,getattr(a.directors[0],k))!=normal(key,data[key]):
                    problem(key,"Sole proprietor details must match the merchant.")
        expected["registrationDocument"]=REG
        for i in range(len(a.directors)): expected[f"director_{i}"]=IDENTITY
        if a.businessType in ("Private Limited","Public Limited"):
            for slot in COMPANY: expected[slot]=["businessName","registrationNumber"]
    holders=[a.merchantName] if individual else [a.businessName]
    if sole: holders.append(a.merchantName)
    if normal("accountHolder",a.accountHolder) not in [normal("accountHolder",h) for h in holders]:
        problem("accountHolder","Account holder must match "+("the merchant." if individual else "the registered business"+(" or proprietor." if sole else ".")))
    for slot,required in expected.items():
        if slot not in docs:
            problem(slot,"Upload "+DOCS[slot]+".",slot)
            continue
        d=docs[slot]
        if not d["title"]: problem(slot,"Cannot confirm the document title. Upload the correct "+DOCS[slot]+".",slot)
        source=data.copy()
        if a.customBusinessType: source["businessType"]=a.customBusinessType
        mapping={}
        if slot.startswith("director_"):
            i=int(slot.split("_")[1])
            director=data["directors"][i]
            mapping={"nic":"nic","merchantName":"name","residentialAddress":"address","phone":"phone"}
            source.update({k:director[v] for k,v in mapping.items()})
        for k in dict.fromkeys(required+list(d["values"])):
            field=f"directors.{i}.{mapping[k]}" if k in mapping else k
            value=d["values"].get(k)
            if k in d["conflicts"]:
                problem(field,"Conflicting values on the same document. Use one clear record.",slot)
            elif not value or d["confidence"][k]<65:
                problem(field,"Cannot read this field reliably. Use a clearer scan with a printed label.",slot)
            elif not source.get(k) or normal(k,source[k])!=normal(k,value):
                problem(field,"Does not match. Check the form entry and the uploaded document.",slot)
            else:
                passed.append(dict(field=field,slot=slot,confidence=d["confidence"][k]))
        if any(c<85 for c in d["confidence"].values()):
            reasons.append(DOCS[slot]+" has lower-confidence text. Inspect the original.")
    if a.businessType in ("Private Limited","Public Limited"): reasons.append("Confirm company authority and signatures manually.")
    
    out=result()
    if out["ok"]: out["slots"]=sorted(expected)
    return out
