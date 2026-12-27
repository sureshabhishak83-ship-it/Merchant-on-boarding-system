"""Small offline multilingual TF-IDF retriever. Optional local language model for follow-ups."""
from collections import Counter
from math import log,sqrt
import os
import re
import httpx

GUIDE=[
("nic|identity card|id number|how many digits in my nic|national identity|හැඳුනුම්පත|அடையாள அட்டை",
 "Use the 12 digits on your NIC. Enter the full name and residential address as printed. Upload a clear copy showing all three labelled fields. For two sides, combine them into one PDF.",
 "හැඳුනුම්පතේ අංක 12, සම්පූර්ණ නම සහ ලිපිනය ඇතුළත් කරන්න. දෙපසම එකම PDF ගොනුවකින් යවන්න.",
 "அடையாள அட்டையின் 12 இலக்க எண், முழுப் பெயர், முகவரியை உள்ளிடுங்கள். இரு பக்கங்களையும் ஒரே PDF கோப்பில் பதிவேற்றுங்கள்."),
("bank|account holder|bank account number|bank branch|bank statement|bank proof|settlement|බැංකු ගිණුම|வங்கிக் கணக்கு",
 "Copy the bank, branch, holder and account number from bank proof. Keep leading zeros and use up to 14 digits. Individuals use their own name, companies their registered name. Sole proprietors can use either.",
 "බැංකුව, ශාඛාව, ගිණුම් හිමියා සහ ගිණුම් අංකය සාක්ෂියේ ඇති පරිදි ලියන්න. මුල ඇති බිංදු තබන්න. උපරිම ඉලක්කම් 14කි.",
 "வங்கி, கிளை, கணக்குதாரர் பெயர், கணக்கு எண்ணை ஆவணத்தில் உள்ளபடி எழுதுங்கள். தொடக்கப் பூஜ்ஜியங்களை விடாதீர்கள். அதிகபட்சம் 14 இலக்கங்கள்."),
("registration date|business registration number|certificate|br number|ලියාපදිංචි අංකය|பதிவு எண்",
 "Copy the registered name, registration number, date and business address from your registration certificate. Individuals skip registration. Use the date picker.",
 "ලියාපදිංචි සහතිකයෙන් නම, අංකය, දිනය සහ ව්‍යාපාරික ලිපිනය ගන්න. Individual සඳහා මෙය අවශ්‍ය නැත.",
 "பதிவுச் சான்றிதழில் உள்ள பெயர், எண், தேதி, வணிக முகவரியை இடுங்கள். Individual வகைக்கு இது தேவையில்லை."),
("upload|file size|pdf|jpg|png|scan|photo|file formats|ගොනු|கோப்பு",
 "Use upright, clearly labelled English text. Upload a PDF of up to five pages, JPG or PNG, up to 10 MB each. Avoid glare and cropping. Use a separate file for each required item.",
 "ඉංග්‍රීසි මුද්‍රිත අකුරු පැහැදිලිව පෙනිය යුතුය. PDF (පිටු 5 දක්වා), JPG හෝ PNG ගොනුවක් උපරිම 10 MB වේ.",
 "தெளிவான அச்சிட்ட ஆங்கில ஆவணத்தைப் பயன்படுத்தவும். PDF (5 பக்கங்கள் வரை), JPG அல்லது PNG. ஒவ்வொரு கோப்பும் 10 MB வரை."),
("mismatch|wrong|cannot read|error|low confidence|not match|failed|correct|issue|වැරදි|பிழை",
 "Open the flagged document and compare the reading with the original. Fix a typo in the form or replace a blurry or incorrect file. Never change correct details to match a scanning error. Run the checks again.",
 "මුල් ලේඛනය සමඟ සසඳන්න. පෝරමයේ වැරදි නිවැරදි කරන්න හෝ පැහැදිලි පිටපතක් යවන්න. නැවත පරීක්ෂා කරන්න.",
 "மூல ஆவணத்துடன் ஒப்பிடுங்கள். படிவப் பிழையைத் திருத்துங்கள் அல்லது தெளிவான ஆவணத்தை மீண்டும் பதிவேற்றிச் சரிபாருங்கள்."),
("ticket|reference number|approval|status|bank review|track|තත්ත්වය|நிலை",
 "After all required checks pass, accept the declaration and submit. Track your ticket in Overview. A bank officer approves, declines or requests changes. Resubmitting keeps your ticket.",
 "පරීක්ෂා සම්පූර්ණ වූ පසු ප්‍රකාශය පිළිගෙන යවන්න. Overview හි ටිකට් අංකය සහ තත්ත්වය බලන්න. අවසන් තීරණය බැංකුව සතුය.",
 "சரிபார்ப்புக்குப் பிறகு உறுதிமொழியை ஏற்றுச் சமர்ப்பிக்கவும். Overview பகுதியில் எண் மற்றும் நிலையைக் காணலாம். வங்கி அதிகாரி முடிவு செய்வார்."),
("pos|qr|ipg|payment gateway|card machine|online payments|terminal|facility|ගෙවීම්|கட்டணம்",
 "Choose POS for a physical card terminal, QR for scan-to-pay or IPG for a website or app checkout. You can also request a payment link or mobile POS, or choose Other and type a request.",
 "කාඩ් යන්ත්‍රයක් සඳහා POS, ස්කෑන් ගෙවීම් සඳහා QR, වෙබ් හෝ යෙදුම් ගෙවීම් සඳහා IPG තෝරන්න.",
 "அட்டை இயந்திரத்திற்கு POS, ஸ்கேன் செய்ய QR, இணையதளம் அல்லது செயலிக்கான கட்டணத்திற்கு IPG தேர்வு செய்யுங்கள்."),
("contact|telephone|mobile|phone|email|දුරකථන|தொலைபேசி",
 "Enter a local 10-digit phone number starting with 0, without spaces. Use an email you can access. Do not paste these details into chat.",
 "0 න් ආරම්භ වන ඉලක්කම් 10ක් සහිත දුරකථන අංකයක් සහ ඔබේ විද්‍යුත් තැපෑල යොදන්න.",
 "0 இல் தொடங்கும் 10 இலக்க உள்ளூர் தொலைபேசி எண்ணையும் உங்கள் மின்னஞ்சலையும் இடுங்கள்."),
("business type|business category|trading name|business name|district|address|ව්‍යාපාරය|வணிகம்",
 "Select the type that matches your documents. Enter the legal business name and use Trading name only for a different shop name. Category describes what you sell. District is where the business operates.",
 "ව්‍යාපාර වර්ගය තෝරන්න. නීත්‍යනුකූල නම, ව්‍යාපාර කාණ්ඩය සහ ව්‍යාපාරය පිහිටි දිස්ත්‍රික්කය ඇතුළත් කරන්න.",
 "ஆவணத்தின்படி வகையைத் தேர்ந்தெடுங்கள். சட்டப் பெயர், வணிகப் பிரிவு, வணிகம் அமைந்துள்ள மாவட்டத்தை உள்ளிடுங்கள்."),
("documents|what documents do i need|required documents|what do i upload|sole proprietor|private limited|individual|form 1|director|articles|board resolution|checklist|ලේඛන|ஆவணங்கள்",
 "Required files for {kind} — {docs}. Upload each under its own label. The bank checks the originals.",
 "{kind} සඳහා අවශ්‍ය ලේඛන — {docs}. එක් එක් ගොනුව අදාළ කොටසට යවන්න.",
 "{kind} வகைக்கான ஆவணங்கள் — {docs}. ஒவ்வொன்றையும் உரிய இடத்தில் பதிவேற்றவும்."),
("help|what do i do|how do i fill this|what next|start|hello|hi|උදව්|உதவி",
 "You’re on {step}. {hint} Ask about documents, the NIC, bank details or a mismatch. Keep personal numbers out of chat.",
 "ඔබ සිටින්නේ {step} කොටසේය. අවශ්‍ය ලේඛන හෝ බැංකු ගිණුම ගැන අසන්න. පුද්ගලික අංක මෙහි ලියන්න එපා.",
 "தற்போதைய பகுதி {step}. ஆவணங்கள் அல்லது வங்கிக் கணக்கு பற்றிக் கேளுங்கள். தனிப்பட்ட எண்களை இங்கு எழுதாதீர்கள்.")
]
STEPS=["Business","People","Bank account","Review"]
HINTS=["Choose your business type and payment facility.","Copy the name and address from the NIC.","Use your bank proof to fill the settlement details.","Check every file, fix flagged fields and accept the declaration."]
def grams(text):
    s=" "+re.sub(r"\s+"," ",text.lower().strip(" ?!. "))+" "
    return Counter(s[i:i+3] for i in range(len(s)-2))
corpus=[(i,grams(sample)) for i,row in enumerate(GUIDE) for sample in row[0].split("|")]
freq=Counter(g for _,vec in corpus for g in vec)
def vector(v):
    weighted={g:n*(log((len(corpus)+1)/(1+freq[g]))+1) for g,n in v.items()}
    norm=sqrt(sum(x*x for x in weighted.values())) or 1
    return {g:x/norm for g,x in weighted.items()}
INDEX=[(i,vector(v)) for i,v in corpus]

def answer(question,kind,step,lang):
    lang="si" if re.search("[\u0d80-\u0dff]",question) else "ta" if re.search("[\u0b80-\u0bff]",question) else lang
    col={"en":1,"si":2,"ta":3}[lang]
    q=question.lower()
    for keyword,name in [("partnership","Partnership"),("public limited","Public Limited"),("cooperative","Cooperative"),("nonprofit","Nonprofit"),("sole","Sole Proprietor"),("private","Private Limited"),("individual","Individual")]:
        if keyword in q: kind=name
    docs=["Merchant NIC","Bank proof"]
    if kind!="Individual": docs+=["Registration certificate","NIC for each owner/director"]
    if kind in ("Private Limited","Public Limited"): docs+=["Form 1","Articles of Association","Board resolution"]
    context=dict(kind=kind,docs=", ".join(docs),step=STEPS[step],hint=HINTS[step])
    v=vector(grams(q))
    scores=[0.0]*len(GUIDE)
    for i,sample in INDEX:
        scores[i]=max(scores[i],sum(v.get(k,0)*n for k,n in sample.items()))
    order=sorted(range(len(scores)),key=scores.__getitem__,reverse=True)
    best=order[0] if scores[order[0]]>=.16 else -1
    if re.search(r"\b(?:documents?|files needed|checklist)\b|ලේඛන|ஆவணங்கள்",q) and not re.search("size|format|error|mismatch|not match|wrong|failed",q): best=9
    text=GUIDE[best][col].format(**context)
    model=os.getenv("OLLAMA_MODEL")
    if model:
        try:
            guide="\n".join(GUIDE[i][1].format(**context) for i in [best,*order[:3]])
            res=httpx.post("http://127.0.0.1:11434/api/chat",trust_env=False,timeout=35,json={
                "model":model,"stream":False,"options":{"temperature":0.1,"num_predict":180},
                "messages":[{"role":"system","content":"Form help only. Answer briefly in "+{"en":"English","si":"Sinhala","ta":"Tamil"}[lang]+
                  ". Use only these instructions as facts. Never ask for or repeat personal details. Never claim access to accounts, decisions or files. If unsure say so.\n"+guide},
                  {"role":"user","content":question}]})
            reply=res.raise_for_status().json()["message"]["content"].strip()
            if reply: return dict(answer=reply[:1500],mode="Local language model")
        except (httpx.HTTPError,ValueError,KeyError,TypeError,AttributeError): pass
    return dict(answer=text,mode="Offline guide")
