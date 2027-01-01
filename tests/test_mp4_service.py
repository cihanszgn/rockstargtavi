import unittest,hashlib,base64
from unittest.mock import patch
import drive_service as svc
from drive_mp4_archive import descriptor
from drive_receipt_contract import DriveHold
from test_drive_service import ServiceTests
class ArchiveService(ServiceTests):
    def setUp(self):
        super().setUp();self.rawmp=b'\x00\x00\x00\x18ftypisomfixture'
        sha=hashlib.sha256(self.rawmp).hexdigest();i={'id':'fake-source-klip-01','video_id':'Abcdef01234','channel_id':'UCsynthetic','media_sha256':sha,'generation':1}
        self.mp=descriptor(i,'final',sha,len(self.rawmp),hashlib.md5(self.rawmp,usedforsecurity=False).hexdigest(),'owner','folder')
        self.mp_patch=patch.object(svc,'exact_mp4',side_effect=self.exact_mp4);self.mp_patch.start()
    def tearDown(self):
        self.mp_patch.stop();super().tearDown()
    def upload(self,t,a,fid,name,raw,media_type='audio/wav'):
        self.uploads.append(fid);self.objects[fid]=raw
    def exact_mp4(self,t,a,c,fid,name):
        if self.ambiguous:raise DriveHold('uncertain')
        raw=self.objects[fid];svc.validate_mp4(raw,c);return raw
    def test_mp4_exact_one_upload_and_reconcile(self):
        self.assertIsNone(self.go('archive_receipt',self.mp))
        x=self.go('archive_upload',self.mp,self.rawmp);self.assertTrue(x['payload']['private'])
        self.assertEqual(x['payload']['clip'],self.mp['clip']);self.assertEqual(x['payload']['role'],'final')
        self.assertEqual(self.go('archive_verify',self.mp)['payload']['file_id'],x['payload']['file_id'])
        self.go('archive_upload',self.mp,self.rawmp);self.assertEqual(len(self.uploads),1)
    def test_mp4_lost_response_and_audio_block(self):
        self.ambiguous=True
        with self.assertRaises(DriveHold):self.go('archive_upload',self.mp,self.rawmp)
        with self.assertRaises(DriveHold):self.go('archive_upload',self.mp,self.rawmp)
        self.assertEqual(len(self.uploads),1)
        with self.assertRaises(DriveHold):self.go('upload',self.doc,self.raw)
        self.ambiguous=False;self.assertEqual(self.go('archive_verify',self.mp)['payload']['file_id'],'file-id')
    def test_mp4_wrong_generation_and_low_quota(self):
        wrong={**self.mp,'clip':{**self.mp['clip'],'generation':2}}
        with self.assertRaises(DriveHold):self.go('archive_upload',wrong,self.rawmp)
        self.free=1
        with self.assertRaises(DriveHold):self.go('archive_upload',self.mp,self.rawmp)
        self.assertEqual(self.uploads,[])
    def test_mp4_corrupt_bytes_no_upload(self):
        with self.assertRaises(DriveHold):self.go('archive_upload',self.mp,b'wrong')
        self.assertEqual(self.uploads,[])
if __name__=='__main__':unittest.main()
