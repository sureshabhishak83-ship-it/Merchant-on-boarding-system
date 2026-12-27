"""Generate conspicuously fictional examples; no real ID images or bank logos."""
from pathlib import Path
import json
from reportlab.pdfgen.canvas import Canvas
from PIL import Image,ImageDraw,ImageFont

def sheet(path,title,fields):
    rows=["SAMPLE    /    FICTIONAL DATA",title,*[k+": "+v for k,v in fields.items()],"TRAINING ONLY"]
    if path.suffix==".pdf":
        pdf=Canvas(str(path),pagesize=(620,380))
        pdf.setFillColorRGB(.05,.2,.35)
        for i,line in enumerate(rows):
            pdf.setFont("Helvetica-Bold" if i==1 else "Helvetica",18)
            pdf.drawString(30,334-i*39,line)
        pdf.save()
    else:
        im=Image.new("RGB",(1700,950),"white")
        draw=ImageDraw.Draw(im)
        for font in ["DejaVuSans.ttf","arial.ttf","/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"]:
            try:
                f=ImageFont.truetype(font,48)
                break
            except OSError: f=ImageFont.load_default(48)
        for i,line in enumerate(rows): draw.text((70,60+105*i),line,font=f,fill="#132b44")
        im.save(path)

def generate(root):
    root.mkdir(exist_ok=True)
    people=[dict(name="Amara Perera",nic="199512345678",address="42 Lotus Road, Colombo",phone="0700000000"),
            dict(name="Ravi Silva",nic="199423456789",address="36 Lake Road, Galle",phone="0700000001")]
    for i,p in enumerate(people):
        sheet(root/f"person{i+1}.png","Identity record",{"Full Name":p["name"],"NIC Number":p["nic"],"Address":p["address"]})
    name="Lotus Books"
    for i,kind in enumerate(["Individual","Sole Proprietor","Private Limited"]):
        holder=people[0]["name"] if not i else name
        data=dict(businessType=kind,businessName=name,businessCategory="Retail",facilityType="QR",
            businessAddress="18 Lotus Lane, Colombo",district="Colombo",merchantName=people[0]["name"],
            nic=people[0]["nic"],residentialAddress=people[0]["address"],phone=people[0]["phone"],
            email="amara@example.test",directors=people[:i],bankName="Sample Bank",branchName="Colombo",
            accountNumber="001234567890",accountHolder=holder,accountType="Savings")
        bank="business-bank.pdf" if i else "personal-bank.pdf"
        sheet(root/bank,"Account confirmation",{"Bank Name":data["bankName"],"Branch":data["branchName"],
            "Account Holder":holder,"Account Number":data["accountNumber"],"Account Type":"Savings"})
        files=dict(nicDocument="person1.png",bankDocument=bank)
        if i:
            files.update(registrationDocument="registration.pdf",director_0="person1.png")
            data.update(registrationNumber="PV123456",registrationDate="2023-04-12")
            issuer={"Business Name":name,"Registration Number":data["registrationNumber"]}
            sheet(root/"registration.pdf","Business Registration Certificate",{**issuer,"Registration Date":data["registrationDate"],"Business Address":data["businessAddress"]})
        if i==2:
            files["director_1"]="person2.png"
            for slot,title in [("form1Document","Form 1"),("articlesDocument","Articles of Association"),("boardResolution","Board Resolution")]:
                files[slot]=slot+".pdf"
                sheet(root/files[slot],title,issuer)
        (root/f"case{i}.json").write_text(json.dumps(dict(data=data,files=files),indent=2))
    sheet(root/"wrong-account.jpg","Account confirmation",{"Bank Name":"Sample Bank","Branch":"Colombo","Account Holder":"Amara Perera","Account Number":"999888777"})
if __name__=="__main__": generate(Path("examples"))
