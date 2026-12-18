"""Palm-flip check for patch 0004: how far the palm turns between frames in a replay (bench/fht_replay results.csv).
Usage: python3 palm_flip_check.py results.csv"""
import csv, math, sys
rows={}
with open(sys.argv[1]) as f:
    rd=csv.reader(f); hdr=next(rd)
    for r in rd:
        if r[3]!='1': continue
        side=r[2]; t=int(r[1]); j=[float(x) for x in r[6:6+78]]
        P=lambda k:(j[3*k],j[3*k+1],j[3*k+2])
        w,ip,lp=P(1),P(7),P(22)
        a=[ip[i]-w[i] for i in range(3)]; b=[lp[i]-w[i] for i in range(3)]
        n=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]; L=math.sqrt(sum(x*x for x in n)) or 1
        rows.setdefault((r[0],side),[]).append((t,[x/L for x in n]))
tot=0;flips=0;maxstep=[]
for k,v in rows.items():
    v.sort()
    for (t0,n0),(t1,n1) in zip(v,v[1:]):
        if 0<t1-t0<100e6:
            tot+=1; d=max(-1,min(1,sum(n0[i]*n1[i] for i in range(3)))); ang=math.degrees(math.acos(d)); maxstep.append(ang)
            if ang>100: flips+=1
maxstep.sort()
print(f"frame pairs {tot}, palm turned >100 deg between frames: {flips}; per-frame turn p50 {maxstep[len(maxstep)//2]:.1f} p99 {maxstep[int(len(maxstep)*.99)]:.1f} max {maxstep[-1]:.1f} deg")
