from pathlib import Path
import http.client, json, subprocess, sys, time, webbrowser
root=Path(__file__).resolve().parent
def running():
    try:
        c=http.client.HTTPConnection("127.0.0.1",8766,timeout=1)
        c.request("GET","/api/state")
        with c.getresponse() as r:
            return r.status==200 and str(json.load(r).get("model","")).startswith("Logistic")
    except (OSError, ValueError, http.client.HTTPException):
        return False
if "stop" in sys.argv:
    if running(): (root/"stop.request").touch()
else:
    if not running():
        subprocess.Popen([sys.executable,"-I","-B",str(root/"server.py")],cwd=root,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        for _ in range(25):
            time.sleep(.25)
            if running(): break
    if running(): webbrowser.open("http://127.0.0.1:8766/")
