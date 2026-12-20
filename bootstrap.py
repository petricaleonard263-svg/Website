bl_info={'name':'GZS Launcher','author':'GZS','version':(2,6,5),'blender':(4,5,0),'category':'Import-Export'}
import bpy, pathlib, json, hashlib, urllib.request, threading, queue, tempfile, os, sys, base64, zlib, shutil, importlib, types
from urllib.parse import quote
import re, time, ast
API="https://api.github.com/repos/petricaleonard263-svg/Website"
BASE='https://raw.githubusercontent.com/petricaleonard263-svg/Website/main/'
ROOT=pathlib.Path(bpy.utils.user_resource('CONFIG'))/'gzs-launcher-262'
CONFIG={}
def sync_version(version):
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        return
    value=tuple(map(int,version.split('.')))
    bl_info['version']=value
    path=pathlib.Path(__file__)
    try:
        source=path.read_text(encoding='utf-8')
        first, sep, rest=source.partition('\n')
        node=ast.parse(first).body[0]
        metadata=ast.literal_eval(node.value)
        if metadata.get('version') != value:
            metadata['version']=value
            updated='bl_info='+repr(metadata)+sep+rest
            compile(updated,str(path),'exec')
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as handle:
                temporary=pathlib.Path(handle.name)
                handle.write(updated)
            try: os.replace(temporary,path)
            finally: temporary.unlink(missing_ok=True)
    except (OSError,ValueError,SyntaxError,AttributeError) as error:
        print('GZS version metadata:',error)

def read_config():
    global CONFIG
    CONFIG=json.loads((ROOT/'payload'/'config.json').read_text(encoding='utf-8')) if (ROOT/'payload'/'config.json').exists() else {}
    sync_version(CONFIG.get('version'))
    return CONFIG
def display_name(): return CONFIG.get('name','GZS Launcher')
Q=queue.Queue(); BUSY=False; MESSAGE='Ready'; PROGRESS=0; ACTIVE=None; ENABLED=False; OVERLAY=False

def fetch(name,limit):
    with urllib.request.urlopen(urllib.request.Request(name if name.startswith("https://") else BASE+name,headers={'User-Agent':'GZS-Launcher'}),timeout=25) as r: b=r.read(limit+1)
    if len(b)>limit: raise ValueError('File too large')
    return b

def check():
    global BUSY,MESSAGE,PROGRESS
    if BUSY or not ENABLED: return
    BUSY=True; MESSAGE='Scanning GitHub'; PROGRESS=0
    def work():
        stage=None
        try:
            commit=json.loads(fetch(API+'/commits/main',4*1024*1024))
            revision=commit['sha']
            if not re.fullmatch('[0-9a-f]{40}',revision): raise ValueError('Invalid revision')
            tree=json.loads(fetch(API+'/git/trees/'+revision+'?recursive=1',8*1024*1024))
            if tree.get('truncated'): raise ValueError('Incomplete tree')
            files={e['path']:e['sha'] for e in tree['tree'] if e['type']=='blob' and e.get('mode')=='100644' and not any(x.startswith('.') for x in e['path'].split('/')) and e['path'] not in ('bootstrap.py','build.py','manifest.json') and pathlib.PurePosixPath(e['path']).suffix.lower() in ('.py','.json','.png','.jpg','.jpeg','.webp','.svg','.txt','.blend')}
            if not {'config.json','__init__.py','_crypto.py'} <= files.keys() or len(files)>500: raise ValueError('Invalid payload')
            manifest={'files':files}
            target=ROOT/'payload'
            if (ROOT/'pending'/'manifest.json').exists() and json.loads((ROOT/'pending'/'manifest.json').read_text())==manifest:
                Q.put(('done','Update ready. Restart Blender.')); return
            if (target/'manifest.json').exists() and json.loads((target/'manifest.json').read_text())==manifest:
                Q.put(('done','Up to date')); return
            Q.put(('start',None))
            stage=pathlib.Path(tempfile.mkdtemp(prefix='stage-',dir=ROOT))
            for i,(name,digest) in enumerate(files.items()):
                p=pathlib.PurePosixPath(name)
                if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or not p.parts or name=='manifest.json': raise ValueError('Unsafe path')
                b=fetch(BASE.replace('/main/','/'+revision+'/')+quote(name),64*1024*1024)
                if hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()!=digest: raise ValueError('Hash mismatch: '+name)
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
    read_config()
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
        if kind=='start':
            open_overlay()
        elif kind=='progress': PROGRESS=value; MESSAGE='Downloading: %d%%'%value
        elif kind=='done':
            BUSY=False; MESSAGE=value
            if ACTIVE is None and (ROOT/'payload'/'__init__.py').exists():
                try: activate()
                except Exception as e: MESSAGE='Load failed: '+str(e)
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
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type=="STATUSBAR": area.tag_redraw()
    return .3

def status_draw(self,context):
    if BUSY:
        self.layout.label(text=MESSAGE)
        self.layout.progress(factor=PROGRESS/100, type="BAR", text=str(PROGRESS)+"%")

def register():
    global ENABLED,MESSAGE
    ROOT.mkdir(parents=True,exist_ok=True); ENABLED=True
    sys.modules[__name__+'.bootstrap']=sys.modules[__name__]
    read_config()
    for cls in UI: bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file.append(menu_entry)
    bpy.types.STATUSBAR_HT_header.append(status_draw)
    install_pending()
    if (ROOT/'payload'/'__init__.py').exists():
        try: activate()
        except Exception as e:
            MESSAGE='Activation failed: '+str(e)
            old=ROOT/'previous'
            if old.exists():
                shutil.rmtree(ROOT/'payload',ignore_errors=True); old.rename(ROOT/'payload')
                for key in list(sys.modules):
                    if key==__name__+'.payload' or key.startswith(__name__+'.payload.'): sys.modules.pop(key,None)
                MESSAGE+='; previous files restored, restart Blender'
        if ACTIVE is not None and preferences().auto_update: check()
    elif not bpy.app.background: bpy.app.timers.register(install_prompt,first_interval=1)
    bpy.app.timers.register(poll,first_interval=.3,persistent=True)
    bpy.app.timers.register(periodic,first_interval=60,persistent=True)

def periodic():
    if not ENABLED: return None
    if ACTIVE is not None and preferences().auto_update: check()
    return 60.0

def unregister():
    global ENABLED,ACTIVE
    ENABLED=False
    if bpy.app.timers.is_registered(periodic): bpy.app.timers.unregister(periodic)
    if ACTIVE: ACTIVE.unregister(); ACTIVE=None
    bpy.types.TOPBAR_MT_file.remove(menu_entry)
    bpy.types.STATUSBAR_HT_header.remove(status_draw)
    for cls in reversed(UI): bpy.utils.unregister_class(cls)
    if bpy.app.timers.is_registered(install_prompt): bpy.app.timers.unregister(install_prompt)
    if bpy.app.timers.is_registered(poll): bpy.app.timers.unregister(poll)


def preferences(): return bpy.context.preferences.addons[__name__].preferences

def changed(self,context):
    bpy.data.use_autopack=self.always_pack
    bpy.ops.wm.save_userpref()

class SyncPreferences(bpy.types.AddonPreferences):
    bl_idname=__name__
    always_pack: bpy.props.BoolProperty(name='Always pack resources',default=True,update=changed)
    preserve_mesh: bpy.props.BoolProperty(name='Preserve Mesh',default=True,update=changed)
    auto_update: bpy.props.BoolProperty(name='Automatic updates (startup and every 60 seconds)',default=False,update=changed)
    def draw(self,context):
        for k in ('always_pack','preserve_mesh','auto_update'): self.layout.prop(self,k)
        self.layout.operator('gzs_sync.updates')

class SyncSettings(bpy.types.Operator):
    bl_idname='gzs_sync.settings'; bl_label='GZS Settings'
    def invoke(self,context,event): return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        for k in ('always_pack','preserve_mesh','auto_update'): self.layout.prop(preferences(),k)
    def execute(self,context): return {'FINISHED'}

class SyncCheck(bpy.types.Operator):
    bl_idname='gzs_sync.check'; bl_label='Install / Check for Updates'
    def execute(self,context):
        check(); return {'FINISHED'}

class SyncUpdates(bpy.types.Operator):
    bl_idname='gzs_sync.updates'; bl_label='GZS Updates'
    def invoke(self,context,event):
        context.window_manager.popup_menu(self.draw_status,title='GZS Updates')
        return {'FINISHED'}
    def draw_status(self,menu,context):
        menu.layout.label(text="Version: "+CONFIG.get("version","Not installed"))
        menu.layout.label(text=MESSAGE)
        menu.layout.label(text=str(PROGRESS)+'%')
        menu.layout.operator('gzs_sync.check',text='Install Plugin' if ACTIVE is None else 'Check for Updates')
    def execute(self,context): return {'FINISHED'}

class SyncMenu(bpy.types.Menu):
    bl_idname='GZS_SYNC_MT_menu'; bl_label='GZS Launcher'
    def draw(self,context):
        self.layout.operator('gzs_sync.settings',text='Settings',icon='PREFERENCES')
        self.layout.operator('gzs_sync.updates',text='Updates',icon='FILE_REFRESH')
        self.layout.label(text=display_name()+' '+CONFIG.get('version','Not installed'))
        self.layout.label(text=MESSAGE)

def menu_entry(self,context):
    self.layout.separator(); self.layout.menu('GZS_SYNC_MT_menu',text=display_name(),icon='PREFERENCES')

def install_prompt():
    if not ENABLED: return None
    if not bpy.context.window: return .5
    def draw(menu,context):
        menu.layout.label(text='GZS Development | gamezonestudios27')
        menu.layout.label(text='Download plugin from your configured GitHub repository')
        menu.layout.operator('gzs_sync.check',text='Install Plugin',icon='IMPORT')
    bpy.context.window_manager.popup_menu(draw,title='Install GZS Launcher')
    return None

class SyncOverlay(bpy.types.Operator):
    bl_idname='gzs_sync.overlay'; bl_label='GZS Update'
    def invoke(self,context,event):
        global OVERLAY
        if OVERLAY: return {'CANCELLED'}
        self.window=context.window
        self.timer=context.window_manager.event_timer_add(.1,window=self.window)
        self.handler=bpy.types.SpaceView3D.draw_handler_add(self.paint,(), 'WINDOW','POST_PIXEL')
        OVERLAY=True
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def paint(self):
        import gpu, blf, math
        from gpu_extras.batch import batch_for_shader
        c=bpy.context
        if c.window!=self.window or not c.region: return
        x=c.region.width/2; y=c.region.height/2
        shader=gpu.shader.from_builtin('UNIFORM_COLOR')
        def shape(points,color,mode='TRI_FAN'):
            shader.bind(); shader.uniform_float('color',color)
            batch_for_shader(shader,mode,{'pos':points}).draw(shader)
        def rect(a,b,w,h,color): shape([(a,b),(a+w,b),(a+w,b+h),(a,b+h)],color)
        def text(value,yy,size):
            blf.size(0,size); blf.color(0,1,1,1,1); w,_=blf.dimensions(0,value); blf.position(0,x-w/2,yy,0); blf.draw(0,value)
        gpu.state.blend_set('ALPHA')
        try:
            rect(0,0,c.region.width,c.region.height,(0,0,0,.45))
            rect(x-180,y-145,360,290,(.025,.25,.56,1))
            text('GZS DEVELOPMENT',y+105,18)
            for i in range(12):
                a=i*math.tau/12; cx=x+48*math.sin(a); cy=y+25+48*math.cos(a)
                alpha=.2+.8*((i-int(time.monotonic()*10))%12)/11
                shape([(cx,cy)]+[(cx+7*math.cos(j*math.tau/24),cy+7*math.sin(j*math.tau/24)) for j in range(25)],(1,1,1,alpha))
            text(str(PROGRESS)+'%',y+18,20)
            rect(x-130,y-55,260,8,(1,1,1,.25)); rect(x-130,y-55,260*max(0,min(100,PROGRESS))/100,8,(1,1,1,1))
            text('UPDATE...',y-88,19); text('Please wait',y-115,13)
        finally: gpu.state.blend_set('NONE')
    def modal(self,context,event):
        if not BUSY or not ENABLED:
            self.cleanup(context); return {'FINISHED'}
        if event.type=='TIMER':
            for area in self.window.screen.areas:
                if area.type=='VIEW_3D': area.tag_redraw()
        return {'RUNNING_MODAL'}
    def cleanup(self,context):
        global OVERLAY
        bpy.types.SpaceView3D.draw_handler_remove(self.handler,'WINDOW')
        context.window_manager.event_timer_remove(self.timer)
        OVERLAY=False
        for area in self.window.screen.areas: area.tag_redraw()
    def cancel(self,context): self.cleanup(context)

def open_overlay():
    if OVERLAY or bpy.app.background: return
    for window in bpy.context.window_manager.windows:
        areas=[a for a in window.screen.areas if a.type=='VIEW_3D']
        if not areas: continue
        area=max(areas,key=lambda a:a.width*a.height)
        region=next((r for r in area.regions if r.type=='WINDOW'),None)
        if region:
            try:
                with bpy.context.temp_override(window=window,area=area,region=region): bpy.ops.gzs_sync.overlay('INVOKE_DEFAULT')
            except Exception as e: print('GZS overlay:',e)
            return

UI=(SyncPreferences,SyncSettings,SyncCheck,SyncUpdates,SyncMenu,SyncOverlay)
