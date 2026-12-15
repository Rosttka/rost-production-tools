# Rost Glass Reveal 2 (вбудовано в Rost Production Tools)
# Перехід між "справжніми" матеріалами та альтернативним виглядом (скло / колір / будь-який матеріал) + повна прозорість.
# Недеструктивно: оригінальні об'єкти, меші й матеріали НЕ змінюються. Будуються копії об'єктів (спільна геометрія,
# власні копії матеріалів, слід за оригіналом через Copy Transforms). Єдина зміна на оригіналах: hide_render + прихований
# у в'юпорті (стан запам'ятовується; Remove відновлює). Працює з library override.
# Кілька груп на сцену, кожна зі своїм контролером і таймінгом.
# Контролер (Empty) має 2 канали: visible (0 = невидимий, 1 = видимий) і natural (0 = альтернатива, 1 = справжні матеріали).
# Workbench: колір і альфа драйверами на diffuse_color. Cycles/Eevee: вузли в копії матеріалу
#   out = Mix(visible; Transparent, Mix(natural; Alt, Original)).
import bpy
import json
from bpy.props import (BoolProperty, StringProperty, FloatProperty, IntProperty, EnumProperty,
                       PointerProperty, FloatVectorProperty, CollectionProperty)

PFX = "GR_"
TAG = "gr_build"      # стара схема (reveal/solid), лише для видалення старих збірок
TAG2 = "gr2_build"    # нова схема (групи)
MIN_TRANSPARENT_BOUNCES = 64

SCENARIOS = (
    ('GLASS_APPEAR_REAL', "Appear as glass → real", "Скло з'являється, потім переходить у справжні матеріали"),
    ('REAL_GLASS_VANISH', "Real → glass → vanish", "Справжній вигляд → скло → повна прозорість"),
    ('REAL_TO_ALT', "Real → alternative", "Справжній вигляд переходить в альтернативний"),
    ('ALT_TO_REAL', "Alternative → real", "Альтернативний вигляд переходить у справжній"),
    ('FADE_IN', "Fade in (real)", "Об'єкт плавно з'являється зі справжніми матеріалами"),
    ('FADE_OUT', "Fade out (real)", "Об'єкт зі справжніми матеріалами плавно зникає"),
)


# ------------------------------------------------------------------ live switch of the alternative look
_BUSY = [False]


def _redraw_all():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                a.tag_redraw()
    except Exception:
        pass


def _rebuild_alt(sc, group):
    """Перебудовує альтернативний вигляд у матеріалах існуючої групи (після зміни Alternative / Material)."""
    ctrl = group.obj
    cfg = group.cfg
    if not ctrl:
        return
    n_done = 0
    try:
        if cfg.alt_mode == 'CUSTOM' and cfg.alt_material:
            dc = cfg.alt_material.diffuse_color
            ctrl["alt_color"] = [float(dc[0]), float(dc[1]), float(dc[2])]
            ctrl["vp_alpha"] = float(dc[3])
        for m in [m for m in bpy.data.materials if m.get(TAG2) == group.gid]:
            nt = m.node_tree
            if nt is None:
                continue
            mn = nt.nodes.get("GR_MixNatural")
            if mn is None:
                continue
            if nt.animation_data:
                for fc in list(nt.animation_data.drivers):
                    if fc.data_path.startswith('nodes["GR_Alt') or fc.data_path.startswith('nodes["GRalt_'):
                        nt.animation_data.drivers.remove(fc)
            for n in [n for n in nt.nodes if n.name.startswith("GR_Alt") or n.name.startswith("GRalt_")]:
                nt.nodes.remove(n)
            alt = _alt_shader(m, ctrl, cfg, (mn.location[0] - 1400, mn.location[1] - 1100))
            for l in list(mn.inputs[1].links):
                nt.links.remove(l)
            nt.links.new(alt, mn.inputs[1])
            nt.update_tag()
            m.update_tag()
            n_done += 1
        ctrl.update_tag()
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
        sc.frame_set(sc.frame_current)
        group.status = "Alternative: %s (%d mat.)" % (cfg.alt_mode, n_done)
    except Exception as e:
        group.status = "Alternative ERROR: %s" % e
    _redraw_all()


def _on_alt_change(self, context):
    if _BUSY[0]:
        return
    sc = context.scene
    for g in sc.rost_gr.groups:
        if g.cfg.as_pointer() == self.as_pointer():
            _rebuild_alt(sc, g)
            return


# ------------------------------------------------------------------ settings
class ROSTGR_Setup(bpy.types.PropertyGroup):
    source: PointerProperty(type=bpy.types.Collection, name="Source",
                            description="Колекція об'єктів. Порожньо = виділені об'єкти")
    alt_mode: EnumProperty(name="Alternative", items=(
        ('THIN', "Thin glass", "Тонке скло: Transparent + відблиск за Fresnel. Швидке, без заломлення"),
        ('GLASS', "Glass", "Справжнє скло (Glass BSDF із заломленням). Для багатьох вкладених деталей важке"),
        ('COLOR', "Solid color", "Суцільний колір (Principled)"),
        ('CUSTOM', "Custom material", "Будь-який ваш матеріал (його вузли копіюються в копії)")), default='THIN',
        update=_on_alt_change)
    alt_material: PointerProperty(type=bpy.types.Material, name="Material", update=_on_alt_change)
    alt_alpha: FloatProperty(name="Opacity", default=1.0, min=0.0, max=1.0,
                             description="Непрозорість альтернативного вигляду в Cycles/Eevee (1 = повний ефект скла чи кольору)")
    vp_alpha: FloatProperty(name="Viewport Alpha", default=0.15, min=0.0, max=1.0,
                            description="Прозорість у Workbench (для Custom береться з Viewport Display матеріалу)")
    alt_color: FloatVectorProperty(name="Color", subtype='COLOR', size=3, default=(0.6, 0.82, 0.95), min=0.0, max=1.0)
    # канал Visible: 0 = невидимий, 1 = видимий
    v_use: BoolProperty(name="Visible", default=True, description="Ключувати канал Visible (інакше константа з поля From)")
    v_start: IntProperty(name="Start", default=90)
    v_len: IntProperty(name="Len", default=20, min=1)
    v_from: FloatProperty(name="From", default=0.0, min=0.0, max=1.0)
    v_to: FloatProperty(name="To", default=1.0, min=0.0, max=1.0)
    # канал Natural: 0 = альтернатива, 1 = справжні матеріали
    n_use: BoolProperty(name="Natural", default=True, description="Ключувати канал Natural (інакше константа з поля From)")
    n_start: IntProperty(name="Start", default=220)
    n_len: IntProperty(name="Len", default=30, min=1)
    n_from: FloatProperty(name="From", default=0.0, min=0.0, max=1.0)
    n_to: FloatProperty(name="To", default=1.0, min=0.0, max=1.0)


class ROSTGR_Group(bpy.types.PropertyGroup):
    gid: StringProperty()
    obj: PointerProperty(type=bpy.types.Object)
    cfg: PointerProperty(type=ROSTGR_Setup)
    status: StringProperty()


class ROSTGR_Settings(bpy.types.PropertyGroup):
    new: PointerProperty(type=ROSTGR_Setup)
    groups: CollectionProperty(type=ROSTGR_Group)
    active: IntProperty(default=0)
    hide_originals: BoolProperty(name="Hide originals", default=True,
                                 description="Сховати оригінали в рендері й в'юпорті (копії їх замінюють). Remove відновлює")
    show_new: BoolProperty(name="New group", default=True)
    ctrl: StringProperty()   # стара схема (до груп): лише для видалення


# ------------------------------------------------------------------ helpers
def _active_group(sc):
    st = sc.rost_gr
    if 0 <= st.active < len(st.groups):
        return st.groups[st.active]
    return None


def _gather(ctx, cfg):
    objs = list(cfg.source.all_objects) if cfg.source else list(ctx.selected_objects)
    ok, skipped, busy = [], 0, 0
    for o in objs:
        if o.get(TAG) or o.get(TAG2):
            continue
        if o.get("gr2_owner"):
            busy += 1
            continue
        if o.type == 'MESH':
            ok.append(o)
        else:
            skipped += 1
    return ok, skipped, busy


def _set_prop(ctrl, name, val, mn, mx, desc):
    ctrl[name] = val
    ctrl.id_properties_ui(name).update(min=mn, max=mx, soft_min=mn, soft_max=mx, description=desc)


def _key_timing(ctrl, cfg):
    if ctrl.animation_data:
        ctrl.animation_data_clear()
    for prop, use, f0, ln, a, b in (
            ("visible", cfg.v_use, cfg.v_start, cfg.v_len, cfg.v_from, cfg.v_to),
            ("natural", cfg.n_use, cfg.n_start, cfg.n_len, cfg.n_from, cfg.n_to)):
        if use:
            ctrl[prop] = float(a)
            ctrl.keyframe_insert('["%s"]' % prop, frame=f0)
            ctrl[prop] = float(b)
            ctrl.keyframe_insert('["%s"]' % prop, frame=f0 + ln)
        else:
            ctrl[prop] = float(a)
    ctrl.update_tag()


def apply_scenario(cfg, scenario, f0):
    def ch(p, use, start, ln, a, b):
        setattr(cfg, p + "_use", use)
        setattr(cfg, p + "_start", start)
        setattr(cfg, p + "_len", ln)
        setattr(cfg, p + "_from", a)
        setattr(cfg, p + "_to", b)
    if scenario == 'GLASS_APPEAR_REAL':
        ch("v", True, f0, 20, 0.0, 1.0)
        ch("n", True, f0 + 130, 30, 0.0, 1.0)
    elif scenario == 'REAL_GLASS_VANISH':
        ch("n", True, f0, 30, 1.0, 0.0)
        ch("v", True, f0 + 70, 30, 1.0, 0.0)
    elif scenario == 'REAL_TO_ALT':
        ch("n", True, f0, 30, 1.0, 0.0)
        ch("v", False, f0, 20, 1.0, 1.0)
    elif scenario == 'ALT_TO_REAL':
        ch("n", True, f0, 30, 0.0, 1.0)
        ch("v", False, f0, 20, 1.0, 1.0)
    elif scenario == 'FADE_IN':
        ch("v", True, f0, 20, 0.0, 1.0)
        ch("n", False, f0, 30, 1.0, 1.0)
    elif scenario == 'FADE_OUT':
        ch("v", True, f0, 20, 1.0, 0.0)
        ch("n", False, f0, 30, 1.0, 1.0)


def _var(d, nm, ctrl, path):
    v = d.variables.new()
    v.name = nm
    v.type = 'SINGLE_PROP'
    v.targets[0].id = ctrl
    v.targets[0].data_path = path


def _drive(idb, path, idx, ctrl, expr, vars_):
    """Драйвер на властивість ID (матеріал або node_tree). vars_ = [(ім'я, шлях на контролері)]."""
    fc = idb.driver_add(path) if idx < 0 else idb.driver_add(path, idx)
    d = fc.driver
    d.type = 'SCRIPTED'
    for nm, p in vars_:
        _var(d, nm, ctrl, p)
    d.expression = expr
    return fc


# ------------------------------------------------------------------ node building
_SKIP_PROPS = {"name", "label", "location", "width", "height", "dimensions", "inputs", "outputs", "internal_links",
               "parent", "select", "type", "rna_type", "bl_idname", "bl_label", "bl_description", "bl_icon",
               "bl_static_type", "bl_width_default", "bl_width_min", "bl_width_max", "bl_height_default",
               "bl_height_min", "bl_height_max", "show_options", "show_preview", "show_texture", "hide", "mute",
               "color", "use_custom_color", "is_active_output"}


def _copy_nodes(src_nt, dst_nt, offset):
    """Копіює вузли шейдера (без Output) з одного дерева в інше. Повертає вихідний сокет, що йшов у Surface."""
    mapping = {}
    outs = [n for n in src_nt.nodes if n.bl_idname == 'ShaderNodeOutputMaterial']
    out = None
    for n in outs:
        if getattr(n, "is_active_output", False):
            out = n
    if out is None and outs:
        out = outs[0]
    for n in src_nt.nodes:
        if n.bl_idname in ('ShaderNodeOutputMaterial', 'NodeFrame'):
            continue
        try:
            nn = dst_nt.nodes.new(n.bl_idname)
        except Exception:
            continue
        for p in n.bl_rna.properties:
            if p.identifier in _SKIP_PROPS or p.is_readonly:
                continue
            try:
                setattr(nn, p.identifier, getattr(n, p.identifier))
            except Exception:
                pass
        for i, s in enumerate(n.inputs):
            if i < len(nn.inputs) and hasattr(s, "default_value"):
                try:
                    nn.inputs[i].default_value = s.default_value
                except Exception:
                    pass
        nn.location = (n.location[0] + offset[0], n.location[1] + offset[1])
        nn.name = "GRalt_" + n.name
        mapping[n] = nn
    for l in src_nt.links:
        if l.from_node in mapping and l.to_node in mapping:
            try:
                fi = list(l.from_node.outputs).index(l.from_socket)
                ti = list(l.to_node.inputs).index(l.to_socket)
                dst_nt.links.new(mapping[l.from_node].outputs[fi], mapping[l.to_node].inputs[ti])
            except Exception:
                pass
    if out is not None and out.inputs[0].links:
        l = out.inputs[0].links[0]
        if l.from_node in mapping:
            return mapping[l.from_node].outputs[list(l.from_node.outputs).index(l.from_socket)]
    return None


def _alt_shader(c, ctrl, cfg, loc):
    """Будує альтернативний шейдер у матеріалі c. Повертає вихідний сокет."""
    nt = c.node_tree
    N = nt.nodes
    L = nt.links
    x, y = loc
    mode = cfg.alt_mode
    tint = None
    tint_in = None   # (вузол, ім'я входу) з кольором, що керується з контролера
    if mode == 'CUSTOM' and cfg.alt_material and cfg.alt_material.node_tree:
        sock = _copy_nodes(cfg.alt_material.node_tree, nt, (x - 200, y - 700))
        if sock is not None:
            return sock
        mode = 'THIN'   # у матеріалі нема шейдера на виході
    if mode == 'GLASS':
        g = N.new('ShaderNodeBsdfGlass')
        g.name = "GR_AltGlass"
        g.location = (x, y)
        g.inputs['IOR'].default_value = 1.45
        g.inputs['Roughness'].default_value = 0.0
        core = g.outputs[0]
        tint_in = (g, 'Color')
    elif mode == 'COLOR':
        p = N.new('ShaderNodeBsdfPrincipled')
        p.name = "GR_AltColor"
        p.location = (x, y)
        p.inputs['Roughness'].default_value = 0.4
        core = p.outputs[0]
        tint_in = (p, 'Base Color')
    else:  # THIN
        t = N.new('ShaderNodeBsdfTransparent')
        t.name = "GR_AltThinT"
        t.location = (x, y)
        g = N.new('ShaderNodeBsdfGlossy')
        g.name = "GR_AltThinG"
        g.location = (x, y - 160)
        g.inputs['Roughness'].default_value = 0.05
        f = N.new('ShaderNodeFresnel')
        f.name = "GR_AltFresnel"
        f.location = (x, y + 160)
        f.inputs['IOR'].default_value = 1.45
        m = N.new('ShaderNodeMixShader')
        m.name = "GR_AltThinMix"
        m.location = (x + 200, y)
        L.new(f.outputs['Fac'], m.inputs[0])
        L.new(t.outputs[0], m.inputs[1])
        L.new(g.outputs[0], m.inputs[2])
        core = m.outputs[0]
        tint_in = (t, 'Color')
    # колір, що керується з контролера
    n, nm = tint_in
    for i in range(3):
        _drive(nt, 'nodes["%s"].inputs["%s"].default_value' % (n.name, nm), i, ctrl, "gc",
               [("gc", '["alt_color"][%d]' % i)])
    # скло не кидає тінь (тіньові промені проходять крізь)
    lp = N.new('ShaderNodeLightPath')
    lp.name = "GR_AltLP"
    lp.location = (x + 200, y + 260)
    tr = N.new('ShaderNodeBsdfTransparent')
    tr.name = "GR_AltShadowT"
    tr.location = (x + 200, y - 260)
    ms = N.new('ShaderNodeMixShader')
    ms.name = "GR_AltShadowMix"
    ms.location = (x + 420, y)
    L.new(lp.outputs['Is Shadow Ray'], ms.inputs[0])
    L.new(core, ms.inputs[1])
    L.new(tr.outputs[0], ms.inputs[2])
    # прозорість альтернативи (керується з контролера): fac = alpha, 0 -> Transparent
    tr2 = N.new('ShaderNodeBsdfTransparent')
    tr2.name = "GR_AltAlphaT"
    tr2.location = (x + 420, y - 200)
    ma = N.new('ShaderNodeMixShader')
    ma.name = "GR_AltAlphaMix"
    ma.location = (x + 640, y)
    L.new(tr2.outputs[0], ma.inputs[1])
    L.new(ms.outputs[0], ma.inputs[2])
    _drive(nt, 'nodes["%s"].inputs[0].default_value' % ma.name, -1, ctrl, "aa", [("aa", '["alt_alpha"]')])
    return ma.outputs[0]


def _build_nodes(c, ctrl, cfg):
    try:
        c.use_nodes = True
    except Exception:
        pass
    nt = c.node_tree
    if nt is None:
        return
    outs = [n for n in nt.nodes if n.bl_idname == 'ShaderNodeOutputMaterial']
    out = None
    for n in outs:
        if getattr(n, "is_active_output", False):
            out = n
    if out is None and outs:
        out = outs[0]
    if out is None:
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        out.is_active_output = True
    ox, oy = out.location
    if out.inputs[0].links:
        orig = out.inputs[0].links[0].from_socket
    else:
        p = nt.nodes.new('ShaderNodeBsdfPrincipled')
        p.name = "GR_OrigFallback"
        p.location = (ox - 300, oy - 200)
        p.inputs['Base Color'].default_value = tuple(c.diffuse_color)
        orig = p.outputs[0]
    alt = _alt_shader(c, ctrl, cfg, (ox - 1200, oy - 1100))
    mn = nt.nodes.new('ShaderNodeMixShader')
    mn.name = "GR_MixNatural"
    mn.location = (ox + 200, oy)
    nt.links.new(alt, mn.inputs[1])
    nt.links.new(orig, mn.inputs[2])
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    tr.name = "GR_Transparent"
    tr.location = (ox + 200, oy - 200)
    mv = nt.nodes.new('ShaderNodeMixShader')
    mv.name = "GR_MixVisible"
    mv.location = (ox + 420, oy)
    nt.links.new(tr.outputs[0], mv.inputs[1])
    nt.links.new(mn.outputs[0], mv.inputs[2])
    nt.links.new(mv.outputs[0], out.inputs[0])
    out.location = (ox + 640, oy)
    _drive(nt, 'nodes["%s"].inputs[0].default_value' % mn.name, -1, ctrl, "n", [("n", '["natural"]')])
    _drive(nt, 'nodes["%s"].inputs[0].default_value' % mv.name, -1, ctrl, "v", [("v", '["visible"]')])


def _make_mat(src, ctrl, cfg, gid):
    """Локальна копія матеріалу з драйверами (Workbench) і вузлами (Cycles/Eevee). Оригінал не чіпаємо."""
    c = src.copy()
    c.name = src.name + "_GR"
    c[TAG2] = gid
    oc = tuple(src.diffuse_color)
    if c.animation_data:
        for fc in list(c.animation_data.drivers):
            if fc.data_path == "diffuse_color":
                c.animation_data.drivers.remove(fc)
    for idx in range(4):
        if idx < 3:
            _drive(c, "diffuse_color", idx, ctrl, "ac + (%.6f - ac) * n" % oc[idx],
                   [("n", '["natural"]'), ("ac", '["alt_color"][%d]' % idx)])
        else:
            _drive(c, "diffuse_color", idx, ctrl, "v * (aa + (%.6f - aa) * n)" % oc[3],
                   [("v", '["visible"]'), ("n", '["natural"]'), ("aa", '["vp_alpha"]')])
    _build_nodes(c, ctrl, cfg)
    return c


def _copy_modifiers(o, n):
    skipped = 0
    for m in o.modifiers:
        if m.type == 'NODES':
            skipped += 1
            continue
        try:
            nm = n.modifiers.new(m.name, m.type)
        except Exception:
            skipped += 1
            continue
        for p in m.bl_rna.properties:
            if p.identifier in ("name", "type", "rna_type") or p.is_readonly:
                continue
            try:
                setattr(nm, p.identifier, getattr(m, p.identifier))
            except Exception:
                pass
    return skipped


def _restore_bounces(sc):
    if "gr2_prev_tb" in sc:
        try:
            sc.cycles.transparent_max_bounces = int(sc["gr2_prev_tb"])
        except Exception:
            pass
        del sc["gr2_prev_tb"]


def _remove_group(sc, group):
    ctrl = group.obj
    gid = group.gid
    states = {}
    if ctrl:
        try:
            states = json.loads(ctrl.get("gr_states", "{}"))
        except Exception:
            states = {}
    for nm, (hr, hv) in states.items():
        o = bpy.data.objects.get(nm)
        if not o:
            continue
        try:
            o.hide_render = bool(hr)
        except Exception:
            pass
        try:
            o.hide_set(bool(hv))
        except Exception:
            pass
        try:
            if o.get("gr2_owner") == gid:
                del o["gr2_owner"]
        except Exception:
            pass
    for o in [o for o in bpy.data.objects if o.get("gr2_owner") == gid]:
        try:
            del o["gr2_owner"]
        except Exception:
            pass
    ctrl_name = ctrl.name if ctrl else None
    n_obj = 0
    for o in [o for o in bpy.data.objects if o.get(TAG2) == gid]:
        if o.name == ctrl_name:
            continue   # контролер теж має тег; видаляємо його окремо, останнім
        bpy.data.objects.remove(o, do_unlink=True)
        n_obj += 1
    for m in [m for m in bpy.data.materials if m.get(TAG2) == gid]:
        bpy.data.materials.remove(m)
    for col in [c for c in bpy.data.collections if c.get(TAG2) == gid]:
        bpy.data.collections.remove(col)
    c = bpy.data.objects.get(ctrl_name) if ctrl_name else None
    if c is not None:
        act = c.animation_data.action if c.animation_data else None
        bpy.data.objects.remove(c, do_unlink=True)
        if act is not None and act.users == 0:
            bpy.data.actions.remove(act)
    return n_obj


def _remove_legacy(sc):
    """Стара збірка (reveal/solid): видалення за тегом gr_build."""
    st = sc.rost_gr
    ctrl = bpy.data.objects.get(st.ctrl) if st.ctrl else None
    states = {}
    gcol = None
    if ctrl:
        try:
            states = json.loads(ctrl.get("gr_states", "{}"))
        except Exception:
            states = {}
        for c in bpy.data.collections:
            if c.get(TAG) and ctrl.name in c.objects:
                gcol = c
    for nm, (hr, hv) in states.items():
        o = bpy.data.objects.get(nm)
        if not o:
            continue
        try:
            o.hide_render = bool(hr)
        except Exception:
            pass
        try:
            o.hide_set(bool(hv))
        except Exception:
            pass
    n_obj = 0
    for o in [o for o in bpy.data.objects if o.get(TAG)]:
        bpy.data.objects.remove(o, do_unlink=True)
        n_obj += 1
    for m in [m for m in bpy.data.materials if m.get(TAG)]:
        bpy.data.materials.remove(m)
    if gcol:
        bpy.data.collections.remove(gcol)
    st.ctrl = ""
    return n_obj


# ------------------------------------------------------------------ operators
class ROSTGR_OT_build(bpy.types.Operator):
    bl_idname = "rost_gr.build"
    bl_label = "Build"
    bl_description = "Створити групу: копії з альтернативним виглядом (оригінали й матеріали не змінюються)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        st = sc.rost_gr
        cfg = st.new
        if cfg.alt_mode == 'CUSTOM' and not cfg.alt_material:
            self.report({'ERROR'}, "Custom: оберіть матеріал")
            return {'CANCELLED'}
        objs, skipped, busy = _gather(context, cfg)
        if not objs:
            self.report({'ERROR'}, "Немає мешів: вкажіть колекцію або виділіть об'єкти (зайняті іншою групою: %d)" % busy)
            return {'CANCELLED'}
        name = cfg.source.name if cfg.source else "Selection"
        ctrl = bpy.data.objects.new(PFX + name + "_Ctrl", None)
        gid = ctrl.name
        gcol = bpy.data.collections.new(PFX + name)
        gcol[TAG2] = gid
        sc.collection.children.link(gcol)
        ctrl[TAG2] = gid
        ctrl.empty_display_type = 'PLAIN_AXES'
        ctrl.empty_display_size = 0.2
        ctrl.hide_render = True
        gcol.objects.link(ctrl)
        alpha = cfg.alt_alpha
        vp_alpha = cfg.vp_alpha
        color = list(cfg.alt_color)
        if cfg.alt_mode == 'CUSTOM' and cfg.alt_material:
            dc = cfg.alt_material.diffuse_color
            color = [dc[0], dc[1], dc[2]]
            vp_alpha = dc[3]
        _set_prop(ctrl, "visible", 0.0, 0.0, 1.0, "0 = невидимий, 1 = видимий")
        _set_prop(ctrl, "natural", 0.0, 0.0, 1.0, "0 = альтернативний вигляд, 1 = справжні матеріали")
        _set_prop(ctrl, "alt_alpha", float(alpha), 0.0, 1.0, "Непрозорість альтернативного вигляду (Cycles/Eevee)")
        _set_prop(ctrl, "vp_alpha", float(vp_alpha), 0.0, 1.0, "Прозорість альтернативного вигляду у Workbench")
        ctrl["alt_color"] = [float(c) for c in color]
        ctrl.id_properties_ui("alt_color").update(subtype='COLOR', min=0.0, max=1.0)

        mats = {}
        default_src = None
        n_mod_skipped = n_no_hide = n_nomat = 0
        states = {}
        for o in objs:
            if len(o.material_slots) == 0:
                n_nomat += 1
                continue
            n = bpy.data.objects.new(o.name + "_GR", o.data)
            n[TAG2] = gid
            gcol.objects.link(n)
            con = n.constraints.new('COPY_TRANSFORMS')
            con.target = o
            con.target_space = 'WORLD'
            con.owner_space = 'WORLD'
            n_mod_skipped += _copy_modifiers(o, n)
            n.hide_select = False
            n.display_type = o.display_type
            for s in n.material_slots:
                src = s.material
                if src is None:
                    if default_src is None:
                        default_src = bpy.data.materials.new("GR_Default")
                        default_src.diffuse_color = (0.8, 0.8, 0.8, 1.0)
                    src = default_src
                key = src.name_full
                if key not in mats:
                    mats[key] = _make_mat(src, ctrl, cfg, gid)
                s.link = 'OBJECT'
                s.material = mats[key]
            try:
                o["gr2_owner"] = gid
            except Exception:
                pass
            if st.hide_originals:
                try:
                    hv = o.hide_get()
                except Exception:
                    hv = False
                states[o.name] = [bool(o.hide_render), bool(hv)]
                try:
                    o.hide_render = True
                except Exception:
                    n_no_hide += 1
                try:
                    o.hide_set(True)
                except Exception:
                    pass
        if default_src is not None:
            bpy.data.materials.remove(default_src)
        ctrl["gr_states"] = json.dumps(states)
        _key_timing(ctrl, cfg)
        # Cycles: багато прозорих шарів потребують запасу
        try:
            cy = sc.cycles
            if cy.transparent_max_bounces < MIN_TRANSPARENT_BOUNCES:
                if "gr2_prev_tb" not in sc:
                    sc["gr2_prev_tb"] = int(cy.transparent_max_bounces)
                cy.transparent_max_bounces = MIN_TRANSPARENT_BOUNCES
        except Exception:
            pass
        g = st.groups.add()
        g.gid = gid
        g.obj = ctrl
        _BUSY[0] = True
        try:
            g.cfg.source = cfg.source
            for p in cfg.bl_rna.properties:
                if p.identifier in ("rna_type", "name", "source"):
                    continue
                try:
                    setattr(g.cfg, p.identifier, getattr(cfg, p.identifier))
                except Exception:
                    pass
        finally:
            _BUSY[0] = False
        st.active = len(st.groups) - 1
        sc.frame_set(sc.frame_current)
        msg = "Копій: %d, матеріалів: %d" % (len(objs) - n_nomat, len(mats))
        if skipped:
            msg += " · не-мешів: %d" % skipped
        if busy:
            msg += " · зайнято іншою групою: %d" % busy
        if n_nomat:
            msg += " · без матеріалів: %d" % n_nomat
        if n_mod_skipped:
            msg += " · модифікаторів не скопійовано: %d" % n_mod_skipped
        if n_no_hide:
            msg += " · оригінали не сховано: %d" % n_no_hide
        g.status = msg
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class ROSTGR_OT_timing(bpy.types.Operator):
    bl_idname = "rost_gr.timing"
    bl_label = "Apply Timing"
    bl_description = "Переставити ключі каналів Visible / Natural за полями (ручні правки кривих перезапишуться)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        g = _active_group(context.scene)
        if not g or not g.obj:
            self.report({'ERROR'}, "Групи немає")
            return {'CANCELLED'}
        _key_timing(g.obj, g.cfg)
        context.scene.frame_set(context.scene.frame_current)
        return {'FINISHED'}


class ROSTGR_OT_scenario(bpy.types.Operator):
    bl_idname = "rost_gr.scenario"
    bl_label = "Scenario"
    bl_description = "Заповнити таймінг каналів за готовим сценарієм (від поточного кадру)"
    bl_options = {'REGISTER', 'UNDO'}
    scenario: EnumProperty(items=SCENARIOS, name="Scenario")
    target: IntProperty(default=-1)   # -1 = нова група, інакше індекс групи

    def execute(self, context):
        st = context.scene.rost_gr
        cfg = st.new if self.target < 0 else st.groups[self.target].cfg
        apply_scenario(cfg, self.scenario, context.scene.frame_current)
        if self.target >= 0 and st.groups[self.target].obj:
            _key_timing(st.groups[self.target].obj, cfg)
            context.scene.frame_set(context.scene.frame_current)
        return {'FINISHED'}


class ROSTGR_OT_remove(bpy.types.Operator):
    bl_idname = "rost_gr.remove"
    bl_label = "Remove"
    bl_description = "Видалити активну групу (копії, їхні матеріали, контролер) і відновити її оригінали"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        st = sc.rost_gr
        g = _active_group(sc)
        if not g:
            return {'CANCELLED'}
        n = _remove_group(sc, g)
        st.groups.remove(st.active)
        st.active = max(0, min(st.active, len(st.groups) - 1))
        if len(st.groups) == 0:
            _restore_bounces(sc)
        self.report({'INFO'}, "Видалено копій: %d, оригінали відновлено" % n)
        return {'FINISHED'}


class ROSTGR_OT_remove_legacy(bpy.types.Operator):
    bl_idname = "rost_gr.remove_legacy"
    bl_label = "Remove old build"
    bl_description = "Видалити стару збірку (reveal/solid) і відновити оригінали"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = _remove_legacy(context.scene)
        self.report({'INFO'}, "Видалено копій: %d, оригінали відновлено" % n)
        return {'FINISHED'}


class ROSTGR_OT_select_ctrl(bpy.types.Operator):
    bl_idname = "rost_gr.select_ctrl"
    bl_label = "Select Controller"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        g = _active_group(context.scene)
        if not g or not g.obj:
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        g.obj.select_set(True)
        context.view_layer.objects.active = g.obj
        return {'FINISHED'}


# ------------------------------------------------------------------ panel
class ROSTGR_UL_groups(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.label(text=item.obj.name if item.obj else "(втрачено)", icon='MOD_OPACITY')


def _draw_timing(L, cfg, target):
    col = L.column(align=True)
    for p, label in (("v", "Visible"), ("n", "Natural")):
        row = col.row(align=True)
        row.prop(cfg, p + "_use", text=label)
        sub = row.row(align=True)
        sub.enabled = getattr(cfg, p + "_use")
        sub.prop(cfg, p + "_start")
        sub.prop(cfg, p + "_len")
        row2 = col.row(align=True)
        row2.prop(cfg, p + "_from", text="From")
        row2.prop(cfg, p + "_to", text="To")
    op = L.operator_menu_enum("rost_gr.scenario", "scenario", text="Scenario", icon='PRESET')
    op.target = target


class ROSTGR_PT_panel(bpy.types.Panel):
    bl_idname = "ROSTGR_PT_panel"
    bl_label = "Glass Reveal"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Rost Tools"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L = self.layout
        sc = context.scene
        st = sc.rost_gr
        if st.ctrl:
            box = L.box()
            box.label(text="Знайдено стару збірку (reveal/solid)", icon='ERROR')
            box.operator("rost_gr.remove_legacy", icon='TRASH')
        if len(st.groups):
            L.template_list("ROSTGR_UL_groups", "", st, "groups", st, "active", rows=2)
            g = _active_group(sc)
            if g and g.obj:
                box = L.box()
                box.label(text="Active group: " + g.obj.name, icon='RADIOBUT_ON')
                box.prop(g.obj, '["visible"]', text="Visible", slider=True)
                box.prop(g.obj, '["natural"]', text="Natural", slider=True)
                box.prop(g.cfg, "alt_mode", text="This group")
                if g.cfg.alt_mode == 'CUSTOM':
                    box.prop(g.cfg, "alt_material", text="")
                else:
                    row = box.row(align=True)
                    row.prop(g.obj, '["alt_alpha"]', text="Opacity")
                    row.prop(g.obj, '["alt_color"]', text="")
                if "vp_alpha" in g.obj:
                    box.prop(g.obj, '["vp_alpha"]', text="Viewport Alpha")
                _draw_timing(L, g.cfg, st.active)
                row = L.row(align=True)
                row.operator("rost_gr.timing", icon="TIME")
                row.operator("rost_gr.select_ctrl", text="Controller", icon="RESTRICT_SELECT_OFF")
                L.operator("rost_gr.remove", icon="TRASH")
                if g.status:
                    L.label(text=g.status, icon="INFO")
        head, body = L.panel("rost_gr_new", default_closed=bool(len(st.groups)))
        head.label(text="New group (settings apply to the next Build)", icon='ADD')
        if body is not None:
            cfg = st.new
            body.label(text="Змінює лише НАСТУПНИЙ Build, не наявні групи", icon='INFO')
            body.prop(cfg, "source")
            body.prop(cfg, "alt_mode", text="For new group")
            if cfg.alt_mode == 'CUSTOM':
                body.prop(cfg, "alt_material", text="")
            else:
                row = body.row(align=True)
                row.prop(cfg, "alt_alpha")
                row.prop(cfg, "alt_color", text="")
            body.prop(cfg, "vp_alpha")
            _draw_timing(body, cfg, -1)
            body.prop(st, "hide_originals")
            body.operator("rost_gr.build", icon="MOD_OPACITY")


CLASSES = (ROSTGR_Setup, ROSTGR_Group, ROSTGR_Settings, ROSTGR_OT_build, ROSTGR_OT_timing, ROSTGR_OT_scenario,
           ROSTGR_OT_remove, ROSTGR_OT_remove_legacy, ROSTGR_OT_select_ctrl, ROSTGR_UL_groups, ROSTGR_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.rost_gr = PointerProperty(type=ROSTGR_Settings)


def unregister():
    try:
        del bpy.types.Scene.rost_gr
    except Exception:
        pass
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
