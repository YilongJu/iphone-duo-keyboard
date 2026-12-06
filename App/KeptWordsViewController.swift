import UIKit

/// The page of the words that the keyboard keeps as typed (`KeptWords`). The person adds a word
/// with the plus button, changes one with a tap, and deletes one with a swipe. The page reads
/// the list again each time the app comes to the front, because the keyboard adds words while
/// the app is in the background.
final class KeptWordsViewController: UITableViewController {
    private enum Section: Int, CaseIterable {
        case kept
        case takenBackOnce
    }

    private let list: KeptWords
    private var kept: [String] = []
    private var takenBackOnce: [String] = []

    init(list: KeptWords) {
        self.list = list
        super.init(style: .insetGrouped)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("KeptWordsViewController is built in code only")
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Kept words"
        tableView.register(UITableViewCell.self, forCellReuseIdentifier: "word")
        tableView.accessibilityIdentifier = "keptWordsTable"
        navigationItem.leftBarButtonItem = UIBarButtonItem(
            systemItem: .done, primaryAction: UIAction { [weak self] _ in self?.dismiss(animated: true) })
        let add = UIBarButtonItem(systemItem: .add, primaryAction: UIAction { [weak self] _ in self?.askForWord(replacing: nil) })
        add.accessibilityIdentifier = "addKeptWord"
        let deleteAll = UIBarButtonItem(title: "Delete all", primaryAction: UIAction { [weak self] _ in self?.confirmDeleteAll() })
        deleteAll.accessibilityIdentifier = "deleteAllKeptWords"
        navigationItem.rightBarButtonItems = [add, deleteAll]
        NotificationCenter.default.addObserver(
            self, selector: #selector(reload), name: UIApplication.didBecomeActiveNotification, object: nil)
        reload()
    }

    @objc private func reload() {
        kept = list.words
        takenBackOnce = list.takenBackOnce
        navigationItem.rightBarButtonItems?.last?.isEnabled = !kept.isEmpty || !takenBackOnce.isEmpty
        tableView.reloadData()
    }

    // MARK: Table

    override func numberOfSections(in tableView: UITableView) -> Int {
        Section.allCases.count
    }

    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        // An empty list shows one row that says so.
        max(1, words(in: section).count)
    }

    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? {
        switch Section(rawValue: section)! {
        case .kept: return "Kept as typed"
        case .takenBackOnce: return "Taken back once"
        }
    }

    override func tableView(_ tableView: UITableView, titleForFooterInSection section: Int) -> String? {
        switch Section(rawValue: section)! {
        case .kept:
            return "The keyboard never corrects these words. A word joins the list when you take back its "
                + "correction twice: one backspace or the Backward key right after the correction. "
                + "Tap a word to change it, swipe to delete it. The list holds the keyboard's words "
                + "only when Duo Keyboard has Full Access (Settings, General, Keyboard, Keyboards)."
        case .takenBackOnce:
            return "One more take-back keeps the word. Swipe to forget a take-back."
        }
    }

    override func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "word", for: indexPath)
        var content = cell.defaultContentConfiguration()
        let words = words(in: indexPath.section)
        if words.isEmpty {
            content.text = "No words"
            content.textProperties.color = .secondaryLabel
            cell.selectionStyle = .none
        } else {
            content.text = words[indexPath.row]
            content.textProperties.color = .label
            cell.selectionStyle = indexPath.section == Section.kept.rawValue ? .default : .none
        }
        cell.contentConfiguration = content
        return cell
    }

    override func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        guard indexPath.section == Section.kept.rawValue, kept.indices.contains(indexPath.row) else { return }
        askForWord(replacing: kept[indexPath.row])
    }

    override func tableView(_ tableView: UITableView, canEditRowAt indexPath: IndexPath) -> Bool {
        words(in: indexPath.section).indices.contains(indexPath.row)
    }

    override func tableView(
        _ tableView: UITableView, commit editingStyle: UITableViewCell.EditingStyle, forRowAt indexPath: IndexPath
    ) {
        guard editingStyle == .delete else { return }
        let word = words(in: indexPath.section)[indexPath.row]
        switch Section(rawValue: indexPath.section)! {
        case .kept: list.remove(word)
        case .takenBackOnce: list.removeTakenBackOnce(word)
        }
        reload()
    }

    private func words(in section: Int) -> [String] {
        switch Section(rawValue: section)! {
        case .kept: return kept
        case .takenBackOnce: return takenBackOnce
        }
    }

    // MARK: Changes

    /// Asks for a word to add, or for the new form of `old`.
    private func askForWord(replacing old: String?) {
        let alert = UIAlertController(
            title: old == nil ? "Add a word" : "Change the word",
            message: "The keyboard keeps this word as you type it.", preferredStyle: .alert)
        alert.addTextField { field in
            field.text = old
            field.autocapitalizationType = .none
            field.autocorrectionType = .no
            field.spellCheckingType = .no
            field.accessibilityIdentifier = "keptWordField"
        }
        alert.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        alert.addAction(UIAlertAction(title: old == nil ? "Add" : "Save", style: .default) { [weak self, weak alert] _ in
            guard let self else { return }
            let text = alert?.textFields?.first?.text ?? ""
            guard let word = KeptWords.word(from: text) else {
                self.showProblem("A kept word is one word without spaces.")
                return
            }
            if let old {
                self.list.replace(old, with: word)
            } else {
                self.list.add(word)
            }
            self.reload()
        })
        present(alert, animated: true)
    }

    private func confirmDeleteAll() {
        let alert = UIAlertController(
            title: "Delete every word?",
            message: "The keyboard corrects these words again, and every take-back is forgotten.",
            preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        alert.addAction(UIAlertAction(title: "Delete all", style: .destructive) { [weak self] _ in
            self?.list.removeAll()
            self?.reload()
        })
        present(alert, animated: true)
    }

    private func showProblem(_ message: String) {
        let alert = UIAlertController(title: "The word was not saved", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        present(alert, animated: true)
    }
}
