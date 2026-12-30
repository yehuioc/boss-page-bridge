const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
test('local management transport reuses popup actions with an isolated UI token and UI preferences',async()=>{
 const requests=[],timers=[],stored=new Map(),listeners=[];
 const context=vm.createContext({AbortSignal,document:{querySelector:()=>({content:'synthetic-ui-token'})},
  localStorage:{getItem:k=>stored.get(k)||null,setItem:(k,v)=>stored.set(k,v)},setInterval:fn=>timers.push(fn),
  fetch:async(url,options)=>{requests.push({url,options});return {ok:true,json:async()=>({version:'0.7.9',binding:null})};}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/web-transport.js'),'utf8'),context);
 await context.chrome.storage.local.set({bossUiDraft:{text:'synthetic draft'}});
 assert.ok(stored.has('bossWebUi:bossUiDraft'));assert.equal((await context.chrome.storage.local.get(['bossUiDraft'])).bossUiDraft.text,'synthetic draft');
 await context.chrome.runtime.sendMessage({action:'search_start',args:{analyze:false}});
 assert.equal(requests[0].url,'/workbench/action');assert.equal(requests[0].options.headers['X-Boss-UI-Token'],'synthetic-ui-token');assert.equal(requests[0].options.headers.Authorization,undefined);
 assert.equal(JSON.parse(requests[0].options.body).action,'search_start');
 context.chrome.runtime.connect().onMessage.addListener(s=>listeners.push(s));await timers[0]();assert.equal(listeners.length,1);
 const native={runtime:{sendMessage:async()=>({native:true})}};
 const extension=vm.createContext({chrome:native});vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/web-transport.js'),'utf8'),extension);assert.equal(extension.chrome,native);
});
function fixture(){
 class E{constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.value='';this.checked=false;this.classList={toggle(){}};}append(e){this.children.push(e);}replaceChildren(){this.children=[];}setAttribute(){}querySelectorAll(tag){return this.children.flatMap(c=>[...(c.tag===tag?[c]:[]),...c.querySelectorAll(tag)]);}}
 const html=fs.readFileSync(path.join(__dirname,'../extension/popup.html'),'utf8'),elements=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new E()]));
 const requests=[],listeners=[];
 const state={version:'0.7.8',paired:true,binding:{},busy:false,workflow_active:false,assistant:{outreach:{id:'run',status:'running',target:20,sent:1,skipped:0,updated_at:1,message:'正在联系第二位',items:[{url:'https://www.zhipin.com/job_detail/x.html',title:'<script>岗位</script>',company:'公司',hr:'HR',status:'sent',text:'已实际发送的原文'}]},inquiries:{batches:[]}}};
 const context=vm.createContext({document:{getElementById:id=>elements[id],createElement:tag=>new E(tag)},chrome:{storage:{local:{get:async()=>({}),set:async()=>{}}},runtime:{connect:()=>({onMessage:{addListener:fn=>listeners.push(fn)},onDisconnect:{addListener(){}}}),sendMessage:async r=>{requests.push(r);return {result:state};}}}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/popup.js'),'utf8'),context);
 const render=s=>context.render(s);return{elements,requests,state,render,context};
}
test('paired simple view hides setup, shows actual sent progress and exact message as text',async()=>{const f=fixture();await new Promise(setImmediate);f.render(f.state);assert.equal(f.elements.setup.hidden,true);assert.equal(f.elements['progress-count'].textContent,'1 / 20');const texts=[];function walk(e){if(e.textContent)texts.push(e.textContent);e.children.forEach(walk);}walk(f.elements.results);assert.ok(texts.includes('<script>岗位</script>'));assert.ok(texts.includes('已实际发送的原文'));assert.equal(f.elements.start.disabled,true);assert.equal(f.elements.stop.hidden,false);});
test('advanced toggles fields without changing workflow, criteria remain separate from website filters',async()=>{const f=fixture();await new Promise(setImmediate);f.elements.advanced.onclick();assert.equal(f.elements['advanced-settings'].hidden,false);Object.assign(f.elements.keywords,{value:'线上运营，账号运营'});f.elements.city.value='全国';f.elements.education.value='本科';f.elements.years.value='0';f.elements.limit.value='20';f.elements.remote.checked=true;f.elements['part-time'].checked=true;f.elements['question-focus'].value='每天最少多久';await f.elements['task-form'].onsubmit({preventDefault(){}});const r=f.requests.find(r=>r.action==='outreach_start');assert.equal(r.args.profile.limit,20);assert.equal(r.args.profile.experience_years,0);assert.deepEqual(Object.keys(r.args.profile.filters),[]);assert.equal(r.args.question_focus,'每天最少多久');f.elements.simple.onclick();assert.equal(f.elements['advanced-settings'].hidden,true);});
test('history only includes sent items, current task is not repeated and stop is one action',async()=>{const f=fixture();await new Promise(setImmediate);const s=structuredClone(f.state);s.assistant.inquiries.batches=[{id:'old',status:'paused',items:[{status:'not_sent',text:'失败旧记录'},{status:'sent',text:'旧成功',identity:{job_title:'旧岗位',hr:'旧HR'}}]},{task_run:'run',items:[{status:'sent',text:'本轮重复'}]}];f.render(s);const text=JSON.stringify(f.elements['history-results'].children);assert.match(text,/旧成功/);assert.doesNotMatch(text,/失败旧记录|本轮重复/);await f.elements.stop.onclick();assert.equal(f.requests.at(-1).action,'stop_task');await f.elements.disconnect.onclick();assert.equal(f.requests.at(-1).action,'stop');});
test('connection is explicit and search is disabled until bound; old search results are not skipped contacts',async()=>{
 const f=fixture();await new Promise(setImmediate);const s=structuredClone(f.state);s.binding=null;s.assistant.outreach={status:'idle',items:[]};s.search={run:{id:'old-search',status:'done',updated_at:1,candidates:{x:{job:{url:'https://www.zhipin.com/job_detail/x.html',title:'上次找到的岗位',company:'公司'}}}}};
 f.render(s);assert.equal(f.elements.bind.hidden,false);assert.equal(f.elements.start.disabled,true);assert.equal(f.elements['search-only'].disabled,true);assert.equal(f.elements.stop.hidden,true);
 const before=f.requests.length;await f.elements['task-form'].onsubmit({preventDefault(){}});assert.equal(f.requests.length,before,'submit must not silently connect');
 assert.equal(f.elements['progress-title'].textContent,'上次查找已完成');assert.equal(f.elements['results-title'].textContent,'上次查找结果');const texts=[];function walk(e){if(e.textContent)texts.push(e.textContent);e.children.forEach(walk);}walk(f.elements.results);assert.ok(texts.includes('未联系'));assert.equal(texts.includes('已跳过'),false);
 await f.elements.bind.onclick();assert.equal(f.requests.at(-1).action,'bind');
});

test('resumed task results do not reappear in history and completion remains visible when disconnected',async()=>{
 const f=fixture();await new Promise(setImmediate);const s=structuredClone(f.state);s.binding=null;
 Object.assign(s.assistant.outreach,{status:'done',sent:20,source_runs:['earlier-run'],source_batches:['continued-batch']});
 s.assistant.inquiries.batches=[{id:'a',task_run:'earlier-run',items:[{status:'sent',text:'续接重复'}]},{id:'continued-batch',items:[{status:'sent',text:'本轮重复'}]},{id:'historical',items:[{status:'sent',text:'之前已发'}]}];
 f.render(s);assert.equal(f.elements['progress-count'].textContent,'20 / 20');assert.equal(f.elements['progress-title'].textContent,'问询完成');
 const text=JSON.stringify(f.elements['history-results'].children);assert.match(text,/之前已发/);assert.doesNotMatch(text,/续接重复|本轮重复/);
 assert.equal(f.elements.start.disabled,true);assert.equal(f.elements.bind.hidden,false);
});
