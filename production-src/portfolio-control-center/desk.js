;(()=>{
'use strict';
let me=null;
async function api(path,body,isCurrent=()=>true){
 const opts={cache:'no-store',credentials:'same-origin',redirect:'error'};
 if(body!==undefined){
  opts.method='POST';opts.headers={'Content-Type':'application/json','X-CSRF':me?.csrf||''};opts.body=JSON.stringify(body);
 }
 const resp=await fetch('/api/'+path,opts);
 if(!resp.ok){
  if(isCurrent()&&(resp.status===401||resp.status===403)){me=null;gate();document.querySelector('#boot').textContent='نشست معتبر نیست. به پنل برگردید.'}
  throw Error('HTTP '+resp.status)
 }
 return resp.json()
}

const pages={options_exposure:'تمرکز بهای موقعیت اختیار',allocation:'توزیع ارزش گزارش‌شده',financial_trend:'روند سود بسته‌شده و افت',summary:'مرکز تصمیم',stock_research:'رتبه‌بندی پژوهشی سهام',decisions:'تصمیم یکپارچه پژوهشی',market:'بازار',unified:'نتایج موتور قبلی',sources:'وضعیت منابع',portfolio:'دارایی‌ها',options:'اختیار',options_market:'عمق بازار اختیار (تأییدنشده)',options_ui:'وضعیت دریافت اختیار',entries:'ورود',exits:'خروج',protection:'سیو سود',credit:'اعتبار',predictions:'عملکرد پیش‌بینی پژوهشی',learning:'یادگیری',history:'سوابق',similar:'مشابهات',news:'اخبار و ناظر',rates:'ارز و طلا',fundamental:'اثر بنیادی مشروط',sensitivity:'حساسیت',risk:'ریسک',anomalies:'ناهنجاری بازار',daily:'گزارش روز',positions:'موقعیت‌ها',fills:'اجراها',orders:'سفارش‌ها',unmatched:'مغایرت‌ها',operations:'پردازش',services:'سرویس و زمان‌بندی',sectors:'صنایع',timeline:'عملکرد تاریخی',alerts:'هشدارها',settings:'مدیریت جلسه'};
const names={run_id:"شناسه اجرا",work_unit:"واحد پردازش",performance_status:"وضعیت اندازه‌گیری",run_duration_seconds:"مدت اجرای پردازش (ثانیه)",current_elapsed_seconds:"زمان سپری‌شده (ثانیه)",last_process_success:"موفقیت آخرین پردازش",last_process_failure:"شکست آخرین پردازش",next_run_at:"اجرای بعدی تایمر",execution_evidence:"شواهد اجرای پردازش",health:'سلامت عملکرد',data_freshness:'تازگی گزارش',last_valid_data:'آخرین داده معتبر',last_success:'آخرین موفقیت',error_count:'تعداد خطا',progress_pct:'پوشش گزارش‌شده ٪',rate_per_second:'سرعت بر ثانیه',eta_seconds:'زمان باقی‌مانده (ثانیه)',rise:"اثر افزایش نرخ",fall:"اثر کاهش نرخ",basis:"مبنای تحلیل",confidence:"اعتبار شواهد",evidence:"مستند",affected_sectors:"صنایع مرتبط",operational_effect:"اثر عملیاتی",impact_basis:"مبنای اثر خبر",TARGET:"ابتدا هدف",STOP:"ابتدا حد زیان",AMBIGUOUS:"ترتیب نامشخص",NEITHER:"بدون برخورد",mode:"حالت پژوهش",n:"تعداد نتایج افق",target_rate_pct:"درصد هدف در افق",mae_irr:"میانگین خطای مطلق ریال",median20:'میانهٔ بازده ۲۰ جلسه',negative:'منفی',timer:'وضعیت تایمر',last_trigger:'آخرین فراخوان',next_run:'زمان بعدی',result:'نتیجه',restarts:'راه‌اندازی مجدد',started:'شروع',ended:'پایان',cumulative:'سود تجمیعی',drawdown_irr:'افت ریالی',core:'تحلیل قبلی',core_at:'زمان پردازش قبلی',legacy_status:'وضعیت جلسهٔ اصلی',legacy_budget:'بودجهٔ اصلی (تومان)',inventory_only:'فقط شناسایی‌شده',failed_gates:'موانع',samples:'نمونه',wins:'موفق',win_lower_bound:'کران پایین',mean_net_percent:'میانگین خالص ٪',fee_status:'مبنای کارمزد',bought:'هزینهٔ خرید امروز',id:'شناسه',symbol:'نماد',sector:'گروه',positive:'روز مثبت',red:'توالی منفی',rebound_n:'نمونه برگشت',rebound_pct:'برگشت ٪',market:'کل بازار',visible:'پس از فیلتر',contracts:'قرارداد',priced:'بررسی‌شده',missing:'ناقص',review:'قابل بررسی',blocked:'بلوکه / رد',quarantine:'قرنطینه',feed:'ورودی اختیار',market_at:'زمان خواندن و تحلیل دیتابیس',market_status:'تازگی مشاهده بازار',last_quote:'آخرین مشاهده تازه ثبت‌شده',alert_count:'هشدار',rates:'نرخ‌ها',news:'خبر',decision:'وضعیت',kind:'نوع',price:'قیمت',volume:'حجم',value:'ارزش',flow:'پول حقیقی',power:'قدرت خریدار',quantity:'تعداد',limit:'سقف قیمت',status:'وضعیت',target:'کف هدف',reason:'دلیل',asof:'زمان داده',cost:'بها با کارمزد',depth:'عمق',vwap:'میانگین وزنی',size:'اندازه',underlying:'پایه',expiry:'سررسید',deadline:'مهلت خروج',score:'امتیاز',net:'خالص فروش',realized:'سود قطعی',estimated:'سود احتمالی',bid:'خریدار',bid_qty:'حجم خریدار',return_pct:'بازده ٪',remaining:'مانده',buying_power:'قدرت خرید',withdrawable:'قابل برداشت',committed:'مصرف جلسه',stock_change:'تغییر سهام',gold_change:'تغییر طلا',combined:'جمع مقطع',engine:'موتور',processed:'پردازش',total:'کل',title:'عنوان',source:'منبع',published:'انتشار',unit:'واحد',last_day:'آخرین کندل',profit:'سود',entry:'ورود',exit:'خروج',warnings:'هشدار',scenarios:'سناریوها',sessions:'جلسه',drawdown:'افت ٪',realized_profit:'محقق‌شده',unrealized_profit:'باز',return_percent:'بازده ٪',cost_toman:'هزینه تومان',net_toman:'خالص تومان',profit_toman:'سود تومان',fee_irr:'کارمزد',spread:'شکاف',reserve:'ذخیره سقف',order:'سفارش',execution:'اجرا',time:'زمان',side:'سمت',state:'وضعیت',filled:'حجم اجرا',broker_quantity:'موجودی مفید',remaining_cost:'بهای مانده',strike:'اعمال',cash:'نقدی',physical:'فیزیکی',spot:'قیمت پایه',theory:'نظری',breakeven:'سربه‌سر ناخالص'};
const words={STOPPED:'متوقف',RUNNING:'در حال اجرا',COMPLETED:'اجرا تمام شد',FAILED:'ناموفق',DEGRADED:'اختلال',WAITING:'در انتظار',REPORTED_RATE_ONLY:'فقط نرخ گزارش‌شده',HEADLINE_ONLY:'فقط تیتر',TERMS_UNAVAILABLE:'مشخصات ناموجود',OPERATOR_ONLY:'اطلاعات دستی',STALE_REPLAY:'بازپخش قدیمی',REPLAY_ONLY:'فقط بازپخش',RESEARCH_ONLY:'فقط پژوهش',READ_ONLY:'فقط خواندنی',PAUSED:'متوقف',ABSENT:'تعریف‌نشده',NO_TRADE:'فقط تحلیل',UNAVAILABLE:'تأیید نشد',STALE_OR_UNAVAILABLE:'قدیمی یا ناموجود',FRESH:'تازه',STALE:'قدیمی',BLOCKED:'عدم تأیید',REVIEW_ONLY:'بررسی انسانی',REVIEW_PROFIT:'بررسی سیو سود',REVIEW_RISK:'بازبینی ریسک',HOLD:'نگهداری',REPLAY:'بازپخش',CONFLICT:'مغایرت',INSUFFICIENT_DATA:'داده ناکافی',STALE_OR_UNVERIFIED:'قدیمی یا تأییدنشده',NO_BUDGET:'بودجه نامشخص یا ناکافی',INVALID:'نامعتبر',UNVERIFIED:'تأیید نشد',LIMITED:'محدود',AVAILABLE:'موجود'};
Object.assign(words,{NOT_RECEIVED:'دریافت نشده',UI_EMPTY:'جدول مشاهده‌شده خالی؛ تأیید نشده',SOURCE_CONFIRMED_EMPTY:'خالیِ تأییدشده',UI_ROWS_UNVERIFIED:'ردیف دریافت شده؛ تأیید نشده',SCHEMA_UNKNOWN:'ساختار نامشخص',UI_CONFLICT:'تعارض داده',UNKNOWN:'نامشخص',DISABLED:'غیرفعال',FRESH_SNAPSHOT:'گزارش وضعیت تازه'});
Object.assign(names,{verified:'وضعیت تأیید اطلاعات',source_status:'وضعیت دریافت از منبع',execution_identity:'شناسه یکتای اجرا',contracts:'ردیف‌های شناسایی‌شده یا ناقص اختیار',health:'سلامت دریافت (تأیید نشده مگر با شاهد)'});
const create=(p,t,v,cl)=>{const a=document.createElement(t);if(v!=null)a.textContent=v;if(cl)a.className=cl;p.append(a);return a};
const button=(p,v,fn)=>{const b=create(p,'button',v);b.type='button';b.onclick=fn;return b};
const launch=button(document.querySelector('#shell .side-foot')||document.querySelector('#shell header'),'میز تحلیل',openDesk);
launch.id='desk-launch';launch.hidden=true;
const d=create(document.body,'dialog');d.id='atlas-desk';d.dir='rtl';d.setAttribute('aria-label','میز تحلیل اطلس');
d.dataset.skin=localStorage.getItem('desk-skin')==='dark'?'dark':'light';
const top=create(d,'div',null,'dt'),logo=create(top,'strong','ATLAS   /   میز تحلیل'),stamp=create(top,'small');
button(top,'روشن / تاریک',()=>{d.dataset.skin=d.dataset.skin==='dark'?'light':'dark';localStorage.setItem('desk-skin',d.dataset.skin)});
button(top,'بستن',()=>d.close());
const wrap=create(d,'div',null,'dw'),side=create(wrap,'div',null,'dn'),body=create(wrap,'div',null,'db');
const line=create(body,'div',null,'dt'),title=create(line,'h2'),state=create(line,'span'),start=button(line,'تنظیم جلسه',()=>go('settings'));
const note=create(body,'div',null,'note');note.setAttribute('role','status');
const util=create(body,'div',null,'dt'),search=create(util,'input');search.placeholder='نماد، شناسه یا گروه';search.setAttribute('aria-label',search.placeholder);
const prev=button(util,'قبلی',()=>{offset=Math.max(0,offset-40);refresh()}),counter=create(util,'small'),next=button(util,'بعدی',()=>{offset+=40;refresh()});
button(util,'تازه‌سازی',()=>refresh());
const panel=create(body,'div',null,'data-panel'),foot=create(body,'small','واحد مالی فقط در صورت تأیید منبع معتبر است • بازبینی قیمت و حجم پیش از تصمیم ضروری است • هیچ سفارشی ارسال نمی‌شود.');
let page='summary',offset=0,seq=0,current=null,key='',dir=1,debounce,prior='',controlPending=false;
const groups=[['مرکز فرمان',['summary','decisions','alerts']],['بازار',['market','stock_research','sectors','unified']],['پرتفوی',['portfolio','allocation','positions','fills','orders','unmatched']],['اختیار',['options','options_market','options_ui','options_exposure']],['ورود و خروج',['entries','exits','protection','credit']],['پژوهش',['predictions','learning','history','similar','timeline','financial_trend']],['اخبار و اقتصاد',['news','rates','fundamental','sensitivity']],['ریسک و گزارش',['risk','anomalies','daily']],['عملیات و تنظیمات',['operations','services','sources','settings']]];
side.setAttribute('role','navigation');side.setAttribute('aria-label','بخش‌های اطلس');
const tabs={};for(const [label,keys] of groups){const group=create(side,'div',null,'nav-group');create(group,'div',label,'nav-label');for(const k of keys)tabs[k]=button(group,pages[k],()=>go(k));}

function openDesk(){if(!me||me.role!=='admin')return;d.showModal();go('summary')}
d.onclose=()=>{seq++;current=null;panel.replaceChildren();search.value='';note.textContent=''};
function go(p){clearTimeout(debounce);page=p;offset=0;search.value='';key='';current=null;prior='';panel.replaceChildren();body.scrollTop=0;title.textContent=pages[p];for(const k in tabs)tabs[k].setAttribute('aria-pressed',String(k===p));util.hidden=['summary','settings'].includes(p);refresh()}
search.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>{offset=0;refresh()},280)};
function fmt(v){if(v==null)return '—';if(typeof v==='object')return JSON.stringify(v);if(typeof v==='boolean')return v?'بله':'خیر';if(typeof v==='number'||/^-?\d+(\.\d+)?$/.test(v)&&String(v).length<16)return (+v).toLocaleString('fa-IR',{maximumFractionDigits:5});if(/^\d{4}-\d\d-\d\dT/.test(v)&&Number.isFinite(Date.parse(v)))return new Date(v).toLocaleString('fa-IR',{timeZone:'Asia/Tehran'});return words[v]||String(v)}
function numeric(v){return (typeof v==='number'||typeof v==='string'&&v.trim()!=='')&&Number.isFinite(Number(v))}
const chartUnits={cumulative:'ریال',drawdown_irr:'ریال',profit:'ریال',realized:'ریال',estimated:'ریال',value:'واحد گزارش‌شده؛ تأیید نشده',realized_profit:'واحد گزارش‌شده؛ تأیید نشده',unrealized_profit:'واحد گزارش‌شده؛ تأیید نشده',flow:'ریال',mom20:'٪',median20:'٪',return_pct:'٪',return_percent:'٪',progress_pct:'٪',rsi:'شاخص',power:'نسبت',positive:'تعداد',negative:'تعداد',correlation:'ضریب همبستگی',drawdown:'٪',iv:'نسبت سالانه',hv:'نسبت سالانه',delta:'نسبت',theta:'واحد قیمت پایه در روز',spread:'واحد قیمت گزارش‌شده',bid_depth:'حجم گزارش‌شده',ask_depth:'حجم گزارش‌شده'};
function lineChart(rows,metric,label,provenance=''){
 const pts=rows.filter(r=>numeric(r[metric])).slice().sort((a,b)=>String(a.day).localeCompare(String(b.day)));
 if(pts.length<2)return;
 const chart=create(panel,'section',null,'viz');create(chart,'h3',label);create(chart,'small','نمونه‌های موجود در صفحه؛ فاصله افقی بر اساس ترتیب مشاهده، نه زمان واقعی');
 if(provenance)create(chart,'small',provenance);
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 640 180');svg.setAttribute('role','img');svg.setAttribute('aria-label',label);svg.classList.add('financial-line');chart.append(svg);
 const vals=pts.map(r=>Number(r[metric])),lo=Math.min(0,...vals),hi=Math.max(0,...vals),span=hi-lo||1;
 const points=vals.map((v,i)=>`${20+i*600/(vals.length-1)},${160-140*(v-lo)/span}`).join(' ');
 const path=document.createElementNS(ns,'polyline');path.setAttribute('points',points);path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','2');svg.append(path);
 create(chart,'small',pts[0].day+' — '+pts[pts.length-1].day+' | '+fmt(lo)+' … '+fmt(hi));
}
function visualizations(rows){
 if(page==='financial_trend'){lineChart(rows,'cumulative','سود تجمیعی معاملات بسته‌شده (ریال)');lineChart(rows,'drawdown_irr','افت از اوج سود تجمیعی (ریال؛ نه افت ارزش حساب)');}
 if(page==='allocation')for(const dim of ['asset','kind','sector']){
 const valid=rows.filter(r=>r.dimension===dim&&numeric(r.share_pct)&&Number(r.share_pct)>=0&&Number(r.share_pct)<=100);if(!valid.length)continue;
 const chart=create(panel,'section',null,'viz');create(chart,'h3',dim+' — سهم از ارزش گزارش‌شده');for(const r of valid){const cell=create(chart,'div',null,'scenario-row');create(cell,'span',r.symbol);const bar=create(cell,'progress');bar.max=100;bar.value=Number(r.share_pct);bar.setAttribute('aria-label',r.symbol+' '+fmt(r.share_pct)+'٪');create(cell,'strong',fmt(r.share_pct)+'٪');}}
 if(page==='options')for(const r of rows){const pts=Array.isArray(r.net_scenarios)?r.net_scenarios.filter(p=>['net_pnl_irr','spot_change','vol_change','days'].every(k=>numeric(p[k]))):[];if(!pts.length)continue;const chart=create(panel,'section',null,'viz');create(chart,'h3',(r.symbol||r.id)+' — سود و زیان نظری خالص موقعیت باز');create(chart,'small','کارمزد فروش معتبر امروز؛ نه قیمت قابل اجرا یا سود قطعی');for(const p of pts){const cell=create(chart,'div',null,'scenario-row');create(cell,'span','پایه '+fmt(p.spot_change*100)+'٪ | نوسان '+fmt(p.vol_change*100)+'٪ | روز '+fmt(p.days));create(cell,'strong',fmt(p.net_pnl_irr)+' ریال',Number(p.net_pnl_irr)<0?'minus':'plus');}}

 if(page==='market'||page==='sectors'){
  const metric=page==='market'?'mom20':'median20';const valid=rows.filter(r=>numeric(r[metric]));
  if(valid.length){const chart=create(panel,'section',null,'viz');create(chart,'h3','نقشه بازده ۲۰ جلسه — صفحه جاری');const grid=create(chart,'div',null,'heatmap');
   for(const r of valid){const n=Number(r[metric]);const b=button(grid,(r.symbol||r.sector||r.id||'—')+' | '+(n>0?'+':'')+fmt(n)+'٪',()=>{search.value=r.symbol||r.sector||r.id||'';offset=0;refresh()});b.className=n>0?'heat-positive':n<0?'heat-negative':'heat-neutral';}}
 }
 if(page==='rates')for(const r of rows){
  const pts=Array.isArray(r.history_points)?r.history_points.filter(p=>numeric(p.price)&&Number(p.price)>0&&/^\d{4}-\d{2}-\d{2}$/.test(p.day)):[];
  if(r.history_quality!=='SINGLE_SOURCE'||!['FRESH','REPORTED_RATE_ONLY'].includes(r.status)||!r.source||!r.unit||!r.asof||!Number.isFinite(Date.parse(r.asof))||pts.length<2)continue;
  const chart=create(panel,'section',null,'viz');create(chart,'h3',r.kind+' — '+r.unit);create(chart,'small',r.source+' | '+fmt(r.status)+' | نمونه روزانه، بدون درون‌یابی');
  lineChart(pts,'price',r.kind+' — روند نرخ ('+r.unit+')','منبع: '+r.source+' | زمان داده: '+fmt(r.asof));const max=Math.max(...pts.map(p=>Number(p.price)));const grid=create(chart,'div',null,'rate-history');
  for(const p of pts){const cell=create(grid,'div',null,'rate-point');create(cell,'small',p.day);const bar=create(cell,'progress');bar.max=max;bar.value=Number(p.price);bar.setAttribute('aria-label',p.day+' '+fmt(p.price));create(cell,'span',fmt(p.price));}
 }
 if(page==='options')for(const r of rows){
  const pts=Array.isArray(r.scenarios)?r.scenarios.filter(p=>numeric(p.premium)&&Number(p.premium)>=0&&numeric(p.spot_change)&&numeric(p.vol_change)&&numeric(p.days)):[];if(!pts.length)continue;
  const chart=create(panel,'section',null,'viz');create(chart,'h3',(r.symbol||r.id||'—')+' — سناریوی نظری قیمت اختیار');create(chart,'small','شبیه‌سازی، نه سود قطعی یا قیمت قابل اجرا');const max=Math.max(1,...pts.map(p=>Number(p.premium)));
  for(const p of pts){const label='پایه '+fmt(Number(p.spot_change)*100)+'٪ | نوسان '+fmt(Number(p.vol_change)*100)+'٪ | روز '+fmt(p.days);const cell=create(chart,'div',null,'scenario-row');create(cell,'span',label);const bar=create(cell,'progress');bar.max=max;bar.value=Number(p.premium);bar.setAttribute('aria-label',label+' '+fmt(p.premium));create(cell,'strong',fmt(p.premium));}
 }
}

const readinessNames={trades:'معاملات امروز اختیار',positions:'موقعیت‌های اختیار',depth:'عمق اختیار'};
const reasons={OPTION_SOURCE_UNVERIFIED:'دریافت کامل و هویت اجرا تأیید نشده است.',DEPTH_UNVERIFIED:'عمق معتبر برای تصمیم موجود نیست.',MARKET_GATE_PASSED:'شرط تازگی بازار برقرار است؛ فقط برای پژوهش.',MARKET_GATE_BLOCKED:'شرط تازگی یا پوشش بازار برقرار نیست.',PORTFOLIO_UNIT_UNVERIFIED:'واحد ارزش و اعتبار تصمیم تأیید نشده است.',DAILY_RECONCILIATION_REQUIRED:'تطبیق معتبر معاملات لازم است.',DAILY_REVIEW_ONLY:'فقط بررسی گزارش؛ مجوز معامله نیست.',UPSTREAM_ONLY:'اعتبار منبع مستقل تأیید نشده است.',NO_VALID_ROWS:'ردیف معتبر قابل نمایش نیست؛ علت منبع نامشخص است.',PUBLICATION_NOT_OBSERVATION:'زمان انتشار خبر، زمان مشاهده منبع نیست.',SESSION_STOPPED:'جلسه بسته است.',REVIEW_ONLY_NO_EXECUTION:'فقط بررسی انسانی؛ اجرای معامله مجاز نیست.',PREDICTION_DISABLED:'عمداً خاموش است.',NO_SECTION_VALIDITY_EVIDENCE:'شاهد کافی برای اعتبار این بخش موجود نیست.'};
function readinessView(items){
 if(!Array.isArray(items))return;
 const grid=create(panel,'section',null,'readiness-grid');grid.setAttribute('aria-label','آمادگی داده برای تصمیم');
 for(const r of items){const a=create(grid,'article',null,'dc readiness-card');create(a,'h3',readinessNames[r.key]||pages[r.key]||r.key);create(a,'strong',fmt(r.status),r.usable?'plus':'warn');create(a,'p',r.usable?'قابل استفاده در محدوده پژوهش':'برای تصمیم تأیید نشده');create(a,'small','آخرین مشاهده ثبت‌شده منبع: '+(r.observed_at?fmt(r.observed_at):'نامشخص'));create(a,'p',reasons[r.reason]||'علت نامشخص');const dt=create(a,'details');dt.dataset.evidence=r.key;create(dt,'summary','جزئیات فنی');create(dt,'pre',JSON.stringify(r.details,null,2));}
}

function draw(rows){
 const opened=new Set([...panel.querySelectorAll('details[data-evidence][open]')].map(x=>x.dataset.evidence));
 panel.replaceChildren();
 if(page==='summary'&&current?.validity?.workflow){
 const w=current.validity.workflow,g=create(panel,'section',null,'readiness-grid');
 const a=create(g,'article',null,'dc');create(a,'h3','سبد و موقعیت‌های من');create(a,'p','دارایی گزارش‌شده: '+fmt(w.portfolio.reported_assets)+' | موقعیت اختیار: '+fmt(w.portfolio.option_positions));create(a,'p','اجرا: '+fmt(w.portfolio.fills)+' | سفارش: '+fmt(w.portfolio.orders)+' | '+fmt(w.portfolio.status));for(const k of ['portfolio','positions','fills','orders'])button(a,pages[k],()=>go(k));
 const b=create(g,'article',null,'dc');create(b,'h3','فرصت‌های امروز');create(b,'p','وضعیت بازار: '+fmt(w.opportunities.market_status));create(b,'p','ردیف پژوهش سهام: '+fmt(w.opportunities.stock_research_rows)+' | پیش‌نویس ورود: '+fmt(w.opportunities.entry_rows));for(const k of ['stock_research','decisions','entries','exits'])button(b,pages[k],()=>go(k));
 const c=create(g,'article',null,'dc');create(c,'h3','موارد تأییدنشده');create(c,'p','بخش‌های نیازمند شواهد: '+fmt(w.blocked.length));for(const r of w.blocked.filter(r=>['market','portfolio','trades','positions','depth','entries'].includes(r.key)))create(c,'p',(readinessNames[r.key]||pages[r.key]||r.key)+' — '+(reasons[r.reason]||r.reason));
 }
 if(page==='summary'||page==='options'){readinessView(current?.validity?.[page==='summary'?'readiness':'option_readiness']);for(const x of panel.querySelectorAll('details[data-evidence]'))x.open=opened.has(x.dataset.evidence)}
 if(!rows.length){create(panel,'p',search.value?'نتیجه‌ای برای فیلتر فعلی نیست.':({news:'خبر معتبر قابل نمایش نیست؛ آخرین مشاهده نامشخص.',rates:'نرخ معتبر قابل نمایش نیست؛ آخرین مشاهده نامشخص.',daily:'گزارش معتبر قابل نمایش نیست؛ نبود معامله تأیید نشده.'}[page]||'دادهٔ قابل نمایش نیست؛ علت و آخرین مشاهده نامشخص.'),'empty');return}
 if(page==='summary'){
 const grid=create(panel,'div',null,'dg'),x=rows[0];
 for(const k of ['market','visible','contracts','review','blocked','quarantine','feed','alert_count','rates','news','market_status','market_at','last_quote','core','core_at','legacy_status','legacy_budget','inventory_only','buying_power','committed','remaining','credit_status']){
 const a=create(grid,'div',null,'dc');create(a,'small',names[k]||k);create(a,'strong',fmt(x[k]),['quarantine','blocked','alert_count','inventory_only'].includes(k)&&x[k]?'warn':'')}
 const actions=create(panel,'div',null,'dt');
 for(const k of ['entries','exits','unmatched','operations'])button(actions,pages[k]+' ←',()=>go(k));return}
 visualizations(rows);
 if(page==='predictions')rows=rows.map(({path_counts,...r})=>({...r,...(path_counts||{})}));
 const cols=Array.from(new Set(rows.flatMap(r=>Object.keys(r))));
 const a=[...rows];if(key)a.sort((x,y)=>dir*(!isNaN(parseFloat(x[key]))&&Number.isFinite(Number(x[key]))&&Number.isFinite(Number(y[key]))?Number(x[key])-Number(y[key]):String(x[key]??'').localeCompare(String(y[key]??''),'fa')));
 let metric=({timeline:'cumulative',sectors:'median20',history:'profit',market:'mom20',risk:'drawdown',portfolio:'value',positions:'realized',operations:'progress_pct',exits:'estimated',options:'iv',sensitivity:'correlation'})[page];
 const more={timeline:['cumulative','drawdown_irr','return_pct','profit'],market:['mom20','flow','power','rsi'],portfolio:['value','realized_profit','unrealized_profit','return_percent'],options:['iv','hv','delta','theta','spread','bid_depth','ask_depth'],sectors:['median20','positive','negative']};
 if(more[page]){
 const choices=more[page].filter(k=>rows.some(r=>numeric(r[k])));
 const saved=localStorage.getItem('desk-chart-'+page);
 metric=choices.includes(saved)?saved:choices[0];
 if(choices.length>1){
 const group=create(panel,'div',null,'dt');
 for(const k of choices){const b=button(group,names[k]||k,()=>{localStorage.setItem('desk-chart-'+page,k);draw(rows)});b.setAttribute('aria-pressed',String(k===metric))}
 }}
 if(metric){
 const vals=a.filter(x=>numeric(x[metric])&&(page!=='operations'||(!['STALE','UNKNOWN','UNAVAILABLE','FAILED','INTERRUPTED'].includes(x.status)&&Number(x[metric])>=0&&Number(x[metric])<=100))).slice(0,16);
 if(vals.length){const chart=create(panel,'div',null,'bars');create(chart,'small',(names[metric]||metric)+(chartUnits[metric]?' ('+chartUnits[metric]+')':'')+' — صفحه جاری');const high=page==='operations'?100:Math.max(...vals.map(x=>Math.abs(x[metric])),1);
 for(const x of vals){const b=button(chart,(x.symbol||x.engine||x.id||String(x.sector))+'  '+fmt(x[metric]),()=>{search.value=x.symbol||x.engine||x.id||String(x.sector);offset=0;refresh()});b.className=Number(x[metric])<0?'minus':'plus';const bar=create(b,'progress');bar.max=high;bar.value=Math.abs(x[metric]);bar.setAttribute('aria-label',b.textContent)}}}
 create(panel,'small','مرتب‌سازی ستون‌ها فقط روی نتایج صفحه جاری اعمال می‌شود.');
 const box=create(panel,'div',null,'dx'),t=create(box,'table'),tr=create(create(t,'thead'),'tr');box.setAttribute('tabindex','0');box.setAttribute('aria-label',pages[page]);t.setAttribute('aria-label',pages[page]);
 for(const k of cols){const th=create(tr,'th');th.setAttribute('scope','col');th.setAttribute('aria-sort',key===k?(dir===1?'ascending':'descending'):'none');button(th,((page==='sectors'&&k==='sessions'?'تعداد نماد':names[k]||k))+(key===k?(dir===1?' ↑':' ↓'):''),()=>{dir=key===k?-dir:1;key=k;draw(rows)})}
 const tb=create(t,'tbody');for(const r of a){const row=create(tb,'tr');for(const k of cols){
 const v=r[k],c=create(row,'td');c.dir='auto';if(v&&typeof v==='object'){const dt=create(c,'details');create(dt,'summary','جزئیات');create(dt,'pre',JSON.stringify(v,null,2))}else c.textContent=(page==='operations'&&['eta_seconds','rate_per_second'].includes(k)&&v==null)?'نامشخص':fmt(v);
 if(['realized','profit','estimated','unrealized_profit','return_pct','return_percent','flow','profit_toman'].includes(k)&&Number(v))c.className=Number(v)>0?'plus':'minus'}}
}
function settings(s){
 panel.replaceChildren();const f=create(panel,'form',null,'ds');
 function input(k,v,type='number',choices){const l=create(f,'label',v);const a=create(l,choices?'select':'input');a.name=k;
 if(choices)for(const [id,n] of Object.entries(choices)){const o=create(a,'option',n);o.value=id}
 else {a.type=type;if(type==='number')a.step='any'}
 if(type==='checkbox')a.checked=!!s[k];else a.value=s[k]??s.filters[k]??'';return a}
 const budget=input('budget','سقف اختصاصی جلسه (تومان)');budget.min=1;budget.required=true;budget.step=1;
 input('market','بازار','',{all:'همه',stock:'سهام',gold:'طلا',options:'اختیار'});
 input('risk','ریسک','',{low:'کم',medium:'متوسط',high:'زیاد'});
 for(const [k,v] of Object.entries({rsi:'حداقل RSI',macd:'حداقل MACD',power:'حداقل قدرت خریدار',flow:'حداقل ورود پول (ریال)'}))input(k,v);
 const concentrationFields=['underlying_pct','expiry_pct'].map((k,i)=>{const a=input(k,i?'سقف تمرکز سررسید (%)':'سقف تمرکز دارایی پایه (%)');a.min=0.01;a.max=100;a.value=(s.active?s.concentration:s.saved_concentration)?.[k]??'';return a});
 const alertsBox=input('alerts','هشدار در همین میز','checkbox');
 create(f,'button',s.active?'ذخیره تغییرات':'شروع جلسه','primary').type='submit';
 f.onsubmit=e=>{e.preventDefault();const obj=Object.fromEntries(new FormData(f)),filters={};for(const k of ['rsi','macd','power','flow'])if(obj[k]!=='')filters[k]=Number(obj[k]);const values=concentrationFields.map(a=>a.value);if(values.some(v=>v==='')&&!values.every(v=>v==='')){note.textContent='هر دو سقف را وارد کنید یا هر دو را خالی بگذارید.';return}const concentration=values.every(v=>v==='')?null:{underlying_pct:Number(values[0]),expiry_pct:Number(values[1])};send({concentration,action:s.active?'update':'start',budget:Number(obj.budget),market:obj.market,risk:obj.risk,alerts:alertsBox.checked,filters,rev:s.rev})};
 const tools=create(panel,'div',null,'dt');
 if(s.active){button(tools,'توقف هشدارها',()=>send({action:'mute',rev:s.rev}));button(tools,'بسه برای امروز',()=>send({action:'stop',rev:s.rev})).className='minus'}
 button(tools,s.mcp?'قطع دسترسی MCP':'اجازهٔ فقط خواندن MCP',()=>send({action:'permit',mcp:!s.mcp,rev:s.rev}));
 if(s.mcp)button(tools,s.mcp_control?'قطع کنترل MCP':'اجازهٔ کنترل جلسه به MCP',()=>send({action:'permit',mcp:true,mcp_control:!s.mcp_control,rev:s.rev}));
 create(panel,'p','این جلسه مخصوص میز تحلیل است. فیلترهای خالی غیرفعال‌اند. پایان جلسه، مجوز MCP و بودجه را پاک می‌کند. منابع عمومی مستقل باقی می‌مانند.')
}
async function send(b){if(controlPending)return;controlPending=true;++seq;clearTimeout(debounce);panel.replaceChildren();current=null;prior='';try{await api('atlas-desk',b);controlPending=false;go('settings')}catch{note.textContent='تغییر پذیرفته نشد. وضعیت جلسه را دوباره بخوانید.'}finally{controlPending=false}}
async function refresh(){
 if(!d.open||controlPending)return;const id=++seq;const requestedPage=page;if(!current)note.textContent='در حال خواندن…';panel.setAttribute('aria-busy','true');
 try{
 const data=await api('atlas-desk?'+new URLSearchParams({section:page==='settings'?'summary':page,q:search.value,offset,limit:40}),undefined,()=>id===seq&&d.open&&page===requestedPage);
 if(id!==seq||!d.open||page!==requestedPage)return;
 if(data.section&&data.section!==(page==='settings'?'summary':page))throw Error('section mismatch');
 current=data;const s=data.session;
 state.textContent=s.active?'جلسه فعال • '+fmt(s.budget)+' تومان':'جلسه بسته';stamp.textContent=fmt(data.generated_at);
 note.textContent=(['PAUSED','INVALID'].includes(data.validity.legacy_status)?'توقف جلسهٔ اصلی فعال است. ':'')+'اختیار • '+fmt(data.validity.feed)+'   |   تازگی مشاهده بازار • '+fmt(data.validity.market_status)+'   |   هشدار جلسه • '+fmt(data.validity.alert_count);
 counter.textContent=fmt(offset+(data.total?1:0))+' – '+fmt(offset+data.rows.length)+' / '+fmt(data.total);
 prev.disabled=!offset;next.disabled=offset+data.rows.length>=data.total;
 if(page==='settings')settings(s);else{const sign=JSON.stringify([data.rows,data.validity?.readiness,data.validity?.option_readiness,data.validity?.workflow]);if(sign!==prior){const scroll=panel.querySelector('.dx')?.scrollLeft||0;const vertical=body.scrollTop;const focused=document.activeElement&&document.activeElement===panel.querySelector('.dx');draw(data.rows);const box=panel.querySelector('.dx');if(box){box.scrollLeft=scroll;if(focused)box.focus({preventScroll:true})}body.scrollTop=vertical;prior=sign}}
 }catch{if(id===seq){note.textContent='دریافت اطلاعات ناموفق بود. دسترسی یا وضعیت موتور را بررسی کنید.';prior='';panel.replaceChildren();create(panel,'p','دریافت داده ناموفق بود. دوباره تازه‌سازی کنید.','empty')}}finally{if(id===seq)panel.setAttribute('aria-busy','false')}
}
function gate(){launch.hidden=!me||me.role!=='admin'||document.querySelector('#shell').hidden;if(launch.hidden&&d.open)d.close()}
async function boot(){
 try{
  me=await api('me');if(me.role!=='admin')throw Error('role');
  document.querySelector('#boot').textContent='نشست مدیر فعال است.';gate();openDesk()
 }catch{document.querySelector('#boot').textContent='ورود مدیر از پنل اصلی لازم است.'}
}
gate();boot();setInterval(gate,1000);setInterval(()=>{if(d.open&&!document.hidden&&page!=='settings'&&current)refresh()},12000)
})();
