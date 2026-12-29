# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate local flash helper with explicit protocol and independent destructive gate."""
import sys,json,contextlib,hashlib,struct,argparse
from pathlib import Path
from dataclasses import asdict
from helper_support import FLASH_SIZE,Identity,require
from release_gate import PUBLIC_PHYSICAL_ENABLED,SUPERVISED_OWNER_ONLY,APPROVED_VERSION,APPROVED_IMAGES
MODEL="Waveshare ESP32-S3-Touch-AMOLED-2.06"
OUT=sys.stdout
def emit(d):
    OUT.write(json.dumps(d,separators=(",",":"))+"\n");OUT.flush()
def progress(t):emit({"progress":t})
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
class Memory:
    writes_started=False
    def __init__(self):
        self.data=bytearray(b"\xff")*FLASH_SIZE;self.data[:8]=b"DEMOONLY";self.id=Identity("02:00:00:00:00:42")
    def identify(self):return self.id
    def read(self,o,n,p):
        with Path(p).open("xb") as f:
            for pos in range(0,n,65536):
                end=min(pos+65536,n); f.write(self.data[o+pos:o+end])
                if end%(1024*1024)==0 or end==n:progress({"bytes_done":end,"bytes_total":n})
    def check_md5(self,o,n,md5):require(hashlib.md5(self.data[o:o+n]).hexdigest()==md5,"Mock readback failed")
    def erase(self):self.writes_started=True;self.data[:]=b"\xff"*FLASH_SIZE
    def write(self,o,p):
        d=Path(p).read_bytes();self.data[o:o+len(d)]=d
    def write_images(self,imgs):
        for i in imgs:self.write(i.offset,i.path)
    def verify_clean_image(self,imgs):
        expected=bytearray(b"\xff")*FLASH_SIZE
        for i in imgs:
            b=i.path.read_bytes();expected[i.offset:i.offset+len(b)]=b
        self.check_md5(0,FLASH_SIZE,hashlib.md5(expected).hexdigest())
    def reboot(self):pass
    def close(self):pass
class Img:
    def __init__(self,path,o,n,h):self.path=Path(path);self.offset=o;self.size=n;self.sha256=h
def check_backup(backend,folder,simulate):
    folder=Path(folder); d=json.loads((folder/"backup.json").read_text())
    p=folder/"flash.bin";q=folder/"flash-verification.bin"
    expect=d.get("sha256")
    require(d.get("schema")==1 and d.get("model")==MODEL and d.get("flash_size")==FLASH_SIZE and d.get("mac")==backend.identify().mac and d.get("synthetic") is simulate and d.get("verified_two_reads") is True and d.get("second_sha256")==expect,"Backup receipt or identity mismatch")
    require(all(f.is_file() and not f.is_symlink() and f.stat().st_size==FLASH_SIZE and digest(f)==expect for f in (p,q)),"Two independent full backup files required")
    return p,expect
def check_images(folder,simulate):
    folder=Path(folder);m=json.loads((folder/"manifest.json").read_text())
    require(m.get("model")==MODEL and m.get("flash_size")==FLASH_SIZE and m.get("schema")==1,"Wrong firmware manifest")
    expected={0:0x8000,0x8000:0x1000,0x10d000:0x2000,0x200000:0x800000,0xa00000:0x200000}
    images=[]
    for row in m["images"]:
        name=row["filename"];o=row["offset"];n=row["size"];h=row["sha256"]
        require(Path(name).name==name and type(o) is int and o in expected and type(n) is int and 0<n<=expected[o],"Wrong image path or offset")
        p=folder/name;require(p.is_file() and not p.is_symlink() and p.stat().st_size==n and digest(p)==h,"Firmware digest mismatch")
        images.append(Img(p,o,n,h))
    require(len(images)==5 and {i.offset for i in images}==set(expected),"Wrong image layout")
    require(simulate or ((m.get("release_ready") is True if PUBLIC_PHYSICAL_ENABLED else SUPERVISED_OWNER_ONLY and m.get("release_ready") is False) and m.get("version")==APPROVED_VERSION and {i.offset:i.sha256 for i in images}==APPROVED_IMAGES),"Firmware not exact approved physical release")
    return sorted(images,key=lambda i:i.offset)
def main():
    a=argparse.ArgumentParser();a.add_argument("--simulate",action="store_true");a.add_argument("--supervised-test",action="store_true");a.add_argument("--diagnose",action="store_true");a.add_argument("--ports-readonly",action="store_true");opts=a.parse_args()
    if opts.ports_readonly:
        # OS enumeration only. Never open a port, reset, or load esptool here.
        from serial.tools import list_ports
        rows=[{"device":p.device,"vid":p.vid,"pid":p.pid} for p in list_ports.comports() if p.vid==0x303a and p.pid==0x1001]
        emit({"ports":rows,"physical_enabled":False,"device_session":False})
        return 0
    if opts.diagnose:
        import esptool,serial,importlib.resources
        resources=importlib.resources.files("esptool")/"targets"/"stub_flasher"
        emit({"esptool":esptool.__version__,"serial":serial.VERSION,"esp32s3_stub_v1":(resources/"1"/"esp32s3.json").is_file(),"esp32s3_stub_v2":(resources/"2"/"esp32s3.json").is_file(),"public_enabled":PUBLIC_PHYSICAL_ENABLED,"supervised":SUPERVISED_OWNER_ONLY})
        return 0
    if not opts.simulate and (opts.supervised_test and not SUPERVISED_OWNER_ONLY or not (PUBLIC_PHYSICAL_ENABLED or SUPERVISED_OWNER_ONLY and opts.supervised_test)):
        emit({"fatal":"Physical helper is release-locked or invalid supervised mode"});return 3
    backend=None;permit=None;erased=False;verified=False;wrote=False
    for line in sys.stdin:
        ident=None
        try:
            require(len(line)<128000,"Oversized request")
            r=json.loads(line);ident=r["id"];c=r["cmd"];p=r.get("args",{})
            result=None
            with contextlib.redirect_stdout(sys.stderr):
                if c=="list_port_details":
                    if opts.simulate:result=[{"device":"SIMULATED","vid":0x303a,"pid":0x1001}]
                    else:
                        from serial.tools import list_ports
                        result=[{"device":i.device,"vid":i.vid,"pid":i.pid} for i in list_ports.comports()]
                elif c=="list_ports":
                    if opts.simulate:result=["SIMULATED"]
                    else:
                        from serial.tools import list_ports
                        result=[i.device for i in list_ports.comports()]
                elif c=="connect":
                    require(backend is None and p.get("confirmed") is True,"Confirm exact model before connect")
                    if opts.simulate:backend=Memory()
                    else:
                        # Independent, read-only OS metadata check before opening the serial port.
                        # Generic VID/PID is not model proof; explicit model/owner consent remains required.
                        from serial.tools import list_ports
                        requested=p.get("port")
                        require(isinstance(requested,str) and bool(requested) and any(
                            row.device==requested and row.vid==0x303a and row.pid==0x1001
                            for row in list_ports.comports()), "Selected compatible USB port unavailable")
                        from hardware_backend import OwnerEspTool
                        backend=OwnerEspTool(requested,True,True,progress)
                    result=asdict(backend.identify())
                elif c=="exit":
                    if backend:backend.close()
                    emit({"id":ident,"ok":True,"result":None});return 0
                else:
                    require(backend is not None,"No device session")
                    if c=="identify":result=asdict(backend.identify())
                    elif c=="read":
                        o=p["offset"];n=p["size"];require(type(o)is int and type(n)is int and 0<=o<FLASH_SIZE and 0<n<=FLASH_SIZE-o,"Read range")
                        backend.read(o,n,Path(p["path"]))
                    elif c=="authorize":
                        require(not erased and permit is None,"Already authorized")
                        mode=p["mode"];require(mode in ("install","restore") and p["consent"]==("ERASE AND INSTALL" if mode=="install" else "RESTORE THIS WATCH"),"Explicit destructive consent missing")
                        original,h=check_backup(backend,p["backup"],opts.simulate)
                        if mode=="install":
                            imgs=check_images(p["firmware"],opts.simulate)
                            backend.check_md5(0,FLASH_SIZE,hashlib.md5(original.read_bytes()).hexdigest())
                            permit=(mode,imgs,None,h)
                        else:permit=(mode,None,original,h)
                    elif c=="erase":
                        require(permit is not None and not erased,"No fresh authorization")
                        erased=True;backend.erase()
                    elif c=="write_images":
                        require(erased and not wrote and permit and permit[0]=="install","No authorized install")
                        imgs=permit[1]
                        require(all(digest(i.path)==i.sha256 for i in imgs),"Firmware changed after authorization")
                        wrote=True;backend.write_images(imgs)
                    elif c=="verify_clean_image":
                        require(wrote and permit and permit[0]=="install","No installed image")
                        backend.verify_clean_image(permit[1]);verified=True
                    elif c=="write":
                        require(erased and not wrote and permit and permit[0]=="restore" and p["offset"]==0,"No authorized restore")
                        staged=Path(p["path"]);require(staged.is_file() and staged.stat().st_size==FLASH_SIZE and digest(staged)==permit[3],"Restore data changed")
                        wrote=True;backend.write(0,staged)
                        backend.check_md5(0,FLASH_SIZE,hashlib.md5(staged.read_bytes()).hexdigest())
                    elif c=="verify_restore":
                        require(wrote and permit and permit[0]=="restore","No restored image")
                        staged=Path(p["path"]);require(staged.stat().st_size==FLASH_SIZE and digest(staged)==permit[3],"Restore data changed")
                        backend.check_md5(0,FLASH_SIZE,hashlib.md5(staged.read_bytes()).hexdigest())
                        # GUI has additionally independently read and compared full SHA.
                        verified=True
                    elif c=="reboot":
                        require(not erased or verified,"Incomplete flash cannot reboot")
                        backend.reboot();backend=None
                    else:raise ValueError("Unsupported command")
            emit({"id":ident,"ok":True,"result":result})
        except Exception as e:
            emit({"id":ident,"ok":False,"error":str(e)})
    if backend:backend.close()
    return 0
if __name__=="__main__":raise SystemExit(main())
