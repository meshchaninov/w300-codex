import asyncio
import json
import unittest
import sys

from codex_live_audio import AppServer,arguments,watch_control,wait_audio_release,wait_audio_start,open_server_process
from contextlib import redirect_stderr
from io import StringIO


class Writer:
    def __init__(self): self.messages=[]
    def write(self, raw): self.messages.append(json.loads(raw))
    async def drain(self): pass


class Process:
    def __init__(self): self.stdin=Writer(); self.stdout=asyncio.StreamReader()
    def reply(self, value): self.stdout.feed_data((json.dumps(value)+'\n').encode())


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.process=Process(); self.client=AppServer(self.process)

    async def asyncTearDown(self):
        self.client.task.cancel()
        await asyncio.gather(self.client.task, return_exceptions=True)

    async def test_pending_request_fails_if_server_exits(self):
        call=asyncio.create_task(self.client.call('initialize', {}))
        await asyncio.sleep(0)
        self.process.stdout.feed_eof()
        with self.assertRaisesRegex(RuntimeError, 'closed'):
            await asyncio.wait_for(call, 1)
        self.assertFalse(self.client.pending)

    async def test_requests_replies_and_tool_rejection(self):
        call=asyncio.create_task(self.client.call('initialize', {}))
        await asyncio.sleep(0)
        self.process.reply(dict(id=1, result=dict(ok=True)))
        self.assertEqual(await call, dict(ok=True))
        self.process.reply(dict(id=9, method='item/commandExecution/requestApproval', params={}))
        await asyncio.sleep(.01)
        self.assertEqual(self.process.stdin.messages[-1]['error']['code'], -32601)
        self.assertFalse(self.client.pending)

    async def test_transcript_deltas_do_not_fill_status_queue(self):
        for _ in range(300):
            self.process.reply(dict(method='thread/realtime/transcript/delta', params={}))
        self.process.reply(dict(method='thread/realtime/transcript/done', params=dict(text='hello')))
        item=await asyncio.wait_for(self.client.events.get(), 1)
        self.assertEqual(item['params']['text'], 'hello')
        self.assertTrue(self.client.events.empty())

    async def test_receipt_observed_before_ui_queue_is_consumed(self):
        received=[]
        self.client.observer=received.append
        self.process.reply(dict(method='turn/started', params={'turn':{'id':'t1'}}))
        await asyncio.sleep(.01)
        self.assertEqual(len(received),1)
        self.assertEqual(self.client.events.qsize(),1)
        self.assertEqual((await self.client.events.get())['params']['turn']['id'],'t1')

    async def test_reader_failure_preserves_reason_without_payload(self):
        self.process.stdout.feed_data(b'not-json\n')
        event=await asyncio.wait_for(self.client.events.get(),1)
        self.assertEqual(event['method'],'client/closed')
        self.assertEqual(event['params']['error_type'],'JSONDecodeError')
        self.assertIn('Expecting value',event['params']['message'])

    async def test_large_tool_result_does_not_end_transport_or_block_following_reply(self):
        # Use the same subprocess factory as the real voice session. A 200 KiB
        # tool result exceeds the previous StreamReader default of 64 KiB.
        code="import json,sys; print(json.dumps({'method':'item/completed','params':{'item':{'type':'mcpToolCall','result':'x'*200000}}}),flush=True); req=json.loads(sys.stdin.readline()); print(json.dumps({'id':req['id'],'result':{'ok':True}}),flush=True); sys.stdin.read()"
        process=await open_server_process([sys.executable,'-c',code],asyncio.subprocess.DEVNULL)
        client=AppServer(process)
        try:
            event=await asyncio.wait_for(client.events.get(),5)
            self.assertEqual(event['method'],'item/completed')
            self.assertEqual(len(event['params']['item']['result']),200000)
            self.assertEqual(await client.call('ping',{}),{'ok':True})
            self.assertFalse(client.task.done())
        finally:
            process.stdin.close();await process.wait()
            client.task.cancel();await asyncio.gather(client.task,return_exceptions=True)

class ArgumentTests(unittest.TestCase):
    def test_network_observation_never_implies_audio_mode(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):
            arguments(['--output','/tmp/test','--network-observe-seconds','10'])
        args=arguments(['--output','/tmp/test','--network-check','--network-observe-seconds','45'])
        self.assertTrue(args.network_check)
        self.assertFalse(args.control_stdin)
    def test_audio_hold_requires_continuous_parent_supervision(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):
            arguments(['--output','/tmp/test','--hold-audio-until-release'])
        self.assertTrue(arguments(['--output','/tmp/test','--until-stopped','--control-stdin','--hold-audio-until-release']).hold_audio_until_release)
    def test_continuous_mode_requires_explicit_parent_control(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):arguments(['--output','/tmp/test','--until-stopped'])
        self.assertTrue(arguments(['--output','/tmp/test','--until-stopped','--control-stdin']).until_stopped)
    def test_continuous_mode_cannot_silently_override_a_time_limit(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):arguments(['--output','/tmp/test','--until-stopped','--control-stdin','--seconds','10'])
        self.assertFalse(arguments(['--output','/tmp/test']).until_stopped)


class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_setting_change_before_start_does_not_abort_call_or_start_mic(self):
        from voice_agent import ApprovalBridge
        agent=ApprovalBridge(lambda *a,**kw:None)
        reader=asyncio.StreamReader()
        reader.feed_data(b'{"command":"set_auto_approve_tools","enabled":true}\n')
        task=asyncio.create_task(wait_audio_start(reader,agent,None))
        await asyncio.sleep(0)
        self.assertFalse(task.done());self.assertTrue(agent.auto_approve)
        reader.feed_data(b'start\n')
        self.assertTrue(await task)

    async def test_stop_before_start_cancels_without_microphone(self):
        reader=asyncio.StreamReader();reader.feed_data(b'stop\n')
        self.assertFalse(await wait_audio_start(reader))

    async def test_control_updates_approval_mode_and_keeps_manual_questions(self):
        from voice_agent import ApprovalBridge
        sent=[]
        class App:
            async def send(self, value): sent.append(value)
        app=App(); agent=ApprovalBridge(lambda *a,**kw:None)
        await agent.request(app,dict(id=9,method='item/fileChange/requestApproval'))
        reader=asyncio.StreamReader(); stopped=asyncio.Event(); released=asyncio.Event()
        reader.feed_data(b'{"command":"set_auto_approve_tools","enabled":true}\n'
                         b'{"command":"set_auto_approve_tools","enabled":false}\nrelease\n')
        await watch_control(reader,stopped,released,agent,app)
        self.assertEqual(sent,[{'id':9,'result':{'decision':'accept'}}])
        self.assertFalse(agent.auto_approve)
        self.assertTrue(released.is_set())

    async def test_stop_waits_for_native_cleanup_release(self):
        reader=asyncio.StreamReader();stopped=asyncio.Event();released=asyncio.Event()
        task=asyncio.create_task(watch_control(reader,stopped,released))
        reader.feed_data(b'stop\n')
        await asyncio.wait_for(stopped.wait(),1)
        self.assertFalse(released.is_set());self.assertFalse(task.done())
        reader.feed_data(b'release\n');await asyncio.wait_for(task,1)
        self.assertTrue(released.is_set())

    async def test_parent_EOF_releases_even_without_stop_command(self):
        reader=asyncio.StreamReader();stopped=asyncio.Event();released=asyncio.Event()
        reader.feed_eof();await watch_control(reader,stopped,released)
        self.assertTrue(stopped.is_set());self.assertTrue(released.is_set())

    async def test_device_loss_ends_hold_without_parent_release(self):
        class Pipe: ended=asyncio.Event()
        pipe=Pipe();released=asyncio.Event()
        task=asyncio.create_task(wait_audio_release(pipe,released));await asyncio.sleep(0)
        self.assertFalse(task.done())
        pipe.ended.set();await asyncio.wait_for(task,1)
        self.assertFalse(released.is_set())


if __name__=='__main__':unittest.main()
