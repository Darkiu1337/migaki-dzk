#include <QDir>
#include <QFile>
#include <QHostAddress>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QRegularExpression>
#include <QSignalSpy>
#include <QTcpSocket>
#include <QTemporaryDir>
#include <QtTest>

#include "backend.h"
#include "filepicker.h"
#include "rpgeditorserver.h"
#include "theme.h"
#include "translator.h"

namespace {

class FakeFilePicker : public FilePicker {
public:
    QString nextPath;
    void pickFile(const QString &, const QString &, const QString &,
                  const QStringList &, Callback onPicked) override {
        if (onPicked)
            onPicked(nextPath);
    }
    void pickDirectory(const QString &, const QString &, Callback onPicked) override {
        if (onPicked)
            onPicked(nextPath);
    }
};

} // namespace

class MigakiTests : public QObject {
    Q_OBJECT

private slots:
    void initTestCase() {
        QQuickStyle::setStyle("Material");
    }

    void themeReadsLightAndDarkPalettes() {
        QTemporaryDir dir;
        QDir(dir.path()).mkpath("theme");
        {
            QFile f(dir.path() + "/theme/colors.toml");
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("background = \"#1e1e2e\"\nforeground = \"#cdd6f4\"\naccent = \"#89b4fa\"\n");
        }
        Theme theme(dir.path());
        QCOMPARE(theme.light(), false);
        QCOMPARE(theme.background(), QColor("#1e1e2e"));
        QCOMPARE(theme.accent(), QColor("#89b4fa"));
        QCOMPARE(theme.accentForeground(), QColor("#0d0d10"));

        {
            QFile f(dir.path() + "/theme/colors.toml");
            QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
            f.write("background = \"#eff1f5\"\nforeground = \"#4c4f69\"\naccent = \"#1e66f5\"\n");
        }
        const auto pal = Theme::readThemeColors(dir.path() + "/theme/colors.toml");
        QCOMPARE(pal.light, true);
        QCOMPARE(pal.colors.value("accent"), QColor("#1e66f5"));

        // Signature Migaki mode overrides system gray/accent with icon-matched palette.
        theme.setMode("migaki");
        QCOMPARE(theme.mode(), QString("migaki"));
        QCOMPARE(theme.light(), false);
        QCOMPARE(theme.accent(), QColor("#22D3EE"));
        QCOMPARE(theme.accentSecondary(), QColor("#A855F7"));
        QCOMPARE(theme.background(), QColor("#0B0A14"));
    }

    void translatorSwitchesLanguages() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        {
            QFile f(langFile);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("pt-BR\n");
        }
        Translator tr(langFile);
        QCOMPARE(tr.language(), QString("pt-BR"));
        QCOMPARE(tr.translate("", "Play"), QString("Jogar"));
        QCOMPARE(tr.translate("", "Runner Tools"), QString("Ferramentas"));
        QCOMPARE(tr.translate("", "%Ln GPU(s) detected", nullptr, 1), QString("%Ln GPU detectada"));
        QCOMPARE(tr.translate("", "%Ln GPU(s) detected", nullptr, 3), QString("%Ln GPUs detectadas"));

        // Explicit in-app language override takes precedence and switches live.
        tr.setLanguage("en");
        QCOMPARE(tr.language(), QString("en"));
        QCOMPARE(tr.translate("", "Play"), QString("Play"));
        tr.setLanguage("pt-BR");
        QCOMPARE(tr.language(), QString("pt-BR"));
        QCOMPARE(tr.translate("", "Language"), QString("Idioma"));
    }

    void catalogsMatchEnJson() {
        auto load = [](const QString &res) {
            QFile f(res);
            if (!f.open(QIODevice::ReadOnly))
                return QJsonObject{};
            return QJsonDocument::fromJson(f.readAll()).object();
        };
        const QJsonObject en = load(":/i18n/en.json");
        const QJsonObject ptBr = load(":/i18n/pt-BR.json");
        const QJsonObject pt = load(":/i18n/pt.json");
        QVERIFY(!en.isEmpty());
        for (const QJsonObject &cat : {ptBr, pt}) {
            for (auto it = en.begin(); it != en.end(); ++it) {
                QVERIFY2(cat.contains(it.key()), qPrintable("Missing key: " + it.key()));
                if (it.value().isObject()) {
                    QVERIFY(cat.value(it.key()).isObject());
                    QVERIFY(cat.value(it.key()).toObject().contains("other"));
                }
            }
            for (auto it = cat.begin(); it != cat.end(); ++it) {
                QVERIFY2(en.contains(it.key()), qPrintable("Extra key: " + it.key()));
            }
        }
    }

    void backendAddEditRemoveGames() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString fakeExe = gameDir.path() + "/Game.exe";
        {
            QFile f(fakeExe);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("MZ");
        }

        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QCOMPARE(backend.totalGameCount(), 0);
        QCOMPARE(backend.language(), QString("en"));
        backend.setLanguage("pt-BR");
        QCOMPARE(backend.language(), QString("pt-BR"));

        backend.resetAddDraft();
        QCOMPARE(backend.addDraft().value("shaders").toString(), QString("0"));
        QCOMPARE(backend.addDraft().value("upscale").toString(), QString("0"));
        backend.setAddDraftField("name", "Test Visual Novel");
        backend.setAddDraftField("path", fakeExe);
        backend.setAddDraftField("runner", "proton");
        QVERIFY(backend.commitAddGame());
        QCOMPARE(backend.totalGameCount(), 1);
        QCOMPARE(backend.selectedGid(), QString("test-visual-novel"));
        QCOMPARE(backend.selectedGame().value("shaders").toString(), QString("0"));
        QCOMPARE(backend.selectedGame().value("upscale").toString(), QString("0"));
        QCOMPARE(backend.selectedGame().value("wayland").toString(), QString("1"));

        backend.updateField("variant", "Soft_L");
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("Soft_L"));

        // Verify GameListModel updates in place via dataChanged without resetting the model.
        QAbstractListModel *model = backend.gamesModel();
        QVERIFY(model != nullptr);
        QCOMPARE(model->rowCount(), 1);
        QSignalSpy resetSpy(model, &QAbstractItemModel::modelReset);
        QSignalSpy dataSpy(model, &QAbstractItemModel::dataChanged);
        backend.updateField("variant", "M");
        QCOMPARE(resetSpy.count(), 0);
        QCOMPARE(dataSpy.count(), 1);
        backend.updateField("variant", "Soft_L");

        backend.updateUpscaleFilter("cunny-4x24");
        QCOMPARE(backend.selectedGame().value("upscale_profile").toMap().value("filter").toString(),
                 QString("cunny-4x24"));

        backend.setForceGrabCursor(true);
        QCOMPARE(backend.selectedGame().value("gamescope_args").toString(),
                 QString("--force-grab-cursor"));
        backend.setForceGrabCursor(false);
        QVERIFY(!backend.selectedGame().contains("gamescope_args"));

        // Verify persisted atomically to disk.
        Backend reloaded("", cfg.path(), &picker);
        QCOMPARE(reloaded.totalGameCount(), 1);
        QCOMPARE(reloaded.language(), QString("pt-BR"));
        QCOMPARE(reloaded.selectedGame().value("variant").toString(), QString("Soft_L"));

        reloaded.removeSelectedGame();
        QCOMPARE(reloaded.totalGameCount(), 0);
    }

    void backendValidationSettingsAndBackup() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString fakeExe = gameDir.path() + "/Game.exe";
        {
            QFile f(fakeExe);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("MZ");
        }
        const QString otherExe = gameDir.path() + "/Other.exe";
        {
            QFile f(otherExe);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("MZ");
        }
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        backend.resetAddDraft();
        backend.setAddDraftField("name", "Validation Game");
        backend.setAddDraftField("path", fakeExe);
        backend.setAddDraftField("runner", "proton");
        QVERIFY(backend.commitAddGame());
        const QString gid = backend.selectedGid();

        // Duplicate normalized path is rejected; native MZ executable rejected.
        backend.resetAddDraft();
        backend.setAddDraftField("name", "Duplicate");
        backend.setAddDraftField("path", fakeExe);
        backend.setAddDraftField("runner", "proton");
        QVERIFY(!backend.commitAddGame());
        QCOMPARE(backend.totalGameCount(), 1);
        backend.resetAddDraft();
        backend.setAddDraftField("name", "NativeWindows");
        backend.setAddDraftField("path", otherExe);
        backend.setAddDraftField("runner", "native");
        QVERIFY(!backend.commitAddGame());
        QCOMPARE(backend.totalGameCount(), 1);

        // Invalid path edit is not persisted.
        backend.updateField("path", gameDir.path() + "/missing.exe");
        QCOMPARE(backend.selectedGame().value("path").toString(), fakeExe);

        // Missing path is surfaced in the selected game map.
        QVERIFY(QFile::remove(fakeExe));
        backend.reloadFromDisk();
        QCOMPARE(backend.selectedGid(), gid);
        QCOMPARE(backend.selectedGame().value("pathMissing").toBool(), true);

        // Runtime path validation rejects nonexistent dirs and preserves unknown config keys.
        backend.saveSetting("prefix", gameDir.path() + "/nope");
        QVERIFY(backend.settings().value("prefix").toString().isEmpty());
        {
            QFile cf(cfg.path() + "/config.json");
            QVERIFY(cf.open(QIODevice::WriteOnly | QIODevice::Truncate));
            cf.write("{\"unknown_future_key\": \"keep-me\"}");
        }
        backend.setThemeMode("omarchy");
        {
            QFile cf(cfg.path() + "/config.json");
            QVERIFY(cf.open(QIODevice::ReadOnly));
            const QJsonObject root = QJsonDocument::fromJson(cf.readAll()).object();
            QCOMPARE(root.value("unknown_future_key").toString(), QString("keep-me"));
            QCOMPARE(root.value("theme_mode").toString(), QString("omarchy"));
        }
        backend.saveSetting("prefix", gameDir.path());
        QCOMPARE(backend.settings().value("prefix").toString(), gameDir.path());

        // Restore from a valid .bak when the primary file is corrupt.
        QFile gamesFile(cfg.path() + "/games.json");
        QVERIFY(gamesFile.open(QIODevice::ReadOnly));
        const QByteArray goodGames = gamesFile.readAll();
        gamesFile.close();
        QFile bak(cfg.path() + "/games.json.bak");
        QVERIFY(bak.open(QIODevice::WriteOnly));
        bak.write(goodGames);
        bak.close();
        QVERIFY(gamesFile.open(QIODevice::WriteOnly | QIODevice::Truncate));
        gamesFile.write("{broken");
        gamesFile.close();
        backend.restoreBackup("games");
        QVERIFY(backend.totalGameCount() >= 1);
    }

    void backendReloadsExternalChangesPreservingSelection() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exe = gameDir.path() + "/Game.exe";
        {
            QFile f(exe);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("MZ");
        }
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QCOMPARE(backend.totalGameCount(), 0);
        const QString gamesPath = backend.gamesJsonPath();
        QJsonObject root;
        QJsonObject external;
        external.insert("name", "External Game");
        external.insert("runner", "proton");
        external.insert("path", exe);
        root.insert("games", QJsonObject{{"external-game", external}});
        {
            QFile f(gamesPath);
            QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
            f.write(QJsonDocument(root).toJson());
        }
        QTRY_COMPARE_WITH_TIMEOUT(backend.totalGameCount(), 1, 2500);
        QCOMPARE(backend.selectedGid(), QString("external-game"));
    }

    void accessibilityMetadataAndDialogFit() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        {
            QFile f(langFile);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("en\n");
        }
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", dir.path() + "/cfg", &picker);
        backend.loadDemoData();
        QQmlApplicationEngine engine;
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        QTest::qWait(80);
        auto *play = win->findChild<QQuickItem *>("playButton");
        QVERIFY(play != nullptr);
        QVERIFY(play->property("activeFocusOnTab").toBool());
        QObject *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openSettings"));
        QObject *settingsDlg = win->findChild<QObject *>("settingsDialog");
        QVERIFY(settingsDlg != nullptr);
        QTRY_VERIFY(settingsDlg->property("visible").toBool());
        QTest::qWait(60);
        QVERIFY2(settingsDlg->property("width").toDouble() <= 680.0 - 20.0,
                 "settings dialog wider than minimum window");
        QVERIFY2(settingsDlg->property("height").toDouble() <= 500.0 - 20.0,
                 "settings dialog taller than minimum window");
        QVERIFY(QMetaObject::invokeMethod(settingsDlg, "close"));
    }

    void mainWindowLoadsWithoutQmlWarnings() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        {
            QFile f(langFile);
            QVERIFY(f.open(QIODevice::WriteOnly));
            f.write("en\n");
        }
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", dir.path() + "/cfg", &picker);
        backend.loadDemoData();

        QQmlApplicationEngine engine;
        QStringList warnings;
        QObject::connect(&engine, &QQmlEngine::warnings, [&](const QList<QQmlError> &errs) {
            for (const auto &e : errs)
                warnings.append(e.toString());
        });
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));

        QVERIFY2(!engine.rootObjects().isEmpty(), qPrintable(warnings.join("\n")));
        QVERIFY2(warnings.isEmpty(), qPrintable("QML warnings:\n" + warnings.join("\n")));

        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        QCOMPARE(backend.totalGameCount(), 3);

        // Verify responsive tiling behavior at 50%-screen widths (800px and 940px):
        // every hero action button and the centered FPS cap row must stay inside window bounds.
        for (const int testW : {800, 940, 1180}) {
            win->resize(testW, 760);
            QTest::qWait(80);
            for (const char *name : {"playButton", "abButton", "folderButton", "removeButton", "fpsRow"}) {
                auto *item = win->findChild<QQuickItem *>(name);
                QVERIFY2(item != nullptr, name);
                QVERIFY2(item->isVisible(), name);
                const QPointF rightEdge = item->mapToScene(QPointF(item->width(), 0));
                QVERIFY2(rightEdge.x() <= win->width() + 1.0,
                         qPrintable(QString("%1 clipped at width %2: rightEdge=%3")
                                        .arg(name).arg(testW).arg(rightEdge.x())));
            }
        }
        win->resize(1060, 700);
        QTest::qWait(40);

        // Switch through all 4 detail tabs (including lazy-loaded Tabs 1-3) and
        // verify zero QML warnings and clean previewActive binding.
        for (int tab = 1; tab <= 3; ++tab) {
            win->setProperty("activeTab", tab);
            QTest::qWait(50);
        }
        QCOMPARE(backend.previewActive(), true);

        // Enable MangoHud and verify its configurable submenu renders (Runner Tools).
        win->setProperty("activeTab", 1);
        QTest::qWait(60);
        backend.updateField("hud", "1");
        QTest::qWait(80);
        auto *hudCard = win->findChild<QQuickItem *>("mangoHudCard");
        QVERIFY(hudCard != nullptr);
        QVERIFY(hudCard->isVisible());
        QVERIFY(win->findChild<QQuickItem *>("mangoHudSwitch") != nullptr);
        QVERIFY2(warnings.isEmpty(), qPrintable("QML warnings:\n" + warnings.join("\n")));

        win->setProperty("activeTab", 0);
        QTest::qWait(40);
        QCOMPARE(backend.previewActive(), false);

        QObject *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);

        // Verify custom AppComboBox dropdown opens below the trigger without covering it.
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openSettings"));
        QObject *settingsDlg = win->findChild<QObject *>("settingsDialog");
        QVERIFY(settingsDlg != nullptr);
        QTRY_VERIFY(settingsDlg->property("visible").toBool());
        QObject *themeCombo = win->findChild<QObject *>("themeCombo");
        QVERIFY(themeCombo != nullptr);
        QVERIFY(QMetaObject::invokeMethod(themeCombo, "togglePopup"));
        QObject *comboPopup = themeCombo->findChild<QObject *>("comboPopup");
        QVERIFY(comboPopup != nullptr);
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        const double triggerH = themeCombo->property("height").toDouble();
        const double popupY = comboPopup->property("y").toDouble();
        const double popupH = comboPopup->property("height").toDouble();
        QVERIFY2(popupY >= triggerH || (popupY + popupH) <= 0.0,
                 qPrintable(QString("Dropdown overlaps trigger: popupY=%1 popupH=%2 triggerH=%3")
                                .arg(popupY).arg(popupH).arg(triggerH)));
        if (const QString shot = qEnvironmentVariable("MIGAKI_TEST_DROPDOWN_SHOT"); !shot.isEmpty()) {
            theme.setMode("migaki");
            QTest::qWait(150);
            win->grabWindow().save(shot);
        }
        QVERIFY(QMetaObject::invokeMethod(comboPopup, "close"));
        QVERIFY(QMetaObject::invokeMethod(settingsDlg, "close"));
        QTRY_VERIFY(!settingsDlg->property("visible").toBool());

        // Verify lazy tool dialogs open cleanly with full geometry and zero QML warnings.
        for (const auto &spec : QList<QPair<const char *, const char *>>{
                 {"openUnren", "unrenDialog"},
                 {"openLiveEditor", "rpgLiveEditorDialog"},
                 {"openDecrypter", "rpgDecrypterDialog"},
             }) {
            QVERIFY(QMetaObject::invokeMethod(dialogs, spec.first));
            QObject *dlg = win->findChild<QObject *>(spec.second);
            QVERIFY2(dlg != nullptr, spec.second);
            QVERIFY2(dlg->property("visible").toBool(), spec.second);
            QVERIFY2(dlg->property("width").toDouble() >= 500.0, spec.second);
            QVERIFY2(dlg->property("height").toDouble() >= 400.0, spec.second);
            // WM close (e.g. Hyprland Mod+Q) must close only the open dialog, not the window.
            QVERIFY(!win->close());
            QVERIFY2(win->isVisible(), spec.second);
            QTRY_VERIFY2(!dlg->property("visible").toBool(), spec.second);
        }
        QVERIFY2(warnings.isEmpty(), qPrintable("QML warnings after opening dialogs:\n" + warnings.join("\n")));
    }

    void rpgEditorWebSocketHandshakeAndSnapshot() {
        qputenv("MIGAKI_LIVE_EDITOR_TOKEN", "test-token-123");
        RpgEditorServer server;
        QVERIFY(server.start(0));
        QVERIFY(server.listening());
        QVERIFY(server.port() > 0);

        QTcpSocket client;
        client.connectToHost(QHostAddress::LocalHost, static_cast<quint16>(server.port()));
        QVERIFY(client.waitForConnected(2000));

        const QByteArray key = "dGhlIHNhbXBsZSBub25jZQ==";
        client.write(
            "GET /?token=test-token-123 HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: " + key + "\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n");
        client.flush();

        QTRY_VERIFY_WITH_TIMEOUT(server.connected(), 2000);
        QTRY_VERIFY_WITH_TIMEOUT(client.bytesAvailable() > 0, 2000);
        const QByteArray upgradeResp = client.readAll();
        QVERIFY(upgradeResp.contains("101 Switching Protocols"));
        QVERIFY(upgradeResp.contains(RpgEditorServer::computeAcceptKey(key)));

        // Drain any initial set_lang sync frame sent right after handshake.
        QTest::qWait(30);
        client.readAll();

        // Live language push over WebSocket.
        server.setLanguage("pt-BR");
        QTRY_VERIFY_WITH_TIMEOUT(client.bytesAvailable() > 0, 2000);
        const QByteArray langFrame = client.readAll();
        QVERIFY(langFrame.contains("set_lang"));
        QVERIFY(langFrame.contains("pt-BR"));

        // Helper to build a RFC 6455 masked client text frame.
        auto makeMasked = [](const QByteArray &payload) {
            QByteArray frame;
            frame.append(static_cast<char>(0x81));
            const quint64 len = static_cast<quint64>(payload.size());
            if (len < 126) {
                frame.append(static_cast<char>(0x80 | len));
            } else {
                frame.append(static_cast<char>(0x80 | 126));
                frame.append(static_cast<char>((len >> 8) & 0xFF));
                frame.append(static_cast<char>(len & 0xFF));
            }
            const unsigned char mask[4] = {0x37, 0xFA, 0x21, 0x3D};
            frame.append(reinterpret_cast<const char *>(mask), 4);
            for (qsizetype i = 0; i < payload.size(); ++i)
                frame.append(static_cast<char>(static_cast<unsigned char>(payload[i]) ^ mask[i & 3]));
            return frame;
        };

        const QByteArray snap = R"({"type":"snapshot","ready":true,"engine":"MZ","gameTitle":"Hero Quest","inBattle":true,"gold":777,"mapId":4,"mapName":"Castle","playerX":5,"playerY":8,"party":[],"enemies":[],"cheats":{"godMode":true,"gameSpeed":2}})";
        client.write(makeMasked(snap));
        client.flush();

        QTRY_COMPARE_WITH_TIMEOUT(server.gold(), 777, 2000);
        QCOMPARE(server.gameTitle(), QString("Hero Quest"));
        QCOMPARE(server.engine(), QString("MZ"));
        QCOMPARE(server.inBattle(), true);
        QCOMPARE(server.mapId(), 4);
        QCOMPARE(server.cheats().value("godMode").toBool(), true);

        server.sendAction("win_battle");
        QTRY_VERIFY_WITH_TIMEOUT(client.bytesAvailable() > 0, 2000);
        const QByteArray serverFrame = client.readAll();
        QVERIFY(serverFrame.size() > 2);
        QCOMPARE(static_cast<unsigned char>(serverFrame[0]), static_cast<unsigned char>(0x81));
        QVERIFY(serverFrame.contains("win_battle"));

        // Verify common events catalog & JS eval result frames.
        const QByteArray ceMsg = R"({"type":"catalog","kind":"common_events","data":[{"id":3,"name":"Gallery","trigger":0}]})";
        client.write(makeMasked(ceMsg));
        const QByteArray evalMsg = R"({"type":"eval_result","ok":true,"code":"1+1","output":"2"})";
        client.write(makeMasked(evalMsg));
        // Older plugins replying "Unknown action: set_lang" must not emit an error toast.
        QSignalSpy toastSpy(&server, &RpgEditorServer::toastRequested);
        const QByteArray oldAck = R"({"type":"ack","ok":false,"message":"Unknown action: set_lang"})";
        client.write(makeMasked(oldAck));
        client.flush();

        QTRY_COMPARE_WITH_TIMEOUT(server.commonEvents().size(), 1, 2000);
        QTRY_VERIFY_WITH_TIMEOUT(server.evalLog().contains("> 1+1\n2"), 2000);
        QTest::qWait(50);
        QCOMPARE(toastSpy.count(), 0);
    }
};

QTEST_MAIN(MigakiTests)
#include "migaki_tests.moc"
