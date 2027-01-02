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

