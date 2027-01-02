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

bool Backend::updateCatalogField(const QString &field, const QVariant &value) {
    return updateCatalogFieldForGid(m_selectedGid, field, value);
}

bool Backend::updateCatalogFieldForGid(const QString &gid, const QString &field, const QVariant &value) {
    QVariantMap m;
    m.insert(field, value);
    return updateCatalogFieldsForGid(gid, m);
}

bool Backend::updateCatalogFields(const QVariantMap &fields) {
    return updateCatalogFieldsForGid(m_selectedGid, fields);
}

bool Backend::updateCatalogFieldsForGid(const QString &gid, const QVariantMap &fields) {
    if (fields.isEmpty())
        return true;
    if (gid.isEmpty() || !m_games.contains(gid))
        return false;
    StateFileLock gamesLock;
    QString lockErr;
    if (!m_demoMode) {
        if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
            return showStoreError(tr("Could not lock %1: %2")
                                      .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
        if (!refetchGamesFromDisk()) {
            refreshSelectionUiAfterFailure();
            return false;
        }
        if (!m_games.contains(gid)) {
            refreshSelectionUiAfterFailure();
            return false;
        }
    }
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject entry = oldEntry;
    QJsonObject cat = defaultCatalogObj();
    const QJsonObject existingCat = oldEntry.value("catalog").toObject();
    for (auto it = existingCat.constBegin(); it != existingCat.constEnd(); ++it)
        cat.insert(it.key(), it.value());

    for (auto it = fields.constBegin(); it != fields.constEnd(); ++it) {
        const QString &k = it.key();
        if (k == "rating") {
            cat.insert(k, std::clamp(it.value().toInt(), 0, 5));
        } else if (k == "archived" || k == "favorite") {
            const bool b = it.value().toBool() || it.value().toString() == "1";
            cat.insert(k, b ? QStringLiteral("1") : QStringLiteral("0"));
        } else if (k == "tags") {
            QJsonArray arr;
            QSet<QString> seen;
            for (const QVariant &tv : it.value().toList()) {
                const QString ts = tv.toString().trimmed().left(64);
                const QString low = ts.toLower();
                if (!ts.isEmpty() && !seen.contains(low)) {
                    seen.insert(low);
                    arr.append(ts);
                }
            }
            cat.insert(k, arr);
        } else {
            cat.insert(k, QJsonValue::fromVariant(it.value()));
        }
    }
    if (cat.value("added_at").toString().isEmpty())
        cat.insert("added_at", utcNowIso());
    // Editing installed_version manually clears any prior ignored_version dismissal.
    if (fields.contains("installed_version") && !fields.contains("ignored_version"))
        cat.insert("ignored_version", QString());
    entry.insert("catalog", cat);
    if (entry == oldEntry)
        return true;
    m_games.insert(gid, entry);
    const bool forceBackup = fields.contains("archived");
    if (!m_demoMode && !saveGamesStoreLocked(forceBackup)) {
        m_games.insert(gid, oldEntry);
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (fields.contains("archived"))
        m_missingCache.remove(gid);
    bool affectsSidebar = false;
    for (auto it = fields.constBegin(); it != fields.constEnd(); ++it) {
        const QString &k = it.key();
        if (k == "archived" || k == "user_status" || k == "dev_status"
            || k == "favorite" || k == "rating"
            || k == "installed_version" || k == "latest_version" || k == "ignored_version"
            || k == "updated_date" || k == "sources"
            || k == "added_at"
            || (!m_searchQuery.trimmed().isEmpty()
                && (k == "developer" || k == "notes" || k == "tags"))) {
            affectsSidebar = true;
            break;
        }
    }
    if (affectsSidebar)
        syncGamesModel();
    rebuildSelectedGameCache(true);
    return true;
}

bool Backend::archiveSelectedGame(bool archived, bool clearPath) {
    return archiveGameById(m_selectedGid, archived, clearPath);
}

bool Backend::archiveGameById(const QString &gid, bool archived, bool clearPath, const QString &customToast) {
    if (gid.isEmpty() || !m_games.contains(gid))
        return false;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    if (!archived) {
        const QString curPath = oldEntry.value("path").toString().trimmed();
        if (curPath.isEmpty() || !QFileInfo::exists(curPath)) {
            showToast(tr("Link a local folder before restoring from archive."), true);
            return false;
        }
    }
    const QString name = oldEntry.value("name").toString(gid);
    QJsonObject cat = defaultCatalogObj();
    const QJsonObject existingCat = oldEntry.value("catalog").toObject();
    for (auto it = existingCat.constBegin(); it != existingCat.constEnd(); ++it)
        cat.insert(it.key(), it.value());
    cat.insert("archived", archived ? QStringLiteral("1") : QStringLiteral("0"));
    if (cat.value("added_at").toString().isEmpty())
        cat.insert("added_at", utcNowIso());

    bool ok = false;
    if (gid == m_selectedGid) {
        QVariantMap updates;
        updates.insert("catalog", cat.toVariantMap());
        if (archived && clearPath)
            updates.insert("path", QString());
        ok = updateFields(updates);
    } else {
        StateFileLock gamesLock;
        QString lockErr;
        if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)) {
            showStoreError(tr("Could not lock %1: %2")
                               .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
            return false;
        }
        if (!refetchGamesFromDisk() || !m_games.contains(gid))
            return false;
        const QJsonObject preWriteEntry = m_games.value(gid).toObject();
        QJsonObject updated = preWriteEntry;
        const QJsonObject freshCat = updated.value("catalog").toObject();
        QJsonObject mergedCat = defaultCatalogObj();
        for (auto it = freshCat.constBegin(); it != freshCat.constEnd(); ++it)
            mergedCat.insert(it.key(), it.value());
        mergedCat.insert("archived", archived ? QStringLiteral("1") : QStringLiteral("0"));
        if (mergedCat.value("added_at").toString().isEmpty())
            mergedCat.insert("added_at", utcNowIso());
        updated.insert("catalog", mergedCat);
        if (archived && clearPath)
            updated.insert("path", QString());
        m_games.insert(gid, updated);
        ok = saveGamesStoreLocked(true);
        if (!ok) {
            m_games.insert(gid, preWriteEntry);
            return false;
        }
        m_missingCache.remove(gid);
        syncGamesModel();
        ensureGameDirWatcherPaths();
        if (gid == m_selectedGid)
            rebuildSelectedGameCache(true);
    }

    if (ok) {
        if (archived)
            removeDesktopShortcutQuiet(gid);
        if (!customToast.isEmpty())
            showToast(customToast);
        else if (archived)
            showToast(tr("Archived %1.").arg(name));
        else
            showToast(tr("Restored %1 from archive.").arg(name));
    }
    return ok;
}

void Backend::trashAndArchiveSelectedGame() {
    trashSelectedFolderThen(false);
}

void Backend::trashAndRemoveSelectedGame() {
    trashSelectedFolderThen(true);
}

void Backend::trashSelectedFolderThen(bool permanentDelete) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    if (m_demoMode) {
        if (permanentDelete)
            removeSelectedGame();
        else
            archiveSelectedGame(true, true);
        return;
    }
    const QString gid = m_selectedGid;
    if (m_runningGid == gid) {
        showToast(tr("Stop the running game before removing its files."), true);
        return;
    }
    if (m_trashingGids.contains(gid))
        return;
    const QJsonObject entry = m_games.value(gid).toObject();
    const QString name = entry.value("name").toString(gid);
    const QString runner = entry.value("runner").toString("proton");
    const QString path = entry.value("path").toString();
    const QString folder = path.isEmpty() ? QString() : gameFolderFor(runner, path);
    if (folder.isEmpty() || !QDir(folder).exists()) {
        if (permanentDelete)
            removeGameById(gid);
        else
            archiveGameById(gid, true, true);
        return;
    }
    m_trashingGids.insert(gid);
    runCoreJson({"trash-folder", folder, "--skip-gid", gid, "--json"},
                [this, gid, name, permanentDelete](const QJsonObject &obj, bool ok, const QString &err) {
                    m_trashingGids.remove(gid);
                    if (!ok || !obj.value("ok").toBool()) {
                        QString msg = obj.value("error").toString();
                        if (msg.isEmpty())
                            msg = err;
                        if (msg.isEmpty())
                            msg = tr("Could not move game files to Trash.");
                        showToast(msg, true);
                        return;
                    }
                    m_missingCache.remove(gid);
                    if (permanentDelete)
                        removeGameById(gid, tr("Removed %1 and moved game files to Trash.").arg(name));
                    else
                        archiveGameById(gid, true, true, tr("Archived %1 and moved game files to Trash.").arg(name));
                });
}

void Backend::linkFolderToSelected() {
    if (!m_picker || m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    const QString gid = m_selectedGid;
    const QString runner = m_games.value(gid).toObject().value("runner").toString("proton");
    const QString startDir = lastBrowseDir();
    auto applyPicked = [this, gid](const QString &picked) {
        if (picked.isEmpty() || m_selectedGid != gid || !m_games.contains(gid))
            return;
        rememberBrowseDir(picked);
        runCoreJson({"detect", "--json", picked}, [this, gid, picked](const QJsonObject &det, bool ok, const QString &) {
            if (m_selectedGid != gid || !m_games.contains(gid))
                return;
            QString target = picked;
            QString detRunner = m_games.value(gid).toObject().value("runner").toString("proton");
            if (ok) {
                const QString candTarget = det.value("target").toString();
                const QString candRunner = det.value("runner").toString();
                if (!candTarget.isEmpty() && QFileInfo::exists(candTarget))
                    target = candTarget;
                if (candRunner == "proton" || candRunner == "rpgmaker" || candRunner == "native")
                    detRunner = candRunner;
            }
            const QJsonObject oldEntry = m_games.value(gid).toObject();
            QJsonObject cat = defaultCatalogObj();
            const QJsonObject existingCat = oldEntry.value("catalog").toObject();
            for (auto it = existingCat.constBegin(); it != existingCat.constEnd(); ++it)
                cat.insert(it.key(), it.value());
            cat.insert("archived", "0");
            QVariantMap updates;
            updates.insert("path", target);
            updates.insert("runner", detRunner);
            updates.insert("catalog", cat.toVariantMap());
            if (updateFields(updates)) {
                m_missingCache.remove(gid);
                fetchMissingIcons();
                runCoreJson({"catalog-detect-local", "--gid", gid}, [this, gid](const QJsonObject &det, bool ok, const QString &) {
                    if (!ok || !m_games.contains(gid))
                        return;
                    const QJsonObject curCat = m_games.value(gid).toObject().value("catalog").toObject();
                    QVariantMap patch;
                    const QString ver = det.value("detected_version").toString().trimmed();
                    if (!ver.isEmpty() && curCat.value("installed_version").toString().trimmed().isEmpty())
                        patch.insert("installed_version", ver);
                    const QString dev = det.value("developer").toString().trimmed();
                    if (!dev.isEmpty() && curCat.value("developer").toString().trimmed().isEmpty())
                        patch.insert("developer", dev);
                    if (!patch.isEmpty())
                        updateCatalogFieldsForGid(gid, patch);
                });
                showToast(tr("Linked folder and restored game."));
            }
        });
    };
    if (runner == "rpgmaker")
        m_picker->pickDirectory(tr("Select game folder"), startDir, applyPicked);
    else
        m_picker->pickFile(tr("Select game executable or launcher"), startDir,
                           QStringLiteral("Executables"), {"*.exe", "*.sh", "*"}, applyPicked);
}

bool Backend::mutateSelectedCatalogLocked(const std::function<bool(QJsonObject &cat)> &mutator) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk())
        return false;
    const QString gid = m_selectedGid;
    if (!m_games.contains(gid))
        return false;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject entry = oldEntry;
    QJsonObject cat = defaultCatalogObj();
    const QJsonObject curCat = entry.value("catalog").toObject();
    for (auto it = curCat.constBegin(); it != curCat.constEnd(); ++it)
        cat.insert(it.key(), it.value());
    if (!mutator(cat))
        return false;
    entry.insert("catalog", cat);
    if (entry == oldEntry)
        return true;
    m_games.insert(gid, entry);
    if (!saveGamesStoreLocked()) {
        m_games.insert(gid, oldEntry);
        return false;
    }
    syncGamesModel();
    rebuildSelectedGameCache(true);
    return true;
}

bool Backend::markInstalledVersionCurrent() {
    QString toastVer;
    const bool ok = mutateSelectedCatalogLocked([&toastVer](QJsonObject &cat) {
        const QString lat = cat.value("latest_version").toString().trimmed();
        const QString dlDate = dlsitePendingUpdateDate(cat);
        if (lat.isEmpty() && dlDate.isEmpty())
            return false;
        if (!lat.isEmpty())
            cat.insert("installed_version", lat);
        if (!dlDate.isEmpty()) {
            cat.insert("updated_date", dlDate);
            QJsonArray nextSources;
            for (const QJsonValue &sv : cat.value("sources").toArray()) {
                QJsonObject so = sv.toObject();
                if (so.value("provider").toString().toLower() == "dlsite") {
                    QJsonObject extra = so.value("extra").toObject();
                    extra.insert("last_seen_update_date", dlDate);
                    extra.remove("latest_update_date");
                    extra.remove("ignored_update_date");
                    so.insert("extra", extra);
                }
                nextSources.append(so);
            }
            cat.insert("sources", nextSources);
        }
        cat.insert("ignored_version", QString());
        toastVer = !lat.isEmpty() ? lat : dlDate;
        return true;
    });
    if (ok && !toastVer.isEmpty())
        showToast(tr("Marked version %1 as installed.").arg(toastVer));
    return ok;
}

bool Backend::ignoreLatestUpdate() {
    const bool ok = mutateSelectedCatalogLocked([](QJsonObject &cat) {
        const QString inst = cat.value("installed_version").toString().trimmed();
        const QString lat = cat.value("latest_version").toString().trimmed();
        const QString ign = cat.value("ignored_version").toString().trimmed();
        const bool semDiff = catalogVersionsDiffer(inst, lat, ign);
        const QString dlDate = dlsitePendingUpdateDate(cat);
        if (!semDiff && dlDate.isEmpty())
            return false;
        if (semDiff) {
            cat.insert("ignored_version", lat);
        } else if (ign.isEmpty() || ign.startsWith(QStringLiteral("dlsite-date:"), Qt::CaseInsensitive)) {
            cat.insert("ignored_version", QStringLiteral("dlsite-date:") + dlDate);
        }
        if (!dlDate.isEmpty()) {
            QJsonArray nextSources;
            for (const QJsonValue &sv : cat.value("sources").toArray()) {
                QJsonObject so = sv.toObject();
                if (so.value("provider").toString().toLower() == "dlsite") {
                    QJsonObject extra = so.value("extra").toObject();
                    extra.insert("ignored_update_date", dlDate);
                    so.insert("extra", extra);
                }
                nextSources.append(so);
            }
            cat.insert("sources", nextSources);
        }
        return true;
    });
    if (ok)
        showToast(tr("Update ignored."));
    return ok;
}

bool Backend::clearIgnoredUpdate() {
    return mutateSelectedCatalogLocked([](QJsonObject &cat) {
        cat.insert("ignored_version", QString());
        bool touchedSources = false;
        QJsonArray nextSources;
        for (const QJsonValue &sv : cat.value("sources").toArray()) {
            QJsonObject so = sv.toObject();
            if (so.value("provider").toString().toLower() == "dlsite") {
                QJsonObject extra = so.value("extra").toObject();
                if (extra.contains("ignored_update_date")) {
                    extra.remove("ignored_update_date");
                    so.insert("extra", extra);
                    touchedSources = true;
                }
            }
            nextSources.append(so);
        }
        if (touchedSources)
            cat.insert("sources", nextSources);
        return true;
    });
}

bool Backend::addCatalogSource(const QString &provider, const QString &idOrUrl,
                               const QString &title, const QString &version,
                               const QString &devStatus) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QString rawRef = idOrUrl.trimmed();
    if (rawRef.isEmpty()) {
        showToast(tr("Enter a URL or ID."), true);
        return false;
    }
    const QString prov = (provider.trimmed().isEmpty() || provider == "auto")
                             ? guessProviderFromRef(rawRef)
                             : provider.trimmed().toLower();
    const QString srcId = extractSourceId(prov, rawRef);
    const QString url = buildSourceUrl(prov, rawRef);
    bool wasUpdate = false;
    const bool ok = mutateSelectedCatalogLocked([&](QJsonObject &cat) {
        QJsonArray sources = cat.value("sources").toArray();
        for (int i = 0; i < sources.size(); ++i) {
            QJsonObject m = sources.at(i).toObject();
            if (m.value("provider").toString() == prov
                && ((!srcId.isEmpty() && m.value("id").toString() == srcId)
                    || (!url.isEmpty() && m.value("url").toString() == url))) {
                if (!title.isEmpty()) m.insert("title", title);
                if (!version.isEmpty()) m.insert("version", version);
                if (!devStatus.isEmpty()) m.insert("dev_status", devStatus);
                m.insert("synced_at", utcNowIso());
                sources.replace(i, m);
                cat.insert("sources", sources);
                wasUpdate = true;
                return true;
            }
        }
        QJsonObject src{
            {"provider", prov},
            {"id", srcId},
            {"url", url},
            {"title", title.trimmed()},
            {"version", version.trimmed()},
            {"dev_status", devStatus.trimmed().isEmpty() ? QStringLiteral("unknown") : devStatus.trimmed()},
            {"synced_at", utcNowIso()},
            {"extra", QJsonObject{}},
        };
        sources.append(src);
        cat.insert("sources", sources);
        return true;
    });
    if (ok && !wasUpdate)
        showToast(tr("Source linked."));
    return ok;
}

bool Backend::removeCatalogSource(int index) {
    return mutateSelectedCatalogLocked([index](QJsonObject &cat) {
        QJsonArray sources = cat.value("sources").toArray();
        if (index < 0 || index >= sources.size())
            return false;
        sources.removeAt(index);
        cat.insert("sources", sources);
        return true;
    });
}

void Backend::detectLocalCatalog() {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid) || m_catalogLocalBusy)
        return;
    const QString gid = m_selectedGid;
    m_catalogLocalBusy = true;
    emit catalogStateChanged();
    runCoreJson({"catalog-detect-local", "--gid", gid},
                [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        m_catalogLocalBusy = false;
        emit catalogStateChanged();
        if (!ok) {
            showToast(err.isEmpty() ? tr("Local detection failed.") : err, true);
            return;
        }
        if (m_selectedGid != gid || !m_games.contains(gid))
            return;
        QVariantMap updates;
        const QString ver = obj.value("detected_version").toString().trimmed();
        const QString dlsiteCode = obj.value("dlsite_code").toString().trimmed();
        const QString curVer = m_games.value(gid).toObject().value("catalog").toObject()
                                   .value("installed_version").toString().trimmed();
        if (!ver.isEmpty() && curVer.isEmpty())
            updates.insert("installed_version", ver);
        const QString engineTitle = obj.value("engine_title").toString().trimmed();
        const QString curPref = m_games.value(gid).toObject().value("catalog").toObject()
                                    .value("preferred_title").toString().trimmed();
        if (!engineTitle.isEmpty() && curPref.isEmpty())
            updates.insert("preferred_title", engineTitle);
        const QString dev = obj.value("detected_developer").toString().trimmed();
        const QString curDev = m_games.value(gid).toObject().value("catalog").toObject()
                                   .value("developer").toString().trimmed();
        if (!dev.isEmpty() && curDev.isEmpty())
            updates.insert("developer", dev);
        if (!updates.isEmpty())
            updateCatalogFields(updates);
        if (!dlsiteCode.isEmpty())
            addCatalogSource("dlsite", dlsiteCode);
        const QString f95Tid = obj.value("f95_thread_id").toString().trimmed();
        if (!f95Tid.isEmpty()) {
            bool hasF95 = false;
            const QJsonArray srcs = m_games.value(gid).toObject().value("catalog").toObject()
                                        .value("sources").toArray();
            for (const QJsonValue &sv : srcs) {
                if (sv.toObject().value("provider").toString() == "f95zone") {
                    hasF95 = true;
                    break;
                }
            }
            if (!hasF95)
                addCatalogSource("f95zone", f95Tid);
        }
        if (!updates.isEmpty() || !dlsiteCode.isEmpty() || !f95Tid.isEmpty())
            showToast(tr("Local metadata detected."));
        else
            showToast(tr("No new local metadata found."));
    });
}

void Backend::browseCatalogCover() {
    if (!m_picker || m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    const QString gid = m_selectedGid;
    m_picker->pickFile(tr("Choose cover image"), lastBrowseDir(),
                       QStringLiteral("PNG / JPG / WEBP"), {"*.png", "*.jpg", "*.jpeg", "*.webp"},
                       [this, gid](const QString &picked) {
        if (picked.isEmpty() || m_selectedGid != gid || !m_games.contains(gid))
            return;
        const QString ext = QFileInfo(picked).suffix().toLower();
        if (ext != "png" && ext != "jpg" && ext != "jpeg" && ext != "webp") {
            showToast(tr("Select a PNG, JPG, or WEBP image."), true);
            return;
        }
        rememberBrowseDir(picked);
        QDir().mkpath(m_coversDir);
        const QString dst = m_coversDir + "/" + gid + "-cover." + ext;
        for (const QString &oldExt : {QStringLiteral("png"), QStringLiteral("jpg"),
                                      QStringLiteral("jpeg"), QStringLiteral("webp")}) {
            const QString oldPath = m_coversDir + "/" + gid + "-cover." + oldExt;
            if (QFileInfo::exists(oldPath))
                QFile::remove(oldPath);
        }
        if (!QFile::copy(picked, dst)) {
            showToast(tr("Could not copy cover image."), true);
            return;
        }
        updateCatalogFieldForGid(gid, "cover", dst);
        showToast(tr("Cover updated."));
    });
}

void Backend::promoteCoverToIcon(const QString &coverPath) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    const QString gid = m_selectedGid;
    const QString src = coverPath.trimmed().isEmpty()
                            ? m_games.value(gid).toObject().value("catalog").toObject().value("cover").toString().trimmed()
                            : coverPath.trimmed();
    if (src.isEmpty() || !QFileInfo::exists(src)) {
        showToast(tr("No cover image to use as icon."), true);
        return;
    }
    runCoreJson({"catalog-promote-cover", gid, src}, [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok) {
            showToast(err.isEmpty() ? tr("Could not set icon from cover.") : err, true);
            return;
        }
        const QString iconPath = obj.value("icon").toString();
        m_iconAttempted.remove(gid);
        m_iconUrlCache.remove(gid);
        rebuildIconCache();
        if (!iconPath.isEmpty() && QFileInfo::exists(iconPath)) {
            const QString bust = QStringLiteral("?t=") + QString::number(QDateTime::currentMSecsSinceEpoch());
            m_iconUrlCache.insert(gid, QUrl::fromLocalFile(iconPath).toString() + bust);
        }
        syncGamesModel();
        rebuildSelectedGameCache(true);
        showToast(tr("Icon updated from cover."));
    });
}

void Backend::searchCatalogMetadata(const QString &query, const QStringList &providers) {
    const QString q = query.trimmed();
    if (q.isEmpty()) {
        m_catalogSearchError = tr("Enter a title, ID, or URL to search.");
        emit catalogSearchChanged();
        return;
    }
    const int reqId = ++m_catalogSearchReqId;
    m_catalogSearchBusy = true;
    m_catalogSearchError.clear();
    m_catalogSearchResults.clear();
    emit catalogSearchChanged();

    QStringList args{"catalog-search", q};
    if (!providers.isEmpty())
        args << "--providers" << providers.join(',');

    runCoreJson(args, [this, reqId](const QJsonObject &obj, bool ok, const QString &err) {
        if (reqId != m_catalogSearchReqId)
            return;
        m_catalogSearchBusy = false;
        if (!ok) {
            m_catalogSearchError = err.isEmpty() ? tr("Search failed.") : err;
            emit catalogSearchChanged();
            return;
        }
        const QJsonArray arr = obj.value("results").toArray();
        QVariantList out;
        out.reserve(arr.size());
        for (const QJsonValue &v : arr)
            out.append(v.toObject().toVariantMap());
        m_catalogSearchResults = std::move(out);
        const QJsonObject errs = obj.value("errors").toObject();
        if (!errs.isEmpty()) {
            QStringList parts;
            for (auto it = errs.constBegin(); it != errs.constEnd(); ++it)
                parts.append(QStringLiteral("%1: %2").arg(it.key(), it.value().toString()));
            m_catalogSearchError = parts.join(QStringLiteral(" · "));
        }
        emit catalogSearchChanged();
    });
}

void Backend::lookupCatalogMetadata(const QString &ref, const QString &provider) {
    const QString r = ref.trimmed();
    if (r.isEmpty()) {
        m_catalogSearchError = tr("Enter a URL or ID.");
        emit catalogSearchChanged();
        return;
    }
    const int reqId = ++m_catalogSearchReqId;
    m_catalogSearchBusy = true;
    m_catalogSearchError.clear();
    m_catalogSearchResults.clear();
    emit catalogSearchChanged();

    QStringList args{"catalog-lookup", r};
    if (!provider.trimmed().isEmpty())
        args << "--provider" << provider.trimmed();

    runCoreJson(args, [this, reqId](const QJsonObject &obj, bool ok, const QString &err) {
        if (reqId != m_catalogSearchReqId)
            return;
        m_catalogSearchBusy = false;
        if (!ok) {
            m_catalogSearchError = err.isEmpty() ? tr("Lookup failed.") : err;
            emit catalogSearchChanged();
            return;
        }
        const QJsonArray arr = obj.value("results").toArray();
        QVariantList out;
        out.reserve(arr.size());
        for (const QJsonValue &v : arr)
            out.append(v.toObject().toVariantMap());
        m_catalogSearchResults = std::move(out);
        const QJsonObject errs = obj.value("errors").toObject();
        if (!errs.isEmpty()) {
            QStringList parts;
            for (auto it = errs.constBegin(); it != errs.constEnd(); ++it)
                parts.append(QStringLiteral("%1: %2").arg(it.key(), it.value().toString()));
            m_catalogSearchError = parts.join(QStringLiteral(" · "));
        }
        emit catalogSearchChanged();
    });
}

void Backend::cancelCatalogSearch() {
    ++m_catalogSearchReqId;
    if (m_catalogSearchBusy) {
        m_catalogSearchBusy = false;
        emit catalogSearchChanged();
    }
}

void Backend::applyCatalogMetadata(const QVariantMap &candidate, const QVariantMap &options) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    const QString gid = m_selectedGid;
    const bool applyTitle = options.value("title", false).toBool();
    const bool applyCover = options.value("cover", false).toBool();
    const bool promoteIcon = options.value("promoteIcon", false).toBool();
    const bool applyDevStatus = options.value("devStatus", true).toBool();
    const bool applyVersion = options.value("version", true).toBool();
    const bool applyDev = options.value("developer", true).toBool();
    const bool applyTags = options.value("tags", false).toBool();
    const bool applySynopsis = options.value("synopsis", true).toBool();

    const QString title = candidate.value("title").toString().trimmed();
    const QString devStatus = candidate.value("dev_status").toString().trimmed();
    const QString version = candidate.value("version").toString().trimmed();
    const QString developer = candidate.value("developer").toString().trimmed();
    const QString relDate = candidate.value("release_date").toString().trimmed();
    const QString updDate = candidate.value("updated_date").toString().trimmed();
    const QString synopsis = candidate.value("synopsis").toString().trimmed();
    const QString coverUrl = candidate.value("cover_url").toString().trimmed();
    const QString prov = candidate.value("provider", "manual").toString().trimmed();
    const QString srcId = candidate.value("id").toString().trimmed();
    const QString srcUrl = candidate.value("url").toString().trimmed();

    QVariantMap catUpdates;
    if (applyTitle && !title.isEmpty())
        catUpdates.insert("preferred_title", title);
    if (applyDevStatus && !devStatus.isEmpty() && devStatus != "unknown")
        catUpdates.insert("dev_status", devStatus);
    if (applyVersion && !version.isEmpty())
        catUpdates.insert("latest_version", version);
    if (applyDev && !developer.isEmpty())
        catUpdates.insert("developer", developer);
    if ((applyDevStatus || applyVersion) && !relDate.isEmpty())
        catUpdates.insert("release_date", relDate);
    if ((applyDevStatus || applyVersion) && !updDate.isEmpty())
        catUpdates.insert("updated_date", updDate);
    if (applySynopsis && !synopsis.isEmpty())
        catUpdates.insert("synopsis", synopsis);
    if (applyTags) {
        const QVariantList incoming = candidate.value("tags").toList();
        if (!incoming.isEmpty()) {
            const QJsonArray existing = m_games.value(gid).toObject().value("catalog").toObject().value("tags").toArray();
            QVariantList merged = existing.toVariantList();
            for (const QVariant &t : incoming)
                merged.append(t);
            catUpdates.insert("tags", merged);
        }
    }

    if (applyTitle || !catUpdates.isEmpty() || !srcId.isEmpty() || !srcUrl.isEmpty()) {
        StateFileLock gamesLock;
        QString lockErr;
        if (!m_demoMode) {
            if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)) {
                showStoreError(tr("Could not lock %1: %2").arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
                return;
            }
            if (!refetchGamesFromDisk()) {
                refreshSelectionUiAfterFailure();
                return;
            }
            if (!m_games.contains(gid)) {
                refreshSelectionUiAfterFailure();
                return;
            }
        }
        const QJsonObject oldEntry = m_games.value(gid).toObject();
        QJsonObject entry = oldEntry;
        if (applyTitle && !title.isEmpty())
            entry.insert("name", title);

        QJsonObject cat = defaultCatalogObj();
        const QJsonObject existingCat = oldEntry.value("catalog").toObject();
        for (auto it = existingCat.constBegin(); it != existingCat.constEnd(); ++it)
            cat.insert(it.key(), it.value());

        for (auto it = catUpdates.constBegin(); it != catUpdates.constEnd(); ++it) {
            const QString &k = it.key();
            if (k == "tags") {
                QJsonArray arr;
                QSet<QString> seen;
                for (const QVariant &tv : it.value().toList()) {
                    const QString ts = tv.toString().trimmed().left(64);
                    const QString low = ts.toLower();
                    if (!ts.isEmpty() && !seen.contains(low)) {
                        seen.insert(low);
                        arr.append(ts);
                    }
                }
                cat.insert(k, arr);
            } else {
                cat.insert(k, QJsonValue::fromVariant(it.value()));
            }
        }

        if (!srcId.isEmpty() || !srcUrl.isEmpty()) {
            const QString ref = !srcUrl.isEmpty() ? srcUrl : srcId;
            QString cleanId = srcId;
            QString cleanUrl = srcUrl;
            if (cleanUrl.isEmpty() && (ref.startsWith("http://") || ref.startsWith("https://")))
                cleanUrl = ref;
            if (cleanId.isEmpty())
                cleanId = ref;
            QJsonArray sources = cat.value("sources").toArray();
            bool replaced = false;
            QJsonObject srcObj{
                {"provider", prov},
                {"id", cleanId},
                {"url", cleanUrl},
                {"title", title},
                {"version", version},
                {"dev_status", devStatus.isEmpty() ? QStringLiteral("unknown") : devStatus},
                {"synced_at", utcNowIso()},
            };
            for (int i = 0; i < sources.size(); ++i) {
                const QJsonObject s = sources.at(i).toObject();
                if (s.value("provider").toString() == prov && s.value("id").toString() == cleanId) {
                    const QJsonObject existingExtra = s.value("extra").toObject();
                    if (!existingExtra.isEmpty())
                        srcObj.insert("extra", existingExtra);
                    sources.replace(i, srcObj);
                    replaced = true;
                    break;
                }
            }
            if (!replaced)
                sources.append(srcObj);
            cat.insert("sources", sources);
        }

        if (cat.value("added_at").toString().isEmpty())
            cat.insert("added_at", utcNowIso());
        entry.insert("catalog", cat);
        if (entry != oldEntry) {
            m_games.insert(gid, entry);
            if (!m_demoMode && !saveGamesStoreLocked(false)) {
                m_games.insert(gid, oldEntry);
                refreshSelectionUiAfterFailure();
                return;
            }
            syncGamesModel();
            if (m_selectedGid == gid)
                rebuildSelectedGameCache(true);
        }
    }

    if (applyCover && !coverUrl.isEmpty()) {
        runCoreJson({"catalog-fetch-cover", coverUrl}, [this, gid, promoteIcon](const QJsonObject &obj, bool ok, const QString &err) {
            if (!ok) {
                showToast(err.isEmpty() ? tr("Could not download cover image.") : err, true);
                return;
            }
            const QString localCover = obj.value("cover").toString().trimmed();
            if (localCover.isEmpty())
                return;
            if (m_games.contains(gid)) {
                updateCatalogFieldForGid(gid, "cover", localCover);
                if (promoteIcon && m_selectedGid == gid)
                    promoteCoverToIcon(localCover);
                showToast(tr("Metadata applied."));
            }
        });
    } else {
        showToast(tr("Metadata applied."));
    }
}

void Backend::checkCatalogUpdates(const QString &gid) {
    checkCatalogUpdatesSilent(gid, false);
}

void Backend::checkCatalogUpdatesSilent(const QString &gid, bool silent) {
    if (m_catalogUpdatesBusy)
        return;
    m_catalogUpdatesBusy = true;
    emit catalogStateChanged();

    QStringList args{"catalog-check-updates"};
    if (!gid.trimmed().isEmpty())
        args << "--gid" << gid.trimmed();

    runCoreJson(args, [this, silent](const QJsonObject &obj, bool ok, const QString &err) {
        m_catalogUpdatesBusy = false;
        emit catalogStateChanged();
        if (!ok) {
            if (!silent)
                showToast(err.isEmpty() ? tr("Update check failed.") : err, true);
            return;
        }
        const int checked = obj.value("checked").toInt(0);
        const int updated = obj.value("updated").toArray().size();
        refetchGamesFromDisk();
        refreshGamesDiskSnapshot();
        syncGamesModel();
        rebuildSelectedGameCache(true);
        if (silent) {
            if (updated > 0)
                showToast(tr("%Ln update(s) found.", "", updated));
            return;
        }
        if (checked == 0)
            showToast(tr("No games linked to an updatable source."));
        else if (updated == 0)
            showToast(tr("All linked games are up to date."));
        else
            showToast(tr("%Ln update(s) found.", "", updated));
    });
}

void Backend::setAutoEnrichNewGames(bool enabled) {
    if (m_autoEnrichNewGames == enabled)
        return;
    if (!writeConfigValue("catalog_auto_enrich", enabled)) {
        emit settingsChanged();
        return;
    }
    m_autoEnrichNewGames = enabled;
    emit settingsChanged();
}

void Backend::enqueueAutoEnrichGids(const QStringList &gids, bool showSingleToast) {
    if (m_demoMode)
        return;
    for (const QString &raw : gids) {
        const QString g = raw.trimmed();
        if (g.isEmpty() || !m_games.contains(g))
            continue;
        if (!m_pendingEnrichGids.contains(g))
            m_pendingEnrichGids.append(g);
    }
    if (showSingleToast && gids.size() == 1)
        m_pendingEnrichSingleToast = true;
    drainPendingAutoEnrich();
}

void Backend::drainPendingAutoEnrich() {
    if (m_catalogEnrichBusy || m_demoMode || m_pendingEnrichGids.isEmpty())
        return;
    QStringList batch;
    for (const QString &g : std::as_const(m_pendingEnrichGids)) {
        if (m_games.contains(g))
            batch.append(g);
    }
    m_pendingEnrichGids.clear();
    const bool singleToast = m_pendingEnrichSingleToast && batch.size() == 1;
    m_pendingEnrichSingleToast = false;
    if (batch.isEmpty())
        return;
    m_catalogEnrichBusy = true;
    emit catalogStateChanged();
    QStringList args{"catalog-auto-enrich"};
    for (const QString &g : std::as_const(batch))
        args << "--gid" << g;
    runCoreJson(args, [this, batch, singleToast](const QJsonObject &obj, bool ok, const QString &err) {
        m_catalogEnrichBusy = false;
        emit catalogStateChanged();
        for (const QString &g : batch)
            m_iconAttempted.remove(g);
        if (!ok) {
            showToast(err.isEmpty() ? tr("Auto-fill metadata failed.") : err, true);
        } else {
            refetchGamesFromDisk();
            refreshGamesDiskSnapshot();
            rebuildIconCache();
            syncGamesModel();
            rebuildSelectedGameCache(true);
            const int matched = obj.value("matched").toInt(0);
            const int processed = obj.value("processed").toInt(0);
            if (singleToast)
                showToast(matched > 0 ? tr("Metadata updated.") : tr("No matching metadata found."));
            else if (matched > 0)
                showToast(tr("Updated metadata for %1 of %2 game(s).").arg(matched).arg(processed));
        }
        drainPendingAutoEnrich();
        if (!m_catalogEnrichBusy)
            fetchMissingIcons();
    });
}

void Backend::autoEnrichGame(const QString &gid) {
    if (gid.trimmed().isEmpty() || !m_games.contains(gid.trimmed()) || m_demoMode)
        return;
    enqueueAutoEnrichGids({gid.trimmed()}, true);
}

void Backend::autoEnrichLibrary(bool onlyMissing) {
    if (m_catalogEnrichBusy || m_demoMode)
        return;
    m_catalogEnrichBusy = true;
    emit catalogStateChanged();
    QStringList args{"catalog-auto-enrich"};
    if (onlyMissing)
        args.append("--only-missing");
    runCoreJson(args, [this](const QJsonObject &obj, bool ok, const QString &err) {
        m_catalogEnrichBusy = false;
        emit catalogStateChanged();
        if (!ok) {
            showToast(err.isEmpty() ? tr("Auto-fill metadata failed.") : err, true);
        } else {
            refetchGamesFromDisk();
            refreshGamesDiskSnapshot();
            m_iconAttempted.clear();
            rebuildIconCache();
            syncGamesModel();
            rebuildSelectedGameCache(true);
            const int matched = obj.value("matched").toInt(0);
            const int processed = obj.value("processed").toInt(0);
            if (matched > 0)
                showToast(tr("Updated metadata for %1 of %2 game(s).").arg(matched).arg(processed));
            else
                showToast(tr("No matching metadata found."));
        }
        drainPendingAutoEnrich();
        if (!m_catalogEnrichBusy)
            fetchMissingIcons();
    });
}

void Backend::refreshProviderAuthStatus() {
    if (m_demoMode)
        return;
    runCoreJson({"provider-auth-status"}, [this](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok)
            return;
        const bool cfg = obj.value("providers").toObject().value("f95zone").toObject().value("configured").toBool(false);
        if (cfg != m_f95CookieConfigured) {
            m_f95CookieConfigured = cfg;
            emit providerAuthChanged();
        }
    });
}

void Backend::saveF95Cookie(const QString &cookie) {
    runCoreJsonWithStdin({"provider-auth-set", "f95zone", "--from-stdin"}, cookie,
                         [this](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok) {
            m_f95TestError = err.isEmpty() ? tr("Could not save cookie.") : err;
            m_f95TestStatus.clear();
            emit providerAuthChanged();
            showToast(m_f95TestError, true);
            return;
        }
        m_f95CookieConfigured = obj.value("configured").toBool(false);
        m_f95TestError.clear();
        m_f95TestStatus = m_f95CookieConfigured ? tr("Cookie saved.") : tr("Cookie cleared.");
        emit providerAuthChanged();
        showToast(m_f95TestStatus);
    });
}

void Backend::clearF95Cookie() {
    runCoreJson({"provider-auth-clear", "f95zone"}, [this](const QJsonObject &, bool ok, const QString &err) {
        if (!ok) {
            showToast(err.isEmpty() ? tr("Could not clear cookie.") : err, true);
            return;
        }
        m_f95CookieConfigured = false;
        m_f95TestError.clear();
        m_f95TestStatus = tr("Cookie cleared.");
        emit providerAuthChanged();
        showToast(tr("Cookie cleared."));
    });
}

void Backend::testF95Connection() {
    if (m_f95TestBusy)
        return;
    m_f95TestBusy = true;
    m_f95TestError.clear();
    m_f95TestStatus = tr("Testing…");
    emit providerAuthChanged();
    runCoreJson({"provider-auth-test", "f95zone"}, [this](const QJsonObject &, bool ok, const QString &err) {
        m_f95TestBusy = false;
        if (!ok) {
            m_f95TestStatus.clear();
            m_f95TestError = err.isEmpty()
                                 ? tr("F95zone session expired. Update the cookie in Settings.")
                                 : err;
            emit providerAuthChanged();
            return;
        }
        m_f95TestError.clear();
        m_f95TestStatus = tr("F95zone session is valid.");
        emit providerAuthChanged();
    });
}

