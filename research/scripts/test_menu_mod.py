import tempfile
import struct
import unittest
from pathlib import Path
from menu_mod import codex_menu
from se_fs import FileSystem, MENU, ucs

ORIGINAL=b'<mml><element id="Entertainment"><label type="name" textid="MENU_ENTERTAINMENT_TXT"/><menu><label type="title" textid="MENU_ENTERTAINMENT_TXT"/><link type="internal"/></menu></element></mml>'

class Session:
    def __init__(self,path):self.directory=Path(path);self.link=None;self.report={}
    def save(self,name,data):(self.directory/name).write_bytes(data)
    def event(self,message):pass

class FakeFS(FileSystem):
    def __init__(self,s):super().__init__(s);self.content=ORIGINAL;self.fail=True;self.deletes=0
    def read(self,path):return self.content
    def call(self,sub,data=b'',timeout=55):
        if sub!=4:raise ValueError('Unexpected mutation')
        self.deletes+=1;self.content=b''
    def _put_menu(self,data):
        if self.fail:
            self.fail=False;self.content=data[:10];raise ValueError('Injected partial write failure')
        self.content=data

class MenuTests(unittest.TestCase):
    def test_only_two_labels_changed(self):
        result=codex_menu(ORIGINAL)
        self.assertEqual(result.count(b'<text>Codex</text>'),2)
        self.assertIn(b'<link type="internal"/>',result)
        with self.assertRaises(ValueError):codex_menu(result)
    def test_partial_write_restores_original(self):
        with tempfile.TemporaryDirectory() as d:
            s=Session(d);s.save('menu.original.ml',ORIGINAL);fs=FakeFS(s)
            with self.assertRaises(ValueError):fs.replace_menu(codex_menu(ORIGINAL),ORIGINAL)
            self.assertEqual(fs.content,ORIGINAL)
            self.assertFalse(s.report['menu_restore_required'])
    def test_stale_backup_prevents_deletion(self):
        with tempfile.TemporaryDirectory() as d:
            s=Session(d);s.save('menu.original.ml',ORIGINAL);fs=FakeFS(s);fs.content=b'changed'
            with self.assertRaises(ValueError):fs.replace_menu(codex_menu(ORIGINAL),ORIGINAL)
            self.assertEqual(fs.deletes,0)
    def test_directory_remove_is_never_allowed(self):
        fs=FileSystem(Session('/unused'))
        with self.assertRaises(ValueError):fs.call(0x09,b'/\0\0\0')
    def test_start_changes_directory_with_correct_opcode(self):
        fs=FileSystem(Session('/unused'));calls=[]
        fs.call=lambda sub,data=b'':calls.append((sub,data))
        fs.start()
        self.assertEqual([x[0] for x in calls],[0x12,0x08])
    def test_written_file_is_readable_by_owner_group_and_others(self):
        fs=FileSystem(Session('/unused'));calls=[]
        fs.call=lambda sub,data=b'':calls.append((sub,data))
        fs._put_menu(ORIGINAL)
        attrs,size=struct.unpack_from('<II',calls[0][1],len(ucs(MENU)))
        self.assertEqual(size,len(ORIGINAL))
        for bit in (0o400,0o040,0o004):self.assertTrue(attrs&bit)
        self.assertEqual(attrs&0o111,0)
    def test_first_transfer_matches_jdflasher_payload_limit(self):
        fs=FileSystem(Session('/unused'));calls=[]
        fs.call=lambda sub,data=b'':calls.append((sub,data))
        content=bytes(range(256))*10
        fs._put_menu(content)
        self.assertEqual(len(calls[0][1])+1,0x200)
        reconstructed=calls[0][1][len(ucs(MENU))+8:]+b''.join(data for _,data in calls[1:])
        self.assertEqual(reconstructed,content)
        self.assertTrue(all(sub==0x0c for sub,_ in calls))

if __name__=='__main__':unittest.main()
