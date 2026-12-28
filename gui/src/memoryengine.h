#pragma once

#include <QByteArray>
#include <QString>
#include <QVector>
#include <array>
#include <atomic>
#include <cstdint>
#include <functional>
#include <vector>

namespace mem {

enum class ValueType {
    Int8,
    Int16,
    Int32,
    Int64,
    Float,
    Double,
    StringUtf8,
    StringUtf16,
    StringShiftJis,
    ByteArray,
};

enum class ScanMode {
    Exact,
    UnknownInitial,
    Increased,
    Decreased,
    IncreasedBy,
    DecreasedBy,
    Changed,
    Unchanged,
    GreaterThan,
    LessThan,
    Between,
};

enum class FreezeMode {
    Exact,
    AllowIncrease,
    AllowDecrease,
};

struct ProcessInfo {
    qint64 pid = 0;
    qint64 ppid = 0;
    QString name;
    QString cmdline;
    QString exePath;
    quint64 rssKb = 0;
    bool isDescendant = false;
    bool isGameCandidate = false;
    bool readable = false;
    int score = 0;
};

struct MemoryRegion {
    quint64 start = 0;
    quint64 end = 0;
    bool readable = false;
    bool writable = false;
    bool executable = false;
    bool isPrivate = false;
    quint64 offset = 0;
    QString pathname;
};

struct ModuleInfo {
    QString name;
    QString path;
    quint64 base = 0;
    quint64 end = 0;
    quint64 prefixMaxEnd = 0;
};

struct ScanHit {
    quint64 address = 0;
    std::array<uint8_t, 8> prevBytes{};
    uint8_t byteLen = 0;
};

struct RegionSnapshot {
    quint64 start = 0;
    QByteArray data;
};

struct ScanOptions {
    ValueType type = ValueType::Int32;
    ScanMode mode = ScanMode::Exact;
    QString value1;
    QString value2;
    bool hexInput = false;
    bool signedValues = true;
    bool caseSensitive = false;
    bool fastScan = true;
    bool writableOnly = true;
    bool includeExecutable = false;
    bool floatRounded = true;
    quint64 startAddr = 0;
    quint64 endAddr = ~0ULL;
};

struct ScanResult {
    bool cancelled = false;
    bool truncated = false;
    bool hitLimitReached = false;
    QString error;
    std::vector<ScanHit> hits;
    std::vector<RegionSnapshot> snapshots;
    quint64 bytesScanned = 0;
    int stringMatchLen = 0;
};

struct CheatEntry {
    QString id;
    QString description;
    QString addressExpr;
    QVector<qint64> offsets;
    int pointerSize = 8;
    ValueType type = ValueType::Int32;
    bool hex = false;
    bool signedDisplay = true;
    int stringLength = 32;
    bool frozen = false;
    FreezeMode freezeMode = FreezeMode::Exact;
    QString freezeValue;
};

struct PointerChain {
    QString moduleName;
    quint64 moduleOffset = 0;
    QVector<qint64> offsets;
    int pointerSize = 8;
    quint64 resolvedAddress = 0;
};

struct PointerScanResult {
    bool cancelled = false;
    bool truncated = false;
    QString error;
    QVector<PointerChain> chains;
};

struct HexPage {
    quint64 baseAddress = 0;
    QByteArray bytes;
    QVector<bool> validMask;
    QString error;
};

struct StructRow {
    quint64 offset = 0;
    quint64 address = 0;
    QString hexBytes;
    QString int32Val;
    QString floatVal;
    QString doubleVal;
    QString pointerVal;
    quint64 pointerTarget = 0;
    bool pointerValid = false;
    QString textPreview;
};

using ProgressCallback = std::function<void(double fraction, const QString &status)>;

constexpr size_t kMaxSnapshotBytes = 512ULL * 1024ULL * 1024ULL; // 512 MB cap
constexpr size_t kMaxScanHits = 2000000ULL;

// Enum/key helpers
QString valueTypeToKey(ValueType type);
ValueType valueTypeFromKey(const QString &key);
int valueTypeByteSize(ValueType type);
bool isStringOrAobType(ValueType type);
bool isIntegerType(ValueType type);
bool isFloatType(ValueType type);

QString scanModeToKey(ScanMode mode);
ScanMode scanModeFromKey(const QString &key);

QString freezeModeToKey(FreezeMode mode);
FreezeMode freezeModeFromKey(const QString &key);

// Process & /proc helpers
QVector<ProcessInfo> listUserProcesses(qint64 rootPid,
                                       const QString &gamePathHint = {},
                                       const QString &runnerHint = {});
bool probeProcessAccess(qint64 pid, QString *errorMessage = nullptr);
bool processAlive(qint64 pid);
int detectPointerSize(qint64 pid, const QVector<MemoryRegion> &regions);
bool setProcessPaused(qint64 pid, bool paused, QString *errorMessage = nullptr);

// Memory I/O & region/module parsing
bool readMemory(qint64 pid, quint64 addr, void *buf, size_t len, int *errNo = nullptr);
void readMemoryBatch(qint64 pid, const QVector<quint64> &addrs, size_t elemSize,
                     QVector<QByteArray> *outBufs, QVector<bool> *outOk);
bool writeMemory(qint64 pid, quint64 addr, const void *buf, size_t len, int *errNo = nullptr);
QVector<MemoryRegion> readRegions(qint64 pid, bool writableOnly, bool includeExecutable,
                                  quint64 startAddr = 0, quint64 endAddr = ~0ULL,
                                  QString *errorMessage = nullptr);
QVector<ModuleInfo> readModules(qint64 pid);
void readRegionsAndModules(qint64 pid, QVector<MemoryRegion> *outRegions,
                           QVector<ModuleInfo> *outModules,
                           bool writableOnly = false, bool includeExecutable = true,
                           QString *errorMessage = nullptr);
QString formatHexAddress(quint64 addr);
QString formatAddressWithModule(quint64 addr, const QVector<ModuleInfo> &modules);
QString formatPointerExpr(const PointerChain &chain);
QString formatOffsetsHex(const QVector<qint64> &offsets);
QVector<qint64> parseOffsetsHex(const QString &text, bool *ok = nullptr);
bool parseAddressNumber(const QString &text, quint64 *out);
quint64 resolveAddress(qint64 pid, const QString &expr, const QVector<qint64> &offsets,
                       int pointerSize, const QVector<ModuleInfo> &modules,
                       bool *ok = nullptr);

// Value parsing, encoding, formatting
bool parseScalarValue(const QString &text, ValueType type, bool hexInput,
                      bool signedValues, QByteArray *outBytes);
bool parseAoBPattern(const QString &text, QByteArray *outBytes, QByteArray *outMask);
bool encodeStringValue(const QString &text, ValueType type, QByteArray *outBytes,
                       QString *errorMessage = nullptr);
QString formatBytes(const uint8_t *data, size_t len, ValueType type,
                    bool hexDisplay, bool signedDisplay);
bool parseWriteValue(const QString &text, ValueType type, bool hexInput,
                     bool signedValues, QByteArray *outBytes,
                     QString *errorMessage = nullptr);
int compareBytes(const uint8_t *a, const uint8_t *b, ValueType type, bool signedValues);

// Scanner algorithms
ScanResult firstScan(qint64 pid, const ScanOptions &opts,
                     const std::atomic<bool> &cancelFlag,
                     const ProgressCallback &progressCb = {});
ScanResult nextScanFromSnapshots(qint64 pid,
                                 const std::vector<RegionSnapshot> &snapshots,
                                 const ScanOptions &opts,
                                 const std::atomic<bool> &cancelFlag,
                                 const ProgressCallback &progressCb = {});
ScanResult nextScanFromHits(qint64 pid,
                            const std::vector<ScanHit> &prevHits,
                            const ScanOptions &opts,
                            const std::atomic<bool> &cancelFlag,
                            const ProgressCallback &progressCb = {});

// Tier 2: Pointer Scanner
PointerScanResult scanPointers(qint64 pid, quint64 targetAddr,
                               int maxDepth, quint64 maxOffset,
                               int pointerSize, int maxResults,
                               const std::atomic<bool> &cancelFlag,
                               const ProgressCallback &progressCb = {});
PointerScanResult rescanPointers(qint64 pid,
                                 const QVector<PointerChain> &existingChains,
                                 quint64 newTargetAddr,
                                 const QVector<ModuleInfo> &modules,
                                 const std::atomic<bool> &cancelFlag,
                                 const ProgressCallback &progressCb = {});

// Tier 2: Hex Viewer & Struct Dissector
HexPage readHexPage(qint64 pid, quint64 baseAddr, int byteCount);
QVector<StructRow> dissectStruct(qint64 pid, quint64 baseAddr, int sizeBytes,
                                 int stride, int pointerSize,
                                 const QVector<MemoryRegion> &regions,
                                 const QVector<ModuleInfo> &modules,
                                 QString *errorMessage = nullptr);

// Tier 2: Persistence (.json) and Cheat Engine (.CT XML)
bool saveTableJson(const QString &path, const QVector<CheatEntry> &entries,
                   QString *errorMessage = nullptr);
bool loadTableJson(const QString &path, QVector<CheatEntry> *outEntries,
                   QString *errorMessage = nullptr);
bool importCheatTableCt(const QString &path, QVector<CheatEntry> *outEntries,
                        int *skippedScripts = nullptr,
                        QString *errorMessage = nullptr);
bool exportCheatTableCt(const QString &path, const QVector<CheatEntry> &entries,
                        QString *errorMessage = nullptr);

} // namespace mem
