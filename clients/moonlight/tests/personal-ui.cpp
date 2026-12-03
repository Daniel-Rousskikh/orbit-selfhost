// SPDX-License-Identifier: GPL-3.0-only
#include "personal.h"
#include <QClipboard>
#include <QCryptographicHash>
#include <QDesktopServices>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QGuiApplication>
#include <QProcess>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickView>
#include <QTest>
#include <QTextStream>
#include <stdexcept>

// Invoke the production QML controls in an offscreen Qt window. The input is a
// disposable local service credential supplied over stdin, never an OS clipboard.
class Viewer : public QObject {
    Q_OBJECT
  public slots:
    void openFile(const QUrl &url) { opened = url; }

  public:
    QUrl opened;
};
static void check(bool ok, const char *message) {
    if (!ok)
        throw std::runtime_error(message);
}
int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    try {
        check(QGuiApplication::platformName() == "offscreen" && argc == 3, "Use the isolated test runner.");
        Personal backend;
        Personal otherWindow;
        QQuickView window;
        window.setResizeMode(QQuickView::SizeRootObjectToView);
        window.resize(900, 620);
        window.rootContext()->setContextProperty("personalDevices", &backend);
        window.setSource(QUrl::fromLocalFile(QString::fromLocal8Bit(argv[1])));
        check(window.rootObject(), "QML panel did not load");
        window.show();
        QTest::qWait(150);
        auto lookup = [&](const char *name) {
            auto *p = window.rootObject()->findChild<QObject *>(name);
            check(p, "Control missing");
            return p;
        };
        auto click = [&](const char *name) {
            auto *item = qobject_cast<QQuickItem *>(lookup(name));
            check(item && item->isEnabled() && item->isVisible(), "Control disabled");
            QTest::mouseClick(&window, Qt::LeftButton, Qt::NoModifier,
                              item->mapToScene(QPointF(item->width() / 2, item->height() / 2)).toPoint());
            QTest::qWait(300);
        };
        auto wait = [&] {
            QElapsedTimer timer;
            timer.start();
            while (backend.view()["busy"].toBool() && timer.elapsed() < 45000)
                QTest::qWait(20);
            check(!backend.view()["busy"].toBool(), "Operation timed out");
        };
        auto view = [&](const char *key) { return backend.view().value(key); };
        QTextStream input(stdin, QIODevice::ReadOnly);
        auto setupUri = input.readLine();
        auto bad = OrbitPersonal::parseSetup(setupUri);
        bad.fingerprint[0] = char(bad.fingerprint[0] ^ 1);
        backend.enroll(OrbitPersonal::setupString(bad));
        wait();
        check(!view("online").toBool() && view("devices").toStringList().isEmpty() &&
                  view("status").toString().contains("certificate"),
              "Unexpected peer trusted");
        click("personalEnroll");
        lookup("personalSetup")->setProperty("text", setupUri);
        check(QMetaObject::invokeMethod(lookup("personalSetup"), "accepted"), "Cannot accept enrollment");
        wait();
        if (!view("online").toBool())
            throw std::runtime_error(view("status").toString().toStdString());
        otherWindow.enroll(setupUri);
        QElapsedTimer concurrentWait;
        concurrentWait.start();
        while (otherWindow.view()["busy"].toBool() && concurrentWait.elapsed() < 8000)
            QTest::qWait(20);
        check(otherWindow.view()["status"].toString().contains("another Orbit window") &&
                  otherWindow.view()["devices"].toStringList().isEmpty(),
              "An older window replaced the device list");
        auto *folders = lookup("personalRoots");
        check(QMetaObject::invokeMethod(folders, "activated", Q_ARG(int, 0)),
              "Cannot select approved folder");
        wait();
        auto entries = view("entries").toList();
        int note = -1;
        bool large = false;
        for (int i = 0; i < entries.size(); ++i) {
            auto row = entries[i].toMap();
            if (row["name"] == "note.txt")
                note = i;
            if (row["name"] == "large-video.mkv" && row["size"].toLongLong() == 20LL * 1024 * 1024 * 1024)
                large = true;
        }
        check(note >= 0 && large, "Missing directory listing or incorrect 20 GiB metadata");
        check(!QDir(qEnvironmentVariable("ORBIT_PROFILE_DIR") + "/personal/downloads").exists(),
              "Browsing downloaded file contents");
        // The file chooser supplies the explicit destination, exactly as the native dialog does.
        lookup("personalFiles")->setProperty("currentIndex", note);
        QTest::qWait(20);
        QTest::qWait(350);
        click("personalDownload");
        auto *save = lookup("personalSaveDialog");
        check(save->property("visible").toBool(),"File chooser did not open");
        const QString destination = QString::fromLocal8Bit(argv[2]);
        check(save->setProperty("selectedFile", QUrl::fromLocalFile(destination)),
              "Cannot select destination");
        check(save->property("selectedFile").toUrl().toLocalFile() == destination,
              "Wrong dialog destination");
        // The offscreen platform has no OS picker. Deliver its selected result through the QML accepted
        // signal.
        check(QMetaObject::invokeMethod(save, "accepted"), "Could not accept file chooser");
        QMetaObject::invokeMethod(save, "close");
        wait();
        QFile noteFile(destination);
        if (!noteFile.open(QIODevice::ReadOnly))
            throw std::runtime_error(view("status").toString().toStdString());
        check(noteFile.readAll() == QByteArray("verified personal test\n"), "Downloaded bytes differ");
        // Stage the durable prefix left by an interrupted transfer, then let the ordinary
        // Download action retrieve only the remaining range. Corrupting that prefix must
        // fail SHA-256 verification and leave the chosen destination untouched.
        auto d = OrbitPersonal::parseSetup(setupUri);
        auto key = QCryptographicHash::hash(d.fingerprint + '\0' + d.id.toLatin1() + '\0' +
                                                view("root").toString().toUtf8() + '\0' + "note.txt",
                                            QCryptographicHash::Sha256)
                       .toHex();
        auto dir = qEnvironmentVariable("ORBIT_PROFILE_DIR") + "/personal/downloads/" + key;
        auto whole = QByteArray("verified personal test\n");
        auto partial = [&](QByteArray prefix) {
            QFile data(dir + "/content.part"), tag(dir + "/hash");
            check(data.open(QIODevice::WriteOnly) && data.write(prefix) == prefix.size(),
                  "Cannot set test prefix");
            check(tag.open(QIODevice::WriteOnly) &&
                      tag.write(QCryptographicHash::hash(whole, QCryptographicHash::Sha256).toHex()) == 64,
                  "Cannot set test metadata");
        };
        auto next = QUrl::fromLocalFile(destination + ".resumed");
        partial("wrong");
        backend.download("note.txt", next, false);
        wait();
        check(view("status").toString().contains("integrity check failed") &&
                  !QFile::exists(next.toLocalFile()),
              "Unverified data reached the destination");
        partial("verif");
        backend.download("note.txt", next, false);
        wait();
        QFile resumed(next.toLocalFile());
        check(resumed.open(QIODevice::ReadOnly) && resumed.readAll() == whole, "Resumable download failed");
        Viewer viewer;
        QDesktopServices::setUrlHandler("file", &viewer, "openFile");
        click("personalOpen");
        wait();
        QDesktopServices::unsetUrlHandler("file");
        QFile preview(viewer.opened.toLocalFile());
        check(viewer.opened.isLocalFile() && preview.open(QIODevice::ReadOnly) && preview.readAll() == whole,
              "Viewer did not receive the verified local file");
        for (const auto &active :
             {"program.exe", "shell.command", "page.html", "drawing.svg", "office.docm", "shortcut.desktop"})
            check(!backend.canOpen(active), "Active file type offered system Open");
        auto largeDestination = QUrl::fromLocalFile(destination + ".batch");
        backend.download("batch.bin", largeDestination, false);
        wait();
        QFile batch(largeDestination.toLocalFile());
        check(batch.open(QIODevice::ReadOnly) && batch.size() == 33LL * 1024 * 1024 &&
                  batch.read(4096) == QByteArray(4096, 0),
              "Preparation and download of a large selected file failed");
        auto *clipboard = QGuiApplication::clipboard();
        clipboard->setText("Orbit UTF-8 test ☀");
        click("personalSend");
        wait();
        clipboard->setText("local only");
        click("personalCopy");
        wait();
        check(clipboard->text() == "Orbit UTF-8 test ☀", "Clipboard round trip failed");
        QProcess revoke;
        revoke.setWorkingDirectory(qEnvironmentVariable("ORBIT_UI_TEST_SOURCE"));
        revoke.start(
            qEnvironmentVariable("ORBIT_UI_TEST_PYTHON"),
            {"-m", "personal", "--state", qEnvironmentVariable("ORBIT_UI_TEST_STATE"), "revoke", d.id});
        check(revoke.waitForFinished(5000) && revoke.exitCode() == 0,
              "Fixture could not revoke the test device");
        clipboard->setText("keep private");
        click("personalCopy");
        wait();
        check(!view("online").toBool() && view("status").toString().startsWith("Access denied") &&
                  clipboard->text() == "keep private",
              "Revoked device retained clipboard access");
        QTextStream(stdout)
            << "Passed enrollment, 20 GiB metadata-only browsing, resumable verified file download, "
               "local open, corrupt-prefix and certificate rejection, clipboard round trip and revocation.\n";
    } catch (const std::exception &e) {
        QTextStream(stderr) << e.what() << "\n";
        return 1;
    }
    return 0;
}

#include "personal-ui.moc"
