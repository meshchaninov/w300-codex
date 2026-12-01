"""Exercise the real compiled module through the resident's ARM emulator."""
import unittest
from unittest.mock import patch
from emulate_ram_loader import Machine,OUT
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from ram_link_benchmark import exchange


class BenchmarkTests(unittest.TestCase):
    def test_round_trip_has_no_audio_or_file_side_effects(self):
        with patch('ram_loader_host.time.sleep',lambda _:None):
            machine=Machine();machine.start();phone=RamPhone(Adapter(machine))
            phone.identify();phone.upload(1,(OUT/'link-benchmark.ram').read_bytes());phone.request(5,1)
            for index in range(12):exchange(phone,1,index)
            phone.stop(1)
            self.assertFalse(machine.files)
            self.assertFalse(machine.rec)
            self.assertFalse(machine.playing)
            machine.close()

if __name__=='__main__':unittest.main()
