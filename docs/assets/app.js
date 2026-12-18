
const PIN_LABELS={psych:'Inpatient psychiatric unit',ed:'General hospital ED',ref:'Other source facility',closed:'Closed'};
function pinKind(f){const t=(f.type||'').toLowerCase();if(f.closed)return 'closed';if(f.psych_unit)return 'psych';if(/general hospital|health system/.test(t)&&(f.ccn||'').slice(0,3)!=='154')return 'ed';if(f.kind==='other'||t.includes('referral source'))return 'ref';return 'psych';}
function pinIcon(k,cond){return L.divIcon({className:'',html:`<span class="pin pin-${k}${cond?' pin-cond':''}"></span>`,iconSize:[24,24],iconAnchor:[12,30],popupAnchor:[0,-28]});}
// Indiana Ward Watch - renders pages from data/site.json
async function loadSite(){const r=await fetch('data/site.json');const j=await r.json();window.LINK_EXTRAS=j.link_extras||{};return j;}
// " · Free version ↗ · Archived ↗" after an external link (legal open-access copy; Wayback Machine snapshot)
const linkExtras=u=>{const x=(window.LINK_EXTRAS||{})[u];if(!x)return'';const a=(h,t)=>` &middot; <a href="${esc(h)}" target="_blank" rel="noopener">${t}&nbsp;&#8599;</a>`;return(x.free?a(x.free,'Free version'):'')+(x.archived?a(x.archived,'Archived'):'');};

// Bulk download: builds a ZIP in the visitor's browser from the published files (no zips stored on the server).
const CRC=(()=>{const t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0;}return t;})();
function crc32(b){let c=0xFFFFFFFF;for(let i=0;i<b.length;i++)c=CRC[(c^b[i])&255]^(c>>>8);return (c^0xFFFFFFFF)>>>0;}
function makeZip(files){ // files: [{name, data:Uint8Array}] -> Blob (stored, no compression; PDFs/images are already compressed)
  const enc=new TextEncoder(),parts=[],central=[];let off=0;const T=0,D=(40<<9)|(1<<5)|1; // 2020-01-01
  for(const f of files){const n=enc.encode(f.name),c=crc32(f.data),L=f.data.length;
    const h=new DataView(new ArrayBuffer(30));h.setUint32(0,0x04034b50,true);h.setUint16(4,20,true);h.setUint16(6,0x0800,true);h.setUint16(10,T,true);h.setUint16(12,D,true);h.setUint32(14,c,true);h.setUint32(18,L,true);h.setUint32(22,L,true);h.setUint16(26,n.length,true);
    parts.push(h,n,f.data);
    const e=new DataView(new ArrayBuffer(46));e.setUint32(0,0x02014b50,true);e.setUint16(4,20,true);e.setUint16(6,20,true);e.setUint16(8,0x0800,true);e.setUint16(12,T,true);e.setUint16(14,D,true);e.setUint32(16,c,true);e.setUint32(20,L,true);e.setUint32(24,L,true);e.setUint16(28,n.length,true);e.setUint32(42,off,true);
    central.push(e,n);off+=30+n.length+L;}
  const cs=central.reduce((a,x)=>a+x.byteLength,0),end=new DataView(new ArrayBuffer(22));
  end.setUint32(0,0x06054b50,true);end.setUint16(8,files.length,true);end.setUint16(10,files.length,true);end.setUint32(12,cs,true);end.setUint32(16,off,true);
  return new Blob([...parts,...central,end],{type:'application/zip'});}
// One button, three states: idle -> preparing (yellow progress fill; click cancels) -> ready (click saves the ZIP).
async function bulkDownload(groups,zipName,btn){
  const st=btn._dl||(btn._dl={label:btn.textContent});
  if(st.state==='preparing'){st.ctrl.abort();return;}              // click while preparing = cancel
  if(st.state==='ready'){saveZip(st.url,zipName);return;}            // click when ready = download
  const site=await loadSite(),enc=new TextEncoder(),jobs=[],files=[];
  for(const g of groups){
    files.push({name:`${g.id}/README.txt`,data:enc.encode((site.zip_note||'').replace('{name}',g.name))});
    const links=g.categories.flatMap(c=>c.records).filter(r=>r.url);
    if(links.length)files.push({name:`${g.id}/MEDIA_LINKS.txt`,data:enc.encode(links.map(r=>`${r.date||''}  ${r.group||''}: ${r.title}\n  ${r.url}\n`).join(''))});
    for(const c of g.categories)for(const r of c.records)if(!r.url)jobs.push({name:`${g.id}/${r.file.split('/').slice(2).join('/')}`,url:r.file,kb:r.kb||1});}
  const total=jobs.reduce((a,x)=>a+x.kb,0);let doneKb=0;
  st.state='preparing';st.ctrl=new AbortController();
  btn.classList.add('dl-progress');btn.setAttribute('aria-busy','true');
  const paint=()=>{const pc=Math.min(100,Math.round(doneKb/total*100));btn.style.setProperty('--p',pc+'%');
    btn.textContent=`Preparing ZIP… ${pc}% (click to cancel)`;btn.setAttribute('aria-label',`Preparing ZIP, ${pc} percent. Activate to cancel.`);};
  paint();
  try{
    for(const j of jobs){
      const r=await fetch(j.url,{signal:st.ctrl.signal});if(!r.ok)throw new Error(j.url);
      files.push({name:j.name,data:new Uint8Array(await r.arrayBuffer())});doneKb+=j.kb;paint();}
    st.url=URL.createObjectURL(makeZip(files));st.state='ready';
    btn.style.setProperty('--p','100%');btn.classList.add('dl-ready');
    btn.textContent=`ZIP ready: click to download (${size(Math.round(total))})`;btn.setAttribute('aria-label',btn.textContent);
  }catch(e){
    const cancelled=e.name==='AbortError';
    st.state=null;btn.classList.remove('dl-progress','dl-ready');btn.style.removeProperty('--p');btn.removeAttribute('aria-label');
    btn.textContent=cancelled?st.label:'Download failed. Click to try again';if(!cancelled)console.error(e);
  }finally{btn.removeAttribute('aria-busy');}}
function saveZip(url,name){const a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();}
async function dlFacility(id,btn){const s=await loadSite();const g=[...s.facilities,s.context].find(x=>x.id===id);bulkDownload([g],`${id}.zip`,btn);}
async function dlAll(btn){const s=await loadSite();bulkDownload([...s.facilities,s.context],'psychiatry-black-pages-all-records.zip',btn);}
const size=kb=>kb>1024?(kb/1024).toFixed(1)+' MB':kb+' KB';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function renderIndex(){
  const site=await loadSite();
  const tl=document.getElementById('tagline');if(tl)tl.textContent=site.site.tagline||'';
  const dl=document.getElementById('download-all');
  if(dl&&site.dl_all_kb)dl.innerHTML=`<button type="button" class="dl" onclick="dlAll(this)">Download all records (ZIP, ${size(site.dl_all_kb)})</button>`;
  const cards=document.getElementById('cards');
  const PINNED=['sycamore-springs','iu-health-arnett','purdue-caps'];
  const pinned=PINNED.map(id=>site.facilities.find(f=>f.id===id)).filter(Boolean);
  const rest=site.facilities.filter(f=>!PINNED.includes(f.id)).sort((a,b)=>a.name.localeCompare(b.name));
  const all=[...pinned,...rest,site.context];
  const card=f=>`
    <a class="card" href="facility.html?id=${encodeURIComponent(f.id)}">
      <h3>${esc(f.name)}${f.closed?' <span class="tag-closed">Closed</span>':''}</h3>
      <div class="meta">${esc(f.city||'')}${f.type?' &middot; '+esc(f.type):''}</div>
      ${f.owner?`<div class="meta">Owner: ${esc(f.owner)}</div>`:''}${f.ownership_category?`<div class="meta"><i>${esc(f.ownership_category)}</i></div>`:''}
      <span class="pill">${f.count} records</span>${(f.dmha_status||'').startsWith('Conditional')?` <span class="pill warn">DMHA: ${esc(f.dmha_status)}</span>`:''}
    </a>`;
  const hay=f=>[f.name,f.city,f.county,f.type,f.owner,f.ownership_category,f.dmha_status].join(' ').toLowerCase();
  const fs=document.getElementById('fsearch'),fc=document.getElementById('fcount');
  const draw=()=>{const q=(fs&&fs.value||'').trim().toLowerCase();const terms=q.split(/\s+/).filter(Boolean);
    const shown=all.filter(f=>terms.every(t=>hay(f).includes(t)));
    cards.innerHTML=shown.length?shown.map(card).join(''):'<p class="meta">No facilities match that search.</p>';
    if(fc)fc.textContent=q?`${shown.length} of ${all.length} shown`:'';};
  if(fs)fs.addEventListener('input',draw);
  draw();
  if(!window.L){document.getElementById('map').outerHTML='<p class="meta">Map unavailable.</p>';}
  else{
    const map=L.map('map',{scrollWheelZoom:false});
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'&copy; OpenStreetMap contributors'}).addTo(map);
    const pts=[];
    site.facilities.filter(f=>f.lat&&f.lon).forEach(f=>{
      pts.push([f.lat,f.lon]);
      L.marker([f.lat,f.lon],{icon:pinIcon(pinKind(f),(f.dmha_status||'').startsWith('Conditional')),title:f.name+((f.dmha_status||'').startsWith('Conditional')?' (DMHA conditional license)':'')}).addTo(map).bindPopup(`<b>${esc(f.name)}</b><br>${esc(f.city)}<br>${f.count} records<br><a href="facility.html?id=${encodeURIComponent(f.id)}">Open records &raquo;</a>`);
    });
    const lg=L.control({position:'bottomleft'});
    lg.onAdd=()=>{const d=L.DomUtil.create('div','pin-legend');d.innerHTML=Object.entries(PIN_LABELS).map(([k,v])=>`<div><span class="pin pin-${k} pin-sm"></span>${v}</div>`).join('')+`<div><span class="pin pin-psych pin-cond pin-sm"></span>Conditional license</div>`;return d;};
    lg.addTo(map);
    if(pts.length) map.fitBounds(pts,{padding:[50,50],maxZoom:12}); else map.setView([39.8,-86.15],7);
  }
}

async function renderFacility(){
  const site=await loadSite();
  const id=new URLSearchParams(location.search).get('id');
  const f=[...site.facilities,site.context].find(x=>x.id===id);
  const el=document.getElementById('facility');
  if(!f){el.innerHTML='<p>Facility not found. <a href="index.html">Back to all facilities</a>.</p>';return;}
  document.title=`${f.name} – ${site.site.title}`;
  const cr=f.cms_cost_report||{};
  const crNote='';
  const DMHA_TERMS={'Conditional – Administrative':'DMHA: may relate to awaiting documentation, such as accreditation paperwork','Conditional – QI Visit':'DMHA: quality-improvement status, which may relate to non-complaint findings under administrative code, statute or contracts'};
  const dm=f.dmha_status||'';
  const su=(f.psych_unit||{}).state_report;
  const FIELD_LABELS={beds:'Beds',address:'Location',owner:'Owner',ownership_category:'Ownership category',type:'Type',name:'Name',city:'City'};
  const fmtDay=d=>{const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(d||'');return m?new Date(+m[1],+m[2]-1,+m[3]).toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric'}):(d||'');};
  const corr=(f.corrections||[]).map(c=>`Corrected ${fmtDay(c.date)}: ${FIELD_LABELS[c.field]||c.field}${c.source?` (source: ${c.source})`:''}.`);
  const notes=[...corr,...(f.data_notes||[]),cr.year?`Beds, discharges and staff are from the hospital's Medicare cost report for the fiscal year ending ${cr.fiscal_year_end}.`:'',DMHA_TERMS[f.dmha_status]?`${f.dmha_status}: ${DMHA_TERMS[f.dmha_status].replace('DMHA: ','')} (DMHA definition).`:'','Owners are from CMS ownership records and DMHA/IDOH licensing records; see the records below.'].filter(Boolean);
  const facts=[['Location',f.address||f.city],['Type',f.type],['Merger',f.merger_note],['Owner',f.owner],['Ownership category',f.ownership_category],['CMS certification no.',f.ccn],['Former CMS certification no.',f.former_ccn],['Accreditation',(f.accreditation&&f.accreditation.accreditors.length)?f.accreditation.accreditors.map(a=>a.organization+(a.effective?` (since ${a.effective})`:'')).join('; '):(f.accreditation?'None listed by IDOH':'')],['Deemed status',f.accreditation?(f.accreditation.deemed?'Yes: CMS accepts the accreditor\'s surveys in place of routine state certification surveys':'No: Medicare certification surveys are done by the state'):''],['Psychiatric unit (state report)',su?`${su.beds} beds, ${su.discharges.toLocaleString()} discharges (${su.year})`:''],['Psychiatric unit in CMS data',f.cms_untracked?'Not listed (counts above are from state reports)':''],['Beds',f.beds||cr.beds?(f.beds||cr.beds)+(f.beds?'':crNote):''],['Discharges per year',cr.discharges?cr.discharges.toLocaleString()+crNote:''],['Payroll staff (FTE)',cr.fte?cr.fte+crNote:''],['DMHA license status',dm],['Name on CMS cost report',cr.name_on_report&&cr.name_on_report.toLowerCase()!==f.name.toLowerCase()?cr.name_on_report:'']].filter(x=>x[1]);
  el.innerHTML=`
    <p class="meta"><a href="index.html">&laquo; All facilities</a></p>
    <h1>${esc(f.name)}${f.closed?' <span class="tag-closed">Closed</span>':''}</h1>
    ${(sv=>sv?[].concat(sv).map(x=>`<p class="survey"><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.text)} &rarr;</a></p>`).join(''):'')(f.survey||(f.id!=='context'&&f.kind!=='other'?site.site.survey:null))}
    ${f.id!=='context'&&!f.closed&&!f.no_complaint?`<p><a class="dl complain" href="complaint.html?id=${encodeURIComponent(f.id)}">File a complaint against this hospital</a></p>`:''}
    ${facts.length?`<dl class="facts">${facts.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl><p class="meta factnote">${notes.map(esc).join(' ')}</p>`:''}
    ${f.id==='context'?'<section id="keyfig" class="keyfig"></section>':''}
    <h2>Records (${f.count})${f.charts?` <span class="meta">+ ${f.charts} stats</span>`:''}</h2>
    ${f.dl_kb?`<p><button type="button" class="dl" onclick="dlFacility('${esc(f.id)}',this)">Download all records (ZIP, ${size(f.dl_kb)})</button></p>`:''}
    <input class="search" id="q" placeholder="Search documents">
    <div id="ftres"></div>
    <div id="cats"></div>`;
  const draw=q=>{
    q=(q||'').toLowerCase();
    document.getElementById('cats').innerHTML=f.categories.map(c=>{
      const recs=c.records.filter(r=>!q||(r.title+' '+r.group).toLowerCase().includes(q));
      if(!recs.length)return'';
      let last=null;
      const items=recs.map(r=>{
        const head=r.group&&r.group!==last?`<li class="sub">${esc(r.group)}</li>`:'';last=r.group;
        const href=viewHref(r);
        return r.url?`${head}<li><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a><span class="ext">LINK</span> <span class="meta">${esc(r.date||'')}${linkExtras(r.url)}</span></li>`:`${head}<li><a href="${esc(href)}">${esc(r.title)}</a><span class="ext">${esc(r.ext.toUpperCase())}${r.ext==="xlsx"?" (download)":""}</span> <span class="meta">${size(r.kb)}</span>${r.orig_url?` <a class="meta" href="${esc(r.orig_url)}" target="_blank" rel="noopener">View on ${esc(r.orig_label)} &#8599;</a>`:''}</li>`;
      }).join('');
      return `<details class="cat" ${q?'open':''}><summary>${esc(c.category)} (${recs.length})</summary><ul>${items}</ul></details>`;
    }).join('')||'<p class="meta">No matching records.</p>';
  };
  draw('');
  if(f.id==='context'&&window.renderKeyFigures)renderKeyFigures(document.getElementById('keyfig'),site).catch(()=>{});
  // Full-text search (Pagefind index built by make_search.py), limited to this facility's records
  let pf=null,timer=null,seq=0;
  const ftres=document.getElementById('ftres');
  const fulltext=async q=>{
    const my=++seq;
    if(!q){ftres.innerHTML='';return;}
    try{pf=pf||await import('/pagefind/pagefind.js');}catch(e){ftres.innerHTML='';return;}
    const res=await pf.search(q,{filters:{facility:[f.name]}});
    if(my!==seq)return;
    const data=await Promise.all(res.results.slice(0,12).map(r=>r.data()));
    if(my!==seq)return;
    const all=`search.html?q=${encodeURIComponent(q)}&facility=${encodeURIComponent(f.name)}`;
    ftres.innerHTML=res.results.length
      ?`<h3 class="cathead">Found in document text (${res.results.length})</h3><ul class="ftlist">${data.map(d=>`<li><a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.meta.title)}</a><div class="meta">${d.excerpt}</div></li>`).join('')}</ul>${res.results.length>12?`<p class="meta"><a href="${all}">See all ${res.results.length} matches &rarr;</a></p>`:''}<h3 class="cathead">Matching document titles</h3>`
      :`<p class="meta">No matches in document text.</p><h3 class="cathead">Matching document titles</h3>`;
  };
  document.getElementById('q').addEventListener('input',e=>{const v=e.target.value.trim();draw(v);
    clearTimeout(timer);timer=setTimeout(()=>fulltext(v),250);});
}

function parseCSV(t){const rows=[];let row=[],f='',q=false;for(let i=0;i<t.length;i++){const c=t[i];
 if(q){if(c==='"'){if(t[i+1]==='"'){f+='"';i++}else q=false}else f+=c}
 else if(c==='"')q=true;else if(c===','){row.push(f);f=''}else if(c==='\n'||c==='\r'){if(c==='\r'&&t[i+1]==='\n')i++;row.push(f);rows.push(row);row=[];f=''}else f+=c}
 if(f!==''||row.length){row.push(f);rows.push(row)}return rows}
// Document viewer: view.html?f=records/...&p=<page>. Shows PDFs, images and CSVs with context and prev/next.
const VIEWABLE=new Set(['pdf','png','jpg','jpeg','gif','webp','csv']);
const viewerHref=r=>`view.html?f=${encodeURIComponent(r.file)}`;
const viewHref=(r,page)=>VIEWABLE.has((r.ext||'').toLowerCase())?`view.html?f=${encodeURIComponent(r.file)}${page?`&p=${page}`:''}`:r.file;
async function renderViewer(){
  const p=new URLSearchParams(location.search),file=p.get('f')||'',page=parseInt(p.get('p')||'',10);
  const el=document.getElementById('viewer');
  if(!/^records\/[^?#]+$/.test(file)||file.includes('..')){el.innerHTML='<p>File not found.</p>';return;}
  const site=await loadSite();
  let rec=null,fac=null,cat=null;
  for(const g of [...site.facilities,site.context])for(const c of g.categories){const r=c.records.find(x=>x.file===file);if(r){rec=r;fac=g;cat=c;break;}}
  const ext=(file.split('.').pop()||'').toLowerCase();
  const title=rec?rec.title:(p.get('t')||file.split('/').pop());
  document.title=title+' – Indiana Ward Watch';
  const files=cat?cat.records.filter(r=>r.file):[],k=files.findIndex(r=>r.file===file);
  const prev=k>0?files[k-1]:null,next=k>=0&&k<files.length-1?files[k+1]:null;
  const nav=(prev||next)?`<p class="vnav">${prev?`<a href="${esc(viewerHref(prev))}">&larr; Previous</a>`:'<span></span>'}<span class="meta">${k+1} of ${files.length}</span>${next?`<a href="${esc(viewerHref(next))}">Next &rarr;</a>`:'<span></span>'}</p>`:'';
  const unverified=cat&&/UNVERIFIED/i.test(cat.category);
  const crumbs=fac?`<p class="meta"><a href="facility.html?id=${encodeURIComponent(fac.id)}">&laquo; ${esc(fac.name)}</a> &rsaquo; ${esc(cat.category)}${rec.group?` &rsaquo; ${esc(rec.group)}`:''}</p>`:`<p class="meta"><a href="javascript:history.back()">&laquo; Back</a></p>`;
  const actions=`<p class="vactions"><a class="dl" href="${esc(file)}" download>Download${rec&&rec.kb?` (${size(rec.kb)})`:''}</a> <a class="dl" href="${esc(file)}${ext==='pdf'&&page?`#page=${page}`:''}" target="_blank" rel="noopener">Open in new tab</a>${rec&&rec.orig_url?` <a class="dl" href="${esc(rec.orig_url)}" target="_blank" rel="noopener">View original on ${esc(rec.orig_label)} &#8599;</a>`:''}</p>`;
  const note=unverified?`<p class="vnote">Unverified community account, archived as posted. Names of reviewers, patients and staff are redacted. See the <a href="about.html">About page</a> to request a correction or removal.</p>`:'';
  el.innerHTML=`${crumbs}<h1>${esc(title)}</h1>${note}${actions}${nav}<div id="vbody"></div>${nav}`;
  const body=document.getElementById('vbody');
  if(ext==='pdf'){
    body.innerHTML=`<iframe class="vpdf" src="${esc(file)}#${page?`page=${page}&`:''}view=FitH" title="${esc(title)}"></iframe><p class="meta">If the document doesn't display (common on phones), use <a href="${esc(file)}${page?`#page=${page}`:''}" target="_blank" rel="noopener">Open in new tab</a>.${page?` Opened at page ${page}.`:''}</p>`;
  }else if(['png','jpg','jpeg','gif','webp'].includes(ext)){
    body.innerHTML=`<a href="${esc(file)}" target="_blank" rel="noopener"><img class="vimg" src="${esc(file)}" alt="${esc(title)}"></a>`;
  }else if(ext==='csv'){
    await renderCSV(body,file);
  }else{
    body.innerHTML=`<p class="vnote">This ${esc(ext.toUpperCase())} file can't be previewed in the browser. Use Download above to open it.</p>`;
  }
}
async function renderCSV(el,file){
  el.innerHTML='<p class="meta">Loading&hellip;</p>';
  const txt=await fetch(file).then(r=>r.ok?r.text():'');const rows=parseCSV(txt).filter(r=>r.length>1||r[0]);
  if(!rows.length){el.innerHTML='<p class="meta">Could not load file.</p>';return;}
  const head=rows[0],body=rows.slice(1),MAX=500;
  el.innerHTML=`<p class="meta">${body.length.toLocaleString()} rows &middot; ${head.length} columns</p>
   <input class="search" id="q" placeholder="Filter rows by keyword"><p class="meta" id="shown"></p><div class="tablewrap"><table class="data" id="tbl"></table></div>`;
  const draw=q=>{q=(q||'').toLowerCase();const m=q?body.filter(r=>r.join(' ').toLowerCase().includes(q)):body;
   document.getElementById('shown').textContent=m.length>MAX?`Showing first ${MAX} of ${m.length.toLocaleString()} matching rows. Download the CSV for everything.`:`${m.length.toLocaleString()} rows`;
   document.getElementById('tbl').innerHTML='<thead><tr>'+head.map(h=>`<th>${esc(h)}</th>`).join('')+'</tr></thead><tbody>'+m.slice(0,MAX).map(r=>'<tr>'+r.map(c=>`<td>${esc(c.length>300?c.slice(0,300)+'…':c)}</td>`).join('')+'</tr>').join('')+'</tbody>';};
  draw('');document.getElementById('q').addEventListener('input',e=>draw(e.target.value));
}

function agencyProfile(a,extraHtml,whyText){
  const dom=u=>{try{return new URL(u).hostname.replace(/^www\./,'')}catch(e){return u}};
  return `<li class="agency"><h3>${esc(a.name)}</h3>
    ${whyText?`<div class="meta">${esc(whyText)}</div>`:''}
    ${a.description?`<p>${esc(a.description)}</p>`:''}
    ${(a.phone||a.url||a.email)?`<div class="contact"><span><b>Phone:</b> ${a.phone?esc(a.phone):'&mdash;'}</span><span><b>Online:</b> ${a.url?`<a href="${esc(a.url)}" target="_blank" rel="noopener">Open complaint form&nbsp;&rarr;</a> <span class="dom">${esc(dom(a.url))}</span>`:'&mdash;'}</span>${a.email?`<span><b>Email:</b> <a href="mailto:${esc(a.email)}">${esc(a.email)}</a></span>`:''}</div>`:''}
    ${extraHtml||''}
    ${a.note?`<p class="note"><i>${window.marked?marked.parseInline(a.note):esc(a.note)}</i></p>`:''}</li>`;
}
async function renderComplaint(){
  const site=await loadSite();const id=new URLSearchParams(location.search).get('id');
  const f=site.facilities.find(x=>x.id===id);const el=document.getElementById('complaint');
  if(!f){el.innerHTML='<p>Facility not found.</p>';return;}
  document.title=`File a complaint against ${f.name} – ${site.site.title}`;
  const ag=await fetch('agencies.json').then(r=>r.json());const md=ag.intro||'';
  const has=k=>k==='all'||(k==='idoh'&&f.idoh_facid)||(k==='dmha'&&f.dmha_status)||(k==='unlicensed'&&!f.dmha_status&&!f.closed)||(k==='medicare'&&f.ccn)||(f.accreditors||[]).includes(k);
  const why=a=>({idoh:'Licensed or certified by IDOH',dmha:'Licensed by DMHA'+(f.dmha_status&&f.dmha_status!=='Active'?` (${f.dmha_status})`:''),medicare:'Medicare-certified'+(f.ccn?` (CCN ${f.ccn})`:'')})[a.applies]||'';
  const extra=a=>{
    if(a.id==='court'&&f.clerk){const k=f.clerk;return `<div class="contact"><span><b>${esc(k.office)}</b></span></div><div class="contact"><span><b>Phone:</b> ${esc(k.phone)}</span><span><b>Online:</b> <a href="${esc(k.url)}" target="_blank" rel="noopener">${esc(k.url_label||k.url)}</a></span>${k.email?`<span><b>Email:</b> <a href="mailto:${esc(k.email)}">${esc(k.email)}</a></span>`:''}</div><div class="meta">${esc(k.address)}</div>`;}
    if(a.id==='police'&&(f.local_police||[]).length)return f.local_police.map(p=>`<div class="contact"><span><b>${esc(p.name)}</b></span></div><div class="contact">${p.dispatch?`<span><b>Non-emergency dispatch:</b> ${esc(p.dispatch)}</span>`:''}${p.phone?`<span><b>Office:</b> ${esc(p.phone)}</span>`:''}${p.url?`<span><b>Online:</b> <a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.url.replace(/^https?:\/\/(www\.)?/,'').replace(/\/$/,''))}</a></span>`:''}</div>`).join('');
    return '';};
  const list=ag.agencies.filter(a=>has(a.applies));const cats=[...new Set(list.map(a=>a.category))];
  el.innerHTML=`<p class="meta"><a href="facility.html?id=${encodeURIComponent(f.id)}">&laquo; ${esc(f.name)}</a></p>
   <h1>File a complaint against ${esc(f.name)}</h1><p class="meta">${esc(f.address||f.city||'')}</p>
   <p class="noprint"><a href="hold-calculator.html">Check how long you were held &rarr;</a></p>
   ${md&&window.marked?`<div id="protocol">${marked.parse(md)}</div>`:''}
   ${cats.map(c=>`<h2>${esc(c)}</h2><ul class="agencies">${list.filter(a=>a.category===c).map(a=>agencyProfile(a,extra(a),why(a))).join('')}</ul>`).join('')}
   <p class="meta">More help, legal contacts and advocacy groups: <a href="resources.html">Resources</a>. Contact details checked December 2026; confirm on each agency's site before filing. This page is not legal advice.</p>`;
}

async function renderResources(){
  const el=document.getElementById('resources');
  const slug=new URLSearchParams(location.search).get('p');
  const idx=await fetch('resources.json').then(r=>r.json()).catch(()=>({pages:[]}));
  const pg=slug&&idx.pages.find(x=>x.slug===slug);
  if(!pg){el.innerHTML=`<h1>Resources</h1><ul class="agencies">${idx.pages.map(x=>`<li class="agency"><h3><a href="${x.href?esc(x.href):`resources.html?p=${encodeURIComponent(x.slug)}`}">${esc(x.title)}</a></h3>${x.description?`<p>${window.marked?marked.parseInline(x.description):esc(x.description)}</p>`:''}</li>`).join('')}</ul>`;document.title='Resources – Indiana Ward Watch';return;}
  document.title=pg.title+' – Indiana Ward Watch';
  const [md,ag]=await Promise.all([fetch(pg.slug+'.md').then(r=>r.ok?r.text():''),fetch('agencies.json').then(r=>r.json()).catch(()=>({agencies:[]}))]);
  const list=ag.agencies.filter(a=>a.category!=='Start here');
  const cats=[...new Set(list.map(a=>a.category))];
  const block=cats.map(c=>`<h3 class="cathead">${esc(c)}</h3><ul class="agencies">${list.filter(a=>a.category===c).map(a=>agencyProfile(a,a.applies==='unlicensed'?`<div class="meta">For facilities not licensed by DMHA.</div>`:(a.applies!=='all'?`<div class="meta">Applies only to some hospitals; see each hospital's complaint page.</div>`:''))).join('')}</ul>`).join('');
  const html=md&&window.marked?marked.parse(md):'';
  el.innerHTML=`<p class="meta noprint"><a href="resources.html">&larr; Resources</a>${pg.pdf?` &middot; <a href="${encodeURIComponent(pg.slug)}.pdf" download>Download PDF</a>`:''}</p>`+html.replace(/<p>\{\{complaints\}\}<\/p>/,block);
}
