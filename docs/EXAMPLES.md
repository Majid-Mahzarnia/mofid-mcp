# Example prompts and responses | نمونه پرامپت و پاسخ

All examples below are illustrative, not actual MCP transcripts. No real account data, prices, balances, quantities, returns, symbols or identifiers are shown. Placeholders are not measurements. / تمام نمونه‌ها ساختگی هستند و خروجی واقعی ابزار یا اطلاعات حساب نیستند. مقادیر با جای‌نگهدار نمایش داده شده‌اند.

## 1. Portfolio overview | وضعیت پرتفوی
**Prompt (FA):** آخرین گزارش معتبر پرتفوی مفید من را بخوان؛ تاریخ گزارش، ارزش دارایی‌ها، سود و زیان و محدودیت داده‌ها را مشخص کن.
**Prompt (EN):** Read my latest valid Mofid portfolio report. Summarize its date, holdings value, profit/loss and data limitations.

**Illustrative response | نمونه پاسخ:**
| Field / فیلد | Example / نمونه |
|---|---|
| Report timestamp / زمان گزارش | [REPORT_TIMESTAMP] |
| Portfolio value / ارزش پرتفوی | [MASKED] |
| Profit/loss / سود و زیان | [MASKED] |
| Data source / منبع | Cached Mofid report / گزارش ذخیره‌شده |
| Freshness / تازگی | [VERIFY_TIMESTAMP] |

Use `get_mofid_report`; do not use the demo `get_portfolio` as real account data. / ابزار نمایشی را با گزارش واقعی اشتباه نگیرید.

## 2. Holdings analysis | تحلیل ترکیب دارایی
**Prompt (FA):** بر اساس آخرین گزارش، ترکیب دارایی و تمرکز پرتفوی را بررسی کن. اگر اطلاعات کافی نیست صریح بگو و هیچ سفارشی ثبت نکن.
**Prompt (EN):** Analyze allocation and concentration using the latest report. State missing information explicitly and do not place orders.

**Illustrative response:**
| Asset / دارایی | Allocation / سهم | Observation / مشاهده |
|---|---|---|
| [ASSET_A] | [MASKED] | [ASSESSMENT_PENDING] |
| [ASSET_B] | [MASKED] | [ASSESSMENT_PENDING] |

Concentration cannot be assessed until verified holdings and valuations are available. / نتیجه قطعی نیازمند داده معتبر است.

## 3. Refresh | به‌روزرسانی
**Prompt (FA):** درخواست به‌روزرسانی گزارش بده و وضعیت آن را بررسی کن. اگر گزارش تازه آماده نیست، از گزارش قدیمی به عنوان داده زنده استفاده نکن.
**Prompt (EN):** Request a portfolio refresh and check its status. Do not present an older report as live data.

**Illustrative response:** Refresh requested / درخواست ثبت شد؛ status / وضعیت: [STATUS_FROM_TOOL]; last valid report / آخرین گزارش معتبر: [TIMESTAMP]. Completion is not confirmed until the tool reports success.

Tools: `refresh_mofid_report`, `get_mofid_refresh_status`.

## 4. Transaction history | تاریخچه معاملات
**Prompt (FA):** اگر تاریخچه معاملات در گزارش موجود است، خریدها و فروش‌ها را تفکیک کن و موارد ناقص را مشخص کن.
**Prompt (EN):** If transaction history is available in the report, separate buys and sells and flag incomplete records.

**Illustrative response:**
| Asset / دارایی | Side / جهت | Quantity / تعداد | Amount / مبلغ |
|---|---|---|---|
| [ASSET_A] | BUY | [MASKED] | [MASKED] |
| [ASSET_B] | SELL | [MASKED] | [MASKED] |

If history is unavailable, state that rather than inventing transactions. / اگر تاریخچه موجود نیست، معامله ساختگی تولید نکنید.

## 5. Market research | تحلیل بازار (experimental / آزمایشی)
**Prompt (FA):** اگر خروجی اسکن مستقل بازار موجود است، نامزدهای کوتاه‌مدت را بر اساس شاخص‌های موجود مقایسه کن و محدودیت تحلیل را توضیح بده.
**Prompt (EN):** If a standalone market scan result is available, compare short-term candidates using available indicators and explain limitations.

**Illustrative response:**
| Candidate / نامزد | RSI | EMA | ATR | Momentum |
|---|---|---|---|---|
| [CANDIDATE_A] | [MASKED] | [MASKED] | [MASKED] | [MASKED] |

The scanner is standalone and experimental, not a confirmed MCP tool. No historical backtest or buy/sell recommendation is implied. / اسکنر مستقل و آزمایشی است؛ نتیجه به معنای توصیه خرید یا فروش نیست.

## 6. Order placement | ثبت سفارش (roadmap / نقشه راه)
**Prompt (FA):** آیا می‌توانی برای من سفارش ثبت کنی؟
**Prompt (EN):** Can you place an order for me?

**Illustrative response:** Order execution is not implemented in this alpha. No order has been submitted. / ثبت سفارش در این نسخه پیاده‌سازی نشده و هیچ سفارشی ارسال نشده است.
