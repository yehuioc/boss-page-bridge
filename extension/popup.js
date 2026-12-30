const $=id=>document.getElementById(id);
let current,loaded=false,dirty=false,resultKey='',historyKey='',filterKey='',activeView=null;
function node(tag,text,parent){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;parent?.append(e);return e;}
function profile(){return {keywords:$('keywords').value.split(/[,，、\n]+/).map(v=>v.trim()).filter(Boolean),city:$('city').value.trim(),remote:$('remote').checked,part_time:$('part-time').checked,education:$('education').value,experience_years:Number($('years').value),limit:Number($('limit').value),filters:Object.fromEntries([...$('filters').querySelectorAll('select')].filter(s=>s.value).map(s=>[s.dataset.key,s.value]))};}
function criteria(){const p=profile();$('criteria').textContent=[p.city,p.remote?'远程':'地点不限',p.part_time?'兼职':'工种不限',p.education,p.experience_years?p.experience_years+'年经验':'无经验',p.filters.salary||'薪资不限'].join(' · ');}
function mode(advanced){$('advanced-settings').hidden=!advanced;for(const id of ['simple','advanced']){$(id).classList.toggle('selected',(id==='advanced')===advanced);$(id).setAttribute('aria-pressed',String((id==='advanced')===advanced));}chrome.storage.local.set({bossUiAdvanced:advanced});}
function rows(items,parent){parent.replaceChildren();if(!items.length){node('p','还没有联系结果。',parent).className='empty';return;}for(const item of [...items].reverse()){
 const row=node('article',undefined,parent),head=node('div',undefined,row);head.className='row';const title=node('a',item.title||item.identity?.job_title||'岗位',head);title.className='title';title.href=item.url||item.identity?.job_url||'#';title.target='_blank';title.rel='noopener noreferrer';
 const label=node('span',({sent:'已发送',sending:'发送中',reading:'读JD中',paused:'已暂停',skipped:'已跳过',saved:'未联系',uncertain:'待核对',not_sent:'未发送',cancelled:'未执行'})[item.status]||'未发送',head);label.className=item.status==='sent'?'sent':['paused','uncertain','not_sent'].includes(item.status)?'paused':'muted';
 node('div',[item.company||item.identity?.company,item.hr||item.identity?.hr].filter(Boolean).join(' · '),row).className='meta';
 if(item.status!=='sent'&&item.message)node('p',item.message,row).className='muted';
 if(item.text){const d=node('details',undefined,row);node('summary',item.status==='sent'?'查看已发消息':'查看问询内容',d);node('p',item.text,d).className='message';}
}}
function render(state){current=state;$('version').textContent=state.version;$('footer-version').textContent=state.version;$('setup').hidden=state.paired;
 const run=state.assistant?.outreach,running=!!state.binding&&(run?.status==='running'||state.workflow_active||state.search?.run?.status==='running');
 $('bind').hidden=!!state.binding;$('bind').disabled=!state.paired||state.busy;$('bind').textContent=state.connecting?'连接中…':'连接Boss';
 $('disconnect').hidden=!state.binding;$('disconnect').disabled=false;
 $('connection').textContent=state.binding?'● Boss已连接':state.connecting?'正在连接Boss…':'○ Boss未连接';
 const reason=/重启|已暂停|连接未完成|账号|冻结|关闭|中断|掉线/.test(state.message||'')?state.message:'先连接当前Boss标签页，再开始查找';
 $('connection-detail').textContent=state.binding?(state.snapshot?.account?'账号：'+state.snapshot.account:'连接已就绪')+' · 关闭侧栏保持连接':state.connecting?'正在核对当前Boss账号':state.paired?reason:'先完成下方本机配对';
 $('start').disabled=!state.binding||running||state.busy;$('stop').hidden=!running;$('stop').disabled=false;$('search-only').disabled=$('start').disabled;
 const saved=run?.profile||state.search?.run?.profile;
 if(!loaded&&!dirty&&saved){$('keywords').value=saved.keywords.join('，');$('city').value=saved.city;$('remote').checked=saved.remote;$('part-time').checked=saved.part_time;$('education').value=saved.education;$('years').value=saved.experience_years;$('limit').value=run?.profile?saved.limit:20;loaded=true;}
 const filters=state.search?.filters||[],sig=JSON.stringify(filters);if(sig!==filterKey){filterKey=sig;const old=profile().filters;$('filters').replaceChildren();for(const group of filters){const l=node('label',group.label,$('filters')),s=node('select',undefined,l);s.dataset.key=group.key;node('option','不限',s).value='';for(const o of group.options.filter(o=>o.value!=='0'))node('option',o.label,s).value=o.label;s.value=old[group.key]??saved?.filters?.[group.key]??'';}}
 criteria();$('error').hidden=!state.ui_warning;if(state.ui_warning)$('error').textContent=state.ui_warning;
 const search=state.search?.run;
 const searchView=activeView==='search'||(!activeView&&search?.id&&(!run?.id||(search.started_at||0)>(run.started_at||0)&&search.id!==run.search_id));
 $('progress-bar').hidden=false;$('skipped').textContent='';$('skipped-details').hidden=true;
 if(!searchView&&run?.id){
  const live=run.status==='running';$('progress-title').textContent=live?'正在查找并问询':run.status==='done'?'问询完成':'问询已暂停';
  $('results-title').textContent=live?'本轮联系结果':'上次问询结果';
  $('progress-count').textContent=(run.sent||0)+' / '+run.target;$('progress-bar').max=run.target;$('progress-bar').value=run.sent||0;$('status').textContent=run.message;$('skipped').textContent=run.skipped?'跳过 '+run.skipped+' 位':'';
  const key=JSON.stringify(['outreach',run.id,run.updated_at]);if(key!==resultKey){resultKey=key;rows((run.items||[]).filter(i=>i.status!=='skipped'),$('results'));const skipped=(run.items||[]).filter(i=>i.status==='skipped');$('skipped-label').textContent='跳过的岗位（'+skipped.length+'）';rows(skipped,$('skipped-results'));}
  $('skipped-details').hidden=!(run.items||[]).some(i=>i.status==='skipped');
 }else if(search?.id){
  const items=Object.values(search.candidates||{}),live=['running','stopping'].includes(search.status);
  $('progress-title').textContent=live?'正在查找':search.status==='done'?'上次查找已完成':'上次查找已暂停';$('results-title').textContent=live?'本轮查找结果':'上次查找结果';
  $('progress-count').textContent=items.length+' 个岗位';$('progress-bar').hidden=!live;$('status').textContent=live?search.message:'找到 '+items.length+' 个岗位，未发送问询'+(search.status==='paused'?'。'+search.message:'');
  const key=JSON.stringify(['search',search.id,search.updated_at]);if(key!==resultKey){resultKey=key;rows(items.map(c=>({url:c.job.url,title:c.job.title,company:c.job.company,status:'saved'})),$('results'));}
 }else{$('progress-title').textContent='任务未开始';$('progress-count').textContent='';$('progress-bar').hidden=true;$('status').textContent=state.binding?'连接已就绪，可以开始查找':'连接Boss后可以开始查找';$('results-title').textContent='本轮结果';}
 const history=state.assistant?.inquiries?.batches||[],hk=JSON.stringify([run?.id,run?.source_runs,run?.source_batches,history.map(b=>[b.id,b.status])]);if(historyKey!==hk){historyKey=hk;const old=history.filter(b=>b.task_run!==run?.id&&!(run?.source_runs||[]).includes(b.task_run)&&!(run?.source_batches||[]).includes(b.id)).flatMap(b=>b.items.filter(i=>i.status==='sent'));rows(old,$('history-results'));}
}
async function rpc(action,args={}){const reply=await chrome.runtime.sendMessage({action,args});if(reply?.error)throw Error(reply.error);if(!reply?.result)throw Error('本机没有返回结果');render(reply.result);return reply.result;}
async function perform(action,args={}){const target=['bind','pair','stop'].includes(action)?$('connection-error'):$('error');try{target.hidden=true;return await rpc(action,args);}catch(e){target.hidden=false;target.textContent=e.message;}}
$('simple').onclick=()=>mode(false);$('advanced').onclick=()=>mode(true);
$('pair').onclick=()=>perform('pair',{code:$('code').value.trim()});$('bind').onclick=()=>perform('bind');$('disconnect').onclick=()=>perform('stop');$('stop').onclick=()=>perform('stop_task');
$('task-form').oninput=()=>{dirty=true;criteria();chrome.storage.local.set({bossUiDraft:{profile:profile(),question_focus:$('question-focus').value}});};
$('task-form').onsubmit=async e=>{e.preventDefault();if(!current?.binding)return;activeView='outreach';await perform('outreach_start',{profile:profile(),question_focus:$('question-focus').value.trim()});};
$('search-only').onclick=async()=>{if(!current?.binding)return;activeView='search';await perform('search_start',{...profile(),analyze:false});};
const port=chrome.runtime.connect({name:'boss-panel'});port.onMessage.addListener(render);port.onDisconnect.addListener(()=>{$('connection').textContent='○ 扩展后台连接中断';});
chrome.storage.local.get(['bossUiAdvanced','bossUiDraft']).then(v=>{mode(!!v.bossUiAdvanced);const p=v.bossUiDraft?.profile;if(p){dirty=true;$('keywords').value=p.keywords.join('，');$('city').value=p.city;$('remote').checked=p.remote;$('part-time').checked=p.part_time;$('education').value=p.education;$('years').value=p.experience_years;$('limit').value=p.limit;$('question-focus').value=v.bossUiDraft.question_focus||'';criteria();}});
rpc('state').then(()=>current?.paired?rpc('search_state').then(()=>rpc('assistant_state')):null).catch(e=>{$('error').hidden=false;$('error').textContent=e.message;});
