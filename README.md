# Local Voice AI Agent

Offline voice assistant: record -> transcribe (faster-whisper) -> reason and
optionally call a tool (Ollama, llama3.2) -> speak (Piper) -> play back.

Two ways to use it:

- **Web UI** (`server.py`): a chat interface in your browser, with typing,
  file upload, and a mic button. This is the recommended way to use it now.
- **Terminal loop** (`main.py`): the original fixed-duration record/answer
  loop, unchanged, no UI.

Everything runs on your machine. The browser only talks to `server.py`, and
`server.py` only talks to Ollama and Piper, both running locally. Nothing
goes over the internet except the one-time model downloads below.

See `SRS_Local_Voice_AI_Agent.docx` for the full requirements this code
implements, and the REQ-IDs referenced in each module's docstring.

## 1. Setup

```bash
conda env create -f environment.yml
conda activate voice-agent
```

Or with plain pip:

```bash
pip install -r requirements.txt
```

You also need, separately from the Python packages above:

1. **Ollama** — install from ollama.com, then:
   ```bash
   ollama pull llama3.2
   ollama serve
   ```
   Leave `ollama serve` running in its own terminal. Everything else in
   this project (web UI included) assumes it's reachable at
   `localhost:11434`.

2. **Piper voice model** — download `en_US-lessac-medium.onnx` and its
   matching `.onnx.json` file from the Piper voices repository on Hugging
   Face, and place both in this project's root folder. This is optional:
   without it, the web UI still works, it just won't speak replies out
   loud. The status banner tells you if Piper isn't found.

3. Confirm your Piper install supports the flags this code uses:
   ```bash
   piper --help
   ```
   If `--output_file` isn't listed, tell me what options it does show — the
   command in `src/speak.py` will need adjusting for your build.

The faster-whisper speech-to-text model downloads automatically the first
time you use voice input (via either the web UI or the terminal loop). That
needs internet once; after that it's cached in `faster-whisper-base/` and
runs fully offline.

## 2. Run the web UI

```bash
python server.py
```

Then open **http://127.0.0.1:5000** in your browser. First launch, the
terminal will print when the speech-to-text model has finished loading;
typed chat works immediately, voice input works once that line appears.

What you get:

- A chat box — type a message, press Enter (or the arrow button) to send.
- A mic button — tap to start recording, tap again to stop. Your speech is
  transcribed, sent to the model, and the reply is both shown as text and
  spoken back (if Piper is set up).
- A paperclip button — attach a `.txt`, `.md`, `.csv`, `.log`, `.json`,
  `.pdf`, or `.docx` file. It shows up as a chip above the message box;
  type a question about it (or leave the box empty for a summary) and hit
  send. The file's text is read on your machine and sent to the model
  along with your message, nothing else is done with it.
- A speaker icon (top right) — toggles whether *typed* replies are also
  spoken out loud. Voice-input replies are always spoken, since you just
  used your mic.
- A "used `tool_name(argument)` → `result`" tag under any reply where the
  model used the calculator or clock tool, so you can see exactly what ran.
- A "+" icon (top right) — starts a new chat, clearing history.
- The small dot next to "Voice Agent" is a status light: green means
  Ollama is reachable, orange means something (usually speech-to-text) is
  still loading, red means Ollama isn't reachable and a banner explains
  why.

Chat history is saved to `tmp/conversation_history.json` so closing the
browser or restarting the server doesn't lose it. Delete that file, or use
the "+" new-chat button, to start clean. `tmp/` also holds short-lived
uploaded files and generated voice replies; it's safe to delete entirely
when the server isn't running.

### If something's not working

- **Red status dot / "Can't reach Ollama"**: Ollama isn't running. Run
  `ollama serve` in a terminal and reload the page.
- **Mic button does nothing / permission error**: your browser blocked
  microphone access. Check the site settings for `127.0.0.1:5000` and
  allow the microphone, then reload. This also requires `http://localhost`
  or `http://127.0.0.1` specifically — browsers won't allow microphone
  access on a plain `http://` address that isn't localhost.
- **No spoken replies, text still works**: Piper isn't installed or the
  voice model file isn't in the project root. Re-check setup step 2 above.
- **"Speech-to-text is still loading"**: the faster-whisper model is still
  downloading or loading into memory. Wait for the terminal to print
  "Whisper model ready." and try again.

## 3. Run the terminal loop (legacy, no UI)

```bash
python main.py
```

Records a fixed 5-second clip, transcribes it, answers, speaks the reply,
and repeats until you press Ctrl+C. No chat history between turns.

## 4. Run the tests

```bash
pytest
```

These test the tool-call parser and the calculator only — no microphone,
speakers, Ollama, or running services required. They should pass on any
machine.

## Project layout

```
server.py              Flask app for the web UI (entry point: python server.py)
main.py                Terminal loop entry point (entry point: python main.py)
static/                 Chat UI: index.html, style.css, app.js
src/
  agent.py              Terminal loop (record -> transcribe -> reason -> speak)
  conversation.py        Web UI's chat history + tool orchestration
  file_ingest.py         Reads text out of uploaded .txt/.pdf/.docx/etc files
  capture.py             Microphone recording (terminal loop only)
  playback.py            Speaker playback (terminal loop only)
  reasoning.py            Ollama calls: ask_llm() (single-turn, terminal loop)
                          and chat_completion() (multi-turn, web UI), plus
                          parse_tool_call()
  speak.py                Piper text-to-speech
  tools.py                get_current_time and calculate, the two tools
                          the model can call
  transcribe.py           faster-whisper speech-to-text
tests/                   Unit tests for parse_tool_call() and tools.py
```
