"""Local-only workbench. Generated sites run on a separate, sandboxed origin."""
import argparse
import json
import mimetypes
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import threading
import time
from urllib.parse import urlsplit,unquote,parse_qs
import zipfile
from agent import Model
from controller import Controller
from runtime import Runtime
from store import Store
from tasks import KINDS, REPAIR_BRIEF
from materials import manifest

ROOT=Path(__file__).resolve().parent

class Lease:
    def __init__(self,root):
        root.mkdir(parents=True,exist_ok=True)
        self.file=(root/'controller.lock').open('a+b')
        self.file.seek(0);self.file.write(b'0');self.file.flush();self.file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError('此工作目录已有控制器运行，请使用原窗口') from None
    def close(self):self.file.close()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,value,ctype='application/json; charset=utf-8',extra=None):
        if not isinstance(value,bytes):value=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(value)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        for key,val in (extra or {}).items():self.send_header(key,val)
        self.end_headers()
        try:self.wfile.write(value)
        except (BrokenPipeError,ConnectionResetError):pass
    def host_ok(self):
        return self.headers.get('Host') in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
    def do_GET(self):
        if not self.host_ok():return self.reply(403,{'error':'仅接受本机地址'})
        path=unquote(urlsplit(self.path).path)
        app=self.server.app
        try:
            if self.server.preview:
                parts=path.strip('/').split('/',2)
                if len(parts)<3 or parts[0]!='task':return self.reply(404,{'error':'未找到作品'})
                ident,filename=parts[1:];app.runtime.name(ident)
                if any(p in {'..','.'} for p in filename.split('/')):raise ValueError('无效文件路径')
                with zipfile.ZipFile(app.store.artifact_path(app.store.get(ident))) as archive:data=archive.read(filename)
                ctype=mimetypes.guess_type(filename)[0] or 'application/octet-stream'
                return self.reply(200,data,ctype,{'Content-Security-Policy':"sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'; frame-ancestors http://127.0.0.1:"+str(app.port)+" http://localhost:"+str(app.port)})
            if path=='/api/state':
                now=time.time()
                if now-app.health_at>20:
                    app.health=app.runtime.health();app.health_at=now
                tasks=[app.public(t) for t in app.store.tasks()]
                return self.reply(200,{'tasks':tasks,'runtime':app.health,'model':app.controller.model.identity() if app.controller.model else None,
                    'slots':app.controller.slots,'max_calls':app.controller.harness.max_calls,'active':len(app.controller.active),'preview_port':app.preview_port,
                    'task_kinds':KINDS,'repair_brief':REPAIR_BRIEF,'inspections':len(app.controller.inspections)})
            if path.startswith('/api/tasks/'):
                parts=path.split('/');ident=parts[3];app.runtime.name(ident);task=app.store.get(ident)
                if len(parts)==5 and parts[4]=='download':
                    data=app.store.artifact_path(task).read_bytes()
                    return self.reply(200,data,'application/zip',{'Content-Disposition':f'attachment; filename="workbench-{ident}.zip"'})
                if len(parts)==5 and parts[4]=='file':
                    filename=parse_qs(urlsplit(self.path).query).get('path',[''])[0]
                    if filename not in {f['path'] for f in task['artifact'].get('files',[])}:raise KeyError('未找到文件')
                    with zipfile.ZipFile(app.store.artifact_path(task)) as archive:
                        if archive.getinfo(filename).file_size>200000:return self.reply(400,{'error':'文件较大，请下载后查看'})
                        data=archive.read(filename)
                    try:content=data.decode('utf8')
                    except UnicodeDecodeError:return self.reply(400,{'error':'此文件不是 UTF-8 文本，请下载后查看'})
                    return self.reply(200,{'path':filename,'content':content})
                return self.reply(200,{'task':app.public(task),'events':app.store.events(ident),
                    'timeline':app.store.timeline(ident),
                    'endpoints':app.controller.endpoints.get(ident,{}),
                    'desktop_expires':app.controller.inspections.get(ident),
                    'pending':[{'name':o['name'],'args':o['args']} for o in app.store.pending(ident)]})
            names={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}
            if path not in names:return self.reply(404,{'error':'页面不存在'})
            data=(ROOT/'web'/names[path]).read_bytes();ctype=mimetypes.guess_type(names[path])[0]
            return self.reply(200,data,ctype+'; charset=utf-8',{'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-src http://127.0.0.1:*; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        except (FileNotFoundError,KeyError):self.reply(404,{'error':'尚无可读取的产物'})
        except Exception:self.reply(400,{'error':'无法读取，请检查任务或文件路径'})
    def do_POST(self):
        app=self.server.app
        if self.server.preview or not self.host_ok():return self.reply(403,{'error':'禁止访问'})
        origin=self.headers.get('Origin')
        if origin not in {f'http://127.0.0.1:{app.port}',f'http://localhost:{app.port}'}:
            return self.reply(403,{'error':'请求必须来自本机工作台'})
        if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.reply(415,{'error':'需要 JSON 请求'})
        try:
            path=urlsplit(self.path).path
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<(8_000_000 if path=='/api/tasks' else 50000):raise ValueError('请求大小不合适')
            data=json.loads(self.rfile.read(length))
            path=urlsplit(self.path).path
            if path=='/api/model':
                app.controller.configure(Model(data['base'],data['model'],data['key']))
                return self.reply(200,{'ok':True})
            if path=='/api/tasks':
                title=str(data['title']).strip();prompt=str(data['prompt']).strip()
                if not title or not prompt or len(title)>80 or len(prompt)>16000:raise ValueError('请填写任务名和任务说明，任务名不超过 80 字')
                if not app.runtime.health().get('image_ready'):raise ValueError('沙盒镜像尚未准备好，请先完成环境准备')
                return self.reply(201,app.public(app.controller.create(title,prompt,data.get('kind','general'),data.get('request_key'),data.get('attachments'),data.get('budget'))))
            if path.startswith('/api/tasks/'):
                parts=path.split('/')
                if len(parts)!=5:raise ValueError('无效操作')
                return self.reply(200,app.public(app.controller.action(parts[3],parts[4])))
            self.reply(404,{'error':'接口不存在'})
        except (ValueError,KeyError) as error:self.reply(400,{'error':str(error)[:500]})
        except Exception:self.reply(500,{'error':'操作未完成，请检查 Docker 和当前任务状态'})

class App:
    def __init__(self,args):
        self.port=args.port;self.preview_port=args.preview_port
        self.store=Store(args.data);self.runtime=Runtime();self.controller=Controller(self.store,self.runtime,args.slots,args.max_calls)
        self.health={};self.health_at=0
    def public(self,task):
        return {**{k:v for k,v in task.items() if k not in {'messages','attachments'}},'attachments':manifest(task.get('attachments',[])), 'budget':self.store.budget_state(task['id'])}

def main():
    parser=argparse.ArgumentParser(description='智能体工作台 · 本机沙盒与任务管理')
    parser.add_argument('--port',type=int,default=18780);parser.add_argument('--preview-port',type=int,default=18781)
    parser.add_argument('--data',type=Path,default=ROOT/'.runtime')
    parser.add_argument('--slots',type=int,default=2);parser.add_argument('--max-calls',type=int,default=32)
    args=parser.parse_args()
    if not 1<=args.slots<=4:parser.error('slots 需要在 1–4 之间')
    if not 1<=args.max_calls<=200:parser.error('max-calls 需要在 1–200 之间')
    lease=Lease(args.data);app=App(args);servers=[]
    try:
        for port,preview in [(args.port,False),(args.preview_port,True)]:
            server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.app=app;server.preview=preview;servers.append(server)
        values=[os.environ.get(k,'') for k in ('LLM_BASE_URL','LLM_MODEL_ID','LLM_API_KEY')]
        if all(values):app.controller.configure(Model(*values))
        app.controller.start()
        threading.Thread(target=servers[1].serve_forever,daemon=True).start()
        print(f'智能体工作台 http://127.0.0.1:{args.port}/',flush=True)
        servers[0].serve_forever()
    except KeyboardInterrupt:pass
    finally:
        app.controller.shutdown()
        app.runtime.close()
        for server in servers:server.server_close()
        lease.close()

if __name__=='__main__':main()
