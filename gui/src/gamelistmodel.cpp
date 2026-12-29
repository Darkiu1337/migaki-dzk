#include "gamelistmodel.h"

#include <QVariantMap>

GameListModel::GameListModel(QObject *parent)
    : QAbstractListModel(parent) {}

int GameListModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : static_cast<int>(m_rows.size());
}

QVariant GameListModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() < 0 || index.row() >= m_rows.size())
        return {};
    const GameRow &r = m_rows.at(index.row());
    switch (role) {
    case GidRole: return r.gid;
    case NameRole: return r.name;
    case RunnerRole: return r.runner;
    case RunnerLabelRole: return r.runnerLabel;
    case VariantRole: return r.variant;
    case ModeTagRole: return r.modeTag;
    case PathRole: return r.path;
    case IconRole: return r.icon;
    case ShadersOnRole: return r.shadersOn;
    case UpscaleOnRole: return r.upscaleOn;
    case RunningRole: return r.running;
    case MissingRole: return r.missing;
    case ArchivedRole: return r.archived;
    case UserStatusRole: return r.userStatus;
    case DevStatusRole: return r.devStatus;
    case FavoriteRole: return r.favorite;
    case RatingRole: return r.rating;
    case UpdateAvailableRole: return r.updateAvailable;
    case InstalledVersionRole: return r.installedVersion;
    case LatestVersionRole: return r.latestVersion;
    case CoverRole: return r.cover;
    case DeveloperRole: return r.developer;
    case AddedAtRole: return r.addedAt;
    case TagsRole: return r.tags;
    case BatchSelectedRole: return r.batchSelected;
    default: return {};
    }
}

QHash<int, QByteArray> GameListModel::roleNames() const {
    return {
        {GidRole, "gid"},
        {NameRole, "name"},
        {RunnerRole, "runner"},
        {RunnerLabelRole, "runnerLabel"},
        {VariantRole, "variant"},
        {ModeTagRole, "modeTag"},
        {PathRole, "path"},
        {IconRole, "icon"},
        {ShadersOnRole, "shadersOn"},
        {UpscaleOnRole, "upscaleOn"},
        {RunningRole, "running"},
        {MissingRole, "missing"},
        {ArchivedRole, "archived"},
        {UserStatusRole, "userStatus"},
        {DevStatusRole, "devStatus"},
        {FavoriteRole, "favorite"},
        {RatingRole, "rating"},
        {UpdateAvailableRole, "updateAvailable"},
        {InstalledVersionRole, "installedVersion"},
        {LatestVersionRole, "latestVersion"},
        {CoverRole, "cover"},
        {DeveloperRole, "developer"},
        {AddedAtRole, "addedAt"},
        {TagsRole, "tags"},
        {BatchSelectedRole, "batchSelected"},
    };
}

QString GameListModel::gidAt(int row) const {
    if (row < 0 || row >= m_rows.size())
        return {};
    return m_rows.at(row).gid;
}

int GameListModel::indexOfGid(const QString &gid) const {
    for (int i = 0; i < m_rows.size(); ++i) {
        if (m_rows.at(i).gid == gid)
            return i;
    }
    return -1;
}

QVariantList GameListModel::toVariantList() const {
    QVariantList out;
    out.reserve(m_rows.size());
    for (const GameRow &r : m_rows) {
        QVariantMap m;
        m.insert("gid", r.gid);
        m.insert("name", r.name);
        m.insert("runner", r.runner);
        m.insert("runnerLabel", r.runnerLabel);
        m.insert("variant", r.variant);
        m.insert("modeTag", r.modeTag);
        m.insert("path", r.path);
        m.insert("icon", r.icon);
        m.insert("shadersOn", r.shadersOn);
        m.insert("upscaleOn", r.upscaleOn);
        m.insert("running", r.running);
        m.insert("missing", r.missing);
        m.insert("archived", r.archived);
        m.insert("userStatus", r.userStatus);
        m.insert("devStatus", r.devStatus);
        m.insert("favorite", r.favorite);
        m.insert("rating", r.rating);
        m.insert("updateAvailable", r.updateAvailable);
        m.insert("installedVersion", r.installedVersion);
        m.insert("latestVersion", r.latestVersion);
        m.insert("cover", r.cover);
        m.insert("developer", r.developer);
        m.insert("addedAt", r.addedAt);
        m.insert("tags", r.tags);
        m.insert("batchSelected", r.batchSelected);
        out.append(m);
    }
    return out;
}

bool GameListModel::sync(QList<GameRow> nextRows) {
    // Fast path 1: same size & same gid order -> in-place dataChanged only.
    if (nextRows.size() == m_rows.size()) {
        bool sameOrder = true;
        for (int i = 0; i < m_rows.size(); ++i) {
            if (m_rows.at(i).gid != nextRows.at(i).gid) {
                sameOrder = false;
                break;
            }
        }
        if (sameOrder) {
            bool anyChanged = false;
            for (int i = 0; i < m_rows.size(); ++i) {
                if (!(m_rows.at(i) == nextRows.at(i))) {
                    m_rows[i] = std::move(nextRows[i]);
                    const QModelIndex idx = index(i);
                    emit dataChanged(idx, idx);
                    anyChanged = true;
                }
            }
            return anyChanged;
        }

        // Fast path 4: single row moved (e.g. rating/status/name edit changes sort position).
        int firstDiff = -1;
        int lastDiff = -1;
        for (int i = 0; i < m_rows.size(); ++i) {
            if (m_rows.at(i).gid != nextRows.at(i).gid) {
                if (firstDiff < 0)
                    firstDiff = i;
                lastDiff = i;
            }
        }
        if (firstDiff >= 0 && lastDiff > firstDiff) {
            bool fwdMatch = (m_rows.at(firstDiff).gid == nextRows.at(lastDiff).gid);
            if (fwdMatch) {
                for (int i = firstDiff; i < lastDiff; ++i) {
                    if (m_rows.at(i + 1).gid != nextRows.at(i).gid) {
                        fwdMatch = false;
                        break;
                    }
                }
            }
            bool bwdMatch = !fwdMatch && (m_rows.at(lastDiff).gid == nextRows.at(firstDiff).gid);
            if (bwdMatch) {
                for (int i = firstDiff; i < lastDiff; ++i) {
                    if (m_rows.at(i).gid != nextRows.at(i + 1).gid) {
                        bwdMatch = false;
                        break;
                    }
                }
            }
            if (fwdMatch || bwdMatch) {
                const int src = fwdMatch ? firstDiff : lastDiff;
                const int dst = fwdMatch ? lastDiff : firstDiff;
                beginMoveRows(QModelIndex(), src, src, QModelIndex(), dst > src ? dst + 1 : dst);
                m_rows.move(src, dst);
                endMoveRows();
                for (int i = 0; i < m_rows.size(); ++i) {
                    if (!(m_rows.at(i) == nextRows.at(i))) {
                        m_rows[i] = std::move(nextRows[i]);
                        const QModelIndex idx = index(i);
                        emit dataChanged(idx, idx);
                    }
                }
                return true;
            }
        }
    }

    // Fast path 2: single row inserted (e.g. Add Game).
    if (nextRows.size() == m_rows.size() + 1) {
        int ins = -1;
        int i = 0, j = 0;
        bool ok = true;
        while (i < m_rows.size() && j < nextRows.size()) {
            if (m_rows.at(i).gid == nextRows.at(j).gid) {
                ++i;
                ++j;
            } else if (ins == -1) {
                ins = j++;
            } else {
                ok = false;
                break;
            }
        }
        if (ok) {
            if (ins == -1)
                ins = static_cast<int>(nextRows.size()) - 1;
            beginInsertRows(QModelIndex(), ins, ins);
            m_rows.insert(ins, nextRows.at(ins));
            endInsertRows();
            // Update any other modified rows in place.
            for (int k = 0; k < m_rows.size(); ++k) {
                if (k != ins && !(m_rows.at(k) == nextRows.at(k))) {
                    m_rows[k] = std::move(nextRows[k]);
                    const QModelIndex idx = index(k);
                    emit dataChanged(idx, idx);
                }
            }
            emit countChanged();
            return true;
        }
    }

    // Fast path 3: single row removed (e.g. Remove Game).
    if (m_rows.size() == nextRows.size() + 1) {
        int rem = -1;
        int i = 0, j = 0;
        bool ok = true;
        while (i < m_rows.size() && j < nextRows.size()) {
            if (m_rows.at(i).gid == nextRows.at(j).gid) {
                ++i;
                ++j;
            } else if (rem == -1) {
                rem = i++;
            } else {
                ok = false;
                break;
            }
        }
        if (ok) {
            if (rem == -1)
                rem = static_cast<int>(m_rows.size()) - 1;
            beginRemoveRows(QModelIndex(), rem, rem);
            m_rows.removeAt(rem);
            endRemoveRows();
            for (int k = 0; k < m_rows.size(); ++k) {
                if (!(m_rows.at(k) == nextRows.at(k))) {
                    m_rows[k] = std::move(nextRows[k]);
                    const QModelIndex idx = index(k);
                    emit dataChanged(idx, idx);
                }
            }
            emit countChanged();
            return true;
        }
    }

    const int oldCount = static_cast<int>(m_rows.size());
    beginResetModel();
    m_rows = std::move(nextRows);
    endResetModel();
    if (oldCount != m_rows.size())
        emit countChanged();
    return true;
}
