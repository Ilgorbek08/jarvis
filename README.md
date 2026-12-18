# Jarvis: your personal voice assistant

Say **"Hey Jarvis"**, wait for the beep, then speak in English, Russian or Uzbek.
Jarvis answers out loud in the same language. After it answers, it keeps listening
for about 6 seconds, so you can follow up without saying "Hey Jarvis" again.
Say "thanks, that's all" (or "goodbye") to end the conversation.

## One-time setup

1. **Install Python 3.12** from https://www.python.org/downloads/
   During the install, tick **"Add python.exe to PATH"**.
2. **Get a Claude API key** at https://console.anthropic.com/ (Settings → API keys).
   Add some credit under Billing. A typical command costs a fraction of a cent.
3. **Double-click `setup.bat`.** It installs everything and downloads the speech
   models (about 500 MB, so it takes a few minutes). When Notepad opens, paste your key
   after `ANTHROPIC_API_KEY=`, then save and close Notepad.
4. **Double-click `run_jarvis.bat`.** You'll hear "Jarvis online".

Optional: `add_to_startup.bat` makes Jarvis start automatically (minimized) when you
sign in. `remove_from_startup.bat` undoes it.

To test without the microphone, use `chat_jarvis.bat` and type your messages instead.

## Things to try

| Area | Examples |
|---|---|
| Apps | "Open Chrome", "Open Telegram", "Close Notepad", "Open Wi-Fi settings" |
| Web | "Open YouTube", "Search YouTube for lo-fi music", "Open kun.uz" |
| System | "Volume to 40", "Turn it down", "Mute", "Brightness up", "Next song", "Take a screenshot", "Lock the laptop", "How's my battery?" |
| Info | "What's the weather tomorrow?", "Latest news about SpaceX", "How much is the dollar in sum today?", any general question |
| Files | "Find my CV", "Open the Downloads folder", "Find PDFs with invoice in the name" |
| Notes & reminders | "Note: buy bread", "Read my notes", "Remind me in 20 minutes to call mum", "Remind me at 9:30 about the meeting" |
| Russian | «Джарвис, открой Телеграм», «Какая погода в Самарканде?» |
| Uzbek | "Chrome'ni och", "Ovozni pasaytir", "Ertaga havo qanday bo'ladi?" |

Shutdown and restart always ask you to confirm first. If one starts anyway, say "cancel shutdown" within 30 seconds.

## Settings (`config.json`)

Open the file in Notepad, edit it, then restart Jarvis.

- `user_name`: what Jarvis calls you. `city`: your home city for weather.
- `model`: `claude-haiku-5-5` is fast and cheap. `claude-sonnet-5-5` is smarter but a bit slower.
- `whisper_model`: the speech recognition model. Larger models understand more but run slower:
  - `small` (default) handles English and Russian well. Uzbek is so-so.
  - `medium` is noticeably better for Uzbek, but takes roughly twice as long per command.
  - If you have an NVIDIA GPU, set `whisper_device` to `cuda` and `whisper_compute_type` to `float16` for big speed-ups.
- `wake_threshold`: lower it (e.g. `0.3`) if Jarvis doesn't hear "Hey Jarvis". Raise it (e.g. `0.7`) if it wakes up by accident.
- `min_speech_threshold`: raise it if background noise keeps Jarvis recording too long.
- `voices`: the speaking voices. For a female voice, try `en-US-AriaNeural`, `ru-RU-SvetlanaNeural` or `uz-UZ-MadinaNeural`.
- `follow_up_seconds`: how long Jarvis keeps listening after answering.
- `web_search`: whether Jarvis can search the web for current info.
- `mic_device`: to choose a microphone, run `run_jarvis.bat --list-mics`, then put the device number here.

## Troubleshooting

- **Jarvis doesn't react to "Hey Jarvis"**: check that Windows has allowed microphone access (Settings → Privacy & security → Microphone, including desktop apps). Then try a lower `wake_threshold`.
- **Errors mentioning DLL or `onnxruntime`/`ctranslate2`**: install the Microsoft Visual C++ Redistributable (x64) from https://aka.ms/vs/17/release/vc_redist.x64.exe.
- **No voice, but text answers appear**: the natural voices need internet. Without it, Jarvis falls back to the built-in Windows voice, which can't speak Uzbek.
- **"API key isn't working"**: check the key in `.env` and that your Anthropic account has credit.
- You'll find notes and reminders in the `data` folder, and screenshots in `Pictures\Jarvis`.

## How it works

`voice.py` covers the ears and mouth: openWakeWord for "Hey Jarvis", faster-whisper for speech-to-text and Microsoft Edge neural voices for speech. `brain.py` sends what you said to Claude along with a list of tools. `skills.py` holds those tools, which are what Jarvis can actually do on the laptop. To teach Jarvis something new, add a function to `skills.py` with the `@tool(...)` decorator. Claude will start using it automatically.
