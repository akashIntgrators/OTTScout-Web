const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {performance}=require('node:perf_hooks');
const source=fs.readFileSync('app.js','utf8').split("for (const kind of ['platforms','languages']) renderOptions(kind);")[0];
function harness(){
  const input={value:''};
  const context=vm.createContext({console,Intl,URL,document:{querySelector:selector=>selector==='#search'?input:null},localStorage:{getItem:()=>null}});
  vm.runInContext(source,context);
  const run=code=>vm.runInContext(code,context);
  return {context,input,run,find(query,items){context.query=query;context.items=items;return run('findTitleMatches(query,items)');}};
}
const item=(id,title,extras={})=>({id,title,year:2026,type:'Movie',lastCheckedAt:1797040459,
  originalLanguage:null,weekly:false,weeklyPlatforms:[],weeklyEvents:[],weeklyUpdatedAt:null,
  offers:[{platform:'Netflix',type:'subscription',audio:['Hindi'],subtitles:[],link:'https://www.netflix.com/title/83075035'}],...extras});
// Exact provider identity/title from the already-published 20 December snapshot.
const prahaar=item('motn:26708050','Prahaar: The Untold Story of Ujjwal Nikam');
const ids=result=>Array.from(result.matches,match=>match.item.id);

test('real title spelling variants and its official subtitle find the same stable identity',()=>{
  const h=harness();
  for(const query of ['Prahaar','PRAHAAR','The Nikam Story','Nikam Story','Story Nikam','Prahaar - The Nikam Story','TheNikamStory','thenikamstory','PrahaarTheNikamStory','Nikam']){
    const result=h.find(query,[prahaar]);assert.deepEqual(ids(result),[prahaar.id],query);assert.equal(result.similar,false,query);
    assert.equal(result.matches[0].item,prahaar,'A match must retain the exact title object');
  }
  for(const [query,distance] of [['Prahar',1],['Parahar',2]]){
    const result=h.find(query,[prahaar]);assert.deepEqual(ids(result),[prahaar.id]);assert.equal(result.similar,true);assert.equal(result.matches[0].distance,distance);
  }
  assert.equal(prahaar.title,'Prahaar: The Untold Story of Ujjwal Nikam');
});

test('literal exact/prefix/substring ranks and duplicate years beat relaxed matches',()=>{
  const h=harness(),rows=[item('old','Drive',{year:2011}),item('new','Drive',{year:2019}),item('prefix','Drive Away'),item('contains','Night Drive')];
  assert.deepEqual(ids(h.find('drive',rows)),['new','old','prefix','contains']);
  const direct=item('direct','Prahar');const result=h.find('Prahar',[prahaar,direct]);
  assert.deepEqual(ids(result),['direct']);assert.equal(result.similar,false,'A normal match suppresses fuzzy guesses');
  const token=item('token','The Nikam Story'),other=item('fuzzy','The Nikma Story');
  assert.deepEqual(ids(h.find('Nikam Story',[other,token,prahaar])),['token',prahaar.id]);
  assert.equal(h.find('Nikam Story',[other,token,prahaar]).similar,false);
});

test('numbers, short inputs, unrelated queries, punctuation and bounds remain conservative',()=>{
  const h=harness(),rows=[item('418','418'),item('419','419'),item('96','96'),item('83','83'),prahaar,item('cafe','Café Society')];
  for(const query of ['418','96','83'])assert.deepEqual(ids(h.find(query,rows)),[query]);
  for(const query of ['417','Phra','Phar','quantumzebra','???','TheNikamStoryPrahaarAgain'])assert.deepEqual(ids(h.find(query,rows)),[],query);
  assert.deepEqual(ids(h.find('Praha',rows)),[prahaar.id],'Literal partial words still work');
  assert.deepEqual(ids(h.find('cafe',rows)),['cafe']);
  assert.deepEqual(ids(h.find(' ',rows)),rows.map(row=>row.id));
  assert.deepEqual(ids(h.find('x'.repeat(129),rows)),[]);
  const longTitle='A'.repeat(130);assert.deepEqual(ids(h.find(longTitle,[item('long',longTitle)])),['long'],'A long exact title still works');
  assert.equal(h.find('story of nikam',[prahaar]).similar,false,'Short words may match literally');
  assert.deepEqual(ids(h.find('stroy off nikam',[prahaar])),[],'Short words must not receive spelling edits');
});

test('bounded OSA handles insertions/deletions/transpositions without inventing distant matches',()=>{
  const h=harness();
  for(const [a,b,limit,expected] of [['drive','dirve',1,1],['prahar','prahaar',1,1],['parahar','prahaar',2,2],['hello','hell',1,1],['hello','world',2,3],['a','',1,1],['','a',1,1]]){
    Object.assign(h.context,{a,b,limit});assert.equal(Math.min(h.run('boundedTitleDistance(a,b,limit)'),limit+1),expected,`${a}/${b}`);
  }
});

test('cache updates when an existing title object changes and never alters source data',()=>{
  const h=harness(),row=item('one','First Title');
  assert.deepEqual(ids(h.find('first',[row])),['one']);row.title='Second Title';
  assert.deepEqual(ids(h.find('first',[row])),[]);assert.deepEqual(ids(h.find('second',[row])),['one']);
  const frozen=Object.freeze(item('frozen','Prahaar'));
  assert.equal(h.find('prahar',[frozen]).matches[0].item,frozen);
});

test('all catalogue filters apply before spelling fallback and an explicit selected ID stays exact',()=>{
  const h=harness();h.context.rows=[prahaar,item('literal-prime','Prahar',{type:'Series',offers:[{platform:'Prime Video',type:'subscription',audio:['Tamil'],subtitles:[]}]})];
  h.run("titles=rows;liveCatalog={missingPlatforms:[]};view='discover';selectedPlatforms.clear();selectedPlatforms.add('Netflix');selectedLanguages.clear();selectedLanguages.add('Hindi');");
  h.input.value='Prahar';assert.deepEqual(Array.from(h.run('filteredTitles()'),row=>row.id),[prahaar.id]);
  assert.equal(h.run('filteredTitleSearch().similar'),true,'A filtered-out literal match must not suppress an eligible similar title');
  h.run("selectedLanguages.clear();selectedLanguages.add('Tamil')");assert.equal(h.run('filteredTitles().length'),0,'Hindi must not pass a Tamil filter');
  h.run("selectedLanguages.clear();selectedLanguages.add('Hindi');contentType='Series'");assert.equal(h.run('filteredTitles().length'),0,'Movie must not pass Series');
  h.run("contentType='all';selectedGenres=new Set(['Comedy'])");assert.equal(h.run('filteredTitles().length'),0,'Genre choice must remain enforced');
  h.run("selectedGenres=null;selectedPlatforms.clear();selectedPlatforms.add('Prime Video');selectedLanguages.clear();selectedLanguages.add('Tamil')");
  assert.deepEqual(Array.from(h.run('filteredTitles()'),row=>row.id),['literal-prime']);assert.equal(h.run('filteredTitleSearch().similar'),false);
  h.context.rows=[item('drive-2011','Drive',{year:2011}),item('drive-2019','Drive',{year:2019})];
  h.run("titles=rows;selectedPlatforms.clear();selectedPlatforms.add('Netflix');selectedLanguages.clear();selectedLanguages.add('Hindi');selectedSearchId='drive-2011'");
  h.input.value='Drive';assert.deepEqual(Array.from(h.run('filteredTitles()'),row=>row.id),['drive-2011']);
  h.run("selectedPlatforms.clear()");assert.equal(h.run('filteredTitles().length'),0,'Selecting an exact identity must not bypass offer filters');
});

test('9,417-title cold and warm lookups remain bounded',()=>{
  const h=harness(),rows=Array.from({length:9416},(_,index)=>item('load-'+index,'The Adventures Beyond Horizon '+index));rows.push(prahaar);
  const start=performance.now();const first=h.find('Parahar',rows);const cold=performance.now()-start;
  const second=performance.now();const warm=h.find('Prahar',rows);const elapsed=performance.now()-second;
  assert.deepEqual(ids(first),[prahaar.id]);assert.deepEqual(ids(warm),[prahaar.id]);
  assert.ok(cold<2000&&elapsed<2000,'Guard against unbounded title-distance work');
  console.log(JSON.stringify({searchLoadTitles:rows.length,coldMilliseconds:Math.round(cold),warmMilliseconds:Math.round(elapsed),corpus:'Generated varied IDs with long title words; no live provider calls'}));
});
