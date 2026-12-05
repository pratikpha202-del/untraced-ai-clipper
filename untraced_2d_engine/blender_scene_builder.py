"""Executed by Blender's Python interpreter, not imported by normal app runtime."""
import json, sys
from pathlib import Path
import bpy
from mathutils import Vector

def mat(name, color, roughness=0.86):
    m=bpy.data.materials.new(name); m.diffuse_color=(*color,1.0); m.use_nodes=True
    node=m.node_tree.nodes.get("Principled BSDF")
    if node: node.inputs["Base Color"].default_value=(*color,1.0); node.inputs["Roughness"].default_value=roughness
    return m

def cube(name, loc, scale, material, bevel=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc); o=bpy.context.object; o.name=name; o.dimensions=scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); o.data.materials.append(material)
    if bevel:
        b=o.modifiers.new("soft edges","BEVEL"); b.width=bevel; b.segments=2
    return o

def aim(obj, target):
    obj.rotation_euler=(Vector(target)-obj.location).to_track_quat("-Z","Y").to_euler()

def main(payload_path):
    p=json.loads(Path(payload_path).read_text()); kind=p["kind"]; output=p["output"]
    bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
    s=bpy.context.scene; s.render.engine="BLENDER_EEVEE_NEXT"
    s.render.resolution_x=1080; s.render.resolution_y=1920; s.render.resolution_percentage=100
    s.render.image_settings.file_format="PNG"; s.view_settings.view_transform="Standard"
    s.view_settings.look="AgX - Medium High Contrast"
    asphalt=mat("asphalt",(0.105,0.13,0.15)); ivory=mat("campus ivory",(0.79,0.75,0.66))
    concrete=mat("concrete",(0.68,0.65,0.57)); glass=mat("blue glass",(0.20,0.39,0.48),0.25)
    wood=mat("wood",(0.22,0.15,0.10)); gold=mat("lane marking",(0.88,0.78,0.53))
    greens=[mat("foliage "+str(i),c) for i,c in enumerate(((0.12,0.29,0.18),(0.20,0.39,0.23),(0.30,0.48,0.28)))]
    if kind.startswith("cafe_"):
        floor=mat("cafe floor",(0.34,0.30,0.25)); wall=mat("warm wall",(0.23,0.19,0.16))
        cube("floor",(0,0,-0.15),(16,16,0.3),floor); cube("rear wall",(0,5,3.2),(16,0.3,6.4),wall)
        for x in (-4.8,0,4.8):
            cube("window",(x,4.78,3.7),(3.1,0.08,3.0),glass,0.06)
        cube("service counter",(0,2.2,1.0),(12,1.1,1.7),wood,0.08)
        for x in (-3.5,0,3.5): cube("cafe table",(x,-2,1),(2.2,1.3,0.16),wood,0.08)
        for x in (-4.5,0,4.5):
            ld=bpy.data.lights.new("warm pendant","POINT"); ld.energy=360; ld.color=(1,0.63,0.32)
            lo=bpy.data.objects.new("pendant light",ld); s.collection.objects.link(lo); lo.location=(x,0.5,5.1)
    else:
        cube("ground",(0,0,-0.25),(24,24,0.4),concrete)
        cube("road",(0,-1.2,-0.01),(11.5,15.5,0.12),asphalt)
        for y in (-7,-4,-1,2,5): cube("lane dash",(0,y,0.065),(0.12,1,0.015),gold)
        cube("college building",(0,5.2,3.2),(10,1.1,6.4),ivory,0.08)
        cube("roof cornice",(0,4.55,6.45),(10.4,0.35,0.25),concrete,0.04)
        cube("entrance",(0,4.58,1.55),(1.8,0.08,3),wood)
        for x in (-3.6,-1.8,1.8,3.6): cube("window",(x,4.56,3.7),(1.1,0.08,1.5),glass,0.03)
        for x in (-5.4,5.4):
            cube("tree trunk",(x,1.8,1.8),(0.38,0.38,3.6),wood)
            for i,z in enumerate((3.1,4,4.7)):
                bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2,radius=1,location=(x,1.8,z))
                o=bpy.context.object; o.name="faceted foliage"; o.scale=(1.5-i*0.12,1,1.1); o.data.materials.append(greens[i])
    world=bpy.data.worlds.new("soft daylight") if not bpy.data.worlds else bpy.data.worlds[0]
    s.world=world; world.color=(0.32,0.36,0.42)
    ld=bpy.data.lights.new("large soft key","AREA"); ld.energy=1800; ld.shape="DISK"; ld.size=8
    lo=bpy.data.objects.new("large soft key",ld); s.collection.objects.link(lo); lo.location=(-5,-7,11); aim(lo,(0,1,1))
    cd=bpy.data.cameras.new("portrait perspective"); cam=bpy.data.objects.new("portrait perspective",cd)
    s.collection.objects.link(cam); cam.location=(0,-15,6.2); aim(cam,(0,1.4,2.2)); cd.type="PERSP"; cd.lens=45
    s.camera=cam; s.render.filepath=output; s.render.image_settings.color_mode="RGB"
    bpy.ops.render.render(write_still=True)

if __name__=="__main__":
    args=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    if not args: raise SystemExit("Expected scene payload JSON path after --")
    main(args[0])
