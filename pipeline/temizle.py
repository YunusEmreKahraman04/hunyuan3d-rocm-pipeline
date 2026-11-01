# Aşama 3: Blender'da sadeleştirme ve Unity için dışa aktarma.
# Kullanım: blender -b --python temizle.py -- <is_klasoru> <cikti_klasoru> <hedef_ucgen> [yukseklik_m]
# <is>/<ad>/doku/textured.obj -> <cikti>/<ad>/<ad>.glb, <ad>.fbx, onizleme.png
# yukseklik_m verilirse model o yüksekliğe ölçeklenir (0 = dokunma).
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1:]
IS, CIKTI = Path(args[0]), Path(args[1])
HEDEF_UCGEN = int(args[2])
YUKSEKLIK = float(args[3]) if len(args) > 3 else 0.0


def ucgen_sayisi(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


def onizleme(obj, yol):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x, scene.render.resolution_y = 1024, 512
    boyut = max(obj.dimensions)
    merkez = Vector((0, 0, obj.dimensions.z / 2))
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = boyut * 2.6
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    # Önden ve arkadan, yan yana: ikinci kopya modeli 180° döndürüp yana koy
    kopya = obj.copy()
    kopya.data = obj.data
    scene.collection.objects.link(kopya)
    obj.location.x, kopya.location.x = -boyut * 0.6, boyut * 0.6
    kopya.rotation_euler.z += math.pi
    cam.location = merkez + Vector((0, -boyut * 4, boyut * 0.8))
    cam.rotation_euler = (merkez - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(yol)
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(kopya)
    bpy.data.objects.remove(cam)
    obj.location.x = 0


isler = sorted(d for d in IS.iterdir() if (d / "doku" / "textured.obj").exists())
for d in isler:
    ad = d.name
    hedef = CIKTI / ad
    if (hedef / f"{ad}.fbx").exists():
        continue
    hedef.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=str(d / "doku" / "textured.obj"))
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.objects.active = objs[0]
    for o in objs:
        o.select_set(True)
    if len(objs) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    obj.name = ad
    once = ucgen_sayisi(obj)

    # Sadeleştir (UV'ler ve doku korunur)
    if once > HEDEF_UCGEN:
        mod = obj.modifiers.new("Decimate", "DECIMATE")
        mod.ratio = HEDEF_UCGEN / once
        bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Ölçek ve orijin: orijin tabanın ortasında, model yerde dursun (Unity'de yerleştirmesi kolay)
    pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    if YUKSEKLIK > 0:
        s = YUKSEKLIK / (hi.z - lo.z)
        obj.scale = (s, s, s)
        bpy.ops.object.transform_apply(scale=True)
        lo, hi = lo * s, hi * s
    taban = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    obj.data.transform(Matrix.Translation(-taban))
    obj.location = (0, 0, 0)
    sonra = ucgen_sayisi(obj)

    bpy.ops.export_scene.gltf(filepath=str(hedef / f"{ad}.glb"), use_selection=False)
    bpy.ops.export_scene.fbx(filepath=str(hedef / f"{ad}.fbx"), path_mode="COPY", embed_textures=True,
                             apply_scale_options="FBX_SCALE_ALL", axis_forward="-Z", axis_up="Y")
    onizleme(obj, hedef / "onizleme.png")
    print(f"[temizle] {ad}: {once} -> {sonra} üçgen, boyut {tuple(round(x, 3) for x in obj.dimensions)}", flush=True)
