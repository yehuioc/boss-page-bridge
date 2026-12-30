// Loaded only by the local service. The extension popup keeps its native API.
if(!globalThis.chrome?.runtime?.sendMessage){
 const uiToken=document.querySelector('meta[name="boss-ui-token"]').content;
 const listeners=new Set();
 async function sendMessage(value){
  const response=await fetch('/workbench/action',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Boss-UI-Token':uiToken},body:JSON.stringify(value),signal:AbortSignal.timeout(10000)});
  const reply=await response.json();if(!response.ok)return {error:reply.error||'本机操作失败'};return {result:reply};
 }
 const local={async get(keys){const value={};for(const k of typeof keys==='string'?[keys]:keys){try{value[k]=JSON.parse(localStorage.getItem('bossWebUi:'+k));}catch{}}return value;},async set(value){for(const[k,v]of Object.entries(value))localStorage.setItem('bossWebUi:'+k,JSON.stringify(v));}};
 globalThis.chrome={storage:{local},runtime:{sendMessage,connect:()=>({onMessage:{addListener:f=>listeners.add(f)},onDisconnect:{addListener:()=>{}}})}};
 setInterval(async()=>{try{const reply=await sendMessage({action:'state',args:{}});if(reply.result)for(const f of listeners)f(reply.result);}catch{}},2000);
}
