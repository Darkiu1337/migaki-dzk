#include "rpgeditorserver.h"

#include <QCryptographicHash>
#include <QHostAddress>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>
#include <QTimer>
#include <QUuid>
#include <QtEndian>

namespace {

constexpr const char *kWsGuid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";

QVariantMap defaultCheats() {
    return {
        {"godMode", false},
        {"lockHp", false},
        {"lockMp", false},
        {"lockTp", false},
        {"noDebuffs", false},
        {"oneHitKill", false},
        {"damageMult", 1},
        {"autoWin", false},
        {"noEncounter", false},
        {"wallPass", false},
        {"clickTeleport", false},
        {"alwaysDash", false},
        {"moveSpeedAdd", 0},
        {"gameSpeed", 1.0},
        {"holdToSpeedUp", false},
        {"holdSpeedKey", "Shift"},
        {"expMult", 1},
        {"goldMult", 1},
        {"drop100", false},
        {"infiniteItems", false},
        {"lockGold", false},
        {"unlockEquip", false},
        {"unlockChoices", false},
        {"forceEnableSave", false},
        {"forceEnableMenu", false},
        {"forceEnableFormation", false},
        {"fixResourceErrors", false},
        {"followersVisible", true},
        {"lockedSwitchCount", 0},
        {"lockedVarCount", 0},
    };
}

} // namespace

RpgEditorServer::RpgEditorServer(QObject *parent)
    : QObject(parent), m_cheats(defaultCheats()) {
    connect(&m_server, &QTcpServer::newConnection, this, &RpgEditorServer::onNewConnection);
}

RpgEditorServer::~RpgEditorServer() {
    stop();
}

QString RpgEditorServer::loadOrCreateToken() {
    const QString envTok = qEnvironmentVariable("MIGAKI_LIVE_EDITOR_TOKEN");
    if (!envTok.isEmpty())
        return envTok;
    const QString path = qEnvironmentVariableIsSet("MIGAKI_LIVE_EDITOR_TOKEN_FILE")
        ? qEnvironmentVariable("MIGAKI_LIVE_EDITOR_TOKEN_FILE")
        : QDir::homePath() + "/.cache/migaki/live-editor.token";
    QFile f(path);
    if (f.open(QIODevice::ReadOnly | QIODevice::Text)) {
        const QString tok = QString::fromUtf8(f.readAll()).trimmed();
        if (!tok.isEmpty())
            return tok;
    }
    const QString tok = QUuid::createUuid().toString(QUuid::WithoutBraces)
                      + QUuid::createUuid().toString(QUuid::WithoutBraces);
    QDir().mkpath(QFileInfo(path).absolutePath());
    if (f.open(QIODevice::WriteOnly | QIODevice::Text)) {
        QFile::setPermissions(path, QFileDevice::ReadOwner | QFileDevice::WriteOwner);
        f.write(tok.toUtf8());
        f.close();
        QFile::setPermissions(path, QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    }
    return tok;
}

bool RpgEditorServer::start(quint16 port) {
    if (m_server.isListening())
        return true;
    if (m_token.isEmpty())
        m_token = loadOrCreateToken();
    const bool ok = m_server.listen(QHostAddress::LocalHost, port);
    emit connectionChanged();
    return ok;
}

void RpgEditorServer::stop() {
    if (m_client) {
        m_client->disconnect(this);
        m_client->close();
        m_client->deleteLater();
        m_client = nullptr;
    }
    m_handshakeDone = false;
    m_recvBuf.clear();
    m_fragBuf.clear();
    if (m_server.isListening())
        m_server.close();
    emit connectionChanged();
}

QByteArray RpgEditorServer::computeAcceptKey(const QByteArray &clientKey) {
    const QByteArray combined = clientKey.trimmed() + kWsGuid;
    return QCryptographicHash::hash(combined, QCryptographicHash::Sha1).toBase64();
}

QByteArray RpgEditorServer::encodeTextFrame(const QByteArray &payload, quint8 opcode) {
    QByteArray frame;
    frame.reserve(payload.size() + 10);
    frame.append(static_cast<char>(0x80 | (opcode & 0x0F))); // FIN=1
    const quint64 len = static_cast<quint64>(payload.size());
    if (len < 126) {
        frame.append(static_cast<char>(len));
    } else if (len <= 0xFFFF) {
        frame.append(static_cast<char>(126));
        quint16 be = qToBigEndian(static_cast<quint16>(len));
        frame.append(reinterpret_cast<const char *>(&be), 2);
    } else {
        frame.append(static_cast<char>(127));
        quint64 be = qToBigEndian(len);
        frame.append(reinterpret_cast<const char *>(&be), 8);
    }
    frame.append(payload);
    return frame;
}

void RpgEditorServer::rejectAndClose(QTcpSocket *sock, const QByteArray &status) {
    if (!sock)
        return;
    sock->write(status);
    sock->flush();
    sock->disconnectFromHost();
    sock->close();
    sock->deleteLater();
}

void RpgEditorServer::onNewConnection() {
    while (QTcpSocket *sock = m_server.nextPendingConnection()) {
        // Never replace an established game connection with an unauthenticated
        // newcomer (spoof/DoS): reject extra connections outright.
        if (m_client) {
            rejectAndClose(sock, "HTTP/1.1 503 Service Unavailable\r\n\r\n");
            continue;
        }
        m_client = sock;
        m_handshakeDone = false;
        m_recvBuf.clear();
        m_fragBuf.clear();
        m_fragOpcode = 0;
        connect(sock, &QTcpSocket::readyRead, this, &RpgEditorServer::onReadyRead);
        connect(sock, &QTcpSocket::disconnected, this, &RpgEditorServer::onDisconnected);
        QPointer<QTcpSocket> guard(sock);
        QTimer::singleShot(5000, this, [this, guard]() {
            if (guard && guard == m_client && !m_handshakeDone)
                rejectAndClose(guard, "HTTP/1.1 408 Request Timeout\r\n\r\n");
        });
    }
}

void RpgEditorServer::onDisconnected() {
    if (sender() != m_client)
        return;
    m_client->deleteLater();
    m_client = nullptr;
    m_handshakeDone = false;
    m_recvBuf.clear();
    m_fragBuf.clear();
    clearClientState();
    emit connectionChanged();
}

void RpgEditorServer::clearClientState() {
    m_ready = false;
    m_gameTitle.clear();
    m_engine.clear();
    m_inBattle = false;
    m_gold = 0;
    m_mapId = 0;
    m_mapName.clear();
    m_playerX = 0;
    m_playerY = 0;
    m_party.clear();
    m_enemies.clear();
    m_cheats = defaultCheats();
    m_items.clear();
    m_weapons.clear();
    m_armors.clear();
    m_switches.clear();
    m_variables.clear();
    m_selfSwitches.clear();
    m_maps.clear();
    m_mapEvents.clear();
    m_allActors.clear();
    m_commonEvents.clear();
    m_actorDetails.clear();
    emit snapshotChanged();
    emit inventoryChanged();
    emit switchesChanged();
    emit variablesChanged();
    emit selfSwitchesChanged();
    emit mapsChanged();
    emit actorsChanged();
    emit commonEventsChanged();
    emit actorDetailsChanged();
}

void RpgEditorServer::onReadyRead() {
    if (!m_client)
        return;
    m_recvBuf.append(m_client->readAll());
    if (!m_handshakeDone) {
        if (m_recvBuf.size() > 8192) {
            rejectAndClose(m_client, "HTTP/1.1 431 Request Header Fields Too Large\r\n\r\n");
            return;
        }
        if (!tryCompleteHandshake())
            return;
    }
    if (m_recvBuf.size() > 1024 * 1024 + 14) {
        rejectAndClose(m_client, "HTTP/1.1 413 Payload Too Large\r\n\r\n");
        return;
    }
    drainFrames();
}

bool RpgEditorServer::tryCompleteHandshake() {
    const int hdrEnd = m_recvBuf.indexOf("\r\n\r\n");
    if (hdrEnd < 0)
        return false;
    const QByteArray headerBlock = m_recvBuf.left(hdrEnd);
    m_recvBuf.remove(0, hdrEnd + 4);

    const QList<QByteArray> lines = headerBlock.split('\n');
    const QByteArray requestLine = lines.isEmpty() ? QByteArray() : lines.first().trimmed();
    const QList<QByteArray> reqParts = requestLine.split(' ');
    QByteArray target = reqParts.size() >= 2 ? reqParts.at(1) : QByteArray();
    QByteArray queryToken;
    const int qpos = target.indexOf('?');
    if (qpos >= 0) {
        const QByteArray query = target.mid(qpos + 1);
        for (const QByteArray &pair : query.split('&')) {
            const int eq = pair.indexOf('=');
            if (eq > 0 && pair.left(eq) == "token")
                queryToken = QByteArray::fromPercentEncoding(pair.mid(eq + 1));
        }
        target = target.left(qpos);
    }
    if (target != "/") {
        QTimer::singleShot(0, this, [this]() {
            if (m_client) rejectAndClose(m_client, "HTTP/1.1 404 Not Found\r\n\r\n");
        });
        return false;
    }
    QByteArray wsKey;
    QByteArray headerToken;
    bool originOk = true;
    for (const QByteArray &line : lines) {
        const int colon = line.indexOf(':');
        if (colon <= 400 && colon > 0) {
            const QByteArray key = line.left(colon).trimmed().toLower();
            const QByteArray val = line.mid(colon + 1).trimmed();
            if (key == "sec-websocket-key")
                wsKey = val;
            else if (key == "x-migaki-token")
                headerToken = val;
            else if (key == "origin" && !val.isEmpty()) {
                const QByteArray low = val.toLower();
                originOk = low.startsWith("http://127.0.0.1")
                        || low.startsWith("http://localhost")
                        || low.startsWith("file://") || low == "null"
                        || low.startsWith("app://");
            }
        }
    }
    const QByteArray supplied = queryToken.isEmpty() ? headerToken : queryToken;
    if (!originOk) {
        QTimer::singleShot(0, this, [this]() {
            if (m_client) rejectAndClose(m_client, "HTTP/1.1 403 Forbidden\r\n\r\n");
        });
        return false;
    }
    if (m_token.isEmpty() || supplied != m_token.toUtf8()) {
        QTimer::singleShot(0, this, [this]() {
            if (m_client) rejectAndClose(m_client, "HTTP/1.1 401 Unauthorized\r\n\r\n");
        });
        return false;
    }
    if (wsKey.isEmpty()) {
        m_client->close();
        return false;
    }
    const QByteArray accept = computeAcceptKey(wsKey);
    QByteArray resp;
    resp.append("HTTP/1.1 101 Switching Protocols\r\n");
    resp.append("Upgrade: websocket\r\n");
    resp.append("Connection: Upgrade\r\n");
    resp.append("Sec-WebSocket-Accept: ");
    resp.append(accept);
    resp.append("\r\n\r\n");
    m_client->write(resp);
    m_client->flush();
    m_handshakeDone = true;
    emit connectionChanged();
    sendJson(QJsonObject{
        {"action", "set_lang"},
        {"payload", QJsonObject{{"lang", m_language}}},
    });
    return true;
}

void RpgEditorServer::drainFrames() {
    while (m_client && m_recvBuf.size() >= 2) {
        const auto *b = reinterpret_cast<const unsigned char *>(m_recvBuf.constData());
        const bool fin = (b[0] & 0x80) != 0;
        const quint8 opcode = b[0] & 0x0F;
        const bool masked = (b[1] & 0x80) != 0;
        quint64 payloadLen = b[1] & 0x7F;
        qsizetype pos = 2;

        if (payloadLen == 126) {
            if (m_recvBuf.size() < pos + 2)
                return;
            quint16 v = 0;
            std::memcpy(&v, m_recvBuf.constData() + pos, 2);
            payloadLen = qFromBigEndian(v);
            pos += 2;
        } else if (payloadLen == 127) {
            if (m_recvBuf.size() < pos + 8)
                return;
            quint64 v = 0;
            std::memcpy(&v, m_recvBuf.constData() + pos, 8);
            payloadLen = qFromBigEndian(v);
            pos += 8;
        }

        // Guard against absurd frames on localhost.
        if (payloadLen > 32ULL * 1024ULL * 1024ULL) {
            m_client->close();
            return;
        }

        unsigned char maskKey[4] = {0, 0, 0, 0};
        if (masked) {
            if (m_recvBuf.size() < pos + 4)
                return;
            std::memcpy(maskKey, m_recvBuf.constData() + pos, 4);
            pos += 4;
        }

        if (static_cast<quint64>(m_recvBuf.size() - pos) < payloadLen)
            return;

        QByteArray payload = m_recvBuf.mid(pos, static_cast<qsizetype>(payloadLen));
        m_recvBuf.remove(0, pos + static_cast<qsizetype>(payloadLen));

        if (masked) {
            for (qsizetype i = 0; i < payload.size(); ++i)
                payload[i] = static_cast<char>(static_cast<unsigned char>(payload[i]) ^ maskKey[i & 3]);
        }

        if (opcode == 0x8) { // Close
            m_client->write(encodeTextFrame({}, 0x8));
            m_client->close();
            return;
        }
        if (opcode == 0x9) { // Ping -> Pong
            m_client->write(encodeTextFrame(payload, 0xA));
            m_client->flush();
            continue;
        }
        if (opcode == 0xA) { // Pong
            continue;
        }

        if (opcode != 0x0) {
            m_fragOpcode = opcode;
            m_fragBuf = payload;
        } else {
            m_fragBuf.append(payload);
        }
        if (m_fragBuf.size() > 1024 * 1024) {
            rejectAndClose(m_client, "HTTP/1.1 413 Payload Too Large\r\n\r\n");
            return;
        }

        if (fin && m_fragOpcode == 0x1) {
            const QByteArray complete = m_fragBuf;
            m_fragBuf.clear();
            m_fragOpcode = 0;
            handleTextMessage(complete);
        }
    }
}

void RpgEditorServer::handleTextMessage(const QByteArray &utf8) {
    const auto doc = QJsonDocument::fromJson(utf8);
    if (!doc.isObject())
        return;
    const QJsonObject obj = doc.object();
    const QString type = obj.value("type").toString();

    if (type == "snapshot") {
        m_ready = obj.value("ready").toBool();
        m_gameTitle = obj.value("gameTitle").toString();
        m_engine = obj.value("engine").toString();
        m_inBattle = obj.value("inBattle").toBool();
        m_gold = obj.value("gold").toInt();
        m_mapId = obj.value("mapId").toInt();
        m_mapName = obj.value("mapName").toString();
        m_playerX = obj.value("playerX").toInt();
        m_playerY = obj.value("playerY").toInt();
        m_party = obj.value("party").toArray().toVariantList();
        m_enemies = obj.value("enemies").toArray().toVariantList();
        if (obj.value("cheats").isObject())
            m_cheats = obj.value("cheats").toObject().toVariantMap();
        emit snapshotChanged();
    } else if (type == "catalog") {
        const QString kind = obj.value("kind").toString();
        if (kind == "inventory") {
            const QJsonObject d = obj.value("data").toObject();
            m_items = d.value("items").toArray().toVariantList();
            m_weapons = d.value("weapons").toArray().toVariantList();
            m_armors = d.value("armors").toArray().toVariantList();
            emit inventoryChanged();
        } else if (kind == "switches") {
            m_switches = obj.value("data").toArray().toVariantList();
            emit switchesChanged();
        } else if (kind == "variables") {
            m_variables = obj.value("data").toArray().toVariantList();
            emit variablesChanged();
        } else if (kind == "self_switches") {
            m_selfSwitches = obj.value("data").toArray().toVariantList();
            emit selfSwitchesChanged();
        } else if (kind == "maps") {
            const QJsonObject d = obj.value("data").toObject();
            m_maps = d.value("maps").toArray().toVariantList();
            m_mapEvents = d.value("events").toArray().toVariantList();
            emit mapsChanged();
        } else if (kind == "all_actors") {
            m_allActors = obj.value("data").toArray().toVariantList();
            emit actorsChanged();
        } else if (kind == "common_events") {
            m_commonEvents = obj.value("data").toArray().toVariantList();
            emit commonEventsChanged();
        } else if (kind == "actor_details") {
            m_actorDetails = obj.value("data").toObject().toVariantMap();
            emit actorDetailsChanged();
        }
    } else if (type == "eval_result") {
        const QString code = obj.value("code").toString();
        const QString output = obj.value("output").toString();
        const bool ok = obj.value("ok").toBool();
        m_evalLog.append(QString("> %1\n%2%3\n\n").arg(code, ok ? "" : "ERROR: ", output));
        if (m_evalLog.size() > 60000)
            m_evalLog = m_evalLog.right(40000);
        emit evalLogChanged();
    } else if (type == "ack") {
        const QString msg = obj.value("message").toString();
        const bool ok = obj.value("ok").toBool(true);
        // Older Migaki_LiveEditor.js copies inside already-running games do not
        // recognise `set_lang`; suppress that noisy error (disk copy auto-updates
        // for the next launch).
        if (!ok && msg == "Unknown action: set_lang")
            return;
        if (!msg.isEmpty()) {
            m_lastMessage = msg;
            m_lastError = !ok;
            emit feedbackChanged();
            emit toastRequested(msg, !ok);
        }
    }
}

void RpgEditorServer::sendJson(const QJsonObject &obj) {
    if (!m_client || !m_handshakeDone)
        return;
    const QByteArray payload = QJsonDocument(obj).toJson(QJsonDocument::Compact);
    m_client->write(encodeTextFrame(payload, 0x1));
    m_client->flush();
}

void RpgEditorServer::sendAction(const QString &action, const QVariantMap &payload) {
    if (m_demoConnected && !m_client) {
        handleDemoAction(action, payload);
        return;
    }
    if (!m_client || !m_handshakeDone) {
        m_lastMessage = tr("No RPG Maker game connected.");
        m_lastError = true;
        emit feedbackChanged();
        return;
    }
    QJsonObject msg;
    msg.insert("action", action);
    msg.insert("payload", QJsonObject::fromVariantMap(payload));
    sendJson(msg);
}

void RpgEditorServer::setCheat(const QString &key, const QVariant &value) {
    sendAction("set_cheat", {{"key", key}, {"value", value}});
}

void RpgEditorServer::refreshSnapshot() { sendAction("snapshot"); }
void RpgEditorServer::loadInventory() { sendAction("get_inventory"); }
void RpgEditorServer::loadSwitches() { sendAction("get_switches"); }
void RpgEditorServer::loadVariables() { sendAction("get_variables"); }
void RpgEditorServer::loadSelfSwitches() { sendAction("get_self_switches"); }
void RpgEditorServer::loadMaps() { sendAction("get_maps"); }
void RpgEditorServer::loadAllActors() { sendAction("get_all_actors"); }
void RpgEditorServer::loadCommonEvents() { sendAction("get_common_events"); }
void RpgEditorServer::loadActorDetails(int actorId) { sendAction("get_actor_details", {{"id", actorId}}); }
void RpgEditorServer::evalJs(const QString &code) {
    if (code.trimmed().isEmpty())
        return;
    sendAction("eval_js", {{"code", code}});
}
void RpgEditorServer::clearEvalLog() {
    m_evalLog.clear();
    emit evalLogChanged();
}

void RpgEditorServer::setLanguage(const QString &lang) {
    const QString norm = (lang == "pt-BR" || lang == "pt") ? QString("pt-BR") : QString("en");
    m_language = norm;
    if (m_client && m_handshakeDone) {
        sendJson(QJsonObject{
            {"action", "set_lang"},
            {"payload", QJsonObject{{"lang", m_language}}},
        });
    }
}

void RpgEditorServer::loadDemoState() {
    m_demoConnected = true;
    m_ready = true;
    m_gameTitle = "Village Chronicle MV";
    m_engine = "MV";
    m_inBattle = true;
    m_gold = 4250;
    m_mapId = 3;
    m_mapName = "Emerald Forest";
    m_playerX = 14;
    m_playerY = 9;
    m_cheats = defaultCheats();
    m_party = {
        QVariantMap{{"id", 1}, {"name", "Harold"}, {"level", 12}, {"exp", 3420}, {"hp", 520}, {"mhp", 640}, {"mp", 95}, {"mmp", 120}, {"tp", 45}, {"mtp", 100}, {"atk", 48}, {"def", 36}, {"mat", 22}, {"mdf", 25}, {"agi", 31}, {"luk", 28}},
        QVariantMap{{"id", 2}, {"name", "Therese"}, {"level", 11}, {"exp", 2910}, {"hp", 430}, {"mhp", 480}, {"mp", 180}, {"mmp", 210}, {"tp", 20}, {"mtp", 100}, {"atk", 26}, {"def", 29}, {"mat", 64}, {"mdf", 52}, {"agi", 35}, {"luk", 33}},
    };
    m_enemies = {
        QVariantMap{{"index", 0}, {"name", "Forest Slime"}, {"hp", 240}, {"mhp", 240}, {"mp", 20}, {"mmp", 20}, {"alive", true}},
        QVariantMap{{"index", 1}, {"name", "Goblin Scout"}, {"hp", 180}, {"mhp", 310}, {"mp", 15}, {"mmp", 30}, {"alive", true}},
    };
    m_allActors = {
        QVariantMap{{"id", 1}, {"name", "Harold"}, {"level", 12}, {"inParty", true}},
        QVariantMap{{"id", 2}, {"name", "Therese"}, {"level", 11}, {"inParty", true}},
        QVariantMap{{"id", 3}, {"name", "Marsha"}, {"level", 10}, {"inParty", false}},
        QVariantMap{{"id", 4}, {"name", "Lucius"}, {"level", 13}, {"inParty", false}},
    };
    m_commonEvents = {
        QVariantMap{{"id", 1}, {"name", "Open Gallery / CG Room"}, {"trigger", 0}},
        QVariantMap{{"id", 2}, {"name", "Camp Rest & Heal"}, {"trigger", 0}},
        QVariantMap{{"id", 3}, {"name", "Debug Room Menu"}, {"trigger", 0}},
    };
    m_actorDetails = QVariantMap{
        {"id", 1},
        {"name", "Harold"},
        {"skills", QVariantList{
            QVariantMap{{"id", 1}, {"name", "Attack"}, {"description", "Basic strike."}, {"mpCost", 0}, {"learned", true}},
            QVariantMap{{"id", 8}, {"name", "Dual Attack"}, {"description", "Strike twice."}, {"mpCost", 10}, {"learned", true}},
            QVariantMap{{"id", 12}, {"name", "Meteor Slash"}, {"description", "Massive AoE damage."}, {"mpCost", 35}, {"learned", false}},
        }},
    };
    m_items = {
        QVariantMap{{"id", 1}, {"kind", "item"}, {"name", "Potion"}, {"description", "Restores 500 HP."}, {"price", 50}, {"count", 8}},
        QVariantMap{{"id", 2}, {"kind", "item"}, {"name", "Magic Water"}, {"description", "Restores 200 MP."}, {"price", 120}, {"count", 3}},
        QVariantMap{{"id", 3}, {"kind", "item"}, {"name", "Stimulant"}, {"description", "Revives a fallen ally."}, {"price", 300}, {"count", 0}},
    };
    m_weapons = {
        QVariantMap{{"id", 1}, {"kind", "weapon"}, {"name", "Iron Sword"}, {"description", "Standard knight sword."}, {"price", 400}, {"count", 1}},
    };
    m_armors = {
        QVariantMap{{"id", 1}, {"kind", "armor"}, {"name", "Leather Vest"}, {"description", "Light protective vest."}, {"price", 250}, {"count", 1}},
    };
    m_switches = {
        QVariantMap{{"id", 1}, {"name", "Intro Completed"}, {"value", true}, {"locked", false}},
        QVariantMap{{"id", 2}, {"name", "Forest Gate Open"}, {"value", false}, {"locked", false}},
    };
    m_variables = {
        QVariantMap{{"id", 1}, {"name", "Quest Progress"}, {"value", 3}, {"locked", false}},
        QVariantMap{{"id", 2}, {"name", "Affection"}, {"value", 42}, {"locked", false}},
    };
    m_selfSwitches = {
        QVariantMap{{"mapId", 3}, {"eventId", 5}, {"name", "Treasure Chest"}, {"x", 16}, {"y", 8}, {"A", false}, {"B", false}, {"C", false}, {"D", false}},
    };
    m_maps = {
        QVariantMap{{"id", 1}, {"name", "Starting Village"}, {"parentId", 0}},
        QVariantMap{{"id", 3}, {"name", "Emerald Forest"}, {"parentId", 0}},
        QVariantMap{{"id", 7}, {"name", "Ancient Ruins"}, {"parentId", 3}},
    };
    m_mapEvents = {
        QVariantMap{{"id", 5}, {"name", "Treasure Chest"}, {"x", 16}, {"y", 8}},
        QVariantMap{{"id", 8}, {"name", "Village Guide"}, {"x", 12}, {"y", 11}},
    };
    emit connectionChanged();
    emit snapshotChanged();
    emit inventoryChanged();
    emit switchesChanged();
    emit variablesChanged();
    emit selfSwitchesChanged();
    emit mapsChanged();
    emit actorsChanged();
    emit commonEventsChanged();
    emit actorDetailsChanged();
}

void RpgEditorServer::handleDemoAction(const QString &action, const QVariantMap &payload) {
    if (action == "set_cheat") {
        m_cheats.insert(payload.value("key").toString(), payload.value("value"));
        emit snapshotChanged();
    } else if (action == "win_battle" || action == "lose_battle" || action == "escape_battle") {
        m_inBattle = false;
        m_enemies.clear();
        emit snapshotChanged();
    } else if (action == "add_gold") {
        m_gold = std::max(0, m_gold + payload.value("delta").toInt());
        emit snapshotChanged();
    } else if (action == "set_gold") {
        m_gold = std::max(0, payload.value("amount").toInt());
        emit snapshotChanged();
    } else if (action == "teleport") {
        m_mapId = payload.value("mapId", m_mapId).toInt();
        m_playerX = payload.value("x", m_playerX).toInt();
        m_playerY = payload.value("y", m_playerY).toInt();
        emit snapshotChanged();
    } else if (action == "eval_js") {
        const QString code = payload.value("code").toString();
        m_evalLog.append(QString("> %1\n(demo result)\n\n").arg(code));
        emit evalLogChanged();
    }
    m_lastMessage = tr("Applied (%1).").arg(action);
    m_lastError = false;
    emit feedbackChanged();
}
