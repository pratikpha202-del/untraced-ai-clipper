# Free open-source art pipeline

## Selected tools
- Blender: 3D campus/cafeteria geometry, road planes, camera perspective, parallax, lights, shadows and rendered PNG plates.
- OpenToonz: hand-drawn 2D animation, separated body layers, Skeleton/IK rigs, Plastic mesh deformation and compositing.
- Krita: painted anime character model sheets, expressions, hair/clothing detail, props and frame-by-frame cleanup.

## Production workflow
1. Paint consistent character model sheets, expression sheets, hands, hair layers and props in Krita.
2. Separate head, torso, upper/lower arms, hands, thighs, shins, feet, hair and facial elements; rig with OpenToonz Skeleton/IK and use Plastic meshes for secondary deformation.
3. Build measured road, campus/cafe geometry, camera height/lens, trees and lighting in Blender. Render 1080x1920 background plates and depth layers.
4. Composite character sequences over Blender plates in UNTRACED. Validate occlusion, wheel-road contact, shadows, face identity, timing, audio sync and output dimensions/FPS.
5. Every imported asset must have reviewed license and attribution in the existing reusable asset catalog. No automatic unlicensed downloads or paid APIs.

## Integration state
The optional Blender bridge detects a local Blender executable and runs a bundled background-mode scene builder. The normal app does not import bpy and does not require Blender. Hosted workers without Blender use the existing Pillow fallback and explicitly report that no 3D plate was rendered. OpenToonz/Krita remain authoring tools; the engine does not claim to automate their UI or generate polished hand-drawn anime characters yet.

## Official learning references
- Blender Grease Pencil: https://docs.blender.org/manual/en/latest/grease_pencil/index.html
- Blender cameras: https://docs.blender.org/manual/en/latest/render/cameras.html
- OpenToonz skeletons: https://opentoonz.readthedocs.io/en/latest/creating_cutout_animation.html
- OpenToonz Plastic: https://opentoonz.readthedocs.io/en/latest/create_animations_using_plastic_tool.html
- Krita animation: https://docs.krita.org/en/reference_manual/dockers/animation_timeline.html
