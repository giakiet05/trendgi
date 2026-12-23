"""Compare cluster pairs of stored runs by raw cosine, run-centred cosine and keyword cosine.

Usage: python measure_pairs.py clusters.json, where the JSON holds `c` (run_clusters documents per run ID)
and `tx` (text excerpts per document ID).
"""
import json,sys,base64,itertools,numpy as np
d=json.load(open(sys.argv[1]))
def vec(c):
    b=c['centroid'];b=b.get('$binary',b) if isinstance(b,dict) else b
    b=b.get('base64',b) if isinstance(b,dict) else b
    v=np.frombuffer(base64.b64decode(b),dtype='<f4').astype(float);return v/np.linalg.norm(v)
def lex(a,b):
    A={k['term']:k['weight'] for k in a['keywords']};B={k['term']:k['weight'] for k in b['keywords']}
    n=lambda X:np.sqrt(sum(v*v for v in X.values())) or 1
    return sum(v*B.get(k,0) for k,v in A.items())/(n(A)*n(B))
name=lambda c:f"{c['size']}:"+', '.join(k['term'] for k in c['keywords'][:4])
P=[('U17|final',('u17',),('italy',)),('VN|EU',('hlv','bóng đá'),('man utd',)),('U17|VN',('u17',),('hlv','bóng đá')),('U17|EU',('u17',),('man utd',)),('final|EU',('italy',),('man utd',)),('final|VN',('italy',),('hlv','bóng đá')),('fed|lutnick',('fed',),('thương mại mỹ lutnick','bộ trưởng thương mại')),('fed|lutnick2',('bởi gem247','fed'),('hiệp định',))]
for r,cs in d['c'].items():
    V=np.stack([vec(c) for c in cs]);raw=V@V.T;m=V.mean(0);W=V-m;W/=np.linalg.norm(W,axis=1,keepdims=True);cen=W@W.T
    iu=np.triu_indices(len(cs),1);order=np.argsort(-cen[iu]);rank={(iu[0][o],iu[1][o]):n+1 for n,o in enumerate(order)}
    print('\n##',r[:8],len(cs),'pairs',len(order),'raw median %.3f'%np.median(raw[iu]),'cen p50 %.2f p99 %.2f'%(np.median(cen[iu]),np.percentile(cen[iu],99)))
    f=lambda ks:next((i for i,c in enumerate(cs) if any(k['term'] in ks for k in c['keywords'][:3])),None)
    for n,a,b in P:
        i,j=f(a),f(b)
        if i is None or j is None or i==j: continue
        i,j=min(i,j),max(i,j);print(f'  {n:13} raw {raw[i,j]:.3f} cen {cen[i,j]:.2f} lex {lex(cs[i],cs[j]):.2f} rank {rank[(i,j)]}')
    print('  top:')
    for o in order[:14]:
        i,j=iu[0][o],iu[1][o];print(f'   cen {cen[i,j]:.2f} lex {lex(cs[i],cs[j]):.2f}',name(cs[i]),'|',name(cs[j]))
r=list(d['c'])[1]
for c in d['c'][r]:
    if c['label'] in(12,18,29,53):
        print('\n--',name(c),c['sources'])
        for i in (c['representative_document_ids']+c['sample_document_ids'])[:9]: print('   *',d['tx'].get(i,'')[:130].replace('\n',' '))
