import hashlib,json,re,sqlite3,os,time,math,uuid
from datetime import date
from collections import Counter
from pathlib import Path
from . import WORKSPACE,OUTPUT
from .embedding import model

FILES={'business.md','rules.md','fields.md','sop.md','exceptions.md','admin.md'}
ROLES={'FINANCE','WAREHOUSE','SUPERVISOR','ADMIN'}
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def tokens(text):
    out=re.findall(r'[a-z][a-z0-9_]+',text.lower())
    for run in re.findall('[\u4e00-\u9fff]+',text):out += [run[i:i+2] for i in range(len(run)-1)]
    return out

def approved(root=None):
    root=(root or WORKSPACE/'knowledge').resolve();reg=json.loads((root/'registry.json').read_bytes());seen=set();docs=[]
    for d in reg['documents']:
        name=d['source_path'];path=(root/name).resolve()
        if name not in FILES or name in seen or path.parent!=root or path.is_symlink():raise ValueError('SOURCE_NOT_ALLOWLISTED')
        if d['document_id']!='lg-'+name[:-3]:raise ValueError('DOCUMENT_ID_REJECTED')
        seen.add(name)
        if d['status'] not in ('DRAFT','APPROVED','SUPERSEDED','ARCHIVED'):raise ValueError('DOCUMENT_STATUS_REJECTED')
        if d['status']!='APPROVED' or d['effective_date']>date.today().isoformat() or d['document_id'] in reg.get('unresolved_conflicts',[]):continue
        if not re.fullmatch(r'7\.1b-v[1-9][0-9]*',d['version']) or d['approval_status']!='IMPLEMENTER_CODE_REVIEWED_SYNTHETIC_HELP' or d['allow_external'] is not True:raise ValueError('SOURCE_NOT_APPROVED')
        if not d['applicable_role'] or not set(d['applicable_role'])<=ROLES:raise ValueError('ROLE_REJECTED')
        if sha(path)!=d['source_hash']:raise ValueError('SOURCE_HASH_MISMATCH')
        text=path.read_text(encoding='utf8')
        if re.search(r'sk-[A-Za-z0-9_-]{12}|ground_truth|password_hash|Bearer\s+[A-Za-z0-9_-]{8}',text,re.I):raise ValueError('UNSAFE_KNOWLEDGE')
        docs.append((d,text))
    if not docs:raise ValueError('EMPTY_APPROVED_INDEX')
    return reg,docs

def chunks(meta,text):
    lines=text.splitlines();starts=[i for i,line in enumerate(lines) if line.startswith('## ')]
    for number,start in enumerate(starts):
        end=starts[number+1] if number+1<len(starts) else len(lines)
        heading=lines[start][3:];sid,title=heading.split(' | ',1)
        content='\n'.join(lines[start+1:end]).strip()
        # Short semantically complete sections stay intact; long sections split at paragraph/sentence boundaries.
        parts=[];part=''
        for para in re.split(r'\n\s*\n',content):
            if len(para)>800 and not para.startswith('|'):
                units=re.findall(r'.+?(?:[。！？]|$)',para)
            else:units=[para]
            for unit in units:
                if part and len(part)+len(unit)>800:parts.append(part.strip());part=part[-80:]+'\n'
                part+=unit+'\n'
        if part.strip():parts.append(part.strip())
        for index,content in enumerate(parts):
            identity={'document_id':meta['document_id'],'version':meta['version'],'section_id':sid,'part':index,'content':content}
            yield {**identity,'chunk_id':'CH-'+digest(identity)[:20],'title':title,'document_title':meta['title'],'content_hash':hashlib.sha256(content.encode()).hexdigest(),
                   'source_path':meta['source_path'],'source_hash':meta['source_hash'],'paragraph':index+1,'line_start':start+2,'line_end':end,
                   'roles':meta['applicable_role'],'status':meta['status'],'category':meta['category'],'source_url':'/api/v2/rag/source/'+meta['document_id']+'/'+sid}

class Index:
    def __init__(self,folder=None,source_root=None):
        self.folder=Path(folder or OUTPUT/'knowledge');self.folder.mkdir(parents=True,exist_ok=True)
        if not self.folder.resolve().is_relative_to(OUTPUT.resolve()):raise ValueError('INDEX_PATH_REJECTED')
        self.pointer=self.folder/'active.json'
        self.source_root=Path(source_root or WORKSPACE/'knowledge')

    def ingest(self,source=None,rebuild=False):
        reg,documents=approved(source or self.source_root);allchunks=[c for d,t in documents for c in chunks(d,t)]
        emb=model();identity={'registry':reg,'model':emb.manifest,'chunk_policy':'semantic-v1-max800char-overlap80-short-sections-intact'}
        ident='IDX-'+digest(identity)[:20];dest=self.folder/(ident+'.db')
        previous=json.loads(self.pointer.read_bytes())['index_id'] if self.pointer.exists() else None
        if dest.exists():
            self.verify(ident)
            self.activate(ident)
            return {'index_id':ident,'chunks':len(allchunks),'documents':len(documents),'deduplicated':True,'previous':previous}
        import numpy as np
        started=time.perf_counter();vectors=emb.encode([x['title']+'\n'+x['content'] for x in allchunks])
        temp=dest.with_suffix('.building-'+uuid.uuid4().hex[:8])
        with sqlite3.connect(temp) as db:
            db.execute('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            db.execute('CREATE TABLE chunks(chunk_id TEXT PRIMARY KEY,document_id TEXT,section_id TEXT,version TEXT,status TEXT,roles TEXT,payload TEXT,vector BLOB)')
            for c,v in zip(allchunks,vectors):
                db.execute('INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?)',(c['chunk_id'],c['document_id'],c['section_id'],c['version'],c['status'],canonical(c['roles']),canonical(c),v.tobytes()))
            db.execute('INSERT INTO meta VALUES (?,?)',('identity',canonical(identity)))
            db.execute('INSERT INTO meta VALUES (?,?)',('chunks_hash',digest(allchunks)))
        db.close()  # sqlite context commits but does not close; Windows rename needs the handle released.
        os.replace(temp,dest)
        manifest={'index_id':ident,'database_sha256':sha(dest),'documents':len(documents),'chunks':len(allchunks),'model_revision':emb.manifest['revision'],'build_ms':int((time.perf_counter()-started)*1000)}
        (self.folder/(ident+'.json')).write_bytes(json.dumps(manifest,ensure_ascii=False,indent=2).encode());self.activate(ident)
        return {**manifest,'deduplicated':False,'previous':previous}

    def verify(self,ident=None):
        if ident is None:ident=json.loads(self.pointer.read_bytes())['index_id']
        if not re.fullmatch(r'IDX-[a-f0-9]{20}',ident):raise ValueError('INDEX_ID_REJECTED')
        p=self.folder/(ident+'.db');m=json.loads((self.folder/(ident+'.json')).read_bytes())
        if sha(p)!=m['database_sha256']:raise ValueError('INDEX_HASH_MISMATCH')
        with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('INDEX_CORRUPT')
        return m

    def activate(self,ident):
        self.verify(ident);data={'index_id':ident};temp=self.pointer.with_suffix('.new');temp.write_bytes(canonical(data).encode());os.replace(temp,self.pointer)

    def rows(self,role,version=None):
        if role not in ROLES:raise ValueError('ROLE_REJECTED')
        m=self.verify();p=self.folder/(m['index_id']+'.db')
        with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True) as db:
            # SQL role/status/version filtering happens BEFORE BM25, vector scoring, and model context.
            rows=db.execute("SELECT payload,vector FROM chunks WHERE status='APPROVED' AND EXISTS(SELECT 1 FROM json_each(chunks.roles) WHERE value=?) AND (? IS NULL OR version=?)",(role,version,version)).fetchall()
        authority={(d['document_id'],d['version'],d['source_hash']) for d,t in approved(self.source_root)[1]}
        return [(c,v) for payload,v in rows if (c:=json.loads(payload)) and (c['document_id'],c['version'],c['source_hash']) in authority]

    def retrieve(self,question,role,top_k=5,strategy='hybrid',version=None,threshold=.0):
        if strategy not in ('keyword','vector','hybrid') or not 1<=top_k<=8:raise ValueError('RETRIEVAL_CONFIG_REJECTED')
        start=time.perf_counter();rows=self.rows(role,version)
        if not rows:return []
        counts=[Counter(tokens(c['title']+' '+c['content'])) for c,v in rows];query=set(tokens(question));N=len(rows);avg=sum(sum(x.values()) for x in counts)/N
        lexical=[]
        for i,x in enumerate(counts):
            value=0
            for t in query&x.keys():
                df=sum(t in a for a in counts);tf=x[t];value+=math.log(1+(N-df+.5)/(df+.5))*tf*2.2/(tf+1.2*(.25+.75*sum(x.values())/avg))
            # Exact schema/rule identifiers retain importance in multilingual queries.
            for token in re.findall(r'[A-Za-z][A-Za-z0-9_]+',question):
                if token.lower() in (rows[i][0]['title']+' '+rows[i][0]['content']).lower():value+=8
            lexical.append(value)
        semantic=[0.0]*N
        if strategy!='keyword':
            import numpy as np
            matrix=np.stack([np.frombuffer(v,dtype=np.float32) for c,v in rows]);semantic=(matrix@model().encode([question],query=True)[0]).tolist()
        order_l=sorted(range(N),key=lambda i:(-lexical[i],rows[i][0]['chunk_id']));order_v=sorted(range(N),key=lambda i:(-semantic[i],rows[i][0]['chunk_id']))
        rank_l={i:r for r,i in enumerate(order_l)};rank_v={i:r for r,i in enumerate(order_v)}
        scores=[lexical[i] if strategy=='keyword' else semantic[i] if strategy=='vector' else (.8/(20+rank_l[i])+.2/(20+rank_v[i])) for i in range(N)]
        order=sorted(range(N),key=lambda i:(-scores[i],rows[i][0]['chunk_id']));out=[];seen=set()
        for i in order:
            if scores[i]<threshold:continue
            if strategy=='keyword' and lexical[i]<=0:continue
            c=rows[i][0];key=(c['document_id'],c['section_id'])
            if key in seen:continue
            seen.add(key);out.append({**c,'score':round(scores[i],6),'keyword_score':round(lexical[i],6),'vector_score':round(semantic[i],6),'retrieval_ms':round((time.perf_counter()-start)*1000,3)})
            if len(out)>=top_k:break
        return out

    def source(self,role,document_id,section_id):
        rows=[c for c,v in self.rows(role) if c['document_id']==document_id and c['section_id']==section_id]
        if not rows:raise ValueError('SOURCE_NOT_ACCESSIBLE')
        return rows
