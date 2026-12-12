> Recorded verbatim from the owner (2026-12-12). Section 12 is out of date: the current state is in `docs/DEVELOPMENT_STATUS.md` (CP-044, app 0.29.0). The detailed, repository-grounded execution plan is `docs/MASTER_PLAN_V1_EXECUTION.md`.

# THANOS AI — ماستەر پلانی تەواو
**وەشان:** 1.0  
**بەروار:** 2026-12-12  
**ڕیپۆ:** [hamahasan441-png/ThanosAi](https://github.com/hamahasan441-png/ThanosAi)  
**زمانی جێبەجێکردن بۆ ئەجێنت:** ئینگلیزی (بەشی کۆتایی · پرۆمپتی Claude)  
**زمانی پلانی خاوەن:** کوردی (Sorani)

---

## ناوەڕۆک

1. [بینین و ئامانج](#1-بینین-و-ئامانج)
2. [یاساکانی نەگۆڕ](#2-یاساکانی-نەگۆڕ)
3. [لۆگین و خاوەندارێتی](#3-لۆگین-و-خاوەندارێتی)
4. [داتا و سەرچاوە](#4-داتا-و-سەرچاوە)
5. [ئۆتۆنۆمی، گریمانە، ستراتیج](#5-ئۆتۆنۆمی-گریمانە-ستراتیج)
6. [ڕاپۆرتی پیشەیی](#6-ڕاپۆرتی-پیشەیی)
7. [ڕوکار · ڕەنگ · ڕوکار · ئەنیمەیشن](#7-ڕوکار--ڕەنگ--ڕوکار--ئەنیمەیشن)
8. [ئەوەی نابێت بیربچێت](#8-ئەوەی-نابێت-بیربچێت)
9. [کارەکان بە ڕیز (WP0–WP10)](#9-کارەکان-بە-ڕیز-wp0wp10)
10. [دەرەوەی ئاسۆ](#10-دەرەوەی-ئاسۆ)
11. [پێوەری سەرکەوتن](#11-پێوەری-سەرکەوتن)
12. [دۆخی ئێستای ڕیپۆ (کورت)](#12-دۆخی-ئێستای-ڕیپۆ-کورت)
13. [پرۆمپتی جێبەجێکردن بۆ Claude](#13-پرۆمپتی-جێبەجێکردن-بۆ-claude)

---

## 1. بینین و ئامانج

THANOS ببێتە **سیستەمێکی ئۆتۆنۆمی توێژینەوەی بازاڕ** کە:

- لەسەر **مۆبایل** کار بکات **بێ یوزەر و پاس و لۆگین**
- **هەر ئامرازێک** (FX، کانزا، کریپتۆ) بگرێتەوە — نەک تەنها گۆڵد
- **خۆی** داتای مێژوویی بهێنێت و **باشترین سەرچاوە** دیاری بکات
- گریمانە **دروست بکات** و گریمانەی بەکارهێنەر **وەربگرێت**
- ستراتیج و گریمانە **تاقی بکاتەوە**
- ڕاپۆرتی **باش و خراپ** بدات: سەرکەوتن، ڕیسک، drawdown، تێچوون، هەموو داتا
- **گراف و چارت و وێنە**ی پیشەیی هەبێت
- هەوڵی **باشتربوون** بدات (بێ ترەیدی پارەی ڕاستەقینە)
- **هیچ شتێکی پێشووی ڕیپۆ لەناو نەچێت** — تەنها درێژکردنەوە و بەرهەمهێنان

### نموونەی سەرکەوتن (Acceptance example)

بەکارهێنەر (یان سیستم) دەڵێت:

> «١ ساڵ XAUUSD / EURUSD / BTCUSDT لە M5 تاقی بکە»

سیستم دەگەڕێتەوە:

| بەش | ناوەڕۆک |
|-----|---------|
| داتا | سەرچاوە، ژمارەی بار، بۆشایی، hash، کوالیتی |
| ئەدا | win rate، max drawdown، expectancy، profit factor، … |
| ڕیسک | risk per trade، limit hits، exposure |
| تێچوون | measured spread یان «unavailable» + label |
| وێنە | equity curve، drawdown، price+entries (sample) |
| بڕیار | `HISTORICAL ONLY` / `PAPER ELIGIBLE` / `NOT LIVE` |
| Share | وێنەی PNGی کارتی ئەنجام |

---

## 2. یاساکانی نەگۆڕ

1. **Live trading / ئۆردەری بروکەر لەسەر پارەی ڕاستەقینە داخراو دەمێنێتەوە.**  
   `THANOS_LIVE_TRADING_ENABLED=true` دەبێت startup ڕەت بکاتەوە.
2. **Embedded (مۆبایلی کەسی): بێ لۆگین، بێ یوزەر، بێ پاس.**
3. **Extend-only:** مۆدیولەکانی پێشوو مەسڕە و جێگرەوەی گەورە مەدروستە.  
   (Quant، Focus، Infinity، AMQI، Strategy DNA، Phase 13، Observatory، Embedded)
4. **دەروازە ئامارییەکان دابەزێنە مەکە**  
   (purged CV، holdout budget، BH correction، adversarial، M9/M15).
5. **ژمارە تەنها لە ڕاپۆرتی پاشەکەوتکراو**؛ UI حیسابی «ڕاستی دووەم» مەکات.
6. **داتای partial وەک complete تۆمار مەکە**؛ بێ probeی سەرکەوتوو ئامراز زیاد مەکە.
7. **شکست و سەرکەوتن هەمان گرنگی**یان هەبێت لە UI و ڕاپۆرتدا.
8. **قازانجی دروێنەکراو / بانگەشەی profitability مەکە.**

---

## 3. لۆگین و خاوەندارێتی

### Embedded (ئەپی مۆبایل · ئامانجی سەرەکی)

| بابەت | بڕیار |
|-------|--------|
| Login screen | **نەبێت** |
| Username / password | **پێویست نین** |
| Owner | auto-bootstrapی ناوخۆیی کاتێک یەکەم جار دەست پێدەکات |
| کردنەوەی ئەپ | ڕاستەوخۆ → شاشەی **Cmd** (دوای Backend: running) |
| Provider API keys | ئارەزوومەندانە؛ Keystore؛ بێ کیشیش توێژینەوەی offline کارا دەبێت |
| گوێگر | تەنها `127.0.0.1` (loopback) |

### Remote (سێرڤەر · ئەگەر هەبێت)

- ئەگەر API تەنها لە loopback/VPN بێت: دەتوانرێت سادە بکرێت.
- ئەگەر لە تۆڕی دەرەکی دەستپێبگات: auth دەمێنێتەوە (session / token).
- **لەم پلانەدا گرنگی جێبەجێکردن = مۆبایلی کەسی بێ لۆگین.**

### کاری تەکنیکی (WP0)

- `auth_mode` بۆ Embedded: `local_owner` یان یەکسان بە «disabled on loopback only».
- لابردنی اجباری شاشەی login لە flavorی `embedded`.
- پاراستنی ڕێچکەی ئاسایش بۆ Remote ئەگەر هێشتا بەکاردێت.
- هیچ نهێنییەک لە لۆگ یان UIدا پیشان مەدرێت.

---

## 4. داتا و سەرچاوە

### 4.1 هەر ئامرازێک

- FX (EURUSD، GBPUSD، USDJPY، …)
- کانزا (XAUUSD، XAGUSD، …)
- کریپتۆ (BTCUSDT، ETHUSDT، …)
- تەنها ئەوانەی لە registryدان **دوای probeی سەرکەوتوو**

### 4.2 Source Ranker — باشترین سەرچاوە

| پێویستی | سەرچاوەی پێشەکی | جێگرەوە / تێبینی |
|---------|-----------------|------------------|
| FX / کانزا + spread یان tick | **Dukascopy ticks** | Dukascopy candles (بێ measured spread) |
| کریپتۆ + volume/flow | **Binance** | — |
| مێژووی کورت / backup | **Kraken** (≈٧٢٠ بار) | درێژی سنووردار لە ڕاپۆرتدا بنووسرێت |
| پشکنینی نرخ | **ECB** | تەنها crosscheck — سەرچاوەی نرخ نییە |
| بروکەری خۆت | **MT5 export / bridge read-only** | داهاتوو؛ EA compile |

**یاساکان:**

1. بێ probeی سەرکەوتوو → ئامراز زیاد مەبێت.  
2. یەک سەرچاوە → لە ڕاپۆرتدا `single_source: true` + هۆکار.  
3. دوو سەرچاوە → `crosscheck`؛ جیاوازی ڕاپۆرت بکرێت.  
4. partial acquisition → `resume`؛ وەک complete تۆمار مەکرێت.  
5. FX: **session calendar** (کۆتایی هەفتە ≠ داتای تێکچوو).

### 4.3 Acquire (هێنانی مێژوو)

- داوا: ئامراز + تایمفرەیم + ماوە (`1y` یان from–to)
- Workflowی هەبوو: chunk، checkpoint، backoff، `Retry-After`
- ڕێز لە Dukascopy 503 / rate limit
- Provenance: raw hash، سەرچاوە، کوالیتی، missing bars
- Research focus (تا ٣ ئامراز+TF): ئۆتۆنۆمی بێ focus **ڕەت** دەکرێتەوە

---

## 5. ئۆتۆنۆمی، گریمانە، ستراتیج

### 5.1 تواناکان

| توانا | وردەکاری |
|-------|----------|
| گریمانەی سیستم | لە داتا: regime، physics، flow، equation، motif، … |
| گریمانەی بەکارهێنەر | دەق یان فۆرم → formalize → **هەمان نەردەبان**ی سیستم |
| Test bench | «ئەم گریمانە / ستراتیجە تاقی بکە» + progressی live |
| Programme | scan → hypothesize → pre-register → verify لەسەر باری نوێ → Strategy DNA ئەگەر robust |
| باشتربوون | negative knowledge؛ mutation/crossover تەنها لە robust؛ M16 proposal (مرۆڤ پەسەند دەکات؛ سیستم apply ناکات) |
| Paper | تەنها دوای `paper_eligible` |
| Live | **هەرگیز** لەم قۆناغەدا |

### 5.2 نەردەبانی دەروازە (بەرز مەهێڵە، دانەبەزێنە)

```
داتا → backtest → statistical → adversarial
    → walk-forward → holdout → cost-robust
    → paper_eligible → (داهاتوو: human review → live)
```

### 5.3 Focus

- تا ٣ ئامانج (جووت + تایمفرەیم)
- بێ focus: ئۆتۆنۆمی و cycleی خۆکار **ڕەت** + CTAی «Focus دابنێ»
- لەگەڵ focus: programme دەتوانێت بەردەوام بێت (دوای holdout retirementی مرۆڤ بۆ خولی داهاتوو)

---

## 6. ڕاپۆرتی پیشەیی

هەر تێستێک → **ڕاپۆرتێکی نەگۆڕ** (hash / reproducibility handle).

### 6.1 داتا
- سەرچاوە(کان)، best source reason
- ژمارەی بار، بۆشایی، session gaps
- کوالیتی، lineage، raw hash
- `single_source` / `crosschecked`

### 6.2 ئەدا
- net/gross (simulated)، max drawdown
- win rate، profit factor، expectancy
- average trade، consecutive losses
- time in market، exposure

### 6.3 ڕیسک
- risk per tradeی بەکارهاتوو
- limit hits (fail-closed rules)
- open risk / correlation notes ئەگەر هەبێت

### 6.4 تێچوون
- measured spread (ئەگەر tick هەبێت)
- ئەگەر نا: `spread: unavailable` (نەک مەزەندەی بێ نیشانە)
- commission / slippage: **labeled assumptions**

### 6.5 وێنە
- Equity curve
- Drawdown (underwater)
- Price + entry/exit (sample ئەگەر زۆر بێت)
- Regime strip (ئەگەر ئەنجام هەبێت)
- PnL / return histogram (ئەگەر گونجاو بێت)

### 6.6 Verdict
- `HISTORICAL ONLY`
- `PAPER ELIGIBLE`
- `NOT LIVE` (هەمیشە ڕوون بێت کە live ناکرێت)

### 6.7 Share
- کارتی ئەنجام → PNG لە مۆبایل

---

## 7. ڕوکار · ڕەنگ · ڕوکار · ئەنیمەیشن

**ناوی ئاراستە:** THANOS Command (Command Desk)

### 7.1 ڕەنگ

| ڕۆڵ | هێکس |
|-----|------|
| Background | `#0B0E14` |
| Surface | `#12161F` |
| Card | `#1A2030` |
| Border | `#2A3344` |
| AI / Running | Cyan `#3DE0FF` |
| CTA / Focus | Gold `#D4AF37` |
| Success | `#3DDC97` |
| Fail / Warn | `#FF6B6B` |
| Text primary | `#E8EEF7` |
| Text muted | `#8B97AB` |

یاسا: ڕەنگی درەوشاوە تەنها بۆ **دۆخ** و **CTA** — نە بۆ هەموو دەق.

### 7.2 پێکهاتەی مۆبایل

```
┌─────────────────────────────┐
│  [Focus: XAUUSD M5]  [● AI] │
├─────────────────────────────┤
│                             │
│     ناوەڕۆکی تاب (scroll)   │
│                             │
├─────────────────────────────┤
│ Cmd  Data  Lab  Graph  Imp  │
└─────────────────────────────┘
```

### 7.3 پێنج تاب

| تاب | ناوەڕۆک |
|-----|---------|
| **Cmd** | Focus chip؛ Robust / Rejected / Running؛ دوگمەی Run؛ دۆخی Backend؛ دوا ڕاپۆرت |
| **Data** | لیستی ئامراز؛ best source؛ Acquire؛ progress؛ کوالیتی |
| **Lab** | داواکاری تێست (ئامراز+TF+ماوە+گریمانە/ستراتیج)؛ progress؛ Result cards |
| **Graph** | Knowledge graph؛ فلتەر (robust/rejected/user/system) |
| **Improve** | ناردنی گریمانە؛ لیستی شکست؛ mutation؛ ئاگاداری NOT LIVE |

### 7.4 بۆشایی و کارت

- لێواری شاشە: **16dp**
- نێوان کارت: **12dp**
- نێوان بەش: **24dp**
- ناوەوەی کارت: **16dp**
- گۆشە: **16–20dp**
- CTA سەرەکی: بەرزی **52dp**

جۆری کارت:
- **MetricCard** — ژمارەی گەورە + ناونیشان + caveat
- **ResultCard** — verdict + مەتریک + thumbnailی equity
- **InstrumentCard** — سمبۆل + source + quality
- **JobCard** — progress + قۆناغ

### 7.5 ئەنیمەیشن

| شوێن | جوڵە |
|------|------|
| گۆڕینی تاب | fade + slideی کز (٨–١٢dp)، ١٨٠–٢٢٠ms |
| دەرکەوتنی کارت | fade + rise ١٢dp |
| Run / job | progress determinate + pulseی cyanی کز |
| Backend starting | سێ خاڵی لەرزی کز + دەق |
| Equity chart | drawی هێڵ چەپ→ڕاست یەک جار (٤٠٠–٦٠٠ms) |
| Robust / Rejected badge | scale ٠.٩٢→١.٠ |
| Rate limit | badge + shakeی **یەک** جار |
| Graph | node settle + edge fade-in |

**گشتی:** ١٨٠–٢٨٠ms · FastOutSlowIn · بێ bounceی زۆر · بێ glowی هەمیشەیی · ڕێز لە Reduce Motion.

### 7.6 بێ لۆگین لە UI

- هیچ ڕێڕەوی Login / Sign-in / MFA لە Embeddedدا پیشان مەدرێت
- یەکەم کردنەوە → onboardingی کورت (ئارەزوومەندانە): Focus → داتا → یەک تێست
- Settings: Export/Import، کیی provider، دەربارەی وەشان

---

## 8. ئەوەی نابێت بیربچێت

| # | بابەت | هۆکار |
|---|-------|-------|
| 1 | **Export / Importی داتای مۆبایل** | uninstall یان گۆڕینی کلید = لەدەستدانی توێژینەوە |
| 2 | Backend starting / error لە UI | «Backend not answering» |
| 3 | Models: Key → Discover → Select | «No models available» |
| 4 | Rate limit: ناوی provider + Retry-After | نەک هەڵەی گشتی |
| 5 | Focus اجباری بۆ ئۆتۆنۆمی | M27 |
| 6 | `single_source` لە ڕاپۆرت | ڕاستگۆیی |
| 7 | Dukascopy partial + Resume | داتا تەواو نابێت بێ resume |
| 8 | Session calendar بۆ FX | کۆتایی هەفتە |
| 9 | وەشانی یەکگرتوو app/backend | 0.28 vs 0.14 |
| 10 | Stress / Monte Carlo تەنها ڕاپۆرت | سنووری ڕیسک شل مەبێت |
| 11 | MT5 read-only (داهاتوو) | داتای بروکەر |
| 12 | R8 / keep rules پێش minify | Python bridge / Hilt |
| 13 | Accessibility + دۆخی بێ تۆڕ | empty stateی زیرەک |
| 14 | LICENSE | ڕیپۆ گشتیە |
| 15 | ژمارە = تەنها لە ڕاپۆرتی پاشەکەوتکراو | دوو ڕاستی دروست مەبێت |

---

## 9. کارەکان بە ڕیز (WP0–WP10)

هەر WP: کۆد + تست + نوێکردنەوەی `DEVELOPMENT_STATUS` / `KNOWN_ISSUES` / `CHECKPOINTS` · CI سەوز.

| WP | ناو | دەرەنجام |
|----|-----|----------|
| **WP0** | بێ لۆگین Embedded؛ auto local owner؛ لابردنی login UI | کردنەوە → ڕاستەوخۆ Cmd |
| **WP1** | Source Ranker + acquire بۆ هەر ئامرازی registry | داتای مێژوویی خۆکار + best source |
| **WP2** | Test API + worker: ئامراز+TF+ماوە → ڕاپۆرتی hash | Proof path کارا |
| **WP3** | مەتریکەکان + trade blotter + cost labeling | win / DD / risk / … |
| **WP4** | Equity/DD charts + Result UI + Share PNG | قیزواڵی ڕاپۆرت |
| **WP5** | Hypothesisی بەکارهێنەر + formalize + هەمان نەردەبان | گریمانە بدە |
| **WP6** | Programme ئۆتۆنۆم + focus | خۆگەڕان |
| **WP7** | Knowledge graph API + شاشەی Graph | گراف |
| **WP8** | Improve: negative knowledge + DNA mutation + M16 propose-only | باشتربوون |
| **WP9** | Phone UX: models، rate limit، backend status، **Export/Import** | مۆبایلی ڕاستەقینە |
| **WP10** | Design tokens + ئەنیمەیشن + empty states + docs + CI | بۆڵیشی کۆتایی |

### ڕێنمایی جێبەجێکردن

1. سەرەتا inventory: auth/Embedded، quant acquisition، ڕاپۆرتە هەبووەکان.  
2. WP0 + WP1 پێکەوە یان پشتاوپشت.  
3. پاشان WP2–WP4 (proof path + وێنە) پێش فراوانکردنی زیاتری ئۆتۆنۆمی.  
4. WP5–WP8 درێژکردنەوەی مێشک.  
5. WP9–WP10 بەرهەمی مۆبایل و بۆڵیش.

---

## 10. دەرەوەی ئاسۆ

- ئۆردەری live / پارەی ڕاستەقینە  
- دابەزاندنی دەروازە بۆ «جوانکردنی» equity  
- applyکردنی خۆکاری پاتچی کۆد (M16)  
- زیادکردنی ئامراز بێ probe  
- دروستکردنی سیستەمی گەورەی دووەم (demo vs real)  
- درووستکردنی spread لە کاندڵ  

---

## 11. پێوەری سەرکەوتن

| # | پێوەر | نیشانەی تێپەڕین |
|---|-------|------------------|
| 1 | بێ لۆگین | ئەپ → Cmd بێ یوزەر/پاس |
| 2 | هەر ئامراز | داوای ١ساڵ M5 → best source → داتا → ڕاپۆرت |
| 3 | ڕاستگۆیی | DD و fail دیارن؛ NOT LIVE ڕوونە |
| 4 | قیزواڵ | equity + DD + share + graph |
| 5 | پاراستنی کۆن | مۆدیولەکانی پێشوو کارا؛ هیچ سڕینەوەیەکی گەورە |
| 6 | مۆبایل | export/import؛ backend status؛ models CTA |
| 7 | پارە | هیچ ئۆردەرێکی ڕاستەقینە ناکرێت |
| 8 | CI | backend-tests + android + docs checks سەوز |

---

## 12. دۆخی ئێستای ڕیپۆ (کورت)

- **Checkpoint:** CP-043 · **Verdict:** PARTIALLY VERIFIED (نە release candidate)
- **App:** 0.28.0 · **Backend:** 0.14.0 · **Alembic:** `0012_quant_focus`
- **Live trading:** hard-disabled
- **هەیە:** Infinity، AMQI، Strategy DNA، Quant acquisition، Focus، Observatory، Embedded، Phase 13 ladder، security/governance
- **کێشەکانی ناسراو:** بێ real-phone verify؛ بێ paper_eligibleی ڕاستەقینە؛ بێ exportی مۆبایل؛ models/rate-limit UX؛ Dukascopy throttle؛ R8 off
- **ستراتیژی ئەم پلانە:** تەواوکردن و بەستنەوە و UI — نە نووسینەوەی لە سفرەوە

پەڕگەکانی پێویست بۆ خوێندنەوە پێش کۆد:

- `AGENTS.md`
- `docs/DEVELOPMENT_STATUS.md`
- `docs/MASTER_AUDIT_2026.md`
- `docs/RELEASE_READINESS.md`
- `KNOWN_ISSUES.md`
- `NEXT_ACTIONS.md`
- `docs/INFINITY_MASTER_PLAN.md`
- `docs/TRADING.md`
- `docs/QUANT_LAB.md`
- `docs/INFINITY_PHONE.md`

---

## 13. پرۆمپتی جێبەجێکردن بۆ Claude

> ئەم بەشە **بە ئینگلیزی**یە بۆ کۆپی-پەیست ڕاستەوخۆ بۆ Claude / coding agent.

```
# THANOS AI — Master execution prompt (full plan v1.0)
Repo: hamahasan441-png/ThanosAi

Read first (in order):
AGENTS.md, docs/DEVELOPMENT_STATUS.md, docs/MASTER_AUDIT_2026.md,
docs/RELEASE_READINESS.md, KNOWN_ISSUES.md, NEXT_ACTIONS.md,
docs/INFINITY_MASTER_PLAN.md, docs/INFINITY_KNOWN_LIMITATIONS.md,
docs/TRADING.md, docs/QUANT_LAB.md, docs/INFINITY_PHONE.md, docs/AMQI_X.md,
docs/INFINITY_STRATEGY_DNA.md

## Hard rules
1. LIVE trading / real-money broker orders remain HARD-DISABLED. THANOS_LIVE_TRADING_ENABLED must still abort startup if true.
2. Embedded (phone) mode: NO login, NO username/password. Local owner auto-bootstrap. App open → Command screen after backend running. Provider keys optional (Keystore). Listen on 127.0.0.1 only. Remote may keep auth if exposed beyond loopback.
3. EXTEND existing modules only (Quant, Focus, Infinity, AMQI, Strategy DNA, Phase 13 ladder, Observatory, Embedded). Do not delete, replace, or parallel-rebuild working systems. Do not lower statistical gates (purged CV, holdout budget, BH, adversarial, M9/M15).
4. Every number on screen comes from a stored immutable report. Good and bad results have equal UI visibility. Never invent profits, spreads, or fills.
5. No instrument without successful probe. Never register partial acquisition as complete. Never derive spreads from candles.

## Product capabilities
- Any instrument in registry (FX, metal, crypto) — not gold-only.
- On test/cycle: resolve BEST source automatically:
  Dukascopy ticks (FX/metal when spread/tick needed) >
  Binance (crypto+flow) >
  Kraken (short window backup, label limit) >
  ECB crosscheck only >
  MT5 export when configured.
- Auto-acquire historical window (e.g. 1y M5) with chunk/resume/quality/provenance; respect rate limits; FX session calendar.
- User hypotheses + system hypotheses; same validation ladder; autonomous programmes REQUIRE research focus (refuse with clear CTA if unset).
- One productized report path for any symbol:
  data integrity, win rate, risk, max drawdown, costs (measured or labeled unavailable),
  equity + drawdown charts, verdict HISTORICAL ONLY | PAPER ELIGIBLE | NOT LIVE,
  shareable result PNG.
- Knowledge graph (findings, hypotheses, strategies, contradictions) + Graph screen.
- Improve loop: negative knowledge, Strategy DNA mutation from robust parents only, M16-style proposals (human approve only; system never auto-applies).
- Paper simulation only after paper_eligible. Live never in this phase.

## UI — “THANOS Command”
- 5 tabs: Cmd | Data | Lab | Graph | Improve
- Dark theme: bg #0B0E14, surface #12161F, card #1A2030, cyan #3DE0FF, gold #D4AF37, success #3DDC97, fail #FF6B6B
- MetricCard, ResultCard, InstrumentCard, JobCard; spacing 16/12/24; CTA height 52dp
- Animations 180–280ms, purposeful only (tab fade/slide, card rise, progress pulse, one-shot equity draw, badge scale). No endless glow, no heavy parallax. Honor reduce-motion.
- Embedded: zero login screens. Smart empty states with single next action.
- Must ship: backend status UX, model flow (key → Discover → Select), rate-limit UX (provider + Retry-After), phone research data export/import, single_source labeling on reports.

## Work packages (sequential; tests + docs each)
WP0 — Embedded no-login / local owner / remove phone login UX
WP1 — Source ranker + acquire any registry instrument
WP2 — Test pipeline API+worker → immutable report hash
WP3 — Full metrics + blotter + cost labels
WP4 — Equity/DD charts + Result UI + Share PNG
WP5 — User hypothesis intake + formalization
WP6 — Autonomous programme + focus enforcement
WP7 — Knowledge graph API + Graph screen
WP8 — Improve loop (negative knowledge, DNA mutation, M16 propose-only)
WP9 — Phone polish: models, rate limit, backend status, export/import
WP10 — Design tokens, motion, empty states, DEVELOPMENT_STATUS, KNOWN_ISSUES, CHECKPOINTS, CI green

## Out of scope
Live orders; lowering gates; auto-applying code patches; unverified symbols; fake tick/spread synthesis; a second parallel “demo” engine.

## Start
1) Inventory current Embedded auth/bootstrap, quant providers/acquisition, and any existing report types.
2) Implement WP0 then WP1.
3) After each WP: tests, doc updates, checkpoint note. Keep CI green.
```

---

## کۆتایی

ئەم فایلە **سەرچاوەی یەکگرتووی پلان**ە:

- بینین و نموونەی Gold/هەر ئامراز  
- بێ لۆگین لە مۆبایل  
- داتا + best source  
- ئۆتۆنۆمی + گریمانە + نەردەبان  
- ڕاپۆرت + چارت + گراف  
- UI و ئەنیمەیشن  
- لیستی «بیربچێت»  
- WP0–WP10  
- پرۆمپتی ئامادە بۆ Claude  

**ترەید لەسەر پارەی ڕاستەقینە داخراو دەمێنێتەوە.**  
**کارەکانی پێشووی ڕیپۆ دەپارێزرێن و درێژ دەکرێنەوە.**

---

*THANOS AI Master Plan v1.0 — 2026-12-12*
