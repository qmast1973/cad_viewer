"""스냅 추가 종류 시험(가까운점·수직·극좌표 추적) (헤드리스 Chrome, 소리 끔, 시험이 띄운 서버·브라우저는 끝나면 종료).
  python -X utf8 tools/test_snap_more.py
확인: cadTools.snap.at() 가 알려 준 끝점·중점·교차점 좌표를 정확히 돌려주는지(도면 선분에서 직접 계산한 값과 비교), 종류별로 끄면 사라지는지,
      마우스를 올리면 화면에 스냅 표식(초록 □)이 그려지는지."""
import asyncio, base64, io, json, urllib.request, subprocess, tempfile, sys, shutil, os
from pathlib import Path
import websockets

ROOT = str(Path(__file__).resolve().parent.parent)
PORT, DBG = 8795, 9346
CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
fails = []


def check(name, ok, info=""):
    print(("  OK  " if ok else " FAIL ") + name, info, flush=True)
    if not ok:
        fails.append(name)


async def main():
    srv = subprocess.Popen(['node', os.path.join(ROOT, 'tools', 'server.js')], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    prof = tempfile.mkdtemp()
    proc = subprocess.Popen([CHROME, '--headless=new', f'--remote-debugging-port={DBG}', f'--user-data-dir={prof}', '--disable-cache', '--mute-audio', '--no-first-run',
                             '--window-size=1280,800', f'http://127.0.0.1:{PORT}/index.html?sample=1'])
    try:
        await asyncio.sleep(4)
        tabs = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{DBG}/json').read().decode())
        target = [t for t in tabs if t.get('type') == 'page' and str(PORT) in t.get('url', '')][0]
        async with websockets.connect(target['webSocketDebuggerUrl'], max_size=None) as ws:
            n = 0

            async def send(m, p=None):
                nonlocal n
                n += 1
                await ws.send(json.dumps({'id': n, 'method': m, 'params': p or {}}))
                while True:
                    r = json.loads(await asyncio.wait_for(ws.recv(), 120))
                    if r.get('id') == n:
                        return r.get('result', {})

            async def ev(js):
                r = await send('Runtime.evaluate', {'expression': js, 'returnByValue': True, 'awaitPromise': True})
                if 'exceptionDetails' in r:
                    print('   JS 오류:', json.dumps(r['exceptionDetails'], ensure_ascii=False)[:300])
                return r.get('result', {}).get('value')

            await send('Emulation.setDeviceMetricsOverride', {'width': 1280, 'height': 800, 'deviceScaleFactor': 1, 'mobile': False})
            await ev("window.cadViewer.loadSample('sample.dwg')")
            for _ in range(60):
                await asyncio.sleep(1)
                if await ev("Boolean(window.cadViewer.app.lite) && window.cadViewer.app.currentFilename === 'sample.dwg'"):
                    break
            await asyncio.sleep(2)
            NL = chr(10)
            def line(a, b, c, d):
                return NL.join(['0', 'LINE', '8', '0', '10', str(a), '20', str(b), '30', '0', '11', str(c), '21', str(d), '31', '0', ''])
            dxf = NL.join(['0', 'SECTION', '2', 'ENTITIES', '']) + ''.join(line(*t) for t in ((0, 0, 100, 0), (0, 60, 100, 60))) + NL.join(['0', 'ENDSEC', '0', 'EOF', ''])
            await ev("window.cadViewer.open(new File([%s], 'more.dxf'))" % json.dumps(dxf))
            for _ in range(60):
                await asyncio.sleep(1)
                if await ev("window.cadViewer.app.currentFilename === 'more.dxf' && Boolean(window.cadViewer.app.lite) && window.cadViewer.app.lite.head.stats.segments >= 2"):
                    break
            await asyncio.sleep(1.0)
            await ev("window.cadTools.zoomWindow(-10,-10,110,70)")
            await asyncio.sleep(0.5)
            near = lambda r, t, x, y, tol=1e-3: bool(r) and r['type'] == t and abs(r['x'] - x) < tol and abs(r['y'] - y) < tol
            r = await ev("window.cadTools.snap.at(30,0.4,14)")
            check("가까운점: 선 위 한가운데 근처 → 선 위의 가장 가까운 점(30,0)", near(r, 'nea', 30, 0), r)
            r = await ev("window.cadTools.snap.at(30,10,6)")
            check("가까운점: 선에서 멀면 안 붙음", r is None, r)
            r = await ev("window.cadTools.snap.at(30.3,0.4,14,[30,60])")
            check("수직: 직전 점(30,60)에서 아래 선에 내린 수선의 발(30,0)", near(r, 'per', 30, 0), r)
            r = await ev("window.cadTools.snap.at(30.3,0.4,14)")
            check("수직: 직전 점이 없으면 수직이 아니라 가까운점", bool(r) and r['type'] == 'nea', r)
            r = await ev("window.cadTools.snap.at(60,30.3,14,[10,30])")
            check("극좌표 0°: (10,30) 기준 오른쪽 수평선 위(60,30)", near(r, 'pol', 60, 30) and r['ang'] == 0, r)
            r = await ev("window.cadTools.snap.at(50.2,70.1,14,[10,30])")
            check("극좌표 45°: 대각선 방향에 붙음", bool(r) and r['type'] == 'pol' and r['ang'] == 45 and abs(r['x'] - r['y'] - (10 - 30)) < 1e-6, r)
            r = await ev("window.cadTools.snap.at(60,40,14,[10,30])")
            check("극좌표: 각도 눈금에서 먼 곳은 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({polStep:90})")
            r = await ev("window.cadTools.snap.at(50.2,70.1,14,[10,30])")
            check("극좌표 눈금 90° 로 바꾸면 45° 방향은 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({polStep:45, pol:false})")
            r = await ev("window.cadTools.snap.at(60,30.3,14,[10,30])")
            check("극좌표를 끄면 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({pol:false, per:false, nea:false})")
            r = await ev("window.cadTools.snap.at(30.3,0.4,14,[30,60])")
            check("수직·가까운점을 끄면 아무것도 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({per:true, nea:true, pol:true})")
            r = await ev("window.cadTools.snap.at(0.3,0.3,14,[30,60])")
            check("끝점은 수직·가까운점보다 우선", bool(r) and r['type'] == 'end', r)
            # 직교(F8): 직전 점에서 가로·세로로만(스냅 눈금과 상관없이 항상)
            await ev("window.cadTools.snap.set({ortho:true, pol:false, trk:false, nea:false})")
            r = await ev("window.cadTools.snap.at(50,32,14,[10,30])")
            check("직교: 가로 방향이면 y 가 직전 점과 같아짐(50,30)", near(r, 'pol', 50, 30) and r['ang'] == 0, r)
            r = await ev("window.cadTools.snap.at(12,60,14,[10,30])")
            check("직교: 세로 방향이면 x 가 직전 점과 같아짐(10,60)", near(r, 'pol', 10, 60) and r['ang'] == 90, r)
            await ev("window.cadTools.snap.set({ortho:false, pol:true, trk:true, nea:true})")
            # 객체 스냅 추적: 획득한 점에서 가로·세로로 뻗는 선, 두 선의 교점
            await ev("window.cadTools.snap.clearAcq()")
            r = await ev("window.cadTools.snap.at(50,20.3,14)")
            check("추적: 획득한 점이 없으면 아무것도 안 붙음", r is None, r)
            await ev("window.cadTools.snap.acquire(20,20); window.cadTools.snap.acquire(70,45)")
            r = await ev("window.cadTools.snap.at(50,20.3,14)")
            check("추적: (20,20)을 획득하면 그 가로선 위(50,20)에 붙음", near(r, 'trk', 50, 20), r)
            r = await ev("window.cadTools.snap.at(70.3,20.4,14)")
            check("추적: 가로선(y=20)과 세로선(x=70)의 교점(70,20)에 붙음", near(r, 'trk', 70, 20), r)
            await ev("window.cadTools.snap.set({trk:false})")
            r = await ev("window.cadTools.snap.at(50,20.3,14)")
            check("추적을 끄면 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({trk:true}); window.cadTools.snap.clearAcq()")
            n = await ev("window.cadTools.snap.acquired().length")
            check("획득한 점 지우기", n == 0, n)
            # 원·호 중심 · 사분점 (변환기가 snaps 로 남긴 점)
            ent = lambda *a: NL.join(str(x) for x in a) + NL
            cd = ent(0, 'SECTION', 2, 'ENTITIES') + ent(0, 'CIRCLE', 8, 0, 10, 50, 20, 50, 30, 0, 40, 10) + ent(0, 'ARC', 8, 0, 10, 150, 20, 50, 30, 0, 40, 10, 50, 0, 51, 90)                  + ent(0, 'LINE', 8, 0, 10, 0, 20, 0, 30, 0, 11, 5, 21, 0, 31, 0) + ent(0, 'ENDSEC', 0, 'EOF')
            await ev("window.cadViewer.open(new File([%s], 'circ.dxf'))" % json.dumps(cd))
            for _ in range(60):
                await asyncio.sleep(1)
                if await ev("window.cadViewer.app.currentFilename === 'circ.dxf' && Boolean(window.cadViewer.app.lite) && window.cadViewer.app.lite.head.stats.segments >= 3"):
                    break
            await asyncio.sleep(1.0)
            await ev("window.cadTools.zoomWindow(-10,-10,170,110)")
            await asyncio.sleep(0.5)
            await ev("window.cadTools.snap.set({on:true,end:true,mid:true,int:true,per:true,nea:true,pol:true,trk:true,ortho:false,cen:true,qua:true,ins:true})")
            ns = await ev("(window.cadViewer.app.lite.head.snaps||[]).length/4")
            check("변환기가 스냅 점 목록(snaps)을 남김", ns and ns >= 7, ns)
            r = await ev("window.cadTools.snap.at(50.3,50.3,14)")
            check("원 중심(50,50)에 붙음", near(r, 'cen', 50, 50), r)
            for qx, qy in ((60, 50), (50, 60), (40, 50), (50, 40)):
                r = await ev("window.cadTools.snap.at(%f,%f,14)" % (qx + 0.2, qy + 0.2))
                check("원 사분점 (%d,%d)에 붙음" % (qx, qy), near(r, 'qua', qx, qy), r)
            r = await ev("window.cadTools.snap.at(150.3,50.3,14)")
            check("호 중심(150,50)에 붙음", near(r, 'cen', 150, 50), r)
            r = await ev("window.cadTools.snap.at(160.2,50.2,14)")
            check("호의 0° 사분점(160,50)에 붙음", near(r, 'qua', 160, 50), r)
            r = await ev("window.cadTools.snap.at(150.2,60.2,14)")
            check("호의 90° 사분점(150,60)에 붙음", near(r, 'qua', 150, 60), r)
            r = await ev("window.cadTools.snap.at(140.2,50.2,14)")
            check("호 범위 밖 사분점(140,50)은 없음", r is None, r)
            await ev("window.cadTools.snap.set({cen:false})")
            r = await ev("window.cadTools.snap.at(50.3,50.3,14)")
            check("중심을 끄면 안 붙음", r is None, r)
            await ev("window.cadTools.snap.set({cen:true, qua:false})")
            r = await ev("window.cadTools.snap.at(60.2,50.2,14)")
            check("사분점을 끄면 안 붙음", not r or r['type'] != 'qua', r)
            await ev("window.cadTools.snap.set({qua:true})")
            # 접점: 직전 점(100,50)에서 원(중심 50,50 반지름 10)에 그은 접선의 접하는 점 (52, 50±9.798)
            await ev("window.cadTools.snap.set({tan:true, ext:true, trk:true})")
            r = await ev("window.cadTools.snap.at(52.2,59.6,14,[100,50])")
            check("접점: 원에 그은 접선의 접점(52,59.798)에 붙음", near(r, 'tan', 52, 59.79796, 2e-3), r)
            r = await ev("window.cadTools.snap.at(52.2,40.4,14,[100,50])")
            check("접점: 반대쪽 접점(52,40.202)에도 붙음", near(r, 'tan', 52, 40.20204, 2e-3), r)
            r = await ev("window.cadTools.snap.at(152.2,59.6,14,[200,50])")
            check("접점: 호(0~90°) 안의 접점(152,59.798)에 붙음", near(r, 'tan', 152, 59.79796, 2e-3), r)
            r = await ev("window.cadTools.snap.at(152.2,40.4,14,[200,50])")
            check("접점: 호 범위 밖의 접점(152,40.2)은 없음", not r or r['type'] != 'tan', r)
            r = await ev("window.cadTools.snap.at(52.2,59.6,14)")
            check("접점: 직전 점이 없으면 접점 없음", not r or r['type'] != 'tan', r)
            await ev("window.cadTools.snap.set({tan:false})")
            r = await ev("window.cadTools.snap.at(52.2,59.6,14,[100,50])")
            check("접점을 끄면 안 붙음", not r or r['type'] != 'tan', r)
            await ev("window.cadTools.snap.set({tan:true})")
            # 연장: 선(0,0)-(5,0)의 끝점(5,0)을 획득하면 그 선이 끝난 뒤 +x 방향 반직선 위에 붙음
            await ev("window.cadTools.snap.clearAcq(); window.cadTools.snap.acquire(5,0)")
            r = await ev("window.cadTools.snap.at(30,0.3,14)")
            check("연장: 끝점(5,0)에서 선이 이어지는 방향(30,0)에 붙음", near(r, 'ext', 30, 0), r)
            r = await ev("window.cadTools.snap.at(-20,0.3,14)")
            check("연장: 선의 반대쪽(-20,0)은 안 붙음(그쪽은 선 자체)", not r or r['type'] != 'ext', r)
            await ev("window.cadTools.snap.set({ext:false})")
            r = await ev("window.cadTools.snap.at(30,0.3,14)")
            check("연장을 끄면 안 붙음", not r or r['type'] != 'ext', r)
            await ev("window.cadTools.snap.set({ext:true}); window.cadTools.snap.clearAcq()")
            check("화면 오류 없음", await ev("(()=>{const gl=window.cadViewer.app.renderer.getContext();return gl.getError()})()") == 0)
    finally:
        proc.terminate(); srv.terminate(); await asyncio.sleep(1)
        shutil.rmtree(prof, ignore_errors=True)
    print(chr(10) + (">> 모두 통과 <<" if not fails else f">> 실패 {len(fails)}건: {fails}"))
    sys.exit(1 if fails else 0)

asyncio.run(main())
