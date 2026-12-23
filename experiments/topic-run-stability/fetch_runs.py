import urllib.request,urllib.parse,json,time
t0=time.time()
def get(c,q): return json.loads(urllib.request.urlopen('https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/'+c+'?'+urllib.parse.urlencode({'query':json.dumps(q)}),timeout=30).read())
R=['01a28e99-c68d-73ec-a364-de30b6b9f4f1','01a28f08-2daa-7576-9d00-56d9b8728141','01a29051-c4b1-7411-8e36-47a11f8c07a3','01a292e5-42a1-7677-9979-09efde8053a7','01a2942e-d618-709a-a139-ee5318b8a171','01a29578-6cf6-7249-9f09-94d217653136']
o={'runs':R,'rd':{},'as':{},'cl':{}}
try:
    for r in R:
        q={'_id':{'$gte':r+':0','$lt':r+':1'}}
        rows=get('run_documents',q);o.setdefault('T',{})[r]=rows[0]['evaluated_at'] if rows else None
        o['rd'][r]={x['content_item_id']:x.get('cluster_label') for x in rows if not x.get('excluded_reason')};time.sleep(.4)
        o['as'][r]={x['content_item_id']:x['topic_id'] for x in get('topic_assignments',q)};time.sleep(.4)
        o['cl'][r]={c['label']:(c['size'],[k['term'] for k in c['keywords'][:4]]) for c in get('run_clusters',{'run_id':r})}
        if time.time()-t0>70: break
except Exception as e:o['err']=repr(e)
o['secs']=time.time()-t0;print(json.dumps(o,ensure_ascii=False))
