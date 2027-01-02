#include "jsonstore.h"

#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonParseError>
#include <QSet>
#include <QThread>
#include <QVariant>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

namespace migaki {

FileStatSig statFileSig(const QString &path) {
    FileStatSig sig;
    const QByteArray native = QFile::encodeName(path);
    struct stat st{};
    if (::stat(native.constData(), &st) != 0)
        return sig;
    sig.exists = true;
    sig.ino = static_cast<uint64_t>(st.st_ino);
    sig.size = static_cast<int64_t>(st.st_size);
    sig.mtimeSec = static_cast<int64_t>(st.st_mtim.tv_sec);
    sig.mtimeNsec = static_cast<int64_t>(st.st_mtim.tv_nsec);
    return sig;
}

StateFileLock::~StateFileLock() {
    release();
}

bool StateFileLock::acquire(const QString &statePath, int timeoutMs, QString &err) {
    const QString lockPath = statePath + QStringLiteral(".lock");
    QDir().mkpath(QFileInfo(lockPath).absolutePath());
    const QByteArray native = QFile::encodeName(lockPath);
    m_fd = ::open(native.constData(), O_CREAT | O_RDWR | O_CLOEXEC, 0600);
    if (m_fd < 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        return false;
    }
    QElapsedTimer elapsed;
    elapsed.start();
    while (true) {
        if (::flock(m_fd, LOCK_EX | LOCK_NB) == 0)
            return true;
        if (errno != EWOULDBLOCK && errno != EINTR) {
            err = QString::fromLocal8Bit(std::strerror(errno));
            release();
            return false;
        }
        if (elapsed.elapsed() >= timeoutMs) {
            err = QStringLiteral("timed out waiting for state lock");
            release();
            return false;
        }
        // Non-reentrant bounded sleep: avoids nested processEvents() callback
        // re-entrancy while another mutation holds the state lock.
        QThread::msleep(2);
    }
}

void StateFileLock::release() {
    if (m_fd >= 0) {
        ::flock(m_fd, LOCK_UN);
        ::close(m_fd);
        m_fd = -1;
    }
}

static void fsyncDir(const QString &dirPath) {
    const QByteArray nativeDir = QFile::encodeName(dirPath);
    const int dfd = ::open(nativeDir.constData(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd >= 0) {
        ::fsync(dfd);
        ::close(dfd);
    }
}

bool writeFileAtomicSecure(const QString &path, const QByteArray &payload, QString &err) {
    const QFileInfo fi(path);
    const QString parentDir = fi.absolutePath();
    if (!QDir().mkpath(parentDir)) {
        err = QStringLiteral("cannot create directory");
        return false;
    }
    QByteArray buf = QFile::encodeName(parentDir + QStringLiteral("/.migaki-") + fi.fileName() + QStringLiteral("-XXXXXX"));
    const int fd = ::mkostemp(buf.data(), O_CLOEXEC);
    if (fd < 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        return false;
    }
    ::fchmod(fd, 0600);
    const char *ptr = payload.constData();
    qsizetype remaining = payload.size();
    while (remaining > 0) {
        const ssize_t n = ::write(fd, ptr, static_cast<size_t>(remaining));
        if (n < 0) {
            if (errno == EINTR)
                continue;
            err = QString::fromLocal8Bit(std::strerror(errno));
            ::close(fd);
            ::unlink(buf.constData());
            return false;
        }
        ptr += n;
        remaining -= n;
    }
    if (::fsync(fd) != 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        ::close(fd);
        ::unlink(buf.constData());
        return false;
    }
    ::close(fd);
    const QByteArray dstNative = QFile::encodeName(path);
    if (::rename(buf.constData(), dstNative.constData()) != 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        ::unlink(buf.constData());
        return false;
    }
    fsyncDir(parentDir);
    return true;
}

bool rotateBackupAtomic(const QString &path, const QByteArray &existingBytes, int keep) {
    if (keep < 1)
        return true;
    const QByteArray srcNative = QFile::encodeName(path);
    const QByteArray bakNative = QFile::encodeName(path + QStringLiteral(".bak"));
    // Shift older slots .bak.4 -> .bak.5, ..., .bak -> .bak.1 atomically.
    for (int i = keep; i >= 2; --i) {
        const QByteArray older = QFile::encodeName(QStringLiteral("%1.bak.%2").arg(path).arg(i - 1));
        const QByteArray target = QFile::encodeName(QStringLiteral("%1.bak.%2").arg(path).arg(i));
        if (::access(older.constData(), F_OK) == 0)
            ::rename(older.constData(), target.constData());
    }
    if (::access(bakNative.constData(), F_OK) == 0) {
        const QByteArray firstSlot = QFile::encodeName(path + QStringLiteral(".bak.1"));
        ::rename(bakNative.constData(), firstSlot.constData());
    }
    // Prefer hardlink + rename (zero copy, instant); fall back to atomic secure write.
    const QByteArray tmpBak = QFile::encodeName(path + QStringLiteral(".bak.link.tmp"));
    ::unlink(tmpBak.constData());
    if (::link(srcNative.constData(), tmpBak.constData()) == 0) {
        if (::rename(tmpBak.constData(), bakNative.constData()) == 0) {
            fsyncDir(QFileInfo(path).absolutePath());
            return true;
        }
        ::unlink(tmpBak.constData());
    }
    QString err;
    return writeFileAtomicSecure(path + QStringLiteral(".bak"), existingBytes, err);
}

bool jsonObjectsEqual(const QByteArray &existingRaw, const QJsonObject &candidate) {
    QJsonParseError perr{};
    const QJsonDocument doc = QJsonDocument::fromJson(existingRaw, &perr);
    if (perr.error != QJsonParseError::NoError || !doc.isObject())
        return false;
    return doc.object() == candidate;
}

bool isBoolGameField(const QString &field) {
    static const QSet<QString> kBoolFields = {
        QStringLiteral("hud"), QStringLiteral("upscale"), QStringLiteral("shaders"),
        QStringLiteral("wayland"), QStringLiteral("wow64"),
        QStringLiteral("hud_fps"), QStringLiteral("hud_frametime"), QStringLiteral("hud_graph"),
        QStringLiteral("hud_gpu"), QStringLiteral("hud_cpu"), QStringLiteral("hud_ram"),
        QStringLiteral("hud_vram"), QStringLiteral("hud_temp"), QStringLiteral("hud_power"),
    };
    return kBoolFields.contains(field);
}

QJsonValue normalizeGameFieldValue(const QString &field, const QVariant &value) {
    if (isBoolGameField(field)) {
        if (value.typeId() == QMetaType::Bool)
            return value.toBool() ? QStringLiteral("1") : QStringLiteral("0");
        const QString s = value.toString().trimmed().toLower();
        if (s == QStringLiteral("true") || s == QStringLiteral("1") || s == QStringLiteral("yes") || s == QStringLiteral("on"))
            return QStringLiteral("1");
        if (s == QStringLiteral("false") || s == QStringLiteral("0") || s == QStringLiteral("no") || s == QStringLiteral("off"))
            return QStringLiteral("0");
        return s;
    }
    return QJsonValue::fromVariant(value);
}

} // namespace migaki
