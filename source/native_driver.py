"""Local native Mac UI driver. stdout NDJSON only; no shell execution."""
from pathlib import Path
import sys,json,tempfile,argparse,uuid,os
from engine import Installer,MockWatch,load_package,verify_release_package,synthetic_package,INSTALL_CONSENT,RESTORE_CONSENT,sha
from helper_client import HelperClient,readonly_ports
from progress_model import Estimator
from release_gate import SUPERVISED_OWNER_ONLY, PUBLIC_PHYSICAL_ENABLED
def emit(**obj):print(json.dumps(obj),flush=True)
def root_path():
    if getattr(sys,"frozen",False):
        p=Path(sys.executable).resolve().parent
        if sys.platform=="darwin" and p.name=="MacOS" and p.parent.name=="Contents" and p.parent.parent.name=="AAC Watch Driver.app" and p.parents[2].name=="Helpers" and p.parents[3].name=="Contents" and p.parents[4].suffix==".app":
            return p.parents[3]/"Resources"
        if sys.platform=="darwin":
            raise RuntimeError("Driver must run inside signed installer bundle")
        return p.parent if p.name=="watch-driver" else p
    return Path(__file__).resolve().parent
def verified_local_backup(folder):
    from engine import read_json,safe_file,MODEL,FLASH_SIZE,require
    b=Path(folder);r=read_json(b/"backup.json")
    require(r.get("schema")==1 and r.get("model")==MODEL and r.get("chip")=="ESP32-S3" and r.get("flash_size")==FLASH_SIZE and r.get("synthetic") is False and r.get("verified_two_reads") is True and r.get("filename")=="flash.bin" and r.get("second_filename")=="flash-verification.bin" and r.get("size")==FLASH_SIZE,"Unverified backup receipt")
    a1=safe_file(b,"flash.bin");a2=safe_file(b,"flash-verification.bin")
    h=sha(a1)
    require(a1.stat().st_size==a2.stat().st_size==FLASH_SIZE and h==sha(a2)==r.get("sha256")==r.get("second_sha256"),"Two full backup copies do not match")
    return b,h
def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["ports","check","demo","verify-backup","backup","guided-install","guided-restore","replay-success","replay-failure"])
    p.add_argument("--port");p.add_argument("--backup");p.add_argument("--owner-confirmed",action="store_true");p.add_argument("--model-confirmed",action="store_true");p.add_argument("--yes",action="store_true")
    a=p.parse_args(); root=root_path(); est=Estimator()
    def snapshot():
        return dict(operation=est.operation,phase=est.phase,bytes_done=est.done,bytes_total=getattr(est,"total",0),eta=est.eta(),percent=min(99,int(est.percent)),progress=est.status())
    def progress(m):
        if isinstance(m,dict):
            if "phase" in m:est.set_phase(m["phase"])
            if "bytes_done" in m:est.transfer(m["bytes_done"],m["bytes_total"])
        else:emit(status=str(m))
        emit(**snapshot())
    def done(message,terminal=True,**extra):
        est.finish(True);emit(operation=est.operation,phase=est.phase,bytes_done=est.done,bytes_total=getattr(est,"total",0),eta="complete",percent=100,progress=est.status(),status=message,verified=True,terminal=terminal,**extra)
    try:
        if a.action=="ports":
            emit(ports=readonly_ports(),status="Read-only USB metadata. Generic USB ID does not identify the product.",verified=True,terminal=True)
            return 0
        if a.action=="check":
            est.start("package");pkg=load_package(root/"firmware");verify_release_package(pkg)
            done("Exact firmware package verified. "+("Physical release compiled approved." if PUBLIC_PHYSICAL_ENABLED and pkg.release_ready else "Public release disabled."),version=pkg.version,physical_enabled=PUBLIC_PHYSICAL_ENABLED and pkg.release_ready);return 0
        if a.action=="verify-backup":
            b,h=verified_local_backup(a.backup)
            emit(backup=str(b),backup_sha256=h,backup_verified=True,status="Both approved 32 MiB backup files verified offline. Same-device validation required on reconnect.",verified=True,terminal=True)
            return 0
        if a.action=="demo":
            est.start("guided-install")
            with tempfile.TemporaryDirectory(prefix="aac-native-demo-") as temp:
                d=Path(temp);fw=synthetic_package(d/"firmware");i=Installer(MockWatch(),True,progress)
                progress({"phase":"detect"});b=i.backup(d/"backup");i.install(fw,b,INSTALL_CONSENT)
                done("SIMULATION: dual backup and install verified. No real device touched.",terminal=False)
                est.start("restore");i.restore(b,RESTORE_CONSENT);done("SIMULATION: restore verified. No real device touched.")
            return 0
        if a.action in ("replay-success","replay-failure"):
            import time
            est.start("restore")
            emit(status="SIMULATION REPLAY: no hardware or serial access.")
            progress({"phase":"restore-prepare"});time.sleep(1)
            progress({"phase":"write"});time.sleep(1)
            # Exercise independent stderr drain, including a burst larger than a pipe.
            sys.stderr.write("SIMULATED DIAGNOSTIC\n"*5000);sys.stderr.flush()
            progress({"phase":"restore-read"})
            for i in (1,4,8,12,16,20,24,28,32):
                time.sleep(1.15)
                # Deliberately split one valid Unicode NDJSON record across writes.
                est.transfer(i*1024*1024,32*1024*1024)
                obj=snapshot();obj["status"]="SIMULATION REPLAY: readback – no physical device."
                line=json.dumps(obj,ensure_ascii=False).encode("utf-8")+b"\n"
                if i==4:
                    j=line.index("–".encode("utf-8"))+1
                    sys.stdout.buffer.write(line[:j]);sys.stdout.buffer.flush();time.sleep(.3)
                    sys.stdout.buffer.write(line[j:]);sys.stdout.buffer.flush()
                else:sys.stdout.buffer.write(line);sys.stdout.buffer.flush()
                if i==16 and a.action=="replay-failure":
                    est.finish(False);emit(error="Simulated verification mismatch",status="SIMULATION stopped; no hardware touched.",terminal=True,verified=False,percent=int(est.percent));return 2
            progress({"phase":"verify"});time.sleep(1)
            progress({"phase":"reboot"});time.sleep(1)
            # Deliberately emit premature 100 before exit; UI must only show 99.
            done("SIMULATION REPLAY: restored image verified; no physical device.")
            time.sleep(2)
            return 0
        # Compiled release and manifest readiness must BOTH be approved.
        # No fallback to owner mode in public source.
        if not PUBLIC_PHYSICAL_ENABLED or SUPERVISED_OWNER_ONLY:raise RuntimeError("Physical public release locked")
        if not (a.owner_confirmed and a.model_confirmed and a.yes):raise RuntimeError("Explicit owner/model/Yes approval required")
        if a.action in ("restore","guided-restore"):
            approved_backup,_=verified_local_backup(a.backup)
        rows=readonly_ports()
        if a.port not in [r["device"] for r in rows if r["vid"]==0x303a and r["pid"]==0x1001]:raise RuntimeError("Selected compatible USB port unavailable")
        package=load_package(root/"firmware");verify_release_package(package)
        if not package.release_ready:raise RuntimeError("Manifest not release ready")
        est.start("guided-install" if a.action=="guided-install" else "guided-restore" if a.action=="guided-restore" else a.action)
        h=HelperClient(False,progress,supervised=False);i=None;connected=False
        try:
            progress({"phase":"detect"});h.connect(a.port,True);connected=True;i=Installer(h,True,progress)
            if a.action in ("backup","guided-install"):
                parent=Path.home()/"Library/Application Support/AAC Watch Backups"
                parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                if parent.is_symlink() or not parent.is_dir():raise RuntimeError("Backup directory is not a local directory")
                if __import__("shutil").disk_usage(parent).free < 256*1024*1024:raise RuntimeError("Insufficient free local space for two complete backups and verification")
                b=i.backup(parent/("AAC-Watch-Backup-"+uuid.uuid4().hex[:12]))
                emit(backup=str(b),backup_sha256=sha(b/"flash.bin"),backup_verified=True,status="Two exact full backups saved. Keep them private.")
                if a.action=="guided-install":
                    i.install(root/"firmware",b,INSTALL_CONSENT);done("Firmware verified and rebooted. Confirm communication manually; original backup retained.")
                else:
                    h.reboot();done("Two verified complete backups saved; original watch rebooted without write.",backup=str(b),backup_sha256=sha(b/"flash.bin"),backup_verified=True)
            elif a.action in ("restore","guided-restore"):
                i.restore(approved_backup,RESTORE_CONSENT);done("Original backup restored and verified, confirm watch manually.")
            else:raise RuntimeError("Unsupported physical operation")
        finally:
            if h.proc.poll() is None:
                if connected and not h.writes_started:
                    try:h.reboot()
                    except Exception:pass
                if h.proc.poll() is None:h.close()
        return 0
    except Exception as e:
        est.finish(False);emit(error=str(e),percent=int(est.percent),progress=est.status(),status="Stopped. No automatic erase, retry or reboot after a partial write.",terminal=True,verified=False)
        return 1
if __name__=="__main__":raise SystemExit(main())

