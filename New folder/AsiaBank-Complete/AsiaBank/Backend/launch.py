"""Local start with first-run officer setup."""
import os
import sys
import subprocess
import getpass
import time
import socket
import threading
import webbrowser
import shutil
from pathlib import Path

def main():
    root=Path(__file__).resolve().parent
    if not (root.parent/"Frontend"/"AsiaBank-Frontend.html").is_file():
        sys.exit("Place AsiaBank-Frontend.html in the Frontend folder beside Backend, then restart.")
    from reading import binary
    from storage import create_user, database, valid
    import uvicorn
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"): stream.reconfigure(errors="replace")
    cmd=binary()
    if not shutil.which(cmd) and not Path(cmd).is_file():
        sys.exit("Install Tesseract OCR with English data, then restart. See README.md.")
    languages=subprocess.run([cmd,"--list-langs"],text=True,capture_output=True,check=True)
    if "eng" not in languages.stdout.split():
        sys.exit("Tesseract needs the English language pack (eng). See README.md.")
    with database() as db:
        ready=db.execute("SELECT id FROM users WHERE role='officer' LIMIT 1").fetchone()
    if not ready:
        print("First launch - set up the bank officer. Merchants register in the browser.")
        while True:
            username=input("Officer username (e.g. officer): ").strip().lower()
            password=getpass.getpass("Password (12-128 characters, hidden as you type): ")
            if valid(username,password) and password==getpass.getpass("Repeat password: "):
                try:
                    create_user(username,password,"officer")
                    break
                except Exception as exc:
                    if "UNIQUE constraint failed" not in str(exc):raise
                    print("That name is taken.")
            else: print("Use a 3-40 character username and matching passwords of 12-128 characters.")
    print("Open http://127.0.0.1:8000/  |  Stop with Ctrl+C")
    if os.getenv("NO_BROWSER")!="1":
        def open_when_ready():
            for attempt in range(100):
                try:
                    with socket.create_connection(("127.0.0.1",8000),timeout=0.3):
                        webbrowser.open("http://127.0.0.1:8000/")
                        return
                except OSError:
                    time.sleep(0.2)
        threading.Thread(target=open_when_ready,daemon=True).start()
    uvicorn.run("main:app",host="127.0.0.1",port=8000,access_log=False)
if __name__=="__main__":main()
