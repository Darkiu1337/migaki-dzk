#include "backend.h"
#include "filepicker.h"
#include "gamelistmodel.h"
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
#include <QJsonParseError>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>
#include <QRegularExpression>
#include <QSaveFile>
#include <QStandardPaths>
#include <QThread>
#include <QUrl>
#include <algorithm>
#include <cerrno>
#include <csignal>
#include <vector>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/types.h>
#include <unistd.h>

namespace {

// Cross-process advisory lock compatible with core/store.py's flock on
// "<path>.lock".  Held only for the duration of a JSON read-modify-write.
class StateFileLock {
public:
    StateFileLock() = default;
    ~StateFileLock() { release(); }
    StateFileLock(const StateFileLock &) = delete;
    StateFileLock &operator=(const StateFileLock &) = delete;

    bool acquire(const QString &statePath, int timeoutMs, QString &err) {
        const QString lockPath = statePath + ".lock";
        QDir().mkpath(QFileInfo(lockPath).absolutePath());
        const QByteArray native = QFile::encodeName(lockPath);
        m_fd = ::open(native.constData(), O_CREAT | O_RDWR, 0600);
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
            // Keep painting/timers alive while waiting; user input stays
            // queued so no QML handler can re-enter a mutation concurrently.
            QCoreApplication::processEvents(QEventLoop::ExcludeUserInputEvents);
            QThread::msleep(5);
        }
    }

    void release() {
        if (m_fd >= 0) {
            ::flock(m_fd, LOCK_UN);
            ::close(m_fd);
            m_fd = -1;
        }
    }

private:
    int m_fd = -1;
};

QByteArray fileContentHash(const QString &path) {
    if (!QFileInfo::exists(path))
        return {};
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly))
        return {};
    return QCryptographicHash::hash(f.readAll(), QCryptographicHash::Sha256);
}

bool isArchivedGame(const QJsonObject &g) {
    return g.value("catalog").toObject().value("archived").toString("0") == "1";
}

bool hasCatalogData(const QJsonObject &g) {
    const QJsonObject c = g.value("catalog").toObject();
    if (c.isEmpty())
        return false;
    if (c.value("archived").toString("0") == "1") return true;
    if (c.value("favorite").toString("0") == "1") return true;
    const QString us = c.value("user_status").toString("none");
    if (!us.isEmpty() && us != "none") return true;
    const QString ds = c.value("dev_status").toString("unknown");
    if (!ds.isEmpty() && ds != "unknown") return true;
    if (c.value("rating").toInt(0) > 0) return true;
    for (const char *k : {"installed_version", "latest_version", "notes", "developer",
                          "release_date", "updated_date", "synopsis", "cover", "preferred_title"}) {
        if (!c.value(QLatin1String(k)).toString().trimmed().isEmpty())
            return true;
    }
    if (!c.value("tags").toArray().isEmpty()) return true;
    if (!c.value("sources").toArray().isEmpty()) return true;
    return false;
}

QString normalizeCatalogVersion(const QString &raw) {
    static const QRegularExpression chVerPrefixRe(
        QStringLiteral("^(?:chapter|ch\\.?)[\\s._-]*(?=\\d+\\.\\d+)"),
        QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression prefixRe(
        QStringLiteral("^(?:v|ver\\.?|version|build|ep\\.?|episode)\\s*"),
        QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression chNumRe(
        QStringLiteral("\\b(?:chapter|ch\\.?)[\\s._-]*(\\d+)\\b"),
        QRegularExpression::CaseInsensitiveOption);
    QString s = raw.trimmed();
    if (s.isEmpty())
        return {};
    s.remove(chVerPrefixRe);
    s.remove(prefixRe);
    s.replace(chNumRe, QStringLiteral("ch.\\1"));
    s = s.simplified().toLower();
    return s;
}

bool catalogVersionsDiffer(const QString &installed, const QString &latest, const QString &ignored = {}) {
    const QString latRaw = latest.trimmed();
    const QString lat = normalizeCatalogVersion(latRaw);
    if (lat.isEmpty())
        return false;
    const QString ignRaw = ignored.trimmed();
    if (!ignRaw.isEmpty()
        && (ignRaw.compare(latRaw, Qt::CaseInsensitive) == 0 || normalizeCatalogVersion(ignRaw) == lat)) {
        return false;
    }
    const QString ins = normalizeCatalogVersion(installed);
    if (ins.isEmpty() || lat == ins)
        return false;
    static const QRegularExpression coreRe(QStringLiteral("^(\\d+(?:\\.\\d+)*)(.*)$"));
    static const QRegularExpression embeddedVerRe(
        QStringLiteral("(?:^|[\\s._\\-])v\\s*(\\d+(?:\\.\\d+)*)(?=$|[\\s._\\-])"),
        QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression nonUpdateStageRe(
        QStringLiteral("^(?:alpha|beta|public|patreon|final|full|completed?|release|super\\s+gamer|"
                       "uncensored|extended|remake|edition|demo)(?:\\s+(?:alpha|beta|public|patreon|"
                       "final|full|completed?|release|super\\s+gamer|uncensored|extended|remake|edition|demo))*$"),
        QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression seasonalSpecialRe(
        QStringLiteral("\\b(?:christmas|xmas|halloween|valentine'?s?|easter|april\\s*fool'?s?|special|"
                       "bonus|teaser|trailer|demo|ost|soundtrack|side\\s+story|extra|prologue)\\b"),
        QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression digitRe(QStringLiteral("\\d"));

    auto trimTail = [](QString t) {
        while (!t.isEmpty() && QStringLiteral(" -_.").contains(t.front()))
            t.remove(0, 1);
        while (!t.isEmpty() && QStringLiteral(" -_.").contains(t.back()))
            t.chop(1);
        return t;
    };
    auto toParts = [](const QString &num) {
        QVector<int> parts;
        for (const QString &p : num.split('.'))
            parts.append(p.toInt());
        while (parts.size() > 1 && parts.last() == 0)
            parts.removeLast();
        return parts;
    };

    const auto mi = coreRe.match(ins);
    auto ml = coreRe.match(lat);
    if (mi.hasMatch() && !ml.hasMatch()) {
        const auto me = embeddedVerRe.match(latRaw);
        if (me.hasMatch()) {
            const QString emb = normalizeCatalogVersion(me.captured(1));
            const auto mle = coreRe.match(emb);
            if (mle.hasMatch() && toParts(mle.captured(1)) == toParts(mi.captured(1))
                && trimTail(mi.captured(2)).isEmpty()) {
                return false;
            }
        }
    }
    auto parseRichVersion = [](const QString &raw) -> std::tuple<bool, QVector<int>, int, int, QString> {
        static const QRegularExpression letterRe(QStringLiteral("^(\\d+(?:\\.\\d+)*)([a-z])?(?:\\b|$)"),
                                                 QRegularExpression::CaseInsensitiveOption);
        static const QRegularExpression chPartRe(
            QStringLiteral("\\b(?:ch(?:apter)?|ep(?:isode)?)[\\s._\\-]*(\\d+)(?:[\\s._\\-]*(?:p|pt|part)[\\s._\\-]*(\\d+))?\\b"),
            QRegularExpression::CaseInsensitiveOption);
        static const QHash<QString, int> stageRank = {
            {"alpha", 1}, {"a", 1}, {"wip", 1},
            {"preview", 2}, {"beta", 2}, {"b", 2},
            {"rc", 3}, {"pre", 3},
            {"release", 4}, {"final", 4}, {"gold", 4}, {"full", 4},
            {"public", 4}, {"completed", 4}, {"complete", 4}, {"", 4},
        };
        const QString norm = normalizeCatalogVersion(raw);
        if (norm.isEmpty())
            return {false, {}, 0, 4, {}};
        QVector<int> nums;
        int letter = 0;
        QString rest;
        const auto lm = letterRe.match(norm);
        if (lm.hasMatch()) {
            for (const QString &p : lm.captured(1).split('.'))
                nums.append(p.toInt());
            while (nums.size() > 1 && nums.last() == 0)
                nums.removeLast();
            if (!lm.captured(2).isEmpty())
                letter = lm.captured(2).at(0).toLower().unicode() - 'a' + 1;
            rest = norm.mid(lm.capturedEnd());
        } else {
            const auto cm = chPartRe.match(raw);
            if (!cm.hasMatch())
                return {false, {}, 0, 4, {}};
            nums.append(cm.captured(1).toInt());
            if (!cm.captured(2).isEmpty())
                nums.append(cm.captured(2).toInt());
            rest = raw.mid(cm.capturedEnd()).toLower();
        }
        while (!rest.isEmpty() && QStringLiteral(" -_.,()").contains(rest.front()))
            rest.remove(0, 1);
        while (!rest.isEmpty() && QStringLiteral(" -_.,()").contains(rest.back()))
            rest.chop(1);
        int stage = 4;
        if (!rest.isEmpty()) {
            static const QRegularExpression sepRe(QStringLiteral("[\\s._\\-]+"));
            const auto sp = sepRe.match(rest);
            const QString firstTok = (sp.hasMatch() ? rest.left(sp.capturedStart()) : rest).toLower();
            if (stageRank.contains(firstTok)) {
                stage = stageRank.value(firstTok, 4);
                rest = sp.hasMatch() ? rest.mid(sp.capturedEnd()) : QString();
                while (!rest.isEmpty() && QStringLiteral(" -_.,()").contains(rest.front()))
                    rest.remove(0, 1);
                while (!rest.isEmpty() && QStringLiteral(" -_.,()").contains(rest.back()))
                    rest.chop(1);
            }
        }
        return {true, nums, letter, stage, rest};
    };

    const auto ri = parseRichVersion(installed);
    const auto rl = parseRichVersion(latRaw);
    if (std::get<0>(ri) && std::get<0>(rl)) {
        const QVector<int> &pi = std::get<1>(ri);
        const QVector<int> &pl = std::get<1>(rl);
        const int n = std::max(pi.size(), pl.size());
        for (int i = 0; i < n; ++i) {
            const int ai = i < pi.size() ? pi[i] : 0;
            const int al = i < pl.size() ? pl[i] : 0;
            if (al > ai) return true;
            if (al < ai) return false;
        }
        const int li = std::get<2>(ri), ll = std::get<2>(rl);
        if (ll > li) return true;
        if (ll < li) return false;
        const QString &ti = std::get<4>(ri);
        const QString &tl = std::get<4>(rl);
        if (ti.isEmpty() && !tl.isEmpty() && tl.front().isDigit())
            return true;
        const int si = std::get<3>(ri), sl = std::get<3>(rl);
        if (sl > si) return true;
        if (sl < si) return false;
        const auto mti = coreRe.match(ti);
        const auto mtl = coreRe.match(tl);
        if (mti.hasMatch() && mtl.hasMatch()) {
            const QVector<int> tpi = toParts(mti.captured(1));
            const QVector<int> tpl = toParts(mtl.captured(1));
            const int tn = std::max(tpi.size(), tpl.size());
            for (int i = 0; i < tn; ++i) {
                const int ai = i < tpi.size() ? tpi[i] : 0;
                const int al = i < tpl.size() ? tpl[i] : 0;
                if (al > ai) return true;
                if (al < ai) return false;
            }
        }
        if (tl == ti)
            return false;
        if (ti.isEmpty() && !tl.isEmpty() && nonUpdateStageRe.match(tl).hasMatch())
            return false;
        return true;
    }

    if (mi.hasMatch() && ml.hasMatch()) {
        const QVector<int> pi = toParts(mi.captured(1));
        const QVector<int> pl = toParts(ml.captured(1));
        const int n = std::max(pi.size(), pl.size());
        for (int i = 0; i < n; ++i) {
            const int ai = i < pi.size() ? pi[i] : 0;
            const int al = i < pl.size() ? pl[i] : 0;
            if (al > ai) return true;
            if (al < ai) return false;
        }
        const QString ti = trimTail(mi.captured(2));
        const QString tl = trimTail(ml.captured(2));
        if (tl == ti)
            return false;
        if (ti.isEmpty() && !tl.isEmpty() && nonUpdateStageRe.match(tl).hasMatch())
            return false;
        return true;
    }
    if (digitRe.match(ins).hasMatch() && !digitRe.match(lat).hasMatch()
        && seasonalSpecialRe.match(lat).hasMatch()) {
        return false;
    }
    return true;
}

QString dlsitePendingUpdateDate(const QJsonObject &cat) {
    static const QRegularExpression isoDateRe(QStringLiteral("^\\d{4}-\\d{2}-\\d{2}$"));
    const QString ign = cat.value("ignored_version").toString().trimmed().toLower();
    QString baseDate = cat.value("updated_date").toString().trimmed().left(10);
    if (!isoDateRe.match(baseDate).hasMatch())
        baseDate.clear();
    QString best;
    for (const QJsonValue &sv : cat.value("sources").toArray()) {
        const QJsonObject so = sv.toObject();
        if (so.value("provider").toString().toLower() != "dlsite")
            continue;
        const QJsonObject extra = so.value("extra").toObject();
        const QString cand = extra.value("latest_update_date").toString().trimmed().left(10);
        if (!isoDateRe.match(cand).hasMatch())
            continue;
        if (ign == QStringLiteral("dlsite-date:") + cand.toLower())
            continue;
        if (extra.value("ignored_update_date").toString().trimmed().left(10) == cand)
            continue;
        QString seen = extra.value("last_seen_update_date").toString().trimmed().left(10);
        if (!isoDateRe.match(seen).hasMatch())
            seen = baseDate;
        else if (!baseDate.isEmpty() && baseDate > seen)
            seen = baseDate;
        if (!seen.isEmpty() && cand > seen && cand > best)
            best = cand;
    }
    return best;
}

bool catalogHasUpdate(const QJsonObject &cat) {
    if (catalogVersionsDiffer(cat.value("installed_version").toString(),
                              cat.value("latest_version").toString(),
                              cat.value("ignored_version").toString())) {
        return true;
    }
    return !dlsitePendingUpdateDate(cat).isEmpty();
}

QString validateLaunchEnvText(const QString &raw) {
    if (raw.isEmpty())
        return {};
    static const QRegularExpression keyRe(QStringLiteral("^[A-Za-z_][A-Za-z0-9_]*$"));
    for (const QChar &ch : raw) {
        if ((ch.unicode() < 32 && ch != '\n' && ch != '\r') || ch.unicode() == 127)
            return QObject::tr("Environment variables must not contain control characters.");
    }
    const QStringList lines = raw.split(QLatin1Char('\n'));
    for (const QString &line : lines) {
        const QString s = line.trimmed();
        if (s.isEmpty() || s.startsWith('#'))
            continue;
        const int eq = s.indexOf('=');
        if (eq <= 0)
            return QObject::tr("Invalid KEY=VALUE pair: %1").arg(s);
        const QString key = s.left(eq).trimmed();
        if (!keyRe.match(key).hasMatch())
            return QObject::tr("Invalid environment variable name: %1").arg(key);
    }
    return {};
}

QString validateLaunchArgsText(const QString &raw) {
    if (raw.isEmpty())
        return {};
    for (const QChar &ch : raw) {
        if (ch.unicode() < 32 || ch.unicode() == 127)
            return QObject::tr("Launch arguments must not contain control characters.");
    }
    bool inSingle = false;
    bool inDouble = false;
    bool escaped = false;
    for (const QChar &ch : raw) {
        if (escaped) {
            escaped = false;
            continue;
        }
        if (ch == '\\' && !inSingle) {
            escaped = true;
            continue;
        }
        if (ch == '\'' && !inDouble)
            inSingle = !inSingle;
        else if (ch == '"' && !inSingle)
            inDouble = !inDouble;
    }
    if (inSingle || inDouble || escaped)
        return QObject::tr("Unclosed quote in launch arguments.");
    return {};
}

QJsonObject defaultCatalogObj() {
    QJsonObject c;
    c.insert("archived", "0");
    c.insert("dev_status", "unknown");
    c.insert("user_status", "none");
    c.insert("installed_version", "");
    c.insert("latest_version", "");
    c.insert("ignored_version", "");
    c.insert("last_checked_at", "");
    c.insert("rating", 0);
    c.insert("favorite", "0");
    c.insert("tags", QJsonArray{});
    c.insert("notes", "");
    c.insert("developer", "");
    c.insert("release_date", "");
    c.insert("updated_date", "");
    c.insert("synopsis", "");
    c.insert("cover", "");
    c.insert("preferred_title", "");
    c.insert("original_name", "");
    c.insert("icon_source", "");
    c.insert("added_at", "");
    c.insert("sources", QJsonArray{});
    return c;
}

QString utcNowIso() {
    return QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
}

int userStatusSortRank(const QString &status) {
    if (status == "playing") return 0;
    if (status == "waiting_update") return 1;
    if (status == "backlog") return 2;
    if (status == "on_hold") return 3;
    if (status == "completed") return 4;
    if (status == "dropped") return 5;
    return 6;
}

QString guessProviderFromRef(const QString &ref) {
    const QString low = ref.trimmed().toLower();
    if (low.contains("f95zone.to/threads/")) return QStringLiteral("f95zone");
    if (low.contains("vndb.org/")) return QStringLiteral("vndb");
    if (low.contains("dlsite.com/")) return QStringLiteral("dlsite");
    if (low.contains("ryuugames.com/")) return QStringLiteral("ryuugames");
    if (low.contains("kimochi.info/")) return QStringLiteral("kimochi");
    static const QRegularExpression rjRe(QStringLiteral("^(?:rj|vj|bj)\\d{6,8}$"));
    if (rjRe.match(low).hasMatch()) return QStringLiteral("dlsite");
    static const QRegularExpression vndbRe(QStringLiteral("^v\\d+$"));
    if (vndbRe.match(low).hasMatch()) return QStringLiteral("vndb");
    static const QRegularExpression numRe(QStringLiteral("^\\d{2,10}$"));
    if (numRe.match(low).hasMatch()) return QStringLiteral("f95zone");
    return QStringLiteral("manual");
}

QString buildSourceUrl(const QString &provider, const QString &idOrUrl) {
    const QString raw = idOrUrl.trimmed();
    if (raw.startsWith("https://") || raw.startsWith("http://"))
        return raw;
    if (provider == "f95zone" && !raw.isEmpty())
        return QStringLiteral("https://f95zone.to/threads/%1/").arg(raw);
    if (provider == "vndb" && !raw.isEmpty())
        return QStringLiteral("https://vndb.org/%1").arg(raw.toLower());
    if (provider == "dlsite" && !raw.isEmpty())
        return QStringLiteral("https://www.dlsite.com/maniax/work/=/product_id/%1.html").arg(raw.toUpper());
    return {};
}

QString extractSourceId(const QString &provider, const QString &idOrUrl) {
    const QString raw = idOrUrl.trimmed();
    if (provider == "f95zone") {
        static const QRegularExpression re(QStringLiteral("f95zone\\.to/threads/(?:[^/?#]*\\.)?(\\d+)"),
                                           QRegularExpression::CaseInsensitiveOption);
        const auto m = re.match(raw);
        if (m.hasMatch()) return m.captured(1);
    } else if (provider == "vndb") {
        static const QRegularExpression re(QStringLiteral("vndb\\.org/(v\\d+)"),
                                           QRegularExpression::CaseInsensitiveOption);
        const auto m = re.match(raw);
        if (m.hasMatch()) return m.captured(1).toLower();
    } else if (provider == "dlsite") {
        static const QRegularExpression re(QStringLiteral("((?:RJ|VJ|BJ)\\d{6,8})"),
                                           QRegularExpression::CaseInsensitiveOption);
        const auto m = re.match(raw);
        if (m.hasMatch()) return m.captured(1).toUpper();
    }
    return raw;
}

QPair<bool, QPair<qint64, qint64>> fileMetaTuple(const QString &path) {
    const QFileInfo fi(path);
    if (!fi.exists())
        return {false, {-1, -1}};
    return {true, {fi.size(), fi.lastModified().toMSecsSinceEpoch()}};
}

bool isBenignLogLine(const QString &line) {
    const QString low = line.toLower();
    return low.contains("wayland not detected, starting in x11")
        || low.contains("got the same buffer committed twice")
        || low.contains("account_consistency_mode_manager")
        || low.contains("chrome/browser/push_messaging")
        || (low.contains("wayland_object.cc") && low.contains("binding to"));
}

bool rotateJsonBackupBytes(const QString &path, const QByteArray &raw) {
    if (raw.isEmpty())
        return false;
    const QString bak = path + ".bak";
    for (int i = 4; i >= 1; --i) {
        const QString src = (i == 1) ? bak : QString("%1.%2").arg(bak).arg(i - 1);
        const QString dst = QString("%1.%2").arg(bak).arg(i);
        if (QFileInfo::exists(src)) {
            QFile::remove(dst);
            QFile::rename(src, dst);
        }
    }
    QFile out(bak);
    if (!out.open(QIODevice::WriteOnly | QIODevice::Truncate))
        return false;
    out.write(raw);
    out.close();
    out.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    return true;
}

QString runnerBadge(const QString &runner) {
    if (runner == "rpgmaker")
        return "RPG Maker";
    if (runner == "native")
        return QCoreApplication::translate("Backend", "Native");
    return "Proton";
}

} // namespace

Backend::Backend(const QString &repoRoot, const QString &configDir, FilePicker *picker, QObject *parent, bool demoMode)
    : QObject(parent),
      m_repoRoot(repoRoot.isEmpty() ? resolveRepoRoot() : repoRoot),
      m_configDir(configDir.isEmpty() ? QDir::homePath() + "/.config/migaki" : configDir),
      m_iconCacheDir((!configDir.isEmpty() && configDir != QDir::homePath() + "/.config/migaki")
                         ? (configDir + "/cache/icons")
                         : (QDir::homePath() + "/.cache/migaki/icons")),
      m_coversDir((!configDir.isEmpty() && configDir != QDir::homePath() + "/.config/migaki")
                      ? (configDir + "/cache/covers")
                      : (QDir::homePath() + "/.cache/migaki/covers")),
      m_picker(picker),
      m_gamesModel(new GameListModel(this)),
      m_demoMode(demoMode || (qEnvironmentVariableIsSet("MIGAKI_DEMO")
                              && !qEnvironmentVariable("MIGAKI_DEMO").trimmed().isEmpty()
                              && qEnvironmentVariable("MIGAKI_DEMO").trimmed() != "0")),
      m_statusText(tr("Idle")) {
    m_gpus = QStringList{"auto (discrete GPU preferred)"};
    m_protons = QVariantList{
        QVariantMap{{"label", "umu-managed (UMU-Proton)"}, {"value", ""}, {"wow64", true}},
    };
    m_gamescopeInstalled = QFileInfo(m_repoRoot + "/runtime/gamescope/bin/gamescope").isExecutable()
                           || QFileInfo(QDir::homePath() + "/.local/lib/migaki/gamescope/bin/gamescope").isExecutable();

    m_toastTimer.setSingleShot(true);
    m_toastTimer.setInterval(4000);
    connect(&m_toastTimer, &QTimer::timeout, this, &Backend::dismissToast);

    m_selectRefreshTimer.setSingleShot(true);
    m_selectRefreshTimer.setInterval(120);
    connect(&m_selectRefreshTimer, &QTimer::timeout, this, [this] {
        if (m_selectedGid.isEmpty() || m_demoMode)
            return;
        refreshSelectedToolsInternal(false);
        refreshUpscaleProfile(m_selectedGid, false);
        if (m_activeTab == 1) {
            refreshSaves();
            if (m_games.value(m_selectedGid).toObject().value("runner").toString("proton") == "proton")
                refreshPrefixInfo();
        } else if (m_activeTab == 2) {
            refreshDesktopShortcutStatus();
        }
        if (m_previewActive && m_previewDirty)
            refreshPreview();
    });

    m_previewTimer.setSingleShot(true);
    m_previewTimer.setInterval(50);
    connect(&m_previewTimer, &QTimer::timeout, this, &Backend::refreshPreview);

    m_iconNotifyTimer.setSingleShot(true);
    m_iconNotifyTimer.setInterval(80);
    connect(&m_iconNotifyTimer, &QTimer::timeout, this, [this] {
        syncGamesModel();
        if (!m_selectedGid.isEmpty())
            rebuildSelectedGameCache(true);
    });

    m_logFlushTimer.setSingleShot(true);
    m_logFlushTimer.setInterval(150);
    connect(&m_logFlushTimer, &QTimer::timeout, this, [this] {
        emit logChanged();
    });

    const bool defaultConfig = (m_configDir == QDir::homePath() + "/.config/migaki");
    m_logDir = defaultConfig ? QDir::homePath() + "/.cache/migaki/logs"
                             : m_configDir + "/logs";

    m_reloadDebounce.setSingleShot(true);
    m_reloadDebounce.setInterval(180);
    connect(&m_reloadDebounce, &QTimer::timeout, this, [this] {
        if (m_demoMode)
            return;
        ensureWatcherPaths();
        const qint64 now = QDateTime::currentMSecsSinceEpoch();
        if (now < m_saveGuardUntil) {
            // An external write landed while our own save guard was active:
            // re-schedule instead of silently dropping the reload.
            m_reloadDebounce.start(static_cast<int>(m_saveGuardUntil - now + 20));
            return;
        }
        if (m_catalogEnrichBusy || m_catalogUpdatesBusy) {
            const qint64 sinceLast = now - m_lastQuietSyncMs;
            if (sinceLast < 1500) {
                m_reloadDebounce.start(static_cast<int>(1500 - sinceLast));
                return;
            }
            if (!hasRelevantDiskChange())
                return;
            m_lastQuietSyncMs = now;
            syncGamesFromDiskQuiet();
            return;
        }
        if (!hasRelevantDiskChange())
            return;
        reloadFromDisk();
        if (m_corruptPaths.isEmpty())
            showToast(tr("Library reloaded."));
    });

    // Build core QProcessEnvironment once instead of copying OS env on every call.
    m_cachedCoreEnv = QProcessEnvironment::systemEnvironment();
    const QString existingPy = m_cachedCoreEnv.value("PYTHONPATH");
    m_cachedCoreEnv.insert("PYTHONPATH", existingPy.isEmpty() ? m_repoRoot : m_repoRoot + ":" + existingPy);
    const QString localBin = QDir::homePath() + "/.local/bin";
    const QString envPath = m_cachedCoreEnv.value("PATH");
    if (!envPath.split(':').contains(localBin))
        m_cachedCoreEnv.insert("PATH", localBin + ":" + envPath);
    if (!m_configDir.isEmpty() && m_configDir != QDir::homePath() + "/.config/migaki") {
        m_cachedCoreEnv.insert("MIGAKI_CONFIG_DIR", m_configDir);
        m_cachedCoreEnv.insert("MIGAKI_CACHE_DIR", m_configDir + "/cache");
        m_cachedCoreEnv.insert("MIGAKI_GAMES_JSON", gamesJsonPath());
        m_cachedCoreEnv.insert("MIGAKI_ICON_CACHE", m_iconCacheDir);
        m_cachedCoreEnv.insert("MIGAKI_COVERS_DIR", m_coversDir);
        m_cachedCoreEnv.insert("MIGAKI_PROVIDER_AUTH_JSON",
                               m_configDir + "/provider_auth.json");
    }

    m_rpgEditor = new RpgEditorServer(this);
    connect(m_rpgEditor, &RpgEditorServer::toastRequested, this, &Backend::showToast);

    m_memoryScanner = new MemoryScanner(this);
    connect(m_memoryScanner, &MemoryScanner::toastRequested, this, &Backend::showToast);

    loadCatalogDefaults();
    resetAddDraft();
    resetFolderScan();
    if (!m_demoMode)
        loadStores();
    setupWatcher();
    if (!m_demoMode && m_corruptPaths.isEmpty())
        pruneRemovedGameFolders(false);
    setupGameDirWatcher();
    refreshProviderAuthStatus();
    const QString savedLang = m_settings.value("language").toString().trimmed();
    m_language = (savedLang == "pt-BR" || savedLang == "pt") ? QString("pt-BR") : QString("en");
    const QString savedTheme = m_settings.value("theme_mode").toString().trimmed();
    m_themeMode = (savedTheme == "omarchy") ? QString("omarchy") : QString("migaki");
    m_fontFamily = m_settings.value("gui_font").toString().trimmed();
    m_autoEnrichNewGames = m_settings.value("catalog_auto_enrich", true).toBool();
    m_autoCheckUpdates = m_settings.value("auto_check_updates", false).toBool();
    m_rpgEditor->setLanguage(m_language);

    // Pick first game automatically so the detail pane opens populated.
    if (m_gamesModel->count() > 0)
        selectGame(m_gamesModel->gidAt(0));

    m_cascadeWatchTimer.setInterval(2500);
    m_cascadeWatchTimer.setSingleShot(false);
    connect(&m_cascadeWatchTimer, &QTimer::timeout, this, &Backend::refreshCascadeDownloads);

    m_coreWatchdogTimer.setInterval(1000);
    m_coreWatchdogTimer.setSingleShot(false);
    connect(&m_coreWatchdogTimer, &QTimer::timeout, this, &Backend::checkCoreWorkerTimeouts);

    m_updateKillTimer.setSingleShot(true);
    m_updateKillTimer.setInterval(3000);
    connect(&m_updateKillTimer, &QTimer::timeout, this, [this] {
        if (m_updateProc)
            killProcessGroup(m_updateProc, SIGKILL);
    });

    // Background probes: never block window startup.
    if (!m_repoRoot.isEmpty() && QFileInfo::exists(m_repoRoot + "/core/__main__.py"))
        QTimer::singleShot(120, this, &Backend::probeSystemAsync);

    // Opt-in startup update check (E4 / D3): minimum 12-hour interval, silent offline failure.
    if (!m_demoMode && m_autoCheckUpdates && !m_repoRoot.isEmpty()) {
        QTimer::singleShot(4000, this, [this] {
            if (!m_autoCheckUpdates || m_catalogUpdatesBusy)
                return;
            const QString lastIso = m_settings.value("last_auto_update_check_at").toString().trimmed();
            const QDateTime lastDt = QDateTime::fromString(lastIso, Qt::ISODate);
            if (lastDt.isValid() && lastDt.secsTo(QDateTime::currentDateTimeUtc()) < 12 * 3600)
                return;
            writeConfigValue("last_auto_update_check_at", utcNowIso());
            checkCatalogUpdatesSilent(QString(), true);
        });
    }
}

Backend::~Backend() {
    closeActiveLogFile();
    stopCoreWorker();
    for (QProcess *proc : findChildren<QProcess *>()) {
        proc->disconnect();
        if (proc->state() != QProcess::NotRunning) {
            proc->kill();
            proc->waitForFinished(500);
        }
    }
    m_doctorProc = nullptr;
    m_updateProc = nullptr;
    m_cascadeProc = nullptr;
    m_gameProc = nullptr;
    m_prefixToolProc = nullptr;
    m_prefixCmdResolving = false;
}

QString Backend::resolveRepoRoot() {
    const QString envRoot = qEnvironmentVariable("MIGAKI_ROOT");
    if (!envRoot.isEmpty() && QFileInfo::exists(envRoot + "/core/__main__.py"))
        return envRoot;
    QDir dir(QCoreApplication::applicationDirPath());
    for (int i = 0; i < 5; ++i) {
        if (QFileInfo::exists(dir.filePath("core/__main__.py")))
            return dir.absolutePath();
        if (!dir.cdUp())
            break;
    }
    const QString cwd = QDir::currentPath();
    if (QFileInfo::exists(cwd + "/core/__main__.py"))
        return cwd;
    return {};
}

QString Backend::slugify(const QString &name) {
    QString s = name.toLower();
    s.replace(QRegularExpression("[^a-z0-9]+"), "-");
    while (s.startsWith('-'))
        s.remove(0, 1);
    while (s.endsWith('-'))
        s.chop(1);
    return s.isEmpty() ? QString("game") : s;
}

QString Backend::normalizedFilePath(const QString &path) {
    const QFileInfo fi(path);
    QString abs = fi.canonicalFilePath();
    if (abs.isEmpty())
        abs = fi.absoluteFilePath();
    return QDir::cleanPath(abs);
}

bool Backend::isWindowsPeFile(const QString &path) const {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly))
        return false;
    return f.read(2) == QByteArray("MZ");
}

void Backend::validateGameEntryShot(const QJsonObject &entry, QString &err, QString skipGid) const {
    validateGameEntryStructure(entry, err, skipGid, true);
}

void Backend::validateGameEntryStructure(const QJsonObject &entry, QString &err, QString skipGid,
                                         bool requirePathExists, bool checkDuplicatePath) const {
    err.clear();
    const QString path = entry.value("path").toString().trimmed();
    const QString runner = entry.value("runner").toString("proton");
    const bool archived = isArchivedGame(entry);
    if (runner != "proton" && runner != "rpgmaker" && runner != "native") {
        err = tr("This runner cannot launch this path.");
        return;
    }
    if (!archived && requirePathExists && (path.isEmpty() || !QFileInfo::exists(path))) {
        err = tr("Path not found.");
        return;
    }
    if (!path.isEmpty()) {
        const QString norm = normalizedFilePath(path);
        if (checkDuplicatePath) {
            for (auto it = m_games.begin(); it != m_games.end(); ++it) {
                if (it.key() == skipGid)
                    continue;
                const QString other = it.value().toObject().value("path").toString();
                if (!other.isEmpty() && normalizedFilePath(other) == norm) {
                    err = tr("Duplicate path already in library.");
                    return;
                }
            }
        }
        const bool exists = QFileInfo::exists(path);
        if (exists && runner == "rpgmaker" && !QFileInfo(path).isDir()) {
            err = tr("The RPG Maker runner needs the game folder, not a file.");
            return;
        }
        if (exists && runner == "proton" && QFileInfo(path).isDir()) {
            err = tr("The Proton runner needs a .exe file, not a folder.");
            return;
        }
        if (exists && runner == "native" && QFileInfo(path).isFile() && isWindowsPeFile(path)) {
            err = tr("This runner cannot launch this path.");
            return;
        }
    }
}

QObject *Backend::rpgEditor() const { return m_rpgEditor; }
QObject *Backend::memoryScanner() const { return m_memoryScanner; }

void Backend::setTranslator(Translator *translator) {
    m_translator = translator;
    if (!m_translator)
        return;
    m_translator->setLanguage(m_language);
    if (!running())
        setStatus(tr("Idle"));
    emit languageChanged();
    syncGamesModel();
    rebuildSelectedGameCache(true);
    emit catalogChanged();
    emit systemChanged();
}

bool Backend::setLanguage(const QString &lang) {
    const QString norm = (lang == "pt-BR" || lang == "pt") ? QString("pt-BR") : QString("en");
    const QString prev = m_language;
    if (!writeConfigValue("language", norm)) {
        emit settingsChanged();
        emit languageChanged();
        return false;
    }
    m_language = norm;
    if (m_translator)
        m_translator->setLanguage(norm);
    if (m_rpgEditor)
        m_rpgEditor->setLanguage(norm);
    if (!running())
        setStatus(tr("Idle"));
    emit settingsChanged();
    emit languageChanged();
    syncGamesModel();
    rebuildSelectedGameCache(true);
    emit catalogChanged();
    emit systemChanged();
    Q_UNUSED(prev);
    showToast(tr("Language updated."));
    return true;
}

void Backend::setTheme(Theme *theme) {
    m_theme = theme;
    if (m_theme) {
        m_theme->setMode(m_themeMode);
        m_theme->setFontFamily(m_fontFamily);
    }
}

bool Backend::setThemeMode(const QString &mode) {
    const QString norm = (mode == "omarchy") ? QString("omarchy") : QString("migaki");
    if (!writeConfigValue("theme_mode", norm)) {
        emit settingsChanged();
        emit themeModeChanged();
        return false;
    }
    m_themeMode = norm;
    if (m_theme)
        m_theme->setMode(norm);
    emit settingsChanged();
    emit themeModeChanged();
    showToast(tr("Theme updated."));
    return true;
}

bool Backend::setFontFamily(const QString &family) {
    const QString norm = family.trimmed();
    if (!writeConfigValue("gui_font", norm, true)) {
        emit settingsChanged();
        emit fontFamilyChanged();
        return false;
    }
    m_fontFamily = norm;
    if (m_theme)
        m_theme->setFontFamily(norm);
    emit settingsChanged();
    emit fontFamilyChanged();
    showToast(tr("Font updated."));
    return true;
}

void Backend::applyLoadedSettings() {
    const QString savedLang = m_settings.value("language").toString().trimmed();
    const QString lang = (savedLang == "pt-BR" || savedLang == "pt") ? QString("pt-BR") : QString("en");
    const bool langChanged = (lang != m_language);
    m_language = lang;
    if (m_translator)
        m_translator->setLanguage(m_language);
    if (m_rpgEditor)
        m_rpgEditor->setLanguage(m_language);
    const QString savedTheme = m_settings.value("theme_mode").toString().trimmed();
    const QString themeMode = (savedTheme == "omarchy") ? QString("omarchy") : QString("migaki");
    const bool themeChanged = (themeMode != m_themeMode);
    m_themeMode = themeMode;
    const QString fontFamily = m_settings.value("gui_font").toString().trimmed();
    const bool fontChanged = (fontFamily != m_fontFamily);
    m_fontFamily = fontFamily;
    m_autoEnrichNewGames = m_settings.value("catalog_auto_enrich", true).toBool();
    m_autoCheckUpdates = m_settings.value("auto_check_updates", false).toBool();
    if (m_theme) {
        m_theme->setMode(m_themeMode);
        m_theme->setFontFamily(m_fontFamily);
    }
    if (langChanged) {
        if (!running())
            setStatus(tr("Idle"));
        emit languageChanged();
        syncGamesModel();
        rebuildSelectedGameCache(true);
        emit catalogChanged();
        emit systemChanged();
    }
    if (themeChanged)
        emit themeModeChanged();
    if (fontChanged)
        emit fontFamilyChanged();
    emit settingsChanged();
}

bool Backend::startLiveEditorServer(quint16 port) {
    return m_rpgEditor ? m_rpgEditor->start(port) : false;
}

QString Backend::gamesJsonPath() const {
    const QString envGames = qEnvironmentVariable("MIGAKI_GAMES_JSON");
    if (!envGames.isEmpty() && m_configDir == QDir::homePath() + "/.config/migaki")
        return envGames;
    return m_configDir + "/games.json";
}

QString Backend::configJsonPath() const { return m_configDir + "/config.json"; }
QString Backend::upscaleJsonPath() const { return m_configDir + "/upscale.json"; }

QStringList Backend::locales() const {
    return {
        "",
        "ja_JP.UTF-8",
        "zh_CN.UTF-8",
        "zh_TW.UTF-8",
        "ko_KR.UTF-8",
        "pt_BR.UTF-8",
        "en_US.UTF-8",
        "es_ES.UTF-8",
        "fr_FR.UTF-8",
        "de_DE.UTF-8",
        "ru_RU.UTF-8",
    };
}

void Backend::loadCatalogDefaults() {
    m_variants = {
        QVariantMap{{"id", "S"}, {"family", "cnn"}, {"badge", "CNN"}, {"tier", "Light"}, {"res", "480p - 720p"}, {"cost", 1}, {"note", "Lightest neural network; fast on integrated GPUs and small windows."}},
        QVariantMap{{"id", "M"}, {"family", "cnn"}, {"badge", "CNN"}, {"tier", "Balanced"}, {"res", "720p - 900p"}, {"cost", 2}, {"note", "Balanced sharpness and speed; great default for 720p/768p visual novels."}},
        QVariantMap{{"id", "L"}, {"family", "cnn"}, {"badge", "CNN"}, {"tier", "Sharp"}, {"res", "900p - 1080p"}, {"cost", 3}, {"note", "Strong line and texture reconstruction; ideal for 1080p visual novels."}},
        QVariantMap{{"id", "VL"}, {"family", "cnn"}, {"badge", "CNN"}, {"tier", "Very Large"}, {"res", "1080p - 1440p"}, {"cost", 6}, {"note", "Larger network for fine high-res detail; high GPU cost."}},
        QVariantMap{{"id", "UL"}, {"family", "cnn"}, {"badge", "CNN"}, {"tier", "Ultra"}, {"res", "1440p - 4K"}, {"cost", 8}, {"note", "Heaviest network; maximum quality and VRAM/GPU usage."}},
        QVariantMap{{"id", "Soft_S"}, {"family", "soft"}, {"badge", "SOFT"}, {"tier", "Light"}, {"res", "480p - 720p"}, {"cost", 1}, {"note", "Soft-tuned light network for aliased or downscaled art."}},
        QVariantMap{{"id", "Soft_M"}, {"family", "soft"}, {"badge", "SOFT"}, {"tier", "Balanced"}, {"res", "720p - 900p"}, {"cost", 2}, {"note", "Soft-tuned balanced network; reduces ringing on gradients."}},
        QVariantMap{{"id", "Soft_L"}, {"family", "soft"}, {"badge", "SOFT"}, {"tier", "Sharp"}, {"res", "900p - 1080p"}, {"cost", 3}, {"note", "Soft-tuned strong network for soft artwork and blurred backgrounds."}},
        QVariantMap{{"id", "Soft_VL"}, {"family", "soft"}, {"badge", "SOFT"}, {"tier", "Very Large"}, {"res", "1080p - 1440p"}, {"cost", 6}, {"note", "Soft-tuned very large network; heavy GPU cost."}},
        QVariantMap{{"id", "Soft_UL"}, {"family", "soft"}, {"badge", "SOFT"}, {"tier", "Ultra"}, {"res", "1440p - 4K"}, {"cost", 8}, {"note", "Soft-tuned ultra network; heaviest GPU cost."}},
        QVariantMap{{"id", "Clear_Restore"}, {"family", "clear"}, {"badge", "3D"}, {"tier", "Restore"}, {"res", "Native 3D"}, {"cost", 2}, {"note", "3D: deband + denoised luma sharpen + edge-stopped clarity."}},
        QVariantMap{{"id", "Clear_Restore_AA"}, {"family", "clear"}, {"badge", "3D"}, {"tier", "Restore + AA"}, {"res", "Native 3D"}, {"cost", 4}, {"note", "3D: deband + SMAA + denoised sharpen + edge-stopped clarity."}},
        QVariantMap{{"id", "Clear_Restore_Vivid"}, {"family", "clear"}, {"badge", "3D"}, {"tier", "Restore Vivid"}, {"res", "Native 3D"}, {"cost", 3}, {"note", "3D: deband + denoised sharpen + clarity + gentle vibrance."}},
    };
    m_upscaleFilters = {
        QVariantMap{{"value", "cunny-4x12"}, {"label", "CuNNy 4x12-NVL (Light)"}, {"family", "cunny"}, {"tag", "CuNNy"}, {"neural2x", true}},
        QVariantMap{{"value", "cunny"}, {"label", "CuNNy 4x16-NVL (Balanced)"}, {"family", "cunny"}, {"tag", "CuNNy"}, {"neural2x", true}},
        QVariantMap{{"value", "cunny-4x24"}, {"label", "CuNNy 4x24-NVL (Sharp)"}, {"family", "cunny"}, {"tag", "CuNNy"}, {"neural2x", true}},
        QVariantMap{{"value", "cunny-8x32"}, {"label", "CuNNy 8x32-NVL (Ultra)"}, {"family", "cunny"}, {"tag", "CuNNy"}, {"neural2x", true}},
        QVariantMap{{"value", "fsrcnnx-8"}, {"label", "FSRCNNX 8-0-4-1 (Balanced 3D)"}, {"family", "fsrcnnx"}, {"tag", "FSRCNNX"}, {"neural2x", true}},
        QVariantMap{{"value", "fsrcnnx-16"}, {"label", "FSRCNNX 16-0-4-1 (Sharp 3D)"}, {"family", "fsrcnnx"}, {"tag", "FSRCNNX"}, {"neural2x", true}},
        QVariantMap{{"value", "anime4k-3d"}, {"label", "Anime4K 3D US (Fast)"}, {"family", "anime4k_3d"}, {"tag", "Anime4K 3D"}, {"neural2x", true}},
        QVariantMap{{"value", "anime4k-3d-aa"}, {"label", "Anime4K 3D AA US (Anti-Aliasing)"}, {"family", "anime4k_3d"}, {"tag", "Anime4K 3D"}, {"neural2x", true}},
        QVariantMap{{"value", "artcnn-c4f16"}, {"label", "ArtCNN C4F16 (Balanced)"}, {"family", "artcnn"}, {"tag", "ArtCNN"}, {"neural2x", true}},
        QVariantMap{{"value", "artcnn-c4f16-ds"}, {"label", "ArtCNN C4F16 DS (Denoise + Sharp)"}, {"family", "artcnn"}, {"tag", "ArtCNN"}, {"neural2x", true}},
        QVariantMap{{"value", "artcnn-c4f32-ds"}, {"label", "ArtCNN C4F32 DS (Ultra)"}, {"family", "artcnn"}, {"tag", "ArtCNN"}, {"neural2x", true}},
        QVariantMap{{"value", "anime4k"}, {"label", "Anime4K CNN UL"}, {"family", "anime4k"}, {"tag", "Anime4K"}, {"neural2x", true}},
        QVariantMap{{"value", "fsr"}, {"label", "AMD FSR 1.0"}, {"family", "spatial"}, {"tag", "FSR"}, {"neural2x", false}},
        QVariantMap{{"value", "nis"}, {"label", "NVIDIA Image Scaling"}, {"family", "spatial"}, {"tag", "NIS"}, {"neural2x", false}},
        QVariantMap{{"value", "pixel"}, {"label", "Pixel (Integer)"}, {"family", "classic"}, {"tag", "Pixel"}, {"neural2x", false}},
        QVariantMap{{"value", "linear"}, {"label", "Bilinear"}, {"family", "classic"}, {"tag", "Bilinear"}, {"neural2x", false}},
        QVariantMap{{"value", "nearest"}, {"label", "Nearest Neighbor"}, {"family", "classic"}, {"tag", "Nearest"}, {"neural2x", false}},
    };
    m_upscaleTagByFilter.clear();
    for (const QVariant &v : m_upscaleFilters) {
        const QVariantMap m = v.toMap();
        const QString val = m.value("value").toString();
        const QString tag = m.value("tag").toString();
        if (!val.isEmpty() && !tag.isEmpty())
            m_upscaleTagByFilter.insert(val, tag);
    }
}

bool Backend::readJsonObjectChecked(const QString &path, QJsonObject &out, QString &err) const {
    err.clear();
    QFile f(path);
    if (!f.exists()) {
        m_lastValidatedRaw.remove(path);
        m_lastValidatedStat.remove(path);
        return true;
    }
    if (!f.open(QIODevice::ReadOnly)) {
        m_lastValidatedRaw.remove(path);
        m_lastValidatedStat.remove(path);
        err = tr("Cannot read %1").arg(path);
        return false;
    }
    QJsonParseError perr{};
    const QByteArray raw = f.readAll();
    const auto doc = QJsonDocument::fromJson(raw, &perr);
    if (perr.error != QJsonParseError::NoError || !doc.isObject()) {
        m_lastValidatedRaw.remove(path);
        m_lastValidatedStat.remove(path);
        err = tr("Invalid JSON in %1").arg(QFileInfo(path).fileName());
        return false;
    }
    out = doc.object();
    const auto meta = fileMetaTuple(path);
    m_lastValidatedRaw.insert(path, raw);
    m_lastValidatedStat.insert(path, {meta.first, meta.second.first, meta.second.second});
    return true;
}

QStringList Backend::corruptStores() const {
    QStringList names;
    if (m_corruptPaths.contains(gamesJsonPath()))
        names.append(QStringLiteral("games"));
    if (m_corruptPaths.contains(upscaleJsonPath()))
        names.append(QStringLiteral("upscale"));
    if (m_corruptPaths.contains(configJsonPath()))
        names.append(QStringLiteral("config"));
    return names;
}

bool Backend::showStoreError(const QString &message) {
    m_lastStoreError = message;
    showToast(message, true);
    return false;
}

void Backend::loadStores() {
    bool corruptChanged = false;
    auto loadSection = [this, &corruptChanged](const QString &path, const QString &section) -> QJsonObject {
        QJsonObject root;
        QString err;
        if (!readJsonObjectChecked(path, root, err)) {
            if (!m_corruptPaths.contains(path)) {
                m_corruptPaths.insert(path);
                corruptChanged = true;
            }
            showToast(tr("Corrupt %1 — restore the backup.").arg(QFileInfo(path).fileName()), true);
            QJsonObject bak;
            QString bakErr;
            if (readJsonObjectChecked(path + ".bak", bak, bakErr)) {
                if (!section.isEmpty())
                    return bak.value(section).toObject();
                return bak;
            }
            return {};
        }
        if (m_corruptPaths.remove(path))
            corruptChanged = true;
        return section.isEmpty() ? root : root.value(section).toObject();
    };
    m_games = loadSection(gamesJsonPath(), "games");
    m_upscale = loadSection(upscaleJsonPath(), "games");
    const QJsonObject cfg = loadSection(configJsonPath(), "");
    m_settings = cfg.toVariantMap();
    refreshDiskSnapshot();
    if (corruptChanged)
        emit storesChanged();
    rebuildIconCache();
    syncGamesModel();
    rebuildSelectedGameCache(false);
    emit settingsChanged();
}

void Backend::setupWatcher() {
    if (m_demoMode)
        return;
    if (!m_watcher) {
        m_watcher = new QFileSystemWatcher(this);
        connect(m_watcher, &QFileSystemWatcher::fileChanged, this, [this](const QString &path) {
            if (path != gamesJsonPath() && path != upscaleJsonPath() && path != configJsonPath())
                return;
            m_reloadDebounce.start();
        });
        connect(m_watcher, &QFileSystemWatcher::directoryChanged, this, [this](const QString &) {
            m_reloadDebounce.start();
        });
    }
    ensureWatcherPaths();
}

void Backend::ensureWatcherPaths() {
    if (m_demoMode || !m_watcher)
        return;
    const QDir dir(m_configDir);
    if (dir.exists()) {
        // Drop any temporary ancestor watch used before the config dir existed.
        for (const QString &watched : m_watcher->directories()) {
            if (watched != m_configDir)
                m_watcher->removePath(watched);
        }
        if (!m_watcher->directories().contains(m_configDir))
            m_watcher->addPath(m_configDir);
    } else {
        // Watch the nearest existing ancestor so creating the config directory
        // is noticed even on a fresh install.
        QString watched = m_configDir;
        while (!watched.isEmpty() && !QDir(watched).exists()) {
            const QString parent = QFileInfo(watched).absolutePath();
            if (parent == watched)
                break;
            watched = parent;
        }
        if (!watched.isEmpty() && QDir(watched).exists()
            && !m_watcher->directories().contains(watched)) {
            m_watcher->addPath(watched);
        }
    }
    for (const QString &p : {gamesJsonPath(), upscaleJsonPath(), configJsonPath()}) {
        if (QFileInfo::exists(p) && !m_watcher->files().contains(p))
            m_watcher->addPath(p);
    }
}

void Backend::refreshDiskSnapshot() {
    m_diskHashes.clear();
    m_diskStats.clear();
    for (const QString &p : {gamesJsonPath(), upscaleJsonPath(), configJsonPath()}) {
        const DiskFileStat st = m_lastValidatedStat.value(p);
        if (st.exists && m_lastValidatedRaw.contains(p)) {
            m_diskStats.insert(p, st);
            m_diskHashes.insert(p, QCryptographicHash::hash(m_lastValidatedRaw.value(p), QCryptographicHash::Sha256));
            continue;
        }
        const auto meta = fileMetaTuple(p);
        m_diskStats.insert(p, {meta.first, meta.second.first, meta.second.second});
        const QByteArray hash = fileContentHash(p);
        if (!hash.isEmpty())
            m_diskHashes.insert(p, hash);
    }
}

void Backend::refreshGamesDiskSnapshot() {
    const QString p = gamesJsonPath();
    const DiskFileStat st = m_lastValidatedStat.value(p);
    if (st.exists && m_lastValidatedRaw.contains(p)) {
        m_diskStats.insert(p, st);
        m_diskHashes.insert(p, QCryptographicHash::hash(m_lastValidatedRaw.value(p), QCryptographicHash::Sha256));
        return;
    }
    const auto meta = fileMetaTuple(p);
    m_diskStats.insert(p, {meta.first, meta.second.first, meta.second.second});
    const QByteArray hash = fileContentHash(p);
    if (!hash.isEmpty())
        m_diskHashes.insert(p, hash);
}

void Backend::syncGamesFromDiskQuiet() {
    if (m_demoMode)
        return;
    const QJsonObject prevSelected = m_selectedGid.isEmpty() ? QJsonObject{} : m_games.value(m_selectedGid).toObject();
    if (!refetchGamesFromDisk())
        return;
    refreshGamesDiskSnapshot();
    rebuildIconCache();
    syncGamesModel();
    if (!m_selectedGid.isEmpty() && m_games.value(m_selectedGid).toObject() != prevSelected)
        rebuildSelectedGameCache(true);
}

bool Backend::hasRelevantDiskChange() const {
    for (const QString &p : {gamesJsonPath(), upscaleJsonPath(), configJsonPath()}) {
        const auto meta = fileMetaTuple(p);
        const DiskFileStat cur{meta.first, meta.second.first, meta.second.second};
        const DiskFileStat prev = m_diskStats.value(p);
        if (cur.exists == prev.exists && cur.size == prev.size && cur.mtimeMs == prev.mtimeMs)
            continue;
        if (fileContentHash(p) != m_diskHashes.value(p))
            return true;
        m_diskStats.insert(p, cur);
    }
    return false;
}

void Backend::reloadFromDisk() {
    if (m_demoMode)
        return;
    m_toolsCache.clear();
    m_upscaleProfiles.clear();
    m_missingCache.clear();
    const QString keepSel = m_selectedGid;
    loadStores();
    ensureGameDirWatcherPaths();
    applyLoadedSettings();
    const QString nextGid = (!keepSel.isEmpty() && m_games.contains(keepSel))
                                ? keepSel
                                : (m_gamesModel->count() > 0 ? m_gamesModel->gidAt(0) : QString());
    applySelection(nextGid, true);
    m_selectRefreshTimer.stop();
    refreshSelectedToolsInternal(true);
    if (!m_selectedGid.isEmpty())
        refreshUpscaleProfile(m_selectedGid, true);
    refreshProviderAuthStatus();
    m_previewDirty = true;
    if (m_previewActive)
        refreshPreview();
    emit toolsChanged();
}

bool Backend::refetchGamesFromDisk() {
    if (m_demoMode)
        return true;
    const QString path = gamesJsonPath();
    if (!m_corruptPaths.contains(path) && m_lastGamesSaveMs > 0
        && (QDateTime::currentMSecsSinceEpoch() - m_lastGamesSaveMs) >= 50) {
        const auto meta = fileMetaTuple(path);
        const DiskFileStat curStat{meta.first, meta.second.first, meta.second.second};
        const DiskFileStat cachedStat = m_lastValidatedStat.value(path);
        if (curStat.exists && curStat.size == cachedStat.size && curStat.mtimeMs == cachedStat.mtimeMs)
            return true;
    }
    QJsonObject root;
    QString err;
    if (readJsonObjectChecked(path, root, err)) {
        m_games = root.value("games").toObject();
        if (m_corruptPaths.remove(path))
            emit storesChanged();
        return true;
    }
    if (!m_corruptPaths.contains(path)) {
        m_corruptPaths.insert(path);
        emit storesChanged();
    }
    showStoreError(tr("%1 — restore the backup first.").arg(err));
    return false;
}

bool Backend::refetchUpscaleFromDisk() {
    if (m_demoMode)
        return true;
    QJsonObject root;
    QString err;
    if (readJsonObjectChecked(upscaleJsonPath(), root, err)) {
        m_upscale = root.value("games").toObject();
        if (m_corruptPaths.remove(upscaleJsonPath()))
            emit storesChanged();
        return true;
    }
    if (!m_corruptPaths.contains(upscaleJsonPath())) {
        m_corruptPaths.insert(upscaleJsonPath());
        emit storesChanged();
    }
    showStoreError(tr("%1 — restore the backup first.").arg(err));
    return false;
}

bool Backend::saveJsonAtomic(const QString &path, const QJsonObject &obj, bool backup) {
    if (m_demoMode)
        return true;
    StateFileLock lock;
    QString lockErr;
    if (!lock.acquire(path, 1500, lockErr)) {
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(path).fileName(), lockErr));
    }
    return saveJsonAtomicLocked(path, obj, backup);
}

bool Backend::saveJsonAtomicLocked(const QString &path, const QJsonObject &obj, bool backup) {
    if (m_demoMode)
        return true;
    const QString fileName = QFileInfo(path).fileName();
    if (m_corruptPaths.contains(path)) {
        return showStoreError(tr("Refusing to overwrite corrupt %1 — restore the backup first.")
                                  .arg(fileName));
    }
    const QByteArray payload = QJsonDocument(obj).toJson(QJsonDocument::Indented);
    QByteArray existingRaw;
    bool hadExisting = false;
    QFile existing(path);
    if (existing.exists()) {
        hadExisting = true;
        const auto curMeta = fileMetaTuple(path);
        const DiskFileStat curStat{curMeta.first, curMeta.second.first, curMeta.second.second};
        const DiskFileStat cachedStat = m_lastValidatedStat.value(path);
        if (curStat.exists && curStat.size == cachedStat.size && curStat.mtimeMs == cachedStat.mtimeMs
            && m_lastValidatedRaw.contains(path)) {
            existingRaw = m_lastValidatedRaw.value(path);
        } else {
            if (!existing.open(QIODevice::ReadOnly)) {
                if (!m_corruptPaths.contains(path)) {
                    m_corruptPaths.insert(path);
                    emit storesChanged();
                }
                return showStoreError(tr("Refusing to overwrite corrupt %1 — restore the backup first.")
                                          .arg(fileName));
            }
            existingRaw = existing.readAll();
            existing.close();
            QJsonParseError perr{};
            const auto doc = QJsonDocument::fromJson(existingRaw, &perr);
            if (perr.error != QJsonParseError::NoError || !doc.isObject()) {
                if (!m_corruptPaths.contains(path)) {
                    m_corruptPaths.insert(path);
                    emit storesChanged();
                }
                return showStoreError(tr("Refusing to overwrite corrupt %1 — restore the backup first.")
                                          .arg(fileName));
            }
            m_lastValidatedRaw.insert(path, existingRaw);
            m_lastValidatedStat.insert(path, curStat);
        }
        // Identical saves must not rewrite the file or rotate backup history.
        if (existingRaw == payload)
            return true;
    }
    if (!QDir().mkpath(QFileInfo(path).absolutePath())) {
        return showStoreError(tr("Could not save %1: %2")
                                  .arg(fileName, QStringLiteral("cannot create directory")));
    }
    if (hadExisting) {
        const qint64 nowMs = QDateTime::currentMSecsSinceEpoch();
        const bool bakExists = QFileInfo::exists(path + ".bak");
        const qint64 lastBakMs = m_lastBackupMs.value(path, 0);
        if (backup || !bakExists || (nowMs - lastBakMs) >= 30000) {
            rotateJsonBackupBytes(path, existingRaw);
            m_lastBackupMs.insert(path, nowMs);
        }
    }
    QSaveFile out(path);
    out.setDirectWriteFallback(false);
    if (!out.open(QIODevice::WriteOnly))
        return showStoreError(tr("Could not save %1: %2").arg(fileName, out.errorString()));
    if (out.write(payload) != payload.size()) {
        const QString why = out.errorString();
        out.cancelWriting();
        return showStoreError(tr("Could not save %1: %2").arg(fileName, why));
    }
    if (!out.commit())
        return showStoreError(tr("Could not save %1: %2").arg(fileName, out.errorString()));
    m_saveGuardUntil = QDateTime::currentMSecsSinceEpoch() + 900;
    if (path == gamesJsonPath())
        m_lastGamesSaveMs = QDateTime::currentMSecsSinceEpoch();
    m_diskHashes.insert(path, QCryptographicHash::hash(payload, QCryptographicHash::Sha256));
    {
        const auto meta = fileMetaTuple(path);
        const DiskFileStat st{meta.first, meta.second.first, meta.second.second};
        m_diskStats.insert(path, st);
        m_lastValidatedRaw.insert(path, payload);
        m_lastValidatedStat.insert(path, st);
    }
    ensureWatcherPaths();
    return true;
}

bool Backend::saveGamesStore(bool forceBackup) {
    QJsonObject root;
    root.insert("games", m_games);
    return saveJsonAtomic(gamesJsonPath(), root, forceBackup);
}

bool Backend::saveGamesStoreLocked(bool forceBackup) {
    QJsonObject root;
    root.insert("games", m_games);
    return saveJsonAtomicLocked(gamesJsonPath(), root, forceBackup);
}

bool Backend::saveConfigStore() {
    return saveJsonAtomic(configJsonPath(), QJsonObject::fromVariantMap(m_settings), true);
}

bool Backend::saveUpscaleStore() {
    QJsonObject root;
    root.insert("games", m_upscale);
    return saveJsonAtomic(upscaleJsonPath(), root, true);
}

bool Backend::saveUpscaleStoreLocked() {
    QJsonObject root;
    root.insert("games", m_upscale);
    return saveJsonAtomicLocked(upscaleJsonPath(), root, true);
}

bool Backend::writeConfigValue(const QString &key, const QVariant &value, bool removeIfEmpty) {
    if (m_demoMode)
        return true;
    const QString path = configJsonPath();
    const QString fileName = QFileInfo(path).fileName();
    StateFileLock lock;
    QString lockErr;
    if (!lock.acquire(path, 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2").arg(fileName, lockErr));
    if (m_corruptPaths.contains(path))
        return showStoreError(tr("Refusing to overwrite corrupt %1 — restore the backup first.")
                                  .arg(fileName));
    QJsonObject root;
    QString err;
    if (!readJsonObjectChecked(path, root, err)) {
        if (!m_corruptPaths.contains(path)) {
            m_corruptPaths.insert(path);
            emit storesChanged();
        }
        return showStoreError(tr("%1 — restore the backup first.").arg(err));
    }
    if (removeIfEmpty && value.toString().isEmpty())
        root.remove(key);
    else
        root.insert(key, QJsonValue::fromVariant(value));
    if (!saveJsonAtomicLocked(path, root, true))
        return false;
    m_settings = root.toVariantMap();
    return true;
}

void Backend::restoreBackup(const QString &name) {
    if (m_demoMode)
        return;
    QString path = configJsonPath();
    if (name == "games") path = gamesJsonPath();
    else if (name == "upscale") path = upscaleJsonPath();
    QString lockErr;
    StateFileLock lock;
    if (!lock.acquire(path, 1500, lockErr)) {
        showStoreError(tr("Could not lock %1: %2").arg(QFileInfo(path).fileName(), lockErr));
        return;
    }
    QFile bak(path + ".bak");
    if (!bak.exists() || !bak.open(QIODevice::ReadOnly)) {
        showToast(tr("No backup available."), true);
        return;
    }
    const QByteArray raw = bak.readAll();
    bak.close();
    QJsonParseError perr{};
    const auto doc = QJsonDocument::fromJson(raw, &perr);
    if (perr.error != QJsonParseError::NoError || !doc.isObject()) {
        showToast(tr("Backup is invalid."), true);
        return;
    }
    QDir().mkpath(QFileInfo(path).absolutePath());
    QSaveFile out(path);
    out.setDirectWriteFallback(false);
    if (!out.open(QIODevice::WriteOnly) || out.write(raw) != raw.size() || !out.commit()) {
        showToast(tr("Could not restore backup."), true);
        return;
    }
    m_corruptPaths.remove(path);
    m_saveGuardUntil = QDateTime::currentMSecsSinceEpoch() + 900;
    m_diskHashes.insert(path, QCryptographicHash::hash(raw, QCryptographicHash::Sha256));
    {
        const auto meta = fileMetaTuple(path);
        m_diskStats.insert(path, {meta.first, meta.second.first, meta.second.second});
    }
    ensureWatcherPaths();
    reloadFromDisk();
    emit storesChanged();
    if (m_corruptPaths.isEmpty())
        showToast(tr("Backup restored."));
}

QString Backend::uniqueId(const QString &base) const {
    const QString root = base.isEmpty() ? QString("game") : base;
    QString gid = root;
    int n = 2;
    while (m_games.contains(gid)) {
        gid = QString("%1-%2").arg(root).arg(n++);
    }
    return gid;
}

void Backend::rebuildIconCache() {
    m_iconUrlCache.clear();
    QDir dir(m_iconCacheDir);
    if (!dir.exists())
        return;
    const QStringList entries = dir.entryList({"*.png", "*.ico", "*.jpg", "*.jpeg", "*.webp"}, QDir::Files);
    for (const QString &fn : entries) {
        const QFileInfo fi(dir.filePath(fn));
        const QString gid = fi.completeBaseName();
        // Prefer .png over .ico/.jpg if multiple exist.
        if (!m_iconUrlCache.contains(gid) || fn.endsWith(".png", Qt::CaseInsensitive))
            m_iconUrlCache.insert(gid, QUrl::fromLocalFile(fi.absoluteFilePath()).toString());
    }
}

QString Backend::cachedIconFor(const QString &gid) const {
    return m_iconUrlCache.value(gid);
}

QAbstractListModel *Backend::gamesModel() const {
    return m_gamesModel;
}

QVariantList Backend::games() const {
    return m_gamesModel->toVariantList();
}

void Backend::syncGamesModel() {
    QList<GameRow> rows;
    rows.reserve(m_games.size());
    const QString needle = m_searchQuery.trimmed().toLower();
    int installedCount = 0;
    int archivedCount = 0;
    int updatesCount = 0;
    QHash<QString, int> tagCounts;
    QHash<QString, QString> tagDisplay;
    QSet<QString> visibleGids;

    auto upscaleTag = [this](const QString &flt) -> QString {
        return m_upscaleTagByFilter.value(flt, flt.toUpper());
    };

    for (auto it = m_games.begin(); it != m_games.end(); ++it) {
        const QString gid = it.key();
        const QJsonObject g = it.value().toObject();
        const QString name = g.value("name").toString(gid);
        const QString runner = g.value("runner").toString("proton");
        const QString path = g.value("path").toString();
        const QString nameLow = name.toLower();
        const QJsonObject cat = g.value("catalog").toObject();
        const bool archived = cat.value("archived").toString("0") == "1";
        const QString userStatus = cat.value("user_status").toString("none");
        const QString devStatus = cat.value("dev_status").toString("unknown");
        const bool favorite = cat.value("favorite").toString("0") == "1";
        const int rating = std::clamp(cat.value("rating").toInt(0), 0, 5);
        const QString instVer = cat.value("installed_version").toString();
        const QString latVer = cat.value("latest_version").toString();
        const bool updateAvail = catalogHasUpdate(cat);
        const QString developer = cat.value("developer").toString();
        const QString notes = cat.value("notes").toString();
        const QString cover = cat.value("cover").toString();
        const QString addedAt = cat.value("added_at").toString();
        QStringList gameTags;
        for (const QJsonValue &tv : cat.value("tags").toArray()) {
            const QString t = tv.toString().trimmed();
            if (!t.isEmpty()) {
                gameTags.append(t);
                const QString low = t.toLower();
                tagCounts[low] += 1;
                if (!tagDisplay.contains(low))
                    tagDisplay.insert(low, t);
            }
        }

        if (archived)
            ++archivedCount;
        else
            ++installedCount;
        if (updateAvail)
            ++updatesCount;

        if (m_availabilityFilter == "installed" && archived)
            continue;
        if (m_availabilityFilter == "archived" && !archived)
            continue;
        if (m_userStatusFilter != "all" && userStatus != m_userStatusFilter)
            continue;
        if (m_devStatusFilter != "all" && devStatus != m_devStatusFilter)
            continue;
        if (m_runnerFilter != "all" && runner != m_runnerFilter)
            continue;
        if (!m_tagFilter.isEmpty()) {
            const QString wantTag = m_tagFilter.toLower();
            bool hasTag = false;
            for (const QString &t : gameTags) {
                if (t.toLower() == wantTag) {
                    hasTag = true;
                    break;
                }
            }
            if (!hasTag)
                continue;
        }
        if (m_favoriteOnly && !favorite)
            continue;
        if (m_updatesOnly && !updateAvail)
            continue;

        if (!needle.isEmpty()) {
            bool hit = nameLow.contains(needle)
                       || runner.toLower().contains(needle)
                       || path.toLower().contains(needle)
                       || developer.toLower().contains(needle)
                       || notes.toLower().contains(needle);
            if (!hit) {
                for (const QJsonValue &tv : cat.value("tags").toArray()) {
                    if (tv.toString().toLower().contains(needle)) {
                        hit = true;
                        break;
                    }
                }
            }
            if (!hit) {
                for (const QJsonValue &sv : cat.value("sources").toArray()) {
                    const QJsonObject so = sv.toObject();
                    if (so.value("id").toString().toLower().contains(needle)
                        || so.value("url").toString().toLower().contains(needle)
                        || so.value("title").toString().toLower().contains(needle)
                        || so.value("provider").toString().toLower().contains(needle)) {
                        hit = true;
                        break;
                    }
                }
            }
            if (!hit)
                continue;
        }
        const bool upscaleOn = g.value("upscale").toString("0") == "1";
        const bool shadersOn = g.value("shaders").toString("1") != "0";
        const QString variant = g.value("variant").toString("L");

        QString modeTag;
        if (archived) {
            modeTag = tr("Archived");
        } else if (upscaleOn && shadersOn) {
            const QString flt = m_upscale.value(gid).toObject().value("filter").toString("cunny");
            modeTag = variant + " + " + upscaleTag(flt);
        } else if (upscaleOn) {
            const QString flt = m_upscale.value(gid).toObject().value("filter").toString("cunny");
            modeTag = upscaleTag(flt);
        } else if (!shadersOn) {
            modeTag = tr("Off");
        } else {
            modeTag = variant;
        }

        GameRow row;
        row.gid = gid;
        row.name = name;
        row.nameLower = nameLow;
        row.runner = runner;
        row.runnerLabel = runnerBadge(runner);
        row.variant = variant;
        row.modeTag = modeTag;
        row.path = path;
        row.icon = cachedIconFor(gid);
        row.shadersOn = shadersOn;
        row.upscaleOn = upscaleOn;
        row.running = (m_gameProc != nullptr && m_runningGid == gid);
        bool missing = false;
        if (!archived && !m_demoMode && !path.isEmpty()) {
            auto cit = m_missingCache.constFind(gid);
            if (cit != m_missingCache.constEnd() && cit.value().first == path) {
                missing = cit.value().second;
            } else {
                missing = !QFileInfo::exists(path);
                m_missingCache.insert(gid, {path, missing});
            }
        } else if (!archived && !m_demoMode && path.isEmpty()) {
            missing = true;
        }
        row.missing = missing;
        row.archived = archived;
        row.userStatus = userStatus;
        row.devStatus = devStatus;
        row.favorite = favorite;
        row.rating = rating;
        row.updateAvailable = updateAvail;
        row.installedVersion = instVer;
        row.latestVersion = latVer;
        row.cover = cover;
        row.developer = developer;
        row.addedAt = addedAt;
        row.tags = gameTags;
        row.batchSelected = m_batchSelectedGids.contains(gid);
        visibleGids.insert(gid);
        rows.append(std::move(row));
    }

    // Build frequency-sorted available tags list for sidebar filter combo.
    QList<QPair<int, QString>> sortedTags;
    sortedTags.reserve(tagCounts.size());
    for (auto tit = tagCounts.constBegin(); tit != tagCounts.constEnd(); ++tit)
        sortedTags.append({tit.value(), tit.key()});
    std::sort(sortedTags.begin(), sortedTags.end(), [](const auto &a, const auto &b) {
        if (a.first != b.first) return a.first > b.first;
        return a.second < b.second;
    });
    QVariantList nextAvailTags;
    nextAvailTags.reserve(sortedTags.size());
    for (const auto &p : sortedTags) {
        nextAvailTags.append(QVariantMap{
            {"tag", tagDisplay.value(p.second, p.second)},
            {"count", p.first},
        });
    }
    m_availableTags = nextAvailTags;

    // Prune batch selections hidden by the current filter.
    int beforeBatch = m_batchSelectedGids.size();
    for (auto bit = m_batchSelectedGids.begin(); bit != m_batchSelectedGids.end();) {
        if (!visibleGids.contains(*bit))
            bit = m_batchSelectedGids.erase(bit);
        else
            ++bit;
    }
    if (m_batchSelectedGids.size() != beforeBatch)
        emit batchChanged();

    std::sort(rows.begin(), rows.end(), [this](const GameRow &a, const GameRow &b) {
        if (m_sortBy == "user_status") {
            const int ra = userStatusSortRank(a.userStatus);
            const int rb = userStatusSortRank(b.userStatus);
            if (ra != rb) return ra < rb;
        } else if (m_sortBy == "rating") {
            if (a.rating != b.rating) return a.rating > b.rating;
        } else if (m_sortBy == "updates") {
            if (a.updateAvailable != b.updateAvailable) return a.updateAvailable && !b.updateAvailable;
        } else if (m_sortBy == "recent") {
            if (a.addedAt != b.addedAt) return a.addedAt > b.addedAt;
        }
        return a.nameLower < b.nameLower;
    });

    const bool countsChanged = (installedCount != m_installedCount
                                || archivedCount != m_archivedCount
                                || updatesCount != m_updatesAvailableCount);
    m_installedCount = installedCount;
    m_archivedCount = archivedCount;
    m_updatesAvailableCount = updatesCount;

    if (m_gamesModel->sync(std::move(rows)) || countsChanged)
        emit gamesChanged();
}

QVariantMap Backend::buildSelectedGameMap() const {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return {};
    const QJsonObject g = m_games.value(m_selectedGid).toObject();
    QVariantMap m = g.toVariantMap();
    m.insert("gid", m_selectedGid);
    if (!m.contains("name")) m.insert("name", m_selectedGid);
    if (!m.contains("runner")) m.insert("runner", "proton");
    if (!m.contains("variant")) {
        m.insert("variant", "L");
    } else {
        const QString v = m.value("variant").toString();
        if (v == "Clear") m.insert("variant", "Clear_Restore");
        else if (v == "Clear_Vivid") m.insert("variant", "Clear_Restore_Vivid");
        else if (v == "Clear_AA") m.insert("variant", "Clear_Restore_AA");
    }
    if (!m.contains("fps")) m.insert("fps", "off");
    if (!m.contains("fps_method")) m.insert("fps_method", "auto");
    if (!m.contains("present_mode")) m.insert("present_mode", "auto");
    if (!m.contains("hud")) m.insert("hud", "0");
    if (!m.contains("gpu")) m.insert("gpu", "auto (discrete GPU preferred)");
    if (!m.contains("prefix_mode")) m.insert("prefix_mode", "shared");
    if (!m.contains("lang")) m.insert("lang", "");
    if (!m.contains("wow64")) m.insert("wow64", "1");
    if (!m.contains("wayland")) m.insert("wayland", "0");
    if (!m.contains("shaders")) m.insert("shaders", "1");
    if (!m.contains("upscale")) m.insert("upscale", "0");
    if (!m.contains("renpy_renderer")) m.insert("renpy_renderer", "auto");
    if (!m.contains("dxvk_af")) m.insert("dxvk_af", "off");
    if (!m.contains("gl_mode")) m.insert("gl_mode", "zink");
    m.insert("icon", cachedIconFor(m_selectedGid));
    const QString currentPath = g.value("path").toString();
    const QString runnerStr = g.value("runner").toString("proton");
    const QString gameFolder = currentPath.isEmpty() ? QString() : gameFolderFor(runnerStr, currentPath);
    const bool hasLocalFolder = !m_demoMode && !gameFolder.isEmpty() && QDir(gameFolder).exists();
    m.insert("gameFolder", gameFolder);
    m.insert("hasLocalFolder", hasLocalFolder);
    const bool archived = isArchivedGame(g);
    bool pathMissing = false;
    if (!archived && !m_demoMode) {
        if (currentPath.isEmpty()) {
            pathMissing = true;
        } else {
            auto cit = m_missingCache.constFind(m_selectedGid);
            if (cit != m_missingCache.constEnd() && cit.value().first == currentPath) {
                pathMissing = cit.value().second;
            } else {
                pathMissing = !QFileInfo::exists(currentPath);
                m_missingCache.insert(m_selectedGid, {currentPath, pathMissing});
            }
        }
    }
    m.insert("pathMissing", pathMissing);

    QVariantMap catMap = defaultCatalogObj().toVariantMap();
    const QVariantMap savedCat = g.value("catalog").toObject().toVariantMap();
    for (auto it = savedCat.constBegin(); it != savedCat.constEnd(); ++it)
        catMap.insert(it.key(), it.value());
    catMap.insert("update_available", catalogHasUpdate(QJsonObject::fromVariantMap(catMap)));
    const QString dlPendingDate = dlsitePendingUpdateDate(QJsonObject::fromVariantMap(catMap));
    if (!dlPendingDate.isEmpty())
        catMap.insert("dlsite_pending_date", dlPendingDate);
    const QString coverPath = catMap.value("cover").toString();
    QString coverUrl;
    if (!coverPath.isEmpty()) {
        const QFileInfo cfi(coverPath);
        if (cfi.exists()) {
            coverUrl = QUrl::fromLocalFile(coverPath).toString()
                       + QStringLiteral("?t=")
                       + QString::number(cfi.lastModified().toMSecsSinceEpoch());
        }
    }
    catMap.insert("coverUrl", coverUrl);
    m.insert("catalog", catMap);

    // Upscale profile (cached from core or local upscale.json)
    QVariantMap up = m_upscaleProfiles.value(m_selectedGid).toMap();
    if (up.isEmpty()) {
        const QJsonObject saved = m_upscale.value(m_selectedGid).toObject();
        up.insert("filter", saved.value("filter").toString("cunny"));
        up.insert("render", saved.value("render").toString("1280x720"));
        up.insert("render_set", saved.value("render_set").toBool(false));
        up.insert("render_source", saved.value("render_set").toBool(false) ? "manual" : "auto");
        up.insert("engine_base", QString());
        up.insert("output", saved.value("output").toString("1920x1080"));
        up.insert("verdict", saved.value("verdict").toString("disabled"));
        up.insert("observed_input", saved.value("observed_input").toString());
        up.insert("observed_cnn", saved.value("observed_cnn").toString());
        up.insert("note", saved.value("updated").toString().isEmpty()
                              ? tr("Launch once with upscale enabled to measure.")
                              : QString());
    }
    m.insert("upscale_profile", up);
    return m;
}

void Backend::rebuildSelectedGameCache(bool emitSignal) {
    QVariantMap next = buildSelectedGameMap();
    const bool changed = (next != m_selectedGameCache);
    m_selectedGameCache = std::move(next);
    if (emitSignal && changed)
        emit selectionChanged();
}

void Backend::setSearchQuery(const QString &query) {
    if (m_searchQuery == query)
        return;
    m_searchQuery = query;
    emit searchChanged();
    syncGamesModel();
}

QString Backend::logText() const {
    if (m_logDirty && !m_demoMode) {
        m_logText = readLogFor(m_selectedGid);
        m_logDirty = false;
    }
    return m_logText;
}

void Backend::setActiveTab(int tab) {
    if (m_activeTab == tab)
        return;
    m_activeTab = tab;
    emit activeTabChanged();
    if (m_demoMode || m_selectedGid.isEmpty())
        return;
    if (m_activeTab == 4 && m_memoryContextDirty && m_memoryScanner) {
        m_memoryContextDirty = false;
        const qint64 rootPid = (m_gameProc && m_runningGid == m_selectedGid) ? m_gameProc->processId() : 0;
        m_memoryScanner->setGameContext(m_selectedGid, m_configDir,
                                        m_selectedGameCache.value("path").toString(),
                                        m_selectedGameCache.value("runner").toString(),
                                        rootPid);
    } else if (m_activeTab == 1) {
        refreshSaves();
        if (m_selectedGameCache.value("runner").toString() == "proton")
            refreshPrefixInfo();
    } else if (m_activeTab == 2) {
        refreshDesktopShortcutStatus();
    }
}

void Backend::setPreviewActive(bool active) {
    if (m_previewActive == active)
        return;
    m_previewActive = active;
    emit previewActiveChanged();
    if (m_previewActive && m_logDirty && !m_demoMode) {
        m_logText = readLogFor(m_selectedGid);
        m_logDirty = false;
        emit logChanged();
    }
    if (m_previewActive && m_previewDirty)
        refreshPreview();
}

void Backend::applySelection(const QString &gid, bool forceLogSignal) {
    const QString prevGid = m_selectedGid;
    const QVariantMap prevTools = m_selectedTools;
    m_selectedGid = gid;
    if (prevGid != gid) {
        const bool hadSaves = !m_savesState.isEmpty();
        const bool hadPrefix = !m_prefixInfo.isEmpty();
        const bool hadShortcut = m_desktopShortcutExists;
        m_savesState.clear();
        m_prefixInfo.clear();
        m_desktopShortcutExists = false;
        if (hadSaves || !m_savesBusyGids.isEmpty())
            emit savesChanged();
        if (hadPrefix || !m_prefixBusyGids.isEmpty())
            emit prefixChanged();
        if (hadShortcut)
            emit desktopShortcutChanged();
    }
    if (!m_demoMode)
        m_selectedTools = m_toolsCache.value(gid);
    m_logFlushTimer.stop();
    bool logChangedNow = false;
    if (m_demoMode) {
        logChangedNow = !m_logText.isEmpty();
        m_logText.clear();
        m_logDirty = false;
    } else if (m_previewActive) {
        const QString nextLog = readLogFor(gid);
        logChangedNow = (nextLog != m_logText);
        m_logText = nextLog;
        m_logDirty = false;
    } else {
        logChangedNow = (prevGid != gid) || !m_logText.isEmpty();
        m_logText.clear();
        m_logDirty = !gid.isEmpty();
    }
    m_previewDirty = true;
    m_selectedGameCache = buildSelectedGameMap();
    if (m_memoryScanner && !m_demoMode) {
        if (m_activeTab == 4 || m_memoryScanner->refreshActive()) {
            m_memoryContextDirty = false;
            const qint64 rootPid = (m_gameProc && m_runningGid == gid) ? m_gameProc->processId() : 0;
            m_memoryScanner->setGameContext(gid, m_configDir,
                                            m_selectedGameCache.value("path").toString(),
                                            m_selectedGameCache.value("runner").toString(),
                                            rootPid);
        } else {
            m_memoryContextDirty = true;
        }
    }
    emit selectionChanged();
    if (m_selectedTools != prevTools)
        emit toolsChanged();
    if (logChangedNow || forceLogSignal)
        emit logChanged();
    if (!m_demoMode && !gid.isEmpty())
        scheduleSelectionRefresh();
}

void Backend::refreshSelectionUiAfterFailure() {
    rebuildSelectedGameCache(false);
    emit selectionChanged();
    emit settingsChanged();
}

void Backend::selectGame(const QString &gid) {
    if (m_selectedGid == gid)
        return;
    if (m_demoMode) {
        if (gid == "sakura-sky") {
            m_selectedTools = QVariantMap{
                {"gid", gid},
                {"detect", QVariantMap{
                    {"engine", "renpy-native"}, {"runner", "native"}, {"confidence", "high"},
                    {"detail", "Ren'Py (Linux)"}, {"supports_rpgmaker_tools", false}, {"supports_renpy_tools", true},
                }},
                {"rpgmaker", QVariantMap{{"supported", false}}},
                {"renpy", QVariantMap{
                    {"supported", true},
                    {"game_dir", "/home/demo/Games/SakuraSky/game"},
                    {"urm", QVariantMap{{"active", true}, {"cached_version", "2.1.4"}}},
                    {"textbox", QVariantMap{
                        {"active", true},
                        {"existing_settings", QVariantMap{
                            {"detected", true},
                            {"categories", QStringList{"box_opacity", "font_size"}},
                        }},
                    }},
                    {"unren", QVariantMap{
                        {"supported", true},
                        {"game_dir", "/home/demo/Games/SakuraSky/game"},
                        {"rpa_count", 2},
                        {"rpyc_count", 18},
                        {"rpy_count", 4},
                        {"active_tweak_count", 1},
                        {"tweaks", QVariantMap{
                            {"unren_dev", QVariantMap{{"active", true}, {"filename", "unren-dev.rpy"}}},
                            {"unren_quick", QVariantMap{{"active", false}, {"filename", "unren-quick.rpy"}}},
                            {"unren_skip", QVariantMap{{"active", false}, {"filename", "unren-skip.rpy"}}},
                            {"unren_rollback", QVariantMap{{"active", false}, {"filename", "unren-rollback.rpy"}}},
                        }},
                    }},
                }},
            };
        } else if (gid == "village-chronicle-mv") {
            m_selectedTools = QVariantMap{
                {"gid", gid},
                {"detect", QVariantMap{
                    {"engine", "rpgmaker-mv"}, {"runner", "rpgmaker"}, {"confidence", "high"},
                    {"detail", "RPG Maker MV"}, {"supports_rpgmaker_tools", true}, {"supports_renpy_tools", false},
                }},
                {"rpgmaker", QVariantMap{
                    {"supported", true},
                    {"engine_variant", "MV"},
                    {"js_dir", "/home/demo/Games/VillageChronicle/www/js"},
                    {"package_issues", QStringList{"Missing 'name' field in package.json"}},
                    {"package_fixed", false},
                    {"plugins", QVariantMap{
                        {"hide_textbox", QVariantMap{{"active", true}, {"name", "Migaki_HideTextbox"}}},
                        {"no_alt_skip", QVariantMap{{"active", true}, {"name", "Migaki_NoAltSkip"}}},
                        {"save_slots_100", QVariantMap{{"active", false}, {"name", "Migaki_SaveSlots100"}}},
                        {"live_editor", QVariantMap{{"active", true}, {"name", "Migaki_LiveEditor"}}},
                    }},
                    {"decrypter", QVariantMap{
                        {"supported", true},
                        {"engine_variant", "MV"},
                        {"game_root", "/home/demo/Games/VillageChronicle"},
                        {"output_subdir", "migaki_decrypted"},
                        {"output_dir", "/home/demo/Games/VillageChronicle/migaki_decrypted"},
                        {"output_exists", false},
                        {"encryption_key", "d41d8cd98f00b204e9800998ecf8427e"},
                        {"key_source", "system_json"},
                        {"image_count", 84},
                        {"audio_count", 16},
                        {"total_count", 100},
                        {"folders", QVariantList{
                            QVariantMap{{"path", "img/pictures"}, {"category", "img"}, {"image_count", 42}, {"audio_count", 0}, {"total_count", 42}},
                            QVariantMap{{"path", "img/faces"}, {"category", "img"}, {"image_count", 18}, {"audio_count", 0}, {"total_count", 18}},
                            QVariantMap{{"path", "img/characters"}, {"category", "img"}, {"image_count", 14}, {"audio_count", 0}, {"total_count", 14}},
                            QVariantMap{{"path", "img/enemies"}, {"category", "img"}, {"image_count", 10}, {"audio_count", 0}, {"total_count", 10}},
                            QVariantMap{{"path", "audio/bgm"}, {"category", "audio"}, {"image_count", 0}, {"audio_count", 16}, {"total_count", 16}},
                        }},
                    }},
                }},
                {"renpy", QVariantMap{{"supported", false}}},
            };
        } else {
            m_selectedTools = QVariantMap{
                {"gid", gid},
                {"detect", QVariantMap{
                    {"engine", "kirikiri"}, {"runner", "proton"}, {"confidence", "high"},
                    {"detail", "KiriKiri (DirectX)"}, {"supports_rpgmaker_tools", false}, {"supports_renpy_tools", false},
                }},
                {"rpgmaker", QVariantMap{{"supported", false}}},
                {"renpy", QVariantMap{{"supported", false}}},
            };
        }
    }
    applySelection(gid);
    if (m_demoMode) {
        emit toolsChanged();
        refreshPreview();
    } else if (!m_toolsCache.contains(gid) || !m_upscaleProfiles.contains(gid) || m_previewActive) {
        scheduleSelectionRefresh();
    } else {
        m_selectRefreshTimer.stop();
        if (m_activeTab == 1) {
            refreshSaves();
            if (m_games.value(gid).toObject().value("runner").toString("proton") == "proton")
                refreshPrefixInfo();
        } else if (m_activeTab == 2) {
            refreshDesktopShortcutStatus();
        }
    }
}

void Backend::scheduleSelectionRefresh() {
    m_selectRefreshTimer.start();
}

void Backend::schedulePreviewRefresh() {
    m_previewDirty = true;
    if (m_demoMode)
        refreshPreview();
    else if (m_previewActive)
        m_previewTimer.start();
}

void Backend::selectIndex(int row) {
    const QString gid = m_gamesModel->gidAt(row);
    if (!gid.isEmpty())
        selectGame(gid);
}

void Backend::selectRelative(int delta) {
    const int n = m_gamesModel->count();
    if (n <= 0)
        return;
    const int cur = m_gamesModel->indexOfGid(m_selectedGid);
    const int next = std::clamp(cur + delta, 0, n - 1);
    selectIndex(next);
}

bool Backend::updateField(const QString &field, const QVariant &value) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    if (field == "name" && value.toString().trimmed().isEmpty()) {
        showToast(tr("Give the game a name."), true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (field == "launch_env") {
        const QString envErr = validateLaunchEnvText(value.toString());
        if (!envErr.isEmpty()) {
            showToast(envErr, true);
            refreshSelectionUiAfterFailure();
            return false;
        }
    } else if (field == "launch_args") {
        const QString argErr = validateLaunchArgsText(value.toString());
        if (!argErr.isEmpty()) {
            showToast(argErr, true);
            refreshSelectionUiAfterFailure();
            return false;
        }
    } else if (field == "proton" || field == "save_path") {
        const QString s = value.toString();
        for (const QChar &ch : s) {
            if (ch.unicode() < 32 || ch.unicode() == 127) {
                showToast(tr("Value must be a single-line string."), true);
                refreshSelectionUiAfterFailure();
                return false;
            }
        }
    }
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (!m_games.contains(m_selectedGid)) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject g = oldEntry;
    g.insert(field, QJsonValue::fromVariant(value));

    if (field == "runner") {
        const QString newRunner = value.toString();
        const QString curPath = g.value("path").toString();
        const QFileInfo fi(curPath);
        if (newRunner == "rpgmaker" && fi.isFile()) {
            const QString detRoot = m_selectedTools.value("detect").toMap().value("root").toString();
            g.insert("path", (!detRoot.isEmpty() && QFileInfo(detRoot).isDir()) ? detRoot : fi.absolutePath());
        } else if (newRunner == "proton" && fi.isDir()) {
            QString pickedExe;
            const QVariantList cands = m_selectedTools.value("detect").toMap().value("candidates").toList();
            for (const QVariant &cv : cands) {
                const QVariantMap cm = cv.toMap();
                if (cm.value("runner").toString() == "proton" && QFileInfo(cm.value("path").toString()).isFile()) {
                    pickedExe = cm.value("path").toString();
                    break;
                }
            }
            if (pickedExe.isEmpty()) {
                QDir dir(curPath);
                const QStringList exes = dir.entryList({"*.exe", "*.EXE"}, QDir::Files, QDir::Name);
                for (const QString &fn : exes) {
                    const QString low = fn.toLower();
                    if (low.contains("uninstall") || low.contains("setup") || low.startsWith("notification_helper"))
                        continue;
                    if (low != "game.exe") {
                        pickedExe = dir.filePath(fn);
                        break;
                    }
                    if (pickedExe.isEmpty())
                        pickedExe = dir.filePath(fn);
                }
            }
            if (!pickedExe.isEmpty())
                g.insert("path", pickedExe);
        }
    }

    QString verr;
    const bool requirePath = (field == "path" || field == "runner");
    const bool pathChanged = normalizedFilePath(g.value("path").toString())
                             != normalizedFilePath(oldEntry.value("path").toString());
    validateGameEntryStructure(g, verr, gid, requirePath, pathChanged);
    if (!verr.isEmpty()) {
        showToast(verr, true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    m_games.insert(gid, g);
    if (!saveGamesStoreLocked()) {
        m_games.insert(gid, oldEntry);
        refreshSelectionUiAfterFailure();
        return false;
    }
    const bool sidebarChanged = (field == "name" || field == "runner" || field == "path"
                                 || field == "variant" || field == "shaders" || field == "upscale"
                                 || field == "catalog");
    if (field == "path" || field == "runner") {
        m_missingCache.remove(gid);
        ensureGameDirWatcherPaths();
    }
    if (sidebarChanged)
        syncGamesModel();
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    if (field == "path" || field == "runner")
        refreshSelectedToolsInternal(true);
    if (field == "upscale" || field == "path" || field == "runner")
        refreshUpscaleProfile(gid, true);
    if (m_activeTab == 1 && !m_demoMode) {
        if (field == "prefix_mode" || field == "proton") {
            if (g.value("runner").toString("proton") == "proton")
                refreshPrefixInfo();
        }
        if (field == "prefix_mode" || field == "path" || field == "runner")
            refreshSaves();
    }
    return true;
}

bool Backend::updateFields(const QVariantMap &fields) {
    if (fields.isEmpty())
        return true;
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    if (fields.contains("name") && fields.value("name").toString().trimmed().isEmpty()) {
        showToast(tr("Give the game a name."), true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (!m_games.contains(m_selectedGid)) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject g = oldEntry;
    bool sidebarChanged = false;
    bool toolsChangedFlag = false;
    bool upscaleChanged = false;
    for (auto it = fields.constBegin(); it != fields.constEnd(); ++it) {
        const QString &field = it.key();
        g.insert(field, QJsonValue::fromVariant(it.value()));
        if (field == "name" || field == "runner" || field == "path"
            || field == "variant" || field == "shaders" || field == "upscale"
            || field == "catalog") {
            sidebarChanged = true;
        }
        if (field == "path" || field == "runner")
            toolsChangedFlag = true;
        if (field == "upscale" || field == "path" || field == "runner")
            upscaleChanged = true;
    }
    QString verr;
    const bool pathChanged = normalizedFilePath(g.value("path").toString())
                             != normalizedFilePath(oldEntry.value("path").toString());
    validateGameEntryStructure(g, verr, gid, toolsChangedFlag, pathChanged);
    if (!verr.isEmpty()) {
        showToast(verr, true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    m_games.insert(gid, g);
    if (!saveGamesStoreLocked()) {
        m_games.insert(gid, oldEntry);
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (toolsChangedFlag) {
        m_missingCache.remove(gid);
        ensureGameDirWatcherPaths();
    }
    if (sidebarChanged)
        syncGamesModel();
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    if (toolsChangedFlag)
        refreshSelectedToolsInternal(true);
    if (upscaleChanged)
        refreshUpscaleProfile(gid, true);
    return true;
}

bool Backend::selectLaunchTarget(const QString &path, const QString &runner) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QString cleanPath = path.trimmed();
    if (cleanPath.isEmpty())
        return false;
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (!m_games.contains(m_selectedGid)) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject g = oldEntry;
    g.insert("path", cleanPath);
    if (runner == "proton" || runner == "rpgmaker" || runner == "native")
        g.insert("runner", runner);
    QString verr;
    validateGameEntryShot(g, verr, gid);
    if (!verr.isEmpty()) {
        showToast(verr, true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    m_games.insert(gid, g);
    if (!saveGamesStoreLocked()) {
        m_games.insert(gid, oldEntry);
        refreshSelectionUiAfterFailure();
        return false;
    }
    m_missingCache.remove(gid);
    syncGamesModel();
    ensureGameDirWatcherPaths();
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    refreshSelectedToolsInternal(true);
    refreshUpscaleProfile(gid, true);
    return true;
}

bool Backend::updateUpscaleFilter(const QString &filter) {
    if (m_selectedGid.isEmpty())
        return false;
    StateFileLock upscaleLock;
    QString lockErr;
    if (!upscaleLock.acquire(upscaleJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(upscaleJsonPath()).fileName(), lockErr));
    if (!refetchUpscaleFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const bool hadOld = m_upscale.contains(gid);
    const QJsonObject oldEntry = m_upscale.value(gid).toObject();
    QJsonObject entry = oldEntry;
    const QString norm = filter.trimmed().toLower();
    if (norm.isEmpty() || norm == "cunny")
        entry.remove("filter");
    else
        entry.insert("filter", norm);
    if (entry.isEmpty())
        m_upscale.remove(gid);
    else
        m_upscale.insert(gid, entry);
    if (!saveUpscaleStoreLocked()) {
        if (hadOld)
            m_upscale.insert(gid, oldEntry);
        else
            m_upscale.remove(gid);
        refreshSelectionUiAfterFailure();
        return false;
    }
    QVariantMap prof = m_upscaleProfiles.value(gid).toMap();
    prof.insert("filter", norm.isEmpty() ? "cunny" : norm);
    m_upscaleProfiles.insert(gid, prof);
    syncGamesModel();
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    return true;
}

bool Backend::updateUpscaleRender(const QString &render) {
    if (m_selectedGid.isEmpty())
        return false;
    const QString cleaned = render.trimmed().toLower();
    if (!cleaned.isEmpty() && !QRegularExpression("^[0-9]+x[0-9]+$").match(cleaned).hasMatch()) {
        showToast(tr("Render resolution must be WIDTHxHEIGHT (e.g. 1280x720)."), true);
        refreshSelectionUiAfterFailure();
        return false;
    }
    StateFileLock upscaleLock;
    QString lockErr;
    if (!upscaleLock.acquire(upscaleJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(upscaleJsonPath()).fileName(), lockErr));
    if (!refetchUpscaleFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const bool hadOld = m_upscale.contains(gid);
    const QJsonObject oldEntry = m_upscale.value(gid).toObject();
    QJsonObject entry = oldEntry;
    if (cleaned.isEmpty()) {
        entry.remove("render");
        entry.remove("render_set");
    } else {
        entry.insert("render", cleaned);
        entry.insert("render_set", true);
    }
    if (entry.isEmpty())
        m_upscale.remove(gid);
    else
        m_upscale.insert(gid, entry);
    if (!saveUpscaleStoreLocked()) {
        if (hadOld)
            m_upscale.insert(gid, oldEntry);
        else
            m_upscale.remove(gid);
        refreshSelectionUiAfterFailure();
        return false;
    }
    refreshUpscaleProfile(gid, true);
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    return true;
}

bool Backend::setForceGrabCursor(bool enabled) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk()) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (!m_games.contains(m_selectedGid)) {
        refreshSelectionUiAfterFailure();
        return false;
    }
    const QString gid = m_selectedGid;
    const QJsonObject oldEntry = m_games.value(gid).toObject();
    QJsonObject game = oldEntry;
    const QString flag = QStringLiteral("--force-grab-cursor");
    QStringList args = game.value("gamescope_args").toString()
                           .split(QRegularExpression("\\s+"), Qt::SkipEmptyParts);
    args.removeAll(flag);
    if (enabled)
        args.append(flag);
    if (args.isEmpty())
        game.remove("gamescope_args");
    else
        game.insert("gamescope_args", args.join(QLatin1Char(' ')));
    m_games.insert(gid, game);
    if (!saveGamesStoreLocked()) {
        m_games.insert(gid, oldEntry);
        refreshSelectionUiAfterFailure();
        return false;
    }
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    return true;
}

QProcessEnvironment Backend::coreEnv() const {
    return m_cachedCoreEnv;
}

bool Backend::ensureCoreWorker() {
    if (m_repoRoot.isEmpty())
        return false;
    if (m_coreWorker && m_coreWorker->state() != QProcess::NotRunning)
        return true;

    stopCoreWorker();
    auto *proc = new QProcess(this);
    proc->setProcessEnvironment(coreEnv());
    m_coreWorker = proc;
    m_workerStdoutBuf.clear();
    m_workerStderrBuf.clear();

    connect(proc, &QProcess::readyReadStandardOutput, this, &Backend::onCoreWorkerReadyRead);
    connect(proc, &QProcess::readyReadStandardError, this, [this, proc] {
        if (proc != m_coreWorker)
            return;
        m_workerStderrBuf.append(proc->readAllStandardError());
        constexpr qsizetype kMaxStderrTail = 16 * 1024;
        if (m_workerStderrBuf.size() > kMaxStderrTail)
            m_workerStderrBuf.remove(0, m_workerStderrBuf.size() - kMaxStderrTail);
    });
    connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
        if (proc != m_coreWorker)
            return;
        const QString err = proc->errorString();
        m_coreWorker = nullptr;
        proc->deleteLater();
        failPendingCoreReqs(err);
    });
    connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
        if (proc != m_doctorProc)
            return;
        m_doctorRows.append(QVariantMap{{"status", "fail"}, {"text", proc->errorString()}});
        m_doctorProc = nullptr;
        emit doctorChanged();
        proc->deleteLater();
    });
    connect(proc, &QProcess::finished, this, [this, proc](int, QProcess::ExitStatus) {
        if (proc == m_coreWorker) {
            onCoreWorkerReadyRead();
            m_workerStderrBuf.append(proc->readAllStandardError());
            const QString err = QString::fromUtf8(m_workerStderrBuf.trimmed());
            m_coreWorker = nullptr;
            failPendingCoreReqs(err.isEmpty() ? tr("Core worker exited unexpectedly.") : err);
        }
        proc->deleteLater();
    });
    proc->start("python3", {"-m", "core", "worker"});
    return true;
}

void Backend::stopCoreWorker() {
    if (!m_coreWorker)
        return;
    QProcess *proc = m_coreWorker;
    m_coreWorker = nullptr;
    proc->disconnect();
    if (proc->state() != QProcess::NotRunning) {
        proc->closeWriteChannel();
        if (!proc->waitForFinished(250)) {
            proc->kill();
            proc->waitForFinished(250);
        }
    }
    proc->deleteLater();
    m_workerStdoutBuf.clear();
    m_workerStderrBuf.clear();
    m_pendingCoreReqs.clear();
    m_pendingCoreDeadlines.clear();
    m_coreWatchdogTimer.stop();
}

void Backend::failPendingCoreReqs(const QString &reason) {
    const auto pending = std::move(m_pendingCoreReqs);
    m_pendingCoreReqs.clear();
    m_pendingCoreDeadlines.clear();
    m_coreWatchdogTimer.stop();
    for (auto it = pending.begin(); it != pending.end(); ++it) {
        if (it.value())
            it.value()({}, false, reason);
    }
}

void Backend::checkCoreWorkerTimeouts() {
    if (m_pendingCoreReqs.isEmpty()) {
        m_coreWatchdogTimer.stop();
        return;
    }
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    QList<int> expired;
    for (auto it = m_pendingCoreDeadlines.constBegin(); it != m_pendingCoreDeadlines.constEnd(); ++it) {
        if (now >= it.value())
            expired.append(it.key());
    }
    for (int id : expired) {
        m_pendingCoreDeadlines.remove(id);
        JsonCallback cb = m_pendingCoreReqs.take(id);
        if (cb)
            cb({}, false, tr("Core request timed out."));
    }
    if (m_pendingCoreReqs.isEmpty())
        m_coreWatchdogTimer.stop();
}

void Backend::onCoreWorkerReadyRead() {
    if (!m_coreWorker)
        return;
    m_workerStdoutBuf.append(m_coreWorker->readAllStandardOutput());
    qsizetype offset = 0;
    const qsizetype total = m_workerStdoutBuf.size();
    while (offset < total) {
        const qsizetype nl = m_workerStdoutBuf.indexOf('\n', offset);
        if (nl < 0)
            break;
        const QByteArray line = m_workerStdoutBuf.mid(offset, nl - offset).trimmed();
        offset = nl + 1;
        if (line.isEmpty())
            continue;
        QJsonParseError perr{};
        const auto doc = QJsonDocument::fromJson(line, &perr);
        if (!doc.isObject())
            continue;
        const QJsonObject resp = doc.object();
        const int id = resp.value("id").toInt(-1);
        const auto it = m_pendingCoreReqs.find(id);
        if (it == m_pendingCoreReqs.end())
            continue;
        JsonCallback cb = std::move(it.value());
        m_pendingCoreReqs.erase(it);
        m_pendingCoreDeadlines.remove(id);
        if (m_pendingCoreReqs.isEmpty())
            m_coreWatchdogTimer.stop();
        if (cb) {
            const bool ok = resp.value("ok").toBool();
            const QJsonObject data = resp.value("data").toObject();
            const QString err = resp.value("error").toString();
            cb(data, ok, err);
        }
    }
    if (offset > 0) {
        if (offset >= m_workerStdoutBuf.size())
            m_workerStdoutBuf.clear();
        else
            m_workerStdoutBuf.remove(0, offset);
    }
}

void Backend::runCoreJson(const QStringList &args, JsonCallback cb) {
    runCoreJsonWithStdin(args, QString(), std::move(cb));
}

void Backend::runCoreJsonWithStdin(const QStringList &args, const QString &stdinData, JsonCallback cb) {
    if (m_repoRoot.isEmpty()) {
        if (cb)
            cb({}, false, tr("Migaki repository root not found."));
        return;
    }
    if (!ensureCoreWorker()) {
        if (cb)
            cb({}, false, tr("Failed to start core worker."));
        return;
    }
    const int id = m_nextCoreReqId++;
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
        m_pendingCoreReqs.insert(id, std::move(cb));
        m_pendingCoreDeadlines.insert(id, QDateTime::currentMSecsSinceEpoch() + timeoutMs);
        if (!m_coreWatchdogTimer.isActive())
            m_coreWatchdogTimer.start();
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
    m_coreWorker->write(wire);
}

void Backend::probeSystemAsync() {
    if (m_demoMode)
        return;
    runCoreJson({"metadata"}, [this](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok)
            return;
        const auto vars = obj.value("variants").toArray().toVariantList();
        const auto flts = obj.value("upscale_filters").toArray().toVariantList();
        const QVariantMap meta = obj.toVariantMap();
        bool changed = (meta != m_appMeta);
        m_appMeta = meta;
        if (!vars.isEmpty() && vars != m_variants) {
            m_variants = vars;
            changed = true;
        }
        if (!flts.isEmpty() && flts != m_upscaleFilters) {
            m_upscaleFilters = flts;
            m_upscaleTagByFilter.clear();
            for (const QVariant &v : m_upscaleFilters) {
                const QVariantMap m = v.toMap();
                const QString val = m.value("value").toString();
                const QString tag = m.value("tag").toString();
                if (!val.isEmpty() && !tag.isEmpty())
                    m_upscaleTagByFilter.insert(val, tag);
            }
            changed = true;
        }
        if (changed) {
            emit catalogChanged();
            syncGamesModel();
        }
    });
    runCoreJson({"gpus", "--json"}, [this](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok)
            return;
        QStringList list;
        for (const auto &v : obj.value("gpus").toArray())
            list.append(v.toString());
        if (!list.isEmpty() && list != m_gpus) {
            m_gpus = list;
            emit systemChanged();
        }
    });
    runCoreJson({"protons"}, [this](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok)
            return;
        const auto list = obj.value("protons").toArray().toVariantList();
        if (!list.isEmpty() && list != m_protons) {
            m_protons = list;
            emit systemChanged();
        }
    });
    if (!m_selectedGid.isEmpty()) {
        m_selectRefreshTimer.stop();
        refreshSelectedToolsInternal(false);
        refreshUpscaleProfile(m_selectedGid, false);
        if (m_previewActive)
            refreshPreview();
    }
    fetchMissingIcons();
}

void Backend::fetchMissingIcons() {
    for (auto it = m_games.constBegin(); it != m_games.constEnd(); ++it) {
        const QString gid = it.key();
        if (m_iconAttempted.contains(gid) || !cachedIconFor(gid).isEmpty())
            continue;
        const QJsonObject g = it.value().toObject();
        if (isArchivedGame(g) || g.value("path").toString().trimmed().isEmpty())
            continue;
        m_iconAttempted.insert(gid);
        m_iconQueue.append(gid);
    }
    pumpIconQueue();
}

void Backend::pumpIconQueue() {
    constexpr int kMaxConcurrentIcons = 2;
    while (m_iconInFlight < kMaxConcurrentIcons && !m_iconQueue.isEmpty()) {
        const QString gid = m_iconQueue.takeFirst();
        if (!m_games.contains(gid) || !cachedIconFor(gid).isEmpty())
            continue;
        ++m_iconInFlight;
        runCoreJson({"icon", gid}, [this, gid](const QJsonObject &obj, bool ok, const QString &) {
            --m_iconInFlight;
            const QString iconPath = obj.value("icon").toString();
            if (ok && !iconPath.isEmpty()) {
                m_iconUrlCache.insert(gid, QUrl::fromLocalFile(iconPath).toString());
                m_iconNotifyTimer.start();
            }
            pumpIconQueue();
        });
    }
}

void Backend::refreshSelectedTools() {
    refreshSelectedToolsInternal(true);
}

void Backend::refreshSelectedToolsInternal(bool force) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid) || m_demoMode)
        return;
    const QString gid = m_selectedGid;
    if (!force && m_toolsCache.contains(gid)) {
        const QVariantMap cached = m_toolsCache.value(gid);
        if (cached != m_selectedTools) {
            m_selectedTools = cached;
            emit toolsChanged();
        }
        return;
    }
    if (!force && m_toolsInFlight.contains(gid))
        return;
    const QString path = m_games.value(gid).toObject().value("path").toString();
    if (path.isEmpty())
        return;
    m_toolsInFlight.insert(gid);
    runCoreJson({"tools-status", "--gid", gid, "--path", path},
                [this, gid](const QJsonObject &obj, bool ok, const QString &) {
                    m_toolsInFlight.remove(gid);
                    if (!ok)
                        return;
                    const QVariantMap map = obj.toVariantMap();
                    m_toolsCache.insert(gid, map);
                    if (gid != m_selectedGid)
                        return;
                    if (map != m_selectedTools) {
                        m_selectedTools = map;
                        emit toolsChanged();
                    }
                });
}

void Backend::refreshUpscaleProfile(const QString &gid, bool force) {
    if (gid.isEmpty() || !m_games.contains(gid) || m_demoMode)
        return;
    if (!force && (m_upscaleProfiles.contains(gid) || m_upscaleInFlight.contains(gid)))
        return;
    m_upscaleInFlight.insert(gid);
    runCoreJson({"upscale-show", "--gid", gid},
                [this, gid](const QJsonObject &obj, bool ok, const QString &) {
                    m_upscaleInFlight.remove(gid);
                    if (!ok)
                        return;
                    QVariantMap prof = obj.toVariantMap();
                    const QVariantMap rec = obj.value("recommend").toObject().toVariantMap();
                    prof.insert("verdict", rec.value("verdict", prof.value("verdict")));
                    prof.insert("note", rec.value("note"));
                    const bool prevGs = m_gamescopeInstalled;
                    m_gamescopeInstalled = prof.value("gamescope_installed", m_gamescopeInstalled).toBool();
                    const bool profChanged = (m_upscaleProfiles.value(gid).toMap() != prof);
                    m_upscaleProfiles.insert(gid, prof);
                    if (m_gamescopeInstalled != prevGs)
                        emit systemChanged();
                    if (profChanged && gid == m_selectedGid)
                        rebuildSelectedGameCache(true);
                });
}

void Backend::refreshPreview() {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid)) {
        m_previewDirty = false;
        if (!m_commandPreview.isEmpty()) {
            m_commandPreview.clear();
            emit previewChanged();
        }
        return;
    }
    if (m_demoMode) {
        const auto g = m_games.value(m_selectedGid).toObject();
        const QString next = QString("%1/scripts/%2-migaki.sh --variant %3 %4")
                                 .arg(m_repoRoot, g.value("runner").toString("proton"),
                                      g.value("variant").toString("L"), g.value("path").toString());
        m_previewDirty = false;
        if (next != m_commandPreview) {
            m_commandPreview = next;
            emit previewChanged();
        }
        return;
    }
    const QString gid = m_selectedGid;
    runCoreJson({"command", gid, "--mode", "normal"},
                [this, gid](const QJsonObject &obj, bool ok, const QString &) {
                    if (!ok || gid != m_selectedGid)
                        return;
                    m_previewDirty = false;
                    const QString next = obj.value("command").toString();
                    if (next != m_commandPreview) {
                        m_commandPreview = next;
                        emit previewChanged();
                    }
                });
}

void Backend::toggleTool(const QString &toolKey, bool enabled) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    if (m_demoMode) {
        if (toolKey.startsWith("unren_")) {
            QVariantMap rp = m_selectedTools.value("renpy").toMap();
            QVariantMap unren = rp.value("unren").toMap();
            QVariantMap tweaks = unren.value("tweaks").toMap();
            QVariantMap entry = tweaks.value(toolKey).toMap();
            entry.insert("active", enabled);
            tweaks.insert(toolKey, entry);
            int activeCount = 0;
            for (auto it = tweaks.begin(); it != tweaks.end(); ++it) {
                if (it.value().toMap().value("active").toBool())
                    ++activeCount;
            }
            unren.insert("tweaks", tweaks);
            unren.insert("active_tweak_count", activeCount);
            rp.insert("unren", unren);
            m_selectedTools.insert("renpy", rp);
        } else if (toolKey.startsWith("renpy_")) {
            QVariantMap rp = m_selectedTools.value("renpy").toMap();
            const QString sub = toolKey == "renpy_urm" ? "urm" : "textbox";
            QVariantMap entry = rp.value(sub).toMap();
            entry.insert("active", enabled);
            rp.insert(sub, entry);
            m_selectedTools.insert("renpy", rp);
        } else {
            QVariantMap rpg = m_selectedTools.value("rpgmaker").toMap();
            QVariantMap plugins = rpg.value("plugins").toMap();
            QVariantMap entry = plugins.value(toolKey).toMap();
            entry.insert("active", enabled);
            plugins.insert(toolKey, entry);
            rpg.insert("plugins", plugins);
            m_selectedTools.insert("rpgmaker", rpg);
        }
        emit toolsChanged();
        showToast(enabled ? tr("Tool enabled.") : tr("Tool removed."));
        return;
    }

    const QString gid = m_selectedGid;
    const QString path = m_games.value(gid).toObject().value("path").toString();
    m_toolsBusy = true;
    emit toolsChanged();
    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson({"tools-toggle", "--gid", gid, "--path", path,
                 "--tool", toolKey, "--state", enabled ? "on" : "off"},
                [this, gid, locker](const QJsonObject &obj, bool ok, const QString &err) {
                    m_toolsBusy = false;
                    emit toolsChanged();
                    const QString msg = obj.value("message").toString();
                    if (ok && obj.value("ok").toBool()) {
                        showToast(msg.isEmpty() ? tr("Tool updated.") : msg);
                    } else {
                        showToast(msg.isEmpty() ? err : msg, true);
                    }
                    if (gid == m_selectedGid)
                        refreshSelectedTools();
                });
}

void Backend::clearUnrenLog() {
    m_unrenLog.clear();
    emit unrenChanged();
}

void Backend::runUnrenAction(const QString &action, bool overwrite, bool tryHarder) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    if (m_unrenBusy)
        return;
    if (m_demoMode) {
        const QString stamp = QDateTime::currentDateTime().toString("HH:mm:ss");
        m_unrenLog.append(QString("[%1] UnRenPy (%2): OK (demo)\n").arg(stamp, action));
        if (action == "tweaks_on" || action == "tweaks_off" || action == "full") {
            const bool val = (action != "tweaks_off");
            QVariantMap rp = m_selectedTools.value("renpy").toMap();
            QVariantMap unren = rp.value("unren").toMap();
            QVariantMap tweaks = unren.value("tweaks").toMap();
            for (const char *k : {"unren_dev", "unren_quick", "unren_skip", "unren_rollback"}) {
                const QString key = QString::fromLatin1(k);
                QVariantMap e = tweaks.value(key).toMap();
                e.insert("active", val);
                tweaks.insert(key, e);
            }
            unren.insert("tweaks", tweaks);
            unren.insert("active_tweak_count", val ? 4 : 0);
            rp.insert("unren", unren);
            m_selectedTools.insert("renpy", rp);
            emit toolsChanged();
        }
        emit unrenChanged();
        showToast(tr("UnRenPy action finished."));
        return;
    }

    const QString gid = m_selectedGid;
    const QString path = m_games.value(gid).toObject().value("path").toString();
    m_unrenBusy = true;
    const QString stamp = QDateTime::currentDateTime().toString("HH:mm:ss");
    m_unrenLog.append(QString("[%1] Running UnRenPy: %2…\n").arg(stamp, action));
    emit unrenChanged();

    QStringList args{"unren-action", "--gid", gid, "--path", path, "--action", action};
    if (overwrite)
        args.append("--overwrite");
    if (tryHarder)
        args.append("--try-harder");

    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson(args, [this, gid, locker](const QJsonObject &obj, bool ok, const QString &err) {
        m_unrenBusy = false;
        const QString msg = obj.value("message").toString();
        for (const auto &v : obj.value("logs").toArray()) {
            const QString line = v.toString().trimmed();
            if (!line.isEmpty())
                m_unrenLog.append("  " + line + "\n");
        }
        if (!msg.isEmpty())
            m_unrenLog.append("=> " + msg + "\n\n");
        else if (!ok && !err.isEmpty())
            m_unrenLog.append("ERROR: " + err + "\n\n");
        emit unrenChanged();

        const bool good = ok && obj.value("ok").toBool();
        showToast(msg.isEmpty() ? (good ? tr("UnRenPy action finished.") : err) : msg, !good);
        if (gid == m_selectedGid)
            refreshSelectedTools();
    });
}

void Backend::clearDecryptLog() {
    m_decryptLog.clear();
    emit decryptChanged();
}

void Backend::runRpgmakerDecrypt(const QStringList &folders, bool imagesOnly,
                                 const QString &outputSubdir, bool overwrite,
                                 bool ignoreFakeHeader, const QString &customKey) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    if (m_decryptBusy)
        return;
    const QString safeOut = outputSubdir.trimmed().isEmpty() ? QString("migaki_decrypted") : outputSubdir.trimmed();
    if (m_demoMode) {
        const QString stamp = QDateTime::currentDateTime().toString("HH:mm:ss");
        const QString scope = folders.isEmpty() ? QString("all") : folders.join(", ");
        m_decryptLog.append(QString("[%1] Decrypted (%2) -> %3/ (demo)\n").arg(stamp, scope, safeOut));
        QVariantMap rpg = m_selectedTools.value("rpgmaker").toMap();
        QVariantMap dec = rpg.value("decrypter").toMap();
        dec.insert("output_exists", true);
        dec.insert("output_subdir", safeOut);
        rpg.insert("decrypter", dec);
        m_selectedTools.insert("rpgmaker", rpg);
        emit toolsChanged();
        emit decryptChanged();
        showToast(tr("Assets decrypted."));
        return;
    }

    const QString gid = m_selectedGid;
    const QString path = m_games.value(gid).toObject().value("path").toString();
    m_decryptBusy = true;
    const QString stamp = QDateTime::currentDateTime().toString("HH:mm:ss");
    m_decryptLog.append(QString("[%1] Decrypting RPG Maker assets -> %2/…\n").arg(stamp, safeOut));
    emit decryptChanged();

    QStringList args{"rpgmaker-decrypt", "--gid", gid, "--path", path, "--output-dir", safeOut};
    for (const QString &f : folders) {
        if (!f.trimmed().isEmpty()) {
            args.append("--folder");
            args.append(f.trimmed());
        }
    }
    if (imagesOnly)
        args.append("--images-only");
    if (overwrite)
        args.append("--overwrite");
    if (ignoreFakeHeader)
        args.append("--ignore-header");
    if (!customKey.trimmed().isEmpty()) {
        args.append("--key");
        args.append(customKey.trimmed());
    }

    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson(args, [this, gid, locker](const QJsonObject &obj, bool ok, const QString &err) {
        m_decryptBusy = false;
        const QString msg = obj.value("message").toString();
        for (const auto &v : obj.value("logs").toArray()) {
            const QString line = v.toString().trimmed();
            if (!line.isEmpty())
                m_decryptLog.append("  " + line + "\n");
        }
        if (!msg.isEmpty())
            m_decryptLog.append("=> " + msg + "\n\n");
        else if (!ok && !err.isEmpty())
            m_decryptLog.append("ERROR: " + err + "\n\n");
        emit decryptChanged();

        const bool good = ok && obj.value("ok").toBool();
        showToast(msg.isEmpty() ? (good ? tr("Assets decrypted.") : err) : msg, !good);
        if (gid == m_selectedGid)
            refreshSelectedTools();
    });
}

void Backend::openDecryptedFolder(const QString &outputSubdir) {
    if (m_selectedGid.isEmpty())
        return;
    const QVariantMap rpg = m_selectedTools.value("rpgmaker").toMap();
    const QVariantMap dec = rpg.value("decrypter").toMap();
    QString root = dec.value("game_root").toString();
    if (root.isEmpty()) {
        const QString p = m_games.value(m_selectedGid).toObject().value("path").toString();
        const QFileInfo fi(p);
        root = fi.isDir() ? fi.absoluteFilePath() : fi.absolutePath();
    }
    QString sub = outputSubdir.trimmed();
    if (sub.isEmpty())
        sub = dec.value("output_subdir", "migaki_decrypted").toString();
    sub.replace("\\", "/");
    sub.remove("..");
    const QString target = QDir(root).filePath(sub);
    if (QDir(target).exists())
        QDesktopServices::openUrl(QUrl::fromLocalFile(target));
    else if (!root.isEmpty() && QDir(root).exists())
        QDesktopServices::openUrl(QUrl::fromLocalFile(root));
}

void Backend::importCheatTable() {
    if (!m_picker || !m_memoryScanner)
        return;
    const QString startDir = m_configDir + "/cheats";
    m_picker->pickFile(
        tr("Import Cheat Table"),
        QDir(startDir).exists() ? startDir : QDir::homePath(),
        tr("Cheat Tables (*.ct, *.json)"),
        {"*.ct", "*.CT", "*.json"},
        [this](const QString &path) {
            if (!path.isEmpty() && m_memoryScanner)
                m_memoryScanner->importTableFromFile(path);
        });
}

void Backend::exportCheatTable(const QString &format) {
    if (!m_picker || !m_memoryScanner)
        return;
    const bool isCt = (format.compare("ct", Qt::CaseInsensitive) == 0);
    const QString base = m_selectedGid.isEmpty() ? QStringLiteral("cheats") : m_selectedGid;
    const QString suggested = isCt ? (base + ".CT") : (base + ".json");
    const QString filterName = isCt ? tr("Cheat Engine Table (*.CT)") : tr("Migaki Cheat Table (*.json)");
    const QStringList patterns = isCt ? QStringList{"*.CT", "*.ct"} : QStringList{"*.json"};
    const QString startDir = m_configDir + "/cheats";
    QDir().mkpath(startDir);
    m_picker->saveFile(
        tr("Export Cheat Table"),
        startDir,
        suggested,
        filterName,
        patterns,
        [this, format](const QString &path) {
            if (!path.isEmpty() && m_memoryScanner)
                m_memoryScanner->exportTableToFile(path, format);
        });
}

void Backend::redetectSelected() {
    if (m_selectedGid.isEmpty())
        return;
    const QString gid = m_selectedGid;
    QString path;
    {
        StateFileLock gamesLock;
        QString lockErr;
        if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)) {
            showStoreError(tr("Could not lock %1: %2")
                               .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
            refreshSelectionUiAfterFailure();
            return;
        }
        if (!refetchGamesFromDisk()) {
            refreshSelectionUiAfterFailure();
            return;
        }
        if (!m_games.contains(gid) || gid != m_selectedGid)
            return;
        path = m_games.value(gid).toObject().value("path").toString();
    }
    if (path.isEmpty()) {
        showToast(tr("Path not found."), true);
        return;
    }
    runCoreJson({"detect", "--json", path},
                [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok) {
            showToast(tr("Could not detect game: %1")
                          .arg(localizedCoreMessage(err.isEmpty() ? tr("detection failed") : err)), true);
            return;
        }
        if (gid != m_selectedGid)
            return;
        StateFileLock gamesLock;
        QString lockErr;
        if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)) {
            showStoreError(tr("Could not lock %1: %2")
                               .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
            refreshSelectionUiAfterFailure();
            return;
        }
        if (!refetchGamesFromDisk()) {
            refreshSelectionUiAfterFailure();
            return;
        }
        if (gid != m_selectedGid || !m_games.contains(gid))
            return;
        const QString runner = obj.value("runner").toString();
        const QString target = obj.value("target").toString();
        const QJsonObject oldEntry = m_games.value(gid).toObject();
        QJsonObject g = oldEntry;
        if (runner == "proton" || runner == "rpgmaker" || runner == "native")
            g.insert("runner", runner);
        if (!target.isEmpty())
            g.insert("path", target);
        QString verr;
        validateGameEntryShot(g, verr, gid);
        if (!verr.isEmpty()) {
            showToast(verr, true);
            refreshSelectionUiAfterFailure();
            return;
        }
        m_games.insert(gid, g);
        if (!saveGamesStoreLocked()) {
            m_games.insert(gid, oldEntry);
            refreshSelectionUiAfterFailure();
            return;
        }
        m_missingCache.remove(gid);
        syncGamesModel();
        rebuildSelectedGameCache(true);
        refreshSelectedToolsInternal(true);
        schedulePreviewRefresh();
        const QString detail = obj.value("detail").toString(obj.value("engine").toString());
        showToast(tr("Detected: %1").arg(detail));
    });
}

void Backend::resetAddDraft() {
    m_addBusy = false;
    m_addDraft = QVariantMap{
        {"name", ""},
        {"path", ""},
        {"runner", "proton"},
        {"variant", "L"},
        {"shaders", "0"},
        {"upscale", "0"},
        {"engine", ""},
        {"detail", ""},
        {"confidence", ""},
        {"detected_version", ""},
        {"candidates", QVariantList{}},
        {"catalog_only", false},
        {"upgrade_match", QVariantMap{}},
        {"apply_upgrade", false},
        {"migrate_saves", true},
        {"remove_old_folder", false},
        {"error", ""},
    };
    emit addDraftChanged();
}

void Backend::setAddDraftField(const QString &field, const QVariant &value) {
    m_addDraft.insert(field, value);
    m_addDraft.insert("error", "");
    if (field == "runner") {
        const QString newRunner = value.toString();
        const QString curPath = m_addDraft.value("path").toString();
        const QFileInfo fi(curPath);
        if (newRunner == "rpgmaker" && fi.isFile()) {
            m_addDraft.insert("path", fi.absolutePath());
        } else if (newRunner == "proton" && fi.isDir()) {
            const QVariantList cands = m_addDraft.value("candidates").toList();
            for (const QVariant &cv : cands) {
                const QVariantMap cm = cv.toMap();
                if (cm.value("runner").toString() == "proton" && QFileInfo(cm.value("path").toString()).isFile()) {
                    m_addDraft.insert("path", cm.value("path").toString());
                    break;
                }
            }
        }
    }
    emit addDraftChanged();
}

void Backend::selectAddCandidate(const QString &path, const QString &runner) {
    const QString clean = path.trimmed();
    m_addDraft.insert("path", clean);
    if (runner == "proton" || runner == "rpgmaker" || runner == "native")
        m_addDraft.insert("runner", runner);
    m_addDraft.insert("error", "");
    emit addDraftChanged();
    if (!clean.isEmpty())
        refreshUpgradeMatchForDraft(clean, m_addDraft.value("runner", "proton").toString());
}

void Backend::refreshUpgradeMatchForDraft(const QString &target, const QString &runner) {
    if (target.isEmpty() || m_demoMode)
        return;
    QStringList args{"match-upgrade", "--json", target};
    if (!runner.isEmpty())
        args << "--runner" << runner;
    runCoreJson(args, [this, target](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok || m_addDraft.value("path").toString() != target)
            return;
        const QVariantMap match = obj.toVariantMap();
        const QString detVer = obj.value("new_version").toString();
        if (!detVer.isEmpty())
            m_addDraft.insert("detected_version", detVer);
        m_addDraft.insert("upgrade_match", match);
        if (obj.value("matched").toBool()) {
            const QString rel = obj.value("relation").toString();
            const bool archived = obj.value("existing_archived").toBool();
            const bool shouldUpgrade = (rel == "upgrade" || rel == "relink" || rel == "possible_upgrade" || archived);
            const int saveFiles = obj.value("saves").toObject().value("total_files").toInt(0);
            m_addDraft.insert("apply_upgrade", shouldUpgrade);
            m_addDraft.insert("migrate_saves", saveFiles > 0);
            m_addDraft.insert("remove_old_folder", false);
        } else {
            m_addDraft.insert("apply_upgrade", false);
            m_addDraft.insert("migrate_saves", true);
            m_addDraft.insert("remove_old_folder", false);
        }
        emit addDraftChanged();
    });
}

void Backend::inspectAddPath(const QString &rawPath) {
    const QString path = rawPath.trimmed();
    m_addDraft.insert("path", path);
    m_addDraft.insert("error", "");
    m_addDraft.insert("candidates", QVariantList{});
    m_addDraft.insert("upgrade_match", QVariantMap{});
    m_addDraft.insert("apply_upgrade", false);
    m_addDraft.insert("detected_version", "");
    if (path.isEmpty()) {
        emit addDraftChanged();
        return;
    }
    rememberBrowseDir(path);
    if (m_addDraft.value("name").toString().trimmed().isEmpty()) {
        const QFileInfo fi(path);
        const QString guess = fi.isDir() ? fi.fileName() : fi.dir().dirName();
        m_addDraft.insert("name", guess.isEmpty() ? fi.completeBaseName() : guess);
    }
    emit addDraftChanged();

    runCoreJson({"detect", "--json", path}, [this, path](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok || m_addDraft.value("path").toString() != path)
            return;
        const QString runner = obj.value("runner").toString();
        const QString target = obj.value("target").toString();
        if (runner == "proton" || runner == "rpgmaker" || runner == "native")
            m_addDraft.insert("runner", runner);
        const QString effTarget = target.isEmpty() ? path : target;
        if (!target.isEmpty())
            m_addDraft.insert("path", target);
        m_addDraft.insert("engine", obj.value("engine").toString());
        m_addDraft.insert("detail", obj.value("detail").toString());
        m_addDraft.insert("confidence", obj.value("confidence").toString());
        m_addDraft.insert("candidates", obj.value("candidates").toArray().toVariantList());
        const QString sugName = obj.value("suggested_name").toString().trimmed();
        if (!sugName.isEmpty()) {
            const QString curName = m_addDraft.value("name").toString().trimmed();
            static const QRegularExpression shortAcronymRe(QStringLiteral("^[A-Za-z]{2,6}(?:[\\s._\\-\\(].*)?$"));
            if (curName.isEmpty() || (curName.size() <= 16 && shortAcronymRe.match(curName).hasMatch() && sugName.contains(' ')))
                m_addDraft.insert("name", sugName);
        }
        emit addDraftChanged();
        refreshUpgradeMatchForDraft(effTarget, m_addDraft.value("runner", "proton").toString());
    });
}

QString Backend::lastBrowseDir() const {
    const QString saved = m_settings.value("gui.last_dir").toString();
    return (!saved.isEmpty() && QDir(saved).exists()) ? saved : QDir::homePath();
}

void Backend::rememberBrowseDir(const QString &path) {
    const QFileInfo fi(path);
    const QString dir = fi.isDir() ? fi.absoluteFilePath() : fi.absolutePath();
    if (!dir.isEmpty() && QDir(dir).exists()) {
        writeConfigValue("gui.last_dir", dir);
    }
}

void Backend::browseAddFile() {
    if (!m_picker)
        return;
    m_picker->pickFile(tr("Select game executable"), lastBrowseDir(),
                       tr("Game executables"), {"*.exe", "*.EXE", "*.sh", "*.AppImage", "*.x86_64"},
                       [this](const QString &picked) {
                           if (!picked.isEmpty())
                               inspectAddPath(picked);
                       });
}

void Backend::browseAddFolder() {
    if (!m_picker)
        return;
    m_picker->pickDirectory(tr("Select game folder"), lastBrowseDir(),
                            [this](const QString &picked) {
                                if (!picked.isEmpty())
                                    inspectAddPath(picked);
                            });
}

void Backend::browseSelectedPath() {
    if (!m_picker || m_selectedGid.isEmpty())
        return;
    const QString runner = m_games.value(m_selectedGid).toObject().value("runner").toString("proton");
    if (runner == "rpgmaker") {
        m_picker->pickDirectory(tr("Select RPG Maker game folder"), lastBrowseDir(),
                                [this](const QString &picked) {
                                    if (!picked.isEmpty()) {
                                        rememberBrowseDir(picked);
                                        updateField("path", picked);
                                    }
                                });
    } else {
        const QStringList pats = runner == "proton" ? QStringList{"*.exe", "*.EXE"} : QStringList{};
        m_picker->pickFile(tr("Select game executable"), lastBrowseDir(),
                           tr("Game executables"), pats,
                           [this](const QString &picked) {
                               if (!picked.isEmpty()) {
                                   rememberBrowseDir(picked);
                                   updateField("path", picked);
                               }
                           });
    }
}

bool Backend::commitAddGame() {
    const QString name = m_addDraft.value("name").toString().trimmed();
    const bool catalogOnly = m_addDraft.value("catalog_only", false).toBool();
    const QString path = catalogOnly ? QString() : m_addDraft.value("path").toString().trimmed();
    const QString runner = m_addDraft.value("runner", "proton").toString();
    const QString variant = m_addDraft.value("variant", "L").toString();

    if (name.isEmpty()) {
        m_addDraft.insert("error", tr("Give the game a name."));
        emit addDraftChanged();
        return false;
    }
    if (!catalogOnly) {
        if (path.isEmpty() || !QFileInfo::exists(path)) {
            m_addDraft.insert("error", tr("That path does not exist."));
            emit addDraftChanged();
            return false;
        }
        if (runner == "rpgmaker" && !QFileInfo(path).isDir()) {
            m_addDraft.insert("error", tr("The RPG Maker runner needs the game folder, not a file."));
            emit addDraftChanged();
            return false;
        }
        if (runner == "proton" && QFileInfo(path).isDir()) {
            m_addDraft.insert("error", tr("The Proton runner needs a .exe file, not a folder."));
            emit addDraftChanged();
            return false;
        }
    }
    StateFileLock gamesLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
        return showStoreError(tr("Could not lock %1: %2")
                                  .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
    if (!refetchGamesFromDisk()) {
        m_addDraft.insert("error", m_lastStoreError.isEmpty()
                                      ? tr("Library reload failed.")
                                      : m_lastStoreError);
        emit addDraftChanged();
        return false;
    }
    if (!catalogOnly) {
        const QString norm = normalizedFilePath(path);
        for (auto it = m_games.begin(); it != m_games.end(); ++it) {
            const QString other = it.value().toObject().value("path").toString();
            if (!other.isEmpty() && normalizedFilePath(other) == norm) {
                m_addDraft.insert("error", tr("Duplicate path already in library."));
                emit addDraftChanged();
                return false;
            }
        }
        if (runner == "native" && QFileInfo(path).isFile() && isWindowsPeFile(path)) {
            m_addDraft.insert("error", tr("This runner cannot launch this path."));
            emit addDraftChanged();
            return false;
        }
    }

    const QString gid = uniqueId(slugify(name));
    QJsonObject entry;
    entry.insert("name", name);
    entry.insert("runner", runner);
    entry.insert("path", path);
    entry.insert("variant", variant);
    entry.insert("gpu", "auto (discrete GPU preferred)");
    entry.insert("fps", "off");
    entry.insert("hud", "0");
    entry.insert("prefix_mode", "shared");
    entry.insert("lang", "");
    entry.insert("wow64", "1");
    entry.insert("wayland", "0");
    entry.insert("shaders", m_addDraft.value("shaders", "0").toString());
    entry.insert("upscale", m_addDraft.value("upscale", "0").toString());
    entry.insert("renpy_renderer", "auto");
    entry.insert("gl_mode", "zink");
    QJsonObject catObj = defaultCatalogObj();
    catObj.insert("archived", catalogOnly ? "1" : "0");
    catObj.insert("added_at", utcNowIso());
    const QString detVer = m_addDraft.value("detected_version").toString().trimmed();
    if (!detVer.isEmpty())
        catObj.insert("installed_version", detVer);
    entry.insert("catalog", catObj);

    m_games.insert(gid, entry);
    if (!saveGamesStoreLocked(true)) {
        m_games.remove(gid);
        m_addDraft.insert("error", m_lastStoreError.isEmpty()
                                      ? tr("Could not save settings.")
                                      : m_lastStoreError);
        emit addDraftChanged();
        return false;
    }
    syncGamesModel();
    ensureGameDirWatcherPaths();
    selectGame(gid);
    const bool willAutoEnrich = !m_demoMode && m_autoEnrichNewGames;
    if (willAutoEnrich)
        m_iconAttempted.insert(gid);
    else if (!catalogOnly)
        fetchMissingIcons();
    emit gameAdded(gid);
    showToast(tr("Added %1.").arg(name));
    if (willAutoEnrich)
        enqueueAutoEnrichGids({gid}, false);
    return true;
}

void Backend::submitAddGame() {
    if (m_addBusy)
        return;
    const bool catalogOnly = m_addDraft.value("catalog_only", false).toBool();
    const bool applyUp = !catalogOnly && m_addDraft.value("apply_upgrade", false).toBool();
    const QVariantMap match = m_addDraft.value("upgrade_match").toMap();
    const QString gid = match.value("gid").toString().trimmed();

    if (!applyUp || !match.value("matched").toBool() || gid.isEmpty()) {
        if (commitAddGame())
            emit addCompleted();
        return;
    }

    const QString path = m_addDraft.value("path").toString().trimmed();
    const QString runner = m_addDraft.value("runner", "proton").toString();
    if (path.isEmpty() || !QFileInfo::exists(path)) {
        m_addDraft.insert("error", tr("That path does not exist."));
        emit addDraftChanged();
        return;
    }
    const bool migrateSaves = m_addDraft.value("migrate_saves", true).toBool();
    const bool removeOld = m_addDraft.value("remove_old_folder", false).toBool();
    const QString ver = m_addDraft.value("detected_version", match.value("new_version")).toString().trimmed();
    const QString oldParent = QFileInfo(match.value("old_folder").toString()).dir().absolutePath();

    QStringList args{"apply-upgrade", gid, "--path", path, "--runner", runner, "--json"};
    if (!ver.isEmpty())
        args << "--version" << ver;
    args << (migrateSaves ? "--migrate-saves" : "--no-migrate-saves");
    args << (removeOld ? "--remove-old" : "--no-remove-old");
    if (!oldParent.isEmpty())
        args << "--protected-dir" << oldParent;

    m_addBusy = true;
    m_addDraft.insert("error", "");
    emit addDraftChanged();
    auto locker = std::make_shared<QEventLoopLocker>();
    runCoreJson(args, [this, gid, locker](const QJsonObject &obj, bool ok, const QString &err) {
        m_addBusy = false;
        if (!ok || !obj.value("ok").toBool(true)) {
            const QString msg = obj.value("error").toString(err.isEmpty() ? tr("Could not update game.") : err);
            m_addDraft.insert("error", msg);
            emit addDraftChanged();
            showToast(msg, true);
            return;
        }
        refetchGamesFromDisk();
        refreshGamesDiskSnapshot();
        refetchUpscaleFromDisk();
        m_missingCache.remove(gid);
        m_iconAttempted.remove(gid);
        syncGamesModel();
        ensureGameDirWatcherPaths();
        if (m_selectedGid == gid)
            rebuildSelectedGameCache(true);
        else
            selectGame(gid);
        fetchMissingIcons();

        const QString gname = m_games.value(gid).toObject().value("name").toString(gid);
        QStringList notes;
        const int copied = obj.value("saves_copied").toInt(0);
        if (copied > 0)
            notes.append(tr("%1 save file(s) copied").arg(copied));
        if (obj.value("old_folder_removed").toBool())
            notes.append(tr("old folder moved to Trash"));
        const QString warn = obj.value("old_folder_warning").toString();
        if (!warn.isEmpty())
            showToast(tr("Updated %1 (%2).").arg(gname, warn), true);
        else if (!notes.isEmpty())
            showToast(tr("Updated %1 (%2).").arg(gname, notes.join(", ")));
        else
            showToast(tr("Updated %1.").arg(gname));
        emit addDraftChanged();
        emit addCompleted();
    });
}

bool Backend::removeSelectedGame() {
    return removeGameById(m_selectedGid);
}

bool Backend::removeGameById(const QString &targetGid, const QString &customToast) {
    if (targetGid.isEmpty() || !m_games.contains(targetGid))
        return false;
    StateFileLock gamesLock;
    StateFileLock upscaleLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)
        || !upscaleLock.acquire(upscaleJsonPath(), 1500, lockErr)) {
        showStoreError(tr("Could not lock %1: %2")
                           .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
        return false;
    }
    if (!refetchGamesFromDisk() || !refetchUpscaleFromDisk())
        return false;
    if (!m_games.contains(targetGid))
        return false;
    const QString gid = targetGid;
    const QString name = m_games.value(gid).toObject().value("name").toString(gid);
    const QJsonObject oldGame = m_games.value(gid).toObject();
    const bool hadUpscale = m_upscale.contains(gid);
    const QJsonObject oldUpscale = m_upscale.value(gid).toObject();
    m_games.remove(gid);
    m_upscale.remove(gid);
    if (!saveGamesStoreLocked(true)) {
        m_games.insert(gid, oldGame);
        if (hadUpscale)
            m_upscale.insert(gid, oldUpscale);
        refreshSelectionUiAfterFailure();
        return false;
    }
    if (!saveUpscaleStoreLocked()) {
        // Keep both stores consistent if the second write failed.
        m_games.insert(gid, oldGame);
        if (hadUpscale)
            m_upscale.insert(gid, oldUpscale);
        if (!saveGamesStoreLocked(true)) {
            // The restore also failed; at least keep memory matching disk.
        }
        refreshSelectionUiAfterFailure();
        return false;
    }
    m_toolsCache.remove(gid);
    m_upscaleProfiles.remove(gid);
    m_missingCache.remove(gid);
    removeDesktopShortcutQuiet(gid);
    syncGamesModel();
    ensureGameDirWatcherPaths();
    if (m_selectedGid == gid || !m_games.contains(m_selectedGid)) {
        const QString nextGid = m_gamesModel->count() > 0 ? m_gamesModel->gidAt(0) : QString();
        applySelection(nextGid, true);
        m_selectRefreshTimer.stop();
        if (!m_selectedGid.isEmpty()) {
            refreshSelectedToolsInternal(false);
            refreshUpscaleProfile(m_selectedGid, false);
        }
        if (m_previewActive)
            refreshPreview();
    }
    showToast(customToast.isEmpty() ? tr("Removed %1 from library.").arg(name) : customToast);
    return true;
}

QString Backend::gameFolderFor(const QString &runner, const QString &path) {
    const QString p = path.trimmed();
    if (p.isEmpty())
        return {};
    const QString clean = QDir::cleanPath(QFileInfo(p).absoluteFilePath());
    if (runner == "rpgmaker" || QFileInfo(clean).isDir())
        return clean;
    return QFileInfo(clean).absolutePath();
}

bool Backend::isLikelyUnmountedDrive(const QString &missingFolder) {
    QString anc = QDir::cleanPath(QFileInfo(missingFolder).absoluteFilePath());
    while (!anc.isEmpty() && !QFileInfo::exists(anc)) {
        const QString parent = QFileInfo(anc).absolutePath();
        if (parent == anc)
            return true;
        anc = parent;
    }
    if (anc.isEmpty() || anc == "/" || anc == "/mnt" || anc == "/media" || anc == "/run/media")
        return true;
    if (anc.startsWith("/mnt/") || anc.startsWith("/media/") || anc.startsWith("/run/media/")) {
        QDir d(anc);
        if (d.isEmpty(QDir::AllEntries | QDir::NoDotAndDotDot))
            return true;
    }
    return false;
}

void Backend::setupGameDirWatcher() {
    if (m_demoMode)
        return;
    if (!m_gameDirWatcher) {
        m_gameDirWatcher = new QFileSystemWatcher(this);
        m_gameDirCheckTimer.setSingleShot(true);
        m_gameDirCheckTimer.setInterval(250);
        connect(&m_gameDirCheckTimer, &QTimer::timeout, this, [this]() {
            pruneRemovedGameFolders(false);
        });
        connect(m_gameDirWatcher, &QFileSystemWatcher::directoryChanged, this, [this](const QString &dir) {
            m_dirtyGameDirs.insert(QDir::cleanPath(dir));
            m_gameDirCheckTimer.start();
        });
    }
    ensureGameDirWatcherPaths();
}

void Backend::ensureGameDirWatcherPaths() {
    if (m_demoMode || !m_gameDirWatcher)
        return;
    QSet<QString> desired;
    for (auto it = m_games.constBegin(); it != m_games.constEnd(); ++it) {
        const QJsonObject g = it.value().toObject();
        const QString folder = gameFolderFor(g.value("runner").toString("proton"),
                                             g.value("path").toString());
        if (folder.isEmpty())
            continue;
        const QString parent = QFileInfo(folder).absolutePath();
        if (!parent.isEmpty() && parent != "/" && QDir(parent).exists())
            desired.insert(QDir::cleanPath(parent));
    }
    const QStringList current = m_gameDirWatcher->directories();
    QStringList toRemove;
    for (const QString &d : current) {
        if (!desired.contains(d))
            toRemove.append(d);
    }
    if (!toRemove.isEmpty())
        m_gameDirWatcher->removePaths(toRemove);
    const QSet<QString> currentSet(current.begin(), current.end());
    QStringList toAdd;
    for (const QString &d : std::as_const(desired)) {
        if (!currentSet.contains(d))
            toAdd.append(d);
    }
    if (!toAdd.isEmpty())
        m_gameDirWatcher->addPaths(toAdd);
}

int Backend::pruneRemovedGameFolders(bool silent) {
    if (m_demoMode || !m_corruptPaths.isEmpty() || m_games.isEmpty())
        return 0;

    const QSet<QString> dirtyDirs = std::move(m_dirtyGameDirs);
    m_dirtyGameDirs.clear();
    const bool scopedCheck = !dirtyDirs.isEmpty();

    QStringList candidates;
    for (auto it = m_games.constBegin(); it != m_games.constEnd(); ++it) {
        const QString gid = it.key();
        if ((!m_runningGid.isEmpty() && gid == m_runningGid)
            || (m_hasActiveUpdate && gid == m_activeUpdateJob.gid)
            || m_trashingGids.contains(gid))
            continue;
        const QJsonObject g = it.value().toObject();
        if (isArchivedGame(g))
            continue;
        const QString folder = gameFolderFor(g.value("runner").toString("proton"),
                                             g.value("path").toString());
        if (folder.isEmpty())
            continue;
        if (scopedCheck) {
            const QString parent = QDir::cleanPath(QFileInfo(folder).absolutePath());
            if (!dirtyDirs.contains(parent))
                continue;
        }
        if (!QDir(folder).exists() && !isLikelyUnmountedDrive(folder))
            candidates.append(gid);
    }
    if (candidates.isEmpty())
        return 0;

    StateFileLock gamesLock;
    StateFileLock upscaleLock;
    QString lockErr;
    if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr)
        || !upscaleLock.acquire(upscaleJsonPath(), 1500, lockErr)) {
        return 0;
    }
    if (!refetchGamesFromDisk() || !refetchUpscaleFromDisk())
        return 0;

    QStringList removedGids;
    QStringList removedNames;
    QStringList archivedGids;
    QStringList archivedNames;
    QHash<QString, QJsonObject> oldGames;
    QHash<QString, QJsonObject> oldUpscale;
    bool upscaleModified = false;

    for (const QString &gid : std::as_const(candidates)) {
        if (!m_games.contains(gid))
            continue;
        if ((!m_runningGid.isEmpty() && gid == m_runningGid)
            || (m_hasActiveUpdate && gid == m_activeUpdateJob.gid)
            || m_trashingGids.contains(gid))
            continue;
        const QJsonObject g = m_games.value(gid).toObject();
        if (isArchivedGame(g))
            continue;
        const QString folder = gameFolderFor(g.value("runner").toString("proton"),
                                             g.value("path").toString());
        if (folder.isEmpty() || QDir(folder).exists() || isLikelyUnmountedDrive(folder))
            continue;
        oldGames.insert(gid, g);
        if (hasCatalogData(g)) {
            // Preserve catalog history and m_upscale[gid] by auto-archiving instead of deleting.
            QJsonObject updated = g;
            QJsonObject cat = updated.value("catalog").toObject();
            cat.insert("archived", "1");
            if (cat.value("added_at").toString().isEmpty())
                cat.insert("added_at", utcNowIso());
            updated.insert("catalog", cat);
            m_games.insert(gid, updated);
            archivedGids.append(gid);
            archivedNames.append(g.value("name").toString(gid));
            continue;
        }
        if (m_upscale.contains(gid)) {
            oldUpscale.insert(gid, m_upscale.value(gid).toObject());
            m_upscale.remove(gid);
            upscaleModified = true;
        }
        removedGids.append(gid);
        removedNames.append(g.value("name").toString(gid));
        m_games.remove(gid);
    }
    if (removedGids.isEmpty() && archivedGids.isEmpty())
        return 0;

    if (!saveGamesStoreLocked(true)) {
        for (auto it = oldGames.constBegin(); it != oldGames.constEnd(); ++it)
            m_games.insert(it.key(), it.value());
        for (auto it = oldUpscale.constBegin(); it != oldUpscale.constEnd(); ++it)
            m_upscale.insert(it.key(), it.value());
        return 0;
    }
    if (upscaleModified && !saveUpscaleStoreLocked()) {
        for (auto it = oldGames.constBegin(); it != oldGames.constEnd(); ++it)
            m_games.insert(it.key(), it.value());
        for (auto it = oldUpscale.constBegin(); it != oldUpscale.constEnd(); ++it)
            m_upscale.insert(it.key(), it.value());
        saveGamesStoreLocked(true);
        return 0;
    }

    for (const QString &gid : std::as_const(removedGids)) {
        m_toolsCache.remove(gid);
        m_upscaleProfiles.remove(gid);
        m_missingCache.remove(gid);
        removeDesktopShortcutQuiet(gid);
    }
    for (const QString &gid : std::as_const(archivedGids)) {
        m_missingCache.remove(gid);
        removeDesktopShortcutQuiet(gid);
    }
    syncGamesModel();
    rebuildSelectedGameCache(true);
    ensureGameDirWatcherPaths();
    if (removedGids.contains(m_selectedGid) || !m_games.contains(m_selectedGid)) {
        const QString nextGid = m_gamesModel->count() > 0 ? m_gamesModel->gidAt(0) : QString();
        applySelection(nextGid, true);
        m_selectRefreshTimer.stop();
        if (!m_selectedGid.isEmpty()) {
            refreshSelectedToolsInternal(false);
            refreshUpscaleProfile(m_selectedGid, false);
        }
        if (m_previewActive)
            refreshPreview();
    }
    if (!silent) {
        if (!archivedNames.isEmpty() && removedNames.isEmpty()) {
            if (archivedNames.size() == 1)
                showToast(tr("%1 archived (folder removed).").arg(archivedNames.constFirst()));
            else
                showToast(tr("Archived %1 removed games (catalog preserved).").arg(archivedNames.size()));
        } else if (!removedNames.isEmpty()) {
            if (removedNames.size() == 1)
                showToast(tr("Removed %1 from library (folder deleted).").arg(removedNames.constFirst()));
            else
                showToast(tr("Removed %1 deleted games from library.").arg(removedNames.size()));
        }
    }
    return removedGids.size() + archivedGids.size();
}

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

void Backend::launchSelected(const QString &mode) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    if (m_gameProc != nullptr) {
        showToast(tr("A game is already running."), true);
        return;
    }
    const QString gid = m_selectedGid;
    const QJsonObject g = m_games.value(gid).toObject();
    if (isArchivedGame(g)) {
        showToast(tr("Archived games cannot be launched. Link a local folder first."), true);
        return;
    }
    if (!QFileInfo::exists(g.value("path").toString())) {
        showToast(tr("Game path no longer exists."), true);
        return;
    }

    runCoreJson({"strays", gid}, [this, gid, mode](const QJsonObject &obj, bool ok, const QString &) {
        if (ok) {
            if (!obj.value("pids").toArray().isEmpty()) {
                m_pendingKind = "stale";
                m_pendingGid = gid;
                m_pendingMode = mode;
                m_activePrompt = QVariantMap{
                    {"title", tr("Leftover game processes")},
                    {"text", tr("Previous processes of this game are still running. Kill them before launching?")},
                    {"buttons", QStringList{tr("Kill & Launch"), tr("Launch anyway"), tr("Cancel")}},
                };
                emit promptChanged();
                return;
            }
        }
        startLaunchProcess(gid, mode);
    });
}

void Backend::resolvePrompt(int buttonIndex) {
    const QString kind = m_pendingKind;
    const QString gid = m_pendingGid;
    const QString mode = m_pendingMode;
    m_pendingKind.clear();
    m_activePrompt.clear();
    emit promptChanged();
    if (kind.isEmpty() || buttonIndex < 0)
        return;
    if (kind == "stale") {
        if (buttonIndex == 0) {
            runCoreJson({"kill-strays", gid}, [this, gid, mode](const QJsonObject &, bool, const QString &) {
                startLaunchProcess(gid, mode);
            });
        } else if (buttonIndex == 1) {
            startLaunchProcess(gid, mode);
        }
    }
}

void Backend::startLaunchProcess(const QString &gid, const QString &mode) {
    runCoreJson({"command", gid, "--mode", mode, "--sync-plugins"}, [this, gid, mode](const QJsonObject &obj, bool ok, const QString &err) {
        if (!ok) {
            const QString reason = localizedCoreMessage(err);
            showToast(reason.isEmpty() ? tr("Failed to build launch command.")
                                      : tr("Failed to build launch command: %1").arg(reason),
                      true);
            return;
        }
        QStringList argv;
        for (const auto &v : obj.value("argv").toArray())
            argv.append(v.toString());
        if (argv.isEmpty()) {
            showToast(tr("Empty launch command."), true);
            return;
        }

        const bool disableVk = obj.value("disable_vkbasalt").toBool();
        const QString modeLabel = localizedModeLabel(obj.value("mode").toString(mode));
        const QString gameName = m_games.value(gid).toObject().value("name").toString(gid);

        QProcessEnvironment env = coreEnv();
        const QJsonObject extraEnvObj = obj.value("extra_env").toObject();
        for (auto eit = extraEnvObj.constBegin(); eit != extraEnvObj.constEnd(); ++eit) {
            if (!eit.key().trimmed().isEmpty())
                env.insert(eit.key(), eit.value().toString());
        }
        if (disableVk) {
            env.remove("VK_ADD_LAYER_PATH");
            env.remove("VK_INSTANCE_LAYERS");
            env.remove("ENABLE_VKBASALT");
            env.remove("VKBASALT_CONFIG_FILE");
            env.insert("DISABLE_VKBASALT", "1");
        }

        if (gid == m_selectedGid)
            clearLog();
        writeLogFor(gid, QString(), false);
        const QString stamp = QDateTime::currentDateTime().toString("HH:mm:ss");
        QStringList updatedPlugins;
        for (const auto &v : obj.value("updated_plugins").toArray())
            updatedPlugins.append(v.toString());
        if (!updatedPlugins.isEmpty())
            appendLog(QString("[%1] Updated RPG Maker plugin(s): %2\n").arg(stamp, updatedPlugins.join(", ")), false, gid);
        appendLog(QString("[%1] %2 — %3\n$ %4\n\n").arg(stamp, gameName, modeLabel, argv.join(' ')), false, gid);

        auto *proc = new QProcess(this);
        proc->setProcessEnvironment(env);
        proc->setProcessChannelMode(QProcess::MergedChannels);
        // Start in its own process group so Stop signals gamescope + child wrappers cleanly.
        proc->setChildProcessModifier([]() { ::setsid(); });

        m_stopRequested = false;
        m_gameProc = proc;
        m_runningGid = gid;
        m_runningMode = mode;
        m_runningName = gameName;
        m_runningModeLabel = modeLabel;
        m_launchLocker = std::make_unique<QEventLoopLocker>();
        setStatus(tr("Running %1 — %2").arg(gameName, modeLabel));
        emit runningChanged();
        syncGamesModel();

        connect(proc, &QProcess::readyReadStandardOutput, this, [this, proc, gid] {
            const QString chunk = QString::fromUtf8(proc->readAllStandardOutput());
            QString batch;
            batch.reserve(chunk.size());
            for (const QString &line : chunk.split('\n')) {
                if (line.isEmpty() || isBenignLogLine(line))
                    continue;
                batch.append(line);
                batch.append(QLatin1Char('\n'));
            }
            if (!batch.isEmpty())
                appendLog(batch, false, gid);
        });
        connect(proc, &QProcess::finished, this, [this, proc, gid](int code, QProcess::ExitStatus status) {
            if (proc->property("launchFailed").toBool()) {
                proc->deleteLater();
                return;
            }
            const bool userStopped = m_stopRequested;
            m_stopRequested = false;
            if (userStopped)
                appendLog(QStringLiteral("\n[stopped]\n"), true, gid);
            else if (status == QProcess::CrashExit)
                appendLog(QString("\n[crashed with code %1]\n").arg(code), true, gid);
            else
                appendLog(QString("\n[exited with code %1]\n").arg(code), true, gid);
            m_gameProc = nullptr;
            m_runningGid.clear();
            m_runningMode.clear();
            m_runningName.clear();
            m_runningModeLabel.clear();
            m_launchLocker.reset();
            closeActiveLogFile();
            if (m_memoryScanner)
                m_memoryScanner->onGameStopped();
            setStatus(tr("Idle"));
            emit runningChanged();
            syncGamesModel();
            refreshUpscaleProfile(gid, true);
            if (!userStopped) {
                if (status == QProcess::CrashExit)
                    showToast(tr("The game crashed."), true);
                else if (code != 0)
                    showToast(tr("Game exited with code %1.").arg(code), true);
            }
            proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, proc, gid](QProcess::ProcessError err) {
            // A crash or a Stop also emits Crashed; only FailedToStart means
            // the launch itself failed. Crashes are handled by finished().
            if (err != QProcess::FailedToStart)
                return;
            const QString reason = proc->errorString();
            proc->setProperty("launchFailed", true);
            appendLog(QString("\n[launch error: %1]\n").arg(reason), true, gid);
            if (m_gameProc == proc) {
                closeActiveLogFile();
                m_gameProc = nullptr;
                m_stopRequested = false;
                m_runningGid.clear();
                m_runningMode.clear();
                m_runningName.clear();
                m_runningModeLabel.clear();
                m_launchLocker.reset();
            }
            setStatus(tr("Idle"));
            emit runningChanged();
            syncGamesModel();
            showToast(tr("Failed to launch game: %1").arg(localizedCoreMessage(reason)), true);
            proc->deleteLater();
        });

        const QString prog = argv.takeFirst();
        if (m_memoryScanner) {
            const QJsonObject g = m_games.value(gid).toObject();
            const QString gPath = g.value("path").toString();
            const QString gRunner = g.value("runner").toString();
            connect(proc, &QProcess::started, this, [this, gid, proc, gPath, gRunner] {
                if (m_gameProc != proc || m_runningGid != gid || !m_memoryScanner)
                    return;
                m_memoryScanner->setRunningGame(gid, proc->processId(), gPath, gRunner);
                for (int delayMs : {1500, 4000}) {
                    QTimer::singleShot(delayMs, this, [this, gid, proc] {
                        if (m_gameProc == proc && m_runningGid == gid && m_memoryScanner && m_memoryScanner->refreshActive())
                            m_memoryScanner->refreshProcessesAsync();
                    });
                }
            });
        }
        proc->start(prog, argv);
    });
}

void Backend::killProcessGroup(QProcess *proc, int sig) {
    if (!proc || proc->state() == QProcess::NotRunning)
        return;
    const qint64 pid = proc->processId();
    if (pid > 0)
        ::kill(-static_cast<pid_t>(pid), sig);
}

void Backend::stopGame() {
    if (!m_gameProc)
        return;
    m_stopRequested = true;
    appendLog(tr("\nStopping game…\n"));
    const QString gid = m_runningGid;
    killProcessGroup(m_gameProc, SIGTERM);
    QPointer<QProcess> target(m_gameProc);
    QTimer::singleShot(3000, this, [this, target, gid] {
        if (!target)
            return;
        if (m_gameProc == target.data() && target->state() != QProcess::NotRunning) {
            killProcessGroup(target.data(), SIGKILL);
            if (!gid.isEmpty())
                runCoreJson({"kill-strays", gid}, nullptr);
        }
    });
}

QString Backend::logDirectory() const {
    return m_logDir;
}

QString Backend::logPathFor(const QString &gid) const {
    static const QRegularExpression kUnsafeChars("[^A-Za-z0-9._-]+");
    QString safe = gid;
    safe.replace(kUnsafeChars, "-");
    if (safe.isEmpty() || safe == "." || safe == "..")
        safe = "game";
    return logDirectory() + "/" + safe + ".log";
}

QString Backend::readLogFor(const QString &gid) const {
    if (gid.isEmpty())
        return {};
    QFile f(logPathFor(gid));
    if (!f.exists() || !f.open(QIODevice::ReadOnly))
        return {};
    const qint64 size = f.size();
    if (size > 120000)
        f.seek(size - 120000);
    return QString::fromUtf8(f.readAll());
}

void Backend::closeActiveLogFile() {
    if (m_activeLogFile.isOpen()) {
        m_activeLogFile.flush();
        m_activeLogFile.close();
    }
    m_activeLogGid.clear();
    m_activeLogPath.clear();
    m_activeLogSize = 0;
}

void Backend::writeLogFor(const QString &gid, const QString &text, bool append) {
    if (m_demoMode || gid.isEmpty())
        return;
    const QByteArray bytes = text.toUtf8();
    if (append && bytes.isEmpty())
        return;
    const QString dir = logDirectory();
    if (m_ensuredLogDir != dir) {
        QDir().mkpath(dir);
        m_ensuredLogDir = dir;
    }
    constexpr qint64 kMax = 1024 * 1024;
    if (!append) {
        if (m_activeLogGid == gid)
            closeActiveLogFile();
        const QString path = logPathFor(gid);
        QFile f(path);
        if (f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
            if (!bytes.isEmpty())
                f.write(bytes);
            f.close();
        }
        return;
    }
    if (m_activeLogFile.isOpen() && m_activeLogGid == gid) {
        if (m_activeLogSize + bytes.size() > kMax) {
            const QString path = m_activeLogPath;
            m_activeLogFile.close();
            const QString old = path + ".1";
            QFile::remove(old);
            QFile::rename(path, old);
            m_activeLogSize = 0;
            if (!m_activeLogFile.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
                closeActiveLogFile();
                return;
            }
        }
        m_activeLogFile.write(bytes);
        m_activeLogFile.flush();
        m_activeLogSize += bytes.size();
        return;
    }
    closeActiveLogFile();
    const QString path = logPathFor(gid);
    const QFileInfo fi(path);
    const bool exists = fi.exists();
    qint64 curSize = exists ? fi.size() : 0;
    QIODevice::OpenMode mode = QIODevice::WriteOnly | QIODevice::Truncate;
    if (exists && curSize + bytes.size() > kMax) {
        const QString old = path + ".1";
        QFile::remove(old);
        QFile::rename(path, old);
        curSize = 0;
    } else if (exists && curSize <= kMax) {
        mode = QIODevice::WriteOnly | QIODevice::Append;
    }
    m_activeLogFile.setFileName(path);
    if (!m_activeLogFile.open(mode)) {
        closeActiveLogFile();
        return;
    }
    m_activeLogGid = gid;
    m_activeLogPath = path;
    m_activeLogSize = (mode & QIODevice::Append) ? curSize : 0;
    m_activeLogFile.write(bytes);
    m_activeLogFile.flush();
    m_activeLogSize += bytes.size();
}

void Backend::appendLog(const QString &text, bool immediate, const QString &logGid) {
    QString target = logGid;
    if (target.isEmpty())
        target = m_runningGid.isEmpty() ? m_selectedGid : m_runningGid;
    if (!target.isEmpty())
        writeLogFor(target, text, true);
    const bool isSelected = target.isEmpty() || target == m_selectedGid || m_demoMode;
    if (!isSelected)
        return;
    if (!m_previewActive && !m_demoMode && !target.isEmpty()) {
        m_logDirty = true;
        m_logText.clear();
        return;
    }
    if (!m_logDirty || m_demoMode || target.isEmpty()) {
        m_logText.append(text);
        if (m_logText.size() > 120000)
            m_logText = m_logText.right(80000);
    }
    if (immediate) {
        m_logFlushTimer.stop();
        emit logChanged();
    } else if (!m_logFlushTimer.isActive()) {
        m_logFlushTimer.start();
    }
}

void Backend::clearLog() {
    m_logFlushTimer.stop();
    if (!m_selectedGid.isEmpty())
        writeLogFor(m_selectedGid, QString(), false);
    const bool hadContent = !m_logText.isEmpty() || m_logDirty;
    m_logText.clear();
    m_logDirty = false;
    if (hadContent)
        emit logChanged();
}

void Backend::setStatus(const QString &text) {
    if (m_statusText == text)
        return;
    m_statusText = text;
    emit statusChanged();
}

void Backend::copyCommand() {
    if (!m_previewDirty && !m_commandPreview.isEmpty()) {
        if (auto *cb = QGuiApplication::clipboard())
            cb->setText(m_commandPreview);
        showToast(tr("Launch command copied to clipboard."));
        return;
    }
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return;
    const QString gid = m_selectedGid;
    runCoreJson({"command", gid, "--mode", "normal"}, [this, gid](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok || gid != m_selectedGid)
            return;
        m_previewDirty = false;
        const QString cmd = obj.value("command").toString();
        if (cmd != m_commandPreview) {
            m_commandPreview = cmd;
            emit previewChanged();
        }
        if (!cmd.isEmpty()) {
            if (auto *cb = QGuiApplication::clipboard())
                cb->setText(cmd);
            showToast(tr("Launch command copied to clipboard."));
        }
    });
}

void Backend::openGameFolder() {
    if (m_selectedGid.isEmpty())
        return;
    const QString p = m_games.value(m_selectedGid).toObject().value("path").toString();
    const QFileInfo fi(p);
    const QString dir = fi.isDir() ? fi.absoluteFilePath() : fi.absolutePath();
    if (!dir.isEmpty() && QDir(dir).exists())
        QDesktopServices::openUrl(QUrl::fromLocalFile(dir));
}

QString Backend::resolvePrefixPath(const QJsonObject &game, const QString &gid) const {
    QString cfgPrefix = m_settings.value("prefix").toString().trimmed();
    if (!cfgPrefix.isEmpty()) {
        if (cfgPrefix == "~")
            cfgPrefix = QDir::homePath();
        else if (cfgPrefix.startsWith("~/"))
            cfgPrefix = QDir::homePath() + cfgPrefix.mid(1);
        return QDir::cleanPath(cfgPrefix);
    }
    const QString mode = game.value("prefix_mode").toString("shared");
    const QString base = m_repoRoot.isEmpty()
                             ? QDir::homePath() + "/.local/share/migaki/prefixes"
                             : m_repoRoot + "/runtime/prefixes";
    if (mode != "game")
        return base + "/default";
    QString safeGid = gid.trimmed();
    static const QRegularExpression badChars(QStringLiteral("[^A-Za-z0-9._-]+"));
    static const QRegularExpression pathSafeRe(QStringLiteral("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"));
    if (safeGid.isEmpty() || !pathSafeRe.match(safeGid).hasMatch() || safeGid.contains(QStringLiteral(".."))) {
        safeGid.replace(badChars, QStringLiteral("-"));
        while (safeGid.startsWith('.') || safeGid.startsWith('-'))
            safeGid.remove(0, 1);
        while (safeGid.endsWith('.') || safeGid.endsWith('-'))
            safeGid.chop(1);
        safeGid.replace(QStringLiteral(".."), QStringLiteral("."));
    }
    if (safeGid.isEmpty() || safeGid == QStringLiteral(".") || safeGid == QStringLiteral(".."))
        safeGid = QStringLiteral("game");
    if (safeGid.compare(QStringLiteral("default"), Qt::CaseInsensitive) == 0)
        safeGid = QStringLiteral("game-default");
    const QString gidPath = base + "/" + safeGid;
    if (QDir(gidPath).exists())
        return gidPath;
    // Preserve legacy isolated prefixes named after slug(basename(exe)).
    QString exeBase = QFileInfo(game.value("path").toString()).fileName();
    if (exeBase.endsWith(QStringLiteral(".exe"), Qt::CaseInsensitive))
        exeBase.chop(4);
    static const QRegularExpression nonAlnum(QStringLiteral("[^a-z0-9]+"));
    const QString exeSlug = exeBase.toLower().replace(nonAlnum, QStringLiteral("-")).trimmed();
    QString cleanSlug = exeSlug;
    while (cleanSlug.startsWith('-')) cleanSlug.remove(0, 1);
    while (cleanSlug.endsWith('-')) cleanSlug.chop(1);
    if (!cleanSlug.isEmpty() && cleanSlug != QStringLiteral("default")) {
        const QString legacyPath = base + "/" + cleanSlug;
        if (QDir(legacyPath).exists())
            return legacyPath;
    }
    return gidPath;
}

void Backend::openPrefixFolder() {
    if (m_selectedGid.isEmpty())
        return;
    const QJsonObject g = m_games.value(m_selectedGid).toObject();
    const QString prefix = resolvePrefixPath(g, m_selectedGid);
    QDir().mkpath(prefix);
    QDesktopServices::openUrl(QUrl::fromLocalFile(prefix));
}

void Backend::refreshGpus() {
    showToast(tr("Refreshing GPUs…"));
    runCoreJson({"gpus", "--json", "--refresh"}, [this](const QJsonObject &obj, bool ok, const QString &) {
        if (!ok) {
            showToast(tr("Could not probe Vulkan GPUs."), true);
            return;
        }
        QStringList list;
        for (const auto &v : obj.value("gpus").toArray())
            list.append(v.toString());
        if (!list.isEmpty()) {
            m_gpus = list;
            emit systemChanged();
            showToast(tr("Found %Ln GPU(s).", "", std::max<int>(0, list.size() - 1)));
        }
    });
}

bool Backend::saveSetting(const QString &key, const QVariant &value) {
    if (key == "prefix" || key == "shader_dir" || key == "layer_dir" || key == "install_dir") {
        const QString dir = value.toString().trimmed();
        if (!dir.isEmpty() && !QDir(dir).exists()) {
            showToast(tr("Directory does not exist."), true);
            emit settingsChanged();
            return false;
        }
    }
    if (!writeConfigValue(key, value, true)) {
        emit settingsChanged();
        return false;
    }
    emit settingsChanged();
    showToast(tr("Settings saved."));
    return true;
}

void Backend::runDoctor(bool liveTest) {
    if (m_doctorProc)
        return;
    m_doctorRows.clear();
    if (m_demoMode) {
        m_doctorRows = {
            QVariantMap{{"status", "ok"}, {"text", "layer manifest: /usr/share/vulkan/implicit_layer.d/vkBasalt.json"}},
            QVariantMap{{"status", "ok"}, {"text", "shaders (10 variants + 3 Clear presets)"}},
            QVariantMap{{"status", "ok"}, {"text", "umu-run + Proton-CachyOS Latest (new WoW64)"}},
            QVariantMap{{"status", "ok"}, {"text", "rpgmaker-linux 1.1.9"}},
            QVariantMap{{"status", "ok"}, {"text", "gamescope (CuNNy 4x12 / 4x16 / 4x24 / 8x32)"}},
        };
        emit doctorChanged();
        return;
    }
    const QString script = m_repoRoot + "/scripts/migaki-doctor.sh";
    if (!QFileInfo::exists(script)) {
        m_doctorRows.append(QVariantMap{{"status", "fail"}, {"text", tr("migaki-doctor.sh not found.")}});
        emit doctorChanged();
        return;
    }
    auto *proc = new QProcess(this);
    proc->setProcessEnvironment(coreEnv());
    proc->setProcessChannelMode(QProcess::MergedChannels);
    m_doctorProc = proc;
    emit doctorChanged();

    connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
        if (proc != m_doctorProc)
            return;
        m_doctorRows.append(QVariantMap{{"status", "fail"}, {"text", proc->errorString()}});
        m_doctorProc = nullptr;
        emit doctorChanged();
        proc->deleteLater();
    });
    connect(proc, &QProcess::finished, this, [this, proc](int, QProcess::ExitStatus) {
        const QString out = QString::fromUtf8(proc->readAllStandardOutput());
        for (const QString &raw : out.split('\n')) {
            const QString line = raw.trimmed();
            if (line.isEmpty())
                continue;
            QString st = "note";
            QString txt = line;
            if (line.startsWith("ok:")) {
                st = "ok";
                txt = line.mid(3).trimmed();
            } else if (line.startsWith("FAIL:")) {
                st = "fail";
                txt = line.mid(5).trimmed();
            } else if (line.startsWith("skip:")) {
                st = "skip";
                txt = line.mid(5).trimmed();
            } else if (line.startsWith("note:")) {
                st = "note";
                txt = line.mid(5).trimmed();
            }
            m_doctorRows.append(QVariantMap{{"status", st}, {"text", txt}});
        }
        m_doctorProc = nullptr;
        emit doctorChanged();
        proc->deleteLater();
    });
    proc->start("bash", {script, "--from-gui", liveTest ? "--live" : "--no-live"});
}

void Backend::relocateSelected() {
    if (!m_picker || m_selectedGid.isEmpty())
        return;
    const QString runner = m_games.value(m_selectedGid).toObject().value("runner").toString("proton");
    if (runner == "rpgmaker") {
        m_picker->pickDirectory(tr("Select RPG Maker game folder"), lastBrowseDir(),
                                [this](const QString &picked) {
                                    if (!picked.isEmpty()) {
                                        rememberBrowseDir(picked);
                                        if (updateField("path", picked))
                                            showToast(tr("Path updated."));
                                    }
                                });
    } else {
        const QStringList pats = runner == "proton" ? QStringList{"*.exe", "*.EXE"} : QStringList{};
        m_picker->pickFile(tr("Select game executable"), lastBrowseDir(),
                           tr("Game executables"), pats,
                           [this](const QString &picked) {
                               if (!picked.isEmpty()) {
                                   rememberBrowseDir(picked);
                                   if (updateField("path", picked))
                                       showToast(tr("Path updated."));
                               }
                           });
    }
}

void Backend::fixRpgPackage() {
    if (m_selectedGid.isEmpty())
        return;
    const QString gid = m_selectedGid;
    const QString path = m_games.value(gid).toObject().value("path").toString();
    runCoreJson({"rpgmaker-fix-pkg", "--gid", gid, "--path", path},
                [this, gid](const QJsonObject &obj, bool ok, const QString &err) {
                    if (!ok || !obj.value("ok").toBool(true)) {
                        const QString reason = localizedCoreMessage(
                            obj.value("message").toString(err));
                        showToast(reason.isEmpty()
                                      ? tr("Could not repair package.json.")
                                      : tr("Could not repair package.json: %1").arg(reason),
                                  true);
                        return;
                    }
                    if (gid == m_selectedGid)
                        refreshSelectedToolsInternal(true);
                    showToast(tr("package.json repaired."));
                });
}

void Backend::copyLog() {
    if (auto *cb = QGuiApplication::clipboard())
        cb->setText(logText());
    showToast(tr("Log copied."));
}

void Backend::openLogFolder() {
    QDir().mkpath(logDirectory());
    QDesktopServices::openUrl(QUrl::fromLocalFile(logDirectory()));
}

void Backend::browseSettingDir(const QString &key) {
    if (!m_picker)
        return;
    m_picker->pickDirectory(tr("Select directory"), lastBrowseDir(),
                            [this, key](const QString &picked) {
                                if (!picked.isEmpty()) {
                                    rememberBrowseDir(picked);
                                    saveSetting(key, picked);
                                }
                            });
}

void Backend::openConfigFolder() {
    QDir().mkpath(m_configDir);
    QDesktopServices::openUrl(QUrl::fromLocalFile(m_configDir));
}

void Backend::openCacheFolder() {
    const bool defaultConfig = (m_configDir == QDir::homePath() + "/.config/migaki");
    const QString dir = defaultConfig ? QDir::homePath() + "/.cache/migaki" : m_configDir + "/cache";
    QDir().mkpath(dir);
    QDesktopServices::openUrl(QUrl::fromLocalFile(dir));
}

QString Backend::localizedCoreMessage(const QString &message) {
    if (message.isEmpty())
        return message;
    const QByteArray src = message.toUtf8();
    const QString exact = QCoreApplication::translate("Backend", src.constData());
    if (!exact.isEmpty() && exact != message)
        return exact;
    return message;
}

QString Backend::localizedModeLabel(const QString &mode) {
    if (mode.isEmpty())
        return mode;
    const QByteArray wholeSrc = mode.toUtf8();
    const QString wholeTranslated = QCoreApplication::translate("Backend", wholeSrc.constData());
    if (!wholeTranslated.isEmpty() && wholeTranslated != mode)
        return wholeTranslated;
    const QStringList parts = mode.split(QStringLiteral(" + "));
    QStringList rendered;
    static const QRegularExpression upscaleRe(QStringLiteral(R"(^2x upscale \((.+)\)$)"));
    static const QRegularExpression shadersRe(QStringLiteral(R"(^shaders (.+)$)"));
    for (const QString &part : parts) {
        QString translated;
        const auto um = upscaleRe.match(part);
        if (um.hasMatch()) {
            translated = QCoreApplication::translate("Backend", "2x upscale (%1)")
                             .arg(um.captured(1));
        } else {
            const auto sm = shadersRe.match(part);
            if (sm.hasMatch()) {
                translated = QCoreApplication::translate("Backend", "shaders %1")
                                 .arg(sm.captured(1));
            } else {
                const QByteArray src = part.toUtf8();
                translated = QCoreApplication::translate("Backend", src.constData());
            }
        }
        rendered.append(translated.isEmpty() ? part : translated);
    }
    return rendered.join(QStringLiteral(" + "));
}

void Backend::showToast(const QString &message, bool isError) {
    const QString local = localizedCoreMessage(message);
    m_toastMessage = local;
    m_toastIsError = isError;
    emit toastChanged();
    m_toastTimer.start();
}

void Backend::dismissToast() {
    if (m_toastMessage.isEmpty())
        return;
    m_toastMessage.clear();
    m_toastIsError = false;
    emit toastChanged();
}

void Backend::loadDemoData() {
    m_demoMode = true;
    m_gamescopeInstalled = true;
    m_gpus = {
        "auto (discrete GPU preferred)",
        "AMD Radeon RX 7800 XT (RADV NAVI32)",
        "AMD Radeon Graphics (RADV RAPHAEL)",
    };
    m_protons = {
        QVariantMap{{"label", "umu-managed (UMU-Proton)"}, {"value", ""}, {"wow64", true}},
        QVariantMap{{"label", "Proton-CachyOS Latest"}, {"value", "/home/demo/.local/share/Steam/compatibilitytools.d/Proton-CachyOS Latest"}, {"wow64", true}},
    };

    m_games = QJsonObject{};
    QJsonObject rpg;
    rpg.insert("name", "Village Chronicle MV");
    rpg.insert("runner", "rpgmaker");
    rpg.insert("path", "/home/demo/Games/VillageChronicle");
    rpg.insert("variant", "L");
    rpg.insert("fps", "off");
    rpg.insert("hud", "0");
    rpg.insert("gpu", "auto (discrete GPU preferred)");
    rpg.insert("shaders", "1");
    rpg.insert("upscale", "0");
    m_games.insert("village-chronicle-mv", rpg);

    QJsonObject rp;
    rp.insert("name", "Sakura Sky — Ren'Py Edition");
    rp.insert("runner", "native");
    rp.insert("path", "/home/demo/Games/SakuraSky/SakuraSky.sh");
    rp.insert("variant", "Soft_L");
    rp.insert("fps", "off");
    rp.insert("hud", "0");
    rp.insert("gpu", "auto (discrete GPU preferred)");
    rp.insert("shaders", "1");
    rp.insert("upscale", "0");
    rp.insert("gl_mode", "zink");
    m_games.insert("sakura-sky", rp);

    QJsonObject vn;
    vn.insert("name", "White Album Tale (KiriKiri)");
    vn.insert("runner", "proton");
    vn.insert("path", "/home/demo/Games/WhiteAlbum/Game.exe");
    vn.insert("variant", "M");
    vn.insert("fps", "off");
    vn.insert("hud", "0");
    vn.insert("gpu", "auto (discrete GPU preferred)");
    vn.insert("prefix_mode", "shared");
    vn.insert("lang", "ja_JP.UTF-8");
    vn.insert("wow64", "1");
    vn.insert("wayland", "0");
    vn.insert("shaders", "0");
    vn.insert("upscale", "1");
    QJsonObject vnCat = defaultCatalogObj();
    vnCat.insert("dev_status", "ongoing");
    vnCat.insert("user_status", "waiting_update");
    vnCat.insert("installed_version", "v0.8.2");
    vnCat.insert("latest_version", "v0.9.1");
    vnCat.insert("rating", 5);
    vnCat.insert("favorite", "1");
    vnCat.insert("developer", "Atelier Snow");
    vnCat.insert("tags", QJsonArray{"Mystery", "Drama", "Japanese"});
    vnCat.insert("notes", "Route A completed. Waiting for Chapter 4 update.");
    vnCat.insert("release_date", "2024-03-10");
    vnCat.insert("updated_date", "2026-12-20");
    vnCat.insert("synopsis", "A winter visual novel set in a quiet coastal town.");
    vnCat.insert("added_at", "2026-11-15T12:00:00Z");
    vnCat.insert("sources", QJsonArray{
        QJsonObject{{"provider", "f95zone"}, {"id", "2013"}, {"url", "https://f95zone.to/threads/2013/"},
                    {"title", "White Album Tale"}, {"version", "v0.9.1"}, {"dev_status", "ongoing"}},
        QJsonObject{{"provider", "vndb"}, {"id", "v17"}, {"url", "https://vndb.org/v17"},
                    {"title", "White Album Tale"}, {"version", ""}, {"dev_status", "ongoing"}},
    });
    vn.insert("catalog", vnCat);
    m_games.insert("white-album-tale", vn);

    m_savesState = QVariantMap{
        {"ok", true},
        {"total_files", 6},
        {"total_bytes", 184320},
        {"primary_dir", "/home/demo/Games/WhiteAlbum/save"},
        {"save_path", ""},
        {"locations", QVariantList{
            QVariantMap{{"id", "in-generic-0"}, {"kind", "generic"}, {"path", "/home/demo/Games/WhiteAlbum/save"}, {"count", 6}, {"bytes", 184320}},
        }},
        {"snapshots", QVariantList{
            QVariantMap{{"id", "20261229-120000-before-ch4.zip"}, {"label", "before-ch4"}, {"kind", "manual"}, {"created_at", "2026-12-29T12:00:00Z"}, {"total_files", 6}, {"total_bytes", 184320}},
        }},
    };
    m_prefixInfo = QVariantMap{
        {"ok", true},
        {"path", "/home/demo/.local/share/migaki/prefixes/default"},
        {"mode", "shared"},
        {"exists", true},
        {"size_bytes", 429496729LL},
        {"umu_available", true},
        {"winetricks_available", true},
        {"can_reset", false},
        {"presets", QVariantList{
            QVariantMap{{"id", "cjkfonts"}, {"label", "CJK Fonts"}, {"verbs", QStringList{"cjkfonts"}}},
            QVariantMap{{"id", "vcrun2022"}, {"label", "Visual C++ 2022"}, {"verbs", QStringList{"vcrun2022"}}},
            QVariantMap{{"id", "d3dx9"}, {"label", "DirectX 9 / D3DX"}, {"verbs", QStringList{"d3dx9"}}},
            QVariantMap{{"id", "media_codecs"}, {"label", "Media Codecs (LAV + Quartz)"}, {"verbs", QStringList{"lavfilters", "quartz"}}},
        }},
    };

    QJsonObject arch;
    arch.insert("name", "Crimson Manor (Completed)");
    arch.insert("runner", "rpgmaker");
    arch.insert("path", "");
    arch.insert("variant", "L");
    arch.insert("fps", "off");
    arch.insert("shaders", "1");
    arch.insert("upscale", "0");
    QJsonObject archCat = defaultCatalogObj();
    archCat.insert("archived", "1");
    archCat.insert("dev_status", "completed");
    archCat.insert("user_status", "completed");
    archCat.insert("installed_version", "v1.4");
    archCat.insert("latest_version", "v1.4");
    archCat.insert("rating", 4);
    archCat.insert("developer", "Circle Crimson");
    archCat.insert("tags", QJsonArray{"RPG", "Mystery"});
    archCat.insert("notes", "True ending unlocked. Uninstalled to free disk space.");
    archCat.insert("added_at", "2026-10-02T18:30:00Z");
    archCat.insert("sources", QJsonArray{
        QJsonObject{{"provider", "dlsite"}, {"id", "RJ01014447"},
                    {"url", "https://www.dlsite.com/maniax/work/=/product_id/RJ01014447.html"},
                    {"title", "Crimson Manor"}, {"version", "v1.4"}, {"dev_status", "completed"}},
    });
    arch.insert("catalog", archCat);
    m_games.insert("crimson-manor", arch);

    QJsonObject rpgCat = defaultCatalogObj();
    rpgCat.insert("dev_status", "ongoing");
    rpgCat.insert("user_status", "playing");
    rpgCat.insert("installed_version", "v1.1");
    rpgCat.insert("rating", 4);
    rpgCat.insert("developer", "Village Studio");
    rpgCat.insert("tags", QJsonArray{"RPG Maker", "Fantasy"});
    rpgCat.insert("added_at", "2026-12-01T10:00:00Z");
    rpg.insert("catalog", rpgCat);
    m_games.insert("village-chronicle-mv", rpg);

    m_upscaleProfiles.insert("village-chronicle-mv", QVariantMap{
        {"filter", "cunny"}, {"render", "960x540"}, {"render_set", false},
        {"output", "1920x1080"}, {"verdict", "exact"},
        {"observed_input", "960x540"}, {"observed_cnn", "1920x1080"},
        {"note", "Output matches 1920x1080"}, {"gamescope_installed", true},
    });
    m_upscaleProfiles.insert("white-album-tale", QVariantMap{
        {"filter", "cunny-4x24"}, {"render", "960x540"}, {"render_set", false},
        {"output", "1920x1080"}, {"verdict", "exact"},
        {"observed_input", "960x540"}, {"observed_cnn", "1920x1080"},
        {"note", "Output matches 1920x1080"}, {"gamescope_installed", true},
    });

    m_selectedGid = "village-chronicle-mv";
    m_selectedTools = QVariantMap{
        {"gid", "village-chronicle-mv"},
        {"detect", QVariantMap{
            {"engine", "rpgmaker-mv"}, {"runner", "rpgmaker"}, {"confidence", "high"},
            {"detail", "RPG Maker MV"}, {"supports_rpgmaker_tools", true}, {"supports_renpy_tools", false},
        }},
        {"rpgmaker", QVariantMap{
            {"supported", true},
            {"engine_variant", "MV"},
            {"js_dir", "/home/demo/Games/VillageChronicle/www/js"},
            {"package_issues", QStringList{"Missing 'name' field in package.json"}},
            {"package_fixed", false},
            {"plugins", QVariantMap{
                {"hide_textbox", QVariantMap{{"active", true}, {"name", "Migaki_HideTextbox"}}},
                {"no_alt_skip", QVariantMap{{"active", true}, {"name", "Migaki_NoAltSkip"}}},
                {"save_slots_100", QVariantMap{{"active", false}, {"name", "Migaki_SaveSlots100"}}},
                {"live_editor", QVariantMap{{"active", true}, {"name", "Migaki_LiveEditor"}}},
            }},
            {"decrypter", QVariantMap{
                {"supported", true},
                {"engine_variant", "MV"},
                {"game_root", "/home/demo/Games/VillageChronicle"},
                {"output_subdir", "migaki_decrypted"},
                {"output_dir", "/home/demo/Games/VillageChronicle/migaki_decrypted"},
                {"output_exists", false},
                {"encryption_key", "d41d8cd98f00b204e9800998ecf8427e"},
                {"key_source", "system_json"},
                {"image_count", 84},
                {"audio_count", 16},
                {"total_count", 100},
                {"folders", QVariantList{
                    QVariantMap{{"path", "img/pictures"}, {"category", "img"}, {"image_count", 42}, {"audio_count", 0}, {"total_count", 42}},
                    QVariantMap{{"path", "img/faces"}, {"category", "img"}, {"image_count", 18}, {"audio_count", 0}, {"total_count", 18}},
                    QVariantMap{{"path", "img/characters"}, {"category", "img"}, {"image_count", 14}, {"audio_count", 0}, {"total_count", 14}},
                    QVariantMap{{"path", "img/enemies"}, {"category", "img"}, {"image_count", 10}, {"audio_count", 0}, {"total_count", 10}},
                    QVariantMap{{"path", "audio/bgm"}, {"category", "audio"}, {"image_count", 0}, {"audio_count", 16}, {"total_count", 16}},
                }},
            }},
        }},
        {"renpy", QVariantMap{{"supported", false}}},
    };
    if (m_rpgEditor)
        m_rpgEditor->loadDemoState();
    if (m_memoryScanner)
        m_memoryScanner->loadDemoData();
    syncGamesModel();
    m_selectedGameCache = buildSelectedGameMap();
    emit systemChanged();
    emit selectionChanged();
    emit toolsChanged();
    refreshPreview();
}

int Backend::runSelfTest(const QString &repoRoot, bool verbose) {
    const QString root = repoRoot.isEmpty() ? resolveRepoRoot() : repoRoot;
    if (verbose) {
        printf("MIGAKI_ROOT=%s\n", qPrintable(root));
        printf("OMARCHY_THEME=%s\n", qPrintable(QDir::homePath() + "/.local/state/omarchy/current/theme/colors.toml"));
    }
    if (root.isEmpty() || !QFileInfo::exists(root + "/core/__main__.py")) {
        fprintf(stderr, "self-test failed: core/__main__.py not found under '%s'\n", qPrintable(root));
        return 1;
    }
    QProcess py;
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    env.insert("PYTHONPATH", root);
    py.setProcessEnvironment(env);
    py.start("python3", {"-m", "core", "variants"});
    if (!py.waitForFinished(10000) || py.exitCode() != 0) {
        fprintf(stderr, "self-test failed: python3 -m core variants failed: %s\n",
                py.readAllStandardError().constData());
        return 1;
    }
    const auto doc = QJsonDocument::fromJson(py.readAllStandardOutput());
    if (!doc.isObject() || doc.object().value("variants").toArray().isEmpty()) {
        fprintf(stderr, "self-test failed: empty variant catalog\n");
        return 1;
    }
    if (verbose) {
        printf("VARIANTS=%lld\n", static_cast<long long>(doc.object().value("variants").toArray().size()));
        printf("SELF_TEST=OK\n");
    }
    return 0;
}

// =========================================================================
// Catalog & Metadata Providers (E1–E5)
// =========================================================================

int Backend::activeFilterCount() const {
    int n = 0;
    if (m_availabilityFilter != "all") ++n;
    if (m_userStatusFilter != "all") ++n;
    if (m_devStatusFilter != "all") ++n;
    if (m_runnerFilter != "all") ++n;
    if (!m_tagFilter.isEmpty()) ++n;
    if (m_favoriteOnly) ++n;
    if (m_updatesOnly) ++n;
    return n;
}

void Backend::setAvailabilityFilter(const QString &filter) {
    const QString norm = (filter == "installed" || filter == "archived") ? filter : QStringLiteral("all");
    if (m_availabilityFilter == norm)
        return;
    m_availabilityFilter = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setUserStatusFilter(const QString &status) {
    const QString norm = status.trimmed().isEmpty() ? QStringLiteral("all") : status.trimmed();
    if (m_userStatusFilter == norm)
        return;
    m_userStatusFilter = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setDevStatusFilter(const QString &status) {
    const QString norm = status.trimmed().isEmpty() ? QStringLiteral("all") : status.trimmed();
    if (m_devStatusFilter == norm)
        return;
    m_devStatusFilter = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setFavoriteOnly(bool enabled) {
    if (m_favoriteOnly == enabled)
        return;
    m_favoriteOnly = enabled;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setUpdatesOnly(bool enabled) {
    if (m_updatesOnly == enabled)
        return;
    m_updatesOnly = enabled;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setSortBy(const QString &sort) {
    static const QStringList valid{"name", "user_status", "rating", "updates", "recent"};
    const QString norm = valid.contains(sort) ? sort : QStringLiteral("name");
    if (m_sortBy == norm)
        return;
    m_sortBy = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::clearCatalogFilters() {
    const bool changed = (!m_searchQuery.isEmpty() || activeFilterCount() > 0);
    if (!changed)
        return;
    m_searchQuery.clear();
    m_availabilityFilter = QStringLiteral("all");
    m_userStatusFilter = QStringLiteral("all");
    m_devStatusFilter = QStringLiteral("all");
    m_runnerFilter = QStringLiteral("all");
    m_tagFilter.clear();
    m_favoriteOnly = false;
    m_updatesOnly = false;
    emit searchChanged();
    emit catalogFilterChanged();
    syncGamesModel();
}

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

bool Backend::markInstalledVersionCurrent() {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QJsonObject cat = m_games.value(m_selectedGid).toObject().value("catalog").toObject();
    const QString lat = cat.value("latest_version").toString().trimmed();
    const QString dlDate = dlsitePendingUpdateDate(cat);
    if (lat.isEmpty() && dlDate.isEmpty())
        return false;
    QVariantMap updates;
    if (!lat.isEmpty())
        updates.insert("installed_version", lat);
    if (!dlDate.isEmpty()) {
        updates.insert("updated_date", dlDate);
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
        updates.insert("sources", nextSources.toVariantList());
    }
    updates.insert("ignored_version", QString());
    if (!updateCatalogFields(updates))
        return false;
    showToast(tr("Marked version %1 as installed.").arg(!lat.isEmpty() ? lat : dlDate));
    return true;
}

bool Backend::ignoreLatestUpdate() {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QJsonObject cat = m_games.value(m_selectedGid).toObject().value("catalog").toObject();
    const QString inst = cat.value("installed_version").toString().trimmed();
    const QString lat = cat.value("latest_version").toString().trimmed();
    const QString ign = cat.value("ignored_version").toString().trimmed();
    const bool semDiff = catalogVersionsDiffer(inst, lat, ign);
    const QString dlDate = dlsitePendingUpdateDate(cat);
    if (!semDiff && dlDate.isEmpty())
        return false;
    QVariantMap updates;
    if (semDiff) {
        updates.insert("ignored_version", lat);
    } else if (ign.isEmpty() || ign.startsWith(QStringLiteral("dlsite-date:"), Qt::CaseInsensitive)) {
        // Keep dlsite-date:<iso> when no semantic version is ignored so the UI row stays visible.
        // Never overwrite an already-ignored semantic version (prevents dual-provider ping-pong).
        updates.insert("ignored_version", QStringLiteral("dlsite-date:") + dlDate);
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
        updates.insert("sources", nextSources.toVariantList());
    }
    if (!updateCatalogFields(updates))
        return false;
    showToast(tr("Update ignored."));
    return true;
}

bool Backend::clearIgnoredUpdate() {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QJsonObject cat = m_games.value(m_selectedGid).toObject().value("catalog").toObject();
    QVariantMap updates;
    updates.insert("ignored_version", QString());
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
        updates.insert("sources", nextSources.toVariantList());
    return updateCatalogFields(updates);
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
    const QJsonObject oldCat = m_games.value(m_selectedGid).toObject().value("catalog").toObject();
    QVariantList sources = oldCat.value("sources").toArray().toVariantList();
    // Deduplicate by provider+id or url
    for (int i = 0; i < sources.size(); ++i) {
        const QVariantMap m = sources.at(i).toMap();
        if (m.value("provider").toString() == prov
            && (( !srcId.isEmpty() && m.value("id").toString() == srcId)
                || (!url.isEmpty() && m.value("url").toString() == url))) {
            QVariantMap updated = m;
            if (!title.isEmpty()) updated.insert("title", title);
            if (!version.isEmpty()) updated.insert("version", version);
            if (!devStatus.isEmpty()) updated.insert("dev_status", devStatus);
            updated.insert("synced_at", utcNowIso());
            sources[i] = updated;
            return updateCatalogField("sources", sources);
        }
    }
    QVariantMap src;
    src.insert("provider", prov);
    src.insert("id", srcId);
    src.insert("url", url);
    src.insert("title", title.trimmed());
    src.insert("version", version.trimmed());
    src.insert("dev_status", devStatus.trimmed().isEmpty() ? QStringLiteral("unknown") : devStatus.trimmed());
    src.insert("synced_at", utcNowIso());
    src.insert("extra", QVariantMap{});
    sources.append(src);
    const bool ok = updateCatalogField("sources", sources);
    if (ok)
        showToast(tr("Source linked."));
    return ok;
}

bool Backend::removeCatalogSource(int index) {
    if (m_selectedGid.isEmpty() || !m_games.contains(m_selectedGid))
        return false;
    const QJsonObject oldCat = m_games.value(m_selectedGid).toObject().value("catalog").toObject();
    QVariantList sources = oldCat.value("sources").toArray().toVariantList();
    if (index < 0 || index >= sources.size())
        return false;
    sources.removeAt(index);
    return updateCatalogField("sources", sources);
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

void Backend::setRunnerFilter(const QString &runner) {
    const QString norm = (runner == "proton" || runner == "rpgmaker" || runner == "native")
                             ? runner
                             : QStringLiteral("all");
    if (m_runnerFilter == norm)
        return;
    m_runnerFilter = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setTagFilter(const QString &tag) {
    const QString norm = tag.trimmed();
    if (m_tagFilter.compare(norm, Qt::CaseInsensitive) == 0)
        return;
    m_tagFilter = norm;
    emit catalogFilterChanged();
    syncGamesModel();
}

void Backend::setAutoCheckUpdates(bool enabled) {
    if (m_autoCheckUpdates == enabled)
        return;
    if (!writeConfigValue("auto_check_updates", enabled)) {
        emit settingsChanged();
        return;
    }
    m_autoCheckUpdates = enabled;
    emit settingsChanged();
}

bool Backend::setGamescopeArgs(const QString &args) {
    return updateField(QStringLiteral("gamescope_args"), args.trimmed());
}

void Backend::setBatchMode(bool enabled) {
    if (m_batchMode == enabled)
        return;
    m_batchMode = enabled;
    if (!enabled)
        m_batchSelectedGids.clear();
    emit batchChanged();
    syncGamesModel();
}

void Backend::toggleBatchSelect(const QString &gid) {
    if (gid.isEmpty() || !m_games.contains(gid))
        return;
    if (m_batchSelectedGids.contains(gid))
        m_batchSelectedGids.remove(gid);
    else
        m_batchSelectedGids.insert(gid);
    emit batchChanged();
    syncGamesModel();
}

void Backend::selectAllFiltered() {
    if (!m_batchMode)
        m_batchMode = true;
    const int n = m_gamesModel->count();
    for (int i = 0; i < n; ++i) {
        const QString gid = m_gamesModel->gidAt(i);
        if (!gid.isEmpty())
            m_batchSelectedGids.insert(gid);
    }
    emit batchChanged();
    syncGamesModel();
}

void Backend::clearBatchSelection() {
    if (m_batchSelectedGids.isEmpty())
        return;
    m_batchSelectedGids.clear();
    emit batchChanged();
    syncGamesModel();
}

bool Backend::applyBatchUpdate(const QVariantMap &changes) {
    if (m_batchSelectedGids.isEmpty() || changes.isEmpty())
        return false;

    const bool hasStatus = changes.contains("user_status");
    const bool hasAddTag = changes.contains("add_tag") && !changes.value("add_tag").toString().trimmed().isEmpty();
    const bool hasRmTag = changes.contains("remove_tag") && !changes.value("remove_tag").toString().trimmed().isEmpty();
    const bool hasShaders = changes.contains("shaders");
    const bool hasVariant = changes.contains("variant");
    const bool hasUpscale = changes.contains("upscale");
    const bool hasFps = changes.contains("fps");
    const bool doArchive = changes.value("archive").toBool();

    const QString addTag = changes.value("add_tag").toString().trimmed().left(64);
    const QString rmTagLow = changes.value("remove_tag").toString().trimmed().toLower();
    if (hasStatus) {
        static const QSet<QString> allowedUserStatuses = {
            QStringLiteral("none"), QStringLiteral("backlog"), QStringLiteral("playing"),
            QStringLiteral("waiting_update"), QStringLiteral("on_hold"),
            QStringLiteral("completed"), QStringLiteral("dropped"),
        };
        if (!allowedUserStatuses.contains(changes.value("user_status").toString())) {
            showToast(tr("Invalid status value."), true);
            return false;
        }
    }
    if (hasVariant) {
        const QString varId = changes.value("variant").toString();
        bool validVar = false;
        for (const QVariant &v : std::as_const(m_variants)) {
            if (v.toMap().value("id").toString() == varId) {
                validVar = true;
                break;
            }
        }
        if (!validVar) {
            showToast(tr("Invalid shader variant."), true);
            return false;
        }
    }
    if (hasFps) {
        static const QRegularExpression fpsRe(QStringLiteral("^(?:off|vsync|[1-9][0-9]{0,3})$"));
        if (!fpsRe.match(changes.value("fps").toString()).hasMatch()) {
            showToast(tr("Invalid FPS value."), true);
            return false;
        }
    }
    if (hasAddTag) {
        for (const QChar &ch : addTag) {
            if (ch.unicode() < 32 || ch.unicode() == 127) {
                showToast(tr("Tag must be a single-line string."), true);
                return false;
            }
        }
    }

    StateFileLock gamesLock;
    QString lockErr;
    if (!m_demoMode) {
        if (!gamesLock.acquire(gamesJsonPath(), 1500, lockErr))
            return showStoreError(tr("Could not lock %1: %2")
                                      .arg(QFileInfo(gamesJsonPath()).fileName(), lockErr));
        if (!refetchGamesFromDisk())
            return false;
    }

    const QJsonObject prevGames = m_games;
    int updatedCount = 0;
    QStringList archivedGids;
    for (const QString &gid : std::as_const(m_batchSelectedGids)) {
        if (!m_games.contains(gid))
            continue;
        QJsonObject g = m_games.value(gid).toObject();
        QJsonObject cat = defaultCatalogObj();
        const QJsonObject existingCat = g.value("catalog").toObject();
        for (auto it = existingCat.constBegin(); it != existingCat.constEnd(); ++it)
            cat.insert(it.key(), it.value());

        if (hasStatus)
            cat.insert("user_status", changes.value("user_status").toString());
        if (hasAddTag || hasRmTag) {
            QJsonArray nextTags;
            QSet<QString> seen;
            for (const QJsonValue &tv : cat.value("tags").toArray()) {
                const QString t = tv.toString().trimmed();
                const QString low = t.toLower();
                if (t.isEmpty() || (hasRmTag && low == rmTagLow) || seen.contains(low))
                    continue;
                seen.insert(low);
                nextTags.append(t);
            }
            if (hasAddTag && !seen.contains(addTag.toLower()))
                nextTags.append(addTag);
            cat.insert("tags", nextTags);
        }
        if (doArchive) {
            cat.insert("archived", QStringLiteral("1"));
            archivedGids.append(gid);
        }
        g.insert("catalog", cat);

        if (hasShaders)
            g.insert("shaders", changes.value("shaders").toString() == "0" ? QStringLiteral("0") : QStringLiteral("1"));
        if (hasVariant)
            g.insert("variant", changes.value("variant").toString());
        if (hasUpscale)
            g.insert("upscale", changes.value("upscale").toString() == "1" ? QStringLiteral("1") : QStringLiteral("0"));
        if (hasFps)
            g.insert("fps", changes.value("fps").toString());

        m_games.insert(gid, g);
        ++updatedCount;
    }

    if (updatedCount == 0)
        return false;
    if (!m_demoMode && !saveGamesStoreLocked(true)) {
        m_games = prevGames;
        return false;
    }
    for (const QString &gid : archivedGids)
        removeDesktopShortcutQuiet(gid);

    m_batchSelectedGids.clear();
    m_batchMode = false;
    emit batchChanged();
    syncGamesModel();
    rebuildSelectedGameCache(true);
    schedulePreviewRefresh();
    showToast(tr("Updated %Ln game(s).", "", updatedCount));
    return true;
}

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
