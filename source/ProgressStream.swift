import Foundation
// Single reader per stream. availableData returns immediately when bytes arrive.
// Reassemble UTF-8 NDJSON only at LF (or EOF); bound incomplete records.
struct LineStream {
    private var buffer=Data()
    private var discarding=false
    private(set) var invalid=0
    let limit:Int
    init(limit:Int=65536){self.limit=limit}
    mutating func feed(_ bytes:Data)->[Data] {
        var lines=[Data]()
        for byte in bytes {
            if byte==10 {
                if !discarding {
                    if buffer.last==13 { buffer.removeLast() }
                    if !buffer.isEmpty { lines.append(buffer) }
                }
                buffer.removeAll(keepingCapacity:true);discarding=false
            } else if !discarding {
                if buffer.count>=limit {
                    invalid+=1;discarding=true;buffer.removeAll(keepingCapacity:true)
                } else {buffer.append(byte)}
            }
        }
        return lines
    }
    mutating func end()->[Data] {
        defer {buffer.removeAll();discarding=false}
        return (!discarding && !buffer.isEmpty) ? [buffer] : []
    }
}
struct ProgressGate {
    private(set) var percent=0.0
    private(set) var operation=""
    private(set) var terminalVerified=false
    private(set) var failed=false
    mutating func event(_ obj:[String:Any]) {
        if let op=obj["operation"] as? String,op != operation {
            operation=op;percent=0
        }
        if let value=obj["percent"] as? Double,value.isFinite {
            percent=max(percent,min(99,max(0,value)))
        }
        if obj["error"] != nil { failed=true }
        if obj["terminal"] as? Bool==true {
            terminalVerified=(obj["verified"] as? Bool==true) && !failed
            if !terminalVerified {failed=true}
        }
    }
    mutating func fail(){failed=true;terminalVerified=false}
    mutating func finish(exit:Int32,cancelled:Bool)->Bool {
        let success=exit==0 && terminalVerified && !failed && !cancelled
        if success {percent=100}
        else {percent=min(99,percent);failed=true}
        return success
    }
}

struct CompatiblePortSelection {
    let ports:[String]
    let selected:String
    let setChanged:Bool
    static func refresh(_ rows:[[String:Any]], oldSet:Set<String>, oldSelection:String)->CompatiblePortSelection {
        let ports=Array(Set(rows.compactMap { row -> String? in
            guard row["vid"] as? Int == 0x303a, row["pid"] as? Int == 0x1001,
                  let name=row["device"] as? String, !name.isEmpty else {return nil}
            return name
        })).sorted()
        let changed=Set(ports) != oldSet
        let selected=(!changed && ports.contains(oldSelection)) ? oldSelection : (ports.count == 1 ? ports[0] : "")
        return CompatiblePortSelection(ports:ports,selected:selected,setChanged:changed)
    }
}
