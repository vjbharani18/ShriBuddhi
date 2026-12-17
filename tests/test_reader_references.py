"""Execute the shipped reader modules in Node with a small DOM boundary stub.

These tests cover asynchronous initialization and identities, not CSS/layout.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node is required')


def run_js(script):
    proc = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True,
                          text=True, encoding='utf-8')
    assert proc.returncode == 0, proc.stderr


def test_backlinks_late_load_raw_identity_legacy_route_and_repeated_start():
    run_js(r"""
const assert = require('node:assert/strict');
const fs = require('fs'); const vm = require('vm');
const handlers = {}, marks = [], requests = [], timers = [];
const row = { appendChild(mark) { marks.push(mark); } };
const card = {id:'shloka-1', querySelector(s) {
  return s === '.dge-bl-mark' ? marks[0] : row;
}};
const list = {};
const document = {
  readyState:'complete', currentScript:{src:'https://example.test/js/backlinks.js'},
  addEventListener(k, f) { handlers[k] = f; },
  querySelectorAll() { return [card]; }, getElementById() { return list; },
  createElement() { return {dataset:{}, setAttribute(){}}; }
};
let observers = 0;
const window = {addEventListener(){}, dgeUpgradeLegacySlug(s) {return s.replace(/^old\//,'new/');}};
const context = {window, document, URL, console,
  setTimeout(f) {timers.push(f);}, clearTimeout(){},
  MutationObserver:class {constructor(f){this.f=f;} observe(){observers++;} disconnect(){}},
  fetch:async function(u) {
    requests.push(u);
    return {ok:true, json:async()=>u.endsWith('index.json')
      ? {cited:{'old/work':1}, titles:{}}
      : {sources:['old/commentary'], units:{'raw-id':[0]}}};
  }
};
vm.runInNewContext(fs.readFileSync('js/backlinks.js','utf8'),context);
(async()=>{
  // The original one-shot timer fires before a slow corpus is ready.
  await timers.shift()();
  assert.equal(requests.length,0);
  window.currentGranthaSlug='new/work';
  window.stotraData={shlokas:{1:{unitId:'raw-id',vedicId:'Human display label'}}};
  await window.dgeBacklinksStart();
  assert.equal(marks.length,1);
  assert.equal(marks[0].dataset.unit,'raw-id');
  assert.ok(requests[1].endsWith('old__work.json'));
  await window.dgeBacklinksStart();
  assert.equal(requests.length,2);
  assert.equal(observers,1);
})().catch(e=>{console.error(e);process.exitCode=1;});
""")


def test_reference_spans_missing_data_keyboard_and_invalid_coordinates():
    run_js(r"""
const assert=require('node:assert/strict'), fs=require('fs'), vm=require('vm');
const handlers={}, opened=[];
function word(){
 const classes=new Set(), attrs={};
 return {attrs, classList:{contains:k=>classes.has(k),add(...ks){ks.forEach(k=>classes.add(k));}},
  setAttribute(k,v){attrs[k]=v;},getAttribute:k=>attrs[k],
  closest(s){return classes.has('dge-ref')?this:null;}};
}
const words=[word(),word(),word()];
const block={querySelectorAll:()=>words,getAttribute:()=> 'commentary'};
const attrs={};
const card={id:'shloka-1',querySelectorAll:()=>[block],
 getAttribute:k=>attrs[k],setAttribute(k,v){attrs[k]=v;}};
const document={addEventListener(k,f){handlers[k]=f;}};
const window={open(...a){opened.push(a);}};
vm.runInNewContext(fs.readFileSync('js/reference-links.js','utf8'),
 {window,document,console,localStorage:{getItem(){return null;}}});
assert.equal(window.dgeReferenceMarkAll({querySelectorAll:()=>[card]}),0);
window.dgeReferences={units:{1:{commentary:[
 {t:'sutra',i:'1.1.1',w:[0,2],c:'high'},
 {t:'sutra',i:'1.1.2',w:[2.5,3]},
 {t:'sutra',i:'1.1.3',w:[2,4]}
]}}};
assert.equal(window.dgeReferenceMarkCard(card),2);
assert.equal(words[0].attrs.tabindex,'0');
assert.equal(words[1].attrs.tabindex,undefined);
assert.equal(words[2].attrs['data-ref-href'],undefined);
let prevented=0;
handlers.keydown({key:'Enter',target:words[0],preventDefault(){prevented++;},stopPropagation(){}});
assert.equal(prevented,1);
assert.equal(opened[0][0],'vyakarana/ashtadhyayi.html#1.1.1');
window.FEATURE_FLAGS={showReferenceLinks:false};
handlers.click({target:words[0],preventDefault(){throw Error('disabled link followed');}});
assert.equal(opened.length,1);
""")


def test_explicit_missing_nested_verse_never_falls_back_to_first():
    source = (ROOT / 'js/core.js').read_text(encoding='utf-8')
    start = source.index('function dgeResolveQuickJumpTarget(target) {')
    end = source.index('\n}\n', start) + 2
    run_js("const assert=require('node:assert/strict');\n" + source[start:end] + r"""
let loaded=[], messages=[];
const stotraData={shlokas:{1:{unitId:'chapter',unitNo:'2'},2:{unitId:'chapter',unitNo:'4'}}};
function loadShloka(id){loaded.push(id);}
function showToast(s){messages.push(s);}
dgeResolveQuickJumpTarget({vedicId:'chapter#4'});
assert.deepEqual(loaded,[2]);
dgeResolveQuickJumpTarget({vedicId:'chapter#99'});
dgeResolveQuickJumpTarget({vedicId:'chapter#1'});
assert.deepEqual(loaded,[2]);
assert.equal(messages.length,2);
dgeResolveQuickJumpTarget({vedicId:'chapter'});
assert.deepEqual(loaded,[2,1]);
""")


def test_backlink_audit_reports_missing_passage_without_rewriting_corpus(tmp_path):
    def write(rel, value):
        file = tmp_path / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(value), encoding='utf-8')

    write('data/library.json', {'granthas': []})
    write('data/cited/data.json', {'schema': 'generic', 'items': [
        {'id': '1.1.1', 'sanskrit_text': 'x'}]})
    write('data/citing/data.json', {'schema': 'itihasa_purana_text', 'items': [
        {'id': 'chapter', 'shlokas': [{'number': 2, 'sanskrit_text': 'y'}]}]})
    write('search_index/backlinks/index.json', {'cited': {'cited': 1}})
    write('search_index/backlinks/cited.json', {'sources': ['citing'], 'units': {},
          'odd': {'1.1.1': [[0, 'chapter#2', 'cites'], [0, 'chapter#99', 'cites']]}})
    proc = subprocess.run(['node', str(ROOT / 'tools/audit_backlink_passages.js'),
                           str(tmp_path), str(ROOT)], capture_output=True, text=True,
                          encoding='utf-8')
    assert proc.returncode == 1, proc.stderr
    result = json.loads(proc.stdout)
    assert result['checkedPassages'] == 3
    assert [(f['slug'], f['unit']) for f in result['failures']] == [('citing', 'chapter#99')]
