// SPDX-License-Identifier: GPL-3.0-only
import XCTest

final class OrbitFlowTests: XCTestCase {
    func testPersonalDevices() throws {
        let environment = ProcessInfo.processInfo.environment
        try XCTSkipUnless(
            environment["ORBIT_DISPOSABLE_UI"] == "1", "Run clients/ios/tests/run.py with its disposable simulator")
        continueAfterFailure = false
        let app = XCUIApplication(bundleIdentifier: "io.orbit.selfhost.ios")
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.launch()

        func allowSystemPrompts() {
            for surface in [app, springboard] {
                for label in ["Allow", "Allow Paste", "OK", "Continue"] {
                    let consent = surface.alerts.buttons[label].firstMatch
                    if consent.exists { consent.tap() }
                }
            }
        }
        func tap(_ label: String) {
            let button = app.buttons[label].firstMatch
            XCTAssertTrue(button.waitForExistence(timeout: 12), label)
            button.tap()
        }
        func scrollTo(_ fragment: String) -> XCUIElement {
            let item = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", fragment)).firstMatch
            for _ in 0..<5 {
                if item.exists && item.isHittable { break }
                // SwiftUI presents a smaller form sheet on iPad. Scroll its list directly.
                guard let list = app.collectionViews.allElementsBoundByIndex.last(where: { $0.isHittable }) else {
                    XCTFail("The Personal folder list is unavailable")
                    break
                }
                list.swipeUp()
            }
            XCTAssertTrue(item.exists && item.isHittable, fragment)
            return item
        }
        func expectStatus(_ message: String) {
            let status = app.staticTexts["personal-status"]
            let ready = XCTNSPredicateExpectation(
                predicate: NSPredicate(format: "label == %@", message), object: status)
            XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 12), .completed, status.label)
        }
        for _ in 0..<5 {
            allowSystemPrompts()
            if app.buttons["orbit-personal"].exists { break }
            Thread.sleep(forTimeInterval: 0.5)
        }
        tap("orbit-personal")
        tap("Add device")
        let field = app.secureTextFields["device-setup"]
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        // Paste the short-lived enrollment through the system. XCTest logs typed strings verbatim.
        app.typeKey("v", modifierFlags: .command)
        allowSystemPrompts()
        tap("Connect")
        allowSystemPrompts()
        expectStatus("Connected to Orbit UI Test")
        scrollTo("Copy on this device").tap()
        expectStatus("Copied on this device")
        tap("Send clipboard")
        allowSystemPrompts()
        expectStatus("Clipboard text sent")
        scrollTo("Documents").tap()
        XCTAssertTrue(
            app.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'large-video.mkv'")).firstMatch
                .waitForExistence(timeout: 10))
        scrollTo("note.txt").tap()
        tap("Open file")
        tap("close-file-preview")
        scrollTo("setup.html").tap()
        XCTAssertTrue(app.buttons["Save to Files"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Open file"].exists)
    }
}
