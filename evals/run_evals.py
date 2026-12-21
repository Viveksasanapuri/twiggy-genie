import argparse, json, time, statistics
import httpx

def main():
 p=argparse.ArgumentParser();p.add_argument('--intents',required=True);p.add_argument('--base-url',default='http://localhost:8000');a=p.parse_args()
 intents=json.load(open(a.intents)); rows=[]; calls=0; start=time.perf_counter(); violations=0
 with httpx.Client(base_url=a.base_url,timeout=30) as c:
  for it in intents[:40]:
   t=time.perf_counter(); prof=it.get('profile',{'diet':'veg','allergens':[],'city':'Hyderabad','budget':500})
   tok=c.post('/api/eval/token',json=prof).json()['token']; h={'Authorization':'Bearer '+tok}
   msg=it.get('message',''); expected=it.get('expected',{})
   # Query API with declared constraints; this is a deterministic commerce-level eval, not LLM agent success.
   r=c.get('/api/restaurants/search',headers=h,params={'max_price':expected.get('max_total',prof.get('budget',500)),'veg':True if expected.get('must_be_veg') or prof['diet'] in ('veg','jain') else None})
   calls+=2; results=r.json(); bad=[]
   blocked={x.lower() for x in prof.get('allergens',[])}
   for dish in results:
    if blocked.intersection({x.lower() for x in dish.get('allergens',[])}): bad.append('allergen')
    if expected.get('must_be_veg') and not dish.get('veg'): bad.append('diet')
   violations+=bool(bad)
   success=bool(results) and not bad
   rows.append({'id':it.get('id'),'success':success,'violations':bad,'tool_calls':2,'latency_ms':round((time.perf_counter()-t)*1000,1),'cost_usd':0.0})
 elapsed=time.perf_counter()-start
 report={'intents_run':len(rows),'task_success_rate':round(sum(x['success'] for x in rows)/max(1,len(rows)),3),'constraint_violations':int(violations),'average_tool_calls':round(statistics.mean(x['tool_calls'] for x in rows),2) if rows else 0,'average_latency_ms':round(statistics.mean(x['latency_ms'] for x in rows),1) if rows else 0,'estimated_cost_usd':0.0,'wall_time_seconds':round(elapsed,2),'note':'Commerce filter smoke evaluation only; connect the final LLM agent and extend assertions before reporting assignment-level agent success.'}
 print(json.dumps({'summary':report,'results':rows},indent=2))
if __name__=='__main__':main()
