import Cocoa

func emit(_ object:[String:Any]) {
    try? FileHandle.standardOutput.write(contentsOf: (try! JSONSerialization.data(withJSONObject:object)) + Data([10]))
}

@main
final class Fixture:NSObject, NSApplicationDelegate, NSWindowDelegate {
    let receiver = Bundle.main.bundleIdentifier?.hasSuffix("receiver") == true
    var window:NSWindow!
    var field = NSTextField()
    var detail = NSTextField()
    var testOnly = NSTextField()
    var counter = NSTextField(labelWithString:"Pending")
    var steps=0, changes=0, keyLoss=0, slips=0, injected=0, correct=0
    var timer:Timer?
    var refPoint = CGPoint.zero
    var worst:CGFloat=0
    var userFieldArmed=false
    var downs=0, correctWindow=0, buttonHits=0, moves=0
    var repositioned=false, nearX=0, nearY=0
    var pointerObserver: Any?
    let identifier=CommandLine.arguments[1]
    let hint=CommandLine.arguments[2]
    let reference=CommandLine.arguments[3]
    let code=CommandLine.arguments[4]
    static func main(){
        let app=NSApplication.shared
        app.setActivationPolicy(.regular)
        let d=Fixture()
        app.delegate=d
        withExtendedLifetime(d){ app.run() }
    }

    @discardableResult func label(_ text:String,_ y:CGFloat,size:CGFloat=15,weight:NSFont.Weight = .regular, color:NSColor = .labelColor)->NSTextField{
        let f=NSTextField(labelWithString:text)
        f.font = .systemFont(ofSize:size,weight:weight)
        f.textColor=color
        f.frame=CGRect(x:24,y:y,width:406,height:size>18 ? 34:24)
        window.contentView!.addSubview(f)
        return f
    }

    func addField(_ f:NSTextField,_ name:String, _ y:CGFloat) {
        label(name,y+36,size:13,weight:.medium,color:.secondaryLabelColor)
        f.setAccessibilityLabel(name)
        f.isEditable=true
        f.isSelectable=true
        f.font = .systemFont(ofSize:16)
        f.frame = CGRect(x:24,y:y,width:389,height:31)
        f.bezelStyle = .roundedBezel
        window.contentView!.addSubview(f)
    }
    func applicationDidFinishLaunching(_ n:Notification){
        let screen=NSScreen.screens.first!.visibleFrame
        let x = receiver ? screen.maxX-464 : screen.minX+22
        window=NSWindow(contentRect:CGRect(x:x,y:screen.minY+66,width:438,height:409),styleMask:[.titled,.closable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed=false
        window.title=(receiver ? "Glide Scratchpad " : "Glide Workbench ")+identifier
        window.delegate=self
        if receiver {
            label("Keyboard test",343,size:23,weight:.semibold)
            label("The test sends dots only to this window.",315,size:14,color:.secondaryLabelColor)
            addField(field,"Foreground field",218)
            label("Checking that focus stays here",157,size:16,weight:.medium)
            counter = label("Waiting for the keyboard…",112,size:14,color:.secondaryLabelColor)
            label("This window closes when the test ends.",24,size:13,color:.secondaryLabelColor)
        } else {
            label("Test workspace",344,size:23,weight:.semibold)
            label("Disposable entries",319,size:14,color:.secondaryLabelColor)
            addField(field,"Label",248)
            addField(detail,"Reference",172)
            addField(testOnly,"Driver sample",96)
            let button=NSButton(title:"Check entries",target:self,action:#selector(activateCheck))
            button.bezelStyle = .rounded
            button.frame=CGRect(x:17,y:23,width:141,height:36)
            window.contentView!.addSubview(button)
            pointerObserver=NSEvent.addLocalMonitorForEvents(matching:[.leftMouseDown,.mouseMoved]) { [weak self] event in
                guard let self else {return event}
                if event.type == .leftMouseDown {
                    self.downs += 1
                    if event.windowNumber == self.window.windowNumber { self.correctWindow += 1 }
                    let pt=event.locationInWindow
                    if abs(pt.x-button.frame.midX)<button.frame.width/2{self.nearX+=1}
                    if abs(pt.y-button.frame.midY)<button.frame.height/2{self.nearY+=1}
                    if button.frame.contains(pt){self.buttonHits += 1}
                } else { self.moves += 1 }
                return event
            }
            window.acceptsMouseMovedEvents=true
            refPoint=NSEvent.mouseLocation
            counter=label("Waiting",28,size:15,weight:.semibold)
            counter.frame.origin.x=170
            counter.frame.size.width=246
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        if !receiver {
            DispatchQueue.global().async{
                if readLine()=="shift" {
                    DispatchQueue.main.async {
                        let r=self.window.frame
                        self.window.setFrameOrigin(CGPoint(x:r.minX+38,y:r.minY+35))
                        self.repositioned=true
                        self.report()
                    }
                }
            }
        }
        if receiver {window.makeFirstResponder(field)}
        timer=Timer.scheduledTimer(withTimeInterval:0.063,repeats:true){[weak self] _ in self?.poll()}
        let worker=getppid()
        Timer.scheduledTimer(withTimeInterval:1,repeats:true){ _ in if getppid() != worker {NSApp.terminate(nil)}}
        DispatchQueue.main.asyncAfter(deadline:.now()+85){NSApp.terminate(nil)}
    }

    @objc func activateCheck() {
        steps += 1
        let valid = field.stringValue==hint && detail.stringValue==reference
        counter.stringValue=valid ? "Receipt "+code : "Checks \(steps)"
        if valid {correct += 1}
        report()
    }
    func windowDidResignKey(_ n:Notification){ if userFieldArmed {keyLoss+=1} }
    func applicationDidResignActive(_ n:Notification){ if userFieldArmed {changes+=1} }
    func applicationShouldTerminateAfterLastWindowClosed(_ a:NSApplication)->Bool{true}
    func report() {
        emit(["key":window.isKeyWindow,"active":NSApp.isActive,"steps":steps,
              "downs":downs,"inWindow":correctWindow,"buttonHits":buttonHits,"moves":moves,
              "repositioned":repositioned,"nearX":nearX,"nearY":nearY,
              "workspace": NSWorkspace.shared.frontmostApplication?.processIdentifier == getpid(),
              "correct":correct,"ready":receiver ? userFieldArmed : true,
              "resigned":keyLoss,"inactive":changes,"slips":slips,"dots":injected,
              "distance":worst,"labelOK":field.stringValue==hint,
              "refOK":detail.stringValue==reference,"number":window.windowNumber])
    }
    func poll(){
        if !receiver {
            let p=NSEvent.mouseLocation
            worst=max(worst,hypot(p.x-refPoint.x,p.y-refPoint.y))
        }
        if receiver {
            let ready = window.isKeyWindow && NSApp.isActive && field.currentEditor() != nil && window.firstResponder === field.currentEditor()
            if !userFieldArmed && ready {
                userFieldArmed=true
                refPoint=NSEvent.mouseLocation
            }
            if userFieldArmed {
                let p=NSEvent.mouseLocation
                worst=max(worst,hypot(p.x-refPoint.x,p.y-refPoint.y))
                if ready {
                    // Exercise the actual first responder. These events are delivered
                    // only within this fixture. No global monitor or keystroke log.
                    let event=NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:[],timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:window.windowNumber,context:nil,characters:".",charactersIgnoringModifiers:".",isARepeat:false,keyCode:47)!
                    let old=field.stringValue.utf16.count
                    window.sendEvent(event)
                    if field.stringValue.utf16.count==old+1 {injected+=1} else {slips+=1}
                } else {slips+=1}
                counter.stringValue="\(injected) dots received   ·   \(keyLoss) focus changes"
            }
        }
        report()
    }
}

