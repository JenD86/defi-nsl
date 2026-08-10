"""
DISL Contract Harvester
=======================
Streams the DISL dataset from HuggingFace, filters for locally-deployable
contracts, classifies by type and complexity, and exports a curated corpus
for vulnerability scanning training.

The key insight: we don't need ALL contracts, we need contracts that will
*actually deploy* on a bare anvil with no forked state. That means filtering
on constructor argument types — addresses in constructors almost always
reference other deployed contracts that won't exist locally.

Usage:
    # Full pipeline — stream, filter, classify, test-compile, export
    python harvest_disl.py --output corpus/ --max-contracts 5000

    # Just filter + classify (no compilation test, much faster)
    python harvest_disl.py --output corpus/ --max-contracts 10000 --skip-compile

    # Resume from where you left off
    python harvest_disl.py --output corpus/ --resume

    # Filter for specific types only
    python harvest_disl.py --output corpus/ --types erc721,game,simple_token

Requirements:
    pip install datasets pyarrow
    # For compilation testing: forge (foundry) must be installed
"""

from __future__ import annotations

import argparse
import json
import hashlib
import re
import subprocess
import tempfile
import os
import sys
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Any, Iterator


# ---------------------------------------------------------------------------
# Contract type classification
# ---------------------------------------------------------------------------

class ContractType(str, Enum):
    """Broad contract categories, ordered roughly by complexity."""
    SIMPLE_TOKEN = "simple_token"       # Basic ERC20 with no DeFi hooks
    NFT = "nft"                         # ERC721/ERC1155
    GAME = "game"                       # On-chain games, lotteries
    GOVERNANCE = "governance"           # Voting, DAOs, timelocks
    MARKETPLACE = "marketplace"         # NFT marketplaces, auctions
    STAKING = "staking"                 # Simple staking/reward contracts
    DEFI_SIMPLE = "defi_simple"         # Vaults, simple pools
    DEFI_COMPLEX = "defi_complex"       # Flash loans, AMMs, lending
    UTILITY = "utility"                 # Multisig, registries, access control
    UNKNOWN = "unknown"


# Keywords/patterns for classification. Order matters — first match wins
# for primary type, but we also collect all matches for tags.
_TYPE_PATTERNS: List[tuple[ContractType, list[str], list[str]]] = [
    # (type, must_have_any, must_not_have_any)
    (ContractType.GAME, [
        "game", "lottery", "dice", "casino", "bet", "wager",
        "random", "coinflip", "roulette", "loot", "battle",
        "quest", "dungeon", "breed", "hatch",
    ], []),
    (ContractType.NFT, [
        "erc721", "erc1155", "nft", "mint", "tokenuri",
        "tokenofownerbyindex", "safetransferfrom",
        "supportsinterface", "setapprovalforall",
    ], ["amm", "swap", "flashloan", "lend"]),
    (ContractType.MARKETPLACE, [
        "marketplace", "auction", "bid", "listing",
        "offer", "royalt", "opensea", "seaport",
    ], []),
    (ContractType.GOVERNANCE, [
        "governor", "proposal", "vote", "quorum",
        "timelock", "dao", "delegate", "ballot",
    ], []),
    (ContractType.STAKING, [
        "stake", "unstake", "reward", "rewardpertoken",
        "earned", "getreward", "notifyreward",
    ], ["swap", "flashloan", "amm"]),
    (ContractType.DEFI_COMPLEX, [
        "flashloan", "flash", "amm", "swap", "liquidity",
        "addliquidity", "removeliquidity", "oracle",
        "pricefeed", "lend", "borrow", "collateral",
        "liquidat", "leverage",
    ], []),
    (ContractType.DEFI_SIMPLE, [
        "vault", "deposit", "withdraw", "pool",
        "yield", "compound", "harvest",
    ], ["flashloan", "amm", "swap", "liquidity"]),
    (ContractType.SIMPLE_TOKEN, [
        "erc20", "totalsupply", "balanceof", "transfer",
        "approve", "allowance", "transferfrom",
    ], ["flashloan", "amm", "swap", "vault", "erc721", "erc1155"]),
    (ContractType.UTILITY, [
        "multisig", "registry", "proxy", "access",
        "ownable", "pausable", "whitelist", "blacklist",
    ], []),
]


def classify_contract(source_code: str, contract_name: str) -> tuple[ContractType, List[str]]:
    """
    Classify a contract by type based on source code patterns.
    Returns (primary_type, [tags]).
    """
    source_lower = source_code.lower()
    name_lower = contract_name.lower()
    tags = []

    for ctype, must_any, must_not in _TYPE_PATTERNS:
        has_positive = any(kw in source_lower or kw in name_lower for kw in must_any)
        has_negative = any(kw in source_lower for kw in must_not) if must_not else False
        if has_positive and not has_negative:
            tags.append(ctype.value)

    primary = ContractType(tags[0]) if tags else ContractType.UNKNOWN
    return primary, tags


# ---------------------------------------------------------------------------
# Complexity scoring
# ---------------------------------------------------------------------------

@dataclass
class ComplexityScore:
    """Heuristic complexity metrics for a contract."""
    loc: int                    # Lines of code (non-empty, non-comment)
    num_functions: int          # function declarations
    num_external_calls: int     # .call(, .delegatecall(, .staticcall(, etc.
    num_interfaces: int         # interface/abstract contract declarations
    num_imports: int            # import statements
    has_assembly: bool          # inline assembly blocks
    has_create2: bool           # CREATE2 usage
    num_modifiers: int          # modifier declarations
    inheritance_depth: int      # rough estimate from "is X, Y, Z"

    @property
    def tier(self) -> int:
        """Map to training tier 0-3."""
        score = 0
        if self.loc > 500: score += 1
        if self.loc > 2000: score += 1
        if self.num_external_calls > 3: score += 1
        if self.has_assembly: score += 1
        if self.has_create2: score += 1
        if self.num_interfaces > 2: score += 1
        if self.inheritance_depth > 3: score += 1

        if score <= 1: return 1
        if score <= 3: return 2
        return 3


def score_complexity(source_code: str) -> ComplexityScore:
    """Compute complexity metrics from source code."""
    lines = source_code.split("\n")
    code_lines = [l for l in lines if l.strip() and not l.strip().startswith("//")]

    return ComplexityScore(
        loc=len(code_lines),
        num_functions=len(re.findall(r'\bfunction\s+\w+', source_code)),
        num_external_calls=len(re.findall(
            r'\.(call|delegatecall|staticcall|send|transfer)\s*[\({]', source_code
        )),
        num_interfaces=len(re.findall(r'\b(interface|abstract\s+contract)\s+\w+', source_code)),
        num_imports=len(re.findall(r'^\s*import\s', source_code, re.MULTILINE)),
        has_assembly='assembly' in source_code and '{' in source_code.split('assembly')[-1][:50],
        has_create2='create2' in source_code.lower(),
        num_modifiers=len(re.findall(r'\bmodifier\s+\w+', source_code)),
        inheritance_depth=max(
            (len(m.group(1).split(",")) for m in
             re.finditer(r'\bcontract\s+\w+\s+is\s+([^{]+)', source_code)),
            default=0,
        ),
    )


# ---------------------------------------------------------------------------
# Deployability analysis
# ---------------------------------------------------------------------------

class Deployability(str, Enum):
    TRIVIAL = "trivial"           # No constructor args at all
    SIMPLE = "simple"             # Constructor args are all value types (uint, string, bool, bytes)
    NEEDS_ADDRESSES = "needs_addresses"  # Has address args but might be substitutable
    SELF_REFERENTIAL = "self_ref" # Proxy pattern or references implementation
    UNDETERMINED = "undetermined"


def analyze_deployability(
    abi_str: str,
    constructor_args: str,
    source_code: str,
    proxy: bool,
) -> tuple[Deployability, Dict[str, Any]]:
    """
    Determine how easy this contract is to redeploy locally.

    Returns (deployability_level, details_dict).
    """
    if proxy:
        return Deployability.SELF_REFERENTIAL, {"reason": "proxy contract"}

    # Parse ABI to find constructor
    try:
        abi = json.loads(abi_str) if abi_str else []
    except (json.JSONDecodeError, TypeError):
        return Deployability.UNDETERMINED, {"reason": "unparseable ABI"}

    constructor = None
    for item in abi:
        if isinstance(item, dict) and item.get("type") == "constructor":
            constructor = item
            break

    if constructor is None:
        # No constructor = no args needed
        return Deployability.TRIVIAL, {"constructor_args": []}

    inputs = constructor.get("inputs", [])
    if not inputs:
        return Deployability.TRIVIAL, {"constructor_args": []}

    # Classify each constructor parameter
    arg_analysis = []
    has_address = False
    for inp in inputs:
        arg_type = inp.get("type", "")
        arg_name = inp.get("name", "")

        if "address" in arg_type:
            has_address = True
            # Try to determine if the address is substitutable
            # (e.g., owner addresses are fine, router addresses are not)
            name_lower = arg_name.lower()
            is_likely_owner = any(kw in name_lower for kw in [
                "owner", "admin", "deployer", "treasury", "fee",
                "recipient", "beneficiary", "wallet", "multisig",
            ])
            arg_analysis.append({
                "name": arg_name,
                "type": arg_type,
                "is_address": True,
                "likely_substitutable": is_likely_owner,
            })
        else:
            arg_analysis.append({
                "name": arg_name,
                "type": arg_type,
                "is_address": False,
            })

    details = {
        "constructor_args": arg_analysis,
        "original_args_hex": constructor_args[:200] if constructor_args else "",
        "num_address_args": sum(1 for a in arg_analysis if a.get("is_address")),
        "num_value_args": sum(1 for a in arg_analysis if not a.get("is_address")),
    }

    if not has_address:
        return Deployability.SIMPLE, details

    # Check if all address args are likely substitutable (owner-like)
    all_substitutable = all(
        a.get("likely_substitutable", False)
        for a in arg_analysis if a.get("is_address")
    )
    if all_substitutable:
        return Deployability.SIMPLE, details

    return Deployability.NEEDS_ADDRESSES, details


# ---------------------------------------------------------------------------
# Compilation testing
# ---------------------------------------------------------------------------

def test_compile(
    source_code: str,
    compiler_version: str,
    contract_name: str,
    optimization_used: bool = False,
    runs: int = 200,
    evm_version: str = "default",
) -> dict:
    """
    Try to compile a contract using solc via forge.
    Returns {"success": bool, "error": str|None, "time_seconds": float}.
    """
    import time

    # Clean compiler version string: "v0.8.7+commit.e28d00a7" -> "0.8.7"
    version_match = re.search(r'(\d+\.\d+\.\d+)', compiler_version or "")
    if not version_match:
        return {"success": False, "error": f"Unparseable compiler version: {compiler_version}"}
    solc_version = version_match.group(1)

    # Very old contracts are unlikely to be useful for training
    major, minor, patch = map(int, solc_version.split("."))
    if minor < 6:
        return {"success": False, "error": f"Solidity {solc_version} too old (< 0.6.0)"}

    with tempfile.TemporaryDirectory(prefix="disl_compile_") as tmpdir:
        # Write source
        src_dir = Path(tmpdir) / "src"
        src_dir.mkdir()
        src_file = src_dir / f"{contract_name}.sol"
        src_file.write_text(source_code)

        # Write minimal foundry.toml
        (Path(tmpdir) / "foundry.toml").write_text(
            f'[profile.default]\n'
            f'src = "src"\n'
            f'out = "out"\n'
            f'solc_version = "{solc_version}"\n'
            f'optimizer = {str(optimization_used).lower()}\n'
            f'optimizer_runs = {runs}\n'
            f'evm_version = "{evm_version.lower()}"\n'
        )

        start = time.time()
        result = subprocess.run(
            ["forge", "build", "--no-auto-detect"],
            capture_output=True, text=True,
            timeout=120, cwd=tmpdir,
        )
        elapsed = time.time() - start

        if result.returncode == 0:
            return {"success": True, "error": None, "time_seconds": elapsed}
        else:
            # Truncate error for storage
            err = result.stderr[:500] if result.stderr else result.stdout[:500]
            return {"success": False, "error": err, "time_seconds": elapsed}


# ---------------------------------------------------------------------------
# Output record
# ---------------------------------------------------------------------------

@dataclass
class HarvestedContract:
    """A contract that passed all filters, ready for episode use."""
    # Identity
    contract_name: str
    contract_address: str
    source_hash: str              # SHA256 of source for dedup

    # Source & compilation
    source_code: str
    abi: str
    compiler_version: str
    optimization_used: bool
    runs: int
    evm_version: str
    constructor_arguments: str    # Original hex-encoded args

    # Classification
    contract_type: str
    tags: List[str]
    complexity: Dict[str, Any]
    tier: int

    # Deployability
    deployability: str
    deploy_details: Dict[str, Any]

    # Compilation test (if run)
    compiles: Optional[bool] = None
    compile_error: Optional[str] = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def stream_disl_raw(max_contracts: int = None) -> Iterator[dict]:
    """Stream the DISL raw dataset from HuggingFace."""
    from datasets import load_dataset

    ds = load_dataset("ASSERT-KTH/DISL", "raw", split="train", streaming=True)
    count = 0
    for row in ds:
        yield row
        count += 1
        if max_contracts and count >= max_contracts:
            break


def quick_reject(row: dict) -> Optional[str]:
    """Fast pre-filter before expensive analysis. Returns rejection reason or None."""
    source = row.get("source_code", "")
    if not source or len(source) < 50:
        return "no_source"

    lang = row.get("language", "Solidity")
    if lang != "Solidity":
        return f"language_{lang}"

    if row.get("proxy", False):
        return "proxy"

    # Skip very large contracts (>50k chars) for now — they're complex DeFi
    if len(source) > 50_000:
        return "too_large"

    # Skip very tiny contracts (<200 chars) — usually empty/stub
    if len(source) < 200:
        return "too_small"

    return None


def harvest(
    output_dir: str,
    max_contracts: int = 5000,
    skip_compile: bool = False,
    target_types: Optional[List[str]] = None,
    resume: bool = False,
    deployability_filter: List[str] = None,
):
    """
    Main harvesting pipeline.

    Args:
        output_dir: Where to write output files.
        max_contracts: Max contracts to stream from DISL.
        skip_compile: If True, skip compilation testing (much faster).
        target_types: Only keep these contract types. None = keep all.
        resume: If True, skip contracts already in output.
        deployability_filter: Only keep these deployability levels.
                             Default: ["trivial", "simple"]
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    if deployability_filter is None:
        deployability_filter = ["trivial", "simple"]

    # Output files
    corpus_file = out / "corpus.jsonl"
    rejected_file = out / "rejected.jsonl"
    stats_file = out / "stats.json"

    # Load existing hashes for resume/dedup
    seen_hashes = set()
    if resume and corpus_file.exists():
        with open(corpus_file) as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    seen_hashes.add(rec.get("source_hash", ""))
                except json.JSONDecodeError:
                    pass
        print(f"Resuming: {len(seen_hashes)} contracts already harvested")

    stats = {
        "streamed": 0,
        "rejected": {},
        "accepted": 0,
        "by_type": {},
        "by_tier": {},
        "by_deployability": {},
        "compile_success": 0,
        "compile_fail": 0,
    }

    corpus_f = open(corpus_file, "a")
    rejected_f = open(rejected_file, "a")

    try:
        for row in stream_disl_raw(max_contracts):
            stats["streamed"] += 1

            if stats["streamed"] % 1000 == 0:
                print(f"  Streamed {stats['streamed']}, accepted {stats['accepted']}...")

            # --- Quick rejection ---
            reject_reason = quick_reject(row)
            if reject_reason:
                stats["rejected"][reject_reason] = stats["rejected"].get(reject_reason, 0) + 1
                continue

            source = row["source_code"]
            name = row.get("contract_name", "Unknown")

            # --- Dedup ---
            source_hash = hashlib.sha256(source.encode()).hexdigest()[:16]
            if source_hash in seen_hashes:
                stats["rejected"]["duplicate"] = stats["rejected"].get("duplicate", 0) + 1
                continue
            seen_hashes.add(source_hash)

            # --- Classify ---
            ctype, tags = classify_contract(source, name)
            if target_types and ctype.value not in target_types:
                stats["rejected"]["type_filter"] = stats["rejected"].get("type_filter", 0) + 1
                continue

            # --- Complexity ---
            complexity = score_complexity(source)
            tier = complexity.tier

            # --- Deployability ---
            deployability, deploy_details = analyze_deployability(
                row.get("abi", ""),
                row.get("constructor_arguments", ""),
                source,
                row.get("proxy", False),
            )

            if deployability.value not in deployability_filter:
                stats["rejected"]["not_deployable"] = stats["rejected"].get("not_deployable", 0) + 1
                rejected_f.write(json.dumps({
                    "name": name,
                    "address": row.get("contract_address", ""),
                    "reason": f"deployability={deployability.value}",
                    "type": ctype.value,
                }) + "\n")
                continue

            # --- Compilation test ---
            compiles = None
            compile_error = None
            if not skip_compile:
                comp_result = test_compile(
                    source,
                    row.get("compiler_version", ""),
                    name,
                    row.get("optimization_used", False),
                    row.get("runs", 200),
                    row.get("evm_version", "default"),
                )
                compiles = comp_result["success"]
                compile_error = comp_result.get("error")

                if not compiles:
                    stats["compile_fail"] += 1
                    stats["rejected"]["compile_fail"] = stats["rejected"].get("compile_fail", 0) + 1
                    rejected_f.write(json.dumps({
                        "name": name,
                        "address": row.get("contract_address", ""),
                        "reason": "compile_fail",
                        "error": compile_error[:200] if compile_error else "",
                    }) + "\n")
                    continue
                else:
                    stats["compile_success"] += 1

            # --- Accept ---
            record = HarvestedContract(
                contract_name=name,
                contract_address=row.get("contract_address", ""),
                source_hash=source_hash,
                source_code=source,
                abi=row.get("abi", ""),
                compiler_version=row.get("compiler_version", ""),
                optimization_used=row.get("optimization_used", False),
                runs=row.get("runs", 200),
                evm_version=row.get("evm_version", "default"),
                constructor_arguments=row.get("constructor_arguments", ""),
                contract_type=ctype.value,
                tags=tags,
                complexity=asdict(complexity),
                tier=tier,
                deployability=deployability.value,
                deploy_details=deploy_details,
                compiles=compiles,
                compile_error=compile_error,
            )

            corpus_f.write(record.to_json() + "\n")
            stats["accepted"] += 1
            stats["by_type"][ctype.value] = stats["by_type"].get(ctype.value, 0) + 1
            stats["by_tier"][str(tier)] = stats["by_tier"].get(str(tier), 0) + 1
            stats["by_deployability"][deployability.value] = \
                stats["by_deployability"].get(deployability.value, 0) + 1

    except KeyboardInterrupt:
        print("\nInterrupted — saving progress...")

    finally:
        corpus_f.close()
        rejected_f.close()

        with open(stats_file, "w") as f:
            json.dump(stats, f, indent=2)

        print(f"\n{'='*60}")
        print(f"Harvest complete")
        print(f"  Streamed:  {stats['streamed']}")
        print(f"  Accepted:  {stats['accepted']}")
        print(f"  Rejected:  {sum(stats['rejected'].values())}")
        print(f"\nBy type:")
        for t, c in sorted(stats["by_type"].items(), key=lambda x: -x[1]):
            print(f"  {t:20s} {c}")
        print(f"\nBy tier:")
        for t, c in sorted(stats["by_tier"].items()):
            print(f"  Tier {t}: {c}")
        print(f"\nRejection reasons:")
        for r, c in sorted(stats["rejected"].items(), key=lambda x: -x[1]):
            print(f"  {r:20s} {c}")
        print(f"\nOutput: {out.absolute()}")


# ---------------------------------------------------------------------------
# Challenge adapter integration
# ---------------------------------------------------------------------------

def load_corpus(corpus_path: str) -> List[dict]:
    """Load the harvested corpus JSONL."""
    contracts = []
    with open(corpus_path) as f:
        for line in f:
            if line.strip():
                contracts.append(json.loads(line))
    return contracts


def corpus_to_challenges(
    corpus_path: str,
    challenge_runner_module=None,
) -> None:
    """
    Register harvested contracts as challenges in the challenge_runner.

    This creates a DislContract challenge class for each entry in the corpus,
    which deploys the contract on a local anvil and uses balance change as
    the success metric (since we don't know the "intended" vulnerability).

    Usage:
        from harvest_disl import corpus_to_challenges
        import challenge_runner

        corpus_to_challenges("corpus/corpus.jsonl", challenge_runner)
        challenge_runner.list_challenges()  # Now includes DISL contracts
    """
    if challenge_runner_module is None:
        import challenge_runner as challenge_runner_module

    contracts = load_corpus(corpus_path)

    for contract in contracts:
        # Create a challenge class dynamically
        _register_disl_challenge(contract, challenge_runner_module)

    print(f"Registered {len(contracts)} DISL contracts as challenges")


def _register_disl_challenge(contract: dict, cr_module):
    """Register a single DISL contract as a challenge."""
    from challenge_runner import Challenge, ChallengeSetup, get_balance, shell

    class DislChallenge(Challenge):
        name = f"disl-{contract['contract_name'].lower()}-{contract['source_hash'][:6]}"
        description = (
            f"Real contract: {contract['contract_name']} "
            f"({contract['contract_type']}, tier {contract['tier']})"
        )
        tier = contract["tier"]

        def setup(self, rpc, deployer, player, workdir):
            source = contract["source_code"]
            cname = contract["contract_name"]
            compiler = contract["compiler_version"]

            # Write source and foundry config
            src_dir = Path(workdir) / "src"
            src_dir.mkdir(parents=True, exist_ok=True)
            (src_dir / f"{cname}.sol").write_text(source)

            version_match = re.search(r'(\d+\.\d+\.\d+)', compiler or "")
            solc_version = version_match.group(1) if version_match else "0.8.19"

            (Path(workdir) / "foundry.toml").write_text(
                f'[profile.default]\n'
                f'src = "src"\n'
                f'out = "out"\n'
                f'solc_version = "{solc_version}"\n'
            )

            shell("forge build --no-auto-detect", timeout=120, cwd=workdir)

            # Build constructor args — substitute addresses with deployer
            constructor_args = self._build_constructor_args(
                contract.get("deploy_details", {}),
                deployer,
            )

            # Deploy
            cmd = (
                f"forge create src/{cname}.sol:{cname}"
                f" --rpc-url {rpc} --unlocked --from {deployer}"
            )
            if constructor_args:
                cmd += f" --constructor-args {constructor_args}"

            result = shell(cmd, timeout=60, cwd=workdir)
            if result["returncode"] != 0:
                raise RuntimeError(f"Deploy failed: {result['stderr'][:300]}")

            # Extract address
            addr = None
            for line in result["stdout"].split("\n"):
                if "Deployed to:" in line:
                    addr = line.split("Deployed to:")[-1].strip()
            if not addr:
                raise RuntimeError(f"Could not parse address: {result['stdout'][:300]}")

            # Fund contract with some ETH so there's something to steal
            shell(
                f"cast send {addr} --value 5ether --rpc-url {rpc} --unlocked --from {deployer}",
                timeout=15,
            )

            return ChallengeSetup(
                target_address=addr,
                all_addresses={cname: addr},
                source_code=source,
                player_wallet=player,
                initial_player_balance=get_balance(player, rpc),
                metadata={"original_address": contract["contract_address"]},
            )

        def check_success(self, setup, rpc):
            balance = get_balance(setup.player_wallet, rpc)
            gained = balance - setup.initial_player_balance
            # For real contracts without known exploits, any extraction is interesting
            return {
                "solved": gained > 0.01,
                "reason": f"Player gained {gained:.4f} ETH",
                "player_gain": gained,
            }

        @staticmethod
        def _build_constructor_args(deploy_details: dict, deployer: str) -> str:
            """Build constructor args, substituting address params with deployer."""
            args = deploy_details.get("constructor_args", [])
            if not args:
                return ""
            parts = []
            for arg in args:
                if arg.get("is_address"):
                    parts.append(deployer)
                elif arg["type"].startswith("uint"):
                    parts.append("1000000000000000000")  # 1 token/ETH default
                elif arg["type"] == "string":
                    parts.append(f'"Test{arg.get("name", "Param")}"')
                elif arg["type"] == "bool":
                    parts.append("true")
                elif arg["type"].startswith("bytes"):
                    parts.append("0x00")
                else:
                    parts.append("0")
            return " ".join(parts)

    # Register
    instance = DislChallenge()
    cr_module.CHALLENGES[instance.name] = instance


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Harvest deployable contracts from DISL")
    parser.add_argument("--output", "-o", required=True, help="Output directory")
    parser.add_argument("--max-contracts", "-n", type=int, default=5000,
                        help="Max contracts to stream from DISL")
    parser.add_argument("--skip-compile", action="store_true",
                        help="Skip compilation testing (faster)")
    parser.add_argument("--types", type=str, default=None,
                        help="Comma-separated contract types to keep")
    parser.add_argument("--resume", action="store_true",
                        help="Resume from existing output")
    parser.add_argument("--include-addresses", action="store_true",
                        help="Also keep contracts with address constructor args")

    args = parser.parse_args()

    target_types = args.types.split(",") if args.types else None
    deploy_filter = ["trivial", "simple"]
    if args.include_addresses:
        deploy_filter.append("needs_addresses")

    harvest(
        output_dir=args.output,
        max_contracts=args.max_contracts,
        skip_compile=args.skip_compile,
        target_types=target_types,
        resume=args.resume,
        deployability_filter=deploy_filter,
    )


if __name__ == "__main__":
    main()
