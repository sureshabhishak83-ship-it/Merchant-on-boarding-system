"""Read 50 synthetic files. Compare exact field extraction and deliberately incorrect applications."""
import sys, tempfile, json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fixtures import sheet
from reading import read_document
from checks import verify

def benchmark():
    base=json.loads((Path(__file__).resolve().parents[1]/"examples/case0.json").read_text())["data"]
    exact=blocks=accepted=fields=0
    with tempfile.TemporaryDirectory() as folder:
        for i in range(25):
            name=["Amara Perera","Ravi Silva","Maya Fernando","Kamal Perera","Anita Silva"][i%5]
            nic=str(199512345650+i)
            address=f"{i+10} Lotus Road, Colombo"
            account=str(1234567890+i).zfill(12)
            data={**base,"merchantName":name,"nic":nic,"residentialAddress":address,"accountNumber":account,"accountHolder":name}
            docs={}
            for j,(slot,fields_dict,keys) in enumerate([
                ("nicDocument",{"Full Name":name,"NIC Number":nic,"Address":address},["merchantName","nic","residentialAddress"]),
                ("bankDocument",{"Bank Name":"Sample Bank","Branch":"Colombo","Account Holder":name,"Account Number":account},
                 ["bankName","branchName","accountHolder","accountNumber"])]):
                ext=[".pdf",".png",".jpg"][(i+j)%3]
                path=Path(folder)/f"{i}-{j}{ext}"
                sheet(path,["Identity record","Account confirmation"][j],fields_dict)
                docs[slot]=read_document(slot,path.read_bytes())
                values=docs[slot]["values"]
                correct=sum(values.get(k)==data[k] for k in keys)
                fields+=correct
                exact+=correct==len(keys)
                if correct!=len(keys): print(path.name,values)
            accepted+=verify(data,docs)["ok"]
            for k,v in [("nic","111111111111"),("accountNumber","00000000")]:
                report=verify({**data,k:v},docs)
                blocks+=any(x["field"]==k and "Does not match" in x["message"] for x in report["issues"])
    print(f"Exact required fields {fields}/175 | Exact files {exact}/50 | Correct applications accepted {accepted}/25 | Injected ID or account mismatches detected {blocks}/50")
if __name__=="__main__":benchmark()
