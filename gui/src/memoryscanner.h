#pragma once

#include <QAbstractListModel>
#include <QHash>
#include <QObject>
#include <QStringList>
#include <QTimer>
#include <QVariantList>
#include <QVariantMap>
#include <atomic>
#include <memory>
#include <thread>
#include <vector>

#include "memoryengine.h"

class ScanResultModel : public QAbstractListModel {
    Q_OBJECT
public:
    enum Roles {
        AddressRole = Qt::UserRole + 1,
        DisplayAddressRole,
        ValueRole,
        PreviousValueRole,
        RawAddressRole,
    };

    explicit ScanResultModel(QObject *parent = nullptr);
    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    struct Row {
        quint64 address = 0;
        QString displayAddress;
        QString value;
        QString prevValue;
    };

    void setRows(QVector<Row> rows);
    void updateValues(const QVector<QString> &values);
    void clear();
    const QVector<Row> &rows() const { return m_rows; }

private:
    QVector<Row> m_rows;
};

class CheatTableModel : public QAbstractListModel {
    Q_OBJECT
public:
    enum Roles {
        IdRole = Qt::UserRole + 1,
        DescriptionRole,
        AddressExprRole,
        DisplayAddressRole,
        OffsetsTextRole,
        PointerSizeRole,
        ValueTypeRole,
        ValueRole,
        HexRole,
        SignedRole,
        StringLengthRole,
        FrozenRole,
        FreezeModeRole,
        FreezeValueRole,
        ValidRole,
        IsPointerRole,
    };

    explicit CheatTableModel(QObject *parent = nullptr);
    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    struct Row {
        mem::CheatEntry entry;
        QString displayAddress;
        QString value;
        bool valid = false;
    };

    void setRows(QVector<Row> rows);
    void appendRow(Row row);
    void removeRow(int index);
    void updateRow(int index, const Row &row);
    void updateDynamic(int index, const QString &displayAddress, const QString &value, bool valid);
    void clear();
    QVector<Row> &rows() { return m_rows; }
    const QVector<Row> &rows() const { return m_rows; }

private:
    QVector<Row> m_rows;
};

class PointerResultModel : public QAbstractListModel {
    Q_OBJECT
public:
    enum Roles {
        ExprRole = Qt::UserRole + 1,
        ModuleRole,
        OffsetHexRole,
        OffsetsTextRole,
        DepthRole,
        ResolvedAddressRole,
        PointerSizeRole,
    };

    explicit PointerResultModel(QObject *parent = nullptr);
    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    void setChains(QVector<mem::PointerChain> chains);
    void clear();
    const QVector<mem::PointerChain> &chains() const { return m_chains; }

private:
    QVector<mem::PointerChain> m_chains;
};

class HexRowModel : public QAbstractListModel {
    Q_OBJECT
public:
    enum Roles {
        AddrRole = Qt::UserRole + 1,
        BytesRole,
        AsciiRole,
    };

    struct Row {
        QString addr;
        QVariantList bytes;
        QString ascii;

        bool operator==(const Row &o) const {
            return addr == o.addr && ascii == o.ascii && bytes == o.bytes;
        }
    };

    explicit HexRowModel(QObject *parent = nullptr) : QAbstractListModel(parent) {}

    int rowCount(const QModelIndex &parent = QModelIndex()) const override;
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    // Diff-updates unchanged rows in-place via dataChanged() so ListView keeps
    // delegates and scroll position intact during 250ms hex auto-refresh.
    void setRows(QVector<Row> rows);
    void clear();
    bool isEmpty() const { return m_rows.isEmpty(); }
    int size() const { return m_rows.size(); }

private:
    QVector<Row> m_rows;
};

// Qt controller for Migaki's cross-runner Memory Scanner & Cheat Table.
// All heavy memory scans and pointer scans run off the GUI thread.
class MemoryScanner : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool attached READ attached NOTIFY processChanged)
    Q_PROPERTY(qint64 attachedPid READ attachedPid NOTIFY processChanged)
    Q_PROPERTY(QString attachedName READ attachedName NOTIFY processChanged)
    Q_PROPERTY(bool paused READ paused NOTIFY processChanged)
    Q_PROPERTY(QString accessError READ accessError NOTIFY processChanged)
    Q_PROPERTY(QVariantList processes READ processes NOTIFY processesChanged)
    Q_PROPERTY(QVariantMap suggestedProcess READ suggestedProcess NOTIFY processesChanged)
    Q_PROPERTY(int pointerSize READ pointerSize NOTIFY processChanged)
    Q_PROPERTY(QVariantList modules READ modules NOTIFY processChanged)

    Q_PROPERTY(bool scanning READ scanning NOTIFY scanStateChanged)
    Q_PROPERTY(double scanProgress READ scanProgress NOTIFY scanStateChanged)
    Q_PROPERTY(QString scanStatus READ scanStatus NOTIFY scanStateChanged)
    Q_PROPERTY(bool hasScan READ hasScan NOTIFY scanStateChanged)
    Q_PROPERTY(bool canUndo READ canUndo NOTIFY scanStateChanged)
    Q_PROPERTY(int totalHitCount READ totalHitCount NOTIFY scanStateChanged)
    Q_PROPERTY(bool snapshotActive READ snapshotActive NOTIFY scanStateChanged)
    Q_PROPERTY(QString activeValueType READ activeValueType NOTIFY scanStateChanged)
    Q_PROPERTY(QAbstractListModel *scanResultsModel READ scanResultsModel CONSTANT)

    Q_PROPERTY(QAbstractListModel *cheatTableModel READ cheatTableModel CONSTANT)
    Q_PROPERTY(int cheatCount READ cheatCount NOTIFY cheatTableChanged)
    Q_PROPERTY(int frozenCount READ frozenCount NOTIFY cheatTableChanged)
    Q_PROPERTY(int freezeIntervalMs READ freezeIntervalMs WRITE setFreezeIntervalMs NOTIFY cheatTableChanged)
    Q_PROPERTY(bool refreshActive READ refreshActive WRITE setRefreshActive NOTIFY refreshActiveChanged)

    Q_PROPERTY(bool pointerScanning READ pointerScanning NOTIFY pointerStateChanged)
    Q_PROPERTY(double pointerProgress READ pointerProgress NOTIFY pointerStateChanged)
    Q_PROPERTY(QString pointerStatus READ pointerStatus NOTIFY pointerStateChanged)
    Q_PROPERTY(QAbstractListModel *pointerResultsModel READ pointerResultsModel CONSTANT)
    Q_PROPERTY(int pointerResultCount READ pointerResultCount NOTIFY pointerStateChanged)

    Q_PROPERTY(QString hexBaseAddress READ hexBaseAddress NOTIFY hexViewChanged)
    Q_PROPERTY(QVariantList hexRows READ hexRows NOTIFY hexViewChanged)
    Q_PROPERTY(QAbstractListModel *hexRowsModel READ hexRowsModel CONSTANT)
    Q_PROPERTY(int hexRowCount READ hexRowCount NOTIFY hexViewChanged)
    Q_PROPERTY(QString hexError READ hexError NOTIFY hexViewChanged)
    Q_PROPERTY(bool hexAutoRefresh READ hexAutoRefresh WRITE setHexAutoRefresh NOTIFY hexViewChanged)
    Q_PROPERTY(bool hexViewVisible READ hexViewVisible WRITE setHexViewVisible NOTIFY hexViewVisibleChanged)

    Q_PROPERTY(QString structBaseAddress READ structBaseAddress NOTIFY structViewChanged)
    Q_PROPERTY(QVariantList structRows READ structRows NOTIFY structViewChanged)
    Q_PROPERTY(QStringList structHistory READ structHistory NOTIFY structViewChanged)
    Q_PROPERTY(QString structError READ structError NOTIFY structViewChanged)

public:
    explicit MemoryScanner(QObject *parent = nullptr);
    ~MemoryScanner() override;

    bool attached() const { return m_attached; }
    qint64 attachedPid() const { return m_attachedPid; }
    QString attachedName() const { return m_attachedName; }
    bool paused() const { return m_paused; }
    QString accessError() const { return m_accessError; }
    QVariantList processes() const { return m_processes; }
    QVariantMap suggestedProcess() const;
    int pointerSize() const { return m_pointerSize; }
    QVariantList modules() const { return m_modulesVariant; }

    bool scanning() const { return m_scanning; }
    double scanProgress() const { return m_scanProgress; }
    QString scanStatus() const { return m_scanStatus; }
    bool hasScan() const { return m_hasScan; }
    bool canUndo() const { return m_hasUndo; }
    int totalHitCount() const { return m_totalHitCount; }
    bool snapshotActive() const { return m_snapshotActive; }
    QString activeValueType() const { return mem::valueTypeToKey(m_activeType); }
    QAbstractListModel *scanResultsModel() const { return m_scanResultsModel; }

    QAbstractListModel *cheatTableModel() const { return m_cheatTableModel; }
    int cheatCount() const { return m_cheatTableModel->rows().size(); }
    int frozenCount() const;
    int freezeIntervalMs() const { return m_freezeIntervalMs; }
    void setFreezeIntervalMs(int ms);
    bool refreshActive() const { return m_refreshActive; }
    void setRefreshActive(bool active);

    bool pointerScanning() const { return m_pointerScanning; }
    double pointerProgress() const { return m_pointerProgress; }
    QString pointerStatus() const { return m_pointerStatus; }
    QAbstractListModel *pointerResultsModel() const { return m_pointerResultsModel; }
    int pointerResultCount() const { return m_pointerResultsModel->chains().size(); }

    QString hexBaseAddress() const { return mem::formatHexAddress(m_hexBaseAddr); }
    QVariantList hexRows() const { return m_hexRows; }
    QAbstractListModel *hexRowsModel() const { return m_hexRowModel; }
    int hexRowCount() const { return m_hexRowModel->size(); }
    QString hexError() const { return m_hexError; }
    bool hexAutoRefresh() const { return m_hexAutoRefresh; }
    void setHexAutoRefresh(bool on);
    bool hexViewVisible() const { return m_hexViewVisible; }
    void setHexViewVisible(bool visible);

    QString structBaseAddress() const { return mem::formatHexAddress(m_structBaseAddr); }
    QVariantList structRows() const { return m_structRows; }
    QStringList structHistory() const { return m_structHistory; }
    QString structError() const { return m_structError; }

    // Backend integration
    void setGameContext(const QString &gid, const QString &configDir,
                        const QString &gamePath, const QString &runner,
                        qint64 gameRootPid);
    void setRunningGame(const QString &gid, qint64 gameRootPid,
                        const QString &gamePath, const QString &runner);
    void onGameStopped();
    void loadDemoData();
    QString currentCheatFilePath() const;

    // QML invokables
    Q_INVOKABLE void refreshProcesses();
    void refreshProcessesAsync();
    Q_INVOKABLE bool autoAttach();
    Q_INVOKABLE bool attachPid(qint64 pid);
    Q_INVOKABLE void detach();
    Q_INVOKABLE void togglePause();

    Q_INVOKABLE void firstScan(const QVariantMap &optsMap);
    Q_INVOKABLE void nextScan(const QVariantMap &optsMap);
    Q_INVOKABLE void undoScan();
    Q_INVOKABLE void resetScan();
    Q_INVOKABLE void cancelScan();

    Q_INVOKABLE void addScanHitToTable(int row);
    Q_INVOKABLE bool addManualEntry(const QVariantMap &entryMap);
    Q_INVOKABLE bool updateTableEntry(int row, const QVariantMap &fields);
    Q_INVOKABLE bool writeTableValue(int row, const QString &val);
    Q_INVOKABLE void setEntryFrozen(int row, bool frozen);
    Q_INVOKABLE void cycleFreezeMode(int row);
    Q_INVOKABLE void removeTableEntry(int row);
    Q_INVOKABLE void clearTable();

    Q_INVOKABLE void startPointerScan(const QString &targetAddr, int maxDepth = 3,
                                      const QString &maxOffsetHex = "0x400",
                                      int maxResults = 500);
    Q_INVOKABLE void rescanPointers(const QString &newTargetAddr);
    Q_INVOKABLE void cancelPointerScan();
    Q_INVOKABLE void clearPointerResults();
    Q_INVOKABLE void addPointerResultToTable(int row, const QString &valueType = "int32");

    Q_INVOKABLE void loadHexView(const QString &addrExpr, int bytes = 256);
    Q_INVOKABLE void refreshHexView();
    Q_INVOKABLE void stepHexPage(int deltaBytes);
    Q_INVOKABLE bool writeHexByte(const QString &addrHex, const QString &byteHex);

    Q_INVOKABLE void dissectAddress(const QString &addrExpr, int sizeBytes = 256,
                                    bool pushHistory = false);
    Q_INVOKABLE void dissectBack();
    Q_INVOKABLE void addStructFieldToTable(int row, const QString &valueType = "int32");

    Q_INVOKABLE bool importTableFromFile(const QString &path);
    Q_INVOKABLE bool exportTableToFile(const QString &path, const QString &format = "ct");

signals:
    void processChanged();
    void processesChanged();
    void scanStateChanged();
    void cheatTableChanged();
    void refreshActiveChanged();
    void pointerStateChanged();
    void hexViewChanged();
    void hexViewVisibleChanged();
    void structViewChanged();
    void toastRequested(const QString &message, bool isError);

private:
    void joinScanThread();
    void joinPointerThread();
    void joinProcThread();
    void stopTimers();
    void updateTimerState();
    void refreshLiveValues();
    void enforceFreezes();
    void refreshModulesInternal();
    void populateScanPreview();
    void saveCurrentTable();
    void loadCurrentTable();
    void emitToast(const QString &msg, bool isError = false);
    mem::ScanOptions parseScanOptions(const QVariantMap &map) const;
    QString readEntryValueString(const mem::CheatEntry &entry, quint64 *resolvedOut = nullptr,
                                 bool *validOut = nullptr) const;
    bool verifyAttachedAlive();
    void unpauseIfNeeded();

    static constexpr int kMaxPreviewRows = 250;

    bool m_demoMode = false;
    QString m_gid;
    QString m_configDir;
    QString m_gamePath;
    QString m_runner;
    qint64 m_gameRootPid = 0;
    qint64 m_runningGameRootPid = 0;
    QString m_runningGamePath;
    QString m_runningRunner;

    bool m_attached = false;
    qint64 m_attachedPid = 0;
    QString m_attachedName;
    bool m_paused = false;
    QString m_accessError;
    int m_pointerSize = 8;
    QVector<mem::ModuleInfo> m_modules;
    QVariantList m_modulesVariant;
    QVariantList m_processes;

    // Scan state
    bool m_scanning = false;
    double m_scanProgress = 0.0;
    QString m_scanStatus;
    bool m_hasScan = false;
    bool m_hasUndo = false;
    bool m_snapshotActive = false;
    int m_totalHitCount = 0;
    int m_stringMatchLen = 0;
    mem::ValueType m_activeType = mem::ValueType::Int32;
    bool m_activeHex = false;
    bool m_activeSigned = true;
    std::shared_ptr<const std::vector<mem::ScanHit>> m_hits;
    std::shared_ptr<const std::vector<mem::RegionSnapshot>> m_snapshots;
    std::shared_ptr<const std::vector<mem::ScanHit>> m_undoHits;
    std::shared_ptr<const std::vector<mem::RegionSnapshot>> m_undoSnapshots;
    bool m_undoSnapshotActive = false;
    int m_undoStringMatchLen = 0;
    mem::ValueType m_undoType = mem::ValueType::Int32;

    std::atomic<bool> m_scanCancel{false};
    quint64 m_scanGeneration = 0;
    std::thread m_scanThread;

    std::atomic<quint64> m_procGen{0};
    std::atomic<bool> m_procBusy{false};
    std::thread m_procThread;

    struct CachedFreeze {
        QString freezeValue;
        mem::ValueType type = mem::ValueType::Int32;
        bool hex = false;
        bool signedDisplay = true;
        QByteArray bytes;
    };
    QHash<QString, CachedFreeze> m_freezeCache;

    // Models
    ScanResultModel *m_scanResultsModel = nullptr;
    CheatTableModel *m_cheatTableModel = nullptr;
    PointerResultModel *m_pointerResultsModel = nullptr;

    // Timers
    bool m_refreshActive = false;
    int m_freezeIntervalMs = 75;
    QTimer m_refreshTimer;
    QTimer m_freezeTimer;
    QTimer m_processPollTimer;

    // Pointer scanner
    bool m_pointerScanning = false;
    double m_pointerProgress = 0.0;
    QString m_pointerStatus;
    std::atomic<bool> m_pointerCancel{false};
    quint64 m_pointerGeneration = 0;
    std::thread m_pointerThread;

    // Hex viewer
    quint64 m_hexBaseAddr = 0;
    int m_hexPageBytes = 256;
    QByteArray m_hexPrevBytes;
    quint64 m_hexPrevBaseAddr = 0;
    QVariantList m_hexRows;
    HexRowModel *m_hexRowModel = nullptr;
    QString m_hexError;
    bool m_hexAutoRefresh = false;
    bool m_hexViewVisible = false;
    bool m_hexHasHighlights = false;
    QVector<bool> m_hexLastValidMask;

    // Struct dissector
    quint64 m_structBaseAddr = 0;
    int m_structSizeBytes = 256;
    QVariantList m_structRows;
    QStringList m_structHistory;
    QString m_structError;
};
