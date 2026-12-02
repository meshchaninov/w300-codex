import AppKit

func needsMCPFields(_ params: [String: Any]) -> Bool {
    guard let schema = params["requestedSchema"] as? [String: Any] else { return true }
    return schema["type"] as? String != "object" || !(schema["properties"] as? [String: Any] ?? [:]).isEmpty
}

struct ClientState {
    var running = false
    var inCall = false
    var sessionPending = false
    var needsPhoneRestart = false
    var needsApproval = false
    var title = "Не подключён"
    var detail = "Включите Bluetooth на W300i и запустите клиент."
    var symbol = "phone.connection"
    mutating func receive(_ row: [String: Any]) {
        let event = row["event"] as? String ?? ""
        switch event {
        case "control_ready", "idle_control_reconnected":
            running = true; title = "Телефон подключён"
            detail = row["loader_version"] as? Int == 4 ? "Откройте Codex в главном меню W300i. USB не нужен." : "Откройте Codex → USB conversation на W300i. USB не нужен."
        case "preparing_phone":
            sessionPending = true
            title = row["local_app"] as? Bool == true ? "Подключаем Codex" : "Загрузка приложения"
            detail = row["local_app"] as? Bool == true ? "Приложение установлено в телефоне. Соединяем голосовой канал…" : "Подготавливаем приложение в памяти телефона…"
        case "reusing_verified_phone_app": title = "Подключаем разговор"; detail = "Приложение телефона готово."
        case "phone_phase":
            if let phase = row["phase"] as? Int, [2,3,4,5,13,14].contains(phase) {
                title = "Подключаем разговор"; detail = "Соединяем W300i и голосовой Codex…"
            } else if let phase = row["phase"] as? Int, (7...12).contains(phase) {
                title = "Завершаем разговор"; detail = "Восстанавливаем аудиотракт телефона."
            }
        case "voice_call_active": inCall = true; title = "Разговор с Codex"; detail = "Можно говорить. «Назад» на телефоне завершит звонок."
        case "agent_request": needsApproval = true
        case "call_finished":
            sessionPending = false; inCall = false; needsApproval = false
            if row["voice_call_reached"] as? Bool == false {
                title = "Разговор не начался"
                detail = row["needs_phone_restart"] as? Bool == true
                    ? "Аудиосостояние телефона изменилось. Выключите телефон, выньте аккумулятор на 10 секунд и включите снова."
                    : "Подключение завершилось до начала разговора. Подробности в отчёте."
            } else {
                title = "Готов к звонку"; detail = "Снова откройте Codex на телефоне — разговор начнётся сам."
            }
        case "waiting_for_phone": title = "Ожидаем телефон"; detail = "Проверяем Bluetooth-соединение."
        case "cleanup_held":
            inCall = false; sessionPending = true
            title = "Не удалось завершить звук на телефоне"
            detail = "Можно отключить клиент или выйти. Если восстановление не завершится, потребуется перезапустить W300i с извлечением аккумулятора."
        case "phone_restart_required":
            inCall = false; sessionPending = false; needsPhoneRestart = true
            title = "Перезапустите телефон"
            detail = row["detail"] as? String ?? "Выключите W300i, выньте аккумулятор на 10 секунд и включите снова."
        default: break
        }
        symbol = needsApproval ? "exclamationmark.bubble" : inCall ? "phone.fill" : "phone.connection"
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var item: NSStatusItem!
    var window: NSWindow!
    var state = ClientState()
    var process: Process?
    var input: FileHandle?
    var quitting = false
    var pending: [[String: Any]] = []
    var answers: [String: NSTextField] = [:]
    var currentRequest: [String: Any]?
    var mcpInput: NSTextField?
    let titleLabel = NSTextField(labelWithString: "Не подключён")
    let detailLabel = NSTextField(wrappingLabelWithString: "")
    let folderLabel = NSTextField(labelWithString: "")
    var autoApproveTools = UserDefaults.standard.bool(forKey: "autoApproveTools")
    var agentPrompt = UserDefaults.standard.string(forKey: "agentPrompt") ?? ""
    var settingsSheet: NSWindow?
    let promptEditor = NSTextView()
    let promptError = NSTextField(wrappingLabelWithString: "")
    let autoApproveButton = NSButton(checkboxWithTitle: "Разрешать инструменты автоматически", target: nil, action: nil)
    let modeLabel = NSTextField(wrappingLabelWithString: "")
    let transcript = NSTextView()
    let connectButton = NSButton(title: "Подключить", target: nil, action: nil)
    let endButton = NSButton(title: "Завершить звонок", target: nil, action: nil)
    let folderButton = NSButton(title: "Выбрать папку…", target: nil, action: nil)
    let requestBox = NSStackView()
    let root: URL
    let preview = Bundle.main.object(forInfoDictionaryKey: "W300PreviewMode") as? String
    var workdir: URL

    override init() {
        let path = Bundle.main.object(forInfoDictionaryKey: "W300Workspace") as? String ?? FileManager.default.currentDirectoryPath
        root = URL(fileURLWithPath: path)
        let saved = UserDefaults.standard.string(forKey: "workingDirectory") ?? path
        workdir = URL(fileURLWithPath: saved)
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let mainMenu = NSMenu(); let appMenuItem = NSMenuItem(); let appMenu = NSMenu()
        let settingsItem = NSMenuItem(title: "Настройки…", action: #selector(showSettings), keyEquivalent: ",")
        settingsItem.target = self; appMenu.addItem(settingsItem); appMenu.addItem(.separator())
        let quitItem = NSMenuItem(title: "Выйти из W300 Codex", action: #selector(quit), keyEquivalent: "q")
        quitItem.target = self; appMenu.addItem(quitItem); appMenuItem.submenu = appMenu; mainMenu.addItem(appMenuItem); NSApp.mainMenu = mainMenu
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.target = self; item.button?.action = #selector(statusClick)
        item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        buildWindow(); render(); showWindow()
        if preview != nil { showPreview() }
    }

    // Offline UI documentation mode: no process, radio, microphone or credentials.
    func showPreview() {
        autoApproveTools = false; autoApproveButton.isEnabled = false
        workdir = URL(fileURLWithPath: "/Projects/MyAssistant")
        window.title = "W300 Codex — UI preview"
        state.receive(["event": "control_ready", "loader_version": 4])
        transcript.string = "OFFLINE UI PREVIEW · Synthetic conversation\n\n"
        if preview == "call" || preview == "approval" {
            state.receive(["event": "voice_call_active"])
            transcript.string += "You: Создай notes.txt со строкой Привет с W300i.\n\nCodex: Создаю файл в рабочей папке.\n\nTool · apply_patch\nnotes.txt created\n\nCodex: Файл создан, содержимое проверено.\n"
        } else {
            transcript.string += "Bluetooth: paired phone ready\n\nОткройте Codex в меню телефона.\nДождитесь соединения, затем говорите.\n"
        }
        if preview == "approval" {
            state.receive(["event": "agent_request"])
            pending = [["request_id": "preview", "method": "item/commandExecution/requestApproval", "params": ["command": "cat /Projects/Shared/notes.txt", "reason": "Прочитать файл за пределами рабочей папки", "availableDecisions": ["accept", "decline"]]]]
            showNextRequest()
        }
        state.detail = "OFFLINE PREVIEW · Интерфейс с демонстрационными данными."
        render(); connectButton.isEnabled = false; endButton.isEnabled = false; folderButton.isEnabled = false
        let save = NSButton(title: "Сохранить снимок UI", target: self, action: #selector(savePreview))
        save.bezelStyle = .rounded
        window.toolbar = NSToolbar(identifier: "preview")
        // A regular app menu command keeps the captured content identical to production layout.
        let entry = NSMenuItem(title: "Сохранить снимок UI", action: #selector(savePreview), keyEquivalent: "s")
        entry.target = self; NSApp.mainMenu?.items.first?.submenu?.addItem(entry)
    }
    @objc func savePreview() {
        guard let mode = preview, let view = window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: rep)
        guard let data = rep.representation(using: .png, properties: [:]) else { return }
        let directory = root.appendingPathComponent("docs/images")
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            try data.write(to: directory.appendingPathComponent("mac-" + mode + ".png"))
            window.title = "W300 Codex — UI preview saved"
        } catch { window.title = "Screenshot error: " + error.localizedDescription }
    }

    func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 580, height: 720), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "W300 Codex"; window.minSize = NSSize(width: 500, height: 620)
        window.isReleasedWhenClosed = false; window.delegate = self; window.center()
        let background = NSVisualEffectView(); background.material = .sidebar; background.blendingMode = .behindWindow
        window.contentView = background
        let stack = NSStackView(); stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false; background.addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: background.leadingAnchor, constant: 24), stack.trailingAnchor.constraint(equalTo: background.trailingAnchor, constant: -24), stack.topAnchor.constraint(equalTo: background.topAnchor, constant: 22), stack.bottomAnchor.constraint(equalTo: background.bottomAnchor, constant: -22)])
        let brand = NSTextField(labelWithString: "Codex  /  W300i")
        brand.font = .systemFont(ofSize: 25, weight: .semibold)
        let logo = NSImageView(image: NSImage(named: "AppIcon") ?? NSApp.applicationIconImage)
        logo.imageScaling = .scaleProportionallyUpOrDown
        logo.widthAnchor.constraint(equalToConstant: 52).isActive = true
        logo.heightAnchor.constraint(equalToConstant: 52).isActive = true
        logo.setAccessibilityLabel("W300 Codex")
        let brandRow = NSStackView(views: [logo, brand]); brandRow.spacing = 12
        stack.addArrangedSubview(brandRow)
        let subtitle = NSTextField(labelWithString: "Голосовой агент на вашем Mac · Bluetooth")
        subtitle.textColor = .secondaryLabelColor; stack.addArrangedSubview(subtitle)
        titleLabel.font = .systemFont(ofSize: 18, weight: .semibold); stack.addArrangedSubview(titleLabel)
        detailLabel.textColor = .secondaryLabelColor; stack.addArrangedSubview(detailLabel)
        let actions = NSStackView(views: [connectButton, endButton]); actions.spacing = 10
        connectButton.target = self; connectButton.action = #selector(toggleConnection); connectButton.bezelStyle = .rounded
        endButton.target = self; endButton.action = #selector(endCall); endButton.bezelStyle = .rounded
        stack.addArrangedSubview(actions)
        let separator = NSBox(); separator.boxType = .separator; stack.addArrangedSubview(separator)
        let folderTitle = NSTextField(labelWithString: "РАБОЧАЯ ПАПКА")
        folderTitle.font = .systemFont(ofSize: 10, weight: .semibold); folderTitle.textColor = .secondaryLabelColor
        stack.addArrangedSubview(folderTitle)
        folderLabel.lineBreakMode = .byTruncatingMiddle; folderLabel.font = .systemFont(ofSize: 12)
        let folderRow = NSStackView(views: [folderLabel, folderButton]); folderRow.spacing = 8
        folderButton.target = self; folderButton.action = #selector(chooseFolder); folderButton.bezelStyle = .rounded
        stack.addArrangedSubview(folderRow); modeLabel.font = .systemFont(ofSize: 11); modeLabel.textColor = .secondaryLabelColor
        autoApproveButton.target = self; autoApproveButton.action = #selector(toggleAutoApproveTools)
        stack.addArrangedSubview(autoApproveButton)
        stack.addArrangedSubview(modeLabel)
        requestBox.orientation = .vertical; requestBox.alignment = .leading; requestBox.spacing = 8; requestBox.isHidden = true
        stack.addArrangedSubview(requestBox)
        let activity = NSTextField(labelWithString: "РАЗГОВОР И ДЕЙСТВИЯ")
        activity.font = .systemFont(ofSize: 10, weight: .semibold); activity.textColor = .secondaryLabelColor; stack.addArrangedSubview(activity)
        let scroll = NSScrollView(); scroll.hasVerticalScroller = true; scroll.borderType = .noBorder
        transcript.isEditable = false; transcript.isSelectable = true; transcript.font = .systemFont(ofSize: 13)
        transcript.drawsBackground = false; transcript.textContainerInset = NSSize(width: 10, height: 10)
        transcript.autoresizingMask = [.width]; transcript.isVerticallyResizable = true; transcript.isHorizontallyResizable = false
        transcript.textContainer?.widthTracksTextView = true; scroll.documentView = transcript
        stack.addArrangedSubview(scroll)
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 130).isActive = true
        let reports = NSButton(title: "Открыть отчёты", target: self, action: #selector(openReports)); reports.bezelStyle = .rounded
        let settings = NSButton(title: "Настройки…", target: self, action: #selector(showSettings)); settings.bezelStyle = .rounded
        let footer = NSStackView(views: [settings, reports]); footer.spacing = 10
        stack.addArrangedSubview(footer)
        for view in [detailLabel, separator, folderRow, modeLabel, requestBox, scroll] as [NSView] {
            view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        log("Нажмите «Подключить», затем откройте Codex на телефоне. Кабель не нужен.")
    }

    func render() {
        autoApproveButton.state = autoApproveTools ? .on : .off
        modeLabel.stringValue = autoApproveTools
            ? "Авторазрешения включены: команды, изменения файлов и запрошенный доступ, в том числе вне рабочей папки. Выбор сохраняется. Вопросы с вводом данных и разрешения macOS требуют вашего ответа."
            : "Инструменты доступны. Дополнительный доступ требует подтверждения. Галочка разрешает команды, файлы и запрошенный доступ автоматически, включая уже ожидающие запросы; выбор сохраняется."
        titleLabel.stringValue = state.needsApproval ? "Нужно ваше решение" : state.title
        detailLabel.stringValue = state.detail; folderLabel.stringValue = workdir.path
        item.button?.image = NSImage(systemSymbolName: state.symbol, accessibilityDescription: titleLabel.stringValue)
        item.button?.contentTintColor = state.needsApproval ? .systemOrange : state.inCall ? .systemGreen : .labelColor
        item.button?.title = " W300"; item.button?.toolTip = titleLabel.stringValue
        item.button?.setAccessibilityLabel("W300 Codex: " + titleLabel.stringValue)
        connectButton.title = process == nil ? "Подключить" : "Отключить"
        endButton.isEnabled = process != nil && (state.inCall || state.sessionPending)
        folderButton.isEnabled = process == nil
    }

    func log(_ text: String) {
        let date = DateFormatter(); date.dateFormat = "HH:mm:ss"
        transcript.string += "\(date.string(from: Date()))  \(text)\n\n"
        if transcript.string.count > 70000 { transcript.string = String(transcript.string.suffix(60000)) }
        transcript.scrollToEndOfDocument(nil)
    }

    @objc func statusClick() {
        if NSApp.currentEvent?.type == .rightMouseUp {
            let menu = NSMenu()
            for (title, action) in [("Открыть W300 Codex", #selector(showWindow)), ("Настройки…", #selector(showSettings)), ("Завершить звонок", #selector(endCall)), ("Выйти", #selector(quit))] {
                let entry = NSMenuItem(title: title, action: action, keyEquivalent: ""); entry.target = self; menu.addItem(entry)
            }
            item.menu = menu; item.button?.performClick(nil); item.menu = nil
        } else { showWindow() }
    }
    @objc func showWindow() { window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true) }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { showWindow(); return true }
    func windowShouldClose(_ sender: NSWindow) -> Bool { sender.orderOut(nil); return false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if process == nil { return .terminateNow }
        quit(); return .terminateCancel
    }
    @objc func chooseFolder() {
        let panel = NSOpenPanel(); panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.allowsMultipleSelection = false
        panel.directoryURL = workdir
        panel.beginSheetModal(for: window) { response in
            if response == .OK, let url = panel.url { self.workdir = url; UserDefaults.standard.set(url.path, forKey: "workingDirectory"); self.render() }
        }
    }
    @objc func openReports() { NSWorkspace.shared.open(root.appendingPathComponent("build/voice/bluetooth-calls")) }
    @objc func showSettings() {
        showWindow()
        guard settingsSheet == nil else { return }
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 540, height: 440), styleMask: [.titled], backing: .buffered, defer: false)
        sheet.title = "Настройки W300 Codex"; sheet.isReleasedWhenClosed = false
        let stack = NSStackView(); stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false; sheet.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: sheet.contentView!.leadingAnchor, constant: 24), stack.trailingAnchor.constraint(equalTo: sheet.contentView!.trailingAnchor, constant: -24), stack.topAnchor.constraint(equalTo: sheet.contentView!.topAnchor, constant: 22), stack.bottomAnchor.constraint(equalTo: sheet.contentView!.bottomAnchor, constant: -22)])
        let heading = NSTextField(labelWithString: "Инструкции агента")
        heading.font = .systemFont(ofSize: 20, weight: .semibold); stack.addArrangedSubview(heading)
        let hint = NSTextField(wrappingLabelWithString: "Как обращаться к вам, каким тоном говорить и как выполнять задачи. Эти инструкции дополняют стандартные правила и действуют для голоса и инструментов со следующего звонка.")
        hint.textColor = .secondaryLabelColor; stack.addArrangedSubview(hint)
        let scroll = NSScrollView(); scroll.hasVerticalScroller = true; scroll.borderType = .bezelBorder
        promptEditor.isRichText = false; promptEditor.font = .systemFont(ofSize: 14)
        promptEditor.isAutomaticQuoteSubstitutionEnabled = false; promptEditor.isAutomaticDashSubstitutionEnabled = false
        promptEditor.textContainerInset = NSSize(width: 10, height: 10)
        promptEditor.isVerticallyResizable = true; promptEditor.isHorizontallyResizable = false
        promptEditor.autoresizingMask = [.width]; promptEditor.textContainer?.widthTracksTextView = true
        promptEditor.string = agentPrompt; promptEditor.setAccessibilityLabel("Инструкции агента")
        scroll.documentView = promptEditor; stack.addArrangedSubview(scroll)
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 190).isActive = true
        let emptyHint = NSTextField(wrappingLabelWithString: "Пустое поле — стандартное поведение Codex. Настройка сохраняется на этом Mac.")
        emptyHint.font = .systemFont(ofSize: 12); emptyHint.textColor = .secondaryLabelColor; stack.addArrangedSubview(emptyHint)
        promptError.stringValue = ""; promptError.textColor = .systemRed; stack.addArrangedSubview(promptError)
        let reset = NSButton(title: "Сбросить", target: self, action: #selector(resetPrompt))
        let cancel = NSButton(title: "Отмена", target: self, action: #selector(cancelSettings)); cancel.keyEquivalent = "\u{1b}"
        let save = NSButton(title: "Сохранить", target: self, action: #selector(saveSettings)); save.keyEquivalent = "\r"
        for button in [reset, cancel, save] { button.bezelStyle = .rounded }
        let spacer = NSView(); spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let buttons = NSStackView(views: [reset, spacer, cancel, save]); buttons.spacing = 8; stack.addArrangedSubview(buttons)
        for view in [hint, scroll, emptyHint, promptError, buttons] as [NSView] { view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true }
        settingsSheet = sheet; window.beginSheet(sheet)
        sheet.makeFirstResponder(promptEditor)
    }
    @objc func resetPrompt() { promptEditor.string = ""; promptError.stringValue = "" }
    @objc func cancelSettings() {
        if let sheet = settingsSheet { window.endSheet(sheet); sheet.orderOut(nil) }
        settingsSheet = nil
    }
    @objc func saveSettings() {
        let value = promptEditor.string
        guard value.utf8.count <= 32768, !value.contains("\0") else {
            promptError.stringValue = "Слишком длинный текст или недопустимый символ. Сократите инструкции."; return
        }
        agentPrompt = value; UserDefaults.standard.set(value, forKey: "agentPrompt")
        send(["command": "set_agent_prompt", "prompt": value])
        log("Инструкции сохранены. Применятся со следующего звонка.")
        cancelSettings()
    }
    func send(_ obj: [String: Any]) {
        guard let input = input, let data = try? JSONSerialization.data(withJSONObject: obj) else { return }
        do { try input.write(contentsOf: data + Data([10])) }
        catch { log("Команда не отправлена: \(error.localizedDescription)") }
    }
    @objc func toggleAutoApproveTools() {
        autoApproveTools = autoApproveButton.state == .on
        UserDefaults.standard.set(autoApproveTools, forKey: "autoApproveTools")
        send(["command": "set_auto_approve_tools", "enabled": autoApproveTools])
        log(autoApproveTools ? "Авторазрешения включены для текущего и следующих разговоров."
            : "Авторазрешения выключены. Новые запросы требуют подтверждения; уже выданные разрешения не отзываются.")
        render()
    }
    @objc func endCall() { send(["command": "end_call"]); log("Запрошено завершение звонка.") }
    @objc func toggleConnection() {
        if process != nil { send(["command": "disconnect"]); state.title = "Отключаемся"; state.detail = "Ждём штатного завершения аудиосеанса."; render(); return }
        start()
    }
    func start() {
        guard preview == nil else { return }
        let child = Process(); let incoming = Pipe(); let outgoing = Pipe(); let errors = Pipe()
        child.executableURL = root.appendingPathComponent("build/voice/venv/bin/python")
        child.arguments = ["-u", root.appendingPathComponent("scripts/bluetooth_conversation.py").path, "--run", "--system-gateway", "--desktop-control", "--agent-mode", "--agent-cwd", workdir.path]
        if autoApproveTools { child.arguments?.append("--auto-approve-tools") }
        child.currentDirectoryURL = root
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "\(NSHomeDirectory())/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PYTHONUNBUFFERED"] = "1"; env["W300_AGENT_PROMPT"] = agentPrompt; child.environment = env
        child.standardInput = incoming; child.standardOutput = outgoing; child.standardError = errors
        child.terminationHandler = { process in
            DispatchQueue.main.async {
                guard self.process === process else { return }
                self.process = nil; self.input = nil; self.pending.removeAll(); self.clearRequest()
                let recovery = self.state.needsPhoneRestart
                let recoveryDetail = self.state.detail
                self.state = ClientState()
                self.state.title = process.terminationStatus == 0 ? "Клиент остановлен" : "Ошибка подключения"
                self.state.detail = process.terminationStatus == 0 ? "Можно снова подключить телефон." : "Подробности в журнале ниже. Повторный запуск не выполняется автоматически."
                if recovery {
                    self.state.needsPhoneRestart = true
                    self.state.title = "Перезапустите телефон"; self.state.detail = recoveryDetail
                }
                self.log("Клиент завершён, код \(process.terminationStatus).")
                self.render()
                if self.quitting { NSApp.terminate(nil) }
            }
        }
        do {
            try child.run(); process = child; input = incoming.fileHandleForWriting
            state = ClientState(); state.running = true; state.title = "Подключаем телефон"; state.detail = "Поиск сопряжённого W300i…"; render()
            readLines(outgoing.fileHandleForReading, json: true, child: child); readLines(errors.fileHandleForReading, json: false, child: child)
        } catch { log("Не удалось запустить клиент: \(error.localizedDescription)"); state.title = "Ошибка запуска"; render() }
    }

    func readLines(_ handle: FileHandle, json: Bool, child: Process) {
        DispatchQueue.global(qos: .utility).async {
            var buffer = Data()
            while true {
                let data = handle.availableData
                if data.isEmpty { break }
                buffer.append(data)
                while let newline = buffer.firstIndex(of: 10) {
                    let row = Data(buffer[..<newline]); buffer.removeSubrange(...newline)
                    DispatchQueue.main.async {
                        guard self.process === child else { return }
                        if json, let object = try? JSONSerialization.jsonObject(with: row) as? [String: Any] { self.receive(object) }
                        else if let text = String(data: row, encoding: .utf8), !text.isEmpty { self.log(text) }
                    }
                }
                if buffer.count > 1024 * 1024 { buffer.removeAll() }
            }
        }
    }

    func receive(_ row: [String: Any]) {
        state.receive(row)
        switch row["event"] as? String ?? "" {
        case "agent_transcript": log((row["role"] as? String == "user" ? "Вы: " : "Codex: ") + (row["text"] as? String ?? ""))
        case "agent_delegation": log("Голосовой сервис начал передачу задачи агенту…")
        case "agent_turn_started": log("Агент принял задачу и начал работу.")
        case "agent_activity":
            let failed = (row["exit_code"] as? Int ?? 0) != 0 || row["status"] as? String == "failed"
            log((row["phase"] as? String == "started" ? "▶ " : failed ? "✕ " : "✓ ") + (row["text"] as? String ?? "Действие агента"))
        case "agent_auto_approved": log("Автоматически разрешено: \(row["method"] as? String ?? "инструмент")")
        case "agent_approval_mode": log(row["enabled"] as? Bool == true ? "Клиент принял настройку авторазрешений." : "Клиент вернулся к ручным разрешениям.")
        case "agent_request": pending.append(row); showNextRequest()
        case "agent_request_resolved":
            let id = row["request_id"] as? String
            pending.removeAll { $0["request_id"] as? String == id }
            if currentRequest?["request_id"] as? String == id { clearRequest(); showNextRequest() }
        case "call_finished":
            pending.removeAll(); clearRequest()
            log(row["voice_call_reached"] as? Bool == false
                ? "Разговор не начался. \(state.detail)"
                : "Звонок завершён. Телефон и звук освобождены.")
        case "voice_call_active": log("Голосовой разговор начался.")
        case "agent_thread": log("Агент подключён. Рабочая папка: \(row["cwd"] as? String ?? "")")
        case "agent_turn_complete":
            if row["status"] as? String == "failed" { log("Ошибка агента: \(row["error"] ?? "неизвестная причина")") }
        case "agent_error": log("Ошибка агента: \(row["detail"] ?? "неизвестная причина")")
        case "mac_disconnect_unconfirmed", "phone_restart_required", "cleanup_held", "desktop_command_error", "agent_response_error": log(row["detail"] as? String ?? "Нужно проверить состояние клиента.")
        default: break
        }
        state.needsApproval = !pending.isEmpty; render()
    }

    func clearRequest() {
        for view in requestBox.arrangedSubviews { requestBox.removeArrangedSubview(view); view.removeFromSuperview() }
        currentRequest = nil; answers.removeAll(); mcpInput = nil; requestBox.isHidden = true
    }
    func showNextRequest() {
        guard currentRequest == nil, let request = pending.first else { return }
        currentRequest = request; requestBox.isHidden = false
        let params = request["params"] as? [String: Any] ?? [:]
        let method = request["method"] as? String ?? ""
        let heading = NSTextField(labelWithString: "Codex запрашивает ваше решение")
        heading.font = .systemFont(ofSize: 13, weight: .semibold); heading.textColor = .systemOrange; requestBox.addArrangedSubview(heading)
        if method == "item/tool/requestUserInput", let questions = params["questions"] as? [[String: Any]] {
            for question in questions {
                let options = (question["options"] as? [[String: Any]] ?? []).compactMap { $0["label"] as? String }.joined(separator: " / ")
                let label = NSTextField(wrappingLabelWithString: (question["question"] as? String ?? "Вопрос") + (options.isEmpty ? "" : "\n" + options))
                requestBox.addArrangedSubview(label)
                let field: NSTextField = (question["isSecret"] as? Bool == true) ? NSSecureTextField() : NSTextField()
                field.placeholderString = "Ответ"; field.widthAnchor.constraint(equalToConstant: 480).isActive = true
                answers[question["id"] as? String ?? ""] = field; requestBox.addArrangedSubview(field)
            }
        } else {
            let visible: [String: Any] = params.filter { !["_meta", "threadId", "turnId", "itemId", "requestedSchema"].contains($0.key) }
            let data = (try? JSONSerialization.data(withJSONObject: visible, options: [.prettyPrinted, .sortedKeys])) ?? Data()
            let details = NSTextView(); details.isEditable = false; details.isSelectable = true; details.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
            if method == "mcpServer/elicitation/request", let message = params["message"] as? String {
                let meta = params["_meta"] as? [String: Any] ?? [:]
                details.string = message + "\n\n" + (meta["subtitle"] as? String ?? "")
            } else { details.string = String(data: data, encoding: .utf8) ?? method }
            let scroll = NSScrollView(); scroll.hasVerticalScroller = true; scroll.documentView = details
            details.autoresizingMask = [.width]; details.textContainer?.widthTracksTextView = true
            scroll.heightAnchor.constraint(equalToConstant: 115).isActive = true; scroll.widthAnchor.constraint(equalToConstant: 480).isActive = true
            requestBox.addArrangedSubview(scroll)
            if method == "mcpServer/elicitation/request" && needsMCPFields(params) {
                let field = NSTextField(); field.placeholderString = "Ответ в формате JSON"; mcpInput = field; requestBox.addArrangedSubview(field)
            }
        }
        let allow = NSButton(title: answers.isEmpty ? "Разрешить один раз" : "Ответить", target: self, action: #selector(acceptRequest)); allow.bezelStyle = .rounded
        let deny = NSButton(title: "Отказать", target: self, action: #selector(declineRequest)); deny.bezelStyle = .rounded
        if let offered = params["availableDecisions"] as? [Any] { allow.isEnabled = offered.contains { ($0 as? String) == "accept" } }
        requestBox.addArrangedSubview(NSStackView(views: [allow, deny])); showWindow()
    }
    @objc func acceptRequest() {
        guard let request = currentRequest else { return }
        var response: [String: Any] = ["command": "agent_response", "request_id": request["request_id"] ?? "", "action": answers.isEmpty ? "accept" : "answer"]
        if !answers.isEmpty { response["answers"] = answers.mapValues { $0.stringValue } }
        if let field = mcpInput {
            guard let data = field.stringValue.data(using: .utf8), let content = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { NSSound.beep(); return }
            response["content"] = content
        } else if request["method"] as? String == "mcpServer/elicitation/request" {
            // A permission prompt with an empty object schema needs only the
            // explicit button click; never require the user to type JSON {}.
            response["content"] = [String: Any]()
        }
        send(response)
    }
    @objc func declineRequest() {
        guard let request = currentRequest else { return }
        send(["command": "agent_response", "request_id": request["request_id"] ?? "", "action": "decline"])
    }
    @objc func quit() {
        if process == nil { NSApp.terminate(nil); return }
        quitting = true; send(["command": "disconnect"])
        state.title = "Завершаем работу"; state.detail = "Останавливаем разговор. Если телефон не подтвердит восстановление звука, закроем клиент с требованием перезапустить W300i."; render()
    }
}

if CommandLine.arguments.contains("--self-test") {
    var state = ClientState()
    state.receive(["event": "control_ready"]); assert(state.running && !state.inCall)
    state.receive(["event": "voice_call_active"]); assert(state.inCall && state.symbol == "phone.fill")
    state.receive(["event": "agent_request"]); assert(state.needsApproval)
    state.receive(["event": "call_finished"]); assert(!state.inCall && !state.needsApproval)
    state.receive(["event": "call_finished", "voice_call_reached": false, "needs_phone_restart": true])
    assert(state.title == "Разговор не начался" && state.detail.contains("аккумулятор"))
    state.receive(["event": "preparing_phone"]); assert(state.sessionPending)
    state.receive(["event": "cleanup_held"]); assert(state.sessionPending && !state.inCall)
    state.receive(["event": "phone_restart_required", "detail": "restart handset"])
    assert(state.needsPhoneRestart && !state.sessionPending && !state.inCall)
    assert(!needsMCPFields(["requestedSchema": ["type": "object", "properties": [String: Any]()]]))
    assert(needsMCPFields(["requestedSchema": ["type": "object", "properties": ["name": ["type": "string"]]]]))
    print("Menu-bar state tests passed; no Bluetooth or audio used.")
} else {
    let app = NSApplication.shared
    let delegate = AppDelegate(); app.delegate = delegate; app.run()
}
