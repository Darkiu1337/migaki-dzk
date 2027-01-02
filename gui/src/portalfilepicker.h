#pragma once

#include "filepicker.h"

#include <QDBusObjectPath>
#include <QDBusServiceWatcher>
#include <QVariantMap>

// Native xdg-desktop-portal FileChooser over D-Bus (never QFileDialog or
// QtQuick.Dialogs), resilient to portal restarts mid-dialog.
class PortalFilePicker : public FilePicker {
    Q_OBJECT

public:
    explicit PortalFilePicker(QObject *parent = nullptr);
    ~PortalFilePicker() override = default;

    void pickFile(const QString &title, const QString &startDir,
                  const QString &filterName, const QStringList &patterns,
                  Callback onPicked) override;
    void pickDirectory(const QString &title, const QString &startDir,
                       Callback onPicked) override;
    void saveFile(const QString &title, const QString &startDir,
                  const QString &suggestedName, const QString &filterName,
                  const QStringList &patterns, Callback onPicked) override;

private slots:
    void onPortalResponse(uint response, const QVariantMap &results);

private:
    void openChooser(const QString &method, const QString &title, const QString &startDir,
                     bool directory, const QString &suggestedName,
                     const QString &filterName, const QStringList &patterns,
                     Callback onPicked);
    void finish(const QString &path);
    void disconnectRequest();

    QDBusServiceWatcher m_watcher;
    QString m_requestPath;
    Callback m_callback;
    int m_tokenCounter = 0;
    quint64 m_requestSeq = 0;
};
