#include "portalfilepicker.h"

#include <QCoreApplication>
#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusMetaType>
#include <QDBusPendingCall>
#include <QDBusPendingCallWatcher>
#include <QDBusPendingReply>
#include <QDir>
#include <QFile>
#include <QUrl>

namespace {

constexpr auto kPortalService = "org.freedesktop.portal.Desktop";
constexpr auto kPortalPath = "/org/freedesktop/portal/desktop";
constexpr auto kFileChooserIface = "org.freedesktop.portal.FileChooser";
constexpr auto kRequestIface = "org.freedesktop.portal.Request";

struct PortalFilterPattern {
    uint type = 0; // 0 = glob
    QString pattern;
};

struct PortalFilter {
    QString name;
    QList<PortalFilterPattern> patterns;
};

QDBusArgument &operator<<(QDBusArgument &arg, const PortalFilterPattern &p) {
    arg.beginStructure();
    arg << p.type << p.pattern;
    arg.endStructure();
    return arg;
}

const QDBusArgument &operator>>(const QDBusArgument &arg, PortalFilterPattern &p) {
    arg.beginStructure();
    arg >> p.type >> p.pattern;
    arg.endStructure();
    return arg;
}

QDBusArgument &operator<<(QDBusArgument &arg, const PortalFilter &f) {
    arg.beginStructure();
    arg << f.name << f.patterns;
    arg.endStructure();
    return arg;
}

const QDBusArgument &operator>>(const QDBusArgument &arg, PortalFilter &f) {
    arg.beginStructure();
    arg >> f.name >> f.patterns;
    arg.endStructure();
    return arg;
}

void registerPortalTypes() {
    static bool done = false;
    if (done)
        return;
    done = true;
    qDBusRegisterMetaType<PortalFilterPattern>();
    qDBusRegisterMetaType<QList<PortalFilterPattern>>();
    qDBusRegisterMetaType<PortalFilter>();
    qDBusRegisterMetaType<QList<PortalFilter>>();
}

} // namespace

Q_DECLARE_METATYPE(PortalFilterPattern)
Q_DECLARE_METATYPE(QList<PortalFilterPattern>)
Q_DECLARE_METATYPE(PortalFilter)
Q_DECLARE_METATYPE(QList<PortalFilter>)

PortalFilePicker::PortalFilePicker(QObject *parent)
    : FilePicker(parent),
      m_watcher(kPortalService, QDBusConnection::sessionBus(),
                QDBusServiceWatcher::WatchForOwnerChange, this) {
    registerPortalTypes();
    connect(&m_watcher, &QDBusServiceWatcher::serviceOwnerChanged, this, [this] {
        // Portal died or restarted while a dialog was open; clear pending state cleanly.
        if (m_callback)
            finish({});
    });
}

void PortalFilePicker::pickFile(const QString &title, const QString &startDir,
                                const QString &filterName, const QStringList &patterns,
                                Callback onPicked) {
    openChooser("OpenFile", title, startDir, false, {}, filterName, patterns, std::move(onPicked));
}

void PortalFilePicker::pickDirectory(const QString &title, const QString &startDir,
                                     Callback onPicked) {
    openChooser("OpenFile", title, startDir, true, {}, {}, {}, std::move(onPicked));
}

void PortalFilePicker::saveFile(const QString &title, const QString &startDir,
                                const QString &suggestedName, const QString &filterName,
                                const QStringList &patterns, Callback onPicked) {
    openChooser("SaveFile", title, startDir, false, suggestedName, filterName, patterns, std::move(onPicked));
}

void PortalFilePicker::openChooser(const QString &method, const QString &title,
                                   const QString &startDir, bool directory,
                                   const QString &suggestedName,
                                   const QString &filterName,
                                   const QStringList &patterns, Callback onPicked) {
    if (m_callback)
        finish({});
    const quint64 reqSeq = ++m_requestSeq;
    m_callback = std::move(onPicked);

    auto bus = QDBusConnection::sessionBus();
    if (!bus.isConnected()) {
        finish({});
        return;
    }

    const QString token = QString("migaki_%1_%2").arg(QCoreApplication::applicationPid()).arg(++m_tokenCounter);
    QString sender = bus.baseService();
    if (sender.startsWith(':'))
        sender.remove(0, 1);
    sender.replace('.', '_');
    m_requestPath = QString("/org/freedesktop/portal/desktop/request/%1/%2").arg(sender, token);

    bus.connect(kPortalService, m_requestPath, kRequestIface, "Response",
                this, SLOT(onPortalResponse(uint,QVariantMap)));

    QVariantMap options;
    options.insert("handle_token", token);
    options.insert("modal", true);
    if (method == "OpenFile")
        options.insert("directory", directory);
    if (!suggestedName.isEmpty())
        options.insert("current_name", suggestedName);

    const QString dir = QDir(startDir).exists() ? startDir : QDir::homePath();
    QByteArray encoded = QFile::encodeName(dir);
    encoded.append('\0');
    options.insert("current_folder", encoded);

    if (!directory && !patterns.isEmpty()) {
        PortalFilter filter;
        filter.name = filterName;
        for (const QString &pat : patterns)
            filter.patterns.append({0u, pat});
        PortalFilter allFiles;
        allFiles.name = tr("All files");
        allFiles.patterns.append({0u, "*"});
        QList<PortalFilter> filters{filter, allFiles};
        options.insert("filters", QVariant::fromValue(filters));
    }

    QDBusMessage msg = QDBusMessage::createMethodCall(
        kPortalService, kPortalPath, kFileChooserIface, method);
    msg.setArguments({QString(), title, options});
    QDBusPendingCall call = bus.asyncCall(msg);
    auto *watcher = new QDBusPendingCallWatcher(call, this);
    connect(watcher, &QDBusPendingCallWatcher::finished, this, [this, watcher, reqSeq] {
        watcher->deleteLater();
        if (reqSeq != m_requestSeq)
            return;
        QDBusPendingReply<QDBusObjectPath> reply = *watcher;
        if (reply.isError()) {
            finish({});
            return;
        }
        const QString actualPath = reply.value().path();
        if (!actualPath.isEmpty() && actualPath != m_requestPath) {
            auto bus = QDBusConnection::sessionBus();
            bus.disconnect(kPortalService, m_requestPath, kRequestIface, "Response",
                           this, SLOT(onPortalResponse(uint,QVariantMap)));
            m_requestPath = actualPath;
            bus.connect(kPortalService, m_requestPath, kRequestIface, "Response",
                        this, SLOT(onPortalResponse(uint,QVariantMap)));
        }
    });
}

void PortalFilePicker::onPortalResponse(uint response, const QVariantMap &results) {
    if (response != 0) {
        finish({});
        return;
    }
    const QStringList uris = results.value("uris").toStringList();
    if (uris.isEmpty()) {
        finish({});
        return;
    }
    const QUrl url(uris.first());
    finish(url.isLocalFile() ? url.toLocalFile() : uris.first());
}

void PortalFilePicker::disconnectRequest() {
    if (m_requestPath.isEmpty())
        return;
    QDBusConnection::sessionBus().disconnect(
        kPortalService, m_requestPath, kRequestIface, "Response",
        this, SLOT(onPortalResponse(uint,QVariantMap)));
    m_requestPath.clear();
}

void PortalFilePicker::finish(const QString &path) {
    ++m_requestSeq;
    disconnectRequest();
    auto cb = std::move(m_callback);
    m_callback = nullptr;
    if (cb)
        cb(path);
}
