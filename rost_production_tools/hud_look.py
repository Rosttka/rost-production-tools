# Rost HUD Look presets (built into Rost Production Tools)
# One preset system for every HUD element: Callout, Measure (Angle, Diameter, Thickness), FUI.
# RULES (keep them when editing):
#  1. A preset is ONLY the look and the number of elements. Animation (Timing, Animation, frames, durations, motion,
#     keyframes), texts, measured values, handles and orientation are never written to a preset and never read from it,
#     even if an old preset file contains them.
#  2. Save reads and Apply writes only what is selected. Nothing falls back to "the last used" element.
#  3. Nothing here replaces node groups: only "Update HUD from Library" does that.
import bpy
import os
import re
import sys
import json
import time
from bpy.props import StringProperty, EnumProperty

TAG = "rost_preset"                       # object custom property: the preset the element was made with
ELEMENT_GROUPS = ("GN_HUD_Diameter", "GN_HUD_Angle", "GN_HUD_Thickness",
                  "GN_HUD_TickScale", "GN_HUD_Brackets", "GN_HUD_Counter", "GN_HUD_Bars")
# subpanels of the node groups that are not the look
SKIP_PANELS = {"Animation", "Text Animation", "Motion", "Style", "Handles"}
SKIP_NAMES = {
    "Timing", "Animation", "Use Style", "HUD Style",
    "Count Up", "Animate Fill", "Speed", "Mode", "Value", "From", "To", "Start Value", "Step Value", "Pointer Value",
    "Diameter (mm)", "Angle", "Use Points", "Custom Text", "Offset (mm)", "Flip Side", "Flip Text",
    "Text Rotation", "Mirror Text X", "Mirror Text Y", "Mirror Text Z", "Face Camera", "Faces Camera",
    "Align to Camera", "Manual Connector", "Connector Angle", "Enable", "Depth (mm)",
}
SKIP_IN_PANEL = {"Measure": {"Thickness (mm)"}}
KEEP_POINTERS = {"Instance Object", "Instance Collection"}
_pick_cache = []


def _A():
    return sys.modules[__package__]


def is_look(it):
    """True if this group input belongs to the look (goes into presets)."""
    par = getattr(it, "parent", None)
    pn = par.name if par is not None else ""
    if pn in SKIP_PANELS or it.name in SKIP_NAMES or it.name in SKIP_IN_PANEL.get(pn, ()):
        return False
    if it.socket_type == 'NodeSocketString':
        return False
    if it.socket_type in ('NodeSocketObject', 'NodeSocketCollection'):
        return it.name in KEEP_POINTERS
    return True


# ------------------------------------------------------------------ what is selected
def elem_mod(ob):
    A = _A()
    for m in getattr(ob, "modifiers", ()):
        if m.type == 'NODES' and m.node_group and A._hud_base(m.node_group.name) in ELEMENT_GROUPS:
            return m
    return None


def kind_of(ob):
    """CALLOUT, the group name of a Measure / FUI element, or None."""
    if ob is None or ob.type != 'MESH':
        return None
    if _A().hud_is_callout(ob):
        return "CALLOUT"
    m = elem_mod(ob)
    return _A()._hud_base(m.node_group.name) if m is not None else None


def resolve(context, ob):
    """The HUD element of an object: the element itself, or the one its Root / Label / handle empty belongs to."""
    if ob is None:
        return None
    if kind_of(ob):
        return ob
    if ob.type != 'EMPTY':
        return None
    A = _A()
    kids = [c for c in ob.children if kind_of(c)]
    if len(kids) == 1:
        return kids[0]
    if kids:
        return None
    pool = list(ob.parent.children) if ob.parent is not None else []
    for src in (pool, context.scene.objects):
        for o in src:
            if not kind_of(o):
                continue
            for m in o.modifiers:
                if m.type != 'NODES' or not m.node_group:
                    continue
                for it in A._hud_inputs(m.node_group):
                    if it.socket_type == 'NodeSocketObject' and A._hud_get(m, it.identifier) == ob:
                        return o
    return None


def active_elem(context):
    return resolve(context, context.active_object)


def targets(context):
    """Selected elements of the same kind as the active one (selected empties count for their element)."""
    act = active_elem(context)
    if act is None:
        return []
    k = kind_of(act)
    out = []
    for o in context.selected_objects:
        r = resolve(context, o)
        if r is not None and r not in out and kind_of(r) == k:
            out.append(r)
    return out or [act]


def selected_elems(context):
    out = []
    for o in context.selected_objects:
        r = resolve(context, o)
        if r is not None and r not in out:
            out.append(r)
    if not out:
        r = active_elem(context)
        if r is not None:
            out.append(r)
    return out


# ------------------------------------------------------------------ files
def preset_dir(context, kind):
    A = _A()
    if kind == "CALLOUT":
        return A.hud_presets_dir(context)
    return os.path.join(A.hud_preset_std_dir(context, "ELEMENT"), kind.replace("GN_HUD_", ""))


def preset_names(context, kind):
    d = preset_dir(context, kind)
    if not os.path.isdir(d):
        return []
    return sorted((f[:-5] for f in os.listdir(d) if f.lower().endswith(".json")), key=str.lower)


def _prop(kind):
    return "hud_look_" + kind.replace("GN_HUD_", "").lower()


def current(context, kind):
    return getattr(context.scene, _prop(kind), "")


# ------------------------------------------------------------------ save
def capture(ob, name):
    A = _A()
    kind = kind_of(ob)
    data = {"version": 2, "kind": kind, "name": name, "blender": bpy.app.version_string, "modifiers": []}
    mods = [m for m in ob.modifiers if A.hud_kind(m)] if kind == "CALLOUT" else [elem_mod(ob)]
    for m in mods:
        e = {"name": m.name, "group": A._hud_base(m.node_group.name), "show_viewport": m.show_viewport,
             "show_render": m.show_render, "inputs": {}}
        for it in A._hud_inputs(m.node_group):
            s = A._hud_sock(m, it.identifier) if is_look(it) else None
            if s is None:
                continue
            v = s.value
            x = {"type": it.socket_type, "value": A._hud_ser(v)}
            if isinstance(v, bpy.types.VectorFont) and v.filepath and v.filepath != "<builtin>":
                x["filepath"] = v.filepath
            e["inputs"][it.name] = x
        data["modifiers"].append(e)
    return data


# ------------------------------------------------------------------ keyframes of a modifier
def _prefix(name):
    return 'modifiers["%s"]' % bpy.utils.escape_identifier(name)


def _bags(ob):
    ad = ob.animation_data
    if ad is None or ad.action is None:
        return []
    out = []
    for lay in ad.action.layers:
        for st in lay.strips:
            for cb in getattr(st, "channelbags", ()):
                if cb.slot_handle == ad.action_slot_handle:
                    out.append(cb)
    return out


def _own_action(ob):
    """Before adding / removing curves: the action must not be shared with another object."""
    ad = ob.animation_data
    if ad is None or ad.action is None or ad.action.users - int(ad.action.use_fake_user) <= 1:
        return
    ident = ad.action_slot.identifier if ad.action_slot else None
    ad.action = ad.action.copy()
    for s in ad.action.slots:
        if s.identifier == ident:
            ad.action_slot = s


def _drop_anim(ob, name):
    pre = _prefix(name)
    if any(fc.data_path.startswith(pre) for cb in _bags(ob) for fc in cb.fcurves):
        _own_action(ob)
    for cb in _bags(ob):
        for fc in [f for f in cb.fcurves if f.data_path.startswith(pre)]:
            cb.fcurves.remove(fc)
    if ob.animation_data is not None:
        for fc in [f for f in ob.animation_data.drivers if f.data_path.startswith(pre)]:
            ob.animation_data.drivers.remove(fc)


def _copy_anim(ob, src, dst):
    """The new ring appears together with the ring it was added after: same timing values, same keys."""
    A = _A()
    ids = {it.identifier for it in A._hud_inputs(src.node_group) if not is_look(it)}
    pre, new = _prefix(src.name), _prefix(dst.name)

    def mine(fc):
        mt = re.search(r"Socket_\d+", fc.data_path[len(pre):]) if fc.data_path.startswith(pre) else None
        return mt is not None and mt.group(0) in ids
    if not any(mine(fc) for cb in _bags(ob) for fc in cb.fcurves):
        return
    _own_action(ob)
    for cb in _bags(ob):
        for fc in [f for f in cb.fcurves if mine(f)]:
            n = cb.fcurves.new(new + fc.data_path[len(pre):], index=fc.array_index)
            n.extrapolation = fc.extrapolation
            n.keyframe_points.add(len(fc.keyframe_points))
            for a, b in zip(fc.keyframe_points, n.keyframe_points):
                b.co = a.co
                b.interpolation, b.easing = a.interpolation, a.easing
                b.handle_left_type, b.handle_right_type = a.handle_left_type, a.handle_right_type
                b.handle_left, b.handle_right = a.handle_left, a.handle_right
            n.update()


# ------------------------------------------------------------------ apply
def _value(context, info, miss):
    A = _A()
    v = info.get("value")
    if not (isinstance(v, dict) and "__id__" in v):
        return True, v
    kind, name = v.get("__id__"), v.get("name")
    if kind == "Material":
        r = A._sty_find_material(context, name)
    elif kind == "VectorFont":
        r = A._sty_find_font(name, info.get("filepath"))
    else:
        coll = getattr(bpy.data, A.HUD_ID_COLLS.get(info.get("type"), ""), None)
        r = coll.get(name) if coll is not None else None
    if r is None and name not in miss:
        miss.append(name)
    return r is not None, r


def _write(context, m, e, miss):
    A = _A()
    for it in A._hud_inputs(m.node_group):
        info = e["inputs"].get(it.name) if is_look(it) else None
        if info is None:
            continue
        ok, v = _value(context, info, miss)
        if ok:
            A._hud_set(m, it.identifier, v)
    if A.hud_kind(m):
        m.show_viewport = e.get("show_viewport", True)
        m.show_render = e.get("show_render", True)


def _new_mod(ob, name, group, after, src=None):
    A = _A()
    m = ob.modifiers.new(name, 'NODES')
    m.node_group = group
    if src is not None:
        for it in A._hud_inputs(group):
            A._hud_set(m, it.identifier, A._hud_get(src, it.identifier))
        _copy_anim(ob, src, m)
    ob.modifiers.move(len(ob.modifiers) - 1, after)
    return ob.modifiers[after]


def apply_look(context, ob, data):
    """Write the look into the element in place: modifiers, their timing and their keys stay. Returns what was not found."""
    A = _A()
    miss = []
    own_values(ob)
    by = {}
    for e in data.get("modifiers", []):
        by.setdefault(A._hud_base(e["group"]), []).append(e)
    if kind_of(ob) != "CALLOUT":
        m = elem_mod(ob)
        es = by.get(A._hud_base(m.node_group.name))
        if es:
            _write(context, m, es[0], miss)
    else:
        def mods(g):
            return [m for m in ob.modifiers if A.hud_kind(m) == g]
        ring = bpy.data.node_groups.get(A.HUD_RING)
        want = by.get(A.HUD_RING, [])
        for m in mods(A.HUD_RING)[len(want):]:
            _drop_anim(ob, m.name)
            ob.modifiers.remove(m)
        while len(mods(A.HUD_RING)) < len(want) and ring is not None:
            have = mods(A.HUD_RING)
            last = have[-1] if have else None
            pos = list(ob.modifiers).index(last) + 1 if last else 0
            _new_mod(ob, want[len(have)]["name"], ring, pos, last)
        for g in (A.HUD_RING, A.HUD_LABEL, A.HUD_SETTINGS):
            for m, e in zip(mods(g), by.get(g, [])):
                _write(context, m, e, miss)
        A.hud_timing_ensure()
        A.hud_refresh_callout(ob)
    ob[TAG] = data.get("name", "")
    ob.update_tag()
    return miss


def load(context, kind, name):
    p = os.path.join(preset_dir(context, kind), name + ".json")
    if not name or not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = name
    return data


def tagged(context, kind, name):
    return [o for o in context.scene.objects if name and o.get(TAG) == name and kind_of(o) == kind]


# ------------------------------------------------------------------ old scenes: HUD Style -> own values
def _connected(ob):
    A = _A()
    out = []
    for m in getattr(ob, "modifiers", ()):
        if m.type == 'NODES' and m.node_group:
            ids = A._hud_ids(m.node_group)
            if "Use Style" in ids and "HUD Style" in ids and _A()._hud_get(m, ids["HUD Style"]) is not None:
                out.append((m, ids))
    return out


def own_values(ob):
    """Old HUD Style scenes: write the values the style was substituting into the element itself and disconnect it.
    The picture does not change. Returns the number of modifiers converted."""
    A = _A()
    n = 0
    for m, ids in _connected(ob):
        st = A._hud_get(m, ids["HUD Style"])
        sm = A.sty_mod(st)
        if sm is not None and A._hud_get(m, ids["Use Style"]):
            sids = A._hud_ids(sm.node_group)
            for nm, (attr, mult) in A.sty_links(m.node_group).items():
                key = A.STY_ATTR_INPUT.get(attr)
                if key not in sids or nm not in ids:
                    continue
                v = A._hud_get(sm, sids[key])
                if v is None:
                    continue
                A._hud_set(m, ids[nm], A._hud_get(m, ids[nm]) * v if mult else v)
        A._hud_set(m, ids["Use Style"], False)
        A._hud_set(m, ids["HUD Style"], None)
        n += 1
    if n:
        ob.update_tag()
    return n


class HUD_OT_style_to_own(bpy.types.Operator):
    """This scene was made with the old HUD Style. Write its values into the elements themselves and disconnect it (the picture stays the same)"""
    bl_idname = "hud.style_to_own"
    bl_label = "Convert old HUD Style"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = sum(own_values(o) for o in context.scene.objects if o.library is None)
        self.report({'INFO'}, f"HUD Style converted to own values: modifiers {n}")
        return {'FINISHED'}


# ------------------------------------------------------------------ operators
def _pick_items(self, context):
    a = active_elem(context)
    names = preset_names(context, kind_of(a)) if a is not None else []
    _pick_cache[:] = [(n, n, "") for n in names] or [("NONE", "no presets yet", "")]
    return _pick_cache


class _Look:
    @classmethod
    def poll(cls, context):
        return active_elem(context) is not None


class HUD_OT_look_pick(_Look, bpy.types.Operator):
    """Choose a preset (nothing changes until Apply)"""
    bl_idname = "hud.look_pick"
    bl_label = "Choose Preset"
    bl_options = {'INTERNAL'}
    name: EnumProperty(name="Preset", items=_pick_items)

    def execute(self, context):
        if self.name != "NONE":
            setattr(context.scene, _prop(kind_of(active_elem(context))), self.name)
        return {'FINISHED'}


class HUD_OT_look_save(_Look, bpy.types.Operator):
    """Save the look of the active element as a preset (no animation, no text)"""
    bl_idname = "hud.look_save"
    bl_label = "Save Preset"

    preset_name: StringProperty(name="Name", default="My Preset")

    def invoke(self, context, event):
        a = active_elem(context)
        self.preset_name = a.get(TAG) or current(context, kind_of(a)) or "My Preset"
        return context.window_manager.invoke_props_dialog(self)

    def _clean(self):
        return re.sub(r'[\\/:*?"<>|]', "_", self.preset_name).strip()

    def draw(self, context):
        a = active_elem(context)
        if a is None:
            return
        self.layout.label(text="From: " + a.name, icon='EXPORT')
        self.layout.prop(self, "preset_name")
        if self._clean() in preset_names(context, kind_of(a)):
            self.layout.label(text="This preset exists and will be overwritten", icon='ERROR')

    def execute(self, context):
        a, name = active_elem(context), self._clean()
        if a is None or not name:
            return {'CANCELLED'}
        k = kind_of(a)
        d = preset_dir(context, k)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(capture(a, name), f, ensure_ascii=False, indent=2)
        a[TAG] = name
        setattr(context.scene, _prop(k), name)
        self.report({'INFO'}, f"{a.name} -> preset \"{name}\"")
        return {'FINISHED'}


class HUD_OT_look_apply(_Look, bpy.types.Operator):
    """Give the look of the preset to the selected elements (animation, text and position stay)"""
    bl_idname = "hud.look_apply"
    bl_label = "Apply"
    bl_options = {'REGISTER', 'UNDO'}
    scope: EnumProperty(items=[("SELECTED", "Selected", ""), ("PRESET", "All with this preset", "")], default="SELECTED")

    @classmethod
    def description(cls, context, props):
        if props.scope == "PRESET":
            return "Update every element of the scene that uses this preset (animation, text and position stay)"
        return cls.__doc__

    def execute(self, context):
        k = kind_of(active_elem(context))
        name = current(context, k)
        data = load(context, k, name)
        if data is None:
            self.report({'WARNING'}, "Choose a preset first")
            return {'CANCELLED'}
        objs = targets(context) if self.scope == "SELECTED" else tagged(context, k, name)
        if k == "CALLOUT":
            _A().hud_ensure_groups(context)
        miss = []
        for o in objs:
            for x in apply_look(context, o, data):
                if x not in miss:
                    miss.append(x)
        msg = f"Preset \"{name}\" -> {', '.join(o.name for o in objs[:4])}{' ...' if len(objs) > 4 else ''} ({len(objs)})"
        if miss:
            msg += ". Not found: " + ", ".join(miss)
        self.report({'WARNING'} if miss else {'INFO'}, msg)
        return {'FINISHED'}


class HUD_OT_look_delete(_Look, bpy.types.Operator):
    """Remove the chosen preset (the file is moved to the _deleted subfolder)"""
    bl_idname = "hud.look_delete"
    bl_label = "Delete Preset"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        k = kind_of(active_elem(context))
        name, d = current(context, k), preset_dir(context, k)
        src = os.path.join(d, name + ".json")
        if not name or not os.path.exists(src):
            return {'CANCELLED'}
        dd = os.path.join(d, "_deleted")
        os.makedirs(dd, exist_ok=True)
        os.replace(src, os.path.join(dd, f"{name}_{time.strftime('%Y%m%d_%H%M%S')}.json"))
        setattr(context.scene, _prop(k), "")
        self.report({'INFO'}, f"Preset \"{name}\" moved to _deleted")
        return {'FINISHED'}


class HUD_OT_look_folder(_Look, bpy.types.Operator):
    """Open the presets folder of this element type"""
    bl_idname = "hud.look_folder"
    bl_label = "Open Presets Folder"

    def execute(self, context):
        d = preset_dir(context, kind_of(active_elem(context)))
        os.makedirs(d, exist_ok=True)
        bpy.ops.wm.path_open(filepath=d)
        return {'FINISHED'}


# ------------------------------------------------------------------ panel parts
def draw_presets(layout, context, want=None):
    """The preset box. want: the kinds this panel is about (None = any)."""
    box = layout.box()
    a = active_elem(context)
    k = kind_of(a)
    if a is None or (want is not None and k not in want):
        box.label(text="Presets: select an element", icon='PRESET')
        return
    box.label(text="Preset (look only): " + a.name, icon='PRESET')
    name = current(context, k)
    r = box.row(align=True)
    r.operator_menu_enum("hud.look_pick", "name", text=name or "Choose preset")
    r.operator("hud.look_folder", text="", icon='FILE_FOLDER')
    r.operator("hud.look_delete", text="", icon='TRASH')
    r = box.row(align=True)
    r.scale_y = 1.2
    r.operator("hud.look_apply", text=f"Apply ({len(targets(context))})", icon='IMPORT').scope = "SELECTED"
    r.operator("hud.look_save", text="Save", icon='EXPORT')
    n = len(tagged(context, k, name))
    r = box.row()
    r.enabled = n > 0
    r.operator("hud.look_apply", text=f"Apply to All with this preset ({n})", icon='FILE_REFRESH').scope = "PRESET"


def draw_look(layout, context, ob):
    """The main look values of the element, one collapsible block per modifier."""
    A = _A()
    if _connected(ob):
        b = layout.box()
        b.alert = True
        b.label(text="Old HUD Style overrides these values", icon='ERROR')
        b.operator("hud.style_to_own", icon='UNLINKED')
    push = {t for tg in A.STY_PUSH.values() for t in tg}
    for m in ob.modifiers:
        if m.type != 'NODES' or not m.node_group:
            continue
        links = A.sty_links(m.node_group)
        rows = [it for it in A._hud_inputs(m.node_group)
                if it.name in links or it.name in push or it.name in A.STY_ALWAYS_OWN]
        if not rows:
            continue
        mh, mb = layout.panel(f"rost_look_{ob.name}_{m.name}", default_closed=len(links) < 3)
        mh.label(text=m.name.replace("GN_HUD_", ""))
        if mb is None:
            continue
        col = mb.column(align=True)
        for it in rows:
            s = A._hud_sock(m, it.identifier)
            if s is not None:
                col.prop(s, "value", text=it.name.replace(" (mm)", ""))


CLASSES = (HUD_OT_style_to_own, HUD_OT_look_pick, HUD_OT_look_save, HUD_OT_look_apply, HUD_OT_look_delete,
           HUD_OT_look_folder)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    for k in ("CALLOUT",) + ELEMENT_GROUPS:
        setattr(bpy.types.Scene, _prop(k), StringProperty(name="Preset"))


def unregister():
    for k in ("CALLOUT",) + ELEMENT_GROUPS:
        if hasattr(bpy.types.Scene, _prop(k)):
            delattr(bpy.types.Scene, _prop(k))
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
