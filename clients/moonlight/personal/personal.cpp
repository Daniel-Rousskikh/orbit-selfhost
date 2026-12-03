// SPDX-License-Identifier: GPL-3.0-only
#include "personal.h"
#include <QClipboard>
#include <QCryptographicHash>
#include <QDesktopServices>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLockFile>
#include <QRegularExpression>
#include <QSaveFile>
#include <QSettings>
#include <QStandardPaths>
#include <QThread>
#include <QUrlQuery>
#include <QtConcurrent/QtConcurrentRun>
#include <stdexcept>
#ifdef Q_OS_UNIX
#include <sys/stat.h>
#include <unistd.h>
#endif
using namespace OrbitPersonal;
namespace {
void fail(const char *text) { throw std::runtime_error(text); }
QString privateDirectory(const QString &location) {
    if (!QDir().mkpath(location))
        fail("Cannot create private personal storage.");
#ifdef Q_OS_UNIX
    struct stat st;
    auto native = QFile::encodeName(location);
    if (::lstat(native.constData(), &st) || !S_ISDIR(st.st_mode) || st.st_uid != getuid() ||
        ::chmod(native.constData(), 0700))
        fail("Personal storage must be a private directory owned by you.");
#endif
    return location;
}
void save(const QString &file, const QByteArray &contents) {
    QSaveFile target(file);
    if (!target.open(QIODevice::WriteOnly) || !target.setPermissions(QFile::ReadOwner | QFile::WriteOwner) ||
        target.write(contents) != contents.size() || !target.commit())
        fail("Cannot save private personal data.");
}
QJsonObject object(const QByteArray &value) {
    QJsonParseError error;
    auto document = QJsonDocument::fromJson(value, &error);
    if (error.error != QJsonParseError::NoError || !document.isObject())
        fail("Unexpected data from the personal host.");
    return document.object();
}
QJsonObject get(const Device &device, const QUrl &route, const Cancellation &cancel) {
    auto reply = request(device, "GET", route, {}, cancel);
    requireOk(reply.status);
    return object(reply.body);
}
bool component(const QString &name) {
    return !name.isEmpty() && name != "." && name != ".." && !name.contains('/') && !name.contains('\\') &&
           !name.contains(QRegularExpression("[\\x00-\\x1f\\x7f]"));
}
bool safePath(const QString &path) {
    if (path.isEmpty())
        return true;
    for (const auto &part : path.split('/'))
        if (!component(part))
            return false;
    return true;
}
QUrl route(QString endpoint, const QString &root, const QString &path) {
    // Escape query values explicitly. A '+' in a filename is not a form-encoded space.
    return QUrl::fromEncoded(endpoint.toLatin1() + "?root=" + QUrl::toPercentEncoding(root) +
                             "&path=" + QUrl::toPercentEncoding(path));
}
QString downloadedPath(const QString &parent, const QString &name) {
    return parent.isEmpty() ? name : parent + '/' + name;
}
QByteArray readDevices(const QString &storage) {
#ifdef Q_OS_WIN
    Q_UNUSED(storage);
    QSettings prefs;
    prefs.sync();
    if (prefs.status() != QSettings::NoError)
        fail("Cannot read private device settings.");
    return prefs.value("Personal/Devices")
        .toByteArray(); // Registry values are restricted to the signed-in user.
#else
    QFile file(storage + "/devices.json");
    QFileInfo info(file);
    if (info.isSymLink())
        fail("Personal device settings cannot be a symbolic link.");
    if (!info.exists())
        return {};
    if (!info.isFile() || info.ownerId() != getuid() || info.size() > 65536 ||
        !file.open(QIODevice::ReadOnly))
        fail("Cannot read private device settings.");
    return file.readAll();
#endif
}
} // namespace

Personal::Personal(QObject *parent) : QObject(parent) {
    try {
        QString base = qEnvironmentVariable("ORBIT_PROFILE_DIR");
        if (base.isEmpty())
            base = QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation);
        storage = privateDirectory(QDir(base).filePath("personal"));
        auto bytes = readDevices(storage);
        lastDeviceFile = QCryptographicHash::hash(bytes, QCryptographicHash::Sha256);
        auto document = QJsonDocument::fromJson(bytes);
        if (!bytes.isEmpty() && !document.isArray())
            fail("The saved personal device list is unreadable.");
        for (const auto &value : document.array()) {
            auto obj = value.toObject();
            auto d = parseSetup(obj["uri"].toString());
            d.label = obj["label"].toString();
            devices.append(d);
        }
        if (!devices.isEmpty())
            selected = 0;
    } catch (const std::exception &e) {
        status = QString::fromUtf8(e.what());
    }
    timer.setInterval(160);
    connect(&timer, &QTimer::timeout, this, &Personal::changed);
    connect(&future, &QFutureWatcher<Result>::finished, this, [this] {
        timer.stop();
        auto result = future.result();
        bool stopped = cancel && cancel->load();
        cancel.reset();
        progress.reset();
        if (stopped && !result.contains("error"))
            result.insert("error", tr("Operation cancelled."));
        if (result.contains("error")) {
            status = result["error"].toString();
            if (status.contains("offline") || status.contains("TLS") || status.startsWith("Access denied") ||
                status.startsWith("The host certificate"))
                online = false;
        } else {
            try {
                finished(result);
            } catch (const std::exception &e) {
                status = QString::fromUtf8(e.what());
            }
        }
        finished = {};
        emit changed();
    });
}
Personal::~Personal() {
    pause();
    future.waitForFinished();
}
void Personal::persist() {
    QLockFile lock(storage + "/devices.lock");
    lock.setStaleLockTime(0);
    if (!lock.tryLock() ||
        QCryptographicHash::hash(readDevices(storage), QCryptographicHash::Sha256) != lastDeviceFile)
        fail("The device list changed in another Orbit window. Reopen Orbit before editing it again.");
    QJsonArray array;
    for (const auto &d : devices)
        array.append(QJsonObject{{"uri", setupString(d)}, {"label", d.label}});
    const auto data = QJsonDocument(array).toJson(QJsonDocument::Compact);
#ifdef Q_OS_WIN
    QSettings prefs;
    prefs.setValue("Personal/Devices", data);
    prefs.sync();
    if (prefs.status() != QSettings::NoError)
        fail("Cannot save your personal device list.");
#else
    save(storage + "/devices.json", data);
#endif
    lastDeviceFile = QCryptographicHash::hash(data, QCryptographicHash::Sha256);
}
QVariantMap Personal::view() const {
    QStringList labels;
    for (const auto &d : devices)
        labels.append(d.label + " · " + endpointLabel(d));
    QString detail = status;
    if (progress && progress->phase == 1)
        detail = tr("Preparing file verification on the host…");
    if (progress && progress->phase == 2)
        detail = tr("Downloading and verifying…");
    if (progress && progress->phase == 3)
        detail = tr("Saving verified file…");
    return {{"devices", labels},
            {"selected", selected},
            {"status", detail},
            {"busy", bool(cancel)},
            {"online", online},
            {"roots", roots},
            {"entries", entries},
            {"root", root},
            {"path", path},
            {"grants", grants},
            {"done", progress ? progress->done.load() : 0},
            {"total", progress ? progress->total.load() : -1}};
}
void Personal::message(QString value) {
    status = value;
    emit changed();
}
void Personal::reset() {
    online = false;
    grants.clear();
    roots.clear();
    entries.clear();
    root.clear();
    path.clear();
}
bool Personal::granted(const QString &grant) const {
    return !cancel && online && selected >= 0 && grants.contains(grant);
}
void Personal::run(QString label, Work task, std::function<void(const Result &)> finish) {
    if (cancel)
        return;
    cancel = std::make_shared<std::atomic_bool>(false);
    progress = std::make_shared<Progress>();
    finished = std::move(finish);
    auto c = cancel;
    auto p = progress;
    future.setFuture(QtConcurrent::run([c, p, task = std::move(task)]() -> Result {
        try {
            return task(c, p);
        } catch (const std::exception &e) {
            return {{"error", QString::fromUtf8(e.what())}};
        }
    }));
    timer.start();
    message(label);
}
void Personal::pause() {
    if (cancel)
        cancel->store(true);
}
void Personal::enroll(QString text) {
    if (cancel)
        return;
    try {
        if (storage.isEmpty())
            fail("Private device storage is unavailable.");
        if (devices.size() >= 32)
            fail("Forget a personal device before adding another.");
        info(parseSetup(text), true);
    } catch (const std::exception &e) {
        message(QString::fromUtf8(e.what()));
    }
}
void Personal::info(const Device &d, bool remember) {
    run(
        tr("Connecting…"),
        [d](auto c, auto) -> Result {
            auto obj = get(d, QUrl("/v1/info"), c);
            if (obj["deviceId"].toString() != d.id || !obj["grants"].isArray() || !obj["roots"].isArray())
                fail("Unexpected personal device identity or capabilities.");
            return obj.toVariantMap();
        },
        [this, d, remember](const Result &obj) {
            if (remember) {
                int index = 0;
                while (index < devices.size() && setupString(devices[index]) != setupString(d))
                    ++index;
                auto saved = d;
                saved.label = obj.value("name").toString().left(80);
                auto previous = devices;
                if (index == devices.size())
                    devices.append(saved);
                else
                    devices[index] = saved;
                try {
                    persist();
                } catch (...) {
                    devices = previous;
                    throw;
                }
                selected = index;
            }
            reset();
            online = true;
            grants = obj.value("grants").toStringList();
            roots = obj.value("roots").toList();
            status = tr("Connected");
        });
}
void Personal::selectDevice(int index) {
    if (cancel || index < 0 || index >= devices.size())
        return;
    selected = index;
    reset();
    info(devices[index], false);
}
void Personal::forget() {
    if (cancel || selected < 0)
        return;
    auto previous = devices;
    devices.removeAt(selected);
    try {
        persist();
    } catch (const std::exception &e) {
        devices = previous;
        message(QString::fromUtf8(e.what()));
        return;
    }
    reset();
    selected = devices.isEmpty() ? -1 : 0;
    message(tr("Removed from this device. Revoke its enrollment on the host to withdraw access."));
}
void Personal::refresh() {
    if (!cancel && selected >= 0)
        selectDevice(selected);
}
void Personal::browse(QString nextRoot, QString nextPath) {
    if (!granted("files") || !safePath(nextPath))
        return;
    bool known = false;
    for (const auto &r : roots)
        if (r.toMap()["id"].toString() == nextRoot)
            known = true;
    if (!known)
        return;
    auto d = devices[selected];
    run(
        tr("Reading directory…"),
        [d, nextRoot, nextPath](auto c, auto) -> Result {
            auto obj = get(d, route("/v1/files", nextRoot, nextPath), c);
            if (!obj["entries"].isArray())
                fail("Invalid directory listing.");
            QVariantList list;
            for (const auto &v : obj["entries"].toArray()) {
                const auto entry = v.toObject();
                if (component(entry["name"].toString()) &&
                    (entry["type"] == "file" || entry["type"] == "directory"))
                    list.append(entry.toVariantMap());
            }
            return {{"entries", list}};
        },
        [this, nextRoot, nextPath](const Result &r) {
            root = nextRoot;
            path = nextPath;
            entries = r["entries"].toList();
            status = tr("Directory loaded");
        });
}
void Personal::sendClipboard() {
    if (!granted("clipboard"))
        return;
    const auto text = QGuiApplication::clipboard()->text();
    if (text.isEmpty() || text.toUtf8().size() > 65536) {
        message(tr("Choose plain text up to 64 KiB on this device."));
        return;
    }
    auto payload = QJsonDocument(QJsonObject{{"text", text}}).toJson(QJsonDocument::Compact);
    auto d = devices[selected];
    run(
        tr("Sending clipboard…"),
        [d, payload](auto c, auto) -> Result {
            requireOk(request(d, "PUT", QUrl("/v1/clipboard"), payload, c).status);
            return {};
        },
        [this](const Result &) { status = tr("Text sent to the selected host’s clipboard mailbox."); });
}
void Personal::copyClipboard() {
    if (!granted("clipboard"))
        return;
    auto d = devices[selected];
    run(
        tr("Retrieving clipboard…"),
        [d](auto c, auto) -> Result {
            auto o = get(d, QUrl("/v1/clipboard"), c);
            if (!o["text"].isString() || o["text"].toString().toUtf8().size() > 65536)
                fail("Invalid clipboard response.");
            return o.toVariantMap();
        },
        [this](const Result &r) {
            QGuiApplication::clipboard()->setText(r["text"].toString());
            status = tr("Text copied on this device.");
        });
}
QUrl Personal::suggestedFile(QString name) const {
    if (!component(name))
        return {};
    name.replace(QRegularExpression("[<>:\"|?*]"), "_");
    return QUrl::fromLocalFile(
        QDir(QStandardPaths::writableLocation(QStandardPaths::DownloadLocation)).filePath(name));
}
bool Personal::canOpen(QString name) const {
    static const QStringList types = {"txt", "pdf", "png", "jpg", "jpeg", "webp", "gif",
                                      "mp4", "mov", "mkv", "mp3", "wav",  "flac"};
    return types.contains(QFileInfo(name).suffix().toLower());
}
void Personal::download(QString name, QUrl destination, bool openAfter) {
    if (!granted("files") || root.isEmpty() || !component(name) || (openAfter && !canOpen(name)) ||
        (!openAfter && (!destination.isLocalFile() || destination.toLocalFile().isEmpty())))
        return;
    auto row = std::find_if(entries.cbegin(), entries.cend(), [&](const QVariant &v) {
        auto e = v.toMap();
        return e["name"] == name && e["type"] == "file";
    });
    if (row == entries.cend())
        return;
    const auto d = devices[selected];
    const auto relative = downloadedPath(path, name);
    const auto hostRoot = root;
    const auto base = storage;
    run(
        tr("Requesting selected file…"),
        [=](auto cancel, auto progress) -> Result {
            const auto key = QCryptographicHash::hash(d.fingerprint + '\0' + d.id.toLatin1() + '\0' +
                                                          hostRoot.toUtf8() + '\0' + relative.toUtf8(),
                                                      QCryptographicHash::Sha256)
                                 .toHex();
            const auto directory = privateDirectory(base + "/downloads/" + QString::fromLatin1(key));
            QLockFile lock(directory + "/lock");
            lock.setStaleLockTime(0); // Large transfers can hold this lock for hours.
            if (!lock.tryLock())
                fail("Another Orbit window is downloading this file.");
            const auto part = directory + "/content.part", meta = directory + "/hash";
            QFile file(part);
            if (!file.open(QIODevice::ReadWrite) ||
                !file.setPermissions(QFile::ReadOwner | QFile::WriteOwner))
                fail("Cannot open private download storage.");
            QByteArray tag;
            {
                QFile f(meta);
                if (f.open(QIODevice::ReadOnly))
                    tag = f.read(65);
            }
            static const QRegularExpression digest("^[0-9a-f]{64}$");
            if (!digest.match(QString::fromLatin1(tag)).hasMatch() && !file.resize(0))
                fail("Could not reset the partial download.");
            auto offset = file.size();
            QByteArray extra;
            if (offset > 0)
                extra = "Range: bytes=" + QByteArray::number(offset) + "-\r\nIf-Match: \"" + tag + "\"\r\n";
            bool completeAlready = false;
            qint64 total = -1;
            for (;;) {
                int status = 0;
                QByteArray small;
                const auto url = route("/v1/content", hostRoot, relative);
                auto r = request(
                    d, "GET", url, {}, cancel, extra,
                    [&](const Response &resp) {
                        status = resp.status;
                        if (status == 202 || status == 416) {
                            if (resp.length > 8192)
                                fail("Invalid host progress response.");
                            return;
                        }
                        if (status == 412) {
                            file.resize(0);
                            QFile::remove(meta);
                        }
                        requireOk(status);
                        const auto remote = resp.headers.value("x-orbit-sha256");
                        if (!digest.match(QString::fromLatin1(remote)).hasMatch() ||
                            resp.headers.value("etag") != '"' + remote + '"')
                            fail("Missing file verification information.");
                        total = resp.length;
                        if (offset) {
                            const auto range =
                                QRegularExpression("^bytes (\\d+)-(\\d+)/(\\d+)$")
                                    .match(QString::fromLatin1(resp.headers.value("content-range")));
                            if (status != 206 || remote != tag || !range.hasMatch() ||
                                range.captured(1).toLongLong() != offset ||
                                range.captured(3).toLongLong() <= offset ||
                                range.captured(2).toLongLong() != range.captured(3).toLongLong() - 1 ||
                                resp.length != range.captured(3).toLongLong() - offset)
                                fail("The host returned an inconsistent file range.");
                            total = range.captured(3).toLongLong();
                        } else if (status != 200)
                            fail("The host did not return the complete file.");
                        tag = remote;
                        save(meta, tag);
                        if (!file.seek(offset))
                            fail("Cannot seek in the partial file.");
                        progress->phase = 2;
                        progress->total = total;
                        progress->done = offset;
                    },
                    [&](const QByteArray &chunk) {
                        if (status == 202 || status == 416) {
                            small += chunk;
                            return;
                        }
                        if (file.write(chunk) != chunk.size())
                            fail("Download storage is full or unavailable.");
                        progress->done += chunk.size();
                    });
                if (r.status == 202) {
                    const auto notice = object(small);
                    if (notice["status"] != "preparing")
                        fail("Unexpected file preparation response.");
                    progress->phase = 1;
                    progress->done = qint64(notice["processed"].toDouble());
                    progress->total = qint64(notice["size"].toDouble());
                    for (int i = 0; i < 10; ++i) {
                        checkCancelled(cancel);
                        QThread::msleep(100);
                    }
                    continue;
                }
                if (r.status == 416) {
                    // A complete partial can remain after cancellation during verification. HEAD
                    // checks the current representation before publishing any locally cached bytes.
                    auto head = request(d, "HEAD", url, {}, cancel, "If-Match: \"" + tag + "\"\r\n",
                                        [&](const Response &v) {
                                            completeAlready = v.status == 200 && v.length == offset &&
                                                              v.headers.value("x-orbit-sha256") == tag &&
                                                              v.headers.value("etag") == '"' + tag + '"';
                                        });
                    Q_UNUSED(head);
                    if (!completeAlready) {
                        file.resize(0);
                        QFile::remove(meta);
                        fail("File size changed. Select it again to restart.");
                    }
                }
                break;
            }
            if (!file.flush() || !file.seek(0))
                fail("Could not read the downloaded file.");
            const auto finalPath = openAfter ? directory + "/preview." + QFileInfo(name).suffix().toLower()
                                             : destination.toLocalFile();
            if (!openAfter && (QFileInfo(finalPath).absoluteFilePath().startsWith(base + QDir::separator()) ||
                               QFileInfo(finalPath).isSymLink()))
                fail("Choose a regular file outside Orbit’s private storage.");
            QSaveFile output(finalPath);
            if (!output.open(QIODevice::WriteOnly))
                fail("Cannot save to that location. Select another destination.");
            QCryptographicHash hash(QCryptographicHash::Sha256);
            progress->phase = 3;
            progress->done = 0;
            progress->total = file.size();
            while (!file.atEnd()) {
                checkCancelled(cancel);
                auto chunk = file.read(128 * 1024);
                if (chunk.isEmpty() || output.write(chunk) != chunk.size())
                    fail("Could not finish saving the verified file.");
                hash.addData(chunk);
                progress->done += chunk.size();
            }
            if (hash.result().toHex() != tag) {
                file.resize(0);
                QFile::remove(meta);
                fail("File integrity check failed. Select it again to restart.");
            }
            checkCancelled(cancel);
            if (!output.commit())
                fail("Could not publish the verified download.");
            file.close();
            QFile::remove(part);
            QFile::remove(meta);
            return {{"file", finalPath}};
        },
        [this, openAfter](const Result &r) {
            status = tr("Verified and saved to %1").arg(r["file"].toString());
            if (openAfter && !QDesktopServices::openUrl(QUrl::fromLocalFile(r["file"].toString())))
                status = tr("Saved, but the default viewer could not open the file.");
        });
}
