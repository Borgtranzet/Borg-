const $=s=>document.querySelector(s);let token="";
function note(t,e=false){$("#notice").textContent=t;$("#notice").classList.toggle("error",e)}
async function api(p,m="GET",b){const r=await fetch(p,{method:m,headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})},...(b?{body:JSON.stringify(b)}:{})});const d=await r.json();if(!r.ok)throw Error(d.detail||"تعذر تنفيذ الطلب");return d}
async function load(){
 const [d,o]=await Promise.all([api("/api/driver/me"),api("/api/driver/options")]);
 const bs=$("#start select[name=bus_id]"),rs=$("#start select[name=route_id]");
 bs.replaceChildren(new Option("اختر الحافلة",""));o.buses.forEach(x=>bs.add(new Option(x.plate_number,x.id)));
 rs.replaceChildren(new Option("اختر الخط",""));o.routes.forEach(x=>rs.add(new Option(x.name+" ("+x.origin+" - "+x.destination+")",x.id)));
 const active=!!(d.current_shift&&d.current_shift.shift_id);
 $("#start").hidden=active;
 let end=$("#end-shift");if(end)end.remove();
 if(active){
   end=document.createElement("button");end.id="end-shift";end.type="button";end.textContent="إنهاء الوردية الحالية";
   end.onclick=async()=>{end.disabled=true;try{await api("/api/driver/shifts/"+d.current_shift.shift_id+"/end","POST");await load();note("تم إنهاء الوردية بنجاح")}catch(x){note(x.message,true);end.disabled=false}};
   $("#workspace").append(end);
 }else if(!o.assigned){note("لم تخصص الإدارة حافلة لهذا الحساب بعد",true)}
 $("#profile").textContent=JSON.stringify(d,null,2);$("#workspace").hidden=false;
}
$("#login").onsubmit=async e=>{e.preventDefault();try{const d=await api("/api/driver/login","POST",Object.fromEntries(new FormData(e.currentTarget)));token=d.access_token;await load();note("تم الدخول")}catch(x){note(x.message,true)}};
$("#start").onsubmit=async e=>{e.preventDefault();try{const f=new FormData(e.currentTarget);await api("/api/driver/shifts","POST",{bus_id:Number(f.get("bus_id")),route_id:Number(f.get("route_id")),location_consent:f.get("location_consent")==="true"});await load();note("تم بدء الوردية")}catch(x){note(x.message,true)}};
$("#refresh").onclick=()=>load().catch(x=>note(x.message,true));
$("#logout").onclick=async()=>{try{await api("/api/driver/logout","POST");token="";$("#workspace").hidden=true;note("تم تسجيل الخروج")}catch(x){note(x.message,true)}};
