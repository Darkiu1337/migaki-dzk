// Theme watching follows Omacut / Omarchy (MIT, David Heinemeier Hansson).
#include "theme.h"

#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QFontDatabase>
#include <QGuiApplication>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSet>
#include <QStandardPaths>
#include <algorithm>
#include <cmath>

namespace {

// Signature Migaki Crimson palette:
// near-OLED neutral black surfaces with refined scarlet (#C8323C)
// and muted ember (#D46238) secondary accents.
const QHash<QString, QColor> &migakiPalette() {
    static const QHash<QString, QColor> colors{
        {"accent", QColor("#C8323C")},
        {"accent_hover", QColor("#DB4650")},
        {"accent_secondary", QColor("#D46238")},
        {"background", QColor("#070707")},
        {"sidebar", QColor("#030303")},
        {"surface", QColor("#0E0E0E")},
        {"surface_raised", QColor("#151515")},
        {"surface_hover", QColor("#1E1E1E")},
        {"border", QColor("#242424")},
        {"border_strong", QColor("#363636")},
        {"foreground", QColor("#FAFAFA")},
        {"selection", QColor("#1E1E1E")},
        {"muted", QColor("#8E8E8E")},
        {"red", QColor("#C8323C")},
        {"green", QColor("#00E676")},
        {"yellow", QColor("#FFD600")},
        {"orange", QColor("#FF6D00")},
        {"blue", QColor("#2979FF")},
        {"magenta", QColor("#D500F9")},
        {"cyan", QColor("#00E5FF")},
    };
    return colors;
}

const QHash<QString, QColor> &fallbackColors() {
    return migakiPalette();
}

const QList<QStringList> &aliases() {
    static const QList<QStringList> aliases{
        {"background", "bg", "color0"},
        {"foreground", "fg", "color7"},
        {"red", "color1"},
        {"green", "color2"},
        {"yellow", "color3"},
        {"blue", "color4"},
        {"magenta", "color5", "purple"},
        {"cyan", "color6"},
        {"muted", "color8", "dark_foreground"},
        {"selection", "selection_background", "color8", "background"},
        {"orange", "yellow"},
    };
    return aliases;
}

double luminance(const QColor &c) {
    auto linear = [](double v) { return v <= .04045 ? v / 12.92 : std::pow((v + .055) / 1.055, 2.4); };
    return .2126 * linear(c.redF()) + .7152 * linear(c.greenF()) + .0722 * linear(c.blueF());
}

QColor blend(const QColor &a, const QColor &b, double t) {
    const double u = 1.0 - std::clamp(t, 0.0, 1.0);
    return QColor::fromRgbF(
        static_cast<float>(a.redF() * u + b.redF() * (1.0 - u)),
        static_cast<float>(a.greenF() * u + b.greenF() * (1.0 - u)),
        static_cast<float>(a.blueF() * u + b.blueF() * (1.0 - u)),
        static_cast<float>(a.alphaF() * u + b.alphaF() * (1.0 - u)));
}

QColor withAlpha(const QColor &c, double a) {
    QColor out = c;
    out.setAlphaF(static_cast<float>(std::clamp(a, 0.0, 1.0)));
    return out;
}

QString matchInstalledFamily(const QString &candidate, const QStringList &installed) {
    const QString trimmed = candidate.trimmed();
    if (trimmed.isEmpty() || trimmed.contains(','))
        return {};
    for (const QString &fam : installed) {
        if (fam.compare(trimmed, Qt::CaseInsensitive) == 0)
            return fam;
    }
    return {};
}

QString readFontconfigFamily() {
    QFile file(QDir::homePath() + "/.config/fontconfig/fonts.conf");
    if (!file.open(QIODevice::ReadOnly))
        return {};
    const QString xml = QString::fromUtf8(file.readAll());
    static const QRegularExpression re(
        R"(<edit[^>]*name=["']family["'][^>]*>[\s\S]*?<string>([^<]+)</string>)");
    const QRegularExpressionMatch m = re.match(xml);
    if (!m.hasMatch())
        return {};
    QString fam = m.captured(1);
    fam.replace("&apos;", "'");
    fam.replace("&quot;", "\"");
    fam.replace("&lt;", "<");
    fam.replace("&gt;", ">");
    fam.replace("&amp;", "&");
    return fam.trimmed();
}

QStringList buildAvailableFontsFromList(const QStringList &installed, const QString &systemFont, const QString &currentFont) {
    QSet<QString> installedLower;
    installedLower.reserve(installed.size());
    for (const QString &fam : installed) {
        if (!fam.isEmpty())
            installedLower.insert(fam.toLower());
    }

    static const QStringList variantSuffixes{
        " Light", " ExtraLight", " UltraLight", " Thin", " Hair",
        " Book", " Regular", " Medium", " Med", " Ret",
        " SemiBold", " SemBd", " DemiBold", " Bold", " ExtraBold",
        " Heavy", " Black", " Ultra", " Condensed", " Compressed",
        " Two", " Four", " Eight",
    };

    QStringList out;
    QSet<QString> seenLower;
    auto addUnique = [&](const QString &fam) {
        const QString trimmed = fam.trimmed();
        if (trimmed.isEmpty() || trimmed.contains(','))
            return;
        const QString key = trimmed.toLower();
        if (seenLower.contains(key))
            return;
        seenLower.insert(key);
        out.append(trimmed);
    };

    for (const QString &fam : installed) {
        const QString trimmed = fam.trimmed();
        if (trimmed.isEmpty() || trimmed.contains(',') || trimmed.startsWith('.'))
            continue;
        if (trimmed.startsWith("Noto ")
            && trimmed != "Noto Sans"
            && trimmed != "Noto Sans Mono"
            && trimmed != "Noto Serif"
            && !trimmed.startsWith("Noto Sans CJK")) {
            continue;
        }
        bool isSubVariant = false;
        for (const QString &suffix : variantSuffixes) {
            if (trimmed.endsWith(suffix, Qt::CaseInsensitive)) {
                const QString base = trimmed.left(trimmed.size() - suffix.size()).trimmed();
                if (!base.isEmpty() && installedLower.contains(base.toLower())) {
                    isSubVariant = true;
                    break;
                }
            }
        }
        if (isSubVariant)
            continue;
        addUnique(trimmed);
    }

    addUnique(systemFont);
    if (!currentFont.isEmpty())
        addUnique(currentFont);

    std::sort(out.begin(), out.end(), [](const QString &a, const QString &b) {
        const int cmp = a.compare(b, Qt::CaseInsensitive);
        return cmp != 0 ? cmp < 0 : a < b;
    });
    return out;
}

QString resolveSystemUiFontFromList(const QStringList &installed, const QString &fcFamily) {
    if (const QString fc = matchInstalledFamily(fcFamily, installed); !fc.isEmpty())
        return fc;
    const QString gen = QFontDatabase::systemFont(QFontDatabase::GeneralFont).family().trimmed();
    if (!gen.isEmpty() && !gen.contains(','))
        return gen;
    const QString appFam = QGuiApplication::font().family().trimmed();
    if (!appFam.isEmpty() && !appFam.contains(','))
        return appFam;
    return QStringLiteral("sans-serif");
}

QString resolveSystemMonoFontFromList(const QString &activeUiFont, const QStringList &installed, const QString &fcFamily) {
    if (!activeUiFont.isEmpty() && QFontDatabase::isFixedPitch(activeUiFont))
        return activeUiFont;
    if (const QString fc = matchInstalledFamily(fcFamily, installed);
        !fc.isEmpty() && QFontDatabase::isFixedPitch(fc)) {
        return fc;
    }
    const QString fixed = QFontDatabase::systemFont(QFontDatabase::FixedFont).family().trimmed();
    if (!fixed.isEmpty() && !fixed.contains(','))
        return fixed;
    return QStringLiteral("monospace");
}

} // namespace

QString Theme::resolveSystemUiFont() {
    return resolveSystemUiFontFromList(QFontDatabase::families(), readFontconfigFamily());
}

QString Theme::resolveSystemMonoFont(const QString &activeUiFont) {
    return resolveSystemMonoFontFromList(activeUiFont, QFontDatabase::families(), readFontconfigFamily());
}

Theme::Theme(const QString &directory, QObject *parent, const QString &hyprctl, const QString &hyprlandEvents)
    : QObject(parent),
      m_mode(directory.isEmpty() ? QString("migaki") : QString("omarchy")),
      m_directory(directory.isEmpty() ? QDir::homePath() + "/.local/state/omarchy/current" : directory) {
    m_debounce.setSingleShot(true);
    m_debounce.setInterval(80);
    connect(&m_watcher, &QFileSystemWatcher::directoryChanged, this, [this] { m_debounce.start(); });
    connect(&m_watcher, &QFileSystemWatcher::fileChanged, this, [this] { m_debounce.start(); });
    connect(&m_debounce, &QTimer::timeout, this, &Theme::reload);

    const bool hyprland = directory.isEmpty() && !qEnvironmentVariableIsEmpty("HYPRLAND_INSTANCE_SIGNATURE");
    m_hyprctl = !hyprctl.isEmpty() ? hyprctl : hyprland ? QStandardPaths::findExecutable("hyprctl") : QString();
    m_roundingTimeout.setSingleShot(true);
    m_roundingTimeout.setInterval(500);
    connect(&m_roundingTimeout, &QTimer::timeout, &m_roundingProcess, &QProcess::kill);
    connect(&m_roundingProcess, &QProcess::errorOccurred, this, [this] { m_roundingTimeout.stop(); });
    connect(&m_roundingProcess, &QProcess::finished, this, [this](int code, QProcess::ExitStatus status) {
        m_roundingTimeout.stop();
        const auto value = QJsonDocument::fromJson(m_roundingProcess.readAllStandardOutput()).object().value("int");
        if (code == 0 && status == QProcess::NormalExit && value.isDouble() && value.toInt(-1) >= 0
            && value.toInt() != m_radius) {
            m_radius = value.toInt();
            if (m_mode == "omarchy") {
                rebuildCache();
                emit changed();
            }
        }
        if (m_roundingAgain) {
            m_roundingAgain = false;
            refreshRounding();
        }
    });

    const QString events = !hyprlandEvents.isEmpty() ? hyprlandEvents
                         : hyprland ? qEnvironmentVariable("XDG_RUNTIME_DIR") + "/hypr/"
                                          + qEnvironmentVariable("HYPRLAND_INSTANCE_SIGNATURE") + "/.socket2.sock"
                                    : QString();
    connect(&m_events, &QLocalSocket::readyRead, this, [this] {
        while (m_events.canReadLine())
            if (m_events.readLine().startsWith("configreloaded>>"))
                refreshRounding();
    });
    connect(&m_events, &QLocalSocket::connected, this, [this] {
        m_reconnect.setInterval(1000);
        refreshRounding();
    });
    m_reconnect.setSingleShot(true);
    m_reconnect.setInterval(1000);
    connect(&m_events, &QLocalSocket::disconnected, &m_reconnect, qOverload<>(&QTimer::start));
    connect(&m_events, &QLocalSocket::errorOccurred, &m_reconnect, qOverload<>(&QTimer::start));
    connect(&m_reconnect, &QTimer::timeout, this, [this, events] {
        m_reconnect.setInterval(std::min(m_reconnect.interval() * 2, 60000));
        m_events.abort();
        m_events.connectToServer(events, QIODevice::ReadOnly);
    });
    if (!events.isEmpty())
        m_events.connectToServer(events, QIODevice::ReadOnly);
    reload();
    rebuildCache();
    if (events.isEmpty())
        refreshRounding();
}

Theme::~Theme() {
    m_events.disconnect();
    m_roundingProcess.disconnect();
    if (m_roundingProcess.state() != QProcess::NotRunning) {
        m_roundingProcess.kill();
        m_roundingProcess.waitForFinished(1000);
    }
}

void Theme::refreshRounding() {
    if (m_hyprctl.isEmpty() || m_mode != "omarchy")
        return;
    if (m_roundingProcess.state() != QProcess::NotRunning) {
        m_roundingAgain = true;
        return;
    }
    m_roundingProcess.start(m_hyprctl, {"-j", "getoption", "decoration:rounding"});
    m_roundingTimeout.start();
}

Theme::Palette Theme::readThemeColors(const QString &path) {
    Palette palette;
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return palette;
    static const QRegularExpression entry(
        "^\\s*([a-z0-9_]+)\\s*=\\s*([\"']?)(#[0-9a-fA-F]{6}|light|dark)\\2\\s*(#.*)?$");
    QHash<QString, QString> modes;
    while (!file.atEnd()) {
        const auto match = entry.match(QString::fromUtf8(file.readLine()).trimmed());
        if (!match.hasMatch())
            continue;
        const QString key = match.captured(1), value = match.captured(3);
        if (value.startsWith('#'))
            palette.colors.insert(key, QColor(value));
        else
            modes.insert(key, value);
    }
    for (const QStringList &names : aliases())
        for (const QString &name : names.mid(1))
            if (!palette.colors.contains(names.first()) && palette.colors.contains(name))
                palette.colors.insert(names.first(), palette.colors.value(name));

    QString mode = modes.value("mode", modes.value("theme_type"));
    if (mode.isEmpty() && QFileInfo::exists(QFileInfo(path).absolutePath() + "/light.mode"))
        mode = "light";
    if (mode.isEmpty() && palette.colors.contains("background")) {
        const QColor bg = palette.colors.value("background");
        mode = bg.red() + bg.green() + bg.blue() > 382 ? "light" : "dark";
    }
    palette.light = mode == "light";
    return palette;
}

int Theme::readShellBaseSize(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return 0;
    static const QRegularExpression re("^\\s*base-size\\s*=\\s*([0-9]+)");
    while (!file.atEnd()) {
        const auto m = re.match(QString::fromUtf8(file.readLine()));
        if (m.hasMatch()) {
            const int v = m.captured(1).toInt();
            if (v >= 9 && v <= 24)
                return v;
        }
    }
    return 0;
}

void Theme::setMode(const QString &mode) {
    const QString norm = (mode == "omarchy") ? QString("omarchy") : QString("migaki");
    if (norm == m_mode)
        return;
    m_mode = norm;
    rebuildCache();
    if (m_mode == "omarchy")
        refreshRounding();
    emit changed();
}

void Theme::setFontFamily(const QString &family) {
    const QString norm = family.trimmed();
    if (norm == m_fontFamily)
        return;
    m_fontFamily = norm;
    m_uiFont = !m_fontFamily.isEmpty() ? m_fontFamily : m_systemFont;
    if (m_installedFontsCache.isEmpty())
        m_installedFontsCache = QFontDatabase::families();
    m_monoFont = resolveSystemMonoFontFromList(m_uiFont, m_installedFontsCache, readFontconfigFamily());
    m_availableFonts = buildAvailableFontsFromList(m_installedFontsCache, m_systemFont, m_fontFamily);
    emit changed();
}

QColor Theme::color(const QString &key) const {
    if (m_mode == "omarchy") {
        if (const auto it = m_colors.constFind(key); it != m_colors.constEnd())
            return *it;
    }
    return fallbackColors().value(key, fallbackColors().value("foreground"));
}

void Theme::rebuildCache() {
    const bool useMigaki = (m_mode != "omarchy") || m_colors.isEmpty();

    if (useMigaki) {
        const auto &p = migakiPalette();
        m_light = false;
        m_accent = p.value("accent");
        m_accentHover = p.value("accent_hover");
        m_accentSecondary = p.value("accent_secondary");
        m_background = p.value("background");
        m_sidebar = p.value("sidebar");
        m_foreground = p.value("foreground");
        m_surface = p.value("surface");
        m_surfaceElevated = p.value("surface_raised");
        m_surfaceRaised = m_surfaceElevated;
        m_surfaceElevatedHover = blend(m_surfaceElevated, m_foreground, 0.09);
        m_surfaceElevatedPressed = blend(m_surfaceElevated, m_foreground, 0.15);
        m_surfaceRecessed = blend(m_background, QColor("#000000"), 0.42);
        m_surfaceHover = withAlpha(m_foreground, 0.09);
        m_ghostPressed = withAlpha(m_foreground, 0.15);
        m_surfaceHighlight = withAlpha(QColor("#ffffff"), 0.07);
        m_borderSubtle = withAlpha(m_foreground, 0.11);
        m_border = m_borderSubtle;
        m_borderStrong = withAlpha(m_foreground, 0.22);
        m_scrim = QColor(0, 0, 0, 200);
        m_textSecondary = withAlpha(m_foreground, 0.72);
        m_textMuted = withAlpha(m_foreground, 0.48);
        m_muted = p.value("muted");
        m_success = p.value("green");
        m_warning = p.value("yellow");
        m_danger = p.value("red");
        m_dangerHover = QColor("#DB4650");
        m_accentForeground = QColor("#FFFFFF");
        m_dangerForeground = luminance(m_danger) > .179 ? QColor("#0a0a0c") : QColor("#ffffff");
        m_effectiveRadius = 5;
        m_radiusSm = 4;
        m_radiusLg = 6;
        m_controlRadius = 6;
        m_panelRadius = 10;
    } else {
        m_light = m_omarchyLight;
        m_accent = color("accent");
        m_accentHover = m_light ? m_accent.darker(108) : m_accent.lighter(110);
        m_accentSecondary = color("magenta");
        m_background = color("background");
        m_foreground = color("foreground");
        m_success = color("green");
        m_warning = color("yellow");
        m_danger = color("red");
        m_dangerHover = m_danger.darker(112);

        if (const auto it = m_colors.constFind("dark_background"); it != m_colors.constEnd())
            m_sidebar = *it;
        else
            m_sidebar = m_light ? blend(m_background, m_foreground, 0.03)
                                : blend(m_background, QColor("#000000"), 0.22);

        m_surface = m_light ? blend(m_background, QColor("#ffffff"), 0.45)
                            : blend(m_background, m_foreground, 0.045);
        m_surfaceElevated = m_light ? blend(m_background, QColor("#ffffff"), 0.72)
                                    : blend(m_background, m_foreground, 0.085);
        m_surfaceRaised = m_surfaceElevated;
        m_surfaceElevatedHover = blend(m_surfaceElevated, m_foreground, m_light ? 0.07 : 0.09);
        m_surfaceElevatedPressed = blend(m_surfaceElevated, m_foreground, m_light ? 0.12 : 0.15);
        m_surfaceRecessed = m_light ? blend(m_background, m_foreground, 0.06)
                                    : blend(m_background, QColor("#000000"), 0.42);
        m_surfaceHover = withAlpha(m_foreground, m_light ? 0.07 : 0.09);
        m_ghostPressed = withAlpha(m_foreground, m_light ? 0.12 : 0.15);
        m_surfaceHighlight = m_light ? withAlpha(QColor("#ffffff"), 0.70)
                                     : withAlpha(QColor("#ffffff"), 0.07);
        m_borderSubtle = withAlpha(m_foreground, m_light ? 0.12 : 0.11);
        m_border = m_borderSubtle;
        m_borderStrong = withAlpha(m_foreground, m_light ? 0.24 : 0.22);
        m_scrim = m_light ? QColor(12, 12, 18, 96) : QColor(6, 6, 10, 165);

        m_textSecondary = withAlpha(m_foreground, m_light ? 0.74 : 0.72);
        m_textMuted = withAlpha(m_foreground, m_light ? 0.50 : 0.48);
        const QColor rawMuted = color("muted");
        const double bgLum = luminance(m_background);
        const double rawLum = luminance(rawMuted);
        const double ratio = (std::max(bgLum, rawLum) + 0.05) / (std::min(bgLum, rawLum) + 0.05);
        m_muted = (ratio >= 3.0) ? rawMuted : blend(m_foreground, m_background, 0.35);

        m_accentForeground = luminance(m_accent) > .179 ? QColor("#0d0d10") : QColor("#ffffff");
        m_dangerForeground = luminance(m_danger) > .179 ? QColor("#0a0a0c") : QColor("#ffffff");
        m_effectiveRadius = m_radius > 0 ? std::clamp(m_radius, 4, 12) : 8;
        m_radiusSm = std::max(4, m_effectiveRadius - 2);
        m_radiusLg = m_effectiveRadius + 4;
        m_controlRadius = std::clamp(m_radius > 0 ? m_radius : 6, 4, 8);
        m_panelRadius = std::clamp(m_radius > 0 ? m_radius + 2 : 10, 6, 14);
    }

    m_colorsMap.clear();
    for (auto it = fallbackColors().begin(); it != fallbackColors().end(); ++it)
        m_colorsMap.insert(it.key(), it.value());
    if (!useMigaki) {
        for (auto it = m_colors.begin(); it != m_colors.end(); ++it)
            m_colorsMap.insert(it.key(), it.value());
    }
    m_colorsMap.insert("sidebar", m_sidebar);
    m_colorsMap.insert("surface", m_surface);
    m_colorsMap.insert("surface_raised", m_surfaceRaised);
    m_colorsMap.insert("surface_hover", m_surfaceHover);
    m_colorsMap.insert("border", m_border);
    m_colorsMap.insert("border_strong", m_borderStrong);
    m_colorsMap.insert("accent_secondary", m_accentSecondary);
    m_colorsMap.insert("muted_readable", m_muted);
}

void Theme::reload() {
    const auto paths = m_watcher.files() + m_watcher.directories();
    if (!paths.isEmpty())
        m_watcher.removePaths(paths);

    QString ancestor = m_directory;
    while (!QFileInfo::exists(ancestor) && ancestor != "/")
        ancestor = QFileInfo(ancestor).absolutePath();
    const QString userShell = QDir::homePath() + "/.config/omarchy/shell.toml";
    const QString fontconfigDir = QDir::homePath() + "/.config/fontconfig";
    const QString fontconfigFile = fontconfigDir + "/fonts.conf";
    QStringList candidates{
        ancestor,
        QFileInfo(ancestor).absolutePath(),
        m_directory,
        m_directory + "/theme",
        m_directory + "/theme/colors.toml",
        m_directory + "/theme/shell.toml",
        userShell,
        fontconfigDir,
        fontconfigFile,
    };
    candidates.removeDuplicates();
    for (const auto &path : candidates)
        if (QFileInfo::exists(path))
            m_watcher.addPath(path);

    const Palette palette = readThemeColors(m_directory + "/theme/colors.toml");
    const bool light = palette.colors.isEmpty() ? false : palette.light;
    int sz = readShellBaseSize(userShell);
    if (sz == 0)
        sz = readShellBaseSize(m_directory + "/theme/shell.toml");
    if (sz == 0)
        sz = 13;
    else
        sz = std::clamp(sz + 1, 11, 20);

    QString sysFont = m_systemFont;
    QString nextUiFont = m_uiFont;
    QString nextMonoFont = m_monoFont;
    QStringList nextAvailable = m_availableFonts;
    const QFileInfo fcInfo(fontconfigFile);
    const qint64 fcMtime = fcInfo.exists() ? fcInfo.lastModified().toMSecsSinceEpoch() : -1;
    const qint64 fcSize = fcInfo.exists() ? fcInfo.size() : -1;
    if (!m_fontsInitialized || fcMtime != m_fontconfigMtime || fcSize != m_fontconfigSize) {
        m_fontsInitialized = true;
        m_fontconfigMtime = fcMtime;
        m_fontconfigSize = fcSize;
        m_installedFontsCache = QFontDatabase::families();
        const QString fcFamily = readFontconfigFamily();
        sysFont = resolveSystemUiFontFromList(m_installedFontsCache, fcFamily);
        nextUiFont = !m_fontFamily.isEmpty() ? m_fontFamily : sysFont;
        nextMonoFont = resolveSystemMonoFontFromList(nextUiFont, m_installedFontsCache, fcFamily);
        nextAvailable = buildAvailableFontsFromList(m_installedFontsCache, sysFont, m_fontFamily);
    }

    const bool omarchyChanged = (palette.colors != m_colors || light != m_omarchyLight);
    const bool textSizeChanged = (sz != m_textSize);
    const bool appearanceChanged = omarchyChanged || textSizeChanged;
    const bool fontChanged = (sysFont != m_systemFont || nextUiFont != m_uiFont
                              || nextMonoFont != m_monoFont || nextAvailable != m_availableFonts);

    if (appearanceChanged || fontChanged) {
        m_colors = palette.colors;
        m_omarchyLight = light;
        m_textSize = sz;
        m_systemFont = sysFont;
        m_uiFont = nextUiFont;
        m_monoFont = nextMonoFont;
        m_availableFonts = nextAvailable;
        const bool shouldNotify = (m_mode == "omarchy" && omarchyChanged) || textSizeChanged || fontChanged;
        if (shouldNotify) {
            if (appearanceChanged)
                rebuildCache();
            emit changed();
        }
    }
}
