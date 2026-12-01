"""Focused public tests: no handset, firmware, credentials or network required."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
NAMES=['test_conversation_generation','test_bluetooth_conversation','test_bluetooth_ram_transport','test_codex_live_audio','test_voice_agent','test_desktop_control','test_live_audio_pipe','test_realtime_audio','test_conversation_idle_reconnect','test_conversation_start_gate']
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(NAMES));sys.exit(not result.wasSuccessful())
