# Wet Weather v2: rain drops that stick, merge and run, splash mist, puddles painted with a mask.
# Select the model, press "Make it Rain". Surfaces are found automatically: faces the rain can reach,
# not hidden under other parts, and (optionally) only what the camera sees during the shot.
import os
import math
import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from bpy.props import FloatProperty, IntProperty, BoolProperty, StringProperty, PointerProperty

LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library", "WetWeather.blend")
ROLE = "rost_ww"          # custom property on every object the tool creates
COLL = "Wet Weather"
FALL = 5.0                # Fall Speed of the rain group (m/s)


# ---------------------------------------------------------------- library helpers
def _group(name):
    g = bpy.data.node_groups.get(name)
    if g is None:
        with bpy.data.libraries.load(LIB, link=False) as (src, dst):
            dst.node_groups = [name]
        g = dst.node_groups[0]
    return g


def _material(name):
    m = bpy.data.materials.get(name)
    if m is None:
        with bpy.data.libraries.load(LIB, link=False) as (src, dst):
            dst.materials = [name]
        m = dst.materials[0]
    return m


def _ids(md):
    return {s.name: s.identifier for s in md.node_group.interface.items_tree
            if s.item_type == 'SOCKET' and s.in_out == 'INPUT'}


def _set(md, name, value):
    i = _ids(md).get(name)
    if i is not None:
        getattr(md.properties.inputs, i).value = value


def _objs(scene, role=None):
    return [o for o in scene.objects if o.get(ROLE) and (role is None or o.get(ROLE) == role)]


def _one(scene, role):
    l = _objs(scene, role)
    return l[0] if l else None


def _ramp_driver(o, md, socket, start_prop, value_prop, ramp=18):
    """socket value = value * ramp(0..1) starting at the rain start frame."""
    i = _ids(md)[socket]
    prop = getattr(md.properties.inputs, i)
    try:
        prop.driver_remove('value')
    except Exception:
        pass
    fc = prop.driver_add('value')
    d = fc.driver
    d.type = 'SCRIPTED'
    for name, path in (("amt", '["%s"]' % value_prop), ("s", '["%s"]' % start_prop)):
        v = d.variables.new()
        v.name = name
        v.type = 'SINGLE_PROP'
        v.targets[0].id_type = 'OBJECT'
        v.targets[0].id = o
        v.targets[0].data_path = path
    d.expression = "amt*min(1.0, max(0.0, (frame - s) / %d))" % ramp


# ---------------------------------------------------------------- geometry
def _wind(scene):
    p = scene.rost_ww
    cam = scene.camera
    f = Vector((0.0, 1.0, 0.0))
    r = Vector((1.0, 0.0, 0.0))
    if cam is not None:
        m = cam.matrix_world.to_3x3()
        f = m @ Vector((0, 0, -1))
        r = m @ Vector((1, 0, 0))
        f.z = 0.0
        r.z = 0.0
        if f.length < 1e-6:
            f = Vector((0.0, 1.0, 0.0))
        if r.length < 1e-6:
            r = Vector((1.0, 0.0, 0.0))
        f.normalize()
        r.normalize()
    a = math.radians(p.direction)
    d = f * math.cos(a) + r * math.sin(a)
    return d * FALL * math.tan(math.radians(p.angle))


def _camera_views(scene):
    cam = scene.camera
    if cam is None:
        return []
    keep = scene.frame_current
    views = []
    n = 8
    for k in range(n + 1):
        f = round(scene.frame_start + (scene.frame_end - scene.frame_start) * k / n)
        scene.frame_set(f)
        corners = cam.data.view_frame(scene=scene)
        xs = [c.x / -c.z for c in corners]
        ys = [c.y / -c.z for c in corners]
        views.append((cam.matrix_world.inverted(), min(xs), max(xs), min(ys), max(ys)))
    scene.frame_set(keep)
    return views


def _in_view(p, views, pad=0.12):
    for mi, x0, x1, y0, y1 in views:
        q = mi @ p
        if q.z >= 0:
            continue
        x = q.x / -q.z
        y = q.y / -q.z
        wx = (x1 - x0) * pad
        wy = (y1 - y0) * pad
        if x0 - wx < x < x1 + wx and y0 - wy < y < y1 + wy:
            return True
    return False


def _surfaces(context, sources):
    """Returns three meshes: all wet faces, side faces, top faces (world space)."""
    sc = context.scene
    p = sc.rost_ww
    dg = context.evaluated_depsgraph_get()
    bm = bmesh.new()
    for o in sources:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        tmp = me.copy()
        tmp.transform(o.matrix_world)
        bm.from_mesh(tmp)
        bpy.data.meshes.remove(tmp)
        ev.to_mesh_clear()
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
    views = _camera_views(sc) if p.camera_only else []
    if views:   # drop faces far outside the shot before splitting (speed)
        far = [f for f in bm.faces
               if not any(_in_view(v.co, views, 0.6) for v in f.verts)
               and not _in_view(f.calc_center_median(), views, 0.6)]
        bmesh.ops.delete(bm, geom=far, context='FACES')
    # split long edges so that every face is tested locally (a long face must not vanish whole)
    for _ in range(6):
        long = [e for e in bm.edges if e.calc_length() > p.max_edge]
        if not long:
            break
        bmesh.ops.subdivide_edges(bm, edges=long, cuts=1, use_grid_fill=False)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    bm.normal_update()
    rain = (_wind(sc) + Vector((0.0, 0.0, -FALL))).normalized()
    tree = BVHTree.FromBMesh(bm)
    drop = []
    for f in bm.faces:
        n = f.normal
        c = f.calc_center_median()
        if n.dot(-rain) < 0.05:
            drop.append(f)
            continue
        if views and not _in_view(c, views):
            drop.append(f)
            continue
        hit = tree.ray_cast(c + n * 0.0005, -rain, 10.0)
        if hit[0] is not None:
            drop.append(f)
    bmesh.ops.delete(bm, geom=drop, context='FACES')

    def part(test):
        b = bm.copy()
        bmesh.ops.delete(b, geom=[f for f in b.faces if not test(f)], context='FACES')
        me = bpy.data.meshes.new("WW_surface")
        b.to_mesh(me)
        b.free()
        return me
    allm = part(lambda f: True)
    side = part(lambda f: f.normal.z < 0.5)
    top = part(lambda f: f.normal.z >= 0.5)
    bm.free()
    return allm, side, top


def _area(me):
    return sum(pl.area for pl in me.polygons)


def _bbox_xy(me):
    if not me.vertices:
        return 0.0
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    return max(1e-4, (max(xs) - min(xs)) * (max(ys) - min(ys)))


# ---------------------------------------------------------------- apply settings
def _apply(scene):
    p = scene.rost_ww
    w = _wind(scene)
    for o in _objs(scene):
        role = o.get(ROLE)
        md = o.modifiers.get("Wet Weather")
        if md is None or md.node_group is None:
            continue
        if role in ("rain", "rain_side"):
            s = o.get("surface")
            surf = bpy.data.objects.get(s) if s else None
            _set(md, "Start Frame", p.start)
            _set(md, "Stop Frame", scene.frame_end)
            _set(md, "Wind", w)
            _set(md, "Merge Reach", p.merge)
            _set(md, "Hanging Drops", p.hanging)
            _set(md, "Trail Drops", p.trails)
            _set(md, "Crown Chance", p.crowns)
            if role == "rain":
                area = _bbox_xy(surf.data) if surf else 1.0
                _set(md, "Drops per Frame", max(1, int(round(p.density * area))))
                _set(md, "Drop Size Max", p.drop_size)
                _set(md, "Critical Size", p.critical)
            else:
                _set(md, "Critical Size", p.side_critical)
                area = _area(surf.data) if surf else 0.0
                _set(md, "Drops per Frame", max(0, int(round(p.side_density * area))))
                _set(md, "Drop Size Max", min(p.side_drop_size, p.side_critical * 0.9))
            o.hide_render = o.hide_viewport = (role == "rain_side" and p.side_density <= 0)
        elif role == "mist":
            o["ww_amt"] = p.mist_amount
            o["ww_start"] = float(p.start)
            _set(md, "Height", p.mist_height)
            _set(md, "Density", p.mist_density)
            o.hide_render = o.hide_viewport = not p.use_mist
        elif role == "puddle":
            o["ww_amt"] = float(p.puddle_growth)
            o["ww_start"] = float(p.start)
            _set(md, "Wall Height", p.puddle_wall)
            _set(md, "Overflow", 0.0)
        o.update_tag()
        if o.get("ww_baked"):
            o["ww_dirty"] = True


def _update(self, context):
    _apply(context.scene)


class ROSTWW_Settings(bpy.types.PropertyGroup):
    sources: StringProperty(name="Model", default="")
    camera_only: BoolProperty(name="Only what the camera sees", default=True,
                              description="Wet only the faces that appear in the shot (checked over the whole frame range)")
    max_edge: FloatProperty(name="Surface detail", default=0.04, min=0.005, soft_max=0.5, unit='LENGTH',
                            description="Long faces are split to this size before testing")
    start: IntProperty(name="Rain starts at frame", default=12, update=_update)
    angle: FloatProperty(name="Rain angle", default=17.0, min=0.0, max=60.0, subtype='NONE',
                         description="Degrees from vertical. Needs Update Surfaces", update=_update)
    direction: FloatProperty(name="Direction", default=30.0, min=-180.0, max=180.0,
                             description="0 = rain flies away from the camera, + = to the right. Needs Update Surfaces",
                             update=_update)
    density: FloatProperty(name="Top density", default=1000.0, min=0.0, soft_max=4000.0,
                           description="Drops per frame per square metre (seen from above)", update=_update)
    side_density: FloatProperty(name="Wall density", default=2000.0, min=0.0, soft_max=4000.0,
                                description="Extra drops per frame per square metre of walls facing the rain",
                                update=_update)
    drop_size: FloatProperty(name="Drop size (top)", default=0.001, min=0.0005, soft_max=0.01, unit='LENGTH',
                             precision=4, update=_update)
    side_drop_size: FloatProperty(name="Drop size (walls)", default=0.0018, min=0.0005, soft_max=0.01,
                                  unit='LENGTH', precision=4, update=_update)
    critical: FloatProperty(name="Runs from size (top)", default=0.002, min=0.0005, soft_max=0.01, unit='LENGTH',
                            precision=4, description="A drop bigger than this starts running down (Critical Size)",
                            update=_update)
    side_critical: FloatProperty(name="Runs from size (walls)", default=0.003, min=0.0005, soft_max=0.01,
                                 unit='LENGTH', precision=4,
                                 description="On walls: drops gather and merge until this size, then run",
                                 update=_update)
    merge: FloatProperty(name="Merge reach", default=1.5, min=0.5, max=4.0, update=_update)
    hanging: FloatProperty(name="Hanging drops", default=0.65, min=0.0, max=1.0, update=_update)
    trails: FloatProperty(name="Trail drops", default=0.25, min=0.0, max=1.0, update=_update)
    crowns: FloatProperty(name="Crowns", default=0.05, min=0.0, max=1.0, update=_update)
    use_mist: BoolProperty(name="Splash mist", default=True, update=_update)
    mist_amount: FloatProperty(name="Amount", default=1.0, min=0.0, max=3.0, update=_update)
    mist_density: FloatProperty(name="Density", default=13000.0, min=0.0, soft_max=60000.0, update=_update)
    mist_height: FloatProperty(name="Height", default=0.016, min=0.0, soft_max=0.1, unit='LENGTH', precision=3,
                               update=_update)
    puddle_growth: IntProperty(name="Growth", default=40, min=0, soft_max=120,
                               description="Water added per frame (Rain per Frame)", update=_update)
    puddle_wall: FloatProperty(name="Keep to mask", default=0.006, min=0.0, soft_max=0.02, unit='LENGTH',
                               precision=4, description="Wall Height: how strongly a puddle stays inside the mask",
                               update=_update)


# ---------------------------------------------------------------- build
def _collection(scene):
    c = bpy.data.collections.get(COLL)
    if c is None:
        c = bpy.data.collections.new(COLL)
    if c.name not in scene.collection.children:
        scene.collection.children.link(c)
    return c


def _new(scene, role, name, mesh=None, group=None):
    o = bpy.data.objects.new(name, mesh or bpy.data.meshes.new(name))
    _collection(scene).objects.link(o)
    o[ROLE] = role
    if group:
        md = o.modifiers.new("Wet Weather", 'NODES')
        md.node_group = _group(group)
        for b in md.bakes:
            b.bake_target = 'PACKED'
    return o


def _surface_obj(scene, role, name, mesh):
    o = _one(scene, role)
    if o is None:
        o = _new(scene, role, name, mesh)
    else:
        old = o.data
        o.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    o.name = name
    o.data.name = name
    o.hide_render = True
    o.display_type = 'WIRE'
    o.hide_select = True
    return o


def _rain(scene, role, name, surface, seed):
    o = _one(scene, role) or _new(scene, role, name, group="WW Rain Drops")
    md = o.modifiers["Wet Weather"]
    o["surface"] = surface.name
    o.hide_select = True
    vals = {"Surface": surface, "Material": _material("Rain Water"), "Fall Speed": FALL, "Rain Height": 0.0,
            "Streak Length": 0.0015, "Seed": seed, "Drop Size Min": 0.0001, "Drop Flatness": 0.45,
            "Heavy Drops": 0.06, "Attraction Range": 2.0, "Attraction Speed": 0.025, "Flow Speed": 0.2,
            "Meander": 0.7, "Trail Life": 60, "Drip Delay": 12, "Splash Count": 7, "Splash Speed": 0.6,
            "Splash Life": 3, "Crown Size": 1.0, "Crown Life": 6, "Crown Burst Frame": 2, "Crown Drops": 0.28,
            "Crown Drop Speed": 1.0, "Spray Gravity": 9.81}
    for k, v in vals.items():
        _set(md, k, v)
    return o


def _sources(context):
    names = [n for n in context.scene.rost_ww.sources.split("\n") if n]
    return [bpy.data.objects[n] for n in names if n in bpy.data.objects]


def _build(context, sources):
    sc = context.scene
    allm, side, top = _surfaces(context, sources)
    s_all = _surface_obj(sc, "surf_all", "WWS_Rain", allm)
    s_side = _surface_obj(sc, "surf_side", "WWS_Walls", side)
    s_top = _surface_obj(sc, "surf_top", "WWS_Top", top)
    _rain(sc, "rain", "WW_Rain", s_all, 3)
    _rain(sc, "rain_side", "WW_Rain_Walls", s_side, 17)
    mist = _one(sc, "mist")
    if mist is None:
        mist = _new(sc, "mist", "WW_Mist", group="WW Splash Mist")
        mist.hide_select = True
        md = mist.modifiers["Wet Weather"]
        for k, v in {"Randomness": 0.85, "Spread": 0.2, "Droplet Size": 0.00025,
                     "Material": _material("WW Mist Soft")}.items():
            _set(md, k, v)
        mist["ww_amt"] = 1.0
        mist["ww_start"] = 12.0
        _ramp_driver(mist, md, "Amount", "ww_start", "ww_amt")
    _set(mist.modifiers["Wet Weather"], "Surface", s_top)
    _apply(sc)
    return len(allm.polygons), len(side.polygons), len(top.polygons)


class ROSTWW_OT_add(bpy.types.Operator):
    bl_idname = "rost.ww_add"
    bl_label = "Make it Rain"
    bl_description = ("Select the model (all its parts) and press. Finds every face the rain can reach, "
                      "hidden parts and parts outside the shot are skipped")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(o.type == 'MESH' and not o.get(ROLE)
                                                for o in context.selected_objects)

    def execute(self, context):
        src = [o for o in context.selected_objects if o.type == 'MESH' and not o.get(ROLE)]
        context.scene.rost_ww.sources = "\n".join(o.name for o in src)
        a, s, t = _build(context, src)
        if a == 0:
            self.report({'WARNING'}, "No face is reachable by the rain. Check the camera, angle or face normals")
        else:
            self.report({'INFO'}, "Rain surfaces: %d faces (%d walls, %d tops). Bake before rendering" % (a, s, t))
        return {'FINISHED'}


class ROSTWW_OT_update(bpy.types.Operator):
    bl_idname = "rost.ww_update"
    bl_label = "Update Surfaces"
    bl_description = "Find the wet faces again (after moving the camera or changing the rain angle/direction)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        src = _sources(context)
        if not src:
            self.report({'ERROR'}, "The model objects were not found. Select them and press Make it Rain")
            return {'CANCELLED'}
        _build(context, src)
        return {'FINISHED'}


# ---------------------------------------------------------------- puddles
def _flat_level(me):
    """Most common height of the flat faces facing up (area weighted), in metres."""
    hist = {}
    for pl in me.polygons:
        if pl.normal.z > 0.98:
            k = round(pl.center.z, 3)
            hist[k] = hist.get(k, 0.0) + pl.area
    return max(hist, key=hist.get) if hist else None


class ROSTWW_OT_puddles(bpy.types.Operator):
    bl_idname = "rost.ww_puddles"
    bl_label = "Add Puddles"
    bl_description = "Creates a paint mask over the largest flat top. Paint where puddles should grow"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        top = _one(sc, "surf_top")
        if top is None:
            self.report({'ERROR'}, "Make it Rain first")
            return {'CANCELLED'}
        z = _flat_level(top.data)
        if z is None:
            self.report({'ERROR'}, "No flat top found")
            return {'CANCELLED'}
        flat = [pl for pl in top.data.polygons if pl.normal.z > 0.98 and abs(pl.center.z - z) < 0.0015]
        vs = [top.data.vertices[i].co for pl in flat for i in pl.vertices]
        x0, x1 = min(v.x for v in vs), max(v.x for v in vs)
        y0, y1 = min(v.y for v in vs), max(v.y for v in vs)
        # grid only where the flat top really is (raycast down onto it)
        bmt = bmesh.new()
        bmt.from_mesh(top.data)
        bmesh.ops.delete(bmt, geom=[f for f in bmt.faces if not (f.normal.z > 0.98 and
                                                                abs(f.calc_center_median().z - z) < 0.0015)],
                         context='FACES')
        tree = BVHTree.FromBMesh(bmt)
        step = 0.004
        nx = max(2, int((x1 - x0) / step) + 1)
        ny = max(2, int((y1 - y0) / step) + 1)
        bm = bmesh.new()
        grid = {}
        for j in range(ny):
            for i in range(nx):
                x = x0 + (x1 - x0) * i / (nx - 1)
                y = y0 + (y1 - y0) * j / (ny - 1)
                h = tree.ray_cast(Vector((x, y, z + 0.01)), Vector((0, 0, -1)), 0.02)
                if h[0] is not None:
                    grid[(i, j)] = bm.verts.new((x, y, z + 0.0002))
        for (i, j), v in grid.items():
            q = [grid.get(k) for k in ((i + 1, j), (i + 1, j + 1), (i, j + 1))]
            if all(q):
                bm.faces.new((v, q[0], q[1], q[2]))
        bmt.free()
        me = bpy.data.meshes.new("WWS_PuddleMask")
        bm.to_mesh(me)
        bm.free()
        mask = _one(sc, "puddle_mask")
        if mask is None:
            mask = _new(sc, "puddle_mask", "WWS_PuddleMask", me)
        else:
            old = mask.data
            mask.data = me
            if old.users == 0:
                bpy.data.meshes.remove(old)
        mask.hide_render = True
        mask.display_type = 'WIRE'
        mask.hide_select = False
        if "puddle" not in mask.vertex_groups:
            mask.vertex_groups.new(name="puddle")
        pud = _one(sc, "puddle")
        if pud is None:
            pud = _new(sc, "puddle", "WW_Puddles", group="WW Puddle Mask")
            pud.hide_select = True
            md = pud.modifiers["Wet Weather"]
            for k, v in {"Drop Water": 0.0019, "Unevenness": 0.009, "Bump Scale": 8.0, "Tilt": 0.007,
                         "Surface Tension": 0.0024, "Spill Depth": 0.0038, "Flow Speed": 36,
                         "Splash Gravity": 0.3, "Front Width": 1.0, "Drain Rate": 0.16, "Stream Width": 0.0072,
                         "Ripple": 0.0005, "Cell Size": 0.0012, "Overflow": 0.0, "Mask Group": "puddle",
                         "Material": _material("Rain Water")}.items():
                _set(md, k, v)
            pud["ww_amt"] = 40.0
            pud["ww_start"] = 12.0
            _ramp_driver(pud, md, "Rain per Frame", "ww_start", "ww_amt", ramp=10)
        _set(pud.modifiers["Wet Weather"], "Surface", mask)
        _apply(sc)
        bpy.ops.rost.ww_paint()
        return {'FINISHED'}


class ROSTWW_OT_paint(bpy.types.Operator):
    bl_idname = "rost.ww_paint"
    bl_label = "Paint Puddles"
    bl_description = "Weight Paint the puddle mask: white = puddle. Keep puddles away from edges"

    def execute(self, context):
        mask = _one(context.scene, "puddle_mask")
        if mask is None:
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        mask.hide_viewport = False
        mask.hide_set(False)
        mask.select_set(True)
        context.view_layer.objects.active = mask
        mask.vertex_groups.active_index = mask.vertex_groups["puddle"].index
        bpy.ops.object.mode_set(mode='WEIGHT_PAINT')
        return {'FINISHED'}


class ROSTWW_OT_paint_done(bpy.types.Operator):
    bl_idname = "rost.ww_paint_done"
    bl_label = "Done Painting"

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        pud = _one(context.scene, "puddle")
        if pud:
            pud.update_tag()
            if pud.get("ww_baked"):
                pud["ww_dirty"] = True
        return {'FINISHED'}


# ---------------------------------------------------------------- bake
def _sim_objs(scene):
    return [o for o in _objs(scene) if o.get(ROLE) in ("rain", "rain_side", "puddle")
            and o.modifiers.get("Wet Weather") and not o.hide_render]


class ROSTWW_OT_bake(bpy.types.Operator):
    bl_idname = "rost.ww_bake"
    bl_label = "Bake All"
    bl_description = "Bake rain and puddles into the .blend file (needed before rendering, on a farm too)"

    def execute(self, context):
        sc = context.scene
        keep = sc.frame_current
        sc.frame_set(sc.frame_start)
        for o in _sim_objs(sc):
            md = o.modifiers["Wet Weather"]
            with context.temp_override(object=o, active_object=o, selected_objects=[o]):
                for b in md.bakes:
                    b.bake_target = 'PACKED'
                    bpy.ops.object.geometry_node_bake_delete_single(session_uid=o.session_uid,
                                                                    modifier_name=md.name, bake_id=b.bake_id)
                    bpy.ops.object.geometry_node_bake_single(session_uid=o.session_uid,
                                                             modifier_name=md.name, bake_id=b.bake_id)
            o["ww_baked"] = True
            o["ww_dirty"] = False
        sc.frame_set(keep)
        self.report({'INFO'}, "Baked. Save the file")
        return {'FINISHED'}


class ROSTWW_OT_unbake(bpy.types.Operator):
    bl_idname = "rost.ww_unbake"
    bl_label = "Delete Bake"
    bl_description = "Delete the baked rain and puddles so that changes become visible"

    def execute(self, context):
        sc = context.scene
        for o in _sim_objs(sc):
            md = o.modifiers["Wet Weather"]
            with context.temp_override(object=o, active_object=o, selected_objects=[o]):
                for b in md.bakes:
                    bpy.ops.object.geometry_node_bake_delete_single(session_uid=o.session_uid,
                                                                    modifier_name=md.name, bake_id=b.bake_id)
            o["ww_baked"] = False
            o["ww_dirty"] = False
        return {'FINISHED'}


class ROSTWW_OT_remove(bpy.types.Operator):
    bl_idname = "rost.ww_remove"
    bl_label = "Remove Wet Weather"
    bl_description = "Delete everything Wet Weather made in this scene (the model is not changed)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in _objs(context.scene):
            me = o.data
            bpy.data.objects.remove(o)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
        c = bpy.data.collections.get(COLL)
        if c is not None and not c.objects:
            bpy.data.collections.remove(c)
        context.scene.rost_ww.sources = ""
        return {'FINISHED'}


# ---------------------------------------------------------------- panel
class ROSTWW_PT_panel(bpy.types.Panel):
    bl_label = "Wet Weather"
    bl_idname = "ROSTWW_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Rost Tools"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        sc = context.scene
        p = sc.rost_ww
        l = self.layout
        made = bool(_objs(sc, "rain"))
        if context.mode == 'PAINT_WEIGHT' and context.active_object and context.active_object.get(ROLE) == "puddle_mask":
            l.label(text="White = puddle. Keep away from edges", icon='BRUSH_DATA')
            l.operator("rost.ww_paint_done", icon='CHECKMARK')
            return
        col = l.column(align=True)
        col.prop(p, "camera_only")
        col.prop(p, "max_edge")
        if not made:
            l.operator("rost.ww_add", icon='MOD_FLUID')
            l.label(text="Select the whole model first")
            return
        row = l.row(align=True)
        row.operator("rost.ww_add", text="Make it Rain (new model)", icon='MOD_FLUID')
        row.operator("rost.ww_update", text="", icon='FILE_REFRESH')

        box = l.box().column(align=True)
        box.label(text="Rain", icon='MOD_FLUID')
        box.prop(p, "start")
        box.prop(p, "angle")
        box.prop(p, "direction")
        box.separator()
        box.prop(p, "density")
        box.prop(p, "side_density")
        box.prop(p, "drop_size")
        box.prop(p, "side_drop_size")
        box.separator()
        box.prop(p, "critical")
        box.prop(p, "side_critical")
        box.prop(p, "merge")
        box.prop(p, "hanging")
        box.prop(p, "trails")
        box.prop(p, "crowns")
        if p.drop_size > p.critical:
            box.label(text="Top drops bigger than 'Runs from size' run at once", icon='INFO')

        box = l.box().column(align=True)
        box.prop(p, "use_mist")
        sub = box.column(align=True)
        sub.active = p.use_mist
        sub.prop(p, "mist_amount")
        sub.prop(p, "mist_density")
        sub.prop(p, "mist_height")

        box = l.box().column(align=True)
        box.label(text="Puddles", icon='MATFLUID')
        if _one(sc, "puddle") is None:
            box.operator("rost.ww_puddles", icon='ADD')
        else:
            box.operator("rost.ww_paint", icon='BRUSH_DATA')
            box.prop(p, "puddle_growth")
            box.prop(p, "puddle_wall")

        box = l.box().column(align=True)
        sims = _sim_objs(sc)
        baked = sims and all(o.get("ww_baked") for o in sims)
        dirty = any(o.get("ww_dirty") for o in sims)
        if dirty:
            box.label(text="Settings changed: Delete Bake, then Bake All", icon='ERROR')
        elif baked:
            box.label(text="Baked", icon='CHECKMARK')
        else:
            box.label(text="Not baked: bake before rendering", icon='INFO')
        row = box.row(align=True)
        row.operator("rost.ww_bake", icon='RENDER_ANIMATION')
        row.operator("rost.ww_unbake", icon='TRASH')
        l.operator("rost.ww_remove", icon='X')


_classes = (ROSTWW_Settings, ROSTWW_OT_add, ROSTWW_OT_update, ROSTWW_OT_puddles, ROSTWW_OT_paint,
            ROSTWW_OT_paint_done, ROSTWW_OT_bake, ROSTWW_OT_unbake, ROSTWW_OT_remove, ROSTWW_PT_panel)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.rost_ww = PointerProperty(type=ROSTWW_Settings)


def unregister():
    del bpy.types.Scene.rost_ww
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
