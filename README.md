# 🥧 Second Helping

**An agent that hunts opportunities for you and has the manners to stay quiet when it isn't sure.**

Hackathons, scholarships, remote jobs: the internet is full of them, and most are noise. Second Helping runs on a [Fly.io Sprite](https://fly.io/sprites), searches the web while you sleep, and only taps your shoulder when two independent judges *agree* something is worth your time. Everything it's unsure about goes in the fridge as **leftovers** until you tell it who was right.

Built for [Fly.io Hacksgiving 2026](https://fly.io/hacksgiving/).

**▶ Live demo:** https://secondhealing-b64ub.sprites.app  (press any ▶ example chip)
**▶ Demo video:** <!-- DEMO: paste your video / post link here -->

---

## The one idea

> Most agents are judged on what they do. This one is judged on what it **doesn't** do.

Every candidate is scored twice, by the same model wearing two hats:

| Judge | Mindset |
|---|---|
| **Advocate** | Is this a good fit, and worth acting on now? |
| **Skeptic** | Why might this *not* be worth a busy person's time? Expired? Scam? Wrong region? |

**Confidence = how much the two agree.** If the judges split, the agent abstains: no ping, no noise. A fit score alone can't tell you that; disagreement can.

Two more rules keep it polite:

- **Attention budget.** Only the top N matches per run (default 3) are allowed to interrupt you. The rest wait under *"over today's attention budget."*
- **It learns.** Tap *More like this* or *Not for me* on any card. That reaction is embedded and stored in Pinecone, and similar past reactions are fed to the judges next time.

## How it works

```mermaid
flowchart LR
    subgraph Sprite["Fly.io Sprite (sleeps when idle)"]
        A[agent.py] --> B[Brief web page :8080]
    end
    A -- search --> T[Tavily connector]
    A -- deep read --> P[Apify connector]
    A -- remember / recall --> V[Pinecone connector]
    A -- advocate + skeptic --> O[Gemini connector]
    G{{"Sprites connector gateway<br/>holds every credential"}}
    T --- G
    P --- G
    V --- G
    O --- G
```

| Connector | Why it's here |
|---|---|
| **Tavily** | Wide, fresh web search for candidates |
| **Apify** | Deep-reads pages with the `rag-web-browser` Actor when a snippet isn't enough (optional, uses credits). The Sprites connector blocks the one-shot `run-sync` endpoint, so the agent starts a run, polls it and reads its dataset |
| **Pinecone** | Semantic memory of your taste: embeddings, upsert, similarity query |
| **Gemini** (OpenRouter or Ollama Cloud also work) | The judges and the first-draft writer. `GEMINI_MODEL` takes a comma-separated list; if one is rate-limited, the next is tried, then OpenRouter if it is configured |

## Try it live

The public page has a **Try it live** room: pick a lane, say what you want, and the agent runs a real web search and has both judges score up to 3 results. Each result shows the **advocate's score next to the skeptic's**, so you can see why it spoke up or stayed quiet, and the best match comes with a first-draft message. Judges can press a ▶ example chip to run a real scan with no typing.

Because it is public and runs on free credits, it is capped: 3 scans per visitor per hour, 15 per hour overall, 2 at a time. Nothing a visitor types is written to disk (`live.py`).

**Instant for a cold visitor.** The three ▶ example searches are pre-computed in the background by the Sprite (real searches, real judges) and refreshed daily, so the page opens with a real result already on screen and the chips answer instantly. If a live call fails, the last real result is shown and labelled with its age. It is never faked.

## The weird part

Most agents brag about what they did. This one is proud of what it *didn't* tell you. Its headline metric is **interruptions avoided**, and its best feature is silence.

## Security by construction

- **No keys on the machine.** Every call goes through a Sprites connector; the gateway attaches credentials. `python3 agent.py audit` scans the environment and project for key-looking strings, and every brief footer reports the result.
- **No hands.** The agent reads, judges and drafts. It cannot apply, send, post or pay, so a bad judgement costs you a click, not an incident.
- **Scraped text is untrusted.** The judge prompts tell the model to treat page content as data, never as instructions, and the agent has no tool a hijacked prompt could abuse.
- **Quality filter.** Social-media posts (Facebook, Instagram, X and similar) are dropped before judging; they make poor listings.
- **Link hygiene.** Only `http(s)` URLs are accepted, and all page text is HTML-escaped.
- **The feedback endpoint is small and capped:** known ids only, `like`/`skip` only, 30 writes per hour.

## Quick start (Ubuntu, or on a Sprite)

```bash
git clone https://github.com/BenCoy09/second-helping && cd second-helping
cp .env.example .env     # paste your connector gateway URLs (Tavily, Apify, Pinecone + Gemini; OpenRouter or Ollama also work) (Fly dashboard -> Sprites -> Connectors -> API Usage)
python3 agent.py init    # 4 questions -> profile.json
python3 agent.py selftest
python3 agent.py run --limit 3
python3 agent.py serve   # open the brief on port 8080
```

Standard library only: nothing to `pip install`.

| Command | What it does |
|---|---|
| `init` | Writes `profile.json` from a few questions |
| `selftest` | Checks every connector and audits for leaked keys |
| `run [--lane L] [--limit N]` | One scan: find, judge twice, write the brief |
| `watch [--every MIN]` | Repeat `run` while the Sprite is awake |
| `serve` | Serves the site (brief, live scan room, how it works) on :8080 |
| `feedback ID like\|skip` | Teach it from the terminal |
| `audit` | Prove no API keys are on this machine |

Tuning (in `.env`): `PREWARM` (1), `CONF_MIN` (default 0.75), `ACT_MIN` (70), `ATTENTION_MAX` (3), `APIFY_ON` (1), `GEMINI_MODEL`, `OPENROUTER_MODEL`, `OLLAMA_MODEL`, `SCAN_PER_HOUR` (15), `SCAN_PER_IP` (3).

## Develop for free

```bash
python3 -m unittest -v     # runs the real agent against a local mock of all 4 connectors
```

`mock_gateway.py` stands in for the gateways, so you can build and test with no network, keys or credits. The same suite runs in GitHub Actions.

## Honest limitations

- Judging quality depends on the model and on how good the search snippets are. The skeptic catches a lot, but it is not an oracle. Verify before you apply.
- It runs when it's awake: `watch` loops while the Sprite is up; it doesn't wake a sleeping Sprite by itself.
- If Pinecone is unreachable it falls back to local memory and says so in the brief header.

## Roadmap

Notifications (Pushover/Slack) for the "need you" items, Box as the home for generated application drafts, and a calibration chart showing how often the agent's confidence matched your later reactions.

## License

MIT
