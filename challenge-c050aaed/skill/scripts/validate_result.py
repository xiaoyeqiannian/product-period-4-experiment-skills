#!/usr/bin/env python3
import argparse,json,sys
p=argparse.ArgumentParser(); p.add_argument('result'); p.add_argument('--case-id',required=True); a=p.parse_args()
obj=json.load(open(a.result,encoding='utf-8'))
required=['case_id','status','input_summary','files','annotations','notes','relations','search_results','operations','uncertainties','provenance','change_log']
missing=[k for k in required if k not in obj]
if missing or obj.get('case_id')!=a.case_id or str(obj.get('case_id','')).startswith('EXAMPLE-'):
 print(json.dumps({'status':'invalid','missing':missing,'case_id':obj.get('case_id')})); sys.exit(1)
print(json.dumps({'status':'valid','case_id':obj['case_id'],'fields':len(required)}))
