#pragma once

#include <QByteArray>
#include <QHash>
#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QProcessEnvironment>
#include <QStringList>
#include <QTimer>
#include <functional>

// Persistent NDJSON RPC worker running `python3 -m core worker`.
// Eliminates per-call Python startup overhead while draining stderr safely
// (16 KiB tail cap) and enforcing per-request timeouts.
class CoreWorker : public QObject {
    Q_OBJECT

public:
    using JsonCallback = std::function<void(const QJsonObject &obj, bool ok, const QString &err)>;

    explicit CoreWorker(QObject *parent = nullptr);
    ~CoreWorker() override;

    void setEnvironment(const QString &repoRoot, const QProcessEnvironment &env);
    const QProcessEnvironment &env() const { return m_env; }
    QString repoRoot() const { return m_repoRoot; }

    bool ensureStarted();
    void stop();

    void runJson(const QStringList &args, JsonCallback cb);
    void runJsonWithStdin(const QStringList &args, const QString &stdinData, JsonCallback cb);

private:
    void onReadyReadStdout();
    void failPending(const QString &reason);
    void checkTimeouts();

    QString m_repoRoot;
    QProcessEnvironment m_env;
    QProcess *m_proc = nullptr;
    QByteArray m_stdoutBuf;
    QByteArray m_stderrBuf;
    int m_nextReqId = 1;
    QHash<int, JsonCallback> m_pendingReqs;
    QHash<int, qint64> m_pendingDeadlines;
    QTimer m_watchdogTimer;
};
