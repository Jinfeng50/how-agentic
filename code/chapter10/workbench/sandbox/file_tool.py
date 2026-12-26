"""JSON stdin filesystem operations confined to /workspace, including symlinks."""
import base64
import hashlib
import json
from pathlib import Path
import sys
from activity import record

root = Path('/workspace').resolve()
def resolve(name):
    p = (root / name).resolve()
    if not p.is_relative_to(root): raise ValueError('Path is outside this task workspace')
    return p

# One process per request. A later display error cannot undo a write.
write_started=False

def main(arg):
    global write_started
    op=arg['op']; path=resolve(arg.get('path','.'))
    if op=='write':
        data=arg['content'].encode('utf8')
        if len(data)>1_000_000: raise ValueError('File too large')
        write_started=True
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
        return {'path':str(path.relative_to(root)), 'bytes':len(data), 'sha256':hashlib.sha256(data).hexdigest()}
    if op=='read':
        if path.stat().st_size>1_000_000: raise ValueError('File too large')
        data=path.read_bytes()
        if len(data)>1_000_000: raise ValueError('File too large')
        return {'path':str(path.relative_to(root)), 'content':data.decode('utf8'), 'sha256':hashlib.sha256(data).hexdigest()}
    if op=='list':
        return [{'name':p.name,'directory':p.is_dir()} for p in sorted(path.iterdir())][:100]
    if op=='export':
        result=[];total=0
        for p in sorted((root/'output').rglob('*')):
            if not p.is_file() or p.is_symlink(): continue
            p=resolve(str(p));total+=p.stat().st_size
            if total>20_000_000: raise ValueError('Output exceeds 20 MB')
            data=p.read_bytes()
            result.append({'path':str(p.relative_to(root/'output')),'size':len(data),'data':base64.b64encode(data).decode(),'sha256':hashlib.sha256(data).hexdigest()})
        return result
    raise ValueError('Unknown operation')

try:
    arg=json.load(sys.stdin);result=main(arg)
    if arg['op']!='export':
        preview=arg.get('content','')[:700] if arg['op']=='write' else ''
        record({'write':'写入文件','read':'读取文件','list':'查看目录'}.get(arg['op'],arg['op'])+' '+arg.get('path','.'),preview)
    print(json.dumps({'ok':True,'result':result},ensure_ascii=False))
except Exception as exc:
    print(json.dumps({'ok':False,'error':str(exc),'write_started':write_started},ensure_ascii=False))
    sys.exit(1)
