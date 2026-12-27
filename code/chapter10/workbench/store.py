"""Durable task identities, checkpoints and an append-only operation journal."""
import json
import re
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import contextmanager
from budget import normalize_budget, check_deadline, BudgetExceeded

TERMINAL={'completed','cancelled'}

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'workbench.sqlite3'
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS tasks(
              id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
              status TEXT NOT NULL, stage TEXT NOT NULL, created REAL NOT NULL,
              updated REAL NOT NULL, calls INTEGER NOT NULL DEFAULT 0,
              tokens INTEGER NOT NULL DEFAULT 0, unknown_usage INTEGER NOT NULL DEFAULT 0,
              messages TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '',
              service TEXT NOT NULL DEFAULT '{}', artifact TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE IF NOT EXISTS events(
              seq INTEGER PRIMARY KEY AUTOINCREMENT, task TEXT NOT NULL,
              at REAL NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS operations(
              id TEXT PRIMARY KEY, task TEXT NOT NULL, name TEXT NOT NULL,
              args TEXT NOT NULL, status TEXT NOT NULL, result TEXT,
              created REAL NOT NULL, finished REAL);
            CREATE TABLE IF NOT EXISTS spans(
              id TEXT PRIMARY KEY, task TEXT NOT NULL, phase TEXT NOT NULL,
              started REAL NOT NULL, finished REAL, outcome TEXT NOT NULL);
            ''')
            columns={r[1] for r in db.execute('PRAGMA table_info(tasks)')}
            if 'kind' not in columns:db.execute("ALTER TABLE tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'webpage'")
            if 'request_key' not in columns:db.execute('ALTER TABLE tasks ADD COLUMN request_key TEXT')
            if 'attachments' not in columns:db.execute("ALTER TABLE tasks ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'")
            if 'budget' not in columns:db.execute("ALTER TABLE tasks ADD COLUMN budget TEXT NOT NULL DEFAULT '{}'")
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS request_keys ON tasks(request_key)')
            if 'interrupted' not in {r[1] for r in db.execute('PRAGMA table_info(operations)')}:
                db.execute('ALTER TABLE operations ADD COLUMN interrupted INTEGER NOT NULL DEFAULT 0')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=20)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA journal_mode=WAL')
            with db: yield db
        finally: db.close()
    def existing_request(self,key,title,prompt,service,kind,attachments=None,budget=None):
        if not key:return None
        with self.connect() as db:row=db.execute('SELECT id FROM tasks WHERE request_key=?',(key,)).fetchone()
        if not row:return None
        task=self.get(row[0])
        if (task['title'],task['prompt'],task['service'],task['kind'],task['attachments'])!=(title,prompt,service,kind,attachments or []):
            raise ValueError('此提交标识已用于不同的任务内容，请创建新的提交')
        if budget is not None and task['budget'] != normalize_budget(budget):
            raise ValueError('同一次提交不能修改原预算')
        return task
    def create(self,title,prompt,service,kind='webpage',request_key=None,attachments=None,budget=None):
        budget=normalize_budget(budget)
        prior=self.existing_request(request_key,title,prompt,service,kind,attachments,budget)
        if prior:return prior
        ident=uuid.uuid4().hex[:16]; now=time.time()
        try:
            with self.connect() as db:
                db.execute('INSERT INTO tasks(id,title,prompt,status,stage,created,updated,service,kind,request_key,attachments,budget) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           (ident,title,prompt,'queued','等待执行位置',now,now,json.dumps(service),kind,request_key,json.dumps(attachments or []),json.dumps(budget)))
                db.execute('INSERT INTO spans VALUES(?,?,?,?,?,?)',(uuid.uuid4().hex,ident,'queue',now,None,'running'))
                # A failed journal write must not leave an accepted task behind.
                db.execute('INSERT INTO events(task,at,kind,body) VALUES(?,?,?,?)',
                           (ident,now,'created',json.dumps('任务已加入队列',ensure_ascii=False)))
        except sqlite3.IntegrityError:
            if request_key:
                prior=self.existing_request(request_key,title,prompt,service,kind,attachments,budget)
                if prior:return prior
            raise
        return self.get(ident)
    def get(self,ident):
        with self.connect() as db: row=db.execute('SELECT * FROM tasks WHERE id=?',(ident,)).fetchone()
        if row is None: raise KeyError('任务不存在')
        value=dict(row)
        for field in ('messages','service','artifact','attachments','budget'): value[field]=json.loads(value[field])
        return value
    def tasks(self):
        with self.connect() as db: ids=[r[0] for r in db.execute('SELECT id FROM tasks ORDER BY created DESC')]
        return [self.get(i) for i in ids]
    def artifact_path(self,task):
        """Resolve the same task snapshot used for checks and the file list."""
        ident,artifact=task['id'],task['artifact']
        if not artifact:raise FileNotFoundError('No committed artifact')
        if not re.fullmatch('[a-f0-9]{16}',ident):raise ValueError('Invalid task ID')
        if 'sha256' in artifact:
            digest=artifact['sha256']
            if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):
                raise ValueError('Invalid archive digest')
            return self.root/'artifacts'/f'{ident}-{digest}.zip'
        # Older workspaces and experiment 10-2 use the original name.
        return self.root/'artifacts'/f'{ident}.zip'
    def update(self,ident,**fields):
        allowed={'status','stage','calls','tokens','unknown_usage','messages','error','artifact'}
        if not set(fields)<=allowed: raise ValueError('Invalid state update')
        for key in ('messages','artifact'):
            if key in fields: fields[key]=json.dumps(fields[key],ensure_ascii=False)
        fields['updated']=time.time()
        with self.connect() as db:
            db.execute('UPDATE tasks SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',(*fields.values(),ident))
    def event(self,ident,kind,body):
        with self.connect() as db:
            db.execute('INSERT INTO events(task,at,kind,body) VALUES(?,?,?,?)',(ident,time.time(),kind,json.dumps(body,ensure_ascii=False)))
    def events(self,ident):
        with self.connect() as db: rows=db.execute('SELECT * FROM events WHERE task=? ORDER BY seq',(ident,)).fetchall()
        return [{**dict(r),'body':json.loads(r['body'])} for r in rows]
    def begin_span(self,ident,phase):
        span=uuid.uuid4().hex
        with self.connect() as db:db.execute('INSERT INTO spans VALUES(?,?,?,?,?,?)',(span,ident,phase,time.time(),None,'running'))
        return span
    def end_span(self,span,outcome='ok'):
        with self.connect() as db:db.execute('UPDATE spans SET finished=?,outcome=? WHERE id=? AND finished IS NULL',(time.time(),outcome,span))
    def end_phase(self,ident,phase,outcome='ok'):
        with self.connect() as db:db.execute('UPDATE spans SET finished=?,outcome=? WHERE task=? AND phase=? AND finished IS NULL',(time.time(),outcome,ident,phase))
    @contextmanager
    def measure(self,ident,phase):
        span=self.begin_span(ident,phase)
        try:yield
        except BaseException:
            self.end_span(span,'error');raise
        else:self.end_span(span)
    def timeline(self,ident):
        now=time.time();task=self.get(ident)
        with self.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT * FROM spans WHERE task=?',(ident,))]
            operations=[dict(r) for r in db.execute('SELECT * FROM operations WHERE task=?',(ident,))]
        for op in operations:
            result=json.loads(op['result']) if op['result'] else {}
            failed=isinstance(result,dict) and ('error' in result or result.get('exit_code',0)!=0 or result.get('passed') is False)
            rows.append({'id':op['id'],'phase':'model' if op['name']=='model_request' else 'tool',
                'name':op['name'],'started':op['created'],'finished':op['finished'],
                'outcome':'unknown' if op['interrupted'] else ('error' if failed else 'ok') if op['finished'] else 'running' if task['status']=='running' else 'unknown'})
        for row in rows:
            # An interrupted interval has no honest duration; do not count downtime.
            row['seconds']=round(max(0,(row['finished'] or now)-row['started']),3) if row['outcome']!='unknown' and (row['finished'] or row['outcome']=='running') else None
            row.pop('task',None)
        rows.sort(key=lambda r:r['started'])
        totals={phase:round(sum(r['seconds'] for r in rows if r['phase']==phase and r['seconds'] is not None),3)
                for phase in ('queue','environment','model','tool','delivery','archive','release')}
        return {'intervals':rows,'seconds_by_phase':totals,'incomplete_intervals':sum(r['outcome']=='unknown' for r in rows),
                'legacy_partial':not any(r['phase']=='environment' for r in rows),
                'limits':{'cpu':1,'memory_mb':1536,'pids':512,'network':'none'}}
    def begin_operation(self,ident,name,args,op_id=None):
        op_id=op_id or uuid.uuid4().hex
        with self.connect() as db:
            db.execute('INSERT INTO operations(id,task,name,args,status,created) VALUES(?,?,?,?,?,?)',
                       (op_id,ident,name,json.dumps(args,ensure_ascii=False),'started',time.time()))
        return op_id
    def reserve_model(self,ident,model,max_calls=32):
        """Check and reserve atomically, including requests with an unknown result."""
        op_id=uuid.uuid4().hex
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            task=db.execute('SELECT budget,status,calls FROM tasks WHERE id=?',(ident,)).fetchone()
            budget=normalize_budget(json.loads(task['budget']),max_calls)
            check_deadline(budget)
            if task['status']!='running':raise RuntimeError('任务已经停止，不再发出请求')
            if db.execute("SELECT 1 FROM operations WHERE task=? AND status='started'",(ident,)).fetchone():
                raise RuntimeError('上一次操作尚未确认，不能继续派发')
            used=db.execute("SELECT COUNT(*) FROM operations WHERE task=? AND name='model_request'",(ident,)).fetchone()[0]
            if max(used,task['calls'])>=min(max_calls,budget['max_calls']):
                raise BudgetExceeded('模型请求额度已用完；恢复任务不会重置额度')
            db.execute('INSERT INTO operations(id,task,name,args,status,created) VALUES(?,?,?,?,?,?)',
                       (op_id,ident,'model_request',json.dumps({'model':model}),'started',time.time()))
        return op_id
    def budget_state(self,ident):
        task=self.get(ident)
        with self.connect() as db:
            used=db.execute("SELECT COUNT(*) FROM operations WHERE task=? AND name='model_request'",(ident,)).fetchone()[0]
        budget=normalize_budget(task['budget'])
        return {**budget,'reserved_calls':max(used,task['calls']),
                'remaining_calls':max(0,budget['max_calls']-max(used,task['calls']))}
    def finish_operation(self,op_id,result):
        with self.connect() as db:
            db.execute('UPDATE operations SET status=?,result=?,finished=? WHERE id=?',
                       ('returned',json.dumps(result,ensure_ascii=False),time.time(),op_id))
    def operation(self,op_id):
        with self.connect() as db: row=db.execute('SELECT * FROM operations WHERE id=?',(op_id,)).fetchone()
        if row is None:return None
        r=dict(row);r['args']=json.loads(r['args']);r['result']=json.loads(r['result']) if r['result'] else None
        return r
    def pending(self,ident):
        with self.connect() as db:
            ids=[r[0] for r in db.execute('SELECT id FROM operations WHERE task=? AND status=?',(ident,'started'))]
        return [self.operation(i) for i in ids]
    def commit_model(self,ident,op_id,message,tokens,usage_known):
        """Commit response and conversation together: no paid-response replay window."""
        with self.connect() as db:
            row=db.execute('SELECT messages FROM tasks WHERE id=?',(ident,)).fetchone()
            messages=json.loads(row[0]);messages.append(message)
            db.execute('UPDATE operations SET status=?,result=?,finished=? WHERE id=?',
                ('returned',json.dumps(message,ensure_ascii=False),time.time(),op_id))
            db.execute('UPDATE tasks SET messages=?,calls=calls+1,tokens=tokens+?,unknown_usage=unknown_usage+?,updated=? WHERE id=?',
                (json.dumps(messages,ensure_ascii=False),tokens,int(not usage_known),time.time(),ident))
    def failed_model(self,ident,op_id):
        with self.connect() as db:
            db.execute('UPDATE operations SET status=?,result=?,finished=? WHERE id=?',
                ('returned','{"error":"request failed; usage unknown"}',time.time(),op_id))
            db.execute('UPDATE tasks SET calls=calls+1,unknown_usage=unknown_usage+1,updated=? WHERE id=?',(time.time(),ident))
    def recover(self):
        """Never start an interrupted external command silently."""
        with self.connect() as db:
            db.execute("UPDATE spans SET outcome='unknown' WHERE finished IS NULL AND phase!='queue'")
        for task in self.tasks():
            if task['status'] in {'running','pausing','cancelling'}:
                with self.connect() as db:
                    uncertain=db.execute('SELECT id FROM operations WHERE task=? AND status=?',(task['id'],'started')).fetchall()
                    db.execute("UPDATE operations SET interrupted=1 WHERE task=? AND status='started'",(task['id'],))
                status='cancelled' if task['status']=='cancelling' else 'needs_review' if uncertain else 'paused'
                if status=='cancelled':
                    for op in uncertain:
                        pending=self.operation(op[0])
                        if pending['name']=='model_request':self.failed_model(task['id'],pending['id'])
                self.update(task['id'],status=status,stage='取消已完成；遗留沙盒已停止' if status=='cancelled' else '服务重启，请核对后继续' if uncertain else '已恢复检查点，可继续',error='')
                self.event(task['id'],'recovered',{'unconfirmed_operations':[r[0] for r in uncertain]})

