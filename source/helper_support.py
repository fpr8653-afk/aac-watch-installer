# SPDX-License-Identifier: GPL-2.0-or-later
from dataclasses import dataclass
import re
FLASH_SIZE=33554432
class InstallerError(Exception):pass
def require(c,m):
    if not c:raise InstallerError(m)
@dataclass(frozen=True)
class Identity:
    mac:str
    chip:str="ESP32-S3"
    flash_size:int=FLASH_SIZE
    secure_boot:bool=False
    encryption:bool=False
def validate_identity(i):
    require(i.chip=="ESP32-S3" and i.flash_size==FLASH_SIZE and re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",i.mac),"Unverified identity")
    require(not i.secure_boot and not i.encryption,"Secure flash refused")
    return i
