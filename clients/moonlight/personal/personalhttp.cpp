// SPDX-License-Identifier: GPL-3.0-only
#include "personalhttp.h"
#include <QCryptographicHash>
#include <QDateTime>
#include <QElapsedTimer>
#include <QNetworkProxy>
#include <QRegularExpression>
#include <QSslSocket>
#include <stdexcept>

namespace OrbitPersonal {
static void fail(const char *reason) { throw std::runtime_error(reason); }

Device parseSetup(const QString &value) {
    const auto url = QUrl::fromEncoded(value.trimmed().toUtf8(), QUrl::StrictMode);
    static const QRegularExpression idFormat("^/[0-9a-f]{32}$");
    static const QRegularExpression credentials("^([0-9a-f]{64}):([A-Za-z0-9_-]{43})$");
    const auto match = credentials.match(url.fragment(QUrl::FullyEncoded));
    if (!url.isValid() || url.scheme() != "orbit-personal" || !url.userInfo().isEmpty() ||
        url.host().isEmpty() || url.port() < 1 || url.hasQuery() ||
        !idFormat.match(url.path(QUrl::FullyEncoded)).hasMatch() || !match.hasMatch() || value.size() > 1024)
        fail("Enter the setup URI issued on your own host.");
    return {url.host(),
            url.path().mid(1),
            {},
            url.port(),
            QByteArray::fromHex(match.captured(1).toLatin1()),
            match.captured(2).toLatin1()};
}
QString endpointLabel(const Device &d) {
    QUrl url;
    url.setHost(d.host);
    url.setPort(d.port);
    return url.authority(QUrl::FullyEncoded);
}
QString setupString(const Device &d) {
    return "orbit-personal://" + endpointLabel(d) + '/' + d.id + '#' + d.fingerprint.toHex() + ':' + d.token;
}
void requireOk(int s) {
    if (s == 401 || s == 403)
        fail("Access denied. Check this device’s grants or enroll it again.");
    if (s == 404)
        fail("The selected item or clipboard text is unavailable.");
    if (s == 409 || s == 412 || s == 416)
        fail("The file changed. Refresh the folder and retry the download.");
    if (s == 429)
        fail("The host is busy. Try again shortly.");
    if (s < 200 || s > 299)
        fail("The personal host could not complete this request.");
}
void checkCancelled(const Cancellation &cancel) {
    if (cancel->load())
        fail("Paused. Select the file again to resume.");
}

// One TLS socket per operation. No proxy, redirect, ambient credentials or HTTP
// request bytes until the peer's actual leaf DER matches the owner-issued pin.
Response request(const Device &d, const QByteArray &method, const QUrl &route, const QByteArray &payload,
                 const Cancellation &cancel, const QByteArray &extra, OnHeaders headers, OnData data) {
    checkCancelled(cancel);
    QSslSocket socket;
    socket.setProxy(QNetworkProxy::NoProxy);
    socket.setPeerVerifyMode(QSslSocket::QueryPeer);
    socket.setProtocol(QSsl::TlsV1_2OrLater);
    socket.connectToHostEncrypted(d.host, quint16(d.port));
    if (!socket.waitForEncrypted(8000))
        fail("Host offline or TLS unavailable. Check the LAN or private VPN connection.");
    const auto cert = socket.peerCertificate();
    auto now = QDateTime::currentDateTimeUtc();
    if (cert.isNull() || cert.digest(QCryptographicHash::Sha256) != d.fingerprint ||
        cert.effectiveDate() > now || cert.expiryDate() < now)
        fail("The host certificate does not match this enrollment or has expired.");
    QByteArray wire = method + ' ' + route.toEncoded() + " HTTP/1.1\r\nHost: " + endpointLabel(d).toLatin1() +
                      "\r\nAuthorization: Bearer " + d.token +
                      "\r\nConnection: close\r\nAccept-Encoding: identity\r\n" + extra;
    if (method == "PUT")
        wire += "Content-Type: application/json\r\nContent-Length: " + QByteArray::number(payload.size()) +
                "\r\n";
    wire += "\r\n" + payload;
    if (socket.write(wire) != wire.size())
        fail("Could not send the request to the host.");
    while (socket.bytesToWrite())
        if (!socket.waitForBytesWritten(8000))
            fail("Could not send the request to the host.");
    QByteArray pending;
    QElapsedTimer idle;
    idle.start();
    const qint64 timeout = data ? 15 * 60 * 1000 : 15000; // first download may need a whole-file hash
    auto readChunk = [&](qint64 timeoutMs) {
        for (;;) {
            checkCancelled(cancel);
            if (socket.bytesAvailable()) {
                idle.restart();
                return socket.read(64 * 1024);
            }
            if (socket.state() == QAbstractSocket::UnconnectedState)
                fail("Connection interrupted. Retry when the host is online.");
            if (idle.elapsed() > timeoutMs)
                fail("The host timed out. Check its connection and retry.");
            socket.waitForReadyRead(250);
        }
    };
    while (!pending.contains("\r\n\r\n")) {
        if (pending.size() > 32768)
            fail("Invalid response headers.");
        pending += readChunk(timeout);
    }
    auto headerEnd = pending.indexOf("\r\n\r\n");
    if (headerEnd > 32768)
        fail("Invalid response headers.");
    auto lines = pending.left(headerEnd).split('\n');
    pending.remove(0, headerEnd + 4);
    const auto status = lines.takeFirst().trimmed().split(' ');
    if (status.size() < 2 || !(status[0] == "HTTP/1.0" || status[0] == "HTTP/1.1"))
        fail("Invalid host response.");
    Response reply;
    reply.status = status[1].toInt();
    if (reply.status < 100 || reply.status > 599 || reply.status / 100 == 3)
        fail("Unexpected response or redirect from personal host.");
    for (const auto &line : lines) {
        auto split = line.indexOf(':');
        if (split < 1)
            fail("Invalid host response header.");
        auto key = line.left(split).trimmed().toLower();
        if (reply.headers.contains(key))
            fail("Duplicate host response header.");
        reply.headers.insert(key, line.mid(split + 1).trimmed());
    }
    bool valid = false;
    reply.length = reply.headers.value("content-length").toLongLong(&valid);
    if (!valid || reply.length < 0 || reply.headers.contains("transfer-encoding"))
        fail("The host did not supply a valid response length.");
    if (headers)
        headers(reply);
    if (method == "HEAD")
        return reply;
    if (!data && reply.length > 4 * 1024 * 1024)
        fail("Directory or message is too large for this view.");
    qint64 received = 0;
    while (received < reply.length) {
        checkCancelled(cancel);
        if (pending.isEmpty())
            pending = readChunk(30000);
        if (pending.size() > reply.length - received)
            fail("The response exceeded its declared length.");
        if (data)
            data(pending);
        else
            reply.body += pending;
        received += pending.size();
        pending.clear();
    }
    return reply;
}
} // namespace OrbitPersonal
