"""Codex agent settings and explicit desktop approval routing for live voice."""
from pathlib import Path
import uuid
import asyncio

INSTRUCTIONS = '''Ты Codex на Mac пользователя. Пользователь разговаривает через W300i.
Выполняй его задачи доступными инструментами: проверяй файлы и состояние компьютера,
редактируй проект, запускай команды, ищи сведения, когда это нужно для задачи.
Не выдавай предположения за выполненные действия. Сообщай результат по-русски кратко.
Для действий вне разрешений используй штатный запрос: W300 Codex обработает его
вручную или автоматически согласно выбранной пользователем настройке.
Не отправляй сообщения другим людям без явной просьбы. Не меняй прошивку телефона,
Bluetooth/DSP-загрузчики или сам клиент разговора в ходе звонка без отдельной просьбы.
Не запускай дополнительных агентов, если пользователь явно этого не попросил.
Для простой просьбы открыть известный URL или приложение на Mac выбирай короткий
путь: штатный open через доступный командный инструмент, если это соответствует
указанному пользователем браузеру. Не исследуй страницы и не делай серию снимков
для одного лишь открытия. Если нужно читать сайт, нажимать элементы или проверить
содержимое — используй браузерный инструмент и проверяй результат. Успех open
подтверждает только передачу команды macOS, а не загрузку содержимого страницы.
'''
VOICE_INSTRUCTIONS = '''Ты голосовой интерфейс Codex, работающего на Mac пользователя.
Говори естественно по-русски. Для действий на компьютере, проверки фактов, файлов
и команд передавай задачу backing Codex через механизм delegation/handoff.
Когда законченная просьба понятна, передавай её сразу, без предварительной беседы
и повторного вопроса о подтверждении. Передавай точную команду и указанный URL.
Не утверждай, что у тебя нет инструментов: инструменты доступны backing Codex.
Не сообщай об успехе до финального подтверждённого результата backing Codex.
Промежуточное «Открою» или «Сделаю», старт инструмента и ожидание разрешения —
не результат. Пока агент работает, говори только «Выполняю» или «Жду разрешения».
Если ожидается разрешение, скажи,
что запрос показан в приложении W300 Codex на Mac. Не говори, что ждёшь разрешения,
если запрос уже разрешён автоматически или инструмент уже завершился. Дослушивай, не угадывай слова.
При перебивании слушай новую реплику. Не говори до вопроса пользователя.'''

APPROVALS = {
    'item/commandExecution/requestApproval', 'item/fileChange/requestApproval',
    'item/permissions/requestApproval', 'item/tool/requestUserInput',
    'mcpServer/elicitation/request',
}


def server_command(agent=False):
    command = ['codex', 'app-server', '--stdio', '--disable', 'multi_agent', '--disable', 'multi_agent_v2']
    if not agent:
        for feature in ('shell_tool', 'apps', 'apply_patch_freeform'):
            command += ['--disable', feature]
    return command


def validate_agent_prompt(value):
    if not isinstance(value, str) or '\0' in value or len(value.encode('utf-8')) > 32768:
        raise ValueError('Invalid or too long agent instructions')
    return value


def prompt_with_preferences(base, custom=''):
    custom = validate_agent_prompt(custom).strip()
    return base if not custom else base + '\n\nИнструкции пользователя из настроек W300 Codex:\n' + custom


def thread_settings(cwd, custom_prompt=''):
    directory = Path(cwd).expanduser().resolve(strict=True)
    if not directory.is_dir(): raise ValueError('Рабочая папка не существует')
    return dict(cwd=str(directory), ephemeral=True, sandbox='workspace-write',
                approvalPolicy='on-request', approvalsReviewer='user',
                developerInstructions=prompt_with_preferences(INSTRUCTIONS, custom_prompt))


def choose_model(catalog):
    models = catalog.get('data', [])
    selected = next((m for m in models if m.get('isDefault')), None)
    if not selected or not selected.get('model'):
        raise RuntimeError('Codex did not return an available default agent model')
    return selected['model'], selected.get('defaultReasoningEffort')


class ApprovalBridge:
    def __init__(self, notify, auto_approve=False):
        self.notify = notify
        self.auto_approve = auto_approve
        self.answer_lock = asyncio.Lock()
        self.pending = {}
        self.nonce = uuid.uuid4().hex

    async def request(self, app, obj):
        method = obj['method']
        if method not in APPROVALS:
            await app.send(dict(id=obj['id'], error=dict(code=-32601, message='Unsupported desktop request: ' + method)))
            return
        key = self.nonce + ':' + str(obj['id'])
        if key in self.pending: raise ValueError('Duplicate pending approval')
        self.pending[key] = obj
        if self.auto_approve and self.automatic_answer(obj) is not None:
            await self.approve_automatically(app, key)
        else:
            self.notify('agent_request', request_id=key, method=method, params=obj.get('params', {}))

    @staticmethod
    def automatic_answer(obj):
        method, params = obj['method'], obj.get('params', {})
        if method in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval'):
            offered = params.get('availableDecisions')
            return dict(action='accept') if not offered or 'accept' in offered else None
        if method == 'item/permissions/requestApproval':
            return dict(action='accept')
        if method == 'mcpServer/elicitation/request':
            schema = params.get('requestedSchema', {})
            # Only a plain confirmation: never invent form answers or complete URL flows.
            if (params.get('mode', 'form') == 'form' and schema.get('type') == 'object'
                    and schema.get('properties') == {} and not schema.get('required')
                    and set(schema) <= {'type', 'properties', 'required', 'additionalProperties', 'title', 'description'}):
                return dict(action='accept', content={})
        return None

    async def approve_automatically(self, app, key):
        async with self.answer_lock:
            obj = self.pending.get(key)
            if obj is None or not self.auto_approve: return
            response = self.automatic_answer(obj)
            if response is None: return
            await self._answer(app, dict(request_id=key, **response))
            self.notify('agent_auto_approved', request_id=key, method=obj['method'])

    async def set_auto_approve(self, app, enabled):
        if type(enabled) is not bool: raise ValueError('Expected boolean auto approval setting')
        self.auto_approve = enabled
        for key in list(self.pending):
            if not enabled: break
            await self.approve_automatically(app, key)


    async def answer(self, app, message):
        async with self.answer_lock:
            await self._answer(app, message)

    async def _answer(self, app, message):
        key = str(message.get('request_id', ''))
        obj = self.pending.get(key)
        if obj is None: raise ValueError('Approval is no longer pending')
        method, params = obj['method'], obj.get('params', {})
        action = message.get('action')
        if action not in ('accept', 'decline', 'answer'):
            raise ValueError('Invalid approval action')
        if method in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval'):
            if action not in ('accept', 'decline'): raise ValueError('Expected approval decision')
            available = params.get('availableDecisions')
            if available and action not in available: raise ValueError('Decision not offered by server')
            result = dict(decision=action)
        elif method == 'item/permissions/requestApproval':
            result = dict(permissions={k:v for k,v in params.get('permissions', {}).items() if v is not None}
                          if action == 'accept' else {}, scope='turn')
        elif method == 'item/tool/requestUserInput':
            answers = message.get('answers', {})
            if not isinstance(answers, dict): raise ValueError('Invalid answers')
            allowed = {q['id'] for q in params.get('questions', [])}
            if set(answers) - allowed: raise ValueError('Unknown question')
            if any(not isinstance(v, str) or len(v) > 10000 for v in answers.values()):
                raise ValueError('Invalid answer text')
            result = dict(answers={k:dict(answers=[v]) for k,v in answers.items()})
        else:
            # MCP forms have server-specific schemas. UI explicitly cancels or
            # supplies JSON; nothing is inferred from a bare Accept click.
            content = message.get('content')
            if action == 'accept' and not isinstance(content, dict):
                raise ValueError('MCP form requires explicit structured answers')
            result = dict(action='accept' if action == 'accept' else 'decline', content=content if action == 'accept' else None, _meta=None)
        await app.send(dict(id=obj['id'], result=result))
        del self.pending[key]
        self.notify('agent_request_resolved', request_id=key)

    async def cancel_all(self, app):
        for key in list(self.pending):
            await self.answer(app, dict(request_id=key, action='decline'))


def activity(event):
    method, params = event.get('method', ''), event.get('params', {})
    if method == 'turn/started':
        return dict(event='agent_turn_started', turn_id=params.get('turn', {}).get('id'))
    if method == 'thread/realtime/transcript/done':
        return dict(event='agent_transcript', role=params.get('role', ''), text=params.get('text', ''))
    if method in ('item/started', 'item/completed'):
        item = params.get('item', {})
        kind = item.get('type', '')
        if kind in ('reasoning', 'userMessage'): return None
        text = item.get('command') or item.get('tool') or item.get('text') or kind
        return dict(event='agent_activity', phase='started' if method.endswith('/started') else 'completed',
                    kind=kind, text=str(text)[:12000], status=item.get('status'), exit_code=item.get('exitCode'),
                    turn_id=params.get('turnId'), item_id=item.get('id'))
    if method == 'turn/completed':
        turn = params.get('turn', {})
        return dict(event='agent_turn_complete', status=turn.get('status'), error=turn.get('error'))
    if method == 'error': return dict(event='agent_error', detail=params.get('error', {}).get('message', params.get('message', str(params))))
    return None
