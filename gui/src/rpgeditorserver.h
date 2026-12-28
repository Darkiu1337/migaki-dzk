#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QObject>
#include <QTcpServer>
#include <QTcpSocket>
#include <QVariantList>
#include <QVariantMap>

// Lightweight RFC 6455 localhost WebSocket server for Migaki's RPG Maker
// Live Editor plugin (Migaki_LiveEditor.js on ws://127.0.0.1:6678).
class RpgEditorServer : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool listening READ listening NOTIFY connectionChanged)
    Q_PROPERTY(int port READ port NOTIFY connectionChanged)
    Q_PROPERTY(bool connected READ connected NOTIFY connectionChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY snapshotChanged)
    Q_PROPERTY(QString gameTitle READ gameTitle NOTIFY snapshotChanged)
    Q_PROPERTY(QString engine READ engine NOTIFY snapshotChanged)
    Q_PROPERTY(bool inBattle READ inBattle NOTIFY snapshotChanged)
    Q_PROPERTY(int gold READ gold NOTIFY snapshotChanged)
    Q_PROPERTY(int mapId READ mapId NOTIFY snapshotChanged)
    Q_PROPERTY(QString mapName READ mapName NOTIFY snapshotChanged)
    Q_PROPERTY(int playerX READ playerX NOTIFY snapshotChanged)
    Q_PROPERTY(int playerY READ playerY NOTIFY snapshotChanged)
    Q_PROPERTY(QVariantList party READ party NOTIFY partyChanged)
    Q_PROPERTY(QVariantList enemies READ enemies NOTIFY enemiesChanged)
    Q_PROPERTY(QVariantMap cheats READ cheats NOTIFY cheatsChanged)
    Q_PROPERTY(QVariantList items READ items NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList weapons READ weapons NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList armors READ armors NOTIFY inventoryChanged)
    Q_PROPERTY(QVariantList switches READ switches NOTIFY switchesChanged)
    Q_PROPERTY(QVariantList variables READ variables NOTIFY variablesChanged)
    Q_PROPERTY(QVariantList selfSwitches READ selfSwitches NOTIFY selfSwitchesChanged)
    Q_PROPERTY(QVariantList maps READ maps NOTIFY mapsChanged)
    Q_PROPERTY(QVariantList mapEvents READ mapEvents NOTIFY mapsChanged)
    Q_PROPERTY(QVariantList allActors READ allActors NOTIFY actorsChanged)
    Q_PROPERTY(QVariantList commonEvents READ commonEvents NOTIFY commonEventsChanged)
    Q_PROPERTY(QVariantMap actorDetails READ actorDetails NOTIFY actorDetailsChanged)
    Q_PROPERTY(QString evalLog READ evalLog NOTIFY evalLogChanged)
    Q_PROPERTY(QString lastMessage READ lastMessage NOTIFY feedbackChanged)
    Q_PROPERTY(bool lastError READ lastError NOTIFY feedbackChanged)

public:
    explicit RpgEditorServer(QObject *parent = nullptr);
    ~RpgEditorServer() override;

    bool start(quint16 port = 6678);
    void stop();
    void setHandshakeTimeoutMs(int ms) { m_handshakeTimeoutMs = ms; }

    bool listening() const { return m_server.isListening(); }
    int port() const { return m_server.isListening() ? static_cast<int>(m_server.serverPort()) : 0; }
    bool connected() const { return m_demoConnected || (m_client != nullptr && m_handshakeDone); }
    bool ready() const { return m_ready; }
    QString gameTitle() const { return m_gameTitle; }
    QString engine() const { return m_engine; }
    bool inBattle() const { return m_inBattle; }
    int gold() const { return m_gold; }
    int mapId() const { return m_mapId; }
    QString mapName() const { return m_mapName; }
    int playerX() const { return m_playerX; }
    int playerY() const { return m_playerY; }
    QVariantList party() const { return m_party; }
    QVariantList enemies() const { return m_enemies; }
    QVariantMap cheats() const { return m_cheats; }
    QVariantList items() const { return m_items; }
    QVariantList weapons() const { return m_weapons; }
    QVariantList armors() const { return m_armors; }
    QVariantList switches() const { return m_switches; }
    QVariantList variables() const { return m_variables; }
    QVariantList selfSwitches() const { return m_selfSwitches; }
    QVariantList maps() const { return m_maps; }
    QVariantList mapEvents() const { return m_mapEvents; }
    QVariantList allActors() const { return m_allActors; }
    QVariantList commonEvents() const { return m_commonEvents; }
    QVariantMap actorDetails() const { return m_actorDetails; }
    QString evalLog() const { return m_evalLog; }
    QString lastMessage() const { return m_lastMessage; }
    bool lastError() const { return m_lastError; }

    Q_INVOKABLE void sendAction(const QString &action, const QVariantMap &payload = {});
    Q_INVOKABLE void setCheat(const QString &key, const QVariant &value);
    Q_INVOKABLE void refreshSnapshot();
    Q_INVOKABLE void loadInventory();
    Q_INVOKABLE void loadSwitches();
    Q_INVOKABLE void loadVariables();
    Q_INVOKABLE void loadSelfSwitches();
    Q_INVOKABLE void loadMaps();
    Q_INVOKABLE void loadAllActors();
    Q_INVOKABLE void loadCommonEvents();
    Q_INVOKABLE void loadActorDetails(int actorId);
    Q_INVOKABLE void evalJs(const QString &code);
    Q_INVOKABLE void clearEvalLog();
    void setLanguage(const QString &lang);

    void loadDemoState();

    // Helpers exposed for unit tests.
    static QByteArray computeAcceptKey(const QByteArray &clientKey);
    static QByteArray encodeTextFrame(const QByteArray &payload, quint8 opcode = 0x1);

signals:
    void connectionChanged();
    void snapshotChanged();
    void partyChanged();
    void enemiesChanged();
    void cheatsChanged();
    void inventoryChanged();
    void switchesChanged();
    void variablesChanged();
    void selfSwitchesChanged();
    void mapsChanged();
    void actorsChanged();
    void commonEventsChanged();
    void actorDetailsChanged();
    void evalLogChanged();
    void feedbackChanged();
    void toastRequested(const QString &message, bool isError);

private:
    void onNewConnection();
    void onReadyRead();
    void onDisconnected();
    bool tryCompleteHandshake();
    void rejectAndClose(QTcpSocket *sock, const QByteArray &status);
    void rejectCurrentLater(QTcpSocket *sock, const QByteArray &status);
    bool loadOrCreateToken(QString &err);
    static bool constantTimeEquals(const QByteArray &expected, const QByteArray &supplied);
    void drainFrames();
    void handleTextMessage(const QByteArray &utf8);
    void sendJson(const QJsonObject &obj);
    void clearClientState();
    void handleDemoAction(const QString &action, const QVariantMap &payload);

    QTcpServer m_server;
    QTcpSocket *m_client = nullptr;
    bool m_handshakeDone = false;
    QByteArray m_recvBuf;
    QByteArray m_fragBuf;
    quint8 m_fragOpcode = 0;
    QString m_token;
    int m_handshakeTimeoutMs = 5000;

    bool m_demoConnected = false;
    bool m_ready = false;
    QString m_gameTitle;
    QString m_engine;
    bool m_inBattle = false;
    int m_gold = 0;
    int m_mapId = 0;
    QString m_mapName;
    int m_playerX = 0;
    int m_playerY = 0;
    QVariantList m_party;
    QVariantList m_enemies;
    QVariantMap m_cheats;
    QVariantList m_items;
    QVariantList m_weapons;
    QVariantList m_armors;
    QVariantList m_switches;
    QVariantList m_variables;
    QVariantList m_selfSwitches;
    QVariantList m_maps;
    QVariantList m_mapEvents;
    QVariantList m_allActors;
    QVariantList m_commonEvents;
    QVariantMap m_actorDetails;
    QString m_evalLog;
    QString m_language = "en";
    QString m_lastMessage;
    bool m_lastError = false;
};
