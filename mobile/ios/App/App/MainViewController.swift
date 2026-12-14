import UIKit
import WebKit
import Capacitor

/// The app's one screen: the school portal in a web view, plus the few things iOS needs added.
class MainViewController: CAPBridgeViewController {

    /// Kept here because a web view holds its navigation delegate weakly.
    private var navigationGuard: NavigationGuard?

    override func viewDidLoad() {
        super.viewDidLoad()
        if let webView = webView, let capacitorHandler = webView.navigationDelegate {
            let guardian = NavigationGuard(wrapping: capacitorHandler)
            navigationGuard = guardian
            webView.navigationDelegate = guardian
        }
        // iPhones have no back button: swipe from the left edge to go back a page.
        webView?.allowsBackForwardNavigationGestures = true
        webView?.scrollView.bounces = false
    }

    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(AppPrintPlugin())
    }
}

/// Sits in front of Capacitor's navigation handler, which shows the "You're offline" page
/// (server.errorPath) for every failed load. Two kinds of failure are not being offline:
///  - a load cancelled because the next page started first (NSURLErrorCancelled, -999), or
///    one WebKit stopped itself (WebKitErrorDomain 102): the next page is already on its way;
///  - a short network hiccup, often the first request after the app comes back to the screen:
///    the page is asked for once more after a second before the offline page is shown.
/// Everything else goes to Capacitor's handler unchanged.
final class NavigationGuard: NSObject, WKNavigationDelegate {
    private let inner: WKNavigationDelegate
    private var retried = false

    init(wrapping inner: WKNavigationDelegate) {
        self.inner = inner
        super.init()
    }

    // Methods not written here (decidePolicyFor, didCommit, ...) are passed to Capacitor's handler.
    override func responds(to aSelector: Selector!) -> Bool {
        return super.responds(to: aSelector) || inner.responds(to: aSelector)
    }

    override func forwardingTarget(for aSelector: Selector!) -> Any? {
        return inner.responds(to: aSelector) ? inner : super.forwardingTarget(for: aSelector)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        retried = false
        inner.webView?(webView, didFinish: navigation)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if handled(error, in: webView) { return }
        inner.webView?(webView, didFail: navigation, withError: error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if handled(error, in: webView) { return }
        inner.webView?(webView, didFailProvisionalNavigation: navigation, withError: error)
    }

    /// True when the error must not bring up the offline page.
    private func handled(_ error: Error, in webView: WKWebView) -> Bool {
        let e = error as NSError
        if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled { return true }
        if e.domain == "WebKitErrorDomain" && e.code == 102 { return true }

        let hiccups: Set<Int> = [NSURLErrorNetworkConnectionLost, NSURLErrorNotConnectedToInternet,
                                 NSURLErrorCannotConnectToHost, NSURLErrorCannotFindHost,
                                 NSURLErrorDNSLookupFailed]
        guard e.domain == NSURLErrorDomain, hiccups.contains(e.code), !retried,
              let url = e.userInfo[NSURLErrorFailingURLErrorKey] as? URL,
              url.scheme == "https" else { return false }
        retried = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak webView] in
            webView?.load(URLRequest(url: url))
        }
        return true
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
