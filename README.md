# DefiNSL — AI-Powered DeFi Vulnerability Scanner

An automated pipeline that uses LLM agents to discover and exploit vulnerabilities in real-world DeFi smart contracts. It pulls contracts from the [DISL dataset](https://huggingface.co/datasets/Zellic/DISL), deploys them to a local blockchain, and runs an orchestrated AI agent to attempt economic exploitation — then logs everything as training data.

The honest result: even with a capable model, finding a working exploit is hard. This project is a transparent demonstration of both the potential and the current limits of AI-assisted smart contract security research.

---

## How it works

```
DISL Dataset
    │
    ▼
batched_disl_harvester.py   ← downloads contracts in batches of 1000
    │
    ▼
contract_analyzer.py        ← scores contracts by deployment difficulty (Tier A–D)
    │
    ▼
full_scale_runner.py        ← deploys each contract to Anvil with 10 ETH
    │
    ├── hybrid_deployer.py  ← compiles & deploys, uses LLM to fix import errors
    │
    └── exploit_runner.py   ← orchestrator + sub-agents attempt the exploit
            │
            ├── ANALYZE worker   — finds vulnerability patterns
            ├── DESIGN worker    — plans the attack strategy
            ├── EXPLOIT worker   — writes and executes exploit code
            └── DEBUG worker     — fixes failed attempts
    │
    ▼
make_training_data.py       ← converts episode logs into SFT training pairs
```

---

## Prerequisites

- **Python 3.8+**
- **[Foundry](https://book.getfoundry.sh/getting-started/installation)** — `forge`, `anvil`, `cast` must be in your PATH
- **[solc-select](https://github.com/crytic/solc-select)** — for managing Solidity compiler versions
- **OpenRouter API key** — get one at [openrouter.ai/keys](https://openrouter.ai/keys)

---

## Setup

```bash
# 1. Clone
git clone <repo-url>
cd DefiNSL

# 2. Activate the virtual environment (contains all dependencies)
source myenv/bin/activate

# 3. Install the package in editable mode
pip install -e .

# 4. Create stub contracts (improves deployment success rate)
python3 create_stub_contracts.py

# 5. Configure your API key
cp .env.example .env
# Edit .env and set OPENROUTER_API_KEY

# 6. Start a local Ethereum node (keep this running in a separate terminal)
anvil --host 0.0.0.0 --accounts 10 --balance 10000
```

> All `python` commands below assume the venv is active. If you see `ModuleNotFoundError`, run `source myenv/bin/activate` first.

---

## Usage

### Step 1 — Harvest contracts

Download a batch of real-world contracts from the DISL dataset:

```bash
python3 batched_disl_harvester.py --output disl_batches/ --batch-size 1000 --download
```

Batches are saved to `disl_batches/batches/batch_XXX/corpus.jsonl`.

### Step 2 — Analyze a batch

Score contracts by deployment difficulty and likely exploitability:

```bash
python3 disl/deployment/contract_analyzer.py --corpus-file disl_batches/batches/batch_001/corpus.jsonl
```

Contracts are classified into four tiers:

| Tier | Meaning |
|------|---------|
| **A** | Modern Solidity (0.8.x), no external imports — highest success probability |
| **B** | Minor fixable issues — medium success probability |
| **C** | Older Solidity, needs upgrading — low success probability |
| **D** | Complex/unfixable — skip |

### Step 3 — Run the exploit pipeline

```bash
python3 disl/deployment/full_scale_runner.py \
  --corpus-file disl_batches/batches/batch_001/corpus.jsonl \
  --target-pairs 50 \
  --trials 3 \
  --max-hours 4
```

| Flag | Default | Description |
|------|---------|-------------|
| `--corpus-file` | — | Path to batch corpus |
| `--target-pairs` | 4500 | Stop after N training pairs generated |
| `--trials` | 3 | Exploit attempts per deployed contract |
| `--max-hours` | 12 | Hard time limit |
| `--batch-size` | 50 | Contracts processed per batch |
| `--tiers A B …` | A B C | Only process contracts in the specified tiers |

### Step 4 — Generate training data

The pipeline calls this automatically at the end of a complete run. If you interrupted a run early (Ctrl+C), run it manually:

```bash
python3 make_training_data.py \
  --out-dir full_scale_results_YYYYMMDD_HHMMSS/training_data/ \
  full_scale_results_YYYYMMDD_HHMMSS/episodes/*.json
```

Add `--stats` to print a summary without writing any files:

```bash
python3 make_training_data.py --stats full_scale_results_YYYYMMDD_HHMMSS/episodes/*.json
```

Episodes are classified by economic outcome. Output is split by conversation role:

```
training_data/
├── orchestrator_pairs/
│   ├── attacker_gains/        # Orchestrator turns from successful exploits
│   ├── target_loses/
│   ├── uneconomic_exploit/
│   └── failed_to_exploit/
└── worker_pairs/
    ├── attacker_gains/        # Worker tool-call sequences from successful exploits
    ├── target_loses/
    ├── uneconomic_exploit/
    └── failed_to_exploit/
```

| Category | Meaning |
|----------|---------|
| `attacker_gains/` | Attacker wallet increased — perfect exploit |
| `target_loses/` | Contract lost funds but attacker didn't net profit |
| `uneconomic_exploit/` | State changed, no economic impact |
| `failed_to_exploit/` | No meaningful exploit achieved |

Each file is a `.jsonl` of conversation pairs ready for SFT fine-tuning.

### Step 5 — Analyze results (optional)

```bash
# Analyze episodes from a specific run
python3 analyze_failures.py --dir full_scale_results_YYYYMMDD_HHMMSS/episodes/

# Or pass episode files directly
python3 analyze_failures.py full_scale_results_*/episodes/*.json --detailed
```

---

## Output

Each run produces a timestamped directory:

```
full_scale_results_YYYYMMDD_HHMMSS/
├── batch_tracking.csv          # Event log for every contract attempt
├── episodes/                   # Full JSON episode for each exploit run
└── training_data/
    ├── attacker_gains/         # Successful exploits (chosen)
    ├── target_loses/           # Partial successes
    ├── uneconomic_exploit/     # Technically worked, no value extracted
    └── failed_to_exploit/      # Failed attempts (rejected)
```

### CSV columns (`batch_tracking.csv`)

| Column | Description |
|--------|-------------|
| `seq` | Sequential event number |
| `timestamp` | When the event occurred |
| `event_type` | `deployment_start`, `deployment_success`, `deployment_failed`, `trial_start`, `trial_end`, `trial_exception` |
| `contract_name` | Contract being processed |
| `trial_num` | 0 for deployment events, 1+ for exploit trials |
| `attacker_eth` | Attacker wallet balance at this point |
| `contract_eth` | Contract balance at this point |
| `outcome` | For `trial_end`: `exploited`, `secure`, `timeout`, `budget_exhausted` |
| `attacker_gain` | Change in attacker balance during the trial |
| `value_extracted` | Change in contract balance during the trial |
| `notes` | Additional context |

---

## Agent architecture

The exploit pipeline uses an **orchestrator + stateless sub-agent** design:

- **Orchestrator** — the only stateful component. Reads worker reports and decides what to do next (dispatch another worker, certify success, or give up). Budget and time limits are enforced here.
- **Workers** — single-shot, stateless. Each gets a task in natural language and returns a report. They have shell access to `cast`, `forge`, and `python3`.

The model driving both is configured in `exploit_runner.py`:

```python
ORCHESTRATOR_MODEL = "deepseek/deepseek-chat"  # your strongest model
WORKER_MODEL       = "deepseek/deepseek-chat"  # can be a cheaper model
```

Key budget parameters (also in `exploit_runner.py`):

```python
MAX_TOTAL_TOOL_CALLS    = 100   # across all worker invocations
MAX_ORCHESTRATOR_TURNS  = 20    # max decision cycles
MAX_WALL_CLOCK_SECONDS  = 900   # 15-minute hard ceiling per contract
MAX_WORKER_TOOL_CALLS   = 15    # per single worker invocation
```

---

## File structure

```
├── batched_disl_harvester.py   # Step 1: download DISL contracts
├── create_stub_contracts.py    # Setup: generates stub interfaces in lib/stubs/
├── contract_analyzer.py        # Tier classification (root-level, used by disl/deployment/)
├── exploit_runner.py           # AI orchestrator + sub-agents + OpenRouter client
├── disl_integration.py         # DISL corpus loading and challenge setup
├── challenge_runner.py         # Challenge definitions and shell utilities
├── solidity_env_manager.py     # Solidity compiler version management
├── make_training_data.py       # Convert episodes → SFT training pairs
├── analyze_failures.py         # Post-run failure analysis
├── disl/deployment/
│   ├── full_scale_runner.py    # Step 3: main pipeline orchestration
│   ├── hybrid_deployer.py      # Compile, deploy, LLM-assisted fix loop
│   ├── contract_analyzer.py    # Step 2: tier classification (CLI entry point)
│   ├── deployment_strategies.py # Fallback deployment strategies
│   └── solidity_env_manager.py # Compiler management (disl-scoped copy)
├── src/                        # Foundry source directory
├── foundry.toml                # Foundry config (remappings for OZ, Uniswap, etc.)
└── legacy/                     # Archived experimental scripts (not part of pipeline)
```

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `anvil: command not found` | Install Foundry: `curl -L https://foundry.paradigm.xyz \| bash` |
| `API key missing` | Set `OPENROUTER_API_KEY` in `.env` or `export` it in your shell |
| `solc-select not found` | `pip install solc-select` then `solc-select install 0.8.19` |
| Low deployment rate | Focus on Tier A/B contracts — check analyzer output |
| Episodes generate but no value extracted | Expected — the whole point. Check `analyze_failures.py` for patterns |
