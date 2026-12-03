// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <QByteArray>
#include <QMap>
#include <QString>
#include <QUrl>
#include <atomic>
#include <functional>
#include <memory>

namespace OrbitPersonal {
struct Device {
    QString host, id, label;
    int port = 0;
    QByteArray fingerprint, token;
};
Device parseSetup(const QString &value);
QString setupString(const Device &device);
QString endpointLabel(const Device &device);
struct Response {
    int status = 0;
    qint64 length = 0;
    QMap<QByteArray, QByteArray> headers;
    QByteArray body;
};
using Cancellation = std::shared_ptr<std::atomic_bool>;
using OnHeaders = std::function<void(const Response &)>;
using OnData = std::function<void(const QByteArray &)>;
Response request(const Device &device, const QByteArray &method, const QUrl &route, const QByteArray &payload,
                 const Cancellation &cancel, const QByteArray &extra = {}, OnHeaders headers = {},
                 OnData data = {});
void requireOk(int status);
void checkCancelled(const Cancellation &cancel);
} // namespace OrbitPersonal
