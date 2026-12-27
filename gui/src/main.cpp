// migaki-gui — Omarchy-native Qt Quick launcher for Anime4K restoration,
// CuNNy 2x upscaling, VN translation, and per-runner game tools.

#include <QFont>
#include <QGuiApplication>
#include <QIcon>
#include <QKeySequence>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QTimer>
#include <QUrl>
#include <cstring>

#include "backend.h"
#include "iconprovider.h"
#include "portalfilepicker.h"
#include "theme.h"
#include "translator.h"

int main(int argc, char *argv[]) {
    bool selfTest = false;
    bool diagnose = false;
    bool demoMode = qEnvironmentVariableIsSet("MIGAKI_DEMO");
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--self-test") == 0)
            selfTest = true;
        else if (std::strcmp(argv[i], "--diagnose") == 0)
            diagnose = true;
        else if (std::strcmp(argv[i], "--demo") == 0)
            demoMode = true;
        else if (std::strcmp(argv[i], "--help") == 0 || std::strcmp(argv[i], "-h") == 0) {
            printf("migaki-gui — Anime4K Restore, CuNNy 2x upscale & runner tools launcher\n"
                   "Usage: migaki-gui [--demo] [--self-test] [--diagnose]\n");
            return 0;
        }
    }

    if (selfTest || diagnose)
        qputenv("QT_QPA_PLATFORM", "offscreen");

    QGuiApplication app(argc, argv);
    app.setApplicationName("migaki-gui");
    app.setApplicationDisplayName("Migaki");
    app.setApplicationVersion("2.5.0");
    app.setDesktopFileName("migaki-gui");
    app.setWindowIcon(QIcon::fromTheme("migaki", QIcon(":/migaki.svg")));

    if (selfTest || diagnose)
        return Backend::runSelfTest({}, diagnose);

    QQuickStyle::setStyle("Material");

    Translator translator;
    app.installTranslator(&translator);

    Theme theme;
    PortalFilePicker picker;
    Backend backend({}, {}, &picker, nullptr, demoMode);
    backend.setTranslator(&translator);
    backend.setTheme(&theme);

    QString lastAppliedFont;
    auto applyAppFont = [&app, &theme, &lastAppliedFont]() {
        const QString uiFont = theme.uiFont();
        if (uiFont.isEmpty() || uiFont == lastAppliedFont)
            return;
        QFont appFont(uiFont);
        appFont.setStyleStrategy(static_cast<QFont::StyleStrategy>(QFont::PreferAntialias | QFont::PreferQuality));
        appFont.setHintingPreference(QFont::PreferNoHinting);
        app.setFont(appFont);
        lastAppliedFont = uiFont;
    };
    applyAppFont();
    QObject::connect(&theme, &Theme::changed, &app, applyAppFont);
    if (demoMode)
        backend.loadDemoData();
    else
        backend.startLiveEditorServer();

    QQmlApplicationEngine engine;
    engine.addImageProvider(QStringLiteral("icon"), new IconImageProvider());
    QObject::connect(&translator, &Translator::changed, &engine, &QQmlEngine::retranslate);
    engine.rootContext()->setContextProperty("translator", &translator);
    engine.rootContext()->setContextProperty("theme", &theme);
    engine.rootContext()->setContextProperty("backend", &backend);
    engine.load(QUrl("qrc:/Main.qml"));
    if (engine.rootObjects().isEmpty())
        return 1;

    // `omarchy agent look app` runs the app offscreen with these set.
    if (const QString shot = qEnvironmentVariable("OMARCHY_LOOK_SCREENSHOT"); !shot.isEmpty()) {
        const QStringList size = qEnvironmentVariable("OMARCHY_LOOK_SIZE").split('x');
        if (auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst()); window && size.size() == 2)
            window->resize(size[0].toInt(), size[1].toInt());
        const QStringList keys = qEnvironmentVariable("OMARCHY_LOOK_KEYS").split(' ', Qt::SkipEmptyParts);
        for (int i = 0; i < keys.size(); ++i) {
            QTimer::singleShot(800 + i * 300, &app, [&engine, key = QKeySequence(keys[i])] {
                for (QObject *shortcut : engine.rootObjects().constFirst()->findChildren<QObject *>()) {
                    if (qstrcmp(shortcut->metaObject()->className(), "QQuickShortcut") == 0
                        && shortcut->property("enabled").toBool()
                        && QKeySequence(shortcut->property("sequence").toString()) == key) {
                        QMetaObject::invokeMethod(shortcut, "activated");
                        break;
                    }
                }
            });
        }
        const int delay = qEnvironmentVariableIsSet("OMARCHY_LOOK_DELAY_MS")
                              ? qEnvironmentVariableIntValue("OMARCHY_LOOK_DELAY_MS")
                              : 1200;
        if (qEnvironmentVariableIsSet("OMARCHY_LOOK_SCROLL_BOTTOM")) {
            QTimer::singleShot(800 + keys.size() * 300 + 250, &app, [&engine] {
                for (QObject *obj : engine.rootObjects().constFirst()->findChildren<QObject *>()) {
                    if (qstrcmp(obj->metaObject()->className(), "QQuickFlickable") == 0
                        && obj->objectName() == QStringLiteral("settingsFlick")) {
                        const qreal maxY = qMax<qreal>(0, obj->property("contentHeight").toReal() - obj->property("height").toReal());
                        obj->setProperty("contentY", maxY);
                        break;
                    }
                }
            });
        }
        QTimer::singleShot(800 + keys.size() * 300 + delay, &app, [&engine, shot] {
            if (auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst()))
                window->grabWindow().save(shot);
            QCoreApplication::exit(0);
        });
    }

    return app.exec();
}
