const $=s=>document.querySelector(s);let token="";
function note(t,e=false){$("#notice").textContent=t;$("#notice").classList.toggle("error",e)}
async function api(p,m="GET",b){const r=await fetch(p,{method:m,headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},...(b?{body:JSON.stringify(b)}:{})});const d=await r.json();if(!r.ok)throw Error(d.detail||"تعذر تنفيذ الطلب");return d}
async function load(){const d=await api("/api/driver/me");$("#profile").textContent=JSON.stringify(d,null,2);$("#workspace").hidden=false}
$("#login").onsubmit=async e=>{e.preventDefault();try{const d=await api("/api/driver/login","POST",Object.fromEntries(new FormData(e.currentTarget)));token=d.access_token;await load();note("تم الدخول")}catch(x){note(x.message,true)}};
$("#start").onsubmit=async e=>{e.preventDefault();try{const f=new FormData(e.currentTarget);await api("/api/driver/shifts","POST",{bus_id:Number(f.get("bus_id")),route_id:Number(f.get("route_id")),location_consent:f.get("location_consent")==="true"});await load();note("تم بدء الوردية")}catch(x){note(x.message,true)}};
$("#refresh").onclick=()=>load().catch(x=>note(x.message,true));
$("#logout").onclick=async()=>{try{await api("/api/driver/logout","POST");token="";$("#workspace").hidden=true;note("تم تسجيل الخروج")}catch(x){note(x.message,true)}};
