"""Self-contained HTML/JS UI for the local SigLIP 2 smart review & batch triage page."""


def render_smart_review_page(csrf_token):
    """Return the /phone-media/smart-review page with embedded CSRF token."""
    from .ui_shell import render_nav
    return (
        "<!doctype html><html lang='en'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Smart Review · Phone Media</title>"
        "<style>"
        "*{box-sizing:border-box}"
        "body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;"
        "background:#f2f5fa;color:#152033;padding-bottom:92px}"
        ".pm-header{position:sticky;top:0;z-index:30;background:#fff;border-bottom:1px solid #dce2ed;box-shadow:0 1px 4px rgba(15,23,42,.04)}"
        ".pm-header-inner{max-width:1280px;margin:0 auto;padding:12px 20px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}"
        ".pm-brand{display:flex;align-items:center;gap:10px}"
        ".pm-brand-title{font-size:1.15rem;font-weight:800;letter-spacing:-.02em;color:#152033}"
        ".pm-brand-sub{font-size:.78rem;color:#5b6b82;background:#e8edf5;padding:2px 8px;border-radius:999px;font-weight:600}"
        ".pm-nav{display:flex;align-items:center;gap:4px;flex-wrap:wrap}"
        ".pm-nav a{font-size:.86rem;font-weight:600;color:#5b6b82;padding:6px 11px;border-radius:9px;text-decoration:none}"
        ".pm-nav a:hover{background:#e8edf5;color:#152033;text-decoration:none}"
        ".pm-nav a.active{background:#152033;color:#fff}"
        ".wrap{max-width:1280px;margin:0 auto;padding:16px 20px 0}"
        "h1{margin:0;font-size:1.4rem;letter-spacing:-.02em}"
        ".sub{color:#55657d;font-size:.9rem;margin-top:4px}"
        ".stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));"
        "gap:10px;margin:16px 0}"
        ".stat{background:#fff;border:1px solid #dce2ed;border-radius:12px;padding:12px 14px}"
        ".stat strong{display:block;font-size:1.4rem;line-height:1.15}"
        ".stat span{color:#5c6c84;font-size:.82rem}"
        ".controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}"
        "button,select{font:inherit;cursor:pointer;border-radius:9px;"
        "border:1px solid #c7d2e4;background:#fff;color:#1e3561;padding:7px 12px}"
        "button:hover{background:#ecf1fb}"
        "button.primary{background:#2454a8;color:#fff;border-color:#2454a8}"
        "button.primary:hover{background:#1b438a}"
        "button.danger{background:#fff1f2;color:#b42336;border-color:#f2bcc4}"
        "button.danger:hover{background:#ffe1e5}"
        "button.keep{background:#eefbf3;color:#17693a;border-color:#b7e4c7}"
        "button.keep:hover{background:#dbf5e6}"
        "button.tab.active{background:#182339;color:#fff;border-color:#182339}"
        "button:disabled{opacity:.5;cursor:not-allowed}"
        ".bar{background:#fff;border:1px solid #dce2ed;border-radius:12px;padding:10px 14px;"
        "margin:12px 0;display:flex;flex-wrap:wrap;gap:10px;align-items:center}"
        "progress{height:12px;width:220px;max-width:100%}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(225px,1fr));gap:12px;margin-top:12px}"
        ".card{background:#fff;border:1.5px solid #dce2ed;border-radius:12px;overflow:hidden;"
        "display:flex;flex-direction:column;transition:border-color .12s,box-shadow .12s}"
        ".card.selected{border-color:#2454a8;box-shadow:0 0 0 2px rgba(36,84,168,.18)}"
        ".thumb{position:relative;aspect-ratio:4/3;background:#e8ecf3;overflow:hidden}"
        ".thumb img{width:100%;height:100%;object-fit:cover;display:block}"
        ".thumb .chk{position:absolute;top:8px;left:8px;width:20px;height:20px;cursor:pointer;accent-color:#2454a8}"
        ".badge{position:absolute;top:8px;right:8px;font-size:.76rem;font-weight:700;"
        "padding:3px 7px;border-radius:999px;color:#fff;background:#44546d}"
        ".badge.bad{background:#c62839}"
        ".badge.good{background:#1c7c45}"
        ".badge.mid{background:#8a6200}"
        ".meta{padding:10px 11px;flex:1;display:flex;flex-direction:column;gap:5px}"
        ".name{font-weight:600;font-size:.86rem;word-break:break-word}"
        ".reason{font-size:.78rem;color:#51617a}"
        ".pill{display:inline-block;font-size:.72rem;background:#eef2f8;color:#334766;"
        "padding:2px 6px;border-radius:6px;margin-right:4px}"
        ".actions{display:flex;gap:5px;margin-top:auto;padding-top:6px}"
        ".actions button{flex:1;padding:5px 4px;font-size:.78rem}"
        ".stack{background:#fff;border:1px solid #dce2ed;border-radius:12px;padding:12px;margin:12px 0}"
        ".stack-head{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:8px}"
        ".stack-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px}"
        ".sticky{position:fixed;left:0;right:0;bottom:0;background:#182339;color:#fff;"
        "padding:10px 18px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;"
        "justify-content:center;box-shadow:0 -4px 16px rgba(0,0,0,.18);z-index:20}"
        ".sticky[hidden]{display:none}"
        ".sticky button{border-color:rgba(255,255,255,.25)}"
        "a{color:#2454a8;text-decoration:none}a:hover{text-decoration:underline}"
        ".empty{background:#fff;border:1px dashed #c7d2e4;border-radius:12px;padding:28px;"
        "text-align:center;color:#55657d;margin-top:16px}"
        "</style></head><body>"
        + render_nav('smart') +
        "<main class='wrap'>"
        "<div style='margin:4px 0 8px'><h1>Smart Review</h1>"
        "<div class='sub'>Local SigLIP 2 visual ranker · learns from your Keep / Unwanted clicks · supports Undo · never deletes phone media</div></div>"
        "<div class='stats' id='stats'>"
        "<div class='stat'><strong id='s-kept'>–</strong><span>Kept / Protected</span></div>"
        "<div class='stat'><strong id='s-unw'>–</strong><span>Marked Unwanted</span></div>"
        "<div class='stat'><strong id='s-pend'>–</strong><span>Still Pending</span></div>"
        "<div class='stat'><strong id='s-emb'>–</strong><span>Visually Indexed</span></div>"
        "<div class='stat'><strong id='s-acc'>–</strong><span>Est. Accuracy (CV)</span></div>"
        "</div>"
        "<div class='bar'>"
        "<button type='button' class='primary' id='btn-embed'>Index &amp; score cached previews</button>"
        "<progress id='embed-prog' value='0' max='100' hidden></progress>"
        "<span id='embed-msg' class='sub' style='margin:0'></span>"
        "</div>"
        "<div class='controls'>"
        "<button type='button' class='tab active' data-view='unwanted'>Likely Unwanted</button>"
        "<button type='button' class='tab' data-view='keep'>Likely Keep</button>"
        "<button type='button' class='tab' data-view='uncertain'>Uncertain (teach fastest)</button>"
        "<button type='button' class='tab' data-view='stacks'>Similar Stacks</button>"
        "<button type='button' class='tab' data-view='marked_unwanted' id='tab-marked-unw'>Marked Unwanted</button>"
        "<select id='folder-filter'>"
        "<option value=''>All folders</option>"
        "<option value='Camera'>Camera</option>"
        "<option value='Screenshots'>Screenshots</option>"
        "<option value='Downloads'>Downloads</option>"
        "<option value='Messaging'>Messaging</option>"
        "<option value='Other'>Other</option>"
        "</select>"
        "<button type='button' id='btn-select-all'>Select all visible</button>"
        "<button type='button' id='btn-undo' disabled title='Undo last action (Ctrl+Z)'>&#8617; Undo</button>"
        "<button type='button' id='btn-refresh'>Refresh</button>"
        "</div>"
        "<div id='status-line' class='sub'></div>"
        "<div id='content'></div>"
        "</main>"
        "<div class='sticky' id='batch-bar' hidden>"
        "<strong id='sel-count'>0 selected</strong>"
        "<button type='button' class='danger' id='batch-unwanted'>Mark selected Unwanted</button>"
        "<button type='button' class='danger' id='batch-trash' hidden>Send selected to Phone Trash</button>"
        "<button type='button' class='keep' id='batch-keep'>Mark selected Keep</button>"
        "<button type='button' id='batch-protect'>Protect selected</button>"
        "<button type='button' id='batch-clear'>Clear</button>"
        "</div>"
        f"<script>const CSRF='{csrf_token}';"
        r"""
let currentView='unwanted', currentFolder='', lastData=null;
const selected=new Map();

function keyOf(it){return [it.device,it.volume,it.media_id,it.revision].join('\t');}
function itemPayload(it){return {device:it.device,volume:it.volume,media_id:it.media_id,revision:it.revision};}
function esc(s){const d=document.createElement('div');d.textContent=String(s??'');return d.innerHTML;}
function frameUrl(it){
  if(it.preview_time===null||it.preview_time===undefined)return '';
  return '/phone-media/frame?'+new URLSearchParams({
    device:it.device,volume:it.volume,media_id:it.media_id,sample_time:it.preview_time
  });
}
function updateBatchBar(){
  const bar=document.getElementById('batch-bar');
  document.getElementById('sel-count').textContent=`${selected.size} selected`;
  bar.hidden=selected.size===0;
}
function makeCard(it){
  const k=keyOf(it);
  const card=document.createElement('div');
  card.className='card'+(selected.has(k)?' selected':'');
  const pctUnw=Math.round((it.p_unwanted??0.5)*100);
  const pctKeep=Math.round((it.p_keep??0.5)*100);
  let badgeText=`${pctUnw}% Unw`, badgeCls='mid';
  if(currentView==='keep'){badgeText=`${pctKeep}% Keep`;badgeCls=pctKeep>=65?'good':'mid';}
  else if(currentView==='marked_unwanted'){badgeText=it.queued_for_trash?'Queued for Trash':'Unwanted';badgeCls=it.queued_for_trash?'mid':'bad';}
  else if(currentView==='uncertain'){badgeText=`${pctKeep}% / ${pctUnw}%`;badgeCls='mid';}
  else{badgeCls=pctUnw>=65?'bad':'mid';}
  const src=frameUrl(it);
  const kind=(it.mime||'').startsWith('video/')?'Video':'Photo';
  const mb=it.size?(it.size/1048576).toFixed(1)+' MB':'';
  card.innerHTML=`
    <div class='thumb'>
      ${src?`<img loading='lazy' src='${src}' alt='preview'>`:''}
      <input type='checkbox' class='chk' ${selected.has(k)?'checked':''} aria-label='Select item'>
      <span class='badge ${badgeCls}'>${badgeText}</span>
    </div>
    <div class='meta'>
      <div class='name'>${esc(it.name)}</div>
      <div><span class='pill'>${esc(it.folder)}</span><span class='pill'>${kind}</span>${mb?`<span class='pill'>${mb}</span>`:''}</div>
      <div class='reason'>${esc(it.reason)}</div>
      <div class='actions'>
        <button type='button' class='keep' data-act='keep'>Keep</button>
        <button type='button' class='danger' data-act='unwanted'>Unwanted</button>
        <button type='button' data-act='protect'>Protect</button>
      </div>
    </div>`;
  const chk=card.querySelector('.chk');
  chk.addEventListener('change',()=>{
    if(chk.checked)selected.set(k,itemPayload(it));else selected.delete(k);
    card.classList.toggle('selected',chk.checked);
    updateBatchBar();
  });
  card.querySelectorAll('button[data-act]').forEach(btn=>{
    btn.addEventListener('click',async()=>{
      btn.disabled=true;
      const ok=await sendBatch([itemPayload(it)],btn.dataset.act);
      if(ok){selected.delete(k);updateBatchBar();await loadData();}
      else btn.disabled=false;
    });
  });
  return card;
}
function setUndoCount(n){
  const btn=document.getElementById('btn-undo');
  const count=Math.max(0,Number(n||0));
  btn.disabled=count===0;
  btn.textContent=count>0?`↩ Undo (${count})`:'↩ Undo';
}
async function undoLast(){
  const btn=document.getElementById('btn-undo');
  if(btn.disabled)return;
  btn.disabled=true;
  const res=await fetch('/phone-media/smart-review/undo',{
    method:'POST',headers:{'X-Phone-Token':CSRF}
  });
  if(!res.ok){alert('Could not undo last action. Reload and try again.');btn.disabled=false;return;}
  const data=await res.json();
  setUndoCount(data.remaining);
  document.getElementById('status-line').textContent=data.undone>0
    ?`Undid last "${data.decision}" action (${data.undone} item(s) restored${data.skipped?`, ${data.skipped} skipped`:''}). Ranker retrained live.`
    :'Nothing left to undo.';
  await loadData();
}
async function sendBatch(items,decision){
  const res=await fetch('/phone-media/smart-review/batch-review',{
    method:'POST',
    headers:{'Content-Type':'application/json','X-Phone-Token':CSRF},
    body:JSON.stringify({items,decision})
  });
  if(!res.ok){alert('Could not save review decision. Reload and try again.');return false;}
  const data=await res.json();
  if(typeof data.undo_count==='number')setUndoCount(data.undo_count);
  document.getElementById('status-line').textContent=
    `Saved ${data.saved} decision(s) as "${decision}"${data.skipped?`, skipped ${data.skipped}`:''}. Ranker retrained live.`;
  return true;
}
function render(data){
  lastData=data;
  const s=data.stats;
  document.getElementById('s-kept').textContent=s.kept_total;
  document.getElementById('s-unw').textContent=s.unwanted_total;
  document.getElementById('s-pend').textContent=s.pending_total;
  document.getElementById('s-emb').textContent=`${s.embedded_items}/${s.total_items}`;
  document.getElementById('s-acc').textContent=s.cv_accuracy!==null?`${s.cv_accuracy}%`:'Need 2+ each';
  if(typeof s.undo_count==='number')setUndoCount(s.undo_count);
  const tabUnw=document.getElementById('tab-marked-unw');
  if(tabUnw)tabUnw.textContent=`Marked Unwanted (${s.unwanted_total||0})`;
  const bTrash=document.getElementById('batch-trash');
  const bUnwSel=document.getElementById('batch-unwanted');
  if(bTrash&&bUnwSel){bTrash.hidden=currentView!=='marked_unwanted';bUnwSel.hidden=currentView==='marked_unwanted';}
  const emsg=document.getElementById('embed-msg');
  if(!s.model_installed){
    emsg.textContent='SigLIP 2 model missing in Metadata/Models.';
    document.getElementById('btn-embed').disabled=true;
  }else if(s.unembedded_items>0){
    emsg.textContent=`${s.unembedded_items} item(s) not yet visually indexed.`;
  }else{
    emsg.textContent=s.model_ready
      ?`All ${s.embedded_items} cached items indexed & scored on ${s.kept_embedded} keep / ${s.unwanted_embedded} unwanted examples.`
      :'Indexed. Click Keep and Unwanted on at least 2 items each to activate full visual sorting.';
  }
  const host=document.getElementById('content');
  host.innerHTML='';
  if(currentView==='marked_unwanted'){
    const mb=((s.unwanted_bytes||0)/1048576).toFixed(1);
    const bar=document.createElement('div');
    bar.className='bar';
    bar.style.justifyContent='space-between';
    const info=document.createElement('div');
    info.innerHTML=`<strong>${s.unwanted_total||0} marked unwanted (${mb} MB)</strong>`+
      ` · <span class='pill'>${s.trash_queued_count||0} queued for Phone Trash</span>`+
      `<div class='sub' style='margin:3px 0 0'>Nothing is deleted automatically. After queueing, open the Phone Media app on your S23 and tap <strong>Move Unwanted to Trash</strong> to confirm in Android's Recycle Bin (30-day recovery).</div>`;
    const acts=document.createElement('div');
    acts.style.display='flex';acts.style.gap='8px';acts.style.flexWrap='wrap';
    const btnAll=document.createElement('button');
    btnAll.className='danger';
    btnAll.textContent=`Send ALL ${s.unwanted_total||0} to Phone Trash`;
    btnAll.disabled=(s.unwanted_total||0)===0;
    btnAll.addEventListener('click',async()=>{
      if(!confirm(`Queue all ${s.unwanted_total||0} unwanted item(s) (${mb} MB) for Android Trash confirmation on your S23? (Recoverable for 30 days in Recycle Bin.)`))return;
      const res=await fetch('/phone-media/smart-review/queue-trash',{
        method:'POST',headers:{'Content-Type':'application/json','X-Phone-Token':CSRF},
        body:JSON.stringify({all_unwanted:true,items:[]})
      });
      if(!res.ok){alert('Could not queue items for Trash.');return;}
      const r=await res.json();
      document.getElementById('status-line').textContent=
        `Queued ${r.queued} item(s) for Phone Trash (${r.total_queued} waiting on S23). Open Phone Media on your phone and tap "Move Unwanted to Trash".`;
      await loadData();
    });
    acts.appendChild(btnAll);
    if((s.trash_queued_count||0)>0){
      const btnClr=document.createElement('button');
      btnClr.textContent='Clear Trash queue';
      btnClr.addEventListener('click',async()=>{
        await fetch('/phone-media/smart-review/clear-trash',{method:'POST',headers:{'X-Phone-Token':CSRF}});
        document.getElementById('status-line').textContent='Cleared Trash queue (items remain marked unwanted).';
        await loadData();
      });
      acts.appendChild(btnClr);
    }
    bar.appendChild(info);bar.appendChild(acts);
    host.appendChild(bar);
    if(!data.items.length){
      const emp=document.createElement('div');
      emp.className='empty';emp.textContent='No items marked unwanted right now.';
      host.appendChild(emp);
      return;
    }
    const grid=document.createElement('div');
    grid.className='grid';
    data.items.forEach(it=>grid.appendChild(makeCard(it)));
    host.appendChild(grid);
    return;
  }
  if(currentView==='stacks'){
    if(!data.stacks.length){
      host.innerHTML="<div class='empty'>No similar pending stacks found at this threshold.</div>";
      return;
    }
    data.stacks.forEach(st=>{
      const box=document.createElement('div');
      box.className='stack';
      const head=document.createElement('div');
      head.className='stack-head';
      head.innerHTML=`<strong>${st.size} visually similar items</strong>
        <span class='pill'>avg ${st.avg_unwanted_pct}% unwanted</span>`;
      const bUnw=document.createElement('button');
      bUnw.className='danger';bUnw.textContent=`Mark all ${st.size} Unwanted`;
      bUnw.addEventListener('click',async()=>{
        if(!confirm(`Mark all ${st.size} items in this stack as Unwanted? (Nothing is deleted from your phone.)`))return;
        if(await sendBatch(st.items.map(itemPayload),'unwanted'))await loadData();
      });
      const bKeep=document.createElement('button');
      bKeep.className='keep';bKeep.textContent=`Keep all ${st.size}`;
      bKeep.addEventListener('click',async()=>{
        if(await sendBatch(st.items.map(itemPayload),'keep'))await loadData();
      });
      head.appendChild(bUnw);head.appendChild(bKeep);
      const grid=document.createElement('div');
      grid.className='stack-grid';
      st.items.forEach(it=>grid.appendChild(makeCard(it)));
      box.appendChild(head);box.appendChild(grid);
      host.appendChild(box);
    });
    return;
  }
  if(!data.items.length){
    host.innerHTML="<div class='empty'>No scored pending items here yet. Click <strong>Index &amp; score cached previews</strong> above, or switch folder/tab.</div>";
    return;
  }
  const grid=document.createElement('div');
  grid.className='grid';
  data.items.forEach(it=>grid.appendChild(makeCard(it)));
  host.appendChild(grid);
}
async function loadData(){
  const params=new URLSearchParams({view:currentView,limit:'120'});
  if(currentFolder)params.set('folder',currentFolder);
  const res=await fetch('/phone-media/smart-review/data?'+params,{cache:'no-store'});
  if(!res.ok){document.getElementById('status-line').textContent='Failed to load smart review data.';return;}
  render(await res.json());
}
document.querySelectorAll('button.tab').forEach(btn=>{
  btn.addEventListener('click',()=>{
    document.querySelectorAll('button.tab').forEach(b=>b.classList.remove('active'));
    btn.classList.add('active');
    currentView=btn.dataset.view;
    selected.clear();updateBatchBar();
    loadData();
  });
});
document.getElementById('folder-filter').addEventListener('change',e=>{
  currentFolder=e.target.value;selected.clear();updateBatchBar();loadData();
});
document.getElementById('btn-undo').addEventListener('click',undoLast);
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&e.key.toLowerCase()==='z'){
    const tag=(e.target&&e.target.tagName)||'';
    if(tag!=='INPUT'&&tag!=='TEXTAREA'&&tag!=='SELECT'){
      e.preventDefault();undoLast();
    }
  }
});
document.getElementById('btn-refresh').addEventListener('click',loadData);
document.getElementById('btn-select-all').addEventListener('click',()=>{
  if(!lastData)return;
  const list=currentView==='stacks'?lastData.stacks.flatMap(s=>s.items):lastData.items;
  list.forEach(it=>selected.set(keyOf(it),itemPayload(it)));
  document.querySelectorAll('.card').forEach(c=>{
    c.classList.add('selected');const chk=c.querySelector('.chk');if(chk)chk.checked=true;
  });
  updateBatchBar();
});
document.getElementById('batch-clear').addEventListener('click',()=>{
  selected.clear();updateBatchBar();
  document.querySelectorAll('.card').forEach(c=>{
    c.classList.remove('selected');const chk=c.querySelector('.chk');if(chk)chk.checked=false;
  });
});
async function runBatch(decision){
  if(!selected.size)return;
  if(decision==='unwanted'&&!confirm(`Mark ${selected.size} selected item(s) as Unwanted? (Nothing is deleted from your phone.)`))return;
  const ok=await sendBatch(Array.from(selected.values()),decision);
  if(ok){selected.clear();updateBatchBar();await loadData();}
}
document.getElementById('batch-unwanted').addEventListener('click',()=>runBatch('unwanted'));
document.getElementById('batch-trash').addEventListener('click',async()=>{
  if(!selected.size)return;
  if(!confirm(`Queue ${selected.size} selected unwanted item(s) for Android Trash confirmation on your S23? (Recoverable for 30 days in Recycle Bin.)`))return;
  const res=await fetch('/phone-media/smart-review/queue-trash',{
    method:'POST',headers:{'Content-Type':'application/json','X-Phone-Token':CSRF},
    body:JSON.stringify({all_unwanted:false,items:Array.from(selected.values())})
  });
  if(!res.ok){alert('Could not queue items for Trash.');return;}
  const r=await res.json();
  document.getElementById('status-line').textContent=
    `Queued ${r.queued} selected item(s) for Phone Trash (${r.total_queued} waiting on S23).`;
  selected.clear();updateBatchBar();await loadData();
});
document.getElementById('batch-keep').addEventListener('click',()=>runBatch('keep'));
document.getElementById('batch-protect').addEventListener('click',()=>runBatch('protect'));
document.getElementById('btn-embed').addEventListener('click',async()=>{
  const btn=document.getElementById('btn-embed');
  const prog=document.getElementById('embed-prog');
  const msg=document.getElementById('embed-msg');
  btn.disabled=true;prog.hidden=false;prog.value=0;
  let totalDone=0;
  try{
    while(true){
      msg.textContent=`Indexing visually with local SigLIP 2… (${totalDone} done)`;
      const res=await fetch('/phone-media/smart-review/embed',{
        method:'POST',headers:{'X-Phone-Token':CSRF}
      });
      if(!res.ok){msg.textContent=`Indexed ${totalDone}; stopped due to an error.`;break;}
      const r=await res.json();
      totalDone+=r.embedded;
      const doneTotal=Math.max(0,(r.total_with_frames||0)-(r.remaining||0));
      prog.value=r.total_with_frames?Math.round(100*doneTotal/r.total_with_frames):100;
      if(r.embedded===0||r.remaining===0){
        msg.textContent=`Done! Indexed ${totalDone} new item(s).`;break;
      }
    }
  }finally{
    btn.disabled=false;
    await loadData();
  }
});
loadData();
</script></body></html>"""
    )
