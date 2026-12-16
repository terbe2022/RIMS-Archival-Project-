"""Generate a NEW private supplementary review from unsanitized local exports.

Never regenerate the ongoing review. Retain its private assignment key separately.
Keep the fixture credits with any authorized display of these images.
"""
import argparse
import csv
import json
import re
from pathlib import Path
from random import SystemRandom

HTML = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Blind archival description review</title><style>
*{box-sizing:border-box}body{font:16px system-ui;background:#f2f4f7;color:#182230;margin:0}main{max-width:1250px;margin:auto;padding:24px}header,.panel{background:white;border:1px solid #d4dbe3;border-radius:12px;padding:20px;margin-bottom:16px}h1{font-size:24px;margin:0 0 10px}h2{font-size:19px}p{line-height:1.5}button,select,textarea,input{font:inherit}button{padding:9px 14px;border:1px solid #aab6c5;background:white;border-radius:7px;cursor:pointer}button.primary{background:#214d69;color:white}button:disabled{opacity:.4}textarea{width:100%;min-height:75px;border:1px solid #aab6c5;border-radius:6px;padding:8px}.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}.desc{min-height:130px;white-space:pre-wrap;background:#f5f7fa;padding:14px;border-radius:8px}.criterion{display:flex;justify-content:space-between;gap:12px;align-items:center;margin:12px 0}.criterion select{min-width:90px}img{display:block;max-width:100%;max-height:480px;object-fit:contain;margin:auto}a{color:#214d69}.nav{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.muted{color:#536476;font-size:14px}@media(max-width:750px){.cols{grid-template-columns:1fr}}</style><main><header><h1>Archival description review</h1><p>ACC-PD-2026-004 · Blind comparison · 70 images</p><p class="muted">Score only visible content and descriptive usefulness. Do not infer identity or context without evidence. 2 = meets expectations; 1 = partial; 0 = fails. For unsupported claims, 2 = none, 1 = minor, 0 = significant. Titles and sensitivity labels are intentionally excluded. Click the image to open it at full size. Some archival images contain sensitive content.</p><div class="nav"><button id="prev">Previous</button><select id="jump" aria-label="Jump to image"></select><button id="next">Next</button><span id="progress"></span><button id="export">Export review CSV</button><button id="backup">Save progress backup</button><label>Restore backup <input type="file" id="restore" accept=".json"></label></div><p id="status" class="muted"></p></header><section class="panel"><h2 id="heading"></h2><a id="imageLink" target="_blank"><img id="photo" alt="Source image"></a></section><div class="cols" id="cards"></div><section class="panel"><label>Overall preference <select id="preference"><option value="">Choose…</option><option>A</option><option>B</option><option>Equivalent</option><option>Neither</option></select></label><p><label>Image-level notes<textarea id="notes"></textarea></label></p><button class="primary" id="complete">Mark reviewed and next</button></section></main><script>
const data=__DATA__, criteria=[['accuracy','Factual accuracy'],['completeness','Completeness'],['unsupported','Absence of unsupported claims'],['objectivity','Objectivity'],['usefulness','Archival usefulness']];
const storageKey='acc004-blind-review-v1-'+data.map(x=>x.id).join('');let saved={},index=0;const $=id=>document.getElementById(id);try{saved=JSON.parse(localStorage.getItem(storageKey)||'{}')}catch(e){}function record(){return saved[data[index].id]??(saved[data[index].id]={A:{},B:{},preference:'',notes:'',done:false})}function persist(){try{localStorage.setItem(storageKey,JSON.stringify(saved));$('status').textContent='Progress saved in this browser. Export a backup before closing.'}catch(e){$('status').textContent='Browser storage unavailable: save a progress backup before closing.'}progress()}function progress(){$('progress').textContent=data.filter(x=>saved[x.id]?.done).length+' / 70 reviewed'}function change(){record().done=false;persist()}function render(){let d=data[index],r=record();$('heading').textContent='Image '+(index+1)+' of '+data.length;$('photo').src=d.image;$('imageLink').href=d.image;$('jump').value=index;$('prev').disabled=index===0;$('next').disabled=index===data.length-1;$('cards').replaceChildren();['A','B'].forEach((side,j)=>{let card=document.createElement('section');card.className='panel';let h=document.createElement('h2');h.textContent='Description '+side;card.append(h);let text=document.createElement('p');text.className='desc';text.textContent=d.descriptions[j];card.append(text);criteria.forEach(([k,label])=>{let l=document.createElement('label');l.className='criterion';l.textContent=label;let s=document.createElement('select');[['','—'],['0','0'],['1','1'],['2','2']].forEach(([v,t])=>s.add(new Option(t,v)));s.value=r[side][k]??'';s.onchange=()=>{r[side][k]=s.value;change()};l.append(s);card.append(l)});let label=document.createElement('label');label.textContent='Description-specific notes';let t=document.createElement('textarea');t.value=r[side].notes||'';t.oninput=()=>{r[side].notes=t.value;change()};label.append(t);card.append(label);$('cards').append(card)});$('preference').value=r.preference;$('notes').value=r.notes;progress()}
function move(n){index=Math.max(0,Math.min(data.length-1,n));render()}data.forEach((x,i)=>$('jump').add(new Option('Image '+(i+1),i)));$('jump').onchange=()=>move(Number($('jump').value));$('prev').onclick=()=>move(index-1);$('next').onclick=()=>move(index+1);$('preference').onchange=()=>{record().preference=$('preference').value;change()};$('notes').oninput=()=>{record().notes=$('notes').value;change()};$('complete').onclick=()=>{let r=record();if(!r.preference||['A','B'].some(s=>criteria.some(([k])=>!['0','1','2'].includes(r[s][k])))){alert('Score all criteria and select a preference before marking reviewed.');return}r.done=true;persist();move(index+1)};function download(name,text,type){let u=URL.createObjectURL(new Blob([text],{type}));let a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}function quote(x){let s=String(x??'');if(/^[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'}$('export').onclick=()=>{let lines=[['image_id','side','reviewed',...criteria.map(x=>x[0]),'description_notes','preference','image_notes']];for(let d of data){let r=saved[d.id];if(!r)continue;for(let s of ['A','B'])lines.push([d.id,s,r.done,...criteria.map(([k])=>r[s][k]),r[s].notes,r.preference,r.notes])}download('description-review-scores.csv',lines.map(l=>l.map(quote).join(',')).join('\r\n'),'text/csv;charset=utf-8')};$('backup').onclick=()=>download('description-review-progress.json',JSON.stringify({version:storageKey,saved}),'application/json');$('restore').onchange=async()=>{try{let b=JSON.parse(await $('restore').files[0].text());if(b.version!==storageKey||!b.saved||typeof b.saved!=='object')throw Error();for(let [id,r] of Object.entries(b.saved)){if(!data.some(d=>d.id===id)||!r.A||!r.B)throw Error()}if(confirm('Replace current review progress with this backup?')){saved=b.saved;persist();render()}}catch(e){alert('Invalid or incompatible backup')}};render();persist();</script></html>'''


def build(root):
    output = root / "description-review.html"
    keypath = root / "description-review-key.csv"
    if output.exists() or keypath.exists():
        raise FileExistsError("Keep the original review and key. Use a fresh private folder.")
    p=root/'comparison-v1'
    def read(path):
        with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
    desc=read(p/'full_descriptions.csv'); scores=read(p/'full_scores.csv'); retry=read(p/'retry-length-4096'/'retry_scores.csv')
    models={'gemma-4-31b-it','qwen4-35b-a3b'}
    lookup={r['description_code']:r for r in scores if r['description_code']}
    if len(desc)!=133 or len(retry)!=7 or len(scores)!=140: raise ValueError('Unexpected input counts; inspect files before proceeding')
    items={}
    for d in desc:
        s=lookup.get(d['review_code'])
        if not s or s['image_id']!=d['image_id'] or s['model'] not in models: raise ValueError('Cannot verify review code mapping: '+d['review_code'])
        i=items.setdefault(d['image_id'],{'id':d['image_id'],'image':d['local_image'],'entries':{}})
        if s['model'] in i['entries']: raise ValueError('Duplicate prediction')
        i['entries'][s['model']]={'description':d['description'],'source':'first pass'}
    for r in retry:
        if r['retry_assessed'].lower()!='true' or not r['description'].strip() or r['model']!='qwen4-35b-a3b': raise ValueError('Invalid retry row')
        i=items[r['image_id']]
        if r['model'] in i['entries']: raise ValueError('Retry would overwrite first pass')
        i['entries'][r['model']]={'description':r['description'],'source':'4096-token retry'}
    if len(items) != 70 or not all(set(i["entries"]) == models for i in items.values()):
        raise ValueError("Need two descriptions for each of 70 images")
    # Never publish the active review's shuffle seed or regenerate its assignment.
    rng = SystemRandom()
    rows, key = [], []
    ids=sorted(items); rng.shuffle(ids)
    for ix,id in enumerate(ids,1):
        i=items[id]; order=sorted(models); rng.shuffle(order)
        if not re.fullmatch(r'[0-9a-f]{16}', id): raise ValueError('Invalid image ID')
        expected=root/'images'/(id+'.jpg')
        if expected.is_symlink() or not expected.is_file(): raise FileNotFoundError(expected)
        entries=[i['entries'][m] for m in order]
        rows.append({'id':id,'image':'images/'+expected.name,'descriptions':[e['description'] for e in entries]})
        for side,m,e in zip('AB',order,entries): key.append({'image_id':id,'side':side,'model':m,'source':e['source']})

    with keypath.open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['image_id','side','model','source']);w.writeheader();w.writerows(key)
    with output.open('x', encoding='utf-8') as f:
        f.write(HTML.replace('__DATA__', json.dumps(rows, ensure_ascii=True).replace('<', '\\u003c')))
    print('Verified 70 paired images and 140 descriptions; 7 Qwen retries included.')
    print('Review:',output);print('Keep hidden until review is complete:',keypath)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Private local study folder outside the repository")
    root = parser.parse_args().root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[4]):
        parser.error("Keep private review files outside the repository.")
    build(root)
