"""Private GUI client for independent local helper process; no esptool import."""
import subprocess,json,sys
from pathlib import Path
from engine import Identity,InstallerError
from release_gate import PUBLIC_PHYSICAL_ENABLED,SUPERVISED_OWNER_ONLY
def helper_args(simulate,supervised=False):
    if getattr(sys,"frozen",False):
        executable=Path(sys.executable).resolve()
        driver=executable.parent
        if sys.platform=="darwin":
            if not (driver.name=="MacOS" and driver.parent.name=="Contents" and driver.parent.parent.name=="AAC Watch Driver.app" and driver.parents[2].name=="Helpers" and driver.parents[3].name=="Contents" and driver.parents[4].suffix==".app"):
                raise InstallerError("Driver must run inside signed installer bundle")
            exe=driver.parents[2]/"AAC Flash Helper.app"/"Contents"/"MacOS"/"AAC Flash Helper"
        else:
            root=driver.parent if driver.name=="watch-driver" else driver
            exe=root/"flash-helper"/"AAC Flash Helper.exe"
        return [str(exe)]+(["--simulate"] if simulate else ["--supervised-test"] if supervised else [])
    return [sys.executable,str(Path(__file__).resolve().parent/"flash_helper.py")]+(["--simulate"] if simulate else ["--supervised-test"] if supervised else [])
class HelperClient:
    def __init__(self,simulate,progress=lambda s:None,supervised=False):
        if not simulate and not (PUBLIC_PHYSICAL_ENABLED or SUPERVISED_OWNER_ONLY and supervised):raise InstallerError("Public hardware locked")
        self.synthetic=simulate;self.supervised_approved=bool(supervised and SUPERVISED_OWNER_ONLY);self.progress=progress;self.writes_started=False;self.sequence=0
        self.proc=subprocess.Popen(helper_args(simulate,supervised),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,encoding="utf-8",text=True,bufsize=1,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    def call(self,cmd,**args):
        self.sequence+=1;req={"id":self.sequence,"cmd":cmd,"args":args}
        self.proc.stdin.write(json.dumps(req)+"\n");self.proc.stdin.flush()
        while True:
            line=self.proc.stdout.readline()
            if not line:raise InstallerError("Helper stopped; no automatic retry")
            reply=json.loads(line)
            if "progress" in reply:self.progress(reply["progress"]);continue
            if reply.get("id")!=self.sequence or not reply.get("ok"):raise InstallerError(reply.get("error") or reply.get("fatal") or "Helper protocol failed")
            return reply.get("result")
    def ports(self):return self.call("list_ports")
    def port_details(self):return self.call("list_port_details")
    def connect(self,port,confirmed):return Identity(**self.call("connect",port=port,confirmed=confirmed))
    def identify(self):return Identity(**self.call("identify"))
    def read(self,o,n,path):self.call("read",offset=o,size=n,path=str(path))
    def authorize(self,mode,backup,firmware,consent):self.call("authorize",mode=mode,backup=str(backup),firmware=str(firmware) if firmware else None,consent=consent)
    def erase(self):self.writes_started=True;self.call("erase")
    def write_images(self,images):self.call("write_images")
    def verify_clean_image(self,images):self.call("verify_clean_image")
    def write(self,o,path):self.call("write",offset=o,path=str(path))
    def verify_restore(self,path):self.call("verify_restore",path=str(path))
    def reboot(self):
        self.call("reboot");self.close()
    def close(self):
        if self.proc.poll() is None:
            try:self.call("exit")
            finally:
                self.proc.stdin.close()
                self.proc.stdout.close()
                self.proc.wait(timeout=10)

def readonly_ports():
    args=helper_args(False)+["--ports-readonly"]
    p=subprocess.run(args,capture_output=True,text=True,timeout=15,check=False,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if p.returncode!=0 or len(p.stdout)>65536:raise InstallerError("Read-only USB enumeration failed")
    obj=json.loads(p.stdout)
    rows=obj.get("ports",[])
    if not isinstance(rows,list):raise InstallerError("Invalid USB metadata")
    return [r for r in rows if isinstance(r,dict) and isinstance(r.get("device"),str) and type(r.get("vid")) is int and type(r.get("pid")) is int]
