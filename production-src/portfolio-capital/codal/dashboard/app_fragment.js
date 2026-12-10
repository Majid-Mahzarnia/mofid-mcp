// Codal metadata progress: independent, read-only, no trading inputs.
function codalProgressContent(slot,d){
 slot.replaceChildren();
 let p=panel(slot,t('پیشرفت جمع‌آوری اطلاعات کدال','Codal collection progress'),t('کنترل مرز زمانی اطلاعیه‌ها؛ نه پوشش تأییدشده صورت‌های مالی','Metadata boundary checks; not verified financial statement coverage')).c;
 let actions=add(p,'div',undefined,'actions');tag(actions,'NO_TRADE','amber');tag(actions,d.status||'UNAVAILABLE');
 if(['UNAVAILABLE','STALE','LOADING'].includes(d.status)||!Number.isInteger(d.queue_total)||d.queue_total<=0){
  empty(p,t('گزارش معتبر و تازه در دسترس نیست','Fresh validated progress is unavailable'));return;
 }
 meter(p,t('نمادهای دارای کنترل مرز زمانی','Boundary-checked symbols'),d.boundary_checked,d.queue_total);
 let g=add(p,'div',undefined,'atlas-grid');
 for(let [fa,en,k] of [['در انتظار','Pending','pending'],['در حال پردازش','Running','running'],['مسدود','Blocked','blocked'],['نیازمند بررسی بودجه','Budget review','budget_review'],['نسخه اطلاعیه','Disclosure versions','versions'],['درخواست ثبت‌شده موفق','Committed requests','requests_committed'],['درخواست متوقف','Stopped requests','requests_stopped'],['درخواست در حال اجرا','In-flight requests','requests_in_flight']])card(g,t(fa,en),d[k]);
 add(p,'p',t('آخرین انتشار آمار: ','Snapshot published: ')+d.generated_at,'muted');
 add(p,'p',t('آخرین اجرای Worker: ','Last worker run: ')+(d.last_run?.ended_at||d.last_run?.started_at||'—')+' · '+(d.last_run?.status||'—'),'muted');
 add(p,'p',t('نقشه هویت: ','Identity map: ')+d.identity_map_status+' · '+t('مرز ذخیره‌شده: ','Stored cutoff: ')+d.stored_cutoff,'muted');
 add(p,'p',t('تازگی گزارش به معنی سلامت Timer یا صحت مقادیر مالی نیست.','A fresh snapshot does not establish timer health or financial value verification.'),'muted');
}
async function pollCodalProgress(){
 const slot=document.querySelector('[data-codal-progress]');
 if(!slot||slot.dataset.busy==='1')return;
 const now=performance.now(),last=slot.dataset.lastPoll;
 if(last!==undefined&&now-Number(last)<30000)return;
 slot.dataset.lastPoll=String(now);slot.dataset.busy='1';
 try{const d=await api('codal-progress');if(slot.isConnected)codalProgressContent(slot,d)}
 catch(e){if(slot.isConnected)codalProgressContent(slot,{status:'UNAVAILABLE'})}
 finally{slot.dataset.busy='0'}
}
