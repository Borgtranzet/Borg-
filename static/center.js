const $=s=>document.querySelector(s);let token="";
function note(t,e=false){$("#notice").textContent=t;$("#notice").classList.toggle("error",e)}
async function api(p,m="GET",b){const r=await fetch(p,{method:m,headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},...(b?{body:JSON.stringify(b)}:{})});const d=await r.json();if(!r.ok)throw Error(d.detail||"تعذر تنفيذ الطلب");return d}
async function load(){const [w,r]=await Promise.all([api("/api/center/wallet"),api("/api/center/receipts")]);$("#wallet").textContent=JSON.stringify(w,null,2);$("#receipts").textContent=JSON.stringify(r.receipts,null,2);$("#workspace").hidden=false}
$("#login").onsubmit=async e=>{e.preventDefault();try{const d=await api("/api/center/login","POST",Object.fromEntries(new FormData(e.currentTarget)));token=d.access_token;await load();note("تم الدخول إلى المركز")}catch(x){note(x.message,true)}};
$("#topup").onsubmit=async e=>{e.preventDefault();try{const f=Object.fromEntries(new FormData(e.currentTarget));const d=await api("/api/center/v2/topups","POST",{card_number:f.card_number,amount_syp:Number(f.amount_syp),idempotency_key:"CENTER-"+crypto.randomUUID()});note("تم الشحن. رقم الإيصال: "+d.receipt_number);await load()}catch(x){note(x.message,true)}};
$("#refresh").onclick=()=>load().catch(x=>note(x.message,true));
$("#logout").onclick=async()=>{try{await api("/api/center/logout","POST");token="";$("#workspace").hidden=true;note("تم تسجيل الخروج")}catch(x){note(x.message,true)}};
