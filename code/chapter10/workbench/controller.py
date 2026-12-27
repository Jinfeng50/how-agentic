"""Bounded scheduler and task lifecycle; deliberately independent of the UI."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import tempfile
from pathlib import Path
import threading
import time
from agent import Harness
from tasks import KINDS, prepare, check_delivery, package_delivery
from materials import normalize
from budget import normalize_budget, check_deadline, BudgetExceeded

class Controller:
    def __init__(self,store,runtime,slots=2,max_calls=32):
        self.store=store;self.runtime=runtime;self.slots=slots
        self.harness=Harness(store,runtime,max_calls)
        self.model=None;self.lock=threading.RLock();self.active={};self.endpoints={};self.inspections={}
        self.executor=ThreadPoolExecutor(max_workers=slots,thread_name_prefix='task')
        self.halt=threading.Event();self.thread=None
    def start(self):
        # Do not let a restarted controller inherit orphaned executing containers.
        for task in self.store.tasks():
            # A crash can occur after marking completion but before stopping Docker.
            self.runtime.stop(task['id'])
        self.store.recover()
        self.thread=threading.Thread(target=self.schedule,daemon=True);self.thread.start()
    def configure(self,model):
        with self.lock:
            if self.active:raise ValueError('有任务执行中，请先暂停任务再更换模型设置')
            self.model=model
    def create(self,title,prompt,kind='general',request_key=None,attachments=None,budget=None):
        with self.lock:
            if not self.model:raise ValueError('先连接模型，再提交任务')
            if kind not in KINDS:raise ValueError('不支持的任务类型')
            if request_key is not None and (not isinstance(request_key,str) or not 8<=len(request_key)<=100):raise ValueError('提交标识长度应为 8–100 字符')
            attachments=normalize(attachments if attachments is not None else [])
            budget=normalize_budget(budget,self.harness.max_calls)
            prior=self.store.existing_request(request_key,title,prompt,self.model.identity(),kind,attachments,budget)
            if prior:return prior
            if budget['max_calls']>self.harness.max_calls:raise ValueError('任务预算不能超过工作台的请求上限')
            if sum(t['status']=='queued' for t in self.store.tasks())>=12:raise ValueError('等待队列已满，请等待或取消部分任务')
            return self.store.create(title,prompt,self.model.identity(),kind,request_key,attachments,budget)
    def schedule(self):
        while not self.halt.wait(.4):
            with self.lock:
                for ident,expires in list(self.inspections.items()):
                    if time.time()>=expires:
                        try:self.close_desktop(ident)
                        except Exception:
                            self.inspections[ident]=time.time()+30
                            self.store.event(ident,'desktop_close_failed','桌面未能停止，将再次尝试；占用位置仍保留')
                for ident,future in list(self.active.items()):
                    if future.done():
                        # Worker converts exceptions to durable task state.
                        self.active.pop(ident)
                if not self.model:continue
                for task in reversed(self.store.tasks()):
                    if len(self.active)+len(self.inspections)>=self.slots:break
                    if task['status']!='queued' or task['id'] in self.active:continue
                    if task['service']!=self.model.identity():continue
                    try:check_deadline(task.get('budget',{}))
                    except BudgetExceeded as error:
                        self.store.end_phase(task['id'],'queue','expired')
                        self.store.update(task['id'],status='failed',stage='任务预算已停止派发',error=str(error))
                        self.store.event(task['id'],'budget_stopped',str(error))
                        continue
                    self.store.end_phase(task['id'],'queue')
                    self.store.update(task['id'],status='running',stage='创建独立工作空间',error='')
                    self.active[task['id']]=self.executor.submit(self.run,task['id'],self.model)
    def snapshot(self,ident,check=None):
        data,files=self.runtime.export(ident)
        data,files=package_delivery(self.store.get(ident),data,files)
        artifact={'files':files,'bytes':len(data),'saved_at':time.time(),'check':check,
                  'sha256':hashlib.sha256(data).hexdigest()}
        target=self.store.artifact_path({'id':ident,'artifact':artifact})
        target.parent.mkdir(exist_ok=True)
        # Publish complete bytes first. SQLite alone selects the visible revision.
        if target.exists():
            if target.read_bytes()!=data:raise ValueError('已有归档与摘要不符')
        else:
            stream=tempfile.NamedTemporaryFile(dir=target.parent,delete=False)
            temp=Path(stream.name)
            try:
                with stream:stream.write(data)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        self.store.update(ident,artifact=artifact)
        return artifact
    def run(self,ident,model):
        try:
            with self.store.measure(ident,'environment'):
                self.endpoints[ident]=self.runtime.provision(ident)
                task=self.store.get(ident)
                prepare(self.runtime,task)
            self.store.event(ident,'environment_ready','独立桌面、文件与浏览器已就绪')
            while self.store.get(ident)['status']=='running':
                result=self.harness.step(ident,model)
                if result=='finished':
                    task=self.store.get(ident)
                    check_deadline(task.get('budget',{}))
                    self.store.update(ident,stage='核对并打包交付物')
                    with self.store.measure(ident,'delivery'):
                        check=check_delivery(self.runtime,task)
                    if not check['passed']:
                        current=self.store.get(ident)
                        messages=current['messages']+[{'role':'user','content':'交付检查未通过。请先检查现有文件并修复问题，再完成交付。检查结果：'+json.dumps(check,ensure_ascii=False)}]
                        self.store.update(ident,messages=messages)
                        self.store.event(ident,'delivery_check_failed',check)
                        raise RuntimeError('交付检查未通过；原因已保存，继续任务后模型会收到反馈')
                    with self.store.measure(ident,'archive'):
                        artifact=self.snapshot(ident,check)
                    with self.lock:
                        if self.store.get(ident)['status']=='running':
                            self.store.update(ident,status='completed',stage='交付文件已保存，请核对内容与要求' if task.get('kind')=='general' else '交付物已保存，可预览与下载')
                            self.store.event(ident,'completed',{'files':len(artifact['files']),'check':check})
                    break
        except Exception as error:
            with self.lock:
                status=self.store.get(ident)['status']
                if status=='running':
                    uncertain=bool(self.store.pending(ident))
                    self.store.update(ident,status='needs_review' if uncertain else 'failed',stage='操作结果未确认，请先核对' if uncertain else '执行已停止，可检查后继续',error=str(error)[:1600])
                    self.store.event(ident,'failed',str(error)[:1600])
                    if isinstance(error,BudgetExceeded):self.store.event(ident,'budget_stopped',str(error))
        finally:
            status=self.store.get(ident)['status']
            if status!='completed':
                try:
                    with self.store.measure(ident,'archive'):self.snapshot(ident)
                except Exception:self.store.event(ident,'snapshot_unavailable','当前产物未能打包；原工作卷仍保留')
            try:
                with self.store.measure(ident,'release'):self.runtime.stop(ident)
            except Exception as error:
                self.store.update(ident,status='needs_review',stage='沙盒停止失败，需要检查',error=str(error)[:1000])
                return
            self.endpoints.pop(ident,None)
            with self.lock:
                status=self.store.get(ident)['status']
                if status=='pausing':self.store.update(ident,status='paused',stage='已暂停；文件和对话检查点已保存')
                elif status=='cancelling':self.store.update(ident,status='cancelled',stage='已取消；沙盒进程已停止')
    def action(self,ident,action):
        with self.lock:
            task=self.store.get(ident);status=task['status']
            if action=='open_desktop':
                if ident in self.active:raise ValueError('任务仍在退出或执行，请直接查看实时桌面')
                if status not in {'completed','paused','failed','needs_review','cancelled'}:raise ValueError('等待任务启动后即可查看')
                if ident not in self.inspections and len(self.active)+len(self.inspections)>=self.slots:raise ValueError('执行位置已占满，请先关闭另一台查看中的电脑')
                try:self.endpoints[ident]=self.runtime.provision(ident)
                except Exception:
                    self.runtime.stop(ident);raise
                self.inspections[ident]=time.time()+300
                if any(f['path']=='index.html' for f in task['artifact'].get('files',[])) and hasattr(self.runtime,'show_page'):
                    self.runtime.show_page(ident)
                if hasattr(self.runtime,'activity'):self.runtime.activity(ident,'查看工作现场','当前未调用模型。桌面将在 5 分钟后自动关闭；任务文件继续保留。')
            elif action=='close_desktop':
                if ident not in self.inspections:raise ValueError('只能关闭查看中的电脑；运行任务请使用暂停')
                self.close_desktop(ident)
            elif action=='pause':
                if status=='queued':
                    self.store.end_phase(ident,'queue','paused')
                    self.store.update(ident,status='paused',stage='已移出等待队列')
                elif status=='running':self.store.update(ident,status='pausing',stage='当前步骤结束后暂停')
                else:raise ValueError('当前状态不能暂停')
            elif action=='cancel':
                if status in {'completed','cancelled'}:raise ValueError('任务已经结束')
                self.store.end_phase(ident,'queue','cancelled')
                if ident in self.inspections:self.close_desktop(ident)
                self.store.update(ident,status='cancelling' if ident in self.active else 'cancelled',stage='正在停止沙盒' if ident in self.active else '已取消')
                # Stops active shell descendants, not just Python bookkeeping.
                self.runtime.stop(ident)
            elif action=='resume':
                if status not in {'paused','failed'}:raise ValueError('请先检查任务状态；未知操作需要核对')
                if self.store.pending(ident):raise ValueError('存在尚未确认的操作，请先核对')
                if not self.model or self.model.identity()!=task['service']:raise ValueError('请连接此任务原来的服务地址和模型')
                if ident in self.active:raise ValueError('上一次执行尚在退出，请稍候')
                try:check_deadline(task.get('budget',{}))
                except BudgetExceeded as error:raise ValueError(str(error)) from None
                if self.store.budget_state(ident)['reserved_calls']>=min(self.harness.max_calls,normalize_budget(task.get('budget',{}))['max_calls']):raise ValueError('本任务已到调用上限；不能通过恢复重置预算')
                if sum(t['status']=='queued' for t in self.store.tasks())>=12:raise ValueError('等待队列已满，请稍后继续')
                if ident in self.inspections:self.close_desktop(ident)
                self.store.update(ident,status='queued',stage='从已保存步骤继续',error='')
                self.store.begin_span(ident,'queue')
            elif action=='review':
                if status!='needs_review':raise ValueError('当前任务无需此操作')
                if ident in self.inspections:self.close_desktop(ident)
                else:self.runtime.stop(ident)
                for op in self.store.pending(ident):
                    if op['name']=='model_request':self.store.failed_model(ident,op['id'])
                    else:self.store.finish_operation(op['id'],{'error':'上次操作中断，效果未知。用户已核对并允许继续；必须先检查现有文件，不得假定操作未执行。'})
                self.store.update(ident,status='paused',stage='已确认未知结果；恢复时先核对现有产物',error='')
            else:raise ValueError('未知操作')
            self.store.event(ident,'user_action',action)
            return self.store.get(ident)
    def close_desktop(self,ident):
        self.runtime.stop(ident)
        self.inspections.pop(ident,None);self.endpoints.pop(ident,None)
    def shutdown(self):
        self.halt.set()
        with self.lock:
            for ident in list(self.inspections):self.close_desktop(ident)
            for ident in self.active:
                if self.store.get(ident)['status']=='running':self.store.update(ident,status='pausing',stage='服务退出，等待当前步骤落盘')
        self.executor.shutdown(wait=True)
