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

QString Backend::clipboardText() const {
    if (auto *cb = QGuiApplication::clipboard())
        return cb->text().trimmed();
    return {};
}

void Backend::updateCascadePollTimer() {
    const bool needPoll = !m_demoMode && (m_updateDialogOpen || !m_pendingCascadeWatches.isEmpty());
    if (needPoll && !m_cascadeWatchTimer.isActive())
        m_cascadeWatchTimer.start();
    else if (!needPoll && m_cascadeWatchTimer.isActive())
        m_cascadeWatchTimer.stop();
}

void Backend::setUpdateDialogOpen(bool open) {
    if (m_updateDialogOpen == open)
        return;
    m_updateDialogOpen = open;
    updateCascadePollTimer();
    if (open)
        refreshCascadeDownloads();
}

void Backend::noteUpdateMirrorOpened(const QString &gid) {
    if (gid.isEmpty())
        return;
    QSet<QString> ids;
    for (const QVariant &v : m_rawCascadeItems) {
        const QString id = v.toMap().value("id").toString();
        if (!id.isEmpty())
            ids.insert(id);
    }
    m_mirrorBaselineIds.insert(gid, ids);
}

bool Backend::isArchiveFileName(const QString &name) {
    const QString low = name.toLower().trimmed();
    static const QStringList exts = {
        QStringLiteral(".zip"), QStringLiteral(".7z"), QStringLiteral(".rar"),
        QStringLiteral(".tar"), QStringLiteral(".tar.gz"), QStringLiteral(".tgz"),
        QStringLiteral(".tar.bz2"), QStringLiteral(".tbz2"),
        QStringLiteral(".tar.xz"), QStringLiteral(".txz"), QStringLiteral(".tar.zst"),
    };
    for (const QString &ext : exts) {
        if (low.endsWith(ext))
            return true;
    }
    return false;
}

QString Backend::defaultDownloadsDir() {
    const QString xdg = qEnvironmentVariable("XDG_DOWNLOAD_DIR").trimmed();
    if (!xdg.isEmpty() && QDir(xdg).exists())
        return xdg;
    const QString stdDl = QStandardPaths::writableLocation(QStandardPaths::DownloadLocation);
    if (!stdDl.isEmpty() && QDir(stdDl).exists())
        return stdDl;
    return QDir::homePath() + QStringLiteral("/Downloads");
}

bool Backend::scoreArchiveForGame(const QString &archiveName, const QString &gid) const {
    if (archiveName.trimmed().isEmpty() || gid.isEmpty() || !m_games.contains(gid))
        return false;
    const QJsonObject g = m_games.value(gid).toObject();
    const QJsonObject cat = g.value("catalog").toObject();

    const QString lowArchive = archiveName.toLower();
    // 1. DLsite code match (RJ/VJ/BJ + 6-8 digits)
    static const QRegularExpression dlsiteRe(QStringLiteral("(?:rj|vj|bj)\\d{6,8}"), QRegularExpression::CaseInsensitiveOption);
    QSet<QString> gameCodes;
    auto collectCodes = [&](const QString &txt) {
        auto it = dlsiteRe.globalMatch(txt);
        while (it.hasNext())
            gameCodes.insert(it.next().captured(0).toLower());
    };
    collectCodes(g.value("name").toString());
    collectCodes(g.value("path").toString());
    collectCodes(cat.value("preferred_title").toString());
    collectCodes(cat.value("original_name").toString());
    for (const QJsonValue &sv : cat.value("sources").toArray()) {
        const QJsonObject so = sv.toObject();
        if (so.value("provider").toString() == "dlsite") {
            const QString id = so.value("id").toString().toLower().trimmed();
            if (!id.isEmpty())
                gameCodes.insert(id);
        }
    }
    if (!gameCodes.isEmpty()) {
        auto it = dlsiteRe.globalMatch(lowArchive);
        while (it.hasNext()) {
            if (gameCodes.contains(it.next().captured(0).toLower()))
                return true;
        }
    }

    // 2. Normalized tokens + initials acronym match
    static const QRegularExpression nonAlnum(QStringLiteral("[^a-z0-9]+"));
    static const QSet<QString> stopWords = {
        QStringLiteral("the"), QStringLiteral("of"), QStringLiteral("a"), QStringLiteral("an"),
        QStringLiteral("in"), QStringLiteral("to"), QStringLiteral("and"), QStringLiteral("for"),
        QStringLiteral("with"), QStringLiteral("pc"), QStringLiteral("win"), QStringLiteral("windows"),
        QStringLiteral("linux"), QStringLiteral("mac"), QStringLiteral("full"), QStringLiteral("demo"),
        QStringLiteral("eng"), QStringLiteral("en"), QStringLiteral("jp"), QStringLiteral("ver"),
        QStringLiteral("version"), QStringLiteral("patch"), QStringLiteral("mod"), QStringLiteral("dlc"),
        QStringLiteral("final"), QStringLiteral("compressed"), QStringLiteral("public"),
    };
    auto tokenize = [&](const QString &raw) {
        QString s = raw.toLower();
        // Strip extension
        const int dot = s.lastIndexOf('.');
        if (dot > 0 && isArchiveFileName(s))
            s = s.left(dot);
        s.replace(nonAlnum, QStringLiteral(" "));
        QStringList out;
        for (const QString &tok : s.split(' ', Qt::SkipEmptyParts)) {
            if (tok.size() >= 2 && !stopWords.contains(tok) && !tok.at(0).isDigit())
                out.append(tok);
        }
        return out;
    };

    const QStringList archToks = tokenize(archiveName);
    if (archToks.isEmpty())
        return false;
    QSet<QString> archSet(archToks.begin(), archToks.end());
    const QString archCompact = archToks.join(QString());

    const QString path = g.value("path").toString();
    const QString folderBase = path.isEmpty() ? QString() : QFileInfo(gameFolderFor(g.value("runner").toString("proton"), path)).fileName();
    const QStringList titleSources = {
        g.value("name").toString(),
        cat.value("preferred_title").toString(),
        cat.value("original_name").toString(),
        folderBase,
    };
    for (const QString &title : titleSources) {
        if (title.trimmed().isEmpty())
            continue;
        // Split subtitle (e.g. "Spooky Milk Life: Reborn" -> also test "Spooky Milk Life")
        QStringList variants = {title};
        const int colon = title.indexOf(':');
        if (colon > 2)
            variants.append(title.left(colon));
        for (const QString &v : variants) {
            const QStringList tToks = tokenize(v);
            if (tToks.isEmpty())
                continue;
            // Exact/prefix compact match (e.g. "SummerinFlimVillage" or "SpookyMilkLife")
            const QString tCompact = tToks.join(QString());
            if (tCompact.size() >= 6 && archCompact.contains(tCompact))
                return true;
            // Acronym initials match (e.g. "Spooky Milk Life" -> "sml" matches "SML_0.0.6.zip")
            if (tToks.size() >= 3 && tToks.size() <= 6) {
                QString initials;
                for (const QString &tk : tToks)
                    initials.append(tk.at(0));
                if (archSet.contains(initials))
                    return true;
            }
            // Significant token overlap
            int hits = 0;
            for (const QString &tk : tToks) {
                if (tk.size() >= 3 && archSet.contains(tk))
                    hits++;
            }
            if ((tToks.size() == 1 && hits == 1 && tToks.first().size() >= 5)
                || (tToks.size() >= 2 && hits >= 2)
                || (hits >= 1 && tToks.size() == 2 && hits == 1 && archSet.size() <= 2 && tToks.first().size() >= 5)) {
                return true;
            }
        }
    }
    return false;
}

Backend::UpdateJobSpec Backend::buildUpdateJobSpec(const QVariantMap &params) const {
    UpdateJobSpec spec;
    spec.gid = params.value("gid", m_updateState.value("gid")).toString().trimmed();
    spec.gameName = m_games.value(spec.gid).toObject().value("name").toString(spec.gid);
    spec.url = params.value("url").toString().trimmed();
    spec.archive = params.value("archive").toString().trimmed();
    spec.installDir = params.value("installDir", m_updateState.value("installDir")).toString().trimmed();
    spec.version = params.value("version").toString().trimmed();
    spec.password = params.value("password").toString();
    spec.migrateSaves = params.value("migrateSaves", true).toBool();
    spec.removeOld = params.value("removeOld", true).toBool();
    spec.deleteArchive = params.value("deleteArchive", false).toBool();
    spec.downloadBackend = params.value("downloadBackend", m_updateState.value("downloadBackend", "auto")).toString().trimmed();
    return spec;
}

void Backend::rebuildCascadeItemsForDialog() {
    const QString dialogGid = m_updateState.value("gid").toString();
    const QSet<QString> baseline = m_mirrorBaselineIds.value(dialogGid);
    const bool hasBaseline = m_mirrorBaselineIds.contains(dialogGid);

    // Reverse lookup: cascadeId -> armed gid
    QHash<QString, QString> claimedByCascadeId;
    for (auto it = m_pendingCascadeWatches.constBegin(); it != m_pendingCascadeWatches.constEnd(); ++it) {
        if (!it.value().cascadeId.isEmpty())
            claimedByCascadeId.insert(it.value().cascadeId, it.key());
    }

    QVariantList annotated;
    annotated.reserve(m_rawCascadeItems.size());
    for (const QVariant &v : m_rawCascadeItems) {
        QVariantMap item = v.toMap();
        const QString id = item.value("id").toString();
        const QString name = item.value("name").toString();
        const QString status = item.value("status").toString().toLower();
        const bool isActive = (status == "downloading" || status == "queued" || status == "paused"
                               || status == "probing" || status == "active");
        const QString claimedGid = id.isEmpty() ? QString() : claimedByCascadeId.value(id);
        const QString claimedName = claimedGid.isEmpty()
                                        ? QString()
                                        : m_games.value(claimedGid).toObject().value("name").toString(claimedGid);
        const bool isNew = hasBaseline && !id.isEmpty() && !baseline.contains(id) && isActive;
        const bool isMatch = !dialogGid.isEmpty() && scoreArchiveForGame(name, dialogGid);

        QString matchKind = QStringLiteral("other");
        int sortRank = 5;
        bool isRelevant = false;
        if (!claimedGid.isEmpty() && claimedGid == dialogGid) {
            matchKind = QStringLiteral("armed_this");
            sortRank = 0;
            isRelevant = true;
        } else if (isNew && claimedGid.isEmpty()) {
            matchKind = QStringLiteral("new_active");
            sortRank = 1;
            isRelevant = true;
        } else if (isMatch && claimedGid.isEmpty()) {
            matchKind = QStringLiteral("matched");
            sortRank = isActive ? 2 : 3;
            isRelevant = true;
        } else if (!claimedGid.isEmpty()) {
            matchKind = QStringLiteral("armed_other");
            sortRank = 4;
            isRelevant = isActive;
        } else if (isActive) {
            matchKind = QStringLiteral("active_other");
            sortRank = 4;
            isRelevant = true;
        }

        item.insert("matchKind", matchKind);
        item.insert("isRelevant", isRelevant);
        item.insert("isNewForGame", isNew);
        item.insert("claimedByGid", claimedGid);
        item.insert("claimedByName", claimedName);
        item.insert("_sortRank", sortRank);
        annotated.append(item);
    }

    std::stable_sort(annotated.begin(), annotated.end(), [](const QVariant &a, const QVariant &b) {
        return a.toMap().value("_sortRank", 5).toInt() < b.toMap().value("_sortRank", 5).toInt();
    });

    QString sig = dialogGid + QLatin1Char('|') + (m_cascadeAvailable ? QLatin1Char('1') : QLatin1Char('0'));
    for (QVariant &v : annotated) {
        QVariantMap m = v.toMap();
        m.remove("_sortRank");
        v = m;
        const qint64 sz = m.value("size").toLongLong();
        const qint64 recv = m.value("received").toLongLong();
        const int pct = (sz > 0) ? int((recv * 100) / sz) : 0;
        sig += QLatin1Char(';') + m.value("id").toString()
               + QLatin1Char(':') + m.value("name").toString()
               + QLatin1Char(':') + m.value("status").toString()
               + QLatin1Char(':') + QString::number(pct)
               + QLatin1Char(':') + m.value("matchKind").toString()
               + QLatin1Char(':') + m.value("claimedByGid").toString();
    }

    if (sig != m_lastCascadeSig) {
        m_lastCascadeSig = sig;
        m_updateCascadeItems = annotated;
        emit updateCascadeItemsChanged();
    }
}

void Backend::rebuildUpdateJobsState() {
    QVariantMap activeMap;
    if (m_hasActiveUpdate) {
        activeMap = m_activeUpdateProgress;
        activeMap.insert("gid", m_activeUpdateJob.gid);
        activeMap.insert("gameName", m_activeUpdateJob.gameName);
    }

    QVariantList queuedList;
    for (const UpdateJobSpec &j : m_updateQueue) {
        queuedList.append(QVariantMap{
            {"gid", j.gid},
            {"gameName", j.gameName},
            {"version", j.version},
            {"archive", j.archive},
            {"url", j.url},
        });
    }

    QVariantList watchesList;
    for (auto it = m_pendingCascadeWatches.constBegin(); it != m_pendingCascadeWatches.constEnd(); ++it) {
        watchesList.append(QVariantMap{
            {"gid", it.value().gid},
            {"gameName", it.value().gameName},
            {"cascadeId", it.value().cascadeId},
            {"archiveName", it.value().archiveName},
        });
    }

    QVariantMap resultsMap;
    for (auto it = m_gameUpdateResults.constBegin(); it != m_gameUpdateResults.constEnd(); ++it)
        resultsMap.insert(it.key(), it.value());

    const int activeCount = (m_hasActiveUpdate ? 1 : 0) + queuedList.size() + watchesList.size();
    QString summary;
    if (m_hasActiveUpdate) {
        const int pct = int(qRound(m_activeUpdateProgress.value("progress", 0.0).toDouble() * 100.0));
        if (pct > 0 && pct < 100)
            summary = tr("Updating %1 · %2%").arg(m_activeUpdateJob.gameName).arg(pct);
        else
            summary = tr("Updating %1…").arg(m_activeUpdateJob.gameName);
        if (queuedList.size() + watchesList.size() > 0)
            summary += QStringLiteral(" (+%1)").arg(queuedList.size() + watchesList.size());
    } else if (!queuedList.isEmpty()) {
        summary = tr("%1 update(s) queued").arg(queuedList.size() + watchesList.size());
    } else if (!watchesList.isEmpty()) {
        summary = tr("%1 update(s) waiting on Cascade").arg(watchesList.size());
    }

    m_updateJobsState = QVariantMap{
        {"activeJob", activeMap},
        {"queuedJobs", queuedList},
        {"pendingWatches", watchesList},
        {"resultsByGid", resultsMap},
        {"activeCount", activeCount},
        {"summaryText", summary},
    };
    emit updateJobsStateChanged();
}

void Backend::checkPendingCascadeWatches() {
    if (m_pendingCascadeWatches.isEmpty())
        return;
    QHash<QString, QVariantMap> byId;
    for (const QVariant &v : m_rawCascadeItems) {
        const QVariantMap m = v.toMap();
        const QString id = m.value("id").toString();
        if (!id.isEmpty())
            byId.insert(id, m);
    }

    QStringList triggeredGids;
    for (auto it = m_pendingCascadeWatches.begin(); it != m_pendingCascadeWatches.end(); ++it) {
        const QString cid = it.value().cascadeId;
        if (!byId.contains(cid))
            continue;
        const QVariantMap item = byId.value(cid);
        const QString itemName = item.value("name").toString();
        if (!itemName.isEmpty())
            it.value().archiveName = itemName;
        const QString st = item.value("status").toString().toLower();
        const QString sp = item.value("savePath").toString();
        if (st == "completed" && !sp.isEmpty() && QFileInfo::exists(sp)) {
            UpdateJobSpec ready = it.value();
            ready.archive = sp;
            ready.url.clear();
            triggeredGids.append(it.key());
            enqueueUpdateJob(ready);
        }
    }
    if (!triggeredGids.isEmpty()) {
        for (const QString &g : triggeredGids)
            m_pendingCascadeWatches.remove(g);
        updateCascadePollTimer();
        rebuildUpdateJobsState();
        rebuildCascadeItemsForDialog();
    }
}

void Backend::armCascadeAutoInstall(const QString &cascadeId, const QVariantMap &params) {
    const QString cid = cascadeId.trimmed();
    if (cid.isEmpty())
        return;
    UpdateJobSpec spec = buildUpdateJobSpec(params);
    if (spec.gid.isEmpty() || !m_games.contains(spec.gid))
        return;
    // Enforce 1-to-1 ownership: refuse claiming a download already armed for another game.
    for (auto it = m_pendingCascadeWatches.constBegin(); it != m_pendingCascadeWatches.constEnd(); ++it) {
        if (it.key() != spec.gid && it.value().cascadeId == cid) {
            const QString owner = m_games.value(it.key()).toObject().value("name").toString(it.key());
            showToast(tr("Already queued for %1.").arg(owner), true);
            return;
        }
    }
    spec.cascadeId = cid;
    // Find current archive name / check if already completed.
    for (const QVariant &v : m_rawCascadeItems) {
        const QVariantMap m = v.toMap();
        if (m.value("id").toString() == cid) {
            spec.archiveName = m.value("name").toString();
            const QString st = m.value("status").toString().toLower();
            const QString sp = m.value("savePath").toString();
            if (st == "completed" && !sp.isEmpty() && QFileInfo::exists(sp)) {
                m_pendingCascadeWatches.remove(spec.gid);
                spec.archive = sp;
                spec.url.clear();
                enqueueUpdateJob(spec);
                updateCascadePollTimer();
                rebuildCascadeItemsForDialog();
                return;
            }
            break;
        }
    }
    m_pendingCascadeWatches.insert(spec.gid, spec);
    m_gameUpdateResults.remove(spec.gid);
    updateCascadePollTimer();
    rebuildUpdateJobsState();
    rebuildCascadeItemsForDialog();
    showToast(tr("Auto-install armed for %1.").arg(spec.gameName));
}

void Backend::disarmCascadeAutoInstall(const QString &gidArg) {
    const QString gid = gidArg.trimmed().isEmpty() ? m_updateState.value("gid").toString() : gidArg.trimmed();
    if (!m_pendingCascadeWatches.contains(gid))
        return;
    m_pendingCascadeWatches.remove(gid);
    updateCascadePollTimer();
    rebuildUpdateJobsState();
    rebuildCascadeItemsForDialog();
}

QString Backend::firstBusyUpdateGid() const {
    if (m_hasActiveUpdate && !m_activeUpdateJob.gid.isEmpty())
        return m_activeUpdateJob.gid;
    if (!m_updateQueue.isEmpty())
        return m_updateQueue.first().gid;
    if (!m_pendingCascadeWatches.isEmpty())
        return m_pendingCascadeWatches.constBegin().key();
    return {};
}

void Backend::prepareGameUpdate(const QString &gidArg) {
    const QString gid = gidArg.trimmed().isEmpty() ? m_selectedGid : gidArg.trimmed();
    if (gid.isEmpty() || !m_games.contains(gid))
        return;
    const QJsonObject g = m_games.value(gid).toObject();
    const QJsonObject cat = g.value("catalog").toObject();
    QString f95Tid;
    QString f95Url;
    for (const QJsonValue &sv : cat.value("sources").toArray()) {
        const QJsonObject so = sv.toObject();
        if (so.value("provider").toString() == "f95zone") {
            f95Tid = so.value("id").toString().trimmed();
            f95Url = so.value("url").toString().trimmed();
            if (f95Url.isEmpty() && !f95Tid.isEmpty())
                f95Url = QStringLiteral("https://f95zone.to/threads/%1/").arg(f95Tid);
            break;
        }
    }

    const QString prevGid = m_updateState.value("gid").toString();
    m_updateState = QVariantMap{
        {"gid", gid},
        {"name", g.value("name").toString(gid)},
        {"installedVersion", cat.value("installed_version").toString()},
        {"latestVersion", cat.value("latest_version").toString()},
        {"installDir", m_settings.value("install_dir").toString()},
        {"oldFolder", gameFolderFor(g.value("runner").toString("proton"), g.value("path").toString())},
        {"savesSummary", QString()},
        {"savesCount", 0},
        {"downloadBackend", m_settings.value("download_backend", "auto").toString()},
        {"f95Tid", f95Tid},
        {"f95Url", f95Url},
        {"selectedArchive", QString()},
    };
    emit updateStateChanged();

    if (prevGid != gid || m_updateF95State.value("gid").toString() != gid) {
        m_updateF95State = QVariantMap{
            {"gid", gid},
            {"loading", false},
            {"error", QString()},
            {"groups", QVariantList{}},
            {"password", QString()},
            {"version", QString()},
            {"cached", false},
            {"staleWarning", QString()},
        };
        emit updateF95StateChanged();
    }

    // Snapshot baseline downloads if this game hasn't opened before.
    if (!m_mirrorBaselineIds.contains(gid))
        noteUpdateMirrorOpened(gid);

    m_lastCascadeSig.clear();
    rebuildCascadeItemsForDialog();
    rebuildUpdateJobsState();

    if (m_demoMode)
        return;

    runCoreJson({"update-preview", "--gid", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok || m_updateState.value("gid").toString() != gid)
            return;
        m_updateState.insert("installDir", obj.value("default_install_dir").toString(m_updateState.value("installDir").toString()));
        m_updateState.insert("oldFolder", obj.value("old_folder").toString());
        m_updateState.insert("downloadBackend", obj.value("download_backend").toString("auto"));
        const QJsonObject saves = obj.value("saves").toObject();
        m_updateState.insert("savesCount", saves.value("total_files").toInt(0));
        m_updateState.insert("savesSummary", saves.value("summary").toString());
        const QString tid = obj.value("f95_tid").toString().trimmed();
        if (!tid.isEmpty())
            m_updateState.insert("f95Tid", tid);
        const QString f95u = obj.value("f95_url").toString().trimmed();
        if (!f95u.isEmpty())
            m_updateState.insert("f95Url", f95u);
        emit updateStateChanged();
    });

    refreshCascadeDownloads();
    if (!f95Tid.isEmpty())
        refreshF95Downloads(false);
}

void Backend::refreshF95Downloads(bool force) {
    const QString gid = m_updateState.value("gid").toString();
    const QString ref = m_updateState.value("f95Tid").toString().trimmed().isEmpty()
                            ? m_updateState.value("f95Url").toString().trimmed()
                            : m_updateState.value("f95Tid").toString().trimmed();
    if (gid.isEmpty() || ref.isEmpty() || m_demoMode)
        return;
    m_updateF95State.insert("gid", gid);
    m_updateF95State.insert("loading", true);
    m_updateF95State.insert("error", QString());
    m_updateF95State.insert("staleWarning", QString());
    emit updateF95StateChanged();

    QStringList args = {QStringLiteral("f95-downloads"), ref};
    if (force)
        args << QStringLiteral("--force");
    runCoreJson(args, [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        if (m_updateState.value("gid").toString() != gid)
            return;
        m_updateF95State.insert("loading", false);
        if (!ok || !obj.value("ok").toBool(false)) {
            m_updateF95State.insert("error", obj.value("error").toString(err.isEmpty() ? tr("Could not fetch F95zone downloads.") : err));
            emit updateF95StateChanged();
            return;
        }
        m_updateF95State.insert("groups", obj.value("groups").toArray().toVariantList());
        m_updateF95State.insert("password", obj.value("password_hint").toString());
        m_updateF95State.insert("version", obj.value("version").toString());
        m_updateF95State.insert("cached", obj.value("cached").toBool(false));
        m_updateF95State.insert("staleWarning", obj.value("stale_warning").toString());
        m_updateF95State.insert("error", QString());
        emit updateF95StateChanged();
    });
}

void Backend::refreshCascadeDownloads() {
    if (m_demoMode || m_cascadeProc)
        return;

    auto mergeWithDownloads = [this](const QVariantList &cascadeItems, bool available) {
        QSet<QString> seenPaths;
        QVariantList combined;
        for (const QVariant &v : cascadeItems) {
            const QVariantMap m = v.toMap();
            const QString sp = m.value("savePath").toString();
            if (!sp.isEmpty())
                seenPaths.insert(QFileInfo(sp).canonicalFilePath());
            combined.append(m);
        }

        // Fast in-process QDir scan of ~/Downloads (no Python spawn).
        const QString dlDir = defaultDownloadsDir();
        QDir d(dlDir);
        if (d.exists()) {
            QFileInfoList entries = d.entryInfoList(QDir::Files | QDir::Readable, QDir::Time);
            int added = 0;
            for (const QFileInfo &fi : entries) {
                if (!isArchiveFileName(fi.fileName()))
                    continue;
                const QString canon = fi.canonicalFilePath();
                if (seenPaths.contains(canon))
                    continue;
                seenPaths.insert(canon);
                combined.append(QVariantMap{
                    {"source", QStringLiteral("downloads")},
                    {"id", QString()},
                    {"name", fi.fileName()},
                    {"status", QStringLiteral("completed")},
                    {"savePath", fi.absoluteFilePath()},
                    {"size", fi.size()},
                    {"received", fi.size()},
                    {"speed", 0.0},
                    {"url", QString()},
                });
                if (++added >= 12)
                    break;
            }
        }
        if (combined.size() > 25)
            combined = combined.mid(0, 25);

        m_cascadeAvailable = available;
        m_rawCascadeItems = combined;
        checkPendingCascadeWatches();
        rebuildCascadeItemsForDialog();
    };

    const QString cascadeBin = QStandardPaths::findExecutable(QStringLiteral("cascade"));
    if (cascadeBin.isEmpty()) {
        mergeWithDownloads({}, false);
        return;
    }

    auto *proc = new QProcess(this);
    m_cascadeProc = proc;
    connect(proc, &QProcess::errorOccurred, this, [this, proc, mergeWithDownloads](QProcess::ProcessError) {
        if (proc != m_cascadeProc)
            return;
        m_cascadeProc = nullptr;
        proc->deleteLater();
        mergeWithDownloads({}, true);
    });
    connect(proc, &QProcess::finished, this, [this, proc, mergeWithDownloads](int exitCode, QProcess::ExitStatus) {
        const QByteArray out = proc->readAllStandardOutput();
        m_cascadeProc = nullptr;
        proc->deleteLater();
        if (exitCode != 0 || out.trimmed().isEmpty()) {
            mergeWithDownloads({}, true);
            return;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(out);
        if (!doc.isObject()) {
            mergeWithDownloads({}, true);
            return;
        }
        QVariantList activeList;
        QVariantList doneList;
        const QJsonArray items = doc.object().value("items").toArray();
        for (const QJsonValue &iv : items) {
            const QJsonObject io = iv.toObject();
            const QString name = io.value("name").toString().trimmed();
            const QString sp = io.value("savePath").toString().trimmed();
            const QString st = io.value("status").toString().toLower().trimmed();
            if (!isArchiveFileName(name) && !isArchiveFileName(sp))
                continue;
            if (st == "completed" && !sp.isEmpty() && !QFileInfo::exists(sp))
                continue;
            QVariantMap m{
                {"source", QStringLiteral("cascade")},
                {"id", io.value("id").toString()},
                {"name", name.isEmpty() ? QFileInfo(sp).fileName() : name},
                {"status", st},
                {"savePath", sp},
                {"size", io.value("size").toVariant().toLongLong()},
                {"received", io.value("received").toVariant().toLongLong()},
                {"speed", io.value("speed").toDouble(0.0)},
                {"url", io.value("url").toString()},
            };
            if (st == "downloading" || st == "queued" || st == "paused" || st == "probing" || st == "active")
                activeList.append(m);
            else
                doneList.append(m);
        }
        activeList.append(doneList);
        if (activeList.size() > 20)
            activeList = activeList.mid(0, 20);
        mergeWithDownloads(activeList, true);
    });
    proc->start(cascadeBin, {QStringLiteral("list"), QStringLiteral("--json")});
}

void Backend::browseUpdateInstallDir() {
    if (!m_picker)
        return;
    const QString startDir = m_updateState.value("installDir").toString().trimmed().isEmpty()
                                 ? lastBrowseDir()
                                 : m_updateState.value("installDir").toString().trimmed();
    m_picker->pickDirectory(tr("Select install folder"), startDir, [this](const QString &picked) {
        if (!picked.isEmpty()) {
            rememberBrowseDir(picked);
            m_updateState.insert("installDir", picked);
            emit updateStateChanged();
        }
    });
}

void Backend::browseUpdateArchive() {
    if (!m_picker)
        return;
    const QString dlDir = defaultDownloadsDir();
    const QString startDir = QDir(dlDir).exists() ? dlDir : lastBrowseDir();
    const QStringList pats = {QStringLiteral("*.zip"), QStringLiteral("*.7z"), QStringLiteral("*.rar"),
                              QStringLiteral("*.tar.gz"), QStringLiteral("*.tgz"), QStringLiteral("*.tar.xz"),
                              QStringLiteral("*.txz"), QStringLiteral("*.tar.bz2"), QStringLiteral("*.tbz2"),
                              QStringLiteral("*.tar.zst"), QStringLiteral("*.tar")};
    m_picker->pickFile(tr("Select game archive"), startDir, tr("Game archives"), pats,
                       [this](const QString &picked) {
        if (!picked.isEmpty()) {
            rememberBrowseDir(picked);
            m_updateState.insert("selectedArchive", picked);
            emit updateStateChanged();
        }
    });
}

void Backend::enqueueUpdateJob(const UpdateJobSpec &spec) {
    if (spec.gid.isEmpty() || !m_games.contains(spec.gid))
        return;
    if (m_runningGid == spec.gid && m_gameProc) {
        m_gameUpdateResults.insert(spec.gid, QVariantMap{
            {"ok", false},
            {"phase", QStringLiteral("error")},
            {"error", tr("Close the running game before updating.")},
        });
        rebuildUpdateJobsState();
        showToast(tr("Close the running game before updating."), true);
        return;
    }
    if (m_hasActiveUpdate && m_activeUpdateJob.gid == spec.gid)
        return;
    for (int i = m_updateQueue.size() - 1; i >= 0; --i) {
        if (m_updateQueue[i].gid == spec.gid)
            m_updateQueue.removeAt(i);
    }
    m_pendingCascadeWatches.remove(spec.gid);
    m_gameUpdateResults.remove(spec.gid);
    const bool willQueue = m_hasActiveUpdate;
    m_updateQueue.append(spec);
    if (willQueue)
        showToast(tr("Queued update for %1.").arg(spec.gameName));
    rebuildUpdateJobsState();
    pumpUpdateQueue();
}

void Backend::startGameUpdate(const QVariantMap &params) {
    if (m_demoMode)
        return;
    enqueueUpdateJob(buildUpdateJobSpec(params));
}

void Backend::pumpUpdateQueue() {
    if (m_hasActiveUpdate || m_updateProc || m_updateQueue.isEmpty())
        return;
    const UpdateJobSpec job = m_updateQueue.takeFirst();
    const QString gid = job.gid;

    QStringList args = {QStringLiteral("-m"), QStringLiteral("core"), QStringLiteral("update-install"),
                        QStringLiteral("--gid"), gid, QStringLiteral("--stream")};
    if (!job.installDir.isEmpty())
        args << QStringLiteral("--install-dir") << job.installDir;
    if (!job.archive.isEmpty())
        args << QStringLiteral("--archive") << job.archive;
    else if (!job.url.isEmpty())
        args << QStringLiteral("--url") << job.url;
    if (!job.version.isEmpty())
        args << QStringLiteral("--version") << job.version;
    if (!job.password.isEmpty())
        args << QStringLiteral("--password") << job.password;
    if (!job.migrateSaves)
        args << QStringLiteral("--no-migrate-saves");
    if (!job.removeOld)
        args << QStringLiteral("--keep-old");
    if (job.deleteArchive)
        args << QStringLiteral("--delete-archive");
    if (job.downloadBackend == "auto" || job.downloadBackend == "builtin" || job.downloadBackend == "cascade")
        args << QStringLiteral("--backend") << job.downloadBackend;

    m_updateStdoutBuf.clear();
    m_hasActiveUpdate = true;
    m_activeUpdateJob = job;
    m_activeUpdateProgress = QVariantMap{
        {"phase", QStringLiteral("starting")},
        {"progress", 0.0},
        {"receivedBytes", qint64(0)},
        {"totalBytes", qint64(0)},
        {"speedBytes", 0.0},
        {"etaSeconds", -1},
        {"statusMessage", tr("Starting update…")},
        {"error", QString()},
    };
    rebuildUpdateJobsState();

    auto *proc = new QProcess(this);
    proc->setProcessEnvironment(coreEnv());
    proc->setWorkingDirectory(m_repoRoot);
    proc->setChildProcessModifier([]() { ::setsid(); });
    m_updateProc = proc;
    m_updateStdoutBuf.clear();
    m_updateStderrBuf.clear();
    m_updateKillTimer.stop();
    m_updateLocker = std::make_unique<QEventLoopLocker>();

    auto consumeLines = [this, proc]() {
        m_updateStdoutBuf.append(proc->readAllStandardOutput());
        int nl = m_updateStdoutBuf.indexOf('\n');
        bool changed = false;
        while (nl >= 0) {
            const QByteArray line = m_updateStdoutBuf.left(nl).trimmed();
            m_updateStdoutBuf.remove(0, nl + 1);
            if (!line.isEmpty()) {
                const QJsonDocument doc = QJsonDocument::fromJson(line);
                if (doc.isObject()) {
                    const QJsonObject ev = doc.object();
                    const QString phase = ev.value("phase").toString();
                    if (!phase.isEmpty())
                        m_activeUpdateProgress.insert("phase", phase);
                    if (ev.contains("percent"))
                        m_activeUpdateProgress.insert("progress", ev.value("percent").toDouble(0.0));
                    if (ev.contains("received"))
                        m_activeUpdateProgress.insert("receivedBytes", ev.value("received").toVariant().toLongLong());
                    if (ev.contains("total"))
                        m_activeUpdateProgress.insert("totalBytes", ev.value("total").toVariant().toLongLong());
                    if (ev.contains("speed"))
                        m_activeUpdateProgress.insert("speedBytes", ev.value("speed").toDouble(0.0));
                    if (ev.contains("eta"))
                        m_activeUpdateProgress.insert("etaSeconds", ev.value("eta").toInt(-1));
                    if (ev.contains("message"))
                        m_activeUpdateProgress.insert("statusMessage", ev.value("message").toString());
                    else if (ev.contains("filename") && phase == "downloading")
                        m_activeUpdateProgress.insert("statusMessage", tr("Downloading %1…").arg(ev.value("filename").toString()));
                    if (ev.contains("ok") && !ev.value("ok").toBool(true)) {
                        m_activeUpdateProgress.insert("error", ev.value("error").toString(tr("Update failed.")));
                    } else if (phase == "done") {
                        m_activeUpdateProgress.insert("result", ev.toVariantMap());
                        m_activeUpdateProgress.insert("statusMessage", tr("Update complete!"));
                    }
                    changed = true;
                }
            }
            nl = m_updateStdoutBuf.indexOf('\n');
        }
        if (changed)
            rebuildUpdateJobsState();
    };

    connect(proc, &QProcess::readyReadStandardOutput, this, consumeLines);
    connect(proc, &QProcess::readyReadStandardError, this, [this, proc] {
        if (proc != m_updateProc)
            return;
        m_updateStderrBuf.append(proc->readAllStandardError());
        constexpr qsizetype kMaxStderrTail = 16 * 1024;
        if (m_updateStderrBuf.size() > kMaxStderrTail)
            m_updateStderrBuf.remove(0, m_updateStderrBuf.size() - kMaxStderrTail);
    });
    connect(proc, &QProcess::errorOccurred, this, [this, proc, gid](QProcess::ProcessError err) {
        if (proc != m_updateProc)
            return;
        if (err != QProcess::FailedToStart)
            return;
        const QString errMsg = proc->errorString().isEmpty() ? tr("Update failed to start.") : proc->errorString();
        m_updateKillTimer.stop();
        m_updateProc = nullptr;
        m_updateLocker.reset();
        m_hasActiveUpdate = false;
        proc->deleteLater();
        m_gameUpdateResults.insert(gid, QVariantMap{
            {"ok", false},
            {"phase", QStringLiteral("error")},
            {"error", errMsg},
        });
        rebuildUpdateJobsState();
        showToast(errMsg, true);
        pumpUpdateQueue();
    });
    connect(proc, &QProcess::finished, this, [this, proc, gid, consumeLines](int exitCode, QProcess::ExitStatus) {
        consumeLines();
        m_updateKillTimer.stop();
        m_updateStderrBuf.append(proc->readAllStandardError());
        const QString errTail = QString::fromUtf8(m_updateStderrBuf.trimmed());
        m_updateProc = nullptr;
        m_updateLocker.reset();
        proc->deleteLater();
        const QString capturedErr = m_activeUpdateProgress.value("error").toString();
        const QVariantMap doneRes = m_activeUpdateProgress.value("result").toMap();
        m_hasActiveUpdate = false;
        const bool ok = (exitCode == 0 && capturedErr.isEmpty());
        if (!ok) {
            const QString errMsg = capturedErr.isEmpty() ? (errTail.isEmpty() ? tr("Update failed.") : errTail) : capturedErr;
            m_gameUpdateResults.insert(gid, QVariantMap{
                {"ok", false},
                {"phase", QStringLiteral("error")},
                {"error", errMsg},
            });
            rebuildUpdateJobsState();
            showToast(errMsg, true);
            pumpUpdateQueue();
            return;
        }
        m_gameUpdateResults.insert(gid, QVariantMap{
            {"ok", true},
            {"phase", QStringLiteral("done")},
            {"result", doneRes},
        });
        rebuildUpdateJobsState();

        refetchGamesFromDisk();
        refreshGamesDiskSnapshot();
        m_iconAttempted.remove(gid);
        rebuildIconCache();
        syncGamesModel();
        rebuildSelectedGameCache(true);
        if (m_selectedGid == gid)
            refreshSelectedToolsInternal(true);
        fetchMissingIcons();

        const int saves = doneRes.value("saves_copied").toInt(0);
        const QString ver = doneRes.value("installed_version").toString();
        const QString msg = ver.isEmpty()
                                ? tr("Game updated (%1 save file(s) migrated).").arg(saves)
                                : tr("Updated to %1 (%2 save file(s) migrated).").arg(ver).arg(saves);
        showToast(msg);
        pumpUpdateQueue();
    });

    proc->start(QStringLiteral("python3"), args);
}

void Backend::cancelGameUpdate(const QString &gidArg) {
    const QString gid = gidArg.trimmed();
    if (!gid.isEmpty()) {
        for (int i = m_updateQueue.size() - 1; i >= 0; --i) {
            if (m_updateQueue[i].gid == gid) {
                m_updateQueue.removeAt(i);
                rebuildUpdateJobsState();
                return;
            }
        }
        if (m_pendingCascadeWatches.contains(gid)) {
            disarmCascadeAutoInstall(gid);
            return;
        }
        if (m_hasActiveUpdate && m_activeUpdateJob.gid != gid)
            return;
    }
    if (!m_updateProc)
        return;
    killProcessGroup(m_updateProc, SIGTERM);
    m_updateKillTimer.start();
    m_activeUpdateProgress.insert("statusMessage", tr("Canceling…"));
    rebuildUpdateJobsState();
}

// =========================================================================
// Expansions E1–E6: filters, batch edit, gamescope args, saves, prefix,
// portable export/import, and desktop shortcuts.
// =========================================================================

