#include "backend.h"
#include "backend_internal.h"
#include "coreworker.h"
#include "filepicker.h"
#include "gamelistmodel.h"
#include "jsonstore.h"
#include "memoryscanner.h"
#include "rpgeditorserver.h"
#include "theme.h"
#include "translator.h"

#include <QClipboard>
#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDateTime>
#include <QDesktopServices>
#include <QDir>
#include <QElapsedTimer>
#include <QEventLoop>
#include <QFile>
#include <QFileInfo>
#include <QFileSystemWatcher>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonParseError>
#include <QPointer>
#include <QRegularExpression>
#include <QSaveFile>
#include <QStandardPaths>
#include <QThread>
#include <QUrl>
#include <algorithm>
#include <cerrno>
#include <csignal>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/types.h>
#include <unistd.h>
#include <vector>

using migaki::StateFileLock;
using namespace migaki::backend_detail;

void Backend::refreshSaves() {
    if (m_selectedGid.isEmpty() || m_demoMode)
        return;
    const QString gid = m_selectedGid;
    m_savesBusyGids.insert(gid);
    emit savesChanged();
    runCoreJson({"saves-inspect", "--gid", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        m_savesBusyGids.remove(gid);
        if (m_selectedGid != gid) {
            emit savesChanged();
            return;
        }
        if (ok)
            m_savesState = obj.toVariantMap();
        else
            m_savesState = QVariantMap{{"ok", false}, {"error", err}};
        emit savesChanged();
    });
}

void Backend::openSaveFolder() {
    const QString dir = m_savesState.value("primary_dir").toString().trimmed();
    if (!dir.isEmpty() && QDir(dir).exists())
        QDesktopServices::openUrl(QUrl::fromLocalFile(dir));
}

void Backend::browseCustomSavePath() {
    if (!m_picker || m_selectedGid.isEmpty())
        return;
    const QString gid = m_selectedGid;
    m_picker->pickDirectory(tr("Select Save Folder"), lastBrowseDir(), [this, gid](const QString &path) {
        if (path.isEmpty() || m_selectedGid != gid)
            return;
        rememberBrowseDir(path);
        if (updateField(QStringLiteral("save_path"), path))
            refreshSaves();
    });
}

void Backend::clearCustomSavePath() {
    if (m_selectedGid.isEmpty())
        return;
    if (updateField(QStringLiteral("save_path"), QString()))
        refreshSaves();
}

void Backend::createSaveSnapshot(const QString &label) {
    if (m_selectedGid.isEmpty() || savesBusy())
        return;
    const QString gid = m_selectedGid;
    m_savesBusyGids.insert(gid);
    emit savesChanged();
    QStringList args{"saves-snapshot", "--gid", gid};
    if (!label.trimmed().isEmpty())
        args << "--label" << label.trimmed();
    runCoreJson(args, [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        m_savesBusyGids.remove(gid);
        if (m_selectedGid != gid)
            return;
        emit savesChanged();
        if (!ok || !obj.value("ok").toBool()) {
            const QString msg = obj.value("error").toString(err);
            showToast(msg.isEmpty() ? tr("Could not create snapshot.") : msg, true);
            return;
        }
        showToast(tr("Snapshot created (%1 files).").arg(obj.value("total_files").toInt(0)));
        refreshSaves();
    });
}

void Backend::restoreSaveSnapshot(const QString &snapshotId) {
    if (m_selectedGid.isEmpty() || snapshotId.trimmed().isEmpty() || savesBusy())
        return;
    const QString gid = m_selectedGid;
    m_savesBusyGids.insert(gid);
    emit savesChanged();
    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson({"saves-restore", "--gid", gid, "--id", snapshotId.trimmed()},
                [this, gid, locker](const QJsonObject &obj, bool ok, const QString &err) {
                    m_savesBusyGids.remove(gid);
                    if (m_selectedGid != gid)
                        return;
                    emit savesChanged();
                    if (!ok || !obj.value("ok").toBool()) {
                        const QString msg = obj.value("error").toString(err);
                        showToast(msg.isEmpty() ? tr("Could not restore snapshot.") : msg, true);
                        return;
                    }
                    showToast(tr("Restored %1 save file(s).").arg(obj.value("restored").toInt(0)));
                    refreshSaves();
                });
}

void Backend::deleteSaveSnapshot(const QString &snapshotId) {
    if (m_selectedGid.isEmpty() || snapshotId.trimmed().isEmpty() || savesBusy())
        return;
    const QString gid = m_selectedGid;
    m_savesBusyGids.insert(gid);
    emit savesChanged();
    runCoreJson({"saves-delete", "--gid", gid, "--id", snapshotId.trimmed()},
                [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
                    m_savesBusyGids.remove(gid);
                    if (m_selectedGid != gid)
                        return;
                    emit savesChanged();
                    if (!ok || !obj.value("ok").toBool()) {
                        const QString msg = obj.value("error").toString(err);
                        showToast(msg.isEmpty() ? tr("Could not delete snapshot.") : msg, true);
                        return;
                    }
                    showToast(tr("Snapshot deleted."));
                    refreshSaves();
                });
}

void Backend::refreshPrefixInfo() {
    if (m_selectedGid.isEmpty() || m_demoMode)
        return;
    const QString gid = m_selectedGid;
    if (m_games.value(gid).toObject().value("runner").toString("proton") != "proton")
        return;
    m_prefixBusyGids.insert(gid);
    emit prefixChanged();
    runCoreJson({"prefix-info", "--gid", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &) {
        m_prefixBusyGids.remove(gid);
        if (m_selectedGid != gid)
            return;
        if (ok)
            m_prefixInfo = obj.toVariantMap();
        emit prefixChanged();
    });
}

void Backend::startPrefixToolProcess(const QString &tool, const QStringList &verbs) {
    if (m_selectedGid.isEmpty() || m_prefixToolProc || m_prefixCmdResolving)
        return;
    const QString gid = m_selectedGid;
    m_prefixCmdResolving = true;
    emit prefixChanged();
    QStringList args{"prefix-cmd", "--gid", gid, "--tool", tool};
    for (const QString &v : verbs)
        args << "--verb" << v;
    runCoreJson(args, [this, tool](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok || !obj.value("ok").toBool()) {
            m_prefixCmdResolving = false;
            emit prefixChanged();
            const QString msg = obj.value("error").toString(err);
            showToast(msg.isEmpty() ? tr("Failed to start %1.").arg(tool) : msg, true);
            return;
        }
        QStringList argv;
        for (const QJsonValue &v : obj.value("argv").toArray())
            argv.append(v.toString());
        if (argv.isEmpty()) {
            m_prefixCmdResolving = false;
            emit prefixChanged();
            return;
        }
        QProcessEnvironment env = coreEnv();
        const QJsonObject envObj = obj.value("env").toObject();
        for (auto it = envObj.constBegin(); it != envObj.constEnd(); ++it)
            env.insert(it.key(), it.value().toString());

        constexpr qsizetype kMaxPrefixLogChars = 262144;
        auto appendCapped = [this, kMaxPrefixLogChars](const QString &chunk) {
            if (chunk.isEmpty())
                return;
            m_prefixToolLog.append(chunk);
            if (m_prefixToolLog.size() > kMaxPrefixLogChars)
                m_prefixToolLog = m_prefixToolLog.right(kMaxPrefixLogChars);
        };

        auto *proc = new QProcess(this);
        proc->setProcessEnvironment(env);
        proc->setProcessChannelMode(QProcess::MergedChannels);
        proc->setChildProcessModifier([]() { ::setsid(); });
        m_prefixToolProc = proc;
        m_prefixCmdResolving = false;
        appendCapped(QStringLiteral("$ %1\n").arg(argv.join(' ')));
        emit prefixChanged();

        connect(proc, &QProcess::readyReadStandardOutput, this, [this, proc, appendCapped] {
            appendCapped(QString::fromUtf8(proc->readAllStandardOutput()));
            emit prefixChanged();
        });
        connect(proc, &QProcess::errorOccurred, this,
                [this, proc, tool, appendCapped](QProcess::ProcessError error) {
                    if (error != QProcess::FailedToStart)
                        return;
                    if (m_prefixToolProc == proc)
                        m_prefixToolProc = nullptr;
                    appendCapped(tr("Failed to start %1: %2\n").arg(tool, proc->errorString()));
                    proc->deleteLater();
                    emit prefixChanged();
                    showToast(tr("Failed to start %1.").arg(tool), true);
                });
        connect(proc, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this,
                [this, proc, tool, appendCapped](int code, QProcess::ExitStatus status) {
                    appendCapped(QString::fromUtf8(proc->readAllStandardOutput()));
                    if (m_prefixToolProc == proc)
                        m_prefixToolProc = nullptr;
                    proc->deleteLater();
                    emit prefixChanged();
                    if (status == QProcess::NormalExit && code == 0)
                        showToast(tr("%1 completed.").arg(tool));
                    else
                        showToast(tr("%1 exited with code %2.").arg(tool).arg(code), true);
                    refreshPrefixInfo();
                });
        const QString prog = argv.takeFirst();
        proc->start(prog, argv);
    });
}

void Backend::runPrefixWinecfg() {
    startPrefixToolProcess(QStringLiteral("winecfg"), {});
}

void Backend::runPrefixWinetricks(const QStringList &verbs) {
    startPrefixToolProcess(QStringLiteral("winetricks"), verbs);
}

void Backend::cancelPrefixTool() {
    if (!m_prefixToolProc)
        return;
    killProcessGroup(m_prefixToolProc, SIGTERM);
}

void Backend::clearPrefixToolLog() {
    if (m_prefixToolLog.isEmpty())
        return;
    m_prefixToolLog.clear();
    emit prefixChanged();
}

void Backend::resetIsolatedPrefix() {
    if (m_selectedGid.isEmpty() || m_prefixToolProc || m_prefixCmdResolving)
        return;
    const QString gid = m_selectedGid;
    m_prefixBusyGids.insert(gid);
    emit prefixChanged();
    runCoreJson({"prefix-reset", "--gid", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        m_prefixBusyGids.remove(gid);
        if (m_selectedGid != gid)
            return;
        emit prefixChanged();
        if (!ok || !obj.value("ok").toBool()) {
            const QString msg = obj.value("error").toString(err);
            showToast(msg.isEmpty() ? tr("Could not reset prefix.") : msg, true);
            return;
        }
        showToast(tr("Isolated prefix moved to Trash."));
        refreshPrefixInfo();
    });
}

void Backend::exportLibraryZip(bool includeCovers) {
    if (!m_picker || m_portableBusy)
        return;
    m_picker->saveFile(
        tr("Export Library"),
        QDir::homePath(),
        QStringLiteral("migaki-library.migaki.zip"),
        tr("Migaki Backup (*.migaki.zip *.zip)"),
        {QStringLiteral("*.migaki.zip"), QStringLiteral("*.zip")},
        [this, includeCovers](const QString &path) {
            if (path.isEmpty())
                return;
            m_portableBusy = true;
            emit portableChanged();
            QStringList args{"library-export", "--output", path, "--format", "zip"};
            if (includeCovers)
                args << "--include-covers";
            runCoreJson(args, [this](const QJsonObject &obj, bool ok, const QString &err) {
                m_portableBusy = false;
                emit portableChanged();
                if (!ok || !obj.value("ok").toBool()) {
                    const QString msg = obj.value("error").toString(err);
                    showToast(msg.isEmpty() ? tr("Export failed.") : msg, true);
                    return;
                }
                showToast(tr("Exported %Ln game(s).", "", obj.value("game_count").toInt(0)));
            });
        });
}

void Backend::exportLibraryCsv() {
    if (!m_picker || m_portableBusy)
        return;
    m_picker->saveFile(
        tr("Export CSV"),
        QDir::homePath(),
        QStringLiteral("migaki-library.csv"),
        tr("CSV (*.csv)"),
        {QStringLiteral("*.csv")},
        [this](const QString &path) {
            if (path.isEmpty())
                return;
            m_portableBusy = true;
            emit portableChanged();
            runCoreJson({"library-export", "--output", path, "--format", "csv"},
                        [this](const QJsonObject &obj, bool ok, const QString &err) {
                            m_portableBusy = false;
                            emit portableChanged();
                            if (!ok || !obj.value("ok").toBool()) {
                                const QString msg = obj.value("error").toString(err);
                                showToast(msg.isEmpty() ? tr("Export failed.") : msg, true);
                                return;
                            }
                            showToast(tr("Exported %Ln game(s).", "", obj.value("game_count").toInt(0)));
                        });
        });
}

void Backend::pickImportLibrary() {
    if (!m_picker || m_portableBusy)
        return;
    m_picker->pickFile(
        tr("Import Library"),
        QDir::homePath(),
        tr("Migaki Backup (*.migaki.zip *.zip)"),
        {QStringLiteral("*.migaki.zip"), QStringLiteral("*.zip")},
        [this](const QString &path) {
            if (path.isEmpty())
                return;
            m_portableBusy = true;
            emit portableChanged();
            runCoreJson({"library-import", "--input", path, "--mode", "merge", "--dry-run"},
                        [this](const QJsonObject &obj, bool ok, const QString &err) {
                            m_portableBusy = false;
                            if (!ok || !obj.value("ok").toBool()) {
                                m_importPreview.clear();
                                emit portableChanged();
                                const QString msg = obj.value("error").toString(err);
                                showToast(msg.isEmpty() ? tr("Invalid backup archive.") : msg, true);
                                return;
                            }
                            m_importPreview = obj.toVariantMap();
                            emit portableChanged();
                        });
        });
}

void Backend::applyImportLibrary(const QString &mode) {
    const QString path = m_importPreview.value("path").toString().trimmed();
    if (path.isEmpty() || m_portableBusy)
        return;
    const QString effMode = (mode == "replace") ? QStringLiteral("replace") : QStringLiteral("merge");
    m_portableBusy = true;
    emit portableChanged();
    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson({"library-import", "--input", path, "--mode", effMode},
                [this, locker](const QJsonObject &obj, bool ok, const QString &err) {
                    m_portableBusy = false;
                    m_importPreview.clear();
                    emit portableChanged();
                    if (!ok || !obj.value("ok").toBool()) {
                        const QString msg = obj.value("error").toString(err);
                        showToast(msg.isEmpty() ? tr("Import failed.") : msg, true);
                        return;
                    }
                    reloadFromDisk();
                    showToast(tr("Imported: %1 added, %2 updated.")
                                  .arg(obj.value("added").toInt(0))
                                  .arg(obj.value("updated").toInt(0)));
                });
}

void Backend::clearImportPreview() {
    if (m_importPreview.isEmpty())
        return;
    m_importPreview.clear();
    emit portableChanged();
}

void Backend::refreshDesktopShortcutStatus() {
    if (m_selectedGid.isEmpty() || m_demoMode) {
        if (m_desktopShortcutExists) {
            m_desktopShortcutExists = false;
            emit desktopShortcutChanged();
        }
        return;
    }
    const QString gid = m_selectedGid;
    runCoreJson({"desktop-entry-status", "--gid", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &) {
        if (m_selectedGid != gid)
            return;
        const bool exists = ok && obj.value("managed").toBool();
        if (m_desktopShortcutExists != exists) {
            m_desktopShortcutExists = exists;
            emit desktopShortcutChanged();
        }
    });
}

void Backend::toggleDesktopShortcut() {
    if (m_selectedGid.isEmpty() || m_demoMode)
        return;
    const QString gid = m_selectedGid;
    const QString cmd = m_desktopShortcutExists
                            ? QStringLiteral("desktop-entry-remove")
                            : QStringLiteral("desktop-entry-create");
    runCoreJson({cmd, "--gid", gid}, [this, gid, cmd](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok || !obj.value("ok").toBool()) {
            const QString msg = obj.value("error").toString(err);
            showToast(msg.isEmpty() ? tr("Desktop shortcut action failed.") : msg, true);
            return;
        }
        const bool created = (cmd == "desktop-entry-create");
        if (m_selectedGid == gid) {
            m_desktopShortcutExists = created;
            emit desktopShortcutChanged();
        }
        showToast(created ? tr("Desktop shortcut created.") : tr("Desktop shortcut removed."));
    });
}

void Backend::removeDesktopShortcutQuiet(const QString &gid) {
    if (m_demoMode || gid.isEmpty())
        return;
    runCoreJson({"desktop-entry-remove", "--gid", gid}, [this, gid](const QJsonObject &, bool, const QString &) {
        if (m_selectedGid == gid && m_desktopShortcutExists) {
            m_desktopShortcutExists = false;
            emit desktopShortcutChanged();
        }
    });
}
