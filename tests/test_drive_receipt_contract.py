import unittest
from dataclasses import replace
from drive_receipt_contract import *

class Fake:
    def __init__(self):
        self.quota={'limit':100_000_000,'usage':10_000_000}
        common={'shared':False,'trashed':False,'ownerId':'owner','permissions':[{'type':'user','role':'owner','id':'owner'}]}
        self.folder={**common,'id':'folder','mimeType':'application/vnd.google-apps.folder','canAddChildren':True}
        self.file={**common,'id':'file','parents':['folder'],'mimeType':'audio/wav','canDownload':True,'size':1024,'sha256Checksum':'a'*64,'md5Checksum':'b'*32}
    def account(self):return {'ownerId':'owner','storageQuota':self.quota}
    def metadata(self,key):return self.folder if key=='folder' else self.file

class Contract(unittest.TestCase):
    def setUp(self):
        self.r=Fake();self.r.file['name']='c'*64+'.wav';self.c=Chunk('c'*64,1024,'a'*64,'b'*32,'d'*64,0,30)
    def receipt(self):return verify(self.r,self.c,'file','folder','owner',now=10)
    def test_valid(self):
        admit(self.r,'folder','owner',bytes_needed=1024,reserve=1_000_000)
        receipt=self.receipt()
        self.assertTrue(can_release(receipt,persisted_receipt=receipt,lease_refs=0,queued_local_consumers=0,bytes_sha256='a'*64))
    def test_mount_capacity_not_authoritative(self):
        self.r.quota={}
        with self.assertRaises(DriveHold):admit(self.r,'folder','owner',bytes_needed=1024,reserve=0)
    def test_quota_insufficient(self):
        self.r.quota['usage']=99_999_999
        with self.assertRaises(DriveHold):admit(self.r,'folder','owner',bytes_needed=1024,reserve=0)
    def test_folder_public(self):
        self.r.folder['shared']=True
        with self.assertRaises(DriveHold):self.receipt()
    def test_missing_sha(self):
        del self.r.file['sha256Checksum']
        with self.assertRaises(DriveHold):self.receipt()
    def test_wrong_owner_or_parent(self):
        self.r.file['ownerId']='other'
        with self.assertRaises(DriveHold):self.receipt()
        self.r.file['ownerId']='owner';self.r.file['parents']=['other']
        with self.assertRaises(DriveHold):self.receipt()
    def test_no_release_before_receipt_or_when_pending(self):
        r=self.receipt()
        for persisted,refs,queue,digest in [(None,0,0,'a'*64),(r,1,0,'a'*64),(r,0,1,'a'*64),(r,0,0,'b'*64),(r,None,0,'a'*64)]:
            self.assertFalse(can_release(r,persisted_receipt=persisted,lease_refs=refs,queued_local_consumers=queue,bytes_sha256=digest))
