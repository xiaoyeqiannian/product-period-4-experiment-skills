#!/usr/bin/env python3
import argparse,csv,hashlib,json,os,re,shutil,stat,subprocess
from pathlib import Path

TYPES=[("supplement",r"supp|supporting"),("preprint",r"arxiv|preprint|submitted"),("thesis",r"thesis|dissertation"),("conference",r"conference|proceedings|workshop"),("dataset",r"dataset|data"),("scan",r"scan|scanned")]
FORMAL={"journal","conference","thesis"}

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def text(p):
    if p.suffix.lower()=='.pdf':
        try:return subprocess.check_output(['pdftotext','-f','1','-l','2','-layout',str(p),'-'],stderr=subprocess.DEVNULL,timeout=8).decode('utf-8','replace')[:12000]
        except Exception:return ''
    if p.suffix.lower() in {'.txt','.md','.csv'}:
        try:return p.read_text(errors='replace')[:12000]
        except Exception:return ''
    return ''

def text_with_status(p):
    """Return extracted text plus whether a supported document failed to parse."""
    if p.suffix.lower()=='.pdf':
        try:
            body=subprocess.check_output(['pdftotext','-f','1','-l','2','-layout',str(p),'-'],stderr=subprocess.DEVNULL,timeout=8).decode('utf-8','replace')[:12000]
            return body, False
        except Exception:
            return '', True
    return text(p), False

def clean(s): return re.sub(r'[^A-Za-z0-9._-]+','_',s).strip('_')[:120]
def norm_title(s): return re.sub(r'[^a-z0-9]+',' ',str(s).lower()).strip()

def extract(body,stem):
    """Conservative, evidence-only extraction. Never invents a value."""
    space=stem+' '+body
    doi=re.search(r'10\.\d{4,9}/[-._;()/:a-z0-9]+',space,re.I)
    year=re.search(r'\b(19|20)\d{2}\b',space)
    authors=[]
    am=re.search(r'authors?\s*[:\-]\s*(.+)',space,re.I)
    if am:
        authors=[a.strip() for a in re.split(r'[,;]|\band\b',am.group(1)) if a.strip()]
    journal=None
    for line in body.splitlines():
        s=line.strip()
        if re.search(r'\b(journal|proceedings|transactions)\b',s,re.I) and 'arxiv' not in s.lower():
            journal=s; break
    title=None
    for line in body.splitlines():
        s=line.strip()
        if len(s)<8: continue
        if re.match(r'(authors?|year|doi|journal)\s*[:\-]',s,re.I): continue
        if re.match(r'10\.\d{4,9}/',s): continue
        if re.search(r'provided proper attribution|reproduce the tables|scholarly works|^arxiv:|^abstract$|@|\b(university|institute|department|copyright|creative commons|all rights reserved)\b',s,re.I): continue
        title=s; break
    if not title: title=re.sub(r'[_-]+',' ',stem).strip()
    return {'title':title or None,'authors':authors,'year':int(year.group()) if year else None,
            'doi':doi.group().rstrip('.,') if doi else None,'journal':journal}

def work_key(md):
    """DOI first, then normalized title+author+year fallback (task §4)."""
    if md.get('doi'): return ('doi',md['doi'].lower())
    if md.get('title'):
        return ('tay',norm_title(md['title']),'|'.join(a.lower() for a in md.get('authors') or []),str(md.get('year') or ''))
    return None

def atomic_copy(src,tgt):
    tmp=tgt.with_name(tgt.name+'.part')
    try:
        shutil.copy2(src,tmp); os.replace(tmp,tgt)
    finally:
        if tmp.exists(): tmp.unlink()

def search_rows(index,query):
    needle=str(query).casefold()
    rows=[]
    for item in index:
        fields={}
        for key in ('source_path','destination','sha256','title','authors','year','doi','journal','type','tags','excerpt'):
            value=item.get(key)
            text_value=';'.join(map(str,value)) if isinstance(value,list) else str(value or '')
            if needle in text_value.casefold(): fields[key]=value
        if fields:
            rows.append({k:item.get(k) for k in ('source_path','destination','sha256','title','authors','year','doi','journal','type','tags')}|{'matched_fields':fields})
    return rows

def pdf_preview(src,out,rel):
    target=out/'previews'/Path(rel).with_suffix('')
    target.parent.mkdir(parents=True,exist_ok=True)
    try:
        subprocess.run(['pdftoppm','-f','1','-l','1','-singlefile','-scale-to','1600','-png',str(src),str(target)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=30)
        png=target.with_suffix('.png')
        return {'source_path':rel,'png':str(png.relative_to(out)),'sha256':sha(png),'pages':'1','status':'rendered'}
    except Exception as e:
        return {'source_path':rel,'png':None,'status':'failed','error':type(e).__name__+': '+str(e)}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--input',required=True);ap.add_argument('--output',required=True);ap.add_argument('--case',default='/input/case.json');ap.add_argument('--apply',action='store_true');ap.add_argument('--resume',action='store_true',help='alias of --apply; runs are idempotent and resumable')
    a=ap.parse_args(); apply=a.apply or a.resume
    root,out=Path(a.input),Path(a.output); out.mkdir(parents=True,exist_ok=True)
    case='rehearsal-'+hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]
    cp=Path(a.case); case_data={}
    if cp.exists():
        try:
            case_data=json.loads(cp.read_text()); case=case_data.get('case_id',case)
        except Exception: pass
    mats=[]; failures=[]; byhash={}
    for p in sorted(root.rglob('*')):
        if not p.is_file() or out in p.parents: continue
        rel=str(p.relative_to(root))
        record={'source_path':rel,'extension':p.suffix.lower() or None,'size_bytes':None,'sha256':None,
                'permissions':None,'metadata':{'title':None,'authors':[],'year':None,'doi':None,'journal':None},
                'classification':{'type':'other','evidence':[],'confidence':'low','tags':[]},'uncertainties':[]}
        try:
            st=p.stat(); record['size_bytes']=st.st_size; record['permissions']=oct(stat.S_IMODE(st.st_mode))
            record['sha256']=sha(p)
            body, parse_failed = text_with_status(p)
            raw=(p.stem+' '+body).strip(); low=raw.lower()
            if parse_failed:
                record['uncertainties'].append('content_unreadable')
                failures.append({'source_path':rel,'error':'content_unreadable','recovery':'repair the source or provide a readable, unencrypted PDF; OCR scans without a text layer separately'})
            elif p.suffix.lower() in {'.pdf','.txt','.md','.csv'} and not body.strip():
                record['uncertainties'].append('content_empty')
            record['metadata']=extract(body,p.stem)
            for field,unc in (('year','year_unresolved'),('doi','doi_unresolved'),('journal','journal_unresolved')):
                if not record['metadata'].get(field): record['uncertainties'].append(unc)
            if not record['metadata'].get('authors'): record['uncertainties'].append('authors_unresolved')
            # Unknown or unsupported material must remain conservatively
            # classified as ``other``.  Defaulting to journal would create a
            # false literature label for arbitrary notes, binaries, or empty
            # files when no type evidence is present.
            kind='other'
            administrative=bool(re.search(r'\badministrative\s+(?:note|version)\b',low))
            if not administrative:
                for k,pat in TYPES:
                    if re.search(pat,low): kind=k; break
                if 'supplement' in low and kind=='other': kind='supplement'
                if record['metadata'].get('journal') and kind=='other': kind='journal'
            tags=sorted({t for t in re.findall(r'[a-z]{4,}',norm_title(record['metadata'].get('title') or ''))})[:8]
            evidence=[f'filename:{p.name}']
            evidence.append('administrative_note' if administrative else f'match:{kind}')
            if kind=='journal': evidence.append('journal:'+record['metadata']['journal'])
            record['classification']={'type':kind,'evidence':evidence,'confidence':'medium' if kind!='other' else 'low','tags':tags}
            record['_excerpt']=body[:2000]
            byhash.setdefault(record['sha256'],[]).append(rel); mats.append(record)
        except Exception as e:
            record['uncertainties'].append('unreadable')
            mats.append(record)
            failures.append({'source_path':rel,'error':type(e).__name__+': '+str(e)})
    duplicates=[{'sha256':h,'paths':ps} for h,ps in byhash.items() if len(ps)>1]
    groups={}; ambiguous=[]
    for m in mats:
        if m['sha256'] is None: continue
        k=work_key(m['metadata'])
        if k: groups.setdefault(k,[]).append(m)
    versions=[]
    for k,ms in groups.items():
        seen_hashes=set()
        ms=[m for m in ms if not (m['sha256'] in seen_hashes or seen_hashes.add(m['sha256']))]
        if len(ms)<2: continue
        # No DOI: the title+author+year fallback is only a stable identifier when
        # at least two stable fields (author AND year) are present. With a missing
        # stable field, two different works can share a generic title (and even an
        # author). Keep the nodes independent and record the ambiguity instead of
        # asserting a version relation on title alone.
        if k[0]=='tay' and not (k[2] and k[3]):
            ambiguous.append({'work_key':list(k),'paths':[m['source_path'] for m in ms],
                              'reason':'insufficient_stable_identifiers'})
            continue
        formal=[m for m in ms if m['classification']['type'] in FORMAL]
        retained=(formal[0] if formal else ms[0])['source_path']
        for m in ms:
            t=m['classification']['type']
            if m['source_path']==retained: rel='retained_version'
            elif t=='preprint': rel='preprint_of'
            elif t=='supplement': rel='supplement_of'
            else: rel='alternate_version'
            versions.append({'source_path':m['source_path'],'work_key':list(k),'relation':rel,
                             'retained_path':retained,
                             'evidence':[f"key:{k[0]}",f"type:{t}",f"retained:{retained}"]})
    ops=[]; conflicts=[]; index=[]; previews=[]
    for m in mats:
        md=m['metadata']; year=str(md.get('year') or 'unknown')
        stem=clean(md.get('title') or Path(m['source_path']).stem) or 'untitled'
        dest=Path('literature')/m['classification']['type']/year/(stem+Path(m['source_path']).suffix.lower())
        op={'source_path':m['source_path'],'destination':str(dest),'action':'planned','sha256':m['sha256']}
        if apply and m['sha256'] is not None:
            try:
                target=out/dest; target.parent.mkdir(parents=True,exist_ok=True)
                if target.exists() and sha(target)==m['sha256']:
                    op['action']='already_present'
                elif target.exists():
                    alt=target.with_name(f"{target.stem}__{m['sha256'][:8]}{target.suffix}"); n=1
                    while alt.exists() and sha(alt)!=m['sha256']:
                        alt=target.with_name(f"{target.stem}__{m['sha256'][:8]}_{n}{target.suffix}"); n+=1
                    op['destination']=str(alt.relative_to(out))
                    if alt.exists(): op['action']='already_present'
                    else:
                        atomic_copy(root/m['source_path'],alt); op['action']='copied_conflict_renamed'
                        conflicts.append({'source_path':m['source_path'],'requested_destination':str(dest),
                                          'actual_destination':op['destination'],'reason':'destination_exists_different_content'})
                else:
                    atomic_copy(root/m['source_path'],target); op['action']='copied'
            except Exception as e:
                op.update(action='failed',error=type(e).__name__+': '+str(e))
                failures.append({'source_path':m['source_path'],'error':str(e)})
        ops.append(op)
        item={'source_path':m['source_path'],'destination':op['destination'],'sha256':m['sha256'],
              'title':md['title'],'authors':md['authors'],'year':md['year'],'doi':md['doi'],
              'journal':md['journal'],'type':m['classification']['type'],
              'tags':m['classification']['tags'],'excerpt':m.pop('_excerpt','')}
        index.append(item)
        if apply and op['action']!='failed' and m['extension']=='.pdf' and op['sha256']:
            preview=pdf_preview(out/op['destination'],out,m['source_path']); previews.append(preview)
            if preview['status']=='failed':
                failures.append({'source_path':m['source_path'],'error':'preview_render_failed','recovery':'install Poppler pdftoppm or inspect the copied PDF directly'})
    queries=case_data.get('search_queries',case_data.get('queries',case_data.get('searches',[])))
    if isinstance(queries,str): queries=[queries]
    if not isinstance(queries,list): queries=[]
    search_results=[{'query':q,'matches':search_rows(index,q)} for q in queries if isinstance(q,(str,int,float))]
    previous_path=out/'search_results.json'
    if previous_path.exists():
        try:
            previous=json.loads(previous_path.read_text())
            answered={r['query'] for r in search_results}
            search_results.extend(r for r in previous if isinstance(r,dict) and r.get('query') not in answered)
        except (json.JSONDecodeError,TypeError): pass
    status='partial' if failures else 'complete'
    result={'case_id':case,'status':status,'materials':mats,'duplicates':duplicates,'versions':versions,
            'ambiguous_versions':ambiguous,
            'operations':ops,'conflicts':conflicts,'failures':failures,
            'uncertainties':sorted({u for m in mats for u in m['uncertainties']}),
            'sources':[{'source_path':m['source_path'],'sha256':m['sha256'],'permissions':m['permissions']} for m in mats],
            'uncertainty':[{'source_path':m['source_path'],'items':m['uncertainties']} for m in mats if m['uncertainties']],
            'search_index':'search_index.json','search_results':search_results,'previews':previews,
            'recovery':{'idempotent':True,'atomic_copies':True,'source_never_modified':True,
                        'rerun':'re-run with --apply; identical inputs record already_present and are not duplicated'},
            'summary':{'input_files':len(mats),'copied':sum(1 for o in ops if o['action'] in ('copied','copied_conflict_renamed')),
                       'already_present':sum(1 for o in ops if o['action']=='already_present'),
                       'conflicts':len(conflicts),'failures':len(failures),'duplicate_groups':len(duplicates),'version_links':len(versions)},
            'source':{'input':str(root),'rehearsal':not cp.exists()}}
    contract=case_data.get('output_contract',{})
    contract_fields=list(contract) if isinstance(contract,dict) else contract if isinstance(contract,list) else []
    for field in contract_fields:
        if isinstance(field,str): result.setdefault(field,None)
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)); (out/'operations.jsonl').write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in ops)+'\n')
    (out/'search_index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n')
    (out/'search_results.json').write_text(json.dumps(search_results,ensure_ascii=False,indent=2)+'\n')
    with (out/'manifest.csv').open('w',newline='') as f:
        ops_by_source={o['source_path']:o for o in ops}
        w=csv.writer(f);w.writerow(['source_path','sha256','permissions','destination','action','rollback','type','year','title','authors','journal','doi','tags','uncertainties'])
        for m in mats:
            md=m['metadata']; op=ops_by_source[m['source_path']]
            rollback='source retained; restore by removing only the listed artifacts whose sha256 matches this run'
            w.writerow([m['source_path'],m['sha256'],m['permissions'],op['destination'],op['action'],rollback,m['classification']['type'],md['year'],md['title'],';'.join(md['authors']),md['journal'],md['doi'],';'.join(m['classification']['tags']),';'.join(m['uncertainties'])])
if __name__=='__main__': main()
