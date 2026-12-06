#!/usr/bin/env python3
"""Task-based usability check against a running SnapPrice server.

Each persona task is run in two input variants (A: one natural sentence, B: short keywords plus the
budget field) through the same HTTP API the web page uses. A run passes only when a real user could
act on it: completed, has candidates, respects the budget, cites sources, and answers fast enough.
The optional --ui pass measures the page in ego-browser (fold, section separation, tap targets).

Usage:
  python scripts/usability_check.py --base-url http://127.0.0.1:5099 [--ui] [--out DIR] [--tasks headphones,monitor]
Exit code 0 only when every selected check passes.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests

TASKS = {
    'headphones': {'persona': '지하철로 통학하는 대학생', 'workflow': 'discover', 'budget': 100000,
                   'A': '지하철에서 쓸 10만원 이하 무선 헤드폰 찾아줘. 소음 차단이 중요해.', 'B': '무선 헤드폰 노이즈캔슬링'},
    'monitor': {'persona': '좁은 책상을 쓰는 1인 가구', 'workflow': 'discover', 'budget': 300000,
                'A': '책상이 좁은데 27인치 모니터를 사고 싶어. USB-C 연결되면 좋겠어.', 'B': '27인치 모니터 USB-C'},
    'speaker': {'persona': '작은 방에서 음악 듣는 직장인', 'workflow': 'discover', 'budget': 200000,
                'A': '작은 방에서 쓸 블루투스 스피커 추천해줘. 20만원 안쪽으로.', 'B': '블루투스 스피커'},
    'reviews': {'persona': '이미 모델을 정한 구매 직전 사용자', 'workflow': 'reviews', 'budget': None,
                'A': '소니 WH-1000XM5 실제 사용 후기 알려줘', 'B': 'WH-1000XM5 후기'},
    'compare': {'persona': '두 제품 사이에서 고민하는 사용자', 'workflow': 'compare', 'budget': 500000,
                'A': '소니 WH-1000XM5랑 보스 QC 울트라 중에 뭐가 나아?', 'B': 'WH-1000XM5 보스 QC 울트라 비교'},
}
MAX_SECONDS = 60


@dataclass
class Result:
    task: str
    variant: str
    passed: bool = False
    seconds: float = 0.0
    status: str = ''
    candidates: int = 0
    sources: int = 0
    over_budget: int = 0
    problems: list = field(default_factory=list)


class Session:
    def __init__(self, base):
        self.base = base.rstrip('/'); self.http = requests.Session()
        self.http.headers.update({'Accept': 'application/json', 'Origin': self.base})
        self.csrf = self.call('GET', '/api/bootstrap')['csrf_token']

    def call(self, method, path, body=None):
        headers = {'X-CSRF-Token': self.csrf} if method != 'GET' else {}
        response = self.http.request(method, self.base + path, json=body, headers=headers, timeout=30)
        payload = response.json()
        if payload.get('status') != 'success':
            raise RuntimeError(f"{response.status_code} {payload.get('code')}: {payload.get('message')}")
        return payload['data']


def run_task(base, name, task, variant):
    result = Result(name, variant)
    payload = {'query': task[variant], 'workflow': task['workflow']}
    if variant == 'B' and task['budget'] is not None:
        payload['budget_krw'] = task['budget']
    started = time.monotonic()
    try:
        session = Session(base)
        run = session.call('POST', '/api/research/runs', payload)
        while run['status'] in ('queued', 'running') and time.monotonic() - started < MAX_SECONDS * 2:
            time.sleep(1.5)
            run = session.call('GET', '/api/research/runs/' + run['run_id'])
    except (requests.RequestException, RuntimeError, ValueError, KeyError) as error:
        result.problems.append(f'요청 실패: {error}')
        result.seconds = round(time.monotonic() - started, 1)
        return result
    result.seconds = round(time.monotonic() - started, 1)
    result.status = run['status']
    report = run.get('report') or {}
    candidates = report.get('candidates') or []
    result.candidates = len(candidates)
    result.sources = len([s for s in report.get('sources') or [] if not s.get('excluded')])
    cap = report.get('effective_budget_krw')
    result.over_budget = sum(1 for c in candidates if cap is not None and isinstance(c.get('price_krw'), int) and c['price_krw'] > cap)
    if run['status'] != 'completed':
        result.problems.append('조사 실패: ' + ((run.get('error') or {}).get('message') or run['status']))
    if run['status'] == 'completed' and not candidates:
        result.problems.append('후보 0개')
    if candidates and not result.sources:
        result.problems.append('출처 없는 후보')
    if result.over_budget:
        result.problems.append(f'예산 초과 후보 {result.over_budget}개 노출')
    if run['status'] == 'completed' and not (report.get('summary') or '').strip():
        result.problems.append('요약 없음')
    if result.seconds > MAX_SECONDS:
        result.problems.append(f'응답 {result.seconds}초 (기준 {MAX_SECONDS}초)')
    result.passed = not result.problems
    return result


UI_PROBE = r'''
const task = await taskSpace("snapprice-usability");
const page = task.page("p1");
const out = {};
for (const [w, h, tag] of [[1440, 900, "desktop"], [390, 844, "mobile"]]) {
  await page.cdp("Emulation.setDeviceMetricsOverride", {width: w, height: h, deviceScaleFactor: 1, mobile: tag === "mobile"});
  await page.goto(BASE + "/"); await page.waitForLoadState();
  await page.waitForFunction(() => document.getElementById("provider-summary")?.textContent !== "연결 상태 확인 중", undefined, {timeout: 15000});
  out[tag] = await page.evaluate(() => {
    const vh = innerHeight, rect = s => document.querySelector(s)?.getBoundingClientRect();
    const small = [...document.querySelectorAll("a,button,input,textarea,summary,[role=tab]")].filter(e => {
      const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden" && !e.closest(".sr-only,.pf-foot,.skip-link") && (r.height < 44 || r.width < 44);
    }).map(e => (e.id || e.className || e.tagName) + ":" + Math.round(e.getBoundingClientRect().width) + "x" + Math.round(e.getBoundingClientRect().height));
    const hero = rect(".sp-hero"), results = rect("#results"), run = rect("#run-button");
    return {overflow: document.documentElement.scrollWidth > innerWidth, submitAboveFold: run.bottom <= vh,
      heroFillsViewport: hero.bottom >= vh - 2, resultsBelowFold: results.top >= vh - 2,
      bandSeparated: getComputedStyle(document.querySelector("#results")).backgroundColor !== getComputedStyle(document.querySelector(".sp-hero")).backgroundColor || getComputedStyle(document.querySelector("#results")).borderTopWidth !== "0px",
      smallTargets: small.slice(0, 12), smallTargetCount: small.length};
  });
}
await page.cdp("Emulation.clearDeviceMetricsOverride", {});
await task.finish({keep: []});
console.log("UI_JSON" + JSON.stringify(out));
'''


def ui_pass(base):
    if not shutil.which('ego-browser'):
        return None, ['ego-browser 없음: 화면 검사를 건너뜀']
    script = 'const BASE = ' + json.dumps(base.rstrip('/')) + ';\n' + UI_PROBE
    done = subprocess.run(['ego-browser', 'nodejs'], input=script, text=True, capture_output=True, timeout=180)
    line = next((l for l in (done.stdout + '\n' + done.stderr).splitlines() if 'UI_JSON' in l), None)
    if not line:
        return None, ['화면 검사 실행 실패: ' + (done.stderr or done.stdout)[-400:]]
    data = json.loads(line.split('UI_JSON', 1)[1]); problems = []
    for view, m in data.items():
        for key, label in [('overflow', '가로 넘침'), ('submitAboveFold', '첫 화면에 조사 시작 버튼 없음'), ('heroFillsViewport', '히어로가 첫 화면을 채우지 않음'),
                           ('resultsBelowFold', '결과 구간이 첫 화면에 섞여 보임'), ('bandSeparated', '결과 구간이 배경·경계로 구분되지 않음')]:
            bad = m[key] if key == 'overflow' else not m[key]
            if bad: problems.append(f'{view}: {label}')
        if m['smallTargetCount']:
            problems.append(f"{view}: 44px 미만 누름 영역 {m['smallTargetCount']}개 {m['smallTargets']}")
    return data, problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--base-url', default='http://127.0.0.1:5099')
    parser.add_argument('--tasks', default=','.join(TASKS))
    parser.add_argument('--variants', default='A,B')
    parser.add_argument('--ui', action='store_true')
    parser.add_argument('--out', default=None)
    args = parser.parse_args()
    out = Path(args.out or tempfile.mkdtemp(prefix='snapprice-usability-')); out.mkdir(parents=True, exist_ok=True)
    names = [name for name in args.tasks.split(',') if name]
    results = [run_task(args.base_url, name, TASKS[name], variant) for name in names for variant in args.variants.split(',')]
    lines = ['# SnapPrice 사용성 점검', '', '| 과제 | 입력 | 결과 | 시간(초) | 후보 | 출처 | 문제 |', '| --- | --- | --- | --- | --- | --- | --- |']
    for r in results:
        lines.append(f"| {r.task} | {r.variant} | {'통과' if r.passed else '실패'} | {r.seconds} | {r.candidates} | {r.sources} | {'; '.join(r.problems) or '-'} |")
    for variant in args.variants.split(','):
        group = [r for r in results if r.variant == variant]
        if not group:
            continue
        rate = sum(r.passed for r in group) / len(group) if group else 0
        median = sorted(r.seconds for r in group)[len(group) // 2] if group else 0
        lines.append(f'\n입력 {variant}: 성공률 {rate:.0%}, 중간 응답 {median}초')
    ui_data, ui_problems = (None, [])
    if args.ui:
        ui_data, ui_problems = ui_pass(args.base_url)
        lines += ['', '## 화면', *(f'- {p}' for p in ui_problems or ['문제 없음'])]
    (out / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (out / 'results.json').write_text(json.dumps({'runs': [r.__dict__ for r in results], 'ui': ui_data, 'ui_problems': ui_problems}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n'.join(lines)); print(f'\n보고서: {out / "report.md"}')
    return 0 if all(r.passed for r in results) and not ui_problems else 1


if __name__ == '__main__':
    sys.exit(main())
