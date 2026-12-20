bl_info={'name':'GZS Launcher','author':'GZS','version':(0,0,0),'blender':(4,5,0),'category':'Import-Export'}
import bpy
from .. import bootstrap as updater
from bpy.app.handlers import persistent
from bpy.props import BoolProperty,StringProperty
from bpy_extras.io_utils import ImportHelper,ExportHelper
from pathlib import Path
import tempfile,os,json
import threading,queue
import bpy.utils.previews
preview=None
CONFIG=json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
bl_info["version"]=tuple(int(part) for part in CONFIG["version"].split("."))
def banner_path(): return Path(__file__).with_name(CONFIG["banner"])
MAGIC=b'GZS\x00\x01'
def crypto():
    from ._crypto import AESGCM,Scrypt
    return AESGCM,Scrypt

def key(p,s):
    if not p: raise ValueError('Enter a password')
    return crypto()[1](salt=s,length=32,n=32768,r=8,p=1).derive(p.encode())
def encrypt(data,p):
    if not data.startswith(b'glTF'): raise ValueError('Invalid GLB')
    s,n=os.urandom(16),os.urandom(12)
    h=MAGIC+s+n
    return h+crypto()[0](key(p,s)).encrypt(n,data,h)
def decrypt(data,p):
    if not data.startswith(MAGIC) or len(data)<49: raise ValueError('Invalid GZS')
    result=crypto()[0](key(p,data[5:21])).decrypt(data[21:33],data[33:],data[:33])
    if not result.startswith(b'glTF'): raise ValueError('Invalid model')
    return result
def prefs(): return bpy.context.preferences.addons[__package__.rsplit(".",1)[0]].preferences
def changed(self,context):
    bpy.ops.wm.save_userpref()
    pack()
def pack():
    bpy.data.use_autopack=prefs().always_pack
    if prefs().always_pack:
        bpy.ops.file.pack_all()
@persistent
def on_load(dummy):
    pack()
@persistent
def on_save(dummy):
    pack()
class GZSPreferences(bpy.types.AddonPreferences):
    bl_idname=__package__.rsplit(".",1)[0]
    always_pack: BoolProperty(name='Always pack resources',default=True,update=changed)
    preserve_mesh: BoolProperty(name='Preserve Mesh',default=True,update=changed)
    auto_update: BoolProperty(name='Automatic update checks',default=False,update=changed)
    def draw(self,context):
        self.layout.prop(self,'auto_update')
        self.layout.prop(self,'always_pack'); self.layout.prop(self,'preserve_mesh')
        self.layout.operator('gzs.welcome')
class GZSExport(bpy.types.Operator,ExportHelper):
    bl_idname='export_scene.gzs'; bl_label='Export protected GZS'; filename_ext='.gzs'
    filter_glob: StringProperty(default='*.gzs',options={'HIDDEN'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    confirm: StringProperty(name='Confirm Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    selected_only: BoolProperty(name='Selected only',default=False)
    def invoke(self,context,event):
        self.password=self.confirm=''
        return ExportHelper.invoke(self,context,event)
    def draw(self,context):
        self.layout.prop(self,'selected_only')
    def execute(self,context):
        if bpy.app.background:
            return self.export_model(context,self.password,self.confirm)
        return bpy.ops.gzs.export_password('INVOKE_DEFAULT',filepath=self.filepath,selected_only=self.selected_only)
    def export_model(self,context,password,confirm):
        try:
            if not password: raise ValueError('Enter a password')
            if password!=confirm: raise ValueError('Passwords do not match')
            crypto(); pack()
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'model.glb'
                args=dict(filepath=str(p),export_format='GLB',use_selection=self.selected_only,export_materials='EXPORT',export_texcoords=True,export_normals=True)
                if prefs().preserve_mesh: args.update(export_apply=False,export_draco_mesh_compression_enable=False)
                op=bpy.ops.export_scene.gltf; allowed=op.get_rna_type().properties.keys()
                if 'FINISHED' not in op(**{k:v for k,v in args.items() if k in allowed}): raise ValueError('Export failed')
                Path(self.filepath).write_bytes(encrypt(p.read_bytes(),password))
            return {'FINISHED'}
        except Exception as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}
class GZSExportPassword(bpy.types.Operator):
    bl_idname='gzs.export_password'; bl_label='Protect GZS Export'
    filepath: StringProperty(subtype='FILE_PATH',options={'HIDDEN','SKIP_SAVE'})
    selected_only: BoolProperty(options={'HIDDEN','SKIP_SAVE'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    confirm: StringProperty(name='Confirm Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    def invoke(self,context,event):
        self.password=self.confirm=''
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        self.layout.label(text='Set a password for your GZS file',icon='LOCKED')
        self.layout.prop(self,'password')
        self.layout.prop(self,'confirm')
        if self.password and self.password!=self.confirm:
            self.layout.label(text='Passwords do not match',icon='ERROR')
    def execute(self,context):
        try:
            if not self.password or self.password!=self.confirm:
                self.report({'WARNING'},'Enter matching passwords')
                return context.window_manager.invoke_props_dialog(self,width=420)
            return GZSExport.export_model(self,context,self.password,self.confirm)
        finally:
            self.password=self.confirm=''
    def cancel(self,context):
        self.password=self.confirm=''
class GZSImport(bpy.types.Operator,ImportHelper):
    bl_idname='import_scene.gzs'; bl_label='Import protected GZS'; filename_ext='.gzs'
    filter_glob: StringProperty(default='*.gzs',options={'HIDDEN'})
    directory: StringProperty(subtype='DIR_PATH',options={'HIDDEN','SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement,options={'HIDDEN','SKIP_SAVE'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    def invoke(self,context,event):
        self.password=''
        if self.filepath or len(self.files):
            return context.window_manager.invoke_props_dialog(self,width=420)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
    def draw(self,context):
        self.layout.label(text='Enter the GZS file password')
        self.layout.prop(self,'password')
    def execute(self,context):
        paths=[Path(self.directory)/f.name for f in self.files] if len(self.files) else [Path(self.filepath)]
        if not self.password:
            return context.window_manager.invoke_props_dialog(self,width=420)
        if bpy.app.background:
            try:
                with tempfile.TemporaryDirectory() as d:
                    for i,path in enumerate(paths):
                        p=Path(d)/('model_%d.glb'%i)
                        p.write_bytes(decrypt(path.read_bytes(),self.password))
                        if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(p)): raise ValueError('Import failed')
                    if prefs().always_pack: bpy.ops.file.pack_all()
                return {'FINISHED'}
            except Exception as e:
                self.report({'ERROR'},str(e)); return {'CANCELLED'}
            finally: self.password=''
        self._tmp=tempfile.TemporaryDirectory()
        self._queue=queue.Queue()
        self._stop=threading.Event()
        self._models=[]
        self._total=len(paths)
        self._done=0
        password=self.password
        self.password=''
        directory=self._tmp.name
        results=self._queue
        stop=self._stop
        def work():
            try:
                for i,path in enumerate(paths):
                    if stop.is_set(): break
                    p=Path(directory)/('model_%d.glb'%i)
                    p.write_bytes(decrypt(path.read_bytes(),password))
                    results.put(('model',p))
                results.put(('ready',None))
            except Exception as e: results.put(('error',str(e)))
        self._thread=threading.Thread(target=work,daemon=True)
        self._timer=context.window_manager.event_timer_add(0.1,window=context.window)
        context.window_manager.progress_begin(0,2*self._total)
        context.window_manager.modal_handler_add(self)
        self._thread.start()
        self.report({'INFO'},'GZS: decrypting in background (Esc to cancel)')
        self._ready=False
        return {'RUNNING_MODAL'}
    def finish_job(self,context):
        context.window_manager.event_timer_remove(self._timer)
        context.window_manager.progress_end()
        self._stop.set()
        if self._thread.is_alive():
            thread,tmp=self._thread,self._tmp
            def cleanup():
                thread.join(); tmp.cleanup()
            threading.Thread(target=cleanup,daemon=True).start()
        else: self._tmp.cleanup()
    def cancel(self,context):
        self.finish_job(context)
    def modal(self,context,event):
        if event.type=='ESC':
            self.finish_job(context); return {'CANCELLED'}
        if event.type!='TIMER': return {'PASS_THROUGH'}
        try:
            while not self._queue.empty():
                kind,value=self._queue.get_nowait()
                if kind=='error': raise ValueError(value)
                if kind=='model':
                    self._models.append(value)
                    context.window_manager.progress_update(len(self._models))
                if kind=='ready': self._ready=True
            if not self._ready: return {'PASS_THROUGH'}
            if self._done<len(self._models):
                if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(self._models[self._done])): raise ValueError('Import failed')
                self._done+=1
                context.window_manager.progress_update(self._total+self._done)
                return {'RUNNING_MODAL'}
            if prefs().always_pack: bpy.ops.file.pack_all()
            self.finish_job(context)
            self.report({'INFO'},'GZS import complete')
            return {'FINISHED'}
        except Exception as e:
            self.finish_job(context); self.report({'ERROR'},str(e)); return {'CANCELLED'}
class GZSFileHandler(bpy.types.FileHandler):
    bl_idname='GZS_FH_protected_model'
    bl_label='GZS protected model'
    bl_import_operator='import_scene.gzs'
    bl_file_extensions='.gzs'
    @classmethod
    def poll_drop(cls,context):
        return context.area is not None and context.area.type=='VIEW_3D'
class GZSSettings(bpy.types.Operator):
    bl_idname='gzs.settings'; bl_label='GZS Settings'
    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        l=self.layout; p=prefs()
        for k in ('always_pack','preserve_mesh','auto_update'): l.prop(p,k)
        l.operator('gzs.updates')
    def execute(self,context): return {'FINISHED'}

def check_updates(): updater.check()
def update_poll(): return updater.poll()
def auto_check():
    if prefs().auto_update: check_updates()
    return 60.0
class GZSUpdates(bpy.types.Operator):
    bl_idname='gzs.updates'; bl_label='GZS Updates'
    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        self.layout.label(text=updater.MESSAGE)
        self.layout.operator('gzs.check_updates')
        self.layout.label(text=str(updater.PROGRESS)+'%')
    def execute(self,context): return {'FINISHED'}
class GZSCheckUpdates(bpy.types.Operator):
    bl_idname='gzs.check_updates'; bl_label='Check for Updates'
    def execute(self,context):
        check_updates(); self.report({'INFO'},'Checking for updates in background'); return {'FINISHED'}
class GZSWelcome(bpy.types.Operator):
    bl_idname='gzs.welcome'; bl_label='GZS Development'
    def invoke(self,context,event):
        import gpu
        self._area=context.area; self._region=context.region
        if not self._area or self._area.type!='VIEW_3D' or self._region.type!='WINDOW': return {'CANCELLED'}
        self._image=bpy.data.images.load(str(banner_path()),check_existing=True)
        self._texture=gpu.texture.from_image(self._image)
        self._handle=bpy.types.SpaceView3D.draw_handler_add(self.draw_overlay,(context,), 'WINDOW','POST_PIXEL')
        context.window_manager.modal_handler_add(self); self._area.tag_redraw(); return {'RUNNING_MODAL'}
    def bounds(self):
        r=self._region; w=min(496,r.width-20); h=min(340,r.height-20)
        return (r.width-w)/2,(r.height-h)/2,w,h
    def buttons(self):
        x,y,w,h=self.bounds()
        return [(x+10,y+12,w-20,28,'Discord','discord')]

    def draw_overlay(self,context):
        if bpy.context.region!=self._region: return
        import gpu,blf
        from gpu_extras.batch import batch_for_shader
        x,y,w,h=self.bounds()
        def rect(x,y,w,h,color):
            shader=gpu.shader.from_builtin('UNIFORM_COLOR'); shader.bind(); shader.uniform_float('color',color)
            batch_for_shader(shader,'TRI_FAN',{'pos':[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]}).draw(shader)
        def text(x,y,t,size=12):
            blf.size(0,size); blf.color(0,.88,.88,.88,1); blf.position(0,x,y,0); blf.draw(0,t)
        rect(x,y,w,h,(.095,.095,.095,1))
        ih=h-90; shader=gpu.shader.from_builtin('IMAGE'); shader.bind(); shader.uniform_sampler('image',self._texture)
        batch_for_shader(shader,'TRI_FAN',{'pos':[(x,y+h-ih),(x+w,y+h-ih),(x+w,y+h),(x,y+h)],'texCoord':[(0,0),(1,0),(1,1),(0,1)]}).draw(shader)
        text(x+10,y+66,CONFIG['name']+' '+CONFIG['version']+' | Owner - '+CONFIG['owner'])
        text(x+10,y+48,CONFIG['description'],10)
        for bx,by,bw,bh,label,op in self.buttons():
            rect(bx,by,bw,bh,(.25,.25,.25,1)); tw,_=blf.dimensions(0,label); text(bx+(bw-tw)/2,by+7,label)
    def close(self):
        bpy.types.SpaceView3D.draw_handler_remove(self._handle,'WINDOW'); self._area.tag_redraw()
    def modal(self,context,event):
        if event.type=='ESC' or (event.type=='RET' and event.value=='PRESS'): self.close(); return {'CANCELLED'}
        if event.type=='LEFTMOUSE' and event.value=='PRESS':
            mx=event.mouse_x-self._region.x; my=event.mouse_y-self._region.y
            bx,by,bw,bh=self.bounds()
            if not (bx<=mx<=bx+bw and by<=my<=by+bh):
                self.close(); return {'FINISHED'}
            for x,y,w,h,label,op in self.buttons():
                if x<=mx<=x+w and y<=my<=y+h:
                    self.close()
                    if op=='discord': bpy.ops.wm.url_open(url=CONFIG['discord'])
                    elif op!='close':
                        group,name=op.split('.'); getattr(getattr(bpy.ops,group),name)('INVOKE_DEFAULT')
                    return {'FINISHED'}
        return {'RUNNING_MODAL'}
def welcome():
    if bpy.app.background: return None
    if not bpy.context.window: return 0.5
    win=bpy.context.window
    for area in win.screen.areas:
        if area.type=='VIEW_3D':
            region=next((r for r in area.regions if r.type=='WINDOW'),None)
            if region:
                with bpy.context.temp_override(window=win,area=area,region=region): bpy.ops.gzs.welcome('INVOKE_DEFAULT')
                return None
    return 1.0
def mi(self,context): self.layout.operator('import_scene.gzs')
def me(self,context): self.layout.operator('export_scene.gzs')
def defaults_menu(self,context):
    self.layout.separator(); self.layout.menu('GZS_MT_tools',icon='PREFERENCES')
class GZS_MT_tools(bpy.types.Menu):
    bl_label='GZS Launcher'
    def draw(self,context):
        self.layout.operator('gzs.settings',text='Settings',icon='PREFERENCES')
        self.layout.operator('gzs.updates',text='Updates',icon='FILE_REFRESH')
classes=(GZSExportPassword,GZSExport,GZSImport,GZSFileHandler,GZSWelcome)
def register():
    global preview
    for c in classes: bpy.utils.register_class(c)
    preview=bpy.utils.previews.new(); preview.load('banner',str(banner_path()),'IMAGE')
    bpy.types.TOPBAR_MT_file_import.append(mi); bpy.types.TOPBAR_MT_file_export.append(me)
    bpy.app.handlers.load_post.append(on_load); bpy.app.handlers.save_pre.append(on_save)
    bpy.context.preferences.view.show_splash=False
    if not bpy.app.background and CONFIG.get("settings",{}).get("show_welcome",True): bpy.app.timers.register(welcome,first_interval=2)
    bpy.app.timers.register(initial_pack,first_interval=0.5)
def initial_pack():
    pack()
    return None
def unregister():
    global preview
    for timer in (update_poll,auto_check):
        if bpy.app.timers.is_registered(timer): bpy.app.timers.unregister(timer)
    if bpy.app.timers.is_registered(initial_pack): bpy.app.timers.unregister(initial_pack)
    if bpy.app.timers.is_registered(welcome): bpy.app.timers.unregister(welcome)
    bpy.app.handlers.load_post.remove(on_load); bpy.app.handlers.save_pre.remove(on_save)
    bpy.types.TOPBAR_MT_file_import.remove(mi); bpy.types.TOPBAR_MT_file_export.remove(me)
    if preview: bpy.utils.previews.remove(preview); preview=None
    for c in reversed(classes): bpy.utils.unregister_class(c)
bl_info={'name':'GZS Launcher','author':'GZS','version':(0,0,0),'blender':(4,5,0),'category':'Import-Export'}
import bpy
from .. import bootstrap as updater
from bpy.app.handlers import persistent
from bpy.props import BoolProperty,StringProperty
from bpy_extras.io_utils import ImportHelper,ExportHelper
from pathlib import Path
import tempfile,os,json
import threading,queue
import bpy.utils.previews
preview=None
CONFIG=json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
bl_info["version"]=tuple(int(part) for part in CONFIG["version"].split("."))
def banner_path(): return Path(__file__).with_name(CONFIG["banner"])
MAGIC=b'GZS\x00\x01'
def crypto():
    from ._crypto import AESGCM,Scrypt
    return AESGCM,Scrypt

def key(p,s):
    if not p: raise ValueError('Enter a password')
    return crypto()[1](salt=s,length=32,n=32768,r=8,p=1).derive(p.encode())
def encrypt(data,p):
    if not data.startswith(b'glTF'): raise ValueError('Invalid GLB')
    s,n=os.urandom(16),os.urandom(12)
    h=MAGIC+s+n
    return h+crypto()[0](key(p,s)).encrypt(n,data,h)
def decrypt(data,p):
    if not data.startswith(MAGIC) or len(data)<49: raise ValueError('Invalid GZS')
    result=crypto()[0](key(p,data[5:21])).decrypt(data[21:33],data[33:],data[:33])
    if not result.startswith(b'glTF'): raise ValueError('Invalid model')
    return result
def prefs(): return bpy.context.preferences.addons[__package__.rsplit(".",1)[0]].preferences
def changed(self,context):
    bpy.ops.wm.save_userpref()
    pack()
def pack():
    bpy.data.use_autopack=prefs().always_pack
    if prefs().always_pack:
        bpy.ops.file.pack_all()
@persistent
def on_load(dummy):
    pack()
@persistent
def on_save(dummy):
    pack()
class GZSPreferences(bpy.types.AddonPreferences):
    bl_idname=__package__.rsplit(".",1)[0]
    always_pack: BoolProperty(name='Always pack resources',default=True,update=changed)
    preserve_mesh: BoolProperty(name='Preserve Mesh',default=True,update=changed)
    auto_update: BoolProperty(name='Automatic update checks',default=False,update=changed)
    def draw(self,context):
        self.layout.prop(self,'auto_update')
        self.layout.prop(self,'always_pack'); self.layout.prop(self,'preserve_mesh')
        self.layout.operator('gzs.welcome')
class GZSExport(bpy.types.Operator,ExportHelper):
    bl_idname='export_scene.gzs'; bl_label='Export protected GZS'; filename_ext='.gzs'
    filter_glob: StringProperty(default='*.gzs',options={'HIDDEN'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    confirm: StringProperty(name='Confirm Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    selected_only: BoolProperty(name='Selected only',default=False)
    def invoke(self,context,event):
        self.password=self.confirm=''
        return ExportHelper.invoke(self,context,event)
    def draw(self,context):
        self.layout.prop(self,'selected_only')
    def execute(self,context):
        if bpy.app.background:
            return self.export_model(context,self.password,self.confirm)
        return bpy.ops.gzs.export_password('INVOKE_DEFAULT',filepath=self.filepath,selected_only=self.selected_only)
    def export_model(self,context,password,confirm):
        try:
            if not password: raise ValueError('Enter a password')
            if password!=confirm: raise ValueError('Passwords do not match')
            crypto(); pack()
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'model.glb'
                args=dict(filepath=str(p),export_format='GLB',use_selection=self.selected_only,export_materials='EXPORT',export_texcoords=True,export_normals=True)
                if prefs().preserve_mesh: args.update(export_apply=False,export_draco_mesh_compression_enable=False)
                op=bpy.ops.export_scene.gltf; allowed=op.get_rna_type().properties.keys()
                if 'FINISHED' not in op(**{k:v for k,v in args.items() if k in allowed}): raise ValueError('Export failed')
                Path(self.filepath).write_bytes(encrypt(p.read_bytes(),password))
            return {'FINISHED'}
        except Exception as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}
class GZSExportPassword(bpy.types.Operator):
    bl_idname='gzs.export_password'; bl_label='Protect GZS Export'
    filepath: StringProperty(subtype='FILE_PATH',options={'HIDDEN','SKIP_SAVE'})
    selected_only: BoolProperty(options={'HIDDEN','SKIP_SAVE'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    confirm: StringProperty(name='Confirm Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    def invoke(self,context,event):
        self.password=self.confirm=''
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        self.layout.label(text='Set a password for your GZS file',icon='LOCKED')
        self.layout.prop(self,'password')
        self.layout.prop(self,'confirm')
        if self.password and self.password!=self.confirm:
            self.layout.label(text='Passwords do not match',icon='ERROR')
    def execute(self,context):
        try:
            if not self.password or self.password!=self.confirm:
                self.report({'WARNING'},'Enter matching passwords')
                return context.window_manager.invoke_props_dialog(self,width=420)
            return GZSExport.export_model(self,context,self.password,self.confirm)
        finally:
            self.password=self.confirm=''
    def cancel(self,context):
        self.password=self.confirm=''
class GZSImport(bpy.types.Operator,ImportHelper):
    bl_idname='import_scene.gzs'; bl_label='Import protected GZS'; filename_ext='.gzs'
    filter_glob: StringProperty(default='*.gzs',options={'HIDDEN'})
    directory: StringProperty(subtype='DIR_PATH',options={'HIDDEN','SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement,options={'HIDDEN','SKIP_SAVE'})
    password: StringProperty(name='Password',subtype='PASSWORD',options={'SKIP_SAVE'})
    def invoke(self,context,event):
        self.password=''
        if self.filepath or len(self.files):
            return context.window_manager.invoke_props_dialog(self,width=420)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
    def draw(self,context):
        self.layout.label(text='Enter the GZS file password')
        self.layout.prop(self,'password')
    def execute(self,context):
        paths=[Path(self.directory)/f.name for f in self.files] if len(self.files) else [Path(self.filepath)]
        if not self.password:
            return context.window_manager.invoke_props_dialog(self,width=420)
        if bpy.app.background:
            try:
                with tempfile.TemporaryDirectory() as d:
                    for i,path in enumerate(paths):
                        p=Path(d)/('model_%d.glb'%i)
                        p.write_bytes(decrypt(path.read_bytes(),self.password))
                        if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(p)): raise ValueError('Import failed')
                    if prefs().always_pack: bpy.ops.file.pack_all()
                return {'FINISHED'}
            except Exception as e:
                self.report({'ERROR'},str(e)); return {'CANCELLED'}
            finally: self.password=''
        self._tmp=tempfile.TemporaryDirectory()
        self._queue=queue.Queue()
        self._stop=threading.Event()
        self._models=[]
        self._total=len(paths)
        self._done=0
        password=self.password
        self.password=''
        directory=self._tmp.name
        results=self._queue
        stop=self._stop
        def work():
            try:
                for i,path in enumerate(paths):
                    if stop.is_set(): break
                    p=Path(directory)/('model_%d.glb'%i)
                    p.write_bytes(decrypt(path.read_bytes(),password))
                    results.put(('model',p))
                results.put(('ready',None))
            except Exception as e: results.put(('error',str(e)))
        self._thread=threading.Thread(target=work,daemon=True)
        self._timer=context.window_manager.event_timer_add(0.1,window=context.window)
        context.window_manager.progress_begin(0,2*self._total)
        context.window_manager.modal_handler_add(self)
        self._thread.start()
        self.report({'INFO'},'GZS: decrypting in background (Esc to cancel)')
        self._ready=False
        return {'RUNNING_MODAL'}
    def finish_job(self,context):
        context.window_manager.event_timer_remove(self._timer)
        context.window_manager.progress_end()
        self._stop.set()
        if self._thread.is_alive():
            thread,tmp=self._thread,self._tmp
            def cleanup():
                thread.join(); tmp.cleanup()
            threading.Thread(target=cleanup,daemon=True).start()
        else: self._tmp.cleanup()
    def cancel(self,context):
        self.finish_job(context)
    def modal(self,context,event):
        if event.type=='ESC':
            self.finish_job(context); return {'CANCELLED'}
        if event.type!='TIMER': return {'PASS_THROUGH'}
        try:
            while not self._queue.empty():
                kind,value=self._queue.get_nowait()
                if kind=='error': raise ValueError(value)
                if kind=='model':
                    self._models.append(value)
                    context.window_manager.progress_update(len(self._models))
                if kind=='ready': self._ready=True
            if not self._ready: return {'PASS_THROUGH'}
            if self._done<len(self._models):
                if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(self._models[self._done])): raise ValueError('Import failed')
                self._done+=1
                context.window_manager.progress_update(self._total+self._done)
                return {'RUNNING_MODAL'}
            if prefs().always_pack: bpy.ops.file.pack_all()
            self.finish_job(context)
            self.report({'INFO'},'GZS import complete')
            return {'FINISHED'}
        except Exception as e:
            self.finish_job(context); self.report({'ERROR'},str(e)); return {'CANCELLED'}
class GZSFileHandler(bpy.types.FileHandler):
    bl_idname='GZS_FH_protected_model'
    bl_label='GZS protected model'
    bl_import_operator='import_scene.gzs'
    bl_file_extensions='.gzs'
    @classmethod
    def poll_drop(cls,context):
        return context.area is not None and context.area.type=='VIEW_3D'
class GZSSettings(bpy.types.Operator):
    bl_idname='gzs.settings'; bl_label='GZS Settings'
    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        l=self.layout; p=prefs()
        for k in ('always_pack','preserve_mesh','auto_update'): l.prop(p,k)
        l.operator('gzs.updates')
    def execute(self,context): return {'FINISHED'}

def check_updates(): updater.check()
def update_poll(): return updater.poll()
def auto_check():
    if prefs().auto_update: check_updates()
    return 60.0
class GZSUpdates(bpy.types.Operator):
    bl_idname='gzs.updates'; bl_label='GZS Updates'
    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self,width=420)
    def draw(self,context):
        self.layout.label(text=updater.MESSAGE)
        self.layout.operator('gzs.check_updates')
        self.layout.label(text=str(updater.PROGRESS)+'%')
    def execute(self,context): return {'FINISHED'}
class GZSCheckUpdates(bpy.types.Operator):
    bl_idname='gzs.check_updates'; bl_label='Check for Updates'
    def execute(self,context):
        check_updates(); self.report({'INFO'},'Checking for updates in background'); return {'FINISHED'}
class GZSWelcome(bpy.types.Operator):
    bl_idname='gzs.welcome'; bl_label='GZS Development'
    def invoke(self,context,event):
        import gpu
        self._area=context.area; self._region=context.region
        if not self._area or self._area.type!='VIEW_3D' or self._region.type!='WINDOW': return {'CANCELLED'}
        self._image=bpy.data.images.load(str(banner_path()),check_existing=True)
        self._texture=gpu.texture.from_image(self._image)
        self._handle=bpy.types.SpaceView3D.draw_handler_add(self.draw_overlay,(context,), 'WINDOW','POST_PIXEL')
        context.window_manager.modal_handler_add(self); self._area.tag_redraw(); return {'RUNNING_MODAL'}
    def bounds(self):
        r=self._region; w=min(496,r.width-20); h=min(340,r.height-20)
        return (r.width-w)/2,(r.height-h)/2,w,h
    def buttons(self):
        x,y,w,h=self.bounds()
        return [(x+10,y+12,w-20,28,'Discord','discord')]

    def draw_overlay(self,context):
        if bpy.context.region!=self._region: return
        import gpu,blf
        from gpu_extras.batch import batch_for_shader
        x,y,w,h=self.bounds()
        def rect(x,y,w,h,color):
            shader=gpu.shader.from_builtin('UNIFORM_COLOR'); shader.bind(); shader.uniform_float('color',color)
            batch_for_shader(shader,'TRI_FAN',{'pos':[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]}).draw(shader)
        def text(x,y,t,size=12):
            blf.size(0,size); blf.color(0,.88,.88,.88,1); blf.position(0,x,y,0); blf.draw(0,t)
        rect(x,y,w,h,(.095,.095,.095,1))
        ih=h-90; shader=gpu.shader.from_builtin('IMAGE'); shader.bind(); shader.uniform_sampler('image',self._texture)
        batch_for_shader(shader,'TRI_FAN',{'pos':[(x,y+h-ih),(x+w,y+h-ih),(x+w,y+h),(x,y+h)],'texCoord':[(0,0),(1,0),(1,1),(0,1)]}).draw(shader)
        text(x+10,y+66,CONFIG['name']+' '+CONFIG['version']+' | Owner - '+CONFIG['owner'])
        text(x+10,y+48,CONFIG['description'],10)
        for bx,by,bw,bh,label,op in self.buttons():
            rect(bx,by,bw,bh,(.25,.25,.25,1)); tw,_=blf.dimensions(0,label); text(bx+(bw-tw)/2,by+7,label)
    def close(self):
        bpy.types.SpaceView3D.draw_handler_remove(self._handle,'WINDOW'); self._area.tag_redraw()
    def modal(self,context,event):
        if event.type=='ESC' or (event.type=='RET' and event.value=='PRESS'): self.close(); return {'CANCELLED'}
        if event.type=='LEFTMOUSE' and event.value=='PRESS':
            mx=event.mouse_x-self._region.x; my=event.mouse_y-self._region.y
            bx,by,bw,bh=self.bounds()
            if not (bx<=mx<=bx+bw and by<=my<=by+bh):
                self.close(); return {'FINISHED'}
            for x,y,w,h,label,op in self.buttons():
                if x<=mx<=x+w and y<=my<=y+h:
                    self.close()
                    if op=='discord': bpy.ops.wm.url_open(url=CONFIG['discord'])
                    elif op!='close':
                        group,name=op.split('.'); getattr(getattr(bpy.ops,group),name)('INVOKE_DEFAULT')
                    return {'FINISHED'}
        return {'RUNNING_MODAL'}
def welcome():
    if bpy.app.background: return None
    if not bpy.context.window: return 0.5
    win=bpy.context.window
    for area in win.screen.areas:
        if area.type=='VIEW_3D':
            region=next((r for r in area.regions if r.type=='WINDOW'),None)
            if region:
                with bpy.context.temp_override(window=win,area=area,region=region): bpy.ops.gzs.welcome('INVOKE_DEFAULT')
                return None
    return 1.0
def mi(self,context): self.layout.operator('import_scene.gzs')
def me(self,context): self.layout.operator('export_scene.gzs')
def defaults_menu(self,context):
    self.layout.separator(); self.layout.menu('GZS_MT_tools',icon='PREFERENCES')
class GZS_MT_tools(bpy.types.Menu):
    bl_label='GZS Launcher'
    def draw(self,context):
        self.layout.operator('gzs.settings',text='Settings',icon='PREFERENCES')
        self.layout.operator('gzs.updates',text='Updates',icon='FILE_REFRESH')
classes=(GZSExportPassword,GZSExport,GZSImport,GZSFileHandler,GZSWelcome)
def register():
    global preview
    for c in classes: bpy.utils.register_class(c)
    preview=bpy.utils.previews.new(); preview.load('banner',str(banner_path()),'IMAGE')
    bpy.types.TOPBAR_MT_file_import.append(mi); bpy.types.TOPBAR_MT_file_export.append(me)
    bpy.app.handlers.load_post.append(on_load); bpy.app.handlers.save_pre.append(on_save)
    bpy.context.preferences.view.show_splash=False
    if not bpy.app.background and CONFIG.get("settings",{}).get("show_welcome",True): bpy.app.timers.register(welcome,first_interval=2)
    bpy.app.timers.register(initial_pack,first_interval=0.5)
def initial_pack():
    pack()
    return None
def unregister():
    global preview
    for timer in (update_poll,auto_check):
        if bpy.app.timers.is_registered(timer): bpy.app.timers.unregister(timer)
    if bpy.app.timers.is_registered(initial_pack): bpy.app.timers.unregister(initial_pack)
    if bpy.app.timers.is_registered(welcome): bpy.app.timers.unregister(welcome)
    bpy.app.handlers.load_post.remove(on_load); bpy.app.handlers.save_pre.remove(on_save)
    bpy.types.TOPBAR_MT_file_import.remove(mi); bpy.types.TOPBAR_MT_file_export.remove(me)
    if preview: bpy.utils.previews.remove(preview); preview=None
    for c in reversed(classes): bpy.utils.unregister_class(c)
