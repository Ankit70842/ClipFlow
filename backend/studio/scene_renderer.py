"""Blender runtime: reusable cast adapters, action library and scene composer.
No story titles, dialogue or per-video shot numbers appear in animation logic.
"""
import bpy,json,sys,math,random,time
from pathlib import Path
from mathutils import Vector,Matrix,Euler
sys.path.insert(0,str(Path(__file__).parent))
from motion_timing import phases,active

ROOT=Path(__file__).resolve().parents[2]
cfg=json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf8'))
folder=Path(cfg['folder']);plan=json.loads((folder/'story-plan.json').read_text());timing=json.loads((folder/'story-timing.json').read_text());rng=random.Random(plan['seed'])
bpy.ops.wm.read_factory_settings(use_empty=True);scene=bpy.context.scene
asset=ROOT/'media/licensed/blender-snow/snow_v03.blend'
with bpy.data.libraries.load(str(asset),link=False) as (src,dst):dst.collections=['CH-snow']
for col in dst.collections:scene.collection.children.link(col)
rig=bpy.data.objects['RIG-Snow']
for image in bpy.data.images:
    if image.filepath.startswith('//'):image.filepath=str(asset.parent/image.filepath[2:])
for o in bpy.data.objects:
    if o.animation_data:o.animation_data.action=None
    for m in o.modifiers:
        if m.type=='SUBSURF':m.render_levels=min(m.render_levels,2)
# Reusable wardrobe palette variants preserve the rig's baked fabric normals.
shirt=bpy.data.materials.get('snow.shirt')
if shirt:
    color=plan['characters']['hero']['color'];rgb=tuple(int(color[i:i+2],16)/255 for i in (1,3,5))
    for node in shirt.node_tree.nodes:
        if node.type=='BSDF_PRINCIPLED':
            sock=node.inputs['Base Color']
            if sock.is_linked:
                original=sock.links[0].from_socket;shirt.node_tree.links.remove(sock.links[0]);tint=shirt.node_tree.nodes.new('ShaderNodeMixRGB');tint.blend_type='MULTIPLY';tint.inputs[0].default_value=.75;tint.inputs[2].default_value=(*rgb,1);shirt.node_tree.links.new(original,tint.inputs[1]);shirt.node_tree.links.new(tint.outputs[0],sock)
            else:sock.default_value=(*rgb,1)
scene.render.engine='BLENDER_EEVEE_NEXT';scene.eevee.taa_render_samples=cfg.get('samples',96)
scene.eevee.use_raytracing=True
scene.render.resolution_x=cfg.get('width',1080);scene.render.resolution_y=cfg.get('height',1920);scene.render.resolution_percentage=100;scene.render.fps=24
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB';scene.render.threads_mode='FIXED';scene.render.threads=4
scene.view_settings.view_transform='AgX'
scene.view_settings.look='AgX - Medium High Contrast'
scene.world=bpy.data.worlds.new('Midnight sky');scene.world.use_nodes=True;scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.055,.085,.14,1);scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.35
scene.use_nodes=True;n=scene.node_tree.nodes;n.clear();rl=n.new('CompositorNodeRLayers');g=n.new('CompositorNodeGlare');g.glare_type='FOG_GLOW';g.threshold=2;g.quality='HIGH';c=n.new('CompositorNodeComposite');scene.node_tree.links.new(rl.outputs['Image'],g.inputs['Image']);scene.node_tree.links.new(g.outputs['Image'],c.inputs['Image'])
if plan['style']!='cinematic':
    grade=n.new('CompositorNodeHueSat');grade.inputs['Saturation'].default_value=.08 if plan['style']=='noir' else 1.15
    scene.node_tree.links.new(g.outputs['Image'],grade.inputs['Image']);scene.node_tree.links.new(grade.outputs['Image'],c.inputs['Image'])

def material(name,color,metal=0,rough=.5,noise=0,emission=0):
    m=bpy.data.materials.new(name);m.use_nodes=True;p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*color,1);p.inputs['Metallic'].default_value=metal;p.inputs['Roughness'].default_value=rough
    if emission:p.inputs['Emission Color'].default_value=(*color,1);p.inputs['Emission Strength'].default_value=emission
    if noise:
        tex=m.node_tree.nodes.new('ShaderNodeTexNoise');tex.inputs['Scale'].default_value=45;tex.inputs['Detail'].default_value=4;b=m.node_tree.nodes.new('ShaderNodeBump');b.inputs['Strength'].default_value=noise;b.inputs['Distance'].default_value=.006;m.node_tree.links.new(tex.outputs['Fac'],b.inputs['Height']);m.node_tree.links.new(b.outputs['Normal'],p.inputs['Normal'])
    return m
stone=material('Wet irregular stone',(.045,.06,.075),.08,.16,.22);wood=material('Walnut grain',(.095,.04,.018),0,.36,.5);brass=material('Old brushed brass',(.42,.24,.07),.75,.28,.2)
cream=material('Buttercream',(.82,.55,.34),0,.37,.15);pink=material('Raspberry glaze',(.35,.015,.055),0,.23,.08);pastry=material('Baked pastry',(.29,.095,.025),0,.5,.5)
dark=material('Dark polished leather',(.025,.03,.04),0,.3);amber=material('Warm practical', (1,.45,.08),0,.3,0,4)
fur=material('Soft visitor fur',(.23,.2,.27),0,.8,.35);earmat=material('Ear velvet',(.5,.2,.27),0,.78,.15);eye=material('Glossy eyes',(.006,.009,.012),.1,.1);white=material('Eye highlight',(.9,.85,.7),0,.2)

def attach(o,name,mat,parent=None):
    o.name=name
    if mat:o.data.materials.append(mat)
    if parent:o.parent=parent
    return o
def empty(name,loc=(0,0,0)):
    o=bpy.data.objects.new(name,None);scene.collection.objects.link(o);o.location=loc;return o
def ball(name,loc,scale,mat,parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=16,location=loc);o=bpy.context.object;o.scale=scale
    for p in o.data.polygons:p.use_smooth=True
    return attach(o,name,mat,parent)
def box(name,loc,size,mat,parent=None,bevel=.035):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc);o=bpy.context.object;o.scale=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if bevel:m=o.modifiers.new('Soft crafted edges','BEVEL');m.width=bevel;m.segments=3;o.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return attach(o,name,mat,parent)
def cylinder(name,loc,radius,depth,mat,parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=48,radius=radius,depth=depth,location=loc);o=bpy.context.object;m=o.modifiers.new('Rounded lip','BEVEL');m.width=.018;m.segments=3;o.modifiers.new('Weighted normals','WEIGHTED_NORMAL');return attach(o,name,mat,parent)
def curve(name,points,radius,mat,parent=None):
    d=bpy.data.curves.new(name,'CURVE');d.dimensions='3D';d.bevel_depth=radius;d.bevel_resolution=3;s=d.splines.new('POLY');s.points.add(len(points)-1)
    for p,co in zip(s.points,points):p.co=(*co,1)
    o=bpy.data.objects.new(name,d);scene.collection.objects.link(o);return attach(o,name,mat,parent)
def light(name,loc,color,power,size=3,target=(0,0,1)):
    d=bpy.data.lights.new(name,'AREA');d.energy=power;d.color=color;d.shape='DISK';d.size=size;o=bpy.data.objects.new(name,d);scene.collection.objects.link(o);o.location=loc;o.rotation_euler=(Vector(target)-o.location).to_track_quat('-Z','Y').to_euler();return o

# Professional human rig adapter: targets are in armature space. Reused for every story.
rest={b.name:b.matrix.copy() for b in rig.pose.bones};controls=rig.pose.bones
hand_targets={}
required=['IK-MSTR-Wrist.L','IK-MSTR-Wrist.R','IK-MSTR-Foot.L','IK-MSTR-Foot.R','FK-Head','FK-Chest','Jaw']
assert all(k in controls for k in required),'Snow motion adapter does not match the licensed rig'
def target(name,pos,roll=0):
    if name.startswith('IK-MSTR-Wrist.'):hand_targets[name]=Vector(pos)
    m=rest[name].copy();m.translation=pos
    if roll:m=m@Matrix.Rotation(roll,4,'Y')
    controls[name].matrix=m
def offset(name,delta):
    if name in controls:
        # Facial controls inherit the animated head. Reassigning an absolute
        # rest-space matrix cancels that inheritance and stretches the mesh.
        # Express offsets in the control's own rest axes instead.
        controls[name].matrix_basis.translation=rest[name].to_3x3().inverted()@Vector(delta)
def rotate(name,xyz):
    if name in controls:controls[name].rotation_mode='XYZ';controls[name].rotation_euler=xyz

# Supporting character adapter: soft rounded mouse/bird, articulated limbs and face.
def visitor(name='visitor',small=False):
    root=empty(name);body=ball('Velvet body',(0,0,.22),(.16,.12,.22),fur,root)
    head=empty(name+' head',(0,-.025,.44));head.parent=root
    ball('Soft face',(0,0,0),(.18,.145,.16),fur,head)
    isbird=plan['characters']['visitor']['kind']=='bird'
    for side in [-1,1]:
        if not isbird:
            ball('Rounded ears',(side*.145,.01,.13),(.095,.035,.11),fur,head);ball('Ear inside',(side*.145,-.024,.13),(.067,.015,.077),earmat,head)
        ball('Eye',(side*.077,-.125,.025),(.036,.025,.043),eye,head);ball('Eye glint',(side*.073,-.149,.04),(.01,.004,.012),white,head)
    if isbird:
        beakmat=material('Beak warm ochre',(.55,.22,.025),0,.42)
        bpy.ops.mesh.primitive_cone_add(vertices=32,radius1=.045,radius2=0,depth=.11,location=(0,-.18,-.02),rotation=(math.pi/2,0,0));attach(bpy.context.object,'Bird beak',beakmat,head)
        for side in [-1,1]:
            wing=ball('Feathered wing',(side*.15,.02,.25),(.055,.1,.17),fur,root);wing.rotation_euler.y=side*.3
            for j in range(3):ball('Tail feather',((j-1)*.045,.17,.13),(.03,.15,.05),fur,root)
    else:ball('Nose',(0,-.16,-.02),(.034,.03,.025),pink,head)
    limbs=[];paws=[];arms=[]
    for side in [-1,1]:
        limb=empty('Visitor foot',(side*.08,0,.12));limb.parent=root;ball('Tiny boot',(0,-.04,-.065),(.065,.09,.05),earmat,limb);limbs.append(limb)
        paws.append(ball('Paw',(side*.15,-.04,.27),(.045,.05,.065),earmat,root))
        arms.append(ball('Soft forearm',(side*.145,-.05,.28),(.04,.07,.045),fur,root))
    root['paws']=[o.name for o in paws];root['arms']=[o.name for o in arms]
    root['feet']=[o.name for o in limbs]
    if not isbird:
        curve('Curving tail',[(0,.08,.16),(.1,.25,.08),(.3,.32,.05),(.45,.28,.075)],.014,earmat,root)
        for side in [-1,1]:
            for j in range(3):curve('Whisker',[(side*.08,-.145,-.035),(side*(.22+j*.015),-.18,-.02+j*.025)],.0015,white,head)
    if small:root.scale=(.65,)*3
    return root,head,limbs
mouse,mouse_head,mouse_feet=visitor()
crowd=[visitor('Guest '+str(i),True)[0] for i in range(12)]

# Reusable props: ownership controls attachment and hand targets, never floating-by-dialogue.
prize=empty('prize')
cylinder('Porcelain platter',(0,0,0),.28,.025,white,prize)
if plan['prize']=='cake':
    cylinder('Sponge cake',(0,0,.095),.22,.16,pastry,prize);cylinder('Silken glaze',(0,0,.18),.225,.045,cream,prize)
    for i in range(12):
        a=i*math.tau/12;ball('Piped frosting',(.19*math.cos(a),.19*math.sin(a),.215),(.032,.032,.027),cream,prize)
    for i in range(5):
        a=i*math.tau/5;ball('Glazed berry',(.1*math.cos(a),.1*math.sin(a),.225),(.026,.026,.037),pink,prize)
elif plan['prize']=='pie':
    ball('Lattice pie',(0,0,.08),(.23,.23,.09),pastry,prize)
    for i in range(-2,3):box('Lattice pastry',(i*.07,0,.15),(.018,.38,.016),cream,prize,.008)
else:ball('Bread',(0,0,.1),(.23,.15,.13),pastry,prize)
tool=empty('tool');rolling=cylinder('Rolling pin',(0,0,0),.045,.42,wood,tool);rolling.rotation_euler.y=math.pi/2
for x in [-.28,.28]:
    h=cylinder('Pin handle',(x,0,0),.025,.15,wood,tool);h.rotation_euler.y=math.pi/2
candle=empty('candle');cylinder('Birthday candle',(0,0,.12),.016,.22,cream,candle);flame=ball('Tiny flame',(0,0,.25),(.016,.016,.038),amber,candle)

# Set composer: generated matte environments plus real foreground geometry/reflections.
environments={};walls={};envs=sorted({s['environment'] for s in timing['shots']})
for env in envs:
    before=set(bpy.data.objects)
    ground=box('Wet street' if env=='alley' else 'Tiled floor',(0,0,-.07),(18,18,.12),stone,None,.015)
    for row in range(-8,7):
        for col in range(-7,8):
            if abs(col)>4 and row<0:continue
            block=box('Individual cobble',(col*.45+(row%2)*.225,row*.34,-.005),(.42,.31,.07),stone,None,.035);block.rotation_euler.z=rng.uniform(-.015,.015)
    art=folder/f'environment-{env}.png'
    if art.exists():
        m=bpy.data.materials.new('Generated environment '+env);m.use_nodes=True;nodes=m.node_tree.nodes;nodes.clear();tex=nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(art));em=nodes.new('ShaderNodeEmission');em.inputs['Strength'].default_value=.65;o=nodes.new('ShaderNodeOutputMaterial');m.node_tree.links.new(tex.outputs['Color'],em.inputs['Color']);m.node_tree.links.new(em.outputs[0],o.inputs['Surface'])
        backdrop=box('Generative matte',(0,5,5),(12,.02,18.67),None,None,0);backdrop.data.materials.append(m)
        # Cube UVs are not planar. Replace with a correctly proportioned UV plane.
        bpy.data.objects.remove(backdrop,do_unlink=True);bpy.ops.mesh.primitive_plane_add(size=2,location=(0,5,5),rotation=(math.pi/2,0,0));backdrop=bpy.context.object;backdrop.scale=(6,9.335,1);backdrop.data.materials.append(m)
    elif cfg['mode']=='render':raise RuntimeError('Generated set art is required; refusing a primitive-only final render')
    if env=='bakery':
        box('Walnut counter',(-1.1,-.1,.5),(1.9,.8,1),wood)
        for z in [.25,.5,.8]:box('Counter moulding',(-1.1,-.53,z),(1.95,.07,.035),brass)
        for i in range(4):ball('Fresh bread',(-1.8+i*.28,-.05,1.08),(.12,.1,.075),pastry)
    else:
        # The corner creates genuine occlusion when the actor hides.
        walls[env]=box('Stone corner',(2.1,1,1.5),(.4,2,3),stone)
        for i in range(6):
            pot=cylinder('Clay flower pot',(-2.4,1+i*.38,.15),.18,.3,wood)
            for j in range(4):ball('Leaf',(-2.4+rng.uniform(-.2,.2),1+i*.38+rng.uniform(-.2,.2),.4+rng.random()*.2),(.07,.025,.15),material('Leaf green',(.035,.1,.055)))
    environments[env]=set(bpy.data.objects)-before

key=light('Soft face light',(-2,-4,4),(1,.7,.44),350,4)
rim=light('Blue moon rim',(2,2,4),(.25,.5,1),800,3)
light('Bakery warm pool',(-3,1,2.5),(1,.35,.08),350,2)
light('Gentle eye fill',(0,-3,2),(.65,.8,1),65,3)
# Sparse low fog gives depth without obliterating facial shading.
volume=bpy.data.materials.new('Atmospheric haze');volume.use_nodes=True;nn=volume.node_tree.nodes;nn.clear();v=nn.new('ShaderNodeVolumePrincipled');v.inputs['Density'].default_value=.008;v.inputs['Color'].default_value=(.25,.38,.55,1);o=nn.new('ShaderNodeOutputMaterial');volume.node_tree.links.new(v.outputs['Volume'],o.inputs['Volume']);box('Haze volume',(0,1,2),(12,10,6),volume,None,0)

# Exaggerated moving shadow is an articulated silhouette, not a motionless overlay.
shadowmat=material('Monster shadow',(.005,.008,.016),0,1)
# A translucent gobo lets the generated masonry remain visible through the shadow.
sn=shadowmat.node_tree.nodes;sn.clear();se=sn.new('ShaderNodeEmission');se.inputs['Color'].default_value=(.001,.002,.004,1);st=sn.new('ShaderNodeBsdfTransparent');sm=sn.new('ShaderNodeMixShader');sm.inputs[0].default_value=.72;so=sn.new('ShaderNodeOutputMaterial');shadowmat.node_tree.links.new(st.outputs[0],sm.inputs[1]);shadowmat.node_tree.links.new(se.outputs[0],sm.inputs[2]);shadowmat.node_tree.links.new(sm.outputs[0],so.inputs['Surface'])
shadow=empty('Projected threatening silhouette',(0,2.6,0))
ball('Shadow body',(0,0,1.8),(.6,.012,1.2),shadowmat,shadow)
ball('Shadow head',(0,-.01,3),(.7,.012,.6),shadowmat,shadow)
for side in [-1,1]:ball('Ominous round ear',(side*.53,0,3.5),(.35,.012,.4),shadowmat,shadow)
shadow_arms=[]
for side in [-1,1]:
    a=empty('Shadow reaching arm',(side*.55,0,2.4));a.parent=shadow;shadow_arms.append(a)
    ball('Shadow paw',(side*.4,0,.5),(.33,.015,.5),shadowmat,a)
    for j in range(3):curve('Shadow claw',[(side*(.2+j*.16),0,.7),(side*(.2+j*.16),0,1.05)],.04,shadowmat,a)

rainmat=material('Rain glints',(.22,.42,.55),.1,.25,0,.25);rain=[]
for i in range(170):
    x,y,z=rng.uniform(-5,5),rng.uniform(-3,4),rng.uniform(0,6);o=curve('Rain streak',[(0,0,0),(.015,0,-.15)],.0025,rainmat);rain.append((o,x,y,z))
bpy.ops.object.camera_add();camera=bpy.context.object;scene.camera=camera;camera.data.lens=48;camera.data.dof.use_dof=True;camera.data.dof.aperture_fstop=4
focus=empty('Focus target');camera.data.dof.focus_object=focus

def smooth(t):return t*t*(3-2*t)
def pose_human(verb,mood,t,p,held,location,distance=None):
    for name in required+['FK-Neck','FK-Spine','FK-RibCage','Hips','MSTR-Mouth']:
        if name in controls:controls[name].matrix_basis=Matrix.Identity(4)
    for side in ['L','R']:
        for prefix in ['MSTR-Eyebrow.','MSTR-Eyelid_Upper.','MSTR-Eyelid_Lower.']:
            controls[prefix+side].matrix_basis=Matrix.Identity(4)
    walking=verb in ('walk','run');stride=.28 if verb=='run' else .16
    cycle=distance*smooth(p)*math.pi/(2*stride) if distance is not None and walking else t*(11 if verb=='run' else 6)
    gait_blend=min(1,p/.12) if distance is not None and walking else 1
    bob=.045*abs(math.sin(cycle)) if walking else .008*math.sin(t*2)
    for side,sign in [('L',1),('R',-1)]:
        phase=cycle+(0 if sign==1 else math.pi);lift=max(0,math.sin(phase))*(.18 if verb=='run' else .1) if walking else 0
        target('IK-MSTR-Foot.'+side,(sign*.1,math.cos(phase)*stride*gait_blend if walking else .015,.08+lift*gait_blend))
        hand=Vector((sign*.23,-.08,1.01))
        if walking:hand.y+=math.cos(phase+math.pi)*.16
        if side=='R' and held:hand=Vector((-.2,-.38,1.05))
        if verb=='gesture' and side=='L':hand=Vector((.25,-.22,1.55+.08*math.sin(t*5)))
        if verb=='hide':hand=Vector((sign*.17,-.26,1.36))
        if verb=='celebrate':hand=Vector((sign*.36,-.12,1.42+.08*math.sin(t*7)))
        target('IK-MSTR-Wrist.'+side,hand,0 if side=='R' and held or verb in ('gesture','celebrate','hide') else sign*.9)
        grip=.35 if side=='R' and held else .15
        for finger in ['Index','Middle','Ring','Pinky','Thumb']:
            for joint in [1,2,3]:rotate(f'FK-Finger_{finger}{joint}.{side}',(grip if finger!='Thumb' else grip*.3,0,0))
    offset('Hips',(0,0,bob-(.13 if verb=='hide' else 0)))
    rotate('FK-Chest',(.15 if verb=='run' else -.04*math.sin(t*2),0,.035*math.sin(cycle) if walking else 0))
    rotate('FK-Head',(.08 if mood=='afraid' else -.06,.1*math.sin(t*1.5),.1*math.sin(t*1.2)))
    if mood in ('surprised','afraid'):
        rotate('Jaw',(.18 if mood=='surprised' else .1,0,0))
        for side in ['L','R']:offset('MSTR-Eyebrow.'+side,(0,0,.018))
    if mood=='angry':
        for side in ['L','R']:offset('MSTR-Eyebrow.'+side,(0,0,-.012))
    if mood=='happy':
        offset('MSTR-Mouth',(0,0,.008));rotate('Jaw',(.04,0,0))
    blink=(t%3.8)<.1 and t>.3
    if blink:
        for side in ['L','R']:offset('MSTR-Eyelid_Upper.'+side,(0,0,-.026))

def state_at(index,p):
    positions={'hero':Vector((0,0,0)),'visitor':Vector((-.8,1,0))};owners={'prize':None,'tool':None,'candle':'visitor'};crowd_active=False;visible=set();drops={}
    for j,shot in enumerate(timing['shots'][:index+1]):
        for event,amount,event_start,event_end in phases(shot['events'],p if j==index else 1):
            actor=event['actor'];verb=event['verb'];target_role=event['target']
            if verb in ('walk','run','hide'):positions[actor]=positions[actor].lerp(Vector(event['to']),smooth(amount))
            if verb=='pick_up' and amount>.45:owners[target_role]=actor;drops.pop(target_role,None)
            if verb=='give' and amount>.55:owners[target_role]='visitor'
            if verb=='give' and amount>0:positions['visitor']=positions['hero']+Vector((-.3,-.1,0))
            if verb=='drop' and amount>.3:
                owners[target_role]=None;drops[target_role]=(positions[actor].copy(),shot['start']+(shot['end']-shot['start'])*(event_start+.3*(event_end-event_start)))
            if verb=='crowd' and amount>.15:crowd_active=True
            if verb=='reveal' and amount>.1:visible.add('visitor' if target_role!='candle' else 'candle')
    return positions,owners,crowd_active,visible,drops

def update(t):
    index=next((i for i,s in enumerate(timing['shots']) if t<s['end']),len(timing['shots'])-1);shot=timing['shots'][index];p=max(0,min(1,(t-shot['start'])/(shot['end']-shot['start'])));positions,owners,crowd_active,visible,drops=state_at(index,p)
    for env,objects in environments.items():
        for obj in objects:obj.hide_render=env!=shot['environment']
    hero_event,hp,hs,he=active(shot['events'],'hero',p)
    visitor_event,vp,vs,ve=active(shot['events'],'visitor',p)
    hero=positions['hero']+Vector((0,0,.035));rig.location=hero;rig.rotation_euler=(0,0,0)
    travel=Vector((0,-1,0))
    distance=None
    if hero_event['verb'] in ('walk','run'):
        beginning=state_at(index,hs)[0]['hero'];travel=Vector(hero_event['to'])-beginning;distance=travel.length
        if travel.length>.01:rig.rotation_euler.z=math.atan2(travel.x,-travel.y)*smooth(min(1,hp/.18))
    pose_human(hero_event['verb'],hero_event['mood'],t,hp,owners['prize']=='hero',hero,distance)
    if 'MSTR-TGT-Eyes' in controls:controls['MSTR-TGT-Eyes'].matrix_basis=Matrix.Identity(4)
    if owners['tool']=='hero':
        for finger in ['Index','Middle','Ring','Pinky']:
            for joint in [1,2,3]:rotate(f'FK-Finger_{finger}{joint}.L',(.7,0,0))
    for env,wall in walls.items():wall.location=hero+Vector((-.45,-.35,1.15)) if hero_event['verb']=='hide' else Vector((2.1,1,1.5))
    if 'visitor' in visible:
        rotate('FK-Head',(.18,0,max(-.45,min(.45,(positions['visitor'].x-hero.x)*.15))))
        # Head/neck carry the downward reaction. Keep the rig's calibrated
        # eye target neutral rather than forcing an extreme floor-level gaze.
    if hero_event['verb']=='give':
        lower=smooth(min(1,hp/.55));carry_height=.4-.24*smooth(max(0,(hp-.55)/.45))
        offset('Hips',(0,0,-.56*lower));rotate('FK-Chest',(.42*lower,0,0));target('IK-MSTR-Wrist.R',Vector((-.2,-.4,1.04)).lerp(Vector((-.245,-.4,carry_height-.018)),lower))
    if hero_event['verb']=='pick_up':
        istool=hero_event['target']=='tool';name='IK-MSTR-Wrist.L' if istool else 'IK-MSTR-Wrist.R'
        start=Vector((.23,-.08,1.01)) if istool else Vector((-.23,-.08,1.01))
        contact=Vector((.2,-.12,.92)) if istool else Vector((-.45,-.3,1.03 if shot['environment']=='bakery' else .22))-hero+Vector((.055,0,-.018))
        carry=Vector((.25,-.24,1.55)) if istool else Vector((-.2,-.4,1.04))
        target(name,start.lerp(contact,smooth(hp/.45)) if hp<.45 else contact.lerp(carry,smooth((hp-.45)/.55)))
        if not istool and shot['environment']!='bakery':offset('Hips',(0,0,-.45*math.sin(math.pi*hp)));rotate('FK-Chest',(.5*math.sin(math.pi*hp),0,0))
    mouse.location=positions['visitor']+Vector((0,0,.035));mouse.rotation_euler.z=0;mouse.hide_render='visitor' not in visible;mouse_head.rotation_euler.z=.25*math.sin(t*7) if visitor_event['verb']=='gesture' else .1*math.sin(t*2)
    visitor_cycle=t*8;visitor_bob=0
    if visitor_event['verb']=='walk':
        vtravel=Vector(visitor_event['to'])-state_at(index,vs)[0]['visitor'];visitor_cycle=vtravel.length*smooth(vp)*math.pi/.1
        if vtravel.length>.01:mouse.rotation_euler.z=math.atan2(vtravel.x,-vtravel.y)*smooth(min(1,vp/.18))
        visitor_bob=.015*abs(math.sin(visitor_cycle));mouse.location.z+=visitor_bob
    # hide_render does not propagate through object parenting.
    for obj in mouse.children_recursive:obj.hide_render=mouse.hide_render
    for k,foot in enumerate(mouse_feet):
        phase=visitor_cycle+k*math.pi;walking=visitor_event['verb']=='walk';foot.rotation_euler.x=.25*math.sin(phase) if walking else 0
        foot.location.y=.05*math.cos(phase) if walking else 0;foot.location.z=.12+(max(0,math.sin(phase))*.03 if walking else 0)-visitor_bob
    mouse_carry_height=.4-.24*smooth(max(0,(hp-.55)/.45)) if hero_event['verb']=='give' else .16
    receiving=hero_event['verb']=='give';holding=owners['prize']=='visitor'
    for k,name in enumerate(mouse['paws']):
        reach=smooth(min(1,hp/.5)) if receiving else float(holding)
        paw=bpy.data.objects[name];paw.location=((-.13 if k==0 else .13),-.04-.2*reach,.27+(mouse_carry_height-.005-.27)*reach)
        arm=bpy.data.objects[mouse['arms'][k]];arm.location.y=-.05-.08*reach;arm.location.z=(.28+paw.location.z)/2;arm.scale.y=.07+.07*reach;arm.scale.z=.045+abs(paw.location.z-.28)/2
    for prop,role in [(prize,'prize'),(tool,'tool'),(candle,'candle')]:
        owner=owners[role];prop.hide_render=(role=='tool' and owner is None) or (role=='candle' and 'candle' not in visible)
        for obj in prop.children_recursive:obj.hide_render=prop.hide_render
        if owner=='hero':
            side='R' if role=='prize' else 'L';socket=hand_targets['IK-MSTR-Wrist.'+side]+Vector((-.055 if side=='R' else .055,0,.018))
            prop.location=Matrix.Translation(hero)@rig.rotation_euler.to_matrix().to_4x4()@socket
        elif owner=='visitor':prop.location=mouse.location+Vector((0,-.3,mouse_carry_height)) if role=='prize' else mouse.location+Vector((.15,-.1,.28))
        else:prop.location=(-.45,-.3,1.03 if shot['environment']=='bakery' else .22)
        if role in drops:
            origin,when=drops[role];dt=max(0,t-when);height=max(.16,1.04-4.9*dt*dt)
            if dt>.42:height=.16+.12*math.exp(-(dt-.42)*5)*abs(math.sin((dt-.42)*15))
            prop.location=origin+Vector((min(dt,.8)*.2,-.3,height))
        if role=='tool':prop.rotation_euler.y=math.pi/2
    for i,guest in enumerate(crowd):
        guest_cycle=smooth(p)*math.pi/.065;bob=.015*abs(math.sin(guest_cycle+i))
        guest.location=(1.4+(i%4)*.24-.6*smooth(p),1+(i//4)*.24-.7*smooth(p),bob);guest.rotation_euler.z=math.atan2(-.6,.7)
        for k,name in enumerate(guest['feet']):
            foot=bpy.data.objects[name];phase=guest_cycle+i+k*math.pi;foot.location.y=.05*math.cos(phase);foot.location.z=.12+max(0,math.sin(phase))*.03-bob/.65
        guest.hide_render=not crowd_active
        for obj in guest.children_recursive:obj.hide_render=not crowd_active
    shadow.hide_render=not shot.get('shadow',False)
    for obj in shadow.children_recursive:obj.hide_render=shadow.hide_render
    shadow.location=(hero.x-.4,2.6,0);shadow.scale=(1+.15*p,1,1+.2*p)
    for i,a in enumerate(shadow_arms):a.rotation_euler.y=(-1 if i else 1)*(.2+.2*math.sin(t*2))
    for o,x,y,z in rain:o.hide_render=shot['environment']!='alley';o.location=(x,y,(z-t*4.5)%6)
    # Camera grammar chooses shot scale from the subject/action, rather than a fixed slide.
    camera_type=shot['camera'];focuspos=hero+Vector((0,0,1.25));lens=48
    if camera_type=='close':pos=hero+Vector((.75,-2.45,1.7));focuspos=hero+Vector((0,0,1.47));lens=65
    elif camera_type=='insert':pos=mouse.location+Vector((.65,-1.55,.7));focuspos=mouse.location+Vector((0,-.05,.38));lens=65
    elif camera_type=='low':pos=hero+Vector((1.2,-3.9,.85));focuspos=hero+Vector((0,0,1.15));lens=42
    elif camera_type=='tracking':
        guide=next((item for item in phases(shot['events'],p) if item[0]['actor']=='hero' and item[0]['verb'] in ('walk','run')),None)
        guide_vector=Vector(guide[0]['to'])-state_at(index,guide[2])[0]['hero'] if guide else travel
        pos=hero+(guide_vector.normalized()*1.8 if guide_vector.length>.01 else Vector((1.8,0,0)))+Vector((0,-2.9,1.5));lens=44
    elif camera_type=='over_shoulder':pos=hero+Vector((-.85,-2.6,1.75));focuspos=(hero+mouse.location)/2+Vector((0,0,.9));lens=46
    else:pos=hero+Vector((1.3,-3.65,1.6));focuspos=hero+Vector((0,0,1.25));lens=46
    if shot['events'][0]['actor']=='visitor' and camera_type in ('close','low'):
        pos=mouse.location+Vector((.65,-1.6,.9));focuspos=mouse.location+Vector((0,0,.43));lens=65
    if hero_event['verb']=='hide':
        pos=hero+Vector((.95,-2.3,1.7));focuspos=hero+Vector((0,0,1.4));lens=55
    if hero_event['verb']=='give':
        pos=hero+Vector((1.2,-2.4,1.15));focuspos=hero+Vector((-.2,-.3,.75));lens=45
    if camera_type=='wide' and (crowd_active or any(e['verb']=='crowd' for e in shot['events'])):
        # Compose around the whole ensemble, including its entrance positions.
        # A fixed hero-centred portrait camera crops the punchline's guests.
        left=min([hero.x-.4,mouse.location.x-.3]+[g.location.x-.18 for g in crowd])
        right=max([hero.x+.4,mouse.location.x+.3]+[g.location.x+.18 for g in crowd])
        centre=(left+right)/2;distance=max(4.7,(right-left+.65)*38/20.25)
        focuspos=Vector((centre,.3,.85));pos=Vector((centre+.55,-distance,1.8));lens=38
        # The portable hiding flats must not occlude an ensemble entrance.
        for wall in walls.values():wall.hide_render=True
    camera.location=pos+Vector((.08*math.sin(p*2),.12*p,0));focus.location=focuspos;camera.rotation_euler=(focuspos-camera.location).to_track_quat('-Z','Y').to_euler();camera.data.lens=lens
    key.location=hero+Vector((-2,-3,3.5));key.rotation_euler=(hero+Vector((0,0,1.2))-key.location).to_track_quat('-Z','Y').to_euler()

def handler(s):update((s.frame_current-1)/24)
bpy.app.handlers.frame_change_pre.append(handler);scene.frame_start=1;scene.frame_end=math.ceil(timing['duration']*24)
started=time.monotonic();results=[];mode=cfg['mode']
if mode=='preview':
    for i,shot in enumerate(timing['shots']):
        if cfg.get('shot_indices') is not None and i not in cfg['shot_indices']:continue
        for fraction in cfg.get('preview_fractions',[.62]):
            frame=round((shot['start']+(shot['end']-shot['start'])*fraction)*24)+1
            scene.frame_set(frame);scene.render.filepath=str(folder/f'preview-{i:02d}-{frame:04d}.png');before=time.monotonic();bpy.ops.render.render(write_still=True);results.append({'shot':i,'frame':frame,'seconds':time.monotonic()-before})
else:
    frames=folder/'frames';frames.mkdir(exist_ok=True)
    for frame in range(1,scene.frame_end+1):
        path=frames/f'frame-{frame:04d}.png'
        if path.exists() and path.stat().st_size>1000:continue
        scene.frame_set(frame);temporary=path.with_name('rendering-'+path.name);scene.render.filepath=str(temporary);bpy.ops.render.render(write_still=True);temporary.replace(path)
        if frame%24==0:(folder/'render-progress.json').write_text(json.dumps({'frame':frame,'total':scene.frame_end,'seconds':time.monotonic()-started}))
(folder/f'scene-{mode}.json').write_text(json.dumps({'seconds':time.monotonic()-started,'frames':scene.frame_end,'results':results,'cast':'Snow Rig © Blender Foundation | studio.blender.org','engine':'Eevee ray tracing, 96 samples'},indent=2))
