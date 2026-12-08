"""Browser integration tests; optional playwright + Chromium. Uses a temporary DB."""
import os, sys, tempfile, subprocess, time, socket, hashlib
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]

def run():
    with tempfile.TemporaryDirectory() as temp:
        db=Path(temp)/'test.sqlite3'
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        def start():
            code=f'from tdm.workspace import create_app; import uvicorn; uvicorn.run(create_app({str(db)!r}),host="127.0.0.1",port={port},log_level="warning")'
            p=subprocess.Popen([sys.executable,'-c',code],cwd=ROOT)
            for i in range(80):
                try:
                    if httpx.get(base+'/api/state',timeout=1).status_code==200:return p
                except httpx.HTTPError:pass
                time.sleep(.1)
            p.terminate();raise RuntimeError('server did not start')
        def stop(p):p.terminate();p.wait(timeout=10)
        content='Артикул;Номенклатура\n00017;Фреза Ø10\n'.encode()
        p=start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or ('/usr/bin/chromium' if Path('/usr/bin/chromium').exists() else None),args=['--no-sandbox'])
                page=browser.new_page(viewport={'width':1366,'height':900},accept_downloads=True)
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                bridge=os.environ.get('TDM_TEST_BRIDGE')=='1'
                if bridge:
                    def http_bridge(path, data):
                        if data is None:res=httpx.get(base+path)
                        else:res=httpx.post(base+path,data={'source':data['source'],'scope':data['scope']},files={'file':(data['name'],bytes(data['bytes']),'application/octet-stream')},headers={'X-TDM-Local':'1'})
                        return {'status':res.status_code,'json':res.json()}
                    page.expose_function('test_http_bridge',http_bridge)
                def load():
                    if not bridge:page.goto(base);return
                    page.goto('about:blank');html=(ROOT/'ui/workspace.html').read_text(encoding='utf-8')
                    stub='''<script>window.fetch=async (path,options={})=>{let data=null;if(options.body){const f=options.body.get('file');data={source:options.body.get('source'),scope:options.body.get('scope'),name:f.name,bytes:Array.from(new Uint8Array(await f.arrayBuffer()))}}const r=await window.test_http_bridge(path,data);return {ok:r.status>=200&&r.status<300,status:r.status,json:async()=>r.json}};</script>'''
                    page.set_content(html.replace('<script>',stub+'<script>',1))
                load();expect(page.get_by_role('heading',name='Подготовка каталога инструмента')).to_be_visible()
                def click(action):page.locator('[data-action="'+action+'"]').first.click()
                def fill_file(name='test.csv', source='VENDOR_CATALOG',scope='Каталог А',data=content):
                    page.locator('#live-source').select_option(source);page.locator('#live-scope').fill(scope)
                    page.locator('#live-file').set_input_files({'name':name,'mimeType':'text/csv','buffer':data})
                def counts():return httpx.get(base+'/api/state').json()['counts']
                click('live-browse');expect(page.get_by_role('heading',name='Исходные данные',exact=True)).to_be_visible()
                assert page.locator('input[type=file]').count()==0
                for tab in ['history','normalize','matching','catalog','report','sources']:
                    click('live-tab:'+tab);assert page.locator('input[type=file]').count()==0
                click('home');click('live-start');assert page.locator('[data-action=live-preview]').is_disabled();fill_file();click('live-preview')
                expect(page.get_by_role('heading',name='Проверка файла')).to_be_visible();expect(page.get_by_text('00017',exact=True)).to_be_visible();assert counts()['imports']==0
                click('live-back');expect(page.get_by_text('Выбран: test.csv')).to_be_visible();click('live-preview');click('live-save')
                expect(page.get_by_role('heading',name='Импорт завершён')).to_be_visible();assert counts()=={'imports':1,'originals':1,'duplicates':0}
                assert page.locator('.mode').inner_text().startswith('Обработка выгрузки')
                click('live-finished');expect(page.get_by_role('heading',name='Оригинал № 1')).to_be_visible()
                if bridge:
                    href=page.get_by_role('link',name='Скачать оригинал').get_attribute('href');assert httpx.get(base+href).content==content
                else:
                    with page.expect_download() as dl:page.get_by_role('link',name='Скачать оригинал').click()
                    assert Path(dl.value.path()).read_bytes()==content
                click('live-close');click('live-tab:history');expect(page.get_by_text('Принят',exact=True)).to_be_visible()
                click('home');click('live-start');fill_file('renamed.csv');click('live-preview');expect(page.get_by_text('Точный повтор файла в этой области.',exact=False)).to_be_visible();click('live-save');expect(page.get_by_role('heading',name='Импорт завершён')).to_be_visible();assert counts()=={'imports':1,'originals':1,'duplicates':1}
                click('live-new');fill_file('test.csv',scope='Другая область');click('live-preview');click('live-save');expect(page.get_by_role('heading',name='Импорт завершён')).to_be_visible();assert counts()=={'imports':2,'originals':1,'duplicates':1}
                click('live-new');fill_file('bad.xlsx',data=b'not an xlsx');click('live-preview');expect(page.locator('.notice.bad')).to_be_visible();assert counts()['imports']==2
                page.once('dialog',lambda dialog:dialog.accept());click('home');click('start');click('import-demo');expect(page.get_by_role('heading',name='Нормализация',exact=True)).to_be_visible();assert counts()['imports']==2
                click('go:fix');expect(page.get_by_role('heading',name='Исправление данных')).to_be_visible();page.locator('[data-action^="edit:"]').first.click();assert page.locator('[data-field]').count()>0;click('go:fix');click('go:matching');expect(page.get_by_role('heading',name='Совпадения',exact=True)).to_be_visible();click('go:catalog');click('approve-catalog');click('go:report');expect(page.get_by_role('heading',name='Отчёт',exact=True)).to_be_visible()
                with page.expect_download() as dl:click('export-catalog')
                assert Path(dl.value.path()).stat().st_size>0
                assert counts()['imports']==2
                assert not errors,errors
                stop(p);p=start();load();click('live-browse');expect(page.get_by_role('heading',name='Исходные данные',exact=True)).to_be_visible();expect(page.get_by_text('test.csv',exact=True)).to_have_count(2);assert counts()=={'imports':2,'originals':1,'duplicates':1}
                page.set_viewport_size({'width':390,'height':844});load();expect(page.get_by_role('heading',name='Подготовка каталога инструмента')).to_be_visible();assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                click('live-start');assert page.evaluate('document.documentElement.scrollWidth <= innerWidth');assert not errors,errors
                browser.close()
        finally:stop(p)
    print('PASS: live archive, read-only views, preview, original download, duplicate, scope, errors, isolated demo, restart, mobile, JS')
if __name__=='__main__':run()
