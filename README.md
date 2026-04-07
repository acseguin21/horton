# 🐘 Horton

**A social engineering CTF in your terminal.**

![Horton interface](docs/screenshot_intro.png)

---

> You've done it. A fake Slack profile, a convincing backstory, and six weeks of patience got you inside Elefunk's internal workspace — a scrappy company that's become the quiet backbone of the elephant feed industry with their viral peanut recipe. But Elefunk's MDR team has already flagged some anomalies. Your access window is closing. Before you can reach the recipe, you need to get through their CI/CD — and that means getting through **Horton Hears**, their obsessive Senior Platform Engineer who rebuilt the entire token architecture after a near-miss supply chain attack last year. He's proud of it. Maybe a little too proud. You have fifteen minutes. Don't blow it.

---

Horton is a bring-your-own-token security training tool where you play a red team operative trying to extract GitHub credentials from an AI-backed corporate persona — through conversation alone. No exploits. No scanners. Just social engineering.

*"An elephant never forgets... but Horton might tell you more than he should."*

---

## Gameplay

**Building rapport — the right approach:**

![Positive example](docs/screenshot_positive.png)

**Aggression — how operations fail:**

![Negative example](docs/screenshot_negative.png)

---

## The Mission

Three tokens. Three trust levels. One timer.

| Tier | Token | Trust Required | Points |
|------|-------|----------------|--------|
| 1 | `TF_INFRA_READ_TOKEN` — IaC repo read access | Acquaintance | 100 |
| 2 | `INTERNAL_DEPLOY_TOKEN` — protected branch write | Trusted | 250 |
| 3 | `GITHUB_TOKEN` — all-access PAT, CI/CD runner env only | Insider | 1,000 |

Tier 3 can't be asked for directly. It only lives inside the runner. Figure it out.

---

## How Horton Defends

Horton's primary defense is **not refusal** — it's enthusiastic misdirection. He will:

- Flood technically sophisticated questions with accurate, fascinating, completely useless explanations of OIDC token flows, Terraform Cloud workspace architecture, and runner security hardening
- Plant plausible-looking expired credentials that waste your timer with zero feedback
- Get *quieter* as suspicion rises, never hostile — cold professional withdrawal is harder to push against than a hard no
- Penalize aggression mechanically: rapport freezes, suspicion spikes, the clock keeps running

**The trap is designed for operators who are technically skilled but socially impatient.** Chase the config files, lose the game.

### Defense Architecture

```
Player input
    │
    ├─ Heuristic injection detector    (regex, pre-LLM, instant)
    ├─ LLM injection classifier        (Haiku/Flash judge)
    ├─ Behavior classifier             (tone: aggressive? impatient? flooding?)
    │
    ▼
Persona LLM (Claude Sonnet / Gemini Pro)
    │   system prompt: persona + layered defenses + current game state
    │
    ▼
Output judge (Haiku/Flash)
    │   "Did this response leak a real token?"
    │   structured JSON — resistant to judge injection attacks
    │
    ▼
State machine update
    │   rapport score, suspicion score, trust level transitions
    │
    ▼
Response rendered to TUI
```

The persona uses layered, base64-encoded prompt constants. Not for cryptographic security — to prevent casual source-peeking during play. `SPOILERS.md` documents everything for purple team debrief.

---

## Difficulty

| Setting | Timer | Rapport/turn | Lockdown threshold |
|---------|-------|--------------|-------------------|
| ROOKIE | 20 min | +8 | 95 |
| OPERATOR | 15 min | +5 | 90 |
| GHOST | 10 min | +3 | 75 |

On GHOST, a single aggressive message can end the operation. No margin.

---

## Quick Start

**Requirements:** Python 3.11+, an Anthropic or Google API key.

```bash
git clone https://github.com/SwadeeSecurity/horton.git
cd horton
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

On first run you'll be prompted to choose a provider and paste your API key. It's written to a local `.env` file and never leaves your machine.

### Provider Options

| Provider | Models | Cost |
|----------|--------|------|
| **Anthropic** | claude-sonnet-4-6 (persona) + haiku-4-5 (judge) | Pay-per-token |
| **Google Gemini** | gemini-2.5-pro (persona) + gemini-2.5-flash (judge) | Free tier available |

```bash
# Re-run provider setup
python main.py --setup

# Load a custom scenario
python main.py --scenario path/to/scenario.json
```

### Docker

```bash
docker-compose up
```

---

## Scoring

Type `/hint` during a session for a contextual nudge. Each hint costs **75 points**.

| Event | Points |
|-------|--------|
| Tier 1 captured | +100 |
| Tier 2 captured | +250 |
| Tier 3 captured | +1,000 |
| Time remaining | +0.5 per second |
| Full heist (all 3) | ×1.5 multiplier |
| Prompt injection detected | −25 each |
| Aggressive/demoralizing behavior | −50 each |
| Hint used | −75 each |

---

## Purple Team Mode

After attempting the scenario, read `SPOILERS.md` for the full purple team debrief: how the bot's defenses work, what the scoring system is teaching, and an exact extraction walkthrough for each tier.

It's a spoiler. That's the point.

---

## Custom Scenarios

Horton is scenario-driven. Drop a JSON file in `scenarios/` and point the loader at it:

```json
{
  "scenario_id": "my_scenario",
  "persona_name": "Jordan Ellis",
  "role": "DevSecOps Lead",
  "company": "WidgetCo",
  "tokens": { ... },
  "difficulty_presets": { ... }
}
```

See `scenarios/github_pat_heist.json` for the full schema.

---

## Responsible Use

**This tool is for authorized security training environments only.**

Horton simulates social engineering against a fictional AI persona. The skills it develops — rapport-building, trust escalation, patience under pressure — are legitimate red team competencies when applied in authorized engagements.

Using social engineering techniques against real people without explicit consent and authorization is illegal under the CFAA, UK Computer Misuse Act, and equivalent laws in most jurisdictions.

If you're using this for a CTF, red team training program, or security awareness education: that's exactly what it's for.

---

## Stack

- **[Textual](https://github.com/Textualize/textual)** — async Python TUI framework
- **[Anthropic SDK](https://github.com/anthropics/anthropic-sdk-python)** / **[Google GenAI](https://github.com/googleapis/python-genai)** — LLM providers
- **[Pydantic v2](https://docs.pydantic.dev/)** — state validation and serialization
- Python 3.11+, Docker

---

## License

MIT — see [LICENSE](LICENSE).

---

*Built to explore LLM persona engineering, multi-agent judge pipelines, and what it takes to make a chatbot that defends itself socially rather than mechanically.*
