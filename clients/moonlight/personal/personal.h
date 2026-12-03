// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include "personalhttp.h"
#include <QFutureWatcher>
#include <QJsonObject>
#include <QObject>
#include <QTimer>
#include <QVariant>

class Personal : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap view READ view NOTIFY changed)
  public:
    explicit Personal(QObject *parent = nullptr);
    ~Personal();
    QVariantMap view() const;
    Q_INVOKABLE void enroll(QString setup);
    Q_INVOKABLE void selectDevice(int index);
    Q_INVOKABLE void forget();
    Q_INVOKABLE void refresh();
    Q_INVOKABLE void browse(QString root, QString path);
    Q_INVOKABLE void sendClipboard();
    Q_INVOKABLE void copyClipboard();
    Q_INVOKABLE void download(QString name, QUrl destination, bool openAfter);
    Q_INVOKABLE QUrl suggestedFile(QString name) const;
    Q_INVOKABLE bool canOpen(QString name) const;
    Q_INVOKABLE void pause();
  signals:
    void changed();

  private:
    struct Progress {
        std::atomic<qint64> done{0}, total{-1};
        std::atomic<int> phase{0};
    };
    using Result = QVariantMap;
    using Work =
        std::function<Result(const OrbitPersonal::Cancellation &, const std::shared_ptr<Progress> &)>;
    void run(QString label, Work task, std::function<void(const Result &)> finish);
    void info(const OrbitPersonal::Device &, bool remember);
    void reset();
    void persist();
    void message(QString text);
    bool granted(const QString &grant) const;
    QList<OrbitPersonal::Device> devices;
    int selected = -1;
    QString storage, status, root, path;
    QByteArray lastDeviceFile;
    QStringList grants;
    QVariantList roots, entries;
    bool online = false;
    QFutureWatcher<Result> future;
    QTimer timer;
    OrbitPersonal::Cancellation cancel;
    std::shared_ptr<Progress> progress;
    std::function<void(const Result &)> finished;
};
