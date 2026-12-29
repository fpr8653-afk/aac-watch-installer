"""Progress estimator for Tk installers. Percentages are milestone weights, not promises."""
from time import monotonic
import math
MIB=1024*1024
FLASH=32*MIB
PLANS={
 "package":[("package",0,99,0)],
 "connect":[("detect",0,99,0)],
 "disconnect":[("reboot",0,99,0)],
 "backup":[("backup1",0,46,FLASH),("backup2",46,92,FLASH),("backup-final",92,99,0)],
 "install":[("preflight",0,45,FLASH),("authorize",45,49,0),("erase",49,54,0),("write",54,83,0),("verify",83,97,0),("reboot",97,99,0)],
 "restore":[("restore-prepare",0,8,0),("erase",8,13,0),("write",13,54,0),("restore-read",54,96,FLASH),("verify",96,98,0),("reboot",98,99,0)],
 "guided-install":[("detect",0,3,0),("backup1",3,26,FLASH),("backup2",26,49,FLASH),("backup-final",49,52,0),("preflight",52,74,FLASH),("authorize",74,77,0),("erase",77,80,0),("write",80,90,0),("verify",90,98,0),("reboot",98,99,0)],
 "guided-restore":[("detect",0,3,0),("restore-prepare",3,10,0),("erase",10,15,0),("write",15,54,0),("restore-read",54,96,FLASH),("verify",96,98,0),("reboot",98,99,0)]
}
# Approximate seconds, based on the actual supervised 0.2.2 owner hardware trial.
# No inferred throughput enters progress percentages. These ranges are advisory.
TYPICAL={
 "backup1":(120,150),"backup2":(120,150),"backup-final":(30,45),
 "preflight":(150,175),"authorize":(5,10),"erase":(10,20),
 "verify":(30,50),"reboot":(5,10),"restore-prepare":(10,20),
 "restore-read":(120,180),"detect":(5,15)
}
def phase_time(operation,phase):
    if phase=="write":return (180,240) if "restore" in operation else (60,75)
    return TYPICAL.get(phase)
def fmt_range(low,high):
    low=max(1,math.ceil(low/60));high=max(low,math.ceil(high/60))
    return f"about {low}-{high} min" if low!=high else f"about {low} min"
LABEL={"package":"Checking package","detect":"Detecting device","backup1":"Backup read 1 of 2","backup2":"Backup read 2 of 2","backup-final":"Comparing and saving backups","preflight":"Checking current watch against verified backup","authorize":"Validating consent and package","erase":"Erasing flash","write":"Writing flash","verify":"Verifying written image","restore-prepare":"Checking both backup copies and staging restore","restore-read":"Reading back full restored flash","reboot":"Rebooting and releasing connection"}
class Estimator:
    def __init__(self,clock=monotonic):
        self.clock=clock;self.operation=None;self.percent=0;self.phase=None;self.index=-1;self.failed=False;self.completed=False;self.samples=[];self.done=0
    def start(self,operation):
        self.operation=operation;self.plan=PLANS[operation];self.percent=0;self.phase=None;self.index=-1;self.failed=False;self.completed=False;self.samples=[];self.done=0
        self.started=self.clock()
        self.set_phase(self.plan[0][0])
    def set_phase(self,phase):
        i=next((i for i,row in enumerate(self.plan) if row[0]==phase),None)
        if self.completed or self.failed or i is None or i<self.index:return
        if i==self.index:return
        self.index=i; self.phase=phase;_,lo,hi,total=self.plan[i];self.percent=max(self.percent,lo);self.done=0;self.total=total;self.phase_started=self.clock();self.samples=[(self.phase_started,0)]
    def transfer(self,done,total):
        if self.completed or self.failed or self.index<0 or self.total<=0 or total!=self.total or type(done)is not int or not self.done<=done<=total:return
        if done==self.done:return
        self.done=done;self.samples.append((self.clock(),done))
        _,lo,hi,_=self.plan[self.index]
        self.percent=max(self.percent,min(99,lo+(hi-lo)*done/total))
    def eta(self):
        if self.completed:return "complete"
        if self.failed:return "stopped"
        if self.index<0:return "unknown"
        phase_name,_,_,byte_total=self.plan[self.index]
        current=phase_time(self.operation,phase_name)
        remaining=self.plan[self.index+1:]
        later=[phase_time(self.operation,row[0]) for row in remaining]
        if current is None or any(v is None for v in later):return "unknown during this phase"
        elapsed=max(0,self.clock()-self.phase_started)
        measured=False
        # Measured rate, derived from >=3 MiB and two seconds of actual progress.
        if byte_total and len(self.samples)>=4 and self.done<self.total:
            t0,b0=self.samples[0];t1,b1=self.samples[-1]
            if self.clock()-t1>12:return "waiting for transfer; ETA temporarily unknown"
            if t1-t0>=2 and b1-b0>=3*MIB:
                rate=(b1-b0)/(t1-t0)
                read_remaining=(self.total-self.done+sum(row[3] for row in remaining))/rate
                silent=[phase_time(self.operation,row[0]) for row in remaining if not row[3]]
                low=read_remaining+sum(a for a,b in silent)
                high=read_remaining+sum(b for a,b in silent)
                return fmt_range(low,high)+" overall (measured read + typical other phases; varies)"
        if elapsed>current[1]+15 or byte_total and self.done>=self.total:
            return "waiting for phase verification; ETA uncertain"
        low=max(0,current[0]-elapsed)+sum(a for a,b in later)
        high=max(0,current[1]-elapsed)+sum(b for a,b in later)
        return fmt_range(low,high)+" overall (typical on tested watch; varies)"
    def finish(self,ok):
        if ok:self.percent=100;self.completed=True
        else:self.failed=True
    def status(self):
        if self.operation is None:return "No operation running"
        title=self.operation.replace("-"," ").capitalize()
        if self.completed:return f"{title}: 100% (operation verified)"
        if self.failed:return f"{title}: stopped near {int(self.percent)}%; not completed"
        phase=LABEL.get(self.phase,"Preparing")
        transfer=f" | {self.done/MIB:.1f}/{self.total/MIB:.1f} MiB" if self.total else ""
        return f"{title}: ~{int(self.percent)}% | {phase}{transfer} | Rough ETA: {self.eta()}"
