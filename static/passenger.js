const $=s=>document.querySelector(s);let token="";
function notice(t,e=false){$("#notice").textContent=t;$("#notice").classList.toggle("error",e)}
async function api(path,method="GET",body){const r=await fetch(path,{method,headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},...(body?{body:JSON.stringify(body)}:{})});const d=await r.json();if(!r.ok)throw Error(d.detail||"تعذر تنفيذ الطلب");return d}
async function load(){const p=await api("/api/passenger/me");$("#profile-data").textContent=JSON.stringify(p,null,2);const t=await api("/api/passenger/transactions");$("#transactions").textContent=JSON.stringify(t.transactions,null,2);$("#profile").hidden=false}
$("#login").addEventListener("submit",async e=>{e.preventDefault();try{const d=await api("/api/passenger/login","POST",Object.fromEntries(new FormData(e.currentTarget)));token=d.access_token;await load();notice("تم تسجيل الدخول")}catch(x){notice(x.message,true)}});
$("#refresh").onclick=()=>load().catch(x=>notice(x.message,true));
$("#logout").onclick=async()=>{try{await api("/api/passenger/logout","POST");token="";$("#profile").hidden=true;notice("تم تسجيل الخروج")}catch(x){notice(x.message,true)}};
