# ScamSpar

**Practise hanging up on a scammer before a real one calls.**

[![tests](https://github.com/Freddy28TM/scamspar/actions/workflows/ci.yml/badge.svg)](https://github.com/Freddy28TM/scamspar/actions/workflows/ci.yml)

An AI plays the scammer on a live phone call. You push back, interrupt, or fall for it. Then the voice changes: the
scammer is gone and a calm coach explains which pressure tactics were used, quotes the moment that mattered, and gives
you one sentence to say next time.

It is for older adults and the families who worry about them, and for anyone who freezes when a caller gets pushy.

## Twelve scams to practise

Bank fraud desk, family emergency, parcel fee, tech support, tax office threat, mobile money reversal, investment or
crypto, romance, fake job, lottery prize, power cut-off, and a boss who needs gift cards. Say the name, press 1 to 9
for the first nine, or say "surprise me". All organisations are fictional.

## Two ways to ring it

- **From any phone.** No app, no account, nothing to install.
- **From the web page.** Choose a scam and press the green button. You get live captions during the call and a scorecard
  afterwards: each pressure tactic, what you said, and what that did.

Say "again" and the same scammer rings back. They remember how the last call ended, open with a new line and lead with a
different tactic, and the coach tells you what changed.

## How it works

![Phones and the web page connect through Twilio Conversation Relay to the ScamSpar server, where a director, scammer, observer, referee and coach share each call](docs/images/architecture.png)

- **Twilio Conversation Relay** handles speech, turn detection and interruptions. Mid-call `config` messages change the
  voice, so each of the twelve scammers sounds like a different person and the coach always sounds like the coach.
- **The director** is plain code. It moves the scammer through that scam's real pressure tactics and sets the delivery to
  match, such as whispering for secrecy or stern for a threat. ElevenLabs v4 performs it.
- **The scammer** streams its reply word by word. Each scene opens with a scripted line, so it starts at once.
- **The observer** labels each thing the caller says while the scammer is replying, so it doesn't delay the scammer's
  first word.
- **Plain rules** decide when a scene ends, using the observer's labels.
- **Interruptions** trim the agent's memory to the words the caller actually heard.
- **Failures** always produce speech. If Claude is unavailable, the coach reads the written lesson for that scam.

| Where | What |
|---|---|
| `app/session.py` | the call: state machine, director, referee, interruptions, silence |
| `app/brain.py`, `app/prompts.py` | requests to Claude, and every prompt and scripted line |
| `app/scenarios.py` | the twelve scams, their voices and tactics |
| `app/server.py`, `app/watch.py`, `app/limits.py` | Twilio webhooks, the web page's API, live captions, daily limits |
| `web/` | the page, with no build step |
| `evals/` | checks how well the observer labels callers |

## Safety

- The call starts by saying it is an AI and a rehearsal. Callers play a made-up person, Alex Morgan.
- Runs of four or more digits, typed or spoken, are masked before text reaches Claude. Names and addresses can't be
  masked reliably, which is why callers are asked to make everything up.
- Calls are held in memory only and forgotten afterwards. The app logs outcomes and timings, not what was said. Twilio
  and Anthropic process call content under their own terms.
- "Stop the scene", or the star key, ends a scene immediately. The hash key hangs up on the scammer.
- If a caller says a real scam is happening, the rehearsal stops and gives scripted advice.
- The app never places calls, so it can't be used to ring anyone.
- Twilio's signature is checked on every webhook and socket. Calls are capped per caller, per day and by length, so a
  public number can't run up an open-ended bill. Callers are counted by salted hash, not by number.

## Decoy mode (optional, off by default)

Set `DECOY_ENABLED=true` and point a second number at `/decoy`. Forward unwanted calls there and Robin Pettigrew, who
can never find a pen, keeps the scammer talking. The decoy never gives out details, admits to being automated if asked
directly, and ends the call politely when the caller seems genuine. Check your local rules on automated
answering before using it.

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python simulate.py --offline     # try the call flow by typing, no accounts needed
.venv/bin/python -m pytest
```

For real replies, copy `.env.example` to `.env`, add an Anthropic API key, and run `.venv/bin/python simulate.py`.
Then check the observer with `.venv/bin/python evals/observer.py`.

### Test on your own computer

`.venv/bin/python scripts/dev_tunnel.py` gives this copy a temporary public address through a free Cloudflare quick
tunnel. It needs `cloudflared`, but no Cloudflare account. Add `--number +15551234567` once your keys are in `.env`, and
that Twilio number will ring your computer. Use a real host for anything others depend on.

### Connect a phone number

You need an upgraded Twilio account, because trial accounts can't use Conversation Relay.

1. In the Twilio Console, turn on the Predictive and Generative AI/ML features addendum under Voice settings, and buy a
   voice number.
2. Deploy the `Dockerfile` to any host that supports WebSockets, with one instance that doesn't sleep. Set
   `ANTHROPIC_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `PUBLIC_HOST`.
3. Put the same values in your local `.env`, then run `.venv/bin/python scripts/setup_twilio.py --number +15551234567`.
   It points the number at your server and sets up browser calls. Copy the values it adds to `.env` to your host.
4. Run `.venv/bin/python scripts/setup_twilio.py --check`, then ring it.

## Limits

- English only.
- Call state is in one process, so run one instance. A server restart ends the scene in progress.
- The observer can misjudge a line. A scene ends after eight turns whatever it decides.
- This is practice, not proof that someone is safe from scams.

## License

[MIT](LICENSE). The page includes the Twilio Voice SDK (Apache 2.0) and the Atkinson Hyperlegible typeface (SIL OFL 1.1);
their licenses are in `web/`.
