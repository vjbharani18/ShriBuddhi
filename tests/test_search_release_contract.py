"""Exercise the real search engine with the reader's release eligibility policy.

Fixture postings deliberately put more unavailable works ahead of the public
match than the fuzzy shard budget permits. Filtering only rendered results
would return nothing, so these cover the integration boundary, not just flags.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node required')
GS = (ROOT / 'js/global-search.js').read_text(encoding='utf-8')


def function(name):
    match = re.search(r'  function ' + re.escape(name) + r'\([^\n]*\) \{.*?\n  \}', GS, re.S)
    assert match, name
    return match.group()


def policy_source():
    start = GS.index('  var gsMoves = {};')
    stop = GS.index('  try {\n    var gsOvUrl', start)
    return (GS[start:stop] + '\n' + '\n'.join(function(name) for name in (
        'gsDisplayPath', 'gsIsSearchHiddenHit', 'dgeSearchIsAdmin', 'dgeSearchIsAdminOnlyHit')))


def run_node(script):
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True,
                            encoding='utf-8', timeout=25)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def policy_bootstrap(payload, *, response='ok', admin=False, resolver=False):
    """Load shipped helper definitions in their own window scope, leaving Node
    itself window-less so dge-search uses its supported filesystem transport.
    """
    return '''
const policyFactory = new Function('window','fetch','localStorage','URL',
  'payload','response','admin', %s);
const policyWindow={dgeIsOffShelf:slug=>slug.startsWith('Tattvavada/off-shelf')};
%s
const fakeFetch=()=>response==='error'?Promise.reject(new Error('offline')):
  Promise.resolve({ok:response!=='404',json:()=>Promise.resolve(payload)});
const payload=%s, response=%s, admin=%s;
const policy=policyFactory(policyWindow,fakeFetch,{getItem:()=>admin?'true':null},URL,payload,response,admin);
await policy.ready;
''' % (json.dumps('''var GS_ROOT='https://example.test/library/';
var gsSearchHidden=['Tattvavada/hidden'];
var ADMIN_ONLY_GRANTHA_PREFIXES=['darshana/private'];
''' + policy_source() + '''
return {ready:gsTargetsReady,allowed:gsTargetAllowed,canonical:gsCanonicalSlug};'''),
        "policyWindow.dgeUpgradeLegacySlug=s=>s.replace(/^old-books(?=\\/|$)/,'Tattvavada');" if resolver else '',
        json.dumps(payload), json.dumps(response), json.dumps(admin))


@pytest.mark.parametrize('method', ['searchExact', 'search', 'searchCompound'])
def test_policy_filters_before_candidate_and_shard_budgets(tmp_path, method):
    good = 'DvaitaVedanta/Itara/Kavya/manimanjari/sarga_1'
    canonical = good.replace('DvaitaVedanta', 'Tattvavada')
    slugs = [f'Tattvavada/missing/{i}' for i in range(130)] + [
        'DvaitaVedanta/hidden/book', 'DvaitaVedanta/off-shelf/book',
        'darshana/private/book', good]
    manifest = {'granthas': [dict(slug=s, title=s, schema='shloka') for s in slugs],
                'sections': ['Tattvavada', 'DvaitaVedanta', 'darshana'], 'vocabChunks': 1}
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    inventory = {'format': 1, 'slugs': [canonical, 'Tattvavada/hidden/book',
                                     'Tattvavada/off-shelf/book', 'darshana/private/book']}
    script = '''(async()=>{
const DGESearch=require('./js/dge-search.js'), N=require('./js/dge-normalize.js');
// The search deadline is a browser safety timer; do not hold Node open after results.
const nativeTimeout=setTimeout; global.setTimeout=(...args)=>nativeTimeout(...args).unref();
''' + policy_bootstrap(inventory) + '''
const idx=await DGESearch.create(%s);
const rows=idx.granthas.map((g,i)=>[i,0]);
const pk=N.normalizeQuery('rAma',{scheme:'slp1'}).pkey;
N.normalizeQuery('rAma',{scheme:'slp1'}).trigrams.forEach(tg=>{idx.df[tg]=rows.length});
const compound='ma'+pk, opened=[];
idx._loadWordBucket=async()=>[{[pk]:rows,[compound]:rows}];
idx._loadVocabChunk=async()=>compound+'\\n';
idx._loadPosting=async()=>rows;
idx._loadShard=async function(gi){opened.push(gi);return this._shardCache[gi]=[{u:1,s:'राम',pk,ck:pk}]};
const hits=await idx[%s]('rAma',{scheme:'slp1',limit:1,acceptGrantha:policy.allowed});
console.log(JSON.stringify({slugs:hits.map(h=>h.grantha),opened,partial:hits.partial,degraded:hits.degraded}));
})().catch(e=>{console.error(e);process.exitCode=1});
''' % (json.dumps(str(tmp_path)), json.dumps(method))
    result = run_node(script)
    assert result['slugs'] == [good]
    assert result['opened'] == [len(slugs) - 1]
    assert result['partial'] is False
    assert result['degraded'] is False


@pytest.mark.parametrize('response,payload', [
    ('404', None), ('error', None), ('ok', {'format': 99, 'slugs': []}),
    ('ok', {'format': 1, 'slugs': 'invalid'}),
])
def test_older_or_unavailable_inventory_retains_shelf_filtering(response, payload):
    result = run_node('(async()=>{' + policy_bootstrap(payload, response=response) + '''
console.log(JSON.stringify(['DvaitaVedanta/available/book','DvaitaVedanta/hidden/book',
  'DvaitaVedanta/off-shelf/book','darshana/private/book'].map(policy.allowed)));
})().catch(e=>{console.error(e);process.exitCode=1});''')
    assert result == [True, False, False, False]


def test_inventory_uses_core_canonicalizer_when_available_and_preserves_opaque_hits():
    inventory = {'format': 1, 'slugs': ['Tattvavada/book']}
    result = run_node('(async()=>{' + policy_bootstrap(inventory, resolver=True) + '''
console.log(JSON.stringify(['old-books/book','old-books/missing','id:reference-only'].map(policy.allowed)));
})().catch(e=>{console.error(e);process.exitCode=1});''')
    assert result == [True, False, True]


def test_admin_still_cannot_open_missing_inventory_targets():
    inventory = {'format': 1, 'slugs': ['Tattvavada/hidden/book']}
    result = run_node('(async()=>{' + policy_bootstrap(inventory, admin=True) + '''
console.log(JSON.stringify(['DvaitaVedanta/hidden/book','DvaitaVedanta/missing/book'].map(policy.allowed)));
})().catch(e=>{console.error(e);process.exitCode=1});''')
    assert result == [True, False]


def test_occurrence_open_clears_previous_scope_before_query_and_resets_notice():
    result = run_node('''let scopeSel=['Tattvavada/one-book'],refresh=0,chips=0,lastOpenAt=0;
const purpose={hidden:true,textContent:''}, overlay={classList:{add(){}}};
const queries=[];const input={value:'',focus(){},dispatchEvent(){queries.push({query:this.value,scope:scopeSel.slice()})}};
const document={getElementById:id=>({'dge-gs-purpose':purpose,'dge-gs-overlay':overlay,'dge-gs-input':input}[id])};
function build(){} function ensureIndex(){} function refreshScopeRows(){refresh++} function renderScopeChips(){chips++}
''' + function('open') + '''
open('नारायणः',{scope:'all',purpose:'occurrences'});
const notice={hidden:purpose.hidden,text:purpose.textContent};
open();
console.log(JSON.stringify({queries,refresh,chips,notice,reset:purpose.hidden}));
''')
    assert result['queries'] == [{'query': 'नारायणः', 'scope': []}]
    assert result['refresh'] == result['chips'] == 1
    assert result['notice']['hidden'] is False
    assert 'not documented citations' in result['notice']['text']
    assert result['reset'] is True
