const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
test('serialized observation passes Boss capabilities into a shell 0.2.0 page and preserves interaction and filters',async()=>{
 const injected=[],pageWorld=vm.createContext({chrome:{runtime:{getManifest:()=>({version:'0.2.0'})}},
  readBossPage:features=>({url:'https://www.zhipin.com/web/geek/jobs',browser:{filters:features.filters?['synthetic-filter']:[]}}),
  extractBossJob:()=>({title:'synthetic-job'}),readBossInteraction:()=>({recruiter:{identity:{hr:'synthetic-hr'}}})});
 const worker=vm.createContext({boundedRead:p=>p,chrome:{runtime:{getManifest:()=>({version:'0.7.9'})},scripting:{executeScript:async options=>{
  injected.push(options);if(options.files)return [];
  pageWorld.args=structuredClone(options.args);return [{result:await vm.runInContext('('+options.func.toString()+')(...args)',pageWorld)}];
 }}}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/executor.js'),'utf8'),worker);
 const executor=worker.createBossExecutor({getBinding:()=>null,getJob:()=>null,request(){},publish(){},pause(){}});
 const result=await executor.observe({id:12});
 assert.equal(result.interaction.recruiter.identity.hr,'synthetic-hr');assert.equal(result.browser.filters[0],'synthetic-filter');
 assert.equal(injected[1].args[0].interaction,true);assert.equal(injected[1].args[0].filters,true);
 assert.doesNotMatch(injected[1].func.toString(),/getManifest/);
 const controls=fs.readFileSync(path.join(__dirname,'../extension/browser-controls.js'),'utf8');assert.doesNotMatch(controls,/getManifest/);
});
