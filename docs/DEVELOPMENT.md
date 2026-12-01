# Разработка и воспроизводимость

## Mac без телефона

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/test_host.py
python3.11 scripts/build_macos_client.py
python3.11 scripts/build_audio_stream.py
python3.11 scripts/build_bluetooth_control.py
sh scripts/build_w300_bluetooth.sh
```

Билдеры запускают self-tests, но не подключают Bluetooth и не включают микрофон.
Host-тесты используют scripted peers; проверяют очередь, отмену, stop/release,
неповторение неопределённых команд, approvals и повторное соединение.
CI выполняет эти проверки на macOS. Полный native/DSP аппаратный тест в CI
не выполняется: нет устройства, firmware inputs и акустического наблюдения.

## Offline UI preview / screenshots

```sh
python3.11 scripts/build_macos_client.py --preview ready
python3.11 scripts/build_macos_client.py --preview call
python3.11 scripts/build_macos_client.py --preview approval
```

Открыть соответствующее `build/preview-*/W300 Codex.app`. Preview имеет отдельный
bundle ID, демонстрационный путь и синтетический текст; start() отключён. Через
Cmd+S / меню приложения «Сохранить снимок UI» сохраняется PNG содержимого окна
в `docs/images/mac-{ready,call,approval}.png`. Это снимок реального AppKit UI,
без чужих окон рабочего стола, системных уведомлений и приватной переписки.

## Нативная часть

`native/ram/loader.c` включает local_app/local_ring/local_prime только с
`CODEX_LOCAL_APP`. ABI, OSE ownership, stop ACK, original-image guard и короткие
модули отделены от UI. GNU Arm Embedded (`arm-none-eabi-*`) и Unicorn нужны
для native build/emulation; обычная Mac-сборка их не использует.

Исторические генераторы используют `build/main.raw`, извлечённые DSP-блоки,
`pcm_monitor_image.h`, промежуточные verified providers и pinned sectors.
Они находятся в research archive с исходными зависимостями, но **не образуют
самодостаточный публичный build pipeline**. Не запускайте все файлы подряд.
План получения воспроизводимой сборки описан в PHONE.

## Публикация

`.gitignore` исключает runtime state, bundles, firmware, звук и backups.
Дополнительно `scripts/check_public.py` проверяет именно tracked файлы на
запрещённые артефакты и типичные приватные значения. Это вспомогательная проверка,
а не гарантия отсутствия всех возможных секретов. Перед выпуском вручную просмотреть
staged diff и картинки. Не добавлять `build/` через `git add -f`.
