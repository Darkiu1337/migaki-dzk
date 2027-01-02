#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QFileInfo>
#include <QHostAddress>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QProcess>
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
#include <sys/stat.h>
#include <unistd.h>

#include "backend.h"
#include "coreworker.h"
#include "jsonstore.h"
#include "filepicker.h"
#include "gamelistmodel.h"
#include "iconprovider.h"
#include "memoryengine.h"
#include "memoryscanner.h"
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
    void saveFile(const QString &, const QString &, const QString &,
                  const QString &, const QStringList &, Callback onPicked) override {
        if (onPicked)
            onPicked(nextPath);
    }
};

class EnvGuard {
public:
    explicit EnvGuard(const char *name)
        : m_name(name), m_had(qEnvironmentVariableIsSet(name)), m_old(qgetenv(name)) {}
    ~EnvGuard() {
        if (m_had)
            qputenv(m_name.constData(), m_old);
        else
            qunsetenv(m_name.constData());
    }
    void set(const QByteArray &value) { qputenv(m_name.constData(), value); }
    void unset() { qunsetenv(m_name.constData()); }

private:
    QByteArray m_name;
    bool m_had = false;
    QByteArray m_old;
};

bool writeTextFile(const QString &path, const QByteArray &data) {
    QDir().mkpath(QFileInfo(path).absolutePath());
    QFile f(path);
    if (!f.open(QIODevice::WriteOnly | QIODevice::Truncate))
        return false;
    return f.write(data) == data.size();
}

QByteArray readTextFile(const QString &path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly))
        return {};
    return f.readAll();
}

QString makeExe(const QString &dir, const QString &name = "Game.exe") {
    const QString path = dir + "/" + name;
    writeTextFile(path, "MZ");
    return path;
}

bool addGameViaBackend(Backend &backend, const QString &name, const QString &path,
                       const QString &runner = "proton") {
    backend.resetAddDraft();
    backend.setAddDraftField("name", name);
    backend.setAddDraftField("path", path);
    backend.setAddDraftField("runner", runner);
    return backend.commitAddGame();
}

QPair<bool, QByteArray> sendRawHttp(quint16 port, const QByteArray &request,
                                    int waitMs = 2000) {
    QTcpSocket sock;
    sock.connectToHost(QHostAddress::LocalHost, port);
    if (!sock.waitForConnected(waitMs))
        return {false, {}};
    sock.write(request);
    sock.flush();
    QByteArray out;
    QElapsedTimer timer;
    timer.start();
    while (timer.elapsed() < waitMs) {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
        out.append(sock.readAll());
        if (out.contains("\r\n\r\n") || sock.state() == QAbstractSocket::UnconnectedState)
            break;
    }
    out.append(sock.readAll());
    return {true, out};
}

struct TranslatorRemover {
    Translator *translator = nullptr;
    ~TranslatorRemover() {
        if (translator && QCoreApplication::instance())
            QCoreApplication::removeTranslator(translator);
    }
};

void typeIntoWindow(QWindow *win, const QString &text) {
    for (const QChar ch : text) {
        const int key = (ch == QLatin1Char('-')) ? static_cast<int>(Qt::Key_Minus)
                                                 : static_cast<int>(ch.toUpper().unicode());
        QKeyEvent press(QEvent::KeyPress, key, Qt::NoModifier, QString(ch));
        QCoreApplication::sendEvent(win, &press);
        QKeyEvent release(QEvent::KeyRelease, key, Qt::NoModifier, QString(ch));
        QCoreApplication::sendEvent(win, &release);
    }
}

QQuickItem *findVisualItem(QQuickItem *root, const QString &name) {
    if (!root)
        return nullptr;
    if (root->objectName() == name)
        return root;
    for (QQuickItem *child : root->childItems()) {
        if (QQuickItem *found = findVisualItem(child, name))
            return found;
    }
    return nullptr;
}

} // namespace

class MigakiTests : public QObject {
    Q_OBJECT

private:
    QTemporaryDir *m_home = nullptr;
    bool m_hadHome = false;
    QByteArray m_oldHome;

private slots:
    void initTestCase() {
        QQuickStyle::setStyle("Material");
        m_hadHome = qEnvironmentVariableIsSet("HOME");
        m_oldHome = qgetenv("HOME");
        m_home = new QTemporaryDir();
        QVERIFY(m_home->isValid());
        const QString homeDir = m_home->path() + "/home";
        QVERIFY(QDir().mkpath(homeDir));
        qputenv("HOME", QFile::encodeName(homeDir));
    }

    void cleanupTestCase() {
        if (m_hadHome)
            qputenv("HOME", m_oldHome);
        else
            qunsetenv("HOME");
        delete m_home;
        m_home = nullptr;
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
        QCOMPARE(theme.controlRadius(), 8);
        QCOMPARE(theme.panelRadius(), 10);
        QCOMPARE(theme.dangerForeground(), QColor("#ffffff"));

        {
            QFile f(dir.path() + "/theme/colors.toml");
            QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
            f.write("background = \"#eff1f5\"\nforeground = \"#4c4f69\"\naccent = \"#1e66f5\"\n");
        }
        const auto pal = Theme::readThemeColors(dir.path() + "/theme/colors.toml");
        QCOMPARE(pal.light, true);
        QCOMPARE(pal.colors.value("accent"), QColor("#1e66f5"));

        // Signature Migaki Crimson mode overrides system gray/accent with Near-OLED + scarlet.
        theme.setMode("migaki");
        QCOMPARE(theme.mode(), QString("migaki"));
        QCOMPARE(theme.light(), false);
        QCOMPARE(theme.accent(), QColor("#C8323C"));
        QCOMPARE(theme.accentSecondary(), QColor("#D46238"));
        QCOMPARE(theme.background(), QColor("#070707"));
        QCOMPARE(theme.accentForeground(), QColor("#FFFFFF"));
        QCOMPARE(theme.dangerForeground(), QColor("#ffffff"));
        QCOMPARE(theme.radius(), 5);
        QCOMPARE(theme.controlRadius(), 6);
        QCOMPARE(theme.panelRadius(), 10);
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
        QCOMPARE(backend.selectedGame().value("wayland").toString(), QString("0"));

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

        // Verify new 3D Clear_Restore variant, 3D neural upscale filters, dxvk_af, and SS render.
        backend.updateField("variant", "Clear_Restore");
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("Clear_Restore"));
        backend.updateField("dxvk_af", "16");
        QCOMPARE(backend.selectedGame().value("dxvk_af").toString(), QString("16"));
        backend.updateField("fps_method", "early");
        QCOMPARE(backend.selectedGame().value("fps_method").toString(), QString("early"));
        backend.updateField("present_mode", "mailbox");
        QCOMPARE(backend.selectedGame().value("present_mode").toString(), QString("mailbox"));
        backend.updateUpscaleFilter("fsrcnnx-16");
        QCOMPARE(backend.selectedGame().value("upscale_profile").toMap().value("filter").toString(),
                 QString("fsrcnnx-16"));
        backend.updateUpscaleFilter("anime4k-3d");
        QCOMPARE(backend.selectedGame().value("upscale_profile").toMap().value("filter").toString(),
                 QString("anime4k-3d"));
        backend.updateUpscaleFilter("artcnn-c4f16-ds");
        QCOMPARE(backend.selectedGame().value("upscale_profile").toMap().value("filter").toString(),
                 QString("artcnn-c4f16-ds"));
        QVERIFY(backend.updateUpscaleRender("2880x1620"));
        backend.updateUpscaleFilter("linear");
        backend.updateUpscaleRender("");
        backend.updateField("variant", "Soft_L");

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
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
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

        auto verifyDialog = [&](const char *dlgName, const char *flickName, const char *initialFocus,
                                const char *lastControl, bool expectScroll, const char *openMethod) {
            QVERIFY2(QMetaObject::invokeMethod(dialogs, openMethod), dlgName);
            QObject *dlg = win->findChild<QObject *>(dlgName);
            QVERIFY2(dlg != nullptr, dlgName);
            QTRY_VERIFY_WITH_TIMEOUT(dlg->property("visible").toBool(), 2000);
            QTest::qWait(100);
            const double x = dlg->property("x").toDouble();
            const double y = dlg->property("y").toDouble();
            const double w = dlg->property("width").toDouble();
            const double h = dlg->property("height").toDouble();
            QVERIFY2(w > 200.0, qPrintable(QString("%1 width too small: %2").arg(dlgName).arg(w)));
            QVERIFY2(h > 200.0, qPrintable(QString("%1 collapsed: height=%2").arg(dlgName).arg(h)));
            QVERIFY2(x >= -1.0, qPrintable(QString("%1 off-screen x=%2").arg(dlgName).arg(x)));
            QVERIFY2(y >= -1.0, qPrintable(QString("%1 off-screen y=%2").arg(dlgName).arg(y)));
            QVERIFY2(x + w <= win->width() + 1.0,
                     qPrintable(QString("%1 wider than window: x+w=%2").arg(dlgName).arg(x + w)));
            QVERIFY2(y + h <= win->height() + 1.0,
                     qPrintable(QString("%1 taller than window: y+h=%2").arg(dlgName).arg(y + h)));

            auto *flick = win->findChild<QQuickItem *>(flickName);
            QVERIFY2(flick != nullptr, flickName);
            QVERIFY2(flick->height() > 120.0, qPrintable(QString("%1 flick collapsed").arg(flickName)));
            QCOMPARE(flick->property("implicitHeight").toDouble(), flick->height());
            QVERIFY2(flick->property("contentHeight").toDouble() >= flick->height() - 1.0,
                     qPrintable(QString("%1 content shorter than viewport").arg(flickName)));
            const QPointF ftl = flick->mapToScene(QPointF(0, 0));
            const QPointF fbr = flick->mapToScene(QPointF(flick->width(), flick->height()));
            QVERIFY2(ftl.y() >= y - 1.0 && fbr.y() <= y + h + 1.0,
                     qPrintable(QString("%1 Flickable escapes dialog").arg(flickName)));
            QVERIFY2(ftl.x() >= x - 1.0 && fbr.x() <= x + w + 1.0,
                     qPrintable(QString("%1 Flickable wider than dialog").arg(flickName)));

            auto *first = win->findChild<QQuickItem *>(initialFocus);
            QVERIFY2(first != nullptr, initialFocus);
            QTRY_VERIFY_WITH_TIMEOUT(first->hasActiveFocus(), 1500);
            if (QString(dlgName) == "settingsDialog" || QString(dlgName) == "addDialog") {
                QQuickItem *beforeTab = win->activeFocusItem();
                QTest::keyClick(win, Qt::Key_Tab);
                QTest::qWait(50);
                QVERIFY2(win->activeFocusItem() != nullptr, dlgName);
                QVERIFY2(win->activeFocusItem() != beforeTab,
                         qPrintable(QString("%1 Tab did not move focus").arg(dlgName)));
            }

            if (QString(dlgName) == "settingsDialog") {
                auto *prefixField = win->findChild<QQuickItem *>("settingsPrefixField");
                QVERIFY(prefixField != nullptr);
                prefixField->forceActiveFocus();
                QTest::qWait(30);
                typeIntoWindow(win, "x");
                QTest::qWait(20);
                QCOMPARE(prefixField->property("text").toString(), QString("x"));
                QTest::keyClick(win, Qt::Key_Return);
                QTest::qWait(80);
                QCOMPARE(prefixField->property("text").toString(), QString());
            }

            auto *last = win->findChild<QQuickItem *>(lastControl);
            QVERIFY2(last != nullptr, lastControl);
            last->forceActiveFocus();
            QTest::qWait(120);
            QVERIFY2(last->hasActiveFocus(), lastControl);
            const QPointF ltl = last->mapToScene(QPointF(0, 0));
            const QPointF lbr = last->mapToScene(QPointF(last->width(), last->height()));
            QVERIFY2(ltl.y() >= -1.0 && lbr.y() <= win->height() + 1.0,
                     qPrintable(QString("%1 last control outside window: y=%2..%3")
                                    .arg(dlgName).arg(ltl.y()).arg(lbr.y())));
            QVERIFY2(ltl.x() >= -1.0 && lbr.x() <= win->width() + 1.0, dlgName);
            if (expectScroll) {
                QVERIFY2(flick->property("contentY").toDouble() > 0.0,
                         qPrintable(QString("%1 did not scroll to focused last control").arg(dlgName)));
            }
            QTest::keyClick(win, Qt::Key_Escape);
            QTRY_VERIFY_WITH_TIMEOUT(!dlg->property("visible").toBool(), 1500);
        };

        verifyDialog("settingsDialog", "settingsFlick", "themeCombo", "restoreConfigBackupButton", true,
                     "openSettings");
        verifyDialog("settingsDialog", "settingsFlick", "themeCombo", "settingsCloseButton", false,
                     "openSettings");
        verifyDialog("helpDialog", "helpFlick", "helpCloseButton", "helpCloseButton", false,
                     "toggleHelp");
        verifyDialog("addDialog", "addFlick", "addPathField", "addSubmitButton", false, "openAdd");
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
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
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
        QCOMPARE(backend.totalGameCount(), 4);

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

        // Switch through all 5 detail tabs (including lazy-loaded Tabs 1-4) and
        // verify zero QML warnings and clean previewActive binding.
        for (int tab = 1; tab <= 4; ++tab) {
            win->setProperty("activeTab", tab);
            QTest::qWait(50);
        }
        // Switch through Memory tab sub-views (Scanner, Pointer, Hex, Struct).
        auto *memPane = win->findChild<QQuickItem *>("memoryScannerPane");
        QVERIFY(memPane != nullptr);
        for (int sub = 0; sub <= 3; ++sub) {
            memPane->setProperty("subTab", sub);
            QTest::qWait(40);
        }
        win->setProperty("activeTab", 3);
        QTest::qWait(40);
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

    void backendLogsSelectionRotationAndClear() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exeA = makeExe(gameDir.path(), "A.exe");
        const QString exeB = makeExe(gameDir.path(), "B.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        backend.setActiveTab(2);
        QVERIFY(addGameViaBackend(backend, "Alpha", exeA));
        const QString gidA = backend.selectedGid();
        QVERIFY(addGameViaBackend(backend, "Beta", exeB));
        const QString gidB = backend.selectedGid();
        QVERIFY(gidA != gidB);
        const QString logDir = cfg.path() + "/logs";
        QVERIFY(writeTextFile(logDir + "/" + gidA + ".log", "alpha old\n"));
        QVERIFY(writeTextFile(logDir + "/" + gidB + ".log", "beta old\n"));

        QSignalSpy logSpy(&backend, &Backend::logChanged);
        backend.selectGame(gidA);
        QCOMPARE(backend.logText(), QString("alpha old\n"));
        logSpy.clear();
        backend.selectGame(gidB);
        QCOMPARE(backend.logText(), QString("beta old\n"));
        QVERIFY(logSpy.count() >= 1);

        backend.clearLog();
        QCOMPARE(backend.logText(), QString());
        QVERIFY(readTextFile(logDir + "/" + gidB + ".log").isEmpty());

        // Rotation at 1 MiB and in-memory tail cap.
        const qint64 kMax = 1024 * 1024;
        const QByteArray nearMax(static_cast<qsizetype>(kMax) - 16, 'A');
        backend.appendLog(QString::fromLatin1(nearMax), true, gidB);
        backend.appendLog("0123456789abcdefg", true, gidB);
        QVERIFY(QFileInfo::exists(logDir + "/" + gidB + ".log.1"));
        QCOMPARE(QFileInfo(logDir + "/" + gidB + ".log").size(), qint64(17));
        QCOMPARE(QFileInfo(logDir + "/" + gidB + ".log.1").size(), kMax - 16);

        QVERIFY(writeTextFile(logDir + "/" + gidA + ".log", QByteArray(200000, 'B')));
        backend.selectGame(gidA);
        QVERIFY(backend.logText().size() <= 120000);
        QVERIFY(backend.logText().endsWith("BBBB"));

        QVERIFY(writeTextFile(logDir + "/" + gidB + ".log", "beta again\n"));
        backend.selectGame(gidB);
        QCOMPARE(backend.logText(), QString("beta again\n"));
        logSpy.clear();
        QVERIFY(backend.removeSelectedGame());
        QCOMPARE(backend.selectedGid(), gidA);
        QVERIFY(logSpy.count() >= 1);
        QVERIFY(backend.logText().size() <= 120000);
        QVERIFY(backend.logText().endsWith("BBBB"));
    }

    void backendCorruptionRecoveryAndMissingPathEdits() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exe = makeExe(gameDir.path(), "Game.exe");
        const QString exe2 = makeExe(gameDir.path(), "Other.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Corrupt Test", exe));
        const QString gid = backend.selectedGid();
        const QString gamesPath = backend.gamesJsonPath();
        const QString cfgPath = backend.configJsonPath();
        const QString upPath = backend.upscaleJsonPath();

        // M2: non-path fields remain editable even when the path is missing.
        QVERIFY(QFile::remove(exe));
        backend.reloadFromDisk();
        QCOMPARE(backend.selectedGid(), gid);
        QCOMPARE(backend.selectedGame().value("pathMissing").toBool(), true);
        QVERIFY(backend.updateField("variant", "M"));
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M"));
        QVERIFY(readTextFile(gamesPath).contains("\"variant\": \"M\""));
        QVERIFY(!backend.updateField("path", gameDir.path() + "/missing.exe"));
        QCOMPARE(backend.selectedGame().value("path").toString(), exe);
        QVERIFY(backend.updateField("name", "Renamed Missing"));
        QCOMPARE(backend.selectedGame().value("name").toString(), QString("Renamed Missing"));
        const QByteArray goodGames = readTextFile(gamesPath);
        QVERIFY(writeTextFile(gamesPath + ".bak", goodGames));

        // Corrupt games.json refuses overwrites and keeps the corrupt file intact.
        QVERIFY(writeTextFile(gamesPath, "{broken"));
        backend.dismissToast();
        backend.resetAddDraft();
        backend.setAddDraftField("name", "Blocked Add");
        backend.setAddDraftField("path", exe2);
        backend.setAddDraftField("runner", "proton");
        QVERIFY(!backend.commitAddGame());
        QCOMPARE(backend.totalGameCount(), 1);
        QVERIFY(!backend.addDraft().value("error").toString().isEmpty());
        QCOMPARE(readTextFile(gamesPath), QByteArray("{broken"));
        QVERIFY(backend.corruptStores().contains("games"));
        backend.dismissToast();
        QVERIFY(!backend.updateField("variant", "Soft_L"));
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M"));
        QCOMPARE(readTextFile(gamesPath), QByteArray("{broken"));

        backend.restoreBackup("games");
        QVERIFY(!backend.corruptStores().contains("games"));
        QCOMPARE(backend.selectedGid(), gid);
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M"));

        // Corrupt config.json and upscale.json are surfaced and recoverable.
        QJsonObject cfgBak;
        cfgBak.insert("prefix", gameDir.path());
        cfgBak.insert("language", "en");
        QVERIFY(writeTextFile(cfgPath + ".bak", QJsonDocument(cfgBak).toJson()));
        QVERIFY(writeTextFile(cfgPath, "{bad"));
        QJsonObject upBak;
        upBak.insert("games", QJsonObject{});
        QVERIFY(writeTextFile(upPath + ".bak", QJsonDocument(upBak).toJson()));
        QVERIFY(writeTextFile(upPath, "{bad"));
        backend.reloadFromDisk();
        QVERIFY(backend.corruptStores().contains("config"));
        QVERIFY(backend.corruptStores().contains("upscale"));
        QCOMPARE(backend.settings().value("prefix").toString(), gameDir.path());
        backend.dismissToast();
        QVERIFY(!backend.saveSetting("prefix", gameDir.path()));
        QCOMPARE(backend.settings().value("prefix").toString(), gameDir.path());
        QVERIFY(!backend.updateUpscaleFilter("fsr"));
        QCOMPARE(readTextFile(upPath), QByteArray("{bad"));
        backend.restoreBackup("config");
        QVERIFY(!backend.corruptStores().contains("config"));
        QCOMPARE(backend.settings().value("prefix").toString(), gameDir.path());
        backend.restoreBackup("upscale");
        QVERIFY(!backend.corruptStores().contains("upscale"));
    }

    void backendUsesSharedStoreLock() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exe = makeExe(gameDir.path(), "Lock.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Lock Game", exe));
        const QString gamesPath = backend.gamesJsonPath();
        const QString lockPath = gamesPath + ".lock";
        const QString marker = cfg.path() + "/lock-held";
        QProcess locker;
        const QString script =
            "import fcntl,json,os,sys,time\n"
            "fd=os.open(sys.argv[1], os.O_CREAT|os.O_RDWR, 0o600)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "open(sys.argv[2],'w').write('1')\n"
            "root=json.load(open(sys.argv[3]))\n"
            "root['games']['external-lock']={'name':'External','runner':'proton','path':'/tmp/x'}\n"
            "json.dump(root, open(sys.argv[3],'w'))\n"
            "time.sleep(0.45)\n";
        locker.start("python3", {"-c", script, lockPath, marker, gamesPath});
        QVERIFY(locker.waitForStarted(2000));
        QTRY_VERIFY_WITH_TIMEOUT(QFileInfo::exists(marker), 3000);
        QElapsedTimer timer;
        timer.start();
        QVERIFY(backend.updateField("variant", "M"));
        QVERIFY2(timer.elapsed() >= 200,
                 qPrintable(QString("GUI write did not wait for flock: %1ms").arg(timer.elapsed())));
        QVERIFY(locker.waitForFinished(3000));
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M"));
        QJsonObject root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        QVERIFY2(root.value("games").toObject().contains("external-lock"),
                 "GUI read-modify-write lost the external change");
    }

    void backendWatcherReloadsExternalAndIgnoresToolsState() {
        QTemporaryDir base;
        QTemporaryDir gameDir;
        const QString cfgPath = base.path() + "/cfgdir";
        const QString exe = makeExe(gameDir.path(), "Watch.exe");
        const QString exe2 = makeExe(gameDir.path(), "Other.exe");
        FakeFilePicker picker;
        Backend backend("", cfgPath, &picker);
        QVERIFY(addGameViaBackend(backend, "Watch Game", exe));
        const QString gid = backend.selectedGid();
        const QString gamesPath = backend.gamesJsonPath();

        // External edit during the own-save guard must be re-scheduled, not lost.
        QJsonObject root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        QJsonObject games = root.value("games").toObject();
        QJsonObject external;
        external.insert("name", "External Game");
        external.insert("runner", "proton");
        external.insert("path", exe2);
        games.insert("external-game", external);
        root.insert("games", games);
        QVERIFY(writeTextFile(gamesPath, QJsonDocument(root).toJson()));
        QTRY_COMPARE_WITH_TIMEOUT(backend.totalGameCount(), 2, 5000);

        backend.dismissToast();
        QVERIFY(writeTextFile(cfgPath + "/tools_state.json", "{}"));
        QTest::qWait(450);
        QCOMPARE(backend.totalGameCount(), 2);
        QVERIFY(backend.toastMessage().isEmpty());

        QTest::qWait(1000);
        root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        games = root.value("games").toObject();
        QJsonObject g = games.value(gid).toObject();
        g.insert("name", "Watched Rename");
        games.insert(gid, g);
        root.insert("games", games);
        QVERIFY(writeTextFile(gamesPath, QJsonDocument(root).toJson()));
        QTRY_COMPARE_WITH_TIMEOUT(backend.selectedGame().value("name").toString(),
                                  QString("Watched Rename"), 4000);
    }

    void backendRefetchesBeforeMutationAndRedetectRefusesCorrupt() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exe = makeExe(gameDir.path(), "Refetch.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Refetch Game", exe));
        const QString gid = backend.selectedGid();
        const QString gamesPath = backend.gamesJsonPath();

        QJsonObject root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        QJsonObject games = root.value("games").toObject();
        QJsonObject g = games.value(gid).toObject();
        g.insert("name", "External Name");
        games.insert(gid, g);
        root.insert("games", games);
        QVERIFY(writeTextFile(gamesPath, QJsonDocument(root).toJson()));
        QVERIFY(backend.updateField("variant", "S"));
        root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        QCOMPARE(root.value("games").toObject().value(gid).toObject().value("name").toString(),
                 QString("External Name"));
        QCOMPARE(root.value("games").toObject().value(gid).toObject().value("variant").toString(),
                 QString("S"));

        backend.dismissToast();
        QVERIFY(writeTextFile(gamesPath, "{broken"));
        backend.redetectSelected();
        QTRY_VERIFY_WITH_TIMEOUT(backend.toastIsError(), 4000);
        QCOMPARE(readTextFile(gamesPath), QByteArray("{broken"));
        const QString msg = backend.toastMessage();
        QVERIFY2(msg.contains("games.json") || msg.contains("backup") || msg.contains("Invalid JSON"),
                 qPrintable(msg));
        QVERIFY(backend.corruptStores().contains("games"));
    }

    void mainWindowKeyboardFocusAndShortcuts() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", dir.path() + "/cfg", &picker);
        backend.loadDemoData();
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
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
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        win->requestActivate();
        QTest::qWait(120);
        auto *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);

        // Global single-key shortcuts work while no interactive control is focused.
        QCOMPARE(win->property("focusedInteractive").toBool(), false);
        QVERIFY(win->property("shortcutsEnabled").toBool());
        QTest::keyClick(win, Qt::Key_2);
        QTest::qWait(60);
        QCOMPARE(win->property("activeTab").toInt(), 1);
        QTest::keyClick(win, Qt::Key_4);
        QTest::qWait(60);
        QCOMPARE(win->property("activeTab").toInt(), 3);
        QTest::keyClick(win, Qt::Key_5);
        QTest::qWait(60);
        QCOMPARE(win->property("activeTab").toInt(), 4);
        win->setProperty("activeTab", 0);
        QTest::qWait(50);

        // AppButton: Space/Return activate the focused control, not the game shortcut.
        auto *removeBtn = win->findChild<QQuickItem *>("removeButton");
        QVERIFY(removeBtn != nullptr);
        removeBtn->forceActiveFocus();
        QTest::qWait(30);
        QVERIFY(removeBtn->hasActiveFocus());
        backend.dismissToast();
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(80);
        auto *deleteDlg = win->findChild<QObject *>("deleteDialog");
        QVERIFY(deleteDlg != nullptr);
        QVERIFY2(deleteDlg->property("visible").toBool(),
                 qPrintable("delete dialog not opened; toast=" + backend.toastMessage()));
        QVERIFY(!backend.toastIsError());
        auto *deleteCancel = win->findChild<QQuickItem *>("deleteCancelButton");
        QVERIFY(deleteCancel != nullptr);
        QTRY_VERIFY_WITH_TIMEOUT(deleteCancel->hasActiveFocus(), 1000);
        QTest::keyClick(win, Qt::Key_Escape);
        QTRY_VERIFY_WITH_TIMEOUT(!deleteDlg->property("visible").toBool(), 1000);

        removeBtn->forceActiveFocus();
        QTest::keyClick(win, Qt::Key_Return);
        QTest::qWait(60);
        QVERIFY(deleteDlg->property("visible").toBool());
        QVERIFY(QMetaObject::invokeMethod(deleteDlg, "close"));
        QTRY_VERIFY(!deleteDlg->property("visible").toBool());

        // AppSwitch: Space toggles the switch and not the global launch shortcut.
        auto *shadersSwitch = win->findChild<QQuickItem *>("shadersSwitch");
        QVERIFY(shadersSwitch != nullptr);
        QCOMPARE(shadersSwitch->property("label").toString(), QString("Shaders"));
        QCOMPARE(backend.selectedGame().value("shaders").toString(), QString("1"));
        shadersSwitch->forceActiveFocus();
        QTest::qWait(20);
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(80);
        QCOMPARE(backend.selectedGame().value("shaders").toString(), QString("0"));
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(80);
        QCOMPARE(backend.selectedGame().value("shaders").toString(), QString("1"));

        // VariantCard: open family with keyboard, then Space selects the focused card.
        auto *familyHeader = findVisualItem(win->contentItem(), "shaderFamilyHeader_cnn");
        QVERIFY(familyHeader != nullptr);
        QVERIFY(familyHeader->property("activeFocusOnTab").toBool());
        familyHeader->forceActiveFocus();
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(140);
        auto *variantS = findVisualItem(win->contentItem(), "variantCard_S");
        QVERIFY(variantS != nullptr);
        QVERIFY(variantS->property("accessibleName").toString().contains("Restore"));
        variantS->forceActiveFocus();
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(100);
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("S"));
        QTest::keyClick(win, Qt::Key_Return);
        QTest::qWait(80);
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("S"));

        // AppComboBox in the main window: Space opens popup instead of launching.
        win->setProperty("activeTab", 2);
        QTest::qWait(100);
        auto *runnerCombo = win->findChild<QQuickItem *>("runnerCombo");
        QVERIFY(runnerCombo != nullptr);
        runnerCombo->forceActiveFocus();
        QTest::qWait(20);
        backend.dismissToast();
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(80);
        auto *comboPopup = runnerCombo->findChild<QObject *>("comboPopup");
        QVERIFY(comboPopup != nullptr);
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        QVERIFY(!backend.running());
        QVERIFY2(backend.toastMessage().isEmpty(),
                 qPrintable("Global shortcut fired while combo focused: " + backend.toastMessage()));
        QTest::keyClick(win, Qt::Key_Escape);
        QTRY_VERIFY(!comboPopup->property("opened").toBool());

        // Sidebar rows and detail tabs are focusable/accessible and handle keys.
        auto *row = findVisualItem(win->contentItem(), "gameRow_sakura-sky");
        QVERIFY(row != nullptr);
        QVERIFY(row->property("activeFocusOnTab").toBool());
        row->forceActiveFocus();
        QTest::keyClick(win, Qt::Key_Return);
        QTest::qWait(80);
        QCOMPARE(backend.selectedGid(), QString("sakura-sky"));
        auto *tab2 = findVisualItem(win->contentItem(), "detailTab_2");
        QVERIFY(tab2 != nullptr);
        QVERIFY(tab2->property("activeFocusOnTab").toBool());
        tab2->forceActiveFocus();
        QTest::keyClick(win, Qt::Key_Space);
        QTest::qWait(80);
        QCOMPARE(win->property("activeTab").toInt(), 2);
        QVERIFY2(warnings.isEmpty(), qPrintable("QML warnings:\n" + warnings.join("\n")));
    }

    void mainWindowComboBoxPendingSelectionAndAccessibility() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", dir.path() + "/cfg", &picker);
        backend.loadDemoData();
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        QTest::qWait(100);
        auto *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openSettings"));
        auto *themeCombo = win->findChild<QQuickItem *>("themeCombo");
        QVERIFY(themeCombo != nullptr);
        QTRY_VERIFY_WITH_TIMEOUT(themeCombo->hasActiveFocus(), 1500);
        QCOMPARE(themeCombo->property("currentIndex").toInt(), 0);
        QVERIFY(QMetaObject::invokeMethod(themeCombo, "togglePopup"));
        auto *comboPopup = themeCombo->findChild<QObject *>("comboPopup");
        QVERIFY(comboPopup != nullptr);
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        auto *listView = qobject_cast<QQuickItem *>(
            comboPopup->property("contentItem").value<QObject *>());
        QVERIFY(listView != nullptr);
        QTRY_VERIFY(listView->hasActiveFocus());

        // Mouse click on an option must not leak through to the combo behind.
        auto *protonCombo = win->findChild<QQuickItem *>("protonCombo");
        QVERIFY(protonCombo != nullptr);
        auto *protonPopup = protonCombo->findChild<QObject *>("comboPopup");
        QVERIFY(protonPopup != nullptr);
        const QPoint optPos = listView->mapToScene(
            QPointF(listView->width() / 2.0, 48.0)).toPoint();
        QTest::mouseClick(win, Qt::LeftButton, Qt::NoModifier, optPos);
        QTRY_VERIFY(!comboPopup->property("opened").toBool());
        QTRY_COMPARE(backend.themeMode(), QString("omarchy"));
        QVERIFY2(!protonPopup->property("opened").toBool(),
                 "click on combo option leaked to the combo behind");
        QVERIFY(backend.setThemeMode("migaki"));
        QTRY_COMPARE(themeCombo->property("currentIndex").toInt(), 0);
        QVERIFY(QMetaObject::invokeMethod(themeCombo, "togglePopup"));
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        QTRY_VERIFY(listView->hasActiveFocus());
        QTest::keyClick(win, Qt::Key_Home);

        // Arrow navigation only updates the pending ListView index.
        QTest::keyClick(win, Qt::Key_Down);
        QTest::qWait(40);
        QCOMPARE(listView->property("currentIndex").toInt(), 1);
        QCOMPARE(themeCombo->property("currentIndex").toInt(), 0);
        QCOMPARE(backend.themeMode(), QString("migaki"));
        QTest::keyClick(win, Qt::Key_Home);
        QTest::qWait(40);
        QCOMPARE(listView->property("currentIndex").toInt(), 0);
        QTest::keyClick(win, Qt::Key_End);
        QTest::qWait(40);
        QCOMPARE(listView->property("currentIndex").toInt(), 1);
        QCOMPARE(themeCombo->property("currentIndex").toInt(), 0);

        // Esc discards the pending index and restores highlight/current index.
        QTest::keyClick(win, Qt::Key_Escape);
        QTRY_VERIFY(!comboPopup->property("opened").toBool());
        QCOMPARE(themeCombo->property("currentIndex").toInt(), 0);
        QTRY_COMPARE(listView->property("currentIndex").toInt(), 0);
        QCOMPARE(backend.themeMode(), QString("migaki"));

        // Enter commits the pending index through activated().
        QVERIFY(QMetaObject::invokeMethod(themeCombo, "togglePopup"));
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        QTRY_VERIFY(listView->hasActiveFocus());
        QTest::keyClick(win, Qt::Key_Down);
        QTest::keyClick(win, Qt::Key_Return);
        QTRY_VERIFY(!comboPopup->property("opened").toBool());
        QTRY_COMPARE(backend.themeMode(), QString("omarchy"));
        QTRY_COMPARE(themeCombo->property("currentIndex").toInt(), 1);

        // Click-outside style close (Popup.close) also discards pending navigation.
        QVERIFY(QMetaObject::invokeMethod(themeCombo, "togglePopup"));
        QTRY_VERIFY(comboPopup->property("opened").toBool());
        QTRY_VERIFY(listView->hasActiveFocus());
        QTest::keyClick(win, Qt::Key_Home);
        QTest::qWait(30);
        QCOMPARE(listView->property("currentIndex").toInt(), 0);
        QObject *settingsDlg = win->findChild<QObject *>("settingsDialog");
        QVERIFY(settingsDlg != nullptr);
        const QPoint outside(settingsDlg->property("x").toInt() + 8,
                             settingsDlg->property("y").toInt() + 8);
        QTest::mouseClick(win, Qt::LeftButton, Qt::NoModifier, outside);
        QTRY_VERIFY(!comboPopup->property("opened").toBool());
        QVERIFY(settingsDlg->property("visible").toBool());
        QCOMPARE(themeCombo->property("currentIndex").toInt(), 1);
        QTRY_COMPARE(listView->property("currentIndex").toInt(), 1);
        QCOMPARE(backend.themeMode(), QString("omarchy"));

        QVERIFY(QMetaObject::invokeMethod(settingsDlg, "close"));
        QTRY_VERIFY(!settingsDlg->property("visible").toBool());

        // Every AppSwitch in the demo/UI has a human label; tools switches too.
        win->setProperty("activeTab", 1);
        QTest::qWait(100);
        QObject *hudSwitch = win->findChild<QObject *>("mangoHudSwitch");
        QVERIFY(hudSwitch != nullptr);
        QVERIFY(!hudSwitch->property("label").toString().isEmpty());
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openAdd"));
        QTest::qWait(80);
        auto *addDlg = win->findChild<QObject *>("addDialog");
        QVERIFY(addDlg != nullptr);
        QTRY_VERIFY(addDlg->property("visible").toBool());
        QVERIFY(QMetaObject::invokeMethod(addDlg, "close"));
        QTRY_VERIFY(!addDlg->property("visible").toBool());
    }

    void mainWindowResponsiveToolbarsAndLogs() {
        QTemporaryDir dir;
        const QString langFile = dir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", dir.path() + "/cfg", &picker);
        backend.loadDemoData();
        QCoreApplication::installTranslator(&translator);
        TranslatorRemover remover;
        remover.translator = &translator;
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        QObject::connect(&translator, &Translator::changed, &engine,
                         &QQmlApplicationEngine::retranslate);
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        QTest::qWait(100);
        backend.selectGame("white-album-tale");
        win->setProperty("activeTab", 2);
        QTest::qWait(120);

        auto checkNoHorizontalOverflow = [&](const char *name, const char *parentName) {
            auto *parentItem = win->findChild<QQuickItem *>(parentName);
            QVERIFY2(parentItem != nullptr, parentName);
            const QPointF ptl = parentItem->mapToScene(QPointF(0, 0));
            const QPointF pbr = parentItem->mapToScene(QPointF(parentItem->width(), parentItem->height()));
            QVERIFY2(ptl.x() >= -1.0 && pbr.x() <= win->width() + 1.0,
                     qPrintable(QString("%1 outside window: %2..%3").arg(parentName).arg(ptl.x()).arg(pbr.x())));
            for (QQuickItem *child : parentItem->findChildren<QQuickItem *>()) {
                if (!child->isVisible() || child->width() <= 0 || child->height() <= 0)
                    continue;
                const QPointF ctl = child->mapToScene(QPointF(0, 0));
                const QPointF cbr = child->mapToScene(QPointF(child->width(), child->height()));
                QVERIFY2(ctl.x() >= ptl.x() - 1.0 && cbr.x() <= pbr.x() + 1.0,
                         qPrintable(QString("%1 child overflows %2: %3..%4 vs %5..%6")
                                        .arg(name, parentName)
                                        .arg(ctl.x(), 0, 'f', 1).arg(cbr.x(), 0, 'f', 1)
                                        .arg(ptl.x(), 0, 'f', 1).arg(pbr.x(), 0, 'f', 1)));
            }
        };

        win->setProperty("activeTab", 3);
        QTest::qWait(140);
        checkNoHorizontalOverflow("toolbar", "logToolbar");
        auto *logArea = win->findChild<QQuickItem *>("logArea");
        auto *logFlick = win->findChild<QQuickItem *>("logFlick");
        QVERIFY(logArea != nullptr);
        QVERIFY(logFlick != nullptr);

        // L1: no match wording differs from empty log wording.
        backend.appendLog("alpha line\nbeta line\n", true, backend.selectedGid());
        QTRY_VERIFY(logArea->property("text").toString().contains("alpha line"));
        win->setProperty("logSearch", "zzz-no-match");
        QTRY_COMPARE(logArea->property("text").toString(), QString("No matching lines."));
        win->setProperty("logSearch", "beta");
        QTRY_VERIFY(logArea->property("text").toString().contains("beta line"));
        QVERIFY(!logArea->property("text").toString().contains("alpha line"));
        win->setProperty("logSearch", "");

        // M5: auto-follow pauses when the user scrolls up and resumes at bottom.
        QString many;
        for (int i = 0; i < 140; ++i)
            many += QString("log line %1 with enough text to wrap in the panel\n").arg(i);
        backend.appendLog(many, true, backend.selectedGid());
        QTRY_VERIFY(logFlick->property("contentHeight").toDouble() > logFlick->height() + 50);
        QTRY_VERIFY(logFlick->property("followLogs").toBool());
        QTRY_VERIFY(logFlick->property("contentY").toDouble() + logFlick->height()
                    >= logFlick->property("contentHeight").toDouble() - 6);

        logFlick->setProperty("contentY", 0.0);
        QTest::qWait(60);
        QCOMPARE(logFlick->property("followLogs").toBool(), false);
        QCOMPARE(logFlick->property("followPaused").toBool(), true);
        backend.appendLog("line while paused\n", true, backend.selectedGid());
        QTest::qWait(180);
        QCOMPARE(logFlick->property("contentY").toDouble(), 0.0);
        QCOMPARE(logFlick->property("followLogs").toBool(), false);

        const double maxY = std::max(0.0, logFlick->property("contentHeight").toDouble()
                                             - logFlick->height());
        logFlick->setProperty("contentY", maxY);
        QTest::qWait(60);
        QCOMPARE(logFlick->property("followLogs").toBool(), true);
        backend.appendLog("line after resume\n", true, backend.selectedGid());
        QTRY_VERIFY(logFlick->property("contentY").toDouble() + logFlick->height()
                    >= logFlick->property("contentHeight").toDouble() - 6);
        QVERIFY(logFlick->property("contentY").toDouble() > 0.0);
    }

    void mainWindowSessionIndicatorAndExitToast() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString script = gameDir.path() + "/fake-session.sh";
        QVERIFY(writeTextFile(script, "#!/bin/sh\nsleep 1.2\nexit 7\n"));
        QVERIFY(QFile::setPermissions(script,
                                      QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const QString otherExe = makeExe(gameDir.path(), "Other.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Session Game", script, "native"));
        const QString sessionGid = backend.selectedGid();
        QVERIFY(addGameViaBackend(backend, "Other Game", otherExe, "proton"));
        const QString otherGid = backend.selectedGid();
        const QString langFile = cfg.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(cfg.path());
        Translator translator(langFile);
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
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
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(900, 650);
        win->requestActivate();
        QTest::qWait(120);

        backend.selectGame(sessionGid);
        backend.launchSelected("normal");
        QTRY_VERIFY_WITH_TIMEOUT(backend.running(), 8000);
        QCOMPARE(backend.runningGid(), sessionGid);
        QCOMPARE(backend.runningName(), QString("Session Game"));
        QVERIFY(!backend.runningModeLabel().isEmpty());
        auto *indicator = win->findChild<QQuickItem *>("sessionIndicator");
        QVERIFY(indicator != nullptr);
        QTRY_VERIFY_WITH_TIMEOUT(indicator->isVisible(), 1000);
        QTRY_VERIFY_WITH_TIMEOUT(indicator->property("text").toString()
                                     .startsWith("Running: Session Game — "),
                                 1500);
        QVERIFY2(indicator->property("text").toString().contains(backend.runningModeLabel()),
                 qPrintable(indicator->property("text").toString()));
        int visibleStopButtons = 0;
        for (QQuickItem *item : win->findChildren<QQuickItem *>()) {
            if (item->isVisible() && item->property("activeFocusOnTab").toBool()
                && item->property("text").toString() == QStringLiteral("Stop"))
                ++visibleStopButtons;
        }
        QCOMPARE(visibleStopButtons, 1);

        // Disabled actions expose a visible/accessibility reason.
        backend.selectGame(otherGid);
        QTest::qWait(80);
        auto *play = win->findChild<QQuickItem *>("playButton");
        QVERIFY(play != nullptr);
        QVERIFY(!play->property("enabled").toBool());
        QCOMPARE(play->property("tooltip").toString(), QString("Another game is running."));

        QTRY_VERIFY_WITH_TIMEOUT(!backend.running(), 8000);
        QTRY_VERIFY_WITH_TIMEOUT(backend.toastIsError(), 1500);
        QCOMPARE(backend.toastMessage(), QString("Game exited with code 7."));
        const QString logPath = cfg.path() + "/logs/" + sessionGid + ".log";
        QTRY_VERIFY(readTextFile(logPath).contains("[exited with code 7]"));
        QVERIFY2(warnings.isEmpty(), qPrintable("QML warnings:\n" + warnings.join("\n")));
    }

    void backendStopAndCrashAreNotLaunchFailures() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString script = gameDir.path() + "/fake-long.sh";
        QVERIFY(writeTextFile(script, "#!/bin/sh\nsleep 30\n"));
        QVERIFY(QFile::setPermissions(script,
                                      QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Stop Game", script, "native"));
        backend.launchSelected("normal");
        QTRY_VERIFY_WITH_TIMEOUT(backend.running(), 8000);
        backend.stopGame();
        QTRY_VERIFY_WITH_TIMEOUT(!backend.running(), 8000);
        QVERIFY2(!backend.toastIsError(), qPrintable(backend.toastMessage()));
        QVERIFY2(!backend.logText().contains("Failed to launch"), qPrintable(backend.logText()));
        QVERIFY2(backend.logText().contains("[stopped]"), qPrintable(backend.logText()));

        const QString crashScript = gameDir.path() + "/crash.sh";
        QVERIFY(writeTextFile(crashScript, "#!/bin/sh\nkill -SEGV $$\n"));
        QVERIFY(QFile::setPermissions(crashScript,
                                      QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        QVERIFY(addGameViaBackend(backend, "Crash Game", crashScript, "native"));
        backend.launchSelected("normal");
        QTRY_VERIFY_WITH_TIMEOUT(backend.running(), 8000);
        QTRY_VERIFY_WITH_TIMEOUT(!backend.running(), 8000);
        QTRY_VERIFY_WITH_TIMEOUT(backend.toastIsError(), 1500);
        QCOMPARE(backend.toastMessage(), QString("The game crashed."));
        QVERIFY2(!backend.logText().contains("Failed to launch"), qPrintable(backend.logText()));
    }

    void backendAllowsNonPathEditsWithLegacyDuplicatePath() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString exe = makeExe(gameDir.path(), "Dup.exe");
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "First", exe));
        const QString gid = backend.selectedGid();
        const QString gamesPath = backend.gamesJsonPath();
        QJsonObject root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
        QJsonObject games = root.value("games").toObject();
        QJsonObject dup = games.value(gid).toObject();
        dup.insert("name", "Second");
        games.insert("second-legacy", dup);
        root.insert("games", games);
        QVERIFY(writeTextFile(gamesPath, QJsonDocument(root).toJson()));
        backend.reloadFromDisk();
        backend.selectGame(gid);
        QVERIFY(backend.updateField("name", "Renamed"));
        QVERIFY(backend.updateField("variant", "M"));
        QVERIFY(backend.updateField("hud_extra", "fps=0"));
        QCOMPARE(backend.selectedGame().value("name").toString(), QString("Renamed"));
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M"));
    }

    void mainWindowRunningHeaderFitsNarrowWidth() {
        QTemporaryDir cfg;
        QTemporaryDir gameDir;
        const QString langFile = cfg.path() + "/language";
        QVERIFY(writeTextFile(langFile, "pt-BR\n"));
        const QString script = gameDir.path() + "/long-session.sh";
        QVERIFY(writeTextFile(script, "#!/bin/sh\nsleep 30\n"));
        QVERIFY(QFile::setPermissions(script,
                                      QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Village Chronicle MV Deluxe Edition", script, "native"));
        Theme theme(cfg.path());
        Translator translator(langFile);
        QCoreApplication::installTranslator(&translator);
        TranslatorRemover remover;
        remover.translator = &translator;
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        QObject::connect(&translator, &Translator::changed, &engine,
                         &QQmlApplicationEngine::retranslate);
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        win->requestActivate();
        QTest::qWait(100);
        backend.launchSelected("normal");
        QTRY_VERIFY_WITH_TIMEOUT(backend.running(), 8000);
        auto *bar = win->findChild<QQuickItem *>("topActionBar");
        auto *indicator = win->findChild<QQuickItem *>("sessionIndicator");
        QVERIFY(bar != nullptr);
        QVERIFY(indicator != nullptr);
        QTRY_VERIFY_WITH_TIMEOUT(indicator->isVisible(), 1500);
        QTest::qWait(80);
        QVERIFY2(indicator->property("text").toString().startsWith("Em execução:"),
                 qPrintable(indicator->property("text").toString()));
        QVERIFY2(indicator->property("text").toString().contains("sem filtros"),
                 qPrintable(indicator->property("text").toString()));
        auto checkInside = [&](QQuickItem *item, const QString &label) {
            QVERIFY2(item != nullptr && item->isVisible(), qPrintable(label));
            const QPointF tl = item->mapToScene(QPointF(0, 0));
            const QPointF br = item->mapToScene(QPointF(item->width(), item->height()));
            QVERIFY2(tl.x() >= -1.0 && br.x() <= win->width() + 1.0,
                     qPrintable(QString("%1 outside 680px window: %2..%3")
                                    .arg(label).arg(tl.x()).arg(br.x())));
        };
        checkInside(indicator, "sessionIndicator");
        auto checkButtons = [&](auto &&self, QQuickItem *node) -> void {
            if (!node)
                return;
            if (node != bar && node->isVisible()
                && node->property("activeFocusOnTab").toBool()
                && node->property("text").isValid()
                && !node->property("text").toString().isEmpty()) {
                checkInside(node, node->property("text").toString());
            }
            for (QQuickItem *child : node->childItems())
                self(self, child);
        };
        checkButtons(checkButtons, bar);
        auto *addBtn = win->findChild<QQuickItem *>("addGameButton");
        QVERIFY(addBtn != nullptr && addBtn->isVisible());
        checkInside(addBtn, "addGameButton");
        backend.stopGame();
        QTRY_VERIFY_WITH_TIMEOUT(!backend.running(), 8000);
    }

    void settingsShowsCorruptStoreRecoveryActions() {
        QTemporaryDir cfg;
        const QString langFile = cfg.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        QJsonObject cfgBak;
        cfgBak.insert("prefix", "");
        QVERIFY(writeTextFile(cfg.path() + "/config.json.bak", QJsonDocument(cfgBak).toJson()));
        QVERIFY(writeTextFile(cfg.path() + "/config.json", "{bad"));
        QJsonObject upBak;
        upBak.insert("games", QJsonObject{});
        QVERIFY(writeTextFile(cfg.path() + "/upscale.json.bak", QJsonDocument(upBak).toJson()));
        QVERIFY(writeTextFile(cfg.path() + "/upscale.json", "{bad"));
        Theme theme(cfg.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend("", cfg.path(), &picker);
        QVERIFY(backend.corruptStores().contains("config"));
        QVERIFY(backend.corruptStores().contains("upscale"));
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        win->requestActivate();
        QTest::qWait(100);
        auto *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openSettings"));
        QTest::qWait(120);
        auto *banner = win->findChild<QQuickItem *>("corruptStoresBanner");
        QVERIFY(banner != nullptr);
        QVERIFY(banner->isVisible());
        for (const char *name : {"restoreGamesBackupButton", "restoreUpscaleBackupButton",
                                 "restoreConfigBackupButton"}) {
            auto *btn = findVisualItem(win->contentItem(), name);
            QVERIFY2(btn != nullptr, name);
            QVERIFY2(btn->isVisible(), name);
        }
        QVERIFY(QMetaObject::invokeMethod(win->findChild<QObject *>("settingsDialog"), "close"));
    }

    void rpgEditorRejectsBadRequestsAndValidatesToken() {
        EnvGuard tokenGuard("MIGAKI_LIVE_EDITOR_TOKEN");
        EnvGuard tokenFileGuard("MIGAKI_LIVE_EDITOR_TOKEN_FILE");
        tokenFileGuard.unset();
        tokenGuard.set("test-token-1234567890abcdef");

        RpgEditorServer server;
        server.setHandshakeTimeoutMs(120);
        QVERIFY(server.start(0));
        const quint16 port = static_cast<quint16>(server.port());
        QVERIFY(port > 0);
        const QByteArray key = "dGhlIHNhbXBsZSBub25jZQ==";
        auto req = [&](const QByteArray &requestLine, const QByteArray &extraHeaders,
                       const QByteArray &token) {
            QByteArray r;
            r += requestLine + "\r\n";
            r += "Host: 127.0.0.1\r\n";
            r += "Upgrade: websocket\r\n";
            r += "Connection: Upgrade\r\n";
            r += "Sec-WebSocket-Key: " + key + "\r\n";
            r += "Sec-WebSocket-Version: 13\r\n";
            if (!token.isEmpty())
                r += "X-Migaki-Token: " + token + "\r\n";
            r += extraHeaders;
            r += "\r\n";
            return r;
        };

        auto checkStatus = [&](const QByteArray &request, const QByteArray &status) {
            const auto res = sendRawHttp(port, request);
            QVERIFY2(res.first, "socket connect failed");
            QVERIFY2(res.second.contains(status),
                     qPrintable(QString("expected %1, got: %2")
                                    .arg(QString::fromLatin1(status),
                                         QString::fromUtf8(res.second.left(160)))));
        };

        checkStatus(req("GET /?token=wrong-token-1234567890abcdef HTTP/1.1", {}, {}),
                    "401 Unauthorized");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: http://127.0.0.1.evil\r\n", {}),
                    "403 Forbidden");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: http://localhost.evil:6678\r\n", {}),
                    "403 Forbidden");
        checkStatus(req("GET /not-found?token=test-token-1234567890abcdef HTTP/1.1", {}, {}),
                    "404 Not Found");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: http://127.0.0.1:1\r\n", {}),
                    "403 Forbidden");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: chrome-extension://not-a-valid-id\r\n", {}),
                    "403 Forbidden");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: chrome-extension://mnbfjcnejicgljdjlkaoedcikljlgepa:1234\r\n", {}),
                    "403 Forbidden");
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        "Origin: chrome-extension://mnbfjcnejicgljdjlkaoedcikljlgepa\r\n", {}),
                    "101 Switching Protocols");
        QTRY_VERIFY_WITH_TIMEOUT(!server.connected(), 2000);
        const QByteArray originHeader = "Origin: http://127.0.0.1:"
                                        + QByteArray::number(port) + "\r\n";
        checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                        originHeader, "wrong-header-token-1234567890"),
                    "401 Unauthorized");

        // Header token authentication is accepted.
        checkStatus(req("GET / HTTP/1.1", {}, "test-token-1234567890abcdef"),
                    "101 Switching Protocols");
        QTRY_VERIFY_WITH_TIMEOUT(!server.connected(), 2000);

        // 431 header fields too large.
        QByteArray hugeHeader = "GET / HTTP/1.1\r\nX-Pad: " + QByteArray(9000, 'a') + "\r\n\r\n";
        checkStatus(hugeHeader, "431 Request Header Fields Too Large");

        // 413 oversized WebSocket frame after a valid handshake.
        {
            QTcpSocket ws;
            ws.connectToHost(QHostAddress::LocalHost, port);
            QVERIFY(ws.waitForConnected(2000));
            ws.write(req("GET /?token=test-token-1234567890abcdef HTTP/1.1",
                         "Origin: http://localhost:" + QByteArray::number(port) + "\r\n", {}));
            ws.flush();
            QTRY_VERIFY_WITH_TIMEOUT(ws.bytesAvailable() > 0, 2000);
            QVERIFY(ws.readAll().contains("101 Switching Protocols"));
            QTest::qWait(20);
            ws.readAll();
            QByteArray frame;
            frame.append(static_cast<char>(0x81));
            frame.append(static_cast<char>(0x80 | 127));
            quint64 len = 1024ULL * 1024ULL + 1ULL;
            for (int i = 7; i >= 0; --i)
                frame.append(static_cast<char>((len >> (i * 8)) & 0xFF));
            frame.append("\x11\x22\x33\x44", 4);
            ws.write(frame);
            ws.flush();
            QTRY_VERIFY_WITH_TIMEOUT(ws.bytesAvailable() > 0, 2000);
            const QByteArray closeFrame = ws.readAll();
            const QByteArray expectedClose1009("\x88\x02\x03\xF1", 4);
            QVERIFY2(closeFrame.startsWith(expectedClose1009), "expected RFC 6455 Close frame 1009");
            ws.close();
            QTRY_VERIFY_WITH_TIMEOUT(!server.connected(), 2000);
        }

        // 503 when an established connection already exists.
        {
            QTcpSocket first;
            first.connectToHost(QHostAddress::LocalHost, port);
            QVERIFY(first.waitForConnected(2000));
            first.write(req("GET /?token=test-token-1234567890abcdef HTTP/1.1", {}, {}));
            first.flush();
            QTRY_VERIFY_WITH_TIMEOUT(first.bytesAvailable() > 0, 2000);
            QVERIFY(first.readAll().contains("101 Switching Protocols"));
            QTRY_VERIFY_WITH_TIMEOUT(server.connected(), 1000);
            checkStatus(req("GET /?token=test-token-1234567890abcdef HTTP/1.1", {}, {}),
                        "503 Service Unavailable");
            first.close();
            QTRY_VERIFY_WITH_TIMEOUT(!server.connected(), 2000);
        }

        // 408 handshake timeout.
        {
            QTest::qWait(30);
            QTcpSocket idle;
            idle.connectToHost(QHostAddress::LocalHost, port);
            QVERIFY(idle.waitForConnected(2000));
            QByteArray response;
            QElapsedTimer timer;
            timer.start();
            while (timer.elapsed() < 2000 && !response.contains("408")) {
                QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
                response.append(idle.readAll());
            }
            QVERIFY2(response.contains("408 Request Timeout"),
                     qPrintable(QString::fromUtf8(response.left(160))));
            idle.close();
        }

        // Token file creation is atomic 0600 and fails start when not persistable.
        {
            tokenGuard.unset();
            QTemporaryDir tokenDir;
            const QString tokenPath = tokenDir.path() + "/cache/live-editor.token";
            tokenFileGuard.set(QFile::encodeName(tokenPath));
            RpgEditorServer persisted;
            QVERIFY(persisted.start(0));
            QVERIFY(QFileInfo::exists(tokenPath));
            const QByteArray written = readTextFile(tokenPath).trimmed();
            QVERIFY(written.size() >= 16);
            struct stat st{};
            QCOMPARE(::stat(QFile::encodeName(tokenPath).constData(), &st), 0);
            QCOMPARE(static_cast<int>(st.st_mode & 0777), 0600);
            persisted.stop();

            const QString blocked = tokenDir.path() + "/blocked";
            QVERIFY(writeTextFile(blocked, "not a directory"));
            tokenFileGuard.set(QFile::encodeName(blocked + "/token"));
            RpgEditorServer failed;
            QSignalSpy toastSpy(&failed, &RpgEditorServer::toastRequested);
            QVERIFY(!failed.start(0));
            QVERIFY(!failed.listening());
            QVERIFY(toastSpy.count() >= 1);
            tokenFileGuard.unset();

            tokenGuard.set("short-token");
            RpgEditorServer shortToken;
            QSignalSpy shortToast(&shortToken, &RpgEditorServer::toastRequested);
            QVERIFY(!shortToken.start(0));
            QVERIFY(shortToast.count() >= 1);
        }

        // Pre-existing token files must be secured; symlink token paths rejected.
        {
            tokenGuard.unset();
            QTemporaryDir tokenDir;
            const QString existing = tokenDir.path() + "/live-editor.token";
            QVERIFY(writeTextFile(existing, "existing-token-1234567890\n"));
            QVERIFY(QFile::setPermissions(existing,
                                          QFileDevice::ReadOwner | QFileDevice::WriteOwner
                                              | QFileDevice::ReadGroup | QFileDevice::ReadOther));
            tokenFileGuard.set(QFile::encodeName(existing));
            RpgEditorServer secured;
            QVERIFY(secured.start(0));
            struct stat st{};
            QCOMPARE(::stat(QFile::encodeName(existing).constData(), &st), 0);
            QCOMPARE(static_cast<int>(st.st_mode & 0777), 0600);
            secured.stop();

            const QString target = tokenDir.path() + "/target.token";
            const QString link = tokenDir.path() + "/link.token";
            QVERIFY(writeTextFile(target, "target-token-1234567890\n"));
            QVERIFY(::symlink(QFile::encodeName(target).constData(),
                              QFile::encodeName(link).constData()) == 0);
            tokenFileGuard.set(QFile::encodeName(link));
            RpgEditorServer linked;
            QSignalSpy linkedToast(&linked, &RpgEditorServer::toastRequested);
            QVERIFY(!linked.start(0));
            QVERIFY(!linked.listening());
            QVERIFY(linkedToast.count() >= 1);
            tokenFileGuard.unset();
        }
    }

    void rpgEditorWebSocketHandshakeAndSnapshot() {
        EnvGuard tokenGuard("MIGAKI_LIVE_EDITOR_TOKEN");
        tokenGuard.set("test-token-1234567890abcdef");
        RpgEditorServer server;
        QVERIFY(server.start(0));
        QVERIFY(server.listening());
        QVERIFY(server.port() > 0);

        QTcpSocket client;
        client.connectToHost(QHostAddress::LocalHost, static_cast<quint16>(server.port()));
        QVERIFY(client.waitForConnected(2000));

        const QByteArray key = "dGhlIHNhbXBsZSBub25jZQ==";
        client.write(
            "GET /?token=test-token-1234567890abcdef HTTP/1.1\r\n"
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

    void memoryEngineScanWriteFreezeAndPause() {
        QProcess target;
        target.start(QString::fromUtf8(MIGAKI_MEM_TARGET_PATH));
        QVERIFY2(target.waitForStarted(3000), qPrintable(target.errorString()));
        auto cleanup = qScopeGuard([&] {
            if (target.state() != QProcess::NotRunning) {
                mem::setProcessPaused(target.processId(), false);
                target.write("quit\n");
                target.waitForFinished(1000);
                target.kill();
                target.waitForFinished(1000);
            }
        });

        QHash<QString, quint64> addrs;
        QElapsedTimer t;
        t.start();
        while (t.elapsed() < 3000) {
            if (!target.canReadLine() && !target.waitForReadyRead(200))
                continue;
            while (target.canReadLine()) {
                const QString line = QString::fromUtf8(target.readLine()).trimmed();
                if (line == "READY")
                    goto ready;
                const int eq = line.indexOf('=');
                if (eq > 0) {
                    quint64 a = 0;
                    if (mem::parseAddressNumber(line.mid(eq + 1), &a))
                        addrs.insert(line.left(eq), a);
                }
            }
        }
    ready:
        QVERIFY(addrs.contains("ADDR_I32"));
        const qint64 pid = target.processId();
        QString err;
        QVERIFY2(mem::probeProcessAccess(pid, &err), qPrintable(err));

        auto sendCmd = [&](const QByteArray &cmd) -> QString {
            target.write(cmd + "\n");
            target.waitForBytesWritten(1000);
            if (!target.waitForReadyRead(2000))
                return {};
            return QString::fromUtf8(target.readLine()).trimmed();
        };

        std::atomic<bool> cancel{false};
        auto hasAddr = [](const mem::ScanResult &r, quint64 want) {
            for (const auto &h : r.hits)
                if (h.address == want) return true;
            return false;
        };

        // 1. Exact scans for Int32, Int64, Float (rounded), Double, UTF-8, UTF-16LE, Shift-JIS, AoB
        {
            mem::ScanOptions o;
            o.type = mem::ValueType::Int32; o.mode = mem::ScanMode::Exact; o.value1 = "1337001";
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_I32"]));

            o.type = mem::ValueType::Int64; o.value1 = "9876543210123";
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_I64"]));

            o.type = mem::ValueType::Float; o.value1 = "123.5"; o.floatRounded = true;
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_F32"]));

            o.type = mem::ValueType::Double; o.value1 = "98765.4321"; o.floatRounded = true;
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_F64"]));

            o.type = mem::ValueType::StringUtf8; o.value1 = "migakimemscantestutf8"; o.caseSensitive = false;
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_UTF8"]));

            o.type = mem::ValueType::StringUtf16; o.value1 = "MigakiWideStrTest"; o.caseSensitive = true;
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_UTF16"]));

            o.type = mem::ValueType::StringShiftJis; o.value1 = QString::fromUtf8("テスト");
            const auto sjisRes = mem::firstScan(pid, o, cancel);
            QVERIFY2(sjisRes.error.isEmpty(), qPrintable(sjisRes.error));
            QVERIFY(hasAddr(sjisRes, addrs["ADDR_SJIS"]));

            o.type = mem::ValueType::ByteArray; o.value1 = "DE AD ?? EF 13 37 ?? FE 42 99";
            QVERIFY(hasAddr(mem::firstScan(pid, o, cancel), addrs["ADDR_AOB"]));
        }

        // 2. Unknown initial -> mutate -> IncreasedBy -> Decreased -> Undo
        {
            const QVector<mem::ProcessInfo> ranked = mem::listUserProcesses(pid, "migaki_mem_target", "native");
            QVERIFY(!ranked.isEmpty());
            QCOMPARE(ranked.first().pid, pid);
            QCOMPARE(ranked.first().isDescendant, true);
            QCOMPARE(ranked.first().isGameCandidate, true);

            MemoryScanner scanner;
            QTemporaryDir cfg;
            // Calling setRefreshActive(true) must refresh even if processes() was previously non-empty.
            scanner.setGameContext("test-mem", cfg.path(), "migaki_mem_target", "native", 0);
            scanner.refreshProcesses();
            QVERIFY(!scanner.processes().isEmpty());
            scanner.setRunningGame("test-mem", pid, "migaki_mem_target", "native");
            scanner.setRefreshActive(true);
            QVERIFY(!scanner.suggestedProcess().isEmpty());
            QCOMPARE(scanner.suggestedProcess().value("pid").toLongLong(), pid);
            QVERIFY(scanner.attachPid(pid));

            scanner.firstScan({{"type", "int32"}, {"mode", "unknown"}, {"startAddr", mem::formatHexAddress(addrs["ADDR_I32"] - 0x1000)}, {"endAddr", mem::formatHexAddress(addrs["ADDR_I32"] + 0x1000)}});
            QTRY_VERIFY_WITH_TIMEOUT(scanner.hasScan() && !scanner.scanning(), 3000);
            QCOMPARE(scanner.snapshotActive(), true);

            QCOMPARE(sendCmd("inc_i32 42"), QString("OK 1337043"));
            scanner.nextScan({{"mode", "increased_by"}, {"value1", "42"}});
            QTRY_VERIFY_WITH_TIMEOUT(!scanner.scanning() && !scanner.snapshotActive(), 3000);
            QVERIFY(scanner.totalHitCount() >= 1);
            const int afterInc = scanner.totalHitCount();

            QCOMPARE(sendCmd("set_i32 999"), QString("OK 999"));
            scanner.nextScan({{"mode", "decreased"}});
            QTRY_VERIFY_WITH_TIMEOUT(!scanner.scanning(), 3000);
            QCOMPARE(scanner.totalHitCount(), 1);

            scanner.undoScan();
            QCOMPARE(scanner.totalHitCount(), afterInc);

            // Restore target and write via MemoryScanner cheat table + freeze Exact & AllowIncrease
            scanner.addScanHitToTable(0);
            QCOMPARE(scanner.cheatCount(), 1);
            QVERIFY(scanner.writeTableValue(0, "7777"));
            QCOMPARE(sendCmd("get_i32"), QString("VAL 7777"));

            scanner.setEntryFrozen(0, true);
            QCOMPARE(scanner.frozenCount(), 1);
            sendCmd("set_i32 100");
            QTRY_COMPARE_WITH_TIMEOUT(sendCmd("get_i32"), QString("VAL 7777"), 2000);

            // Cycle to AllowIncrease: dropping should restore, growing should stick.
            scanner.cycleFreezeMode(0); // AllowIncrease
            sendCmd("set_i32 500");
            QTRY_COMPARE_WITH_TIMEOUT(sendCmd("get_i32"), QString("VAL 7777"), 2000);
            sendCmd("set_i32 9000");
            QTest::qWait(180);
            QCOMPARE(sendCmd("get_i32"), QString("VAL 9000"));

            // Pause & resume (must not leave process stopped)
            scanner.togglePause();
            QCOMPARE(scanner.paused(), true);
            scanner.detach();
            QCOMPARE(scanner.paused(), false);
            QCOMPARE(sendCmd("ping"), QString("PONG"));
        }
    }

    void memoryEnginePointerScanHexAndStructDissect() {
        QProcess target;
        target.start(QString::fromUtf8(MIGAKI_MEM_TARGET_PATH));
        QVERIFY2(target.waitForStarted(3000), qPrintable(target.errorString()));
        auto cleanup = qScopeGuard([&] {
            if (target.state() != QProcess::NotRunning) {
                target.write("quit\n");
                target.waitForFinished(1000);
                target.kill();
                target.waitForFinished(1000);
            }
        });

        QHash<QString, quint64> addrs;
        QElapsedTimer t;
        t.start();
        while (t.elapsed() < 3000) {
            if (!target.canReadLine() && !target.waitForReadyRead(200))
                continue;
            while (target.canReadLine()) {
                const QString line = QString::fromUtf8(target.readLine()).trimmed();
                if (line == "READY")
                    goto ready2;
                const int eq = line.indexOf('=');
                if (eq > 0) {
                    quint64 a = 0;
                    if (mem::parseAddressNumber(line.mid(eq + 1), &a))
                        addrs.insert(line.left(eq), a);
                }
            }
        }
    ready2:
        const qint64 pid = target.processId();
        const QVector<mem::ModuleInfo> modules = mem::readModules(pid);
        QVERIFY(!modules.isEmpty());
        std::atomic<bool> cancel{false};

        // 1. Pointer scan for 2-level chain g_rootPtr -> MidNode -> LeafNode.gold
        const mem::PointerScanResult ptrRes = mem::scanPointers(
            pid, addrs["ADDR_GOLD"], 3, 0x100, 8, 500, cancel);
        QVERIFY2(ptrRes.error.isEmpty(), qPrintable(ptrRes.error));
        bool foundTargetChain = false;
        for (const mem::PointerChain &c : ptrRes.chains) {
            if (c.moduleName.contains("migaki_mem_target")) {
                const QString expr = QStringLiteral("%1+0x%2").arg(c.moduleName, QString::number(c.moduleOffset, 16));
                bool ok = false;
                const quint64 resolved = mem::resolveAddress(pid, expr, c.offsets, 8, modules, &ok);
                if (ok && resolved == addrs["ADDR_GOLD"]) {
                    foundTargetChain = true;
                    break;
                }
            }
        }
        QVERIFY2(foundTargetChain, qPrintable(QString("Chains found: %1").arg(ptrRes.chains.size())));

        // Rescan must retain matching chains
        const mem::PointerScanResult reRes = mem::rescanPointers(pid, ptrRes.chains, addrs["ADDR_GOLD"], modules, cancel);
        QVERIFY(!reRes.chains.isEmpty());

        // 2. Hex Viewer read
        const mem::HexPage page = mem::readHexPage(pid, addrs["ADDR_GOLD"], 64);
        QVERIFY(page.error.isEmpty());
        QCOMPARE(page.bytes.size(), 64);
        QCOMPARE(page.validMask[0], true);
        int32_t goldVal = 0;
        std::memcpy(&goldVal, page.bytes.constData(), 4);
        QCOMPARE(goldVal, 54321);

        // 3. Struct Dissector on HeroStruct
        const QVector<mem::MemoryRegion> regs = mem::readRegions(pid, false, true);
        QString sErr;
        const QVector<mem::StructRow> srows = mem::dissectStruct(
            pid, addrs["ADDR_HERO"], 64, 4, 8, regs, modules, &sErr);
        QVERIFY2(sErr.isEmpty(), qPrintable(sErr));
        QVERIFY(srows.size() >= 6);
        QCOMPARE(srows[0].int32Val, QString("750"));
        QCOMPARE(srows[1].floatVal, QString("42.25"));
        QCOMPARE(srows[2].doubleVal, QString("12345.6789"));
        QVERIFY(srows[4].pointerValid); // offset +0x10 holds LeafNode* ptr
    }

    void memoryScannerPersistenceAndCtImportExport() {
        QTemporaryDir dir;
        QVERIFY(dir.isValid());

        const QString ctPath = dir.filePath("sample.CT");
        const QByteArray ctXml = R"(<?xml version="1.0" encoding="utf-8"?>
<CheatTable CheatEngineTableVersion="45">
  <CheatEntries>
    <CheatEntry>
      <ID>1</ID>
      <Description>"Group"</Description>
      <CheatEntries>
        <CheatEntry>
          <ID>2</ID>
          <Description>"Party Gold"</Description>
          <ShowAsHex>0</ShowAsHex>
          <ShowAsSigned>1</ShowAsSigned>
          <VariableType>4 Bytes</VariableType>
          <Address>Game.exe+1A2B0</Address>
          <Offsets>
            <Offset>28</Offset>
            <Offset>10</Offset>
          </Offsets>
        </CheatEntry>
        <CheatEntry>
          <ID>3</ID>
          <Description>"Hero Name"</Description>
          <VariableType>String</VariableType>
          <Length>16</Length>
          <Unicode>1</Unicode>
          <Address>Game.exe+2000</Address>
        </CheatEntry>
        <CheatEntry>
          <ID>4</ID>
          <Description>"God Script"</Description>
          <VariableType>Auto Assembler Script</VariableType>
          <AssemblerScript>nop</AssemblerScript>
        </CheatEntry>
      </CheatEntries>
    </CheatEntry>
  </CheatEntries>
</CheatTable>)";
        QVERIFY(writeTextFile(ctPath, ctXml));

        QVector<mem::CheatEntry> entries;
        int skipped = 0;
        QString err;
        QVERIFY2(mem::importCheatTableCt(ctPath, &entries, &skipped, &err), qPrintable(err));
        QCOMPARE(skipped, 1);
        QCOMPARE(entries.size(), 2);
        QCOMPARE(entries[0].description, QString("Party Gold"));
        QCOMPARE(entries[0].addressExpr, QString("Game.exe+1A2B0"));
        // CE stores offsets bottom-to-top (28, 10) -> forward order must be (0x10, 0x28).
        QCOMPARE(entries[0].offsets.size(), 2);
        QCOMPARE(entries[0].offsets[0], static_cast<qint64>(0x10));
        QCOMPARE(entries[0].offsets[1], static_cast<qint64>(0x28));
        QCOMPARE(entries[1].type, mem::ValueType::StringUtf16);
        QCOMPARE(entries[1].stringLength, 16);

        // Export .CT round-trip preserves reversed offset order
        const QString outCt = dir.filePath("exported.CT");
        QVERIFY2(mem::exportCheatTableCt(outCt, entries, &err), qPrintable(err));
        QVector<mem::CheatEntry> roundTrip;
        QVERIFY2(mem::importCheatTableCt(outCt, &roundTrip, &skipped, &err), qPrintable(err));
        QCOMPARE(roundTrip.size(), 2);
        QCOMPARE(roundTrip[0].offsets, entries[0].offsets);

        // Per-game persistence isolation via MemoryScanner
        MemoryScanner scanner;
        scanner.setGameContext("game-a", dir.path(), {}, "native", 0);
        QVERIFY(scanner.importTableFromFile(ctPath));
        QCOMPARE(scanner.cheatCount(), 2);
        QVERIFY(QFileInfo::exists(dir.path() + "/cheats/game-a.json"));

        scanner.setGameContext("game-b", dir.path(), {}, "native", 0);
        QCOMPARE(scanner.cheatCount(), 0);
        scanner.setGameContext("game-a", dir.path(), {}, "native", 0);
        QCOMPARE(scanner.cheatCount(), 2);
    }

    void folderScanContinuousSelectionDuplicatesAndAutoPrune() {
        QTemporaryDir cfg;
        QTemporaryDir parentDir;
        const QString parent = parentDir.path();

        // 1. Ren'Py native (with BOTH .sh Linux runtime and Windows .exe)
        const QString renNat = parent + "/RenNative";
        QVERIFY(QDir().mkpath(renNat + "/renpy"));
        QVERIFY(QDir().mkpath(renNat + "/game"));
        QVERIFY(QDir().mkpath(renNat + "/lib/py3-linux-x86_64"));
        const QString renSh = renNat + "/RenNative.sh";
        QVERIFY(writeTextFile(renSh, "#!/bin/sh\n"));
        QVERIFY(QFile::setPermissions(renSh, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        const QString renElf = renNat + "/lib/py3-linux-x86_64/RenNative";
        QVERIFY(writeTextFile(renElf, "\x7f""ELF"));
        QVERIFY(QFile::setPermissions(renElf, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner));
        makeExe(renNat, "RenNative.exe");

        // 2. RPG Maker MV
        const QString rmMv = parent + "/RpgMV";
        QVERIFY(QDir().mkpath(rmMv + "/www/js"));
        QVERIFY(writeTextFile(rmMv + "/www/index.html", "<html></html>"));
        QVERIFY(writeTextFile(rmMv + "/www/js/rpg_core.js", "// mv"));
        makeExe(rmMv, "Game.exe");

        // 3. RPG Maker VX Ace (single Game.exe -> Proton)
        const QString rmAce = parent + "/RpgVXAce";
        QVERIFY(QDir().mkpath(rmAce + "/Data"));
        QVERIFY(writeTextFile(rmAce + "/Game.ini", "[Game]\n"));
        QVERIFY(writeTextFile(rmAce + "/Data/System.rvdata2", "rv2"));
        const QString aceExe = makeExe(rmAce, "Game.exe");

        // 4. Two multi-exe Proton folders (Alpha & Beta)
        const QString alpha = parent + "/Alpha";
        QVERIFY(QDir().mkpath(alpha));
        const QString alphaMain = makeExe(alpha, "Alpha.exe");
        makeExe(alpha, "Config.exe");

        const QString beta = parent + "/Beta";
        QVERIFY(QDir().mkpath(beta));
        const QString betaEn = makeExe(beta, "Beta_en.exe");
        const QString betaJp = makeExe(beta, "Beta_jp.exe");

        // 5. Already imported game + legacy duplicate + deleted folder entry
        const QString alreadyDir = parent + "/Already";
        QVERIFY(QDir().mkpath(alreadyDir));
        const QString alreadyExe = makeExe(alreadyDir, "Already.exe");

        FakeFilePicker picker;
        Backend backend(QString(), cfg.path(), &picker);
        QVERIFY(addGameViaBackend(backend, "Already", alreadyExe, "proton"));
        const QString alreadyGid = backend.selectedGid();

        // Inject a legacy duplicate and a removed folder game directly into games.json
        const QString gamesPath = backend.gamesJsonPath();
        {
            QJsonObject root = QJsonDocument::fromJson(readTextFile(gamesPath)).object();
            QJsonObject games = root.value("games").toObject();
            QJsonObject dup = games.value(alreadyGid).toObject();
            dup.insert("name", "Already Dup");
            games.insert("already-dup", dup);
            QJsonObject gone;
            gone.insert("name", "Deleted Game");
            gone.insert("runner", "proton");
            gone.insert("path", parent + "/GoneFolder/Game.exe");
            gone.insert("variant", "L");
            games.insert("deleted-game", gone);
            root.insert("games", games);
            QVERIFY(writeTextFile(gamesPath, QJsonDocument(root).toJson()));
        }
        backend.reloadFromDisk();
        QCOMPARE(backend.totalGameCount(), 3);

        // Scan parent folder
        backend.scanParentFolder(parent);
        QTRY_COMPARE_WITH_TIMEOUT(backend.folderScan().value("phase").toString(), QString("selecting"), 5000);
        QCOMPARE(backend.folderScan().value("pendingCount").toInt(), 2);
        QCOMPARE(backend.folderScan().value("currentIndex").toInt(), 0);
        QCOMPARE(backend.folderScan().value("currentItem").toMap().value("folder_name").toString(), QString("Alpha"));

        // Continuous step 1 -> step 2
        backend.selectScanCandidate(alphaMain);
        QCOMPARE(backend.folderScan().value("phase").toString(), QString("selecting"));
        QCOMPARE(backend.folderScan().value("currentIndex").toInt(), 1);
        QCOMPARE(backend.folderScan().value("currentItem").toMap().value("folder_name").toString(), QString("Beta"));

        // Select Beta_jp, then step back and switch to Beta_en
        backend.selectScanCandidate(betaJp);
        QCOMPARE(backend.folderScan().value("phase").toString(), QString("review"));
        backend.previousScanCandidate();
        QCOMPARE(backend.folderScan().value("phase").toString(), QString("selecting"));
        QCOMPARE(backend.folderScan().value("currentIndex").toInt(), 1);
        backend.selectScanCandidate(betaEn);
        QCOMPARE(backend.folderScan().value("phase").toString(), QString("review"));
        QCOMPARE(backend.folderScan().value("resolvedItems").toList().size(), 5);
        QCOMPARE(backend.folderScan().value("removedItems").toList().size(), 1);
        QCOMPARE(backend.folderScan().value("duplicateItems").toList().size(), 1);

        // Commit scan
        QVERIFY(backend.commitFolderScan());
        // Already(1) + RenNative + RpgMV + RpgVXAce + Alpha + Beta = 6 (dup & deleted removed)
        QCOMPARE(backend.totalGameCount(), 6);
        const QJsonObject finalGames = QJsonDocument::fromJson(readTextFile(gamesPath)).object().value("games").toObject();
        QVERIFY(!finalGames.contains("already-dup"));
        QVERIFY(!finalGames.contains("deleted-game"));
        QVERIFY(finalGames.contains(alreadyGid));

        // Verify runners and targets
        QHash<QString, QJsonObject> byName;
        for (auto it = finalGames.constBegin(); it != finalGames.constEnd(); ++it)
            byName.insert(it.value().toObject().value("name").toString(), it.value().toObject());
        QCOMPARE(byName["RenNative"].value("runner").toString(), QString("native"));
        QCOMPARE(byName["RenNative"].value("path").toString(), renSh);
        QCOMPARE(byName["RpgMV"].value("runner").toString(), QString("rpgmaker"));
        QCOMPARE(byName["RpgMV"].value("path").toString(), rmMv);
        QCOMPARE(byName["RpgVXAce"].value("runner").toString(), QString("proton"));
        QCOMPARE(byName["RpgVXAce"].value("path").toString(), aceExe);
        QCOMPARE(byName["Alpha"].value("runner").toString(), QString("proton"));
        QCOMPARE(byName["Alpha"].value("path").toString(), alphaMain);
        QCOMPARE(byName["Beta"].value("runner").toString(), QString("proton"));
        QCOMPARE(byName["Beta"].value("path").toString(), betaEn);

        // Deleting ONLY an executable inside an existing folder must NOT auto-prune it.
        QVERIFY(QFile::remove(aceExe));
        QCOMPARE(backend.pruneRemovedGameFolders(true), 0);
        QCOMPARE(backend.totalGameCount(), 6);

        // Deleting the ENTIRE game folder triggers live automatic removal via watcher!
        QVERIFY(QDir(beta).removeRecursively());
        QTRY_COMPARE_WITH_TIMEOUT(backend.totalGameCount(), 5, 3000);
        const QJsonObject afterDel = QJsonDocument::fromJson(readTextFile(gamesPath)).object().value("games").toObject();
        bool betaFound = false;
        for (auto it = afterDel.constBegin(); it != afterDel.constEnd(); ++it) {
            if (it.value().toObject().value("name").toString() == "Beta")
                betaFound = true;
        }
        QVERIFY(!betaFound);

        // Startup pruning when folder is deleted while Backend is closed.
        QVERIFY(QDir(alpha).removeRecursively());
        Backend restarted(QString(), cfg.path(), &picker);
        QCOMPARE(restarted.totalGameCount(), 4);
    }

    void folderScanDialogFitsNarrowWindow() {
        QTemporaryDir dir;
        QTemporaryDir parentDir;
        const QString multi = parentDir.path() + "/MultiGame";
        QVERIFY(QDir().mkpath(multi));
        makeExe(multi, "MultiGame.exe");
        makeExe(multi, "Config.exe");

        const QString langFile = dir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(dir.path());
        Translator translator(langFile);
        FakeFilePicker picker;
        Backend backend(QString(), dir.path() + "/cfg", &picker);
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        QList<QQmlError> qmlWarnings;
        QObject::connect(&engine, &QQmlEngine::warnings, [&](const QList<QQmlError> &warnings) {
            qmlWarnings.append(warnings);
        });
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        win->resize(680, 500);
        QTest::qWait(80);

        backend.scanParentFolder(parentDir.path());
        QTRY_COMPARE_WITH_TIMEOUT(backend.folderScan().value("phase").toString(), QString("selecting"), 5000);
        QObject *dlg = win->findChild<QObject *>("folderScanDialog");
        QVERIFY(dlg != nullptr);
        QTRY_VERIFY_WITH_TIMEOUT(dlg->property("visible").toBool(), 2000);
        QTest::qWait(100);
        const double x = dlg->property("x").toDouble();
        const double y = dlg->property("y").toDouble();
        const double w = dlg->property("width").toDouble();
        const double h = dlg->property("height").toDouble();
        QVERIFY(x >= -1.0 && y >= -1.0);
        QVERIFY(x + w <= win->width() + 1.0);
        QVERIFY(y + h <= win->height() + 1.0);
        QVERIFY2(qmlWarnings.isEmpty(), qPrintable(qmlWarnings.isEmpty() ? "" : qmlWarnings.first().toString()));
    }

    void catalogOnlyArchiveAndLaunchGuard() {
        QTemporaryDir cfgDir;
        QVERIFY(cfgDir.isValid());
        Backend backend("", cfgDir.path());
        backend.resetAddDraft();
        backend.setAddDraftField("catalog_only", true);
        backend.setAddDraftField("name", "Catalog Only Title");
        backend.setAddDraftField("runner", "proton");
        QVERIFY(backend.commitAddGame());

        const QString gid = backend.selectedGid();
        QVERIFY(!gid.isEmpty());
        QCOMPARE(backend.selectedGame().value("pathMissing").toBool(), false);
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("archived").toString(), QString("1"));

        QVERIFY(backend.updateCatalogFields({
            {"user_status", "waiting_update"},
            {"dev_status", "ongoing"},
            {"rating", 5},
            {"favorite", true},
            {"installed_version", "v0.8"},
            {"latest_version", "v0.9"},
            {"developer", "Studio Alpha"},
            {"tags", QStringList{"Mystery", "mystery", "VN"}},
            {"notes", "Route 1 done."},
        }));
        QVERIFY(backend.addCatalogSource("f95zone", "https://f95zone.to/threads/sample.2013/", "Sample", "v0.9", "ongoing"));
        QVERIFY(backend.selectedGame().value("catalog").toMap().value("update_available").toBool());
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("tags").toStringList().size(), 2);

        // Cannot unarchive without linking a valid local folder.
        QVERIFY(!backend.archiveSelectedGame(false, false));

        // Archived entry must refuse launch.
        backend.launchSelected("normal");
        QVERIFY(!backend.running());

        // Reload from disk and verify persistence.
        Backend reloaded("", cfgDir.path());
        reloaded.selectGame(gid);
        const QVariantMap cat = reloaded.selectedGame().value("catalog").toMap();
        QCOMPARE(cat.value("user_status").toString(), QString("waiting_update"));
        QCOMPARE(cat.value("rating").toInt(), 5);
        QCOMPARE(cat.value("notes").toString(), QString("Route 1 done."));
        QCOMPARE(cat.value("sources").toList().size(), 1);

        // Archiving an installed game with clearPath=false must sync sidebar counts and filter immediately.
        QTemporaryDir gameDir;
        QVERIFY(gameDir.isValid());
        const QString installedFolder = gameDir.path() + "/InstalledRPG";
        QVERIFY(QDir().mkpath(installedFolder));
        reloaded.resetAddDraft();
        reloaded.setAddDraftField("name", "Installed Game");
        reloaded.setAddDraftField("runner", "rpgmaker");
        reloaded.setAddDraftField("path", installedFolder);
        QVERIFY(reloaded.commitAddGame());
        QCOMPARE(reloaded.archivedCount(), 1);
        QVERIFY(reloaded.archiveSelectedGame(true, false));
        QCOMPARE(reloaded.archivedCount(), 2);
        reloaded.setAvailabilityFilter("installed");
        QCOMPARE(reloaded.gamesModel()->rowCount(), 0);
        reloaded.setAvailabilityFilter("archived");
        QCOMPARE(reloaded.gamesModel()->rowCount(), 2);
    }

    void catalogPrunePreservesDataAndUpscale() {
        QTemporaryDir cfgDir;
        QTemporaryDir gameRoot;
        QVERIFY(cfgDir.isValid() && gameRoot.isValid());
        const QString catFolder = gameRoot.path() + "/Cataloged";
        const QString plainFolder = gameRoot.path() + "/Plain";
        QVERIFY(QDir().mkpath(catFolder) && QDir().mkpath(plainFolder));

        QFile fGames(cfgDir.path() + "/games.json");
        QVERIFY(fGames.open(QIODevice::WriteOnly));
        QJsonObject games;
        QJsonObject catGame{
            {"name", "Cataloged Game"}, {"runner", "rpgmaker"}, {"path", catFolder},
            {"catalog", QJsonObject{{"archived", "0"}, {"user_status", "completed"}, {"rating", 4}, {"notes", "Great"}}},
        };
        QJsonObject plainGame{
            {"name", "Plain Game"}, {"runner", "rpgmaker"}, {"path", plainFolder},
        };
        games.insert("cataloged", catGame);
        games.insert("plain", plainGame);
        fGames.write(QJsonDocument(QJsonObject{{"games", games}}).toJson());
        fGames.close();

        QFile fUp(cfgDir.path() + "/upscale.json");
        QVERIFY(fUp.open(QIODevice::WriteOnly));
        fUp.write(QJsonDocument(QJsonObject{
            {"games", QJsonObject{
                {"cataloged", QJsonObject{{"filter", "cunny"}}},
                {"plain", QJsonObject{{"filter", "fsr"}}},
            }},
        }).toJson());
        fUp.close();

        // Remove both game folders on disk.
        QVERIFY(QDir(catFolder).removeRecursively());
        QVERIFY(QDir(plainFolder).removeRecursively());

        Backend backend("", cfgDir.path());
        backend.pruneRemovedGameFolders(true);

        // Cataloged game must be auto-archived (not deleted) with upscale preserved.
        backend.selectGame("cataloged");
        QCOMPARE(backend.selectedGame().value("gid").toString(), QString("cataloged"));
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("archived").toString(), QString("1"));
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("notes").toString(), QString("Great"));
        QCOMPARE(backend.selectedGame().value("pathMissing").toBool(), false);
        QFile fUpAfter(cfgDir.path() + "/upscale.json");
        QVERIFY(fUpAfter.open(QIODevice::ReadOnly));
        const QJsonObject upAfter = QJsonDocument::fromJson(fUpAfter.readAll()).object().value("games").toObject();
        QVERIFY(upAfter.contains("cataloged"));
        QVERIFY(!upAfter.contains("plain"));
    }

    void catalogFiltersSortAndQmlLoad() {
        QTemporaryDir cfgDir;
        QVERIFY(cfgDir.isValid());
        Backend backend("", cfgDir.path());
        backend.loadDemoData();

        QCOMPARE(backend.totalGameCount(), 4);
        QCOMPARE(backend.archivedCount(), 1);
        QCOMPARE(backend.installedCount(), 3);
        QCOMPARE(backend.updatesAvailableCount(), 1);

        backend.setAvailabilityFilter("archived");
        QCOMPARE(backend.gamesModel()->rowCount(), 1);
        QCOMPARE(backend.gamesModel()->data(backend.gamesModel()->index(0, 0), GameListModel::GidRole).toString(),
                 QString("crimson-manor"));

        backend.clearCatalogFilters();
        backend.setSearchQuery("RJ01014447");
        QCOMPARE(backend.gamesModel()->rowCount(), 1);
        backend.setSearchQuery("Atelier Snow");
        QCOMPARE(backend.gamesModel()->rowCount(), 1);

        backend.clearCatalogFilters();
        backend.setUpdatesOnly(true);
        QCOMPARE(backend.gamesModel()->rowCount(), 1);
        QCOMPARE(backend.gamesModel()->data(backend.gamesModel()->index(0, 0), GameListModel::GidRole).toString(),
                 QString("white-album-tale"));

        backend.clearCatalogFilters();
        backend.setSortBy("rating");
        QCOMPARE(backend.gamesModel()->data(backend.gamesModel()->index(0, 0), GameListModel::GidRole).toString(),
                 QString("white-album-tale"));

        // Verify tab 5 (CatalogPane) loads cleanly with zero QML warnings.
        Theme theme(cfgDir.path());
        Translator translator;
        translator.setLanguage("pt-BR");
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        QList<QQmlError> qmlWarnings;
        QObject::connect(&engine, &QQmlEngine::warnings, [&](const QList<QQmlError> &warnings) {
            qmlWarnings.append(warnings);
        });
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        backend.selectGame("white-album-tale");
        win->setProperty("activeTab", 5);
        QTest::qWait(150);
        QObject *catPane = win->findChild<QObject *>("catalogPane");
        QVERIFY2(catPane != nullptr, "CatalogPane did not load on tab 5");
        QTRY_VERIFY_WITH_TIMEOUT(catPane->property("tagsModel").toList().size() >= 1, 2000);
        QCOMPARE(catPane->property("sourcesModel").toList().size(), 2);
        QObject *checkUpdBtn = win->findChild<QObject *>("catalogCheckUpdatesBtn");
        QVERIFY(checkUpdBtn != nullptr);
        QVERIFY(checkUpdBtn->property("enabled").toBool());
        QVERIFY2(qmlWarnings.isEmpty(), qPrintable(qmlWarnings.isEmpty() ? "" : qmlWarnings.first().toString()));
    }

    void autoEnrichNewGamesSettingPersists() {
        QTemporaryDir cfgDir;
        QVERIFY(cfgDir.isValid());
        Backend backend("", cfgDir.path());
        QCOMPARE(backend.autoEnrichNewGames(), true);
        backend.setAutoEnrichNewGames(false);
        QCOMPARE(backend.autoEnrichNewGames(), false);
        Backend reloaded("", cfgDir.path());
        QCOMPARE(reloaded.autoEnrichNewGames(), false);
    }

    void catalogVersionParityAndIgnoreUpdate() {
        QTemporaryDir cfgDir;
        QVERIFY(cfgDir.isValid());
        Backend backend("", cfgDir.path());
        backend.resetAddDraft();
        backend.setAddDraftField("catalog_only", true);
        backend.setAddDraftField("name", "Heart Problems");
        backend.setAddDraftField("runner", "proton");
        QVERIFY(backend.commitAddGame());

        // False-positive version labels must not report update_available.
        backend.updateCatalogFields({{"installed_version", "Chapter10"}, {"latest_version", "Christmas Special"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);
        backend.updateCatalogFields({{"installed_version", "1.0"}, {"latest_version", "Ch. 8 v1.0 Super Gamer"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);
        backend.updateCatalogFields({{"installed_version", "Chapter_1"}, {"latest_version", "Ch.1"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);
        backend.updateCatalogFields({{"installed_version", "V0.5"}, {"latest_version", "v0.5 Alpha"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);
        backend.updateCatalogFields({{"installed_version", "3.6.5"}, {"latest_version", "Ch.3.6.5"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);

        // Real update flagged, dismissed via ignoreLatestUpdate without altering installed_version.
        backend.updateCatalogFields({{"installed_version", "v1.0"}, {"latest_version", "v1.1"}});
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), true);
        QVERIFY(backend.ignoreLatestUpdate());
        auto cat = backend.selectedGame().value("catalog").toMap();
        QCOMPARE(cat.value("installed_version").toString(), QString("v1.0"));
        QCOMPARE(cat.value("ignored_version").toString(), QString("v1.1"));
        QCOMPARE(cat.value("update_available").toBool(), false);

        // Newer release breaks through ignore; clearIgnoredUpdate restores flag.
        backend.updateCatalogField("latest_version", "v1.2");
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), true);
        backend.updateCatalogField("latest_version", "v1.1");
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), false);
        QVERIFY(backend.clearIgnoredUpdate());
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("update_available").toBool(), true);
    }

    void upgradeFlowInAddDialogAndFolderScan() {
        QTemporaryDir cfgDir;
        QTemporaryDir parentDir;
        QVERIFY(cfgDir.isValid());
        QVERIFY(parentDir.isValid());

        auto makeRpgMv = [&](const QString &folderName, const QString &title, bool withSave) {
            const QString root = parentDir.path() + "/" + folderName;
            QDir().mkpath(root + "/www/js");
            QDir().mkpath(root + "/www/data");
            writeTextFile(root + "/www/index.html", "<html></html>");
            writeTextFile(root + "/www/js/rpg_core.js", "// core");
            QJsonObject sys;
            sys.insert("gameTitle", title);
            writeTextFile(root + "/www/data/System.json", QJsonDocument(sys).toJson());
            if (withSave) {
                QDir().mkpath(root + "/www/save");
                writeTextFile(root + "/www/save/file1.rpgsave", "SAVE_V03");
            }
            return root;
        };

        const QString oldDir = makeRpgMv("Village Tale v0.3", "Village Tale", true);
        const QString newDir = makeRpgMv("Village Tale v0.4", "Village Tale", false);

        FakeFilePicker picker;
        Backend backend("", cfgDir.path(), &picker);
        backend.setAutoEnrichNewGames(false);
        backend.resetAddDraft();
        backend.setAddDraftField("name", "Village Tale");
        backend.setAddDraftField("runner", "rpgmaker");
        backend.setAddDraftField("path", oldDir);
        QVERIFY(backend.commitAddGame());
        const QString gid = backend.selectedGid();
        QVERIFY(backend.updateCatalogFields({
            {"user_status", "playing"},
            {"rating", 5},
            {"notes", "keep me"},
            {"installed_version", "0.3"},
        }));

        // 1. Add Game dialog detects v0.4 as upgrade of v0.3 and migrates save.
        backend.resetAddDraft();
        backend.inspectAddPath(newDir);
        QTRY_VERIFY_WITH_TIMEOUT(
            backend.addDraft().value("upgrade_match").toMap().value("matched").toBool(),
            5000);
        const QVariantMap upMatch = backend.addDraft().value("upgrade_match").toMap();
        QCOMPARE(upMatch.value("gid").toString(), gid);
        QCOMPARE(upMatch.value("relation").toString(), QString("upgrade"));
        QCOMPARE(upMatch.value("saves").toMap().value("total_files").toInt(), 1);
        QCOMPARE(backend.addDraft().value("apply_upgrade").toBool(), true);
        QCOMPARE(backend.addDraft().value("migrate_saves").toBool(), true);
        backend.setAddDraftField("remove_old_folder", false);

        QSignalSpy doneSpy(&backend, &Backend::addCompleted);
        backend.submitAddGame();
        QTRY_COMPARE_WITH_TIMEOUT(doneSpy.count(), 1, 6000);
        QCOMPARE(backend.totalGameCount(), 1);
        QCOMPARE(backend.selectedGid(), gid);
        QCOMPARE(backend.selectedGame().value("path").toString(), newDir);
        const QVariantMap catAfter = backend.selectedGame().value("catalog").toMap();
        QCOMPARE(catAfter.value("installed_version").toString(), QString("v0.4"));
        QCOMPARE(catAfter.value("user_status").toString(), QString("playing"));
        QCOMPARE(catAfter.value("rating").toInt(), 5);
        QCOMPARE(catAfter.value("notes").toString(), QString("keep me"));
        QCOMPARE(readTextFile(newDir + "/www/save/file1.rpgsave"), QByteArray("SAVE_V03"));

        // 2. Folder Scan detects an archived game's new version folder in upgrades.
        const QString v05Dir = makeRpgMv("Village Tale v0.5", "Village Tale", false);
        QVERIFY(backend.archiveSelectedGame(true, false));
        backend.scanParentFolder(parentDir.path());
        QTRY_COMPARE_WITH_TIMEOUT(backend.folderScan().value("phase").toString(), QString("review"), 5000);
        const QVariantList upgrades = backend.folderScan().value("upgrades").toList();
        QVERIFY(!upgrades.isEmpty());
        bool foundV05 = false;
        for (const QVariant &uv : upgrades) {
            const QVariantMap um = uv.toMap();
            if (um.value("gid").toString() == gid && um.value("new_version").toString() == "v0.5") {
                foundV05 = true;
                break;
            }
        }
        QVERIFY2(foundV05, "scanParentFolder did not detect v0.5 upgrade for archived Village Tale");

        // Ensure QML loads cleanly with the new upgrade cards in Dialogs.qml and FolderScanDialog.qml.
        const QString langFile = cfgDir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        Theme theme(cfgDir.path());
        Translator translator(langFile);
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        auto *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "showFolderScan"));
        QObject *scanDlg = win->findChild<QObject *>("folderScanDialog");
        QVERIFY(scanDlg != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openAdd"));
        QObject *addDlg = win->findChild<QObject *>("addDialog");
        QVERIFY(addDlg != nullptr);
        QSignalSpy scanDoneSpy(&backend, &Backend::folderScanCompleted);
        backend.submitFolderScan();
        QTRY_COMPARE_WITH_TIMEOUT(scanDoneSpy.count(), 1, 6000);
        QCOMPARE(backend.selectedGame().value("path").toString(), v05Dir);
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("archived").toString(), QString("0"));
    }

    void gameListModelSingleMoveAndRpgSnapshotDedup() {
        // Single-row move emits rowsMoved without modelReset.
        GameListModel model;
        auto makeRow = [](const QString &gid, const QString &name) {
            GameRow r;
            r.gid = gid;
            r.name = name;
            r.nameLower = name.toLower();
            return r;
        };
        model.sync({makeRow("a", "A"), makeRow("b", "B"), makeRow("c", "C")});
        QSignalSpy moveSpy(&model, &QAbstractItemModel::rowsMoved);
        QSignalSpy resetSpy(&model, &QAbstractItemModel::modelReset);
        model.sync({makeRow("b", "B"), makeRow("c", "C"), makeRow("a", "A")});
        QCOMPARE(moveSpy.count(), 1);
        QCOMPARE(resetSpy.count(), 0);
        QCOMPARE(model.gidAt(0), QString("b"));
        QCOMPARE(model.gidAt(2), QString("a"));

        // Identical second RpgEditorServer snapshot emits zero redundant notify signals.
        EnvGuard tokenGuard("MIGAKI_LIVE_EDITOR_TOKEN");
        tokenGuard.set("test-token-dedup-1234567890");
        RpgEditorServer server;
        QVERIFY(server.start(0));
        QTcpSocket client;
        client.connectToHost(QHostAddress::LocalHost, static_cast<quint16>(server.port()));
        QVERIFY(client.waitForConnected(2000));
        client.write(
            "GET /?token=test-token-dedup-1234567890 HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n");
        client.flush();
        QTRY_VERIFY_WITH_TIMEOUT(server.connected(), 2000);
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
            const unsigned char mask[4] = {0x11, 0x22, 0x33, 0x44};
            frame.append(reinterpret_cast<const char *>(mask), 4);
            for (qsizetype i = 0; i < payload.size(); ++i)
                frame.append(static_cast<char>(static_cast<unsigned char>(payload[i]) ^ mask[i & 3]));
            return frame;
        };
        const QByteArray snap = R"({"type":"snapshot","ready":true,"engine":"MZ","gameTitle":"T","inBattle":false,"gold":50,"mapId":1,"mapName":"Town","playerX":2,"playerY":3,"party":[{"id":1,"name":"Hero"}],"enemies":[],"cheats":{"godMode":false}})";
        client.write(makeMasked(snap));
        client.flush();
        QTRY_COMPARE_WITH_TIMEOUT(server.gold(), 50, 2000);
        QSignalSpy snapSpy(&server, &RpgEditorServer::snapshotChanged);
        QSignalSpy partySpy(&server, &RpgEditorServer::partyChanged);
        QSignalSpy enemiesSpy(&server, &RpgEditorServer::enemiesChanged);
        QSignalSpy cheatsSpy(&server, &RpgEditorServer::cheatsChanged);
        client.write(makeMasked(snap));
        client.flush();
        QTest::qWait(80);
        QCOMPARE(snapSpy.count(), 0);
        QCOMPARE(partySpy.count(), 0);
        QCOMPARE(enemiesSpy.count(), 0);
        QCOMPARE(cheatsSpy.count(), 0);
    }

    void removeAndArchiveDialogFlows() {
        QTemporaryDir cfgDir;
        QTemporaryDir gameRoot;
        QTemporaryDir xdgData;
        QVERIFY(cfgDir.isValid() && gameRoot.isValid() && xdgData.isValid());
        EnvGuard xdgGuard("XDG_DATA_HOME");
        xdgGuard.set(xdgData.path().toUtf8());
        // Force core's _freedesktop_trash_move fallback so we never touch the user's Trash.
        EnvGuard pathGuard("PATH");
        const QString origPath = qEnvironmentVariable("PATH");
        QTemporaryDir emptyBin;
        QVERIFY(emptyBin.isValid());
        const QString pyPath = QStandardPaths::findExecutable("python3");
        QVERIFY(!pyPath.isEmpty());
        QFile::link(pyPath, emptyBin.path() + "/python3");
        pathGuard.set(emptyBin.path().toUtf8());

        const QString folder1 = gameRoot.path() + "/AlphaRPG";
        const QString folder2 = gameRoot.path() + "/BetaRPG";
        const QString folder3 = gameRoot.path() + "/GammaRPG";
        for (const QString &f : {folder1, folder2, folder3}) {
            QVERIFY(QDir().mkpath(f));
            QVERIFY(writeTextFile(f + "/index.html", "<html></html>"));
        }

        const QString langFile = cfgDir.path() + "/language";
        QVERIFY(writeTextFile(langFile, "en\n"));
        FakeFilePicker picker;
        Backend backend("", cfgDir.path(), &picker);
        auto addRpg = [&](const QString &name, const QString &dir) {
            backend.resetAddDraft();
            backend.setAddDraftField("name", name);
            backend.setAddDraftField("runner", "rpgmaker");
            backend.setAddDraftField("path", dir);
            return backend.commitAddGame();
        };
        QVERIFY(addRpg("Alpha", folder1));
        const QString gid1 = backend.selectedGid();
        QVERIFY(addRpg("Beta", folder2));
        const QString gid2 = backend.selectedGid();
        QVERIFY(addRpg("Gamma", folder3));
        const QString gid3 = backend.selectedGid();

        Theme theme(cfgDir.path());
        Translator translator(langFile);
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty("translator", &translator);
        engine.rootContext()->setContextProperty("theme", &theme);
        engine.rootContext()->setContextProperty("backend", &backend);
        engine.load(QUrl("qrc:/Main.qml"));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        auto *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);

        // 1. Installed game Remove dialog: no separate Archive button; Remove archives and keeps files.
        backend.selectGame(gid1);
        QVERIFY(backend.selectedGame().value("hasLocalFolder").toBool());
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openDeleteConfirm"));
        QObject *delDlg = win->findChild<QObject *>("deleteDialog");
        QVERIFY(delDlg != nullptr);
        QTRY_VERIFY(delDlg->property("visible").toBool());
        QVERIFY(win->findChild<QQuickItem *>("deleteArchiveButton") == nullptr);
        auto *delConfirm = win->findChild<QQuickItem *>("deleteConfirmButton");
        auto *delWithFiles = win->findChild<QQuickItem *>("deleteWithFilesButton");
        QVERIFY(delConfirm != nullptr && delWithFiles != nullptr);
        QVERIFY(delWithFiles->isVisible());
        QCOMPARE(delConfirm->property("text").toString(), QString("Remove"));
        QVERIFY(QMetaObject::invokeMethod(delConfirm, "clicked"));
        QTRY_VERIFY(!delDlg->property("visible").toBool());
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("archived").toString(), QString("1"));
        QVERIFY(QDir(folder1).exists());

        // 2. Archived game Remove dialog: Remove Permanently deletes the library entry.
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openDeleteConfirm"));
        QTRY_VERIFY(delDlg->property("visible").toBool());
        QCOMPARE(delConfirm->property("text").toString(), QString("Remove Permanently"));
        QVERIFY(QMetaObject::invokeMethod(delConfirm, "clicked"));
        QTRY_VERIFY(!delDlg->property("visible").toBool());
        QVERIFY(backend.selectedGid() != gid1);

        // 3. Remove & Trash Files on installed game moves folder to Trash and archives with cleared path.
        backend.selectGame(gid2);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openDeleteConfirm"));
        QTRY_VERIFY(delDlg->property("visible").toBool());
        QVERIFY(QMetaObject::invokeMethod(delWithFiles, "clicked"));
        QTRY_VERIFY_WITH_TIMEOUT(!QDir(folder2).exists(), 5000);
        QTRY_COMPARE_WITH_TIMEOUT(
            backend.selectedGame().value("catalog").toMap().value("archived").toString(),
            QString("1"), 5000);
        QCOMPARE(backend.selectedGame().value("path").toString(), QString());

        // 4. Archive dialog (CatalogPane prompt when files exist): Archive & Trash Files works.
        backend.selectGame(gid3);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openArchiveConfirm"));
        QObject *archDlg = win->findChild<QObject *>("archiveDialog");
        QVERIFY(archDlg != nullptr);
        QTRY_VERIFY(archDlg->property("visible").toBool());
        auto *archKeep = win->findChild<QQuickItem *>("archiveKeepFilesButton");
        auto *archTrash = win->findChild<QQuickItem *>("archiveTrashFilesButton");
        QVERIFY(archKeep != nullptr && archTrash != nullptr);
        QVERIFY(QMetaObject::invokeMethod(archTrash, "clicked"));
        QTRY_VERIFY_WITH_TIMEOUT(!QDir(folder3).exists(), 5000);
        QTRY_COMPARE_WITH_TIMEOUT(
            backend.selectedGame().value("catalog").toMap().value("archived").toString(),
            QString("1"), 5000);
        QCOMPARE(backend.selectedGame().value("path").toString(), QString());
        QVERIFY(QDir(xdgData.path() + "/Trash/files").exists());
        Q_UNUSED(origPath);
    }

    void catalogCoverFitNarrowTilingAndUpdateDialog() {
        QTemporaryDir cfgDir, gameDir, installDir;
        QVERIFY(cfgDir.isValid() && gameDir.isValid() && installDir.isValid());
        const QString exe = gameDir.path() + "/Game.exe";
        QVERIFY(writeTextFile(exe, QByteArray("MZ") + QByteArray(64, '\0')));
        // Create a wide 3:1 banner cover image.
        QImage banner(600, 200, QImage::Format_RGB32);
        banner.fill(Qt::darkBlue);
        const QString coverPath = cfgDir.path() + "/banner.png";
        QVERIFY(banner.save(coverPath));

        const QString gid = QStringLiteral("banner-game");
        QJsonObject entry{
            {"name", "Banner Game"}, {"runner", "proton"}, {"path", exe},
            {"variant", "L"}, {"shaders", "1"}, {"upscale", "0"}, {"fps", "off"},
            {"catalog", QJsonObject{
                {"installed_version", "1.0"}, {"latest_version", "2.0"},
                {"cover", coverPath}, {"archived", "0"},
                {"sources", QJsonArray{QJsonObject{
                    {"provider", "f95zone"}, {"id", "68318"},
                    {"url", "https://f95zone.to/threads/68318/"},
                    {"title", "Banner Game"}
                }}}
            }}
        };
        QJsonObject doc{{"games", QJsonObject{{gid, entry}}}};
        QVERIFY(writeTextFile(cfgDir.path() + "/games.json", QJsonDocument(doc).toJson()));
        QVERIFY(writeTextFile(cfgDir.path() + "/language", "en\n"));

        FakeFilePicker picker;
        Backend backend("", cfgDir.path(), &picker);
        Theme theme(cfgDir.path());
        Translator translator;
        QQmlApplicationEngine engine;
        engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        engine.rootContext()->setContextProperty(QStringLiteral("backend"), &backend);
        engine.rootContext()->setContextProperty(QStringLiteral("theme"), &theme);
        engine.rootContext()->setContextProperty(QStringLiteral("translator"), &translator);
        engine.load(QUrl(QStringLiteral("qrc:/Main.qml")));
        QVERIFY(!engine.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
        QVERIFY(win != nullptr);

        // Resize to 50% tiling width on a 1440p monitor (~720x800).
        win->resize(720, 800);
        win->show();
        backend.selectGame(gid);
        win->setProperty("activeTab", 5);
        QObject *catPane = nullptr;
        QTRY_VERIFY((catPane = win->findChild<QObject *>("catalogPane")) != nullptr);
        QTest::qWait(100);

        // Cover must use PreserveAspectFit (enum value 1, never cropped) and adapt to banner aspect ratio.
        auto *coverImg = win->findChild<QQuickItem *>("catalogCoverImage");
        auto *coverFrame = win->findChild<QQuickItem *>("catalogCoverFrame");
        QVERIFY(coverImg != nullptr);
        QVERIFY(coverFrame != nullptr);
        QCOMPARE(coverImg->property("fillMode").toInt(), 1);
        QTRY_COMPARE_WITH_TIMEOUT(coverImg->property("status").toInt(), 1, 3000);
        QTRY_VERIFY_WITH_TIMEOUT(coverFrame->width() > coverFrame->height(), 2000);

        // CatalogPane must switch to narrow (single-column) layout at 720px window width.
        auto *catPaneItem = qobject_cast<QQuickItem *>(catPane);
        QVERIFY(catPaneItem != nullptr);
        QVERIFY(catPane->property("narrow").toBool());

        // Verify key controls stay within CatalogPane horizontal bounds (no overflow in 50% tiling).
        for (const char *name : {"catalogCoverFrame", "catalogDevStatusCombo", "catalogUpdateBtn"}) {
            auto *ctrl = win->findChild<QQuickItem *>(QString::fromLatin1(name));
            QVERIFY2(ctrl != nullptr, name);
            const QPointF rightEdge = ctrl->mapToItem(catPaneItem, QPointF(ctrl->width(), 0.0));
            QVERIFY2(rightEdge.x() <= catPaneItem->width() + 1.0,
                     qPrintable(QString("%1 right edge %2 exceeds pane width %3")
                                    .arg(QString::fromLatin1(name))
                                    .arg(rightEdge.x())
                                    .arg(catPaneItem->width())));
        }

        // Verify install_dir setting persists cleanly.
        QVERIFY(backend.saveSetting("install_dir", installDir.path()));
        QCOMPARE(backend.settings().value("install_dir").toString(), installDir.path());

        // Open UpdateGameDialog and confirm it renders without crashing.
        QObject *dialogs = win->findChild<QObject *>("dialogs");
        QVERIFY(dialogs != nullptr);
        QVERIFY(QMetaObject::invokeMethod(dialogs, "openUpdateGame"));
        QObject *updDlg = win->findChild<QObject *>("updateGameDialog");
        QVERIFY(updDlg != nullptr);
        QTRY_VERIFY(updDlg->property("visible").toBool());
        QVERIFY(QMetaObject::invokeMethod(updDlg, "close"));
    }

    void persistentAutoInstallAndSmartMatching() {
        QTemporaryDir cfgDir, gameDir;
        QVERIFY(cfgDir.isValid() && gameDir.isValid());
        const QString exeA = gameDir.path() + "/SML.exe";
        const QString exeB = gameDir.path() + "/Alicia.exe";
        QVERIFY(writeTextFile(exeA, QByteArray("MZ") + QByteArray(64, '\0')));
        QVERIFY(writeTextFile(exeB, QByteArray("MZ") + QByteArray(64, '\0')));

        QJsonObject gameA{
            {"name", "Spooky Milk Life: Reborn"}, {"runner", "proton"}, {"path", exeA},
            {"variant", "L"}, {"shaders", "1"}, {"upscale", "0"}, {"fps", "off"},
            {"catalog", QJsonObject{{"installed_version", "0.0.5"}, {"latest_version", "0.0.6"}}}
        };
        QJsonObject gameB{
            {"name", "The Branded Mother Alicia"}, {"runner", "proton"}, {"path", exeB},
            {"variant", "L"}, {"shaders", "1"}, {"upscale", "0"}, {"fps", "off"},
            {"catalog", QJsonObject{
                {"installed_version", "1.0"}, {"latest_version", "1.1"},
                {"sources", QJsonArray{QJsonObject{{"provider", "dlsite"}, {"id", "RJ01355493"}}}}
            }}
        };
        QJsonObject doc{{"games", QJsonObject{{"sml", gameA}, {"alicia", gameB}}}};
        QVERIFY(writeTextFile(cfgDir.path() + "/games.json", QJsonDocument(doc).toJson()));
        QVERIFY(writeTextFile(cfgDir.path() + "/language", "en\n"));

        FakeFilePicker picker;
        Backend backend("", cfgDir.path(), &picker);

        // Smart matching: acronym + DLsite code + negative case.
        QVERIFY(backend.scoreArchiveForGame("SML_0.0.6.zip", "sml"));
        QVERIFY(backend.scoreArchiveForGame("Spooky_Milk_Life_0.0.6.7z", "sml"));
        QVERIFY(!backend.scoreArchiveForGame("RJ01355493-The_Branded_Mother_Alicia.7z", "sml"));
        QVERIFY(backend.scoreArchiveForGame("RJ01355493-Game.7z", "alicia"));

        // Arm auto-install on Game A; switching dialog to Game B keeps Game A armed.
        backend.prepareGameUpdate("sml");
        backend.armCascadeAutoInstall("dl-123", QVariantMap{{"gid", "sml"}, {"installDir", gameDir.path()}});
        QCOMPARE(backend.updateJobsState().value("activeCount").toInt(), 1);
        QCOMPARE(backend.firstBusyUpdateGid(), QString("sml"));

        backend.prepareGameUpdate("alicia");
        QCOMPARE(backend.updateJobsState().value("activeCount").toInt(), 1);
        QCOMPARE(backend.firstBusyUpdateGid(), QString("sml"));

        // Duplicate claim by Game B on same cascadeId must be refused.
        backend.armCascadeAutoInstall("dl-123", QVariantMap{{"gid", "alicia"}, {"installDir", gameDir.path()}});
        QCOMPARE(backend.updateJobsState().value("pendingWatches").toList().size(), 1);
        QCOMPARE(backend.updateJobsState().value("pendingWatches").toList().first().toMap().value("gid").toString(), QString("sml"));

        // Refreshing Cascade downloads must NOT emit updateF95StateChanged (zero cross-section teardown).
        QSignalSpy f95Spy(&backend, &Backend::updateF95StateChanged);
        backend.refreshCascadeDownloads();
        QTest::qWait(80);
        QCOMPARE(f95Spy.count(), 0);

        // Disarm clears watch cleanly.
        backend.disarmCascadeAutoInstall("sml");
        QCOMPARE(backend.updateJobsState().value("activeCount").toInt(), 0);
    }

    void e1E4E6LaunchFiltersAndBatchEdit() {
        QTemporaryDir dir;
        QVERIFY(dir.isValid());
        const QString gameA = dir.path() + "/GameA.exe";
        const QString gameB = dir.path() + "/GameB.sh";
        QFile fa(gameA); QVERIFY(fa.open(QIODevice::WriteOnly)); fa.write("MZ"); fa.close();
        QFile fb(gameB); QVERIFY(fb.open(QIODevice::WriteOnly)); fb.write("#!/bin/sh\n"); fb.close();

        QJsonObject games;
        QJsonObject gA;
        gA.insert("name", "Alpha");
        gA.insert("runner", "proton");
        gA.insert("path", gameA);
        gA.insert("variant", "L");
        gA.insert("shaders", "1");
        gA.insert("upscale", "0");
        gA.insert("fps", "off");
        QJsonObject catA;
        catA.insert("tags", QJsonArray{"VN", "Mystery"});
        catA.insert("sources", QJsonArray{QJsonObject{
            {"provider", "dlsite"},
            {"id", "RJ123456"},
            {"extra", QJsonObject{{"last_seen_update_date", "2026-01-01"}, {"latest_update_date", "2026-12-01"}}},
        }});
        gA.insert("catalog", catA);
        games.insert("alpha", gA);

        QJsonObject gB;
        gB.insert("name", "Beta");
        gB.insert("runner", "native");
        gB.insert("path", gameB);
        gB.insert("variant", "M");
        gB.insert("shaders", "1");
        gB.insert("upscale", "0");
        gB.insert("fps", "off");
        QJsonObject catB;
        catB.insert("tags", QJsonArray{"RPG"});
        gB.insert("catalog", catB);
        games.insert("beta", gB);

        QFile gf(dir.path() + "/games.json");
        QVERIFY(gf.open(QIODevice::WriteOnly));
        gf.write(QJsonDocument(QJsonObject{{"games", games}}).toJson());
        gf.close();

        Backend backend(QString(), dir.path());
        backend.selectGame("alpha");

        // E1: invalid launch_env / launch_args rejected without corrupting saved value.
        QVERIFY(backend.updateField("launch_env", "FOO=bar\n"));
        QVERIFY(!backend.updateField("launch_env", "NOT_A_PAIR"));
        QCOMPARE(backend.selectedGame().value("launch_env").toString(), QString("FOO=bar\n"));
        QVERIFY(!backend.updateField("launch_args", "\"unclosed"));
        QVERIFY(backend.setGamescopeArgs("--force-grab-cursor -W 1920"));
        QVERIFY(backend.setForceGrabCursor(false));
        QVERIFY(!backend.selectedGame().value("gamescope_args").toString().contains("--force-grab-cursor"));
        QVERIFY(backend.selectedGame().value("gamescope_args").toString().contains("-W 1920"));

        // E4: DLsite date update flag + runner/tag filters + activeFilterCount + clearCatalogFilters.
        QCOMPARE(backend.updatesAvailableCount(), 1);
        // R4 #1: dual-provider (semantic version already up-to-date + newer DLsite date) must ignore dlsite-date:<iso>.
        QVERIFY(backend.updateCatalogFields(QVariantMap{{"installed_version", "1.0"}, {"latest_version", "1.0"}}));
        QCOMPARE(backend.updatesAvailableCount(), 1);
        QVERIFY(backend.ignoreLatestUpdate());
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("ignored_version").toString(),
                 QString("dlsite-date:2026-12-01"));
        QCOMPARE(backend.updatesAvailableCount(), 0);
        QVERIFY(backend.clearIgnoredUpdate());
        QCOMPARE(backend.updatesAvailableCount(), 1);
        // F6: simultaneous semantic + DLsite date updates ignored in one click and restored on clear.
        QVERIFY(backend.updateCatalogFields(QVariantMap{{"installed_version", "1.0"}, {"latest_version", "2.0"}}));
        QCOMPARE(backend.updatesAvailableCount(), 1);
        QVERIFY(backend.ignoreLatestUpdate());
        QCOMPARE(backend.updatesAvailableCount(), 0);
        QVERIFY(backend.clearIgnoredUpdate());
        QCOMPARE(backend.updatesAvailableCount(), 1);
        // R5 #1: new DLsite date arriving AFTER semantic version is already ignored must not ping-pong.
        QVERIFY(backend.updateCatalogFields(QVariantMap{{"ignored_version", "2.0"}}));
        QCOMPARE(backend.updatesAvailableCount(), 1);
        QVERIFY(backend.ignoreLatestUpdate());
        QCOMPARE(backend.selectedGame().value("catalog").toMap().value("ignored_version").toString(), QString("2.0"));
        QCOMPARE(backend.updatesAvailableCount(), 0);
        QVERIFY(backend.clearIgnoredUpdate());
        // Restore semantic match so following tests match original setup.
        QVERIFY(backend.updateCatalogFields(QVariantMap{{"installed_version", "1.0"}, {"latest_version", "1.0"}}));

        // F4: changing prefix_mode on Runner Tools tab refreshes prefix info and saves.
        backend.setActiveTab(1);
        QSignalSpy prefixSpy(&backend, &Backend::prefixChanged);
        QSignalSpy savesSpy(&backend, &Backend::savesChanged);
        QVERIFY(backend.updateField("prefix_mode", "game"));
        QVERIFY(prefixSpy.count() >= 1);
        QVERIFY(savesSpy.count() >= 1);
        backend.setActiveTab(0);
        backend.setRunnerFilter("native");
        QCOMPARE(backend.gamesModel()->rowCount(), 1);
        QCOMPARE(backend.activeFilterCount(), 1);
        backend.setRunnerFilter("all");
        backend.setTagFilter("vn");
        QCOMPARE(backend.gamesModel()->rowCount(), 1);
        QCOMPARE(backend.gamesModel()->data(backend.gamesModel()->index(0, 0), Qt::UserRole + 1).toString(), QString("alpha"));
        backend.clearCatalogFilters();
        QCOMPARE(backend.activeFilterCount(), 0);
        QCOMPARE(backend.gamesModel()->rowCount(), 2);

        // E6: batch edit applies partial update and archives without deleting game files.
        backend.setBatchMode(true);
        backend.selectAllFiltered();
        QCOMPARE(backend.batchSelectedCount(), 2);
        // R3 #7: reject invalid allowlisted values without mutating stored entries.
        QVERIFY(!backend.applyBatchUpdate(QVariantMap{{"user_status", "invalid_status"}}));
        QVERIFY(!backend.applyBatchUpdate(QVariantMap{{"variant", "INVALID_VAR"}}));
        QVERIFY(!backend.applyBatchUpdate(QVariantMap{{"fps", "99999"}}));
        QCOMPARE(backend.batchSelectedCount(), 2);
        QVERIFY(backend.applyBatchUpdate(QVariantMap{
            {"user_status", "backlog"},
            {"add_tag", "Curated"},
            {"fps", "60"},
            {"archive", true},
        }));
        QCOMPARE(backend.batchMode(), false);
        QCOMPARE(backend.archivedCount(), 2);
        QVERIFY(QFileInfo::exists(gameA));
        QVERIFY(QFileInfo::exists(gameB));
        backend.selectGame("beta");
        QCOMPARE(backend.selectedGame().value("fps").toString(), QString("60"));
        QCOMPARE(backend.selectedGame().value("variant").toString(), QString("M")); // untouched

        // R3 #1: switching games clears saves/prefix/shortcut state and busy flags.
        backend.selectGame("alpha");
        backend.refreshSaves();
        backend.refreshPrefixInfo();
        backend.refreshDesktopShortcutStatus();
        backend.selectGame("beta");
        QVERIFY(backend.savesState().isEmpty());
        QVERIFY(backend.prefixInfo().isEmpty());
        QVERIFY(!backend.desktopShortcutExists());
        QVERIFY(!backend.savesBusy());
        QVERIFY(!backend.prefixBusy());
    }

    void r3PluralI18nBatchDialogAndNarrowOverflow() {
        QTemporaryDir cfg;
        QVERIFY(cfg.isValid());
        const QString langFile = cfg.path() + "/language";
        QVERIFY(writeTextFile(langFile, "pt-BR\n"));
        Translator translator(langFile);
        QCOMPARE(translator.translate("", "%Ln selected", nullptr, 1), QString("%Ln selecionado"));
        QCOMPARE(translator.translate("", "%Ln selected", nullptr, 3), QString("%Ln selecionados"));
        QCOMPARE(translator.translate("", "%Ln update(s) found.", nullptr, 1), QString("%Ln atualização encontrada."));
        QCOMPARE(translator.translate("", "%Ln update(s) found.", nullptr, 2), QString("%Ln atualizações encontradas."));
        QCOMPARE(translator.translate("", "Apply to %Ln game(s)", nullptr, 1), QString("Aplicar a %Ln jogo"));
        QCOMPARE(translator.translate("", "Apply to %Ln game(s)", nullptr, 4), QString("Aplicar a %Ln jogos"));
        QCOMPARE(translator.translate("", "Exported %Ln game(s).", nullptr, 1), QString("%Ln jogo exportado."));
        QCOMPARE(translator.translate("", "Updated %Ln game(s).", nullptr, 2), QString("%Ln jogos atualizados."));
        translator.setLanguage("en");
        QCOMPARE(translator.translate("", "%Ln update(s) found.", nullptr, 1), QString("%Ln update found."));
        QCOMPARE(translator.translate("", "%Ln update(s) found.", nullptr, 2), QString("%Ln updates found."));
        QCOMPARE(translator.translate("", "Apply to %Ln game(s)", nullptr, 1), QString("Apply to %Ln game"));
        QCOMPARE(translator.translate("", "Apply to %Ln game(s)", nullptr, 2), QString("Apply to %Ln games"));

        // Verify BatchEditDialog resets combo indices and omits variant when shaders are off.
        Backend demo("", cfg.path(), nullptr, nullptr, /*demoMode=*/true);
        demo.loadDemoData();
        Theme theme(cfg.path());
        QCoreApplication::installTranslator(&translator);
        TranslatorRemover remover;
        remover.translator = &translator;

        {
            QQmlApplicationEngine eng;
            eng.rootContext()->setContextProperty("translator", &translator);
            eng.rootContext()->setContextProperty("theme", &theme);
            eng.rootContext()->setContextProperty("backend", &demo);
            eng.loadData(QByteArrayLiteral(
                "import QtQuick\nimport QtQuick.Controls\nimport \"qrc:/\"\n"
                "ApplicationWindow { width: 800; height: 600; visible: false; BatchEditDialog { id: dlg } }"));
            QVERIFY(!eng.rootObjects().isEmpty());
            auto *dlg = eng.rootObjects().constFirst()->findChild<QObject *>("batchEditDialog");
            QVERIFY(dlg != nullptr);
            auto *statusCombo = dlg->findChild<QObject *>("batchStatusCombo");
            auto *varCombo = dlg->findChild<QObject *>("batchVariantCombo");
            auto *fpsCombo = dlg->findChild<QObject *>("batchFpsCombo");
            QVERIFY(statusCombo && varCombo && fpsCombo);
            statusCombo->setProperty("currentIndex", 4);
            varCombo->setProperty("currentIndex", 0);
            fpsCombo->setProperty("currentIndex", 3);
            QMetaObject::invokeMethod(dlg, "resetForm");
            QCOMPARE(statusCombo->property("currentIndex").toInt(), 1);
            QCOMPARE(fpsCombo->property("currentIndex").toInt(), 0);
            int expectedL = 0;
            const QVariantList vars = demo.variants();
            for (int i = 0; i < vars.size(); ++i)
                if (vars[i].toMap().value("id").toString() == "L") expectedL = i;
            QCOMPARE(varCombo->property("currentIndex").toInt(), expectedL);

            // Applying with shaders=0 must keep the existing variant untouched.
            demo.setBatchMode(true);
            demo.selectAllFiltered();
            const QString firstGid = demo.gamesModel()->data(demo.gamesModel()->index(0, 0), Qt::UserRole + 1).toString();
            demo.selectGame(firstGid);
            const QString origVariant = demo.selectedGame().value("variant").toString();
            dlg->setProperty("setShadersOn", true);
            dlg->setProperty("shadersVal", false);
            dlg->setProperty("variantVal", origVariant == "UL" ? "S" : "UL");
            QMetaObject::invokeMethod(dlg, "apply");
            demo.selectGame(firstGid);
            QCOMPARE(demo.selectedGame().value("shaders").toString(), QString("0"));
            QCOMPARE(demo.selectedGame().value("variant").toString(), origVariant);
        }

        // Verify narrow 680x500 Main.qml shows tabOverflowRight and RunnerToolsPane stays synced.
        {
            QQmlApplicationEngine eng;
            eng.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
            eng.rootContext()->setContextProperty("translator", &translator);
            eng.rootContext()->setContextProperty("theme", &theme);
            eng.rootContext()->setContextProperty("backend", &demo);
            eng.load(QUrl("qrc:/Main.qml"));
            QVERIFY(!eng.rootObjects().isEmpty());
            auto *win = qobject_cast<QQuickWindow *>(eng.rootObjects().constFirst());
            QVERIFY(win != nullptr);
            win->resize(680, 500);
            win->requestActivate();
            QTest::qWait(150);
            auto *rightOverflow = win->findChild<QQuickItem *>("tabOverflowRight");
            QVERIFY(rightOverflow != nullptr);
            QTRY_VERIFY_WITH_TIMEOUT(rightOverflow->isVisible(), 1500);

            win->setProperty("activeTab", 1);
            QQuickItem *gsField = nullptr;
            QTRY_VERIFY_WITH_TIMEOUT((gsField = win->findChild<QQuickItem *>("gamescopeArgsField")) != nullptr, 2000);
            gsField->setProperty("text", "stale-edited-value");
            const QString gidA = demo.gamesModel()->data(demo.gamesModel()->index(0, 0), Qt::UserRole + 1).toString();
            const QString gidB = demo.gamesModel()->data(demo.gamesModel()->index(1, 0), Qt::UserRole + 1).toString();
            demo.selectGame(gidB);
            QTest::qWait(80);
            QCOMPARE(gsField->property("text").toString(), demo.selectedGame().value("gamescope_args").toString());
            demo.selectGame(gidA);
            QTest::qWait(80);
            QCOMPARE(gsField->property("text").toString(), demo.selectedGame().value("gamescope_args").toString());

            // F5: editing protonLaunchEnvField then switching to a non-Proton game must not leak env into the new game.
            const int cnt = demo.gamesModel()->rowCount();
            QString protonGid, nativeGid;
            for (int i = 0; i < cnt; ++i) {
                const QString g = demo.gamesModel()->data(demo.gamesModel()->index(i, 0), Qt::UserRole + 1).toString();
                demo.selectGame(g);
                const QString r = demo.selectedGame().value("runner").toString();
                if (r == "proton" && protonGid.isEmpty()) protonGid = g;
                if (r == "native" && nativeGid.isEmpty()) nativeGid = g;
            }
            QVERIFY(!protonGid.isEmpty() && !nativeGid.isEmpty());
            demo.selectGame(protonGid);
            QTest::qWait(80);
            QQuickItem *envField = nullptr;
            QTRY_VERIFY_WITH_TIMEOUT((envField = win->findChild<QQuickItem *>("protonLaunchEnvField")) != nullptr, 2000);
            envField->forceActiveFocus();
            QTest::qWait(40);
            envField->setProperty("text", "LEAK_TEST=1");
            demo.selectGame(nativeGid);
            QTest::qWait(80);
            QCOMPARE(demo.selectedGame().value("launch_env").toString(), QString());
        }
    }

    void appComboBoxPopupSizingAndNoSpuriousScroll() {
        QTemporaryDir cfg;
        QVERIFY(cfg.isValid());
        const QString langFile = cfg.path() + "/language";
        QVERIFY(writeTextFile(langFile, "pt-BR\n"));
        Translator translator(langFile);
        Theme theme(cfg.path());
        QCoreApplication::installTranslator(&translator);
        TranslatorRemover remover;
        remover.translator = &translator;

        QQmlApplicationEngine eng;
        eng.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
        eng.rootContext()->setContextProperty("translator", &translator);
        eng.rootContext()->setContextProperty("theme", &theme);
        eng.loadData(QByteArrayLiteral(
            "import QtQuick\n"
            "import QtQuick.Controls\n"
            "import \"qrc:/\"\n"
            "ApplicationWindow {\n"
            "    width: 800; height: 360; visible: true\n"
            "    property bool comboPopupOpen: false\n"
            "    property var comboPopupOwner: null\n"
            "    AppComboBox {\n"
            "        id: shortCombo\n"
            "        objectName: \"shortCombo\"\n"
            "        x: 40; y: 180; width: 160; height: 32\n"
            "        model: [\n"
            "            \"DXVK (Padrão)\",\n"
            "            \"MangoHud · Tardio (Baixa Latência)\",\n"
            "            \"MangoHud · Antecipado (Suave)\"\n"
            "        ]\n"
            "        currentIndex: 1\n"
            "    }\n"
            "    AppComboBox {\n"
            "        id: longCombo\n"
            "        objectName: \"longCombo\"\n"
            "        x: 320; y: 180; width: 160; height: 32\n"
            "        model: [\n"
            "            \"Item 01\", \"Item 02\", \"Item 03\", \"Item 04\", \"Item 05\",\n"
            "            \"Item 06\", \"Item 07\", \"Item 08\", \"Item 09\", \"Item 10\",\n"
            "            \"Item 11\", \"Item 12\", \"Item 13\", \"Item 14\", \"Item 15\",\n"
            "            \"Item 16\", \"Item 17\", \"Item 18\", \"Item 19\", \"Item 20\",\n"
            "            \"Item 21\", \"Item 22\", \"Item 23\", \"Item 24\", \"Item 25\"\n"
            "        ]\n"
            "        currentIndex: 0\n"
            "    }\n"
            "}\n"));
        QVERIFY(!eng.rootObjects().isEmpty());
        auto *win = qobject_cast<QQuickWindow *>(eng.rootObjects().constFirst());
        QVERIFY(win != nullptr);
        QTest::qWait(50);

        // 1. Short 3-item menu with long localized labels: no scroll, fits full width.
        auto *shortCombo = win->findChild<QQuickItem *>("shortCombo");
        QVERIFY(shortCombo != nullptr);
        QVERIFY(QMetaObject::invokeMethod(shortCombo, "togglePopup"));
        auto *shortPopup = shortCombo->findChild<QObject *>("comboPopup");
        auto *shortList = shortCombo->findChild<QObject *>("comboListView");
        auto *shortSb = shortCombo->findChild<QObject *>("comboScrollBar");
        QVERIFY(shortPopup && shortList && shortSb);
        QTRY_VERIFY(shortPopup->property("opened").toBool());
        QTest::qWait(50);

        QCOMPARE(shortPopup->property("needsScroll").toBool(), false);
        const double shortContentH = shortList->property("contentHeight").toDouble();
        const double shortListH = shortList->property("height").toDouble();
        QVERIFY2(shortContentH <= shortListH,
                 qPrintable(QString("Short combo overflows: contentH=%1 listH=%2")
                                .arg(shortContentH).arg(shortListH)));
        QCOMPARE(shortSb->property("visible").toBool(), false);

        const double measuredW = shortCombo->property("measuredMaxLabelWidth").toDouble();
        const double popupW = shortPopup->property("width").toDouble();
        QVERIFY2(popupW > 160.0,
                 qPrintable(QString("Short combo popup did not expand: popupW=%1 measuredW=%2")
                                .arg(popupW).arg(measuredW)));
        QVERIFY2(popupW >= measuredW + 48.0,
                 qPrintable(QString("Short combo popup too narrow: popupW=%1 measuredW=%2")
                                .arg(popupW).arg(measuredW)));

        QVERIFY(QMetaObject::invokeMethod(shortPopup, "close"));
        QTRY_VERIFY(!shortPopup->property("opened").toBool());

        // 2. Long 25-item menu in 360px window: enables scroll, fits window, avoids trigger.
        auto *longCombo = win->findChild<QQuickItem *>("longCombo");
        QVERIFY(longCombo != nullptr);
        QVERIFY(QMetaObject::invokeMethod(longCombo, "togglePopup"));
        auto *longPopup = longCombo->findChild<QObject *>("comboPopup");
        QVERIFY(longPopup != nullptr);
        QTRY_VERIFY(longPopup->property("opened").toBool());
        QTest::qWait(50);

        QCOMPARE(longPopup->property("needsScroll").toBool(), true);
        const double longPopupH = longPopup->property("height").toDouble();
        const double longPopupY = longPopup->property("y").toDouble();
        const double longTriggerH = longCombo->property("height").toDouble();
        QVERIFY2(longPopupH <= 360.0,
                 qPrintable(QString("Long combo exceeds window height: popupH=%1").arg(longPopupH)));
        QVERIFY2(longPopupY >= longTriggerH || (longPopupY + longPopupH) <= 0.0,
                 qPrintable(QString("Long combo overlaps trigger: y=%1 h=%2 triggerH=%3")
                                .arg(longPopupY).arg(longPopupH).arg(longTriggerH)));

        QVERIFY(QMetaObject::invokeMethod(longPopup, "close"));
        QTRY_VERIFY(!longPopup->property("opened").toBool());
    }

    void jsonStoreAndHexRowModel() {
        // 1. Bool normalization prevents QJsonValue(false).toString("1") == "1" bug.
        QCOMPARE(migaki::normalizeGameFieldValue("shaders", false).toString(), QStringLiteral("0"));
        QCOMPARE(migaki::normalizeGameFieldValue("shaders", true).toString(), QStringLiteral("1"));
        QCOMPARE(migaki::normalizeGameFieldValue("upscale", QStringLiteral("false")).toString(), QStringLiteral("0"));
        QCOMPARE(migaki::normalizeGameFieldValue("name", QStringLiteral("My VN")).toString(), QStringLiteral("My VN"));

        // 2. Semantic equality ignores Python 2-space vs Qt 4-space indentation & key order.
        const QByteArray pyRaw = QByteArrayLiteral("{\n  \"b\": 2,\n  \"a\": \"1\"\n}\n");
        const QJsonObject qtObj{{"a", "1"}, {"b", 2}};
        QVERIFY(migaki::jsonObjectsEqual(pyRaw, qtObj));

        // 3. HexRowModel diff update emits dataChanged for modified rows with zero modelReset.
        HexRowModel model;
        QSignalSpy resetSpy(&model, &QAbstractItemModel::modelReset);
        QSignalSpy changeSpy(&model, &QAbstractItemModel::dataChanged);
        QVector<HexRowModel::Row> rows = {
            {"0x1000", {}, "...."},
            {"0x1010", {}, "ABCD"},
        };
        model.setRows(rows);
        QCOMPARE(resetSpy.count(), 1);
        changeSpy.clear();
        rows[1].ascii = "ABCE";
        model.setRows(rows);
        QCOMPARE(resetSpy.count(), 1);
        QCOMPARE(changeSpy.count(), 1);
        QCOMPARE(changeSpy.at(0).at(0).toModelIndex().row(), 1);

        // 4. CoreWorker round-trip executes `metadata` cleanly and stops without hanging.
        CoreWorker worker;
        const QString repo = Backend::resolveRepoRoot();
        QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
        env.insert("PYTHONPATH", repo);
        worker.setEnvironment(repo, env);
        bool done = false;
        bool ok = false;
        QJsonObject resp;
        worker.runJson({"metadata"}, [&](const QJsonObject &obj, bool reqOk, const QString &) {
            resp = obj;
            ok = reqOk;
            done = true;
        });
        QTRY_VERIFY_WITH_TIMEOUT(done, 5000);
        QVERIFY(ok);
        QVERIFY(!resp.value("variants").toArray().isEmpty());
        QVERIFY(!resp.value("upscale_filters").toArray().isEmpty());
        worker.stop();
    }
};

QTEST_MAIN(MigakiTests)
#include "migaki_tests.moc"
