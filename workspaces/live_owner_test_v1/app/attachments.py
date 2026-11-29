"""Quarantined synthetic text candidates; byte validation never proves authorization."""
import base64,csv,io,re,hashlib,unicodedata
from datetime import datetime,timezone,timedelta
from typing import Literal
from urllib.parse import quote
from pydantic import Field
from fastapi import Request
from fastapi.responses import Response
from . import core as c,schemas as m

MAX_BYTES=1024*1024
class Upload(m.Strict):
 filename:str=Field(min_length=1,max_length=120)
 content_base64:str=Field(max_length=1500000)
 parent_attachment_id:str|None=Field(default=None,max_length=120)
 synthetic_only_ack:Literal[True]
class Review(m.Strict):
 decision:Literal['ARCHIVE_REFERENCE_ONLY','RETURN']
 explanation:str=Field(min_length=8,max_length=600)
def init(path):
 db=c.connect(path);db.execute('CREATE TABLE IF NOT EXISTS attachment_bytes(record_id TEXT PRIMARY KEY REFERENCES records(id),content BLOB NOT NULL)');db.close()
def allowed(db,user,record):
 if user['role'] in ('FINANCE','SUPERVISOR','ADMIN'):return True
 if user['role']!='WAREHOUSE':return False
 if record['created_by']==user['id']:return True
 case_id=record['data']['case_object_id']
 return bool(db.execute("SELECT 1 FROM work_queue WHERE assignee=? AND pending=1 AND (object_id=? OR json_extract(payload,'$.record.data.case_object_id')=?)",(user['id'],case_id,case_id)).fetchone())
def assigned(db,user,case):
 return bool(db.execute("SELECT 1 FROM work_queue WHERE assignee=? AND pending=1 AND (object_id=? OR json_extract(payload,'$.record.data.case_object_id')=?)",(user['id'],case['object_id'],case['object_id'])).fetchone())
def validate(filename,raw):
 if filename!=unicodedata.normalize('NFKC',filename) or '/' in filename or '\\' in filename or '..' in filename or filename.startswith('.') or any(ord(x)<32 or ord(x)==127 for x in filename):c.fail('UNSAFE_ATTACHMENT_NAME',422)
 ext=filename.lower().rsplit('.',1)[-1]
 if ext not in ('txt','csv') or re.search(r'\.(exe|dll|html?|js|bat|cmd|ps1|vbs|zip|pdf|docm|xlsm)\.',filename,re.I):c.fail('SYNTHETIC_TEXT_FILES_ONLY',422)
 if not raw or len(raw)>MAX_BYTES:c.fail('ATTACHMENT_EMPTY_OR_TOO_LARGE',413)
 if any(raw.startswith(x) for x in (b'PK',b'MZ',b'%PDF',b'\x89PNG',b'GIF8')) or b'\x00' in raw:c.fail('ATTACHMENT_CONTENT_TYPE_REJECTED',422)
 try:text=raw.decode('utf-8-sig')
 except UnicodeDecodeError:c.fail('ATTACHMENT_UTF8_REQUIRED',422)
 if any(ord(x)<32 and x not in '\r\n\t' for x in text):c.fail('ATTACHMENT_CONTROL_BYTES',422)
 if re.search(r'<\s*(script|html|iframe|svg|object|embed|style|body)\b|<!DOCTYPE|<\?xml|javascript:',text,re.I) or 'EICAR-STANDARD-ANTIVIRUS-TEST-FILE' in text:c.fail('ATTACHMENT_ACTIVE_CONTENT_REJECTED',422)
 if ext=='csv':
  try:
   rows=list(csv.reader(io.StringIO(text),strict=True))
   if len(rows)>10000 or any(len(row)>100 or any(len(cell)>5000 for cell in row) for row in rows):c.fail('ATTACHMENT_TABLE_LIMIT',422)
   for row in rows:
    for cell in row:
     value=cell.lstrip()
     if value.startswith(('=','+','@')) or value.startswith('-') and not re.fullmatch(r'-\d+(\.\d+)?',value):c.fail('ATTACHMENT_CSV_FORMULA_REJECTED',422)
  except csv.Error:c.fail('ATTACHMENT_INVALID_CSV',422)
 return ext
def upload(db,user,f,case):
 if user['role']=='WAREHOUSE' and not assigned(db,user,case):c.fail('ATTACHMENT_CASE_NOT_ASSIGNED',403)
 try:raw=base64.b64decode(f.content_base64,validate=True)
 except (ValueError,TypeError):c.fail('INVALID_FILE_ENCODING',422)
 ext=validate(f.filename,raw);parent=c.get(db,user,f.parent_attachment_id,'attachment',current=True) if f.parent_attachment_id else None
 if parent and parent['data']['case_object_id']!=case['object_id']:c.fail('CROSS_CASE_ATTACHMENT',422)
 data={'case_object_id':case['object_id'],'base_input_id':case['data']['input_id'],'filename':f.filename,'format':ext,'byte_count':len(raw),'content_sha256':hashlib.sha256(raw).hexdigest(),'status':'SUBMITTED','expires_at':(datetime.now(timezone.utc)+timedelta(days=30)).isoformat(),'validation':'UTF8_PLAIN_TEXT_POLICY_B5_V1','scanner':'FORMAT_AND_KNOWN_TEST_SIGNATURES_ONLY_NOT_ANTIVIRUS','authenticity':'NOT_VERIFIED','semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED','financial_approval':'NOT_GRANTED','synthetic_only':True}
 r=c.add(db,user,'attachment',data,case,{'case':case['id'],'input':case['data']['input_id']},parent=parent);db.execute('INSERT INTO attachment_bytes VALUES(?,?)',(r['id'],raw));return r
def review(db,user,f,target):
 case=c.get(db,user,target['data']['case_object_id'],'case',current=True)
 if target['data']['base_input_id']!=case['data']['input_id']:c.fail('STALE_ATTACHMENT_INPUT')
 if target['data']['status'] not in ('SUBMITTED','RETURNED_FOR_RESUBMISSION'):c.fail('ATTACHMENT_NOT_PENDING')
 data={**target['data'],'status':'REVIEWED_REFERENCE_ONLY' if f.decision=='ARCHIVE_REFERENCE_ONLY' else 'RETURNED_FOR_RESUBMISSION','reviewer_id':user['id'],'review_reason':f.explanation,'reviewed_at':c.now(),'review_meaning':'仅归档候选附件或退回，不核实其业务事实和收费授权'}
 r=c.add(db,user,'attachment',data,target,{'previous':target['id'],'case':case['id']},parent=target)
 blob=db.execute('SELECT content FROM attachment_bytes WHERE record_id=?',(target['id'],)).fetchone()
 if not blob:c.fail('ATTACHMENT_BYTES_UNAVAILABLE')
 db.execute('INSERT INTO attachment_bytes VALUES(?,?)',(r['id'],blob[0]));return r
def purge(db,user,f,target):
 if len(user['reason'].strip())<8:c.fail('PURGE_REASON_REQUIRED',422)
 if target['data']['status']=='PURGED':c.fail('ATTACHMENT_ALREADY_PURGED')
 # Delete byte copies, not immutable record metadata or historical rules/reviews.
 count=db.execute('DELETE FROM attachment_bytes WHERE record_id IN (SELECT id FROM records WHERE object_id=?)',(target['object_id'],)).rowcount
 return c.add(db,user,'attachment',{**target['data'],'status':'PURGED','purged_by':user['id'],'purged_at':c.now(),'purge_reason':user['reason'],'deleted_byte_versions':count,'backup_erasure':'NOT_GUARANTEED_OLD_BACKUPS_REQUIRE_SEPARATE_DISPOSAL'},target,{'previous':target['id']},parent=target)
def install(app,path):
 @app.get('/api/v2/attachments/{ident}')
 def listing(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:
   case=c.get(db,user,ident,'case',current=True);items=[]
   for r in c.all_heads(db,user,'attachment'):
    if r['data']['case_object_id']!=case['object_id']:continue
    history=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(r['object_id'],))]
    items.append({'record':r,'history':history,'superseded_input':r['data']['base_input_id']!=case['data']['input_id'],'expired':r['data']['expires_at']<c.now()})
   return {'items':items,'can_upload':user['role']=='FINANCE' or user['role']=='WAREHOUSE' and assigned(db,user,case),'policy':'SYNTHETIC_UTF8_TXT_CSV_ONLY','max_bytes':MAX_BYTES,'real_materials_enabled':False}
  finally:db.close()
 @app.get('/api/v2/attachment-download/{ident}')
 def download(ident:str,request:Request):
  info=app.state.authenticate(request);user={**info['user'],'reason':'本人主动下载授权合成附件版本'};db=c.connect(path)
  try:
   from .accounts import validate_session
   db.execute('BEGIN IMMEDIATE');validate_session(db,info);r=c.get(db,user,ident,'attachment');head=c.head(db,r['object_id'])
   if head['data']['status']=='PURGED' or r['data']['expires_at']<c.now():c.fail('ATTACHMENT_PURGED_OR_EXPIRED',410)
   row=db.execute('SELECT content FROM attachment_bytes WHERE record_id=?',(r['id'],)).fetchone()
   if not row:c.fail('ATTACHMENT_BYTES_UNAVAILABLE',410)
   content=row[0]
   if hashlib.sha256(content).hexdigest()!=r['data']['content_sha256']:c.fail('ATTACHMENT_INTEGRITY_FAILED',409)
   c.event(db,user,'DOWNLOAD_SYNTHETIC_ATTACHMENT',user['reason'],r,{'content_sha256':r['data']['content_sha256'],'bytes':len(content)});db.commit()
   return Response(content,media_type='application/octet-stream',headers={'Content-Disposition':f"attachment; filename=synthetic-{r['version']}.{r['data']['format']}; filename*=UTF-8''{quote(r['data']['filename'],safe='')}",'X-Content-SHA256':r['data']['content_sha256']})
  except BaseException:db.rollback();raise
  finally:db.close()
