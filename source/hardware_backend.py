# SPDX-License-Identifier: GPL-2.0-or-later
"""GPL-2.0-or-later hardware helper component.
Not for public release; no auto-connect or writes. Keep one serial session open."""
import hashlib, re
from pathlib import Path
from helper_support import Identity, FLASH_SIZE, require, validate_identity, InstallerError
from release_gate import PHYSICAL_ENABLED

OWNER_ESPT_VERSION="5.7.0"
# Proven exact flash JEDEC ID for the tested 32 MiB owner hardware only.
TESTED_FLASH_ID=0x1940c8
SECTOR_CHUNK=65536
class OwnerEspTool:
    synthetic=False
    owner_test=True
    def __init__(self,port,confirmed_owner,model_confirmed,progress=lambda s:None,api=None):
        require(PHYSICAL_ENABLED,"Physical operations locked")
        require(confirmed_owner is True and model_confirmed is True,"Explicit consent and exact model confirmation required")
        require(isinstance(port,str) and (re.fullmatch(r"COM[1-9][0-9]*",port,re.I) or re.fullmatch(r"/dev/(?:cu|tty)\.[A-Za-z0-9_.-]+",port) or re.fullmatch(r"/dev/tty(?:USB|ACM)[0-9]+",port)),"Choose an exact serial port")
        if api is None:
            import esptool as api
        require(api.__version__==OWNER_ESPT_VERSION,"Owner candidate requires exact esptool 5.7.0")
        self.api=api; self.progress=progress; self.esp=None; self.initial=None; self.writes_started=False
        try:
            esp=api.detect_chip(port.upper() if port.upper().startswith("COM") else port,connect_attempts=4)
            self.esp=esp
            require(esp.CHIP_NAME=="ESP32-S3","Wrong device chip")
            mac=self._mac(esp)
            security=esp.get_security_info()
            require(security.get("flags")==0 and security.get("flash_crypt_cnt")==0 and security.get("chip_id")==9,"Unexpected security state")
            require(not esp.get_flash_encryption_enabled() and not esp.get_secure_boot_enabled(),"Encryption or secure boot detected; stop")
            esp=api.run_stub(esp); self.esp=esp
            api.attach_flash(esp)
            require(esp.flash_id()&0xffffff == TESTED_FLASH_ID,"Unverified flash JEDEC ID; this test candidate only supports the exact tested 32 MiB part")
            esp.flash_set_parameters(FLASH_SIZE)
            require(self._mac(esp)==mac,"Identity changed after connecting")
            self.initial=validate_identity(Identity(mac))
            self.progress("Exact ESP32-S3 and tested 32 MiB flash detected; serial session retained.")
        except BaseException:
            self.close(); raise
    @staticmethod
    def _mac(esp):
        raw=esp.read_mac()
        require(isinstance(raw,(list,tuple,bytes)) and len(raw)==6 and all(isinstance(b,int) and 0<=b<=255 for b in raw),"Cannot verify device MAC")
        return ":".join(f"{b:02x}" for b in raw)
    def identify(self):
        esp=self.esp
        require(esp is not None and self.initial is not None,"Watch session closed; reconnect and verify again")
        require(esp.CHIP_NAME=="ESP32-S3" and self._mac(esp)==self.initial.mac and esp.flash_id()&0xffffff==TESTED_FLASH_ID,"Watch identity or flash changed")
        require(not esp.get_flash_encryption_enabled() and not esp.get_secure_boot_enabled(),"Device security changed")
        return self.initial
    def close(self):
        if self.esp is not None:
            try:self.esp._port.close()
            finally:self.esp=None
    def read(self,offset,size,target):
        self.identify()
        require(type(offset) is int and type(size) is int and 0<=offset<FLASH_SIZE and 0<size<=FLASH_SIZE-offset,"Read range invalid")
        md5=hashlib.md5()
        p=Path(target)
        with p.open("xb") as f:
            for pos in range(0,size,SECTOR_CHUNK):
                amount=min(SECTOR_CHUNK,size-pos); data=self.esp.read_flash(offset+pos,amount)
                require(len(data)==amount,"Incomplete watch flash read; backup cannot be used")
                f.write(data);md5.update(data)
                if (pos+amount)%(1024*1024)==0 or pos+amount==size:
                    self.progress({"bytes_done":pos+amount,"bytes_total":size})
        self.identify()
        self.check_md5(offset,size,md5.hexdigest())
    def check_md5(self,offset,size,expected):
        self.identify()
        actual=self.esp.flash_md5sum(offset,size)
        if isinstance(actual,bytes):actual=actual.hex() if len(actual)==16 else actual.decode("ascii")
        require(isinstance(actual,str) and actual.lower()==expected.lower(),"Device MD5 verification failed")
    def erase(self):
        self.identify(); self.writes_started=True; self.api.erase_flash(self.esp)
    def write_images(self,images):
        self.identify()
        pairs=[(i.offset,i.path.read_bytes()) for i in images]
        self.api.write_flash(self.esp,pairs,flash_freq="keep",flash_mode="keep",flash_size="keep",compress=True,no_progress=True)
    def write(self,offset,source):
        self.identify()
        self.api.write_flash(self.esp,[(offset,Path(source).read_bytes())],flash_freq="keep",flash_mode="keep",flash_size="keep",compress=True,no_progress=True)
    def verify_clean_image(self,images):
        expected=bytearray(b"\xff")*FLASH_SIZE
        for i in images:
            data=i.path.read_bytes()
            require(len(data)==i.size and hashlib.sha256(data).hexdigest()==i.sha256,"Firmware changed during installation; stop")
            self.check_md5(i.offset,i.size,hashlib.md5(data).hexdigest())
            expected[i.offset:i.offset+len(data)]=data
        self.check_md5(0,FLASH_SIZE,hashlib.md5(expected).hexdigest())
        self.progress("All five payload MD5s and entire 32 MiB clean-image MD5 verified.")
    def reboot(self):
        self.identify()
        try:self.esp.hard_reset()
        finally:self.close()
