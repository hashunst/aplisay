# پایپ‌لاین صوتی محلی Aplisay — مستند راه‌اندازی و نگهداری

این فایل همه‌چیز را که برای اتصال پایپ‌لاین صوتی (STT → LLM → TTS) محلی به کارگر LiveKit
در Aplisay ساخته و تنظیم شد، یکجا مستند می‌کند. آپدیت شده: 1405/07/06 (2026-12-06).

## ۱. معماری کلی

```
[مرورگر / کارگر LiveKit]
   │  ws://stt-relay:8106  (by container name)
   ▼
┌────────────────────────────┐
│ stt-relay  (Docker, ویندوز)│  compose: Aplisay
└────────────┬───────────────┘
             │  ws → 192.168.1.110:8103  (LAN)
             ▼
┌────────────────────────────┐
│ stt-shim   (Docker, jefbox)│  شبکه: jalse-prod_default
└────────────┬───────────────┘
             │  http → jalse-prod-stt-nemotron:8102  (by container name)
             ▼
┌────────────────────────────┐
│ nemotron STT (Docker, jefbox)│  engine اصلی (jalse-prod)
└────────────────────────────┘

LLM :8087  → MegaCapybara (هاست ویندوز) — مدل qwen3.8-27b (reasoning)
   ▲
   │  http://host.docker.internal:8087/v1
   │
TTS :8101  → Pocket-TTS / cilla-lite (هاست ویندوز) — صدای فارسی «کاران»
   ▲
   │  http://tts-shim:8105  (by container name)
   ▼
┌────────────────────────────┐
│ tts-shim   (Docker, ویندوز)│  compose: Aplisay
└────────────────────────────┘
```

**ایده:** کارگر LiveKit فقط با پروتکل‌های ابری Deepgram (STT) و ElevenLabs (TTS) حرف می‌زند و
کلید API ندارند. shimها این پروتکل‌ها را «بازی» می‌کنند و در واقع به مدل‌های محلی وصل می‌کنند.
موتورهای اصلی (nemotron، Pocket-TTS، MegaCapybara) دست‌نخورده‌اند و فقط با HTTP/WS صدا زده می‌شوند.

## ۲. کامپوننت‌ها و محل اجرا

| کامپوننت | نقش | کجا اجرا | پروتکل/پورت | مدیریت |
|----------|-----|----------|-------------|--------|
| **stt-relay** | تونل WebSocket از ویندوز به jefbox | ویندوز (Docker) | 8106 | compose `Aplisay` |
| **stt-shim** | تبدیل پروتکل Deepgram-WS → nemotron | jefbox (Docker) | 8103 | Docker `--restart unless-stopped` |
| **nemotron STT** | موتور شناسایی گفتار فارسی | jefbox (Docker) | 8102 | jalse-prod + cron `stt-guard.sh` |
| **MegaCapybara (LLM)** | مدل زبانی | ویندوز (هایپروسیس) | 8087 | Run key `fa-llmcapy` |
| **Pocket-TTS** | موتور ساخت گفتار فارسی | ویندوز (هایپروسیس) | 8101 | Run key `fa-cilla-ttsd` |
| **tts-shim** | تبدیل پروتکل ElevenLabs (HTTP+WS) → Pocket-TTS | ویندوز (Docker) | 8105 | compose `Aplisay` |

## ۳. نگاشت پورت‌ها

| پورت | سرویس | محل | توضیح |
|------|-------|-----|-------|
| 8081 | test-page (صفحه تست صوتی) | ویندوز | `http://localhost:8081` |
| 8090 | frontend (وب‌اپ) | ویندوز | `http://localhost:8090` |
| 4001 | API | ویندوز | `http://localhost:4001` |
| 7880/7881/7882 | LiveKit server | ویندوز | — |
| 8101 | Pocket-TTS | ویندوز (هایپروسیس) | صدای «کاران» |
| 8087 | MegaCapybara (LLM) | ویندوز (هایپروسیس) | مدل reasoning |
| 8105 | tts-shim | ویندوز (Docker) | فقط در شبکه compose + به‌صورت داخلی |
| 8106 | stt-relay | ویندوز (Docker) | فقط در شبکه compose |
| 8103 | stt-shim | jefbox (Docker) | publish شده تا LAN برسه |
| 8102 | nemotron | jefbox (Docker) | — |

## ۴. خودکار بودن با بوت (persistence)

| سرویس | مکانیزم استارتاپ | چگونگی |
|--------|-------------------|--------|
| Docker Aplisay (API/UI/LiveKit/worker/DB/shimها) | Docker Desktop auto-start + `restart: unless-stopped` | Docker Desktop با بوت ویندوز می‌آید؛ همه کنتینرها `unless-stopped` هستند |
| tts-shim, stt-relay | `restart: unless-stopped` (compose) | با `docker compose up -d` ساخته‌شدند |
| Pocket-TTS (8101) | Run key `fa-cilla-ttsd` | `C:\Users\JEFPC\projects\Jalse\infra\tts\run_cilla_ttsd_loop.bat` — حلقه‌ی self-healing با بررسی اشغال‌بودن پورت |
| MegaCapybara (8087) | Run key `fa-llmcapy` | `C:\Users\JEFPC\Downloads\MegaCapybara-1.39\run_llmcapy_loop.bat` — حلقه‌ی self-healing |
| stt-shim (jefbox) | Docker `--restart unless-stopped` | کنتینر `stt-shim` روی شبکه `jalse-prod_default` |
| nemotron (jefbox) | Docker + cron `stt-guard.sh` (هر ۵ دقیقه) | guard سلامت کنتینرهای STT را چک و در صورت نیاز بازساز می‌کند |

> Run keyها در رجیستری: `HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` با نام‌های
> `fa-cilla-ttsd` و `fa-llmcapy`. (بدون نیاز به admin؛ per-user.)

## ۵. متغیرهای محیطی کلیدی (`.env` پروژه Aplisay)

| متغیر | مقدار | توضیح |
|-------|-------|-------|
| `LOCAL_STT_BASE_URL` | `ws://stt-relay:8106` | کارگر به stt-relay (کنتینر) وصل می‌شود |
| `LOCAL_TTS_BASE_URL` | `http://tts-shim:8105` | کارگر به tts-shim (کنتینر) وصل می‌شود |
| `LOCAL_LLM_BASE_URL` | `http://host.docker.internal:8087/v1` | کارگر به MegaCapybara (هایپروسیس) وصل می‌شود |
| `LOCAL_LLM_API_KEY` | `a` | — |
| `LOCAL_LLM_MAX_TOKENS` | `2048` | **مهم:** مدل reasoning است؛ بدون budjet کافی جواب خالی برمی‌گردد |
| `LIVEKIT_PIPELINE_LOCAL_MODELS` | `openai/qwen4-35b-a3b-ud-iq4_xs` | مدل‌های محلی که روی سرور local اجرا می‌شوند |
| `LOCAL_API_KEY` | `a` | — |

متغیرهای داخل shimها:
- tts-shim: `TTS_SHIM_PORT=8105`, `TTS_UPSTREAM_URL=http://host.docker.internal:8101`
- stt-relay: `STT_RELAY_PORT=8106`, `STT_SHIM_HOST=192.168.1.110`, `STT_SHIM_PORT=8103`
- stt-shim (jefbox): `STT_SHIM_PORT=8103`, `STT_UPSTREAM_URL=http://jalse-prod-stt-nemotron:8102`

## ۶. دستورات سازنده / راه‌اندازی / راه‌اندازی مجدد

### ویندوز
```bash
cd C:/Users/JEFPC/projects/server/docker/aplisay

# build و up کردن همه (core + livekit + frontend)
docker compose up -d --build

# فقط shimها
docker compose up -d --build tts-shim stt-relay

# صفحه تست صوتی
docker compose --profile test-page up -d --build test-page

# چک سلامت
curl -s http://127.0.0.1:4001/api/health
curl -s http://127.0.0.1:8101/health     # Pocket-TTS
curl -s http://127.0.0.1:8087/health     # MegaCapybara (LLM)
```

### jefbox (192.168.1.110)
```bash
ssh jef@192.168.1.110

# stt-shim (Docker)
docker ps | grep stt-shim
docker logs stt-shim
docker restart stt-shim

# nemotron (jalse-prod)
docker ps | grep jalse-prod-stt-nemotron
# guard خودکار هر ۵ دقیقه اجرا می‌شود؛ دستی:
/home/jef/jalse/stt-guard.sh
```

### Pocket-TTS و MegaCapybara (هایپروسیس ویندوز)
- این‌ها با Run key با هر logon خودکار می‌آیند. برای restart دستی:
```powershell
# Pocket-TTS: کشتن و loop خودش بازمی‌گرداندش
Get-Process python | Where {$_.Path -like '*venv-cilla*'} | Stop-Process
# یا مستقیم:
& 'C:\Users\JEFPC\projects\Jalse\infra\tts\run_cilla_ttsd_loop.bat'

# MegaCapybara:
Get-Process megacapybara | Stop-Process
& 'C:\Users\JEFPC\Downloads\MegaCapybara-1.39\run_llmcapy_loop.bat'
```

## ۷. تست پایپ‌لاین

### صفحه تست صوتی (ساده‌ترین راه)
- `http://localhost:8081` — API key را وارد کن، agent را انتخاب کن، «Start talking».

### تست E2E از خط فرمان (بدون مرورگر)
- اسکریپت: `local-shims/e2e/e2e-voice.cjs` — با `rtc-node` یک room واقعی join می‌کند،
  فایل صوتی `test16k.wav` را به‌عنوان ورودی میکروفون publish می‌کند و خروجی صوتی agent را
  در `agent_response.wav` ضبط می‌کند.
- اجرا: join token بگیر → فایل‌ها را `docker cp` به کنتینر worker → در worker اجرا کن.

## ۸. فایل‌های کلیدی

| فایل | محل | نقش |
|------|-----|-----|
| `stt-shim.py` | `local-shims/` (+ کپی روی jefbox `/home/jef/stt-shim/`) | shim پروتکل Deepgram → nemotron |
| `tts-shim.py` | `local-shims/` | shim پروتکل ElevenLabs (HTTP+WS) → Pocket-TTS |
| `stt-relay.py` | `local-shims/` | تونل WebSocket ویندوز ↔ jefbox |
| `Dockerfile` | `local-shims/` | image shimها (python + numpy) |
| `stt-shim.service` | `local-shims/` (backup) | یونیت systemd قدیمی — **حالا Docker جایگزین کرده، حذف‌شده** |
| `run_cilla_ttsd_loop.bat` | `Jalse/infra/tts/` | loop self-healing Pocket-TTS |
| `run_llmcapy_loop.bat` | `Downloads/MegaCapybara-1.39/` | loop self-healing MegaCapybara |
| `e2e/e2e-voice.cjs` | `local-shims/e2e/` | کلینت تست E2E |
| `compose.yaml` | پروژه Aplisay | سرویس‌های `tts-shim`, `stt-relay`, `test-page` |

## ۹. نکات و محدودیت‌های شناخته‌شده

1. **LLM reasoning است:** مدل فعلی (`qwen3.8-27b` از MegaCapybara) قبل از جواب «فکر» می‌کند؛
   این باعث تأخیر چند ثانیه‌ای بین حرف و جواب می‌شود. برای پاسخ سریع‌تر، یک مدل non-reasoning
   روی `:8087` بگذار. `LOCAL_LLM_MAX_TOKENS` را هم بالا نگه دار.
2. **VRAM:** MegaCapybara حدود ۳۱GB VRAM (RTX 5090) اشغال می‌کند. اگر برنامه‌ی دیگری هم VRAM
   بگیرد، LLM با «not enough free VRAM» crash می‌کند و loop با backoff ۵ ثانیه بازمی‌گرداندش.
3. **TTS به این ویندوز وابسته است:** اگر ویندوز ریستارت/خاموش شود، TTS (8101) و LLM (8087) می‌افتند
   تا logon بعد. shimهای Docker هم تا Docker Desktop بالا نیاید کار نمی‌کنند.
4. **STT >120 ثانیه:** فایل‌های صوتی بلندتر از 120 ثانیه می‌توانند nemotron (حالت offline) را
   قفل کنند؛ در حالت streaming زنده این مسئله مهم نیست.
5. **Docker Hub مسدود است:** base imageها را از `docker.arvancloud.ir` pull و retag کن.
6. **جابه‌جایی کانتینر worker:** فایل‌هایی که `docker cp` می‌کنی با `--force-recreate` پاک می‌شوند؛
   دوباره copy کن.

## ۱۰. عیب‌یابی سریع

| علامت | احتمال | اقدام |
|-------|--------|-------|
| agent جواب صوتی نمی‌دهد | TTS (8101) خاموش | `curl :8101/health`؛ اگر down، loop بازمی‌گرداندش یا دستی استارت کن |
| agent سکوت می‌کند ولی transcript هست | LLM (8087) مشکل | `curl :8087/health`؛ چک `llmcapy.log` برای «not enough free VRAM» |
| STT کار نمی‌کند | stt-shim (jefbox) یا relay | `docker logs stt-shim` (jefbox) و `docker logs aplisay-stt-relay` (ویندوز) |
| WebSocket connection error in worker log | shimها up نیستند | `docker ps` برای tts-shim و stt-relay |
| event loop blocked warnings | صدای HTTP همزمان nemotron | performance است نه correctness؛ موقت نادیده بگیر |
