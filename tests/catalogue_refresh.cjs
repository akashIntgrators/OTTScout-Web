const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {harness,flush,minute}=require('./helpers/public_refresh_harness.cjs');
const source=fs.readFileSync('app.js','utf8').split("for (const kind of ['platforms','languages']) renderOptions(kind);")[0];

function catalogue(head=1,platform='Prime Video') {
  const checked=1796558000+head;
  const date=seconds=>new Date(seconds*1000).toISOString();
  const row=(id,service)=>({id:'motn:'+id,title:'Title '+id,type:'Movie',year:2026,
    lastCheckedAt:1796558400,weeklyPlatforms:[service],offers:[{platform:service,audio:['English'],subtitles:[]}]});
  return {schemaVersion:1,mode:'live',updatedAt:'2026-11-18T07:49:23Z',latestNewCheck:{checkedAt:date(checked),from:date(checked-48*3600),to:date(checked),
    hasMore:false,events:0,oldestEventAt:null,newestEventAt:null,order:'desc',pages:1,scope:'last48h'},
    missingPlatforms:[],titles:[row('1','Netflix'),row('2',platform)]};
}
function dashboard() {
  const h=harness(),nodes=new Map(),writes=[],scrolls=[];
  const body={};h.document.activeElement=body;
  let cards=[],replacementCards=null;
  function node(id,extra={}) {
    const result={hidden:true,dataset:{},value:'',contains:focused=>focused?.region===id,
      addEventListener(){},...extra};nodes.set('#'+id,result);return result;
  }
  for(const id of ['catalog','active-filters','platforms','genres','originals','recommendation','account-dialog','report-dialog','catalog-status','catalog-section','catalog-loading','search-suggestions'])node(id);
  node('search',{disabled:true,selectionStart:0,selectionEnd:0});
  h.document.querySelector=selector=>nodes.get(selector)||null;
  h.document.querySelectorAll=selector=>selector==='#catalog .card'?cards:[];
  h.document.dispatchEvent=event=>h.document.emit(event.type);
  h.window.innerHeight=900;h.window.scrollBy=(x,y)=>scrolls.push([x,y]);
  Object.assign(h.context,{console,Intl,URL,Event,queueMicrotask,localStorage:{getItem:()=>null,setItem:(...args)=>writes.push(args)},
    didRender(){if(replacementCards){cards=replacementCards;replacementCards=null;}}});
  vm.runInContext(source,h.context);
  const run=code=>vm.runInContext(code,h.context);
  run(`let renderCalls=0;let bootstrapEvents=0;
    render=()=>{renderCalls++;didRender();};renderGenres=()=>{};renderOriginals=()=>{};renderOptions=()=>{};updateSelections=()=>{};
    document.addEventListener('ottscout:ready',()=>bootstrapEvents++);`);
  return {...h,run,nodes,writes,scrolls,body,
    setCards(value,next=null){cards=value;replacementCards=next;},
    start(){return run('startCatalogRefresh()');},
    state(){return JSON.parse(run(`JSON.stringify({query:$('#search').value,view,contentType,weeklyKind,visibleLimit,selectedSearchId,
      platforms:[...selectedPlatforms],languages:[...selectedLanguages],genres:[...selectedGenres||[]],originals:[...selectedOriginals||[]],
      saved:[...saved],dismissed:[...dismissed],dates:[...weeklyOpen],limits:[...weeklyLimits],originalOnly,subscriptionOnly,audioDescriptionOnly})`));}};
}
function card(id,top,open=false) {
  const options={open};return {dataset:{titleId:id},querySelector:selector=>selector==='.watch-options'?options:null,
    getBoundingClientRect:()=>({top,bottom:top+200})};
}

test('a published head refresh preserves all user state, open options, scroll anchor and input selection',async()=>{
  const h=dashboard();h.responses.push(h.response(catalogue()));const controller=h.start();await flush();
  h.run(`view='watchlist';contentType='Movie';weeklyKind='older';visibleLimit=72;selectedSearchId='motn:1';
    selectedPlatforms.clear();selectedPlatforms.add('Netflix');selectedPlatforms.add('Prime Video');
    selectedLanguages.clear();selectedLanguages.add('English');selectedGenres=new Set(['Drama']);selectedOriginals=new Set(['Hindi']);
    saved.add('motn:1');dismissed.add('motn:3');weeklyOpen.set('2026-12-06',true);weeklyLimits.set('2026-12-06',72);
    originalOnly=true;subscriptionOnly=true;audioDescriptionOnly=true;`);
  const search=h.nodes.get('#search');search.value='Title';search.selectionStart=1;search.selectionEnd=3;h.document.activeElement=search;
  const previous=card('motn:1',60,true),replacement=card('motn:1',80);h.setCards([previous],[replacement]);
  const before=h.state();h.responses.push(h.response(catalogue(2),{etag:'"head-2"'}));await h.advance(30*minute);
  assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(2).latestNewCheck.checkedAt);
  assert.deepEqual(h.state(),before);assert.equal(h.document.activeElement,search);
  assert.deepEqual([search.selectionStart,search.selectionEnd],[1,3]);assert.equal(replacement.querySelector('.watch-options').open,true);
  assert.deepEqual(h.scrolls,[[0,20]]);assert.equal(h.writes.length,0);assert.equal(h.run('bootstrapEvents'),1);controller.stop();
});

test('unchanged public data does not rerender and failures never turn retained live data into samples',async()=>{
  const h=dashboard();h.responses.push(h.response(catalogue()));const controller=h.start();await flush();
  const count=h.run('renderCalls'),data=h.run('liveCatalog');h.responses.push(h.response(null,{status:304}));await h.advance(30*minute);
  assert.equal(h.run('renderCalls'),count);assert.equal(h.run('liveCatalog'),data);
  h.responses.push(h.response(null,{status:503}));await h.advance(30*minute);
  const status=h.nodes.get('#catalog-status');assert.equal(status.hidden,false);assert.match(status.textContent,/last loaded catalogue/);assert.doesNotMatch(status.textContent,/Sample|illustrative/);
  assert.equal(h.run('liveCatalog'),data);assert.equal(h.run('renderCalls'),count);
  const malformed=catalogue(3);malformed.titles.push({...malformed.titles[0],id:'bad'});
  h.responses.push(h.response(malformed));await h.advance(5*minute);assert.equal(h.run('liveCatalog'),data,'validation is atomic');
  h.responses.push(h.response(catalogue(4)));await h.advance(5*minute);assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(4).latestNewCheck.checkedAt);assert.equal(status.hidden,true);controller.stop();
});

test('focused controls, open dialogs, composition and autocomplete defer application until safe',async()=>{
  for(const block of ['focus','recommendation','dialog','composition','autocomplete']) {
    const h=dashboard();h.responses.push(h.response(catalogue()));const controller=h.start();await flush();
    if(block==='focus')h.document.activeElement={region:'catalog'};
    if(block==='recommendation')h.document.activeElement={region:'recommendation'};
    if(block==='dialog')h.nodes.get('#report-dialog').open=true;
    if(block==='composition')h.run('catalogComposing=true');
    if(block==='autocomplete')h.nodes.get('#search-suggestions').hidden=false;
    h.responses.push(h.response(catalogue(2)));await h.advance(30*minute);
    assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(1).latestNewCheck.checkedAt,block);
    assert.equal(h.run('pendingCatalog.latestNewCheck.checkedAt'),catalogue(2).latestNewCheck.checkedAt,block);
    h.document.activeElement=h.body;h.nodes.get('#report-dialog').open=false;h.nodes.get('#search-suggestions').hidden=true;h.run('catalogComposing=false');
    h.document.emit('focusout');await flush();assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(2).latestNewCheck.checkedAt,block);controller.stop();
  }
});

test('a delayed older 200 cannot roll back a newer provider head; equal-head metadata and later checks remain admissible',async()=>{
  const h=dashboard();h.responses.push(h.response(catalogue(2),{etag:'"fresh"'}));const controller=h.start();await flush();
  const accepted=h.run('liveCatalog');
  h.responses.push(h.response(catalogue(1),{etag:'"stale"'}));await h.advance(30*minute);
  assert.equal(h.run('liveCatalog'),accepted);assert.match(h.nodes.get('#catalog-status').textContent,/last loaded catalogue/);
  const withoutCheck=catalogue(2);delete withoutCheck.latestNewCheck;
  h.responses.push(h.response(withoutCheck,{etag:'"legacy"'}));await h.advance(5*minute);
  assert.equal(h.run('liveCatalog'),accepted);
  const enriched=catalogue(2);enriched.titles[0].overview='A metadata-only correction.';
  h.responses.push(h.response(enriched,{etag:'"metadata"'}));await h.advance(5*minute);
  assert.equal(h.requests[3].options.headers['If-None-Match'],'"fresh"');
  assert.equal(h.run('liveCatalog.titles[0].overview'),'A metadata-only correction.');
  h.responses.push(h.response(catalogue(3),{etag:'"newer"'}));await h.advance(30*minute);
  assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(3).latestNewCheck.checkedAt);controller.stop();
});

test('invalid optional monitoring cannot poison source ordering on the first usable catalogue',async()=>{
  const h=dashboard(),invalid=catalogue(1);invalid.latestNewCheck.checkedAt='2099-01-01T00:00:00Z';
  h.responses.push(h.response(invalid));const controller=h.start();await flush();
  assert.equal(h.run('liveCatalog.titles.length'),2);
  h.responses.push(h.response(catalogue(2)));await h.advance(30*minute);
  assert.equal(h.run('liveCatalog.latestNewCheck.checkedAt'),catalogue(2).latestNewCheck.checkedAt);controller.stop();
});

test('a missing refresh script leaves an honest usable preview instead of a startup exception',()=>{
  const h=dashboard();h.context.OTTScoutPublicRefresh=undefined;
  assert.equal(h.start(),null);assert.match(h.nodes.get('#catalog-status').textContent,/Sample preview/);
  assert.equal(h.nodes.get('#search').disabled,false);assert.equal(h.requests.length,0);
});

test('temporary platform disappearance preserves selected intent and a startup outage can recover automatically',async()=>{
  const h=dashboard();h.responses.push(new Error('offline'));const controller=h.start();await flush();
  assert.match(h.nodes.get('#catalog-status').textContent,/Sample preview/);assert.equal(h.nodes.get('#search').disabled,false);
  h.responses.push(h.response(catalogue()));await h.advance(5*minute);
  h.run("selectedPlatforms.clear();selectedPlatforms.add('Prime Video')");
  h.responses.push(h.response(catalogue(2,'Netflix')));await h.advance(30*minute);
  assert.equal(h.run("selectedPlatforms.has('Prime Video')"),true);
  h.responses.push(h.response(catalogue(3)));await h.advance(30*minute);
  assert.equal(h.run("selectedPlatforms.has('Prime Video')"),true);assert.equal(h.writes.length,0);controller.stop();
});
