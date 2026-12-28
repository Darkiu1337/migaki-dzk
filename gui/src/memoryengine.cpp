#include "memoryengine.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSaveFile>
#include <QSet>
#include <QUuid>
#include <QXmlStreamReader>
#include <QXmlStreamWriter>

#include <algorithm>
#include <array>
#include <cctype>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cmath>
#include <csignal>
#include <cstring>
#include <fcntl.h>
#include <iconv.h>
#include <limits>
#include <mutex>
#include <queue>
#include <sys/stat.h>
#include <sys/uio.h>
#include <thread>
#include <type_traits>
#include <unistd.h>
#include <unordered_set>

namespace mem {

namespace {

constexpr size_t kReadChunkBytes = 2ULL * 1024ULL * 1024ULL;
constexpr size_t kCoalesceSpanBytes = 64ULL * 1024ULL;

struct IconvGuard {
    iconv_t cd = reinterpret_cast<iconv_t>(-1);
    explicit IconvGuard(const char *to, const char *from)
        : cd(::iconv_open(to, from)) {}
    ~IconvGuard() {
        if (valid())
            ::iconv_close(cd);
    }
    bool valid() const { return cd != reinterpret_cast<iconv_t>(-1); }
    IconvGuard(const IconvGuard &) = delete;
    IconvGuard &operator=(const IconvGuard &) = delete;
};

QByteArray readProcFile(const QString &path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly))
        return {};
    return f.readAll();
}

bool parseStatPpid(const QByteArray &statData, qint64 *ppidOut, QString *stateOut = nullptr) {
    const int closeIdx = statData.lastIndexOf(')');
    if (closeIdx < 0 || closeIdx + 2 >= statData.size())
        return false;
    const QList<QByteArray> fields = statData.mid(closeIdx + 2).trimmed().split(' ');
    if (fields.size() < 2)
        return false;
    if (stateOut)
        *stateOut = QString::fromLatin1(fields[0]);
    bool ok = false;
    const qint64 ppid = fields[1].toLongLong(&ok);
    if (!ok)
        return false;
    if (ppidOut)
        *ppidOut = ppid;
    return true;
}

quint64 parseStatusRssKb(const QByteArray &statusData) {
    const QList<QByteArray> lines = statusData.split('\n');
    for (const QByteArray &line : lines) {
        if (line.startsWith("VmRSS:")) {
            const QList<QByteArray> parts = line.mid(6).trimmed().split(' ');
            if (!parts.isEmpty()) {
                bool ok = false;
                const quint64 v = parts[0].toULongLong(&ok);
                if (ok)
                    return v;
            }
            break;
        }
    }
    return 0;
}

bool isWrapperProcessName(const QString &lowerName) {
    static const QSet<QString> wrappers{
        "bash", "sh", "dash", "zsh", "fish",
        "gamescope", "gamescopereaper", "umu-run", "pressure-vessel",
        "pv-adverb", "pv-bwrap", "bwrap", "srt-bwrap", "python", "python3",
        "steam-runtime-launcher-service",
        "wineserver", "wineserver64", "wine64-preloader", "wine-preloader",
        "services.exe", "winedevice.exe", "svchost.exe", "plugplay.exe",
        "explorer.exe", "rpcss.exe", "conhost.exe", "wineboot.exe",
        "tabtip.exe", "start.exe", "steam.exe", "lsass.exe", "umu.exe",
        "winedbg.exe", "msiexec.exe", "rundll32.exe", "regedit.exe", "cmd.exe",
        "unitycrashhandler64.exe", "unitycrashhandler32.exe", "crashpad_handler",
        "migaki", "migaki-gui",
        "systemd", "dbus-daemon", "pipewire", "wireplumber", "hyprland",
        "wl-paste", "wl-copy", "xdg-desktop-portal", "xdg-dbus-proxy",
    };
    return wrappers.contains(lowerName);
}

bool isDesktopNoiseName(const QString &lowerName) {
    static const QSet<QString> noise{
        "brave", "chromium", "chrome", "firefox", "zen-bin", "electron",
        "antigravity", "language_server", "quickshell", "waybar",
        "kitty", "alacritty", "ghostty", "foot", "wezterm",
        "code", "node", "discord", "vesktop", "spotify", "obsidian",
        "pipewire", "wireplumber",
    };
    return noise.contains(lowerName);
}

int decimalPlaces(const QString &raw) {
    QString s = raw.trimmed();
    const int ePos = s.indexOf(QRegularExpression("[eE]"));
    if (ePos >= 0)
        s = s.left(ePos);
    const int dot = s.indexOf('.');
    if (dot < 0)
        return 0;
    return std::max(0, static_cast<int>(s.size() - dot - 1));
}

bool parseDoubleWithTolerance(const QString &text, bool isFloat, bool rounded,
                              double *valOut, double *tolOut) {
    bool ok = false;
    const double v = text.trimmed().toDouble(&ok);
    if (!ok || !std::isfinite(v))
        return false;
    if (valOut)
        *valOut = v;
    if (tolOut) {
        if (rounded) {
            const int dp = std::min(decimalPlaces(text), isFloat ? 7 : 15);
            const double eps = isFloat ? 1e-4 * std::max(1.0, std::fabs(v))
                                       : 1e-11 * std::max(1.0, std::fabs(v));
            *tolOut = 0.5 * std::pow(10.0, -dp) + eps;
        } else {
            *tolOut = isFloat ? 1e-5 * std::max(1.0, std::fabs(v))
                              : 1e-12 * std::max(1.0, std::fabs(v));
        }
    }
    return true;
}

template <typename T>
T loadLE(const uint8_t *p) {
    T v{};
    std::memcpy(&v, p, sizeof(T));
    return v;
}

template <typename T>
void storeLE(uint8_t *p, T v) {
    std::memcpy(p, &v, sizeof(T));
}

bool matchNumericBytes(const uint8_t *cur, const uint8_t *prev,
                       ValueType type, ScanMode mode,
                       bool signedValues, bool hasV1, bool hasV2,
                       const QByteArray &v1Bytes, const QByteArray &v2Bytes,
                       double f1, double f1Tol, double f2) {
    if (isFloatType(type)) {
        const double c = (type == ValueType::Float)
                             ? static_cast<double>(loadLE<float>(cur))
                             : loadLE<double>(cur);
        if (std::isnan(c))
            return false;
        const double p = prev ? ((type == ValueType::Float)
                                     ? static_cast<double>(loadLE<float>(prev))
                                     : loadLE<double>(prev))
                              : 0.0;
        switch (mode) {
        case ScanMode::Exact:
            return hasV1 && std::fabs(c - f1) <= f1Tol;
        case ScanMode::Changed:
            return prev && std::fabs(c - p) > 1e-7;
        case ScanMode::Unchanged:
            return prev && (std::fabs(c - p) <= 1e-7 || (std::isnan(c) && std::isnan(p)));
        case ScanMode::Increased:
            return prev && !std::isnan(p) && c > p + 1e-7;
        case ScanMode::Decreased:
            return prev && !std::isnan(p) && c < p - 1e-7;
        case ScanMode::IncreasedBy:
            return prev && hasV1 && !std::isnan(p) && std::fabs((c - p) - f1) <= std::max(f1Tol, 1e-4);
        case ScanMode::DecreasedBy:
            return prev && hasV1 && !std::isnan(p) && std::fabs((p - c) - f1) <= std::max(f1Tol, 1e-4);
        case ScanMode::GreaterThan:
            return hasV1 && c > f1;
        case ScanMode::LessThan:
            return hasV1 && c < f1;
        case ScanMode::Between: {
            if (!hasV1 || !hasV2)
                return false;
            const double lo = std::min(f1, f2);
            const double hi = std::max(f1, f2);
            return c >= lo && c <= hi;
        }
        case ScanMode::UnknownInitial:
            return true;
        }
        return false;
    }

    auto readS = [&](const uint8_t *ptr) -> int64_t {
        switch (type) {
        case ValueType::Int8: return static_cast<int64_t>(loadLE<int8_t>(ptr));
        case ValueType::Int16: return static_cast<int64_t>(loadLE<int16_t>(ptr));
        case ValueType::Int32: return static_cast<int64_t>(loadLE<int32_t>(ptr));
        case ValueType::Int64: return loadLE<int64_t>(ptr);
        default: return 0;
        }
    };
    auto readU = [&](const uint8_t *ptr) -> uint64_t {
        switch (type) {
        case ValueType::Int8: return static_cast<uint64_t>(loadLE<uint8_t>(ptr));
        case ValueType::Int16: return static_cast<uint64_t>(loadLE<uint16_t>(ptr));
        case ValueType::Int32: return static_cast<uint64_t>(loadLE<uint32_t>(ptr));
        case ValueType::Int64: return loadLE<uint64_t>(ptr);
        default: return 0;
        }
    };

    const size_t sz = static_cast<size_t>(valueTypeByteSize(type));
    const uint8_t *p1 = reinterpret_cast<const uint8_t *>(v1Bytes.constData());
    const uint8_t *p2 = reinterpret_cast<const uint8_t *>(v2Bytes.constData());

    switch (mode) {
    case ScanMode::Exact:
        return hasV1 && static_cast<size_t>(v1Bytes.size()) >= sz && std::memcmp(cur, p1, sz) == 0;
    case ScanMode::Changed:
        return prev && std::memcmp(cur, prev, sz) != 0;
    case ScanMode::Unchanged:
        return prev && std::memcmp(cur, prev, sz) == 0;
    case ScanMode::Increased:
        if (!prev)
            return false;
        return signedValues ? (readS(cur) > readS(prev)) : (readU(cur) > readU(prev));
    case ScanMode::Decreased:
        if (!prev)
            return false;
        return signedValues ? (readS(cur) < readS(prev)) : (readU(cur) < readU(prev));
    case ScanMode::IncreasedBy:
        if (!prev || !hasV1 || static_cast<size_t>(v1Bytes.size()) < sz)
            return false;
        return signedValues ? (readS(cur) - readS(prev) == readS(p1))
                            : (readU(cur) - readU(prev) == readU(p1));
    case ScanMode::DecreasedBy:
        if (!prev || !hasV1 || static_cast<size_t>(v1Bytes.size()) < sz)
            return false;
        return signedValues ? (readS(prev) - readS(cur) == readS(p1))
                            : (readU(prev) - readU(cur) == readU(p1));
    case ScanMode::GreaterThan:
        if (!hasV1 || static_cast<size_t>(v1Bytes.size()) < sz)
            return false;
        return signedValues ? (readS(cur) > readS(p1)) : (readU(cur) > readU(p1));
    case ScanMode::LessThan:
        if (!hasV1 || static_cast<size_t>(v1Bytes.size()) < sz)
            return false;
        return signedValues ? (readS(cur) < readS(p1)) : (readU(cur) < readU(p1));
    case ScanMode::Between: {
        if (!hasV1 || !hasV2 || static_cast<size_t>(v1Bytes.size()) < sz || static_cast<size_t>(v2Bytes.size()) < sz)
            return false;
        if (signedValues) {
            const int64_t c = readS(cur);
            const int64_t a = readS(p1);
            const int64_t b = readS(p2);
            return c >= std::min(a, b) && c <= std::max(a, b);
        }
        const uint64_t c = readU(cur);
        const uint64_t a = readU(p1);
        const uint64_t b = readU(p2);
        return c >= std::min(a, b) && c <= std::max(a, b);
    }
    case ScanMode::UnknownInitial:
        return true;
    }
    return false;
}

static inline uint8_t asciiLower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? static_cast<uint8_t>(c + 32) : c;
}

bool bytesEqualCI(const uint8_t *hay, const uint8_t *needleLower, size_t len, bool isUtf16) {
    if (isUtf16) {
        for (size_t i = 0; i + 1 < len; i += 2) {
            const uint16_t a = static_cast<uint16_t>(hay[i] | (hay[i + 1] << 8));
            const uint16_t b = static_cast<uint16_t>(needleLower[i] | (needleLower[i + 1] << 8));
            if (a < 128 && b < 128) {
                if (asciiLower(static_cast<uint8_t>(a)) != static_cast<uint8_t>(b))
                    return false;
            } else if (a != b) {
                return false;
            }
        }
        return true;
    }
    for (size_t i = 0; i < len; ++i) {
        if (asciiLower(hay[i]) != needleLower[i])
            return false;
    }
    return true;
}

static QByteArray prelowerNeedle(const QByteArray &needle, bool isUtf16) {
    QByteArray out = needle;
    uint8_t *p = reinterpret_cast<uint8_t *>(out.data());
    const size_t len = static_cast<size_t>(out.size());
    if (isUtf16) {
        for (size_t i = 0; i + 1 < len; i += 2) {
            if (p[i + 1] == 0 && p[i] < 128)
                p[i] = asciiLower(p[i]);
        }
    } else {
        for (size_t i = 0; i < len; ++i)
            p[i] = asciiLower(p[i]);
    }
    return out;
}

bool bytesEqualMask(const uint8_t *hay, const uint8_t *needle, const uint8_t *mask, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        if (mask[i] && hay[i] != needle[i])
            return false;
    }
    return true;
}

bool addrInRegions(quint64 addr, const QVector<MemoryRegion> &regions) {
    int lo = 0;
    int hi = regions.size() - 1;
    while (lo <= hi) {
        const int mid = lo + (hi - lo) / 2;
        if (addr < regions[mid].start)
            hi = mid - 1;
        else if (addr >= regions[mid].end)
            lo = mid + 1;
        else
            return true;
    }
    return false;
}

const ModuleInfo *findModuleForAddr(quint64 addr, const QVector<ModuleInfo> &modules) {
    auto it = std::upper_bound(modules.cbegin(), modules.cend(), addr,
                               [](quint64 v, const ModuleInfo &m) { return v < m.base; });
    while (it != modules.cbegin()) {
        --it;
        if (addr >= it->base && addr < it->end)
            return &(*it);
        if (it->prefixMaxEnd <= addr)
            break;
    }
    return nullptr;
}

QString stripOuterQuotes(QString s) {
    s = s.trimmed();
    if (s.size() >= 2 && s.startsWith('"') && s.endsWith('"'))
        return s.mid(1, s.size() - 2);
    return s;
}

ValueType ctTypeToValueType(const QString &ctType, bool unicode) {
    const QString t = ctType.trimmed().toLower();
    if (t == "byte" || t == "1 byte")
        return ValueType::Int8;
    if (t == "2 bytes")
        return ValueType::Int16;
    if (t == "4 bytes")
        return ValueType::Int32;
    if (t == "8 bytes")
        return ValueType::Int64;
    if (t == "float")
        return ValueType::Float;
    if (t == "double")
        return ValueType::Double;
    if (t == "string")
        return unicode ? ValueType::StringUtf16 : ValueType::StringUtf8;
    if (t == "array of byte")
        return ValueType::ByteArray;
    return ValueType::Int32;
}

QString valueTypeToCtType(ValueType type) {
    switch (type) {
    case ValueType::Int8: return QStringLiteral("Byte");
    case ValueType::Int16: return QStringLiteral("2 Bytes");
    case ValueType::Int32: return QStringLiteral("4 Bytes");
    case ValueType::Int64: return QStringLiteral("8 Bytes");
    case ValueType::Float: return QStringLiteral("Float");
    case ValueType::Double: return QStringLiteral("Double");
    case ValueType::StringUtf8:
    case ValueType::StringUtf16:
    case ValueType::StringShiftJis:
        return QStringLiteral("String");
    case ValueType::ByteArray: return QStringLiteral("Array of byte");
    }
    return QStringLiteral("4 Bytes");
}

void parseCtCheatEntries(QXmlStreamReader &xml, QVector<CheatEntry> *out, int *skippedScripts) {
    while (!xml.atEnd()) {
        xml.readNext();
        if (xml.isEndElement() && xml.name() == QLatin1String("CheatEntries"))
            return;
        if (!xml.isStartElement() || xml.name() != QLatin1String("CheatEntry"))
            continue;

        CheatEntry entry;
        entry.id = QUuid::createUuid().toString(QUuid::WithoutBraces);
        QString varType;
        bool unicode = false;
        bool isScript = false;
        QVector<qint64> ctOffsets;

        while (!xml.atEnd()) {
            xml.readNext();
            if (xml.isEndElement() && xml.name() == QLatin1String("CheatEntry"))
                break;
            if (!xml.isStartElement())
                continue;
            const QString tag = xml.name().toString();
            if (tag == "Description") {
                entry.description = stripOuterQuotes(xml.readElementText());
            } else if (tag == "VariableType") {
                varType = xml.readElementText().trimmed();
                if (varType.compare("Auto Assembler Script", Qt::CaseInsensitive) == 0)
                    isScript = true;
            } else if (tag == "Address") {
                entry.addressExpr = xml.readElementText().trimmed();
            } else if (tag == "ShowAsHex") {
                entry.hex = (xml.readElementText().trimmed() == "1");
            } else if (tag == "ShowAsSigned") {
                entry.signedDisplay = (xml.readElementText().trimmed() == "1");
            } else if (tag == "Unicode") {
                unicode = (xml.readElementText().trimmed() == "1");
            } else if (tag == "Length" || tag == "ByteLength") {
                bool ok = false;
                const int len = xml.readElementText().trimmed().toInt(&ok);
                if (ok && len > 0)
                    entry.stringLength = std::clamp(len, 1, 256);
            } else if (tag == "Offsets") {
                while (!xml.atEnd()) {
                    xml.readNext();
                    if (xml.isEndElement() && xml.name() == QLatin1String("Offsets"))
                        break;
                    if (xml.isStartElement() && xml.name() == QLatin1String("Offset")) {
                        const QString raw = xml.readElementText().trimmed();
                        bool ok = false;
                        const bool neg = raw.startsWith('-');
                        QString mag = neg ? raw.mid(1).trimmed() : raw;
                        if (mag.startsWith("0x", Qt::CaseInsensitive))
                            mag = mag.mid(2);
                        const quint64 val = mag.toULongLong(&ok, 16);
                        if (ok) {
                            const qint64 signedOff = neg ? -static_cast<qint64>(val) : static_cast<qint64>(val);
                            ctOffsets.append(signedOff);
                        }
                    }
                }
            } else if (tag == "CheatEntries") {
                // Nested group children
                parseCtCheatEntries(xml, out, skippedScripts);
            } else {
                xml.skipCurrentElement();
            }
        }

        if (isScript) {
            if (skippedScripts)
                ++(*skippedScripts);
            continue;
        }
        // Skip pure group headers (no address and no variable type).
        if (entry.addressExpr.isEmpty() && varType.isEmpty())
            continue;

        entry.type = ctTypeToValueType(varType, unicode);
        // Cheat Engine stores <Offsets> bottom-to-top; reverse to forward dereference order.
        std::reverse(ctOffsets.begin(), ctOffsets.end());
        entry.offsets = std::move(ctOffsets);
        if (entry.description.isEmpty())
            entry.description = entry.addressExpr;
        out->append(std::move(entry));
    }
}

void writeCtEntry(QXmlStreamWriter &xml, int idNum, const CheatEntry &e) {
    xml.writeStartElement("CheatEntry");
    xml.writeTextElement("ID", QString::number(idNum));
    xml.writeTextElement("Description", QStringLiteral("\"%1\"").arg(e.description));
    if (e.hex)
        xml.writeTextElement("ShowAsHex", "1");
    if (e.signedDisplay && isIntegerType(e.type))
        xml.writeTextElement("ShowAsSigned", "1");
    xml.writeTextElement("VariableType", valueTypeToCtType(e.type));
    if (e.type == ValueType::StringUtf8 || e.type == ValueType::StringUtf16 || e.type == ValueType::StringShiftJis) {
        xml.writeTextElement("Length", QString::number(std::clamp(e.stringLength, 1, 256)));
        xml.writeTextElement("Unicode", e.type == ValueType::StringUtf16 ? "1" : "0");
    } else if (e.type == ValueType::ByteArray) {
        xml.writeTextElement("ByteLength", QString::number(std::clamp(e.stringLength, 1, 256)));
    }
    xml.writeTextElement("Address", e.addressExpr);
    if (!e.offsets.isEmpty()) {
        xml.writeStartElement("Offsets");
        // Reverse back to Cheat Engine bottom-to-top order.
        for (int i = e.offsets.size() - 1; i >= 0; --i) {
            const qint64 off = e.offsets[i];
            if (off < 0)
                xml.writeTextElement("Offset", QStringLiteral("-%1").arg(QString::number(static_cast<quint64>(-off), 16).toUpper()));
            else
                xml.writeTextElement("Offset", QString::number(static_cast<quint64>(off), 16).toUpper());
        }
        xml.writeEndElement();
    }
    xml.writeEndElement();
}

} // namespace

// ---------------------------------------------------------------------------
// Enum helpers
// ---------------------------------------------------------------------------

QString valueTypeToKey(ValueType type) {
    switch (type) {
    case ValueType::Int8: return QStringLiteral("int8");
    case ValueType::Int16: return QStringLiteral("int16");
    case ValueType::Int32: return QStringLiteral("int32");
    case ValueType::Int64: return QStringLiteral("int64");
    case ValueType::Float: return QStringLiteral("float");
    case ValueType::Double: return QStringLiteral("double");
    case ValueType::StringUtf8: return QStringLiteral("utf8");
    case ValueType::StringUtf16: return QStringLiteral("utf16");
    case ValueType::StringShiftJis: return QStringLiteral("sjis");
    case ValueType::ByteArray: return QStringLiteral("aob");
    }
    return QStringLiteral("int32");
}

ValueType valueTypeFromKey(const QString &key) {
    const QString k = key.trimmed().toLower();
    if (k == "int8" || k == "byte" || k == "1") return ValueType::Int8;
    if (k == "int16" || k == "2") return ValueType::Int16;
    if (k == "int32" || k == "4") return ValueType::Int32;
    if (k == "int64" || k == "8") return ValueType::Int64;
    if (k == "float") return ValueType::Float;
    if (k == "double") return ValueType::Double;
    if (k == "utf8" || k == "string") return ValueType::StringUtf8;
    if (k == "utf16" || k == "wstring") return ValueType::StringUtf16;
    if (k == "sjis" || k == "shift-jis" || k == "shiftjis") return ValueType::StringShiftJis;
    if (k == "aob" || k == "bytes" || k == "bytearray") return ValueType::ByteArray;
    return ValueType::Int32;
}

int valueTypeByteSize(ValueType type) {
    switch (type) {
    case ValueType::Int8: return 1;
    case ValueType::Int16: return 2;
    case ValueType::Int32:
    case ValueType::Float: return 4;
    case ValueType::Int64:
    case ValueType::Double: return 8;
    case ValueType::StringUtf8:
    case ValueType::StringUtf16:
    case ValueType::StringShiftJis:
    case ValueType::ByteArray:
        return 0;
    }
    return 4;
}

bool isStringOrAobType(ValueType type) {
    return type == ValueType::StringUtf8 || type == ValueType::StringUtf16
           || type == ValueType::StringShiftJis || type == ValueType::ByteArray;
}

bool isIntegerType(ValueType type) {
    return type == ValueType::Int8 || type == ValueType::Int16
           || type == ValueType::Int32 || type == ValueType::Int64;
}

bool isFloatType(ValueType type) {
    return type == ValueType::Float || type == ValueType::Double;
}

QString scanModeToKey(ScanMode mode) {
    switch (mode) {
    case ScanMode::Exact: return QStringLiteral("exact");
    case ScanMode::UnknownInitial: return QStringLiteral("unknown");
    case ScanMode::Increased: return QStringLiteral("increased");
    case ScanMode::Decreased: return QStringLiteral("decreased");
    case ScanMode::IncreasedBy: return QStringLiteral("increased_by");
    case ScanMode::DecreasedBy: return QStringLiteral("decreased_by");
    case ScanMode::Changed: return QStringLiteral("changed");
    case ScanMode::Unchanged: return QStringLiteral("unchanged");
    case ScanMode::GreaterThan: return QStringLiteral("greater");
    case ScanMode::LessThan: return QStringLiteral("less");
    case ScanMode::Between: return QStringLiteral("between");
    }
    return QStringLiteral("exact");
}

ScanMode scanModeFromKey(const QString &key) {
    const QString k = key.trimmed().toLower();
    if (k == "unknown") return ScanMode::UnknownInitial;
    if (k == "increased") return ScanMode::Increased;
    if (k == "decreased") return ScanMode::Decreased;
    if (k == "increased_by") return ScanMode::IncreasedBy;
    if (k == "decreased_by") return ScanMode::DecreasedBy;
    if (k == "changed") return ScanMode::Changed;
    if (k == "unchanged") return ScanMode::Unchanged;
    if (k == "greater") return ScanMode::GreaterThan;
    if (k == "less") return ScanMode::LessThan;
    if (k == "between") return ScanMode::Between;
    return ScanMode::Exact;
}

QString freezeModeToKey(FreezeMode mode) {
    switch (mode) {
    case FreezeMode::Exact: return QStringLiteral("exact");
    case FreezeMode::AllowIncrease: return QStringLiteral("allow_increase");
    case FreezeMode::AllowDecrease: return QStringLiteral("allow_decrease");
    }
    return QStringLiteral("exact");
}

FreezeMode freezeModeFromKey(const QString &key) {
    const QString k = key.trimmed().toLower();
    if (k == "allow_increase" || k == "increase") return FreezeMode::AllowIncrease;
    if (k == "allow_decrease" || k == "decrease") return FreezeMode::AllowDecrease;
    return FreezeMode::Exact;
}

// ---------------------------------------------------------------------------
// Process & /proc helpers
// ---------------------------------------------------------------------------

QVector<ProcessInfo> listUserProcesses(qint64 rootPid,
                                       const QString &gamePathHint,
                                       const QString &runnerHint) {
    const uid_t myUid = ::getuid();
    const qint64 myPid = static_cast<qint64>(::getpid());
    const QString hintBase = QFileInfo(gamePathHint).fileName().toLower();
    const QString hintDir = QFileInfo(gamePathHint).absolutePath().toLower();
    const QString runnerLower = runnerHint.toLower();

    QHash<qint64, qint64> ppidMap;
    QVector<ProcessInfo> list;

    QDir procDir("/proc");
    const QStringList entries = procDir.entryList(QDir::Dirs | QDir::NoDotAndDotDot);
    for (const QString &entry : entries) {
        bool ok = false;
        const qint64 pid = entry.toLongLong(&ok);
        if (!ok || pid <= 0 || pid == myPid)
            continue;
        struct stat st{};
        const QByteArray procPath = QStringLiteral("/proc/%1").arg(pid).toLocal8Bit();
        if (::stat(procPath.constData(), &st) != 0 || st.st_uid != myUid)
            continue;

        const QByteArray statData = readProcFile(QStringLiteral("/proc/%1/stat").arg(pid));
        qint64 ppid = 0;
        QString state;
        if (!parseStatPpid(statData, &ppid, &state) || state == "Z")
            continue;
        ppidMap.insert(pid, ppid);

        ProcessInfo info;
        info.pid = pid;
        info.ppid = ppid;
        const QByteArray cmdRaw = readProcFile(QStringLiteral("/proc/%1/cmdline").arg(pid));
        if (cmdRaw.isEmpty())
            continue;
        info.rssKb = parseStatusRssKb(readProcFile(QStringLiteral("/proc/%1/status").arg(pid)));
        if (info.rssKb == 0)
            continue;
        info.name = QString::fromUtf8(readProcFile(QStringLiteral("/proc/%1/comm").arg(pid))).trimmed();
        QList<QByteArray> parts = cmdRaw.split('\0');
        while (!parts.isEmpty() && parts.last().isEmpty())
            parts.removeLast();
        QStringList args;
        args.reserve(parts.size());
        for (const QByteArray &p : parts)
            args.append(QString::fromUtf8(p));
        info.cmdline = args.join(' ');
        if (!args.isEmpty()) {
            const QString argv0Base = QFileInfo(QString(args.first()).replace('\\', '/')).fileName();
            if (!argv0Base.isEmpty() && (info.name.isEmpty() || info.name == "wine64-preloader" || info.name == "wine-preloader" || info.name == "MainThread"))
                info.name = argv0Base;
        }
        info.exePath = QFile::symLinkTarget(QStringLiteral("/proc/%1/exe").arg(pid));
        list.append(std::move(info));
    }

    // Build descendant set starting from rootPid (and fallback to direct children of migaki-gui).
    QSet<qint64> descendants;
    {
        QHash<qint64, QVector<qint64>> children;
        for (auto it = ppidMap.constBegin(); it != ppidMap.constEnd(); ++it)
            children[it.value()].append(it.key());
        auto collectTree = [&](qint64 startPid) {
            if (startPid <= 0)
                return;
            std::queue<qint64> q;
            q.push(startPid);
            descendants.insert(startPid);
            while (!q.empty()) {
                const qint64 cur = q.front();
                q.pop();
                const auto it = children.constFind(cur);
                if (it == children.constEnd())
                    continue;
                for (qint64 ch : it.value()) {
                    if (!descendants.contains(ch)) {
                        descendants.insert(ch);
                        q.push(ch);
                    }
                }
            }
        };
        collectTree(rootPid);
        // Fallback: also collect descendants of our own PID (e.g. when another game is selected
        // in the sidebar while a Migaki-launched game is running), excluding the core RPC worker.
        const auto selfChildren = children.constFind(myPid);
        if (selfChildren != children.constEnd()) {
            for (qint64 ch : selfChildren.value()) {
                const QString chCmd = QString::fromUtf8(readProcFile(QStringLiteral("/proc/%1/cmdline").arg(ch))).replace('\0', ' ');
                if (chCmd.contains("-m core"))
                    continue;
                collectTree(ch);
            }
        }
    }

    for (ProcessInfo &info : list) {
        info.isDescendant = descendants.contains(info.pid);
        const QString lowerName = info.name.toLower();
        const QString lowerCmd = info.cmdline.toLower();
        const bool wrapper = isWrapperProcessName(lowerName);
        const bool noise = isDesktopNoiseName(lowerName);
        const bool hintMatch = !hintBase.isEmpty() && (lowerName == hintBase || lowerCmd.contains(hintBase));
        const bool isNwRenderer = (lowerName == "nw" || lowerName == "nwjs") && lowerCmd.contains("--type=renderer");

        info.isGameCandidate = (info.isDescendant && !wrapper)
                               || (!wrapper && lowerName.endsWith(".exe"))
                               || hintMatch
                               || isNwRenderer;

        int score = 0;
        if (info.isDescendant)
            score += 500;
        if (!wrapper)
            score += 200;
        else
            score -= 400;
        if (noise && !info.isDescendant)
            score -= 250;

        if (hintMatch)
            score += 350;
        if (!hintDir.isEmpty() && lowerCmd.contains(hintDir))
            score += 120;
        if (runnerLower == "rpgmaker" || lowerName == "nw" || lowerName == "nwjs") {
            if (lowerCmd.contains("--type=renderer"))
                score += 450;
            else if (lowerCmd.contains("--type="))
                score -= 200;
        }
        if (lowerName.endsWith(".exe") && !wrapper)
            score += (runnerLower == "proton") ? 250 : 120;
        score += static_cast<int>(std::min<quint64>(info.rssKb / 10240ULL, 100ULL));

        info.score = score;
        info.readable = QFileInfo(QStringLiteral("/proc/%1/maps").arg(info.pid)).isReadable();
    }

    std::sort(list.begin(), list.end(), [](const ProcessInfo &a, const ProcessInfo &b) {
        if (a.score != b.score)
            return a.score > b.score;
        if (a.isDescendant != b.isDescendant)
            return a.isDescendant > b.isDescendant;
        return a.rssKb > b.rssKb;
    });

    if (list.size() > 300)
        list.resize(300);
    return list;
}

bool processAlive(qint64 pid) {
    if (pid <= 0)
        return false;
    if (::kill(static_cast<pid_t>(pid), 0) != 0 && errno == ESRCH)
        return false;
    const QByteArray statData = readProcFile(QStringLiteral("/proc/%1/stat").arg(pid));
    QString state;
    if (parseStatPpid(statData, nullptr, &state) && state == "Z")
        return false;
    return !statData.isEmpty();
}

bool probeProcessAccess(qint64 pid, QString *errorMessage) {
    if (!processAlive(pid)) {
        if (errorMessage)
            *errorMessage = QStringLiteral("Process %1 is not running.").arg(pid);
        return false;
    }
    QString mapsErr;
    const QVector<MemoryRegion> regions = readRegions(pid, false, true, 0, ~0ULL, &mapsErr);
    if (regions.isEmpty()) {
        if (errorMessage) {
            *errorMessage = mapsErr.isEmpty()
                                ? QStringLiteral("No readable memory regions found for PID %1.").arg(pid)
                                : mapsErr;
        }
        return false;
    }
    uint8_t buf[16]{};
    int errNo = 0;
    bool anyOk = false;
    for (const MemoryRegion &r : regions) {
        const size_t len = std::min<size_t>(sizeof(buf), static_cast<size_t>(r.end - r.start));
        if (len == 0)
            continue;
        if (readMemory(pid, r.start, buf, len, &errNo)) {
            anyOk = true;
            break;
        }
        if (errNo == EPERM)
            break;
    }
    if (!anyOk) {
        if (errorMessage) {
            if (errNo == EPERM) {
                *errorMessage = QStringLiteral(
                    "Permission denied (EPERM). Linux Yama ptrace_scope restricts reading "
                    "processes not launched by Migaki. Launch the game from Migaki to attach without root.");
            } else {
                *errorMessage = QStringLiteral("Cannot read memory of PID %1: %2")
                                    .arg(pid)
                                    .arg(QString::fromLocal8Bit(std::strerror(errNo)));
            }
        }
        return false;
    }
    return true;
}

int detectPointerSize(qint64 pid, const QVector<MemoryRegion> &regions) {
    QFile exe(QStringLiteral("/proc/%1/exe").arg(pid));
    if (exe.open(QIODevice::ReadOnly)) {
        const QByteArray hdr = exe.read(5);
        if (hdr.size() == 5 && hdr[0] == '\x7f' && hdr[1] == 'E' && hdr[2] == 'L' && hdr[3] == 'F') {
            if (static_cast<uint8_t>(hdr[4]) == 1)
                return 4;
            if (static_cast<uint8_t>(hdr[4]) == 2) {
                // Under WoW64 Wine/Proton the loader is 64-bit; check if any non-system module is high.
                bool hasHigh = false;
                for (const MemoryRegion &r : regions) {
                    if (r.end > 0x100000000ULL && !r.pathname.isEmpty() && !r.pathname.startsWith('[')) {
                        hasHigh = true;
                        break;
                    }
                }
                return hasHigh ? 8 : 4;
            }
        }
    }
    for (const MemoryRegion &r : regions) {
        if (r.end > 0x100000000ULL)
            return 8;
    }
    return 4;
}

bool setProcessPaused(qint64 pid, bool paused, QString *errorMessage) {
    if (pid <= 0) {
        if (errorMessage)
            *errorMessage = QStringLiteral("No process attached.");
        return false;
    }
    if (::kill(static_cast<pid_t>(pid), paused ? SIGSTOP : SIGCONT) != 0) {
        if (errorMessage)
            *errorMessage = QStringLiteral("Failed to %1 PID %2: %3")
                                .arg(paused ? "pause" : "resume")
                                .arg(pid)
                                .arg(QString::fromLocal8Bit(std::strerror(errno)));
        return false;
    }
    return true;
}

// ---------------------------------------------------------------------------
// Memory I/O & Region/Module Parsing
// ---------------------------------------------------------------------------

static bool readProcMem(qint64 pid, quint64 addr, uint8_t *out, size_t len, int *errNo) {
    const QByteArray path = QStringLiteral("/proc/%1/mem").arg(pid).toLocal8Bit();
    const int fd = ::open(path.constData(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        if (errNo)
            *errNo = errno;
        return false;
    }
    size_t done = 0;
    while (done < len) {
        const size_t chunk = std::min<size_t>(kReadChunkBytes, len - done);
        const ssize_t n = ::pread(fd, out + done, chunk, static_cast<off_t>(addr + done));
        if (n <= 0) {
            if (errNo)
                *errNo = (n < 0) ? errno : EIO;
            ::close(fd);
            return false;
        }
        done += static_cast<size_t>(n);
    }
    ::close(fd);
    return true;
}

static bool writeProcMem(qint64 pid, quint64 addr, const uint8_t *src, size_t len, int *errNo) {
    const QByteArray path = QStringLiteral("/proc/%1/mem").arg(pid).toLocal8Bit();
    const int fd = ::open(path.constData(), O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        if (errNo)
            *errNo = errno;
        return false;
    }
    size_t done = 0;
    while (done < len) {
        const size_t chunk = std::min<size_t>(kReadChunkBytes, len - done);
        const ssize_t n = ::pwrite(fd, src + done, chunk, static_cast<off_t>(addr + done));
        if (n <= 0) {
            if (errNo)
                *errNo = (n < 0) ? errno : EIO;
            ::close(fd);
            return false;
        }
        done += static_cast<size_t>(n);
    }
    ::close(fd);
    return true;
}

bool readMemory(qint64 pid, quint64 addr, void *buf, size_t len, int *errNo) {
    if (pid <= 0 || len == 0 || !buf)
        return false;
    uint8_t *out = static_cast<uint8_t *>(buf);
    size_t done = 0;
    while (done < len) {
        const size_t chunk = std::min<size_t>(kReadChunkBytes, len - done);
        struct iovec local{out + done, chunk};
        struct iovec remote{reinterpret_cast<void *>(addr + done), chunk};
        const ssize_t n = ::process_vm_readv(static_cast<pid_t>(pid), &local, 1, &remote, 1, 0);
        if (n <= 0) {
            if (n < 0 && done == 0 && (errno == EPERM || errno == ENOSYS))
                return readProcMem(pid, addr, out, len, errNo);
            if (errNo)
                *errNo = (n < 0) ? errno : EIO;
            return false;
        }
        done += static_cast<size_t>(n);
    }
    return true;
}

void readMemoryBatch(qint64 pid, const QVector<quint64> &addrs, size_t elemSize,
                     QVector<QByteArray> *outBufs, QVector<bool> *outOk) {
    const int count = static_cast<int>(addrs.size());
    outBufs->resize(count);
    outOk->assign(count, false);
    if (pid <= 0 || elemSize == 0 || count == 0)
        return;
    for (int i = 0; i < count; ++i)
        (*outBufs)[i].resize(static_cast<int>(elemSize));

    constexpr int kBatch = 256;
    struct iovec local[kBatch];
    struct iovec remote[kBatch];
    for (int base = 0; base < count; base += kBatch) {
        const int n = std::min(kBatch, count - base);
        for (int j = 0; j < n; ++j) {
            local[j].iov_base = (*outBufs)[base + j].data();
            local[j].iov_len = elemSize;
            remote[j].iov_base = reinterpret_cast<void *>(addrs[base + j]);
            remote[j].iov_len = elemSize;
        }
        const ssize_t got = ::process_vm_readv(static_cast<pid_t>(pid), local,
                                                 static_cast<unsigned long>(n),
                                                 remote, static_cast<unsigned long>(n), 0);
        const ssize_t expected = static_cast<ssize_t>(n) * static_cast<ssize_t>(elemSize);
        if (got == expected) {
            for (int j = 0; j < n; ++j)
                (*outOk)[base + j] = true;
        } else {
            // Partial read or error: retry individually so valid entries still succeed.
            for (int j = 0; j < n; ++j) {
                (*outOk)[base + j] = readMemory(pid, addrs[base + j],
                                                (*outBufs)[base + j].data(), elemSize);
            }
        }
    }
}

bool writeMemory(qint64 pid, quint64 addr, const void *buf, size_t len, int *errNo) {
    if (pid <= 0 || len == 0 || !buf)
        return false;
    const uint8_t *src = static_cast<const uint8_t *>(buf);
    size_t done = 0;
    while (done < len) {
        const size_t chunk = std::min<size_t>(kReadChunkBytes, len - done);
        struct iovec local{const_cast<uint8_t *>(src + done), chunk};
        struct iovec remote{reinterpret_cast<void *>(addr + done), chunk};
        const ssize_t n = ::process_vm_writev(static_cast<pid_t>(pid), &local, 1, &remote, 1, 0);
        if (n <= 0) {
            if (n < 0 && done == 0 && (errno == EPERM || errno == ENOSYS))
                return writeProcMem(pid, addr, src, len, errNo);
            if (errNo)
                *errNo = (n < 0) ? errno : EIO;
            return false;
        }
        done += static_cast<size_t>(n);
    }
    return true;
}

static bool parseHexSpan(const char *p, const char *end, quint64 *out) {
    quint64 val = 0;
    const auto rc = std::from_chars(p, end, val, 16);
    if (rc.ec != std::errc() || rc.ptr == p)
        return false;
    *out = val;
    return true;
}

static void parseMapsBuffer(const QByteArray &all,
                            QVector<MemoryRegion> *outRegions,
                            QVector<ModuleInfo> *outModules,
                            bool writableOnly, bool includeExecutable,
                            quint64 startAddr, quint64 endAddr) {
    QHash<QByteArray, int> modByPath;
    const char *data = all.constData();
    const qsizetype total = all.size();
    qsizetype pos = 0;
    while (pos < total) {
        qsizetype nl = all.indexOf('\n', pos);
        if (nl < 0)
            nl = total;
        const char *line = data + pos;
        const char *lineEnd = data + nl;
        pos = nl + 1;
        while (line < lineEnd && (*line == ' ' || *line == '\t'))
            ++line;
        while (lineEnd > line && (*(lineEnd - 1) == ' ' || *(lineEnd - 1) == '\t' || *(lineEnd - 1) == '\r'))
            --lineEnd;
        if (line >= lineEnd)
            continue;

        // Col 0: start-end
        const char *c0 = line;
        const char *p = c0;
        while (p < lineEnd && *p != ' ' && *p != '\t')
            ++p;
        const char *dash = static_cast<const char *>(std::memchr(c0, '-', static_cast<size_t>(p - c0)));
        if (!dash || dash <= c0 || dash + 1 >= p)
            continue;
        quint64 s = 0, e = 0;
        if (!parseHexSpan(c0, dash, &s) || !parseHexSpan(dash + 1, p, &e) || e <= s)
            continue;

        // Col 1: perms
        while (p < lineEnd && (*p == ' ' || *p == '\t'))
            ++p;
        const char *c1 = p;
        while (p < lineEnd && *p != ' ' && *p != '\t')
            ++p;
        if (p - c1 < 4)
            continue;
        const bool readable = (c1[0] == 'r');
        const bool writable = (c1[1] == 'w');
        const bool executable = (c1[2] == 'x');
        const bool isPrivate = (c1[3] == 'p');

        // Col 2: offset
        while (p < lineEnd && (*p == ' ' || *p == '\t'))
            ++p;
        const char *c2 = p;
        while (p < lineEnd && *p != ' ' && *p != '\t')
            ++p;
        quint64 mapOffset = 0;
        parseHexSpan(c2, p, &mapOffset);

        // Skip col 3 (dev) and col 4 (inode)
        int skipped = 0;
        for (int k = 0; k < 2; ++k) {
            while (p < lineEnd && (*p == ' ' || *p == '\t'))
                ++p;
            const char *cs = p;
            while (p < lineEnd && *p != ' ' && *p != '\t')
                ++p;
            if (p > cs)
                ++skipped;
        }
        if (skipped < 2)
            continue;

        // Col 5+: pathname (optional)
        while (p < lineEnd && (*p == ' ' || *p == '\t'))
            ++p;
        const QByteArray rawPath = (p < lineEnd)
                                       ? QByteArray(p, static_cast<qsizetype>(lineEnd - p))
                                       : QByteArray();

        if (outRegions) {
            if (readable && (!writableOnly || writable) && (includeExecutable || !executable || writable)) {
                if (rawPath != "[vvar]" && rawPath != "[vsyscall]" && !rawPath.startsWith("/dev/")) {
                    quint64 rs = s;
                    quint64 re = e;
                    if ((endAddr == ~0ULL || rs < endAddr) && re > startAddr) {
                        if (rs < startAddr)
                            rs = startAddr;
                        if (endAddr != ~0ULL && re > endAddr)
                            re = endAddr;
                        if (re > rs) {
                            MemoryRegion r;
                            r.start = rs;
                            r.end = re;
                            r.readable = readable;
                            r.writable = writable;
                            r.executable = executable;
                            r.isPrivate = isPrivate;
                            r.offset = mapOffset;
                            if (!rawPath.isEmpty())
                                r.pathname = QString::fromUtf8(rawPath);
                            outRegions->append(std::move(r));
                        }
                    }
                }
            }
        }

        if (outModules && !rawPath.isEmpty() && !rawPath.startsWith('[')
            && !rawPath.startsWith("/dev/") && !rawPath.startsWith("memfd:")
            && !rawPath.endsWith(" (deleted)")) {
            const auto it = modByPath.constFind(rawPath);
            if (it == modByPath.constEnd()) {
                const QString pathStr = QString::fromUtf8(rawPath);
                const qsizetype slash = pathStr.lastIndexOf('/');
                const QString name = (slash >= 0) ? pathStr.mid(slash + 1) : pathStr;
                if (!name.isEmpty()) {
                    ModuleInfo m;
                    m.name = name;
                    m.path = pathStr;
                    m.base = s;
                    m.end = e;
                    modByPath.insert(rawPath, outModules->size());
                    outModules->append(std::move(m));
                }
            } else {
                ModuleInfo &m = (*outModules)[it.value()];
                m.base = std::min(m.base, s);
                m.end = std::max(m.end, e);
            }
        }
    }
    if (outModules) {
        std::sort(outModules->begin(), outModules->end(), [](const ModuleInfo &a, const ModuleInfo &b) {
            return a.base < b.base;
        });
        quint64 runningMax = 0;
        for (ModuleInfo &m : *outModules) {
            runningMax = std::max(runningMax, m.end);
            m.prefixMaxEnd = runningMax;
        }
    }
}

void readRegionsAndModules(qint64 pid, QVector<MemoryRegion> *outRegions,
                           QVector<ModuleInfo> *outModules,
                           bool writableOnly, bool includeExecutable,
                           QString *errorMessage) {
    if (outRegions)
        outRegions->clear();
    if (outModules)
        outModules->clear();
    QFile f(QStringLiteral("/proc/%1/maps").arg(pid));
    if (!f.open(QIODevice::ReadOnly)) {
        if (errorMessage)
            *errorMessage = QStringLiteral("Cannot open /proc/%1/maps: %2").arg(pid).arg(f.errorString());
        return;
    }
    const QByteArray all = f.readAll();
    parseMapsBuffer(all, outRegions, outModules, writableOnly, includeExecutable, 0, ~0ULL);
}

QVector<MemoryRegion> readRegions(qint64 pid, bool writableOnly, bool includeExecutable,
                                  quint64 startAddr, quint64 endAddr, QString *errorMessage) {
    QVector<MemoryRegion> out;
    QFile f(QStringLiteral("/proc/%1/maps").arg(pid));
    if (!f.open(QIODevice::ReadOnly)) {
        if (errorMessage)
            *errorMessage = QStringLiteral("Cannot open /proc/%1/maps: %2").arg(pid).arg(f.errorString());
        return out;
    }
    const QByteArray all = f.readAll();
    parseMapsBuffer(all, &out, nullptr, writableOnly, includeExecutable, startAddr, endAddr);
    return out;
}

QVector<ModuleInfo> readModules(qint64 pid) {
    QVector<ModuleInfo> out;
    QFile f(QStringLiteral("/proc/%1/maps").arg(pid));
    if (!f.open(QIODevice::ReadOnly))
        return out;
    const QByteArray all = f.readAll();
    parseMapsBuffer(all, nullptr, &out, false, true, 0, ~0ULL);
    return out;
}

QString formatHexAddress(quint64 addr) {
    return QStringLiteral("0x%1").arg(QString::number(addr, 16).toUpper());
}

QString formatAddressWithModule(quint64 addr, const QVector<ModuleInfo> &modules) {
    if (const ModuleInfo *m = findModuleForAddr(addr, modules)) {
        const quint64 off = addr - m->base;
        return QStringLiteral("%1+0x%2").arg(m->name, QString::number(off, 16).toUpper());
    }
    return formatHexAddress(addr);
}

QString formatPointerExpr(const PointerChain &chain) {
    QString base = QStringLiteral("%1+0x%2").arg(chain.moduleName, QString::number(chain.moduleOffset, 16).toUpper());
    if (chain.offsets.isEmpty())
        return base;
    QStringList offs;
    for (qint64 off : chain.offsets) {
        if (off < 0)
            offs.append(QStringLiteral("-0x%1").arg(QString::number(static_cast<quint64>(-off), 16).toUpper()));
        else
            offs.append(QStringLiteral("+0x%1").arg(QString::number(static_cast<quint64>(off), 16).toUpper()));
    }
    return base + " -> [" + offs.join("][") + "]";
}

QString formatOffsetsHex(const QVector<qint64> &offsets) {
    QStringList parts;
    for (qint64 off : offsets) {
        if (off < 0)
            parts.append(QStringLiteral("-0x%1").arg(QString::number(static_cast<quint64>(-off), 16).toUpper()));
        else
            parts.append(QStringLiteral("0x%1").arg(QString::number(static_cast<quint64>(off), 16).toUpper()));
    }
    return parts.join(", ");
}

QVector<qint64> parseOffsetsHex(const QString &text, bool *ok) {
    QVector<qint64> out;
    const QString cleaned = text.trimmed();
    if (cleaned.isEmpty()) {
        if (ok) *ok = true;
        return out;
    }
    const QStringList parts = cleaned.split(QRegularExpression("[,;\\s]+"), Qt::SkipEmptyParts);
    for (const QString &part : parts) {
        QString s = part.trimmed();
        const bool neg = s.startsWith('-');
        if (neg || s.startsWith('+'))
            s = s.mid(1).trimmed();
        if (s.startsWith("0x", Qt::CaseInsensitive))
            s = s.mid(2);
        bool pOk = false;
        const quint64 v = s.toULongLong(&pOk, 16);
        if (!pOk) {
            if (ok) *ok = false;
            return {};
        }
        out.append(neg ? -static_cast<qint64>(v) : static_cast<qint64>(v));
    }
    if (ok) *ok = true;
    return out;
}

bool parseAddressNumber(const QString &text, quint64 *out) {
    QString s = text.trimmed();
    if (s.isEmpty())
        return false;
    if (s.startsWith("0x", Qt::CaseInsensitive))
        s = s.mid(2);
    bool ok = false;
    const quint64 v = s.toULongLong(&ok, 16);
    if (ok && out)
        *out = v;
    return ok;
}

quint64 resolveAddress(qint64 pid, const QString &expr, const QVector<qint64> &offsets,
                       int pointerSize, const QVector<ModuleInfo> &modules, bool *ok) {
    if (ok)
        *ok = false;
    QString s = expr.trimmed();
    if (s.isEmpty())
        return 0;

    quint64 base = 0;
    bool baseOk = false;

    // Try plain hex number first
    if (parseAddressNumber(s, &base)) {
        baseOk = true;
    } else {
        // Parse optional quoted or unquoted module+offset / module-offset
        int sepIdx = -1;
        bool isMinus = false;
        bool inQuotes = false;
        for (int i = 0; i < s.size(); ++i) {
            const QChar ch = s[i];
            if (ch == '"')
                inQuotes = !inQuotes;
            else if (!inQuotes && (ch == '+' || ch == '-')) {
                sepIdx = i;
                isMinus = (ch == '-');
                break;
            }
        }
        const QString modName = stripOuterQuotes(sepIdx >= 0 ? s.left(sepIdx) : s);
        quint64 off = 0;
        bool offOk = true;
        if (sepIdx >= 0) {
            const QString offStr = s.mid(sepIdx + 1).trimmed();
            offOk = parseAddressNumber(offStr, &off);
        }
        if (offOk && !modName.isEmpty()) {
            for (const ModuleInfo &m : modules) {
                if (m.name.compare(modName, Qt::CaseInsensitive) == 0) {
                    base = isMinus ? (m.base - off) : (m.base + off);
                    baseOk = true;
                    break;
                }
            }
        }
    }

    if (!baseOk)
        return 0;

    quint64 cur = base;
    for (qint64 off : offsets) {
        if (pointerSize == 4) {
            uint32_t ptr = 0;
            if (!readMemory(pid, cur, &ptr, sizeof(ptr)))
                return 0;
            cur = static_cast<quint64>(static_cast<qint64>(ptr) + off);
        } else {
            uint64_t ptr = 0;
            if (!readMemory(pid, cur, &ptr, sizeof(ptr)))
                return 0;
            cur = static_cast<quint64>(static_cast<qint64>(ptr) + off);
        }
    }
    if (ok)
        *ok = true;
    return cur;
}

// ---------------------------------------------------------------------------
// Value parsing, encoding, formatting
// ---------------------------------------------------------------------------

bool parseScalarValue(const QString &text, ValueType type, bool hexInput,
                      bool signedValues, QByteArray *outBytes) {
    if (!outBytes)
        return false;
    QString s = text.trimmed();
    if (s.isEmpty())
        return false;
    outBytes->clear();

    if (type == ValueType::Float) {
        bool ok = false;
        const float v = s.toFloat(&ok);
        if (!ok || !std::isfinite(v))
            return false;
        outBytes->resize(4);
        storeLE<float>(reinterpret_cast<uint8_t *>(outBytes->data()), v);
        return true;
    }
    if (type == ValueType::Double) {
        bool ok = false;
        const double v = s.toDouble(&ok);
        if (!ok || !std::isfinite(v))
            return false;
        outBytes->resize(8);
        storeLE<double>(reinterpret_cast<uint8_t *>(outBytes->data()), v);
        return true;
    }

    int base = hexInput ? 16 : 10;
    if (s.startsWith("0x", Qt::CaseInsensitive)) {
        base = 16;
        s = s.mid(2);
    }

    const bool useSigned = signedValues && !hexInput;
    bool ok = false;
    if (useSigned) {
        const qint64 v = s.toLongLong(&ok, base);
        if (!ok)
            return false;
        switch (type) {
        case ValueType::Int8:
            if (v < std::numeric_limits<int8_t>::min() || v > std::numeric_limits<int8_t>::max())
                return false;
            outBytes->resize(1);
            storeLE<int8_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<int8_t>(v));
            return true;
        case ValueType::Int16:
            if (v < std::numeric_limits<int16_t>::min() || v > std::numeric_limits<int16_t>::max())
                return false;
            outBytes->resize(2);
            storeLE<int16_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<int16_t>(v));
            return true;
        case ValueType::Int32:
            if (v < std::numeric_limits<int32_t>::min() || v > std::numeric_limits<int32_t>::max())
                return false;
            outBytes->resize(4);
            storeLE<int32_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<int32_t>(v));
            return true;
        case ValueType::Int64:
            outBytes->resize(8);
            storeLE<int64_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<int64_t>(v));
            return true;
        default:
            return false;
        }
    }

    const quint64 v = s.toULongLong(&ok, base);
    if (!ok)
        return false;
    switch (type) {
    case ValueType::Int8:
        if (v > std::numeric_limits<uint8_t>::max())
            return false;
        outBytes->resize(1);
        storeLE<uint8_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<uint8_t>(v));
        return true;
    case ValueType::Int16:
        if (v > std::numeric_limits<uint16_t>::max())
            return false;
        outBytes->resize(2);
        storeLE<uint16_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<uint16_t>(v));
        return true;
    case ValueType::Int32:
        if (v > std::numeric_limits<uint32_t>::max())
            return false;
        outBytes->resize(4);
        storeLE<uint32_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<uint32_t>(v));
        return true;
    case ValueType::Int64:
        outBytes->resize(8);
        storeLE<uint64_t>(reinterpret_cast<uint8_t *>(outBytes->data()), static_cast<uint64_t>(v));
        return true;
    default:
        return false;
    }
}

bool parseAoBPattern(const QString &text, QByteArray *outBytes, QByteArray *outMask) {
    if (!outBytes || !outMask)
        return false;
    outBytes->clear();
    outMask->clear();
    const QStringList tokens = text.trimmed().split(QRegularExpression("\\s+"), Qt::SkipEmptyParts);
    if (tokens.isEmpty())
        return false;
    for (const QString &tok : tokens) {
        if (tok == "?" || tok == "??" || tok == "*" || tok == "**") {
            outBytes->append('\x00');
            outMask->append('\x00');
        } else {
            bool ok = false;
            const uint v = tok.toUInt(&ok, 16);
            if (!ok || v > 0xFF)
                return false;
            outBytes->append(static_cast<char>(v & 0xFF));
            outMask->append('\x01');
        }
    }
    return !outBytes->isEmpty();
}

bool encodeStringValue(const QString &text, ValueType type, QByteArray *outBytes,
                       QString *errorMessage) {
    if (!outBytes || text.isEmpty())
        return false;
    outBytes->clear();
    if (type == ValueType::StringUtf8) {
        *outBytes = text.toUtf8();
        return !outBytes->isEmpty();
    }
    if (type == ValueType::StringUtf16) {
        const ushort *u16 = text.utf16();
        const int len = text.size();
        outBytes->resize(len * 2);
        uint8_t *dst = reinterpret_cast<uint8_t *>(outBytes->data());
        for (int i = 0; i < len; ++i) {
            dst[i * 2] = static_cast<uint8_t>(u16[i] & 0xFF);
            dst[i * 2 + 1] = static_cast<uint8_t>((u16[i] >> 8) & 0xFF);
        }
        return !outBytes->isEmpty();
    }
    if (type == ValueType::StringShiftJis) {
        IconvGuard ic("SHIFT_JIS", "UTF-8");
        if (!ic.valid()) {
            if (errorMessage)
                *errorMessage = QStringLiteral("iconv SHIFT_JIS codec is unavailable.");
            return false;
        }
        QByteArray utf8 = text.toUtf8();
        size_t inLeft = static_cast<size_t>(utf8.size());
        char *inPtr = utf8.data();
        QByteArray buf(utf8.size() * 2 + 16, '\0');
        size_t outLeft = static_cast<size_t>(buf.size());
        char *outPtr = buf.data();
        const size_t rc = ::iconv(ic.cd, &inPtr, &inLeft, &outPtr, &outLeft);
        if (rc == static_cast<size_t>(-1)) {
            if (errorMessage)
                *errorMessage = QStringLiteral("Text contains characters that cannot be encoded as Shift-JIS.");
            return false;
        }
        buf.resize(static_cast<int>(static_cast<size_t>(buf.size()) - outLeft));
        *outBytes = std::move(buf);
        return !outBytes->isEmpty();
    }
    return false;
}

QString formatBytes(const uint8_t *data, size_t len, ValueType type,
                    bool hexDisplay, bool signedDisplay) {
    if (!data || len == 0)
        return {};
    switch (type) {
    case ValueType::Int8:
        if (hexDisplay) return QStringLiteral("0x%1").arg(QString::number(data[0], 16).toUpper().rightJustified(2, '0'));
        return signedDisplay ? QString::number(static_cast<int8_t>(data[0])) : QString::number(data[0]);
    case ValueType::Int16:
        if (len < 2) return {};
        if (hexDisplay) return QStringLiteral("0x%1").arg(QString::number(loadLE<uint16_t>(data), 16).toUpper().rightJustified(4, '0'));
        return signedDisplay ? QString::number(loadLE<int16_t>(data)) : QString::number(loadLE<uint16_t>(data));
    case ValueType::Int32:
        if (len < 4) return {};
        if (hexDisplay) return QStringLiteral("0x%1").arg(QString::number(loadLE<uint32_t>(data), 16).toUpper().rightJustified(8, '0'));
        return signedDisplay ? QString::number(loadLE<int32_t>(data)) : QString::number(loadLE<uint32_t>(data));
    case ValueType::Int64:
        if (len < 8) return {};
        if (hexDisplay) return QStringLiteral("0x%1").arg(QString::number(loadLE<uint64_t>(data), 16).toUpper());
        return signedDisplay ? QString::number(loadLE<int64_t>(data)) : QString::number(loadLE<uint64_t>(data));
    case ValueType::Float:
        if (len < 4) return {};
        return QString::number(static_cast<double>(loadLE<float>(data)), 'g', 7);
    case ValueType::Double:
        if (len < 8) return {};
        return QString::number(loadLE<double>(data), 'g', 12);
    case ValueType::StringUtf8: {
        size_t n = 0;
        while (n < len && data[n] != 0) ++n;
        return QString::fromUtf8(reinterpret_cast<const char *>(data), static_cast<int>(n));
    }
    case ValueType::StringUtf16: {
        size_t chars = 0;
        QString out;
        while ((chars + 1) * 2 <= len) {
            const ushort ch = static_cast<ushort>(data[chars * 2] | (data[chars * 2 + 1] << 8));
            if (ch == 0)
                break;
            out.append(QChar(ch));
            ++chars;
        }
        return out;
    }
    case ValueType::StringShiftJis: {
        size_t n = 0;
        while (n < len && data[n] != 0) ++n;
        if (n == 0) return {};
        IconvGuard ic("UTF-8", "SHIFT_JIS");
        if (!ic.valid())
            return QString::fromLatin1(reinterpret_cast<const char *>(data), static_cast<int>(n));
        QByteArray in(reinterpret_cast<const char *>(data), static_cast<int>(n));
        size_t inLeft = static_cast<size_t>(in.size());
        char *inPtr = in.data();
        QByteArray out(in.size() * 4 + 16, '\0');
        size_t outLeft = static_cast<size_t>(out.size());
        char *outPtr = out.data();
        ::iconv(ic.cd, &inPtr, &inLeft, &outPtr, &outLeft);
        out.resize(static_cast<int>(static_cast<size_t>(out.size()) - outLeft));
        return QString::fromUtf8(out);
    }
    case ValueType::ByteArray: {
        QStringList hexes;
        hexes.reserve(static_cast<int>(len));
        for (size_t i = 0; i < len; ++i)
            hexes.append(QString::number(data[i], 16).toUpper().rightJustified(2, '0'));
        return hexes.join(' ');
    }
    }
    return {};
}

bool parseWriteValue(const QString &text, ValueType type, bool hexInput,
                     bool signedValues, QByteArray *outBytes, QString *errorMessage) {
    if (type == ValueType::ByteArray) {
        QByteArray mask;
        if (!parseAoBPattern(text, outBytes, &mask)) {
            if (errorMessage) *errorMessage = QStringLiteral("Invalid byte array (expected hex bytes like '48 8B 05').");
            return false;
        }
        for (char m : mask) {
            if (m == 0) {
                if (errorMessage) *errorMessage = QStringLiteral("Wildcards cannot be written.");
                return false;
            }
        }
        return true;
    }
    if (isStringOrAobType(type))
        return encodeStringValue(text, type, outBytes, errorMessage);
    const bool ok = parseScalarValue(text, type, hexInput, signedValues, outBytes);
    if (!ok && errorMessage)
        *errorMessage = QStringLiteral("Invalid value for selected type.");
    return ok;
}

int compareBytes(const uint8_t *a, const uint8_t *b, ValueType type, bool signedValues) {
    if (isFloatType(type)) {
        const double va = (type == ValueType::Float) ? static_cast<double>(loadLE<float>(a)) : loadLE<double>(a);
        const double vb = (type == ValueType::Float) ? static_cast<double>(loadLE<float>(b)) : loadLE<double>(b);
        if (va < vb) return -1;
        if (va > vb) return 1;
        return 0;
    }
    if (signedValues) {
        int64_t va = 0, vb = 0;
        switch (type) {
        case ValueType::Int8: va = loadLE<int8_t>(a); vb = loadLE<int8_t>(b); break;
        case ValueType::Int16: va = loadLE<int16_t>(a); vb = loadLE<int16_t>(b); break;
        case ValueType::Int32: va = loadLE<int32_t>(a); vb = loadLE<int32_t>(b); break;
        case ValueType::Int64: va = loadLE<int64_t>(a); vb = loadLE<int64_t>(b); break;
        default: break;
        }
        return (va < vb) ? -1 : ((va > vb) ? 1 : 0);
    }
    uint64_t va = 0, vb = 0;
    switch (type) {
    case ValueType::Int8: va = loadLE<uint8_t>(a); vb = loadLE<uint8_t>(b); break;
    case ValueType::Int16: va = loadLE<uint16_t>(a); vb = loadLE<uint16_t>(b); break;
    case ValueType::Int32: va = loadLE<uint32_t>(a); vb = loadLE<uint32_t>(b); break;
    case ValueType::Int64: va = loadLE<uint64_t>(a); vb = loadLE<uint64_t>(b); break;
    default: break;
    }
    return (va < vb) ? -1 : ((va > vb) ? 1 : 0);
}

// ---------------------------------------------------------------------------
// Scanner algorithms
// ---------------------------------------------------------------------------

static void scanStringChunk(const uint8_t *buf, size_t scanEnd, quint64 chunkBase,
                            ValueType type, bool hasWildcard, bool caseSensitive, bool isUtf16,
                            const uint8_t *patData, const uint8_t *maskData, size_t patLen,
                            size_t step, std::vector<ScanHit> &hits, bool *hitLimitReached) {
    if (patLen == 0)
        return;
    const bool useExactMemchr = (type == ValueType::ByteArray && !hasWildcard)
                                || (type != ValueType::ByteArray && caseSensitive);
    size_t anchorIdx = 0;
    uint8_t anchorByte = patData[0];
    bool hasAnchor = false;
    if (type == ValueType::ByteArray && hasWildcard) {
        for (size_t k = 0; k < patLen; ++k) {
            if (maskData[k]) {
                anchorIdx = k;
                anchorByte = patData[k];
                hasAnchor = true;
                break;
            }
        }
    }

    if (useExactMemchr && step == 1) {
        size_t i = 0;
        while (i < scanEnd) {
            const void *p = std::memchr(buf + i, patData[0], scanEnd - i);
            if (!p)
                break;
            const size_t pos = static_cast<size_t>(static_cast<const uint8_t *>(p) - buf);
            if (patLen == 1 || std::memcmp(buf + pos, patData, patLen) == 0) {
                ScanHit h;
                h.address = chunkBase + pos;
                h.byteLen = static_cast<uint8_t>(std::min<size_t>(patLen, 8));
                std::memcpy(h.prevBytes.data(), buf + pos, h.byteLen);
                hits.push_back(h);
                if (hits.size() >= kMaxScanHits) {
                    *hitLimitReached = true;
                    return;
                }
            }
            i = pos + 1;
        }
        return;
    }

    if (type == ValueType::ByteArray && hasWildcard && hasAnchor) {
        size_t i = 0;
        while (i < scanEnd) {
            const void *p = std::memchr(buf + i + anchorIdx, anchorByte, scanEnd - i);
            if (!p)
                break;
            const size_t pos = static_cast<size_t>(static_cast<const uint8_t *>(p) - buf) - anchorIdx;
            if (bytesEqualMask(buf + pos, patData, maskData, patLen)) {
                ScanHit h;
                h.address = chunkBase + pos;
                h.byteLen = static_cast<uint8_t>(std::min<size_t>(patLen, 8));
                std::memcpy(h.prevBytes.data(), buf + pos, h.byteLen);
                hits.push_back(h);
                if (hits.size() >= kMaxScanHits) {
                    *hitLimitReached = true;
                    return;
                }
            }
            i = pos + 1;
        }
        return;
    }

    for (size_t i = 0; i < scanEnd; i += step) {
        bool hit = false;
        if (type == ValueType::ByteArray && hasWildcard)
            hit = bytesEqualMask(buf + i, patData, maskData, patLen);
        else if (type != ValueType::ByteArray && !caseSensitive)
            hit = bytesEqualCI(buf + i, patData, patLen, isUtf16);
        else
            hit = (std::memcmp(buf + i, patData, patLen) == 0);
        if (hit) {
            ScanHit h;
            h.address = chunkBase + i;
            h.byteLen = static_cast<uint8_t>(std::min<size_t>(patLen, 8));
            std::memcpy(h.prevBytes.data(), buf + i, h.byteLen);
            hits.push_back(h);
            if (hits.size() >= kMaxScanHits) {
                *hitLimitReached = true;
                return;
            }
        }
    }
}

template <typename T>
static void scanNumericChunkTyped(const uint8_t *cur, const uint8_t *prev,
                                  size_t startI, size_t len, size_t align,
                                  quint64 baseAddr, ScanMode mode,
                                  T v1, T v2,
                                  std::vector<ScanHit> &hits, bool *hitLimitReached,
                                  size_t maxHits) {
    constexpr size_t sz = sizeof(T);
    const T lo = (v1 < v2) ? v1 : v2;
    const T hi = (v1 < v2) ? v2 : v1;
    auto pushHit = [&](size_t i, T val) {
        ScanHit h;
        h.address = baseAddr + i;
        h.byteLen = static_cast<uint8_t>(sz);
        std::memcpy(h.prevBytes.data(), &val, sz);
        hits.push_back(h);
        if (hits.size() >= maxHits) {
            *hitLimitReached = true;
            return false;
        }
        return true;
    };
    switch (mode) {
    case ScanMode::Exact:
        for (size_t i = startI; i + sz <= len; i += align) {
            T c;
            std::memcpy(&c, cur + i, sz);
            if (c == v1 && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::GreaterThan:
        for (size_t i = startI; i + sz <= len; i += align) {
            T c;
            std::memcpy(&c, cur + i, sz);
            if (c > v1 && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::LessThan:
        for (size_t i = startI; i + sz <= len; i += align) {
            T c;
            std::memcpy(&c, cur + i, sz);
            if (c < v1 && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::Between:
        for (size_t i = startI; i + sz <= len; i += align) {
            T c;
            std::memcpy(&c, cur + i, sz);
            if (c >= lo && c <= hi && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::Changed:
        if (!prev)
            return;
        for (size_t i = startI; i + sz <= len; i += align) {
            T c, p;
            std::memcpy(&c, cur + i, sz);
            std::memcpy(&p, prev + i, sz);
            if (c != p && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::Unchanged:
        if (!prev)
            return;
        for (size_t i = startI; i + sz <= len; i += align) {
            T c, p;
            std::memcpy(&c, cur + i, sz);
            std::memcpy(&p, prev + i, sz);
            if (c == p && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::Increased:
        if (!prev)
            return;
        for (size_t i = startI; i + sz <= len; i += align) {
            T c, p;
            std::memcpy(&c, cur + i, sz);
            std::memcpy(&p, prev + i, sz);
            if (c > p && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::Decreased:
        if (!prev)
            return;
        for (size_t i = startI; i + sz <= len; i += align) {
            T c, p;
            std::memcpy(&c, cur + i, sz);
            std::memcpy(&p, prev + i, sz);
            if (c < p && !pushHit(i, c))
                return;
        }
        return;
    case ScanMode::IncreasedBy:
        if (!prev)
            return;
        if constexpr (std::is_signed_v<T>) {
            if (v1 < 0)
                return;
        }
        {
            using U = std::make_unsigned_t<T>;
            const U targetDelta = static_cast<U>(v1);
            for (size_t i = startI; i + sz <= len; i += align) {
                T c, p;
                std::memcpy(&c, cur + i, sz);
                std::memcpy(&p, prev + i, sz);
                if (c >= p && static_cast<U>(static_cast<U>(c) - static_cast<U>(p)) == targetDelta && !pushHit(i, c))
                    return;
            }
        }
        return;
    case ScanMode::DecreasedBy:
        if (!prev)
            return;
        if constexpr (std::is_signed_v<T>) {
            if (v1 < 0)
                return;
        }
        {
            using U = std::make_unsigned_t<T>;
            const U targetDelta = static_cast<U>(v1);
            for (size_t i = startI; i + sz <= len; i += align) {
                T c, p;
                std::memcpy(&c, cur + i, sz);
                std::memcpy(&p, prev + i, sz);
                if (p >= c && static_cast<U>(static_cast<U>(p) - static_cast<U>(c)) == targetDelta && !pushHit(i, c))
                    return;
            }
        }
        return;
    case ScanMode::UnknownInitial:
        return;
    }
}

static void scanNumericChunkFast(const uint8_t *cur, const uint8_t *prev,
                                 size_t startI, size_t len, size_t align,
                                 quint64 baseAddr, ValueType type, ScanMode mode,
                                 bool signedValues, bool hasV1, bool hasV2,
                                 const QByteArray &v1Bytes, const QByteArray &v2Bytes,
                                 double f1, double f1Tol, double f2,
                                 std::vector<ScanHit> &hits, bool *hitLimitReached,
                                 size_t maxHits) {
    if (!isFloatType(type)) {
        auto runInt = [&](auto tag) {
            using T = decltype(tag);
            T v1 = 0, v2 = 0;
            if (hasV1 && static_cast<size_t>(v1Bytes.size()) >= sizeof(T))
                std::memcpy(&v1, v1Bytes.constData(), sizeof(T));
            if (hasV2 && static_cast<size_t>(v2Bytes.size()) >= sizeof(T))
                std::memcpy(&v2, v2Bytes.constData(), sizeof(T));
            scanNumericChunkTyped<T>(cur, prev, startI, len, align, baseAddr, mode,
                                     v1, v2, hits, hitLimitReached, maxHits);
        };
        if (signedValues) {
            switch (type) {
            case ValueType::Int8: runInt(int8_t{}); return;
            case ValueType::Int16: runInt(int16_t{}); return;
            case ValueType::Int32: runInt(int32_t{}); return;
            case ValueType::Int64: runInt(int64_t{}); return;
            default: break;
            }
        } else {
            switch (type) {
            case ValueType::Int8: runInt(uint8_t{}); return;
            case ValueType::Int16: runInt(uint16_t{}); return;
            case ValueType::Int32: runInt(uint32_t{}); return;
            case ValueType::Int64: runInt(uint64_t{}); return;
            default: break;
            }
        }
    }
    const size_t valSize = static_cast<size_t>(valueTypeByteSize(type));
    for (size_t i = startI; i + valSize <= len; i += align) {
        if (matchNumericBytes(cur + i, prev ? (prev + i) : nullptr, type, mode,
                              signedValues, hasV1, hasV2, v1Bytes, v2Bytes,
                              f1, f1Tol, f2)) {
            ScanHit h;
            h.address = baseAddr + i;
            h.byteLen = static_cast<uint8_t>(valSize);
            std::memcpy(h.prevBytes.data(), cur + i, valSize);
            hits.push_back(h);
            if (hits.size() >= maxHits) {
                *hitLimitReached = true;
                return;
            }
        }
    }
}

ScanResult firstScan(qint64 pid, const ScanOptions &opts,
                     const std::atomic<bool> &cancelFlag,
                     const ProgressCallback &progressCb) {
    ScanResult res;
    QString err;
    const QVector<MemoryRegion> regions = readRegions(
        pid, opts.writableOnly, opts.includeExecutable, opts.startAddr, opts.endAddr, &err);
    if (regions.isEmpty()) {
        res.error = err.isEmpty() ? QStringLiteral("No scannable memory regions.") : err;
        return res;
    }

    quint64 totalBytes = 0;
    for (const MemoryRegion &r : regions)
        totalBytes += (r.end - r.start);

    if (opts.mode == ScanMode::UnknownInitial) {
        if (isStringOrAobType(opts.type)) {
            res.error = QStringLiteral("Unknown initial value is only supported for numeric types.");
            return res;
        }
        quint64 captured = 0;
        for (const MemoryRegion &r : regions) {
            if (cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            quint64 off = 0;
            const quint64 rLen = r.end - r.start;
            while (off < rLen) {
                if (cancelFlag.load(std::memory_order_relaxed)) {
                    res.cancelled = true;
                    return res;
                }
                if (captured >= kMaxSnapshotBytes) {
                    res.truncated = true;
                    break;
                }
                const size_t chunk = static_cast<size_t>(
                    std::min<quint64>({kReadChunkBytes, rLen - off, kMaxSnapshotBytes - captured}));
                QByteArray data(static_cast<int>(chunk), Qt::Uninitialized);
                if (readMemory(pid, r.start + off, data.data(), chunk)) {
                    RegionSnapshot snap;
                    snap.start = r.start + off;
                    snap.data = std::move(data);
                    res.snapshots.push_back(std::move(snap));
                    captured += chunk;
                }
                off += chunk;
                res.bytesScanned += chunk;
                if (progressCb && totalBytes > 0)
                    progressCb(static_cast<double>(res.bytesScanned) / static_cast<double>(totalBytes),
                               QStringLiteral("Snapshotting memory…"));
            }
            if (res.truncated)
                break;
        }
        return res;
    }

    // Pattern scan: String / AoB
    if (isStringOrAobType(opts.type)) {
        QByteArray needle;
        QByteArray mask;
        if (opts.type == ValueType::ByteArray) {
            if (!parseAoBPattern(opts.value1, &needle, &mask)) {
                res.error = QStringLiteral("Invalid byte array pattern.");
                return res;
            }
        } else {
            if (!encodeStringValue(opts.value1, opts.type, &needle, &res.error)) {
                if (res.error.isEmpty())
                    res.error = QStringLiteral("Enter a valid search string.");
                return res;
            }
            mask.fill('\x01', needle.size());
        }
        const bool isUtf16 = (opts.type == ValueType::StringUtf16);
        const bool hasWildcard = mask.contains('\x00');
        if (opts.type != ValueType::ByteArray && !opts.caseSensitive)
            needle = prelowerNeedle(needle, isUtf16);
        res.stringMatchLen = needle.size();
        const size_t patLen = static_cast<size_t>(needle.size());
        const size_t step = isUtf16 ? 2 : 1;
        const uint8_t *patData = reinterpret_cast<const uint8_t *>(needle.constData());
        const uint8_t *maskData = reinterpret_cast<const uint8_t *>(mask.constData());

        std::vector<uint8_t> buf;
        for (const MemoryRegion &r : regions) {
            if (cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            const quint64 rLen = r.end - r.start;
            quint64 off = 0;
            while (off < rLen) {
                if (cancelFlag.load(std::memory_order_relaxed)) {
                    res.cancelled = true;
                    return res;
                }
                const size_t want = static_cast<size_t>(std::min<quint64>(kReadChunkBytes + patLen, rLen - off));
                if (want < patLen)
                    break;
                buf.resize(want);
                if (readMemory(pid, r.start + off, buf.data(), want)) {
                    const size_t scanEnd = std::min<size_t>(want - patLen + 1, kReadChunkBytes);
                    scanStringChunk(buf.data(), scanEnd, r.start + off, opts.type, hasWildcard,
                                    opts.caseSensitive, isUtf16, patData, maskData, patLen, step,
                                    res.hits, &res.hitLimitReached);
                }
                if (res.hitLimitReached)
                    break;
                const size_t advance = static_cast<size_t>(std::min<quint64>(kReadChunkBytes, rLen - off));
                off += advance;
                res.bytesScanned += advance;
                if (progressCb && totalBytes > 0)
                    progressCb(static_cast<double>(res.bytesScanned) / static_cast<double>(totalBytes),
                               QStringLiteral("Scanning…"));
            }
            if (res.hitLimitReached)
                break;
        }
        return res;
    }

    // Numeric first scan
    const size_t valSize = static_cast<size_t>(valueTypeByteSize(opts.type));
    const size_t align = opts.fastScan ? std::min<size_t>(valSize, 4) : 1;
    QByteArray v1Bytes, v2Bytes;
    bool hasV1 = false, hasV2 = false;
    double f1 = 0.0, f1Tol = 0.0, f2 = 0.0;

    if (isFloatType(opts.type)) {
        hasV1 = parseDoubleWithTolerance(opts.value1, opts.type == ValueType::Float, opts.floatRounded, &f1, &f1Tol);
        if (opts.mode == ScanMode::Between)
            hasV2 = parseDoubleWithTolerance(opts.value2, opts.type == ValueType::Float, opts.floatRounded, &f2, nullptr);
    } else {
        hasV1 = parseScalarValue(opts.value1, opts.type, opts.hexInput, opts.signedValues, &v1Bytes);
        if (opts.mode == ScanMode::Between)
            hasV2 = parseScalarValue(opts.value2, opts.type, opts.hexInput, opts.signedValues, &v2Bytes);
    }
    if (!hasV1 || (opts.mode == ScanMode::Between && !hasV2)) {
        res.error = QStringLiteral("Enter a valid numeric search value.");
        return res;
    }

    const unsigned hwThreads = std::min<unsigned>(std::max(1u, std::thread::hardware_concurrency()), 8u);
    const bool useParallel = (hwThreads > 1 && totalBytes >= 4ULL * 1024ULL * 1024ULL && regions.size() > 1);
    if (useParallel) {
        std::atomic<size_t> nextIdx{0};
        std::atomic<quint64> scannedAtomic{0};
        std::atomic<bool> limitHit{false};
        std::mutex progressMtx;
        std::atomic<int64_t> lastProgMs{0};
        const size_t numThreads = std::min<size_t>(hwThreads, static_cast<size_t>(regions.size()));
        const size_t perWorkerCap = kMaxScanHits;
        std::vector<std::vector<ScanHit>> workerHits(numThreads);
        std::vector<std::thread> threads;
        threads.reserve(numThreads);
        for (size_t t = 0; t < numThreads; ++t) {
            threads.emplace_back([&, t]() {
                std::vector<uint8_t> buf;
                bool localLimit = false;
                while (!cancelFlag.load(std::memory_order_relaxed) && !limitHit.load(std::memory_order_relaxed)) {
                    const size_t idx = nextIdx.fetch_add(1, std::memory_order_relaxed);
                    if (idx >= static_cast<size_t>(regions.size()))
                        break;
                    const MemoryRegion &r = regions[static_cast<qsizetype>(idx)];
                    const quint64 rLen = r.end - r.start;
                    quint64 off = 0;
                    while (off < rLen) {
                        if (cancelFlag.load(std::memory_order_relaxed) || limitHit.load(std::memory_order_relaxed))
                            break;
                        const size_t chunk = static_cast<size_t>(std::min<quint64>(kReadChunkBytes, rLen - off));
                        if (chunk < valSize)
                            break;
                        buf.resize(chunk);
                        if (readMemory(pid, r.start + off, buf.data(), chunk)) {
                            const quint64 chunkBase = r.start + off;
                            const size_t rem = static_cast<size_t>(chunkBase % align);
                            const size_t startI = (rem == 0) ? 0 : (align - rem);
                            scanNumericChunkFast(buf.data(), nullptr, startI, chunk, align, chunkBase,
                                                 opts.type, opts.mode, opts.signedValues,
                                                 hasV1, hasV2, v1Bytes, v2Bytes, f1, f1Tol, f2,
                                                 workerHits[t], &localLimit, perWorkerCap);
                            if (localLimit) {
                                limitHit.store(true, std::memory_order_relaxed);
                                break;
                            }
                        }
                        off += chunk;
                        const quint64 done = scannedAtomic.fetch_add(chunk, std::memory_order_relaxed) + chunk;
                        if (progressCb && totalBytes > 0) {
                            const int64_t nowMs = std::chrono::duration_cast<std::chrono::milliseconds>(
                                                      std::chrono::steady_clock::now().time_since_epoch())
                                                      .count();
                            const int64_t prevMs = lastProgMs.load(std::memory_order_relaxed);
                            if (done >= totalBytes || nowMs - prevMs >= 40) {
                                std::lock_guard<std::mutex> lk(progressMtx);
                                lastProgMs.store(nowMs, std::memory_order_relaxed);
                                progressCb(static_cast<double>(done) / static_cast<double>(totalBytes),
                                           QStringLiteral("Scanning…"));
                            }
                        }
                    }
                }
            });
        }
        for (std::thread &th : threads)
            th.join();
        res.bytesScanned = scannedAtomic.load(std::memory_order_relaxed);
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        size_t totalHits = 0;
        for (const auto &v : workerHits)
            totalHits += v.size();
        res.hits.reserve(std::min(totalHits, kMaxScanHits));
        for (auto &v : workerHits) {
            for (const ScanHit &h : v) {
                res.hits.push_back(h);
                if (res.hits.size() >= kMaxScanHits) {
                    res.hitLimitReached = true;
                    break;
                }
            }
            if (res.hitLimitReached)
                break;
        }
        if (limitHit.load(std::memory_order_relaxed))
            res.hitLimitReached = true;
        std::sort(res.hits.begin(), res.hits.end(), [](const ScanHit &a, const ScanHit &b) {
            return a.address < b.address;
        });
        return res;
    }

    std::vector<uint8_t> buf;
    for (const MemoryRegion &r : regions) {
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        const quint64 rLen = r.end - r.start;
        quint64 off = 0;
        while (off < rLen) {
            if (cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            const size_t chunk = static_cast<size_t>(std::min<quint64>(kReadChunkBytes, rLen - off));
            if (chunk < valSize)
                break;
            buf.resize(chunk);
            if (readMemory(pid, r.start + off, buf.data(), chunk)) {
                const quint64 chunkBase = r.start + off;
                const size_t rem = static_cast<size_t>(chunkBase % align);
                const size_t startI = (rem == 0) ? 0 : (align - rem);
                scanNumericChunkFast(buf.data(), nullptr, startI, chunk, align, chunkBase,
                                     opts.type, opts.mode, opts.signedValues,
                                     hasV1, hasV2, v1Bytes, v2Bytes, f1, f1Tol, f2,
                                     res.hits, &res.hitLimitReached, kMaxScanHits);
            }
            if (res.hitLimitReached)
                break;
            off += chunk;
            res.bytesScanned += chunk;
            if (progressCb && totalBytes > 0)
                progressCb(static_cast<double>(res.bytesScanned) / static_cast<double>(totalBytes),
                           QStringLiteral("Scanning…"));
        }
        if (res.hitLimitReached)
            break;
    }
    return res;
}

ScanResult nextScanFromSnapshots(qint64 pid,
                                 const std::vector<RegionSnapshot> &snapshots,
                                 const ScanOptions &opts,
                                 const std::atomic<bool> &cancelFlag,
                                 const ProgressCallback &progressCb) {
    ScanResult res;
    if (isStringOrAobType(opts.type)) {
        res.error = QStringLiteral("Next scan from snapshot is only supported for numeric types.");
        return res;
    }
    const size_t valSize = static_cast<size_t>(valueTypeByteSize(opts.type));
    const size_t align = opts.fastScan ? std::min<size_t>(valSize, 4) : 1;

    QByteArray v1Bytes, v2Bytes;
    bool hasV1 = false, hasV2 = false;
    double f1 = 0.0, f1Tol = 0.0, f2 = 0.0;
    const bool needsV1 = (opts.mode == ScanMode::Exact || opts.mode == ScanMode::IncreasedBy
                          || opts.mode == ScanMode::DecreasedBy || opts.mode == ScanMode::GreaterThan
                          || opts.mode == ScanMode::LessThan || opts.mode == ScanMode::Between);
    if (needsV1) {
        if (isFloatType(opts.type)) {
            hasV1 = parseDoubleWithTolerance(opts.value1, opts.type == ValueType::Float, opts.floatRounded, &f1, &f1Tol);
            if (opts.mode == ScanMode::Between)
                hasV2 = parseDoubleWithTolerance(opts.value2, opts.type == ValueType::Float, opts.floatRounded, &f2, nullptr);
        } else {
            hasV1 = parseScalarValue(opts.value1, opts.type, opts.hexInput, opts.signedValues, &v1Bytes);
            if (opts.mode == ScanMode::Between)
                hasV2 = parseScalarValue(opts.value2, opts.type, opts.hexInput, opts.signedValues, &v2Bytes);
        }
        if (!hasV1 || (opts.mode == ScanMode::Between && !hasV2)) {
            res.error = QStringLiteral("Enter a valid numeric search value.");
            return res;
        }
    }

    quint64 totalBytes = 0;
    for (const RegionSnapshot &s : snapshots)
        totalBytes += static_cast<quint64>(s.data.size());

    std::vector<uint8_t> curBuf;
    for (const RegionSnapshot &snap : snapshots) {
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        const size_t len = static_cast<size_t>(snap.data.size());
        if (len < valSize)
            continue;
        curBuf.resize(len);
        if (readMemory(pid, snap.start, curBuf.data(), len)) {
            const uint8_t *prevData = reinterpret_cast<const uint8_t *>(snap.data.constData());
            const size_t rem = static_cast<size_t>(snap.start % align);
            const size_t startI = (rem == 0) ? 0 : (align - rem);
            scanNumericChunkFast(curBuf.data(), prevData, startI, len, align, snap.start,
                                 opts.type, opts.mode, opts.signedValues,
                                 hasV1, hasV2, v1Bytes, v2Bytes, f1, f1Tol, f2,
                                 res.hits, &res.hitLimitReached, kMaxScanHits);
        }
        res.bytesScanned += len;
        if (progressCb && totalBytes > 0)
            progressCb(static_cast<double>(res.bytesScanned) / static_cast<double>(totalBytes),
                       QStringLiteral("Comparing snapshot…"));
        if (res.hitLimitReached)
            break;
    }
    return res;
}

ScanResult nextScanFromHits(qint64 pid,
                            const std::vector<ScanHit> &prevHits,
                            const ScanOptions &opts,
                            const std::atomic<bool> &cancelFlag,
                            const ProgressCallback &progressCb) {
    ScanResult res;
    if (prevHits.empty())
        return res;

    if (isStringOrAobType(opts.type)) {
        QByteArray needle, mask;
        if (opts.type == ValueType::ByteArray) {
            if (!parseAoBPattern(opts.value1, &needle, &mask)) {
                res.error = QStringLiteral("Invalid byte array pattern.");
                return res;
            }
        } else {
            if (!encodeStringValue(opts.value1, opts.type, &needle, &res.error)) {
                if (res.error.isEmpty())
                    res.error = QStringLiteral("Enter a valid search string.");
                return res;
            }
            mask.fill('\x01', needle.size());
        }
        const bool isUtf16 = (opts.type == ValueType::StringUtf16);
        if (opts.type != ValueType::ByteArray && !opts.caseSensitive)
            needle = prelowerNeedle(needle, isUtf16);
        res.stringMatchLen = needle.size();
        const size_t patLen = static_cast<size_t>(needle.size());
        const uint8_t *patData = reinterpret_cast<const uint8_t *>(needle.constData());
        const uint8_t *maskData = reinterpret_cast<const uint8_t *>(mask.constData());
        std::vector<uint8_t> spanBuf;
        size_t i = 0;
        while (i < prevHits.size()) {
            if (cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            const quint64 spanStart = prevHits[i].address;
            quint64 spanEnd = spanStart + patLen;
            size_t j = i + 1;
            while (j < prevHits.size()
                   && prevHits[j].address >= spanStart
                   && (prevHits[j].address + patLen - spanStart) <= kCoalesceSpanBytes) {
                spanEnd = std::max(spanEnd, prevHits[j].address + patLen);
                ++j;
            }
            const size_t spanLen = static_cast<size_t>(spanEnd - spanStart);
            spanBuf.resize(spanLen);
            const bool gotSpan = readMemory(pid, spanStart, spanBuf.data(), spanLen);
            for (size_t k = i; k < j; ++k) {
                const uint8_t *dataPtr = nullptr;
                std::vector<uint8_t> singleBuf;
                if (gotSpan) {
                    dataPtr = spanBuf.data() + (prevHits[k].address - spanStart);
                } else {
                    singleBuf.resize(patLen);
                    if (!readMemory(pid, prevHits[k].address, singleBuf.data(), patLen))
                        continue;
                    dataPtr = singleBuf.data();
                }
                bool match = false;
                if (opts.type == ValueType::ByteArray)
                    match = bytesEqualMask(dataPtr, patData, maskData, patLen);
                else if (!opts.caseSensitive)
                    match = bytesEqualCI(dataPtr, patData, patLen, isUtf16);
                else
                    match = (std::memcmp(dataPtr, patData, patLen) == 0);
                if (match) {
                    ScanHit h = prevHits[k];
                    h.byteLen = static_cast<uint8_t>(std::min<size_t>(patLen, 8));
                    std::memcpy(h.prevBytes.data(), dataPtr, h.byteLen);
                    res.hits.push_back(h);
                }
            }
            i = j;
            if (progressCb)
                progressCb(static_cast<double>(i) / static_cast<double>(prevHits.size()),
                           QStringLiteral("Filtering results…"));
        }
        return res;
    }

    const size_t valSize = static_cast<size_t>(valueTypeByteSize(opts.type));
    QByteArray v1Bytes, v2Bytes;
    bool hasV1 = false, hasV2 = false;
    double f1 = 0.0, f1Tol = 0.0, f2 = 0.0;
    const bool needsV1 = (opts.mode == ScanMode::Exact || opts.mode == ScanMode::IncreasedBy
                          || opts.mode == ScanMode::DecreasedBy || opts.mode == ScanMode::GreaterThan
                          || opts.mode == ScanMode::LessThan || opts.mode == ScanMode::Between);
    if (needsV1) {
        if (isFloatType(opts.type)) {
            hasV1 = parseDoubleWithTolerance(opts.value1, opts.type == ValueType::Float, opts.floatRounded, &f1, &f1Tol);
            if (opts.mode == ScanMode::Between)
                hasV2 = parseDoubleWithTolerance(opts.value2, opts.type == ValueType::Float, opts.floatRounded, &f2, nullptr);
        } else {
            hasV1 = parseScalarValue(opts.value1, opts.type, opts.hexInput, opts.signedValues, &v1Bytes);
            if (opts.mode == ScanMode::Between)
                hasV2 = parseScalarValue(opts.value2, opts.type, opts.hexInput, opts.signedValues, &v2Bytes);
        }
        if (!hasV1 || (opts.mode == ScanMode::Between && !hasV2)) {
            res.error = QStringLiteral("Enter a valid numeric search value.");
            return res;
        }
    }

    // Coalesce sorted hits into 64 KB span reads for fast next scans.
    std::vector<uint8_t> spanBuf;
    size_t idx = 0;
    const size_t total = prevHits.size();
    while (idx < total) {
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        const quint64 spanStart = prevHits[idx].address;
        size_t endIdx = idx + 1;
        quint64 spanEnd = spanStart + valSize;
        while (endIdx < total) {
            const quint64 nextEnd = prevHits[endIdx].address + valSize;
            if (nextEnd <= spanStart || nextEnd - spanStart > kCoalesceSpanBytes)
                break;
            spanEnd = std::max(spanEnd, nextEnd);
            ++endIdx;
        }
        const size_t spanLen = static_cast<size_t>(spanEnd - spanStart);
        spanBuf.resize(spanLen);
        if (readMemory(pid, spanStart, spanBuf.data(), spanLen)) {
            for (size_t k = idx; k < endIdx; ++k) {
                const ScanHit &prev = prevHits[k];
                const size_t off = static_cast<size_t>(prev.address - spanStart);
                if (off + valSize > spanLen)
                    continue;
                const uint8_t *cur = spanBuf.data() + off;
                if (matchNumericBytes(cur, prev.prevBytes.data(), opts.type, opts.mode,
                                      opts.signedValues, hasV1, hasV2, v1Bytes, v2Bytes,
                                      f1, f1Tol, f2)) {
                    ScanHit h;
                    h.address = prev.address;
                    h.byteLen = static_cast<uint8_t>(valSize);
                    std::memcpy(h.prevBytes.data(), cur, valSize);
                    res.hits.push_back(h);
                }
            }
        } else if (endIdx - idx > 1) {
            // Span might straddle an unmapped hole; fall back to individual reads.
            uint8_t single[8]{};
            for (size_t k = idx; k < endIdx; ++k) {
                const ScanHit &prev = prevHits[k];
                if (!readMemory(pid, prev.address, single, valSize))
                    continue;
                if (matchNumericBytes(single, prev.prevBytes.data(), opts.type, opts.mode,
                                      opts.signedValues, hasV1, hasV2, v1Bytes, v2Bytes,
                                      f1, f1Tol, f2)) {
                    ScanHit h;
                    h.address = prev.address;
                    h.byteLen = static_cast<uint8_t>(valSize);
                    std::memcpy(h.prevBytes.data(), single, valSize);
                    res.hits.push_back(h);
                }
            }
        }
        idx = endIdx;
        if (progressCb && total > 0)
            progressCb(static_cast<double>(idx) / static_cast<double>(total),
                       QStringLiteral("Filtering results…"));
    }
    return res;
}

// ---------------------------------------------------------------------------
// Tier 2: Pointer Scanner
// ---------------------------------------------------------------------------

PointerScanResult scanPointers(qint64 pid, quint64 targetAddr,
                               int maxDepth, quint64 maxOffset,
                               int pointerSize, int maxResults,
                               const std::atomic<bool> &cancelFlag,
                               const ProgressCallback &progressCb) {
    PointerScanResult res;
    if (targetAddr == 0) {
        res.error = QStringLiteral("Invalid target address.");
        return res;
    }
    maxDepth = std::clamp(maxDepth, 1, 4);
    maxResults = std::clamp(maxResults, 1, 10000);
    pointerSize = (pointerSize == 4) ? 4 : 8;

    const QVector<ModuleInfo> modules = readModules(pid);
    QString err;
    const QVector<MemoryRegion> regions = readRegions(pid, false, false, 0, ~0ULL, &err);
    if (regions.isEmpty()) {
        res.error = err.isEmpty() ? QStringLiteral("No readable regions for pointer scan.") : err;
        return res;
    }

    const quint64 minStart = regions.first().start;
    const quint64 maxEnd = regions.last().end;

    struct PtrSlot {
        quint64 pointed;
        quint64 addr;
    };
    std::vector<PtrSlot> ptrMap;
    constexpr size_t kMaxPtrSlots = 16ULL * 1024ULL * 1024ULL; // safety cap

    quint64 totalBytes = 0;
    for (const MemoryRegion &r : regions)
        totalBytes += (r.end - r.start);
    quint64 scannedBytes = 0;
    ptrMap.reserve(static_cast<size_t>(std::min<quint64>(totalBytes / 16ULL, 1ULL << 20)));

    std::vector<uint8_t> buf;
    for (const MemoryRegion &r : regions) {
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        const quint64 rLen = r.end - r.start;
        quint64 off = 0;
        while (off < rLen) {
            if (cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            const size_t chunk = static_cast<size_t>(std::min<quint64>(kReadChunkBytes, rLen - off));
            buf.resize(chunk);
            if (readMemory(pid, r.start + off, buf.data(), chunk)) {
                const quint64 chunkBase = r.start + off;
                const size_t stride = static_cast<size_t>(pointerSize);
                const size_t rem = static_cast<size_t>(chunkBase % stride);
                const size_t startI = (rem == 0) ? 0 : (stride - rem);
                for (size_t i = startI; i + stride <= chunk; i += stride) {
                    const quint64 val = (pointerSize == 4)
                                            ? static_cast<quint64>(loadLE<uint32_t>(buf.data() + i))
                                            : loadLE<uint64_t>(buf.data() + i);
                    if (val < minStart || val >= maxEnd)
                        continue;
                    if (!addrInRegions(val, regions))
                        continue;
                    ptrMap.push_back(PtrSlot{val, chunkBase + i});
                    if (ptrMap.size() >= kMaxPtrSlots) {
                        res.truncated = true;
                        break;
                    }
                }
            }
            off += chunk;
            scannedBytes += chunk;
            if (progressCb && totalBytes > 0)
                progressCb(0.5 * (static_cast<double>(scannedBytes) / static_cast<double>(totalBytes)),
                           QStringLiteral("Indexing pointers…"));
            if (res.truncated)
                break;
        }
        if (res.truncated)
            break;
    }

    if (cancelFlag.load(std::memory_order_relaxed)) {
        res.cancelled = true;
        return res;
    }

    std::sort(ptrMap.begin(), ptrMap.end(), [](const PtrSlot &a, const PtrSlot &b) {
        if (a.pointed != b.pointed)
            return a.pointed < b.pointed;
        return a.addr < b.addr;
    });

    struct FrontierNode {
        quint64 addr = 0;
        std::array<qint64, 4> reversedOffsets{};
        uint8_t depth = 0;
    };

    std::vector<FrontierNode> frontier;
    frontier.push_back(FrontierNode{targetAddr, {}, 0});
    std::unordered_set<quint64> visited;
    visited.insert(targetAddr);

    for (int depth = 1; depth <= maxDepth; ++depth) {
        if (cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        if (frontier.empty() || res.chains.size() >= maxResults)
            break;

        std::vector<FrontierNode> nextFrontier;
        constexpr size_t kMaxFrontierPerDepth = 50000;

        for (size_t fi = 0; fi < frontier.size(); ++fi) {
            if ((fi & 0x3F) == 0 && cancelFlag.load(std::memory_order_relaxed)) {
                res.cancelled = true;
                return res;
            }
            const FrontierNode &node = frontier[fi];
            const quint64 loVal = (node.addr > maxOffset) ? (node.addr - maxOffset) : 0;
            auto it = std::lower_bound(ptrMap.begin(), ptrMap.end(), loVal,
                                       [](const PtrSlot &slot, quint64 v) { return slot.pointed < v; });
            for (; it != ptrMap.end() && it->pointed <= node.addr; ++it) {
                const qint64 offset = static_cast<qint64>(node.addr - it->pointed);
                if (const ModuleInfo *m = findModuleForAddr(it->addr, modules)) {
                    PointerChain chain;
                    chain.moduleName = m->name;
                    chain.moduleOffset = it->addr - m->base;
                    chain.pointerSize = pointerSize;
                    chain.offsets.reserve(static_cast<qsizetype>(node.depth) + 1);
                    chain.offsets.append(offset);
                    for (int k = static_cast<int>(node.depth) - 1; k >= 0; --k)
                        chain.offsets.append(node.reversedOffsets[static_cast<size_t>(k)]);
                    chain.resolvedAddress = targetAddr;
                    res.chains.append(std::move(chain));
                    if (res.chains.size() >= maxResults)
                        break;
                } else if (depth < maxDepth && nextFrontier.size() < kMaxFrontierPerDepth
                           && visited.insert(it->addr).second) {
                    FrontierNode child;
                    child.addr = it->addr;
                    child.reversedOffsets = node.reversedOffsets;
                    child.reversedOffsets[node.depth] = offset;
                    child.depth = static_cast<uint8_t>(node.depth + 1);
                    nextFrontier.push_back(child);
                }
            }
            if (res.chains.size() >= maxResults)
                break;
        }
        if (progressCb) {
            const double frac = 0.5 + 0.5 * (static_cast<double>(depth) / static_cast<double>(maxDepth));
            progressCb(frac, QStringLiteral("Tracing depth %1/%2 (%3 found)…")
                                 .arg(depth).arg(maxDepth).arg(res.chains.size()));
        }
        frontier = std::move(nextFrontier);
    }

    return res;
}

PointerScanResult rescanPointers(qint64 pid,
                                 const QVector<PointerChain> &existingChains,
                                 quint64 newTargetAddr,
                                 const QVector<ModuleInfo> &modules,
                                 const std::atomic<bool> &cancelFlag,
                                 const ProgressCallback &progressCb) {
    PointerScanResult res;
    if (newTargetAddr == 0) {
        res.error = QStringLiteral("Invalid target address.");
        return res;
    }
    const int total = existingChains.size();
    for (int i = 0; i < total; ++i) {
        if ((i & 0xFF) == 0 && cancelFlag.load(std::memory_order_relaxed)) {
            res.cancelled = true;
            return res;
        }
        const PointerChain &c = existingChains[i];
        const QString baseExpr = QStringLiteral("%1+0x%2").arg(c.moduleName, QString::number(c.moduleOffset, 16));
        bool ok = false;
        const quint64 resolved = resolveAddress(pid, baseExpr, c.offsets, c.pointerSize, modules, &ok);
        if (ok && resolved == newTargetAddr) {
            PointerChain kept = c;
            kept.resolvedAddress = resolved;
            res.chains.append(std::move(kept));
        }
        if (progressCb && total > 0 && (i & 0xFF) == 0)
            progressCb(static_cast<double>(i) / static_cast<double>(total),
                       QStringLiteral("Rescanning pointers…"));
    }
    return res;
}

// ---------------------------------------------------------------------------
// Tier 2: Hex Viewer & Struct Dissector
// ---------------------------------------------------------------------------

HexPage readHexPage(qint64 pid, quint64 baseAddr, int byteCount) {
    HexPage page;
    page.baseAddress = baseAddr;
    byteCount = std::clamp(byteCount, 16, 4096);
    page.bytes.fill('\x00', byteCount);
    page.validMask.fill(false, byteCount);

    // Try fast single read first.
    int errNo = 0;
    if (readMemory(pid, baseAddr, page.bytes.data(), static_cast<size_t>(byteCount), &errNo)) {
        page.validMask.fill(true, byteCount);
        return page;
    }
    // Fall back to 16-byte rows so mapped portions near unmapped boundaries still display.
    bool anyOk = false;
    for (int off = 0; off < byteCount; off += 16) {
        const size_t n = static_cast<size_t>(std::min(16, byteCount - off));
        if (readMemory(pid, baseAddr + static_cast<quint64>(off), page.bytes.data() + off, n, &errNo)) {
            for (size_t k = 0; k < n; ++k)
                page.validMask[off + static_cast<int>(k)] = true;
            anyOk = true;
        }
    }
    if (!anyOk)
        page.error = QStringLiteral("Unreadable address %1").arg(formatHexAddress(baseAddr));
    return page;
}

QVector<StructRow> dissectStruct(qint64 pid, quint64 baseAddr, int sizeBytes,
                                 int stride, int pointerSize,
                                 const QVector<MemoryRegion> &regions,
                                 const QVector<ModuleInfo> &modules,
                                 QString *errorMessage) {
    QVector<StructRow> rows;
    sizeBytes = std::clamp(sizeBytes, 16, 4096);
    stride = (stride == 8) ? 8 : 4;
    pointerSize = (pointerSize == 4) ? 4 : 8;

    QByteArray buf(sizeBytes, '\0');
    int errNo = 0;
    if (!readMemory(pid, baseAddr, buf.data(), static_cast<size_t>(sizeBytes), &errNo)) {
        if (errorMessage)
            *errorMessage = QStringLiteral("Cannot read %1 (%2)")
                                .arg(formatHexAddress(baseAddr))
                                .arg(QString::fromLocal8Bit(std::strerror(errNo)));
        return rows;
    }

    const uint8_t *raw = reinterpret_cast<const uint8_t *>(buf.constData());
    for (int off = 0; off + stride <= sizeBytes; off += stride) {
        StructRow row;
        row.offset = static_cast<quint64>(off);
        row.address = baseAddr + static_cast<quint64>(off);

        QStringList hexParts;
        QString ascii;
        for (int k = 0; k < stride; ++k) {
            const uint8_t b = raw[off + k];
            hexParts.append(QString::number(b, 16).toUpper().rightJustified(2, '0'));
            ascii.append((b >= 0x20 && b <= 0x7E) ? QChar(b) : QChar('.'));
        }
        row.hexBytes = hexParts.join(' ');
        row.textPreview = ascii;

        if (off + 4 <= sizeBytes) {
            row.int32Val = QString::number(loadLE<int32_t>(raw + off));
            const float fv = loadLE<float>(raw + off);
            row.floatVal = std::isfinite(fv) ? QString::number(static_cast<double>(fv), 'g', 6) : QStringLiteral("NaN/Inf");
        }
        if (off + 8 <= sizeBytes && (off % 8 == 0)) {
            const double dv = loadLE<double>(raw + off);
            row.doubleVal = std::isfinite(dv) ? QString::number(dv, 'g', 10) : QStringLiteral("NaN/Inf");
        }
        if (off + pointerSize <= sizeBytes && (off % pointerSize == 0)) {
            const quint64 ptrVal = (pointerSize == 4)
                                       ? static_cast<quint64>(loadLE<uint32_t>(raw + off))
                                       : loadLE<uint64_t>(raw + off);
            if (ptrVal >= 0x1000 && addrInRegions(ptrVal, regions)) {
                row.pointerValid = true;
                row.pointerTarget = ptrVal;
                row.pointerVal = formatAddressWithModule(ptrVal, modules);
            }
        }
        rows.append(std::move(row));
    }
    return rows;
}

// ---------------------------------------------------------------------------
// Tier 2: Persistence (.json) and Cheat Engine (.CT XML)
// ---------------------------------------------------------------------------

bool saveTableJson(const QString &path, const QVector<CheatEntry> &entries, QString *errorMessage) {
    QDir().mkpath(QFileInfo(path).absolutePath());
    QJsonArray arr;
    for (const CheatEntry &e : entries) {
        QJsonObject obj;
        obj.insert("id", e.id);
        obj.insert("description", e.description);
        obj.insert("address", e.addressExpr);
        QJsonArray offs;
        for (qint64 o : e.offsets)
            offs.append(QString::number(o));
        obj.insert("offsets", offs);
        obj.insert("pointer_size", e.pointerSize == 4 ? 4 : 8);
        obj.insert("type", valueTypeToKey(e.type));
        obj.insert("hex", e.hex);
        obj.insert("signed", e.signedDisplay);
        obj.insert("string_length", std::clamp(e.stringLength, 1, 256));
        obj.insert("frozen", e.frozen);
        obj.insert("freeze_mode", freezeModeToKey(e.freezeMode));
        obj.insert("freeze_value", e.freezeValue);
        arr.append(obj);
    }
    QJsonObject root;
    root.insert("version", 1);
    root.insert("entries", arr);

    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    const QByteArray json = QJsonDocument(root).toJson(QJsonDocument::Indented);
    if (f.write(json) != json.size() || !f.commit()) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    return true;
}

bool loadTableJson(const QString &path, QVector<CheatEntry> *outEntries, QString *errorMessage) {
    if (!outEntries)
        return false;
    outEntries->clear();
    QFile f(path);
    if (!f.exists())
        return true;
    if (!f.open(QIODevice::ReadOnly)) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    QJsonParseError parseErr{};
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll(), &parseErr);
    if (parseErr.error != QJsonParseError::NoError || !doc.isObject()) {
        if (errorMessage) *errorMessage = parseErr.errorString();
        return false;
    }
    const QJsonArray arr = doc.object().value("entries").toArray();
    for (const QJsonValue &v : arr) {
        if (!v.isObject())
            continue;
        const QJsonObject obj = v.toObject();
        CheatEntry e;
        e.id = obj.value("id").toString();
        if (e.id.isEmpty())
            e.id = QUuid::createUuid().toString(QUuid::WithoutBraces);
        e.description = obj.value("description").toString();
        e.addressExpr = obj.value("address").toString();
        for (const QJsonValue &ov : obj.value("offsets").toArray()) {
            bool ok = false;
            const qint64 o = ov.isString() ? ov.toString().toLongLong(&ok)
                                           : static_cast<qint64>(ov.toDouble());
            if (ov.isString() ? ok : true)
                e.offsets.append(o);
        }
        e.pointerSize = (obj.value("pointer_size").toInt(8) == 4) ? 4 : 8;
        e.type = valueTypeFromKey(obj.value("type").toString("int32"));
        e.hex = obj.value("hex").toBool(false);
        e.signedDisplay = obj.value("signed").toBool(true);
        e.stringLength = std::clamp(obj.value("string_length").toInt(32), 1, 256);
        e.frozen = obj.value("frozen").toBool(false);
        e.freezeMode = freezeModeFromKey(obj.value("freeze_mode").toString("exact"));
        e.freezeValue = obj.value("freeze_value").toString();
        if (!e.addressExpr.isEmpty())
            outEntries->append(std::move(e));
    }
    return true;
}

bool importCheatTableCt(const QString &path, QVector<CheatEntry> *outEntries,
                        int *skippedScripts, QString *errorMessage) {
    if (!outEntries)
        return false;
    outEntries->clear();
    if (skippedScripts)
        *skippedScripts = 0;
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    QXmlStreamReader xml(&f);
    while (!xml.atEnd()) {
        xml.readNext();
        if (xml.isStartElement() && xml.name() == QLatin1String("CheatEntries"))
            parseCtCheatEntries(xml, outEntries, skippedScripts);
    }
    if (xml.hasError()) {
        if (errorMessage) *errorMessage = xml.errorString();
        return false;
    }
    return true;
}

bool exportCheatTableCt(const QString &path, const QVector<CheatEntry> &entries,
                        QString *errorMessage) {
    QDir().mkpath(QFileInfo(path).absolutePath());
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    QXmlStreamWriter xml(&f);
    xml.setAutoFormatting(true);
    xml.writeStartDocument();
    xml.writeStartElement("CheatTable");
    xml.writeAttribute("CheatEngineTableVersion", "45");
    xml.writeStartElement("CheatEntries");
    for (int i = 0; i < entries.size(); ++i)
        writeCtEntry(xml, i, entries[i]);
    xml.writeEndElement();
    xml.writeEndElement();
    xml.writeEndDocument();
    if (xml.hasError() || !f.commit()) {
        if (errorMessage) *errorMessage = f.errorString();
        return false;
    }
    return true;
}

} // namespace mem
