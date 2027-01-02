#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QString>
#include <cstdint>
#include <sys/types.h>

namespace migaki {

// High-resolution filesystem signature (inode + size + mtime sec/nsec) so
// same-millisecond, same-size writes by Python are never falsely skipped.
struct FileStatSig {
    bool exists = false;
    uint64_t ino = 0;
    int64_t size = -1;
    int64_t mtimeSec = -1;
    int64_t mtimeNsec = -1;

    bool operator==(const FileStatSig &o) const {
        return exists == o.exists && ino == o.ino && size == o.size
               && mtimeSec == o.mtimeSec && mtimeNsec == o.mtimeNsec;
    }
    bool operator!=(const FileStatSig &o) const { return !(*this == o); }
};

FileStatSig statFileSig(const QString &path);

// Cross-process advisory lock compatible with core/store.py's flock on
// "<path>.lock". Uses bounded non-reentrant sleep backoff (never calls
// QCoreApplication::processEvents(), eliminating re-entrancy races).
class StateFileLock {
public:
    StateFileLock() = default;
    ~StateFileLock();
    StateFileLock(const StateFileLock &) = delete;
    StateFileLock &operator=(const StateFileLock &) = delete;

    bool acquire(const QString &statePath, int timeoutMs, QString &err);
    void release();

private:
    int m_fd = -1;
};

// Rotate up to 5 hardlinked `.bak` snapshots atomically, matching core/store.py.
bool rotateBackupAtomic(const QString &path, const QByteArray &existingBytes, int keep = 5);

// Atomically write `payload` with mode 0600, fsync(file), rename, fsync(parentDir).
bool writeFileAtomicSecure(const QString &path, const QByteArray &payload, QString &err);

// True if two JSON objects are semantically equal (ignoring indent/key-order differences).
bool jsonObjectsEqual(const QByteArray &existingRaw, const QJsonObject &candidate);

// Normalize BOOL_FIELDS passed from QML/JS (e.g. boolean false -> "0", true -> "1").
bool isBoolGameField(const QString &field);
QJsonValue normalizeGameFieldValue(const QString &field, const QVariant &value);

} // namespace migaki
