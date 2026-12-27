"""Bank picker options and conservative full-name aliases used during verification."""
import unicodedata
import re

BANKS={
 "Commercial Bank of Ceylon":["Commercial Bank","Commercial","ComBank","Commercial Bank of Ceylon PLC"],
 "Hatton National Bank":["HNB","HNB Bank","Hatton National Bank PLC","Hatton National Bank (HNB)"],
 "Amana Bank":["Amana","Amana Bank PLC","Amãna Bank","Amãna Bank PLC"],
 "Bank of Ceylon":["BOC"],
 "People's Bank":["Peoples Bank"],
 "Sampath Bank":["Sampath","Sampath Bank PLC"],
 "Seylan Bank":["Seylan","Seylan Bank PLC"],
 "Nations Trust Bank":["NTB","Nations Trust Bank PLC"],
 "National Development Bank":["NDB","NDB Bank","National Development Bank PLC"],
 "DFCC Bank":["DFCC","DFCC Bank PLC"],
 "National Savings Bank":["NSB"],
 "Pan Asia Bank":["Pan Asia Banking Corporation","Pan Asia Banking Corporation PLC"],
 "Union Bank of Colombo":["Union Bank","Union Bank of Colombo PLC"],
 "Sanasa Development Bank":["SDB","SDB Bank","Sanasa Development Bank PLC"],
 "Cargills Bank":["Cargills Bank PLC","Cargills Bank Limited"],
 "HSBC":["HSBC Sri Lanka"],
 "Standard Chartered Bank":["Standard Chartered"]
}

def base(name):
    name=unicodedata.normalize("NFKD",str(name)).casefold()
    return " ".join(re.sub(r"[.,'’\u0300-\u036f]","",name).split())

BANK_LOOKUP={base(alias):name for name,aliases in BANKS.items() for alias in [name,*aliases]}

def lookup_bank(name):
    return BANK_LOOKUP.get(base(name))

def bank_key(name):
    return base(lookup_bank(name) or name)
