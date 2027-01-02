#include "memoryscanner.h"

#include <QDir>
#include <QFileInfo>
#include <QMetaObject>
#include <QUuid>
#include <algorithm>
#include <chrono>
#include <cstring>

// ---------------------------------------------------------------------------
// ScanResultModel
// ---------------------------------------------------------------------------

ScanResultModel::ScanResultModel(QObject *parent) : QAbstractListModel(parent) {}

int ScanResultModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : m_rows.size();
}

QVariant ScanResultModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() < 0 || index.row() >= m_rows.size())
        return {};
    const Row &r = m_rows[index.row()];
    switch (role) {
    case AddressRole: return mem::formatHexAddress(r.address);
    case DisplayAddressRole: return r.displayAddress;
    case ValueRole: return r.value;
    case PreviousValueRole: return r.prevValue;
    case RawAddressRole: return QVariant::fromValue<qulonglong>(r.address);
    default: return {};
    }
}

QHash<int, QByteArray> ScanResultModel::roleNames() const {
    return {
        {AddressRole, "address"},
        {DisplayAddressRole, "displayAddress"},
        {ValueRole, "value"},
        {PreviousValueRole, "prevValue"},
        {RawAddressRole, "rawAddress"},
    };
}

void ScanResultModel::setRows(QVector<Row> rows) {
    beginResetModel();
    m_rows = std::move(rows);
    endResetModel();
}

void ScanResultModel::updateValues(const QVector<QString> &values) {
    const int n = std::min(m_rows.size(), values.size());
    if (n == 0)
        return;
    bool any = false;
    for (int i = 0; i < n; ++i) {
        if (m_rows[i].value != values[i]) {
            m_rows[i].value = values[i];
            any = true;
        }
    }
    if (any)
        emit dataChanged(index(0, 0), index(n - 1, 0), {ValueRole});
}

void ScanResultModel::clear() {
    if (m_rows.isEmpty())
        return;
    beginResetModel();
    m_rows.clear();
    endResetModel();
}

// ---------------------------------------------------------------------------
// CheatTableModel
// ---------------------------------------------------------------------------

CheatTableModel::CheatTableModel(QObject *parent) : QAbstractListModel(parent) {}

int CheatTableModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : m_rows.size();
}

QVariant CheatTableModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() < 0 || index.row() >= m_rows.size())
        return {};
    const Row &r = m_rows[index.row()];
    switch (role) {
    case IdRole: return r.entry.id;
    case DescriptionRole: return r.entry.description;
    case AddressExprRole: return r.entry.addressExpr;
    case DisplayAddressRole: return r.displayAddress;
    case OffsetsTextRole: return mem::formatOffsetsHex(r.entry.offsets);
    case PointerSizeRole: return r.entry.pointerSize;
    case ValueTypeRole: return mem::valueTypeToKey(r.entry.type);
    case ValueRole: return r.value;
    case HexRole: return r.entry.hex;
    case SignedRole: return r.entry.signedDisplay;
    case StringLengthRole: return r.entry.stringLength;
    case FrozenRole: return r.entry.frozen;
    case FreezeModeRole: return mem::freezeModeToKey(r.entry.freezeMode);
    case FreezeValueRole: return r.entry.freezeValue;
    case ValidRole: return r.valid;
    case IsPointerRole: return !r.entry.offsets.isEmpty();
    default: return {};
    }
}

QHash<int, QByteArray> CheatTableModel::roleNames() const {
    return {
        {IdRole, "entryId"},
        {DescriptionRole, "description"},
        {AddressExprRole, "addressExpr"},
        {DisplayAddressRole, "displayAddress"},
        {OffsetsTextRole, "offsetsText"},
        {PointerSizeRole, "pointerSize"},
        {ValueTypeRole, "valueType"},
        {ValueRole, "value"},
        {HexRole, "hexDisplay"},
        {SignedRole, "signedDisplay"},
        {StringLengthRole, "stringLength"},
        {FrozenRole, "frozen"},
        {FreezeModeRole, "freezeMode"},
        {FreezeValueRole, "freezeValue"},
        {ValidRole, "valid"},
        {IsPointerRole, "isPointer"},
    };
}

void CheatTableModel::setRows(QVector<Row> rows) {
    beginResetModel();
    m_rows = std::move(rows);
    endResetModel();
}

void CheatTableModel::appendRow(Row row) {
    const int idx = m_rows.size();
    beginInsertRows({}, idx, idx);
    m_rows.append(std::move(row));
    endInsertRows();
}

void CheatTableModel::removeRow(int index) {
    if (index < 0 || index >= m_rows.size())
        return;
    beginRemoveRows({}, index, index);
    m_rows.removeAt(index);
    endRemoveRows();
}

void CheatTableModel::updateRow(int index, const Row &row) {
    if (index < 0 || index >= m_rows.size())
        return;
    m_rows[index] = row;
    emit dataChanged(this->index(index, 0), this->index(index, 0));
}

void CheatTableModel::updateDynamic(int index, const QString &displayAddress,
                                    const QString &value, bool valid) {
    if (index < 0 || index >= m_rows.size())
        return;
    Row &r = m_rows[index];
    if (r.displayAddress == displayAddress && r.value == value && r.valid == valid)
        return;
    r.displayAddress = displayAddress;
    r.value = value;
    r.valid = valid;
    emit dataChanged(this->index(index, 0), this->index(index, 0),
                     {DisplayAddressRole, ValueRole, ValidRole});
}

void CheatTableModel::clear() {
    if (m_rows.isEmpty())
        return;
    beginResetModel();
    m_rows.clear();
    endResetModel();
}

// ---------------------------------------------------------------------------
// PointerResultModel
// ---------------------------------------------------------------------------

PointerResultModel::PointerResultModel(QObject *parent) : QAbstractListModel(parent) {}

int PointerResultModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : m_chains.size();
}

QVariant PointerResultModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() < 0 || index.row() >= m_chains.size())
        return {};
    const mem::PointerChain &c = m_chains[index.row()];
    switch (role) {
    case ExprRole: return mem::formatPointerExpr(c);
    case ModuleRole: return c.moduleName;
    case OffsetHexRole: return mem::formatHexAddress(c.moduleOffset);
    case OffsetsTextRole: return mem::formatOffsetsHex(c.offsets);
    case DepthRole: return c.offsets.size();
    case ResolvedAddressRole: return mem::formatHexAddress(c.resolvedAddress);
    case PointerSizeRole: return c.pointerSize;
    default: return {};
    }
}

QHash<int, QByteArray> PointerResultModel::roleNames() const {
    return {
        {ExprRole, "expr"},
        {ModuleRole, "moduleName"},
        {OffsetHexRole, "offsetHex"},
        {OffsetsTextRole, "offsetsText"},
        {DepthRole, "depth"},
        {ResolvedAddressRole, "resolvedAddress"},
        {PointerSizeRole, "pointerSize"},
    };
}

void PointerResultModel::setChains(QVector<mem::PointerChain> chains) {
    beginResetModel();
    m_chains = std::move(chains);
    endResetModel();
}

void PointerResultModel::clear() {
    if (m_chains.isEmpty())
        return;
    beginResetModel();
    m_chains.clear();
    endResetModel();
}

int HexRowModel::rowCount(const QModelIndex &parent) const {
    return parent.isValid() ? 0 : m_rows.size();
}

QVariant HexRowModel::data(const QModelIndex &index, int role) const {
    if (!index.isValid() || index.row() < 0 || index.row() >= m_rows.size())
        return {};
    const Row &r = m_rows[index.row()];
    switch (role) {
    case AddrRole: return r.addr;
    case BytesRole: return r.bytes;
    case AsciiRole: return r.ascii;
    default: return {};
    }
}

QHash<int, QByteArray> HexRowModel::roleNames() const {
    return {
        {AddrRole, "addr"},
        {BytesRole, "bytes"},
        {AsciiRole, "ascii"},
    };
}

void HexRowModel::setRows(QVector<Row> rows) {
    if (rows.size() == m_rows.size()) {
        for (int i = 0; i < rows.size(); ++i) {
            if (!(m_rows[i] == rows[i])) {
                m_rows[i] = std::move(rows[i]);
                emit dataChanged(index(i, 0), index(i, 0));
            }
        }
        return;
    }
    beginResetModel();
    m_rows = std::move(rows);
    endResetModel();
}

void HexRowModel::clear() {
    if (m_rows.isEmpty())
        return;
    beginResetModel();
    m_rows.clear();
    endResetModel();
}

// ---------------------------------------------------------------------------
// MemoryScanner
// ---------------------------------------------------------------------------

MemoryScanner::MemoryScanner(QObject *parent)
    : QObject(parent),
      m_scanResultsModel(new ScanResultModel(this)),
      m_cheatTableModel(new CheatTableModel(this)),
      m_pointerResultsModel(new PointerResultModel(this)),
      m_hexRowModel(new HexRowModel(this)) {
    m_refreshTimer.setInterval(250);
    connect(&m_refreshTimer, &QTimer::timeout, this, &MemoryScanner::refreshLiveValues);

    m_freezeTimer.setInterval(m_freezeIntervalMs);
    connect(&m_freezeTimer, &QTimer::timeout, this, &MemoryScanner::enforceFreezes);

    m_processPollTimer.setInterval(2000);
    connect(&m_processPollTimer, &QTimer::timeout, this, &MemoryScanner::refreshProcessesAsync);
}

MemoryScanner::~MemoryScanner() {
    stopTimers();
    joinScanThread();
    joinPointerThread();
    joinProcThread();
    unpauseIfNeeded();
}

void MemoryScanner::joinProcThread() {
    m_procGen.fetch_add(1, std::memory_order_relaxed);
    if (m_procThread.joinable())
        m_procThread.join();
}

void MemoryScanner::joinScanThread() {
    m_scanCancel.store(true, std::memory_order_relaxed);
    if (m_scanThread.joinable())
        m_scanThread.join();
    m_scanning = false;
}

void MemoryScanner::joinPointerThread() {
    m_pointerCancel.store(true, std::memory_order_relaxed);
    if (m_pointerThread.joinable())
        m_pointerThread.join();
    m_pointerScanning = false;
}

void MemoryScanner::stopTimers() {
    m_refreshTimer.stop();
    m_freezeTimer.stop();
    m_processPollTimer.stop();
}

void MemoryScanner::unpauseIfNeeded() {
    if (m_paused && m_attachedPid > 0 && !m_demoMode) {
        mem::setProcessPaused(m_attachedPid, false);
        m_paused = false;
    }
}

void MemoryScanner::emitToast(const QString &msg, bool isError) {
    emit toastRequested(msg, isError);
}

int MemoryScanner::frozenCount() const {
    int n = 0;
    for (const auto &r : m_cheatTableModel->rows()) {
        if (r.entry.frozen)
            ++n;
    }
    return n;
}

void MemoryScanner::setFreezeIntervalMs(int ms) {
    const int clamped = std::clamp(ms, 25, 2000);
    if (m_freezeIntervalMs == clamped)
        return;
    m_freezeIntervalMs = clamped;
    m_freezeTimer.setInterval(clamped);
    emit cheatTableChanged();
}

void MemoryScanner::setRefreshActive(bool active) {
    if (m_refreshActive == active)
        return;
    m_refreshActive = active;
    emit refreshActiveChanged();
    updateTimerState();
    if (active && !m_demoMode) {
        if (m_attached)
            refreshLiveValues();
        else
            refreshProcessesAsync();
    }
}

void MemoryScanner::setHexAutoRefresh(bool on) {
    if (m_hexAutoRefresh == on)
        return;
    m_hexAutoRefresh = on;
    emit hexViewChanged();
}

void MemoryScanner::setHexViewVisible(bool visible) {
    if (m_hexViewVisible == visible)
        return;
    m_hexViewVisible = visible;
    emit hexViewVisibleChanged();
}

void MemoryScanner::updateTimerState() {
    if (m_demoMode) {
        stopTimers();
        return;
    }
    if (!m_attached) {
        m_refreshTimer.stop();
        m_freezeTimer.stop();
        if (m_refreshActive) {
            if (!m_processPollTimer.isActive())
                m_processPollTimer.start();
        } else {
            m_processPollTimer.stop();
        }
        return;
    }
    m_processPollTimer.stop();
    if (m_refreshActive) {
        if (!m_refreshTimer.isActive())
            m_refreshTimer.start();
    } else {
        m_refreshTimer.stop();
    }
    if (frozenCount() > 0) {
        if (!m_freezeTimer.isActive())
            m_freezeTimer.start();
    } else {
        m_freezeTimer.stop();
    }
}

QString MemoryScanner::currentCheatFilePath() const {
    if (m_gid.isEmpty() || m_configDir.isEmpty())
        return {};
    return m_configDir + "/cheats/" + m_gid + ".json";
}

void MemoryScanner::saveCurrentTable() {
    if (m_demoMode)
        return;
    const QString path = currentCheatFilePath();
    if (path.isEmpty())
        return;
    QVector<mem::CheatEntry> entries;
    entries.reserve(m_cheatTableModel->rows().size());
    for (const auto &r : m_cheatTableModel->rows())
        entries.append(r.entry);
    QString err;
    if (!mem::saveTableJson(path, entries, &err))
        emitToast(tr("Could not save cheat table: %1").arg(err), true);
}

void MemoryScanner::loadCurrentTable() {
    if (m_demoMode)
        return;
    QVector<mem::CheatEntry> entries;
    const QString path = currentCheatFilePath();
    if (!path.isEmpty()) {
        QString err;
        mem::loadTableJson(path, &entries, &err);
    }
    QVector<CheatTableModel::Row> rows;
    rows.reserve(entries.size());
    for (mem::CheatEntry &e : entries) {
        CheatTableModel::Row r;
        r.entry = std::move(e);
        if (m_attached) {
            bool ok = false;
            quint64 resolved = 0;
            r.value = readEntryValueString(r.entry, &resolved, &ok);
            r.valid = ok;
            r.displayAddress = ok ? mem::formatAddressWithModule(resolved, m_modules) : r.entry.addressExpr;
        } else {
            r.displayAddress = r.entry.addressExpr;
            r.value = QStringLiteral("??");
            r.valid = false;
        }
        rows.append(std::move(r));
    }
    m_cheatTableModel->setRows(std::move(rows));
    emit cheatTableChanged();
    updateTimerState();
}

void MemoryScanner::setGameContext(const QString &gid, const QString &configDir,
                                   const QString &gamePath, const QString &runner,
                                   qint64 gameRootPid) {
    if (m_demoMode)
        return;
    const bool gidChanged = (m_gid != gid || m_configDir != configDir);
    m_gid = gid;
    m_configDir = configDir;
    m_gamePath = gamePath;
    m_runner = runner;
    m_gameRootPid = gameRootPid;

    if (gidChanged) {
        resetScan();
        clearPointerResults();
        m_hexRows.clear();
        m_hexRowModel->clear();
        m_hexPrevBytes.clear();
        m_hexError.clear();
        m_structRows.clear();
        m_structHistory.clear();
        m_structError.clear();
        emit hexViewChanged();
        emit structViewChanged();
        loadCurrentTable();
    }
    if (m_refreshActive)
        refreshProcessesAsync();
}

void MemoryScanner::setRunningGame(const QString &gid, qint64 gameRootPid,
                                   const QString &gamePath, const QString &runner) {
    Q_UNUSED(gid);
    if (m_demoMode)
        return;
    m_runningGameRootPid = gameRootPid;
    m_runningGamePath = gamePath;
    m_runningRunner = runner;
    if (m_refreshActive)
        refreshProcessesAsync();
}

void MemoryScanner::onGameStopped() {
    if (m_demoMode)
        return;
    m_gameRootPid = 0;
    m_runningGameRootPid = 0;
    m_runningGamePath.clear();
    m_runningRunner.clear();
    if (m_attached)
        detach();
    if (m_refreshActive)
        refreshProcessesAsync();
}

QVariantMap MemoryScanner::suggestedProcess() const {
    if (m_attached || m_processes.isEmpty())
        return {};
    for (const QVariant &v : m_processes) {
        const QVariantMap m = v.toMap();
        if (m.value("isGameCandidate").toBool() && m.value("isDescendant").toBool() && m.value("readable").toBool())
            return m;
    }
    for (const QVariant &v : m_processes) {
        const QVariantMap m = v.toMap();
        if (m.value("isGameCandidate").toBool() && m.value("readable").toBool())
            return m;
    }
    return {};
}

static QVariantList buildProcessVariantList(const QVector<mem::ProcessInfo> &list) {
    QVariantList out;
    out.reserve(list.size());
    for (const mem::ProcessInfo &p : list) {
        const QString mb = QString::number(p.rssKb / 1024.0, 'f', 0);
        QString label = QStringLiteral("%1 (%2) — %3 MB").arg(p.name).arg(p.pid).arg(mb);
        if (p.isDescendant)
            label.prepend(QStringLiteral("★ "));
        out.append(QVariantMap{
            {"pid", QVariant::fromValue<qlonglong>(p.pid)},
            {"ppid", QVariant::fromValue<qlonglong>(p.ppid)},
            {"name", p.name},
            {"cmdline", p.cmdline},
            {"rssKb", QVariant::fromValue<qulonglong>(p.rssKb)},
            {"isDescendant", p.isDescendant},
            {"isGameCandidate", p.isGameCandidate},
            {"readable", p.readable},
            {"label", label},
        });
    }
    return out;
}

void MemoryScanner::refreshProcesses() {
    if (m_demoMode)
        return;
    m_procGen.fetch_add(1, std::memory_order_relaxed);
    const qint64 effectiveRoot = m_runningGameRootPid > 0 ? m_runningGameRootPid : m_gameRootPid;
    const QString effectivePath = !m_runningGamePath.isEmpty() ? m_runningGamePath : m_gamePath;
    const QString effectiveRunner = !m_runningRunner.isEmpty() ? m_runningRunner : m_runner;
    m_processes = buildProcessVariantList(mem::listUserProcesses(effectiveRoot, effectivePath, effectiveRunner));
    emit processesChanged();
}

void MemoryScanner::refreshProcessesAsync() {
    if (m_demoMode)
        return;
    if (m_procBusy.exchange(true, std::memory_order_acq_rel))
        return;
    if (m_procThread.joinable())
        m_procThread.join();
    const quint64 gen = m_procGen.fetch_add(1, std::memory_order_relaxed) + 1;
    const qint64 effectiveRoot = m_runningGameRootPid > 0 ? m_runningGameRootPid : m_gameRootPid;
    const QString effectivePath = !m_runningGamePath.isEmpty() ? m_runningGamePath : m_gamePath;
    const QString effectiveRunner = !m_runningRunner.isEmpty() ? m_runningRunner : m_runner;
    m_procThread = std::thread([this, gen, effectiveRoot, effectivePath, effectiveRunner]() {
        QVector<mem::ProcessInfo> list = mem::listUserProcesses(effectiveRoot, effectivePath, effectiveRunner);
        if (gen == m_procGen.load(std::memory_order_relaxed)) {
            QVariantList out = buildProcessVariantList(list);
            QMetaObject::invokeMethod(this, [this, gen, out = std::move(out)]() mutable {
                if (gen != m_procGen.load(std::memory_order_relaxed))
                    return;
                m_processes = std::move(out);
                emit processesChanged();
            }, Qt::QueuedConnection);
        }
        m_procBusy.store(false, std::memory_order_release);
    });
}

bool MemoryScanner::autoAttach() {
    if (m_demoMode)
        return true;
    refreshProcesses();
    if (m_processes.isEmpty()) {
        m_accessError = tr("No candidate processes found.");
        emit processChanged();
        return false;
    }
    // Prefer the highest-scoring descendant process; fall back to top readable process.
    for (const QVariant &v : m_processes) {
        const QVariantMap m = v.toMap();
        if (m.value("isDescendant").toBool() && m.value("readable").toBool())
            return attachPid(m.value("pid").toLongLong());
    }
    const qint64 topPid = m_processes.first().toMap().value("pid").toLongLong();
    return attachPid(topPid);
}

void MemoryScanner::refreshModulesInternal() {
    m_modules = mem::readModules(m_attachedPid);
    QVariantList mods;
    mods.reserve(m_modules.size());
    for (const mem::ModuleInfo &m : m_modules) {
        mods.append(QVariantMap{
            {"name", m.name},
            {"path", m.path},
            {"base", mem::formatHexAddress(m.base)},
            {"end", mem::formatHexAddress(m.end)},
            {"label", QStringLiteral("%1 (%2)").arg(m.name, mem::formatHexAddress(m.base))},
        });
    }
    m_modulesVariant = std::move(mods);
}

bool MemoryScanner::attachPid(qint64 pid) {
    if (m_demoMode)
        return true;
    if (pid <= 0)
        return false;
    joinScanThread();
    joinPointerThread();
    unpauseIfNeeded();

    QString err;
    if (!mem::probeProcessAccess(pid, &err)) {
        m_attached = false;
        m_attachedPid = 0;
        m_attachedName.clear();
        m_accessError = err;
        emit processChanged();
        emitToast(err, true);
        updateTimerState();
        return false;
    }

    m_attached = true;
    m_attachedPid = pid;
    m_accessError.clear();
    m_paused = false;

    QString foundName;
    for (const QVariant &v : m_processes) {
        const QVariantMap m = v.toMap();
        if (m.value("pid").toLongLong() == pid) {
            foundName = m.value("name").toString();
            break;
        }
    }
    if (foundName.isEmpty()) {
        QFile comm(QStringLiteral("/proc/%1/comm").arg(pid));
        if (comm.open(QIODevice::ReadOnly))
            foundName = QString::fromUtf8(comm.readAll()).trimmed();
    }
    m_attachedName = foundName;

    QVector<mem::MemoryRegion> regs;
    mem::readRegionsAndModules(pid, &regs, &m_modules, false, true);
    m_pointerSize = mem::detectPointerSize(pid, regs);
    QVariantList mods;
    mods.reserve(m_modules.size());
    for (const mem::ModuleInfo &m : m_modules) {
        mods.append(QVariantMap{
            {"name", m.name},
            {"path", m.path},
            {"base", mem::formatHexAddress(m.base)},
            {"end", mem::formatHexAddress(m.end)},
            {"label", QStringLiteral("%1 (%2)").arg(m.name, mem::formatHexAddress(m.base))},
        });
    }
    m_modulesVariant = std::move(mods);
    resetScan();
    clearPointerResults();

    emit processChanged();
    refreshLiveValues();
    updateTimerState();
    emitToast(tr("Attached to %1 (%2)").arg(m_attachedName).arg(pid));
    return true;
}

void MemoryScanner::detach() {
    if (m_demoMode)
        return;
    joinScanThread();
    joinPointerThread();
    unpauseIfNeeded();
    stopTimers();
    m_attached = false;
    m_attachedPid = 0;
    m_attachedName.clear();
    m_modules.clear();
    m_modulesVariant.clear();
    m_accessError.clear();
    const auto &rows = m_cheatTableModel->rows();
    for (int i = 0; i < rows.size(); ++i)
        m_cheatTableModel->updateDynamic(i, rows[i].entry.addressExpr, QStringLiteral("??"), false);
    updateTimerState();
    emit processChanged();
}

void MemoryScanner::togglePause() {
    if (!m_attached || m_attachedPid <= 0 || m_demoMode)
        return;
    const bool wantPause = !m_paused;
    QString err;
    if (!mem::setProcessPaused(m_attachedPid, wantPause, &err)) {
        emitToast(err, true);
        return;
    }
    m_paused = wantPause;
    emit processChanged();
    emitToast(wantPause ? tr("Process paused.") : tr("Process resumed."));
}

bool MemoryScanner::verifyAttachedAlive() {
    if (!m_attached || m_attachedPid <= 0)
        return false;
    if (m_demoMode)
        return true;
    if (!mem::processAlive(m_attachedPid)) {
        const QString oldName = m_attachedName;
        detach();
        emitToast(tr("Detached: %1 exited.").arg(oldName));
        return false;
    }
    return true;
}

mem::ScanOptions MemoryScanner::parseScanOptions(const QVariantMap &map) const {
    mem::ScanOptions opts;
    opts.type = mem::valueTypeFromKey(map.value("type", "int32").toString());
    opts.mode = mem::scanModeFromKey(map.value("mode", "exact").toString());
    opts.value1 = map.value("value1").toString();
    opts.value2 = map.value("value2").toString();
    opts.hexInput = map.value("hexInput", false).toBool();
    opts.signedValues = map.value("signedValues", true).toBool();
    opts.caseSensitive = map.value("caseSensitive", false).toBool();
    opts.fastScan = map.value("fastScan", true).toBool();
    opts.writableOnly = map.value("writableOnly", true).toBool();
    opts.includeExecutable = map.value("includeExecutable", false).toBool();
    opts.floatRounded = map.value("floatRounded", true).toBool();

    const QString startStr = map.value("startAddr").toString().trimmed();
    const QString endStr = map.value("endAddr").toString().trimmed();
    quint64 s = 0, e = ~0ULL;
    if (!startStr.isEmpty() && mem::parseAddressNumber(startStr, &s))
        opts.startAddr = s;
    if (!endStr.isEmpty() && mem::parseAddressNumber(endStr, &e))
        opts.endAddr = e;
    return opts;
}

void MemoryScanner::populateScanPreview() {
    QVector<ScanResultModel::Row> rows;
    const int n = m_hits ? std::min<int>(static_cast<int>(m_hits->size()), kMaxPreviewRows) : 0;
    rows.reserve(n);
    const size_t dispLen = mem::isStringOrAobType(m_activeType)
                               ? static_cast<size_t>(std::clamp(m_stringMatchLen, 1, 128))
                               : static_cast<size_t>(mem::valueTypeByteSize(m_activeType));
    QVector<quint64> addrs;
    QVector<QByteArray> bufs;
    QVector<bool> oks;
    if (m_attached && !m_demoMode && n > 0) {
        addrs.reserve(n);
        for (int i = 0; i < n; ++i)
            addrs.append((*m_hits)[static_cast<size_t>(i)].address);
        mem::readMemoryBatch(m_attachedPid, addrs, dispLen, &bufs, &oks);
    }

    for (int i = 0; i < n; ++i) {
        const mem::ScanHit &h = (*m_hits)[static_cast<size_t>(i)];
        ScanResultModel::Row r;
        r.address = h.address;
        r.displayAddress = mem::formatAddressWithModule(h.address, m_modules);
        r.prevValue = mem::formatBytes(h.prevBytes.data(), h.byteLen, m_activeType, m_activeHex, m_activeSigned);
        if (m_attached && !m_demoMode && i < oks.size() && oks[i]) {
            r.value = mem::formatBytes(reinterpret_cast<const uint8_t *>(bufs[i].constData()),
                                       dispLen, m_activeType, m_activeHex, m_activeSigned);
        } else {
            r.value = r.prevValue;
        }
        rows.append(std::move(r));
    }
    m_scanResultsModel->setRows(std::move(rows));
}

void MemoryScanner::firstScan(const QVariantMap &optsMap) {
    if (m_demoMode)
        return;
    if (!verifyAttachedAlive()) {
        emitToast(tr("Attach to a process first."), true);
        return;
    }
    joinScanThread();
    refreshModulesInternal();

    const mem::ScanOptions opts = parseScanOptions(optsMap);
    m_activeType = opts.type;
    m_activeHex = opts.hexInput;
    m_activeSigned = opts.signedValues;
    m_scanCancel.store(false, std::memory_order_relaxed);
    const quint64 gen = ++m_scanGeneration;
    const qint64 pid = m_attachedPid;

    m_scanning = true;
    m_scanProgress = 0.0;
    m_scanStatus = tr("Scanning memory…");
    emit scanStateChanged();

    m_scanThread = std::thread([this, pid, opts, gen]() {
        auto lastEmit = std::chrono::steady_clock::time_point{};
        QString lastStatus;
        auto progressCb = [this, gen, lastEmit, lastStatus](double frac, const QString &st) mutable {
            const auto now = std::chrono::steady_clock::now();
            if (frac < 1.0 && st == lastStatus
                && lastEmit.time_since_epoch().count() != 0
                && std::chrono::duration_cast<std::chrono::milliseconds>(now - lastEmit).count() < 40) {
                return;
            }
            lastEmit = now;
            lastStatus = st;
            QMetaObject::invokeMethod(this, [this, gen, frac, st]() {
                if (gen != m_scanGeneration || !m_scanning)
                    return;
                m_scanProgress = frac;
                m_scanStatus = st;
                emit scanStateChanged();
            }, Qt::QueuedConnection);
        };

        mem::ScanResult result = mem::firstScan(pid, opts, m_scanCancel, progressCb);

        QMetaObject::invokeMethod(this, [this, gen, opts, res = std::move(result)]() mutable {
            if (gen != m_scanGeneration)
                return;
            m_scanning = false;
            if (res.cancelled) {
                m_scanStatus = tr("Scan cancelled.");
                emit scanStateChanged();
                return;
            }
            if (!res.error.isEmpty()) {
                m_scanStatus = res.error;
                emit scanStateChanged();
                emitToast(res.error, true);
                return;
            }
            m_hasUndo = false;
            m_undoHits.reset();
            m_undoSnapshots.reset();

            m_hasScan = true;
            m_scanProgress = 1.0;
            if (opts.mode == mem::ScanMode::UnknownInitial) {
                m_snapshotActive = true;
                m_hits.reset();
                m_snapshots = std::make_shared<const std::vector<mem::RegionSnapshot>>(std::move(res.snapshots));
                m_totalHitCount = 0;
                m_scanResultsModel->clear();
                const quint64 mb = res.bytesScanned / (1024ULL * 1024ULL);
                m_scanStatus = res.truncated
                                   ? tr("Snapshot ready (%1 MB, capped). Change value and run Next Scan.").arg(mb)
                                   : tr("Snapshot ready (%1 MB). Change value and run Next Scan.").arg(mb);
            } else {
                m_snapshotActive = false;
                m_snapshots.reset();
                m_hits = std::make_shared<const std::vector<mem::ScanHit>>(std::move(res.hits));
                m_stringMatchLen = res.stringMatchLen;
                m_totalHitCount = static_cast<int>(m_hits->size());
                populateScanPreview();
                m_scanStatus = res.hitLimitReached
                                   ? tr("Found %1+ addresses (limit reached). Narrow with Next Scan.").arg(m_totalHitCount)
                                   : tr("Found %1 address(es).").arg(m_totalHitCount);
            }
            emit scanStateChanged();
        }, Qt::QueuedConnection);
    });
}

void MemoryScanner::nextScan(const QVariantMap &optsMap) {
    if (m_demoMode)
        return;
    if (!m_hasScan) {
        firstScan(optsMap);
        return;
    }
    if (!verifyAttachedAlive()) {
        emitToast(tr("Attach to a process first."), true);
        return;
    }
    joinScanThread();

    mem::ScanOptions opts = parseScanOptions(optsMap);
    opts.type = m_activeType; // keep scan type consistent across Next Scans
    m_activeHex = opts.hexInput;
    m_activeSigned = opts.signedValues;
    m_scanCancel.store(false, std::memory_order_relaxed);
    const quint64 gen = ++m_scanGeneration;
    const qint64 pid = m_attachedPid;
    const bool fromSnapshot = m_snapshotActive;

    // Save undo state before mutating (O(1) shared_ptr refcount copy)
    m_undoHits = m_hits;
    m_undoSnapshots = m_snapshots;
    m_undoSnapshotActive = m_snapshotActive;
    m_undoStringMatchLen = m_stringMatchLen;
    m_undoType = m_activeType;

    m_scanning = true;
    m_scanProgress = 0.0;
    m_scanStatus = tr("Filtering results…");
    emit scanStateChanged();

    static const std::vector<mem::ScanHit> kEmptyHits;
    static const std::vector<mem::RegionSnapshot> kEmptySnaps;
    m_scanThread = std::thread([this, pid, opts, gen, fromSnapshot,
                                hitsPtr = m_hits, snapsPtr = m_snapshots]() {
        auto lastEmit = std::chrono::steady_clock::time_point{};
        QString lastStatus;
        auto progressCb = [this, gen, lastEmit, lastStatus](double frac, const QString &st) mutable {
            const auto now = std::chrono::steady_clock::now();
            if (frac < 1.0 && st == lastStatus
                && lastEmit.time_since_epoch().count() != 0
                && std::chrono::duration_cast<std::chrono::milliseconds>(now - lastEmit).count() < 40) {
                return;
            }
            lastEmit = now;
            lastStatus = st;
            QMetaObject::invokeMethod(this, [this, gen, frac, st]() {
                if (gen != m_scanGeneration || !m_scanning)
                    return;
                m_scanProgress = frac;
                m_scanStatus = st;
                emit scanStateChanged();
            }, Qt::QueuedConnection);
        };

        mem::ScanResult result = fromSnapshot
                                     ? mem::nextScanFromSnapshots(pid, snapsPtr ? *snapsPtr : kEmptySnaps, opts, m_scanCancel, progressCb)
                                     : mem::nextScanFromHits(pid, hitsPtr ? *hitsPtr : kEmptyHits, opts, m_scanCancel, progressCb);

        QMetaObject::invokeMethod(this, [this, gen, res = std::move(result)]() mutable {
            if (gen != m_scanGeneration)
                return;
            m_scanning = false;
            if (res.cancelled) {
                m_scanStatus = tr("Scan cancelled.");
                emit scanStateChanged();
                return;
            }
            if (!res.error.isEmpty()) {
                m_scanStatus = res.error;
                emit scanStateChanged();
                emitToast(res.error, true);
                return;
            }
            m_hasUndo = true;
            m_snapshotActive = false;
            m_snapshots.reset();
            m_hits = std::make_shared<const std::vector<mem::ScanHit>>(std::move(res.hits));
            if (res.stringMatchLen > 0)
                m_stringMatchLen = res.stringMatchLen;
            m_totalHitCount = static_cast<int>(m_hits->size());
            m_scanProgress = 1.0;
            populateScanPreview();
            m_scanStatus = res.hitLimitReached
                               ? tr("Found %1+ addresses (limit reached).").arg(m_totalHitCount)
                               : tr("Found %1 address(es).").arg(m_totalHitCount);
            emit scanStateChanged();
        }, Qt::QueuedConnection);
    });
}

void MemoryScanner::undoScan() {
    if (!m_hasUndo || m_scanning)
        return;
    m_hits = std::move(m_undoHits);
    m_snapshots = std::move(m_undoSnapshots);
    m_snapshotActive = m_undoSnapshotActive;
    m_stringMatchLen = m_undoStringMatchLen;
    m_activeType = m_undoType;
    m_hasUndo = false;
    m_totalHitCount = m_hits ? static_cast<int>(m_hits->size()) : 0;
    if (m_snapshotActive) {
        m_scanResultsModel->clear();
        m_scanStatus = tr("Restored previous memory snapshot.");
    } else {
        populateScanPreview();
        m_scanStatus = tr("Restored %1 previous address(es).").arg(m_totalHitCount);
    }
    emit scanStateChanged();
}

void MemoryScanner::resetScan() {
    joinScanThread();
    m_hasScan = false;
    m_hasUndo = false;
    m_snapshotActive = false;
    m_totalHitCount = 0;
    m_stringMatchLen = 0;
    m_scanProgress = 0.0;
    m_scanStatus.clear();
    m_hits.reset();
    m_snapshots.reset();
    m_undoHits.reset();
    m_undoSnapshots.reset();
    m_scanResultsModel->clear();
    emit scanStateChanged();
}

void MemoryScanner::cancelScan() {
    m_scanCancel.store(true, std::memory_order_relaxed);
}

QString MemoryScanner::readEntryValueString(const mem::CheatEntry &entry,
                                            quint64 *resolvedOut, bool *validOut) const {
    if (validOut) *validOut = false;
    if (!m_attached || m_demoMode)
        return QStringLiteral("??");
    bool ok = false;
    const quint64 addr = mem::resolveAddress(m_attachedPid, entry.addressExpr,
                                             entry.offsets, entry.pointerSize, m_modules, &ok);
    if (!ok)
        return QStringLiteral("??");
    if (resolvedOut) *resolvedOut = addr;
    const size_t len = mem::isStringOrAobType(entry.type)
                           ? static_cast<size_t>(std::clamp(entry.stringLength, 1, 256))
                           : static_cast<size_t>(mem::valueTypeByteSize(entry.type));
    QByteArray buf(static_cast<int>(len), '\0');
    if (!mem::readMemory(m_attachedPid, addr, buf.data(), len))
        return QStringLiteral("??");
    if (validOut) *validOut = true;
    return mem::formatBytes(reinterpret_cast<const uint8_t *>(buf.constData()),
                            len, entry.type, entry.hex, entry.signedDisplay);
}

void MemoryScanner::addScanHitToTable(int row) {
    const auto &rows = m_scanResultsModel->rows();
    if (row < 0 || row >= rows.size())
        return;
    const auto &hit = rows[row];
    mem::CheatEntry e;
    e.id = QUuid::createUuid().toString(QUuid::WithoutBraces);
    e.description = tr("Address %1").arg(hit.displayAddress);
    e.addressExpr = hit.displayAddress;
    e.pointerSize = m_pointerSize;
    e.type = m_activeType;
    e.hex = m_activeHex;
    e.signedDisplay = m_activeSigned;
    e.stringLength = mem::isStringOrAobType(m_activeType) ? std::clamp(m_stringMatchLen, 1, 256) : 32;
    e.freezeValue = hit.value;

    CheatTableModel::Row trRow;
    trRow.entry = std::move(e);
    trRow.displayAddress = hit.displayAddress;
    trRow.value = hit.value;
    trRow.valid = true;
    m_cheatTableModel->appendRow(std::move(trRow));
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
}

bool MemoryScanner::addManualEntry(const QVariantMap &entryMap) {
    const QString addrExpr = entryMap.value("addressExpr").toString().trimmed();
    if (addrExpr.isEmpty()) {
        emitToast(tr("Enter an address or module+offset expression."), true);
        return false;
    }
    bool offOk = false;
    const QVector<qint64> offsets = mem::parseOffsetsHex(entryMap.value("offsetsText").toString(), &offOk);
    if (!offOk) {
        emitToast(tr("Invalid pointer offsets (use hex separated by commas, e.g. 0x10, 0x28)."), true);
        return false;
    }
    mem::CheatEntry e;
    e.id = QUuid::createUuid().toString(QUuid::WithoutBraces);
    e.description = entryMap.value("description").toString().trimmed();
    if (e.description.isEmpty())
        e.description = addrExpr;
    e.addressExpr = addrExpr;
    e.offsets = offsets;
    e.pointerSize = (entryMap.value("pointerSize", m_pointerSize).toInt() == 4) ? 4 : 8;
    e.type = mem::valueTypeFromKey(entryMap.value("valueType", "int32").toString());
    e.hex = entryMap.value("hexDisplay", false).toBool();
    e.signedDisplay = entryMap.value("signedDisplay", true).toBool();
    e.stringLength = std::clamp(entryMap.value("stringLength", 32).toInt(), 1, 256);
    e.freezeMode = mem::freezeModeFromKey(entryMap.value("freezeMode", "exact").toString());
    e.frozen = entryMap.value("frozen", false).toBool();
    e.freezeValue = entryMap.value("freezeValue").toString();

    CheatTableModel::Row row;
    quint64 resolved = 0;
    bool ok = false;
    row.value = readEntryValueString(e, &resolved, &ok);
    row.valid = ok;
    row.displayAddress = ok ? mem::formatAddressWithModule(resolved, m_modules) : e.addressExpr;
    if (e.freezeValue.isEmpty() && ok)
        e.freezeValue = row.value;
    row.entry = std::move(e);
    m_cheatTableModel->appendRow(std::move(row));
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    updateTimerState();
    return true;
}

bool MemoryScanner::updateTableEntry(int row, const QVariantMap &fields) {
    auto &rows = m_cheatTableModel->rows();
    if (row < 0 || row >= rows.size())
        return false;
    mem::CheatEntry e = rows[row].entry;
    if (fields.contains("description"))
        e.description = fields.value("description").toString().trimmed();
    if (fields.contains("addressExpr")) {
        const QString expr = fields.value("addressExpr").toString().trimmed();
        if (expr.isEmpty()) {
            emitToast(tr("Address cannot be empty."), true);
            return false;
        }
        e.addressExpr = expr;
    }
    if (fields.contains("offsetsText")) {
        bool offOk = false;
        const QVector<qint64> offsets = mem::parseOffsetsHex(fields.value("offsetsText").toString(), &offOk);
        if (!offOk) {
            emitToast(tr("Invalid pointer offsets."), true);
            return false;
        }
        e.offsets = offsets;
    }
    if (fields.contains("pointerSize"))
        e.pointerSize = (fields.value("pointerSize").toInt() == 4) ? 4 : 8;
    if (fields.contains("valueType"))
        e.type = mem::valueTypeFromKey(fields.value("valueType").toString());
    if (fields.contains("hexDisplay"))
        e.hex = fields.value("hexDisplay").toBool();
    if (fields.contains("signedDisplay"))
        e.signedDisplay = fields.value("signedDisplay").toBool();
    if (fields.contains("stringLength"))
        e.stringLength = std::clamp(fields.value("stringLength").toInt(), 1, 256);
    if (fields.contains("freezeMode"))
        e.freezeMode = mem::freezeModeFromKey(fields.value("freezeMode").toString());
    if (fields.contains("frozen"))
        e.frozen = fields.value("frozen").toBool();
    if (fields.contains("freezeValue"))
        e.freezeValue = fields.value("freezeValue").toString();

    CheatTableModel::Row updated;
    quint64 resolved = 0;
    bool ok = false;
    updated.value = m_demoMode ? rows[row].value : readEntryValueString(e, &resolved, &ok);
    updated.valid = m_demoMode ? rows[row].valid : ok;
    updated.displayAddress = (!m_demoMode && ok) ? mem::formatAddressWithModule(resolved, m_modules) : e.addressExpr;
    updated.entry = std::move(e);
    m_cheatTableModel->updateRow(row, updated);
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    updateTimerState();
    return true;
}

bool MemoryScanner::writeTableValue(int row, const QString &val) {
    auto &rows = m_cheatTableModel->rows();
    if (row < 0 || row >= rows.size())
        return false;
    if (m_demoMode) {
        CheatTableModel::Row updated = rows[row];
        updated.value = val;
        if (updated.entry.frozen)
            updated.entry.freezeValue = val;
        m_cheatTableModel->updateRow(row, updated);
        return true;
    }
    if (!verifyAttachedAlive()) {
        emitToast(tr("Attach to a process first."), true);
        return false;
    }
    mem::CheatEntry &e = rows[row].entry;
    bool ok = false;
    const quint64 addr = mem::resolveAddress(m_attachedPid, e.addressExpr, e.offsets, e.pointerSize, m_modules, &ok);
    if (!ok) {
        emitToast(tr("Could not resolve address %1.").arg(e.addressExpr), true);
        return false;
    }
    QByteArray bytes;
    QString err;
    if (!mem::parseWriteValue(val, e.type, e.hex, e.signedDisplay, &bytes, &err)) {
        emitToast(err, true);
        return false;
    }
    int errNo = 0;
    if (!mem::writeMemory(m_attachedPid, addr, bytes.constData(), static_cast<size_t>(bytes.size()), &errNo)) {
        emitToast(tr("Write failed: %1").arg(QString::fromLocal8Bit(std::strerror(errNo))), true);
        return false;
    }
    if (e.frozen)
        e.freezeValue = val;
    const QString formatted = mem::formatBytes(reinterpret_cast<const uint8_t *>(bytes.constData()),
                                               static_cast<size_t>(bytes.size()),
                                               e.type, e.hex, e.signedDisplay);
    m_cheatTableModel->updateDynamic(row, mem::formatAddressWithModule(addr, m_modules), formatted, true);
    saveCurrentTable();
    return true;
}

void MemoryScanner::setEntryFrozen(int row, bool frozen) {
    auto &rows = m_cheatTableModel->rows();
    if (row < 0 || row >= rows.size())
        return;
    CheatTableModel::Row updated = rows[row];
    updated.entry.frozen = frozen;
    if (frozen && updated.valid && !updated.value.isEmpty() && updated.value != "??")
        updated.entry.freezeValue = updated.value;
    m_cheatTableModel->updateRow(row, updated);
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    updateTimerState();
}

void MemoryScanner::cycleFreezeMode(int row) {
    auto &rows = m_cheatTableModel->rows();
    if (row < 0 || row >= rows.size())
        return;
    CheatTableModel::Row updated = rows[row];
    switch (updated.entry.freezeMode) {
    case mem::FreezeMode::Exact: updated.entry.freezeMode = mem::FreezeMode::AllowIncrease; break;
    case mem::FreezeMode::AllowIncrease: updated.entry.freezeMode = mem::FreezeMode::AllowDecrease; break;
    case mem::FreezeMode::AllowDecrease: updated.entry.freezeMode = mem::FreezeMode::Exact; break;
    }
    m_cheatTableModel->updateRow(row, updated);
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
}

void MemoryScanner::removeTableEntry(int row) {
    m_cheatTableModel->removeRow(row);
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    updateTimerState();
}

void MemoryScanner::clearTable() {
    m_cheatTableModel->clear();
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    updateTimerState();
}

void MemoryScanner::refreshLiveValues() {
    if (!m_attached || m_demoMode)
        return;
    if (!verifyAttachedAlive())
        return;

    // 1. Scan preview rows (batched in a single process_vm_readv syscall)
    const auto &scanRows = m_scanResultsModel->rows();
    if (!scanRows.isEmpty() && !m_scanning) {
        const size_t dispLen = mem::isStringOrAobType(m_activeType)
                                   ? static_cast<size_t>(std::clamp(m_stringMatchLen, 1, 128))
                                   : static_cast<size_t>(mem::valueTypeByteSize(m_activeType));
        QVector<quint64> addrs;
        addrs.reserve(scanRows.size());
        for (const auto &r : scanRows)
            addrs.append(r.address);
        QVector<QByteArray> bufs;
        QVector<bool> oks;
        mem::readMemoryBatch(m_attachedPid, addrs, dispLen, &bufs, &oks);
        QVector<QString> vals;
        vals.reserve(scanRows.size());
        for (int i = 0; i < scanRows.size(); ++i) {
            if (oks[i]) {
                vals.append(mem::formatBytes(reinterpret_cast<const uint8_t *>(bufs[i].constData()),
                                             dispLen, m_activeType, m_activeHex, m_activeSigned));
            } else {
                vals.append(QStringLiteral("??"));
            }
        }
        m_scanResultsModel->updateValues(vals);
    }

    // 2. Cheat table rows
    const int tableCount = m_cheatTableModel->rows().size();
    for (int i = 0; i < tableCount; ++i) {
        const mem::CheatEntry e = m_cheatTableModel->rows()[i].entry;
        quint64 resolved = 0;
        bool ok = false;
        const QString val = readEntryValueString(e, &resolved, &ok);
        m_cheatTableModel->updateDynamic(i, ok ? mem::formatAddressWithModule(resolved, m_modules) : e.addressExpr, val, ok);
    }

    // 3. Optional Hex Viewer auto-refresh (only when visible)
    if (m_hexAutoRefresh && m_hexViewVisible && m_hexBaseAddr != 0)
        refreshHexView();
}

void MemoryScanner::enforceFreezes() {
    if (!m_attached || m_demoMode)
        return;
    if (!verifyAttachedAlive())
        return;

    const auto &rows = m_cheatTableModel->rows();
    for (int i = 0; i < rows.size(); ++i) {
        const mem::CheatEntry &e = rows[i].entry;
        if (!e.frozen || e.freezeValue.isEmpty())
            continue;
        bool ok = false;
        const quint64 addr = mem::resolveAddress(m_attachedPid, e.addressExpr, e.offsets, e.pointerSize, m_modules, &ok);
        if (!ok)
            continue;
        QByteArray targetBytes;
        auto cit = m_freezeCache.constFind(e.id);
        if (cit != m_freezeCache.constEnd()
            && cit->freezeValue == e.freezeValue
            && cit->type == e.type
            && cit->hex == e.hex
            && cit->signedDisplay == e.signedDisplay) {
            targetBytes = cit->bytes;
        } else {
            if (!mem::parseWriteValue(e.freezeValue, e.type, e.hex, e.signedDisplay, &targetBytes))
                continue;
            m_freezeCache.insert(e.id, CachedFreeze{e.freezeValue, e.type, e.hex, e.signedDisplay, targetBytes});
        }
        const size_t sz = static_cast<size_t>(targetBytes.size());
        if (e.freezeMode != mem::FreezeMode::Exact && !mem::isStringOrAobType(e.type)) {
            QByteArray curBytes(static_cast<int>(sz), '\0');
            if (!mem::readMemory(m_attachedPid, addr, curBytes.data(), sz))
                continue;
            const int cmp = mem::compareBytes(reinterpret_cast<const uint8_t *>(curBytes.constData()),
                                              reinterpret_cast<const uint8_t *>(targetBytes.constData()),
                                              e.type, e.signedDisplay);
            if (e.freezeMode == mem::FreezeMode::AllowIncrease && cmp >= 0) {
                // Value grew naturally; update stored floor.
                CheatTableModel::Row updated = rows[i];
                updated.entry.freezeValue = mem::formatBytes(
                    reinterpret_cast<const uint8_t *>(curBytes.constData()), sz, e.type, e.hex, e.signedDisplay);
                updated.value = updated.entry.freezeValue;
                m_cheatTableModel->updateRow(i, updated);
                continue;
            }
            if (e.freezeMode == mem::FreezeMode::AllowDecrease && cmp <= 0) {
                CheatTableModel::Row updated = rows[i];
                updated.entry.freezeValue = mem::formatBytes(
                    reinterpret_cast<const uint8_t *>(curBytes.constData()), sz, e.type, e.hex, e.signedDisplay);
                updated.value = updated.entry.freezeValue;
                m_cheatTableModel->updateRow(i, updated);
                continue;
            }
        }
        mem::writeMemory(m_attachedPid, addr, targetBytes.constData(), sz);
    }
}

// ---------------------------------------------------------------------------
// Tier 2: Pointer Scanner
// ---------------------------------------------------------------------------

void MemoryScanner::startPointerScan(const QString &targetAddr, int maxDepth,
                                     const QString &maxOffsetHex, int maxResults) {
    if (m_demoMode)
        return;
    if (!verifyAttachedAlive()) {
        emitToast(tr("Attach to a process first."), true);
        return;
    }
    quint64 addr = 0;
    if (!mem::parseAddressNumber(targetAddr, &addr) || addr == 0) {
        emitToast(tr("Enter a valid target hex address."), true);
        return;
    }
    quint64 maxOff = 0x400;
    mem::parseAddressNumber(maxOffsetHex, &maxOff);
    maxOff = std::clamp<quint64>(maxOff, 16, 0x10000);

    joinPointerThread();
    refreshModulesInternal();
    m_pointerCancel.store(false, std::memory_order_relaxed);
    const quint64 gen = ++m_pointerGeneration;
    const qint64 pid = m_attachedPid;
    const int ptrSz = m_pointerSize;

    m_pointerScanning = true;
    m_pointerProgress = 0.0;
    m_pointerStatus = tr("Scanning for pointer chains…");
    emit pointerStateChanged();

    m_pointerThread = std::thread([this, pid, addr, maxDepth, maxOff, ptrSz, maxResults, gen]() {
        auto lastEmit = std::chrono::steady_clock::time_point{};
        QString lastStatus;
        auto progressCb = [this, gen, lastEmit, lastStatus](double frac, const QString &st) mutable {
            const auto now = std::chrono::steady_clock::now();
            if (frac < 1.0 && st == lastStatus
                && lastEmit.time_since_epoch().count() != 0
                && std::chrono::duration_cast<std::chrono::milliseconds>(now - lastEmit).count() < 40) {
                return;
            }
            lastEmit = now;
            lastStatus = st;
            QMetaObject::invokeMethod(this, [this, gen, frac, st]() {
                if (gen != m_pointerGeneration || !m_pointerScanning)
                    return;
                m_pointerProgress = frac;
                m_pointerStatus = st;
                emit pointerStateChanged();
            }, Qt::QueuedConnection);
        };
        mem::PointerScanResult res = mem::scanPointers(
            pid, addr, maxDepth, maxOff, ptrSz, maxResults, m_pointerCancel, progressCb);
        QMetaObject::invokeMethod(this, [this, gen, r = std::move(res)]() mutable {
            if (gen != m_pointerGeneration)
                return;
            m_pointerScanning = false;
            if (r.cancelled) {
                m_pointerStatus = tr("Pointer scan cancelled.");
            } else if (!r.error.isEmpty()) {
                m_pointerStatus = r.error;
                emitToast(r.error, true);
            } else {
                m_pointerProgress = 1.0;
                m_pointerResultsModel->setChains(std::move(r.chains));
                m_pointerStatus = r.truncated
                                      ? tr("Found %1 chain(s) (index capped).").arg(m_pointerResultsModel->chains().size())
                                      : tr("Found %1 pointer chain(s).").arg(m_pointerResultsModel->chains().size());
            }
            emit pointerStateChanged();
        }, Qt::QueuedConnection);
    });
}

void MemoryScanner::rescanPointers(const QString &newTargetAddr) {
    if (m_demoMode || m_pointerResultsModel->chains().isEmpty())
        return;
    if (!verifyAttachedAlive()) {
        emitToast(tr("Attach to a process first."), true);
        return;
    }
    quint64 addr = 0;
    if (!mem::parseAddressNumber(newTargetAddr, &addr) || addr == 0) {
        emitToast(tr("Enter a valid target hex address."), true);
        return;
    }
    joinPointerThread();
    refreshModulesInternal();
    m_pointerCancel.store(false, std::memory_order_relaxed);
    const quint64 gen = ++m_pointerGeneration;
    const qint64 pid = m_attachedPid;
    const QVector<mem::PointerChain> existing = m_pointerResultsModel->chains();
    const QVector<mem::ModuleInfo> mods = m_modules;

    m_pointerScanning = true;
    m_pointerProgress = 0.0;
    m_pointerStatus = tr("Rescanning pointer chains…");
    emit pointerStateChanged();

    m_pointerThread = std::thread([this, pid, existing, addr, mods, gen]() {
        auto lastEmit = std::chrono::steady_clock::time_point{};
        QString lastStatus;
        auto progressCb = [this, gen, lastEmit, lastStatus](double frac, const QString &st) mutable {
            const auto now = std::chrono::steady_clock::now();
            if (frac < 1.0 && st == lastStatus
                && lastEmit.time_since_epoch().count() != 0
                && std::chrono::duration_cast<std::chrono::milliseconds>(now - lastEmit).count() < 40) {
                return;
            }
            lastEmit = now;
            lastStatus = st;
            QMetaObject::invokeMethod(this, [this, gen, frac, st]() {
                if (gen != m_pointerGeneration || !m_pointerScanning)
                    return;
                m_pointerProgress = frac;
                m_pointerStatus = st;
                emit pointerStateChanged();
            }, Qt::QueuedConnection);
        };
        mem::PointerScanResult res = mem::rescanPointers(pid, existing, addr, mods, m_pointerCancel, progressCb);
        QMetaObject::invokeMethod(this, [this, gen, r = std::move(res)]() mutable {
            if (gen != m_pointerGeneration)
                return;
            m_pointerScanning = false;
            if (r.cancelled) {
                m_pointerStatus = tr("Rescan cancelled.");
            } else if (!r.error.isEmpty()) {
                m_pointerStatus = r.error;
                emitToast(r.error, true);
            } else {
                m_pointerProgress = 1.0;
                m_pointerResultsModel->setChains(std::move(r.chains));
                m_pointerStatus = tr("%1 pointer chain(s) still match.").arg(m_pointerResultsModel->chains().size());
            }
            emit pointerStateChanged();
        }, Qt::QueuedConnection);
    });
}

void MemoryScanner::cancelPointerScan() {
    m_pointerCancel.store(true, std::memory_order_relaxed);
}

void MemoryScanner::clearPointerResults() {
    joinPointerThread();
    m_pointerResultsModel->clear();
    m_pointerProgress = 0.0;
    m_pointerStatus.clear();
    emit pointerStateChanged();
}

void MemoryScanner::addPointerResultToTable(int row, const QString &valueType) {
    const auto &chains = m_pointerResultsModel->chains();
    if (row < 0 || row >= chains.size())
        return;
    const mem::PointerChain &c = chains[row];
    QVariantMap m;
    m.insert("description", tr("Pointer %1").arg(c.moduleName));
    m.insert("addressExpr", QStringLiteral("%1+0x%2").arg(c.moduleName, QString::number(c.moduleOffset, 16).toUpper()));
    m.insert("offsetsText", mem::formatOffsetsHex(c.offsets));
    m.insert("pointerSize", c.pointerSize);
    m.insert("valueType", valueType);
    addManualEntry(m);
}

// ---------------------------------------------------------------------------
// Tier 2: Hex Viewer & Struct Dissector
// ---------------------------------------------------------------------------

void MemoryScanner::loadHexView(const QString &addrExpr, int bytes) {
    if (m_demoMode)
        return;
    if (!verifyAttachedAlive()) {
        m_hexError = tr("Attach to a process first.");
        emit hexViewChanged();
        return;
    }
    bool ok = false;
    const quint64 addr = mem::resolveAddress(m_attachedPid, addrExpr, {}, m_pointerSize, m_modules, &ok);
    if (!ok) {
        m_hexError = tr("Could not resolve address %1.").arg(addrExpr);
        emit hexViewChanged();
        return;
    }
    m_hexBaseAddr = addr;
    m_hexPageBytes = std::clamp(bytes, 16, 4096);
    refreshHexView();
}

void MemoryScanner::refreshHexView() {
    if (!m_attached || m_demoMode || m_hexBaseAddr == 0)
        return;
    const mem::HexPage page = mem::readHexPage(m_attachedPid, m_hexBaseAddr, m_hexPageBytes);
    const bool errorChanged = (page.error != m_hexError);
    m_hexError = page.error;

    const bool canDiff = (m_hexPrevBaseAddr == m_hexBaseAddr && m_hexPrevBytes.size() == page.bytes.size());
    if (canDiff && !errorChanged && !m_hexHasHighlights && !m_hexRows.isEmpty()
        && page.bytes == m_hexPrevBytes
        && page.validMask == m_hexLastValidMask) {
        return;
    }
    bool anyChanged = false;
    QVariantList rows;
    QVector<HexRowModel::Row> modelRows;
    const int numRows = (page.bytes.size() + 15) / 16;
    rows.reserve(numRows);
    modelRows.reserve(numRows);
    for (int r = 0; r < numRows; ++r) {
        const int rowOff = r * 16;
        QVariantList byteCells;
        QString ascii;
        for (int c = 0; c < 16; ++c) {
            const int idx = rowOff + c;
            if (idx >= page.bytes.size())
                break;
            const bool valid = page.validMask[idx];
            const uint8_t b = static_cast<uint8_t>(page.bytes[idx]);
            const bool changed = valid && canDiff && (static_cast<uint8_t>(m_hexPrevBytes[idx]) != b);
            if (changed)
                anyChanged = true;
            byteCells.append(QVariantMap{
                {"addr", mem::formatHexAddress(m_hexBaseAddr + static_cast<quint64>(idx))},
                {"hex", valid ? QString::number(b, 16).toUpper().rightJustified(2, '0') : QStringLiteral("??")},
                {"valid", valid},
                {"changed", changed},
            });
            ascii.append((valid && b >= 0x20 && b <= 0x7E) ? QChar(b) : QChar('.'));
        }
        const QString rowAddr = mem::formatHexAddress(m_hexBaseAddr + static_cast<quint64>(rowOff));
        modelRows.append(HexRowModel::Row{rowAddr, byteCells, ascii});
        rows.append(QVariantMap{
            {"addr", rowAddr},
            {"bytes", std::move(byteCells)},
            {"ascii", ascii},
        });
    }
    m_hexPrevBaseAddr = m_hexBaseAddr;
    m_hexPrevBytes = page.bytes;
    m_hexLastValidMask = page.validMask;
    m_hexHasHighlights = anyChanged;
    m_hexRows = std::move(rows);
    m_hexRowModel->setRows(std::move(modelRows));
    emit hexViewChanged();
}

void MemoryScanner::stepHexPage(int deltaBytes) {
    if (m_demoMode || m_hexBaseAddr == 0)
        return;
    quint64 next = m_hexBaseAddr;
    if (deltaBytes < 0) {
        const quint64 mag = static_cast<quint64>(-deltaBytes);
        next = (next > mag) ? (next - mag) : 0;
    } else {
        next += static_cast<quint64>(deltaBytes);
    }
    m_hexBaseAddr = next;
    refreshHexView();
}

bool MemoryScanner::writeHexByte(const QString &addrHex, const QString &byteHex) {
    if (m_demoMode || !verifyAttachedAlive())
        return false;
    quint64 addr = 0;
    if (!mem::parseAddressNumber(addrHex, &addr))
        return false;
    QString s = byteHex.trimmed();
    if (s.startsWith("0x", Qt::CaseInsensitive))
        s = s.mid(2);
    bool ok = false;
    const uint v = s.toUInt(&ok, 16);
    if (!ok || v > 0xFF) {
        emitToast(tr("Enter a single hex byte (00–FF)."), true);
        return false;
    }
    const uint8_t b = static_cast<uint8_t>(v);
    int errNo = 0;
    if (!mem::writeMemory(m_attachedPid, addr, &b, 1, &errNo)) {
        emitToast(tr("Write failed: %1").arg(QString::fromLocal8Bit(std::strerror(errNo))), true);
        return false;
    }
    refreshHexView();
    return true;
}

void MemoryScanner::dissectAddress(const QString &addrExpr, int sizeBytes, bool pushHistory) {
    if (m_demoMode)
        return;
    if (!verifyAttachedAlive()) {
        m_structError = tr("Attach to a process first.");
        emit structViewChanged();
        return;
    }
    bool ok = false;
    const quint64 addr = mem::resolveAddress(m_attachedPid, addrExpr, {}, m_pointerSize, m_modules, &ok);
    if (!ok) {
        m_structError = tr("Could not resolve address %1.").arg(addrExpr);
        emit structViewChanged();
        return;
    }
    if (pushHistory && m_structBaseAddr != 0 && m_structBaseAddr != addr)
        m_structHistory.append(mem::formatHexAddress(m_structBaseAddr));

    m_structBaseAddr = addr;
    m_structSizeBytes = std::clamp(sizeBytes, 16, 4096);
    const QVector<mem::MemoryRegion> regions = mem::readRegions(m_attachedPid, false, true);
    QString err;
    const QVector<mem::StructRow> srows = mem::dissectStruct(
        m_attachedPid, addr, m_structSizeBytes, 4, m_pointerSize, regions, m_modules, &err);
    m_structError = err;
    QVariantList out;
    out.reserve(srows.size());
    for (const mem::StructRow &sr : srows) {
        out.append(QVariantMap{
            {"offset", QStringLiteral("+0x%1").arg(QString::number(sr.offset, 16).toUpper().rightJustified(3, '0'))},
            {"address", mem::formatHexAddress(sr.address)},
            {"hexBytes", sr.hexBytes},
            {"int32Val", sr.int32Val},
            {"floatVal", sr.floatVal},
            {"doubleVal", sr.doubleVal},
            {"pointerVal", sr.pointerVal},
            {"pointerTarget", sr.pointerValid ? mem::formatHexAddress(sr.pointerTarget) : QString()},
            {"pointerValid", sr.pointerValid},
            {"textPreview", sr.textPreview},
        });
    }
    m_structRows = std::move(out);
    emit structViewChanged();
}

void MemoryScanner::dissectBack() {
    if (m_structHistory.isEmpty())
        return;
    const QString prev = m_structHistory.takeLast();
    dissectAddress(prev, m_structSizeBytes, false);
}

void MemoryScanner::addStructFieldToTable(int row, const QString &valueType) {
    if (row < 0 || row >= m_structRows.size())
        return;
    const QVariantMap r = m_structRows[row].toMap();
    QVariantMap m;
    m.insert("description", tr("Field %1").arg(r.value("offset").toString()));
    m.insert("addressExpr", r.value("address").toString());
    m.insert("valueType", valueType);
    addManualEntry(m);
}

// ---------------------------------------------------------------------------
// Import / Export
// ---------------------------------------------------------------------------

bool MemoryScanner::importTableFromFile(const QString &path) {
    if (path.isEmpty())
        return false;
    QVector<mem::CheatEntry> imported;
    int skippedScripts = 0;
    QString err;
    const bool isCt = path.endsWith(".ct", Qt::CaseInsensitive);
    const bool ok = isCt ? mem::importCheatTableCt(path, &imported, &skippedScripts, &err)
                         : mem::loadTableJson(path, &imported, &err);
    if (!ok) {
        emitToast(tr("Import failed: %1").arg(err), true);
        return false;
    }
    for (mem::CheatEntry &e : imported) {
        CheatTableModel::Row row;
        quint64 resolved = 0;
        bool rok = false;
        row.value = (!m_demoMode && m_attached) ? readEntryValueString(e, &resolved, &rok) : QStringLiteral("??");
        row.valid = rok;
        row.displayAddress = (!m_demoMode && rok) ? mem::formatAddressWithModule(resolved, m_modules) : e.addressExpr;
        row.entry = std::move(e);
        m_cheatTableModel->appendRow(std::move(row));
    }
    saveCurrentTable();
    updateTimerState();
    emit cheatTableChanged();
    if (skippedScripts > 0)
        emitToast(tr("Imported %1 entry(ies) (%2 Auto Assembler script(s) skipped).").arg(imported.size()).arg(skippedScripts));
    else
        emitToast(tr("Imported %1 entry(ies).").arg(imported.size()));
    return true;
}

bool MemoryScanner::exportTableToFile(const QString &path, const QString &format) {
    if (path.isEmpty())
        return false;
    QVector<mem::CheatEntry> entries;
    entries.reserve(m_cheatTableModel->rows().size());
    for (const auto &r : m_cheatTableModel->rows())
        entries.append(r.entry);
    QString err;
    const bool useCt = (format.compare("ct", Qt::CaseInsensitive) == 0) || path.endsWith(".ct", Qt::CaseInsensitive);
    const bool ok = useCt ? mem::exportCheatTableCt(path, entries, &err)
                          : mem::saveTableJson(path, entries, &err);
    if (!ok) {
        emitToast(tr("Export failed: %1").arg(err), true);
        return false;
    }
    emitToast(tr("Exported %1 entry(ies) to %2.").arg(entries.size()).arg(QFileInfo(path).fileName()));
    return true;
}

// ---------------------------------------------------------------------------
// Demo Mode
// ---------------------------------------------------------------------------

void MemoryScanner::loadDemoData() {
    m_demoMode = true;
    stopTimers();
    m_attached = true;
    m_attachedPid = 18432;
    m_attachedName = QStringLiteral("nw (renderer)");
    m_pointerSize = 8;
    m_processes = {
        QVariantMap{{"pid", 18432}, {"name", "nw (renderer)"}, {"cmdline", "nw --type=renderer"}, {"rssKb", 421888}, {"isDescendant", true}, {"isGameCandidate", true}, {"readable", true}, {"label", "★ nw (renderer) (18432) — 412 MB"}},
        QVariantMap{{"pid", 18401}, {"name", "nw"}, {"cmdline", "nw"}, {"rssKb", 98304}, {"isDescendant", true}, {"isGameCandidate", false}, {"readable", true}, {"label", "★ nw (18401) — 96 MB"}},
    };
    m_modulesVariant = {
        QVariantMap{{"name", "nw"}, {"base", "0x55A012000000"}, {"label", "nw (0x55A012000000)"}},
    };
    m_hasScan = true;
    m_totalHitCount = 3;
    m_scanStatus = tr("Found %1 address(es).").arg(3);
    m_scanResultsModel->setRows({
        {0x7F31C042A100ULL, "0x7F31C042A100", "2500", "1250"},
        {0x7F31C08B1220ULL, "0x7F31C08B1220", "2500", "1250"},
        {0x7F31C114E008ULL, "0x7F31C114E008", "2500", "2500"},
    });
    mem::CheatEntry e1;
    e1.id = "demo-gold"; e1.description = "Party Gold"; e1.addressExpr = "nw+0x1A2B40";
    e1.offsets = {0x18, 0x40}; e1.type = mem::ValueType::Int32; e1.frozen = true; e1.freezeValue = "99999";
    mem::CheatEntry e2;
    e2.id = "demo-hp"; e2.description = "Hero HP"; e2.addressExpr = "0x7F31C042A100";
    e2.type = mem::ValueType::Float; e2.freezeMode = mem::FreezeMode::AllowIncrease;
    m_cheatTableModel->setRows({
        {e1, "0x7F31C042A0F0", "99999", true},
        {e2, "0x7F31C042A100", "450", true},
    });
    m_hexBaseAddr = 0x7F31C042A100ULL;
    QVariantList hbytes;
    for (int i = 0; i < 16; ++i)
        hbytes.append(QVariantMap{{"addr", mem::formatHexAddress(m_hexBaseAddr + i)}, {"hex", QString::number((i * 17 + 0x20) & 0xFF, 16).toUpper().rightJustified(2, '0')}, {"valid", true}, {"changed", i == 4 || i == 5}});
    m_hexRows = {QVariantMap{{"addr", "0x7F31C042A100"}, {"bytes", hbytes}, {"ascii", " ...Qbr....0...."}}};
    m_hexRowModel->setRows({HexRowModel::Row{"0x7F31C042A100", hbytes, " ...Qbr....0...."}});
    m_structBaseAddr = 0x7F31C042A100ULL;
    m_structRows = {
        QVariantMap{{"offset", "+0x000"}, {"address", "0x7F31C042A100"}, {"hexBytes", "C4 09 00 00"}, {"int32Val", "2500"}, {"floatVal", "3.5e-42"}, {"doubleVal", "0"}, {"pointerVal", ""}, {"pointerTarget", ""}, {"pointerValid", false}, {"textPreview", "...."}},
        QVariantMap{{"offset", "+0x008"}, {"address", "0x7F31C042A108"}, {"hexBytes", "00 00 E1 43"}, {"int32Val", "1138819072"}, {"floatVal", "450"}, {"doubleVal", "0"}, {"pointerVal", "nw+0x88420"}, {"pointerTarget", "0x55A012088420"}, {"pointerValid", true}, {"textPreview", "...C"}},
    };
    emit processChanged();
    emit processesChanged();
    emit scanStateChanged();
    emit cheatTableChanged();
    emit hexViewChanged();
    emit structViewChanged();
}
