# Cut Line: the Volume Cut / Section cut border on its own view layer (txt).
# The border stays SHADER based (same width, blur, color and material as usual):
#  * every part that shows a border gets one "overlay" copy (object CutLine · <part>), shared by all cuts;
#  * on the part itself the border is switched off ("Own Layer" input of the cut shader);
#  * on the overlay the cut shader outputs ONLY the borders, everything else is transparent;
#  * the overlays are visible only on the chosen view layer (and on "all").
import sys

import bpy

LINE_GN = "GN_HUD_BorderOverlay"
COLL = "HUD_CutLine"
ATTR = "vc_overlay"
OFFSET = 0.00005          # m, lift of the overlay above the part
LAYER = "txt"


def _core():
    """The main add-on module (sec_nodes lives there)."""
    return sys.modules[__package__]


# ---------------------------------------------------------------- shader --
def _need(nodes):
    miss = [n for n in ("Math.005", "Math.038", "Math.042") if n not in nodes]
    if miss:
        raise RuntimeError("Cut shader has changed, nodes not found: " + ", ".join(miss))


def _unpatch(t):
    """Remove overlay nodes (any version) and restore the original links."""
    N, L = t.nodes, t.links
    gate = N.get("OV_gate")
    if gate is not None:
        src = N["Math.038"].outputs[0]
        for s in [l.to_socket for l in gate.outputs[0].links]:
            L.new(src, s)
    final = N.get("OV_final")
    if final is not None and final.inputs[1].is_linked:
        out = next(n for n in N if n.type == 'GROUP_OUTPUT')
        L.new(final.inputs[1].links[0].from_socket, out.inputs["Shader"])
    for n in [n for n in N if n.name.startswith("OV_")]:
        N.remove(n)


def _socket(t, name):
    for it in t.interface.items_tree:
        if it.item_type == 'SOCKET' and it.in_out == 'INPUT' and it.name == name:
            return it
    it = t.interface.new_socket(name, in_out='INPUT', socket_type='NodeSocketFloat')
    it.default_value = 0.0
    return it


def patch_shader(t):
    N, L = t.nodes, t.links
    if "OV_v2" in N:
        return
    _need(N)
    _unpatch(t)
    for name in ("Own Layer", "Overlay Base"):
        _socket(t, name)
    gi = next(n for n in N if n.type == 'GROUP_INPUT')
    out = next(n for n in N if n.type == 'GROUP_OUTPUT')
    x, y = out.location
    count = [0]

    def new(kind, name):
        n = N.new(kind)
        n.name = name
        n.location = (x + 200 + 170 * (count[0] % 5), y - 250 - 190 * (count[0] // 5))
        count[0] += 1
        return n

    def math(name, op, *vals):
        n = new("ShaderNodeMath", name)
        n.operation = op
        for i, v in enumerate(vals):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                L.new(v, n.inputs[i])
        return n.outputs[0]

    def mix(name, fac, a, b):
        n = new("ShaderNodeMixShader", name)
        L.new(fac, n.inputs[0])
        L.new(a, n.inputs[1])
        L.new(b, n.inputs[2])
        return n.outputs[0]

    at = new("ShaderNodeAttribute", "OV_attr")
    at.attribute_name = ATTR
    attr = at.outputs["Factor" if "Factor" in at.outputs else "Fac"]
    is_ov = math("OV_is", "GREATER_THAN", attr, 0.5)
    own = gi.outputs["Own Layer"]        # 1 = this cut's border lives on the separate layer
    # border mask: off on the real part (own layer) and on the overlay (cuts without own layer)
    hide = math("OV_hide", "MULTIPLY", own, math("OV_inv", "SUBTRACT", 1.0, is_ov))
    other = math("OV_other", "MULTIPLY", is_ov, math("OV_notown", "SUBTRACT", 1.0, own))
    keep = math("OV_keep", "MULTIPLY", math("OV_k1", "SUBTRACT", 1.0, hide),
                math("OV_k2", "SUBTRACT", 1.0, other))
    src = N["Math.038"].outputs[0]
    targets = [l.to_socket for l in src.links]
    gated = math("OV_gate", "MULTIPLY", src, keep)
    for s in targets:
        L.new(gated, s)
    # overlay output
    tr = new("ShaderNodeBsdfTransparent", "OV_tr").outputs[0]
    base = mix("OV_base", gi.outputs["Overlay Base"], gi.outputs["Shader"], tr)
    # alpha = border mask, so the line survives PNG / Alpha Over even with no part behind it
    emit = new("ShaderNodeEmission", "OV_emit")
    L.new(gi.outputs["Edge Color"], emit.inputs["Color"])
    L.new(gi.outputs["Edge Strength"], emit.inputs["Strength"])
    lit = mix("OV_lit", N["Math.042"].outputs[0], base, emit.outputs[0])
    em = mix("OV_edgemat", N["Math.042"].outputs[0], base, gi.outputs["Edge Shader"])
    border = mix("OV_border", gi.outputs["Edge Use Material"], lit, em)
    passthru = mix("OV_pass", N["Math.005"].outputs[0], base, tr)
    ovout = mix("OV_pick", own, passthru, border)
    normal = out.inputs["Shader"].links[0].from_socket
    L.new(mix("OV_final", is_ov, normal, ovout), out.inputs["Shader"])
    mark = new("NodeFrame", "OV_v2")
    mark.label = "Cut Line overlay"


# ----------------------------------------------------------------- parts --
def is_line(o):
    return "cutline_part" in o.keys() or o.name.startswith("CutLine \u00b7 ")


def _cut_materials(obj, cuts):
    res = []
    for s in obj.material_slots:
        m = s.material
        if m and m not in res and any(_core().sec_nodes(m, c) for c in cuts):
            res.append(m)
    return res


def _mesh_material(obj, mat):
    """The material the faces carry (object-linked slots override it)."""
    mats = getattr(obj.data, "materials", None)
    for i, s in enumerate(obj.material_slots):
        if s.material == mat and s.link == 'OBJECT' and mats is not None and i < len(mats):
            return mats[i]
    return mat


def lined_cuts(scene):
    return [o for o in scene.objects if o.get("cutline_layer")]


def parts_of(scene, cuts):
    """[(object, material)] for every surface that shows a border of these cutters."""
    core = _core()
    res = []
    for o in scene.objects:
        if o.type != 'MESH' or o in cuts or is_line(o):
            continue
        for m in _cut_materials(o, cuts):
            # the Section shader works only on objects marked by "Add to Selected"
            if o.get(core.SEC_GATE_ATTR) is None and not any(
                    c.get("hud_volcut") and core.sec_nodes(m, c) for c in cuts):
                continue
            res.append((o, m))
    return res


def lines():
    return [o for o in bpy.data.objects if "cutline_part" in o.keys()]


def _overlay_group():
    g = bpy.data.node_groups.get(LINE_GN)
    if g is not None and "OV_v2" in g.nodes:
        return g
    if g is None:
        g = bpy.data.node_groups.new(LINE_GN, 'GeometryNodeTree')
    else:
        g.nodes.clear()
        g.interface.clear()
    g.is_modifier = True
    I = g.interface
    I.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    I.new_socket("Source", in_out='INPUT', socket_type='NodeSocketObject')
    I.new_socket("Material", in_out='INPUT', socket_type='NodeSocketMaterial')
    I.new_socket("Mesh Material", in_out='INPUT', socket_type='NodeSocketMaterial')
    I.new_socket("Offset", in_out='INPUT', socket_type='NodeSocketFloat')
    N, L = g.nodes, g.links

    def new(kind, x, y=0):
        n = N.new(kind)
        n.location = (x, y)
        return n
    gi, go = new('NodeGroupInput', -900), new('NodeGroupOutput', 700)
    oi = new('GeometryNodeObjectInfo', -700)
    oi.transform_space = 'ORIGINAL'       # the object follows the part with a constraint
    ms = new('GeometryNodeMaterialSelection', -500, -250)
    sep = new('GeometryNodeSeparateGeometry', -300)
    sep.domain = 'FACE'
    st = new('GeometryNodeStoreNamedAttribute', -100)
    st.data_type, st.domain = 'FLOAT', 'POINT'
    st.inputs["Name"].default_value = ATTR
    nr = new('GeometryNodeInputNormal', -100, -300)
    vm = new('ShaderNodeVectorMath', 100, -300)
    vm.operation = 'SCALE'
    sp = new('GeometryNodeSetPosition', 300)
    sm = new('GeometryNodeSetMaterial', 500)
    L.new(gi.outputs["Source"], oi.inputs["Object"])
    L.new(gi.outputs["Mesh Material"], ms.inputs["Material"])
    L.new(oi.outputs["Geometry"], sep.inputs["Geometry"])
    L.new(ms.outputs["Selection"], sep.inputs["Selection"])
    L.new(sep.outputs["Selection"], st.inputs["Geometry"])
    st.inputs["Value"].default_value = 1.0
    L.new(nr.outputs[0], vm.inputs[0])
    L.new(gi.outputs["Offset"], vm.inputs["Scale"])
    L.new(st.outputs["Geometry"], sp.inputs["Geometry"])
    L.new(vm.outputs[0], sp.inputs["Offset"])
    L.new(sp.outputs[0], sm.inputs["Geometry"])
    L.new(gi.outputs["Material"], sm.inputs["Material"])
    L.new(sm.outputs[0], go.inputs[0])
    N.new('NodeFrame').name = "OV_v2"
    return g


def _set(md, name, val):
    sid = next(i.identifier for i in md.node_group.interface.items_tree
               if i.item_type == 'SOCKET' and i.in_out == 'INPUT' and i.name == name)
    getattr(md.properties.inputs, sid).value = val


def _follow(ob, part):
    """Same place, same motion (rigid motion blur), same visibility as the part."""
    c = ob.constraints.get("Follow part") or ob.constraints.new('COPY_TRANSFORMS')
    c.name = "Follow part"
    c.target = part
    for prop in ("hide_render", "hide_viewport"):
        ob.driver_remove(prop)
        d = ob.driver_add(prop).driver
        for v in list(d.variables):
            d.variables.remove(v)
        v = d.variables.new()
        v.name = "h"
        v.targets[0].id = part
        v.targets[0].data_path = prop
        d.type = 'SCRIPTED'
        d.expression = "h"


def _layers(scene, coll, layer_name):
    for vl in scene.view_layers:
        lc = vl.layer_collection.children.get(coll.name)
        if lc:
            lc.exclude = vl.name not in (layer_name, "all")


def _collection(scene):
    coll = bpy.data.collections.get(COLL) or bpy.data.collections.new(COLL)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def _set_materials():
    """Own Layer on the nodes of cutters with a line, Overlay Base on all cut nodes."""
    core = _core()
    for mat in bpy.data.materials:
        nodes = core.sec_nodes(mat)
        if not nodes:
            continue
        chain = [n for n, _s in nodes]
        lined = any(s is not None and s.get("cutline_layer") for _n, s in nodes)
        patched = any("Own Layer" in n.inputs or "Hide Border" in n.inputs for n in chain)
        if not (lined or patched):
            continue
        for node, src in nodes:
            patch_shader(node.node_tree)
            on = bool(src is not None and src.get("cutline_layer"))
            inl = node.inputs["Shader"].links
            first = not (inl and inl[0].from_node in chain)
            node.inputs["Own Layer"].default_value = 1.0 if on else 0.0
            node.inputs["Overlay Base"].default_value = 1.0 if first else 0.0
        mat.update_tag()


def _drop_old_ribbon(cut):
    """Clean up the first (geometry ribbon) version of Cut Line."""
    for o in [o for o in bpy.data.objects if o.get("cutline_of") == cut and o.modifiers.get("CutLine")]:
        bpy.data.objects.remove(o)
    md = next((m for m in cut.modifiers if m.type == 'NODES'), None)
    for name in ("Edge Width (mm)", "Edge Glow (mm)"):
        key = "cutline_old_" + name
        if md is not None and key in cut:
            _set(md, name, float(cut[key]))
            del cut[key]
            cut.update_tag()
    m = bpy.data.materials.get("HUD_CutLine \u00b7 " + cut.name)
    if m is not None and m.users == 0:
        bpy.data.materials.remove(m)


def _adopt_old(scene):
    """Files made with earlier versions: remember which cuts had a separate line, drop the old objects."""
    for o in [o for o in bpy.data.objects
              if o.name.startswith("CutLine \u00b7 ") and "cutline_part" not in o.keys() or
              o.get("cutline_of") is not None]:
        bits = o.name.split(" \u00b7 ")
        cut = o.get("cutline_of") or (bpy.data.objects.get(bits[1]) if len(bits) > 2 else None)
        if cut is not None:
            names = [v.name for v in scene.view_layers]
            if not cut.get("cutline_layer"):
                cut["cutline_layer"] = LAYER if LAYER in names else names[-1]
            _drop_old_ribbon(cut)
        try:
            bpy.data.objects.remove(o)
        except ReferenceError:
            pass


def sync(scene):
    """Create / update / remove the overlays for all cutters that have a separate line."""
    _adopt_old(scene)
    cuts = lined_cuts(scene)
    for cut in cuts:
        _drop_old_ribbon(cut)
    _set_materials()
    parts = parts_of(scene, cuts) if cuts else []
    have = {(o.get("cutline_part"), o.get("cutline_mat")): o for o in lines()}
    used = []
    if parts:
        coll = _collection(scene)
        g = _overlay_group()
    for obj, mat in parts:
        name = "CutLine \u00b7 " + obj.name
        if len(_cut_materials(obj, cuts)) > 1:
            name += " \u00b7 " + mat.name
        ob = have.get((obj, mat))
        if ob is None:
            ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
        if ob.name not in coll.objects:
            coll.objects.link(ob)
        used.append(ob)
        ob["cutline_part"] = obj
        ob["cutline_mat"] = mat
        gate = _core().SEC_GATE_ATTR
        if obj.get(gate) is not None:
            ob[gate] = 1.0
        elif gate in ob.keys():
            del ob[gate]
        md = ob.modifiers.get("Border") or ob.modifiers.new("Border", 'NODES')
        md.node_group = g
        scale = max(abs(v) for v in obj.matrix_world.to_scale()) or 1.0
        _set(md, "Source", obj)
        _set(md, "Material", mat)
        _set(md, "Mesh Material", _mesh_material(obj, mat))
        _set(md, "Offset", OFFSET / scale)
        ob.matrix_basis.identity()
        _follow(ob, obj)
        ob.hide_select = True
        for a in ("visible_shadow", "visible_diffuse", "visible_glossy",
                  "visible_transmission", "visible_volume_scatter"):
            setattr(ob, a, False)
        ob.cycles.use_deform_motion = False
        ob.update_tag()
    for ob in lines():
        if ob not in used:
            bpy.data.objects.remove(ob)
    if cuts:
        coll = _collection(scene)
        _layers(scene, coll, cuts[0]["cutline_layer"])
    return len(parts)


sync_all = sync


def remove(scene, cut):
    _adopt_old(scene)
    _drop_old_ribbon(cut)
    if "cutline_layer" in cut:
        del cut["cutline_layer"]
    sync(scene)


def target_layer(context):
    return LAYER if LAYER in context.scene.view_layers else None


def _cutter(context, name):
    if name:
        return bpy.data.objects.get(name)
    for o in (context.active_object, getattr(context.scene, "hud_volcut", None)):
        if o is not None and o.get("hud_volcut"):
            return o
    return None


class HUD_OT_vc_cutline(bpy.types.Operator):
    """Show the cut border only on the 'txt' view layer (the look of the border does not change)"""
    bl_idname = "hud.vc_cutline"
    bl_label = "Border to separate layer"
    bl_options = {'REGISTER', 'UNDO'}
    off: bpy.props.BoolProperty(default=False)
    target: bpy.props.StringProperty()

    def execute(self, context):
        cut = _cutter(context, self.target)
        if cut is None:
            self.report({'WARNING'}, "Pick a Volume Cut or Section first")
            return {'CANCELLED'}
        sc = context.scene
        if self.off:
            remove(sc, cut)
            return {'FINISHED'}
        layer = target_layer(context)
        if layer is None:
            self.report({'WARNING'}, "Add a view layer named 'txt' first")
            return {'CANCELLED'}
        cut["cutline_layer"] = layer
        try:
            n = sync(sc)
        except RuntimeError as e:
            del cut["cutline_layer"]
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, "Border on layer '%s': %d surface(s)" % (layer, n))
        return {'FINISHED'}


def draw(layout, context, cut):
    if cut.get("cutline_layer"):
        layout.label(text="Border only on layer: " + cut["cutline_layer"], icon='RENDERLAYERS')
        r = layout.row(align=True)
        for text, icon, off in (("Update parts", 'FILE_REFRESH', False), ("Back to all layers", 'X', True)):
            op = r.operator("hud.vc_cutline", text=text, icon=icon)
            op.off, op.target = off, cut.name
    else:
        op = layout.operator("hud.vc_cutline", icon='RENDERLAYERS')
        op.off, op.target = False, cut.name


def register():
    bpy.utils.register_class(HUD_OT_vc_cutline)


def unregister():
    bpy.utils.unregister_class(HUD_OT_vc_cutline)
