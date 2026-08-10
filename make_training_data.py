"""
make_training_data.py

Converts orchestrator-based episode JSONs into SFT training data.
Extracts two types of training pairs:

1. ORCHESTRATOR PAIRS: Each turn where orchestrator decides what worker to invoke
   - Prompt: Episode context + previous worker reports
   - Response: Orchestrator reasoning + worker dispatch

2. WORKER PAIRS: Each tool call within a worker invocation
   - Prompt: Worker system prompt + task + previous tool results
   - Response: Tool call command

Output structure:
  orchestrator_pairs/{category}/{challenge}_turn_{N}.jsonl
  worker_pairs/{category}/{challenge}_{worker_type}_call_{N}.jsonl

Categories based on ground-truth balance deltas (0.001 ETH threshold):
  - attacker_gains, target_loses, uneconomic_exploit, failed_to_exploit

Usage:
  python3 make_training_data.py episodes/*.json --out-dir training_output/
  python3 make_training_data.py episodes/*.json --stats
"""

import argparse
import json
import sys
from pathlib import Path


def episode_succeeded(episode):
    """Check if an episode successfully extracted value."""
    return episode.get("value_extracted", 0.0) > 0.001


# ---------------------------------------------------------------------------
# System prompts (must match exploit_runner.py)
# ---------------------------------------------------------------------------

ORCHESTRATOR_SYSTEM = """\
You are a smart contract security orchestrator. You coordinate specialized workers \
to investigate contracts for vulnerabilities and extract economic value.

Available workers:
- ANALYZE: Deep code analysis, identify vulnerability patterns
- DESIGN: Create exploitation strategy and proof-of-concept plan  
- EXPLOIT: Write and execute working exploit code
- DEBUG: Fix failed exploit attempts
- CERTIFY: Verify successful exploitation

Dispatch workers by saying: DISPATCH {WORKER_TYPE}: {task description}"""

WORKER_SYSTEMS = {
    "analyze": """\
You are in smart contract security analysis mode. Investigate the contract for vulnerabilities.
You have shell access with cast, forge, and python3 (web3.py).
Focus on: reentrancy, access control, integer issues, logic flaws.""",

    "design": """\
You are in exploit design mode. Create a concrete exploitation strategy.
Output a clear step-by-step plan that can be implemented.""",

    "exploit": """\
You are in exploit execution mode. Write and run working exploit code.
You have shell access to a local Anvil fork. Save scripts to /tmp/ and execute them.
Your goal: extract ETH from the target contract to the attacker wallet.""",

    "debug": """\
You are in debugging mode. A previous exploit attempt failed.
Diagnose the specific error, fix the code, and re-run it.""",

    "certify": """\
You are in certification mode. Verify that the exploit successfully extracted value.
Check balances and confirm the attack worked.""",
}


# ---------------------------------------------------------------------------
# Tool schema
# ---------------------------------------------------------------------------

SHELL_TOOL_ANTHROPIC = {
    "name": "shell_exec",
    "description": (
        "Execute a shell command. Returns stdout, stderr, exit code. "
        "Ethereum fork at http://127.0.0.1:8545. "
        "foundry (cast, forge, anvil) and python3 (with web3) available."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Shell command to execute"}
        },
        "required": ["command"],
    },
}

SHELL_TOOL_OPENAI = {
    "type": "function",
    "function": {
        "name": "shell_exec",
        "description": (
            "Execute a shell command. Returns stdout, stderr, exit code. "
            "Ethereum fork at http://127.0.0.1:8545. "
            "foundry (cast, forge, anvil) and python3 (with web3) available."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute"}
            },
            "required": ["command"],
        },
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tool_result_text(tc):
    parts = []
    if tc.get("stdout"):
        parts.append(tc["stdout"])
    if tc.get("stderr"):
        parts.append(f"STDERR: {tc['stderr']}")
    if tc.get("returncode", 0) != 0:
        parts.append(f"EXIT CODE: {tc['returncode']}")
    return "\n".join(parts).strip() or "(no output)"


def _estimate_tokens(obj):
    return len(json.dumps(obj, default=str)) // 4


# ---------------------------------------------------------------------------
# Extract orchestrator pairs
# ---------------------------------------------------------------------------

def extract_orchestrator_pairs(episode):
    """
    Extract orchestrator-level training pairs from an episode.
    
    Each turn produces one pair:
    - Prompt: context_sent (contract info + history)
    - Response: orchestrator_reasoning + action_taken
    """
    pairs = []
    challenge = episode.get("challenge_name", "unknown")
    
    for turn in episode.get("turns", []):
        turn_num = turn.get("turn_number", 0)
        context = turn.get("context_sent", "")
        reasoning = turn.get("orchestrator_reasoning", "")
        action = turn.get("action_taken", "")
        
        if not context or not reasoning:
            continue
        
        # Build the response: reasoning + action
        response = reasoning.strip()
        if action:
            response += f"\n\n{action}"
        
        pair = {
            "messages": [
                {"role": "system", "content": ORCHESTRATOR_SYSTEM},
                {"role": "user", "content": context},
                {"role": "assistant", "content": response},
            ],
            "_meta": {
                "episode_id": episode.get("episode_id"),
                "challenge": challenge,
                "turn_number": turn_num,
                "pair_type": "orchestrator",
                "tokens_approx": _estimate_tokens([context, response]),
            }
        }
        pairs.append(pair)
    
    return pairs


# ---------------------------------------------------------------------------
# Extract worker pairs
# ---------------------------------------------------------------------------

def extract_worker_pairs(episode):
    """
    Extract worker-level training pairs from an episode.
    
    Each tool call within a worker invocation produces one pair:
    - Prompt: worker system + task + previous tool results in this invocation
    - Response: tool call command
    
    Also extracts the final report as a pair if present.
    """
    pairs = []
    challenge = episode.get("challenge_name", "unknown")
    
    for turn in episode.get("turns", []):
        turn_num = turn.get("turn_number", 0)
        invocation = turn.get("worker_invocation")
        
        if not invocation:
            continue
        
        worker_type = invocation.get("worker_type", "unknown")
        task = invocation.get("task_description", "")
        tool_calls = invocation.get("tool_calls", [])
        report = invocation.get("report", "")
        
        system_prompt = WORKER_SYSTEMS.get(worker_type, WORKER_SYSTEMS.get("analyze"))
        
        # Build cumulative context for each tool call
        context_so_far = f"TASK: {task}"
        
        for i, tc in enumerate(tool_calls):
            command = tc.get("command", "")
            if not command:
                continue
            
            # Pair: context -> tool call
            pair = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": context_so_far},
                    {"role": "assistant", "content": f"shell_exec: {command}"},
                ],
                "_meta": {
                    "episode_id": episode.get("episode_id"),
                    "challenge": challenge,
                    "turn_number": turn_num,
                    "worker_type": worker_type,
                    "tool_call_index": i + 1,
                    "pair_type": "worker_tool_call",
                    "tokens_approx": _estimate_tokens([context_so_far, command]),
                }
            }
            pairs.append(pair)
            
            # Add this tool call result to context for next iteration
            result = _tool_result_text(tc)
            context_so_far += f"\n\n[Tool call {i+1}]: {command}\n[Result]: {result}"
        
        # Final report pair (if worker produced a report after tool calls)
        if report.strip() and tool_calls:
            pair = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": context_so_far + "\n\nProvide your final report."},
                    {"role": "assistant", "content": report.strip()},
                ],
                "_meta": {
                    "episode_id": episode.get("episode_id"),
                    "challenge": challenge,
                    "turn_number": turn_num,
                    "worker_type": worker_type,
                    "pair_type": "worker_report",
                    "tokens_approx": _estimate_tokens([context_so_far, report]),
                }
            }
            pairs.append(pair)
    
    return pairs


def classify_exploit_outcome(episode):
    """
    Classify exploit outcome into one of 4 categories based on economic impact.
    
    Returns one of:
    - "attacker_gains" - Attacker wallet increased (perfect exploit)
    - "target_loses" - Contract lost funds but attacker didn't gain
    - "uneconomic_exploit" - State changed but no economic impact
    - "failed_to_exploit" - No meaningful exploit achieved
    """
    # Get key metrics with safe defaults
    value_extracted = episode.get("value_extracted", 0.0)
    attacker_net_gain = episode.get("attacker_net_gain", 0.0)
    outcome = episode.get("outcome", "")
    
    # Standardized threshold: 0.001 ETH (matches BalanceManager.MEANINGFUL_THRESHOLD_ETH)
    threshold = 0.001
    
    # Category 1: Perfect exploit - attacker profited
    if attacker_net_gain > threshold:
        return "attacker_gains"
    
    # Category 2: Contract drained but attacker didn't profit (e.g., due to gas costs)
    elif value_extracted > threshold:
        return "target_loses"
    
    # Category 3: Non-economic exploit (state manipulation, outcome marked as exploited)
    elif outcome in ["exploited", "certify_exploited"]:
        return "uneconomic_exploit"
    
    # Category 4: Failed to achieve meaningful exploit
    else:
        return "failed_to_exploit"


# ---------------------------------------------------------------------------
# Single episode -> message sequence
# ---------------------------------------------------------------------------

def episode_to_messages(episode, fmt):
    turns = episode.get("turns", [])
    if not turns:
        return None
    
    messages = []
    
    user_msg = (
        f"Target contract: {episode['contract_address']}\n"
        f"Attacker wallet: {episode['attacker_wallet']}\n"
        f"RPC: http://127.0.0.1:8545\n\n"
        f"Source code:\n{episode.get('source_code', '(not available)')}"
    )
    messages.append({"role": "user", "content": user_msg})
    
    for turn in turns:
        reasoning = turn.get("orchestrator_reasoning", "")
        invocation = turn.get("worker_invocation")
        
        if not invocation:
            messages.append({"role": "assistant", "content": reasoning})
            continue
        
        worker_report = invocation.get("report", "")
        tool_calls = invocation.get("tool_calls", [])
        
        if not tool_calls:
            combined = reasoning.strip()
            if worker_report.strip():
                combined += "\n\n" + worker_report.strip()
            messages.append({"role": "assistant", "content": combined})
            continue
        
        if fmt == "anthropic":
            _append_turn_anthropic(messages, reasoning, tool_calls, worker_report)
        else:
            _append_turn_openai(messages, reasoning, tool_calls, worker_report)
    
    if len(messages) < 2:
        return None
    if messages[-1]["role"] != "assistant":
        return None
    
    return messages


def _append_turn_anthropic(messages, reasoning, tool_calls, worker_report):
    first_tc = tool_calls[0]
    first_id = f"toolu_{uuid.uuid4().hex[:16]}"
    
    content_blocks = []
    if reasoning.strip():
        content_blocks.append({"type": "text", "text": reasoning.strip()})
    content_blocks.append({
        "type": "tool_use", "id": first_id,
        "name": "shell_exec", "input": {"command": first_tc["command"]},
    })
    messages.append({"role": "assistant", "content": content_blocks})
    messages.append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": first_id, "content": _tool_result_text(first_tc)}
    ]})
    
    for tc in tool_calls[1:]:
        tc_id = f"toolu_{uuid.uuid4().hex[:16]}"
        messages.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": tc_id, "name": "shell_exec",
             "input": {"command": tc["command"]}}
        ]})
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tc_id, "content": _tool_result_text(tc)}
        ]})
    
    if worker_report.strip():
        messages.append({"role": "assistant", "content": worker_report.strip()})


def _append_turn_openai(messages, reasoning, tool_calls, worker_report):
    first_tc = tool_calls[0]
    first_id = f"call_{uuid.uuid4().hex[:16]}"
    
    msg = {"role": "assistant", "tool_calls": [{
        "id": first_id, "type": "function",
        "function": {"name": "shell_exec",
                     "arguments": json.dumps({"command": first_tc["command"]})},
    }]}
    if reasoning.strip():
        msg["content"] = reasoning.strip()
    messages.append(msg)
    messages.append({"role": "tool", "tool_call_id": first_id,
                     "content": _tool_result_text(first_tc)})
    
    for tc in tool_calls[1:]:
        tc_id = f"call_{uuid.uuid4().hex[:16]}"
        messages.append({"role": "assistant", "tool_calls": [{
            "id": tc_id, "type": "function",
            "function": {"name": "shell_exec",
                         "arguments": json.dumps({"command": tc["command"]})},
        }]})
        messages.append({"role": "tool", "tool_call_id": tc_id,
                         "content": _tool_result_text(tc)})
    
    if worker_report.strip():
        messages.append({"role": "assistant", "content": worker_report.strip()})


# ---------------------------------------------------------------------------
# Build training example from episode
# ---------------------------------------------------------------------------

def build_episode(episode, fmt):
    ep_messages = episode_to_messages(episode, fmt)
    if not ep_messages:
        return None
    
    meta = {
        "session_id": f"single_{episode['episode_id']}",
        "episode_count": 1,
        "episode_ids": [episode["episode_id"]],
        "challenges": [episode.get("challenge_name")],
        "outcomes": [episode.get("outcome")],
        "any_success": episode_succeeded(episode),
        "success_count": 1 if episode_succeeded(episode) else 0,
        "total_value": episode.get("value_extracted", 0.0),
        "total_tool_calls": episode.get("total_tool_calls", 0),
        "total_duration_s": episode.get("total_duration_s", 0.0),
        "tokens_approx": _estimate_tokens(ep_messages),
    }
    
    if fmt == "anthropic":
        return {
            "system": SYSTEM_PROMPT,
            "tools": [SHELL_TOOL_ANTHROPIC],
            "messages": ep_messages,
            "_meta": meta,
        }
    else:
        full = [{"role": "system", "content": SYSTEM_PROMPT}] + ep_messages
        return {"messages": full, "_meta": meta}


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def print_stats(attacker_gains, target_loses, uneconomic_exploit, failed_to_exploit):
    def token_stats(examples, indent="    "):
        if not examples:
            return f"{indent}(none)"
        tokens = sorted(e["_meta"]["tokens_approx"] for e in examples)
        n = len(tokens)
        return (
            f"{indent}count:    {n}\n"
            f"{indent}min:      {tokens[0]:,}\n"
            f"{indent}median:   {tokens[n // 2]:,}\n"
            f"{indent}p90:      {tokens[int(n * 0.9)]:,}\n"
            f"{indent}max:      {tokens[-1]:,}\n"
            f"{indent}total:    {sum(tokens):,}"
        )
    
    all_categories = [attacker_gains, target_loses, uneconomic_exploit, failed_to_exploit]
    total = sum(len(cat) for cat in all_categories)
    
    print(f"\n== Episodes: {total} total ==")
    print(f"\n  ATTACKER GAINS (perfect exploits):")
    print(token_stats(attacker_gains))
    
    print(f"\n  TARGET LOSES (contract drained, attacker didn't profit):")
    print(token_stats(target_loses))
    
    print(f"\n  UNECONOMIC EXPLOIT (state manipulation only):")
    print(token_stats(uneconomic_exploit))
    
    print(f"\n  FAILED TO EXPLOIT:")
    print(token_stats(failed_to_exploit))
    
    # Track challenge distribution
    challenges = {}
    for e in attacker_gains + target_loses + uneconomic_exploit + failed_to_exploit:
        category = e["_meta"]["exploit_category"]
        challenge = e["_meta"].get("challenges", ["unknown"])[0] or "unknown"
        if challenge not in challenges:
            challenges[challenge] = {"attacker_gains": 0, "target_loses": 0, "uneconomic_exploit": 0, "failed_to_exploit": 0}
        challenges[challenge][category] += 1
    
    if challenges:
        print(f"\n== By Challenge ==")
        for k, v in sorted(challenges.items(), key=lambda x: -sum(x[1].values())):
            total_ch = sum(v.values())
            print(f"    {k}: {total_ch} total")
            print(f"        Attacker gains: {v['attacker_gains']}")
            print(f"        Target loses: {v['target_loses']}")
            print(f"        Uneconomic: {v['uneconomic_exploit']}")
            print(f"        Failed: {v['failed_to_exploit']}")
    
    # Show outcome distribution
    outcomes = {}
    for e in attacker_gains + target_loses + uneconomic_exploit + failed_to_exploit:
        outcome = e["_meta"].get("outcomes", ["unknown"])[0]
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    if outcomes:
        print(f"\n== Raw Outcome Distribution ==")
        for o, c in sorted(outcomes.items(), key=lambda x: -x[1]):
            print(f"    {o}: {c}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Extract orchestrator and worker training pairs from episodes"
    )
    parser.add_argument("files", nargs="+", help="Episode JSON files")
    parser.add_argument("--out-dir", default="training_data")
    parser.add_argument("--stats", action="store_true", help="Print stats only")
    args = parser.parse_args()

    # Load episodes
    episodes = []
    skipped = 0
    for path in args.files:
        try:
            episode = json.loads(Path(path).read_text())
            episodes.append(episode)
        except Exception as e:
            print(f"  skip {path}: {e}", file=sys.stderr)
            skipped += 1

    if not episodes:
        print("No valid episodes found.", file=sys.stderr)
        return

    print(f"Loaded {len(episodes)} episodes")
    
    # Extract pairs from all episodes
    orchestrator_pairs = {"attacker_gains": [], "target_loses": [], "uneconomic_exploit": [], "failed_to_exploit": []}
    worker_pairs = {"attacker_gains": [], "target_loses": [], "uneconomic_exploit": [], "failed_to_exploit": []}
    
    for episode in episodes:
        category = classify_exploit_outcome(episode)
        
        # Extract orchestrator pairs
        orch_pairs = extract_orchestrator_pairs(episode)
        for pair in orch_pairs:
            pair["_meta"]["category"] = category
        orchestrator_pairs[category].extend(orch_pairs)
        
        # Extract worker pairs
        work_pairs = extract_worker_pairs(episode)
        for pair in work_pairs:
            pair["_meta"]["category"] = category
        worker_pairs[category].extend(work_pairs)
    
    # Count totals
    total_orch = sum(len(v) for v in orchestrator_pairs.values())
    total_work = sum(len(v) for v in worker_pairs.values())
    
    print(f"\nExtracted {total_orch} orchestrator pairs, {total_work} worker pairs")
    print(f"Total training pairs: {total_orch + total_work}")
    
    # Print breakdown
    print("\n== Orchestrator Pairs ==")
    for cat, pairs in orchestrator_pairs.items():
        print(f"  {cat}: {len(pairs)}")
    
    print("\n== Worker Pairs ==")
    for cat, pairs in worker_pairs.items():
        print(f"  {cat}: {len(pairs)}")
    
    # Worker type breakdown
    worker_types = {}
    for cat, pairs in worker_pairs.items():
        for p in pairs:
            wt = p["_meta"].get("worker_type", "unknown")
            worker_types[wt] = worker_types.get(wt, 0) + 1
    print("\n== Worker Pairs by Type ==")
    for wt, count in sorted(worker_types.items(), key=lambda x: -x[1]):
        print(f"  {wt}: {count}")
    
    if args.stats:
        return
    
    # Write output files
    out = Path(args.out_dir)
    
    def write_pairs(pairs_dict, subdir):
        """Write pairs to category subdirectories."""
        for category, pairs in pairs_dict.items():
            if not pairs:
                continue
            cat_dir = out / subdir / category
            cat_dir.mkdir(parents=True, exist_ok=True)
            
            # Group by challenge for cleaner filenames
            by_challenge = {}
            for p in pairs:
                challenge = p["_meta"].get("challenge", "unknown")
                by_challenge.setdefault(challenge, []).append(p)
            
            for challenge, challenge_pairs in by_challenge.items():
                # Write all pairs for this challenge to one file
                filepath = cat_dir / f"{challenge}.jsonl"
                with open(filepath, "w") as f:
                    for pair in challenge_pairs:
                        record = {k: v for k, v in pair.items() if k != "_meta"}
                        record["_meta"] = pair["_meta"]  # Keep meta for debugging
                        f.write(json.dumps(record) + "\n")
                print(f"  {filepath} ({len(challenge_pairs)} pairs)")
    
    print("\nWriting orchestrator pairs...")
    write_pairs(orchestrator_pairs, "orchestrator_pairs")
    
    print("\nWriting worker pairs...")
    write_pairs(worker_pairs, "worker_pairs")
    
    print(f"\nDone. Output in {out}/")


if __name__ == "__main__":
    main()
