import base64
from contextlib import contextmanager
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parent
HOME=Path(os.environ.get("BANK_DATA",ROOT/"private"))
HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
KEY=HOME/"vault.key"
DB=HOME/"portal.sqlite"
if not KEY.exists():
    if DB.exists(): raise RuntimeError("Restore the original vault.key before reopening the database.")
    with open(os.open(KEY,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(Fernet.generate_key())
vault=Fernet(KEY.read_bytes())

def seal(data):
    return vault.encrypt(json.dumps(data,ensure_ascii=False).encode())

def reveal(data):
    return json.loads(vault.decrypt(data))

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def hash_password(password,salt=None):
    salt=salt or secrets.token_hex(16)
    key=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**15,r=8,p=3,maxmem=96*1024**2)
    return salt+"."+base64.b64encode(key).decode()

def valid(user,password):
    return re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,39}",user) and 12<=len(password)<=128 and password.strip()

@contextmanager
def database(write=False):
    db=sqlite3.connect(DB,timeout=10,isolation_level=None)
    db.row_factory=sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()

with database(True) as db:
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('merchant','officer')));
    CREATE TABLE IF NOT EXISTS sessions(
      hash TEXT PRIMARY KEY, user INTEGER REFERENCES users, expiry INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS cases(
      owner INTEGER PRIMARY KEY REFERENCES users, state TEXT DEFAULT 'Draft',
      revision INTEGER DEFAULT 0, data BLOB, report BLOB,
      ticket TEXT UNIQUE, reviewer INTEGER REFERENCES users, updated TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS evidence(
      owner INTEGER REFERENCES cases, slot TEXT, original BLOB NOT NULL, reading BLOB NOT NULL,
      PRIMARY KEY(owner,slot));
    CREATE TABLE IF NOT EXISTS history(
      id INTEGER PRIMARY KEY, owner INTEGER REFERENCES cases, actor INTEGER REFERENCES users,
      action TEXT NOT NULL, note BLOB, at TEXT DEFAULT CURRENT_TIMESTAMP);
    """)

def create_user(user,password,role="merchant"):
    if not valid(user,password): raise ValueError("Use a 3–40 character username and a 12–128 character password.")
    encoded=hash_password(password)
    with database(True) as db:
        uid=db.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",(user,encoded,role)).lastrowid
        if role=="merchant": db.execute("INSERT INTO cases(owner) VALUES(?)",(uid,))
    return uid

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["officer","reset"])
    parser.add_argument("username")
    args=parser.parse_args()
    user=args.username.lower()
    pwd=getpass.getpass("New password (12-128 characters): ")
    if pwd!=getpass.getpass("Repeat password: ") or not valid(user,pwd): raise SystemExit("Invalid credentials or passwords differ.")
    if args.action=="officer":
        try: create_user(user,pwd,"officer")
        except sqlite3.IntegrityError: raise SystemExit("Username already exists. Choose another.")
    else:
        with database(True) as db:
            if not db.execute("UPDATE users SET password=? WHERE username=?",(hash_password(pwd),user)).rowcount:
                raise SystemExit("Unknown user.")
            db.execute("DELETE FROM sessions WHERE user=(SELECT id FROM users WHERE username=?)",(user,))
    print("Account updated.")
