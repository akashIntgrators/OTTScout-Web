const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('web/public-refresh.js', 'utf8');
const minute = 60000;
const flush = () => new Promise(resolve => setImmediate(resolve));

function harness() {
  let now = 1796558400000, nextId = 0;
  const timers = new Map(), responses = [], requests = [], values = [], errors = [];
  function events(object = {}) {
    const listeners = new Map();
    return Object.assign(object, {
      addEventListener(type, listener) { if (!listeners.has(type)) listeners.set(type, new Set()); listeners.get(type).add(listener); },
      removeEventListener(type, listener) { listeners.get(type)?.delete(listener); },
      emit(type) { listeners.get(type)?.forEach(listener => listener()); },
    });
  }
  const document = events({visibilityState:'visible'}), window = events();
  class Clock extends Date { static now() { return now; } }
  const context = vm.createContext({document, window, AbortController,
    Date:Clock,
    setTimeout(fn, delay) { const id=++nextId;timers.set(id,{fn,at:now+delay});return id; },
    clearTimeout(id) { timers.delete(id); },
    setInterval(fn, delay) { const id=++nextId;timers.set(id,{fn,at:now+delay,repeat:delay});return id; },
    clearInterval(id) { timers.delete(id); },
    fetch(url, options) {
      requests.push({url,options});
      const response=responses.shift();
      if(response instanceof Error)return Promise.reject(response);
      if(typeof response==='function')return response(options);
      if(!response)throw new Error('Unexpected request');
      return Promise.resolve(response);
    },
  });
  vm.runInContext(source,context);
  function response(data,{status=200,etag='"head-1"',modified=null,text}={}) {
    return {status,ok:status>=200&&status<300,
      headers:{get:name=>name==='ETag'?etag:name==='Last-Modified'?modified:null},
      text:async()=>text===undefined?JSON.stringify(data):text};
  }
  function start(extra={}) {
    return context.OTTScoutPublicRefresh.create({url:'/data/catalog.json',
      validate(data){if(data?.schemaVersion!==1)throw new Error('Invalid snapshot');},
      onData:(data,meta)=>values.push({data,...meta}),onError:error=>errors.push(error),...extra});
  }
  async function advance(duration) {
    const end=now+duration;
    for(;;){
      const entry=[...timers].filter(([,timer])=>timer.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];
      if(!entry)break;
      const [id,timer]=entry;now=timer.at;
      if(timer.repeat)timer.at+=timer.repeat;else timers.delete(id);
      timer.fn();await flush();
    }
    now=end;await flush();
  }
  return {context,document,window,responses,requests,values,errors,response,start,advance,flush,timers};
}

module.exports={harness,flush,minute};
