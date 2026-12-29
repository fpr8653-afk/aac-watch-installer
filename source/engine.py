"""AAC Watch Installer engine. Candidate is intentionally physically locked."""
from __future__ import annotations
import hashlib, json, os, re, struct, subprocess, sys, tempfile, uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MODEL = "Waveshare ESP32-S3-Touch-AMOLED-2.06"
FLASH_SIZE = 32 * 1024 * 1024
ESPT_VERSION = "4.14.0"
from release_gate import PUBLIC_PHYSICAL_ENABLED, SUPERVISED_OWNER_ONLY, PHYSICAL_ENABLED as PHYSICAL_RELEASE_VALIDATED, APPROVED_VERSION, APPROVED_IMAGES
ESPT_VERSION="5.7.0"
INSTALL_CONSENT = "ERASE AND INSTALL"
RESTORE_CONSENT = "RESTORE THIS WATCH"
def verify_release_package(pack):
    require(pack.version==APPROVED_VERSION and {i.offset:i.sha256 for i in pack.images}==APPROVED_IMAGES,"Package not compiled-approved")
    require(not PUBLIC_PHYSICAL_ENABLED or pack.release_ready,"Public physical package must also be marked release ready")
    require(not SUPERVISED_OWNER_ONLY or not pack.release_ready,"Supervised candidate must remain explicitly non-release-ready")
EXPECTED = {0: 0x8000, 0x8000: 0x1000, 0x10d000: 0x2000, 0x200000: 0x800000, 0xa00000: 0x200000}

class InstallerError(Exception): pass

def require(condition, message):
    if not condition: raise InstallerError(message)

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def now(): return datetime.now(timezone.utc).isoformat()

def safe_file(root, name):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}",name), "Unsafe firmware filename")
    p=root/name
    require(p.is_file() and not p.is_symlink() and p.resolve().parent == root.resolve(), f"Not a regular package file: {name}")
    return p

def read_json(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 128*1024, "Missing or invalid manifest")
    def no_duplicate(pairs):
        d={}
        for key,value in pairs:
            require(key not in d, f"Duplicate manifest field: {key}")
            d[key]=value
        return d
    try: return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=no_duplicate)
    except (ValueError,OSError) as e: raise InstallerError("Invalid JSON manifest") from e

def partition_table(data):
    entries=[]; checksum=False
    require(len(data)%32 == 0, "Partition table must contain 32-byte entries")
    for pos in range(0,len(data),32):
        e=data[pos:pos+32]
        if e[:2]==b"\xeb\xeb":
            require(e[2:16]==b"\xff"*14 and e[16:]==hashlib.md5(data[:pos]).digest(), "Partition table MD5 invalid")
            require(all(b==255 for b in data[pos+32:]), "Unexpected trailing table data")
            checksum=True; break
        require(e[:2]==b"\xaa\x50", "Invalid partition table entry")
        _, typ,subtype,offset,size,label,flags=struct.unpack("<HBBLL16sL",e)
        require(offset>=0x9000 and offset%4096==0 and size>0 and size%4096==0 and offset+size<=FLASH_SIZE, "Invalid partition range")
        entries.append((typ,subtype,offset,size,flags))
    require(checksum, "Partition table MD5 marker absent")
    sorted_entries=sorted(entries,key=lambda e:e[2])
    require(all(a[2]+a[3]<=b[2] for a,b in zip(sorted_entries,sorted_entries[1:])), "Overlapping partitions")
    require(any(t==1 and s==0 and o==0x10d000 and n==0x2000 for t,s,o,n,f in entries), "OTA metadata layout mismatch")
    require(any(t==0 and o==0x200000 and n==0x800000 for t,s,o,n,f in entries), "Application layout mismatch")
    require(any(t==1 and o==0xa00000 and n==0x200000 for t,s,o,n,f in entries), "Starter board layout mismatch")
    require(all(not (f&1) for t,s,o,n,f in entries), "Encrypted partitions unsupported")
    return entries

@dataclass(frozen=True)
class Image:
    path: Path
    offset: int
    size: int
    sha256: str

@dataclass(frozen=True)
class Package:
    root: Path
    version: str
    release_ready: bool
    images: tuple[Image,...]

def load_package(root):
    root=Path(root).resolve()
    d=read_json(root/"manifest.json")
    require(isinstance(d,dict) and type(d.get("schema")) is int and d["schema"]==1, "Unsupported firmware manifest")
    require(d.get("model")==MODEL and type(d.get("flash_size")) is int and d["flash_size"]==FLASH_SIZE, "Wrong watch or flash capacity")
    require(isinstance(d.get("version"),str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}",d["version"]), "Invalid firmware version")
    require(type(d.get("release_ready")) is bool, "Missing release readiness")
    require(isinstance(d.get("images"),list) and len(d["images"])==len(EXPECTED), "Wrong firmware layout image count")
    images=[]
    for row in d["images"]:
        require(isinstance(row,dict), "Invalid image entry")
        o,n,h=row.get("offset"),row.get("size"),row.get("sha256")
        require(type(o) is int and o in EXPECTED and type(n) is int and 0<n<=EXPECTED[o], "Wrong firmware image offset or size")
        require(isinstance(h,str) and re.fullmatch(r"[0-9a-f]{64}",h), "Invalid SHA256")
        p=safe_file(root,row.get("filename"))
        require(p.stat().st_size==n and sha(p)==h, f"Firmware size/hash mismatch: {p.name}")
        images.append(Image(p,o,n,h))
    require({i.offset for i in images}==set(EXPECTED) and len({i.path for i in images})==len(EXPECTED), "Duplicate/missing images")
    for i in images:
        if i.offset==0x8000: partition_table(i.path.read_bytes())
        if i.offset in (0,0x200000):
            with i.path.open("rb") as f: header=f.read(4)
            require(len(header)==4 and header[0]==0xe9,"Invalid ESP image header")
            if i.offset==0: require(header[2]==2 and header[3]==0x5f,"Bootloader must specify DIO, 80MHz, 32MiB")
    return Package(root,d["version"],d["release_ready"],tuple(sorted(images,key=lambda i:i.offset)))

@dataclass(frozen=True)
class Identity:
    mac: str
    chip: str="ESP32-S3"
    flash_size: int=FLASH_SIZE
    secure_boot: bool=False
    encryption: bool=False

def validate_identity(i):
    require(i.chip=="ESP32-S3" and i.flash_size==FLASH_SIZE and re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",i.mac),"Wrong chip, flash capacity, or unverifiable device identity")
    require(not i.secure_boot and not i.encryption,"Secure boot or flash encryption enabled; refusing backup/install/restore")
    return i

class Installer:
    def __init__(self,backend,model_confirmed,progress=lambda s:None):
        require(model_confirmed,"Confirm the exact printed product model. USB IDs alone cannot establish it.")
        self.backend=backend; self.progress=progress
        require(backend.synthetic or PUBLIC_PHYSICAL_ENABLED or (SUPERVISED_OWNER_ONLY and getattr(backend,"supervised_approved",False)),"Physical operations locked")
        self.identity=validate_identity(backend.identify())
    def same(self):
        require(validate_identity(self.backend.identify())==self.identity,"Different or changed watch detected. Stop.")
    def backup(self, destination):
        self.same()
        dest=Path(destination)
        require(dest.parent.is_dir() and not dest.exists(),"Choose a new backup folder on your local drive")
        dest.mkdir()
        out=dest/"flash.bin"
        self.progress("Reading complete 32 MiB flash twice; retain the USB connection.")
        self.progress({"phase":"backup1"})
        self.backend.read(0,FLASH_SIZE,out)
        require(out.stat().st_size==FLASH_SIZE,"Incomplete first backup read")
        first=sha(out)
        self.same()
        other=dest/"flash-verification.bin"
        self.progress({"phase":"backup2"})
        self.backend.read(0,FLASH_SIZE,other)
        self.progress({"phase":"backup-final"})
        require(other.stat().st_size==FLASH_SIZE and sha(other)==first,"Two independent flash reads differ; backup not verified")
        # Ensure both independent local copies durable before receipt creation.
        for path in (out,other):
            with path.open("r+b") as handle: handle.flush(); os.fsync(handle.fileno())
        self.same()
        d={"schema":1,"model":MODEL,"chip":self.identity.chip,"flash_size":FLASH_SIZE,"mac":self.identity.mac,"filename":"flash.bin","size":FLASH_SIZE,"sha256":first,"verified_two_reads":True,"second_filename":"flash-verification.bin","second_sha256":first,"created":now(),"esptool_version":ESPT_VERSION,"synthetic":self.backend.synthetic}
        with (dest/"backup.json").open("x",encoding="utf-8") as f: json.dump(d,f,indent=2); f.flush(); os.fsync(f.fileno())
        self.progress("Complete backup verified; keep this folder private and do not share it.")
        return dest
    def check_backup(self,dest):
        dest=Path(dest)
        d=read_json(dest/"backup.json")
        require(d.get("schema")==1 and d.get("model")==MODEL and d.get("chip")==self.identity.chip and d.get("mac")==self.identity.mac and d.get("flash_size")==FLASH_SIZE and d.get("size")==FLASH_SIZE and d.get("filename")=="flash.bin" and d.get("verified_two_reads") is True and d.get("synthetic") is self.backend.synthetic,"Backup belongs to another device, incompatible format or not verified")
        p=safe_file(dest,"flash.bin")
        require(p.stat().st_size==FLASH_SIZE and sha(p)==d.get("sha256"),"Backup size/hash mismatch")
        second=safe_file(dest,"flash-verification.bin")
        require(d.get("second_filename")==second.name and d.get("second_sha256")==d.get("sha256") and second.stat().st_size==FLASH_SIZE and sha(second)==d.get("sha256"),"Second independent backup copy invalid")
        return p
    def verify_readback(self,offset,source,expected):
        self.same()
        with tempfile.TemporaryDirectory(prefix="aac-readback-") as td:
            p=Path(td)/"read-back.bin"
            self.backend.read(offset,source.stat().st_size,p)
            require(p.stat().st_size==source.stat().st_size and sha(p)==expected,"Readback verification failed; do not reboot, retain backup")
    def install(self,root,backup,consent):
        require(consent==INSTALL_CONSENT,"Explicit erase/install consent required")
        pack=load_package(root)
        real=not self.backend.synthetic
        if real:verify_release_package(pack)
        require(pack.release_ready or self.backend.synthetic or SUPERVISED_OWNER_ONLY,"Firmware not release-ready: physical installation forbidden")
        require(self.backend.synthetic or PUBLIC_PHYSICAL_ENABLED or (SUPERVISED_OWNER_ONLY and getattr(self.backend,"supervised_approved",False)),"Physical install locked")
        original=self.check_backup(backup)
        # Fresh install requires the backup actually matches the watch immediately before erase.
        self.progress("Verifying current watch against backup before erasing.")
        self.progress({"phase":"preflight"})
        self.verify_readback(0,original,sha(original))
        # Snapshot all images before destructive operations and re-verify immutable staged copies.
        with tempfile.TemporaryDirectory(prefix="aac-install-stage-") as td:
            import shutil
            stage=Path(td)
            for image in pack.images: shutil.copyfile(image.path,stage/image.path.name)
            shutil.copyfile(pack.root/"manifest.json",stage/"manifest.json")
            staged=load_package(stage)
            require(staged.version==pack.version and staged.release_ready==pack.release_ready and [(i.offset,i.sha256) for i in staged.images]==[(i.offset,i.sha256) for i in pack.images],"Firmware changed during staging")
            if real:verify_release_package(staged)
            self.same(); self.progress({"phase":"authorize"})
            if hasattr(self.backend,"authorize"):self.backend.authorize("install",backup,stage,consent)
            self.progress({"phase":"erase"}); self.progress("Erasing previous layout. DO NOT DISCONNECT.")
            self.backend.erase()
            self.progress({"phase":"write"})
            if hasattr(self.backend,"write_images"):
                self.same(); self.progress("Writing reviewed clean image set. DO NOT DISCONNECT.")
                self.backend.write_images(staged.images)
                self.progress({"phase":"verify"}); self.backend.verify_clean_image(staged.images)
            else:
                for image in staged.images:
                    self.same(); self.progress(f"Writing {image.path.name}; do not disconnect.")
                    self.backend.write(image.offset,image.path)
                    self.verify_readback(image.offset,image.path,image.sha256)
            self.progress({"phase":"reboot"}); self.same(); self.progress("All firmware images read back correctly. Rebooting.")
            self.backend.reboot()
        self.progress("Write/verify/reboot command completed. Confirm watch display and communication manually.")
    def restore(self,backup,consent):
        require(consent==RESTORE_CONSENT,"Explicit restore consent required")
        self.progress({"phase":"restore-prepare"}); original=self.check_backup(backup)
        with tempfile.TemporaryDirectory(prefix="aac-restore-stage-") as td:
            import shutil
            staged=Path(td)/"flash.bin"; expected=sha(original); shutil.copyfile(original,staged)
            require(staged.stat().st_size==FLASH_SIZE and sha(staged)==expected,"Backup changed during restore staging")
            self.same(); self.progress("Restoring exactly this watch's verified full backup. DO NOT DISCONNECT.")
            if hasattr(self.backend,"authorize"):self.backend.authorize("restore",backup,None,consent)
            self.progress({"phase":"erase"}); self.backend.erase(); self.same()
            self.progress({"phase":"write"}); self.backend.write(0,staged)
            self.progress({"phase":"restore-read"}); self.verify_readback(0,staged,expected)
            self.progress({"phase":"verify"})
            if hasattr(self.backend,"verify_restore"):self.backend.verify_restore(staged)
            self.progress({"phase":"reboot"}); self.same(); self.backend.reboot()
        self.progress("Restored full 32 MiB backup; verified byte-for-byte. Confirm watch manually.")

class MockWatch:
    synthetic=True
    def __init__(self):
        self.memory=bytearray(b"\xff")*FLASH_SIZE
        self.memory[:16]=b"SYNTHETIC WATCH!"
        self.identity=Identity("02:00:00:00:00:01")
        self.events=[]; self.corrupt_read=False
    def identify(self): self.events.append("identify"); return self.identity
    def read(self,offset,size,target):
        self.events.append("read")
        data=self.memory[offset:offset+size]
        if self.corrupt_read: data[0]^=1
        Path(target).write_bytes(data)
    def erase(self): self.events.append("erase"); self.memory[:]=b"\xff"*FLASH_SIZE
    def write(self,offset,source):
        self.events.append("write"); data=Path(source).read_bytes(); self.memory[offset:offset+len(data)]=data
    def reboot(self): self.events.append("reboot")

def synthetic_package(root):
    """Explicitly synthetic data for a safe wizard demonstration, never real firmware."""
    root=Path(root); root.mkdir()
    table=b""
    for typ,sub,off,n in [(1,0,0x10d000,0x2000),(0,0x10,0x200000,0x800000),(1,0x82,0xa00000,0x200000)]:
        table+=struct.pack("<HBBLL16sL",0x50aa,typ,sub,off,n,b"synthetic",0)
    table+=b"\xeb\xeb"+b"\xff"*14+hashlib.md5(table).digest()
    payloads={0:b"\xe9\x01\x02\x5f"+b"FAKE"*10,0x8000:table,0x10d000:b"OTA DEMO",0x200000:b"\xe9\x01\x02\x5f"+b"DEMO APP",0xa00000:b"DEMO BOARD"}
    rows=[]
    for offset,data in payloads.items():
        p=root/f"synthetic-{offset:x}.bin"; p.write_bytes(data)
        rows.append({"offset":offset,"filename":p.name,"size":len(data),"sha256":sha(p)})
    (root/"manifest.json").write_text(json.dumps({"schema":1,"model":MODEL,"version":"DEMO-ONLY","flash_size":FLASH_SIZE,"release_ready":False,"images":rows}),encoding="utf-8")
    return root
