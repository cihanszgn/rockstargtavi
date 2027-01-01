"""Offline release guard: exact local sender/receipt dependencies may not disappear."""
import unittest, pathlib,sys
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from panel.sunucu import release_kontrol as release
import komixi_local_origin as origin
from komixi_local_private_policy import OLD_ROW_SHA
class KomixiLocalRelease(unittest.TestCase):
 def test_exact_new_paths_are_release_required_not_server_archive(self):
  modules={'tools/bm_anlik.py','tools/klip_buyuk_hat.py','tools/klip_kanit.py','tools/komixi_render_scratch.py','tools/klip_otomatik.py','tools/klip_canli.py','tools/komixi_local_archive_cleanup.py','tools/komixi_local_origin.py','tools/komixi_local_private_policy.py','tools/komixi_sender_attestation.py','tools/yt_private_session.py','tools/klip_yayin.py','tools/klip_kanit_oku.py','tools/panel_ajan.py','tools/sosyal_kurulum.py','tools/youtube_kanal.py'}
  self.assertTrue(modules<=release.WORKFLOW_ONLY)
  self.assertTrue(modules<=set(release.RUNTIME))
  self.assertIn('tests/test_komixi_local_release.py',release.REGRESSION)
  self.assertFalse(modules & set(release.ARCHIVE_PATHS))
  self.assertTrue(all((ROOT/x).is_file() for x in modules))
 def test_local_mode_requires_exact_epoch_and_quarantine(self):
  self.assertEqual(origin.sender_mode({}),('hosted',None))
  for bad in ({'mode':'windows-local'},dict(mode='windows-local',epoch='a'*32,quarantine_sha='b'*64)):
   self.assertEqual(origin.sender_mode({'klip':{'private_sender':bad}}),('hold',None))
  self.assertEqual(origin.sender_mode({'klip':{'private_sender':dict(mode='windows-local',epoch='a'*32,quarantine_sha=OLD_ROW_SHA)}}),('windows-local','a'*32))
if __name__=='__main__':unittest.main()
