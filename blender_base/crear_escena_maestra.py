"""
Crea escena_maestra.blend: escena cinematografica vertical 1080x1920
con iluminacion de 3 puntos, fondo con profundidad, camara 50 mm + DOF,
punto de anclaje SujetoPrincipal y Eevee optimizado para render rapido.

Uso:
    blender --background --python blender_base/crear_escena_maestra.py
    blender --background --python blender_base/crear_escena_maestra.py -- --out /ruta/personalizada.blend
"""

import sys
import math
import bpy
import mathutils

# --- Argumento opcional de salida ---
argv = sys.argv
out_path = None
if "--" in argv:
    extra = argv[argv.index("--") + 1:]
    for i, a in enumerate(extra):
        if a == "--out" and i + 1 < len(extra):
            out_path = extra[i + 1]

if out_path is None:
    # Ruta relativa al .blend de salida: se guarda junto a este script
    import pathlib
    out_path = str(pathlib.Path(__file__).parent / "escena_maestra.blend")


# ============================================================
# 1. LIMPIAR ESCENA
# ============================================================
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "EscenaMaestra"


# ============================================================
# 2. RENDER: 1080x1920, Eevee, calidad rapida
# ============================================================
render = scene.render
render.engine = "BLENDER_EEVEE_NEXT" if hasattr(bpy.types, "EEVEE_NEXT") else "BLENDER_EEVEE"
render.resolution_x = 1080
render.resolution_y = 1920
render.resolution_percentage = 100
render.fps = 30
render.film_transparent = False

eevee = scene.eevee
eevee.taa_render_samples = 64        # calidad suficiente, rapido
eevee.taa_samples = 16               # viewport interactivo
eevee.use_bloom = True
eevee.bloom_intensity = 0.05
eevee.use_ssr = True                 # reflejos de pantalla
eevee.ssr_quality = 0.5
eevee.use_soft_shadows = True
eevee.shadow_cube_size = "1024"
eevee.shadow_cascade_size = "1024"
eevee.use_gtao = True               # occlusion ambiental
eevee.gtao_quality = 0.5


# ============================================================
# 3. FONDO CON PROFUNDIDAD
# ============================================================
# Plano de fondo lejano (backdrop)
bpy.ops.mesh.primitive_plane_add(size=12, location=(0, 4, 0))
fondo = bpy.context.object
fondo.name = "Fondo_Backdrop"
fondo.rotation_euler = (math.radians(90), 0, 0)

mat_fondo = bpy.data.materials.new(name="Mat_Fondo")
mat_fondo.use_nodes = True
nodes_f = mat_fondo.node_tree.nodes
nodes_f.clear()
out_f = nodes_f.new("ShaderNodeOutputMaterial")
bg_f = nodes_f.new("ShaderNodeBsdfDiffuse")
bg_f.inputs["Color"].default_value = (0.03, 0.03, 0.04, 1.0)   # gris oscuro azulado
bg_f.inputs["Roughness"].default_value = 1.0
mat_fondo.node_tree.links.new(bg_f.outputs["BSDF"], out_f.inputs["Surface"])
fondo.data.materials.append(mat_fondo)

# Plano de suelo
bpy.ops.mesh.primitive_plane_add(size=12, location=(0, 0, -1.5))
suelo = bpy.context.object
suelo.name = "Fondo_Suelo"

mat_suelo = bpy.data.materials.new(name="Mat_Suelo")
mat_suelo.use_nodes = True
nodes_s = mat_suelo.node_tree.nodes
nodes_s.clear()
out_s = nodes_s.new("ShaderNodeOutputMaterial")
diff_s = nodes_s.new("ShaderNodeBsdfDiffuse")
diff_s.inputs["Color"].default_value = (0.05, 0.05, 0.06, 1.0)
mat_suelo.node_tree.links.new(diff_s.outputs["BSDF"], out_s.inputs["Surface"])
suelo.data.materials.append(mat_suelo)


# ============================================================
# 4. PUNTO DE ANCLAJE "SujetoPrincipal"
# ============================================================
bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0, 0, 0))
sujeto = bpy.context.object
sujeto.name = "SujetoPrincipal"
sujeto.empty_display_size = 0.3
sujeto.empty_display_type = "PLAIN_AXES"


# ============================================================
# 5. CAMARA 50 mm con DOF
# ============================================================
cam_data = bpy.data.cameras.new("Camara_Principal")
cam_data.lens = 50.0                 # focal 50 mm
cam_data.clip_start = 0.1
cam_data.clip_end = 100.0
cam_data.sensor_width = 36.0        # sensor full-frame

# Profundidad de campo
cam_data.dof.use_dof = True
cam_data.dof.focus_object = sujeto   # foco sobre SujetoPrincipal
cam_data.dof.aperture_fstop = 2.8   # apertura cinematografica

cam_obj = bpy.data.objects.new("Camara_Principal", cam_data)
scene.collection.objects.link(cam_obj)
cam_obj.location = (0.0, -4.5, 0.2)
cam_obj.rotation_euler = (math.radians(87), 0, 0)
scene.camera = cam_obj


# ============================================================
# 6. ILUMINACION DE 3 PUNTOS
# ============================================================

def crear_luz(nombre, tipo, energia, color, ubicacion, rotacion, radio=0.3):
    luz_data = bpy.data.lights.new(name=nombre, type=tipo)
    luz_data.energy = energia
    luz_data.color = color
    luz_data.shadow_soft_size = radio
    luz_obj = bpy.data.objects.new(nombre, luz_data)
    scene.collection.objects.link(luz_obj)
    luz_obj.location = ubicacion
    luz_obj.rotation_euler = (math.radians(rotacion[0]),
                              math.radians(rotacion[1]),
                              math.radians(rotacion[2]))
    return luz_obj


# Luz clave (key light): lateral derecha, blanca calida
crear_luz(
    nombre="Luz_Clave",
    tipo="AREA",
    energia=800,
    color=(1.0, 0.95, 0.88),
    ubicacion=(2.5, -2.5, 3.0),
    rotacion=(55, 0, 45),
    radio=0.5,
)

# Luz de relleno (fill light): lateral izquierda, mas suave y fria
crear_luz(
    nombre="Luz_Relleno",
    tipo="AREA",
    energia=200,
    color=(0.78, 0.88, 1.0),
    ubicacion=(-2.5, -2.0, 2.0),
    rotacion=(50, 0, -40),
    radio=0.8,
)

# Luz de borde / contraluz (rim light): detras del sujeto, muy brillante
crear_luz(
    nombre="Luz_Borde",
    tipo="SPOT",
    energia=500,
    color=(0.9, 0.9, 1.0),
    ubicacion=(0.5, 3.5, 3.5),
    rotacion=(-130, 0, 10),
    radio=0.15,
)
# Spot: angulo de cono
bpy.data.lights["Luz_Borde"].spot_size = math.radians(35)
bpy.data.lights["Luz_Borde"].spot_blend = 0.3


# ============================================================
# 7. WORLD: ambiente oscuro minimo
# ============================================================
world = bpy.data.worlds.new("World_Estudio")
world.use_nodes = True
world_nodes = world.node_tree.nodes
bg_node = world_nodes.get("Background")
if bg_node:
    bg_node.inputs["Color"].default_value = (0.01, 0.01, 0.015, 1.0)
    bg_node.inputs["Strength"].default_value = 0.3
scene.world = world


# ============================================================
# 8. COLECCION ORGANIZATIVA
# ============================================================
col_ilum = bpy.data.collections.new("Iluminacion_3_Puntos")
scene.collection.children.link(col_ilum)
for nombre in ("Luz_Clave", "Luz_Relleno", "Luz_Borde"):
    obj = bpy.data.objects.get(nombre)
    if obj:
        scene.collection.objects.unlink(obj)
        col_ilum.objects.link(obj)

col_fondo = bpy.data.collections.new("Fondo_Estudio")
scene.collection.children.link(col_fondo)
for nombre in ("Fondo_Backdrop", "Fondo_Suelo"):
    obj = bpy.data.objects.get(nombre)
    if obj:
        scene.collection.objects.unlink(obj)
        col_fondo.objects.link(obj)


# ============================================================
# 9. GUARDAR
# ============================================================
bpy.ops.wm.save_as_mainfile(filepath=out_path)
print(f"\n[OK] Escena guardada en: {out_path}")
print("     Contenido:")
print("       - Camara: Camara_Principal (50mm, DOF f/2.8, foco: SujetoPrincipal)")
print("       - Luces: Luz_Clave / Luz_Relleno / Luz_Borde")
print("       - Fondo: Fondo_Backdrop + Fondo_Suelo")
print("       - Ancla: SujetoPrincipal (Empty, origen 0,0,0)")
print("       - Render: Eevee 1080x1920 | 64 muestras | Bloom + SSR + GTAO")
