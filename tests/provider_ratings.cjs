const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// Exercise the real card renderer, including optional metadata, rather than a
// second implementation of the rating label.
class Node {
  constructor(tag) { this.tagName=tag;this.children=[];this.attributes={};this.dataset={};this.style={setProperty(){}}; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children=[];this.append(...nodes); }
  setAttribute(name,value) { this.attributes[name]=String(value); }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener() {} // This fixture checks rendered rating content only.
}
const document = {
  createElement: tag => new Node(tag),
  createTextNode: text => Object.assign(new Node('#text'),{textContent:text}),
};
const context = vm.createContext({document,URL,Intl,console,localStorage:{getItem:()=>null}});
const source=fs.readFileSync('app.js','utf8').split("for (const kind of ['platforms','languages']) renderOptions(kind);")[0];
vm.runInContext(source,context);
const now=Math.floor(Date.now()/1000);
const valid={score:78,scale:100,source:'Movie of the Night',checkedAt:now-60};
const fixture={id:'motn:ratings',title:'A rated movie',type:'Movie',year:2026,lastCheckedAt:now-60,
  offers:[{platform:'Netflix',type:'subscription',audio:['English'],subtitles:[]}]};
function render(rating, live=true) {
  context.fixture={...fixture,providerRating:rating};
  vm.runInContext(`view='discover';liveCatalog=${live?'{}':'null'};`,context);
  return vm.runInContext('cardFor(fixture)',context);
}
// Find only descendants once, including the root when it matches.
function all(node) { return [node,...node.children.flatMap(all)]; }
const ratingNodes=card=>all(card).filter(node=>node.className==='provider-rating');
for(const score of [0,78,100]) {
  const card=render({...valid,score});
  const nodes=ratingNodes(card);
  assert.equal(nodes.length,1);
  assert.equal(nodes[0].children[0].textContent,`Provider rating ${score}/100`);
  assert.equal(nodes[0].children[0].attributes['aria-hidden'],'true');
  assert.equal(nodes[0].children[1].textContent,`Provider rating ${score} out of 100`);
  assert.equal(nodes[0].children[1].className,'sr-only');
  assert.equal(all(card).some(node=>String(node.textContent).includes('IMDb')),false);
}
for(const invalid of [undefined,null,78,{},
  ...[-1,101,7.8,'78',NaN,Infinity,true].map(score=>({...valid,score})),
  {...valid,source:'IMDb'},{...valid,scale:10},
  ...[0,-1,now+3600,now-0.5,'1790000000',Infinity,Number.MAX_SAFE_INTEGER+1].map(checkedAt=>({...valid,checkedAt})),
]) {
  const card=render(invalid);
  assert.equal(ratingNodes(card).length,0,`Invalid optional rating leaked: ${JSON.stringify(invalid)}`);
  assert.ok(all(card).some(node=>node.textContent===fixture.title),'Bad optional metadata must not hide its title');
}
assert.equal(ratingNodes(render(valid,false)).length,0,'Samples must not invent provider scores');
console.log('Provider score boundaries, source labels, accessible card rendering and legacy snapshots passed.');
