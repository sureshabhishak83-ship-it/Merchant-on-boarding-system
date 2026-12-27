"""Offline, visible-page OCR. Only labelled evidence is eligible for matching."""
import csv
from banks import lookup_bank
import io
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

MAX_FILE = 10 * 1024 * 1024
MAX_PAGES = 5
LOCK = threading.Lock()  # PDFium must not run concurrently in the same process
SLOTS = threading.BoundedSemaphore(2)
Image.MAX_IMAGE_PIXELS = 25_000_000

LABELS = {
    "nic": r"(?:national (?:identity|id)(?: card)?|nic|identity card|id)(?: (?:number|no\.?))?",
    "merchantName": r"(?:full name|name in full|name|cardholder name)",
    "residentialAddress": r"(?:(?:residential|home|permanent) )?address",
    "phone": r"(?:phone|mobile|telephone|contact)(?: (?:number|no\.?))?",
    "email": r"e-?mail(?: address)?",
    "bankName": r"(?:bank(?: name)?|name of bank)",
    "branchName": r"(?:branch(?: name)?|bank branch|name of branch)",
    "accountNumber": r"(?:account|a/c|acct\.?)\s*(?:number|no\.?|#)",
    "accountHolder": r"(?:account (?:holder(?:'s)?(?: name)?|name|title)|holder name|name of account holder)",
    "accountType": r"(?:account type|type of account)",
    "businessName": r"(?:(?:registered |legal )?(?:business|company) name|name of (?:the )?(?:business|company))",
    "registrationNumber": r"(?:(?:business|company) )?(?:registration|reg\.?|br|company) (?:number|no\.?|#)",
    "registrationDate": r"(?:date of (?:registration|incorporation)|(?:registration|incorporation) date)",
    "businessAddress": r"(?:business|registered(?: office)?|company) address",
    "tradingName": r"(?:trading name|trade name)",
    "district": r"district",
    "businessType": r"(?:business type|type of business)",
    "businessCategory": r"business category",
}
PATTERNS = {k: re.compile(r"^"+p+r"(?:\s*[:|=–-]\s*|\s+)(.+)$", re.I)
            for k,p in LABELS.items()}
TITLES = {
    "form1Document": r"\bform\s*(?:1|one)\b",
    "articlesDocument": r"\barticles of association\b",
    "boardResolution": r"\b(?:board resolution|resolution of the board)\b",
    "registrationDocument": r"\b(?:business registration|certificate of (?:business )?(?:registration|incorporation)|registration certificate)\b",
}

def binary():
    return (os.getenv("TESSERACT_CMD") or shutil.which("tesseract") or
            str(Path(os.getenv("ProgramFiles", "C:/Program Files"))/"Tesseract-OCR"/"tesseract.exe"))

def pages(raw):
    if raw.startswith(b"%PDF-"):
        with LOCK:
            doc = pdfium.PdfDocument(raw)
            try:
                if not 1 <= len(doc) <= MAX_PAGES:
                    raise ValueError("Use a PDF with 1 to 5 pages per file.")
                for i in range(len(doc)):
                    page = doc[i]
                    try:
                        w,h = page.get_size()
                        if min(w,h) < 10 or max(w,h) > 6000:
                            raise ValueError("Unsupported PDF page size.")
                        img = page.render(scale=min(3.5,2600/max(w,h))).to_pil().convert("RGB")
                    finally:
                        page.close()
                    yield img, "application/pdf"
            finally:
                doc.close()
    else:
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG"]) as pic:
            if pic.width*pic.height > 25_000_000 or getattr(pic,"n_frames",1)!=1:
                raise ValueError("Use a single image up to 25 megapixels.")
            mime = Image.MIME[pic.format]
            pic = ImageOps.exif_transpose(pic)
            pic.thumbnail((2800,2800))
            bg = Image.new("RGB",pic.size,"white")
            if "A" in pic.getbands() or "transparency" in pic.info:
                layer = pic.convert("RGBA")
                bg.paste(layer,mask=layer.getchannel("A"))
            else:
                bg.paste(pic.convert("RGB"))
            yield bg, mime

def scan(image):
    gray = ImageOps.autocontrast(image.convert("L"))
    if max(gray.size)<1400:
        gray = gray.resize((gray.width*2,gray.height*2))
    buffer = io.BytesIO()
    gray.save(buffer,"PNG")
    result = subprocess.run([binary(),"stdin","stdout","-l","eng","--psm","6","tsv"],
        input=buffer.getvalue(),capture_output=True,timeout=24,check=True,
        env={**os.environ,"OMP_THREAD_LIMIT":"1"})
    lines = {}
    for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8","replace")),delimiter="\t",quoting=csv.QUOTE_NONE):
        word = (row["text"] or "").strip()
        if not word: continue
        key = tuple(row[x] for x in ("block_num","par_num","line_num"))
        lines.setdefault(key,[]).append((word,float(row["conf"])))
    return [(" ".join(w for w,c in words),round(sum(c for w,c in words)/len(words),1))
            for words in lines.values()]

def date_value(s):
    for fmt in ("%Y-%m-%d","%d/%m/%Y","%d-%m-%Y","%Y/%m/%d","%d %B %Y","%d %b %Y"):
        try: return datetime.strptime(s,fmt).date().isoformat()
        except ValueError: pass
    return s

def extract(slot, lines):
    fields, scores, conflicts = {}, {}, set()
    title = TITLES.get(slot)
    title_ok = not title or any(re.search(title,s,re.I) and c>=65 for s,c in lines)
    for line,score in lines:
        if slot=="bankDocument" and lookup_bank(line):
            value=lookup_bank(line)
            if "bankName" in fields and fields["bankName"]!=value:conflicts.add("bankName")
            fields["bankName"]=value
            scores["bankName"]=min(score,scores.get("bankName",100))
            continue
        if re.fullmatch(r"(?:national (?:identity|id) card|identity card|nic number|account holder name)",line.strip(),re.I):
            continue
        for field,pattern in PATTERNS.items():
            match = pattern.fullmatch(line[:600].strip())
            if not match: continue
            value = match[1].strip()
            if not value: break
            if field in ("nic","accountNumber","phone"):
                value = re.sub(r"[\s-]","",value)
            if field == "bankName": value=lookup_bank(value) or value
            if field == "registrationDate": value = date_value(value)
            if field == "residentialAddress" and slot in TITLES: field="businessAddress"
            if field == "merchantName" and slot=="bankDocument": field="accountHolder"
            if field in fields and fields[field].casefold()!=value.casefold(): conflicts.add(field)
            fields[field] = value
            scores[field] = min(score,scores.get(field,100))
            break
    return dict(values=fields,confidence=scores,conflicts=sorted(conflicts),title=title_ok)

def read_document(slot,raw):
    if not 0 < len(raw) <= MAX_FILE: raise ValueError("Choose a non-empty file up to 10 MB.")
    if not SLOTS.acquire(timeout=3): raise ValueError("Scanner busy. Try again shortly.")
    try:
        lines=[]
        for count,(image,mime) in enumerate(pages(raw),1):
            lines.extend(scan(image))
        if not lines: raise ValueError("No readable text. Use a clear, upright English scan.")
        return dict(**extract(slot,lines),pages=count,mime=mime)
    except FileNotFoundError:
        raise ValueError("Tesseract is missing. Check the installation or TESSERACT_CMD.")
    except subprocess.SubprocessError:
        raise ValueError("OCR failed. Check the English language pack or try a smaller scan.")
    except ValueError: raise
    except Exception:
        raise ValueError("Cannot read this file. Use an unlocked PDF, PNG or JPEG.")
    finally:
        SLOTS.release()
