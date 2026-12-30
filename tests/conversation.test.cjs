const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');

function fixture(){
  const text=value=>({innerText:value,textContent:value});
  const shape={isConnected:true,getBoundingClientRect:()=>({left:0,top:0,right:200,bottom:50,width:200,height:50})};
  const span=(value,cls='')=>({...text(value),classList:{contains:k=>cls===k}});
  const name=span('测试HR','name-text'),company=span('测试公司');
  const editor={...shape,innerText:'',_value:'',get textContent(){return this._value;},set textContent(value){this._value=value;this.innerText=value;},dispatchEvent(){}};
  let sends=0;
  const send={...shape,classList:{contains:()=>false},getAttribute:()=>null,contains:()=>false,click:()=>sends++};
  const rows=[];
  const root={querySelector:s=>({'.base-info .name-text':name,'.position-name':text('账号运营'),'.position-content a[href]':null,
    '#chat-input[contenteditable="true"]':editor,'.chat-op button.btn-send':send}[s]||null),querySelectorAll:()=>rows};
  const selected={querySelector:s=>({'.name-box':{querySelectorAll:()=>[name,company]},'.name-text':name,
    '.figure img':{getAttribute:()=> 'https://img.bosszhipin.com/avatar/person_s.jpeg.webp'}}[s])};
  const document={body:text('chat'),querySelector:s=>({'.chat-conversation':root,'.chat-user .friend-content.selected':selected,
    '.chat-conversation #chat-input[contenteditable="true"]':editor,'.chat-conversation .chat-op button.btn-send':send}[s]||null),
    querySelectorAll:()=>[],elementFromPoint:()=>send};
  const context=vm.createContext({URL,location:{href:'https://www.zhipin.com/web/geek/chat',pathname:'/web/geek/chat'},document,innerWidth:1200,innerHeight:800,
    getComputedStyle:()=>({display:'block',visibility:'visible'}),InputEvent:class {},readBossPage:()=>({}),extractBossJob:()=>null});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/conversation.js'),'utf8'),context);
  const identity=JSON.parse(JSON.stringify(context.readBossConversation().identity));
  return {context,editor,send,document,identity,name,rows,selected,sends:()=>sends};
}
test('recruiter name excludes the observed activity badge without changing the actual person name',()=>{
 const f=fixture(),shape={isConnected:true,getBoundingClientRect:()=>({left:0,top:0,right:200,bottom:50,width:200,height:50})};
 const name={innerText:'张儒\n3日内活跃'},root={...shape,querySelector:s=>s==='.boss-name,.name,h2,h3'?name:s==='img'?{getAttribute:()=> 'https://img.bosszhipin.com/boss/avatar/avatar_8.png'}:null};
 const button={...shape,innerText:'立即沟通'};
 f.document.querySelectorAll=s=>s.includes('.job-boss-info')?[root]:s==='a,button'?[button]:[];
 const job={url:'https://www.zhipin.com/job_detail/test.html',title:'线上兼职运营',company:'测试公司'};
 assert.equal(f.context.readBossRecruiter(job).identity.hr,'张儒');
 name.innerText='曹霞\n2小时前活跃';assert.equal(f.context.readBossRecruiter(job).identity.hr,'曹霞');
 name.innerText='秦女士\n4月内活跃';assert.equal(f.context.readBossRecruiter(job).identity.hr,'秦女士');
 name.innerText='廖维波\n本周活跃';assert.equal(f.context.readBossRecruiter(job).identity.hr,'廖维波');
 name.innerText='今日';assert.equal(f.context.readBossRecruiter(job).identity.hr,'今日');
});
test('selected HR identity uses rendered company, name, avatar and job, without hidden page state',()=>{
  const f=fixture(),c=f.context.readBossConversation();
  assert.equal(c.identity_complete,true);assert.equal(c.identity.company,'测试公司');
  assert.equal(c.identity.avatar,'https://img.bosszhipin.com/avatar/person.jpeg');
  f.name.innerText='另一个HR';f.name.textContent='另一个HR';
  assert.equal(f.context.bossIdentityEqual(f.identity,f.context.readBossConversation().identity),false);
});
test('wrong HR or job, nonempty draft and occlusion prevent send',async()=>{
  for(const change of ['hr','company','avatar','job_title','draft','covered']){
    const f=fixture(),expected={...f.identity};
    if(['hr','company','avatar','job_title'].includes(change))expected[change]+='wrong';
    if(change==='draft')f.editor.textContent='用户自己的草稿';
    if(change==='covered')f.document.elementFromPoint=()=>({});
    const args={identity:expected,text:'请问支持远程兼职吗？'};
    const prepared=f.context.prepareBossInquirySend(args);
    const r=prepared.error?prepared:await f.context.performBossInquiry('inquiry_send',args);
    assert.ok(r.error,change);assert.equal(f.sends(),0,change);
    if(change==='draft')assert.equal(f.editor.textContent,'用户自己的草稿');
  }
});
test('approved text goes through input event and only the exact send button',async()=>{
  const f=fixture(),args={identity:f.identity,text:'请问支持远程兼职吗？'};
  assert.equal(f.context.prepareBossInquirySend(args).ok,true);assert.equal(f.sends(),0);
  const r=await f.context.performBossInquiry('inquiry_send',args);
  assert.equal(r.ok,true);assert.equal(f.editor.textContent,'请问支持远程兼职吗？');assert.equal(f.sends(),1);
});
test('resume, phone and WeChat actions are absent even on a valid selected conversation',async()=>{
  const f=fixture();for(const action of ['send_resume','exchange_phone','exchange_wechat','click','input']){
    assert.match((await f.context.performBossInquiry(action,{identity:f.identity})).error,/未开放/);
  }assert.equal(f.sends(),0);
});
test('delayed enabled button keeps fill separate from send and records a definite pre-click refusal',async()=>{
  const f=fixture(),args={identity:f.identity,text:'请问支持远程兼职吗？'};
  f.send.classList.contains=()=>true;
  assert.equal(f.context.prepareBossInquirySend(args).ok,true);
  assert.equal(f.context.readBossConversation().send_available,false);
  assert.match((await f.context.performBossInquiry('inquiry_send',args)).error,/^发送前未点击：/);
  assert.equal(f.sends(),0);
  f.send.classList.contains=()=>false;
  assert.equal(f.context.readBossConversation().send_available,true);
  assert.equal((await f.context.performBossInquiry('inquiry_send',args)).ok,true);
  assert.equal(f.sends(),1);
});
test('resuming a draft compares exact approved text and never replaces other content',()=>{
  const f=fixture();f.editor.textContent='用户其他草稿';
  const args={identity:f.identity,text:'批准原文',resume_draft:true};
  assert.match(f.context.prepareBossInquirySend(args).error,/其他草稿/);
  assert.equal(f.editor.textContent,'用户其他草稿');assert.equal(f.sends(),0);
  f.editor.textContent='批准原文';
  assert.equal(f.context.checkBossInquiryDraft(args).ok,true);
  assert.equal(f.context.readBossConversation().draft_matches,true);
  assert.equal(f.context.prepareBossInquirySend(args).ok,true);
  assert.equal(f.editor.textContent,'批准原文');assert.equal(f.sends(),0);
});
test('only the observed part-time decoration is normalized; actual job title changes still mismatch',()=>{
  const f=fixture();assert.equal(f.context.bossJobTitle('兼职·账号运营'),'账号运营');
  assert.equal(f.context.bossJobTitle('账号运营主管'),'账号运营主管');
  assert.equal(f.context.bossIdentityEqual(f.identity,{...f.identity,job_title:'账号运营主管'}),false);
});
test('delivery receipt is never included in the message text used for exact send verification',()=>{
  const f=fixture();f.rows.push({getAttribute:()=> '123456',classList:{contains:k=>k==='item-myself'},
    querySelector:s=>s==='.message-content > .text .text-content'?{innerText:'批准原文'}:s==='.message-content > .text'?{innerText:'送达\n\n批准原文'}:null});
  const c=f.context.readBossConversation();assert.equal(c.messages[0].text,'批准原文');assert.equal(c.messages[0].direction,'me');
});
test('aria-disabled and offscreen refusals are definitely pre-click; click exceptions remain uncertain',async()=>{
  for(const condition of ['aria','offscreen','click-error']) {
    const f=fixture(),args={identity:f.identity,text:'合成批准原文'};
    assert.equal(f.context.prepareBossInquirySend(args).ok,true);
    if(condition==='aria')f.send.getAttribute=k=>k==='aria-disabled'?'true':null;
    if(condition==='offscreen')f.send.getBoundingClientRect=()=>({left:2000,right:2100,top:0,bottom:50,width:100,height:50});
    if(condition==='click-error')f.send.click=()=>{throw Error('合成点击异常');};
    const result=await f.context.performBossInquiry('inquiry_send',args);
    if(condition==='click-error')assert.doesNotMatch(result.error,/^发送前未点击/);
    else assert.match(result.error,/^发送前未点击/);
    assert.equal(f.sends(),0);
  }
});

test('send readiness includes aria, viewport and hit testing; scrolling never clicks through an overlay',async()=>{
  for(const state of ['disabled','offscreen','covered','ready']) {
    const f=fixture();
    if(state==='disabled')f.send.getAttribute=k=>k==='aria-disabled'?'true':null;
    if(state==='offscreen')f.send.getBoundingClientRect=()=>({left:2000,right:2100,top:0,bottom:50,width:100,height:50});
    if(state==='covered')f.document.elementFromPoint=()=>({});
    assert.equal(f.context.readBossConversation().send_state,state);
    assert.equal(f.context.readBossConversation().send_available,state==='ready');
  }
  const f=fixture(),args={identity:f.identity,text:'合成批准原文'};
  let offscreen=true,scrolls=0;
  f.send.getBoundingClientRect=()=>offscreen?{left:2000,right:2100,top:0,bottom:50,width:100,height:50}:{left:0,right:100,top:0,bottom:50,width:100,height:50};
  f.send.scrollIntoView=()=>{offscreen=false;scrolls++;};
  assert.equal(f.context.prepareBossInquirySend(args).ok,true);
  assert.equal(scrolls,1);assert.equal(f.sends(),0);
  f.document.elementFromPoint=()=>({});
  assert.equal(f.context.readBossConversation().send_state,'covered');
  assert.match((await f.context.performBossInquiry('inquiry_send',args)).error,/covered/);
  assert.equal(f.sends(),0);
  f.document.elementFromPoint=()=>f.send;
  assert.equal((await f.context.performBossInquiry('inquiry_send',args)).ok,true);
  assert.equal(f.sends(),1);
});

test('reply selection clicks only one matching existing recipient and preserves drafts',()=>{
  for(const scenario of ['match','missing','ambiguous','draft','covered']) {
    const f=fixture();let selected=0;
    const hr={innerText:'第二HR',classList:{contains:k=>k==='name-text'}},company={innerText:'测试公司',classList:{contains:()=>false}};
    const row={...f.send,querySelector:s=>({'.name-text':hr,'.name-box':{querySelectorAll:()=>[hr,company]},
      '.figure img':{getAttribute:()=> 'https://img.bosszhipin.com/avatar/person_s.jpeg.webp'}}[s]),
      click:()=>{selected++;f.name.innerText='第二HR';f.name.textContent='第二HR';}};
    f.document.querySelectorAll=s=>s==='.chat-user .friend-content'?(scenario==='missing'?[]:scenario==='ambiguous'?[row,row]:[row]):[];
    f.document.elementFromPoint=()=>scenario==='covered'?{}:row;
    if(scenario==='draft')f.editor.textContent='用户未发草稿';
    const r=f.context.selectBossReplyConversation({identity:{...f.identity,hr:'第二HR'},message_id:'target-question'});
    assert.equal(selected,scenario==='match'?1:0);
    assert.equal(f.sends(),0);
    if(scenario==='match')assert.equal(r.ok,true);else assert.ok(r.error);
    if(scenario==='draft')assert.equal(f.editor.textContent,'用户未发草稿');
  }
});

test('reply executor waits for target question ID; a changed header with old messages cannot pass',async()=>{
  for(const available of [false,true]) {
    const f=fixture();let elapsed=0;const requests=[];
    const controller=new AbortController(),binding={session:'session',tab_id:1,account:'合成账号'};
    const job={remote:true,abort:controller,expires:999999};
    // Already selected target; only its old chat header is ready at first.
    Object.assign(f.context,{
      Date:class extends Date {static now(){return elapsed;}},
      setTimeout:(callback,ms)=>setImmediate(()=>{elapsed+=ms;
        if(available&&elapsed>=600&&!f.rows.length)f.rows.push({getAttribute:()=> 'target-question',classList:{contains:k=>k==='item-myself'},
          querySelector:s=>s==='.message-content > .text .text-content'?{innerText:'已批准问询'}:null});
        callback();}),clearTimeout:clearImmediate,
      boundedRead:p=>p,bossFailure:(code,message)=>Object.assign(Error(message),{code}),bossAccount:p=>p.account,pageUsable:()=>true,
      readBossPage:()=>({url:'https://www.zhipin.com/web/geek/chat',navigation_url:'https://www.zhipin.com/web/geek/chat',ready:'complete',text:'选中目标会话',account:'合成账号'}),
      chrome:{runtime:{getManifest:()=>({version:'0.7.7'})},tabs:{get:async()=>({id:1,url:'https://www.zhipin.com/web/geek/chat'})},
        scripting:{executeScript:async c=>c.files?[]:[{result:await c.func(...(c.args||[]))}]}}
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/executor.js'),'utf8'),f.context);
    const executor=f.context.createBossExecutor({getBinding:()=>binding,getJob:()=>job,
      request:async(path,body)=>{requests.push({path,body});return {};},publish:()=>{},pause:()=>{throw Error('unexpected pause');}});
    const run=executor.execute({session:'session',action:'inquiry_select',args:{identity:f.identity,message_id:'target-question'}});
    if(available)await run;else await assert.rejects(run,/本次问询编号/);
    assert.equal(requests.some(x=>x.path==='/inquiries/permit'),false);assert.equal(f.sends(),0);
    assert.equal(requests.some(x=>x.path==='/snapshot'),available);
    if(available)assert.ok(elapsed>=600);
  }
});

test('executor waits for a covered send button before its single click and stops without clicking when coverage persists',async()=>{
  for(const permanent of [false,true]) {
    const f=fixture();let elapsed=0,scrolled=false;const requests=[];
    f.send.scrollIntoView=()=>{scrolled=true;};
    f.document.elementFromPoint=()=>permanent||elapsed<600?{}:f.send;
    f.send.click=()=>{
      f.rows.push({getAttribute:()=> 'new-approved-message',classList:{contains:k=>k==='item-myself'},
        querySelector:s=>s==='.message-content > .text .text-content'?{innerText:'合成批准原文'}:null});
      f.editor.textContent='';requests.push('click');
    };
    const controller=new AbortController(),binding={session:'session',tab_id:1,account:'合成账号'};
    const job={remote:true,abort:controller,expires:999999};
    Object.assign(f.context,{
      Date:class extends Date {static now(){return elapsed;}},
      setTimeout:(callback,ms)=>setImmediate(()=>{elapsed+=ms;callback();}),clearTimeout:clearImmediate,
      boundedRead:p=>p,bossFailure:(code,message)=>Object.assign(Error(message),{code}),
      bossAccount:p=>p.account,pageUsable:()=>true,
      readBossPage:()=>({url:'https://www.zhipin.com/web/geek/chat',navigation_url:'https://www.zhipin.com/web/geek/chat',
        ready:'complete',text:'合成选中会话',account:'合成账号'}),
      chrome:{runtime:{getManifest:()=>({version:'0.7.6'})},tabs:{get:async()=>({id:1,url:'https://www.zhipin.com/web/geek/chat'})},
        scripting:{executeScript:async c=>c.files?[]:[{result:await c.func(...(c.args||[]))}]}}
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/executor.js'),'utf8'),f.context);
    const executor=f.context.createBossExecutor({getBinding:()=>binding,getJob:()=>job,
      request:async path=>{requests.push(path);return {};},publish:()=>{},pause:()=>{throw Error('unexpected pause');}});
    const run=executor.execute({session:'session',action:'inquiry_send',args:{identity:f.identity,text:'合成批准原文'}});
    if(permanent)await assert.rejects(run,/covered/);else await run;
    assert.equal(scrolled,true);assert.equal(requests.filter(x=>x==='/inquiries/permit').length,1);
    assert.equal(requests.filter(x=>x==='click').length,permanent?0:1);
    assert.equal(f.editor.textContent,permanent?'合成批准原文':'');
  }
});
