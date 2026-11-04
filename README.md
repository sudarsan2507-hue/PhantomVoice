# Phantom Voice

A proactive memory companion. You say a thing out loud once; it makes sure you don't forget it.

Assignments, DA submissions, exam dates, the friend you promised to call, the email you never opened, the idea you had at 2am and lost by morning - Phantom Voice hears it, works out what you actually committed to, and speaks up before it's too late.

It is not a chatbot. Its whole job is: **never let me forget something important.**

## Status

Slice 1 - the loop, end to end - plus a phone app on top of it. Talk (or type) from your laptop *or* your phone, and get pushed a reminder wherever you are.

Coming next: recurrence and follow-through, Gmail triage, then a chosen voice identity.

## How it works

```
  PHONE                        LAPTOP (always on)                    
  ┌──────────────┐             ┌──────────────────────────────┐      
  │ installed    │  wifi/http  │  FastAPI  ── Claude          │      
  │ web app      │◄───────────►│     │      (what did you     │      
  │ hold to talk │             │     │       commit to?)      │      
  └──────────────┘             │     ├── SQLite               │      
         ▲                     │     └── reminder loop        │      
         │                     └──────────┬───────────────────┘      
         │        push notification       │                          
         └────────────────────────────────┘                          
                    (via ntfy)                                        
```

Your laptop is the brain and the thing that's always plugged in. The phone is a remote for it - and the push channel is separate, so a reminder still reaches you when the app is closed and the phone is in your pocket.

Everything runs locally except two things: the text of what you said goes to the Anthropic API to be understood, and - only if you switch it on - reminder text goes through ntfy to reach your phone.

## Setup

Requires Python 3.11+ on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy .env.example .env      # then paste your API key into it
python -m phantom init
python -m phantom status    # shows what is wired up and what isn't
```

### The key

Phantom needs one model provider to understand what you say. Pick either, in `.env`:

```ini
PHANTOM_PROVIDER=groq
GROQ_API_KEY=gsk_...
```

- **Groq** - free tier, very fast, defaults to `llama-3.3-70b-versatile`. Key from [console.groq.com/keys](https://console.groq.com/keys).
- **Anthropic** - set `PHANTOM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`. Defaults to `claude-opus-5`. Better at the judgement calls; costs per use.

`.env` is gitignored. A real environment variable always beats it, so `$env:GROQ_API_KEY` still works for a one-off. Every other setting lives in `config.example.toml` → `config.toml`, and has a working default.

## Using it from the laptop

```powershell
python -m phantom note "I need to submit the OS DA by Friday night"
python -m phantom listen        # push to talk: Enter to start, Enter to stop
python -m phantom list
python -m phantom done 3
python -m phantom snooze 3 45
python -m phantom run           # speaks up when things come due
```

## Using it from your phone

```powershell
python -m phantom serve
```

That one command hosts the app **and** runs the reminder loop - you don't need `phantom run` as well. It prints a link like:

```
http://192.168.1.42:8765/?token=<your-token>
```

Open that on your phone (same wifi), then **browser menu → Add to Home screen**. The token is saved on first visit, so the icon opens straight in.

`python -m phantom pair` reprints the link any time.

### Where speech becomes text

Two paths, chosen by `stt.where` in `config.toml`:

- **`"phone"`** (default) - the browser's own recogniser turns speech into text and sends the text up. Instant, uploads no audio, and needs no memory on the server. Worth knowing: Chrome does that recognition on **Google's** servers, so the audio leaves your device either way.
- **`"server"`** - the phone uploads the recording and Whisper transcribes it here. Slower and it wants about a gigabyte of RAM, but your audio only ever reaches your own machine.

The phone falls back to uploading on its own if its browser has no speech recognition, so nothing breaks either way.

### Unlocking the microphone on the phone

Browsers refuse the microphone on a plain `http://` address. **Typing works immediately; voice needs a secure connection.** Two ways, pick one:

**A. Tell Chrome to trust your laptop** - 30 seconds, stays on your wifi.

1. On the phone, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`
2. Paste the address from your own printed link, without the token - e.g. `http://192.168.1.42:8765`
3. Set the dropdown to **Enabled**, relaunch Chrome

**B. Give it a real HTTPS address** - works from anywhere, not just home.

```powershell
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8765
```

It prints a public `https://something.trycloudflare.com` URL. Add `?token=...` to it and open that on the phone. Full app install, microphone, offline shell - everything works. The tunnel dies when you close the window, and anyone with the URL *and* token could reach it, so don't leave it up unattended.

### Getting reminders when the app is closed

The web app can't wake your phone by itself. For that, Phantom pushes through [ntfy](https://ntfy.sh):

1. Install **ntfy** from the Play Store
2. Subscribe to a topic name only you would guess - e.g. `phantom-sudarsan-7fk2q9`. Anyone who knows the topic can read it, so make it long and random
3. Put the same name in `config.toml`:

```toml
[notify]
ntfy_topic = "phantom-sudarsan-7fk2q9"
```

4. Test it: `python -m phantom push "hello from the laptop"`

Reminder text leaves your machine to do this, which is why it's off until you set the topic.

## Putting it somewhere that never sleeps

The laptop version only reminds you while the laptop is awake. To be reminded during a lecture, it has to live somewhere else.

[Fly.io](https://fly.io) runs this as-is - the same process, the same SQLite file, on a small persistent volume. There is a [Dockerfile](Dockerfile) and a [fly.toml](fly.toml) ready to go.

```powershell
winget install --id Fly.Flyctl
fly auth signup
fly launch --no-deploy            # keeps the settings in fly.toml
fly volumes create phantom_data --size 1 --region bom

fly secrets set PHANTOM_PROVIDER="groq"
fly secrets set GROQ_API_KEY="gsk_..."
fly secrets set PHANTOM_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(18))')"
fly secrets set PHANTOM_NTFY_TOPIC="phantom-yourname-7fk2q9"

fly deploy
```

Then open `https://<your-app>.fly.dev/?token=<the token you set>` on your phone.

Two settings in `fly.toml` matter more than they look: `auto_stop_machines = false` and `min_machines_running = 1`. Fly's default is to sleep a machine when no requests arrive - which would stop the reminder loop, i.e. the entire point. Don't turn those back on.

The hosted image deliberately leaves out Whisper, numpy and sounddevice, which is why 256MB is enough. Speech becomes text on the phone; `phantom listen` and audio upload stay laptop-only features.

**Why not Vercel or Netlify?** They run serverless functions - no persistent disk for SQLite, and nothing stays alive between requests to run a 60-second reminder poll. An app whose job is to interrupt you cannot live somewhere that cannot keep time.

### Configuring a hosted copy

No `config.toml` in the image, so these environment variables override the defaults:

| Variable | Sets |
| --- | --- |
| `PHANTOM_HOME` | where the database lives (`/data` on Fly) |
| `PHANTOM_TOKEN` | the pairing token, instead of generating one on disk |
| `PHANTOM_PORT` | the port to bind |
| `PHANTOM_SPEAK` | `false` - nobody can hear the server's speakers |
| `PHANTOM_STT` | `phone` or `server` |
| `PHANTOM_NTFY_TOPIC` | the push topic |
| `PHANTOM_PROVIDER` | `groq` or `anthropic` |
| `PHANTOM_MODEL` | a specific model, instead of the provider's default |
| `PHANTOM_PUBLIC_URL` | what a push notification should open when tapped |

## What it decides for you

- **What counts.** Thinking out loud is not a commitment. "I might learn CUDA sometime" is stored as an idea and never announced; "I need to submit the OS DA by Friday" is a deadline with a reminder attached.
- **When to speak.** Deadlines get a reminder ahead of time, not at the moment they expire. Ideas and notes are never announced - you ask for those. Nothing is spoken during quiet hours, and nothing repeats within `repeat_minutes`.

That "when should I interrupt?" judgement is the actual hard part of this project, and it's the thing to keep tuning.

## Layout

| File | Does |
| --- | --- |
| [phantom/pipeline.py](phantom/pipeline.py) | one utterance in, stored commitments out - shared by CLI and phone |
| [phantom/extract.py](phantom/extract.py) | the model call: utterance → structured items, Groq or Anthropic |
| [phantom/scheduler.py](phantom/scheduler.py) | quiet hours, reminder timing, what to say |
| [phantom/notify.py](phantom/notify.py) | reaching you: speech here, push to the phone |
| [phantom/server.py](phantom/server.py) | the phone app's API and the reminder loop |
| [phantom/web/](phantom/web/) | the installable phone app |
| [Dockerfile](Dockerfile) · [fly.toml](fly.toml) | the hosted deployment |
| [phantom/db.py](phantom/db.py) | SQLite storage |
| [phantom/cli.py](phantom/cli.py) | commands |
| [phantom/audio.py](phantom/audio.py) · [stt.py](phantom/stt.py) · [tts.py](phantom/tts.py) | mic, local transcription, system voice |

Your data lives in `data/` - `phantom.db`, the pairing token, and recordings if you turn on `keep_recordings`.

## A note on the token

`phantom serve` binds to your whole local network, and every `/api` route needs the token from `data/token.txt`. That's what stands between your Claude credits and anyone else on the wifi. Delete the file to rotate it - a new one is generated on next start, and phones will need re-pairing.

## Tests

```powershell
python -m unittest discover -s tests -t .
```

48 tests, no API key needed - parsing, storage, reminder logic, config layering, and the whole HTTP surface with Claude stubbed out.

## License

MIT - see [LICENSE](LICENSE).
