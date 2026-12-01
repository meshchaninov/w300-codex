import unittest
from pathlib import Path
from voice_agent import ApprovalBridge, server_command, thread_settings, activity, choose_model


class App:
    def __init__(self): self.sent = []
    async def send(self, value): self.sent.append(value)


class Tests(unittest.IsolatedAsyncioTestCase):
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

    def test_model_comes_from_account_catalog_not_stale_global_default(self):
        self.assertEqual(choose_model({'data':[{'model':'available','isDefault':True,'defaultReasoningEffort':'medium'}]}), ('available','medium'))
        with self.assertRaises(RuntimeError): choose_model({'data':[]})


if __name__ == '__main__': unittest.main()
