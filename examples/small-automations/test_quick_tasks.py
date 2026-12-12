import csv
import json
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook, load_workbook
import quick_tasks as q

class WorkflowChecks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.receipts=q.demo(self.root)
    def tearDown(self):self.tmp.cleanup()
    def rows(self,task):
        with (self.root/task/'result.csv').open(newline='') as f:return list(csv.DictReader(f))
    def workbook(self,task):
        wb=load_workbook(self.root/task/'result.xlsx',read_only=True,data_only=False)
        try:return [list(r) for r in wb.active.values]
        finally:wb.close()
    def source(self,task):return self.root/task/'source.csv'
    def changed_csv(self,task,schema,rows,name='bad.csv'):
        path=self.root/task/name
        with path.open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=schema);w.writeheader();w.writerows(rows)
        return path
    def test_01_exact_duplicates_removed(self):
        rows=self.rows('csv-dedupe');self.assertEqual([r['contact_id'] for r in rows],['C-001','C-002'])
    def test_02_nested_json_mapping(self):
        self.assertEqual(self.rows('json-flatten')[1],{'order_id':'DEMO-002','customer_name':'Casey North','amount':'7.00'})
    def test_03_merge_preserves_source_order(self):
        self.assertEqual([r['order_id'] for r in self.rows('csv-merge')],['DEMO-001','DEMO-002','DEMO-003'])
    def test_04_reconciliation_classifies_all_differences(self):
        self.assertEqual([r['status'] for r in self.rows('reconcile')],['matched','amount_changed','missing_right','missing_left'])
    def test_05_invalid_rows_retain_reasons(self):
        rows=self.rows('validate');self.assertEqual(rows[0]['validation'],'accepted')
        self.assertEqual(rows[1]['issues'],'missing_order_id;email_shape;invalid_amount')
        self.assertEqual(rows[2]['issues'],'invalid_amount')
    def test_06_offsets_resolve_same_utc_instant(self):
        self.assertEqual([r['timestamp'] for r in self.rows('utc-dates')],['2026-12-12T13:30:00Z']*2)
    def test_07_delimiter_handles_embedded_punctuation(self):
        self.assertEqual([r['name'] for r in self.rows('csv-delimiter')],['Morgan; Vale','Casey, North'])
    def test_08_excel_clean_values(self):
        data=self.workbook('excel-cleanup');self.assertEqual(data[1],['C-001','Morgan Vale','morgan@example.invalid'])
    def test_09_excel_report_exact_totals(self):
        self.assertEqual(self.workbook('excel-report')[1:],[['North',2,'209.50'],['South',1,'7.00']])
    def test_10_excel_merge_has_provenance(self):
        rows=self.workbook('excel-merge');self.assertEqual(len(rows),4)
        self.assertEqual(rows[-1],['DEMO-003','North','89.00','region-b.xlsx'])
    def test_every_workflow_preserves_sources(self):
        self.assertEqual(len(self.receipts),10);self.assertTrue(all(r['sourcePreserved'] for r in self.receipts))
    def test_conflicting_duplicate_does_not_replace_output(self):
        path=self.changed_csv('csv-dedupe',q.SCHEMAS['contacts'],[{'contact_id':'A','name':'X','email':'x@example.invalid'},{'contact_id':'A','name':'Y','email':'y@example.invalid'}])
        out=self.root/'csv-dedupe/result.csv';before=out.read_bytes()
        with self.assertRaises(ValueError):q.run_task('csv-dedupe',[path],out)
        self.assertEqual(before,out.read_bytes())
    def test_source_cannot_be_output(self):
        path=self.source('csv-dedupe');before=path.read_bytes()
        with self.assertRaises(ValueError):q.run_task('csv-dedupe',[path],path)
        self.assertEqual(before,path.read_bytes())
    def test_wrong_csv_header_refused(self):
        path=self.changed_csv('csv-dedupe',['other'],[{'other':'X'}])
        with self.assertRaises(ValueError):q.run_task('csv-dedupe',[path],self.root/'bad-result.csv')
    def test_row_limit_refused(self):
        path=self.changed_csv('csv-dedupe',q.SCHEMAS['contacts'],[{'contact_id':str(i),'name':'Synthetic','email':'a@example.invalid'} for i in range(5001)])
        with self.assertRaises(ValueError):q.run_task('csv-dedupe',[path],self.root/'large-result.csv')
    def test_malformed_json_refused(self):
        path=self.root/'bad.json';path.write_text('[{"order_id": "A"}]')
        with self.assertRaises(ValueError):q.run_task('json-flatten',[path],self.root/'bad-result.csv')
    def test_duplicate_merge_ids_refused(self):
        path=self.root/'csv-merge/north-south.csv'
        with self.assertRaises(ValueError):q.run_task('csv-merge',[path,path],self.root/'bad-result.csv')
    def test_duplicate_reconciliation_keys_refused(self):
        path=self.changed_csv('reconcile',q.SCHEMAS['invoices'],[{'invoice_id':'A','amount':'1'},{'invoice_id':'A','amount':'2'}])
        with self.assertRaises(ValueError):q.run_task('reconcile',[path,self.root/'reconcile/ledger-b.csv'],self.root/'bad-result.csv')
    def test_naive_date_refused(self):
        path=self.changed_csv('utc-dates',q.SCHEMAS['events'],[{'event_id':'E','timestamp':'2026-12-12T15:30:00'}])
        with self.assertRaises(ValueError):q.run_task('utc-dates',[path],self.root/'bad-result.csv')
    def test_amounts_finite_nonnegative_and_rounded(self):
        self.assertEqual(str(q.money('1.005')),'1.01')
        for value in ['NaN','Infinity','-1','missing']:
            with self.subTest(value=value),self.assertRaises(ValueError):q.money(value)
    def test_actual_excel_formula_rejected(self):
        wb=Workbook();ws=wb.active;ws.title='Sales';ws.append(q.SCHEMAS['sales']);ws.append(['A','North','=1+1'])
        path=self.root/'formula.xlsx';wb.save(path);wb.close()
        with self.assertRaises(ValueError):q.run_task('excel-report',[path],self.root/'formula-result.xlsx')
    def test_formula_shaped_excel_text_stays_text(self):
        path=self.root/'literal.xlsx'
        q.write_excel([],path,'Contacts',q.SCHEMAS['contacts'],[{'contact_id':'C','name':'=SUM(1,2)','email':'a@example.invalid'}])
        out=self.root/'literal-result.xlsx';q.run_task('excel-cleanup',[path],out)
        wb=load_workbook(out)
        try:self.assertEqual((wb.active['B2'].value,wb.active['B2'].data_type),('=SUM(1,2)','s'))
        finally:wb.close()
    def test_missing_excel_id_refused(self):
        path=self.root/'missing.xlsx';q.write_excel([],path,'Sales',q.SCHEMAS['sales'],[{'order_id':None,'region':'North','amount':'1'}])
        with self.assertRaises(ValueError):q.run_task('excel-report',[path],self.root/'missing-result.xlsx')
    def test_unexpected_excel_sheet_refused(self):
        path=self.root/'wrong-sheet.xlsx';q.write_excel([],path,'Other',q.SCHEMAS['sales'],[])
        with self.assertRaises(ValueError):q.run_task('excel-report',[path],self.root/'bad-result.xlsx')

if __name__=='__main__':unittest.main(verbosity=2)
