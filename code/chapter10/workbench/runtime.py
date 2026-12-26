"""A real Docker desktop per task. No host-directory mount or credentials."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
import zipfile
from transport import Tunnel

IMAGE=os.environ.get('WORKBENCH_IMAGE','agent-workbench-desktop:v2')

class OutcomeUnknown(RuntimeError):
    """The transport cannot confirm what a dispatched tool did."""


# Older images lack command_tool.py. Keep the command's exit code separate
# from docker exec's own failure, using the Python already needed for files.
LEGACY_COMMAND="""import json, subprocess, sys
command=json.load(sys.stdin)['command']
p=subprocess.run(['timeout','--kill-after=2','35','sh','-lc',command],capture_output=True)
print(json.dumps(dict(exit_code=p.returncode,stdout=p.stdout.decode(errors='replace')[-16000:],
                      stderr=p.stderr.decode(errors='replace')[-8000:])))
"""


class Runtime:
    def __init__(self):
        distro=os.environ.get('WORKBENCH_WSL_DISTRO','')
        self.command=['wsl','-d',distro,'--','docker'] if distro else ['docker']
        self.tunnels={};self.visual=set()
        # WSL systemd services alone do not keep a distro alive between CLI calls.
        self.anchor=subprocess.Popen(['wsl','-d',distro,'--','sh','-c','cat >/dev/null'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) if distro else None
    def decode_error(self,data):
        if data.startswith(b'w\x00s\x00l\x00') and b'\n\x00' in data:data=data.split(b'\n\x00',1)[1]
        return data.decode('utf8',errors='replace')
    def docker(self,*args,input=None,timeout=45,check=True):
        p=subprocess.run(self.command+list(args),input=input,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
        if check and p.returncode:
            # WSL may print locale diagnostics; do not return environment dumps.
            raise RuntimeError(self.decode_error(p.stderr)[-1800:])
        return p
    def name(self,ident):
        if not re.fullmatch('[a-f0-9]{16}',ident): raise ValueError('Invalid task ID')
        return 'awb-'+ident
    def health(self):
        try:
            version=self.docker('version','--format','{{.Server.Version}}',timeout=8).stdout.decode().strip()
            image=self.docker('image','inspect',IMAGE,check=False,timeout=8).returncode==0
            return {'available':True,'version':version,'image_ready':image,'backend':'WSL Docker' if self.command[0]=='wsl' else 'Docker'}
        except Exception:
            return {'available':False,'image_ready':False,'backend':'WSL Docker' if self.command[0]=='wsl' else 'Docker'}
    def inspect(self,ident):
        name=self.name(ident)
        p=self.docker('inspect',name,check=False,timeout=10)
        if p.returncode:
            # A daemon outage must not let review silently clear a pending operation.
            listed=self.docker('ps','-aq','--filter',f'name=^/{name}$',check=False,timeout=10)
            if not listed.returncode and not listed.stdout.strip():return None
            raise RuntimeError('无法确认沙盒状态，请检查 Docker 连接后重试')
        state=json.loads(p.stdout)[0]
        if type(state['State']['Running']) is not bool:
            raise RuntimeError('沙盒运行状态不完整')
        return state
    def provision(self,ident):
        name=self.name(ident)
        state=self.inspect(ident)
        if state is None:
            self.docker('run','-d','--name',name,'--label','agent-workbench=true',
                '--network','none','--init','--cpus','1','--memory','1536m','--memory-swap','1536m',
                '--pids-limit','512','--cap-drop','ALL','--security-opt','no-new-privileges',
                '--read-only','--tmpfs','/tmp:rw,nosuid,size=256m','--shm-size','256m',
                '--mount',f'type=volume,src={name}-workspace,dst=/workspace',
                IMAGE,timeout=90)
        else:
            if state['State'].get('Paused'):self.docker('unpause',name)
            if not state['State']['Running']:self.docker('start',name)
        for _ in range(50):
            p=self.docker('exec',name,'python3','-c',
              'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080",timeout=1)',check=False,timeout=5)
            if p.returncode==0:
                if self.docker('exec',name,'test','-f','/opt/command_tool.py',check=False).returncode==0:self.visual.add(ident)
                return self.endpoints(ident)
            time.sleep(.2)
        raise RuntimeError('沙盒未能在限定时间内就绪')
    def endpoints(self,ident):
        state=self.inspect(ident)
        if not state:return {'running':False}
        result={'running':state['State']['Running']}
        if result['running']:
            if ident not in self.tunnels:self.tunnels[ident]={label:Tunnel(self.command,self.name(ident),port) for port,label in [(6080,'desktop'),(8080,'preview')]}
            result.update({label:t.url for label,t in self.tunnels[ident].items()})
        return result
    def stop(self,ident):
        state=self.inspect(ident)
        if state and state['State']['Running']:self.docker('stop','-t','3',self.name(ident),timeout=20)
        for tunnel in self.tunnels.pop(ident,{}).values():tunnel.close()
    def _receipt(self,ident,program,arg,timeout):
        name=self.name(ident)
        data=json.dumps(arg,ensure_ascii=False).encode()
        try:
            p=self.docker('exec','-i',name,'python3',*program,input=data,check=False,timeout=timeout)
            reply=json.loads(p.stdout)
        except (OSError,subprocess.SubprocessError,RuntimeError,TypeError,ValueError):
            raise OutcomeUnknown('未取得完整的工具回执，请核对沙盒状态') from None
        if not isinstance(reply,dict):
            raise OutcomeUnknown('工具回执格式不完整，请核对沙盒状态')
        return p.returncode,reply

    def file(self,ident,op,path='.',content=None):
        arg={'op':op,'path':path}
        if content is not None:arg['content']=content
        if op=='write':
            if not isinstance(path,str) or not isinstance(content,str):
                raise ValueError('文件路径和内容必须是字符串')
            data=content.encode('utf8')
            code,value=self._receipt(ident,['/opt/file_tool.py'],arg,45)
            if (code==1 and value.get('ok') is False and value.get('write_started') is False
                    and isinstance(value.get('error'),str)):
                raise ValueError(value['error'])
            result=value.get('result')
            if (code or value.get('ok') is not True or not isinstance(result,dict)
                    or not isinstance(result.get('path'),str) or type(result.get('bytes')) is not int
                    or result['bytes']!=len(data) or result.get('sha256')!=hashlib.sha256(data).hexdigest()):
                raise OutcomeUnknown('文件写入结果未确认，请核对目标文件')
            return result
        p=self.docker('exec','-i',self.name(ident),'python3','/opt/file_tool.py',
                      input=json.dumps(arg,ensure_ascii=False).encode(),check=False)
        try:value=json.loads(p.stdout)
        except Exception:raise RuntimeError('沙盒文件接口未返回完整结果')
        if not value['ok']:raise ValueError(value['error'])
        return value['result']
    def shell(self,ident,command):
        if not isinstance(command,str):raise ValueError('命令必须是字符串')
        if len(command)>6000:raise ValueError('Command too long')
        program=['/opt/command_tool.py'] if ident in self.visual else ['-c',LEGACY_COMMAND]
        code,result=self._receipt(ident,program,{'command':command},42)
        if (code or type(result.get('exit_code')) is not int
                or not all(isinstance(result.get(k),str) for k in ('stdout','stderr'))):
            raise OutcomeUnknown('命令结果未完整返回，请核对沙盒状态')
        return result
    def upload(self,ident,item):
        # stdin carries bytes; names/content are never interpolated into shell code.
        from materials import normalize
        item=normalize([item])[0]
        source='''import base64,json,sys
from pathlib import Path
a=json.load(sys.stdin)
workspace=Path('/workspace').resolve()
root=workspace/'input'/'materials'
root.mkdir(parents=True,exist_ok=True)
if not root.resolve().is_relative_to(workspace):raise ValueError('Invalid material directory')
target=root/a['name']
if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):raise ValueError('Invalid material path')
if target.exists():
    if not target.is_file():raise ValueError('Material path is not a file')
    print('preserved')
else:
    with target.open('xb') as f:f.write(base64.b64decode(a['data'],validate=True))
    print('created')
'''
        self.docker('exec','-i',self.name(ident),'python3','-c',source,
                    input=json.dumps(item,ensure_ascii=False).encode())
        self.activity(ident,'准备用户材料',item['name'])
    def activity(self,ident,label,content=''):
        if ident not in self.visual:return
        # Display is supplementary; a broken terminal must not repeat a tool action.
        try:self.docker('exec','-i',self.name(ident),'python3','/opt/activity.py',input=json.dumps({'label':label,'content':content},ensure_ascii=False).encode(),check=False,timeout=5)
        except Exception:pass
    def show_page(self,ident):
        # Open the existing result without a new model request or acceptance run.
        self.docker('exec','-d',self.name(ident),'chromium','--no-sandbox',
                    '--user-data-dir=/workspace/home/chromium','http://127.0.0.1:8080/index.html',check=False)
    def check(self,ident):
        result=self.shell(ident,'python3 /opt/check_page.py')
        try:check=json.loads(result['stdout'])
        except ValueError:return {'passed':False,'error':'未取得完整浏览器检查结果','details':result}
        if check['passed']:self.shell(ident,'chromium --no-sandbox --user-data-dir=/workspace/home/chromium http://127.0.0.1:8080/index.html >/tmp/visible-browser.log 2>&1')
        return check
    def export(self,ident):
        files=[item for item in self.file(ident,'export')
               if '__pycache__' not in item['path'].split('/') and not item['path'].endswith(('.pyc','.pyo'))]
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
            for item in files:archive.writestr(item['path'],base64.b64decode(item['data']))
        return buffer.getvalue(),[{k:v for k,v in item.items() if k!='data'} for item in files]
    def close(self):
        for ident in list(self.tunnels):
            for tunnel in self.tunnels.pop(ident).values():tunnel.close()
        if self.anchor:
            self.anchor.stdin.close()
            try:self.anchor.wait(timeout=5)
            except subprocess.TimeoutExpired:self.anchor.terminate()

