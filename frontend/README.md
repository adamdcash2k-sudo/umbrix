# ◈ Umbrix Front

Fast brain, gated hands. The local Qwen2.5-VL body took ~90 seconds per screen
step on Leviathan's GTX 1060; this front end moves the *planner* to a free
cloud vision model (seconds per step) and keeps the *hands* local, allowlisted,
and behind Adam's gates. Provider-agnostic: any OpenAI-compatible
`/chat/completions` endpoint. Stdlib-only Python — no pip installs.

Part of `adamdcash2k-sudo/umbrix` (fork of Freefall, MIT — root `LICENSE`
preserved unchanged; this folder is new Knightmare code under the same repo).

## Provider research (checked Dec 24, 2026) — pick: Groq

| Provider | Free vision model | Free limits | Privacy | Verdict |
|---|---|---|---|---|
| **Groq** | `qwen/qwen3.8-27b` (preview, only free vision model; Llama 4 Scout left free tier Jul 2026) | 10 RPM / **100 RPD** / 8K TPM / 200K TPD per model (cut from 1,000 RPD mid-Dec 2026); each image ≈2,048 tokens, max 3 images/request | Inference inputs/outputs **not retained by default**; temporary reliability/abuse logs up to 30 days; Zero Data Retention toggle in Data Controls; no training use in services agreement | **Default.** Fastest inference, best privacy of the free tier. 100 screenshots/day is the real budget — consent-per-task keeps spend deliberate. |
| Gemini | `gemini-3.5-flash-lite` (Flash stronger, tighter) | Flash-Lite reported 15 RPM / 250K TPM / 500 RPD; Google shows exact per-project limits only in AI Studio | Free tier content **"used to improve our products"**, human reviewers may read it; terms say don't submit sensitive/personal info | Most generous quota, worst screenshot privacy. Preset included, not default. |
| OpenRouter | `:free` vision e.g. `nvidia/nemotron-3.5-super-vl:free` (catalog rotates) | 20 RPM / **50 RPD** (1,000 RPD only after ever buying ≥$10 credit) | OpenRouter doesn't log by default, but many free endpoints are served by providers that may train/retain; privacy toggles can make free models unavailable | Fallback preset. Half Groq's daily budget, murkier data path. |
| Cerebras | `qwen-3.8-27b` vision | **No permanent free tier** — $5 one-time credit, expires 30 days, verified payment method required first | Inputs/outputs not retained per privacy policy | Preset included; not "free" in any standing sense. |
| Local Bionic | Qwen2.5-Coder 7B on Leviathan `:1234` (text only) | Unlimited, ~local speed | Screen never leaves the house | Private text planner; cannot see screenshots. |

Sources: Groq docs (vision, rate limits, "Your Data in GroqCloud", services
agreement), Google AI Studio pricing/rate-limit docs + developer forum reports,
OpenRouter rate-limit/privacy docs, Cerebras rate-limits FAQ/privacy policy —
all as read Dec 2026; free tiers change often, the app keeps provider/model/base
editable for exactly that reason.

**Honest budget math (Groq):** one task step = 1 request ≈ 2,048 image tokens
+ prompt. 100 RPD ≈ 15–30 real multi-step tasks/day; 8K TPM ≈ 3 screenshot
steps/minute. Plenty for deliberate desktop help, not an always-on watcher.
Gemini Flash-Lite is the overflow valve if Adam accepts its training terms.

## Get the free Groq key (Adam, ~2 minutes)

1. Go to **console.groq.com** → **Create Account / Login** (Google or email).
2. Left sidebar → **API Keys** (or console.groq.com/keys) → **Create API Key**.
3. Name it `umbrix-leviathan` → Create → **copy the key once** (shown one time).
4. Optional but recommended: **Settings → Data Controls** → enable
   **Zero Data Retention**.
5. Open **Umbrix** on the desktop → provider **Groq** → **API key…** →
   paste → OK. Stored DPAPI-encrypted under your Windows account
   (`%APPDATA%\UmbrixFront\key.dpapi`). **Never paste the key in chat.**
   (Alternative: set env var `GROQ_API_KEY` yourself; the app checks it first.)
6. Tick **Screenshot consent**, leave LIVE off, send: `what is on my screen?`
   Then try LIVE with `open notepad`.

No card required for Groq free tier. If a request returns HTTP 429, the daily
100 is spent — it resets; nothing is billed.

## Gates (non-negotiable, inherited from the Umbrix body)

- **Dry-run default.** The plan prints; nothing clicks.
- **LIVE typed per task** before real clicking/typing.
- **Screenshot consent per task**, checkbox clears itself after every send.
  No consent = no screenshot leaves the machine (text-only planning).
- **Destructive steps ask yes** (close window, delete key, …) — No skips.
- **Esc / Esc-twice / STOP** halts between actions.
- **Allowlist executor:** open only notepad/calculator/paint/explorer/chrome/
  edge/reaper/profile folders; click/type/hotkeys from a fixed set. The model
  cannot propose shell commands, paths, URLs, sends, spend, or publishing —
  validation refuses anything outside the schema before execution.
- Max 8 actions per step, 6 steps per task.

## Run / install

```powershell
# Leviathan, from this folder:
powershell -ExecutionPolicy Bypass -File .\install.ps1
# -> %LOCALAPPDATA%\UmbrixFront + Desktop "Umbrix" shortcut
python umbrix_front.py --self-test          # offline mock + gate tests
python umbrix_front.py --mock-task "open notepad, type hello"
python umbrix_front.py --provider-check local   # Bionic /models, no key
python -m unittest discover -s tests
```

## Limits, plainly

- Vision grounding from a 1280px screenshot is approximate; small icons miss.
  Prefer `open_app` tasks and big targets; watch LIVE runs.
- Groq's vision model is *preview* and free quotas were cut in Dec 2026 —
  they can move again. Swap provider/model in the UI, no code change.
- Screenshot = primary monitor only, v0.1. No voice yet (Groq Whisper free
  tier exists; natural next step).
- This is a front end + hands, not Umbrix's memory/canon. Migration pieces
  (memory, voice, Council) remain future work in this repo.
