# Диагностика

| Симптом | Что проверить |
|---|---|
| `doctor` сообщает отсутствующий bundle | Нужны собственные проверенные артефакты, см. PHONE. Чистый clone их не содержит. |
| Нет `codex` | CLI должен быть доступен через `~/.local/bin`, Homebrew или обычный PATH; проверить `codex login status`. |
| `thread/realtime/start` отклонён | Проверить версию CLI и доступ аккаунта к экспериментальному realtime; не заменять токены вручную. |
| Mac не видит телефон | Включить Bluetooth, проверить сопряжение и локальный target. Не путать имя с Bluetooth-адресом. |
| Запрос Bluetooth не появляется | Проверить System Settings → Privacy & Security → Bluetooth для правильного helper. Не сбрасывать все разрешения. |
| «Функции телефона недоступны…» | Это USB file-transfer режим. Для Bluetooth-звонка отключить USB. |
| `Call ended` до начала речи | Сохранить selected error/phase из отчёта; не утверждать, что разговор состоялся. |
| Гудки есть, голоса нет | На v5 это подтверждённая смена DSP image после MP3; v6 исправление ещё требует live-проверки. |
| `original image` / hash mismatch | Не ослаблять защиту. Проверить точную сборку и что штатный звук не сменил DSP. |
| `cleanup_held` | Сохранить диагностику. «Отключить» или «Выйти» прекращает ожидание после ограниченного периода; при отсутствии подтверждения восстановления клиент потребует перезапустить телефон. Не запускать второй клиент. |
| Белый экран / перезапуски | Отключить USB, вынуть аккумулятор на 10 секунд, включить без кабеля. Не открывать Codex до нормальной загрузки. |
| Звук тихий или обрывается | Проверить выбранный W300 output, настройки громкости и аудиосостояние. Сначала держать телефон в стороне от уха. |
| UI закрывается, иконка остаётся | Это штатно: закрытие окна не завершает приложение. Использовать меню W300 → Выйти. |

Если сбой произошёл **во время прошивки**, сначала определить, восстановлена ли
исходная загрузочная область. Обычные советы по перезагрузке не заменяют процедуру
recovery. Не включать аппарат посреди незавершённой двухэтапной установки.

Для issue достаточно версии macOS/CLI, модели/MAIN/CID, commit, последней phase,
error code, последовательности действий и факта возврата в меню. Не публикуйте
IMEI, MAC, GDFS, firmware, полные transcripts, auth.json или дампы памяти.


## Обрыв сразу после соединения

В исследованных отказах нативный владелец сохранял `stop reason=6`,
`shared_audio.refusal=4`: второй путь штатного `@AUDIO` менял настройки PCM.
Затем `route_error=7` блокировал восстановление, и старый Mac-клиент бесконечно
ждал его подтверждения. Это отличается от ошибки доступа к инструментам или
недоступности голосового сервиса. Точное штатное звуковое событие пока не установлено.

Клиент исправляет повторную запись громкости и переносит её до запуска потока,
а также обрабатывает отмену и зависшее завершение. Если UI требует перезапуска,
выключите телефон, выньте аккумулятор на 10 секунд, включите снова и только
после этого начинайте новый звонок. Закрытие приложения само по себе не
подтверждает восстановление DSP телефона.


В отдельном отказе второго звонка Mac видел прежнюю `DONE (11)` до того, как
OSE-процесс обработал `CONV_RESTART`. Он начинал освобождение сеанса, а процесс
телефона уже переходил к подготовке нового. Теперь `DONE` с обнулённым снимком
STOP считается ожидающим перезапуском, пока не наблюдалась новая фаза или новая
причина остановки. Это исправление на Mac не требует изменения прошивки.


## Voice acknowledges quickly but actions start late

The spoken acknowledgement is not proof that the backing agent has started.
The Mac activity log now distinguishes “voice service started handing off the
request”, “agent started”, and individual tool starts/completions.

A synthetic-speech probe on 2026-12-02 reproduced the delay without a phone or
microphone: 19.275 seconds from `delegation.created` to receipt of
`handoff_request`, then 0.001 seconds to `turn/started`, and about 6 seconds to
the first command. Local event queue delay stayed below 0.3 ms. A separate
read-only direct request started its turn in 0.019 seconds and executed its
command after 6.874 seconds. These are individual measurements, not an SLA or
a controlled benchmark of model reasoning. They localize the large observed
pause to the voice handoff path; they do not establish its internal cause.

Session reports now retain receive timestamps, queue delay, turn/item IDs and
agent reasoning effort. They do not record private reasoning text. Compare
correlated events, not an arbitrary delegation with the next turn when several
requests overlap. Reports are local and written on session completion.

The agent instructions favor one macOS `open` command for a simple request to
open a known URL, while retaining browser tools for page interaction and content
verification. This avoids unnecessary browser exploration but does not fix
upstream handoff latency. The client does not issue a speculative duplicate
`turn/start`: an automatic handoff could otherwise execute the same action twice.


## Phone asks to enable remote control

W300i also advertises a separate HID “Mouse & Keyboard” service. Codex uses
DUN/RFCOMM for control and HFP/SCO for speech; it does not require phone-as-keyboard
remote control. You can decline the handset's remote-control request.

An experimental client called `IOBluetoothIgnoreHIDDevice` before connecting.
Connection failures were subsequently reported, so this suppression has been
withdrawn. The current helper calls `IOBluetoothRemoveIgnoredHIDDevice` for the
selected paired phone before connecting, to undo a hint left by that build.
Other keyboards and mice are unaffected. A live Bluetooth check after the
rollback identified resident protocol v4 and closed normally, without starting
audio or writing to the phone. This does not prove the underlying failure
mechanism; suppression of the handset prompt remains unresolved. Firmware and
pairing are not changed.

The legacy C device-reference bridge is isolated in `w300_hid_policy.m`, because
Swift disallows the deprecated `getDeviceRef` method. These APIs return no
acknowledgement; an actual connection and handset check are still required.
The helper may need its usual macOS Bluetooth permission again after an ad-hoc
signed rebuild.

The separate [phone-side HID rejection patch](HID.md) bypasses the prompt using
the stock rejection path. Installation readback, normal boot and absence of the
prompt are confirmed on the research handset; see its precise verification scope.
