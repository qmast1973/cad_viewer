"""터치(폰) 길이 재기 시험 (헤드리스 Chrome 의 진짜 터치 이벤트, 소리 끔, 시험이 띄운 서버·브라우저는 끝나면 종료).
  python -X utf8 tools/test_touch_measure.py
흐름: 한 손가락을 끌면 손가락 위 70px 의 십자선이 움직이고(화면은 안 움직임), 스냅(끝점·중점·교차)이 잡힌 채 손을 떼면 그 점이 바로 찍힌다.
      처음 점 → 둘째 점이 스냅으로 잡힌 채 손을 떼면 거리가 기록된다. 잘못 찍었으면 그 점 위에 십자선을 올리고 끌어서 다른 스냅 점으로 옮긴다(값이 바뀜).
      그냥 누르기(끌지 않음)나 스냅이 없을 땐 십자선만 남고 [여기에 찍기] 로 확정. [되돌리기] 로 마지막 점/측정을 지운다. 두 손가락은 이동·확대."""
import asyncio, json, urllib.request, subprocess, tempfile, sys, shutil, os, math, base64
from pathlib import Path
import websockets

ROOT = str(Path(__file__).resolve().parent.parent)
PORT, DBG = 8795, 9351
CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
OFFSET = 0
fails = []


def check(name, ok, info=""):
    print(("  OK  " if ok else " FAIL ") + name, info, flush=True)
    if not ok:
        fails.append(name)


def line(a, b, c, d):
    return "0\n" + "LINE\n8\n0\n10\n%s\n20\n%s\n30\n0\n11\n%s\n21\n%s\n31\n0\n" % (a, b, c, d)


async def main():
    srv = subprocess.Popen(['node', os.path.join(ROOT, 'tools', 'server.js')], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    prof = tempfile.mkdtemp()
    proc = subprocess.Popen([CHROME, '--headless=new', f'--remote-debugging-port={DBG}', f'--user-data-dir={prof}', '--disable-cache', '--mute-audio', '--no-first-run',
                             '--window-size=420,860', f'http://127.0.0.1:{PORT}/index.html?sample=1'])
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

            async def touch(kind, pts):
                await send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [{'x': x, 'y': y, 'id': i} for i, (x, y) in enumerate(pts)]})

            async def state():
                return await ev("window.cadTools.touch.state()")

            async def toscreen(w):
                return await ev("window.cadTools.view.toScreen(%f,%f)" % w)

            async def center(el):
                r = await ev("(()=>{const b=document.getElementById('%s').getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()" % el)
                return tuple(r)

            async def tap(xy):
                await touch('touchStart', [xy]); await touch('touchEnd', [])
                await asyncio.sleep(0.35)

            FING = {'p': None}                                             # 마지막 손가락 위치(화면 좌표). 커서는 손가락이 움직인 만큼만 움직이므로 시험도 같은 방식으로 조준한다.

            async def drag(start, end, steps=4):
                await touch('touchStart', [start])
                FING['p'] = start
                for k in range(1, steps + 1):
                    t = k / steps
                    FING['p'] = (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
                    await touch('touchMove', [FING['p']])
                    await asyncio.sleep(0.06)
                await asyncio.sleep(0.12)

            async def canvas_origin():
                return await ev("(()=>{const r=document.querySelector('#cad-canvas').getBoundingClientRect();return [r.left,r.top]})()")

            async def cursor_page():
                st = await state(); rc = await canvas_origin()
                c = st['cross'] or st['mem']
                return None if c is None else (c['x'] + rc[0], c['y'] + rc[1])

            async def nudge_to(target):
                """누른 채로 손가락을 움직여 커서가 target(화면 좌표)에 오게 한다(손가락이 움직인 만큼만 커서가 움직임)."""
                cur = await cursor_page()
                nf = (FING['p'][0] + target[0] - cur[0], FING['p'][1] + target[1] - cur[1])
                await touch('touchMove', [nf]); FING['p'] = nf
                await asyncio.sleep(0.3)

            async def aim_page(target, far=60):
                """커서가 target(화면 좌표)에 오도록 새로 짚어 끈다. 기억한 커서 자리가 있으면 거기서 이어서, 없으면 먼 곳에서 끌어 온다. 손은 안 뗌."""
                cur = await cursor_page()
                if cur is None:
                    await drag((target[0] + far, target[1] + far), target)
                else:
                    start = (cur[0] + far, cur[1] + far)                    # 커서와 전혀 다른 곳을 짚는다(튀지 않아야 함)
                    end = (start[0] + target[0] - cur[0], start[1] + target[1] - cur[1])
                    await drag(start, (end[0] + 14, end[1]))                # 커서가 이미 목표 근처여도 손가락은 6px 넘게 움직여 '끌기'로 인식되게(톡이 아니라)
                    await touch('touchMove', [end]); FING['p'] = end
                    await asyncio.sleep(0.15)

            async def aim_at(world, dx=5, dy=8, far=60):
                """손가락이 십자선 자리(목표 점 + (dx,dy)px 빗나감)에 닿도록, 먼 곳에서 끌어 온다. 손은 안 뗌."""
                sx, sy = await toscreen(world)
                await aim_page((sx + dx, sy + OFFSET + dy), far)

            await send('Emulation.setDeviceMetricsOverride', {'width': 420, 'height': 860, 'deviceScaleFactor': 2, 'mobile': True})
            await send('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})
            await send('Emulation.setEmulatedMedia', {'features': [{'name': 'pointer', 'value': 'coarse'}, {'name': 'hover', 'value': 'none'}]})   # 실제 폰처럼 터치 기기로 인식(측정 패널이 숨겨져 첫 터치를 가로채지 않음)
            dxf = "0\nSECTION\n2\nENTITIES\n" + line(0, 0, 100, 100) + line(0, 40, 100, 40) + line(300, 0, 400, 0) + "0\nENDSEC\n0\nEOF\n"
            await ev("window.cadViewer.open(new File([%s], 'cross.dxf'))" % json.dumps(dxf))
            for _ in range(60):
                await asyncio.sleep(1)
                if await ev("window.cadViewer.app.currentFilename === 'cross.dxf' && Boolean(window.cadViewer.app.lite) && window.cadViewer.app.lite.head.stats.segments >= 3"):
                    break
            await asyncio.sleep(1.5)
            await ev("window.cadTools.zoomWindow(-120,-130,220,230)")        # 두 점이 화면 가운데쯤
            await asyncio.sleep(0.8)
            cam = lambda: ev("(()=>{const a=window.cadViewer.app,c=a.camera.position,t=a.controls.target;return [c.x,c.y,c.z,t.x,t.y,t.z]})()")
            same = lambda a, b: all(abs(x - y) < 1e-6 * max(1, abs(x)) for x, y in zip(a, b))
            await ev("window.cadTools.setTool('dist')")
            await ev("window.cadTools.touch.set({off:0})")                      # 아래 ①~⑦ 은 '손가락 자리 = 커서 자리'(간격 0)로 시험, 간격 70 은 ⑦-2 에서 따로
            st = await state()
            check("거리 도구를 켜면 한 손가락 화면 이동이 꺼짐", st['one'] == -1, st['one'])
            before = await cam()

            # ① 그냥 누르기(끌지 않음): 점이 찍히지 않고 십자선만 남는다
            sx, sy = await toscreen((0, 0))
            await tap((sx + 5, sy + OFFSET + 8))
            st = await state()
            check("그냥 누르면 점이 안 찍히고 십자선+[여기에 찍기]만 남음", st['pts'] == 0 and st['cross'] is not None and st['bar'] == 'flex', st)
            await tap(await center('tpCancel'))
            check("[취소] 로 십자선이 사라짐", (await state())['cross'] is None)

            # ② 처음 점: 끌어서 끝점 A 에 스냅이 잡힌 채 손을 떼면 바로 찍힘
            await aim_at((0, 0))
            st = await state()
            check("끌면 십자선이 끝점에 붙음(스냅)", st['snap'] == 'end' and st['cross'] is not None, st)
            await touch('touchEnd', [])
            await asyncio.sleep(0.4)
            st = await state()
            check("스냅이 잡힌 채 손을 떼면 시작점이 바로 찍힘(단추 안 눌러도)", st['pts'] == 1 and st['cross'] is None, st)
            check("찍는 동안 화면은 움직이지 않음", same(before, await cam()))

            # ③ 둘째 점: 끝점 B 에서 손을 떼면 거리가 바로 기록됨
            await aim_at((100, 100))
            await asyncio.sleep(0.5)
            for _ in range(3):                                             # 끌어 가며 십자선 위치(pt) 와 고무줄 끝(hover) 이 같은지(손가락 밑으로 튀지 않는지)
                bx0, by0 = await toscreen((100, 100))
                await nudge_to((bx0 + 6 + _, by0 + OFFSET + 8 + _))
                st = await state()
                same_pt = st['hover'] is not None and st['pt'] is not None and abs(st['hover'][0] - st['pt'][0]) < 1e-6 and abs(st['hover'][1] - st['pt'][1]) < 1e-6
                check(f"고무줄 끝이 십자선 위치를 따라감(손가락 밑으로 튀지 않음) #{_ + 1}", same_pt, (st['hover'], st['pt']))
            await touch('touchEnd', [])
            await asyncio.sleep(0.4)
            recs = await ev("window.cadTools.records()")
            check("둘째 점에서 손을 떼면 거리 기록(141.42)", len(recs) == 1 and abs(recs[0]['value'] - math.hypot(100, 100)) < 1e-3, recs)

            # ④ 잘못 찍었으면: 커서를 끝점 B 위에 두고 길게 눌러 점을 잡고, 다른 끝점 C=(100,40)으로 옮기면 값이 바뀜
            bx, by = await toscreen((100, 100))
            cx, cy = await toscreen((100, 40))
            # (③ 에서 마지막으로 찍은 점 B 위에 커서가 남아 있다)
            await touch('touchStart', [(200, 640)]); FING['p'] = (200, 640)      # 커서와 전혀 다른 곳을 짚고 길게 누름
            await asyncio.sleep(0.7)
            st = await state()
            check("찍어 둔 점 위에 커서를 두고 길게 누르면 그 점을 잡음", st['grab'] is True, st)
            await nudge_to((cx + 3, cy + OFFSET + 5))
            await touch('touchEnd', [])
            await asyncio.sleep(0.4)
            recs = await ev("window.cadTools.records()")
            check("점을 끝점 C(100,40)으로 옮기면 거리가 107.70 으로 바뀜", len(recs) == 1 and abs(recs[0]['value'] - math.hypot(100, 40)) < 1e-3, recs)
            check("옮기는 동안에도 화면은 그대로", same(before, await cam()))

            # ⑤ [되돌리기]: 마지막 측정 지움
            u = await center('tpUndo')
            check("[되돌리기] 단추가 보임", (await ev("getComputedStyle(document.getElementById('tpUndo')).display")) != 'none')
            await tap(u)
            check("[되돌리기] 로 마지막 측정이 지워짐", len(await ev("window.cadTools.records()")) == 0)

            # ⑥ 스냅이 없는 곳에서 손을 떼면 십자선이 남고 [여기에 찍기] 로 확정
            mx, my = await toscreen((30, 150))
            await aim_page((mx, my + OFFSET))
            await touch('touchEnd', [])
            await asyncio.sleep(0.4)
            st = await state()
            check("스냅 없는 곳에서 손을 떼면 점이 안 찍히고 십자선이 남음", st['pts'] == 0 and st['cross'] is not None and st['snap'] is None, st)
            await tap(await center('tpPut'))
            check("[여기에 찍기] 로 스냅 없이도 점을 찍음", (await state())['pts'] == 1)
            await tap(await center('tpUndo'))

            # ⑥-2 연속 길이: 점 3개 → [측정 완료] → 구간 합계
            await ev("window.cadTools.setTool('path')")
            for w in ((0, 0), (100, 100), (100, 40)):
                await aim_at(w)
                await touch('touchEnd', [])
                await asyncio.sleep(0.4)
            st = await state()
            check("연속 길이: 점 3개가 쌓이고 기록은 아직 없음", st['pts'] == 3 and st['records'] == 0, st)
            check("[측정 완료] 단추가 보임", (await ev("getComputedStyle(document.getElementById('tpDone')).display")) != 'none')
            shot2 = await send('Page.captureScreenshot', {'format': 'png'})
            Path(os.environ.get('TEMP', '.'), 'touch_path.png').write_bytes(base64.b64decode(shot2['data']))
            await tap(await center('tpDone'))
            recs = await ev("window.cadTools.records()")
            check("연속 길이 합계 = 141.42 + 60 = 201.42", len(recs) == 1 and recs[0]['type'] == '길이' and abs(recs[0]['value'] - (math.hypot(100, 100) + 60)) < 1e-3, recs)
            await tap(await center('tpUndo'))
            await ev("window.cadTools.setTool('dist')")

            # ⑦ 돋보기 + 화면 확인
            await aim_at((0, 0))
            lp = await ev("""(()=>{const c=document.getElementById('tp-loupe');const g=c.getContext('2d');const d=g.getImageData(0,0,c.width,c.height).data;let bright=0;for(let i=0;i<d.length;i+=4){if(d[i]+d[i+1]+d[i+2]>330)bright++}return {bright, display:getComputedStyle(c).display}})()""")
            check("조준 중 돋보기가 보이고 도면·십자선이 그려짐", lp['display'] != 'none' and lp['bright'] > 60, lp)
            cur = await ev("(()=>{const e=document.getElementById('tp-cur');return {d:getComputedStyle(e).display,n:e.querySelectorAll('path,circle').length}})()")
            check("조준 중에는 화면에도 얇은 십자 커서가 보임", cur['d'] == 'block' and cur['n'] >= 2, cur)
            info = await ev("document.getElementById('tp-info').textContent")
            check("안내 줄에 스냅 상태가 표시됨", '스냅' in info, info)
            shot = await send('Page.captureScreenshot', {'format': 'png'})
            Path(os.environ.get('TEMP', '.'), 'touch_flow.png').write_bytes(base64.b64decode(shot['data']))
            await touch('touchEnd', [])
            await asyncio.sleep(0.3)

            # ⑦-2 조작 방식: 처음에만 손가락 위 70px · 다시 짚어도 커서가 튀지 않음(상대 이동) · 점을 찍은 뒤에도 커서 자리 기억 · 한 번 톡은 무시, 두 번 톡은 건너뜀 · 길게 누르면 정밀
            await ev("window.cadTools.setTool(null); window.cadTools.setTool('dist'); window.cadTools.touch.reset(); window.cadTools.touch.set({off:70})")
            rc = await canvas_origin()
            sx, sy = await toscreen((-60, 170))                                  # 스냅이 없는 빈 곳(도면 바깥 왼쪽 위)
            fx, fy = sx + 120, sy + 150
            print('   (시험 위치)', round(sx), round(sy), '→ 손가락', round(fx), round(fy), flush=True)
            await touch('touchStart', [(fx, fy)])
            await asyncio.sleep(0.1)
            c0 = (await state())['cross']
            c0p = c0 and {'x': c0['x'] + rc[0], 'y': c0['y'] + rc[1]}
            check("맨 처음 짚으면 커서가 손가락 위 70px 에 생김", c0p is not None and abs(c0p['x'] - fx) < 2 and abs(c0p['y'] - (fy - 70)) < 2, c0p)
            await touch('touchMove', [(fx + 30, fy + 20)]); await asyncio.sleep(0.15)
            await touch('touchMove', [(fx + 60, fy + 40)]); await asyncio.sleep(0.2)
            await touch('touchEnd', []); await asyncio.sleep(0.4)
            c1 = (await state())['cross']
            check("끌어서 뗀 뒤에도 커서가 남아 있고 손가락 움직임(+60,+40)만큼 이동", c1 is not None and abs(c1['x'] - (c0['x'] + 60)) < 3 and abs(c1['y'] - (c0['y'] + 40)) < 3, (c0, c1))
            gx, gy = fx + 90, fy - 100                                         # 커서와 전혀 다른 곳을 다시 짚음
            await touch('touchStart', [(gx, gy)]); await asyncio.sleep(0.15)
            c2 = (await state())['cross']
            check("다시 짚어도 커서가 손가락 자리로 튀지 않고 그대로", c2 is not None and abs(c2['x'] - c1['x']) < 1 and abs(c2['y'] - c1['y']) < 1, (c1, c2))
            await touch('touchMove', [(gx - 25, gy + 10)]); await asyncio.sleep(0.2)
            c3 = (await state())['cross']
            check("그 상태로 끌면 움직인 만큼(-25,+10)만 따라감", abs(c3['x'] - (c1['x'] - 25)) < 3 and abs(c3['y'] - (c1['y'] + 10)) < 3, (c1, c3))
            await touch('touchEnd', []); await asyncio.sleep(0.4)
            # 손가락을 짚은 채 빠르게 여러 번 움직여도 화면 커서(DOM)가 내부 커서 위치와 항상 같은 곳에 있고, 손가락 자리로 왔다 갔다 하지 않음
            await touch('touchStart', [(gx, gy)]); await asyncio.sleep(0.12)
            bad = 0; worst = 0
            for k in range(1, 13):
                await touch('touchMove', [(gx + k * 4, gy - k * 3)])
                await asyncio.sleep(0.012)                                     # 계산 간격(40ms)보다 짧게 연달아 움직임
                dd = await ev("(()=>{const e=document.getElementById('tp-cur'),c=window.cadTools.touch.state().cross,cv=document.querySelector('#cad-canvas');return [parseFloat(e.style.left)-cv.offsetLeft-c.x, parseFloat(e.style.top)-cv.offsetTop-c.y]})()")
                worst = max(worst, abs(dd[0]), abs(dd[1]))
                if abs(dd[0]) > 1.5 or abs(dd[1]) > 1.5: bad += 1
            await touch('touchEnd', []); await asyncio.sleep(0.4)
            check("빠르게 끌어도 화면 십자 커서가 내부 커서 위치와 항상 같음(끊기거나 손가락 쪽으로 왔다 갔다 안 함)", bad == 0, f"어긋난 횟수 {bad}, 최대 {worst:.1f}px")
            tx, ty = fx - 80, fy - 200
            cb = (await state())['cross']
            await touch('touchStart', [(tx, ty)]); await touch('touchEnd', []); await asyncio.sleep(0.5)
            c4 = (await state())['cross']
            check("한 번 톡 누르면 커서가 움직이지 않음(실수로 튀지 않게)", c4 is not None and abs(c4['x'] - cb['x']) < 1 and abs(c4['y'] - cb['y']) < 1, (cb, c4))
            await touch('touchStart', [(tx, ty)]); await touch('touchEnd', []); await asyncio.sleep(0.12)
            await touch('touchStart', [(tx, ty)]); await touch('touchEnd', []); await asyncio.sleep(0.5)
            c5 = (await state())['cross']
            check("두 번 톡 누르면 커서가 그 자리로 건너뜀", c5 is not None and abs(c5['x'] + rc[0] - tx) < 3 and abs(c5['y'] + rc[1] - ty) < 3, (c5, (tx, ty)))
            # 취소(또는 점 확정)로 커서를 치워도 위치는 기억하고, 다음에 아무 곳을 짚어도 그 자리에서 이어감
            mem0 = (await state())['cross']
            await ev("window.cadTools.touch.set({})")
            await tap(await center('tpCancel'))
            st = await state()
            check("[취소] 뒤 커서는 숨겨지지만 마지막 자리를 기억함", st['cross'] is None and st['mem'] is not None and abs(st['mem']['x'] - mem0['x']) < 1 and abs(st['mem']['y'] - mem0['y']) < 1, st)
            await touch('touchStart', [(fx + 150, fy + 90)]); await asyncio.sleep(0.15)
            c6 = (await state())['cross']
            check("취소 뒤 다시 짚어도 커서가 손가락 자리로 튀지 않고 기억한 자리에서 시작", c6 is not None and abs(c6['x'] - mem0['x']) < 1 and abs(c6['y'] - mem0['y']) < 1, (mem0, c6))
            await asyncio.sleep(0.7)
            info = await ev("document.getElementById('tp-info').textContent")
            check("길게 누르면 정밀 모드 안내가 뜸", '정밀' in info, info)
            a0 = (await state())['cross']
            await touch('touchMove', [(fx + 150 + 40, fy + 90)]); await asyncio.sleep(0.25)
            a1 = (await state())['cross']
            check("정밀 모드에서는 손가락 40px 이동이 커서 14px 이동(35%)", abs((a1['x'] - a0['x']) - 14) < 2, (a0, a1))
            await touch('touchEnd', []); await asyncio.sleep(0.3)
            await tap(await center('tpCancel'))
            await ev("window.cadTools.touch.set({off:0})")

            # ⑧ 두 손가락은 확대, 도구를 끄면 한 손가락 이동 복귀
            await ev("window.cadTools.setTool(null); window.cadTools.setTool('dist'); window.cadTools.setTool('dist')")
            c0x, c0y = 210, 430
            z0 = (await cam())[2]
            await touch('touchStart', [(c0x - 40, c0y), (c0x + 40, c0y)])
            for k in range(1, 8):
                await touch('touchMove', [(c0x - 40 - k * 12, c0y), (c0x + 40 + k * 12, c0y)])
                await asyncio.sleep(0.05)
            await touch('touchEnd', [])
            await asyncio.sleep(0.6)
            check("두 손가락 벌리기로 확대됨", (await cam())[2] < z0 * 0.9)
            await ev("window.cadTools.setTool(null)")
            check("도구를 끄면 한 손가락 이동이 돌아옴", (await state())['one'] != -1)
            c0 = await cam()
            await drag((210, 430), (285, 480), steps=5)
            await touch('touchEnd', [])
            await asyncio.sleep(0.5)
            check("한 손가락으로 끌면 화면이 이동함(도구가 꺼져 있을 때)", not same(c0, await cam()))
    finally:
        proc.terminate(); srv.terminate(); await asyncio.sleep(1)
        shutil.rmtree(prof, ignore_errors=True)
    print("\n>> 모두 통과 <<" if not fails else f"\n>> 실패 {len(fails)}건: {fails}")
    sys.exit(1 if fails else 0)

asyncio.run(main())
