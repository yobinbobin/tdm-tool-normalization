"""API tests against the unchanged backend. No working database is modified."""
import io
import hashlib
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from openpyxl import Workbook
from tdm.workspace import create_app
from tdm import intake

class TestLive(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/'test.sqlite3'
        self.data='Код;Название\n00017;Фреза\n'.encode()
    def client(self):return TestClient(create_app(self.db),base_url='http://127.0.0.1')
    def upload(self,c,path='/api/imports',name='a.csv',data=None,source='ERP_1C',scope='A',headers=True):
        return c.post(path,data={'source':source,'scope':scope},files={'file':(name,self.data if data is None else data)},headers={'X-TDM-Local':'1'} if headers else {})
    def test_preview_commit_restart(self):
        with self.client() as c:
            self.assertEqual(c.get('/').status_code,200)
            self.assertIn('Server integration',c.get('/').text)
            p=self.upload(c,'/api/preview').json();self.assertEqual(p['rows'][1][0],'00017');self.assertEqual(p['sha256'],hashlib.sha256(self.data).hexdigest());self.assertIsNone(p['duplicate_id'])
            self.assertEqual(c.get('/api/state').json()['counts']['imports'],0)
            r=self.upload(c).json();self.assertEqual(r['outcome'],'accepted');id_=r['id']
            self.assertEqual(self.upload(c,'/api/preview',name='renamed.csv').json()['duplicate_id'],id_)
            self.assertEqual(self.upload(c,name='renamed.csv').json()['outcome'],'duplicate')
            self.assertEqual(self.upload(c,scope='B').json()['outcome'],'accepted')
            self.assertEqual(self.upload(c,source='NX_CAM').json()['outcome'],'accepted')
            self.assertEqual(self.upload(c,data=b'changed;file\n').json()['outcome'],'accepted')
        with self.client() as c:
            self.assertEqual(c.get('/api/state').json()['counts'],{'imports':4,'originals':2,'duplicates':1})
            self.assertEqual(c.get(f'/api/imports/{id_}/original').content,self.data)
            self.assertEqual(c.get('/api/imports/999').status_code,404)
    def test_formats(self):
        book=Workbook();book.active.append(['Код','Значение']);book.active.append(['00017','=1+2']);book.create_sheet('Второй');buf=io.BytesIO();book.save(buf);book.close()
        with self.client() as c:
            x=self.upload(c,'/api/preview',name='a.xlsx',data=buf.getvalue()).json();self.assertEqual(x['rows'][1],['00017','=1+2']);self.assertEqual(len(x['details']['sheets']),2)
            d=self.upload(c,'/api/preview',name='a.dat',data=b'FORMAT A B\nDATA X Y',source='NX_CAM').json();self.assertEqual(d['rows'][1],['DATA X Y'])
            self.assertEqual(c.get('/api/state').json()['counts']['imports'],0)
    def test_validation(self):
        with self.client() as c:
            for name,data in [('bad.xlsx',b'bad'),('bad.xml',b'<x/>'),('empty.csv',b''),('binary.dat',b'\x00')]:
                self.assertEqual(self.upload(c,name=name,data=data).status_code,400)
            self.assertEqual(self.upload(c,scope=' ').status_code,400)
            self.assertEqual(self.upload(c,headers=False).status_code,403)
            self.assertEqual(c.get('/api/state').json()['counts']['imports'],0)
    def test_concurrent_repeat(self):
        intake.initialize(self.db)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:intake.accept(self.db,'ERP_1C','A','a.csv',self.data),range(4)))
        self.assertEqual(len({x['id'] for x in results}),1)
        self.assertEqual(sum(x['outcome']=='accepted' for x in results),1)
        self.assertEqual(intake.state(self.db)['counts']['duplicates'],3)
if __name__=='__main__':unittest.main(verbosity=2)
