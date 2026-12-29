import AppKit
import Foundation

final class Controller: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 660),
                          styleMask: [.titled,.closable,.miniaturizable,.resizable],
                          backing: .buffered, defer: false)
    let status = NSTextField(wrappingLabelWithString: "Ready. Read-only USB metadata does not establish the watch model.")
    let progressText = NSTextField(wrappingLabelWithString: "No operation running")
    let progressBar = NSProgressIndicator()
    let packageText = NSTextField(wrappingLabelWithString: "Exact firmware package not checked.")
    let backupText = NSTextField(wrappingLabelWithString: "No backup selected.")
    let portPicker = NSPopUpButton()
    let model = NSButton(checkboxWithTitle: "I confirm the exact Waveshare watch model", target:nil, action:nil)
    let owner = NSButton(checkboxWithTitle: "I own this watch or have permission from its owner", target:nil, action:nil)
    lazy var usb = button("Refresh USB devices (read-only)", #selector(refreshUSB))
    lazy var check = button("Check exact firmware package", #selector(checkPackage))
    lazy var demo = button("Run safe simulation", #selector(simulate))
    lazy var backup = button("Back up original watch twice", #selector(backupOriginal))
    lazy var choose = button("Choose existing verified backup", #selector(chooseBackup))
    lazy var flash = button("Guided install AAC Communicator", #selector(flashTest))
    lazy var restore = button("Restore original watch", #selector(restoreOriginal))
    var writesEnabled = false // only the compiled driver + exact manifest may report physical readiness
    var backupUIEnabled:Bool { writesEnabled }
    var busy = false
    var selectedBackup: URL?
    var backupVerified=false
    var selectedPort = ""
    var lastPortSet = Set<String>()
    var proc: Process?
    var packageVerified = false
    var proposedPhysical=false
    var proposedPackage=false
    var proposedBackup=false
    lazy var replay = button("Replay live progress (simulation)", #selector(replaySuccess))
    lazy var replayFail = button("Replay verification failure", #selector(replayFailure))
    lazy var cancel = button("Cancel simulation", #selector(cancelSimulation))
    lazy var licences = button("Third-party licences and notices", #selector(openLicences))
    var gate=ProgressGate()
    var runAction=""
    var cancelled=false
    var timer:Timer?
    var lastUpdate=Date()
    var latestProgress=""
    var lastETA=""
    var stderrLines=0
    var errorText=""


    func button(_ title: String, _ action: Selector) -> NSButton {
        let b = NSButton(title:title,target:self,action:action)
        b.bezelStyle = .rounded
        b.font = .systemFont(ofSize:15,weight:.medium)
        return b
    }
    func label(_ text:String, size:CGFloat=14, bold:Bool=false) -> NSTextField {
        let l=NSTextField(wrappingLabelWithString:text)
        l.font = .systemFont(ofSize:size,weight:bold ? .semibold : .regular)
        l.maximumNumberOfLines=0
        return l
    }
    func row(_ views:[NSView]) -> NSStackView {
        let r=NSStackView(views:views);r.orientation = .horizontal;r.alignment = .centerY;r.spacing=10;return r
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title="AAC Watch Installer - PRIVATE RELEASE CANDIDATE"
        window.delegate=self
        window.minSize=NSSize(width:690,height:580)
        let content=NSView()
        window.contentView=content
        let vertical=NSStackView();vertical.orientation = .vertical;vertical.alignment = .leading;vertical.spacing=10
        vertical.translatesAutoresizingMaskIntoConstraints=false
        content.addSubview(vertical)
        NSLayoutConstraint.activate([
            vertical.leadingAnchor.constraint(equalTo:content.leadingAnchor,constant:24),
            vertical.trailingAnchor.constraint(equalTo:content.trailingAnchor,constant:-24),
            vertical.topAnchor.constraint(equalTo:content.topAnchor,constant:22),
            vertical.bottomAnchor.constraint(lessThanOrEqualTo:content.bottomAnchor,constant:-20)
        ])
        let title=label("AAC Watch Installer",size:28,bold:true)
        let subtitle=label("Release-capable candidate for private evaluation. Not publicly distributed.",size:15,bold:true)
        subtitle.textColor = .systemOrange
        let modelLine=label("Supported only: Waveshare ESP32-S3-Touch-AMOLED-2.06, tested 32 MiB flash. USB identification is not proof of the product model.")
        let backupWarning=label("Two independent backups must verify before writing. Backups are saved privately in Library/Application Support/AAC Watch Backups. Firmware, boards and settings are replaced only after a separate Yes/No confirmation.")
        model.target=self;model.action=#selector(updateButtons)
        owner.target=self;owner.action=#selector(updateButtons)
        portPicker.target=self;portPicker.action=#selector(portChanged)
        portPicker.addItem(withTitle:"No USB device selected")
        portPicker.setAccessibilityLabel("Compatible USB serial port")
        progressBar.isIndeterminate=false;progressBar.minValue=0;progressBar.maxValue=100;progressBar.doubleValue=0
        progressBar.setAccessibilityLabel("Rough operation completion")
        status.font = .systemFont(ofSize:14); progressText.font = .systemFont(ofSize:14,weight:.medium)
        for v in [title,subtitle,modelLine,row([usb,check,demo]),row([replay,replayFail,cancel]),packageText,model,owner,row([label("USB port"),portPicker]),backupWarning,row([backup,choose]),backupText,row([flash,restore]),row([label("Operation progress",size:15,bold:true),licences]),progressBar,progressText,status] as [NSView] {
            vertical.addArrangedSubview(v)
            if v is NSTextField || v is NSProgressIndicator {
                v.widthAnchor.constraint(equalTo:vertical.widthAnchor).isActive=true
            }
        }
        window.center();window.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
        updateButtons()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool { true }
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply {
        if busy { status.stringValue="An operation is running. Wait until its result is confirmed.";return .terminateCancel }
        return .terminateNow
    }
    @objc func updateButtons() {
        usb.isEnabled = !busy && writesEnabled; check.isEnabled = !busy; demo.isEnabled = !busy; choose.isEnabled = !busy
        replay.isEnabled = !busy; replayFail.isEnabled = !busy; licences.isEnabled = !busy
        cancel.isEnabled = busy && ["demo","replay-success","replay-failure"].contains(runAction)
        model.isEnabled = !busy;owner.isEnabled = !busy;portPicker.isEnabled = !busy
        let authorised = !busy && model.state == .on && owner.state == .on && !selectedPort.isEmpty
        backup.isEnabled=authorised && packageVerified && backupUIEnabled
        flash.isEnabled=authorised && packageVerified && writesEnabled
        restore.isEnabled=authorised && packageVerified && selectedBackup != nil && backupVerified && writesEnabled
    }
    func windowShouldClose(_ sender:NSWindow)->Bool {
        if busy {status.stringValue="An operation is running. Wait for confirmed result; simulation can be cancelled.";return false}
        return true
    }
    @objc func openLicences(){
        guard !busy, let resources=Bundle.main.resourceURL else{return}
        let folder=resources.appendingPathComponent("licenses",isDirectory:true)
        let notice=folder.appendingPathComponent("firmware-notices/NOTICE.md")
        guard FileManager.default.isReadableFile(atPath:notice.path) else {status.stringValue="Bundled notices unavailable; contact the developer.";return}
        if NSWorkspace.shared.open(folder) { status.stringValue="Third-party licence files opened locally. Firmware notices are in firmware-notices." }
        else {status.stringValue="Unable to open licence folder. In Finder choose Show Package Contents, Contents/Resources/licenses."}
    }
    @objc func replaySuccess(){run("replay-success")}
    @objc func replayFailure(){run("replay-failure")}
    @objc func cancelSimulation(){
        guard cancel.isEnabled, let process=proc,process.isRunning else{return}
        cancelled=true;cancel.isEnabled=false
        status.stringValue="Stopping simulation safely; no hardware touched."
        process.terminate()
    }
    @objc func portChanged() {
        let next=portPicker.selectedItem?.representedObject as? String ?? ""
        if selectedPort != next {
            model.state = .off; owner.state = .off
            status.stringValue="Selected USB port changed. Re-confirm exact model and owner permission."
        }
        selectedPort=next;updateButtons()
    }
    @objc func refreshUSB(){run("ports")}
    @objc func checkPackage(){run("check")}
    @objc func simulate(){run("demo")}
    @objc func chooseBackup() {
        guard !busy else{return}
        let panel=NSOpenPanel();panel.canChooseDirectories=true;panel.canChooseFiles=true
        panel.allowsMultipleSelection=false;panel.prompt="Select backup";panel.message="Choose the private backup folder or its backup.json receipt."
        panel.directoryURL=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/AAC Watch Backups")
        panel.beginSheetModal(for:window) { response in
            guard response == .OK,let selected=panel.url, selected.isFileURL else{return}
            let info=try? selected.resourceValues(forKeys:[.isDirectoryKey,.isRegularFileKey])
            let path:URL
            if info?.isDirectory==true {path=selected}
            else if info?.isRegularFile==true && selected.lastPathComponent=="backup.json" {path=selected.deletingLastPathComponent()}
            else {self.status.stringValue="Select a backup folder or its backup.json receipt.";return}
            self.selectedBackup=path;self.backupVerified=false
            self.backupText.stringValue="Checking both selected local backup copies..."
            self.run("verify-backup",args:["--backup",path.path])
        }
    }
    func confirm(_ title:String,_ body:String,onYes:@escaping ()->Void) {
        let a=NSAlert();a.messageText=title;a.informativeText=body;a.alertStyle = .warning
        a.addButton(withTitle:"No");a.addButton(withTitle:"Yes")
        a.beginSheetModal(for:window) { response in
            if response == .alertSecondButtonReturn { onYes() }
        }
    }
    func approvedArgs()->[String]{["--port",selectedPort,"--owner-confirmed","--model-confirmed","--yes"]}
    @objc func backupOriginal(){
        guard backup.isEnabled else{return}
        confirm("Back up this watch?","Two full read-only backups and a normal reboot; no firmware write. Keep the watch connected.") {
            guard self.backup.isEnabled else{return}
            self.run("backup",args:self.approvedArgs())
        }
    }
    @objc func flashTest(){
        guard flash.isEnabled else{return}
        let port=selectedPort
        confirm("Are you sure?","All existing firmware, boards and settings will be erased and replaced ONLY after two complete verified backups and a same-device pre-erase comparison. Keep the watch connected.") {
            guard self.flash.isEnabled,self.selectedPort==port else{return}
            self.run("guided-install",args:self.approvedArgs())
        }
    }
    @objc func restoreOriginal(){
        guard restore.isEnabled,let b=selectedBackup else{return}
        confirm("Are you sure?","Restore this exact watch's verified original backup? All current contents will be replaced.") {
            guard self.restore.isEnabled, self.selectedBackup == b else{return}
            self.run("guided-restore",args:self.approvedArgs()+["--backup",b.path])
        }
    }
    func run(_ action:String,args:[String]=[]) {
        guard !busy else{return}
        // No physical operation in this locked review build.
        guard ["check","demo","verify-backup","replay-success","replay-failure"].contains(action) || (writesEnabled && ["ports","backup","guided-install","guided-restore"].contains(action)) else {status.stringValue="Physical operation disabled in this review.";return}
        let path=Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/AAC Watch Driver.app/Contents/MacOS/AAC Watch Driver")
        guard FileManager.default.isExecutableFile(atPath:path.path) else{status.stringValue="Bundled verified driver missing; contact the developer. Do not bypass security.";return}
        busy=true;cancelled=false;gate=ProgressGate();runAction=action;stderrLines=0;errorText="";proposedPhysical=false;proposedPackage=false;proposedBackup=false
        if action=="check" {packageVerified=false;writesEnabled=false}
        if action=="verify-backup" {backupVerified=false}
        lastUpdate=Date();latestProgress="Preparing "+action;lastETA=""
        progressBar.doubleValue=0;progressText.stringValue=latestProgress+" | ETA unknown";status.stringValue="Working...";updateButtons()
        timer=Timer.scheduledTimer(withTimeInterval:1,repeats:true) { _ in
            guard self.busy else{return}
            let elapsed=Date().timeIntervalSince(self.lastUpdate)
            if elapsed>12 {
                let base=self.latestProgress.components(separatedBy:" | Rough ETA:").first ?? self.latestProgress
                self.progressText.stringValue=base+" | Waiting for next measured update; ETA unknown"
            }
        }
        let p=Process();p.executableURL=path;p.arguments=[action]+args
        let out=Pipe(),err=Pipe();p.standardOutput=out;p.standardError=err;proc=p
        do {try p.run()} catch {
            finishRun(exit:1,launchFailure:error.localizedDescription);return
        }
        let group=DispatchGroup()
        // Independent drains avoid deadlock when either stream fills.
        for (stream,isError) in [(out,false),(err,true)] {
            group.enter()
            DispatchQueue.global(qos:.userInitiated).async {
                defer {group.leave()}
                var parser=LineStream()
                func deliver(_ line:Data) {
                    if isError {
                        // Count diagnostics without exposing private stderr paths/data in UI.
                        DispatchQueue.main.async {self.stderrLines+=1}
                    } else if let obj=(try? JSONSerialization.jsonObject(with:line)) as? [String:Any] {
                        DispatchQueue.main.async {self.consume(obj)}
                    } else {
                        DispatchQueue.main.async {self.gate.fail();self.errorText="Driver sent an invalid progress record."}
                    }
                }
                while true {
                    let chunk=stream.fileHandleForReading.availableData
                    if chunk.isEmpty {break}
                    for line in parser.feed(chunk) {deliver(line)}
                }
                for line in parser.end(){deliver(line)}
                if !isError && parser.invalid>0 {
                    DispatchQueue.main.async {self.gate.fail();self.errorText="Oversized progress record rejected."}
                }
            }
        }
        group.enter()
        DispatchQueue.global(qos:.utility).async {p.waitUntilExit();group.leave()}
        group.notify(queue:.main) {self.finishRun(exit:p.terminationStatus)}
    }
    func finishRun(exit:Int32,launchFailure:String?=nil) {
        timer?.invalidate();timer=nil
        let success=gate.finish(exit:exit,cancelled:cancelled)
        progressBar.doubleValue=gate.percent
        if success && launchFailure==nil {
            if runAction=="check" {packageVerified=proposedPackage;writesEnabled=proposedPackage && proposedPhysical;window.title=writesEnabled ? "AAC Watch Installer - PRIVATE RELEASE CANDIDATE" : "AAC Watch Installer - PACKAGE NOT VERIFIED"}
            if runAction=="verify-backup" || runAction=="guided-install" || runAction=="backup" {backupVerified=proposedBackup}
            progressText.stringValue=runAction.hasPrefix("replay") || runAction=="demo" ? "SIMULATION: 100% (verified simulation)" : "100% (operation verified)"
        } else {
            progressText.stringValue="Stopped near "+String(Int(gate.percent))+"%; not completed"
            if cancelled {status.stringValue="Simulation cancelled safely; no device touched."}
            else {
                if runAction=="guided-install" || runAction=="guided-restore" || runAction=="backup" {backupVerified=false}
                status.stringValue=(launchFailure ?? (errorText.isEmpty ? "No verified terminal result." : errorText))+" | No success confirmed. "+(stderrLines>0 ? "Diagnostic output received. " : "")+"Any completed original backups are retained. If a physical write failed, do not disconnect; choose the exact original backup, verify it and contact support before recovery."}
        }
        busy=false;proc=nil;updateButtons()
    }
    func consume(_ obj:[String:Any]) {
        if let portRows=obj["ports"] as? [[String:Any]] {
            let selection=CompatiblePortSelection.refresh(portRows,oldSet:lastPortSet,oldSelection:selectedPort)
            let ports=selection.ports
            if selection.setChanged {model.state = .off;owner.state = .off}
            lastPortSet=Set(ports)
            portPicker.removeAllItems()
            portPicker.addItem(withTitle:"Select exact corresponding USB port")
            for p in ports{portPicker.addItem(withTitle:p);portPicker.lastItem?.representedObject=p}
            if !selection.selected.isEmpty {portPicker.selectItem(withTitle:selection.selected)}
            portChanged()
            status.stringValue=ports.isEmpty ? "No compatible USB port detected." : "Compatible generic USB metadata detected. Nothing has been installed."
        }
        gate.event(obj);progressBar.doubleValue=gate.percent
        if let t=obj["progress"] as? String {
            lastUpdate=Date()
            if (obj["percent"] as? Double ?? 0)>=100 {
                latestProgress="Verifying process exit; completion not confirmed (99%)"
                progressText.stringValue=latestProgress
            } else {
                latestProgress=t;progressText.stringValue=t
            }
        }
        if let s=obj["status"] as? String{status.stringValue=s}
        if let v=obj["version"] as? String{packageText.stringValue="Verified package: "+v;proposedPackage=true;proposedPhysical=(obj["physical_enabled"] as? Bool==true)}
        if let b=obj["backup"] as? String{selectedBackup=URL(fileURLWithPath:b);backupText.stringValue="Two verified backups: "+b;proposedBackup=(obj["backup_verified"] as? Bool ?? false)}
        if let h=obj["backup_sha256"] as? String,proposedBackup {backupText.stringValue="Two independent 32 MiB backups SHA-256 verified: "+h+" | Folder: "+(selectedBackup?.path ?? "")}
        if let e=obj["error"] as? String{errorText=e;status.stringValue="Stopped: "+e}
    }
}
@main struct InstallerMain {
    static func main() {
        let app=NSApplication.shared
        let controller=Controller()
        app.delegate=controller
        app.setActivationPolicy(.regular)
        app.run()
    }
}
