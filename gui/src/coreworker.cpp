#include "coreworker.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonParseError>

CoreWorker::CoreWorker(QObject *parent)
    : QObject(parent) {
    m_watchdogTimer.setInterval(1000);
    m_watchdogTimer.setSingleShot(false);
    connect(&m_watchdogTimer, &QTimer::timeout, this, &CoreWorker::checkTimeouts);
}

CoreWorker::~CoreWorker() {
    stop();
}

void CoreWorker::setEnvironment(const QString &repoRoot, const QProcessEnvironment &env) {
    m_repoRoot = repoRoot;
    m_env = env;
}

bool CoreWorker::ensureStarted() {
    if (m_repoRoot.isEmpty())
        return false;
    if (m_proc && m_proc->state() != QProcess::NotRunning)
        return true;

    stop();
    auto *proc = new QProcess(this);
    proc->setProcessEnvironment(m_env);
    m_proc = proc;
    m_stdoutBuf.clear();
    m_stderrBuf.clear();

    connect(proc, &QProcess::readyReadStandardOutput, this, &CoreWorker::onReadyReadStdout);
    connect(proc, &QProcess::readyReadStandardError, this, [this, proc] {
        if (proc != m_proc)
            return;
        m_stderrBuf.append(proc->readAllStandardError());
        constexpr qsizetype kMaxStderrTail = 16 * 1024;
        if (m_stderrBuf.size() > kMaxStderrTail)
            m_stderrBuf.remove(0, m_stderrBuf.size() - kMaxStderrTail);
    });
    connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
        if (proc != m_proc)
            return;
        const QString err = proc->errorString();
        m_proc = nullptr;
        proc->deleteLater();
        failPending(err);
    });
    connect(proc, &QProcess::finished, this, [this, proc](int, QProcess::ExitStatus) {
        if (proc == m_proc) {
            onReadyReadStdout();
            m_stderrBuf.append(proc->readAllStandardError());
            const QString err = QString::fromUtf8(m_stderrBuf.trimmed());
            m_proc = nullptr;
            failPending(err.isEmpty() ? tr("Core worker exited unexpectedly.") : err);
        }
        proc->deleteLater();
    });
    proc->start(QStringLiteral("python3"), {QStringLiteral("-m"), QStringLiteral("core"), QStringLiteral("worker")});
    return true;
}

void CoreWorker::stop() {
    if (!m_proc)
        return;
    QProcess *proc = m_proc;
    m_proc = nullptr;
    proc->disconnect();
    if (proc->state() != QProcess::NotRunning) {
        proc->closeWriteChannel();
        if (!proc->waitForFinished(250)) {
            proc->kill();
            proc->waitForFinished(250);
        }
    }
    proc->deleteLater();
    m_stdoutBuf.clear();
    m_stderrBuf.clear();
    m_pendingReqs.clear();
    m_pendingDeadlines.clear();
    m_watchdogTimer.stop();
}

void CoreWorker::failPending(const QString &reason) {
    const auto pending = std::move(m_pendingReqs);
    m_pendingReqs.clear();
    m_pendingDeadlines.clear();
    m_watchdogTimer.stop();
    for (auto it = pending.begin(); it != pending.end(); ++it) {
        if (it.value())
            it.value()({}, false, reason);
    }
}

void CoreWorker::checkTimeouts() {
    if (m_pendingReqs.isEmpty()) {
        m_watchdogTimer.stop();
        return;
    }
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    QList<int> expired;
    for (auto it = m_pendingDeadlines.constBegin(); it != m_pendingDeadlines.constEnd(); ++it) {
        if (now >= it.value())
            expired.append(it.key());
    }
    for (int id : expired) {
        m_pendingDeadlines.remove(id);
        JsonCallback cb = m_pendingReqs.take(id);
        if (cb)
            cb({}, false, tr("Core request timed out."));
    }
    if (m_pendingReqs.isEmpty())
        m_watchdogTimer.stop();
}

void CoreWorker::onReadyReadStdout() {
    if (!m_proc)
        return;
    m_stdoutBuf.append(m_proc->readAllStandardOutput());
    qsizetype offset = 0;
    const qsizetype total = m_stdoutBuf.size();
    while (offset < total) {
        const qsizetype nl = m_stdoutBuf.indexOf('\n', offset);
        if (nl < 0)
            break;
        const QByteArray line = m_stdoutBuf.mid(offset, nl - offset).trimmed();
        offset = nl + 1;
        if (line.isEmpty())
            continue;
        QJsonParseError perr{};
        const auto doc = QJsonDocument::fromJson(line, &perr);
        if (!doc.isObject())
            continue;
        const QJsonObject resp = doc.object();
        const int id = resp.value("id").toInt(-1);
        const auto it = m_pendingReqs.find(id);
        if (it == m_pendingReqs.end())
            continue;
        JsonCallback cb = std::move(it.value());
        m_pendingReqs.erase(it);
        m_pendingDeadlines.remove(id);
        if (m_pendingReqs.isEmpty())
            m_watchdogTimer.stop();
        if (cb) {
            const bool ok = resp.value("ok").toBool();
            const QJsonObject data = resp.value("data").toObject();
            const QString err = resp.value("error").toString();
            cb(data, ok, err);
        }
    }
    if (offset > 0) {
        if (offset >= m_stdoutBuf.size())
            m_stdoutBuf.clear();
        else
            m_stdoutBuf.remove(0, offset);
    }
}

void CoreWorker::runJson(const QStringList &args, JsonCallback cb) {
    runJsonWithStdin(args, QString(), std::move(cb));
}

void CoreWorker::runJsonWithStdin(const QStringList &args, const QString &stdinData, JsonCallback cb) {
    if (m_repoRoot.isEmpty()) {
        if (cb)
            cb({}, false, tr("Migaki repository root not found."));
        return;
    }
    if (!ensureStarted()) {
        if (cb)
            cb({}, false, tr("Failed to start core worker."));
        return;
    }
    const int id = m_nextReqId++;
    if (cb) {
        const QString cmd = args.value(0);
        const bool isLongOp = cmd.startsWith("catalog-") || cmd.startsWith("f95-")
                              || cmd.startsWith("provider-") || cmd.startsWith("update-")
                              || cmd.startsWith("saves-") || cmd.startsWith("library-")
                              || cmd.startsWith("prefix-") || cmd.startsWith("tools-")
                              || cmd.startsWith("unren-") || cmd.startsWith("rpgmaker-")
                              || cmd == "scan-folder" || cmd == "apply-upgrade"
                              || cmd == "gpus" || cmd == "icon";
        const qint64 timeoutMs = isLongOp ? 300000 : 45000;
        m_pendingReqs.insert(id, std::move(cb));
        m_pendingDeadlines.insert(id, QDateTime::currentMSecsSinceEpoch() + timeoutMs);
        if (!m_watchdogTimer.isActive())
            m_watchdogTimer.start();
    }

    QJsonArray jargs;
    for (const QString &a : args)
        jargs.append(a);
    QJsonObject req;
    req.insert("id", id);
    req.insert("args", jargs);
    if (!stdinData.isNull())
        req.insert("stdin", stdinData);
    QByteArray wire = QJsonDocument(req).toJson(QJsonDocument::Compact);
    wire.append('\n');
    m_proc->write(wire);
}
