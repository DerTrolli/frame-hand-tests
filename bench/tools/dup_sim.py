"""Geometry check for UmeFrame patch 0002: how often a find lines up with a followed hand from N cameras.
Rough 4-camera layout (head frame, metres; not measured from a Frame). Usage: python3 dup_sim.py"""
import math, random
cams=[(-0.05,-0.03,-0.05),(0.05,-0.03,-0.05),(-0.08,0.02,-0.03),(0.08,0.02,-0.03)]
def n(v):
    l=math.sqrt(sum(x*x for x in v)); return [x/l for x in v]
def lined(a,b,deg=10):
    lim=math.cos(math.radians(deg)); k=0
    for p in cams:
        u=n([a[i]-p[i] for i in range(3)]); v=n([b[i]-p[i] for i in range(3)])
        if sum(u[i]*v[i] for i in range(3))>lim: k+=1
    return k
random.seed(1)
# true duplicates: find = track pos pushed along a finding camera's ray by a depth error of up to +-40%
dup=[0]*5; T=20000
for _ in range(T):
    b=[random.uniform(-0.35,0.35),random.uniform(-0.45,0.05),random.uniform(-0.6,-0.25)]
    c=random.choice(cams[:2]); r=[b[i]-c[i] for i in range(3)]; s=random.uniform(0.6,1.4)
    a=[c[i]+r[i]*s for i in range(3)]; dup[lined(a,b)]+=1
print("true duplicates, cameras lined up:", [round(x/T*100,1) for x in dup])
# two real hands 20-40 cm apart, both within reach
two=[0]*5; N=0
while N<T:
    b=[random.uniform(-0.35,0.35),random.uniform(-0.45,0.05),random.uniform(-0.6,-0.25)]
    a=[random.uniform(-0.35,0.35),random.uniform(-0.45,0.05),random.uniform(-0.6,-0.25)]
    dd=math.dist(a,b)
    if not 0.15<dd<0.45: continue
    N+=1; two[lined(a,b)]+=1
print("two real hands 15-45 cm apart, cameras lined up:", [round(x/T*100,1) for x in two])
for lo,hi in ((0.6,1.4),(0.4,2.0)):
  for mc in (1,2,3):
    skip=0;N=0;dk=0;D=0
    while N<T:
        b=[random.uniform(-0.35,0.35),random.uniform(-0.45,0.05),random.uniform(-0.6,-0.25)]
        h=[random.uniform(-0.35,0.35),random.uniform(-0.45,0.05),random.uniform(-0.6,-0.25)]
        if not 0.15<math.dist(h,b)<0.45: continue
        c=random.choice(cams); s=random.uniform(lo,hi); a=[c[i]+(h[i]-c[i])*s for i in range(3)]
        N+=1; skip+= lined(a,b)>=mc
        c=random.choice(cams); s=random.uniform(lo,hi); a=[c[i]+(b[i]-c[i])*s for i in range(3)]
        dk+= lined(a,b)>=mc
    print(f"depth err x{lo}-{hi} min_cams={mc}: real 2nd hand wrongly skipped {skip/T*100:.1f}%  true duplicate caught {dk/T*100:.1f}%")
