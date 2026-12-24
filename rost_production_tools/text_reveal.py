# Rost Text Reveal presets (built into Rost Production Tools)
# Presets for the "Text Reveal" Geometry Nodes asset (KineticTypography library): the settings of the Text Reveal
# modifier are saved as a JSON file in the standard presets folder (<user scripts>/presets/rost_text_reveal, or
# TextReveal_Presets inside the custom folder from the addon preferences) and can be applied to any other
# Text Reveal modifier in any project. Same idea as the HUD Style presets.
# A modifier counts as Text Reveal when its node group has the inputs "Unit Duration", "Delay" and "Ease"
# (so copies / renamed groups work too).
import bpy
import os
import re
import json
import time
from bpy.props import BoolProperty, StringProperty, EnumProperty

KIND = "TEXT"
REQUIRED = ("Unit Duration", "Delay", "Ease")
FRAME_INPUTS = ("Start Frame", "Out Frame")      # project specific: saved only on request
TEXT_INPUTS = ("Text",)                          # content: saved only on request
FADE_MAT = "TextReveal_Fade"

_cache = []
_busy = [False]


# ------------------------------------------------------------------ helpers
def _pkg():
    from . import (hud_preset_std_dir, _hud_sock, _hud_set, _hud_ser, _hud_inputs, _hud_ids)
    return hud_preset_std_dir, _hud_sock, _hud_set, _hud_ser, _hud_inputs, _hud_ids


def is_tr(md):
    if md is None or md.type != 'NODES' or md.node_group is None:
        return False
    names = {it.name for it in md.node_group.interface.items_tree
             if it.item_type == 'SOCKET' and it.in_out == 'INPUT'}
    return all(n in names for n in REQUIRED)


def tr_mod(obj):
    """The active Text Reveal modifier of the object (the active modifier if it is one, else the first one)."""
    if obj is None or not hasattr(obj, "modifiers"):
        return None
    am = obj.modifiers.active
    if is_tr(am):
        return am
    for m in obj.modifiers:
        if is_tr(m):
            return m
    return None


def targets(context, to_selected=True):
    """Text Reveal modifiers to change: the active object's + (optionally) every selected object's."""
    objs = []
    if context.active_object is not None:
        objs.append(context.active_object)
    if to_selected:
        for o in context.selected_objects:
            if o not in objs:
                objs.append(o)
    out = []
    for o in objs:
        m = tr_mod(o)
        if m is not None:
            out.append(m)
    return out


def preset_dir(context):
    return _pkg()[0](context, KIND)


def _items(self, context):
    items = []
    try:
        d = preset_dir(context)
        if os.path.isdir(d):
            for f in sorted(os.listdir(d), key=str.lower):
                if f.lower().endswith(".json"):
                    items.append((f[:-5], f[:-5], ""))
    except Exception:
        pass
    if not items:
        items = [("NONE", "— no presets —", "")]
    _cache[:] = items
    return _cache


def capture(md, name, include_text=False, include_frames=False):
    _, _hud_sock, _, _hud_ser, _hud_inputs, _ = _pkg()
    data = {"version": 1, "kind": KIND, "name": name, "blender": bpy.app.version_string, "inputs": {}}
    for it in _hud_inputs(md.node_group):
        if it.name in TEXT_INPUTS and not include_text:
            continue
        if it.name in FRAME_INPUTS and not include_frames:
            continue
        s = _hud_sock(md, it.identifier)
        if s is None:
            continue
        v = s.value
        e = {"type": it.socket_type, "value": _hud_ser(v)}
        if isinstance(v, bpy.types.VectorFont) and v.filepath and v.filepath != "<builtin>":
            e["filepath"] = v.filepath
        data["inputs"][it.name] = e
    return data


def _find_font(name, filepath):
    f = bpy.data.fonts.get(name)
    if f is not None:
        return f
    if filepath:
        try:
            p = bpy.path.abspath(filepath)
            if os.path.exists(p):
                return bpy.data.fonts.load(p, check_existing=True)
        except Exception as e:
            print("[Text Reveal] font load:", e)
    return None


def _make_fade_material():
    """The fade material of the asset (hud_fade attribute -> emission / transparent), rebuilt if it is not in the file."""
    m = bpy.data.materials.new(FADE_MAT)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    at = nt.nodes.new('ShaderNodeAttribute')
    at.attribute_type = 'GEOMETRY'
    at.attribute_name = 'hud_fade'
    at.location = (-500, 0)
    cl = nt.nodes.new('ShaderNodeMath')
    cl.operation = 'MULTIPLY'
    cl.use_clamp = True
    cl.inputs[1].default_value = 1.0
    cl.location = (-300, 0)
    nt.links.new(at.outputs['Fac'], cl.inputs[0])
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (1, 1, 1, 1)
    em.location = (-100, 100)
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    tr.location = (-100, -80)
    mx = nt.nodes.new('ShaderNodeMixShader')
    mx.location = (120, 0)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (320, 0)
    nt.links.new(cl.outputs[0], mx.inputs[0])
    nt.links.new(em.outputs[0], mx.inputs[1])
    nt.links.new(tr.outputs[0], mx.inputs[2])
    # HUD rules: no shadows; reflections dimmed by the Reflection input (attribute hud_dull)
    lp = nt.nodes.new('ShaderNodeLightPath')
    lp.location = (120, 450)
    du = nt.nodes.new('ShaderNodeAttribute')
    du.attribute_type = 'GEOMETRY'
    du.attribute_name = 'hud_dull'
    du.location = (120, 100)
    m1 = nt.nodes.new('ShaderNodeMath')
    m1.operation = 'MULTIPLY'
    m2 = nt.nodes.new('ShaderNodeMath')
    m2.operation = 'MULTIPLY'
    mm = nt.nodes.new('ShaderNodeMath')
    mm.operation = 'MAXIMUM'
    t2 = nt.nodes.new('ShaderNodeBsdfTransparent')
    m3 = nt.nodes.new('ShaderNodeMixShader')
    m3.name = 'HUD_shadow_mix'
    nt.links.new(lp.outputs['Is Glossy Ray'], m1.inputs[0])
    nt.links.new(lp.outputs['Is Reflection Ray'], m1.inputs[1])
    nt.links.new(m1.outputs[0], m2.inputs[0])
    nt.links.new(du.outputs['Fac'], m2.inputs[1])
    nt.links.new(m2.outputs[0], mm.inputs[0])
    nt.links.new(lp.outputs['Is Shadow Ray'], mm.inputs[1])
    nt.links.new(mm.outputs[0], m3.inputs[0])
    nt.links.new(mx.outputs[0], m3.inputs[1])
    nt.links.new(t2.outputs[0], m3.inputs[2])
    out.location = (900, 0)
    nt.links.new(m3.outputs[0], out.inputs[0])
    try:
        m.surface_render_method = 'DITHERED'
    except Exception:
        pass
    m.use_fake_user = True
    return m


def _find_material(name):
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    if name == FADE_MAT or (name or "").startswith(FADE_MAT):
        return _make_fade_material()
    return None


def apply_data(mods, data):
    """Write a preset into the given modifiers. Returns the list of what was not found."""
    _, _hud_sock, _hud_set, _, _, _hud_ids = _pkg()
    miss = []
    for md in mods:
        ids = _hud_ids(md.node_group)
        for nm, e in data.get("inputs", {}).items():
            if nm not in ids:
                continue
            v = e.get("value")
            if isinstance(v, dict) and "__id__" in v:
                kind, name = v.get("__id__"), v.get("name")
                if kind == "Material":
                    v = _find_material(name)
                elif kind == "VectorFont":
                    v = _find_font(name, e.get("filepath"))
                else:
                    v = None
                if v is None:
                    if name not in miss:
                        miss.append(name)
                    continue
            _hud_set(md, ids[nm], v)
        try:
            md.id_data.update_tag()
        except Exception:
            pass
    return miss


def apply_name(context, name, to_selected=True):
    p = os.path.join(preset_dir(context), name + ".json")
    if not os.path.exists(p):
        return None, "Preset file not found"
    mods = targets(context, to_selected)
    if not mods:
        return None, "No Text Reveal modifier on the active / selected objects"
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return len(mods), apply_data(mods, data)


def _update(self, context):
    if _busy[0]:
        return
    name = context.scene.rost_tr_preset
    if name in ("", "NONE"):
        return
    apply_name(context, name)


def _set_enum(context, name):
    _busy[0] = True
    try:
        context.scene.rost_tr_preset = name
    finally:
        _busy[0] = False


# ------------------------------------------------------------------ the asset: find it and add an object with it
GROUP = "Text Reveal"
_lib_path = [None]


def find_library():
    """The .blend that holds the Text Reveal group: first in this file, then in the asset libraries of the
    Preferences (the KineticTypography library), looking two folder levels deep."""
    p = _lib_path[0]
    if p and os.path.isfile(p):
        return p
    roots = []
    try:
        for al in bpy.context.preferences.filepaths.asset_libraries:
            if al.path:
                roots.append(bpy.path.abspath(al.path))
    except Exception:
        pass
    for root in roots:
        if not os.path.isdir(root):
            continue
        base = root.rstrip("\\/").count(os.sep)
        for dp, dn, fn in os.walk(root):
            if dp.count(os.sep) - base >= 2:
                dn[:] = []
            if "_backup" in dp or dp.endswith("_deleted"):
                continue
            for f in sorted(fn):
                if not f.lower().endswith(".blend"):
                    continue
                fp = os.path.join(dp, f)
                try:
                    with bpy.data.libraries.load(fp, link=False) as (src, dst):
                        if GROUP in src.node_groups:
                            _lib_path[0] = fp
                            return fp
                except Exception:
                    pass
    # fallback: the copy shipped inside the addon (the user's own library above takes priority)
    fp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library", "TextReveal.blend")
    if os.path.isfile(fp):
        _lib_path[0] = fp
        return fp
    return None


def get_group():
    """The local Text Reveal group (appended from the library if the file does not have it yet)."""
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and g.library is None:
        return g, None
    fp = find_library()
    if fp is None:
        return None, "Text Reveal asset not found (library/TextReveal.blend is missing from the addon: reinstall it)"
    before = set(bpy.data.node_groups.keys())
    with bpy.data.libraries.load(fp, link=False) as (src, dst):
        dst.node_groups = [GROUP]
    g = dst.node_groups[0] if dst.node_groups else None
    if g is None:
        return None, "Could not append Text Reveal"
    return g, None


# ------------------------------------------------------------------ operators
class ROSTTR_OT_add(bpy.types.Operator):
    """Add an object with the Text Reveal modifier at the 3D cursor (the asset is appended from the library if needed)"""
    bl_idname = "rost_tr.add"
    bl_label = "Add Text Reveal"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        g, err = get_group()
        if g is None:
            self.report({'ERROR'}, err)
            return {'CANCELLED'}
        me = bpy.data.meshes.new("Text Reveal")
        ob = bpy.data.objects.new("Text Reveal", me)
        ob.location = context.scene.cursor.location
        coll = context.collection if context.collection is not None else context.scene.collection
        coll.objects.link(ob)
        md = ob.modifiers.new("Text Reveal", 'NODES')
        md.node_group = g
        try:
            ids = _pkg()[5](g)
            s = _pkg()[1](md, ids.get("Material"))
            if s is not None and s.value is None:
                s.value = _find_material(FADE_MAT)
        except Exception as e:
            print("[Text Reveal] material:", e)
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        self.report({'INFO'}, "Added: " + ob.name)
        return {'FINISHED'}


class ROSTTR_OT_preset_save(bpy.types.Operator):
    """Save the settings of the active Text Reveal modifier as a preset"""
    bl_idname = "rost_tr.preset_save"
    bl_label = "Save Text Reveal Preset"

    preset_name: StringProperty(name="Name", default="My Text Preset")
    include_text: BoolProperty(name="Include the text", default=False,
                               description="Save the text string too (off: a preset keeps only the look and timing)")
    include_frames: BoolProperty(name="Include Start / Out Frame", default=False,
                                 description="Save the absolute frames too (they depend on the shot)")

    @classmethod
    def poll(cls, context):
        return tr_mod(context.active_object) is not None

    def invoke(self, context, event):
        cur = getattr(context.scene, "rost_tr_preset", "NONE")
        if cur and cur != "NONE":
            self.preset_name = cur
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        md = tr_mod(context.active_object)
        if md is None:
            self.report({'ERROR'}, "No Text Reveal modifier")
            return {'CANCELLED'}
        name = re.sub(r'[\\/:*?"<>|]', "_", self.preset_name).strip()
        if not name:
            return {'CANCELLED'}
        d = preset_dir(context)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name + ".json")
        existed = os.path.exists(p)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(capture(md, name, self.include_text, self.include_frames), f, ensure_ascii=False, indent=2)
        _set_enum(context, name)
        self.report({'INFO'}, ("Overwritten: " if existed else "Saved: ") + name)
        return {'FINISHED'}


class ROSTTR_OT_preset_apply(bpy.types.Operator):
    """Apply the chosen preset to the active object's Text Reveal modifier and to the selected objects that have one"""
    bl_idname = "rost_tr.preset_apply"
    bl_label = "Apply Text Reveal Preset"
    bl_options = {'REGISTER', 'UNDO'}

    to_selected: BoolProperty(name="Also selected objects", default=True)

    def execute(self, context):
        name = getattr(context.scene, "rost_tr_preset", "NONE")
        if name in ("", "NONE"):
            self.report({'WARNING'}, "No preset chosen")
            return {'CANCELLED'}
        n, extra = apply_name(context, name, self.to_selected)
        if n is None:
            self.report({'ERROR'}, extra)
            return {'CANCELLED'}
        msg = f"Preset \"{name}\" -> modifiers: {n}"
        if extra:
            msg += ". Not found: " + ", ".join(extra)
        self.report({'WARNING'} if extra else {'INFO'}, msg)
        return {'FINISHED'}


class ROSTTR_OT_preset_delete(bpy.types.Operator):
    """Remove a preset (the file is moved to the _deleted subfolder)"""
    bl_idname = "rost_tr.preset_delete"
    bl_label = "Delete Text Reveal Preset"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        name = getattr(context.scene, "rost_tr_preset", "NONE")
        if name in ("", "NONE"):
            return {'CANCELLED'}
        d = preset_dir(context)
        src = os.path.join(d, name + ".json")
        if os.path.exists(src):
            dd = os.path.join(d, "_deleted")
            os.makedirs(dd, exist_ok=True)
            os.replace(src, os.path.join(dd, f"{name}_{time.strftime('%Y%m%d_%H%M%S')}.json"))
        items = _items(None, context)
        _set_enum(context, items[0][0])
        self.report({'INFO'}, f"Preset \"{name}\" moved to _deleted")
        return {'FINISHED'}


class ROSTTR_OT_preset_folder(bpy.types.Operator):
    """Open the Text Reveal presets folder"""
    bl_idname = "rost_tr.preset_folder"
    bl_label = "Open Text Reveal Presets Folder"

    def execute(self, context):
        d = preset_dir(context)
        os.makedirs(d, exist_ok=True)
        try:
            os.startfile(d)
        except Exception:
            bpy.ops.wm.path_open(filepath=d)
        return {'FINISHED'}


# ------------------------------------------------------------------ panel
class ROSTTR_PT_panel(bpy.types.Panel):
    bl_idname = "ROSTTR_PT_panel"
    bl_label = "Text Reveal Presets"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Rost Tools"

    def draw(self, context):
        L = self.layout
        L.operator("rost_tr.add", icon='ADD')
        md = tr_mod(context.active_object)
        if md is None:
            L.label(text="Select an object with a Text Reveal modifier", icon='INFO')
            r = L.row(align=True)
            r.prop(context.scene, "rost_tr_preset", text="", icon='PRESET')
            r.operator("rost_tr.preset_folder", text="", icon='FILE_FOLDER')
            return
        L.label(text="Modifier: " + md.name, icon='MODIFIER')
        for s in md.node_group.interface.items_tree:
            if s.item_type == 'SOCKET' and s.in_out == 'INPUT' and s.name == "Reflection":
                L.prop(getattr(md.properties.inputs, s.identifier), "value", text="Reflection", slider=True)
        r = L.row(align=True)
        r.prop(context.scene, "rost_tr_preset", text="", icon='PRESET')
        for idn, ic in (("rost_tr.preset_apply", 'IMPORT'), ("rost_tr.preset_save", 'ADD'),
                        ("rost_tr.preset_delete", 'TRASH'), ("rost_tr.preset_folder", 'FILE_FOLDER')):
            r.operator(idn, text="", icon=ic)
        n = len(targets(context, True))
        if n > 1:
            L.label(text=f"Applies to {n} selected objects", icon='INFO')


CLASSES = (ROSTTR_OT_add, ROSTTR_OT_preset_save, ROSTTR_OT_preset_apply, ROSTTR_OT_preset_delete, ROSTTR_OT_preset_folder,
           ROSTTR_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.rost_tr_preset = EnumProperty(name="Text Reveal Preset", items=_items, update=_update)


def unregister():
    try:
        del bpy.types.Scene.rost_tr_preset
    except Exception:
        pass
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
