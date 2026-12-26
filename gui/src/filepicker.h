#pragma once

#include <QObject>
#include <QString>
#include <functional>

// Abstract native file/folder picker so tests can inject a fake implementation.
class FilePicker : public QObject {
    Q_OBJECT

public:
    using Callback = std::function<void(const QString &path)>;

    explicit FilePicker(QObject *parent = nullptr) : QObject(parent) {}
    ~FilePicker() override = default;

    virtual void pickFile(const QString &title, const QString &startDir,
                          const QString &filterName, const QStringList &patterns,
                          Callback onPicked) = 0;
    virtual void pickDirectory(const QString &title, const QString &startDir,
                               Callback onPicked) = 0;
    virtual void saveFile(const QString &title, const QString &startDir,
                          const QString &suggestedName, const QString &filterName,
                          const QStringList &patterns, Callback onPicked) = 0;
};
