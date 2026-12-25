const $=s=>document.querySelector(s);let token="";
function notice(t,e=false){$("#notice").textContent=t;$("#notice").classList.toggle("error",e)}
async function api(path,method="GET",body){const r=await fetch(path,{method,headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},...(body?{body:JSON.stringify(body)}:{})});const d=await r.json();if(!r.ok)throw Error(d.detail||"تعذر تنفيذ الطلب");return d}
function field(label,value){const box=document.createElement("div");box.className="data-item";const title=document.createElement("small");title.textContent=label;const content=document.createElement("strong");content.textContent=value===null||value===undefined?"غير متاح":String(value);box.append(title,content);return box}
async function load(){
 const p=await api("/api/passenger/me"),host=$("#profile-data");host.replaceChildren();
 host.append(field("اسم المستخدم",p.passenger.username),field("رقم البطاقة",p.card.card_number),field("اسم حامل البطاقة",p.card.holder_name),field("إصدار المحفظة",p.wallet.version),field("الرصيد بالليرة الجديدة",p.wallet.balance_syp),field("حالة المحفظة",p.wallet.status));
 const t=await api("/api/passenger/transactions"),table=document.createElement("table"),head=document.createElement("tr");
 ["رقم الحركة","النوع","المبلغ","الرصيد بعد الحركة","المرجع","التاريخ"].forEach(x=>{const th=document.createElement("th");th.textContent=x;head.append(th)});table.append(head);
 t.transactions.forEach(x=>{const tr=document.createElement("tr");[x.id,x.kind,x.amount_syp,x.balance_after_syp,x.reference,x.created_at].forEach(v=>{const td=document.createElement("td");td.textContent=v??"—";tr.append(td)});table.append(tr)});
 if(!t.transactions.length){const empty=document.createElement("p");empty.textContent="لا توجد حركات مسجلة بعد.";$("#transactions").replaceChildren(empty)}else $("#transactions").replaceChildren(table);
 $("#profile").hidden=false;
}
$("#login").addEventListener("submit",async e=>{e.preventDefault();try{const d=await api("/api/passenger/login","POST",Object.fromEntries(new FormData(e.currentTarget)));token=d.access_token;await load();notice("تم تسجيل الدخول")}catch(x){notice(x.message,true)}});
$("#refresh").onclick=()=>load().catch(x=>notice(x.message,true));
$("#logout").onclick=async()=>{try{await api("/api/passenger/logout","POST");token="";$("#profile").hidden=true;notice("تم تسجيل الخروج")}catch(x){notice(x.message,true)}};
