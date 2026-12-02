import unittest
from pathlib import Path
from voice_agent import ApprovalBridge, server_command, thread_settings, activity, choose_model, prompt_with_preferences, VOICE_INSTRUCTIONS, INSTRUCTIONS


class App:
    def __init__(self): self.sent = []
    async def send(self, value): self.sent.append(value)


class Tests(unittest.IsolatedAsyncioTestCase):
    def test_custom_instructions_reach_agent_and_voice_preserving_defaults(self):
        prompt='Обращайся ко мне на ты. Отвечай кратко.\nНе используй эмодзи.'
        settings=thread_settings(Path(__file__).parent,prompt)
        self.assertTrue(settings['developerInstructions'].startswith(INSTRUCTIONS))
        self.assertTrue(settings['developerInstructions'].endswith(prompt))
        self.assertTrue(prompt_with_preferences(VOICE_INSTRUCTIONS,prompt).endswith(prompt))
        self.assertEqual(thread_settings(Path(__file__).parent,'')['developerInstructions'],INSTRUCTIONS)
        for invalid in (None,12,'x\0y','я'*17000):
            with self.assertRaises(ValueError):thread_settings(Path(__file__).parent,invalid)

    async def asyncSetUp(self):
        self.events = []; self.app = App()
        self.bridge = ApprovalBridge(lambda event, **values: self.events.append((event, values)))

    async def request(self, method, params=None):
        await self.bridge.request(self.app, dict(id=7, method=method, params=params or {}))
        self.key = self.events[-1][1]['request_id']
        self.assertEqual(self.app.sent, [])

    async def test_command_not_approved_until_explicit_matching_answer(self):
        await self.request('item/commandExecution/requestApproval')
        with self.assertRaises(ValueError): await self.bridge.answer(self.app, dict(request_id=8, action='accept'))
        await self.bridge.answer(self.app, dict(request_id=self.key, action='accept'))
        self.assertEqual(self.app.sent[-1], dict(id=7, result=dict(decision='accept')))
        with self.assertRaises(ValueError): await self.bridge.answer(self.app, dict(request_id=self.key, action='accept'))

    async def test_server_decisions_are_respected(self):
        await self.request('item/commandExecution/requestApproval', {'availableDecisions':['decline']})
        with self.assertRaises(ValueError): await self.bridge.answer(self.app, dict(request_id=self.key, action='accept'))
        self.assertEqual(self.app.sent, [])

    async def test_stop_denies_pending_requests(self):
        await self.request('item/fileChange/requestApproval')
        await self.bridge.cancel_all(self.app)
        self.assertEqual(self.app.sent[-1]['result'], {'decision':'decline'})
        self.assertFalse(self.bridge.pending)

    async def test_permissions_are_exact_requested_and_only_for_turn(self):
        await self.request('item/permissions/requestApproval', {'permissions':{'network':{'enabled':True},'fileSystem':None}})
        await self.bridge.answer(self.app, dict(request_id=self.key, action='accept'))
        self.assertEqual(self.app.sent[-1]['result'], {'permissions':{'network':{'enabled':True}},'scope':'turn'})

    async def test_question_answers_validate_ids_and_schema(self):
        await self.request('item/tool/requestUserInput', {'questions':[{'id':'folder'}]})
        with self.assertRaises(ValueError):
            await self.bridge.answer(self.app, dict(request_id=self.key, action='answer',answers={'wrong':'x'}))
        await self.bridge.answer(self.app, dict(request_id=self.key, action='answer',answers={'folder':'docs'}))
        self.assertEqual(self.app.sent[-1]['result'], {'answers':{'folder':{'answers':['docs']}}})

    async def test_unsupported_dynamic_execution_is_not_automatically_run(self):
        await self.bridge.request(self.app,dict(id=3,method='item/tool/call',params={'command':'anything'}))
        self.assertEqual(self.app.sent[-1]['error']['code'], -32601)

    async def test_response_from_previous_call_cannot_approve_same_server_id(self):
        await self.request('item/commandExecution/requestApproval')
        other = ApprovalBridge(lambda *a, **k: None)
        await other.request(self.app, dict(id=7,method='item/commandExecution/requestApproval',params={}))
        with self.assertRaises(ValueError): await other.answer(self.app, dict(request_id=self.key,action='accept'))
        self.assertEqual(self.app.sent, [])

    async def test_auto_approval_accepts_only_requested_permission_types(self):
        await self.bridge.set_auto_approve(self.app, True)
        cases = [
            ('item/commandExecution/requestApproval', {}, {'decision':'accept'}),
            ('item/fileChange/requestApproval', {}, {'decision':'accept'}),
            ('item/permissions/requestApproval', {'permissions':{'network':{'enabled':True},'fileSystem':None}},
             {'permissions':{'network':{'enabled':True}},'scope':'turn'}),
            ('mcpServer/elicitation/request', {'requestedSchema':{'type':'object','properties':{}}},
             {'action':'accept','content':{},'_meta':None}),
        ]
        for method, params, result in cases:
            await self.bridge.request(self.app, dict(id=7,method=method,params=params))
            self.assertEqual(self.app.sent[-1]['result'], result)
            self.assertFalse(self.bridge.pending)
        self.assertEqual(sum(e[0]=='agent_auto_approved' for e in self.events),4)
        self.assertFalse(any(e[0]=='agent_request' for e in self.events))

    async def test_auto_mode_does_not_invent_answers_or_server_decisions(self):
        await self.bridge.set_auto_approve(self.app, True)
        cases = [
            ('item/tool/requestUserInput', {'questions':[{'id':'folder'}]}),
            ('item/commandExecution/requestApproval', {'availableDecisions':['decline']}),
            ('mcpServer/elicitation/request', {'requestedSchema':{'type':'object','properties':{'path':{'type':'string'}}}}),
            ('mcpServer/elicitation/request', {'mode':'url','url':'https://example.com'}),
        ]
        for i,(method,params) in enumerate(cases):
            await self.bridge.request(self.app,dict(id=i,method=method,params=params))
        self.assertEqual(self.app.sent,[])
        self.assertEqual(len(self.bridge.pending),4)

    async def test_toggle_applies_to_pending_and_future_requests(self):
        await self.request('item/fileChange/requestApproval')
        await self.bridge.set_auto_approve(self.app, True)
        self.assertEqual(len(self.app.sent),1)
        await self.bridge.set_auto_approve(self.app, False)
        await self.bridge.request(self.app,dict(id=8,method='item/fileChange/requestApproval',params={}))
        self.assertEqual(len(self.app.sent),1)
        self.assertEqual(len(self.bridge.pending),1)
        with self.assertRaises(ValueError): await self.bridge.set_auto_approve(self.app,'false')
        self.assertFalse(self.bridge.auto_approve)

    async def test_initial_setting_and_manual_race_cannot_double_approve(self):
        import asyncio
        bridge=ApprovalBridge(lambda *a,**kw: None,auto_approve=True)
        await bridge.request(self.app,dict(id=1,method='item/fileChange/requestApproval'))
        self.assertEqual(len(self.app.sent),1)
        await self.request_after_reset()
        results=await asyncio.gather(self.bridge.set_auto_approve(self.app,True),
            self.bridge.answer(self.app,dict(request_id=self.key,action='accept')),return_exceptions=True)
        self.assertEqual(len(self.app.sent),1)
        self.assertFalse(self.bridge.pending)

    async def request_after_reset(self):
        self.app.sent.clear()
        await self.request('item/fileChange/requestApproval')

    def test_agent_uses_workspace_write_without_replacing_native_base_prompt(self):
        settings=thread_settings(Path(__file__).parent)
        self.assertEqual(settings['sandbox'],'workspace-write')
        self.assertEqual(settings['approvalPolicy'],'on-request')
        self.assertNotIn('baseInstructions',settings)
        self.assertNotIn('environments',settings)
        self.assertNotIn('shell_tool',server_command(True))
        self.assertIn('shell_tool',server_command(False))

    def test_activity_omits_private_reasoning(self):
        self.assertIsNone(activity({'method':'item/started','params':{'item':{'type':'reasoning','text':'hidden'}}}))
        self.assertEqual(activity({'method':'item/started','params':{'item':{'type':'commandExecution','command':'pwd'}}})['text'],'pwd')

    def test_turn_and_tool_can_be_correlated_without_reasoning_text(self):
        self.assertEqual(activity({'method':'turn/started','params':{'turn':{'id':'t1'}}}),
                         {'event':'agent_turn_started','turn_id':'t1'})
        event=activity({'method':'item/started','params':{'turnId':'t1','item':{'id':'i1','type':'commandExecution','command':'pwd'}}})
        self.assertEqual((event['turn_id'],event['item_id']),('t1','i1'))

    def test_model_comes_from_account_catalog_not_stale_global_default(self):
        self.assertEqual(choose_model({'data':[{'model':'available','isDefault':True,'defaultReasoningEffort':'medium'}]}), ('available','medium'))
        with self.assertRaises(RuntimeError): choose_model({'data':[]})


if __name__ == '__main__': unittest.main()
