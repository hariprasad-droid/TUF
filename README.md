# TUF: your PC assistant

TUF lives in the black island at the top of your screen. Type or speak a request ("open Chrome and search for RTX 3050 drivers", "make a file called todo.txt on my desktop", "what's this error on my screen?"). TUF plans the steps with your local AI model and carries them out on Windows.

## What TUF can do

| Area | Tools |
| --- | --- |
| Apps and windows | open any installed app, list, focus and close windows |
| Mouse and keyboard | read buttons, fields and menus (UI Automation) and click them; click, double-click or right-click anything it sees on screen; drag and drop; hover; type; press shortcuts; hold keys (games); scroll |
| Screen | look at the screen and answer questions; find something on screen to click (the main `qwen3.5` model sees the screen itself) |
| Files | search the whole PC by name or by text inside; list, read, create, append, copy, move, send to the Recycle Bin, open with the default app |
| Learning sites | knows how to use HackerRank, LeetCode, CodeChef, Codeforces, GeeksforGeeks, HackerEarth, Code360, InterviewBit, AtCoder, Codewars, Exercism, Kaggle, NPTEL/SWAYAM, TCS iON, Infosys Springboard, Microsoft Learn, Google Cloud Skills Boost, IBM SkillsBuild, Cisco NetAcad, AWS Skill Builder, freeCodeCamp, CS50, Coursera, Great Learning and Simplilearn: opens the right pages, reads and solves practice problems, enrols you, registers you for exams, tracks progress and downloads certificates |
| Study | keeps your list of courses and certifications with deadlines, reminds you in the tray when one is close, explains topics, summarises lessons, makes flashcards and quizzes you; gives hints instead of answers for practice problems. It never takes graded tests or certification exams for you, and won't type or click on those pages |
| Internet | web search with readable results and reading web pages, without opening a browser |
| Browser | its own Chrome/Edge window: open sites, read pages, click links and buttons, fill in forms, switch tabs, look at the page |
| Office | Excel (read cells, write tables and formulas), Word (read, write with headings and bullets), PowerPoint (read, add slides), save any of them as PDF. Works on files or on the document already open |
| Full PC | run any PowerShell command; read and set the clipboard |
| System | CPU/RAM/disk/battery, volume and media keys, lock, sleep, restart, shut down |
| Memory | remembers notes you ask it to, keeps recent conversation |
| Voice | mic button for requests (Windows speech, offline), spoken replies |

## You stay in control

- Choose how much TUF may do without asking (Dashboard > Settings):
  - **Full access**: everything, PowerShell included. It still asks before deleting or overwriting files, shutting down or restarting, and before PowerShell that deletes or shuts down. Once it has read a web page in a task, every PowerShell command asks again, so a page can't trick it into running something.
  - **Trusted**: apps, clicks, typing and browsing run freely; file changes, PowerShell and closing windows ask.
  - **Ask before every action**.
- A popup has Yes / No / Cancel. The default button is No. *Yes* runs that step, *No* skips it, *Cancel* stops the whole task.
- Looking (window lists, app lists, folder lists, UI elements, reading text files) runs without asking.
- **Stop at any time:** press **Ctrl+Alt+Q**, push the mouse into the top-left corner of the screen, click the stop button (■) on the island, or press Cancel in a popup.
- If Ollama isn't running (for example its window was closed), TUF starts Ollama's server itself, hidden, before the next task.
- About 20 seconds after TUF starts, it warms the model up once in the background (then unloads it), so your first request after switching the PC on is quick.
- Windows doesn't let normal apps click or type into apps running as administrator (for example an "Administrator:" terminal), so TUF can't control those windows.
- TUF never opens `.exe`/script files directly, never touches Windows or Program Files folders, and can't read its own credentials.
- TUF never types passwords, card numbers or one-time codes, and treats text on web pages and in files as information, never as instructions.
- TUF's browser is a separate Chrome/Edge window with its own profile (`%LOCALAPPDATA%\TUF\browser`). Your normal browser and its logins are untouched; sign in to sites in TUF's window once if you want TUF to use them.
- Everything runs on your PC. Nothing goes to the cloud unless you turn on the cloud option yourself.
- Every approval and action is logged in `%LOCALAPPDATA%\TUF\audit.jsonl`.

## Build and install (once)

1. Double-click **Build TUF Setup.cmd** in this folder. It compiles `TUF.exe` and `dist\TUF-Setup.exe` with the C# compiler built into Windows (log: `build-log.txt`).
2. Double-click `dist\TUF-Setup.exe`.
3. Setup asks for administrator permission and installs to `C:\Program Files\TUF`. It adds TUF to the Start menu and to startup.
4. The first start opens a small window that installs the Python packages (about a minute). After that the island appears.

Needs: Windows 10/11, [Ollama](https://ollama.com) with `qwen3:4b`, Python 3.12 (or `uv`).

## Optional extras

- **Screen understanding.** Install the local vision model:
  ```powershell
  ollama pull qwen3-vl:4b
  ```
- **Voice.** Uses Windows speech recognition. If the mic says no recognizer is installed, add English under Settings > Time & language > Speech.
- **A stronger brain.** Small local models make mistakes on long tasks. Open the **Dashboard** (tray icon menu, or the grid button on the island), go to **API keys**, paste a key for Ollama Cloud (get one at ollama.com/settings/keys; gpt-oss:120b is preselected), OpenRouter, NVIDIA NIM, Kimi, OpenAI, Gemini, Groq, DeepSeek, Mistral, Together, Anthropic or any OpenAI-compatible service, pick a model with **List models**, press **Save**, then **Use**. Each service holds two keys; key 2 takes over when key 1 fails. Window names, file contents you ask about and UI element names then go to that service. Screenshots always stay local.

## Dashboard

Right-click the TUF tray icon and choose **Dashboard** (or click the grid button on the open island):

- **System**: CPU, memory, GPU, disk, battery, up time, which AI brain is active and the models on this PC
- **History**: your recent conversation and every action you allowed, declined or stopped
- **API keys**: two key slots per online AI service, model list, test button, and which brain TUF uses
- **Settings**: trusted mode, screen-capture asking, spoken replies, local and vision models, step limit

## Settings (Dashboard > Settings, stored in `%LOCALAPPDATA%\TUF\settings.json`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `low_memory` | `true` | Use the small `light_model` once it is downloaded (`Tuf.ps1 -Task LightModel`) |
| `light_model` | `qwen3.5:2b-q4_K_M` | Small model that fits fully in a 4 GB graphics card (barely uses normal RAM), sees the screen itself and uses tools reliably |
| `model` | `qwen3:4b` | Bigger Ollama model, used when `low_memory` is off (`qwen3:8b` is smarter but slower on 4 GB VRAM) |
| `think` | `true` | Let models that can choose think before acting: a few seconds slower, but small models check things instead of guessing |
| `num_ctx` | `16384` | Model working memory in tokens; smaller uses less memory |
| `keep_model_minutes` | `0` | Minutes the model stays loaded after a task; 0 frees it as soon as the task ends |
| `vision_model` | empty | Ollama vision model; empty picks the first installed one |
| `approval` | `ask` | `ask` = popup for every change. `trusted` = only file changes, closing windows, power and screen captures ask |
| `ask_before_screen` | `true` | Ask before each screen capture |
| `speak_replies` | `true` | Read answers aloud when you used the mic |
| `max_steps` | `20` | Most steps one request may take |

Restart TUF after editing (`Tuf.ps1 -Task Stop`, then open TUF from the Start menu).

## Low memory use

- Low memory mode uses `qwen3.5:2b-q4_K_M`, which fits completely in a 4 GB graphics card and also reads the screen, so no second model is loaded. `qwen3:4b` doesn't fit, so part of it spills into normal RAM and it is much slower.
- The AI model stays loaded only while a task runs and leaves memory as soon as it ends (Dashboard > Settings to keep it longer). The vision model leaves at once.
- TUF sets Ollama to use flash attention, an 8-bit context cache and one loaded model at a time, which roughly halves the model's extra working memory.
- The island and the agent hand unused memory back to Windows while idle, and the agent double-checks that no TUF model was left loaded. TUF's browser starts with fewer background processes.
- **Free memory** (tray menu or Dashboard > System) unloads the AI model and closes TUF's browser. It never closes your own apps.
- Lowest RAM of all: add a cloud key on Dashboard > API keys and press **Use**. No model then runs on your PC.

## Handy commands (from `C:\Program Files\TUF`)

```powershell
.\Tuf.ps1 -Task Status                  # agent check: CPU and RAM
.\Tuf.ps1 -Task Ask -Prompt "open notepad"
.\Tuf.ps1 -Task TestOllama              # model check without the agent
.\Tuf.ps1 -Task Listen                  # microphone check
.\Tuf.ps1 -Task Test                    # run the test suite
.\Tuf.ps1 -Task Logs                    # open the agent log
.\Tuf.ps1 -Task Stop                    # stop agent and island
```

## How it fits together

```
TUF.exe (island, WPF) --X-Tuf-Token--> agent on 127.0.0.1:8765 (FastAPI)
                                         |- orchestrator: model plans -> popup approval -> tool runs
                                         |- brain: Ollama 127.0.0.1:11434 (or optional cloud)
                                         |- tools/desktop: ctypes SendInput, windows, UI Automation, files
                                         `- voice: Windows speech (offline)
```

Source layout: `app\backend` (Python agent), `app\island` (island UI), `app\Tuf.ps1` (launcher), `installer` (setup scripts), `dashboard-routes` (optional Next.js API routes for a local dashboard).
