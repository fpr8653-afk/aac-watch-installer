"""Guided workflow logic. No physical operations unless caller supplies verified backend and Yes."""
from pathlib import Path
from engine import InstallerError, INSTALL_CONSENT, RESTORE_CONSENT
VID=0x303a;PID=0x1001
def select_supported_port(rows,selected=""):
    candidates=sorted({r["device"] for r in rows if isinstance(r,dict) and r.get("vid")==VID and r.get("pid")==PID and isinstance(r.get("device"),str) and r["device"]})
    return candidates, selected if selected in candidates else candidates[0] if len(candidates)==1 else ""
def run_install(make_engine,parent,firmware,approved,model_confirmed,owner_confirmed,remember_engine,remember_backup,progress):
    if approved is not True or model_confirmed is not True or owner_confirmed is not True:raise InstallerError("Explicit owner, model and Yes confirmation required")
    import uuid
    parent=Path(parent)
    if not parent.exists():parent.mkdir(parents=True,exist_ok=False)
    progress({"phase":"detect"})
    engine=make_engine();remember_engine(engine)
    backup=engine.backup(parent/("AAC-Watch-Backup-"+uuid.uuid4().hex[:12]));remember_backup(backup)
    engine.install(firmware,backup,INSTALL_CONSENT)
    return backup
def run_restore(make_engine,backup,approved,model_confirmed,owner_confirmed,remember_engine,progress):
    if approved is not True or model_confirmed is not True or owner_confirmed is not True:raise InstallerError("Explicit owner, model and Yes confirmation required")
    progress({"phase":"detect"})
    engine=make_engine();remember_engine(engine)
    engine.restore(backup,RESTORE_CONSENT)
