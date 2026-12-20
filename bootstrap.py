bl_info={'name':'GZS Launcher','author':'GZS','version':(2,6,1),'blender':(4,5,0),'category':'Import-Export'}
import bpy, pathlib, json, hashlib, urllib.request, threading, queue, tempfile, os, sys, base64, zlib, shutil, importlib, types
from urllib.parse import quote
BASE='https://raw.githubusercontent.com/petricaleonard263-svg/Website/main/gzs-launcher/'
ROOT=pathlib.Path(bpy.utils.user_resource('CONFIG'))/'gzs-launcher-261'
Q=queue.Queue(); BUSY=False; MESSAGE='Ready'; PROGRESS=0; ACTIVE=None; ENABLED=False

def fetch(name,limit):
    with urllib.request.urlopen(urllib.request.Request(BASE+name,headers={'User-Agent':'GZS-Launcher'}),timeout=25) as r: b=r.read(limit+1)
    if len(b)>limit: raise ValueError('File too large')
    return b

def check():
    global BUSY,MESSAGE,PROGRESS
    if BUSY or not ENABLED: return
    BUSY=True; MESSAGE='Scanning GitHub'; PROGRESS=0
    def work():
        stage=None
        try:
            manifest=json.loads(fetch('manifest.json',1048576)); files=manifest['files']
            if not isinstance(files,dict) or '__init__.py' not in files or len(files)>500: raise ValueError('Invalid manifest')
            target=ROOT/'payload'
            if (target/'manifest.json').exists() and json.loads((target/'manifest.json').read_text())==manifest:
                Q.put(('done','Up to date')); return
            stage=pathlib.Path(tempfile.mkdtemp(prefix='stage-',dir=ROOT))
            for i,(name,digest) in enumerate(files.items()):
                p=pathlib.PurePosixPath(name)
                if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or not p.parts or name=='manifest.json': raise ValueError('Unsafe path')
                b=fetch('payload/'+quote(name),64*1024*1024)
                if hashlib.sha256(b).hexdigest()!=digest: raise ValueError('Hash mismatch: '+name)
                dest=stage.joinpath(*p.parts); dest.parent.mkdir(parents=True,exist_ok=True)
                if dest.suffix=='.py':
                    compile(b,name,'exec'); b=('import base64,zlib\nexec(compile(zlib.decompress(base64.b85decode('+repr(base64.b85encode(zlib.compress(b,9)))+')),__file__,"exec"))\n').encode()
                dest.write_bytes(b); Q.put(('progress',int((i+1)*95/len(files))))
            (stage/'manifest.json').write_text(json.dumps(manifest)); Q.put(('ready',stage)); stage=None
        except Exception as e: Q.put(('done','Update failed: '+str(e)))
        finally:
            if stage: shutil.rmtree(stage,ignore_errors=True)
    threading.Thread(target=work,daemon=True).start()

def activate():
    global ACTIVE
    name=__name__+'.payload'; path=ROOT/'payload'/'__init__.py'
    spec=importlib.util.spec_from_file_location(name,path,submodule_search_locations=[str(path.parent)])
    mod=importlib.util.module_from_spec(spec); sys.modules[name]=mod
    spec.loader.exec_module(mod); mod.register(); ACTIVE=mod

def install_pending():
    target=ROOT/'payload'; pending=ROOT/'pending'; old=ROOT/'previous'
    if not pending.exists(): return
    if old.exists(): shutil.rmtree(old)
    if target.exists(): target.rename(old)
    try: pending.rename(target)
    except Exception:
        if old.exists(): old.rename(target)
        raise

def poll():
    global BUSY,MESSAGE,PROGRESS
    if not ENABLED: return None
    while not Q.empty():
        kind,value=Q.get_nowait()
        if kind=='progress': PROGRESS=value; MESSAGE='Downloading: %d%%'%value
        elif kind=='done': BUSY=False; MESSAGE=value
        elif kind=='ready':
            try:
                pending=ROOT/'pending'
                if pending.exists(): shutil.rmtree(pending)
                value.rename(pending)
                if ACTIVE is None:
                    install_pending(); activate(); MESSAGE='Installed'; PROGRESS=100
                else:
                    backup=ROOT/'recovery'; backup.mkdir(exist_ok=True)
                    import time
                    project=backup/('recovery-'+str(time.time_ns())+'.blend')
                    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(project),copy=True): raise RuntimeError('Backup failed')
                    MESSAGE='Update ready. Restart Blender. Backup: '+project.name; PROGRESS=100
            except Exception as e: MESSAGE='Update failed: '+str(e)
            BUSY=False
    return .3

def register():
    global ENABLED,MESSAGE
    ROOT.mkdir(parents=True,exist_ok=True); ENABLED=True
    sys.modules[__name__+'.bootstrap']=sys.modules[__name__]
    install_pending()
    if (ROOT/'payload'/'__init__.py').exists(): activate()
    else: check()
    bpy.app.timers.register(poll,first_interval=.3,persistent=True)

def unregister():
    global ENABLED,ACTIVE
    ENABLED=False
    if ACTIVE: ACTIVE.unregister(); ACTIVE=None
    if bpy.app.timers.is_registered(poll): bpy.app.timers.unregister(poll)
