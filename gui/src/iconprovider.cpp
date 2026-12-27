#include "iconprovider.h"

#include <QHash>
#include <QPainter>
#include <QSvgRenderer>
#include <algorithm>

namespace {

const QHash<QString, QByteArray> &iconPaths() {
    static const QHash<QString, QByteArray> paths{
        {"play", "<polygon points='6 3 20 12 6 21 6 3'/>"},
        {"square", "<rect x='5' y='5' width='14' height='14' rx='2'/>"},
        {"plus", "<path d='M5 12h14'/><path d='M12 5v14'/>"},
        {"folder", "<path d='M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z'/>"},
        {"trash", "<path d='M3 6h18'/><path d='M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6'/><path d='M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2'/>"},
        {"settings", "<circle cx='12' cy='12' r='3'/><path d='M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z'/>"},
        {"search", "<circle cx='11' cy='11' r='8'/><path d='m21 21-4.3-4.3'/>"},
        {"x", "<path d='M18 6 6 18'/><path d='m6 6 12 12'/>"},
        {"chevron-right", "<path d='m9 18 6-6-6-6'/>"},
        {"chevron-down", "<path d='m6 9 6 6 6-6'/>"},
        {"check", "<path d='M20 6 9 17l-5-5'/>"},
        {"alert", "<path d='m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z'/><path d='M12 9v4'/><path d='M12 17h.01'/>"},
        {"sparkles", "<path d='m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z'/>"},
        {"sliders", "<path d='M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3M14 2v4M8 10v4M16 18v4'/>"},
        {"terminal", "<polyline points='4 17 10 11 4 5'/><line x1='12' x2='20' y1='19' y2='19'/>"},
        {"wrench", "<path d='M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z'/>"},
        {"cpu", "<rect x='4' y='4' width='16' height='16' rx='2'/><rect x='9' y='9' width='6' height='6' rx='1'/><path d='M15 2v2M15 20v2M2 15h2M2 9h2M20 15h2M20 9h2M9 2v2M9 20v2'/>"},
        {"globe", "<circle cx='12' cy='12' r='10'/><path d='M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20'/><path d='M2 12h20'/>"},
        {"refresh", "<path d='M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8'/><path d='M21 3v5h-5'/><path d='M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16'/><path d='M8 16H3v5'/>"},
        {"help", "<circle cx='12' cy='12' r='10'/><path d='M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3'/><path d='M12 17h.01'/>"},
        {"eye", "<path d='M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z'/><circle cx='12' cy='12' r='3'/>"},
        {"code", "<polyline points='16 18 22 12 16 6'/><polyline points='8 6 2 12 8 18'/>"},
        {"copy", "<rect x='9' y='9' width='13' height='13' rx='2'/><path d='M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1'/>"},
        {"external-link", "<path d='M15 3h6v6'/><path d='M10 14 21 3'/><path d='M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6'/>"},
        {"split", "<rect x='3' y='3' width='18' height='18' rx='2'/><path d='M12 3v18'/>"},
        {"pause", "<rect x='6' y='4' width='4' height='16' rx='1'/><rect x='14' y='4' width='4' height='16' rx='1'/>"},
        {"lock", "<rect x='3' y='11' width='18' height='11' rx='2'/><path d='M7 11V7a5 5 0 0 1 10 0v4'/>"},
        {"unlock", "<rect x='3' y='11' width='18' height='11' rx='2'/><path d='M7 11V7a5 5 0 0 1 9.9-1'/>"},
        {"undo", "<path d='M3 7v6h6'/><path d='M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13'/>"},
        {"download", "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><polyline points='7 10 12 15 17 10'/><line x1='12' x2='12' y1='15' y2='3'/>"},
        {"upload", "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><polyline points='17 8 12 3 7 8'/><line x1='12' x2='12' y1='3' y2='15'/>"},
        {"link", "<path d='M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71'/><path d='M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71'/>"},
        {"grid", "<rect x='3' y='3' width='7' height='7'/><rect x='14' y='3' width='7' height='7'/><rect x='14' y='14' width='7' height='7'/><rect x='3' y='14' width='7' height='7'/>"},
        {"star", "<polygon points='12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2'/>"},
        {"star-filled", "<polygon fill='currentColor' points='12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2'/>"},
        {"tag", "<path d='M12 2H2v10l9.29 9.29c.94.94 2.48.94 3.42 0l6.58-6.58c.94-.94.94-2.48 0-3.42L12 2Z'/><path d='M7 7h.01'/>"},
        {"archive", "<rect width='20' height='5' x='2' y='3' rx='1'/><path d='M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8'/><path d='M10 12h4'/>"},
        {"book", "<path d='M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20'/>"},
        {"bookmark", "<path d='m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z'/>"},
        {"filter", "<polygon points='22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3'/>"},
        {"sort", "<path d='m3 16 4 4 4-4'/><path d='M7 20V4'/><path d='m21 8-4-4-4 4'/><path d='M17 4v16'/>"},
        {"arrow-up-circle", "<circle cx='12' cy='12' r='10'/><path d='m16 12-4-4-4 4'/><path d='M12 16V8'/>"},
        {"image", "<rect width='18' height='18' x='3' y='3' rx='2' ry='2'/><circle cx='9' cy='9' r='2'/><path d='m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21'/>"},
    };
    return paths;
}

} // namespace

IconImageProvider::IconImageProvider()
    : QQuickImageProvider(QQuickImageProvider::Image) {
    m_cache.setMaxCost(1024); // ~1 MB of rendered crisp icons
}

QImage IconImageProvider::requestImage(const QString &id, QSize *size, const QSize &requestedSize) {
    // Format: <name>/<px>/<rrggbb>
    const QStringList parts = id.split('/');
    if (parts.isEmpty())
        return {};
    const QString name = parts[0];
    int px = (parts.size() >= 2) ? parts[1].toInt() : 28;
    if (px <= 0)
        px = requestedSize.isValid() ? std::max(requestedSize.width(), requestedSize.height()) : 28;
    px = std::clamp(px, 12, 128);
    const QString color = (parts.size() >= 3 && parts[2].size() == 6)
                              ? parts[2].toLower()
                              : QStringLiteral("e4e4e7");

    const QString key = QString("%1/%2/%3").arg(name).arg(px).arg(color);
    {
        QMutexLocker lock(&m_mutex);
        if (const QImage *hit = m_cache.object(key)) {
            if (size)
                *size = hit->size();
            return *hit;
        }
    }

    const QByteArray body = iconPaths().value(name);
    if (body.isEmpty())
        return {};

    QByteArray svg;
    svg.reserve(220 + body.size());
    svg += "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' width='24' height='24' "
           "fill='none' stroke='#";
    svg += color.toLatin1();
    svg += "' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'>";
    svg += body;
    svg.replace("currentColor", "#" + color.toLatin1());
    svg += "</svg>";

    QImage img(px, px, QImage::Format_ARGB32_Premultiplied);
    img.fill(Qt::transparent);
    QSvgRenderer renderer(svg);
    QPainter painter(&img);
    painter.setRenderHint(QPainter::Antialiasing, true);
    renderer.render(&painter, QRectF(0, 0, px, px));
    painter.end();

    if (size)
        *size = img.size();
    const int costKb = std::max(1, static_cast<int>(img.sizeInBytes() / 1024));
    {
        QMutexLocker lock(&m_mutex);
        m_cache.insert(key, new QImage(img), costKb);
    }
    return img;
}
