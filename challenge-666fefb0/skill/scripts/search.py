#!/usr/bin/env python3
import argparse
import importlib.util
import json
from pathlib import Path

ap=argparse.ArgumentParser(description='Search the organizer output without network access.')
ap.add_argument('--output',required=True,help='Organizer output directory containing search_index.json')
ap.add_argument('--query',required=True,help='Case-insensitive substring over source, metadata, tags, hashes and text excerpt')
ap.add_argument('--save',action='store_true',help='Also save this query to search_results.json in the output directory')
a=ap.parse_args()
out=Path(a.output)
index=json.loads((out/'search_index.json').read_text())
spec=importlib.util.spec_from_file_location('organizer',Path(__file__).with_name('organize.py'))
organizer=importlib.util.module_from_spec(spec);spec.loader.exec_module(organizer)
record={'query':a.query,'matches':organizer.search_rows(index,a.query)}
print(json.dumps(record,ensure_ascii=False,indent=2))
if a.save:
    path=out/'search_results.json'
    records=json.loads(path.read_text()) if path.exists() else []
    records=[r for r in records if r.get('query')!=a.query]+[record]
    path.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
    result_path=out/'result.json'
    result=json.loads(result_path.read_text());result['search_results']=records
    result_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
