"""Small real tool-calling harness. Infrastructure is in runtime/store/controller."""
from runtime import OutcomeUnknown
import json
import ssl
import urllib.error
import urllib.request
from tasks import system_prompt, check_delivery
from budget import check_deadline, request_timeout


def tool(name,description,properties,required):
    return {'type':'function','function':{'name':name,'description':description,
        'parameters':{'type':'object','properties':properties,'required':required,'additionalProperties':False}}}
STR={'type':'string'}
TOOLS=[
 tool('read_file','读取 /workspace 内的 UTF-8 文件',{'path':STR},['path']),
 tool('write_file','写入完整 UTF-8 文件，覆盖指定文件',{'path':STR,'content':STR},['path','content']),
 tool('list_files','列出目录',{'path':STR},['path']),
 tool('run_command','在沙盒运行 shell 命令，35 秒超时，无外网',{'command':STR},['command']),
 tool('check_page','用 Chromium 检查 output/index.html 是否可载入',{},[]),
 tool('check_delivery','自定义任务检查交付文件；网页示例检查载入，程序示例运行功能测试。文件存在不代表内容正确',{},[])]

class Model:
    def __init__(self,base,model,key):
        from urllib.parse import urlsplit
        base=base.strip().rstrip('/'); parsed=urlsplit(base)
        if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('请输入不含密钥的 API 地址，例如 https://服务商/v1')
        if parsed.scheme!='https' and parsed.hostname not in {'localhost','127.0.0.1','::1'}:
            raise ValueError('远程模型接口需要 HTTPS')
        if not model.strip() or not key.strip(): raise ValueError('请填写模型 ID 和密钥')
        self.base=base;self.model=model.strip();self.key=key.strip()
        # Native trust stores can resolve intermediates absent from OpenSSL's cache.
        # Both paths require certificate and hostname verification; never retry insecurely.
        try:
            import truststore
        except ImportError:self.tls=ssl.create_default_context()
        else:self.tls=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    def identity(self):return {'base':self.base,'model':self.model}
    def complete(self,messages,timeout=100):
        body=json.dumps({'model':self.model,'messages':messages,'tools':TOOLS,'tool_choice':'auto','max_tokens':6000},ensure_ascii=False).encode()
        request=urllib.request.Request(self.base+'/chat/completions',data=body,
            headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request,timeout=timeout,context=self.tls) as response:
                data=json.loads(response.read(4*1024*1024))
        except urllib.error.HTTPError as error:
            # Provider bodies may echo credentials. Never return them to logs/UI.
            raise RuntimeError(f'模型接口返回 HTTP {error.code}；本次用量未知，请核对服务设置') from None
        except urllib.error.URLError as error:
            reason=error.reason
            detail='TLS 证书校验失败' if isinstance(reason,ssl.SSLError) else '网络请求超时' if isinstance(reason,TimeoutError) else '网络连接失败（'+type(reason).__name__+'）'
            raise RuntimeError(detail+'；用量未知。连接设置和失败记录已保留') from None
        except TimeoutError:
            raise RuntimeError('模型响应超时；用量未知。连接设置和失败记录已保留') from None
        except json.JSONDecodeError:
            raise RuntimeError('接口未返回有效 JSON；用量未知，请核对服务地址与接口协议') from None
        except Exception:
            raise RuntimeError('模型请求未取得完整响应；用量未知。请检查网络与服务配置后继续') from None
        raw=data['choices'][0]['message']
        message={'role':'assistant','content':raw.get('content') or ''}
        if raw.get('tool_calls'):
            message['tool_calls']=raw['tool_calls']
        usage=data.get('usage') or {};known=isinstance(usage.get('total_tokens'),int)
        return message,usage.get('total_tokens',0) if known else 0,known

class Harness:
    def __init__(self,store,runtime,max_calls=32):
        self.store=store;self.runtime=runtime;self.max_calls=max_calls
    def execute_tool(self,ident,name,args):
        if name=='read_file':return self.runtime.file(ident,'read',args['path'])
        if name=='write_file':return self.runtime.file(ident,'write',args['path'],args['content'])
        if name=='list_files':return self.runtime.file(ident,'list',args.get('path','.'))
        if name=='run_command':return self.runtime.shell(ident,args['command'])
        if name=='check_page':return self.runtime.check(ident)
        if name=='check_delivery':return check_delivery(self.runtime,self.store.get(ident))
        raise ValueError('未知工具')
    def step(self,ident,model):
        """One model request OR the pending tools from its durable response."""
        task=self.store.get(ident);messages=task['messages']
        check_deadline(task.get('budget',{}))
        if not messages:
            messages=[{'role':'system','content':system_prompt(task.get('kind','webpage'))},{'role':'user','content':task['prompt']}]
            self.store.update(ident,messages=messages)
        assistant_index=next((i for i in range(len(messages)-1,-1,-1) if messages[i]['role']=='assistant'),-1)
        last_assistant=messages[assistant_index] if assistant_index>=0 else None
        answered={m.get('tool_call_id') for m in messages[assistant_index+1:] if m['role']=='tool'}
        pending=[c for c in (last_assistant or {}).get('tool_calls',[]) if c['id'] not in answered]
        if pending:
            for call in pending:
                if self.store.get(ident)['status']!='running':return 'interrupted'
                # Providers may reuse a call ID in a later response. Scope replay to this turn.
                name=call['function']['name'];op_id=f'{ident}:{assistant_index}:{call["id"]}'
                prior=self.store.operation(op_id)
                if prior and prior['status']=='started':raise RuntimeError('工具结果尚未确认，需先核对任务')
                if prior:
                    result=prior['result']
                    self.store.event(ident,'result_reused',{'name':name,'operation_id':op_id})
                else:
                    check_deadline(self.store.get(ident).get('budget',{}))
                    try:
                        args=json.loads(call['function']['arguments'])
                        if not isinstance(args,dict):raise ValueError('tool arguments must be an object')
                        invalid_args=False
                    except Exception:args={};invalid_args=True
                    self.store.begin_operation(ident,name,args,op_id)
                    self.store.update(ident,stage={'write_file':'编写交付文件','read_file':'读取任务材料','run_command':'在沙盒执行命令','check_page':'检查浏览器页面','list_files':'查看工作空间'}.get(name,'调用工具'))
                    self.store.event(ident,'tool_started',{'name':name,'path':args.get('path'),'command':args.get('command')})
                    try:
                        if invalid_args:raise ValueError('工具参数必须是 JSON 对象，请修正参数后重试')
                        result=self.execute_tool(ident,name,args)
                    except OutcomeUnknown:
                        # Keep the entry started and stop this batch until review.
                        self.store.interrupt_operation(op_id)
                        raise
                    except Exception as error:result={'error':str(error)[:1200]}
                    self.store.finish_operation(op_id,result)
                    self.store.event(ident,'tool_returned',{'name':name,'result':result if name!='read_file' else '内容已交给模型'})
                messages.append({'role':'tool','tool_call_id':call['id'],'content':json.dumps(result,ensure_ascii=False)})
                self.store.update(ident,messages=messages)
            return 'continue'
        if last_assistant and messages[-1]['role']=='assistant':return 'finished'
        op=self.store.reserve_model(ident,model.model,self.max_calls)
        self.store.update(ident,stage='模型正在处理')
        if hasattr(self.runtime,'activity'):self.runtime.activity(ident,'模型正在处理','等待模型响应；完成后执行下一步工具调用。')
        try:
            if isinstance(model,Model):message,tokens,known=model.complete(messages,timeout=request_timeout(task.get('budget',{})))
            else:message,tokens,known=model.complete(messages)
        except Exception:
            self.store.failed_model(ident,op);raise
        self.store.commit_model(ident,op,message,tokens,known)
        self.store.event(ident,'model_returned',{'text':message.get('content','')[:1600],'tools':len(message.get('tool_calls',[])),'tokens':tokens if known else None})
        return 'continue'
