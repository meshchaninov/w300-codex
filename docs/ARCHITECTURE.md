# Архитектура и жизненный цикл

## Три части

**Телефон.** Native ARM-код в stock OSE-среде: UI book, resident host,
процессы обработки Bluetooth-событий, HFP-service, SCO и DSP/codec routing.
Модули используют узкие интерфейсы resident providers. Код рассчитан на точную
версию firmware и не является общим SDK для всех Sony Ericsson.

**Mac.** AppKit UI → Python supervisor → W300 Control (RFCOMM/HFP) и CoreAudio
stream helper. C ring buffer и ограниченные PCM-очереди связывают CoreAudio
с aiortc. Bluetooth control и звуковой канал разделены. Системные input/output
по умолчанию не переключаются; громкость меняется только у выбранного W300 output.

**Codex.** Локальный `codex app-server --stdio`, JSON-RPC, ephemeral thread,
экспериментальный realtime WebRTC и delegation к backing agent. Аудио подаётся
кадрами 20 ms: SCO/CoreAudio 8 kHz mono, realtime PCM-track 24 kHz mono.
Ресемплинг не добавляет частот, отсутствующих в телефонном аудиотракте.

## Соединение

```mermaid
sequenceDiagram
    participant P as W300i
    participant M as Mac supervisor
    participant V as Voice / Agent
    P->>P: Codex menu → local files → ringback
    M->>P: Identify + verify bundle ID
    M->>V: Prepare voice session
    M->>P: Start request
    P->>P: Stop ringback + restore volume
    P->>P: v6 native record priming + stop ACK
    P->>P: Check original DSP image
    P-->>M: Publish HFP + native ready
    M->>P: Establish SCO
    M->>V: Start audio
    P<<->>V: Duplex speech through Mac
    P->>M: Back / stop request
    M->>P: Observe native cleanup
    P-->>M: Restore confirmed
    M->>V: Release audio session
```

Последовательность после гудков в v6 проверена ARM-тестом с имитацией OS/audio;
живой тест ещё требуется. При несовпадении DSP нельзя продолжать по схеме.

## Протокол управления

`AT*ECODEX` работает по Bluetooth RFCOMM. Запросы содержат session ID и
последовательный номер; результат читается отдельно. Один запрос за раз.
Потерянное подтверждение изменяющей команды **не** приводит к повтору этой команды.
Звуковые данные не проходят через AT или OBEX.

Resident protocol 4 возвращает полный bundle identity. Mac проверяет SHA-256
конкатенации четырёх providers и screen. Локальная версия отклоняет загрузочные
операции; при несовместимости Mac не заменяет приложение молча.
Режимы: ready/loading/running/stopping и ошибки различаются; phase DONE нужна
для подтверждения завершения. Закрытое окно само по себе недостаточно.

## Владение звуком

- STOP диктофона не равен stop acknowledgement. END/FREE выполняются после ACK.
- Ringback должен завершить свой audio handle до нового графа.
- DSP-патч разрешён только для ожидаемого исходного образа и остановленных потоков.
- При неопределённом восстановлении `cleanup_held` удерживает сеанс; не выполняется
  автоматический новый звонок и силовое освобождение работающего DSP.
- Back-race обрабатывается только при доказанном закрытом READY того же SID/tag.
- Системные звуки, вторые аудиопотоки и некоторые гонки пока остаются зоной риска.

## Agent approvals

Каждому запросу присваивается случайный scope + request ID. Ответ от прошлого
звонка не может разрешить действие нового. В UI маршрутизируются command/file
approvals, permissions, user input и MCP elicitation. Отсутствие полей MCP формы
не требует ввода JSON; заполненная форма проверяется отдельно. Неизвестные
методы не выполняются автоматически. Разрешения выдаются на текущий turn.

UI сохраняет `autoApproveTools` в UserDefaults (по умолчанию false). При старте
настройка передаётся через `--auto-approve-tools`, при изменении — JSON-командой
`set_auto_approve_tools` через supervisor и voice process в ApprovalBridge.
Supervisor хранит выбор между звонками и синхронизирует его с созданием дочернего
процесса. Bridge принимает только поддерживаемые запросы разрешения и пустые
MCP-подтверждения, соблюдая `availableDecisions`. Вопросы и формы с данными
остаются в UI. Штатная политика `on-request` сохраняется; это обработка запросов,
а не подмена политики значением `never`. Журнал получает `agent_auto_approved`.
Сериализация ответов предотвращает двойное решение при одновременном клике
пользователя и включении автоматического режима.

Схема не делает все инструменты ChatGPT Desktop автоматически доступными.
Фактические возможности определяются локальным app-server и его подключениями.
