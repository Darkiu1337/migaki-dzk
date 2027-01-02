#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QString>

namespace migaki::backend_detail {

QByteArray fileContentHash(const QString &path);
bool isArchivedGame(const QJsonObject &g);
bool hasCatalogData(const QJsonObject &g);
QString normalizeCatalogVersion(const QString &raw);
bool catalogVersionsDiffer(const QString &installed, const QString &latest, const QString &ignored = {});
QString dlsitePendingUpdateDate(const QJsonObject &cat);
bool catalogHasUpdate(const QJsonObject &cat);
QString validateLaunchEnvText(const QString &raw);
QString validateLaunchArgsText(const QString &raw);
QJsonObject defaultCatalogObj();
QString utcNowIso();
QString guessProviderFromRef(const QString &ref);
QString buildSourceUrl(const QString &provider, const QString &idOrUrl);
QString extractSourceId(const QString &provider, const QString &idOrUrl);
bool isBenignLogLine(const QString &line);
QString runnerBadge(const QString &runner);

} // namespace migaki::backend_detail
