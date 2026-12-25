'use strict';

async function monthlyPage(root){
 const periods=await api('monthly-index');
 if(!periods.length){
  empty(root,t('گزارش هنوز تولید نشده','No report yet'));
  return;
 }

 const p=panel(root,
  t('مدیریت مالی ماهانه','Monthly financial management'),
  t('تمام مبالغ به تومان؛ ارقام تخمینی قطعی نیستند',
    'All amounts in toman; estimates are not confirmed')).c;

 p.classList.add('atlas-financial-v21');

 const stage=x=>({
  PREVIEW:t('پیش‌نمایش','Preview'),
  PRELIMINARY:t('گزارش اولیه','Preliminary'),
  CLOSED_PENDING_VERIFICATION:t('در انتظار تایید نهایی','Pending verification'),
  FINAL:t('نهایی','Final'),
  PARTIAL:t('اطلاعات ناقص','Partial')
 }[x]||x||'—');

 const months=[
  'فروردین','اردیبهشت','خرداد','تیر',
  'مرداد','شهریور','مهر','آبان',
  'آذر','دی','بهمن','اسفند'
 ];

 const periodName=x=>{
  let [y,m]=String(x).split(/[-/]/);
  return lang==='fa'&&months[Number(m)-1]
   ?months[Number(m)-1]+' '+y:x;
 };

 const val=x=>typeof x?.toman==='number'?x.toman:null;

 const money=x=>typeof x==='number'&&Number.isFinite(x)
  ?Math.round(x).toLocaleString(v4Locale())
  :'—';

 const date=x=>{
  if(!x)return '—';
  let d=new Date(x);
  if(!Number.isFinite(d.getTime()))return x;
  return d.toLocaleString(
   lang==='fa'?'fa-IR-u-ca-persian':'en-GB',
   {timeZone:'Asia/Tehran'}
  );
 };

 let toolbar=add(p,'div',undefined,'af-toolbar');
 let sel=add(toolbar,'select');

 for(let x of periods){
  let o=add(sel,'option',periodName(x.period)+' | '+stage(x.stage));
  o.value=x.period;
 }

 if(periods.some(x=>x.period===monthlySelected))
  sel.value=monthlySelected;

 
 let yearSel=add(toolbar,'select');
 let monthSel=add(toolbar,'select');

 sel.hidden=true;
 sel.style.display='none';

 const years=[...new Set(
  periods.map(x=>x.period.split('-')[0])
 )].sort().reverse();

 for(let y of years){
  let o=add(yearSel,'option',y);
  o.value=y;
 }

 yearSel.value=sel.value.split('-')[0];

 function updateMonths(preferred){
  monthSel.replaceChildren();

  let available=periods.filter(
   x=>x.period.startsWith(yearSel.value+'-')
  );

  for(let x of available){
   let o=add(monthSel,'option',
    periodName(x.period)+' | '+stage(x.stage));
   o.value=x.period;
  }

  if(available.some(x=>x.period===preferred))
   monthSel.value=preferred;

  sel.value=monthSel.value;
 }

 updateMonths(sel.value);

 yearSel.onchange=()=>{
  updateMonths('');
  draw().catch(e=>notice(e.message,'danger'));
 };

 monthSel.onchange=()=>{
  sel.value=monthSel.value;
  draw().catch(e=>notice(e.message,'danger'));
 };

 let refresh=add(toolbar,'button',
  t('بازخوانی گزارش','Reload report'));

 let targetButton=add(toolbar,'button',
  t('تنظیم هدف نقدینگی','Set cash target'));

 targetButton.onclick=()=>{
  let old=localStorage.getItem(
   'atlas.financial.cashTarget'
  )||'2000000000';

  let input=window.prompt(
   t('هدف نقدینگی به تومان','Cash target in toman'),
   old
  );

  if(input===null)return;

  input=input.replace(/[۰-۹]/g,
   c=>String('۰۱۲۳۴۵۶۷۸۹'.indexOf(c)))
   .replace(/[٠-٩]/g,
   c=>String('٠١٢٣٤٥٦٧٨٩'.indexOf(c)))
   .replace(/[,،٬\s]/g,'');

  let value=Number(input);

  if(!Number.isSafeInteger(value)||value<=0){
   notice(t('مبلغ نامعتبر','Invalid amount'),'danger');
   return;
  }

  localStorage.setItem(
   'atlas.financial.cashTarget',String(value)
  );

  draw().catch(e=>notice(e.message,'danger'));
 };

 let body=add(p,'div');

 function section(title){
  let sec=add(body,'section',undefined,'af-section');
  add(sec,'h3',title);
  return add(sec,'div',undefined,'af-grid');
 }

 function metric(g,label,x,kind='money',sub=''){
  let c=add(g,'div',undefined,'af-card');
  add(c,'small',label);

  let value=kind==='money'||kind==='signed'?money(x):
   kind==='pct'&&typeof x==='number'?x.toFixed(2)+'%':
   x??'—';

  let strong=add(c,'strong',String(value));

  if(kind==='signed'||kind==='pct'){
   if(typeof x==='number')
    strong.classList.add(x<0?'af-negative':x>0?'af-positive':'af-neutral');
  }

  if(sub)add(c,'small',sub);
  return c;
 }

 let seq=0;

 async function draw(){
  const request=++seq;
  const key=sel.value;
  monthlySelected=key;

  const r=await api('monthly-report?period='+encodeURIComponent(key));

  if(request!==seq||sel.value!==key)return;

  body.replaceChildren();

  const f=r.final_profit_summary||{};
  const h=r.hami_final_analysis||{};
  const v=r.validation||{};

  const cash=val(r.observed_closing_cash);
  const portfolio=val(r.closing_portfolio?.market_value);
  const opening=val(r.observed_opening_cash);
  const savedTarget=Number(
     localStorage.getItem('atlas.financial.cashTarget')
    );
    const target=Number.isFinite(savedTarget)&&savedTarget>0
     ?savedTarget:2000000000;
  const total=cash!==null&&portfolio!==null?cash+portfolio:null;
  const distance=cash!==null?cash-target:null;

  let status=add(body,'div',undefined,'af-status');

  add(status,'strong',periodName(key)+' | '+stage(r.archive_stage));
  add(status,'span',stage(r.status));
  add(status,'small',t('زمان گزارش: ','Report time: ')+date(r.generated_at));

  let g=section(t('سرمایه و نقدینگی','Capital and cash'));

  metric(g,t('مجموع دارایی مشاهده‌شده','Observed total assets'),
   total,'money',
   t('نقد و پرتفوی؛ ممکن است هم‌زمان نباشند',
     'Cash and portfolio may have different timestamps'));

  metric(g,t('نقدینگی ابتدای دوره','Opening cash'),opening);
  metric(g,t('آخرین نقدینگی مشاهده‌شده','Latest observed cash'),cash);
  metric(g,t('ارزش پرتفوی','Portfolio value'),portfolio);
  metric(g,t('هدف نقدینگی حامی','Hami cash target'),target);

  metric(g,t('فاصله از هدف نقدینگی','Cash target difference'),
   distance,'signed');

  if(cash!==null){
   let targetBox=add(body,'div',undefined,'af-target');

   add(targetBox,'strong',
    t('پوشش هدف نقدینگی: ','Cash target coverage: ')+
    (cash/target*100).toFixed(2)+'%');

   let m=add(targetBox,'meter');
   m.min=0;
   m.max=target;
   m.value=Math.max(0,Math.min(cash,target));
  }

  g=section(t('عملکرد و سودآوری','Profit and performance'));

  metric(g,t('سود کل تخمینی','Scenario total profit'),
   val(f.combined_profit_scenario),'signed');

  metric(g,t('بازده تخمینی','Scenario return'),
   f.combined_return_scenario_percent,'pct');

  metric(g,t('سود قطعی ماه','Confirmed monthly profit'),
   val(f.confirmed_monthly_profit),'signed');

  metric(g,t('بازده قطعی ماه','Confirmed monthly return'),
   f.confirmed_monthly_return_percent,'pct');

  metric(g,t('سود تحقق‌یافته تخمینی','Estimated realized profit'),
   val(f.estimated_realized_profit),'signed');

  metric(g,t('سود تحقق‌نیافته پرتفوی','Portfolio unrealized profit'),
   val(f.closing_unrealized_profit),'signed');

  g=section(t('صندوق حامی','Hami fund'));

  metric(g,t('سود تخمینی کل ماه','Estimated monthly Hami'),
   val(h.calibrated_full_month_estimate),'signed');

  metric(g,t('سود ثبت‌شده ماه','Posted Hami profit'),
   val(h.observed_credit_for_month),'signed');

  metric(g,t('نرخ سالانه برآوردی','Estimated annual rate'),
   h.historical_rate_calibration?.annual_rate_percent,'pct',
   t('نرخ قراردادی تایید نشده','Contractual rate not verified'));

  g=section(t('خرید و فروش','Trading activity'));

  for(let [a,b,x] of [
   ['مجموع خرید','Total purchases',r.buy_total],
   ['مجموع فروش','Total sales',r.sell_total],
   ['خالص سرمایه‌گذاری','Net investment',r.net_investment],
   ['خرید سهام','Equity purchases',r.equity_buy],
   ['فروش سهام','Equity sales',r.equity_sell],
   ['خرید طلا','Gold purchases',r.gold_buy],
   ['فروش طلا','Gold sales',r.gold_sell],
   ['کارمزد ضمنی خرید','Implied buy fees',r.implied_buy_fees],
   ['کارمزد ضمنی فروش','Implied sell fees',r.implied_sell_fees]
  ])metric(g,t(a,b),val(x));

  metric(g,t('تعداد خرید','Buy count'),r.buy_count,'count');
  metric(g,t('تعداد فروش','Sell count'),r.sell_count,'count');

  g=section(t('گردش حساب و اعتبارسنجی','Cash movements and validation'));

  metric(g,t('واریز','Deposits'),val(r.deposits_observed));
  metric(g,t('برداشت','Withdrawals'),val(r.withdrawals_observed));
  metric(g,t('سود نقدی','Dividends'),val(r.dividend_credits_observed));
  metric(g,t('اختلاف تطبیق نقد','Cash reconciliation difference'),
   val(r.cash_reconciliation_difference));

  metric(g,t('تطبیق زنجیره نقد','Cash chain'),
   v.balance_chain_verified===true?t('تایید شده','Verified'):
   v.balance_chain_verified===false?t('تایید نشده','Not verified'):'—',
   'text');

  metric(g,t('کامل بودن تاریخچه','History completeness'),
   v.history_complete===true?t('کامل','Complete'):
   v.history_complete===false?t('ناقص','Incomplete'):'—','text');

  add(body,'p',
   t('زمان ارزش‌گذاری پرتفوی: ','Portfolio valuation: ')+
   date(r.closing_portfolio?.snapshot_time),'muted');

  add(body,'h3',t('تفکیک معاملات نمادها','Transactions by symbol'));

  table(body,r.symbols||[],[
   [t('نماد','Symbol'),x=>x.symbol],
   [t('خرید','Buy'),x=>money(val(x.buy_total)),'num'],
   [t('فروش','Sell'),x=>money(val(x.sell_total)),'num'],
   [t('خالص','Net'),x=>money(val(x.net_investment)),'num']
  ]);

  add(body,'h3',t('اجزای سود و زیان','Profit components'));

  let chart=add(body,'div',undefined,'af-chart');

  let components=[
   [t('سود حامی تخمینی','Estimated Hami'),val(h.calibrated_full_month_estimate)],
   [t('سود تحقق‌یافته تخمینی','Estimated realized'),val(f.estimated_realized_profit)],
   [t('سود تحقق‌نیافته پرتفوی','Portfolio unrealized'),val(f.closing_unrealized_profit)]
  ];

  function bars(parent,items){
   let max=Math.max(1,...items.map(x=>Math.abs(x[1]||0)));

   for(let [label,x] of items){
    let row=add(parent,'div',undefined,'af-bar-row');
    add(row,'span',label);
    let meter=add(row,'meter',undefined,x<0?'af-loss-meter':'af-gain-meter');
    meter.min=0;
    meter.max=max;
    meter.value=Math.abs(x||0);
    add(row,'strong',money(x),x<0?'af-negative':'af-positive');
   }
  }

  bars(chart,components);

  add(body,'h3',t('مقایسه ماهانه','Monthly comparison'));

  table(body,periods,[
   [t('ماه','Period'),x=>periodName(x.period)],
   [t('وضعیت','Stage'),x=>stage(x.stage)],
   [t('سود قطعی','Confirmed'),x=>money(val(x.profit)),'num'],
   [t('سود تخمینی','Scenario'),x=>money(val(x.scenario)),'num'],
   [t('بازده تخمینی','Scenario return'),x=>x.return_percent,'pct']
  ]);

  add(body,'h3',t('روند سود ماهانه','Monthly profit trend'));

  bars(add(body,'div',undefined,'af-chart'),
   periods.map(x=>[periodName(x.period),val(x.scenario)]));


  let annual=section(
   t('عملکرد تجمعی سال انتخاب‌شده',
     'Selected year cumulative performance')
  );

  const selectedYear=key.split('-')[0];

  const yearRows=periods.filter(
   x=>x.period.startsWith(selectedYear+'-')
  );

  function sumKnown(rows,field){
   let known=rows.map(x=>val(x[field]))
    .filter(x=>typeof x==='number');

   return {
    value:known.length
     ?known.reduce((a,b)=>a+b,0):null,
    count:known.length
   };
  }

  const posted=sumKnown(yearRows,'hami_posted');
  const confirmed=sumKnown(yearRows,'profit');
  const scenarios=sumKnown(yearRows,'scenario');

  metric(annual,
   t('مجموع سود ثبت‌شده حامی',
     'Total posted Hami'),
   posted.value,'signed',
   t('تعداد ماه دارای اطلاعات: ',
     'Months with data: ')+posted.count);

  metric(annual,
   t('مجموع سود قطعی ماه‌های موجود',
     'Sum of confirmed available months'),
   confirmed.value,'signed',
   t('تعداد ماه تاییدشده: ',
     'Confirmed months: ')+confirmed.count);

  metric(annual,
   t('مجموع سناریوهای ماهانه موجود',
     'Sum of available monthly scenarios'),
   scenarios.value,'signed',
   t('تعداد ماه دارای سناریو: ',
     'Scenario months: ')+scenarios.count);

  add(body,'p',
   t('مجموع سناریوها معادل بازده قطعی سالانه نیست.',
     'Scenario sums are not confirmed annual returns.'),
   'muted');

  add(body,'h3',
   t('تاریخچه سود حامی','Hami profit history'));

  table(body,yearRows,[
   [t('ماه','Period'),x=>periodName(x.period)],
   [t('سود ثبت‌شده','Posted'),
    x=>money(val(x.hami_posted)),'num'],
   [t('برآورد','Estimate'),
    x=>money(val(x.hami_estimate)),'num'],
   [t('وضعیت','Status'),
    x=>val(x.hami_posted)!==null
     ?t('ثبت شده','Posted')
     :t('فاقد ثبت تاییدشده','Not verified')]
  ]);

  bars(add(body,'div',undefined,'af-chart'),
   yearRows.filter(x=>val(x.hami_posted)!==null)
    .slice().reverse()
    .map(x=>[periodName(x.period),val(x.hami_posted)]));

  let timing=section(
   t('زمان‌بندی و اعتبار اطلاعات',
     'Schedule and data validity')
  );

  metric(timing,
   t('آخرین به‌روزرسانی آرشیو','Last archive update'),
   date(r.archive_updated_at),'text');

  metric(timing,
   t('اجرای مورد انتظار بعدی','Next expected run'),
   date(r.schedule?.next_expected_run),'text');

  metric(timing,
   t('دوره اجرای خودکار','Refresh interval'),
   t('هر ساعت','Hourly'),'text');

  metric(timing,
   t('روز گزارش اولیه','Preliminary report day'),
   29,'count');

  metric(timing,
   t('وضعیت ثبت سود حامی','Hami posting status'),
   val(h.observed_credit_for_month)!==null
    ?t('ثبت شده','Posted')
    :t('در انتظار ثبت','Pending posting'),
   'text');

  metric(timing,
   t('نوع گزارش','Report type'),
   r.archive_metadata?.historical_reconstruction
    ?t('بازسازی تاریخی','Historical reconstruction')
    :t('گزارش جاری','Current report'),
   'text');

  add(body,'p',
   t('علامت — یعنی اطلاعات موجود یا تاییدشده نیست.',
     'A dash means data is unavailable or unverified.'),
   'muted');

  output(body,r);

 }

 sel.onchange=()=>draw().catch(e=>notice(e.message,'danger'));
 refresh.onclick=()=>draw().catch(e=>notice(e.message,'danger'));

 await draw();
}

let monthlySelected='';

const $=id=>document.getElementById(id);let me=null,view='overview',data=null,seq=0,searchOffset=0,refreshTimer,lang=localStorage.getItem('cc-lang')||'fa';
const pages={monthly_financial:['گزارش مالی ماهانه','Monthly financial report'],capital_safety:['حفاظت سرمایه','Capital protection'],capital_established:['فرصت‌های باسابقه','Established opportunities'],capital_emerging:['فرصت‌های نوظهور','Emerging opportunities'],capital_liquidity:['نقدشوندگی و ورود','Liquidity & entry'],capital_validation:['اعتبارسنجی سود ماهانه','Monthly validation'],overview:['داشبورد','Overview'],market:['بازار و اسکنر','Market & scanner'],search:['جستجوی بازار','Market explorer'],portfolio:['پرتفوی خصوصی','Private portfolio'],research:['تحلیل تاریخی','Historical research'],fundamental:['تحلیل بنیادی','Fundamentals'],statistical_ranking:['رتبه‌بندی آماری','Statistical ranking'],quality:['کیفیت و اعتبارسنجی','Quality & validation'],universe:['پوشش بازار','Universe coverage'],diagnostics:['خطاهای اسکن','Scanner diagnostics'],services:['زیرساخت و سرویس‌ها','Infrastructure'],mcp_tools:['ابزارهای MCP','MCP tools'],auth:['ورود به مفید','Mofid login'],settings:['تنظیمات','Settings'],users:['کاربران','Users'],audit:['Audit Log','Audit log'],errors:['خطا و عیب‌یابی','Troubleshooting'],account:['حساب کاربری','My account']};
const t=(fa,en)=>lang==='fa'?fa:en; const label=k=>pages[k]?.[lang==='fa'?0:1]||k;
function el(tag,txt,cls){let n=document.createElement(tag);if(txt!==undefined)n.textContent=String(txt);if(cls)n.className=cls;return n}
function add(p,tag,txt,cls){let n=el(tag,txt,cls);p.append(n);return n}
function notice(text,kind='info'){let n=add($('notices'),'div',text,`notice ${kind}`);setTimeout(()=>n.remove(),10000)}
async function api(path,body){let o={credentials:'same-origin',cache:'no-store'};if(body!==undefined)o={...o,method:'POST',headers:{'Content-Type':'application/json','X-CSRF':me?.csrf||''},body:JSON.stringify(body)};let r=await fetch('/api/'+path,o);let d;try{d=await r.json()}catch{throw Error(`HTTP ${r.status}`)}if(!r.ok)throw Error(`${d.error||r.status}${d.request_id?' · ID '+d.request_id:''}`);return d}
function fmt(v){return typeof v==='number'?v.toLocaleString(v4Locale(),{maximumFractionDigits:2}):v??'—'}
function card(p,k,v,sub){let c=add(p,'div',undefined,'card');add(c,'small',k);add(c,'strong',fmt(v));if(sub)add(c,'p',sub,'muted');return c}
function meter(p,k,value,total){if(!Number.isFinite(value)||!Number.isFinite(total)||total<=0)return;let r=add(p,'div',undefined,'card');add(r,'small',k);add(r,'strong',`${fmt(value)} / ${fmt(total)}`);let m=add(r,'meter');m.max=total;m.value=Math.min(total,Math.max(0,value));add(r,'small',fmt(value/total*100)+'%')}
function tree(p,obj,depth=0){if(obj===null||typeof obj!=='object'){add(p,'span',fmt(obj));return}for(let [k,v] of Object.entries(obj)){if(v!==null&&typeof v==='object'){let d=add(p,'details');add(d,'summary',k+(Array.isArray(v)?` (${v.length})`:''));if(depth<7)tree(d,v,depth+1);else add(d,'pre',JSON.stringify(v,null,2))}else{let r=add(p,'div',undefined,'row');add(r,'span',k,'muted');add(r,'span',fmt(v))}}}
function field(f,name,type='text',placeholder=name,min=0){let l=add(f,'label',placeholder);let i=add(l,'input');i.name=name;i.type=type;i.required=true;i.autocomplete=type==='password'?'new-password':'off';if(min)i.minLength=min;return i}
function select(f,name,values){let l=add(f,'label',name);let s=add(l,'select');s.name=name;for(let v of values){let o=add(s,'option',v);o.value=v}return s}
function button(p,text,fn,cls){let b=add(p,'button',text,cls);b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){notice(e.message,'danger')}finally{b.disabled=false}};return b}
function reauth(){return new Promise(resolve=>{let d=el('dialog'),f=add(d,'form'),p=field(f,'password','password',t('رمز فعلی پنل','Current panel password'));p.autocomplete='current-password';add(f,'button',t('تأیید','Confirm'));button(f,t('انصراف','Cancel'),()=>finish(null));function finish(v){d.close();d.remove();resolve(v)}d.oncancel=e=>{e.preventDefault();finish(null)};f.onsubmit=e=>{e.preventDefault();finish(p.value)};document.body.append(d);d.showModal();p.focus()})}
function setupMFA(seed){if(!seed)return;let d=el('dialog'),f=add(d,'form');add(f,'h3','Authenticator enrollment');add(f,'p',t('کلید یک‌بار نمایش داده می‌شود. آن را به شکل امن به کاربر بدهید.','This key is shown once. Provide it securely to the user.'));add(f,'code',seed);let b=add(f,'button',t('بستن','Close'));f.onsubmit=e=>{e.preventDefault();d.close();d.remove()};document.body.append(d);d.showModal()}
async function perform(path,body){let password=await reauth();if(!password)return null;let r=await api(path,{...body,password});notice(r.status||t('عملیات انجام شد','Operation completed'),r.ok===false?'danger':'info');if(r.mfa_setup_secret)setupMFA(r.mfa_setup_secret);return r}
function action(root,text,action){button(root,text,async()=>{if(!confirm(text+'?'))return;await perform('browser',{action});await render()})}
function navigate(v){document.body.classList.remove('menu-open');view=v;nav();render()}
function allowed(k){if(['services'].includes(k))return ['admin','operator'].includes(me.role);if(['auth','users','audit','errors','portfolio','monthly_financial','mcp_tools','settings'].includes(k))return me.role==='admin';return true}

// ATLAS EYE COMFORT V3

const comfortGroups = [
 ['overview','داشبورد','Dashboard',
  ['overview']],
 ['portfolio','پرتفوی','Portfolio',
  ['portfolio','account']],
 ['market','بازار','Market',
  ['market','search','universe','fundamental']],
 ['opportunities','فرصت‌ها','Opportunities',
  ['capital_safety','capital_established',
   'capital_emerging','capital_liquidity',
   'statistical_ranking','research','capital_validation']],
 ['finance','امور مالی','Finance',
  ['monthly_financial']],
 ['system','مدیریت سیستم','System',
  ['services','quality','diagnostics','mcp_tools',
   'auth','errors','audit','settings','users']]
];

let comfortGroup = 'overview';

function comfortApply(){
 let size = Number(localStorage.getItem('atlas-font-size') || 17);
 document.documentElement.dataset.comfortSize =
 [17,19,21].includes(size) ? String(size) : '17';
}


// ATLAS UI V4

function displaySettings(){

 let d=el('dialog',undefined,'v4-settings');
 let f=add(d,'form');

 add(f,'h2',t('تنظیمات نمایش','Display settings'));

 let themeLabel=add(f,'label',t('رنگ‌بندی','Appearance'));
 let themeSelect=add(themeLabel,'select');

 for(let [k,v] of [
  ['dark',t('تیره ملایم','Soft dark')],
  ['gray',t('خاکستری متوسط','Medium gray')],
  ['light',t('روشن ملایم','Soft light')]
 ]){
  let o=add(themeSelect,'option',v);
  o.value=k;
 }

 themeSelect.value=
  localStorage.getItem('atlas-v4-theme')||
  (document.body.classList.contains('light')?'light':'dark');

 let sizeLabel=add(f,'label',t('اندازه نوشته','Text size'));
 let sizeSelect=add(sizeLabel,'select');

 for(let size of [16,17,19,21]){
  let o=add(sizeSelect,'option',String(size)+' px');
  o.value=String(size);
 }

 sizeSelect.value=localStorage.getItem('atlas-font-size')||'17';

 let digitLabel=add(f,'label',t('نمایش اعداد','Number format'));
 let digits=add(digitLabel,'select');

 for(let [k,v] of [
  ['en',t('انگلیسی - 123','English - 123')],
  ['fa',t('فارسی - ۱۲۳','Persian - ۱۲۳')]
 ]){
  let o=add(digits,'option',v);
  o.value=k;
 }

 digits.value=localStorage.getItem('atlas-v4-digits')||'en';

 function apply(){
  localStorage.setItem('atlas-v4-theme',themeSelect.value);
  localStorage.setItem('atlas-font-size',sizeSelect.value);
  localStorage.setItem('atlas-v4-digits',digits.value);
  v4Appearance();
 }

 themeSelect.onchange=apply;
 sizeSelect.onchange=apply;
 digits.onchange=apply;

 let save=add(f,'button',t('ذخیره و بستن','Save and close'),'primary');
 save.type='submit';

 f.onsubmit=e=>{
  e.preventDefault();
  apply();
  d.close();
  if(me)render();
 };

 d.onclose=()=>d.remove();

 document.body.append(d);
 d.showModal();
}

function v4Appearance(){
 let theme=localStorage.getItem('atlas-v4-theme')||
  (localStorage.getItem('cc-theme')==='light'?'light':'dark');

 if(!['dark','gray','light'].includes(theme))theme='dark';

 document.body.classList.toggle('light',theme==='light');
 document.body.dataset.atlasTheme=theme;

 let size=Number(localStorage.getItem('atlas-font-size')||17);

 document.documentElement.dataset.comfortSize=
  [16,17,19,21].includes(size)?String(size):'17';
}

function v4Locale(){
 return localStorage.getItem('atlas-v4-digits')==='fa'
  ?'fa-IR':'en-US';
}

function nav(){
 let n=$('nav');
 n.replaceChildren();

 let current=comfortGroups.find(g=>g[3].includes(view));
 if(current)comfortGroup=current[0];

 let main=add(n,'div',undefined,'v4-main-nav');if(me.role==='admin'){let b=add(main,'button','Intelligence');b.classList.toggle('active',view==='intelligence');b.onclick=()=>navigate('intelligence');}
 let sub=add(n,'div',undefined,'v4-sub-nav');

 for(let [key,fa,en,keys] of comfortGroups){

  let visible=keys.filter(allowed);
  if(!visible.length)continue;

  let b=add(main,'button',t(fa,en));
  b.type='button';
  b.classList.toggle('active',comfortGroup===key);

  b.onclick=()=>{
   comfortGroup=key;
   navigate(visible[0]);
  };

  if(comfortGroup===key&&visible.length>1){
   for(let k of visible){
    let a=add(sub,'button',label(k));
    a.type='button';
    a.dataset.view=k;
    a.classList.toggle('active',view===k);
    a.onclick=()=>navigate(k);
   }
  }
 }

 sub.hidden=!sub.childElementCount;

 $('theme').textContent=t('نمایش','Display');
 $('theme').title=t('تنظیمات نمایش','Display settings');
}


v4Appearance();


function progress(p,m){let g=add(p,'div',undefined,'grid');card(g,t('نمادها','Symbols'),m.universe_symbols);meter(g,t('تاریخچه آماده','History ready'),m.history_ready??m.universe_with_history,m.universe_symbols);meter(g,t('تحلیل استاندارد','Standard analysis'),m.standard_analyzed??m.universe_standard_analyzed,m.universe_symbols);meter(g,t('داده بنیادی معتبر','Valid financial data'),m.financial_valid,m.universe_symbols);card(g,t('کندل ذخیره شده','Stored candles'),m.stored_adjusted_candles??m.stored_daily_candles);if(m.universe_processed!==undefined)meter(g,t('نمادهای پردازش شده','Processed symbols'),m.universe_processed,m.universe_symbols)}
function output(p,d){let b=add(p,'details');add(b,'summary',t('تمام جزئیات و داده‌های منبع','All source details'));tree(b,d)}
function formAction(p,title,fields,path,prepare,after){let f=add(p,'form');add(f,'h3',title);for(let args of fields)field(f,...args);add(f,'button',t('ذخیره / اجرا','Save / run'));f.onsubmit=async e=>{e.preventDefault();let b=f.querySelector('button');b.disabled=true;try{let d=Object.fromEntries(new FormData(f));let r=await perform(path,prepare?prepare(d):d);if(r){f.reset();if(after)await after(r)}}catch(e){notice(e.message,'danger')}finally{b.disabled=false}};return f}
// Atlas: all charts are built from real snapshot/adjusted-candle records.
const svgNS='http://www.w3.org/2000/svg';
function svg(tag,attrs={},parent){const n=document.createElementNS(svgNS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(parent)parent.append(n);return n}
const iconPaths={overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',market:'M3 19V5 M3 19h18 M6 15l4-5 4 3 6-7',search:'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6',portfolio:'M3 7h18v13H3z M7 7V4h10v3 M3 12h18 M10 12v3h4v-3',research:'M4 20V4h16v16z M8 16v-4 M12 16V8 M16 16v-6',fundamental:'M3 20h18 M5 17V9 M10 17V5 M15 17V11 M20 17V7',statistical_ranking:'M4 20V10h5v10 M10 20V4h5v16 M16 20v-7h5v7',quality:'M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z M8 12l3 3 5-6',universe:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M3 12h18 M12 3c5 5 5 13 0 18 M12 3c-5 5-5 13 0 18',diagnostics:'M3 12h4l3-7 4 14 3-7h4',services:'M3 4h18v7H3z M3 13h18v7H3z M6 7.5h2 M6 16.5h2',mcp_tools:'M4 9h6V3h4v6h6v6h-6v6h-4v-6H4z',auth:'M8 11V7a4 4 0 0 1 8 0v4 M5 11h14v10H5z M12 15v2',settings:'M4 7h16 M4 17h16 M9 4v6 M15 14v6',users:'M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M2 21v-3a7 7 0 0 1 14 0v3 M17 4a3 3 0 0 1 0 6 M18 14a5 5 0 0 1 4 5v2',audit:'M5 3h14v18H5z M8 8h8 M8 12h8 M8 16h6',errors:'M12 3l10 18H2z M12 9v5 M12 17v.2',account:'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M4 21v-2a8 8 0 0 1 16 0v2'};
function icon(k,p){const s=svg('svg',{viewBox:'0 0 24 24',class:'nav-icon','aria-hidden':'true'},p);svg('path',{d:iconPaths[k]||iconPaths.overview},s);return s}
function panel(p,title,subtitle,span=12){const c=add(p,'section',undefined,'panel span-'+span),h=add(c,'div',undefined,'panel-title'),z=add(h,'div');add(z,'h2',title);if(subtitle)add(z,'p',subtitle);return {c,h,tools:add(h,'div',undefined,'tools')}}
function empty(p,msg){return add(p,'div',msg,'empty')}
const num=v=>typeof v==='number'&&Number.isFinite(v);const pct=v=>num(v)?(v>0?'+':'')+fmt(v)+'%':'—';
function tag(p,v,kind=''){let n=add(p,'span',v,'tag '+kind);return n}
function kpi(p,k,v,sub,i){let c=add(p,'div',undefined,'card kpi span-3'),r=add(c,'div',undefined,'kpi-top');add(r,'small',k);icon(i,r);let n=add(c,'div',fmt(v),'big');if(sub)add(c,'div',sub,'kpi-caption');return n}
function coverage(p,k,v,total,color=''){let z=add(p,'div',undefined,'coverage-row'),r=add(z,'div',undefined,'coverage-label');add(r,'span',k);let valid=num(v)&&num(total)&&total>0;add(r,'small',valid?`${fmt(v)} / ${fmt(total)} · ${fmt(100*v/total)}%`:'—');let track=add(z,'div',undefined,'track'),fill=add(track,'div',undefined,'fill '+color);fill.style.width=valid?`${Math.max(0,Math.min(100,v/total*100))}%`:'0%';return fill}
function coverageContent(p,m={}){p.replaceChildren();let g=add(p,'div',undefined,'coverage-list');let total=m.universe_symbols;coverage(g,t('تاریخچه آماده (۶۰ کندل)','History ready (60+ candles)'),m.history_ready,total);coverage(g,t('تحلیل استاندارد','Standard analysis'),m.standard_analyzed,total,'teal');coverage(g,t('داده بنیادی معتبر','Valid financial cache'),m.financial_valid,total,'amber');coverage(g,t('داده بنیادی تازه','Fresh financial cache'),m.financial_fresh,total,'teal')}
function donut(p,values){const rows=values.filter(x=>num(x[1])&&x[1]>0);const total=rows.reduce((s,x)=>s+x[1],0);if(!total){empty(p,t('داده کافی نیست','No data available'));return}let wrap=add(p,'div',undefined,'donut-wrap'),s=svg('svg',{viewBox:'0 0 150 150',role:'img','aria-label':'Distribution chart'},wrap),c=75,r=56,C=2*Math.PI*r;let colors=['#8294ff','#34d4b0','#efb568','#e779a1','#6b9ddd','#a98ced','#6bc2da','#a9b5c5'];svg('circle',{cx:c,cy:c,r,fill:'none',stroke:'var(--line)','stroke-width':19},s);let offset=0,leg=add(wrap,'div',undefined,'donut-legend');rows.forEach(([name,v],i)=>{const portion=v/total*C,color=colors[i%colors.length];let a=svg('circle',{cx:c,cy:c,r,fill:'none',stroke:color,'stroke-width':19,'stroke-dasharray':`${Math.max(0,portion-2)} ${C}`,'stroke-dashoffset':-offset,transform:'rotate(-90 75 75)'},s);svg('title',{},a).textContent=`${name}: ${fmt(v)}`;offset+=portion;let l=add(leg,'div',undefined,'legend-row'),sw=add(l,'span',undefined,'legend-swatch');sw.style.background=color;add(l,'span',name);add(l,'span',fmt(v/total*100)+'%')});svg('text',{x:c,y:c-2,'text-anchor':'middle',fill:'var(--text)','font-size':19,'font-weight':700},s).textContent=fmt(total);svg('text',{x:c,y:c+16,'text-anchor':'middle',class:'chart-label'},s).textContent=t('مجموع','TOTAL')}
function table(p,rows,cols){if(!rows.length){empty(p,t('داده‌ای موجود نیست','No records'));return}let wrap=add(p,'div',undefined,'data-table-wrap'),tb=add(wrap,'table',undefined,'data-table'),head=add(add(tb,'thead'),'tr');for(let c of cols)add(head,'th',c[0]);let body=add(tb,'tbody');for(let row of rows){let tr=add(body,'tr');for(let [label,get,kind] of cols){let td=add(tr,'td',undefined,kind==='num'?'num':undefined),v=get(row);if(v instanceof Node)td.append(v);else{td.textContent=fmt(v);if(kind==='pct'&&num(v)){td.textContent=pct(v);td.classList.add(v<0?'down':'up')}}}}return wrap}
function symbolLink(row){const b=el('button',row.symbol||row.key||row.isin,'link-btn');b.type='button';b.onclick=()=>openSymbol(row.key||row.isin);return b}
let selectedKey=null,selectedName=null,activeChart=null,scannerRunning=false,liveBusy=false,pollBusy=false,chartSerial=0;
function candleChart(p,rows,mode='candles',ma=true){p.replaceChildren();if(!Array.isArray(rows)||!rows.length){empty(p,t('تاریخچه تعدیل‌شده موجود نیست','No adjusted price history'));return}const W=760,H=310,L=10,R=90,T=15,Bottom=37,volumeH=55,priceH=H-Bottom-volumeH-T-12,plotW=W-L-R;const valid=rows.filter(v=>Array.isArray(v)&&v.length===6&&v.every(num));if(!valid.length){empty(p,t('کندل معتبر موجود نیست','No valid candles'));return}rows=valid;let n=rows.length,lo=Math.min(...rows.map(r=>r[3])),hi=Math.max(...rows.map(r=>r[2])),pad=(hi-lo)*.08||Math.max(1,hi*.015),min=lo-pad,max=hi+pad,vol=Math.max(1,...rows.map(r=>r[5]));let x=i=>L+(i+.5)*plotW/n,y=v=>T+(max-v)/(max-min)*priceH,step=plotW/n;let wrap=add(p,'div',undefined,'plot'),s=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Adjusted daily candlestick chart'},wrap);let bg=svg('g',{},s);for(let i=0;i<5;i++){let val=min+(max-min)*i/4,yy=y(val);svg('line',{x1:L,x2:W-R,y1:yy,y2:yy,class:'chart-grid'},bg);svg('text',{x:W-R+7,y:yy+3,class:'chart-label'},bg).textContent=fmt(val)}let vb=T+priceH+volumeH+10;svg('line',{x1:L,x2:W-R,y1:vb,y2:vb,stroke:'var(--line)'},s);let defs=svg('defs',{},s),grad=svg('linearGradient',{id:'priceGradient',x1:'0',x2:'0',y1:'0',y2:'1'},defs);svg('stop',{offset:'0%','stop-color':'#8798ff','stop-opacity':.27},grad);svg('stop',{offset:'100%','stop-color':'#8798ff','stop-opacity':0},grad);if(mode==='line'){let d=rows.map((r,i)=>(i?'L':'M')+x(i)+' '+y(r[4])).join(' ');svg('path',{d:d+` L${x(n-1)} ${y(min)} L${x(0)} ${y(min)}Z`,fill:'url(#priceGradient)'},s);svg('path',{d,stroke:'#8798ff','stroke-width':2,fill:'none'},s)}else rows.forEach((r,i)=>{let color=r[4]>=r[1]?'#34cbaa':'#f46987',cx=x(i);svg('line',{x1:cx,x2:cx,y1:y(r[2]),y2:y(r[3]),stroke:color,'stroke-width':Math.max(.7,Math.min(1.5,step*.2))},s);svg('rect',{x:cx-Math.max(.5,step*.31),y:Math.min(y(r[1]),y(r[4])),width:Math.max(1,step*.62),height:Math.max(1.1,Math.abs(y(r[1])-y(r[4]))),fill:color,rx:.5,class:'candle'},s)});rows.forEach((r,i)=>{let v=r[5]/vol*volumeH;svg('rect',{x:x(i)-Math.max(.5,step*.31),y:vb-v,width:Math.max(1,step*.62),height:Math.max(0,v),fill:r[4]>=r[1]?'#34cbaa':'#f46987',opacity:.43},s)});if(ma&&n>=20){let sum=0,d='';for(let i=0;i<n;i++){sum+=rows[i][4];if(i>=20)sum-=rows[i-20][4];if(i>=19)d+=(i===19?'M':'L')+x(i)+' '+y(sum/20)+' '}svg('path',{d,fill:'none',stroke:'#e9b65a','stroke-width':1.5,opacity:.9},s)}let date=ts=>new Date(ts*1000).toLocaleDateString(lang==='fa'?'fa-IR':'en-GB',{timeZone:'Asia/Tehran',month:'short',day:'numeric'});for(let i of [...new Set([0,Math.floor((n-1)/3),Math.floor((n-1)*2/3),n-1])])svg('text',{x:x(i),y:H-11,'text-anchor':i===0?'start':i===n-1?'end':'middle',class:'chart-label'},s).textContent=date(rows[i][0]);svg('text',{x:W-R+7,y:vb-6,class:'chart-label'},s).textContent='VOL';let cross=svg('line',{x1:0,x2:0,y1:T,y2:vb,stroke:'var(--chart-text)','stroke-dasharray':'4 4',visibility:'hidden'},s);let crossY=svg('line',{x1:L,x2:W-R,y1:0,y2:0,stroke:'var(--chart-text)','stroke-dasharray':'4 4',visibility:'hidden'},s),dot=svg('circle',{cx:0,cy:0,r:3,fill:'var(--accent)',visibility:'hidden'},s);let tip=add(wrap,'div',undefined,'chart-tooltip');tip.hidden=true;let layer=svg('rect',{x:L,y:T,width:plotW,height:vb-T,fill:'transparent',tabindex:'0','aria-label':'Explore historical candles'},s);function inspect(i){let r=rows[i];for(let z of [cross,crossY,dot])z.setAttribute('visibility','visible');cross.setAttribute('x1',x(i));cross.setAttribute('x2',x(i));crossY.setAttribute('y1',y(r[4]));crossY.setAttribute('y2',y(r[4]));dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(r[4]));tip.textContent=`${date(r[0])} · O ${fmt(r[1])} · H ${fmt(r[2])} · L ${fmt(r[3])} · C ${fmt(r[4])} · V ${fmt(r[5])}`;tip.style.top='0';tip.style.left=i>n/2?'0':'auto';tip.style.right=i>n/2?'auto':'0';tip.hidden=false}let index=n-1;layer.addEventListener('pointermove',e=>{let b=s.getBoundingClientRect();index=Math.max(0,Math.min(n-1,Math.floor(((e.clientX-b.left)/b.width*W-L)/step)));inspect(index)});layer.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();index=Math.max(0,Math.min(n-1,index+(e.key==='ArrowRight'?1:-1)));inspect(index)}});layer.addEventListener('focus',()=>inspect(index));for(let event of ['pointerleave','blur'])layer.addEventListener(event,()=>{for(let z of [cross,crossY,dot])z.setAttribute('visibility','hidden');tip.hidden=true});}
function chartPanel(p,key,name,span=12){let {c,h,tools}=panel(p,name||t('نمودار قیمت','Price history'),t('کندل روزانه تعدیل‌شده · ریال · داده ذخیره شده','Adjusted daily candles · IRR · stored data'),span),bar=add(tools,'div',undefined,'chart-toolbar');let summary=add(c,'div',undefined,'chart-summary'),plot=add(c,'div');let range=120,mode='candles',ma=true,rows=[],current=0;let buttons=[];const ranges=[30,90,120,240,500];for(let limit of ranges){let b=button(bar,limit===500?'MAX 500':String(limit),async()=>{range=limit;await load()});buttons.push([limit,b])}let toggle=button(bar,t('خطی','Line'),()=>{mode=mode==='candles'?'line':'candles';toggle.textContent=mode==='candles'?t('خطی','Line'):t('کندل','Candle');candleChart(plot,rows,mode,ma)});let m=button(bar,'MA20',()=>{ma=!ma;m.classList.toggle('active',ma);candleChart(plot,rows,mode,ma)});m.classList.add('active');async function load(){let serial=++current;buttons.forEach(([v,b])=>b.classList.toggle('active',v===range));plot.setAttribute('aria-busy','true');if(!rows.length){plot.replaceChildren();empty(plot,t('در حال دریافت کندل‌ها…','Loading historical candles…'))}try{let d=await api('candles?key='+encodeURIComponent(key)+'&limit='+range);if(serial!==current||!c.isConnected&&c.parentElement===null)return;rows=d.candles||[];summary.replaceChildren();if(rows.length){let last=rows.at(-1),first=rows[0];add(summary,'b',fmt(last[4])+' IRR');let change=(last[4]/first[4]-1)*100;add(summary,'span',pct(change),change>=0?'up':'down');add(summary,'span',`${rows.length} ${t('کندل','candles')} · ${new Date(last[0]*1000).toLocaleDateString(lang==='fa'?'fa-IR':'en-GB',{timeZone:'Asia/Tehran'})}`);if(d.invalid_rows)add(summary,'span',`${d.invalid_rows} rejected`,'danger')}candleChart(plot,rows,mode,ma)}catch(e){if(serial===current){plot.replaceChildren();empty(plot,e.message);button(plot,t('تلاش مجدد','Retry'),load)}}finally{if(serial===current)plot.setAttribute('aria-busy','false')}}load();return {c,load}}
function heatPanel(parent,initial='30',span=12){let {c,tools}=panel(parent,t('نقشه حرارتی بازده','Historical return map'),t('اندازه یکسان؛ رنگ = بازده تعدیل‌شده، نه قیمت لحظه‌ای','Equal-size tiles · adjusted return, not live price'),span);let sel=add(tools,'select');for(let v of ['1','3','5','10','30','90','240','all']){let o=add(sel,'option',v==='all'?t('تمام تاریخچه','All history'):v+' sessions');o.value=v}sel.value=initial;let filter=add(tools,'select');for(let [k,v] of [['all',t('همه دارایی‌ها','All assets')],['EQUITY',t('سهام','Equities')],['FUND',t('صندوق‌ها','Funds')]]){let o=add(filter,'option',v);o.value=k}let summary=add(c,'div',undefined,'section-meta'),grid=add(c,'div',undefined,'heatmap'),nav=add(c,'div',undefined,'chart-toolbar'),prev=button(nav,t('قبلی','Previous'),()=>{page=Math.max(0,page-1);draw()}),next=button(nav,t('بعدی','Next'),()=>{page++;draw()});let page=0,items=[],total=0,loading=0,lastMeta='';function draw(){grid.replaceChildren();let selected=items.filter(x=>filter.value==='all'||(filter.value==='FUND'?String(x.asset_group).includes('FUND'):x.asset_group===filter.value));selected.sort((a,b)=>a.asset_group?.localeCompare(b.asset_group||'')||String(a.symbol).localeCompare(String(b.symbol),'fa'));let pos=selected.filter(x=>x.return_percent>0).length,neg=selected.filter(x=>x.return_percent<0).length;summary.textContent=`${fmt(selected.length)} / ${fmt(total)} · ${t('مثبت','Positive')} ${fmt(pos)} · ${t('منفی','Negative')} ${fmt(neg)} · ${lastMeta}`;let size=64;prev.disabled=page===0;next.disabled=(page+1)*size>=selected.length;if(!selected.length){empty(grid,t('داده کافی در این بازه وجود ندارد','No data for this interval'));return}for(let row of selected.slice(page*size,(page+1)*size)){let v=row.return_percent,k=v===0?'flat':(v>0?'up-':'down-')+Math.min(4,Math.max(1,Math.ceil(Math.abs(v)/4)));let b=button(grid,undefined,()=>openSymbol(row.key),'heat-cell heat-'+k);add(b,'b',row.symbol||row.key);add(b,'small',pct(v));b.title=`${row.symbol||row.key} · ${row.last_candle_date||'—'} · ${row.observations??'—'} sessions`;}}async function load(){let i=++loading;summary.textContent=t('در حال بارگذاری…','Loading…');try{let d=await api('market-map?window='+sel.value);if(i!==loading)return;items=d.items;total=d.total_symbols;lastMeta=d.meta.stale?'STALE SNAPSHOT':t('اطلاعات ذخیره‌شده','Stored data');page=0;draw()}catch(e){summary.textContent=e.message;grid.replaceChildren();empty(grid,t('نقشه در دسترس نیست','Map unavailable'))}}sel.onchange=load;filter.onchange=()=>{page=0;draw()};load();return {c,load}}
function scannerContent(p,d){p.replaceChildren();let live=d?.live_progress||{},status=d?.status||live.scan_status||'UNKNOWN',running=status==='RUNNING'||live.scan_status==='RUNNING',row=add(p,'div',undefined,'scanner-top');tag(row,running?'RUNNING':status,running?'good':status==='SUCCESS'?'good':'warn');add(row,'span',d?.stage||live.scan_stage||'—','scanner-stage');if(running)add(p,'div',undefined,'indeterminate');let l=add(p,'div',undefined,'coverage-list');let all=live.universe_symbols;for(let [k,v,color] of [[t('دارای تاریخچه','Any history'),live.universe_with_history,'teal'],[t('تحلیل استاندارد','Standard'),live.universe_standard_analyzed,''],[t('پردازش شده','Processed'),live.universe_processed,'amber']]){let f=coverage(l,k,v,all,color);if(running)f.classList.add('running')}let stats=add(p,'div',undefined,'stat-inline');for(let [k,v] of [[t('کندل‌ها','Candles'),live.stored_daily_candles],[t('بدون تاریخچه','No history'),live.remaining_without_history],[t('حجم دیتابیس MB','DB size MB'),live.database_size_mb],[t('زمان اجرا (ثانیه)','Elapsed (s)'),live.elapsed_seconds]]){let z=add(stats,'div');add(z,'small',k);add(z,'strong',fmt(v))}add(p,'small',`${live.observed_at||d?.last_success_at||'—'} · ${t('درصد پوشش بازار، نه درصد پیشرفت یک Job','Market coverage, not job completion percentage')}`);scannerRunning=running}
async function livePoll(){const p=document.querySelector('[data-live-scanner]');if(!p||liveBusy)return;liveBusy=true;try{let d=await api('live-scanner');if(p.isConnected)scannerContent(p,d)}catch(e){if(p.isConnected){p.replaceChildren();empty(p,e.message)}}finally{liveBusy=false}}
function scannerPanel(p,span=4){let {c,tools}=panel(p,t('اسکنر زنده','Live scanner'),t('داده واقعی از Browser Agent','Actual local Browser Agent counters'),span);let z=add(c,'div');z.dataset.liveScanner='1';empty(z,t('در حال بررسی وضعیت…','Reading scanner status…'));button(tools,'↻',livePoll);if(me.role==='admin')action(c,t('درخواست اسکن','Request scan'),'market_refresh');return c}
function topology(p,h={}){let f=add(p,'div',undefined,'flow');let m=h.local_mcp||{},tn=h.tunnel||{},sc=h.scanner||{},nodes=[['Scanner',sc.status,sc.status==='RUNNING'||sc.status==='SUCCESS'],['Snapshot',data?.meta?.status,data?.meta?.stale===false],['MCP',m.status,m.status==='PASS'],['Tunnel',tn.ready===true?'READY':tn.ready===false?'NOT READY':tn.status||'UNKNOWN',tn.ready===true&&tn.live===true]];nodes.forEach(([n,s,ok],i)=>{if(i)add(f,'div',undefined,'flow-edge '+(ok&&nodes[i-1][2]?'active':''));let z=add(f,'div',undefined,'flow-node '+(ok?'good':s&&s!=='UNKNOWN'?'bad':''));add(z,'strong',n);add(z,'small',s||'—')});add(p,'small',t('مسیر مفهومی وضعیت سرویس‌ها؛ وضعیت Tunnel محلی است.','Logical service status; tunnel health is local.'))}
function rankPanel(p,d,span=12){let {c}=panel(p,t('رتبه‌بندی آماری','Statistical ranking'),t('پژوهشی؛ نه سیگنال خرید یا احتمال سود','Exploratory research · not trade signals or profit probabilities'),span);let rows=d?.top50||[];table(c,rows.slice(0,15),[[t('رتبه','Rank'),x=>x.rank,'num'],[t('نماد','Symbol'),symbolLink],[t('امتیاز','Score'),x=>x.score,'num'],['30D',x=>x.returns_percent?.['30'],'pct'],['90D',x=>x.returns_percent?.['90'],'pct'],['RSI',x=>x.rsi14,'num']]);return rows}
// Capital research overlay. No order action or estimated buy probability.
const capitalPathLabels={ESTABLISHED_RESEARCH:['فرصت‌های باسابقه','Established research'],EMERGING_RESEARCH:['فرصت‌های نوظهور','Emerging research'],CURRENT_HISTORY_REVIEW:['بررسی سابقه جاری','Current history review'],DATA_REVIEW:['بررسی کیفیت داده','Data review']};
const capitalIdentityLabels={PRIMARY_EQUITY_CANDIDATE:['سهام اصلی احتمالی','Inferred primary equity'],FUND_RESEARCH:['صندوق‌ها','Funds'],EQUITY_IDENTITY_REVIEW:['سهام نیازمند بررسی هویت','Equity identity review'],OTHER_ASSET_IDENTITY_REVIEW:['سایر ابزارهای نیازمند بررسی','Other asset identity review']};
function capLabel(map,key){return map[key]?t(...map[key]):key}
function capNotice(p,d){
 let r=add(p,'div',undefined,'actions');tag(r,'NO_TRADE','amber');tag(r,'RESEARCH_ONLY');tag(r,'UNKNOWN');
 add(p,'p',t('هیچ خریدی تأیید نشده است. بازده تاریخی احتمال سود آینده نیست.','No purchase is validated. Historical return is not a forecast.'),'muted');
 if(d.status==='RESEARCH_ONLY')add(p,'p',t('تاریخ داده: ','Source date: ')+d.source_date+' · '+d.generated_at,'muted');
}
function capColumns(){return [[t('نماد','Symbol'),symbolLink],[t('۵ مشاهده','5 observed returns'),r=>r.return_5,'pct'],[t('۲۰ مشاهده','20 observed returns'),r=>r.return_20,'pct'],[t('روزهای مثبت ۳ ماه','3m positive days'),r=>r.positive_3m,'pct'],[t('تعداد کندل','Observed bars'),r=>r.observed_bars,'num'],[t('افت تاریخی','Historical drawdown'),r=>r.drawdown_percent,'pct'],[t('ارزش معاملات ریال','Trade value IRR'),r=>r.trade_value_irr,'num']]}
function capTable(p,rows){table(p,rows,capColumns())}
function capTsetmcProgress(root,d){
 let p=panel(root,t('پیشرفت جمع‌آوری TSETMC','TSETMC collection progress'),t('آمار پژوهشی؛ مجوز معامله نیست','Research collection counts; not trade approval'),12).c;
 p.dataset.tsetmcProgress='1';
 let x=d?.tsetmc_progress;
 let labels={PENDING:['در انتظار چرخه بعدی','Pending next cycle'],RUNNING_OR_INTERRUPTED:['در حال اجرا یا وقفه نیازمند بررسی','Running or interrupted'],BLOCKED_REVIEW:['توقف نیازمند بررسی','Blocked for review'],CATALOG_STALE:['نگاشت منقضی','Catalog stale'],HOLD_REVIEW_REQUIRED:['توقف ایمنی نیازمند بررسی','Safety hold review'],FLOW_LEDGER_REVIEW:['جریان پول نیازمند بررسی','Flow ledger review'],INITIAL_QUEUE_EXHAUSTED:['صف اولیه پایان یافته','Initial queue exhausted'],STATE_REVIEW:['وضعیت نیازمند بررسی','State review'],TRANSITION_REVIEW:['وضعیت گذار','Transition review'],CATALOG_PROOF_REVIEW:['شواهد نگاشت نیازمند بررسی','Catalog proof review']};
 if(!x||!x.price||!x.expires_at||Date.parse(x.expires_at)<Date.now()){empty(p,t('گزارش تازه و سازگار موجود نیست','Fresh consistent snapshot unavailable'));return}
 tag(p,'NO_TRADE','amber');
 add(p,'p',labels[x.status]?t(...labels[x.status]):t('نیازمند بررسی','Review required'));
 add(p,'p',t('زمان گزارش: ','Snapshot: ')+x.generated_at,'muted');
 coverage(p,t('قیمت: تعیین تکلیف شده (شامل قرنطینه)','Price processed (includes quarantine)'),x.price.completed+x.price.quarantined,x.mapped);
 add(p,'p',t('قیمت دریافت شده / قرنطینه / در انتظار / مسدود: ','Price captured / quarantined / pending / blocked: ')+[x.price.completed,x.price.quarantined,x.price.pending,x.price.blocked].map(fmt).join(' / '));
 add(p,'p',t('رکورد روزانه / درخواست موفق / بدون نگاشت: ','Daily records / captured requests / unmapped: ')+[x.price.candidate_days,x.price.requests_captured,x.missing_mapping].map(fmt).join(' / '));
 if(x.flow){
  coverage(p,t('جریان پول: تطبیق کامل','Flow: complete aggregate match'),x.flow.completed,x.price.completed);
  add(p,'p',t('جلسات تطبیق / نماد نیازمند بررسی / در انتظار: ','Matched sessions / review / pending: ')+[x.flow.matched_days,x.flow.review,x.flow.pending].map(fmt).join(' / '));
 }else add(p,'p',t('آمار جریان پول فعلاً در دسترس نیست؛ صفر تلقی نمی‌شود.','Flow counts currently unavailable; not zero.'),'muted');
 add(p,'p',t('اعتبار نگاشت: ','Catalog: ')+(x.catalog.fresh?t('تازه','Fresh'):t('منقضی','Stale'))+' · '+x.catalog.captured_at,'muted');
 add(p,'p',t('مبنای قیمت خام و نهایی بودن جریان پول هنوز تأیید نشده است.','Raw price basis and flow finality remain unverified.'),'muted');
}


let v4ResearchPath='ALL';
let v4ResearchAsset='ALL';

function capTop(root,d){

 root.replaceChildren();

 let p=panel(root,
  t('مشاهدات پژوهشی بازار','Market research'),
  t('بازده تاریخی ۵ مشاهده اخیر؛ توصیه خرید نیست',
    'Historical five-observation return; not a buy recommendation')
 ).c;

 capNotice(p,d);

 if(d.status==='RESEARCH_ONLY'){

  let controls=add(p,'div',undefined,'v4-toolbar');

  let path=add(controls,'select');
  path.setAttribute('aria-label',t('نوع فرصت','Research type'));

  for(let [k,fa,en] of [
   ['ALL','همه فرصت‌ها','All research'],
   ['ESTABLISHED_RESEARCH','باسابقه','Established'],
   ['EMERGING_RESEARCH','نوظهور','Emerging']
  ]){
   let o=add(path,'option',t(fa,en));
   o.value=k;
  }

  path.value=v4ResearchPath;

  let asset=add(controls,'select');
  asset.setAttribute('aria-label',t('نوع دارایی','Asset type'));

  for(let [k,fa,en] of [
   ['ALL','همه دارایی‌ها','All assets'],
   ['PRIMARY_EQUITY_CANDIDATE','سهام','Equities'],
   ['FUND_RESEARCH','صندوق‌ها','Funds']
  ]){
   let o=add(asset,'option',t(fa,en));
   o.value=k;
  }

  asset.value=v4ResearchAsset;

  let rows=[];

  for(let route of [
   'ESTABLISHED_RESEARCH','EMERGING_RESEARCH'
  ]){
   for(let identity of [
    'PRIMARY_EQUITY_CANDIDATE','FUND_RESEARCH'
   ]){
    for(let r of d.top?.[route]?.[identity]||[]){
     rows.push({...r,v4path:route,v4asset:identity});
    }
   }
  }

  let area=add(p,'div');

  function draw(){

   v4ResearchPath=path.value;
   v4ResearchAsset=asset.value;

   area.replaceChildren();

   let selected=rows.filter(r=>
    (path.value==='ALL'||r.v4path===path.value)&&
    (asset.value==='ALL'||r.v4asset===asset.value)
   );

   selected.sort((a,b)=>
    (Number.isFinite(b.return_5)?b.return_5:-Infinity)-
    (Number.isFinite(a.return_5)?a.return_5:-Infinity)
   );

   table(area,selected,[
    [t('نماد','Symbol'),symbolLink],
    [t('دارایی','Asset'),r=>
      r.v4asset==='FUND_RESEARCH'?t('صندوق','Fund'):t('سهام','Equity')],
    [t('گروه پژوهشی','Research group'),r=>
      r.v4path==='ESTABLISHED_RESEARCH'?t('باسابقه','Established'):t('نوظهور','Emerging')],
    [t('بازده ۵ مشاهده','5-observation return'),r=>r.return_5,'pct'],
    [t('تعداد کندل','Bars'),r=>r.observed_bars,'num']
   ]);

  }

  path.onchange=draw;
  asset.onchange=draw;

  draw();

  let actions=add(p,'div',undefined,'v4-toolbar');

  button(actions,t('فرصت‌های باسابقه','Established research'),
   ()=>navigate('capital_established'));

  button(actions,t('فرصت‌های نوظهور','Emerging research'),
   ()=>navigate('capital_emerging'));

 }else{

  empty(p,t('گزارش تازه پژوهش موجود نیست',
    'Fresh research report unavailable')+' · '+d.status);

 }

 let tech=add(root,'details',undefined,'v4-technical');

 add(tech,'summary',t('وضعیت جمع‌آوری اطلاعات بورس',
   'Market data collection status'));

 capTsetmcProgress(tech,d);
}


let capitalBusy=false;
async function pollCapital(){let slot=document.querySelector('[data-capital-top]');if(!slot||capitalBusy)return;capitalBusy=true;try{let d=await api('capital-dashboard?compact=1');if(slot.isConnected)capTop(slot,d)}catch(e){if(slot.isConnected)capTop(slot,{status:'UNAVAILABLE'})}finally{capitalBusy=false}}
function capExplore(root,d,path){
 const section=panel(root,capLabel(capitalPathLabels,path),t('تمام نمادهای این مسیر؛ بدون مجوز خرید','All instruments in this path; no purchase authorization')).c;
 const controls=add(section,'div',undefined,'chart-toolbar');
 const id=add(controls,'select');for(let k of ['ALL',...Object.keys(capitalIdentityLabels)]){let o=add(id,'option',k==='ALL'?t('همه انواع دارایی','All assets'):capLabel(capitalIdentityLabels,k));o.value=k}
 const sort=add(controls,'select');for(let [k,l] of [['isin',t('شناسه نماد','ISIN')],['return_5',t('بازده ۵ مشاهده','5-observation return')],['observed_bars',t('تعداد کندل','Observed bars')],['trade_value_irr',t('ارزش معاملات','Trade value')]]){let o=add(sort,'option',l);o.value=k}
 sort.value='return_5';let q=add(controls,'input');q.placeholder=t('جستجوی نماد','Find symbol');let area=add(section,'div'),offset=0;
 function draw(){area.replaceChildren();let rows=d.rows.filter(r=>r.path===path&&(id.value==='ALL'||r.identity===id.value)&&((r.symbol||'')+' '+r.isin).includes(q.value));let k=sort.value;rows.sort((a,b)=>k==='isin'?a.isin.localeCompare(b.isin):num(a[k])&&num(b[k])?b[k]-a[k]||a.isin.localeCompare(b.isin):num(a[k])?-1:num(b[k])?1:a.isin.localeCompare(b.isin));add(area,'p',fmt(rows.length)+' '+t('نماد؛ مقادیر ناموجود در انتها','symbols; unavailable values last'),'muted');capTable(area,rows.slice(offset,offset+50));let nav=add(area,'div',undefined,'actions');if(offset>0)button(nav,t('قبلی','Previous'),()=>{offset-=50;draw()});if(offset+50<rows.length)button(nav,t('بعدی','Next'),()=>{offset+=50;draw()});}
 for(let el of [id,sort,q])el.oninput=()=>{offset=0;draw()};draw();
}
function capRiskPlot(p,rows){
 const points=rows.filter(r=>r.identity==='PRIMARY_EQUITY_CANDIDATE'&&r.current&&num(r.return_5)&&num(r.drawdown_percent)&&['ESTABLISHED_RESEARCH','EMERGING_RESEARCH'].includes(r.path));
 if(!points.length){empty(p,t('داده کافی برای مقایسه بازده و افت وجود ندارد','Insufficient comparable return and drawdown data'));return}
 const W=720,H=290,L=66,R=24,T=20,B=48,plotW=W-L-R,plotH=H-T-B;
 const maxX=Math.max(1,...points.map(r=>Math.abs(r.drawdown_percent)));
 const minY=Math.min(0,...points.map(r=>r.return_5)),maxY=Math.max(1,...points.map(r=>r.return_5));
 const x=v=>L+plotW*Math.abs(v)/maxX,y=v=>T+plotH*(maxY-v)/(maxY-minY);
 const wrap=add(p,'div',undefined,'plot'),s=svg('svg',{viewBox:'0 0 '+W+' '+H,role:'img','aria-label':'Historical five-observation return versus six-month drawdown'},wrap);
 s.dataset.capitalRisk='1';
 for(let i=0;i<=4;i++){let xx=L+i*plotW/4,yy=T+i*plotH/4;
  svg('line',{x1:xx,y1:T,x2:xx,y2:H-B,class:'chart-grid'},s);
  svg('line',{x1:L,y1:yy,x2:W-R,y2:yy,class:'chart-grid'},s);
  svg('text',{x:xx,y:H-B+17,'text-anchor':'middle',class:'chart-label'},s).textContent=fmt(maxX*i/4)+'%';
  svg('text',{x:L-8,y:yy+3,'text-anchor':'end',class:'chart-label'},s).textContent=fmt(maxY-(maxY-minY)*i/4)+'%';
 }
 svg('line',{x1:L,y1:y(0),x2:W-R,y2:y(0),stroke:'currentColor','stroke-dasharray':'4 4',opacity:.5},s);
 svg('text',{x:L+plotW/2,y:H-10,'text-anchor':'middle',class:'chart-label'},s).textContent=t('قدر مطلق افت تاریخی (%)','Absolute historical drawdown (%)');
 svg('text',{x:L,y:12,class:'chart-label'},s).textContent=t('بازده ۵ مشاهده (%)','5-observation return (%)');
 for(let r of points){let circle=svg('circle',{cx:x(r.drawdown_percent),cy:y(r.return_5),r:4,fill:r.path==='EMERGING_RESEARCH'?'#d6a64b':'#36b7a4',opacity:.72,tabindex:'0',role:'button','aria-label':r.symbol||r.isin},s);
  svg('title',{},circle).textContent=(r.symbol||r.isin)+' · '+pct(r.return_5)+' / '+pct(r.drawdown_percent);
  circle.onclick=()=>openSymbol(r.isin);circle.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openSymbol(r.isin)}};
 }
 let legend=add(p,'div',undefined,'actions');tag(legend,t('باسابقه','Established'),'teal');tag(legend,t('نوظهور','Emerging'),'amber');
 add(p,'p',fmt(points.length)+' '+t('نماد؛ افت تاریخی با ریسک زیان آتی یکسان نیست. برای جزئیات روی نقطه کلیک کنید.','symbols; historical drawdown is not future loss risk. Select a point to inspect.'),'muted');
}
function capFinalDecision(root,d){
 let z=panel(root,t('نتیجه یکپارچه حفاظت سرمایه','Integrated capital decision'),t('گزارش پژوهشی ذخیره‌شده؛ نه داده زنده','Saved research evidence, not live data'),12).c;
 let f=d.final_decision;
 if(!f||f.status!=='RESEARCH_ONLY'){empty(z,t('گزارش یکپارچه در دسترس نیست یا قدیمی است','Integrated evidence unavailable or stale'));return}
 tag(z,'NO_TRADE','amber');
 add(z,'p',t('تاریخ بازار: ','Market date: ')+f.market_asof+' · '+f.generated_at,'muted');
 add(z,'p',t('نمادهای بررسی شده: ','Screened symbols: ')+fmt(f.universe)+' · '+t('تأیید شده: ','Validated: ')+fmt(f.validated_candidates));
 for(let k of f.blocking_reasons)add(z,'p',k);
 table(z,Object.entries(f.replay).map(([h,v])=>({h,...v.final.HIGH_COST})),[[t('افق','Horizon'),r=>r.h],[t('نمونه کامل','Resolved'),r=>r.resolved],[t('ناقص','Unresolved'),r=>r.unresolved],[t('زیان بیش از ۱٪','Loss above 1%'),r=>r.loss_gt_1],[t('سود بالای ۱۰٪','Gain above 10%'),r=>r.above_10]]);
}

function capPage(root,d,v){
 capNotice(root,d);button(root,t('به‌روزرسانی','Refresh'),()=>render());
 if(v==='capital_safety')capTsetmcProgress(root,d);
 if(d.status!=='RESEARCH_ONLY'){empty(root,t('داده پژوهشی تازه موجود نیست','Fresh research data unavailable'));return}
 let g=add(root,'div',undefined,'atlas-grid');
 if(v==='capital_established'||v==='capital_emerging'){capExplore(root,d,v==='capital_established'?'ESTABLISHED_RESEARCH':'EMERGING_RESEARCH');return}
 if(v==='capital_safety'){
  capFinalDecision(g,d);
  kpi(g,t('نمادهای بررسی شده','Screened symbols'),d.universe,d.source_date,'universe');
  kpi(g,t('خرید تأیید شده','Validated purchases'),0,'NO_TRADE','quality');
  kpi(g,t('احتمال سود ماهانه','Monthly profit probability'),'UNKNOWN',t('کالیبره نشده','Not calibrated'),'research');
  kpi(g,t('وضعیت بازار','Market regime'),'UNKNOWN',t('شاخص رسمی تأیید نشده','Official benchmark unverified'),'market');
  let p=panel(g,t('مسیرهای پژوهشی','Research paths'),t('شمارش واقعی، نه رتبه‌بندی خرید','Actual counts, not a buy ranking'),6);
  for(let [k,n] of Object.entries(d.paths))coverage(p.c,capLabel(capitalPathLabels,k),n,d.universe);
  let z=panel(g,t('کنترل‌های حفاظت سرمایه','Capital protection gates'),t('هیچ مجوز معاملاتی وجود ندارد','No trade approval'),6);
  for(let s of [t('عدم تأیید اجرای سفارش','Executable fills unverified'),t('عدم کالیبراسیون احتمال','Probabilities uncalibrated'),t('Holdout مستقل تأیید نشده','Independent holdout unverified'),t('ریسک زیان سرمایه نامعلوم','Capital loss risk unknown')])add(z.c,'p',s);
  add(z.c,'p',t('تغییر مسیر فرصت‌ها در آخرین مقایسه: ','Opportunity path changes in last comparison: ')+fmt(d.lifecycle?.change_count)+' · '+fmt(d.lifecycle?.status),'muted');
  let risk=panel(g,t('بازده در برابر افت تاریخی','Historical return versus drawdown'),t('مقایسه توصیفی سهام اصلی احتمالی، نه رتبه ایمنی','Inferred primary equities; not a capital safety ranking'),12);
  capRiskPlot(risk.c,d.rows);
  capExplore(root,d,'DATA_REVIEW');return;
 }
 if(v==='capital_liquidity'){
  let p=panel(g,t('کیفیت مشاهده نقدشوندگی','Liquidity observation quality'),t('Snapshot ذخیره شده، نه عمق سفارش','Stored snapshot, not order book depth'),12);
  for(let [k,n] of Object.entries(d.liquidity))coverage(p.c,k,n,d.universe);
  let x=panel(g,t('ارزش معاملات و ریسک ورود','Turnover and entry risk'),t('قیمت ورود و قابلیت اجرا هنوز UNKNOWN','Entry price and executable fills UNKNOWN'),12);
  let rows=d.rows.filter(r=>r.liquidity_status==='OBSERVED_SNAPSHOT_ONLY').sort((a,b)=>(b.trade_value_irr??-1)-(a.trade_value_irr??-1));
  add(x.c,'p',t('۵۰ مشاهده اول بر اساس ارزش معاملات؛ نه بهترین خرید','First 50 observations by turnover; not best buys'),'muted');capTable(x.c,rows.slice(0,50));return;
 }
 let p=panel(g,t('اعتبارسنجی میان‌نمادی','Cross-sectional validation'),t('نمونه‌های مشترک زمانی مستقل از تعداد نمادها نیستند','Common time blocks are not independent securities'),12);
 table(p.c,Object.entries(d.validation).map(([h,x])=>({h,...x})),[[t('افق','Horizon'),r=>r.h],[t('بلوک زمانی','Time blocks'),r=>r.time_blocks],[t('دارای نتیجه','Resolved'),r=>r.resolved_rows],[t('حل نشده','Unresolved'),r=>r.unresolved_rows],[t('پیش‌بینی','Forecast'),r=>r.forecast]]);
 for(let [h,x] of Object.entries(d.validation))coverage(p.c,h+' '+t('مشاهده','observations'),x.resolved_rows,x.resolved_rows+x.unresolved_rows);
 add(p.c,'p',t('حتی تعداد زیاد نمونه‌های میان‌نمادی جایگزین آزمون مستقل نیست.','Many cross-sectional rows do not replace independent validation.'),'muted');
}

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


function overviewVisual(root,d){

 let p = add(root,'section',undefined,'comfort-section');

 add(p,'h2',t('دسترسی سریع','Quick access'));

 let q = add(p,'div',undefined,'grid');

 for(let [k,fa,en] of [
  ['portfolio','دارایی‌ها و سود و زیان','Holdings and P/L'],
  ['monthly_financial','گزارش مالی و حامی','Financial report and Hami'],
  ['capital_established','فرصت‌های سرمایه‌گذاری','Investment opportunities'],
  ['market','وضعیت بازار','Market status'],
  ['services','سلامت سیستم','System health']
 ]){
  if(allowed(k)){
   let b = add(q,'button',t(fa,en),'comfort-shortcut');
   b.type = 'button';
   b.onclick = () => navigate(k);
  }
 }

 if(allowed('portfolio')){
  let assets = add(root,'section',undefined,'comfort-section');

  add(assets,'h2',t('خلاصه پرتفوی','Portfolio summary'));

  let cards = add(assets,'div',undefined,'grid');

  api('portfolio').then(x => {
   let v = x.summary || {};

   for(let [k,fa,en] of [
    ['market_value','ارزش بازار (ریال)','Market value (IRR)'],
    ['unrealized_profit','سود و زیان مانده (ریال)','Unrealized P/L (IRR)'],
    ['net_sale_value','خالص ارزش فروش (ریال)','Net sale value (IRR)']
   ]){
    card(cards,t(fa,en),v[k]);
   }

   add(
    assets,'p',
    x.generated_at || t('زمان گزارش نامشخص','Report time unknown'),
    'muted'
   );

  }).catch(e => add(assets,'p',e.message,'danger'));
 }

 let cap = add(root,'section',undefined,'comfort-section');

 add(cap,'h2',t('وضعیت سرمایه‌گذاری','Capital decision status'));

 let slot = add(cap,'div');
 slot.dataset.capitalTop = '1';
 capTop(slot,{status:'LOADING'});

 let tech = add(root,'details');

 add(tech,'summary',t('جزئیات پردازش بازار','Market processing details'));

 let g = add(tech,'div',undefined,'grid comfort-dashboard');
 let m = (d.sections || {}).market || {};

 for(let [key,fa,en] of [
  ['universe_symbols','نمادهای بازار','Market symbols'],
  ['history_ready','تاریخچه آماده','History ready'],
  ['financial_valid','داده بنیادی معتبر','Valid fundamentals'],
  ['stored_adjusted_candles','کندل تعدیل‌شده','Adjusted candles']
 ]){
  let c = card(g,t(fa,en),m[key]);
  c.querySelector('strong').dataset.metric = key;
 }

 let codal = add(tech,'div');
 codal.dataset.codalProgress = '1';
 codalProgressContent(codal,{status:'LOADING'});
}

async function pollOverview(){if(!me||!['overview','market'].includes(view)||pollBusy)return;pollBusy=true;try{let d=await api('overview');if(!['overview','market'].includes(view))return;data=d;showMeta(d.meta);for(let n of document.querySelectorAll('[data-metric]'))n.textContent=fmt(d.sections.market?.[n.dataset.metric]);let c=document.querySelector('[data-coverage]');if(c)coverageContent(c,d.sections.market);let o=document.querySelector('[data-topology]');if(o&&d.sections.health){o.replaceChildren();topology(o,d.sections.health)}}catch(e){$('status').textContent=t('دریافت ناموفق: ','Refresh failed: ')+e.message}finally{pollBusy=false;livePoll()}}
function showMeta(m){$('status').textContent=`${m.status} · ${m.stale?'STALE':'SNAPSHOT'} · ${m.generated_at} · ${m.age}s`;$('status').classList.toggle('down',m.stale)}
async function openSymbol(key){if(!key)return;selectedKey=key;view='symbol';document.body.classList.remove('menu-open');document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view==='search'));render()}
function returnsChart(p,windows){let rows=Object.entries(windows||{}).filter(([k,v])=>v?.status==='VALID'&&num(v.cumulative_return_percent));if(!rows.length){empty(p,t('بازده معتبر موجود نیست','No validated returns'));return}let max=Math.max(1,...rows.map(([,v])=>Math.abs(v.cumulative_return_percent)));for(let [k,v] of rows){let r=add(p,'div',undefined,'coverage-row'),l=add(r,'div',undefined,'coverage-label');add(l,'span',k==='all'?t('تمام تاریخچه','All history'):k+' sessions');add(l,'strong',pct(v.cumulative_return_percent),v.cumulative_return_percent<0?'down':'up');let tr=add(r,'div',undefined,'track'),f=add(tr,'div',undefined,'fill '+(v.cumulative_return_percent>=0?'teal':''));f.style.width=(Math.abs(v.cumulative_return_percent)/max*100)+'%';if(v.cumulative_return_percent<0)f.style.background='var(--negative)'}}
function symbolVisual(p,s){let r=s.research,key=r.isin||selectedKey;selectedName=r.symbol||key;$('title').textContent=selectedName;let line=add(p,'div',undefined,'panel-title');add(line,'p',`${key} · ${r.asset_group||'—'} · ${s.meta.generated_at}${s.meta.stale?' · STALE':''}`);button(line,t('بازگشت به جستجو','Back to search'),()=>navigate('search'));let w=r.research?.return_statistics?.windows||{},g=add(p,'div',undefined,'atlas-grid');kpi(g,t('تعداد کندل','Candles'),r.research?.candle_count??r.candle_count,r.research?.last_candle_date,'research');kpi(g,'30D return',pct(w['30']?.cumulative_return_percent),t('تاریخی','Historical'),'market');kpi(g,'RSI 14',r.research?.technical_fields?.['indicators.rsi14'],t('شاخص فنی','Technical indicator'),'research');kpi(g,'P/E',r.financial_fields?.pe,t('اطلاعات ذخیره‌شده','Cached financial ratio'),'fundamental');let main=add(p,'div',undefined,'atlas-grid');chartPanel(main,key,selectedName,8);let z=panel(main,t('بازده تاریخی','Historical returns'),t('جلسات معاملاتی مشاهده‌شده','Observed trading sessions'),4);returnsChart(add(z.c,'div',undefined,'coverage-list'),w);let lower=add(p,'div',undefined,'atlas-grid'),stats=panel(lower,t('آمار بازده','Return statistics'),t('بازده مثبت تاریخی احتمال سود آینده نیست','Historical positive days are not profit probability'),7);table(stats.c,Object.entries(w).map(([k,v])=>({k,...v})),[['Window',x=>x.k],['Return',x=>x.cumulative_return_percent,'pct'],['Positive %',x=>x.positive_percent,'num'],['Drawdown %',x=>x.maximum_drawdown_percent,'num'],['PF',x=>x.daily_profit_factor,'num']]);let dist=panel(lower,t('توزیع روزهای معاملاتی','Trading day distribution'),'30 sessions',5);donut(dist.c,[[t('مثبت','Positive'),w['30']?.positive_days],[t('منفی','Negative'),w['30']?.negative_days],[t('بدون تغییر','Flat'),w['30']?.flat_days]]);output(p,s)}
function portfolioVisual(p,d){let s=d.summary||{},rows=Array.isArray(d.portfolio)?d.portfolio:[];let g=add(p,'div',undefined,'atlas-grid');for(let [k,v,i] of [[t('ارزش بازار (ریال)','Market value (IRR)'),s.market_value,'portfolio'],[t('خالص ارزش فروش','Net sale value'),s.net_sale_value,'market'],[t('سود و زیان مانده','Unrealized P/L'),s.unrealized_profit,'research'],[t('سود و زیان کل','Total P/L'),s.total_profit,'fundamental']])kpi(g,k,v,d.generated_at||t('گزارش ذخیره‌شده','Cached report'),i);let mid=add(p,'div',undefined,'atlas-grid'),al=panel(mid,t('ترکیب پرتفوی','Allocation'),t('ارزش دارایی‌های موجود','Holdings market value'),4);donut(al.c,rows.map(r=>[r.symbol,r.market_value]));let tb=panel(mid,t('دارایی‌ها','Holdings'),t('ارقام ریال؛ قیمت زنده تأیید نشده','IRR · live prices not verified'),8);table(tb.c,rows,[[t('نماد','Symbol'),r=>{let b=el('button',r.symbol,'link-btn');b.onclick=()=>{$('search').value=r.symbol;searchOffset=0;navigate('search')};return b}],[t('تعداد','Quantity'),r=>r.quantity,'num'],[t('قیمت','Price'),r=>r.market_price,'num'],[t('ارزش','Value'),r=>r.market_value,'num'],[t('بازده','Return'),r=>r.return_percent,'pct']]);if(!rows.length)empty(p,d.status||'NO_REPORT');output(p,d)}
function detailVisual(p,k,d){let g=add(p,'div',undefined,'atlas-grid');let numbers=Object.entries(d).filter(([k,v])=>num(v)).slice(0,16);for(let [k,v] of numbers)kpi(g,k,v,null,k==='duration_seconds'?'diagnostics':'research');if(k==='statistical_ranking'){rankPanel(g,d,12);let rejects=Object.entries(d.rejected_by_first_reason||{});if(rejects.length){let a=panel(g,t('علل رد فیلترها','Filter rejection reasons'),'',12);let m=Math.max(...rejects.map(x=>x[1]));for(let [n,v] of rejects)coverage(a.c,n,v,m)}}if(k==='quality'){for(let [key,section] of Object.entries(d).filter(([k,v])=>['backtest','temporal_validation','risk','funds','money_flow'].includes(k)&&v&&typeof v==='object')){let a=panel(g,key,t('گزارش پژوهشی','Research report'),6);let top=Object.entries(section).filter(([k,v])=>num(v)).slice(0,8);if(top.length){let z=add(a.c,'div',undefined,'stat-inline');for(let [n,v] of top){let c=add(z,'div');add(c,'small',n);add(c,'strong',fmt(v))}}output(a.c,section)}}output(p,d)}

const jobNames=['mofid-market','mofid-refresh','portfolio-research','portfolio-fundamental','portfolio-universe','portfolio-quality','portfolio-validation','portfolio-backtest','portfolio-status','portfolio-backup'];let infraBusy=false,infraHistory=[];
function jobsPanel(p,span=12){let {c,tools}=panel(p,t('پردازش‌ها و موتورهای فعال','Live processing engines'),t('وضعیت واقعی Systemd؛ نوار نامعین برای کار بدون درصد معتبر','Systemd states · indeterminate activity when completion is unknown'),span);let z=add(c,'div',undefined,'jobs-grid');z.dataset.jobs='1';empty(z,t('در حال بررسی سرویس‌ها…','Checking services…'));button(tools,'↻',pollInfrastructure)}
function jobsContent(p,d){p.replaceChildren();let units=d.units||[];for(let key of jobNames){let u=units.find(x=>x.Id===key+'.service'),timer=units.find(x=>x.Id===key+'.timer');let active=u?.ActiveState==='activating'||(u?.ActiveState==='active'&&u?.SubState==='running'),failed=u?.ActiveState==='failed'||(u?.Result&&u.Result!=='success'&&u.Result!=='done'),r=add(p,'div',undefined,'job-tile '+(active?'job-running':'')),top=add(r,'div',undefined,'job-head');add(top,'b',key.replace(/^portfolio-|^mofid-/,''));tag(top,active?'RUNNING':failed?'FAILED':u?.LoadState==='not-found'?'NOT INSTALLED':u?.ActiveState||'UNKNOWN',active?'good':failed?'bad':'');if(active)add(r,'div',undefined,'indeterminate');else add(r,'div',undefined,'idle-track');add(r,'small',`Timer: ${timer?.ActiveState||'—'}`);add(r,'small',timer?.NextElapseUSecRealtime||'—')}}
function directTopology(p,d){p.replaceChildren();let probes=d.probe||{},m=probes.mcp||{},tn=probes.tunnel||{},f=add(p,'div',undefined,'flow');let nodes=[['Browser',d.units?.find(x=>x.Id==='mofid-browser.service')?.ActiveState],['MCP',m.http===406?'HTTP 406 · endpoint':m.reachable?'HTTP '+m.http:'OFFLINE'],['Tunnel',tn.ready===true&&tn.live===true?'READY':tn.reachable?'NOT READY':'OFFLINE']];nodes.forEach(([n,s],i)=>{let ok=(n==='Browser'&&s==='active')||(n==='MCP'&&m.http===406)||(n==='Tunnel'&&tn.ready===true&&tn.live===true);if(i)add(f,'div',undefined,'flow-edge '+(ok?'active':''));let z=add(f,'div',undefined,'flow-node '+(ok?'good':'bad'));add(z,'strong',n);add(z,'small',s||'UNKNOWN')});add(p,'small',t('HTTP 406 فقط پاسخ Endpoint محلی را تأیید می‌کند، نه صحت همه ابزارهای MCP.','HTTP 406 verifies local endpoint response, not all MCP tools.'));}
function trendPlot(p,series){p.replaceChildren();if(!series.length){empty(p,'No measurements');return}let W=480,H=100,L=5,R=35,cap=Math.max(1,...series.map(v=>v[1]));let s=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Measured one-minute load average'},p);let x=i=>L+i*(W-L-R)/Math.max(1,series.length-1),y=v=>H-10-v/cap*(H-25);for(let i=0;i<3;i++){let val=cap*i/2;svg('line',{x1:L,x2:W-R,y1:y(val),y2:y(val),class:'chart-grid'},s);svg('text',{x:W-R+3,y:y(val)+3,class:'chart-label'},s).textContent=fmt(val)}let d=series.map((v,i)=>(i?'L':'M')+x(i)+' '+y(v[1])).join(' ');if(series.length>1)svg('path',{d:d+` L${x(series.length-1)} ${H-10} L${x(0)} ${H-10}Z`,fill:'#8294ff',opacity:.12},s);svg('path',{d,stroke:'#8294ff','stroke-width':2,fill:'none'},s);svg('circle',{cx:x(series.length-1),cy:y(series.at(-1)[1]),r:3,fill:'#8294ff'},s);add(p,'small',`${series.length} ${t('نمونه در این نشست مرورگر','samples in this browser session')}`)}
function infraMetrics(p,d){p.replaceChildren();let m=d.machine||{},g=add(p,'div',undefined,'coverage-list');let gibs=v=>num(v)?v/1073741824:null;coverage(g,t('رم (GiB)','RAM (GiB)'),num(m.memory_total_bytes)&&num(m.memory_available_bytes)?gibs(m.memory_total_bytes-m.memory_available_bytes):null,gibs(m.memory_total_bytes),'teal');coverage(g,t('دیسک (GiB)','Disk (GiB)'),gibs(m.disk_used_bytes),gibs(m.disk_total_bytes),'amber');let stats=add(p,'div',undefined,'stat-inline');for(let [n,v] of [['CPU cores',m.cpu_count],['Load 1m',m.load_average?.[0]],['Load 5m',m.load_average?.[1]],['Load 15m',m.load_average?.[2]]]){let z=add(stats,'div');add(z,'small',n);add(z,'strong',fmt(v))}let ch=add(p,'div',undefined,'plot');if(num(m.load_average?.[0])){infraHistory.push([Date.now(),m.load_average[0]]);infraHistory=infraHistory.slice(-48)}trendPlot(ch,infraHistory)}
function syncUnits(d){for(let u of d.units||[]){let card=document.querySelector('[data-unit="'+CSS.escape(u.Id||'')+'"]');if(!card)continue;let state=card.querySelector('.unit-state');if(state){state.textContent=`${u.ActiveState} / ${u.SubState} · ${u.Result??''} · ${u.UnitFileState??''}`;state.className='unit-state '+(u.ActiveState==='failed'?'down':u.ActiveState==='active'?'up':'muted')}card.classList.toggle('running',u.ActiveState==='activating'||(u.ActiveState==='active'&&jobNames.includes(u.Id.replace('.service',''))&&u.SubState==='running'))}}
async function pollInfrastructure(){if(!me||!['admin','operator'].includes(me.role)||!['overview','services','market'].includes(view)||infraBusy)return;let p=document.querySelector('[data-jobs]'),q=document.querySelector('[data-direct-topology]'),m=document.querySelector('[data-infra-metrics]');if(!p&&!q&&!m)return;infraBusy=true;try{let d=await api('services');if(p?.isConnected)jobsContent(p,d);if(q?.isConnected)directTopology(q,d);if(m?.isConnected)infraMetrics(m,d);if(view==='services')syncUnits(d)}catch(e){if(p?.isConnected){p.replaceChildren();empty(p,e.message)}if(q?.isConnected){q.replaceChildren();empty(q,e.message)}}finally{infraBusy=false}}

async function render(){let id=++seq,c=$('content');$('title').textContent=view==='intelligence'?'ATLAS Intelligence':label(view);c.setAttribute('aria-busy','true');let root=el('div');try{
 if(view==='intelligence'){await intelligencePage(root)}
 else if(view==='monthly_financial'){await monthlyPage(root)}
 else if(view.startsWith('capital_')){let d=await api('capital-dashboard');capPage(root,d,view)}
 else if(view==='symbol'){let d=await api('symbol?key='+encodeURIComponent(selectedKey));symbolVisual(root,d)}
 else if(view==='services'){let d=await api('services');let g=add(root,'div',undefined,'atlas-grid');let x=panel(g,t('ارتباط سرویس‌ها','Service connectivity'),t('پروب مستقیم محلی','Direct local probe'),6);let top=add(x.c,'div');top.dataset.directTopology='1';directTopology(top,d);let y=panel(g,t('منابع سیستم','System resources'),t('اندازه‌گیری فعلی میزبان','Current host measurement'),6);let met=add(y.c,'div');met.dataset.infraMetrics='1';infraMetrics(met,d);jobsPanel(g,12);output(root,d.probe);for(let u of d.units){let r=add(root,'div',undefined,'unit '+(u.ActiveState==='activating'||(u.ActiveState==='active'&&u.Id.endsWith('.service')&&u.SubState==='running')?'running':''));r.dataset.unit=u.Id;let info=add(r,'div');add(info,'strong',u.Id);add(info,'p',`${u.ActiveState} / ${u.SubState} · ${u.Result??''} · ${u.UnitFileState??''}`,'unit-state muted');if(u.NextElapseUSecRealtime)add(info,'small',u.NextElapseUSecRealtime);let a=add(r,'div',undefined,'actions');if(me.role==='admin'&&u.LoadState==='loaded'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id))for(let cmd of (u.Id.endsWith('.timer')?['start','stop','restart','enable','disable']:['start','stop','restart'])){if(cmd==='stop'&&['portfolio-wal-keeper.service','mofid-browser.service'].includes(u.Id))continue;button(a,cmd,async()=>{if(!confirm(`${cmd} ${u.Id}?`))return;await perform('service',{action:cmd,unit:u.Id,confirm:u.Id});render()})}if(me.role==='admin'&&!['portfolio-control-center.service','portfolio-control-gateway.service','portfolio-control-broker.service','portfolio-auth-bridge.service','mofid-auth-web.service'].includes(u.Id)){button(a,t('تحلیل خطا','Log summary'),async()=>{let z=await api('journal-summary?unit='+encodeURIComponent(u.Id));output(r,z)})}}}
 else if(view==='portfolio'){add(root,'h2',t('گزارش ذخیره‌شده مفید','Cached Mofid report'));add(root,'p',t('این حساب مشترک مدیریتی است؛ قیمت زنده تأیید نشده است.','This is the administrative broker account; live prices are not verified.'),'muted');action(root,t('درخواست به‌روزرسانی','Request refresh'),'refresh_mofid');let d=await api('portfolio');portfolioVisual(root,d)}
 else if(view==='mcp_tools'){let d=await api('mcp-tools');card(root,t('ابزارهای ثبت‌شده','Registered tools'),d.count);for(let x of d.tools||[]){let z=add(root,'details');add(z,'summary',x.name);tree(z,x)}}
 else if(view==='auth'){add(root,'h2',t('مرکز ورود مفید','Mofid authentication center'));add(root,'p',t('موتور اصلی مفید حفظ شده است. رمز و OTP در لاگ ذخیره نمی‌شوند.','The existing authentication engine is retained. Passwords and OTPs are not logged.'));action(root,t('شروع ورود / اتصال مجدد','Start authentication / reconnect'),'start_auth');button(root,t('بررسی وضعیت','Check status'),()=>render());try{let d=await api('auth-status');card(root,'Authentication',d.status);if(d.status==='AUTHENTICATED'){button(root,t('فعال‌سازی جمع‌آوری خودکار داده','Enable automatic data collection'),async()=>{if(confirm(t('تایمرهای جمع‌آوری فعال شوند؟','Enable collection timers?'))){let r=await perform('collection',{action:'enable'});if(r)output(root,r)}})}if(d.status==='OTP_REQUIRED'&&d.challenge){formAction(root,t('تأیید کد پیامک','Confirm SMS code'),[['otp','password',t('کد OTP','OTP code')]],'otp',x=>({...x,challenge:d.challenge}),()=>render())}else if(d.status==='CREDENTIALS_UNAVAILABLE'){button(root,t('تنظیم رمز مفید','Configure broker credentials'),()=>navigate('settings'))}}catch(e){add(root,'p',e.message,'danger')}}
 else if(view==='users'){let users=await api('users');for(let u of users){let r=add(root,'div',undefined,'row');add(r,'span',u.name);add(r,'span',u.role+(u.mfa_enabled?' · MFA':''));button(r,t('تغییر رمز/نقش','Rotate password/role'),()=>{let f=add(root,'form');add(f,'h3',u.name);field(f,'new_password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']).value=u.role;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('rotate-user',{name:u.name,...Object.fromEntries(new FormData(f))});if(u.name===me.name)location.reload();else render()}catch(e){notice(e.message,'danger')}}})}let f=add(root,'form');add(f,'h3',t('کاربر جدید','New user'));field(f,'name');field(f,'password','password',t('رمز جدید','New password'),4);select(f,'role',['viewer','analyst','operator','admin']);let mf=add(f,'label',t('ورود دومرحله‌ای (اختیاری)','Two-factor authentication (optional)'));let mc=add(mf,'input');mc.type='checkbox';add(f,'button',t('ساخت کاربر','Create user'));f.onsubmit=async e=>{e.preventDefault();let password=await reauth();if(!password)return;try{let r=await api('users',{...Object.fromEntries(new FormData(f)),admin_password:password,mfa_enabled:mc.checked});if(r.mfa_setup_secret)setupMFA(r.mfa_setup_secret);f.reset();render()}catch(e){notice(e.message,'danger')}}}
 else if(view==='settings'){let d=await api('settings');output(root,d);for(let [k,v] of Object.entries(d.values)){let f=add(root,'form');add(f,'h3',k);let i=field(f,'value','number');i.value=v;add(f,'button',t('ذخیره','Save'));f.onsubmit=async e=>{e.preventDefault();try{await perform('settings',{key:k,value:Number(i.value)});render()}catch(e){notice(e.message,'danger')}}}formAction(root,t('تعویض اطلاعات ورود مفید','Rotate Mofid credentials'),[['broker_username','text','Mofid username'],['broker_password','password','Mofid password']],'credentials',null,()=>render());let keys=d.managed_configuration?.tunnel_secret_keys||[];if(keys.length){let f=add(root,'form');add(f,'h3',t('تعویض Token تونل','Rotate tunnel token'));select(f,'key',keys);field(f,'secret','password',t('Token جدید','New token'));add(f,'button',t('اعتبارسنجی و تعویض','Validate and rotate'));f.onsubmit=async e=>{e.preventDefault();try{await perform('tunnel-secret',Object.fromEntries(new FormData(f)));f.reset()}catch(e){notice(e.message,'danger')}}}add(root,'p',t('تغییر گواهی، آدرس عمومی، کلید SSH و ثبت مجدد Tunnel از عملیات امن مدیریتی میزبان است.','TLS certificate, public origin, SSH keys and tunnel enrollment are controlled host operations.'),'muted')}
 else if(view==='account'){formAction(root,t('تغییر رمز پنل','Change panel password'),[['new_password','password',t('رمز جدید','New password'),4]],'password',null,()=>location.reload())}
 else if(view==='audit'||view==='errors'){let d=await api(view);button(root,t('دانلود JSON','Download JSON'),()=>{let url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));let a=el('a');a.href=url;a.download=view+'.json';a.click();URL.revokeObjectURL(url)});for(let x of d){let r=add(root,'div',undefined,'unit');let g=add(r,'div');add(g,'strong',new Date(x.at*1000).toLocaleString());tree(g,x)}}
 else if(view==='search'){let q=$('search').value,n=q.toLowerCase();let groups=add(root,'div',undefined,'chart-toolbar');for(let b of $('nav').querySelectorAll('button[data-view]'))if(q&&(b.textContent.includes(q)||b.dataset.view.includes(n)))button(groups,b.textContent,()=>navigate(b.dataset.view));let d=await api('search?q='+encodeURIComponent(q)+'&offset='+searchOffset);let g=add(root,'div',undefined,'atlas-grid'),x=panel(g,t('نمادها','Market explorer'),`${fmt(d.total)} ${t('نماد','symbols')}`,12);for(let service of d.services||[])button(x.tools,service,()=>navigate('services'));table(x.c,d.items,[[t('نماد','Symbol'),symbolLink],['ISIN',s=>s.isin||s.key],[t('نوع دارایی','Asset group'),s=>s.asset_group],[t('نام','Name'),s=>s.name||s.company_name||'—']]);let nav=add(x.c,'div',undefined,'chart-toolbar');if(searchOffset>0)button(nav,t('قبلی','Previous'),()=>{searchOffset=Math.max(0,searchOffset-(d.items.length||100));render()});if(searchOffset+d.items.length<d.total)button(nav,t('بعدی','Next'),()=>{searchOffset+=d.items.length;render()})}
 else {data=await api('overview');showMeta(data.meta);if(view==='overview'){overviewVisual(root,data)}else if(view==='market'){let g=add(root,'div',undefined,'atlas-grid');let x=panel(g,t('پوشش بازار','Market coverage'),t('داده آخرین Snapshot','Latest snapshot'),5);let z=add(x.c,'div');z.dataset.coverage='1';coverageContent(z,data.sections.market||{});scannerPanel(g,7);heatPanel(g,'30',12);if(['admin','operator'].includes(me.role))jobsPanel(g,12);output(root,data.sections.market||{})}else{detailVisual(root,view,data.sections[view]||{})}}
 if(id===seq){c.replaceChildren(root);if(view==='overview'){pollCapital();pollCodalProgress();}if(['overview','market'].includes(view))livePoll();if(['overview','market','services'].includes(view))pollInfrastructure()}
 }catch(e){if(id===seq){c.replaceChildren();add(c,'p',e.message,'danger');button(c,t('تلاش مجدد','Retry'),()=>render())}}finally{if(id===seq)c.setAttribute('aria-busy','false')}}
function setLanguage(){document.documentElement.lang=lang;document.documentElement.dir=lang==='fa'?'rtl':'ltr';localStorage.setItem('cc-lang',lang);$('search').placeholder=t('جستجوی نماد، ISIN، بخش‌ها · Ctrl+K','Search symbols, ISIN, modules · Ctrl+K');$('logout').textContent=t('خروج','Logout');$('theme').textContent=t('تم','Theme');if(me){nav();render()}}
async function enter(){try{me=await api('me');$('login').hidden=true;$('shell').hidden=false;$('identity').textContent=me.name+' · '+me.role;setLanguage();navigate('overview');clearInterval(refreshTimer);refreshTimer=setInterval(()=>{if(me&&!document.querySelector('dialog[open]')){if(view==='intelligence')refreshIntelligence();if(['overview','market'].includes(view))pollOverview();if(view==='overview'){pollCapital();pollCodalProgress();}if(['overview','market','services'].includes(view))pollInfrastructure()}},1000*(me.refresh_seconds||15))}catch{me=null;$('login').hidden=false;$('shell').hidden=true}}
$('loginform').onsubmit=async e=>{e.preventDefault();try{await api('login',Object.fromEntries(new FormData(e.target)));e.target.reset();enter()}catch(e){$('loginerror').textContent=e.message}};
$('logout').onclick=async()=>{try{await api('logout',{})}finally{location.reload()}};
$('theme').onclick=displaySettings;v4Appearance();$('language').onclick=()=>{lang=lang==='fa'?'en':'fa';setLanguage()};
let timer;$('search').oninput=()=>{clearTimeout(timer);searchOffset=0;timer=setTimeout(()=>navigate('search'),250)};document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('search').focus()}});$('menu-toggle').onclick=()=>document.body.classList.toggle('menu-open');$('refresh-now').onclick=()=>render();setLanguage();enter();


let intelligenceBusy=false;
async function refreshIntelligence(){if(intelligenceBusy||document.hidden||view!=='intelligence')return;let p=document.querySelector('#intel-board');if(!p)return;intelligenceBusy=true;try{let d=await api('intelligence');if(view==='intelligence'&&p.isConnected)paintIntelligence(p,d)}catch(e){let z=p.querySelector('.intel-status');if(z)z.textContent='خطای دریافت: '+e.message}finally{intelligenceBusy=false}}
async function intelligencePage(root){let p=add(root,'section',undefined,'intel-board');p.id='intel-board';paintIntelligence(p,await api('intelligence'))}
function paintIntelligence(p,d){p.replaceChildren();let top=add(p,'div',undefined,'intel-hero');add(top,'h2','مرکز تصمیم‌گیری بازار');add(top,'p','تحلیل پژوهشی • ثبت سفارش فقط توسط شما');add(top,'div',`${d.status||'UNAVAILABLE'} · ${d.generated_at||'—'}`,'intel-status');let g=add(p,'div',undefined,'grid');for(let [k,v] of [['نمادها',d.coverage?.instruments],['تاریخچه آماده',d.coverage?.history_ready],['سرعت نماد / ثانیه',d.operations?.symbols_per_second],['معاملات ثبت‌شده',d.history_inventory?.transactions]])card(g,k,v);let mid=add(p,'div',undefined,'intel-columns');let a=add(mid,'section',undefined,'intel-panel');add(a,'h3','جهت بازار · بازده ۲۰ جلسه');donut(a,[['مثبت',d.breadth?.positive],['منفی',d.breadth?.negative]]);let b=add(mid,'section',undefined,'intel-panel');add(b,'h3','هشدارهای پرتفوی');for(let x of d.positions||[]){let z=add(b,'div',undefined,'row');add(z,'strong',x.symbol);add(z,'span',pct(x.return_percent),x.return_percent<0?'down':'up');add(z,'span',({REVIEW_PROFIT:'بررسی سیو سود',REVIEW_LOSS:'بررسی حد ضرر',MONITOR:'پایش'})[x.alert]||x.alert)}let q=add(p,'section',undefined,'intel-panel');add(q,'h3','بررسی دارایی‌ها');table(q,d.positions||[],[['نماد',x=>x.symbol],['تعداد',x=>x.quantity,'num'],['ارزش ریال',x=>x.value_irr,'num'],['بازده',x=>x.return_percent,'pct'],['تعداد قابل بررسی',x=>x.review_quantity,'num']]);let w=add(p,'section',undefined,'intel-panel');add(w,'h3','دیده‌بان پژوهشی سهام');add(w,'p','امتیاز ابتکاری روند و ریسک؛ نه سیگنال خرید یا پیش‌بینی سود','muted');table(w,d.watchlist||[],[['نماد',x=>x.symbol],['امتیاز',x=>x.score,'num'],['قیمت ذخیره‌شده',x=>x.price_irr,'num'],['بازده ۲۰ جلسه',x=>x.momentum,'pct'],['نوسان سالانه',x=>x.risk,'pct'],['روند',x=>{let e=el('span',x.series.slice(-12).map(v=>'▁▂▃▄▅▆▇█'[Math.min(7,Math.max(0,Math.floor((v-Math.min(...x.series))/(Math.max(...x.series)-Math.min(...x.series)||1)*7)))]).join(''),'intel-spark');return e}]]);let o=add(p,'section',undefined,'intel-panel');add(o,'h3','اختیار معامله · موجودی داده');table(o,d.options_inventory||[],[['نماد',x=>x.symbol],['قیمت',x=>x.quote?.last,'num'],['بازده ۲۰ جلسه',x=>x.metrics?.momentum20,'pct']]);add(o,'p','ارزش‌گذاری قرارداد و پیشنهاد اعتبار تا تکمیل داده معتبر فعال نیست.','muted');}
const baseIntelligencePaint=paintIntelligence;
paintIntelligence=function(p,d){baseIntelligencePaint(p,d);let a=add(p,'section',undefined,'intel-panel');add(a,'h3','یادگیری شخصی · FIFO پژوهشی');add(a,'p','سود تخمینی معاملات بسته؛ بدون تطبیق نهایی حساب','muted');table(a,d.learning?.symbols||[],[['نماد',x=>x.symbol],['فروش بسته',x=>x.closed_sales,'num'],['موفق',x=>x.wins,'num'],['سود ریال',x=>x.profit_irr,'num']]);let b=add(p,'section',undefined,'intel-panel');add(b,'h3','شباهت وضعیت فعلی به نمادهای سودده');table(b,d.similarities||[],[['نماد',x=>x.symbol],['مشابه',x=>x.similar_to],['فاصله آماری',x=>x.distance,'num'],['قیمت ریال',x=>x.price_irr,'num']]);let c=add(p,'section',undefined,'intel-panel');add(c,'h3','نوسان غیرعادی · نه اثبات دستکاری');table(c,d.anomalies||[],[['نماد',x=>x.symbol],['مومنتوم',x=>x.momentum,'pct'],['نوسان',x=>x.volatility,'pct']]);let e=add(p,'section',undefined,'intel-panel');add(e,'h3','سناریوی تخصیص اعتبار (ریال)');let input=add(e,'input');input.type='number';input.min='0';input.value=sessionStorage.getItem('atlasScenario')||'0';let result=add(e,'div');function calc(){sessionStorage.setItem('atlasScenario',input.value);result.replaceChildren();let budget=Math.max(0,Number(input.value)||0);let rows=(d.watchlist||[]).filter(x=>x.price_irr>0).slice(0,5).map(x=>{let q=Math.floor(budget/5/x.price_irr);return {...x,q,value:q*x.price_irr}});table(result,rows,[['نماد پژوهشی',x=>x.symbol],['تعداد فرضی',x=>x.q,'num'],['مبلغ فرضی',x=>x.value,'num']]);}input.oninput=calc;calc();add(e,'p','تقسیم مساوی فرضی؛ نه توصیه خرید، بدون کارمزد و اعتبارسنجی نقدشوندگی','muted');let f=add(p,'section',undefined,'intel-panel');add(f,'h3','وضعیت منابع و محدودیت‌ها');for(let [k,v] of Object.entries(d.source_status||{})){let r=add(f,'div',undefined,'row');add(r,'strong',k);add(r,'span',v);}};

const previousDecisionPaint=paintIntelligence;
paintIntelligence=function(p,d){previousDecisionPaint(p,d);let lab=d.decision_lab||{};let a=add(p,'section',undefined,'intel-panel decision-lab');p.insertBefore(a,p.children[1]);add(a,'h3','آزمایشگاه تصمیم • پژوهشی');add(a,'p','سناریوهای عددی، نه دستور معامله؛ هزینه فرضی رفت و برگشت ۱٫۵٪','muted');let g=add(a,'div',undefined,'grid');card(g,'نماد بررسی شده',lab.candidate_count);card(g,'نامزد بررسی',lab.review_count);card(g,'وضعیت منابع',lab.context_status);let x=add(a,'section');add(x,'h3','بررسی سیو سود و حد ضرر');table(x,lab.positions||[],[['نماد',r=>r.symbol],['وضعیت',r=>({REVIEW_PROFIT:'بررسی سیو سود',REVIEW_LOSS:'بررسی حد ضرر',WAIT:'انتظار'})[r.status]],['تعداد فرضی',r=>r.quantity_scenario,'num'],['قیمت ریال',r=>r.price_irr,'num'],['مبلغ ناخالص',r=>r.gross_irr,'num']]);let y=add(a,'section');add(y,'h3','شواهد تاریخی پنج جلسه‌ای');table(y,lab.candidates||[],[['نماد',r=>r.symbol],['وضعیت',r=>r.status==='WAIT'?'انتظار':'بررسی'],['نمونه',r=>r.evidence.samples,'num'],['بازده خالص میانگین',r=>r.evidence.mean_net_percent,'pct'],['حد پایین نرخ موفقیت',r=>{let b=el('progress');b.max=1;b.value=r.evidence.win_lower_bound;return b}],['حد ضرر فرضی',r=>r.stop_irr,'num'],['هدف فرضی',r=>r.target_irr,'num']]);let z=add(a,'section');add(z,'h3','ارزش‌گذاری اختیار • مدل اروپایی بدون سود نقدی');table(z,lab.options||[],[['نماد',r=>r.symbol],['وضعیت',r=>r.status==='MODEL_SCENARIO'?'سناریوی مدل':'اطلاعات قرارداد ناقص'],['ارزش نظری',r=>r.fair_irr,'num'],['قیمت بازار',r=>r.premium_irr,'num'],['دلتا',r=>r.delta,'num'],['روز باقی‌مانده',r=>r.days,'num']]);add(a,'p','اخبار، ارز و پیام ناظر: '+(lab.context_status==='NO_VERIFIED_FEED'?'منبع معتبر متصل نیست':'داده ورودی اپراتور؛ تأیید مستقل نشده'),'muted');};

const contextPaint=paintIntelligence;
paintIntelligence=function(p,d){contextPaint(p,d);let a=add(p,'section',undefined,'intel-panel');p.insertBefore(a,p.children[1]);add(a,'h3','مرکز هشدار و منابع بازار');let c=d.live_context||{};table(a,Object.entries(c.sources||{}),[['منبع',x=>x[0]],['وضعیت',x=>x[1].status]]);table(a,d.integrated_decision?.alerts||[],[['نماد',x=>x.symbol],['هشدار',x=>x.type],['تعداد',x=>x.quantity],['قیمت ریال',x=>x.price_irr]]);for(let n of c.sources?.news?.items||[])add(a,'p',n.title);};

const unifiedPreviousPaint=paintIntelligence;
paintIntelligence=function(p,d){unifiedPreviousPaint(p,d);const u=d.unified||{};const a=add(p,'section',undefined,'intel-panel atlas-unified');p.insertBefore(a,p.children[1]);add(a,'h3','مرکز تصمیم یکپارچه');add(a,'p','سناریوی پژوهشی؛ بدون ثبت سفارش. داده کهنه یا ناقص = انتظار.','muted');const g=add(a,'div',undefined,'grid');card(g,'فرصت قابل بررسی',u.eligible_count??0);card(g,'وضعیت',d.status);card(g,'هشدار',d.integrated_decision?.alerts?.length??0);const candidates=(u.candidates||[]).filter(r=>r.status==='REVIEW_CANDIDATE'&&d.status==='FRESH_RESEARCH');let input=add(a,'input');input.type='number';input.min='0';input.max='1000000000000';input.value=sessionStorage.getItem('atlasUnifiedBudget')||'0';input.setAttribute('aria-label','اعتبار جدید به ریال');add(a,'p','اعتبار جدید (ریال)؛ سقف هر نماد ۲۰٪، ریسک فرضی ۱٪ کل اعتبار، سقف ۰٫۱٪ ارزش معاملات مشاهده‌شده.','muted');let out=add(a,'div');function render(){out.replaceChildren();let budget=Math.min(1e12,Math.max(0,Number(input.value)||0));sessionStorage.setItem('atlasUnifiedBudget',String(budget));let rows=candidates.slice(0,5).map(r=>{let price=r.price_irr;let q=Math.max(0,Math.floor(Math.min(budget*.2/(price*1.0075),budget*.01/(price*.03),r.turnover_irr*.001/price)));return {...r,q,cost:Math.ceil(q*price*1.0075)}});table(out,rows,[['نماد',r=>r.symbol],['تعداد فرضی',r=>r.q,'num'],['قیمت ریال',r=>r.price_irr,'num'],['مبلغ با هزینه فرضی',r=>r.cost,'num'],['حد ضرر',r=>r.stop_irr,'num'],['هدف',r=>r.target_irr,'num']]);add(out,'p','مانده تخصیص‌نیافته: '+fmt(Math.max(0,budget-rows.reduce((s,r)=>s+r.cost,0)))+' ریال','muted');}input.oninput=render;render();let b=add(a,'section');add(b,'h3','دلایل انتظار');table(b,(u.candidates||[]).filter(r=>r.status==='WAIT').slice(0,20),[['نماد',r=>r.symbol],['شرط احراز نشده',r=>r.failed_gates.join(' · ')]]);};

const executionPreviousPaint=paintIntelligence;
paintIntelligence=function(p,d){executionPreviousPaint(p,d);const e=d.execution_review||{};const a=add(p,'section',undefined,'intel-panel');p.prepend(a);add(a,'h3','تطبیق اجرا و کنترل نقدشوندگی');add(a,'p','داده اجرای واقعی اختیار و عمق سفارش هنوز تأیید نشده است. هیچ پیش‌نویس اجرایی صادر نمی‌شود.','muted');const g=add(a,'div',undefined,'grid');card(g,'قرارداد مشاهده‌شده',e.option_universe_observed??'—');card(g,'قرارداد تأییدشده',e.verified_contracts??'—');card(g,'سود قطعی اختیار','تأیید نشد');card(g,'اعتبار اختصاصی','اعلام نشده');add(a,'h4','آمار جلسات واقعی سهام');table(a,(e.equity_session_stats||[]).slice(0,100),[['نماد',r=>r.symbol],['جلسات',r=>r.sessions,'num'],['مثبت',r=>r.positive_days,'num'],['طولانی‌ترین افت',r=>r.longest_red_streak,'num'],['افت جاری',r=>r.current_red_streak,'num'],['برگشت مثبت',r=>r.positive_rebounds,'num']]);};
const sessionPreviousPaint=paintIntelligence;
paintIntelligence=function(p,d){sessionPreviousPaint(p,d);const e=d.execution_review||{},s=e.session||{};const a=add(p,'section',undefined,'intel-panel');p.prepend(a);add(a,'h3','کنترل جلسه و تطبیق گزارش');add(a,'p',s.paused?'جلسه متوقف شده است':'وضعیت جلسه: '+(s.date||'تأیید نشد'));add(a,'p','بودجه اختصاصی (تومان): '+(s.budget_toman??'تعیین نشده'));add(a,'p','منبع: '+(e.source||'تأیید نشد'));add(a,'p','وضعیت تطبیق: '+(e.status||'تأیید نشد'));};
