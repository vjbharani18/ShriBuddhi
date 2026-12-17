"""Run the shipped selection UI and occurrence handler in Node.

The small DOM adapter checks state transitions and event contracts; visual
layout and native selection still require the reader browser journey.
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


def run_node(script):
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, text=True,
                            capture_output=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


DOM = r"""
const fs = require('fs'), vm = require('vm');
class Element {
  constructor(text='') { this.textContent=text; this.attrs={}; this.listeners={}; this.words=[]; this.link=false; }
  setAttribute(k,v){this.attrs[k]=String(v)}
  getAttribute(k){return this.attrs[k]??null}
  hasAttribute(k){return k in this.attrs}
  removeAttribute(k){delete this.attrs[k]}
  addEventListener(k,fn){(this.listeners[k]??=[]).push(fn)}
  emit(k,e={}){(this.listeners[k]||[]).forEach(fn=>fn(e))}
  querySelectorAll(s){return s==='.dge-word'?this.words:[]}
  querySelector(){return null}
  closest(s){
    if(s==='[data-word-explore]')return this.hasAttribute('data-word-explore')?this:null;
    if(s.includes('.dge-ref[data-ref-href]') && this.link)return this;
    return null;
  }
}
const button=new Element(), hint=new Element(), root=new Element();
const word=new Element('नारायणः'), punctuation=new Element('॥');
const reference=new Element('गीता'); reference.link=true;
reference.setAttribute('role','link'); reference.setAttribute('tabindex','0');
root.words=[word,punctuation,reference];
const ids={wordExploreToggle:button,wordExploreHint:hint,shlokaList:root};
const document=new Element(); document.readyState='complete';
document.getElementById=id=>ids[id]||null;
document.dispatchEvent=e=>document.emit(e.type,e);
const window=globalThis.window={}; globalThis.document=document;
let stored=INITIAL_MODE;
globalThis.localStorage={getItem:()=>stored,setItem:(k,v)=>{stored=v}};
globalThis.CustomEvent=class{constructor(type,init){this.type=type;this.detail=init.detail}};
let mutate;
globalThis.MutationObserver=class{constructor(fn){mutate=fn}observe(){}};
vm.runInThisContext(fs.readFileSync('js/selection-modes.js','utf8'));
vm.runInThisContext(fs.readFileSync('js/word-exploration.js','utf8'));
"""


@pytest.mark.parametrize('initial', ['custom', 'off', 'paragraph'])
def test_toggle_restores_mode_and_marks_only_selectable_words(initial):
    result = run_node(DOM.replace('INITIAL_MODE', json.dumps(initial)) + r"""
button.emit('click');
const enabled={mode:window.dgeCurrentSelectionMode(), pressed:button.getAttribute('aria-pressed'),
  word:word.getAttribute('role'), punctuation:punctuation.getAttribute('role'),
  reference:reference.getAttribute('role'), hint:hint.textContent};
button.emit('click');
console.log(JSON.stringify({enabled,mode:stored,wordRole:word.getAttribute('role'),
  refRole:reference.getAttribute('role')}));
""")
    assert result['enabled']['mode'] == 'word'
    assert result['enabled']['pressed'] == 'true'
    assert result['enabled']['word'] == 'button'
    assert result['enabled']['punctuation'] is None
    assert result['enabled']['reference'] == 'link'
    assert 'not citations' in result['enabled']['hint']
    assert result['mode'] == initial
    assert result['wordRole'] is None
    assert result['refRole'] == 'link'


def test_saved_word_mode_keyboard_and_late_citation_annotation():
    result = run_node(DOM.replace('INITIAL_MODE', '"word"') + r"""
let opened=0,prevented=0;
window.dgeOpenWordToolsForElement=el=>{if(el===word)opened++};
const key={target:word,key:'Enter',preventDefault(){prevented++},stopPropagation(){}};
root.emit('keydown',key);
root.emit('keydown',{...key,key:' '});
root.emit('keydown',{...key,key:'ArrowDown'});
word.link=true; word.setAttribute('role','link'); mutate();
root.emit('keydown',key);
const newWord=new Element('धर्मः');root.words.push(newWord);mutate();
window.dgeSetSelectionMode('off');
console.log(JSON.stringify({opened,prevented,refRole:word.getAttribute('role'),
 refTab:word.getAttribute('tabindex'),refExplore:word.hasAttribute('data-word-explore'),
 newWordRole:newWord.getAttribute('role'),pressed:button.getAttribute('aria-pressed')}));
""")
    assert result == dict(opened=2, prevented=2, refRole='link', refTab='0',
                          refExplore=False, newWordRole=None, pressed='false')


def occurrence_handler():
    source = (ROOT / 'js/ai.js').read_text(encoding='utf-8')
    return re.search(r'window\.dgeOpenCorpusSearchForSelection = function\(e\) \{.*?\n\};',
                     source, re.S).group()


@pytest.mark.parametrize('available', [True, False])
def test_occurrence_action_handles_search_availability_without_losing_selection(available):
    result = run_node('''const window={}; let hidden=0,calls=[],messages=[];
function dgeLookupWordText(){return 'नारायणः'}
function dgeHideActionTooltip(){hidden++}
function showToast(s){messages.push(s)}
''' + ('window.DGEGlobalSearch={open:(...args)=>calls.push(args)};' if available else '')
        + occurrence_handler() + '''
window.dgeOpenCorpusSearchForSelection({preventDefault(){}});
console.log(JSON.stringify({hidden,calls,messages}));''')
    if available:
        assert result['hidden'] == 1
        assert result['calls'] == [['नारायणः', {'scope': 'all', 'purpose': 'occurrences'}]]
    else:
        assert result['hidden'] == 0
        assert result['calls'] == []
        assert 'unavailable' in result['messages'][0]


def test_word_tool_buttons_support_keyboard_click_without_duplicate_pointer_action():
    source = (ROOT / 'js/ai.js').read_text(encoding='utf-8')
    render = re.search(r'function dgeRenderWordToolsRow\(\) \{.*?\n\}', source, re.S).group()
    result = run_node('''let calls=0; const row={}; const document={getElementById:()=>row};
const window={dgeGetEffectiveWordActions:()=>[{id:'searchLibrary',handler:'search',label:'Find occurrences'}],
search(){calls++}};
''' + render + r'''
dgeRenderWordToolsRow();
const onclick=row.innerHTML.match(/ onclick="([^"]+)"/)[1];
const click=new Function('event','window',onclick);
click({detail:0},window); const keyboardCalls=calls;
click({detail:1},window);
console.log(JSON.stringify({keyboardCalls,totalCalls:calls}));''')
    assert result == {'keyboardCalls': 1, 'totalCalls': 1}
