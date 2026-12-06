"""Pinned author source is parsed as data ONLY; never execute its generator."""
import ast
import hashlib
import math
from pathlib import Path

SOURCE_FILE='evemtbench_author_generate_trafo_lib.py.txt'
SOURCE_COMMIT='c8e08dd112ab57e5ca9c2b923c666f8b0062a7ad'
SOURCE_BLOB='b3893c4d3161a1725464f0b6eddd63be3c468647'


def numeric(node):
    if isinstance(node,ast.Constant) and isinstance(node.value,(str,int,float)):
        return node.value
    if isinstance(node,ast.List):
        return [numeric(n) for n in node.elts]
    if isinstance(node,ast.Dict):
        return {numeric(k):numeric(v) for k,v in zip(node.keys,node.values)}
    if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
        a,b=numeric(node.left),numeric(node.right)
        if not isinstance(a,(int,float)) or not isinstance(b,(int,float)):
            raise ValueError('Non-numeric source expression')
        return {ast.Add:lambda:a+b,ast.Sub:lambda:a-b,ast.Mult:lambda:a*b,ast.Div:lambda:a/b}[type(node.op)]()
    raise ValueError('Source contains a non-literal table expression; never execute it')


def source_tables(folder):
    raw=(Path(folder)/SOURCE_FILE).read_bytes()
    data=raw.replace(b'\r\n',b'\n')
    if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=SOURCE_BLOB:
        raise RuntimeError('Pinned source blob mismatch')
    tree=ast.parse(data.decode('utf-8-sig'))
    tables={}
    for fn in tree.body:
        if isinstance(fn,ast.FunctionDef) and fn.name.startswith('generate_'):
            nodes=[n.value for n in fn.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='trafo_params' for t in n.targets)]
            if len(nodes)!=1:
                raise RuntimeError('Expected exactly one literal author table: '+fn.name)
            tables[fn.name]=numeric(nodes[0])
    return tables,dict(commit=SOURCE_COMMIT,blob=SOURCE_BLOB,sha256=hashlib.sha256(raw).hexdigest(),
        url='https://github.com/EvEMTBench/evemtbench-dataset/blob/'+SOURCE_COMMIT+'/parameter_sampling/generate_trafo_lib.py')


def block_rule(sn,hv):
    if isinstance(sn,bool) or not isinstance(sn,(int,float)) or not math.isfinite(sn) or not 0<sn<=1200:
        raise ValueError('Block selector audit requires finite transformer MVA in (0,1200]')
    if sn<=40:
        if hv!=110: raise ValueError('Author Block <=40 uses HV 110 only')
        return 'B40',6.3,3,(1.,3.),(.85,1.)
    if sn<=200:
        if hv==110: return 'B200HV110',10.5,3,(1.5,2.8),(.85,1.)
        if hv==345: return 'B200HV345',10.5,3,(1.8,2.),(.85,.95)
    if sn>200 and hv==345:
        return ('B800',21.,5,(1.,1.1),(.95,1.05)) if sn<=800 else ('B1200',27.,5,(1.,1.1),(.95,1.05))
    raise ValueError('Not a pinned-author Block voltage/rating combination')


def ynd345_rule(sn):
    return (3,(1.,3.),(.85,1.)) if sn<=50 else (3,(1.8,2.),(.85,.95)) if sn<=350 else (5,(1.,1.1),(.95,1.05))


def blend(interval,q):
    return interval[0]+q*(interval[1]-interval[0])


def profiles(folder):
    tables,source=source_tables(folder)
    base=[]
    for family,fn,hv,lv in (('LV','generate_20_04kV_trafo_lib',20.,.4),('11020','generate_110_20kV_trafo_lib',110.,20.),
            ('11011','generate_110_11kV_trafo_lib',110.,11.),('YNyn','generate_380_110kV_trafo_lib',380.,110.),
            ('34525','generate_345_25kV_trafo_lib',345.,25.),('Block','generate_block_trafos',None,None)):
        for row in tables[fn]:
            sn=row['sn']/1000 if family=='LV' else row['sn']
            rules=[]
            if family=='LV':
                rules=[('Dyn','D','YN',5,3,(1.2,1.8),(.95,1.),(100.,100.),None)]
                if sn<=.25:
                    rules.append(('Yzn','Y','ZN',5,3,(.45,.54),(.07,.11),(3.,10.),None))
            elif family in ('11020','11011'):
                rules=[('YNd3','YN','D',11,3,(1.5,2.8),(.85,1.),(100.,100.),None),
                       ('YNd5','YN','D',11,5,(1.05,1.1),(.95,1.05),(100.,100.),None)]
            elif family=='34525':
                # Pinned code uses <=50, not the catalog's <50. Do not silently change the catalog.
                limb,rr,xr=ynd345_rule(sn)
                rules=[('YNd'+str(limb),'YN','D',11,limb,rr,xr,(100.,100.),None)]
            elif family=='YNyn':
                for limb,branch,xr,mag in ((3,False,(5.,10.),(3.,10.)),(3,True,(1.8,3.),(1.,2.4)),
                        (5,False,(10.,100.),(10.,100.)),(5,True,(2.,5.),(1.,2.4))):
                    rules.append((f'YNyn{limb}{branch}','YN','YN',0,limb,(.95,1.05),xr,mag,branch))
            else:
                for high in ((110.,345.) if 40<sn<=200 else (110.,) if sn<=40 else (345.,)):
                    rule,low,limb,rr,xr=block_rule(sn,high)
                    rules.append((rule,'YN','D',11,limb,rr,xr,(100.,100.),None,high,low))
            for rule in rules:
                rid,high,low,clock,limb,rr,xr,mag,branch=rule[:9]
                for hz in (50.,60.):
                    base.append(dict(family=family,rule_id=family+':'+rid,sn=sn,hv=rule[9] if family=='Block' else hv,
                        lv=rule[10] if family=='Block' else lv,high=high,low=low,clock=clock,limbs=limb,frequency_hz=hz,
                        rr=list(rr),xr=list(xr),mag=list(mag),delta_sampling_label=branch,source_nameplate=row))
    selected={}
    for p in base:
        key=p['rule_id'],p['frequency_hz']
        if key not in selected or p['sn']>selected[key]['sn']:
            selected[key]=p
    mapping=[]
    for p in base:
        mapping.append(resolve(p,'mid',.5,.5,.5))
    for p in selected.values():
        for name,q,qr,qx in (('low',0.,0.,0.),('high',1.,1.,1.),('cross_Rlow_Xhigh',.5,0.,1.),('cross_Rhigh_Xlow',.5,1.,0.)):
            mapping.append(resolve(p,name,q,qr,qx))
    faults=[resolve(p,'mid',.5,.5,.5) for p in selected.values()]
    return mapping,faults,source


def resolve(p,position,q,qr,qx):
    row=p['source_nameplate']
    sample=lambda k:row[k]['min']+q*(row[k]['max']-row[k]['min'])
    c=dict(p,position=position,uk=100*sample('u_k'),pcu=sample('P_k'),pfe=sample('P_l'),curmg=100*sample('I_l'),
        r0_r1=blend(p['rr'],qr),x0_x1=blend(p['xr'],qx),mag_ratio=blend(p['mag'],q))
    c['r1']=c['pcu']/(1000*c['sn'])
    c['x1']=math.sqrt((c['uk']/100)**2-c['r1']**2)
    c['r0'],c['x0']=c['r1']*c['r0_r1'],c['x1']*c['x0_x1']
    c['id']=f"{c['family']}_{c['rule_id'].split(':')[1]}_{c['sn']:g}_{c['hv']:g}_{c['frequency_hz']:g}_{position}"
    return c
