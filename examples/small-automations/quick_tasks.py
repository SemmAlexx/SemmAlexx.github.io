"""Ten original, bounded automation examples. MIT; AI-assisted development.

Run all synthetic examples: python quick_tasks.py demo --output demo-run
Run one fixed example schema: python quick_tasks.py run csv-dedupe --input source.csv --output result.csv
These are local reference workflows, not client cases or arbitrary-schema products.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
SCHEMAS = {
    'contacts': ['contact_id', 'name', 'email'],
    'sales': ['order_id', 'region', 'amount'],
    'invoices': ['invoice_id', 'amount'],
    'validation': ['order_id', 'email', 'amount'],
    'events': ['event_id', 'timestamp'],
}

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def target(inputs, output):
    out = Path(output).resolve()
    if out in [Path(p).resolve() for p in inputs]:
        raise ValueError('Output must differ from every source path')
    out.parent.mkdir(parents=True, exist_ok=True)
    return out

def small_file(path):
    if Path(path).stat().st_size > MAX_BYTES:
        raise ValueError('Input exceeds the 5 MB reference limit')

def read_csv(path, schema, delimiter=','):
    small_file(path)
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, delimiter=delimiter, strict=True)
        if reader.fieldnames != schema:
            raise ValueError('Expected exact header: ' + ','.join(schema))
        rows=[]
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError('Malformed row width')
            rows.append(row)
            if len(rows)>MAX_ROWS: raise ValueError('Row limit exceeded')
    return rows

def literal(value):
    s = str(value)
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s

def write_csv(inputs, output, schema, rows):
    out=target(inputs,output)
    buf=io.StringIO(newline='')
    writer=csv.DictWriter(buf,fieldnames=schema,lineterminator='\n')
    writer.writeheader()
    writer.writerows({k:literal(row[k]) for k in schema} for row in rows)
    fd,tmp=tempfile.mkstemp(dir=out.parent,suffix='.csv')
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f:f.write(buf.getvalue())
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def money(value):
    try: d=Decimal(str(value))
    except InvalidOperation as e:raise ValueError('Invalid amount') from e
    if not d.is_finite() or d<0:raise ValueError('Amount must be finite and nonnegative')
    try:return d.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    except InvalidOperation as e:raise ValueError('Amount is outside reference precision') from e

def unique(rows,key):
    found={}
    for row in rows:
        if row[key] is None:raise ValueError('Missing key')
        value=str(row[key]).strip()
        if not value or value in found:raise ValueError('Missing or duplicate key: '+value)
        found[value]=row
    return found

def csv_dedupe(inputs, output):
    rows=read_csv(inputs[0],SCHEMAS['contacts']); found={}; kept=[]
    for row in rows:
        key=row['contact_id'].strip()
        if not key:raise ValueError('Missing contact ID')
        if key in found:
            if found[key]!=row:raise ValueError('Conflicting duplicate; human rule required')
            continue
        found[key]=row;kept.append(row)
    write_csv(inputs,output,SCHEMAS['contacts'],kept)
    return {'inputRows':len(rows),'outputRows':len(kept),'exactDuplicatesRemoved':len(rows)-len(kept)}

def json_flatten(inputs, output):
    small_file(inputs[0]);raw=json.loads(Path(inputs[0]).read_text(encoding='utf-8'))
    if not isinstance(raw,list) or len(raw)>MAX_ROWS:raise ValueError('Expected bounded JSON record list')
    rows=[]
    for item in raw:
        if not isinstance(item,dict) or set(item)!={'order_id','customer','amount'}:raise ValueError('Unexpected JSON schema')
        if not isinstance(item['customer'],dict) or set(item['customer'])!={'name'}:raise ValueError('Unexpected customer schema')
        if not isinstance(item['customer']['name'],str):raise ValueError('Expected a customer name')
        if not isinstance(item['order_id'],str):raise ValueError('Expected string order ID')
        rows.append({'order_id':item['order_id'],'customer_name':item['customer']['name'],'amount':str(money(item['amount']))})
    unique(rows,'order_id')
    write_csv(inputs,output,['order_id','customer_name','amount'],rows)
    return {'inputRecords':len(raw),'outputRows':len(rows),'mappedFields':3}

def csv_merge(inputs, output):
    rows=[]
    for p in inputs:rows.extend(read_csv(p,SCHEMAS['sales']))
    unique(rows,'order_id')
    for row in rows:row['amount']=str(money(row['amount']))
    write_csv(inputs,output,SCHEMAS['sales'],rows)
    return {'inputFiles':len(inputs),'outputRows':len(rows),'uniqueOrderIds':True}

def reconcile(inputs, output):
    if len(inputs)!=2:raise ValueError('Exactly two sources required')
    left=unique(read_csv(inputs[0],SCHEMAS['invoices']),'invoice_id')
    right=unique(read_csv(inputs[1],SCHEMAS['invoices']),'invoice_id');rows=[]
    counts=defaultdict(int)
    for key in sorted(set(left)|set(right)):
        a=money(left[key]['amount']) if key in left else None
        b=money(right[key]['amount']) if key in right else None
        status='missing_left' if a is None else 'missing_right' if b is None else 'matched' if a==b else 'amount_changed'
        counts[status]+=1
        rows.append({'invoice_id':key,'left_amount':'' if a is None else str(a),'right_amount':'' if b is None else str(b),'status':status})
    write_csv(inputs,output,['invoice_id','left_amount','right_amount','status'],rows)
    return {'comparisonRows':len(rows),'statuses':dict(counts)}

def validate_rows(inputs, output):
    rows=read_csv(inputs[0],SCHEMAS['validation']);accepted=0
    for row in rows:
        errors=[]
        if not row['order_id'].strip():errors.append('missing_order_id')
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',row['email']):errors.append('email_shape')
        try:money(row['amount'])
        except ValueError:errors.append('invalid_amount')
        row['validation']='review' if errors else 'accepted'
        row['issues']=';'.join(errors)
        accepted+=not errors
    write_csv(inputs,output,SCHEMAS['validation']+['validation','issues'],rows)
    return {'rows':len(rows),'accepted':accepted,'review':len(rows)-accepted,'emailDeliverabilityChecked':False}

def utc_dates(inputs, output):
    rows=read_csv(inputs[0],SCHEMAS['events'])
    unique(rows,'event_id')
    for row in rows:
        dt=datetime.fromisoformat(row['timestamp'].replace('Z','+00:00'))
        if dt.tzinfo is None or dt.utcoffset() is None:raise ValueError('Explicit timezone offset required')
        row['timestamp']=dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
    write_csv(inputs,output,SCHEMAS['events'],rows)
    return {'events':len(rows),'outputTimezone':'UTC','guessedTimezones':0}

def delimiter_conversion(inputs, output):
    rows=read_csv(inputs[0],SCHEMAS['contacts'],delimiter=';')
    write_csv(inputs,output,SCHEMAS['contacts'],rows)
    return {'rows':len(rows),'inputDelimiter':';','outputDelimiter':',','encoding':'UTF-8'}

def excel_rows(path,sheet,schema):
    from openpyxl import load_workbook
    small_file(path)
    if Path(path).suffix.lower()!='.xlsx':raise ValueError('Only plain .xlsx sources supported')
    with zipfile.ZipFile(path) as archive:
        infos=archive.infolist()
        if len(infos)>1000 or sum(i.file_size for i in infos)>50*1024*1024:raise ValueError('Expanded workbook limit exceeded')
    wb=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    try:
        if wb.sheetnames!=[sheet]:raise ValueError('Expected one sheet named '+sheet)
        ws=wb[sheet]
        if ws.max_row>MAX_ROWS+1 or ws.max_column!=len(schema):raise ValueError('Workbook dimensions outside reference schema')
        data=[]
        for cells in ws.iter_rows():
            if any(c.data_type in ('f','e') for c in cells):raise ValueError('Formula and error cells require a separate scope')
            data.append([c.value for c in cells])
        if not data or data[0]!=schema:raise ValueError('Unexpected workbook header')
        return [dict(zip(schema,row)) for row in data[1:]]
    finally:wb.close()

def write_excel(inputs,output,title,schema,rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    from openpyxl.utils import get_column_letter
    out=target(inputs,output)
    if out.suffix.lower()!='.xlsx':raise ValueError('Expected .xlsx output')
    wb=Workbook();ws=wb.active;ws.title=title
    for row in [dict(zip(schema,schema))]+rows:
        ws.append([str(row[k]) if isinstance(row[k],Decimal) else row[k] for k in schema])
    for cells in ws:
        for cell in cells:
            if isinstance(cell.value,str):cell.data_type='s'
            cell.alignment=Alignment(vertical='top')
    for cell in ws[1]:
        cell.font=Font(color='FFFFFF',bold=True);cell.fill=PatternFill('solid',fgColor='172B39')
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for col in range(1,len(schema)+1):ws.column_dimensions[get_column_letter(col)].width=25
    fd,tmp=tempfile.mkstemp(dir=out.parent,suffix='.xlsx');os.close(fd)
    try:wb.save(tmp);os.replace(tmp,out)
    finally:
        wb.close()
        if os.path.exists(tmp):os.unlink(tmp)

def excel_cleanup(inputs,output):
    rows=excel_rows(inputs[0],'Contacts',SCHEMAS['contacts']);unique(rows,'contact_id')
    for row in rows:
        if any(not isinstance(v,str) for v in row.values()):raise ValueError('Expected text contact fields')
        for k in row:row[k]=row[k].strip()
        row['email']=row['email'].lower()
    write_excel(inputs,output,'Clean contacts',SCHEMAS['contacts'],rows)
    return {'inputRows':len(rows),'outputRows':len(rows),'outputSheets':1,'formulasGenerated':0}

def excel_report(inputs,output):
    rows=excel_rows(inputs[0],'Sales',SCHEMAS['sales']);unique(rows,'order_id')
    totals=defaultdict(lambda:Decimal('0'));counts=defaultdict(int)
    for row in rows:
        if not isinstance(row['region'],str) or not row['region'].strip():raise ValueError('Region required')
        key=row['region'].strip();totals[key]+=money(row['amount']);counts[key]+=1
    result=[{'region':key,'orders':counts[key],'total_amount':str(totals[key])} for key in sorted(totals)]
    write_excel(inputs,output,'Region totals',['region','orders','total_amount'],result)
    return {'orders':len(rows),'regions':len(result),'grandTotal':str(sum(totals.values(),Decimal('0'))),'calculation':'Python Decimal; no Excel recalculation required'}

def excel_merge(inputs,output):
    rows=[]
    for path in inputs:
        for row in excel_rows(path,'Sales',SCHEMAS['sales']):rows.append({**row,'source_file':Path(path).name})
    unique(rows,'order_id')
    for row in rows:row['amount']=str(money(row['amount']))
    write_excel(inputs,output,'Consolidated',SCHEMAS['sales']+['source_file'],rows)
    return {'inputWorkbooks':len(inputs),'outputRows':len(rows),'sourceColumn':True}

TASKS={
 'csv-dedupe':csv_dedupe,'json-flatten':json_flatten,'csv-merge':csv_merge,
 'reconcile':reconcile,'validate':validate_rows,'utc-dates':utc_dates,
 'csv-delimiter':delimiter_conversion,'excel-cleanup':excel_cleanup,
 'excel-report':excel_report,'excel-merge':excel_merge,
}

def run_task(task,inputs,output):
    if not inputs or (len(inputs)!=1 and task not in {'csv-merge','reconcile','excel-merge'}):raise ValueError('Unexpected input count')
    if len(inputs)>5:raise ValueError('At most five input files')
    target(inputs,output)
    before={str(p):digest(p) for p in inputs}
    receipt=TASKS[task](inputs,output)
    if any(digest(p)!=sha for p,sha in before.items()):raise RuntimeError('Source changed')
    return {'task':task,**receipt,'sourcePreserved':True,'outputSha256':digest(output)}

def demo(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True);receipts=[]
    contacts=[{'contact_id':'C-001','name':'Morgan Vale','email':'morgan@example.invalid'}, {'contact_id':'C-002','name':'Casey North','email':'casey@example.invalid'}]
    sales1=[{'order_id':'DEMO-001','region':'North','amount':'120.50'},{'order_id':'DEMO-002','region':'South','amount':'7.00'}]
    sales2=[{'order_id':'DEMO-003','region':'North','amount':'89.00'}]
    for task in TASKS:
        folder=root/task;folder.mkdir(exist_ok=True);inputs=[];out=folder/('result.xlsx' if task.startswith('excel-') else 'result.csv')
        def csv_input(name,schema,rows,delimiter=','):
            path=folder/name
            with path.open('w',encoding='utf-8',newline='') as f:
                w=csv.DictWriter(f,fieldnames=schema,delimiter=delimiter,lineterminator='\n');w.writeheader();w.writerows(rows)
            inputs.append(path)
        def xlsx_input(name,title,schema,rows):
            path=folder/name;write_excel([],path,title,schema,rows);inputs.append(path)
        if task=='csv-dedupe':csv_input('source.csv',SCHEMAS['contacts'],contacts+[contacts[0]])
        elif task=='json-flatten':
            path=folder/'source.json';path.write_text(json.dumps([{'order_id':r['order_id'],'customer':{'name':contacts[i]['name']},'amount':r['amount']} for i,r in enumerate(sales1)],indent=2));inputs=[path]
        elif task=='csv-merge':
            csv_input('north-south.csv',SCHEMAS['sales'],sales1);csv_input('late-orders.csv',SCHEMAS['sales'],sales2)
        elif task=='reconcile':
            csv_input('ledger-a.csv',SCHEMAS['invoices'],[{'invoice_id':'I-001','amount':'120.50'},{'invoice_id':'I-002','amount':'7.00'},{'invoice_id':'I-003','amount':'89.00'}])
            csv_input('ledger-b.csv',SCHEMAS['invoices'],[{'invoice_id':'I-001','amount':'120.50'},{'invoice_id':'I-002','amount':'8.00'},{'invoice_id':'I-004','amount':'45.60'}])
        elif task=='validate':csv_input('source.csv',SCHEMAS['validation'],[{'order_id':'DEMO-001','email':'morgan@example.invalid','amount':'120.5'},{'order_id':'','email':'missing-at','amount':'NaN'},{'order_id':'DEMO-003','email':'casey@example.invalid','amount':'-2'}])
        elif task=='utc-dates':csv_input('source.csv',SCHEMAS['events'],[{'event_id':'E-001','timestamp':'2026-12-12T15:30:00+02:00'},{'event_id':'E-002','timestamp':'2026-12-12T08:30:00-05:00'}])
        elif task=='csv-delimiter':csv_input('source.csv',SCHEMAS['contacts'],[{**contacts[0],'name':'Morgan; Vale'},{**contacts[1],'name':'Casey, North'}],';')
        elif task=='excel-cleanup':xlsx_input('source.xlsx','Contacts',SCHEMAS['contacts'],[{**r,'name':'  '+r['name']+'  ','email':r['email'].upper()} for r in contacts])
        elif task=='excel-report':xlsx_input('source.xlsx','Sales',SCHEMAS['sales'],sales1+sales2)
        elif task=='excel-merge':
            xlsx_input('region-a.xlsx','Sales',SCHEMAS['sales'],sales1);xlsx_input('region-b.xlsx','Sales',SCHEMAS['sales'],sales2)
        receipts.append(run_task(task,inputs,out))
    (root/'receipts.json').write_text(json.dumps(receipts,indent=2)+'\n')
    return receipts

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    dp=sub.add_parser('demo');dp.add_argument('--output',type=Path,required=True)
    rp=sub.add_parser('run');rp.add_argument('task',choices=TASKS);rp.add_argument('--input',nargs='+',type=Path,required=True);rp.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=demo(args.output) if args.command=='demo' else run_task(args.task,args.input,args.output)
    print(json.dumps(result,indent=2))
