"""Shared I/O for the four experiments; task execution uses the real Controller."""
import argparse
import getpass
import html
import hashlib
import json
import os
from pathlib import Path
import time
import uuid
from agent import Model
from controller import Controller
from runtime import Runtime
from store import Store


def arguments(description,here):
    parser=argparse.ArgumentParser(description=description)
    parser.add_argument('--wsl',help='Docker 所在的 WSL 发行版')
    parser.add_argument('--output',type=Path,default=here/'results')
    parser.add_argument('--max-calls',type=int,default=12)
    parser.add_argument('--timeout',type=int,default=900,help='运行观察上限（秒），到时暂停，不清除工作区')
    return parser


def model_from_environment():
    values=[os.environ.get(k,'') for k in ('LLM_BASE_URL','LLM_MODEL_ID','LLM_API_KEY')]
    if not all(values):
        if not __import__('sys').stdin.isatty():
            raise RuntimeError('请先配置 LLM_BASE_URL、LLM_MODEL_ID、LLM_API_KEY，或在交互终端中运行')
        values[0]=values[0] or input('模型 API 地址（含 /v1）：').strip()
        values[1]=values[1] or input('模型 ID：').strip()
        values[2]=values[2] or getpass.getpass('API 密钥（不回显、不写入文件）：').strip()
    return Model(*values)


def new_run(args,name):
    if not 1<=args.max_calls<=200 or args.timeout<=0:raise ValueError('请使用有效的请求上限和观察时间')
    if args.wsl:os.environ['WORKBENCH_WSL_DISTRO']=args.wsl
    runtime=Runtime()
    if not runtime.health().get('image_ready'):
        runtime.close();raise RuntimeError('先按工作台指南构建镜像，并检查 --wsl 是否正确')
    folder=args.output.resolve()/(name+'-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    folder.mkdir(parents=True)
    store=Store(folder/'workspace')
    from server import Lease
    store._experiment_lease=Lease(store.root)
    print('本次工作台数据：',store.root,flush=True)
    return folder,store,runtime


def execute(controller,timeout):
    """Observe actual tasks. Never replace Harness with a scripted worker."""
    started=time.monotonic();samples=[];last=None
    controller.start()
    try:
        while True:
            tasks=controller.store.tasks()
            states=[(t['id'],t['status']) for t in tasks]
            if states!=last:
                row={'seconds':round(time.monotonic()-started,3),'tasks':dict(states)}
                samples.append(row);last=states
                print(' · '.join(t['title']+': '+t['status'] for t in tasks),flush=True)
            if all(t['status'] not in {'queued','running','pausing','cancelling'} for t in tasks):break
            if time.monotonic()-started>=timeout:
                for t in tasks:
                    if t['status'] in {'queued','running'}:controller.action(t['id'],'pause')
                break
            time.sleep(.3)
    finally:controller.shutdown()
    return samples


def outcomes(store):
    rows=[]
    for task in reversed(store.tasks()):
        events=store.events(task['id'])
        completed=next((e['at'] for e in reversed(events) if e['kind']=='completed'),None)
        check=task['artifact'].get('check') or {}
        rows.append({'id':task['id'],'title':task['title'],'status':task['status'],
            'input_fingerprint':hashlib.sha256(json.dumps({'prompt':task['prompt'],'kind':task['kind'],
                'attachments':task['attachments']},ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            'passed':task['status']=='completed' and check.get('passed') is True,
            'check':check,'delivery_seconds':round(completed-task['created'],3) if completed else None,
            'phases':store.timeline(task['id'])['seconds_by_phase'],
            'incomplete_intervals':store.timeline(task['id'])['incomplete_intervals'],
            'calls':task['calls'],'tokens':task['tokens'],'unknown_usage':task['unknown_usage'],
            'budget':store.budget_state(task['id']),'error':task['error'],
            'archive':store.artifact_path(task).name if task['artifact'] else None,
            'files':task['artifact'].get('files',[])})
    return rows


def report(folder,store,title,observations=None,samples=None,deadline=None):
    rows=outcomes(store)
    result={'title':title,'service':store.tasks()[0]['service'] if store.tasks() else {},
            'tasks':rows,'observations':observations or {},'timeline':samples or [],
            'deadline_seconds':deadline,'measured_at':time.strftime('%Y-%m-%dT%H:%M:%S%z')}
    result['summary']={'submitted':len(rows),'qualified':sum(r['passed'] for r in rows),
       'on_time_qualified':sum(r['passed'] and r['delivery_seconds']<=deadline for r in rows) if deadline else None,
       'known_tokens':sum(r['tokens'] for r in rows),'unknown_usage_requests':sum(r['unknown_usage'] for r in rows)}
    (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    esc=lambda value:html.escape(str(value))
    body=''
    for r in rows:
        path=store.root/'artifacts'/r['archive'] if r['archive'] else None
        link=f'<a href="workspace/artifacts/{path.name}">下载实际成果</a>' if path and path.is_file() else '尚无可下载成果'
        body+=f'<section><h2>{esc(r["title"])}</h2><p>{esc(r["status"])} · {"验收通过" if r["passed"] else "尚未合格交付"}　{link}</p>'
        body+='<table><tr><th>提交至合格交付</th><th>请求数</th><th>已知 token</th><th>未知用量请求</th></tr>'
        body+=f'<tr><td>{esc(r["delivery_seconds"] if r["delivery_seconds"] is not None else "未完成")} 秒</td><td>{r["calls"]}</td><td>{r["tokens"]}</td><td>{r["unknown_usage"]}</td></tr></table>'
        body+='<p>'+esc('　'.join(k+': '+str(v)+' 秒' for k,v in r['phases'].items()))+'</p>'
        if r['error']:body+='<p>'+esc(r['error'])+'</p>'
        body+='<details><summary>核对交付要求与预算</summary><pre>'+esc(json.dumps({'check':r['check'],'budget':r['budget']},ensure_ascii=False,indent=2))+'</pre></details></section>'
    if observations:body+='<section><h2>本次观察</h2><pre>'+esc(json.dumps(observations,ensure_ascii=False,indent=2))+'</pre></section>'
    page='<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+esc(title)+'</title><style>body{max-width:1050px;margin:48px auto;padding:0 24px;background:#f3f5ef;color:#29463a;font:16px/1.8 system-ui}section{background:white;padding:24px;margin:20px 0;border-radius:16px}table{width:100%;text-align:left}th,td{padding:10px;border-bottom:1px solid #ddd}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#286c54}</style><h1>'+esc(title)+'</h1><p>通过本次配置的模型接口与 Docker 工作台执行。失败和未完成任务同样保留；未知用量不按零计算。</p>'+body+'</html>'
    (folder/'report.html').write_text(page,encoding='utf8')
    print('打开结果：',folder/'report.html',flush=True)
    print('在工作台中打开同一批任务（先结束本实验进程）：',flush=True)
    distro=os.environ.get('WORKBENCH_WSL_DISTRO','')
    print(f'python ../workbench/run.py serve --data "{store.root}" --port 18782 --preview-port 18783'+(f' --wsl "{distro}"' if distro else ''),flush=True)
    return result


def compare_runs(paths,target):
    runs=[json.loads(Path(p).read_text(encoding='utf8')) for p in paths]
    a,b=runs
    for name,values in {
        '服务与模型':[r['service'] for r in runs],
        '输入与提交顺序':[[t['input_fingerprint'] for t in r['tasks']] for r in runs],
        '任务请求上限':[[t['budget']['max_calls'] for t in r['tasks']] for r in runs],
        '交付时间目标':[r['deadline_seconds'] for r in runs]
    }.items():
        if values[0]!=values[1]:raise ValueError(name+'不同，不能作为同条件并发对照')
    columns=[]
    for run in runs:
        tasks=run['tasks'];qualified=[t for t in tasks if t['passed']]
        columns.append({'执行位置':run['observations']['slots'],'提交任务':len(tasks),
            '合格交付':len(qualified),'按时合格':run['summary']['on_time_qualified'],
            '未合格或未完成':len(tasks)-len(qualified),
            '合格任务平均完成秒数':round(sum(t['delivery_seconds'] for t in qualified)/len(qualified),3) if qualified else None,
            '全部任务已知token':sum(t['tokens'] for t in tasks),
            '未知用量请求':sum(t['unknown_usage'] for t in tasks)})
    table='<table><tr><th>观察项</th><th>第一次运行</th><th>第二次运行</th></tr>'
    for key in columns[0]:
        table+='<tr><td>'+html.escape(key)+'</td>'+''.join('<td>'+html.escape(str(c[key]))+'</td>' for c in columns)+'</tr>'
    target=Path(target);target.mkdir(parents=True,exist_ok=True)
    (target/'comparison.json').write_text(json.dumps({'sources':[str(Path(p).resolve()) for p in paths],'values':columns},ensure_ascii=False,indent=2),encoding='utf8')
    (target/'comparison.html').write_text('<!doctype html><meta charset="utf-8"><style>body{max-width:900px;margin:50px auto;font:18px/1.8 system-ui;color:#29463a}td,th{padding:12px;border-bottom:1px solid #ddd}</style><h1>并发设置怎样影响实际交付</h1>'+table+'</table><p>计时从各任务提交开始。未完成与失败均保留在分母中；平均完成时间只描述合格任务。一次小批量对照用于定位现象，不能确定稳定性能或尾延迟。模型、服务负载与宿主状态可能影响结果。</p>',encoding='utf8')
    print('打开对照：',target/'comparison.html')
