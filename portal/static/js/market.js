(() => {
  'use strict';
  const $ = (s, root=document) => root.querySelector(s);
  const state = {date:null,dates:[],sectors:[],selectedSector:null,period:1,metric:'flow',stockFilter:'all'};
  const fmt = n => Number.isFinite(Number(n)) ? Number(n).toLocaleString('en-IN',{maximumFractionDigits:2}) : '—';
  const cr = n => (Number(n)>=0?'+':'')+'₹'+fmt(n)+' Cr';
  const pct = n => (Number(n)>0?'+':'')+fmt(n)+'%';
  const esc = s => String(s ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const dateLabel = s => {if(!s)return '—';return new Date(s+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'});};
  const cls = n => Number(n)>0?'positive':Number(n)<0?'negative':'neutral';
  if (!$('#market-root')) return;

  async function load(date) {
    $('#market-loading').hidden=false;$('#market-error').hidden=true;$('#market-heatmap').hidden=true;
    try {
      const response=await fetch('/api/market/sector-flow'+(date?'?date='+encodeURIComponent(date):''),{headers:{Accept:'application/json'}});
      const payload=await response.json();
      if(!response.ok)throw new Error(payload.message||'No sector snapshot found.');
      state.date=payload.date;state.dates=payload.dates||[];state.sectors=payload.sectors||[];
      $('#market-date').innerHTML=state.dates.map(d=>'<option value="'+esc(d)+'"'+(d===state.date?' selected':'')+'>'+dateLabel(d)+'</option>').join('');
      $('#market-date').disabled=!state.dates.length;
      $('#market-source-date').textContent='Bhavcopy session: '+dateLabel(state.date);
      const m=payload.methodology||{};
      $('#market-method-note').textContent=(m.name||'Directional Turnover Proxy')+': '+(m.formula||'')+'. '+(m.limitation||'')+' '+(m.overlap_note||'');
      render();$('#market-loading').hidden=true;$('#market-heatmap').hidden=false;
    } catch(err) {
      $('#market-loading').hidden=true;$('#market-error').hidden=false;$('#market-error-text').textContent=err.message||'Unable to retrieve market data.';
    }
  }
  function rowsFor(s){return (s.history||[]).slice(-state.period);}
  function flowFor(s){return rowsFor(s).reduce((n,r)=>n+Number(r.flow_proxy_cr||0),0);}
  function breadthFor(s){return rowsFor(s).reduce((n,r)=>n+Number(r.positive_stocks||0)-Number(r.negative_stocks||0),0);}
  function render(){
    const sectors=state.sectors;if(!sectors.length){$('#market-error').hidden=false;$('#market-error-text').textContent='No sector baskets in this snapshot.';return;}
    const strongest=[...sectors].sort((a,b)=>Number(b.flow_proxy_cr)-Number(a.flow_proxy_cr))[0];
    $('#kpi-strongest').textContent=strongest.name;$('#kpi-strongest-value').textContent=cr(strongest.flow_proxy_cr);
    $('#kpi-positive').textContent=sectors.filter(s=>Number(s.flow_proxy_cr)>0).length+' / '+sectors.length;
    $('#kpi-covered').textContent=fmt(sectors.reduce((n,s)=>n+Number(s.covered_count||0),0));
    const breadth=sectors.reduce((n,s)=>n+Number(s.positive_stocks||0)-Number(s.negative_stocks||0),0);
    $('#kpi-breadth').textContent=(breadth>0?'+':'')+fmt(breadth);
    renderHeatmap();
    if(state.selectedSector&&sectors.some(s=>s.id===state.selectedSector))renderSector();
    else if(sectors.length){state.selectedSector=sectors[0].id;$('#sector-detail').hidden=false;renderHeatmap();renderSector();}
  }
  function renderHeatmap(){
    const values=state.sectors.map(s=>state.metric==='flow'?flowFor(s):breadthFor(s));
    const max=Math.max(1,...values.map(v=>Math.abs(v)));
    $('#market-heatmap').innerHTML=state.sectors.map((s,i)=>{
      const v=values[i],strength=Math.min(.95,.2+Math.abs(v)/max*.72),kind=cls(v);
      const primary=state.metric==='flow'?cr(v):((v>0?'+':'')+fmt(v)+' net stocks');
      return '<button type="button" class="sector-tile '+kind+(s.id===state.selectedSector?' is-selected':'')+'" data-sector="'+esc(s.id)+'" style="--tile-strength:'+strength.toFixed(2)+'" aria-pressed="'+(s.id===state.selectedSector?'true':'false')+'"><span class="sector-tile-name">'+esc(s.name)+'</span><strong>'+primary+'</strong><small>'+fmt(s.positive_stocks)+' ↑ · '+fmt(s.negative_stocks)+' ↓ stocks</small><span class="sector-tile-coverage">'+fmt(s.coverage_pct)+'% coverage</span></button>';
    }).join('');
    $('#market-heatmap').querySelectorAll('[data-sector]').forEach(b=>b.addEventListener('click',()=>selectSector(b.dataset.sector)));
  }
  function selectSector(id){
    state.selectedSector=id;state.stockFilter='all';$('#sector-detail').hidden=false;$('#stock-detail').hidden=true;renderHeatmap();renderSector();
    $('#sector-detail').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function renderSector(){
    const s=state.sectors.find(x=>x.id===state.selectedSector);if(!s)return;
    $('#sector-title').textContent=s.name;$('#sector-subtitle').textContent=s.index+' · '+s.covered_count+' of '+s.constituent_count+' constituents covered ('+s.coverage_pct+'%)';
    $('#sector-period-label').textContent='Last '+state.period+' session'+(state.period===1?'':'s');
    $('#sector-metrics').innerHTML=
      '<article><span>Daily flow proxy</span><strong class="'+cls(s.flow_proxy_cr)+'">'+cr(s.flow_proxy_cr)+'</strong></article>'+
      '<article><span>Positive stocks</span><strong class="positive">'+fmt(s.positive_stocks)+'</strong></article>'+
      '<article><span>Negative stocks</span><strong class="negative">'+fmt(s.negative_stocks)+'</strong></article>'+
      '<article><span>Traded value</span><strong>₹'+fmt(s.turnover_cr)+' Cr</strong></article>'+
      '<article><span>Delivery value</span><strong>₹'+fmt(s.delivery_value_cr)+' Cr</strong></article>'+
      '<article><span>Coverage</span><strong>'+fmt(s.coverage_pct)+'%</strong></article>';
    $('#sector-chart').innerHTML=barChart(rowsFor(s),'flow_proxy_cr','₹ Cr');renderStocks(s);
  }
  function renderStocks(s){
    const rows=(s.stocks||[]).filter(r=>state.stockFilter==='all'||(state.stockFilter==='positive'?Number(r.flow_proxy_cr)>0:Number(r.flow_proxy_cr)<0)).sort((a,b)=>Number(b.flow_proxy_cr)-Number(a.flow_proxy_cr));
    $('#sector-stock-rows').innerHTML=rows.map(r=>'<tr data-symbol="'+esc(r.symbol)+'" tabindex="0" role="button" aria-label="View '+esc(r.symbol)+' stock flow details"><td><strong>'+esc(r.symbol)+'</strong></td><td>₹'+fmt(r.close)+'</td><td class="'+cls(r.change_pct)+'">'+pct(r.change_pct)+'</td><td>₹'+fmt(r.turnover_cr)+' Cr</td><td>'+(r.delivery_pct==null?'—':fmt(r.delivery_pct)+'%')+'</td><td class="'+cls(r.flow_proxy_cr)+'">'+cr(r.flow_proxy_cr)+'</td></tr>').join('');
    $('#sector-stock-empty').hidden=rows.length>0;
    $('#sector-stock-rows').querySelectorAll('[data-symbol]').forEach(row=>{
      const open=()=>loadStock(row.dataset.symbol);row.addEventListener('click',open);
      row.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open();}});
    });
  }
  function barChart(rows,key,suffix){
    if(!rows.length)return '<div class="market-empty">No historical sessions yet. Daily snapshots will build this trend.</div>';
    const w=760,h=190,p=24,base=h/2,maximum=Math.max(1,...rows.map(r=>Math.abs(Number(r[key]||0)))),slot=(w-p*2)/rows.length,bw=Math.min(34,slot*.55);
    const bars=rows.map((r,i)=>{
      const v=Number(r[key]||0),bh=Math.max(2,Math.abs(v)/maximum*(h*.37)),x=p+i*slot+(slot-bw)/2,y=v>=0?base-bh:base,color=v>=0?'#25825e':'#b94d52';
      return '<rect x="'+x.toFixed(1)+'" y="'+y.toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+bh.toFixed(1)+'" rx="3" fill="'+color+'"><title>'+esc(r.date)+': '+v.toFixed(2)+' '+suffix+'</title></rect><text x="'+(x+bw/2).toFixed(1)+'" y="'+(h-5)+'" text-anchor="middle">'+esc(String(r.date||'').slice(5))+'</text>';
    }).join('');
    return '<svg class="market-bar-svg" viewBox="0 0 '+w+' '+h+'" role="img" aria-label="Daily flow proxy bar chart"><line x1="'+p+'" y1="'+base+'" x2="'+(w-p)+'" y2="'+base+'" stroke="#98a2b3" stroke-dasharray="4 4"/>'+bars+'</svg>';
  }
  async function loadStock(symbol){
    const sector=state.sectors.find(x=>x.id===state.selectedSector);
    $('#stock-detail').hidden=false;$('#stock-title').textContent=symbol;$('#stock-subtitle').textContent='Loading stock history…';
    $('#stock-metrics').innerHTML='';$('#stock-chart').innerHTML='<div class="market-message"><span class="market-spinner"></span> Loading stock history…</div>';
    try{
      const params=new URLSearchParams({sector:state.selectedSector,date:state.date});
      const response=await fetch('/api/market/stock/'+encodeURIComponent(symbol)+'?'+params);const payload=await response.json();
      if(!response.ok)throw new Error(payload.message||'Stock history unavailable.');
      const r=payload.stock;$('#stock-subtitle').textContent=r.sector_name+' · '+payload.history.length+' recorded sessions';
      $('#stock-metrics').innerHTML=
        '<article><span>Close</span><strong>₹'+fmt(r.close)+'</strong></article>'+
        '<article><span>Daily change</span><strong class="'+cls(r.change_pct)+'">'+pct(r.change_pct)+'</strong></article>'+
        '<article><span>Flow proxy</span><strong class="'+cls(r.flow_proxy_cr)+'">'+cr(r.flow_proxy_cr)+'</strong></article>'+
        '<article><span>Traded value</span><strong>₹'+fmt(r.turnover_cr)+' Cr</strong></article>'+
        '<article><span>Delivery quantity</span><strong>'+fmt(r.delivery_qty)+'</strong></article>'+
        '<article><span>Delivery %</span><strong>'+(r.delivery_pct==null?'—':fmt(r.delivery_pct)+'%')+'</strong></article>';
      $('#stock-chart').innerHTML=barChart(payload.history.slice(-state.period),'flow_proxy_cr','₹ Cr');$('#stock-detail').scrollIntoView({behavior:'smooth',block:'start'});
    }catch(err){$('#stock-chart').innerHTML='<div class="market-empty">'+esc(err.message)+'</div>';}
  }
  $('#market-date').addEventListener('change',e=>load(e.target.value));
  $('#market-retry').addEventListener('click',()=>load(state.date));
  $('#sector-clear').addEventListener('click',()=>{state.selectedSector=null;$('#sector-detail').hidden=true;$('#stock-detail').hidden=true;renderHeatmap();});
  $('#stock-clear').addEventListener('click',()=>$('#stock-detail').hidden=true);
  document.querySelectorAll('[data-period]').forEach(b=>b.addEventListener('click',()=>{state.period=Number(b.dataset.period);document.querySelectorAll('[data-period]').forEach(x=>x.classList.toggle('is-active',x===b));renderHeatmap();if(state.selectedSector)renderSector();}));
  document.querySelectorAll('[data-metric]').forEach(b=>b.addEventListener('click',()=>{state.metric=b.dataset.metric;document.querySelectorAll('[data-metric]').forEach(x=>x.classList.toggle('is-active',x===b));renderHeatmap();}));
  document.querySelectorAll('[data-stock-filter]').forEach(b=>b.addEventListener('click',()=>{state.stockFilter=b.dataset.stockFilter;document.querySelectorAll('[data-stock-filter]').forEach(x=>x.classList.toggle('is-active',x===b));const s=state.sectors.find(x=>x.id===state.selectedSector);if(s)renderStocks(s);}));
  load();
})();