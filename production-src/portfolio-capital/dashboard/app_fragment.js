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

function capTop(root,d){
 root.replaceChildren();
 capTsetmcProgress(root,d);
 let p=panel(root,t('برجسته‌ترین مشاهدات پژوهشی بازار','Leading research observations'),t('مرتب‌سازی بازده مثبت ۵ مشاهده اخیر؛ نه رتبه خرید','Positive 5-observation historical return; not a buy ranking')).c;
 capNotice(p,d);
 if(d.status!=='RESEARCH_ONLY'){empty(p,t('گزارش تازه پژوهش موجود نیست','Fresh research report unavailable')+' · '+d.status);return}
 let g=add(p,'div',undefined,'atlas-grid');
 for(let [path,identity] of [['ESTABLISHED_RESEARCH','PRIMARY_EQUITY_CANDIDATE'],['EMERGING_RESEARCH','PRIMARY_EQUITY_CANDIDATE'],['ESTABLISHED_RESEARCH','FUND_RESEARCH'],['EMERGING_RESEARCH','FUND_RESEARCH']]){
  let x=panel(g,capLabel(capitalPathLabels,path)+' · '+capLabel(capitalIdentityLabels,identity),t('حداکثر ۵ نماد · داده جاری بدون شکاف مشاهده‌شده','Up to 5 · current, no observed gaps'),6);
  table(x.c,d.top?.[path]?.[identity]||[],[[t('نماد','Symbol'),symbolLink],[t('بازده ۵ مشاهده','5-observation return'),r=>r.return_5,'pct'],[t('کندل','Bars'),r=>r.observed_bars,'num']]);
 }
 button(p,t('همه فرصت‌های پژوهشی','All research opportunities'),()=>navigate('capital_emerging'));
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
