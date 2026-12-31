import Cocoa

@main final class Marker:NSObject, NSApplicationDelegate {
    let g=Guidance()
    static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.accessory)
        let d=Marker()
        app.delegate=d
        withExtendedLifetime(d){app.run()}
    }
    func applicationDidFinishLaunching(_ n:Notification){
        DispatchQueue.main.asyncAfter(deadline:.now()+35){NSApp.terminate(nil)}
        DispatchQueue.global().async{
            while let line=readLine(){
                if let m=try? JSONSerialization.jsonObject(with:Data(line.utf8)) as? [String:Any] {
                    DispatchQueue.main.sync{self.receive(m)}
                }
            }
            DispatchQueue.main.async{NSApp.terminate(nil)}
        }
    }
    func receive(_ m:[String:Any]){
        var ok=true, address=false, visible=false, clear=false
        if m["caption"] != nil {
            ok=g.show(m,avoiding:.zero)
        } else if let pt=ScreenSpace.point(m["aim"]) {
            if var target=m["window"] as? [String:Any] {
                target["point"]=m["aim"]
                if let pin=Pin(target,cursor:true){
                    address=true
                    visible=pin.isCurrent(background:true)
                    clear=pin.isCurrent(background:true,covering:ScreenSpace.quartz(ScreenSpace.pointer(at:ScreenSpace.appPoint(pt),in:ScreenSpace.quartz(pin.window)).frame))
                    g.aim(pt,over:pin)
                }
            } else {g.aim(pt)}
        } else if m["status"] == nil {g.clear()}
        let res:[String:Bool] = ["ok":ok,"note":g.note.isVisible,"cursor":g.cursor.isVisible,
            "pass":g.note.ignoresMouseEvents && g.cursor.ignoresMouseEvents,"key":g.note.isKeyWindow || g.cursor.isKeyWindow,
            "address":address,"visible":visible,"clear":clear]
        try? FileHandle.standardOutput.write(contentsOf:(try! JSONSerialization.data(withJSONObject:res))+Data([10]))
    }
}
