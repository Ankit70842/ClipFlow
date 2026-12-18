"""Blender-side authored 3D story set. Runs with Blender's bundled Python only.

One reusable character, articulated joints, physically lit sets and continuous
camera/blocking per narrative beat. No external textures, assets or fonts.
"""
import bpy
from mathutils import Vector
import math
import random
import json
import sys
from pathlib import Path
import time

random.seed(12)
args=sys.argv[sys.argv.index('--')+1:]
config=json.loads(Path(args[0]).read_text(encoding='utf8'))
out=Path(config['folder']);out.mkdir(parents=True,exist_ok=True)
timing=json.loads((out/'story-timing.json').read_text(encoding='utf8'))
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
scene=bpy.context.scene
scene.render.engine='BLENDER_EEVEE_NEXT'
scene.render.resolution_x=config.get('width',1080);scene.render.resolution_y=config.get('height',1920)
scene.render.resolution_percentage=100
scene.render.fps=24
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB'
scene.render.film_transparent=False
scene.render.threads_mode='FIXED';scene.render.threads=4
scene.eevee.taa_render_samples=config.get('samples',48)
scene.view_settings.view_transform='AgX'
scene.world.color=(.08,.08,.08)
scene.world.use_nodes=True
scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.065,.105,.19,1)
scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.5
scene.use_nodes=True
nodes=scene.node_tree.nodes;nodes.clear()
r=nodes.new('CompositorNodeRLayers');glow=nodes.new('CompositorNodeGlare');glow.glare_type='FOG_GLOW';glow.quality='HIGH';glow.threshold=1.5
comp=nodes.new('CompositorNodeComposite');scene.node_tree.links.new(r.outputs['Image'],glow.inputs['Image']);scene.node_tree.links.new(glow.outputs['Image'],comp.inputs['Image'])

def mat(name,color,metal=0,rough=.4,emission=0,texture=False):
    m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);m.use_nodes=True
    p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*color,1)
    p.inputs['Metallic'].default_value=metal;p.inputs['Roughness'].default_value=rough
    if emission:
        p.inputs['Emission Color'].default_value=(*color,1);p.inputs['Emission Strength'].default_value=emission
    if texture:
        n=m.node_tree.nodes.new('ShaderNodeTexNoise');n.inputs['Scale'].default_value=7;n.inputs['Detail'].default_value=4
        bump=m.node_tree.nodes.new('ShaderNodeBump');bump.inputs['Strength'].default_value=.22;bump.inputs['Distance'].default_value=.09
        m.node_tree.links.new(n.outputs['Fac'],bump.inputs['Height']);m.node_tree.links.new(bump.outputs['Normal'],p.inputs['Normal'])
    return m

copper=mat('Weathered warm copper',(.4,.17,.065),.72,.29,texture=True)
edge=mat('Worn brass edges',(.68,.4,.16),.8,.23)
dark=mat('Midnight enamel',(.022,.047,.07),.6,.26)
rubber=mat('Joint rubber',(.027,.035,.043),.12,.65)
glass=mat('Obsidian lens glass',(.008,.025,.038),.55,.15)
cyan=mat('Soft aquamarine optic',(.12,.7,.85),.2,.2,1.8)
warm=mat('Living amber spark',(1,.38,.055),.2,.25,5)
white=mat('Ivory painted brick',(.48,.49,.43),.05,.72,texture=True)
red=mat('Faded vermilion',(.38,.055,.035),.1,.55,texture=True)
stone=mat('Wet basalt',(.07,.105,.12),.16,.47,texture=True)
wood=mat('Weathered oak planks',(.12,.075,.044),.1,.6,texture=True)
watermat=mat('Atlantic midnight water',(.018,.065,.095),.65,.24,texture=True)
foam=mat('Moonlit sea foam',(.22,.4,.43),.25,.44)
scarfmat=mat('Saffron woven scarf',(.65,.14,.03),.05,.7,texture=True)

def finish(obj,name,material,parent=None):
    obj.name=name
    if material:obj.data.materials.append(material)
    if parent:obj.parent=parent
    return obj

def box(name,loc,scale,material,bevel=.06,parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc);o=bpy.context.object;o.scale=scale
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if bevel:
        mod=o.modifiers.new('Crafted rounded edges','BEVEL');mod.width=bevel;mod.segments=3
        mod=o.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return finish(o,name,material,parent)

def sphere(name,loc,scale,material,parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=12,location=loc);o=bpy.context.object;o.scale=scale
    for p in o.data.polygons:p.use_smooth=True
    return finish(o,name,material,parent)

def cyl(name,loc,radius,depth,material,parent=None,vertices=48):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=radius,depth=depth,location=loc);o=bpy.context.object
    bevel=o.modifiers.new('Machined rim','BEVEL');bevel.width=.035;bevel.segments=2
    o.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return finish(o,name,material,parent)

def rod(name,a,b,radius,material,parent=None):
    a,b=Vector(a),Vector(b);o=cyl(name,(a+b)/2,radius,(b-a).length,material,parent,16)
    o.rotation_euler=(b-a).to_track_quat('Z','Y').to_euler();return o

def torus(name,loc,major,minor,material,parent=None):
    bpy.ops.mesh.primitive_torus_add(major_radius=major,minor_radius=minor,major_segments=48,minor_segments=8,location=loc)
    return finish(bpy.context.object,name,material,parent)

def empty(name,loc=(0,0,0),parent=None):
    o=bpy.data.objects.new(name,None);scene.collection.objects.link(o);o.location=loc;o.parent=parent;return o

def light(name,loc,color,power,size=4,kind='AREA',target=None):
    d=bpy.data.lights.new(name,kind);d.energy=power;d.color=color
    if kind=='AREA':d.shape='DISK';d.size=size
    if kind=='POINT':d.shadow_soft_size=size
    o=bpy.data.objects.new(name,d);scene.collection.objects.link(o);o.location=loc
    if target:o.rotation_euler=(Vector(target)-o.location).to_track_quat('-Z','Y').to_euler()
    return o

# Articulated original keeper: copper dome, single binocular visor, hand-built details.
robot=empty('Keeper rig')
body=empty('Torso suspension',(0,0,.83),robot)
box('Copper torso',(0,0,.0),(.82,.57,.8),copper,.15,body)
box('Dark chest plate',(0,-.302,.04),(.56,.07,.5),dark,.08,body)
chest=torus('Heart socket',(0,-.36,.05),.15,.036,edge,body);chest.rotation_euler[0]=math.pi/2
heart=sphere('Amber heart',(0,-.385,.05),(.12,.055,.12),warm,body)
for x in [-.31,.31]:
    for z in [-.29,.29]:
        bolt=cyl('Copper rivet',(x,-.3,z),.035,.04,edge,body,12);bolt.rotation_euler[0]=math.pi/2
head=empty('Head gimbal',(0,0,.65),body)
sphere('Copper head',(0,0,0),(.57,.4,.46),copper,head)
sphere('Visor',(0,-.3,.015),(.49,.18,.31),glass,head)
eyes=[]
for x in [-.2,.2]:
    e=sphere('Expressive optic',(x,-.467,.04),(.09,.029,.12),cyan,head);eyes.append(e)
    ring=torus('Lens housing',(x,-.458,.04),.125,.018,edge,head);ring.rotation_euler[0]=math.pi/2
for x in [-.54,.54]:
    cap=cyl('Audio receiver',(x,0,0),.16,.13,dark,head);cap.rotation_euler[1]=math.pi/2
    cap=cyl('Receiver brass cap',(x*1.1,0,0),.1,.025,edge,head);cap.rotation_euler[1]=math.pi/2
rod('Antenna',(0,.05,.38),(.15,.1,.75),.018,edge,head)
sphere('Antenna LED',(.15,.1,.75),(.045,)*3,warm,head)
scarf=torus('Scarf collar',(0,0,.43),.32,.105,scarfmat,body)
tail=box('Scarf trailing fabric',(.25,.27,.2),(.23,.1,.65),scarfmat,.04,body)
arms=[];legs=[]
for side in [-1,1]:
    a=empty('Shoulder hinge',(side*.53,0,.24),body);arms.append(a)
    sphere('Shoulder ball',(0,0,0),(.15,)*3,rubber,a)
    cyl('Upper arm',(0,0,-.23),.11,.37,copper,a)
    sphere('Elbow',(0,0,-.45),(.12,)*3,rubber,a)
    box('Gauntlet',(0,-.025,-.61),(.23,.27,.28),edge,.08,a)
    for dx in [-.07,.07]:box('Articulated fingers',(dx,-.09,-.77),(.07,.09,.18),dark,.035,a)
    l=empty('Hip hinge',(side*.23,0,.41),robot);legs.append(l)
    sphere('Hip joint',(0,0,0),(.13,)*3,rubber,l)
    cyl('Leg piston',(0,0,-.19),.095,.32,copper,l)
    box('Boot',(0,-.09,-.36),(.3,.43,.17),dark,.07,l)
    box('Boot toe trim',(0,-.28,-.34),(.25,.04,.07),edge,.018,l)

# Exterior: sculpted rock island, wet ocean, timber bridge, masonry lighthouse.
environment_before=set(bpy.data.objects)
exterior=[]
for i in range(34):
    x=random.uniform(-4,4);y=random.uniform(-2,10)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2,radius=1,location=(x,y,-1.25));rock=finish(bpy.context.object,'Cliff basalt',stone)
    rock.scale=(random.uniform(1,2.4),random.uniform(1,2.2),random.uniform(.5,1.2))
    rock.rotation_euler=(random.random(),random.random(),random.random())
for j in range(23):
    y=-3+j*.54
    for x in [-.55,0,.55]:
        o=box('Wet path cobble',(x+random.uniform(-.05,.05),y,-.07),(.5,.47,.15),stone,.07)
        o.rotation_euler[2]=random.uniform(-.08,.08)
bridge_planks=[]
for j in range(16):
    y=-4+j*.36
    if j==9:continue
    plank=box('Bridge plank',(0,y,.04),(2,.32,.14),wood,.035)
    plank.rotation_euler[1]=random.uniform(-.025,.025)
    bridge_planks.append((plank,y))
    if j%3==0:
        for x in [-1,1]:
            rod('Bridge post',(x,y,0),(x,y,1.02),.055,wood)
            if j<15:rod('Bridge rope',(x,y,1),(x,y+1.08,.94),.021,dark)

tower=(0,7)
for level in range(9):
    z=level*.63+.25;radius=1.33-level*.037
    cyl('Lighthouse masonry band',(0,7,z),radius,.63,white if level%3!=1 else red,vertices=64)
    # Mortar seams and offset weathered blocks add human scale.
    for j in range(12):
        a=j*math.tau/12+(level%2)*.26
        o=box('Masonry seam',(math.sin(a)*radius,7+math.cos(a)*radius,z),(.014,.025,.53),stone,.005)
        o.rotation_euler[2]=-a
for z in [1.6,3.1,4.7]:
    box('Window surround',(0,5.78,z),(.49,.13,.72),stone,.13)
    box('Dark window',(0,5.69,z),(.31,.05,.52),glass,.09)
cyl('Gallery base',(0,7,5.9),1.65,.2,dark)
for j in range(12):
    a=j*math.tau/12
    rod('Balcony rail post',(1.5*math.cos(a),7+1.5*math.sin(a),5.9),(1.5*math.cos(a),7+1.5*math.sin(a),6.55),.035,edge)
torus('Balcony handrail',(0,7,6.55),1.5,.04,edge)
for j in range(8):
    a=j*math.tau/8
    rod('Lantern mullion',(1.15*math.cos(a),7+1.15*math.sin(a),6),(1.15*math.cos(a),7+1.15*math.sin(a),7.4),.065,dark)
cyl('Lantern roof lip',(0,7,7.4),1.5,.15,dark)
bpy.ops.mesh.primitive_cone_add(vertices=64,radius1=1.48,radius2=.12,depth=.85,location=(0,7,7.9));finish(bpy.context.object,'Copper lantern roof',copper)
rod('Roof finial',(0,7,8.3),(0,7,8.95),.045,edge)
exterior_lamp=sphere('Lighthouse sleeping lens',(0,7,6.7),(.55,.55,.7),warm)

# True wave mesh, layered foam and distant navigation vessel.
verts=[];faces=[];N=100
for j in range(N):
    for i in range(N):verts.append(((i-N/2)*.9,(j-N/2)*.9,-1.7))
for j in range(N-1):
    for i in range(N-1):k=j*N+i;faces.append((k,k+1,k+1+N,k+N))
mesh=bpy.data.meshes.new('Ocean grid');mesh.from_pydata(verts,[],faces);mesh.update()
ocean=bpy.data.objects.new('Animated rolling sea',mesh);scene.collection.objects.link(ocean);ocean.data.materials.append(watermat)
for p in mesh.polygons:p.use_smooth=True
foam_objects=[]
for i in range(65):
    x=random.uniform(-18,18);y=random.uniform(-20,18)
    if abs(x)<4 and -4<y<12:continue
    o=box('Sea foam crest',(x,y,-1.4),(random.uniform(.3,1.5),.025,.015),foam,.01);foam_objects.append(o)
ship=empty('Returning vessel',(5,-10,-1.2))
sphere('Hull',(0,0,0),(.72,2.1,.56),red,ship)
box('Deck',(0,0,.32),(1.22,3.6,.12),wood,.1,ship)
box('Wheelhouse',(0,.5,.85),(.9,.9,.9),dark,.07,ship)
box('Lit wheelhouse glass',(0,-.0,.9),(.65,.03,.34),warm,.025,ship)
rod('Mast',(0,.4,1.3),(0,.4,3),.045,edge,ship)
rod('Cross boom',(-.8,.4,2.6),(.8,.4,2.6),.025,edge,ship)
for y in [-1.5,1.5]:
    for x in [-.5,.5]:rod('Deck rail',(x,y,.35),(x,y,.75),.025,edge,ship)

exterior_members=set(bpy.data.objects)-environment_before
exterior_members.discard(ocean)
# Layered clouds replace the flat horizon; moonlight breaks through a narrow opening.
cloudmat=mat('Storm cloud charcoal',(.065,.09,.13),0,1,texture=True)
for i in range(15):
    o=sphere('Layered storm cloud',(-18+i*2.6,20+random.uniform(-3,5),8+random.uniform(0,6)),(4.5,2.5,1),cloudmat)
    exterior_members.add(o)
moon=sphere('Veiled moon',(-9,24,15),(1.2,)*3,mat('Moon silver',(.5,.64,.79),0,.9,1.2));exterior_members.add(moon)
# Interior lantern room, separate set with windows onto the sea.
interior_before=set(bpy.data.objects)
I=Vector((32,0,0))
cyl('Lantern room floor',I+Vector((0,0,-.12)),3.8,.25,dark,vertices=64)
for j in range(24):
    a=j*math.tau/24
    rod('Floor radial seam',I+Vector((.9*math.cos(a),.9*math.sin(a),.015)),I+Vector((3.7*math.cos(a),3.7*math.sin(a),.015)),.012,edge)
for j in range(12):
    a=j*math.tau/12;x,y=3.6*math.cos(a),3.6*math.sin(a)
    rod('Lantern window frame',I+Vector((x,y,0)),I+Vector((x,y,4.7)),.085,dark)
torus('Window sill',I+Vector((0,0,.5)),3.6,.09,copper)
torus('Window top rail',I+Vector((0,0,4.5)),3.6,.12,copper)
machine=empty('Beacon mechanism',I+Vector((0,1,0)))
cyl('Heavy pedestal',(0,0,.52),.7,1.04,copper,machine)
for z in [.15,.82,1.12]:torus('Pedestal machined rib',(0,0,z),.71,.05,edge,machine)
box('Heart receptacle',(0,-.57,1.18),(.6,.3,.5),dark,.06,machine)
socket=torus('Empty heart socket',(0,-.74,1.18),.18,.04,edge,machine);socket.rotation_euler[0]=math.pi/2
beacon=sphere('Fresnel heart lens',(0,0,2.17),(.58,.58,.85),warm,machine)
for z in [1.45+i*.13 for i in range(12)]:torus('Fresnel glass rings',(0,0,z),.62,.027,edge,machine)
for a in [0,math.pi/2,math.pi,math.pi*1.5]:rod('Lens cage',(math.cos(a)*.8,math.sin(a)*.8,1.15),(math.cos(a)*.8,math.sin(a)*.8,3.15),.035,dark,machine)
torus('Lens cage crown',(0,0,3.15),.85,.06,copper,machine)
transfer=sphere('Gifted heart',(32,-.55,1.13),(.14,)*3,warm)
lampglow=light('Beacon radiance',(32,1,2.1),(1,.4,.1),0,1,'POINT')
light('Window moonlight',(29,-2,5),(.25,.53,1),800,5,target=(32,0,1))
light('Interior warm edge',(35,2,4),(1,.42,.15),900,3,target=(32,0,1))
interior_members=set(bpy.data.objects)-interior_before
light('Exterior moon softbox',(-4,-3,10),(.26,.48,1),1900,8,target=(0,2,0))
light('Exterior copper rim',(4,4,7),(1,.46,.2),1600,5,target=(0,0,1))
fill=light('Character soft key',(0,-3,3),(1,.7,.4),250,3,target=(0,0,1))
heartlight=light('Keeper heart light',(0,-.5,1), (1,.34,.08),32,.25,'POINT')
beaconlight=light('Exterior beacon light',(0,7,6.7),(1,.5,.16),0,1,'POINT')
# A slowly rotating optical beam is visible in the rain, with a warm pool on the waves.
beam_material=bpy.data.materials.new('Atmospheric beacon shaft');beam_material.use_nodes=True
bn=beam_material.node_tree.nodes;bn.clear();bo=bn.new('ShaderNodeOutputMaterial');bv=bn.new('ShaderNodeVolumePrincipled')
bv.inputs['Density'].default_value=.025;bv.inputs['Color'].default_value=(1,.58,.22,1)
bv.inputs['Emission Color'].default_value=(1,.4,.08,1);bv.inputs['Emission Strength'].default_value=.25
beam_material.node_tree.links.new(bv.outputs['Volume'],bo.inputs['Volume'])
bpy.ops.mesh.primitive_cone_add(vertices=48,radius1=.13,radius2=2,depth=15)
beam=finish(bpy.context.object,'Sweeping atmospheric beacon',beam_material)
spot=light('Ocean searchlight',(0,7,6.7),(1,.56,.2),1800,1,'SPOT');spot.data.spot_size=.5;spot.data.spot_blend=.5

# Rain streaks move through the set; foreground catches highlights and establishes scale.
rain=[]
rainmat=mat('Rain silver',(.25,.43,.58),.2,.3, .2)
for i in range(140):
    x=random.uniform(-6,6);y=random.uniform(-6,10);z=random.uniform(0,9)
    o=rod('Rain streak',(x,y,z),(x+.035,y,z-.22),.006,rainmat);rain.append((o,x,y,z))

bpy.ops.object.camera_add();camera=bpy.context.object;camera.name='Story camera';scene.camera=camera
camera.data.lens=40;camera.data.clip_end=180
focus=empty('Camera focus');camera.data.dof.use_dof=True;camera.data.dof.focus_object=focus;camera.data.dof.aperture_fstop=3.2

def lerp(a,b,t):return Vector(a).lerp(Vector(b),t)
def smooth(t):return t*t*(3-2*t)
def animate(t):
    idx=len(timing['shots'])-1
    for i,s in enumerate(timing['shots']):
        if t<s['end']:idx=i;break
    s=timing['shots'][idx];p=max(0,min(1,(t-s['start'])/(s['end']-s['start'])));u=smooth(p)
    beat=s['scene'];interior=beat in ['climb','choice','gift']
    for o in interior_members:o.hide_render=not interior
    for o in exterior_members:o.hide_render=interior
    robot.location=(32,-1.15,0) if interior else (0,0,0)
    robot.rotation_euler=(0,0,0)
    for a in arms:a.rotation_euler=(0,0,0)
    for l in legs:l.rotation_euler=(0,0,0)
    body.location.z=.85;head.rotation_euler=(0,0,0);eyes[0].scale.z=.12;eyes[1].scale.z=.12
    # All visibility and illumination are reset on every frame: random access/resume is deterministic.
    active=beat in ['gift','beacon']
    exterior_lamp.hide_render=not active;beacon.hide_render=not active;transfer.hide_render=beat!='gift'
    lampglow.data.energy=(90+500*u) if beat=='gift' else 0
    beaconlight.data.energy=1300 if beat=='beacon' else 0
    direction=Vector((math.cos(-1.5+u*.75),math.sin(-1.5+u*.75),-.16)).normalized()
    beam.location=Vector((0,7,6.7))+direction*7.5;beam.rotation_euler=direction.to_track_quat('Z','Y').to_euler();beam.hide_render=beat!='beacon'
    spot.rotation_euler=direction.to_track_quat('-Z','Y').to_euler();spot.hide_render=beat!='beacon'
    heart.hide_render=active
    heartlight.data.energy=0 if active else 22
    for o,x,y,z in rain:o.hide_render=interior;o.location=(x,y,(z-t*5)%10)
    tail.rotation_euler=(.25+math.sin(t*5)*.13,math.sin(t*3)*.2,.12)
    walking=False
    if beat=='spark':
        robot.location=(0,-1,0)
        head.rotation_euler=(.12,0,.12*math.sin(t))
        arms[1].rotation_euler[0]=-.7;arms[1].rotation_euler[1]=-.3
        pos=lerp((1.9,-4.4,2.1),(1.25,-3.5,1.9),u);target=(0,-1,1.16);lens=52
    elif beat=='harbor':
        robot.location=(0,-1,0);robot.rotation_euler.z=2.5
        pos=lerp((8,-16,3.2),(7,-14,2.8),u);target=(4,-8,.15);lens=37
    elif beat=='bridge':
        walking=True;robot.location=(0,-3.2+p*4.4,0)
        robot.rotation_euler.z=math.pi
        pos=Vector((2.6,robot.location.y-3.8,1.65));target=robot.location+Vector((0,0,.95));lens=43
        head.rotation_euler.z=math.sin(t*1.5)*.13
    elif beat=='climb':
        walking=p<.7;robot.location=(32,-2+p*1.1,0);robot.rotation_euler.z=math.pi
        head.rotation_euler.x=-.25*u
        pos=lerp((29.7,-4.3,2.3),(30.4,-3.5,2.0),u);target=(32,-.3,1.4);lens=37
    elif beat=='choice':
        robot.rotation_euler.z=-.1
        head.rotation_euler.x=.1+u*.2;head.rotation_euler.z=-.2+u*.3
        arms[1].rotation_euler=(.0,-.55,-.12)
        pos=lerp((33.5,-4.4,2.0),(32.9,-3.55,1.72),u);target=(32,-1.15,1.12);lens=57
    elif beat=='gift':
        robot.rotation_euler.z=math.pi
        arms[0].rotation_euler.x=-1.1*u;arms[1].rotation_euler.x=-1.1*u
        transfer.location=lerp((32,-1.45,1),(32,.23,1.18),u)
        head.rotation_euler.x=.12*u
        for e in eyes:e.scale.z=.12*(1-.8*u)
        body.location.z=.85-.09*u
        pos=lerp((34.7,-3.1,2.6),(34,-2.3,2.2),u);target=(32,.15,1.6);lens=43
    else:
        robot.location=(0,7,5.95);robot.scale=(.7,)*3;robot.rotation_euler.z=-.25
        pos=lerp((-7,-7,5),(-9,-10,6.4),u);target=(0,6,4.25);lens=38
    if beat!='beacon':robot.scale=(1,1,1)
    if walking:
        cycle=math.sin(t*7.5);body.location.z+=.045*abs(cycle)
        for i,l in enumerate(legs):l.rotation_euler.x=cycle*.4*(-1 if i else 1)
        for i,a in enumerate(arms):a.rotation_euler.x=cycle*.28*(1 if i else -1)
        head.rotation_euler.z+=cycle*.035
    for plank,y in bridge_planks:plank.rotation_euler[0]=.025*math.sin(t*9+y*2) if beat=='bridge' else 0
    blink=(t%4.7)<.12
    if blink:
        for e in eyes:e.scale.z=.025
    camera.location=pos;focus.location=target;camera.rotation_euler=(Vector(target)-camera.location).to_track_quat('-Z','Y').to_euler();camera.data.lens=lens
    fill.location=robot.location+Vector((1,-3,3));fill.rotation_euler=(robot.location+Vector((0,0,1))-fill.location).to_track_quat('-Z','Y').to_euler()
    heartlight.location=robot.location+Vector((0,-.45,1))
    ship.location=(5-.045*t,-10+.045*t,-1.22+math.sin(t*1.4)*.12);ship.rotation_euler=(math.sin(t*1.1)*.035,math.sin(t)*.035,-.25)
    for v,base in zip(mesh.vertices,verts):
        x,y,_=base;v.co.z=-1.7+.15*math.sin(x*.8+t*1.3)+.1*math.sin(y*1.4+t*1.1)
    for i,o in enumerate(foam_objects):o.location.z=-1.53+.1*math.sin(t*1.2+i)

def frame_handler(s):animate((s.frame_current-1)/24)
bpy.app.handlers.frame_change_pre.append(frame_handler)
scene.frame_start=1;scene.frame_end=math.ceil(timing['duration']*24)
mode=config.get('mode','render');start=time.monotonic()
results=[]
if mode=='preview':
    for i,s in enumerate(timing['shots']):
        t=(s['start']+s['end'])/2;scene.frame_set(round(t*24)+1)
        scene.render.filepath=str(out/f'preview-{i+1}.png');before=time.monotonic();bpy.ops.render.render(write_still=True)
        results.append({'scene':s['scene'],'seconds':time.monotonic()-before,'path':scene.render.filepath})
elif mode=='benchmark':
    scene.frame_set(50)
    for engine in ['BLENDER_EEVEE_NEXT','CYCLES']:
        scene.render.engine=engine
        if engine=='CYCLES':
            scene.cycles.samples=24;scene.cycles.use_denoising=True
            prefs=bpy.context.preferences.addons['cycles'].preferences
            try:
                prefs.compute_device_type='OPTIX';prefs.get_devices()
                for device in prefs.devices:device.use=device.type=='OPTIX'
                scene.cycles.device='GPU'
            except Exception:scene.cycles.device='CPU'
        scene.render.filepath=str(out/f'benchmark-{engine}.png');before=time.monotonic();bpy.ops.render.render(write_still=True)
        results.append({'engine':engine,'seconds':time.monotonic()-before,'width':scene.render.resolution_x,'height':scene.render.resolution_y})
else:
    scene.render.filepath=str(out/'frames'/'frame-');(out/'frames').mkdir(exist_ok=True)
    # Resume only complete PNG frames; preserves expensive completed work after a stop.
    for frame in range(scene.frame_start,scene.frame_end+1):
        path=out/'frames'/f'frame-{frame:04d}.png'
        if path.exists() and path.stat().st_size>1000:continue
        scene.frame_set(frame);scene.render.filepath=str(path);bpy.ops.render.render(write_still=True)
        if frame%24==0:(out/'render-progress.json').write_text(json.dumps({'frame':frame,'total':scene.frame_end,'seconds':time.monotonic()-start}))
(out/f'blender-{mode}.json').write_text(json.dumps({'seconds':time.monotonic()-start,'frames':scene.frame_end,'results':results},indent=2))
