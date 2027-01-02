#include "rpgeditorserver.h"

#include <QCryptographicHash>
#include <QHostAddress>
#include <QDir>
#include <QDebug>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>
#include <QRegularExpression>
#include <QTimer>
#include <QUrl>
#include <QUuid>
#include <QtEndian>
#include <algorithm>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace {

constexpr const char *kWsGuid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
constexpr qsizetype kMinTokenLength = 16;
constexpr qsizetype kMaxHeaderBytes = 8192;
constexpr qsizetype kMaxFrameBytes = 1024 * 1024;

bool originAllowed(const QByteArray &raw, quint16 expectedPort) {
    const QString value = QString::fromUtf8(raw).trimmed();
    if (value.isEmpty())
        return false;
    if (value.compare(QStringLiteral("null"), Qt::CaseInsensitive) == 0)
        return true;
    if (QRegularExpression(QStringLiteral("\\s")).match(value).hasMatch())
        return false;
    const QUrl url(value, QUrl::StrictMode);
    if (!url.isValid() || !url.userInfo().isEmpty())
        return false;
    if (url.hasQuery() || url.hasFragment())
        return false;
    const QString scheme = url.scheme().toLower();
    if (scheme == QStringLiteral("file")) {
        return url.host().isEmpty() && url.port() < 0
               && (url.path().isEmpty() || url.path() == QStringLiteral("/"));
    }
    if (scheme == QStringLiteral("chrome-extension")) {
        static const QRegularExpression kExtIdRe(QStringLiteral("^[a-p]{32}$"));
        return url.port() < 0
               && (url.path().isEmpty() || url.path() == QStringLiteral("/"))
               && kExtIdRe.match(url.host().toLower()).hasMatch();
    }
    if (scheme != QStringLiteral("http") && scheme != QStringLiteral("https"))
        return false;
    const QString host = url.host().toLower();
    if (host != QStringLiteral("127.0.0.1") && host != QStringLiteral("localhost")
        && host != QStringLiteral("::1")) {
        return false;
    }
    if (!url.path().isEmpty() && url.path() != QStringLiteral("/"))
        return false;
    if (expectedPort == 0 || url.port() != static_cast<int>(expectedPort))
        return false;
    return true;
}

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

bool RpgEditorServer::loadOrCreateToken(QString &err) {
    err.clear();
    const QString envTok = qEnvironmentVariable("MIGAKI_LIVE_EDITOR_TOKEN").trimmed();
    if (!envTok.isEmpty()) {
        if (envTok.size() < kMinTokenLength) {
            err = QStringLiteral("MIGAKI_LIVE_EDITOR_TOKEN is shorter than 16 characters");
            return false;
        }
        m_token = envTok;
        return true;
    }
    const QString path = qEnvironmentVariableIsSet("MIGAKI_LIVE_EDITOR_TOKEN_FILE")
        ? qEnvironmentVariable("MIGAKI_LIVE_EDITOR_TOKEN_FILE")
        : QDir::homePath() + "/.cache/migaki/live-editor.token";
    const QByteArray nativePath = QFile::encodeName(path);
    const int existingFd = ::open(nativePath.constData(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (existingFd >= 0) {
        struct stat st{};
        if (::fstat(existingFd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != ::geteuid()) {
            ::close(existingFd);
            err = QStringLiteral("unsafe Live Editor token file %1").arg(path);
            return false;
        }
        if ((st.st_mode & 077) != 0 && ::fchmod(existingFd, 0600) != 0) {
            const QString why = QString::fromLocal8Bit(std::strerror(errno));
            ::close(existingFd);
            err = QStringLiteral("cannot secure Live Editor token file %1: %2").arg(path, why);
            return false;
        }
        QByteArray raw;
        char buf[512];
        while (raw.size() < 4096) {
            const ssize_t n = ::read(existingFd, buf, sizeof(buf));
            if (n < 0) {
                if (errno == EINTR)
                    continue;
                const QString why = QString::fromLocal8Bit(std::strerror(errno));
                ::close(existingFd);
                err = QStringLiteral("cannot read Live Editor token file %1: %2").arg(path, why);
                return false;
            }
            if (n == 0)
                break;
            raw.append(buf, static_cast<qsizetype>(n));
        }
        ::close(existingFd);
        const QString tok = QString::fromUtf8(raw).trimmed();
        if (tok.size() >= kMinTokenLength) {
            m_token = tok;
            return true;
        }
    } else if (errno != ENOENT) {
        err = QStringLiteral("cannot open Live Editor token file %1: %2")
                  .arg(path, QString::fromLocal8Bit(std::strerror(errno)));
        return false;
    }
    const QString tok = QUuid::createUuid().toString(QUuid::WithoutBraces)
                      + QUuid::createUuid().toString(QUuid::WithoutBraces);
    const QString dir = QFileInfo(path).absolutePath();
    if (!QDir().mkpath(dir)) {
        err = QStringLiteral("cannot create token directory %1").arg(dir);
        return false;
    }
    QByteArray tmpl = QFile::encodeName(path) + ".XXXXXX";
    const int fd = ::mkstemp(tmpl.data());
    if (fd < 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        return false;
    }
    ::fchmod(fd, 0600);
    const QByteArray bytes = tok.toUtf8();
    qint64 written = 0;
    while (written < bytes.size()) {
        const ssize_t n = ::write(fd, bytes.constData() + written,
                                  static_cast<size_t>(bytes.size() - written));
        if (n < 0) {
            if (errno == EINTR)
                continue;
            err = QString::fromLocal8Bit(std::strerror(errno));
            ::close(fd);
            ::unlink(tmpl.constData());
            return false;
        }
        written += n;
    }
    if (::fsync(fd) != 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        ::close(fd);
        ::unlink(tmpl.constData());
        return false;
    }
    if (::close(fd) != 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        ::unlink(tmpl.constData());
        return false;
    }
    ::chmod(tmpl.constData(), 0600);
    if (::rename(tmpl.constData(), QFile::encodeName(path).constData()) != 0) {
        err = QString::fromLocal8Bit(std::strerror(errno));
        ::unlink(tmpl.constData());
        return false;
    }
    m_token = tok;
    return true;
}

bool RpgEditorServer::constantTimeEquals(const QByteArray &expected, const QByteArray &supplied) {
    unsigned char diff = (expected.size() == supplied.size()) ? 0 : 1;
    for (qsizetype i = 0; i < expected.size(); ++i) {
        const unsigned char a = static_cast<unsigned char>(expected.at(i));
        const unsigned char b = i < supplied.size()
                                    ? static_cast<unsigned char>(supplied.at(i))
                                    : static_cast<unsigned char>(0);
        diff |= static_cast<unsigned char>(a ^ b);
    }
    return diff == 0;
}

bool RpgEditorServer::start(quint16 port) {
    if (m_server.isListening())
        return true;
    if (m_token.isEmpty()) {
        QString err;
        if (!loadOrCreateToken(err)) {
            qWarning().noquote() << "RpgEditorServer: could not persist auth token:" << err;
            emit toastRequested(tr("Could not create the Live Editor token: %1").arg(err), true);
            return false;
        }
    }
    if (m_token.size() < kMinTokenLength) {
        qWarning() << "RpgEditorServer: auth token is too short";
        emit toastRequested(tr("Could not create the Live Editor token: token is too short"), true);
        return false;
    }
    const bool ok = m_server.listen(QHostAddress::LocalHost, port);
    if (!ok)
        qWarning().noquote() << "RpgEditorServer: listen failed:" << m_server.errorString();
    emit connectionChanged();
    return ok;
}

void RpgEditorServer::stop() {
    if (m_client) {
        QObject::disconnect(m_client, nullptr, this, nullptr);
        m_client->close();
        m_client->deleteLater();
        m_client = nullptr;
    }
    m_handshakeDone = false;
    m_recvBuf.clear();
    m_fragBuf.clear();
    m_fragOpcode = 0;
    m_token.clear();
    if (m_server.isListening())
        m_server.close();
    clearClientState();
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

void RpgEditorServer::rejectCurrentLater(QTcpSocket *sock, const QByteArray &status) {
    QPointer<QTcpSocket> guard(sock);
    if (!sock)
        return;
    if (sock == m_client) {
        QObject::disconnect(sock, nullptr, this, nullptr);
        m_client = nullptr;
        m_handshakeDone = false;
        m_recvBuf.clear();
        m_fragBuf.clear();
        m_fragOpcode = 0;
        clearClientState();
        emit connectionChanged();
    }
    QTimer::singleShot(0, this, [guard, status]() {
        if (!guard)
            return;
        guard->write(status);
        guard->flush();
        guard->disconnectFromHost();
        guard->close();
        guard->deleteLater();
    });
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
        QTimer::singleShot(m_handshakeTimeoutMs, this, [this, guard]() {
            if (guard && guard == m_client && !m_handshakeDone)
                rejectCurrentLater(guard.data(), "HTTP/1.1 408 Request Timeout\r\n\r\n");
        });
    }
}

void RpgEditorServer::onDisconnected() {
    if (!m_client || sender() != m_client)
        return;
    m_client->deleteLater();
    m_client = nullptr;
    m_handshakeDone = false;
    m_recvBuf.clear();
    m_fragBuf.clear();
    m_fragOpcode = 0;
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
    emit partyChanged();
    emit enemiesChanged();
    emit cheatsChanged();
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
        if (m_recvBuf.size() > kMaxHeaderBytes) {
            rejectCurrentLater(m_client, "HTTP/1.1 431 Request Header Fields Too Large\r\n\r\n");
            return;
        }
        if (!tryCompleteHandshake())
            return;
        if (!m_client)
            return;
    }
    constexpr qsizetype kMaxRecvBufBytes = 8 * 1024 * 1024;
    if (m_recvBuf.size() > kMaxRecvBufBytes) {
        m_recvBuf.clear();
        QByteArray closePayload(2, '\0');
        closePayload[0] = static_cast<char>(0x03);
        closePayload[1] = static_cast<char>(0xF1); // 1009 Message Too Big
        rejectCurrentLater(m_client, encodeTextFrame(closePayload, 0x8));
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
        rejectCurrentLater(m_client, "HTTP/1.1 404 Not Found\r\n\r\n");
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
            else if (key == "origin")
                originOk = originAllowed(val, m_server.serverPort());
        }
    }
    if (!originOk) {
        rejectCurrentLater(m_client, "HTTP/1.1 403 Forbidden\r\n\r\n");
        return false;
    }
    const QByteArray expectedToken = m_token.toUtf8();
    const bool hasQueryToken = !queryToken.isEmpty();
    const bool hasHeaderToken = !headerToken.isEmpty();
    const bool tokenShapeOk = expectedToken.size() >= kMinTokenLength
                              && (hasQueryToken || hasHeaderToken);
    const bool queryOk = !hasQueryToken || constantTimeEquals(expectedToken, queryToken);
    const bool headerOk = !hasHeaderToken || constantTimeEquals(expectedToken, headerToken);
    if (!tokenShapeOk || !queryOk || !headerOk) {
        rejectCurrentLater(m_client, "HTTP/1.1 401 Unauthorized\r\n\r\n");
        return false;
    }
    if (wsKey.isEmpty()) {
        rejectCurrentLater(m_client, "HTTP/1.1 400 Bad Request\r\n\r\n");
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
    qsizetype offset = 0;
    const qsizetype total = m_recvBuf.size();
    while (m_client && total - offset >= 2) {
        const auto *b = reinterpret_cast<const unsigned char *>(m_recvBuf.constData() + offset);
        const bool fin = (b[0] & 0x80) != 0;
        const quint8 opcode = b[0] & 0x0F;
        const bool masked = (b[1] & 0x80) != 0;
        quint64 payloadLen = b[1] & 0x7F;
        qsizetype pos = 2;

        if (payloadLen == 126) {
            if (total - offset < pos + 2)
                break;
            quint16 v = 0;
            std::memcpy(&v, b + pos, 2);
            payloadLen = qFromBigEndian(v);
            pos += 2;
        } else if (payloadLen == 127) {
            if (total - offset < pos + 8)
                break;
            quint64 v = 0;
            std::memcpy(&v, b + pos, 8);
            payloadLen = qFromBigEndian(v);
            pos += 8;
        }

        // Reject oversized frames with RFC 6455 Close status 1009 (Message Too Big).
        if (payloadLen > static_cast<quint64>(kMaxFrameBytes)) {
            m_recvBuf.clear();
            QByteArray closePayload(2, '\0');
            closePayload[0] = static_cast<char>(0x03);
            closePayload[1] = static_cast<char>(0xF1);
            rejectCurrentLater(m_client, encodeTextFrame(closePayload, 0x8));
            return;
        }

        unsigned char maskKey[4] = {0, 0, 0, 0};
        if (masked) {
            if (total - offset < pos + 4)
                break;
            std::memcpy(maskKey, b + pos, 4);
            pos += 4;
        }

        if (static_cast<quint64>(total - offset - pos) < payloadLen)
            break;

        QByteArray payload = m_recvBuf.mid(offset + pos, static_cast<qsizetype>(payloadLen));
        offset += pos + static_cast<qsizetype>(payloadLen);

        if (masked) {
            for (qsizetype i = 0; i < payload.size(); ++i)
                payload[i] = static_cast<char>(static_cast<unsigned char>(payload[i]) ^ maskKey[i & 3]);
        }

        if (opcode == 0x8) { // Close
            m_recvBuf.remove(0, offset);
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
        if (m_fragBuf.size() > kMaxFrameBytes) {
            m_recvBuf.clear();
            QByteArray closePayload(2, '\0');
            closePayload[0] = static_cast<char>(0x03);
            closePayload[1] = static_cast<char>(0xF1);
            rejectCurrentLater(m_client, encodeTextFrame(closePayload, 0x8));
            return;
        }

        if (fin && m_fragOpcode == 0x1) {
            const QByteArray complete = m_fragBuf;
            m_fragBuf.clear();
            m_fragOpcode = 0;
            handleTextMessage(complete);
        }
    }
    if (offset > 0) {
        if (offset >= m_recvBuf.size())
            m_recvBuf.clear();
        else
            m_recvBuf.remove(0, offset);
    }
}

void RpgEditorServer::handleTextMessage(const QByteArray &utf8) {
    const auto doc = QJsonDocument::fromJson(utf8);
    if (!doc.isObject())
        return;
    const QJsonObject obj = doc.object();
    const QString type = obj.value("type").toString();

    if (type == "snapshot") {
        const bool nextReady = obj.value("ready").toBool();
        const QString nextTitle = obj.value("gameTitle").toString();
        const QString nextEngine = obj.value("engine").toString();
        const bool nextInBattle = obj.value("inBattle").toBool();
        const int nextGold = obj.value("gold").toInt();
        const int nextMapId = obj.value("mapId").toInt();
        const QString nextMapName = obj.value("mapName").toString();
        const int nextX = obj.value("playerX").toInt();
        const int nextY = obj.value("playerY").toInt();
        const bool scalarChanged = (nextReady != m_ready || nextTitle != m_gameTitle
                                    || nextEngine != m_engine || nextInBattle != m_inBattle
                                    || nextGold != m_gold || nextMapId != m_mapId
                                    || nextMapName != m_mapName || nextX != m_playerX
                                    || nextY != m_playerY);
        if (scalarChanged) {
            m_ready = nextReady;
            m_gameTitle = nextTitle;
            m_engine = nextEngine;
            m_inBattle = nextInBattle;
            m_gold = nextGold;
            m_mapId = nextMapId;
            m_mapName = nextMapName;
            m_playerX = nextX;
            m_playerY = nextY;
            emit snapshotChanged();
        }
        const QVariantList nextParty = obj.value("party").toArray().toVariantList();
        if (nextParty != m_party) {
            m_party = nextParty;
            emit partyChanged();
        }
        const QVariantList nextEnemies = obj.value("enemies").toArray().toVariantList();
        if (nextEnemies != m_enemies) {
            m_enemies = nextEnemies;
            emit enemiesChanged();
        }
        if (obj.value("cheats").isObject()) {
            const QVariantMap nextCheats = obj.value("cheats").toObject().toVariantMap();
            if (nextCheats != m_cheats) {
                m_cheats = nextCheats;
                emit cheatsChanged();
            }
        }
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
    emit partyChanged();
    emit enemiesChanged();
    emit cheatsChanged();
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
        emit cheatsChanged();
    } else if (action == "win_battle" || action == "lose_battle" || action == "escape_battle") {
        m_inBattle = false;
        m_enemies.clear();
        emit snapshotChanged();
        emit enemiesChanged();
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
