import UIKit
import WebKit
import Capacitor

/// The app's one screen: the school portal in a web view, plus the few things iOS needs added.
class MainViewController: CAPBridgeViewController {

    override func viewDidLoad() {
        super.viewDidLoad()
        // iPhones have no back button: swipe from the left edge to go back a page.
        webView?.allowsBackForwardNavigationGestures = true
        webView?.scrollView.bounces = false
    }

    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(AppPrintPlugin())
    }
}

/// window.print() for the portal's Print buttons (wired up in static/js/app-bridge.js).
@objc(AppPrintPlugin)
public class AppPrintPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "AppPrintPlugin"
    public let jsName = "AppPrint"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "print", returnType: CAPPluginReturnPromise)
    ]

    @objc func print(_ call: CAPPluginCall) {
        let name = call.getString("name") ?? "Document"
        DispatchQueue.main.async {
            guard let webView = self.bridge?.webView else {
                call.reject("No page to print")
                return
            }
            let info = UIPrintInfo(dictionary: nil)
            info.outputType = .general
            info.jobName = name
            let controller = UIPrintInteractionController.shared
            controller.printInfo = info
            controller.printFormatter = webView.viewPrintFormatter()
            controller.present(animated: true) { _, completed, _ in
                call.resolve(["printed": completed])
            }
        }
    }
}
