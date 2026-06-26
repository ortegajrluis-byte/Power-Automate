# Voice Career Assistant

A terminal agent for Windows that you talk to. It listens through your
microphone, transcribes locally with **OpenAI Whisper**, sends what you said to
the **Claude API**, and speaks the reply back with **Windows text-to-speech**
(pyttsx3). It keeps a running record of your career in `career_log.json`.

It understands natural requests like:

- *"Log that I built a Power Automate flow that cut invoice processing time in half."*
- *"Summarize my portfolio."*
- *"Generate resume bullets for my data work."*
- *"Draft my year-end review."*
- *"Here's a job description — tailor my experience to it."* (then paste/read it)
- *"I finished module 3 of the AB-410 study path."*

Just talk to it. Say **"goodbye"** (or Ctrl+C) to stop.

---

## Files

| File | Purpose |
|------|---------|
| `agent.py` | The voice assistant (main program). |
| `import_existing.py` | One-time bulk import of your existing `.txt` notes into the log. |
| `career_log.py` | Storage layer + schema (used by both scripts). |
| `career_log.json` | Your data. Seeded with the AB-410 and AB-100 certifications. |
| `requirements.txt` | Python dependencies. |

---

## Setup (Windows)

### 1. System prerequisites

- **Python 3.10–3.12**
- **ffmpeg** (Whisper needs it):
  ```powershell
  winget install Gyan.FFmpeg
  ```
  Then close and reopen your terminal so `ffmpeg` is on `PATH`.

### 2. Python dependencies

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

If `pip install PyAudio` fails to build, install a prebuilt wheel instead:

```powershell
pip install pipwin
pipwin install pyaudio
```

> The first run downloads the Whisper model (~140 MB for `base`). It's cached
> after that. `openai-whisper` also pulls in PyTorch, which is a large download.

### 3. Claude API key

```powershell
setx ANTHROPIC_API_KEY "sk-ant-..."
```

Then **open a new terminal** (so the variable is picked up).

---

## Run it

**Step 1 — import your existing history first** (so the agent starts loaded):

```powershell
python import_existing.py
```

This scans every `.txt` under
`C:\Users\orteg\OneDrive\Resume\Claude\Projects\Work Portfolio`, asks Claude to
categorize the content, and merges it into `career_log.json`. Point it elsewhere
with `--portfolio "D:\path\to\notes"`, or preview without writing using
`--dry-run`.

**Step 2 — start the assistant:**

```powershell
python agent.py
```

It calibrates for background noise, greets you, and starts listening.

### Test without a microphone

Type instead of talking — useful for trying it out or if your mic/audio isn't
set up yet:

```powershell
python agent.py --text
```

### Whisper accuracy vs. speed

`base` is the default. For better transcription (slower, more RAM):

```powershell
python agent.py --whisper-model small
```

Sizes: `tiny` < `base` < `small` < `medium` < `large`.

---

## How it works

- **`career_log.json`** is the single source of truth. Every turn, the whole log
  is given to Claude as context, so it can summarize, write resume bullets, draft
  reviews, and tailor your experience without any database.
- **Logging is the only thing that writes.** Claude calls `update_career_log` or
  `log_certification_progress`; everything else is generation it does from
  context. Entries **merge and deduplicate** by name/title, so re-logging the
  same project adds detail instead of creating a copy.
- **Whisper runs locally** via `SpeechRecognition.recognize_whisper` — no audio
  leaves your machine for transcription, and it's free.
- The log is written **atomically** (temp file + replace) so a crash can't
  corrupt your history.

Model: `claude-opus-4-8` with adaptive thinking.

---

## Notes & limitations

- **Windows-targeted.** `pyttsx3` uses the built-in SAPI5 voices, and microphone
  capture assumes a working default input device. `--text` mode runs anywhere.
- The two certification codes (AB-410, AB-100) are stored exactly as given.
- Your career data and your API key stay on your machine; only the text of your
  requests (and the current log, as context) is sent to the Claude API.
