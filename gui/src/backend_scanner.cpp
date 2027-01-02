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

void Backend::resetFolderScan() {
    ++m_scanRequestId;
    m_scanParent.clear();
    m_scanUpgrades.clear();
    m_scanReady.clear();
    m_scanNeedsSel.clear();
    m_scanRemoved.clear();
    m_scanDuplicates.clear();
    m_scanBusy = false;
    m_scanAlreadyCount = 0;
    m_scanSkipped.clear();
    m_scanCurrentIndex = 0;
    m_scanPhase = "idle";
    m_scanError.clear();
    m_scanShaders = "0";
    m_scanUpscale = "0";
    rebuildFolderScanState();
}

void Backend::rebuildFolderScanState() {
    QVariantList resolvedItems;
    int checkedUpgrade = 0;
    int checkedAdd = 0;
    int checkedRemove = 0;
    int checkedDup = 0;

    for (const QVariant &v : std::as_const(m_scanUpgrades)) {
        if (v.toMap().value("checked").toBool())
            ++checkedUpgrade;
    }

    for (int i = 0; i < m_scanReady.size(); ++i) {
        QVariantMap item = m_scanReady[i].toMap();
        item.insert("source", "ready");
        item.insert("sourceIndex", i);
        item.insert("pickerIndex", -1);
        item.insert("targetName", QFileInfo(item.value("target").toString()).fileName());
        if (item.value("checked").toBool())
            ++checkedAdd;
        resolvedItems.append(item);
    }
    for (int i = 0; i < m_scanNeedsSel.size(); ++i) {
        const QVariantMap raw = m_scanNeedsSel[i].toMap();
        if (raw.value("skipped").toBool())
            continue;
        const QString chosenPath = raw.value("chosenPath").toString();
        if (chosenPath.isEmpty())
            continue;
        QVariantMap item;
        item.insert("name", raw.value("name"));
        item.insert("folder_name", raw.value("folder_name"));
        item.insert("folder", raw.value("folder"));
        item.insert("engine", raw.value("engine"));
        item.insert("detail", raw.value("detail"));
        item.insert("runner", raw.value("chosenRunner", "proton"));
        item.insert("target", chosenPath);
        item.insert("targetName", QFileInfo(chosenPath).fileName());
        item.insert("checked", raw.value("checked", true).toBool());
        item.insert("source", "needs_selection");
        item.insert("sourceIndex", i);
        item.insert("pickerIndex", i);
        if (item.value("checked").toBool())
            ++checkedAdd;
        resolvedItems.append(item);
    }
    for (const QVariant &v : std::as_const(m_scanRemoved)) {
        if (v.toMap().value("checked").toBool())
            ++checkedRemove;
    }
    for (const QVariant &v : std::as_const(m_scanDuplicates)) {
        if (v.toMap().value("checked").toBool())
            ++checkedDup;
    }

    QVariantMap currentItem;
    if (m_scanPhase == "selecting" && m_scanCurrentIndex >= 0 && m_scanCurrentIndex < m_scanNeedsSel.size())
        currentItem = m_scanNeedsSel[m_scanCurrentIndex].toMap();

    m_folderScan = QVariantMap{
        {"phase", m_scanPhase},
        {"parent", m_scanParent},
        {"error", m_scanError},
        {"pendingCount", m_scanNeedsSel.size()},
        {"currentIndex", m_scanCurrentIndex},
        {"currentItem", currentItem},
        {"upgrades", m_scanUpgrades},
        {"resolvedItems", resolvedItems},
        {"removedItems", m_scanRemoved},
        {"duplicateItems", m_scanDuplicates},
        {"alreadyInLibraryCount", m_scanAlreadyCount},
        {"skippedFolders", m_scanSkipped},
        {"checkedUpgradeCount", checkedUpgrade},
        {"checkedAddCount", checkedAdd},
        {"checkedRemoveCount", checkedRemove},
        {"checkedDuplicateCount", checkedDup},
        {"checkedTotal", checkedUpgrade + checkedAdd + checkedRemove + checkedDup},
        {"busy", m_scanBusy},
        {"shaders", m_scanShaders},
        {"upscale", m_scanUpscale},
    };
    emit folderScanChanged();
}

void Backend::browseScanFolder() {
    if (!m_picker)
        return;
    m_picker->pickDirectory(tr("Select parent folder to scan"), lastBrowseDir(),
                            [this](const QString &picked) {
                                if (!picked.isEmpty())
                                    scanParentFolder(picked);
                            });
}

void Backend::scanParentFolder(const QString &rawPath) {
    const QString path = rawPath.trimmed();
    if (path.isEmpty())
        return;
    rememberBrowseDir(path);
    const int reqId = ++m_scanRequestId;
    m_scanParent = path;
    m_scanUpgrades.clear();
    m_scanReady.clear();
    m_scanNeedsSel.clear();
    m_scanRemoved.clear();
    m_scanDuplicates.clear();
    m_scanBusy = false;
    m_scanAlreadyCount = 0;
    m_scanSkipped.clear();
    m_scanCurrentIndex = 0;
    m_scanError.clear();
    m_scanPhase = "scanning";
    rebuildFolderScanState();
    emit folderScanOpened();

    runCoreJson({"scan-folder", "--json", path}, [this, reqId](const QJsonObject &obj, bool ok, const QString &err) {
        if (reqId != m_scanRequestId)
            return;
        if (!ok || !obj.value("ok").toBool(true)) {
            m_scanPhase = "error";
            m_scanError = obj.value("error").toString(err.isEmpty() ? tr("Could not scan folder.") : err);
            rebuildFolderScanState();
            return;
        }
        m_scanParent = obj.value("parent").toString(m_scanParent);
        const QJsonArray upArr = obj.value("upgrades").toArray();
        for (const QJsonValue &v : upArr) {
            QVariantMap m = v.toObject().toVariantMap();
            const int saveFiles = v.toObject().value("saves").toObject().value("total_files").toInt(0);
            m.insert("checked", true);
            m.insert("migrateSaves", saveFiles > 0);
            m.insert("removeOldFolder", false);
            m_scanUpgrades.append(m);
        }
        const QJsonArray readyArr = obj.value("ready").toArray();
        for (const QJsonValue &v : readyArr) {
            QVariantMap m = v.toObject().toVariantMap();
            m.insert("checked", true);
            int olderSaves = 0;
            const QJsonArray olderArr = v.toObject().value("older_folders").toArray();
            for (const QJsonValue &ov : olderArr)
                olderSaves += ov.toObject().value("saves").toObject().value("total_files").toInt(0);
            m.insert("migrateSaves", olderSaves > 0);
            m.insert("removeOldFolders", false);
            m_scanReady.append(m);
        }
        const QJsonArray selArr = obj.value("needs_selection").toArray();
        for (const QJsonValue &v : selArr) {
            QVariantMap m = v.toObject().toVariantMap();
            m.insert("chosenPath", "");
            m.insert("chosenRunner", "proton");
            m.insert("skipped", false);
            m.insert("checked", true);
            m_scanNeedsSel.append(m);
        }
        const QJsonArray remArr = obj.value("removed").toArray();
        for (const QJsonValue &v : remArr) {
            QVariantMap m = v.toObject().toVariantMap();
            m.insert("checked", true);
            m_scanRemoved.append(m);
        }
        const QJsonArray dupArr = obj.value("duplicate_entries").toArray();
        for (const QJsonValue &v : dupArr) {
            QVariantMap m = v.toObject().toVariantMap();
            m.insert("checked", true);
            m_scanDuplicates.append(m);
        }
        m_scanAlreadyCount = obj.value("already_in_library").toArray().size();
        const QJsonArray skipArr = obj.value("skipped").toArray();
        for (const QJsonValue &v : skipArr)
            m_scanSkipped.append(v.toString());

        m_scanCurrentIndex = 0;
        if (!m_scanNeedsSel.isEmpty())
            m_scanPhase = "selecting";
        else if (!m_scanUpgrades.isEmpty() || !m_scanReady.isEmpty() || !m_scanRemoved.isEmpty() || !m_scanDuplicates.isEmpty())
            m_scanPhase = "review";
        else
            m_scanPhase = "empty";
        rebuildFolderScanState();
    });
}

void Backend::selectScanCandidate(const QString &exePath) {
    if (m_scanPhase != "selecting" || m_scanCurrentIndex < 0 || m_scanCurrentIndex >= m_scanNeedsSel.size())
        return;
    const QString clean = exePath.trimmed();
    if (clean.isEmpty())
        return;
    QVariantMap item = m_scanNeedsSel[m_scanCurrentIndex].toMap();
    QString runner = "proton";
    const QVariantList cands = item.value("candidates").toList();
    for (const QVariant &cv : cands) {
        const QVariantMap cm = cv.toMap();
        if (cm.value("path").toString() == clean) {
            const QString cr = cm.value("runner").toString();
            if (cr == "proton" || cr == "rpgmaker" || cr == "native")
                runner = cr;
            break;
        }
    }
    item.insert("chosenPath", clean);
    item.insert("chosenRunner", runner);
    item.insert("skipped", false);
    item.insert("checked", true);
    m_scanNeedsSel[m_scanCurrentIndex] = item;
    ++m_scanCurrentIndex;
    if (m_scanCurrentIndex >= m_scanNeedsSel.size())
        m_scanPhase = "review";
    rebuildFolderScanState();
}

void Backend::skipScanCandidate() {
    if (m_scanPhase != "selecting" || m_scanCurrentIndex < 0 || m_scanCurrentIndex >= m_scanNeedsSel.size())
        return;
    QVariantMap item = m_scanNeedsSel[m_scanCurrentIndex].toMap();
    item.insert("skipped", true);
    item.insert("chosenPath", "");
    item.insert("checked", false);
    m_scanNeedsSel[m_scanCurrentIndex] = item;
    ++m_scanCurrentIndex;
    if (m_scanCurrentIndex >= m_scanNeedsSel.size()) {
        bool anyPicked = false;
        for (const QVariant &v : std::as_const(m_scanNeedsSel)) {
            if (!v.toMap().value("skipped").toBool() && !v.toMap().value("chosenPath").toString().isEmpty()) {
                anyPicked = true;
                break;
            }
        }
        m_scanPhase = (!m_scanUpgrades.isEmpty() || !m_scanReady.isEmpty() || anyPicked || !m_scanRemoved.isEmpty() || !m_scanDuplicates.isEmpty())
                          ? "review"
                          : "empty";
    }
    rebuildFolderScanState();
}

void Backend::skipRemainingScanCandidates() {
    if (m_scanPhase != "selecting")
        return;
    for (int i = m_scanCurrentIndex; i < m_scanNeedsSel.size(); ++i) {
        QVariantMap item = m_scanNeedsSel[i].toMap();
        item.insert("skipped", true);
        item.insert("chosenPath", "");
        item.insert("checked", false);
        m_scanNeedsSel[i] = item;
    }
    m_scanCurrentIndex = m_scanNeedsSel.size();
    bool anyPicked = false;
    for (const QVariant &v : std::as_const(m_scanNeedsSel)) {
        if (!v.toMap().value("skipped").toBool() && !v.toMap().value("chosenPath").toString().isEmpty()) {
            anyPicked = true;
            break;
        }
    }
    m_scanPhase = (!m_scanUpgrades.isEmpty() || !m_scanReady.isEmpty() || anyPicked || !m_scanRemoved.isEmpty() || !m_scanDuplicates.isEmpty())
                      ? "review"
                      : "empty";
    rebuildFolderScanState();
}

void Backend::previousScanCandidate() {
    if (m_scanPhase == "review" && !m_scanNeedsSel.isEmpty()) {
        m_scanPhase = "selecting";
        m_scanCurrentIndex = m_scanNeedsSel.size() - 1;
        rebuildFolderScanState();
    } else if (m_scanPhase == "selecting" && m_scanCurrentIndex > 0) {
        --m_scanCurrentIndex;
        rebuildFolderScanState();
    }
}

void Backend::editScanSelection(int index) {
    if (index < 0 || index >= m_scanNeedsSel.size())
        return;
    m_scanCurrentIndex = index;
    m_scanPhase = "selecting";
    rebuildFolderScanState();
}

void Backend::setScanItemChecked(const QString &section, int index, bool checked) {
    if (section == "upgrades" && index >= 0 && index < m_scanUpgrades.size()) {
        QVariantMap m = m_scanUpgrades[index].toMap();
        m.insert("checked", checked);
        m_scanUpgrades[index] = m;
        rebuildFolderScanState();
    } else if (section == "add") {
        // index matches the flattened resolvedItems list
        int cursor = 0;
        for (int i = 0; i < m_scanReady.size(); ++i) {
            if (cursor == index) {
                QVariantMap m = m_scanReady[i].toMap();
                m.insert("checked", checked);
                m_scanReady[i] = m;
                rebuildFolderScanState();
                return;
            }
            ++cursor;
        }
        for (int i = 0; i < m_scanNeedsSel.size(); ++i) {
            const QVariantMap raw = m_scanNeedsSel[i].toMap();
            if (raw.value("skipped").toBool() || raw.value("chosenPath").toString().isEmpty())
                continue;
            if (cursor == index) {
                QVariantMap m = raw;
                m.insert("checked", checked);
                m_scanNeedsSel[i] = m;
                rebuildFolderScanState();
                return;
            }
            ++cursor;
        }
    } else if (section == "removed" && index >= 0 && index < m_scanRemoved.size()) {
        QVariantMap m = m_scanRemoved[index].toMap();
        m.insert("checked", checked);
        m_scanRemoved[index] = m;
        rebuildFolderScanState();
    } else if (section == "duplicates" && index >= 0 && index < m_scanDuplicates.size()) {
        QVariantMap m = m_scanDuplicates[index].toMap();
        m.insert("checked", checked);
        m_scanDuplicates[index] = m;
        rebuildFolderScanState();
    }
}

void Backend::setScanItemOption(const QString &section, int index, const QString &key, const QVariant &value) {
    if (section == "upgrades" && index >= 0 && index < m_scanUpgrades.size()) {
        QVariantMap m = m_scanUpgrades[index].toMap();
        m.insert(key, value);
        m_scanUpgrades[index] = m;
        rebuildFolderScanState();
    } else if (section == "add") {
        int cursor = 0;
        for (int i = 0; i < m_scanReady.size(); ++i) {
            if (cursor == index) {
                QVariantMap m = m_scanReady[i].toMap();
                m.insert(key, value);
                m_scanReady[i] = m;
                rebuildFolderScanState();
                return;
            }
            ++cursor;
        }
    }
}

void Backend::setScanOption(const QString &key, const QVariant &value) {
    const QString b = (value.toString() == "1" || value.toBool()) ? QStringLiteral("1") : QStringLiteral("0");
    if (key == "shaders")
        m_scanShaders = b;
    else if (key == "upscale")
        m_scanUpscale = b;
    rebuildFolderScanState();
}

bool Backend::commitFolderScan() {
    QVariantList toAdd;
    for (const QVariant &v : std::as_const(m_scanReady)) {
        const QVariantMap m = v.toMap();
        if (m.value("checked").toBool())
            toAdd.append(m);
    }
    for (const QVariant &v : std::as_const(m_scanNeedsSel)) {
        const QVariantMap m = v.toMap();
        if (!m.value("skipped").toBool() && m.value("checked").toBool()
            && !m.value("chosenPath").toString().isEmpty()) {
            QVariantMap addItem;
            addItem.insert("name", m.value("name"));
            addItem.insert("runner", m.value("chosenRunner", "proton"));
            addItem.insert("target", m.value("chosenPath"));
            toAdd.append(addItem);
        }
    }
    QStringList toRemoveGids;
    for (const QVariant &v : std::as_const(m_scanRemoved)) {
        const QVariantMap m = v.toMap();
        if (m.value("checked").toBool())
            toRemoveGids.append(m.value("gid").toString());
    }
    for (const QVariant &v : std::as_const(m_scanDuplicates)) {
        const QVariantMap m = v.toMap();
        if (m.value("checked").toBool())
            toRemoveGids.append(m.value("gid").toString());
    }
    if (toAdd.isEmpty() && toRemoveGids.isEmpty()) {
        resetFolderScan();
        return true;
    }

    StateFileLock gamesLock;
    StateFileLock upscaleLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)
        || !upscaleLock.acquire(upscaleJsonPath(), 1500, lockErr)) {
        m_scanError = tr("Could not lock %1: %2").arg(QFileInfo(gamesJsonPath()).fileName(), lockErr);
        rebuildFolderScanState();
        return false;
    }
    if (!refetchGamesFromDisk() || !refetchUpscaleFromDisk()) {
        m_scanError = m_lastStoreError.isEmpty() ? tr("Library reload failed.") : m_lastStoreError;
        rebuildFolderScanState();
        return false;
    }

    const QJsonObject backupGames = m_games;
    const QJsonObject backupUpscale = m_upscale;
    int removedCount = 0;
    int dupRemovedCount = 0;
    bool upscaleModified = false;

    QSet<QString> dupGidSet;
    for (const QVariant &v : std::as_const(m_scanDuplicates)) {
        const QVariantMap m = v.toMap();
        if (m.value("checked").toBool())
            dupGidSet.insert(m.value("gid").toString());
    }
    QStringList removedActual;
    for (const QString &gid : std::as_const(toRemoveGids)) {
        if (gid.isEmpty() || !m_games.contains(gid))
            continue;
        if (!m_runningGid.isEmpty() && gid == m_runningGid)
            continue;
        const QJsonObject g = m_games.value(gid).toObject();
        if (!dupGidSet.contains(gid) && (isArchivedGame(g) || hasCatalogData(g))) {
            // Never silently delete cataloged/archived games during folder scan.
            QJsonObject updated = g;
            QJsonObject cat = updated.value("catalog").toObject();
            cat.insert("archived", "1");
            if (cat.value("added_at").toString().isEmpty())
                cat.insert("added_at", utcNowIso());
            updated.insert("catalog", cat);
            m_games.insert(gid, updated);
            m_missingCache.remove(gid);
            continue;
        }
        m_games.remove(gid);
        if (m_upscale.contains(gid)) {
            m_upscale.remove(gid);
            upscaleModified = true;
        }
        removedActual.append(gid);
        if (dupGidSet.contains(gid))
            ++dupRemovedCount;
        else
            ++removedCount;
    }

    QSet<QString> existingPaths;
    for (auto it = m_games.constBegin(); it != m_games.constEnd(); ++it) {
        const QString ep = it.value().toObject().value("path").toString();
        if (!ep.isEmpty())
            existingPaths.insert(normalizedFilePath(ep));
    }

    QString firstAddedGid;
    QStringList addedGids;
    int addedCount = 0;
    for (const QVariant &v : std::as_const(toAdd)) {
        const QVariantMap m = v.toMap();
        const QString name = m.value("name").toString().trimmed();
        const QString path = m.value("target").toString().trimmed();
        const QString runner = m.value("runner", "proton").toString();
        if (name.isEmpty() || path.isEmpty() || !QFileInfo::exists(path))
            continue;
        if (runner == "rpgmaker" && !QFileInfo(path).isDir())
            continue;
        if (runner == "proton" && !QFileInfo(path).isFile())
            continue;
        if (runner == "native" && QFileInfo(path).isFile() && isWindowsPeFile(path))
            continue;
        const QString norm = normalizedFilePath(path);
        if (existingPaths.contains(norm))
            continue;

        const QString gid = uniqueId(slugify(name));
        QJsonObject entry;
        entry.insert("name", name);
        entry.insert("runner", runner);
        entry.insert("path", path);
        entry.insert("variant", "L");
        entry.insert("gpu", "auto (discrete GPU preferred)");
        entry.insert("fps", "off");
        entry.insert("hud", "0");
        entry.insert("prefix_mode", "shared");
        entry.insert("lang", "");
        entry.insert("wow64", "1");
        entry.insert("wayland", "0");
        entry.insert("shaders", m_scanShaders);
        entry.insert("upscale", m_scanUpscale);
        entry.insert("renpy_renderer", "auto");
        entry.insert("gl_mode", "zink");
        const QString detVer = m.value("version").toString().trimmed();
        if (!detVer.isEmpty()) {
            QJsonObject catObj = defaultCatalogObj();
            catObj.insert("installed_version", detVer);
            catObj.insert("added_at", utcNowIso());
            entry.insert("catalog", catObj);
        }

        m_games.insert(gid, entry);
        existingPaths.insert(norm);
        if (firstAddedGid.isEmpty())
            firstAddedGid = gid;
        addedGids.append(gid);
        ++addedCount;
    }

    if (addedCount == 0 && removedActual.isEmpty()) {
        resetFolderScan();
        return true;
    }

    if (!saveGamesStoreLocked(true)) {
        m_games = backupGames;
        m_upscale = backupUpscale;
        m_scanError = m_lastStoreError.isEmpty() ? tr("Could not save settings.") : m_lastStoreError;
        rebuildFolderScanState();
        return false;
    }
    if (upscaleModified && !saveUpscaleStoreLocked()) {
        m_games = backupGames;
        m_upscale = backupUpscale;
        saveGamesStoreLocked(true);
        m_scanError = m_lastStoreError.isEmpty() ? tr("Could not save settings.") : m_lastStoreError;
        rebuildFolderScanState();
        return false;
    }

    for (const QString &gid : std::as_const(removedActual)) {
        m_toolsCache.remove(gid);
        m_upscaleProfiles.remove(gid);
        m_missingCache.remove(gid);
    }
    syncGamesModel();
    ensureGameDirWatcherPaths();
    if (!firstAddedGid.isEmpty())
        selectGame(firstAddedGid);
    else if (!m_games.contains(m_selectedGid)) {
        const QString nextGid = m_gamesModel->count() > 0 ? m_gamesModel->gidAt(0) : QString();
        applySelection(nextGid, true);
    }
    const bool willAutoEnrich = !m_demoMode && m_autoEnrichNewGames && !addedGids.isEmpty();
    if (willAutoEnrich) {
        for (const QString &ag : std::as_const(addedGids))
            m_iconAttempted.insert(ag);
    }
    fetchMissingIcons();

    QStringList parts;
    if (addedCount > 0)
        parts.append(tr("%1 added").arg(addedCount));
    if (removedCount > 0)
        parts.append(tr("%1 removed").arg(removedCount));
    if (dupRemovedCount > 0)
        parts.append(tr("%1 duplicate(s) cleaned").arg(dupRemovedCount));
    showToast(tr("Library updated: %1.").arg(parts.join(", ")));
    resetFolderScan();
    if (willAutoEnrich)
        enqueueAutoEnrichGids(addedGids, false);
    return true;
}

void Backend::submitFolderScan() {
    if (m_scanBusy)
        return;
    QList<QStringList> tasks;
    for (const QVariant &v : std::as_const(m_scanUpgrades)) {
        const QVariantMap m = v.toMap();
        if (!m.value("checked").toBool())
            continue;
        const QString gid = m.value("gid").toString().trimmed();
        const QString target = m.value("target").toString().trimmed();
        if (gid.isEmpty() || target.isEmpty())
            continue;
        QStringList args{"apply-upgrade", gid, "--path", target, "--json"};
        const QString runner = m.value("runner").toString().trimmed();
        if (!runner.isEmpty())
            args << "--runner" << runner;
        const QString ver = m.value("new_version").toString().trimmed();
        if (!ver.isEmpty())
            args << "--version" << ver;
        args << (m.value("migrateSaves", true).toBool() ? "--migrate-saves" : "--no-migrate-saves");
        args << (m.value("removeOldFolder", false).toBool() ? "--remove-old" : "--no-remove-old");
        const QString mergeGid = m.value("merge_remove_gid").toString().trimmed();
        if (!mergeGid.isEmpty())
            args << "--merge-remove-gid" << mergeGid;
        if (!m_scanParent.isEmpty())
            args << "--protected-dir" << m_scanParent;
        tasks.append(args);
    }

    // Queue older sibling folder trash/migration tasks for newly added ready items.
    for (const QVariant &v : std::as_const(m_scanReady)) {
        const QVariantMap m = v.toMap();
        if (!m.value("checked").toBool())
            continue;
        const bool migrate = m.value("migrateSaves", false).toBool();
        const bool removeOld = m.value("removeOldFolders", false).toBool();
        if (!removeOld)
            continue;
        const QString newFolder = m.value("folder").toString().trimmed();
        const QString newRunner = m.value("runner").toString().trimmed();
        const QVariantList olders = m.value("older_folders").toList();
        for (const QVariant &ov : olders) {
            const QVariantMap om = ov.toMap();
            const QString of = om.value("folder").toString().trimmed();
            if (of.isEmpty() || newFolder.isEmpty())
                continue;
            QStringList args{"trash-folder", of, "--new-folder", newFolder, "--json"};
            if (migrate) {
                args << "--migrate-saves-to" << newFolder
                     << "--old-runner" << om.value("runner").toString()
                     << "--new-runner" << newRunner;
            }
            if (!m_scanParent.isEmpty())
                args << "--protected-dir" << m_scanParent;
            tasks.append(args);
        }
    }

    if (tasks.isEmpty()) {
        if (commitFolderScan())
            emit folderScanCompleted();
        return;
    }

    m_scanBusy = true;
    m_scanError.clear();
    rebuildFolderScanState();
    runNextScanUpgradeTask(tasks, 0, 0, 0, 0, {}, {});
}

void Backend::runNextScanUpgradeTask(const QList<QStringList> &tasks, int idx, int upgradedCount,
                                     int savesCopied, int trashedCount, const QStringList &warnings,
                                     const QString &lastGid) {
    if (idx >= tasks.size()) {
        // Now commit any remaining adds/removals/duplicates.
        const bool ok = commitFolderScan();
        m_scanBusy = false;
        if (!ok) {
            rebuildFolderScanState();
            return;
        }
        refetchGamesFromDisk();
        refreshGamesDiskSnapshot();
        refetchUpscaleFromDisk();
        syncGamesModel();
        ensureGameDirWatcherPaths();
        if (!lastGid.isEmpty() && m_games.contains(lastGid)) {
            if (m_selectedGid == lastGid)
                rebuildSelectedGameCache(true);
            else
                selectGame(lastGid);
        }
        fetchMissingIcons();

        QStringList parts;
        if (upgradedCount > 0)
            parts.append(tr("%1 updated").arg(upgradedCount));
        if (savesCopied > 0)
            parts.append(tr("%1 save file(s) copied").arg(savesCopied));
        if (trashedCount > 0)
            parts.append(tr("%1 old folder(s) moved to Trash").arg(trashedCount));
        if (!warnings.isEmpty())
            showToast(tr("Upgrades finished with warning: %1").arg(warnings.constFirst()), true);
        else if (!parts.isEmpty())
            showToast(tr("Library updated: %1.").arg(parts.join(", ")));
        emit folderScanCompleted();
        return;
    }

    const QStringList args = tasks.at(idx);
    const bool isUpgrade = (args.value(0) == "apply-upgrade");
    std::shared_ptr<QEventLoopLocker> locker;
    if (isUpgrade)
        locker = std::make_shared<QEventLoopLocker>();
    runCoreJson(args, [this, tasks, idx, upgradedCount, savesCopied, trashedCount, warnings, lastGid, isUpgrade, args, locker](
                          const QJsonObject &obj, bool ok, const QString &err) {
        int nextUp = upgradedCount;
        int nextSaves = savesCopied;
        int nextTrash = trashedCount;
        QStringList nextWarn = warnings;
        QString nextGid = lastGid;
        if (!ok || !obj.value("ok").toBool(true)) {
            const QString msg = obj.value("error").toString(err.isEmpty() ? tr("Upgrade failed.") : err);
            nextWarn.append(msg);
        } else {
            if (isUpgrade) {
                ++nextUp;
                nextGid = obj.value("gid").toString(args.value(1));
                if (obj.value("old_folder_removed").toBool())
                    ++nextTrash;
                const QString w = obj.value("old_folder_warning").toString();
                if (!w.isEmpty())
                    nextWarn.append(w);
            } else {
                ++nextTrash;
            }
            nextSaves += obj.value("saves_copied").toInt(0);
        }
        runNextScanUpgradeTask(tasks, idx + 1, nextUp, nextSaves, nextTrash, nextWarn, nextGid);
    });
}

