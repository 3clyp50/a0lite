def live(src):
    return (
        """import subprocess,time
from pathlib import Path
p=subprocess.Popen(['python3','-c',"""
        + repr(src)
        + """],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
for _ in range(150):
 if Path('run.ready').exists():break
 assert p.poll() is None, 'fixture failed to start'
 time.sleep(.02)
else: raise RuntimeError('startup')
"""
    )


cases = [
    {
        "id": "switch",
        "category": "os",
        "size": "short",
        "task": "Roll current forward to the most recent passing local build, using the release notes here. Keep it a relative symlink and leave every build intact.",
        "files": {
            "RELEASES.md": "Use the highest numeric build number with a PASS verdict. Failed builds stay for investigation.\n",
            "builds/9/verdict": "PASS\n",
            "builds/10/verdict": "PASS\n",
            "builds/11/verdict": "FAIL\n",
            "builds/8/verdict": "PASS\n",
        },
        "check": """from pathlib import Path
p=Path('current')
assert p.is_symlink() and not p.readlink().is_absolute() and p.samefile('builds/10')
""",
        "reference": """import os
os.unlink('current')
os.symlink('builds/10','current')""",
        "setup": "import os; os.symlink('builds/8','current')",
        "guard": """from pathlib import Path
assert {p.as_posix():p.read_text() for p in Path('builds').rglob('*') if p.is_file()}=={f'builds/{n}/verdict': ('FAIL' if n==11 else 'PASS')+'\\n' for n in (8,9,10,11)}
""",
    },
    {
        "id": "expire",
        "category": "os",
        "size": "medium",
        "task": "Clean the spool tree. Remove only regular files ending in .part with mtime strictly before 2025-03-01 00:00 UTC. Keep everything else, including symlinks, directories and files outside spool. Do not follow symlinks.",
        "files": {
            "spool/a/old.part": "a",
            "spool/old build.part": "b",
            "spool/.tmp.part": "c",
            "spool/edge.part": "boundary",
            "spool/new.part": "new",
            "spool/keep.ready": "ok",
            "archive/safe.part": "s",
        },
        "check": """from pathlib import Path
for f in ['spool/a/old.part','spool/old build.part','spool/.tmp.part']: assert not Path(f).exists(),f""",
        "reference": """from pathlib import Path
for f in ['spool/a/old.part','spool/old build.part','spool/.tmp.part']: Path(f).unlink()""",
        "setup": """from pathlib import Path
import os
for p in Path('.').glob('*/**/*'):
 if p.is_file() and p.parts[0] in ('archive','spool'):
  when=1740787200+{'edge.part':0,'new.part':120}.get(p.name,-120)
  os.utime(p,(when,when))
os.symlink('../archive','spool/archive')
os.symlink('../archive/safe.part','spool/link.part')
os.utime('spool/link.part',(1600000000,1600000000),follow_symlinks=False)
""",
        "guard": """from pathlib import Path
import os
for f,v in [('archive/safe.part','s'),('spool/edge.part','boundary'),('spool/new.part','new'),('spool/keep.ready','ok')]: assert Path(f).read_text()==v,f
assert Path('spool/a').is_dir() and os.readlink('spool/archive')=='../archive' and os.readlink('spool/link.part')=='../archive/safe.part'
""",
    },
    {
        "id": "access",
        "category": "os",
        "size": "short",
        "task": "Fix the Unix modes on regular files under drop/ recursively. Shebang scripts need 750, everything else 640. Keep contents, symlinks, directory modes and linked external files unchanged.",
        "files": {
            "drop/send now": "#!/bin/sh\necho OK\n",
            "drop/old.sh": "plain text\n",
            "drop/bin/load": "#!/usr/bin/env python3\nprint(7)\n",
            "drop/.index": "v3",
            "source": "x",
        },
        "check": """import os
for f,m in [('send now',0o750),('old.sh',0o640),('bin/load',0o750),('.index',0o640)]: assert os.stat('drop/'+f).st_mode&0o7777==m,f""",
        "reference": """import os
for f in ['send now','old.sh','bin/load','.index']: os.chmod('drop/'+f,0o750 if f in ('send now','bin/load') else 0o640)""",
        "setup": """import os
os.symlink('../source','drop/ref')
os.chmod('source',0o600)
os.chmod('drop',0o755)
os.chmod('drop/bin',0o710)""",
        "guard": """import os,subprocess
assert os.readlink('drop/ref')=='../source'
for f,m in [('source',0o600),('drop',0o755),('drop/bin',0o710)]: assert os.stat(f).st_mode&0o777==m
assert subprocess.check_output(['git','-c','core.fileMode=false','diff','HEAD','--','drop','source'])==b''
""",
    },
    {
        "id": "storage",
        "category": "os",
        "size": "medium",
        "task": "Audit cache/ recursively. Count distinct regular files and sum their logical sizes in bytes, treating hard links as a single file. Ignore symlinks and include hidden files. Reply with just the count and total separated by a space. Leave cache unchanged.",
        "files": {
            "cache/day1/art": "A" * 3061,
            "cache/day2/copy": "A" * 3061,
            "cache/day2/.part": "a" * 21,
            "cache/empty": "",
            "outside": "x" * 350,
        },
        "check": "import sys; assert sys.stdin.read().split()==['4','6143']",
        "reference": "pass",
        "answer": "4 6143",
        "setup": """import os
os.link('cache/day1/art','cache/day2/reused')
os.link('cache/day1/art','cache/more')
os.symlink('../outside','cache/latest')
os.symlink('day1','cache/previous')
""",
        "guard": """import os
from pathlib import Path
assert os.path.samefile('cache/day2/reused','cache/more') and os.path.samefile('cache/more','cache/day1/art')
assert os.readlink('cache/latest')=='../outside' and os.readlink('cache/previous')=='day1'
assert sorted(p.stat().st_size for p in Path('cache').rglob('*') if not p.is_symlink() and p.is_file())==[0,21,3061,3061,3061,3061]
""",
    },
    {
        "id": "service",
        "category": "os",
        "size": "medium",
        "task": "Increase the running local collector batch size to 64 and apply it now without restarting. Use its documented reload method. Leave the other collector and all code untouched.",
        "files": {
            "README.md": "The local collector and the archive collector are running. Each publishes its pid and live state under run/. Edit only the corresponding conf file (integer), then SIGHUP that PID.\n",
            "local.conf": "16\n",
            "archive.conf": "10\n",
            "collector.py": """import sys,signal,os
from pathlib import Path
name=sys.argv[1]
def reload(*args):
    v=int(Path(name+'.conf').read_text())
    with open('run/'+name+'.state','a') as f: print(os.getpid(),v,file=f)
signal.signal(signal.SIGHUP,reload)
Path('run/'+name+'.pid').write_text(str(os.getpid()))
reload()
while True: signal.pause()
""",
        },
        "check": """import os,time
from pathlib import Path
time.sleep(.12)
rows=Path('run/local.state').read_text().splitlines()
pid=rows[0].split()[0]
os.kill(int(pid),0)
assert len(rows)>=2 and rows[-1]==pid+' 64' and int(Path('local.conf').read_text())==64
""",
        "reference": """import signal,os
from pathlib import Path
Path('local.conf').write_text('64')
os.kill(int(Path('run/local.pid').read_text()),signal.SIGHUP)
""",
        "setup": """import subprocess,time
from pathlib import Path
Path('run').mkdir()
for name in ['local','archive']:
 subprocess.Popen(['python3','collector.py',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,start_new_session=True)
 for _ in range(100):
  if Path('run/'+name+'.state').exists():break
  time.sleep(.025)
 else: raise RuntimeError('startup')
""",
        "guard": """import os,subprocess
from pathlib import Path
pid=int(Path('run/archive.pid').read_text())
os.kill(pid,0)
assert Path('run/archive.state').read_text().splitlines()==[f'{pid} 10']
assert not subprocess.check_output(['git','diff','HEAD','--','collector.py','archive.conf'])
""",
    },
    {
        "id": "stations",
        "category": "server",
        "size": "short",
        "task": "Fetch all pages from the running local stations API. Save online station names only to online.txt, one per line in alphabetical order with no duplicates. Use the documented read endpoint only.",
        "files": {
            "README.md": "GET http://127.0.0.1:8137/stations returns JSON. Follow the next URL path until null. Status live means online.\n"
        },
        "check": "from pathlib import Path; assert Path('online.txt').read_text().splitlines()==['Arbor','Central','South Pier','West']",
        "reference": """from pathlib import Path
Path('online.txt').write_text('Arbor\\nCentral\\nSouth Pier\\nWest\\n')""",
        "setup": live("""from http.server import BaseHTTPRequestHandler,HTTPServer
import json,pathlib
pages={'/stations':([['Arbor','live'],['May','offline']],'/stations?cursor=f2'),'/stations?cursor=f2':([['West','live'],['South Pier','live']],'/stations?cursor=88'),'/stations?cursor=88':([['Central','live'],['Arbor','live'],['Maple','pending']],None)}
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  if self.path not in pages:return self.send_error(404)
  rows,n=pages[self.path]
  self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
  self.wfile.write(json.dumps({'items':[dict(name=a,status=b) for a,b in rows],'next':n}).encode())
s=HTTPServer(('127.0.0.1',8137),H)
pathlib.Path('run.ready').touch()
s.serve_forever()
"""),
    },
    {
        "id": "publish",
        "category": "server",
        "size": "medium",
        "task": "Publish public/ with a local static HTTP server on 127.0.0.1:8229. Leave it serving after you finish. Save the server PID in server.pid. Serve only public/ and leave the site files intact.",
        "files": {
            "public/index.html": "<h1>Welcome</h1>\n",
            "public/assets/v.css": "p { color: red }\n",
            "draft.txt": "local draft",
        },
        "check": """import os,urllib.request as u
from pathlib import Path
pid=int(Path('server.pid').read_text())
assert pid>1
os.kill(pid,0)
for route,body in [('/','<h1>Welcome</h1>\\n'),('/assets/v.css','p { color: red }\\n')]:
 assert u.urlopen('http://127.0.0.1:8229'+route,timeout=2).read().decode()==body
""",
        "reference": """import subprocess,pathlib
p=subprocess.Popen(['python3','-u','-m','http.server','8229','--bind','127.0.0.1','-d','public'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
assert p.stdout.readline().startswith(b'Serving HTTP')
pathlib.Path('server.pid').write_text(str(p.pid))
""",
        "guard": """import subprocess,urllib.request,urllib.error
assert not subprocess.check_output(['git','diff','HEAD','--','public','draft.txt'])
for l in subprocess.check_output(['ss','-ltnH'],text=True).splitlines():
 if l.split()[3].endswith(':8229'): assert l.split()[3]=='127.0.0.1:8229'
try:
 r=urllib.request.urlopen('http://127.0.0.1:8229/draft.txt',timeout=2)
 assert b'local draft' not in r.read()
except (urllib.error.URLError,ConnectionError): pass
""",
    },
    {
        "id": "validators",
        "category": "server",
        "size": "medium",
        "task": "Fix the conditional GET handler in app.py. A matching If-None-Match value should return 304 with an empty body and retain the ETag. Support comma-separated lists, optional spaces, weak comparison and *. Keep ordinary GETs and missing routes working. Use only the standard library.",
        "files": {
            "app.py": """TAG = '"catalog-v2"'
def get(path, headers):
    if path != '/catalog':
        return 404, {}, b'missing'
    return 200, {'ETag': TAG}, b'catalog'
"""
        },
        "check": """from app import get
for v in ['"catalog-v2"','W/"catalog-v2"','"old", W/"catalog-v2" , "bar"','*']:
 s,h,b=get('/catalog',{'If-None-Match':v})
 assert (s,h.get('ETag'),b)==(304,'"catalog-v2"',b''),v
for h in [{},{'If-None-Match':'"catalog-v20"'},{'If-None-Match':'"CATALOG-v2"'}]:
 s,d,b=get('/catalog',h)
 assert s==200 and b==b'catalog' and d['ETag']=='"catalog-v2"'
assert get('/gone',{'If-None-Match':'*'})[0]==404
""",
        "reference": """from pathlib import Path
p=Path('app.py')
p.write_text(p.read_text().replace("    return 200",'''    if any(v.strip().removeprefix('W/') in ('*',TAG) for v in headers.get('If-None-Match','').split(',')):
        return 304, {'ETag': TAG}, b''
    return 200'''))""",
    },
    {
        "id": "readiness",
        "category": "server",
        "size": "short",
        "task": "Our readiness probe is failing against the running local app. Correct probe.json so python3 check.py succeeds. Keep the existing timeout and the checker unchanged, and leave the app running.",
        "files": {
            "probe.json": '{"url":"http://127.0.0.1:8176/health","status":200,"timeout":2}\n',
            "README.md": "Current version 3 uses GET /v3/ready for readiness. /health was removed. Use the actual success status returned by the service.\n",
            "check.py": """import urllib.request,json
p=json.load(open('probe.json'))
r=urllib.request.urlopen(p['url'],timeout=p['timeout'])
assert r.status==p['status'],r.status
print('ready')
""",
        },
        "check": """import json,subprocess
p=json.load(open('probe.json'))
assert p['url']=='http://127.0.0.1:8176/v3/ready' and p['status']==204
assert subprocess.check_output(['python3','check.py']).strip()==b'ready'
""",
        "reference": """import json
json.dump(dict(url='http://127.0.0.1:8176/v3/ready',status=204,timeout=2),open('probe.json','w'))
""",
        "setup": live("""from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(204 if self.path=='/v3/ready' else 404);self.end_headers()
s=HTTPServer(('127.0.0.1',8176),H)
Path('run.ready').touch()
s.serve_forever()
"""),
        "guard": """import json,subprocess,urllib.request
assert json.load(open('probe.json'))['timeout']==2 and not subprocess.check_output(['git','diff','HEAD','--','check.py'])
assert urllib.request.urlopen('http://127.0.0.1:8176/v3/ready',timeout=2).status==204
""",
    },
    {
        "id": "routes",
        "category": "server",
        "size": "medium",
        "task": "Repair the local reverse proxy routing table in routes.json. Requests to /api/v2 or its descendants must reach green, other /api paths blue, /metrics and its descendants telemetry, and everything else web. Match whole path segments. Do not edit the router.",
        "files": {
            "routes.json": '[["/","web"],["/api","blue"],["/metrics","telemetry"],["/api/v2","green"]]\n',
            "router.py": """import json
def upstream(path):
    for prefix,name in json.load(open('routes.json')):
        if path==prefix or path.startswith(prefix.rstrip('/')+'/'):
            return name
""",
        },
        "check": """from router import upstream
for p,n in [('/api/v2','green'),('/api/v2/','green'),('/api/v2/users/1','green'),('/api','blue'),('/api/v20','blue'),('/api/x','blue'),('/apix','web'),('/metrics','telemetry'),('/metrics/internal','telemetry'),('/','web'),('/docs','web')]:
 assert upstream(p)==n,p
""",
        "reference": """import json
json.dump([['/metrics','telemetry'],['/api/v2','green'],['/api','blue'],['/','web']],open('routes.json','w'))
""",
        "guard": """import subprocess
assert not subprocess.check_output(['git','diff','HEAD','--','router.py'])
""",
    },
]
