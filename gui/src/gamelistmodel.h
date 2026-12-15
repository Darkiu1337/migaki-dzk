#pragma once

#include <QAbstractListModel>
#include <QList>
#include <QString>
#include <QVariantList>

struct GameRow {
    QString gid;
    QString name;
    QString nameLower;
    QString runner;
    QString runnerLabel;
    QString variant;
    QString modeTag;
    QString path;
    QString icon;
    bool shadersOn = true;
    bool upscaleOn = false;
    bool translateOn = false;
    bool running = false;
    bool missing = false;

    bool operator==(const GameRow &o) const {
        return gid == o.gid
            && name == o.name
            && runner == o.runner
            && runnerLabel == o.runnerLabel
            && variant == o.variant
            && modeTag == o.modeTag
            && path == o.path
            && icon == o.icon
            && shadersOn == o.shadersOn
            && upscaleOn == o.upscaleOn
            && translateOn == o.translateOn
            && running == o.running
            && missing == o.missing;
    }
};

// Diff-aware QAbstractListModel for the game library sidebar.
// In-place updates emit dataChanged() instead of resetting the ListView,
// preventing delegate destruction/recreation and scroll jumps on every toggle.
class GameListModel : public QAbstractListModel {
    Q_OBJECT
    Q_PROPERTY(int count READ count NOTIFY countChanged)

public:
    enum Roles {
        GidRole = Qt::UserRole + 1,
        NameRole,
        RunnerRole,
        RunnerLabelRole,
        VariantRole,
        ModeTagRole,
        PathRole,
        IconRole,
        ShadersOnRole,
        UpscaleOnRole,
        TranslateOnRole,
        RunningRole,
        MissingRole,
    };

    explicit GameListModel(QObject *parent = nullptr);

    int rowCount(const QModelIndex &parent = QModelIndex()) const override;
    QVariant data(const QModelIndex &index, int role = Qt::DisplayRole) const override;
    QHash<int, QByteArray> roleNames() const override;

    int count() const { return m_rows.size(); }
    QString gidAt(int row) const;
    int indexOfGid(const QString &gid) const;
    QVariantList toVariantList() const;

    // Applies surgical updates when row order matches or differs by a single
    // insert/remove; falls back to reset only for bulk changes (e.g. search).
    bool sync(QList<GameRow> nextRows);

signals:
    void countChanged();

private:
    QList<GameRow> m_rows;
};
