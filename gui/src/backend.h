#pragma once

#include "jsonstore.h"
#include <QAbstractListModel>
#include <QByteArray>
#include <QEventLoopLocker>
#include <QFile>
#include <QHash>
#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QSet>
#include <QStringList>
#include <QTimer>
#include <QVariantList>
#include <QVariantMap>
#include <functional>
#include <memory>

class FilePicker;
class GameListModel;
class MemoryScanner;
class QFileSystemWatcher;
class RpgEditorServer;
class Theme;
class Translator;

// Owns Migaki's library store, runner orchestration, per-runner AniShade tools,
// live process logs, and system probes. All heavy/external work runs off the
// GUI thread via a persistent Python RPC worker and asynchronous QProcess calls.
class Backend : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantList games READ games NOTIFY gamesChanged)
    Q_PROPERTY(QAbstractListModel *gamesModel READ gamesModel CONSTANT)
    Q_PROPERTY(int totalGameCount READ totalGameCount NOTIFY gamesChanged)
    Q_PROPERTY(QString selectedGid READ selectedGid NOTIFY selectionChanged)
    Q_PROPERTY(QVariantMap selectedGame READ selectedGame NOTIFY selectionChanged)
    Q_PROPERTY(QVariantMap selectedTools READ selectedTools NOTIFY toolsChanged)
    Q_PROPERTY(bool toolsBusy READ toolsBusy NOTIFY toolsChanged)
    Q_PROPERTY(bool unrenBusy READ unrenBusy NOTIFY unrenChanged)
    Q_PROPERTY(QString unrenLog READ unrenLog NOTIFY unrenChanged)
    Q_PROPERTY(bool decryptBusy READ decryptBusy NOTIFY decryptChanged)
    Q_PROPERTY(QString decryptLog READ decryptLog NOTIFY decryptChanged)
    Q_PROPERTY(QObject *rpgEditor READ rpgEditor CONSTANT)
    Q_PROPERTY(QObject *memoryScanner READ memoryScanner CONSTANT)
    Q_PROPERTY(QVariantList variants READ variants NOTIFY catalogChanged)
    Q_PROPERTY(QVariantList upscaleFilters READ upscaleFilters NOTIFY catalogChanged)
    Q_PROPERTY(QVariantMap appMeta READ appMeta NOTIFY catalogChanged)
    Q_PROPERTY(QStringList gpus READ gpus NOTIFY systemChanged)
    Q_PROPERTY(QStringList locales READ locales CONSTANT)
    Q_PROPERTY(QVariantList protons READ protons NOTIFY systemChanged)
    Q_PROPERTY(QVariantMap settings READ settings NOTIFY settingsChanged)
    Q_PROPERTY(QString language READ language NOTIFY languageChanged)
    Q_PROPERTY(QString themeMode READ themeMode NOTIFY themeModeChanged)
    Q_PROPERTY(QString fontFamily READ fontFamily NOTIFY fontFamilyChanged)
    Q_PROPERTY(bool gamescopeInstalled READ gamescopeInstalled NOTIFY systemChanged)
    Q_PROPERTY(bool running READ running NOTIFY runningChanged)
    Q_PROPERTY(QString runningGid READ runningGid NOTIFY runningChanged)
    Q_PROPERTY(QString runningName READ runningName NOTIFY runningChanged)
    Q_PROPERTY(QString runningModeLabel READ runningModeLabel NOTIFY runningChanged)
    Q_PROPERTY(QString statusText READ statusText NOTIFY statusChanged)
    Q_PROPERTY(QStringList corruptStores READ corruptStores NOTIFY storesChanged)
    Q_PROPERTY(QString logText READ logText NOTIFY logChanged)
    Q_PROPERTY(QString commandPreview READ commandPreview NOTIFY previewChanged)
    Q_PROPERTY(bool previewActive READ previewActive WRITE setPreviewActive NOTIFY previewActiveChanged)
    Q_PROPERTY(int activeTab READ activeTab WRITE setActiveTab NOTIFY activeTabChanged)
    Q_PROPERTY(QString searchQuery READ searchQuery WRITE setSearchQuery NOTIFY searchChanged)
    Q_PROPERTY(QString availabilityFilter READ availabilityFilter WRITE setAvailabilityFilter NOTIFY catalogFilterChanged)
    Q_PROPERTY(QString userStatusFilter READ userStatusFilter WRITE setUserStatusFilter NOTIFY catalogFilterChanged)
    Q_PROPERTY(QString devStatusFilter READ devStatusFilter WRITE setDevStatusFilter NOTIFY catalogFilterChanged)
    Q_PROPERTY(QString runnerFilter READ runnerFilter WRITE setRunnerFilter NOTIFY catalogFilterChanged)
    Q_PROPERTY(QString tagFilter READ tagFilter WRITE setTagFilter NOTIFY catalogFilterChanged)
    Q_PROPERTY(QVariantList availableTags READ availableTags NOTIFY gamesChanged)
    Q_PROPERTY(bool favoriteOnly READ favoriteOnly WRITE setFavoriteOnly NOTIFY catalogFilterChanged)
    Q_PROPERTY(bool updatesOnly READ updatesOnly WRITE setUpdatesOnly NOTIFY catalogFilterChanged)
    Q_PROPERTY(QString sortBy READ sortBy WRITE setSortBy NOTIFY catalogFilterChanged)
    Q_PROPERTY(int activeFilterCount READ activeFilterCount NOTIFY catalogFilterChanged)
    Q_PROPERTY(int installedCount READ installedCount NOTIFY gamesChanged)
    Q_PROPERTY(int archivedCount READ archivedCount NOTIFY gamesChanged)
    Q_PROPERTY(int updatesAvailableCount READ updatesAvailableCount NOTIFY gamesChanged)
    Q_PROPERTY(bool autoCheckUpdates READ autoCheckUpdates WRITE setAutoCheckUpdates NOTIFY settingsChanged)
    Q_PROPERTY(bool batchMode READ batchMode WRITE setBatchMode NOTIFY batchChanged)
    Q_PROPERTY(int batchSelectedCount READ batchSelectedCount NOTIFY batchChanged)
    Q_PROPERTY(QVariantMap savesState READ savesState NOTIFY savesChanged)
    Q_PROPERTY(bool savesBusy READ savesBusy NOTIFY savesChanged)
    Q_PROPERTY(QVariantMap prefixInfo READ prefixInfo NOTIFY prefixChanged)
    Q_PROPERTY(bool prefixBusy READ prefixBusy NOTIFY prefixChanged)
    Q_PROPERTY(bool prefixToolRunning READ prefixToolRunning NOTIFY prefixChanged)
    Q_PROPERTY(QString prefixToolLog READ prefixToolLog NOTIFY prefixChanged)
    Q_PROPERTY(bool portableBusy READ portableBusy NOTIFY portableChanged)
    Q_PROPERTY(QVariantMap importPreview READ importPreview NOTIFY portableChanged)
    Q_PROPERTY(bool desktopShortcutExists READ desktopShortcutExists NOTIFY desktopShortcutChanged)
    Q_PROPERTY(bool catalogSearchBusy READ catalogSearchBusy NOTIFY catalogSearchChanged)
    Q_PROPERTY(QVariantList catalogSearchResults READ catalogSearchResults NOTIFY catalogSearchChanged)
    Q_PROPERTY(QString catalogSearchError READ catalogSearchError NOTIFY catalogSearchChanged)
    Q_PROPERTY(bool catalogLocalBusy READ catalogLocalBusy NOTIFY catalogStateChanged)
    Q_PROPERTY(bool catalogUpdatesBusy READ catalogUpdatesBusy NOTIFY catalogStateChanged)
    Q_PROPERTY(bool catalogEnrichBusy READ catalogEnrichBusy NOTIFY catalogStateChanged)
    Q_PROPERTY(bool autoEnrichNewGames READ autoEnrichNewGames WRITE setAutoEnrichNewGames NOTIFY settingsChanged)
    Q_PROPERTY(bool f95CookieConfigured READ f95CookieConfigured NOTIFY providerAuthChanged)
    Q_PROPERTY(bool f95TestBusy READ f95TestBusy NOTIFY providerAuthChanged)
    Q_PROPERTY(QString f95TestStatus READ f95TestStatus NOTIFY providerAuthChanged)
    Q_PROPERTY(QString f95TestError READ f95TestError NOTIFY providerAuthChanged)
    Q_PROPERTY(bool doctorRunning READ doctorRunning NOTIFY doctorChanged)
    Q_PROPERTY(QVariantList doctorRows READ doctorRows NOTIFY doctorChanged)
    Q_PROPERTY(QVariantMap activePrompt READ activePrompt NOTIFY promptChanged)
    Q_PROPERTY(QString toastMessage READ toastMessage NOTIFY toastChanged)
    Q_PROPERTY(bool toastIsError READ toastIsError NOTIFY toastChanged)
    Q_PROPERTY(QVariantMap updateState READ updateState NOTIFY updateStateChanged)
    Q_PROPERTY(QVariantMap updateF95State READ updateF95State NOTIFY updateF95StateChanged)
    Q_PROPERTY(QVariantList updateCascadeItems READ updateCascadeItems NOTIFY updateCascadeItemsChanged)
    Q_PROPERTY(bool cascadeAvailable READ cascadeAvailable NOTIFY updateCascadeItemsChanged)
    Q_PROPERTY(QVariantMap updateJobsState READ updateJobsState NOTIFY updateJobsStateChanged)
    Q_PROPERTY(QVariantMap addDraft READ addDraft NOTIFY addDraftChanged)
    Q_PROPERTY(bool addBusy READ addBusy NOTIFY addDraftChanged)
    Q_PROPERTY(QVariantMap folderScan READ folderScan NOTIFY folderScanChanged)

public:
    explicit Backend(const QString &repoRoot = {}, const QString &configDir = {},
                     FilePicker *picker = nullptr, QObject *parent = nullptr,
                     bool demoMode = false);
    ~Backend() override;

    QString repoRoot() const { return m_repoRoot; }
    QString configDir() const { return m_configDir; }
    QString gamesJsonPath() const;
    QString configJsonPath() const;
    QString upscaleJsonPath() const;

    QVariantList games() const;
    QAbstractListModel *gamesModel() const;
    int totalGameCount() const { return m_games.size(); }
    QString selectedGid() const { return m_selectedGid; }
    QVariantMap selectedGame() const { return m_selectedGameCache; }
    QVariantMap selectedTools() const { return m_selectedTools; }
    bool toolsBusy() const { return m_toolsBusy; }
    bool unrenBusy() const { return m_unrenBusy; }
    QString unrenLog() const { return m_unrenLog; }
    bool decryptBusy() const { return m_decryptBusy; }
    QString decryptLog() const { return m_decryptLog; }
    QObject *rpgEditor() const;
    QObject *memoryScanner() const;
    bool startLiveEditorServer(quint16 port = 6678);
    QVariantList variants() const { return m_variants; }
    QVariantList upscaleFilters() const { return m_upscaleFilters; }
    QVariantMap appMeta() const { return m_appMeta; }
    QStringList gpus() const { return m_gpus; }
    QStringList locales() const;
    QVariantList protons() const { return m_protons; }
    QVariantMap settings() const { return m_settings; }
    QString language() const { return m_language; }
    QString themeMode() const { return m_themeMode; }
    QString fontFamily() const { return m_fontFamily; }
    void setTranslator(Translator *translator);
    void setTheme(Theme *theme);
    bool gamescopeInstalled() const { return m_gamescopeInstalled; }
    bool running() const { return m_gameProc != nullptr; }
    QString runningGid() const { return m_runningGid; }
    QString runningName() const { return m_runningName; }
    QString runningModeLabel() const { return m_runningModeLabel; }
    QStringList corruptStores() const;
    QString statusText() const { return m_statusText; }
    QString logText() const;
    QString commandPreview() const { return m_commandPreview; }
    bool previewActive() const { return m_previewActive; }
    int activeTab() const { return m_activeTab; }
    void setActiveTab(int tab);
    QString searchQuery() const { return m_searchQuery; }
    QString availabilityFilter() const { return m_availabilityFilter; }
    QString userStatusFilter() const { return m_userStatusFilter; }
    QString devStatusFilter() const { return m_devStatusFilter; }
    QString runnerFilter() const { return m_runnerFilter; }
    QString tagFilter() const { return m_tagFilter; }
    QVariantList availableTags() const { return m_availableTags; }
    bool favoriteOnly() const { return m_favoriteOnly; }
    bool updatesOnly() const { return m_updatesOnly; }
    QString sortBy() const { return m_sortBy; }
    int activeFilterCount() const;
    int installedCount() const { return m_installedCount; }
    int archivedCount() const { return m_archivedCount; }
    int updatesAvailableCount() const { return m_updatesAvailableCount; }
    bool autoCheckUpdates() const { return m_autoCheckUpdates; }
    void setAutoCheckUpdates(bool enabled);
    bool batchMode() const { return m_batchMode; }
    int batchSelectedCount() const { return m_batchSelectedGids.size(); }
    QVariantMap savesState() const { return m_savesState; }
    bool savesBusy() const { return m_savesBusyGids.contains(m_selectedGid); }
    QVariantMap prefixInfo() const { return m_prefixInfo; }
    bool prefixBusy() const { return m_prefixBusyGids.contains(m_selectedGid); }
    bool prefixToolRunning() const { return m_prefixCmdResolving || m_prefixToolProc != nullptr; }
    QString prefixToolLog() const { return m_prefixToolLog; }
    bool portableBusy() const { return m_portableBusy; }
    QVariantMap importPreview() const { return m_importPreview; }
    bool desktopShortcutExists() const { return m_desktopShortcutExists; }
    bool catalogSearchBusy() const { return m_catalogSearchBusy; }
    QVariantList catalogSearchResults() const { return m_catalogSearchResults; }
    QString catalogSearchError() const { return m_catalogSearchError; }
    bool catalogLocalBusy() const { return m_catalogLocalBusy; }
    bool catalogUpdatesBusy() const { return m_catalogUpdatesBusy; }
    bool catalogEnrichBusy() const { return m_catalogEnrichBusy; }
    bool autoEnrichNewGames() const { return m_autoEnrichNewGames; }
    void setAutoEnrichNewGames(bool enabled);
    bool f95CookieConfigured() const { return m_f95CookieConfigured; }
    bool f95TestBusy() const { return m_f95TestBusy; }
    QString f95TestStatus() const { return m_f95TestStatus; }
    QString f95TestError() const { return m_f95TestError; }
    bool doctorRunning() const { return m_doctorProc != nullptr; }
    QVariantList doctorRows() const { return m_doctorRows; }
    QVariantMap activePrompt() const { return m_activePrompt; }
    QString toastMessage() const { return m_toastMessage; }
    bool toastIsError() const { return m_toastIsError; }
    QVariantMap updateState() const { return m_updateState; }
    QVariantMap updateF95State() const { return m_updateF95State; }
    QVariantList updateCascadeItems() const { return m_updateCascadeItems; }
    bool cascadeAvailable() const { return m_cascadeAvailable; }
    QVariantMap updateJobsState() const { return m_updateJobsState; }
    QVariantMap addDraft() const { return m_addDraft; }
    bool addBusy() const { return m_addBusy; }
    QVariantMap folderScan() const { return m_folderScan; }

    void setSearchQuery(const QString &query);
    void setPreviewActive(bool active);
    void setAvailabilityFilter(const QString &filter);
    void setUserStatusFilter(const QString &status);
    void setDevStatusFilter(const QString &status);
    void setRunnerFilter(const QString &runner);
    void setTagFilter(const QString &tag);
    void setFavoriteOnly(bool enabled);
    void setUpdatesOnly(bool enabled);
    void setSortBy(const QString &sort);
    Q_INVOKABLE void clearCatalogFilters();
    Q_INVOKABLE void setBatchMode(bool enabled);
    Q_INVOKABLE void toggleBatchSelect(const QString &gid);
    Q_INVOKABLE void selectAllFiltered();
    Q_INVOKABLE void clearBatchSelection();
    Q_INVOKABLE bool applyBatchUpdate(const QVariantMap &changes);
    Q_INVOKABLE bool setGamescopeArgs(const QString &args);
    Q_INVOKABLE void refreshSaves();
    Q_INVOKABLE void openSaveFolder();
    Q_INVOKABLE void browseCustomSavePath();
    Q_INVOKABLE void clearCustomSavePath();
    Q_INVOKABLE void createSaveSnapshot(const QString &label = {});
    Q_INVOKABLE void restoreSaveSnapshot(const QString &snapshotId);
    Q_INVOKABLE void deleteSaveSnapshot(const QString &snapshotId);
    Q_INVOKABLE void refreshPrefixInfo();
    Q_INVOKABLE void runPrefixWinecfg();
    Q_INVOKABLE void runPrefixWinetricks(const QStringList &verbs);
    Q_INVOKABLE void cancelPrefixTool();
    Q_INVOKABLE void clearPrefixToolLog();
    Q_INVOKABLE void resetIsolatedPrefix();
    Q_INVOKABLE void exportLibraryZip(bool includeCovers = false);
    Q_INVOKABLE void exportLibraryCsv();
    Q_INVOKABLE void pickImportLibrary();
    Q_INVOKABLE void applyImportLibrary(const QString &mode = "merge");
    Q_INVOKABLE void clearImportPreview();
    Q_INVOKABLE void refreshDesktopShortcutStatus();
    Q_INVOKABLE void toggleDesktopShortcut();

    Q_INVOKABLE bool updateCatalogField(const QString &field, const QVariant &value);
    Q_INVOKABLE bool updateCatalogFieldForGid(const QString &gid, const QString &field, const QVariant &value);
    Q_INVOKABLE bool updateCatalogFields(const QVariantMap &fields);
    bool updateCatalogFieldsForGid(const QString &gid, const QVariantMap &fields);
    Q_INVOKABLE bool archiveSelectedGame(bool archived = true, bool clearPath = false);
    Q_INVOKABLE void trashAndArchiveSelectedGame();
    Q_INVOKABLE void trashAndRemoveSelectedGame();
    Q_INVOKABLE void linkFolderToSelected();
    Q_INVOKABLE bool markInstalledVersionCurrent();
    Q_INVOKABLE bool ignoreLatestUpdate();
    Q_INVOKABLE bool clearIgnoredUpdate();
    Q_INVOKABLE bool addCatalogSource(const QString &provider, const QString &idOrUrl,
                                        const QString &title = {}, const QString &version = {},
                                        const QString &devStatus = {});
    Q_INVOKABLE bool removeCatalogSource(int index);
    Q_INVOKABLE void detectLocalCatalog();
    Q_INVOKABLE void browseCatalogCover();
    Q_INVOKABLE void promoteCoverToIcon(const QString &coverPath = {});
    Q_INVOKABLE void searchCatalogMetadata(const QString &query, const QStringList &providers);
    Q_INVOKABLE void lookupCatalogMetadata(const QString &ref, const QString &provider = {});
    Q_INVOKABLE void cancelCatalogSearch();
    Q_INVOKABLE void applyCatalogMetadata(const QVariantMap &candidate, const QVariantMap &options);
    Q_INVOKABLE void checkCatalogUpdates(const QString &gid = {});
    Q_INVOKABLE void autoEnrichGame(const QString &gid);
    Q_INVOKABLE void autoEnrichLibrary(bool onlyMissing = false);
    Q_INVOKABLE void refreshProviderAuthStatus();
    Q_INVOKABLE void saveF95Cookie(const QString &cookie);
    Q_INVOKABLE void clearF95Cookie();
    Q_INVOKABLE void testF95Connection();
    Q_INVOKABLE void prepareGameUpdate(const QString &gid = {});
    Q_INVOKABLE void setUpdateDialogOpen(bool open);
    Q_INVOKABLE void noteUpdateMirrorOpened(const QString &gid);
    Q_INVOKABLE void refreshF95Downloads(bool force = false);
    Q_INVOKABLE void refreshCascadeDownloads();
    Q_INVOKABLE void browseUpdateInstallDir();
    Q_INVOKABLE void browseUpdateArchive();
    Q_INVOKABLE QString clipboardText() const;
    Q_INVOKABLE void armCascadeAutoInstall(const QString &cascadeId, const QVariantMap &params);
    Q_INVOKABLE void disarmCascadeAutoInstall(const QString &gid);
    Q_INVOKABLE void startGameUpdate(const QVariantMap &params);
    Q_INVOKABLE void cancelGameUpdate(const QString &gid = {});
    Q_INVOKABLE QString firstBusyUpdateGid() const;
    Q_INVOKABLE bool scoreArchiveForGame(const QString &archiveName, const QString &gid) const;

    Q_INVOKABLE void selectGame(const QString &gid);
    Q_INVOKABLE void selectIndex(int row);
    Q_INVOKABLE void selectRelative(int delta);
    Q_INVOKABLE void reloadFromDisk();

    Q_INVOKABLE bool updateField(const QString &field, const QVariant &value);
    Q_INVOKABLE bool updateFields(const QVariantMap &fields);
    Q_INVOKABLE bool selectLaunchTarget(const QString &path, const QString &runner);
    Q_INVOKABLE bool updateUpscaleFilter(const QString &filter);
    Q_INVOKABLE bool updateUpscaleRender(const QString &render);
    Q_INVOKABLE bool setForceGrabCursor(bool enabled);

    Q_INVOKABLE void toggleTool(const QString &toolKey, bool enabled);
    Q_INVOKABLE void runUnrenAction(const QString &action, bool overwrite = false, bool tryHarder = false);
    Q_INVOKABLE void clearUnrenLog();
    Q_INVOKABLE void runRpgmakerDecrypt(const QStringList &folders, bool imagesOnly,
                                        const QString &outputSubdir, bool overwrite,
                                        bool ignoreFakeHeader, const QString &customKey);
    Q_INVOKABLE void clearDecryptLog();
    Q_INVOKABLE void openDecryptedFolder(const QString &outputSubdir = "migaki_decrypted");
    Q_INVOKABLE void importCheatTable();
    Q_INVOKABLE void exportCheatTable(const QString &format = "ct");
    Q_INVOKABLE void refreshSelectedTools();
    Q_INVOKABLE void redetectSelected();

    Q_INVOKABLE void resetAddDraft();
    Q_INVOKABLE void setAddDraftField(const QString &field, const QVariant &value);
    Q_INVOKABLE void selectAddCandidate(const QString &path, const QString &runner);
    Q_INVOKABLE void inspectAddPath(const QString &path);
    Q_INVOKABLE void browseAddFile();
    Q_INVOKABLE void browseAddFolder();
    Q_INVOKABLE void browseSelectedPath();
    Q_INVOKABLE bool commitAddGame();
    Q_INVOKABLE void submitAddGame();
    Q_INVOKABLE bool removeSelectedGame();

    Q_INVOKABLE void resetFolderScan();
    Q_INVOKABLE void browseScanFolder();
    Q_INVOKABLE void scanParentFolder(const QString &path);
    Q_INVOKABLE void selectScanCandidate(const QString &exePath);
    Q_INVOKABLE void skipScanCandidate();
    Q_INVOKABLE void previousScanCandidate();
    Q_INVOKABLE void editScanSelection(int index);
    Q_INVOKABLE void skipRemainingScanCandidates();
    Q_INVOKABLE void setScanItemChecked(const QString &section, int index, bool checked);
    Q_INVOKABLE void setScanItemOption(const QString &section, int index, const QString &key, const QVariant &value);
    Q_INVOKABLE void setScanOption(const QString &key, const QVariant &value);
    Q_INVOKABLE bool commitFolderScan();
    Q_INVOKABLE void submitFolderScan();
    Q_INVOKABLE int pruneRemovedGameFolders(bool silent = false);

    Q_INVOKABLE void launchSelected(const QString &mode = "normal");
    Q_INVOKABLE void stopGame();
    Q_INVOKABLE void resolvePrompt(int buttonIndex);
    Q_INVOKABLE void clearLog();
    Q_INVOKABLE void copyCommand();
    Q_INVOKABLE void openGameFolder();
    Q_INVOKABLE void openPrefixFolder();

    Q_INVOKABLE void relocateSelected();
    Q_INVOKABLE void fixRpgPackage();
    Q_INVOKABLE void restoreBackup(const QString &name = "games");
    Q_INVOKABLE void copyLog();
    Q_INVOKABLE void openLogFolder();
    Q_INVOKABLE void openConfigFolder();
    Q_INVOKABLE void openCacheFolder();
    Q_INVOKABLE void browseSettingDir(const QString &key);

    Q_INVOKABLE void refreshGpus();
    Q_INVOKABLE bool saveSetting(const QString &key, const QVariant &value);
    Q_INVOKABLE bool setLanguage(const QString &lang);
    Q_INVOKABLE bool setThemeMode(const QString &mode);
    Q_INVOKABLE bool setFontFamily(const QString &family);
    Q_INVOKABLE void runDoctor(bool liveTest = false);
    Q_INVOKABLE void dismissToast();

    // Populates in-memory sample games for offscreen screenshot checks without
    // touching the user's real ~/.config/migaki/ files.
    void loadDemoData();

    // Appends a line to the per-game persistent log and the in-memory log.
    void appendLog(const QString &text, bool immediate = false, const QString &logGid = QString());

    // Runs a quick headless self-test verifying repo root, core Python, and store.
    static int runSelfTest(const QString &repoRoot, bool verbose);
    static QString resolveRepoRoot();
    static QString slugify(const QString &name);

signals:
    void gamesChanged();
    void selectionChanged();
    void toolsChanged();
    void unrenChanged();
    void decryptChanged();
    void catalogChanged();
    void systemChanged();
    void settingsChanged();
    void languageChanged();
    void themeModeChanged();
    void fontFamilyChanged();
    void runningChanged();
    void statusChanged();
    void logChanged();
    void previewChanged();
    void previewActiveChanged();
    void activeTabChanged();
    void searchChanged();
    void catalogFilterChanged();
    void batchChanged();
    void savesChanged();
    void prefixChanged();
    void portableChanged();
    void desktopShortcutChanged();
    void catalogSearchChanged();
    void catalogStateChanged();
    void providerAuthChanged();
    void doctorChanged();
    void promptChanged();
    void toastChanged();
    void updateStateChanged();
    void updateF95StateChanged();
    void updateCascadeItemsChanged();
    void updateJobsStateChanged();
    void addDraftChanged();
    void addCompleted();
    void folderScanChanged();
    void folderScanOpened();
    void folderScanCompleted();
    void storesChanged();
    void gameAdded(const QString &gid);

private:
    using JsonCallback = std::function<void(const QJsonObject &, bool ok, const QString &err)>;

    void loadCatalogDefaults();
    void loadStores();
    bool saveJsonAtomic(const QString &path, const QJsonObject &obj, bool backup);
    bool saveJsonAtomicLocked(const QString &path, const QJsonObject &obj, bool backup);
    bool mutateSelectedCatalogLocked(const std::function<bool(QJsonObject &cat)> &mutator);
    bool saveGamesStore(bool forceBackup = false);
    bool saveGamesStoreLocked(bool forceBackup = false);
    bool saveConfigStore();
    bool saveUpscaleStore();
    bool saveUpscaleStoreLocked();
    bool writeConfigValue(const QString &key, const QVariant &value, bool removeIfEmpty = false);
    void applyLoadedSettings();
    bool showStoreError(const QString &message);
    void setupWatcher();
    void ensureWatcherPaths();
    static QString gameFolderFor(const QString &runner, const QString &path);
    static bool isLikelyUnmountedDrive(const QString &missingFolder);
    void setupGameDirWatcher();
    void ensureGameDirWatcherPaths();
    void rebuildFolderScanState();
    void refreshDiskSnapshot();
    void refreshGamesDiskSnapshot();
    void syncGamesFromDiskQuiet();
    bool hasRelevantDiskChange() const;
    bool refetchGamesFromDisk();
    bool refetchUpscaleFromDisk();
    bool readJsonObjectChecked(const QString &path, QJsonObject &out, QString &err) const;
    bool isWindowsPeFile(const QString &path) const;
    static QString normalizedFilePath(const QString &path);
    void validateGameEntryShot(const QJsonObject &entry, QString &err, QString skipGid = {}) const;
    void validateGameEntryStructure(const QJsonObject &entry, QString &err, QString skipGid = {},
                                    bool requirePathExists = true,
                                    bool checkDuplicatePath = true) const;
    void applySelection(const QString &gid, bool forceLogSignal = false);
    void refreshSelectionUiAfterFailure();
    QString logDirectory() const;
    QString logPathFor(const QString &gid) const;
    QString readLogFor(const QString &gid) const;
    void writeLogFor(const QString &gid, const QString &text, bool append);
    QString uniqueId(const QString &base) const;
    void rebuildIconCache();
    QString cachedIconFor(const QString &gid) const;
    void syncGamesModel();
    QVariantMap buildSelectedGameMap() const;
    void rebuildSelectedGameCache(bool emitSignal = true);
    QString lastBrowseDir() const;
    void rememberBrowseDir(const QString &path);
    void showToast(const QString &message, bool isError = false);
    static QString localizedCoreMessage(const QString &message);
    static QString localizedModeLabel(const QString &mode);

    QProcessEnvironment coreEnv() const;
    bool ensureCoreWorker();
    void stopCoreWorker();
    void onCoreWorkerReadyRead();
    void failPendingCoreReqs(const QString &reason);
    void checkCoreWorkerTimeouts();
    void runCoreJson(const QStringList &args, JsonCallback cb);
    void runCoreJsonWithStdin(const QStringList &args, const QString &stdinData, JsonCallback cb);
    void probeSystemAsync();
    void fetchMissingIcons();
    void pumpIconQueue();
    void closeActiveLogFile();
    void enqueueAutoEnrichGids(const QStringList &gids, bool showSingleToast = false);
    void drainPendingAutoEnrich();
    void scheduleSelectionRefresh();
    void schedulePreviewRefresh();
    void refreshPreview();
    void refreshSelectedToolsInternal(bool force);
    void refreshUpscaleProfile(const QString &gid, bool force = false);
    void checkCatalogUpdatesSilent(const QString &gid, bool silent);
    void removeDesktopShortcutQuiet(const QString &gid);
    QString resolvePrefixPath(const QJsonObject &game, const QString &gid) const;
    void startPrefixToolProcess(const QString &tool, const QStringList &verbs);
    void startLaunchProcess(const QString &gid, const QString &mode);
    void setStatus(const QString &text);
    void killProcessGroup(QProcess *proc, int sig);

    QString m_repoRoot;
    QString m_configDir;
    QString m_iconCacheDir;
    QString m_coversDir;
    FilePicker *m_picker = nullptr;
    GameListModel *m_gamesModel = nullptr;
    bool m_demoMode = false;
    QFileSystemWatcher *m_watcher = nullptr;
    QFileSystemWatcher *m_gameDirWatcher = nullptr;
    QSet<QString> m_dirtyGameDirs;
    QTimer m_gameDirCheckTimer;
    QTimer m_reloadDebounce;
    qint64 m_saveGuardUntil = 0;
    qint64 m_lastQuietSyncMs = 0;
    qint64 m_lastGamesSaveMs = 0;
    QHash<QString, QByteArray> m_diskHashes;
    mutable QHash<QString, migaki::FileStatSig> m_diskStats;
    mutable QHash<QString, QByteArray> m_lastValidatedRaw;
    mutable QHash<QString, migaki::FileStatSig> m_lastValidatedStat;
    mutable QHash<QString, qint64> m_lastBackupMs;
    QString m_lastStoreError;
    QSet<QString> m_corruptPaths;
    QString m_runningName;
    QString m_runningModeLabel;
    bool m_stopRequested = false;
    QString m_logDir;

    QJsonObject m_games;
    QJsonObject m_upscale;
    QVariantMap m_settings;
    QVariantMap m_upscaleProfiles;
    QVariantMap m_selectedGameCache;
    QHash<QString, QString> m_iconUrlCache;
    QHash<QString, QVariantMap> m_toolsCache;
    QProcessEnvironment m_cachedCoreEnv;

    QProcess *m_coreWorker = nullptr;
    QByteArray m_workerStdoutBuf;
    QByteArray m_workerStderrBuf;
    int m_nextCoreReqId = 1;
    QHash<int, JsonCallback> m_pendingCoreReqs;
    QHash<int, qint64> m_pendingCoreDeadlines;
    QTimer m_coreWatchdogTimer;

    QString m_selectedGid;
    QVariantMap m_selectedTools;
    bool m_toolsBusy = false;
    bool m_unrenBusy = false;
    QString m_unrenLog;
    bool m_decryptBusy = false;
    QString m_decryptLog;
    RpgEditorServer *m_rpgEditor = nullptr;
    MemoryScanner *m_memoryScanner = nullptr;
    Theme *m_theme = nullptr;
    Translator *m_translator = nullptr;
    QString m_language = "en";
    QString m_themeMode = "migaki";
    QString m_fontFamily;

    QVariantList m_variants;
    QVariantList m_upscaleFilters;
    QVariantMap m_appMeta;
    QHash<QString, QString> m_upscaleTagByFilter;
    QStringList m_gpus;
    QVariantList m_protons;
    bool m_gamescopeInstalled = false;

    QString m_searchQuery;
    QString m_availabilityFilter = "all";
    QString m_userStatusFilter = "all";
    QString m_devStatusFilter = "all";
    QString m_runnerFilter = "all";
    QString m_tagFilter;
    QVariantList m_availableTags;
    bool m_favoriteOnly = false;
    bool m_updatesOnly = false;
    QString m_sortBy = "name";
    int m_installedCount = 0;
    int m_archivedCount = 0;
    int m_updatesAvailableCount = 0;
    bool m_autoCheckUpdates = false;
    bool m_batchMode = false;
    QSet<QString> m_batchSelectedGids;
    QVariantMap m_savesState;
    QSet<QString> m_savesBusyGids;
    QVariantMap m_prefixInfo;
    QSet<QString> m_prefixBusyGids;
    bool m_prefixCmdResolving = false;
    QProcess *m_prefixToolProc = nullptr;
    QString m_prefixToolLog;
    bool m_portableBusy = false;
    QVariantMap m_importPreview;
    bool m_desktopShortcutExists = false;
    bool m_catalogSearchBusy = false;
    QVariantList m_catalogSearchResults;
    QString m_catalogSearchError;
    int m_catalogSearchReqId = 0;
    bool m_catalogLocalBusy = false;
    bool m_catalogUpdatesBusy = false;
    bool m_catalogEnrichBusy = false;
    QStringList m_pendingEnrichGids;
    bool m_pendingEnrichSingleToast = false;
    bool m_autoEnrichNewGames = true;
    bool m_f95CookieConfigured = false;
    bool m_f95TestBusy = false;
    QString m_f95TestStatus;
    QString m_f95TestError;
    QString m_statusText;
    mutable QString m_logText;
    mutable bool m_logDirty = false;
    QString m_commandPreview;
    bool m_previewActive = false;
    bool m_previewDirty = true;
    int m_activeTab = 0;
    bool m_memoryContextDirty = false;

    QProcess *m_gameProc = nullptr;
    QString m_runningGid;
    QString m_runningMode;
    std::unique_ptr<QEventLoopLocker> m_launchLocker;

    QProcess *m_doctorProc = nullptr;
    QVariantList m_doctorRows;

    struct UpdateJobSpec {
        QString gid;
        QString gameName;
        QString url;
        QString archive;
        QString installDir;
        QString version;
        QString password;
        bool migrateSaves = true;
        bool removeOld = true;
        bool deleteArchive = false;
        QString downloadBackend = QStringLiteral("auto");
        QString cascadeId;
        QString archiveName;
    };

    void updateCascadePollTimer();
    void rebuildCascadeItemsForDialog();
    void rebuildUpdateJobsState();
    void checkPendingCascadeWatches();
    void enqueueUpdateJob(const UpdateJobSpec &spec);
    void pumpUpdateQueue();
    UpdateJobSpec buildUpdateJobSpec(const QVariantMap &params) const;
    static bool isArchiveFileName(const QString &name);
    static QString defaultDownloadsDir();

    QVariantMap m_updateState;
    QVariantMap m_updateF95State;
    QVariantList m_rawCascadeItems;
    QVariantList m_updateCascadeItems;
    QString m_lastCascadeSig;
    bool m_cascadeAvailable = false;
    bool m_updateDialogOpen = false;
    QTimer m_cascadeWatchTimer;
    QHash<QString, UpdateJobSpec> m_pendingCascadeWatches;
    QHash<QString, QSet<QString>> m_mirrorBaselineIds;
    QList<UpdateJobSpec> m_updateQueue;
    bool m_hasActiveUpdate = false;
    UpdateJobSpec m_activeUpdateJob;
    QVariantMap m_activeUpdateProgress;
    QHash<QString, QVariantMap> m_gameUpdateResults;
    QVariantMap m_updateJobsState;
    QProcess *m_updateProc = nullptr;
    QProcess *m_cascadeProc = nullptr;
    QByteArray m_updateStdoutBuf;
    QByteArray m_updateStderrBuf;
    std::unique_ptr<QEventLoopLocker> m_updateLocker;
    QTimer m_updateKillTimer;

    QVariantMap m_activePrompt;
    QString m_pendingKind;
    QString m_pendingGid;
    QString m_pendingMode;

    QString m_toastMessage;
    bool m_toastIsError = false;
    QTimer m_toastTimer;
    QTimer m_selectRefreshTimer;
    QTimer m_previewTimer;
    QTimer m_iconNotifyTimer;
    QTimer m_logFlushTimer;

    void trashSelectedFolderThen(bool permanentDelete);
    bool archiveGameById(const QString &gid, bool archived, bool clearPath, const QString &customToast = {});
    bool removeGameById(const QString &gid, const QString &customToast = {});
    void refreshUpgradeMatchForDraft(const QString &target, const QString &runner);
    void runNextScanUpgradeTask(const QList<QStringList> &tasks, int idx, int upgradedCount,
                                int savesCopied, int trashedCount, const QStringList &warnings,
                                const QString &lastGid);

    QVariantMap m_addDraft;
    bool m_addBusy = false;
    QVariantMap m_folderScan;
    QString m_scanParent;
    QVariantList m_scanUpgrades;
    QVariantList m_scanReady;
    QVariantList m_scanNeedsSel;
    QVariantList m_scanRemoved;
    QVariantList m_scanDuplicates;
    bool m_scanBusy = false;
    int m_scanAlreadyCount = 0;
    QStringList m_scanSkipped;
    int m_scanCurrentIndex = 0;
    QString m_scanPhase = "idle";
    QString m_scanError;
    QString m_scanShaders = "0";
    QString m_scanUpscale = "0";
    int m_scanRequestId = 0;
    QSet<QString> m_iconAttempted;
    QStringList m_iconQueue;
    int m_iconInFlight = 0;
    QSet<QString> m_toolsInFlight;
    QSet<QString> m_upscaleInFlight;
    QSet<QString> m_trashingGids;
    QFile m_activeLogFile;
    QString m_activeLogGid;
    QString m_activeLogPath;
    qint64 m_activeLogSize = 0;
    mutable QHash<QString, QPair<QString, bool>> m_missingCache;
    mutable QString m_ensuredLogDir;
};
