import subprocess,sys,time,json,re,urllib.request,urllib.error,os,tempfile
exe=sys.argv[1:]
if os.name=='nt' and len(exe)==1: exe=[os.path.abspath(exe[0])+'.exe']
if len(exe)==1: exe=[os.path.abspath(exe[0])]
d=tempfile.mkdtemp()
o=urllib.request.build_opener(urllib.request.ProxyHandler({}))
t0=time.time()
# like Electron: no stdin, both outputs are pipes
p=subprocess.Popen(exe+['--http-port','0','--config',d+'/c.properties'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONUNBUFFERED':'1'})
import threading; err=[]
threading.Thread(target=lambda:[err.append(l) for l in p.stderr],daemon=True).start()
for l in p.stdout:
    l=l.decode('utf-8','replace'); m=re.search(r'http://127\S+/',l)
    if m: break
threading.Thread(target=lambda:[err.append(l) for l in p.stdout],daemon=True).start()
print('page after',round(time.time()-t0,2),flush=True); u=m[0]
bad=0
for name in ('beginner','grazer','beginner'):
    src=json.load(o.open(u+'api/species?name='+name))['source']; t=time.time()
    q=urllib.request.Request(u+'api/rules',json.dumps({'source':src}).encode(),{'Content-Type':'application/json','Origin':u[:-1]})
    try: r=o.open(q,timeout=60).read().decode()
    except urllib.error.HTTPError as e: r=str(e.code)+e.read().decode()
    bad|='true' not in r
    print(name,round(time.time()-t,2),r[:300],flush=True)
st=json.load(o.open(u+'api/state')); print({k:v for k,v in st.items() if 'rule' in k and 'source' not in k})
p.kill(); time.sleep(1); print(b''.join(err).decode('utf-8','replace')[-3000:]); os._exit(bad)
