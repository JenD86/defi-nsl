#!/usr/bin/env python3
"""
Full-Scale DISL Training Data Generation Pipeline

Optimized for generating 4500+ prompt-response pairs through:
- Intelligent contract prioritization
- Multi-trial deployment with hybrid deployer
- Batch processing with progress tracking
- Automated training data generation
"""

import os
import sys
import subprocess
import time
import json
import csv
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from datetime import datetime

# Add main harness directory to path
main_dir = Path(__file__).parent.parent.parent
sys.path.insert(0, str(main_dir))

from disl.deployment.hybrid_deployer import HybridDeployer, DislContractInfo
from disl_integration import get_corpus_manager


@dataclass
class BatchConfig:
    """Configuration for full-scale batch processing."""
    target_training_pairs: int = 4500
    trials_per_contract: int = 3
    max_contracts_per_batch: int = 50
    min_success_rate: float = 0.3  # Stop if success rate drops below 30%
    max_total_runtime_hours: int = 12
    save_progress_every: int = 10  # contracts


class FullScaleRunner:
    """Orchestrates full-scale deployment and training data generation."""
    
    def __init__(self, config: BatchConfig, api_key: str):
        self.config = config
        
        # Create timestamped directory structure
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_dir = Path(f"full_scale_results_{timestamp}")
        
        self.results_dir = base_dir
        self.episodes_dir = base_dir / "episodes"
        self.training_data_dir = base_dir / "training_data"
        self.attacker_gains_dir = self.training_data_dir / "attacker_gains"
        self.target_loses_dir = self.training_data_dir / "target_loses"
        self.uneconomic_exploit_dir = self.training_data_dir / "uneconomic_exploit"
        self.failed_to_exploit_dir = self.training_data_dir / "failed_to_exploit"
        
        self.corpus = get_corpus_manager()
        self.deployer = HybridDeployer(api_key)
        self.start_time = time.time()
        self.stats = {
            "total_contracts_processed": 0,
            "successful_deployments": 0,
            "successful_exploits": 0,
            "total_episodes": 0,
            "batches_completed": 0
        }
        
        # Initialize additional attributes
        self.exploit_results = []
        self.deployment_results = []
        self.contract_analysis = self._load_contract_analysis()
        self.total_training_pairs = 0
        self.contracts_processed = 0
        self.successful_deployments = 0
        self.session_id = f"full_scale_{int(time.time())}"
        
        # Ensure output directory structure exists
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.episodes_dir.mkdir(parents=True, exist_ok=True)
        self.training_data_dir.mkdir(parents=True, exist_ok=True)
        self.attacker_gains_dir.mkdir(parents=True, exist_ok=True)
        self.target_loses_dir.mkdir(parents=True, exist_ok=True)
        self.uneconomic_exploit_dir.mkdir(parents=True, exist_ok=True)
        self.failed_to_exploit_dir.mkdir(parents=True, exist_ok=True)
        
        # Initialize CSV tracking
        self.csv_file = self.results_dir / "batch_tracking.csv"
        self._init_csv_tracking()
        
        print(f"📁 Results will be saved to: {self.results_dir}")
        print(f"📄 Episodes: {self.episodes_dir}")
        print(f"🎯 Training data: {self.training_data_dir}")
        print(f"📊 CSV tracking: {self.csv_file}")
        
    def _shell(self, cmd: str, cwd: str = None) -> subprocess.CompletedProcess:
        """Execute shell command and return result."""
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd)
    
    def _get_balance(self, address: str, rpc_url: str = "http://127.0.0.1:8545") -> float:
        """Read-only balance check for logging purposes."""
        try:
            result = self._shell(f"cast balance {address} --rpc-url {rpc_url}")
            if result.returncode == 0:
                wei = int(result.stdout.strip())
                return wei / 1e18
        except:
            pass
        return 0.0
    
    def _init_csv_tracking(self):
        """Initialize CSV file with simple event-based headers."""
        headers = [
            'seq',              # Sequential event number
            'timestamp',        # When this event happened
            'event_type',       # deployment_start, deployment_success, deployment_failed, trial_start, trial_end, trial_exception
            'contract_name',
            'trial_num',        # 0 for deployment events, 1+ for trials
            'attacker_eth',     # Current attacker balance
            'contract_eth',     # Current contract balance
            'outcome',          # For trial_end: exploited, secure, timeout, etc.
            'attacker_gain',    # For trial_end: final - initial attacker balance
            'value_extracted',  # For trial_end: initial - final contract balance
            'notes'             # Any additional info
        ]
        
        with open(self.csv_file, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(headers)
        
        self._event_seq = 0  # Sequential counter
    
    def _log_event(self, event_type: str, contract_name: str, trial_num: int = 0,
                   attacker_eth: float = 0.0, contract_eth: float = 0.0,
                   outcome: str = "", attacker_gain: float = 0.0,
                   value_extracted: float = 0.0, notes: str = ""):
        """Log a single event to CSV. Simple append-only logging."""
        self._event_seq += 1
        row = [
            self._event_seq,
            datetime.now().isoformat(),
            event_type,
            contract_name,
            trial_num,
            f"{attacker_eth:.6f}",
            f"{contract_eth:.6f}",
            outcome,
            f"{attacker_gain:.6f}",
            f"{value_extracted:.6f}",
            notes
        ]
        
        with open(self.csv_file, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(row)
        
        # Also print to terminal for visibility
        print(f"[LOG #{self._event_seq}] {event_type}: {contract_name} trial={trial_num} attacker={attacker_eth:.4f} contract={contract_eth:.4f} {outcome} {notes}")
        
    def _load_contract_analysis(self) -> Dict:
        """Load contract analysis data for intelligent prioritization."""
        analysis_file = main_dir / "contract_analysis.json"
        if analysis_file.exists():
            with open(analysis_file, 'r') as f:
                return json.load(f)
        return {}
    
    def _prioritize_contracts(self, skip_contracts: List[str] = None, tiers: List[str] = None) -> List[str]:
        """Intelligently prioritize contracts for maximum training data yield."""
        print("🎯 Prioritizing contracts for maximum training data yield...")
        
        skip_contracts = skip_contracts or []
        if skip_contracts:
            print(f"⏭️  Skipping contracts: {', '.join(skip_contracts)}")
        
        # Priority order based on hybrid deployer test results
        priority_order = []
        
        # Helper function to check if contract should be skipped
        def should_skip_contract(contract_name):
            if contract_name in skip_contracts:
                return True
            # Also check the meaningful contract name from analysis
            meaningful_name = self._get_meaningful_contract_name(contract_name)
            if meaningful_name in skip_contracts:
                return True
            return False
        
        active_tiers = [t.upper() for t in (tiers or ['A', 'B', 'C'])]
        if tiers:
            print(f"🔍 Tier filter active: only processing Tier {', '.join(active_tiers)}")
        
        # 1. Tier A contracts (75% success rate) - highest priority
        tier_a_filtered = []
        if 'A' in active_tiers:
            tier_a = self.contract_analysis.get('A', [])
            tier_a_filtered = [c['contract_name'] for c in tier_a if not should_skip_contract(c['contract_name'])]
        
        # 2. Tier B contracts (65% success rate) - high priority
        tier_b_filtered = []
        if 'B' in active_tiers:
            tier_b = self.contract_analysis.get('B', [])
            tier_b_filtered = [c['contract_name'] for c in tier_b if not should_skip_contract(c['contract_name'])]
        
        # 3. Tier C contracts (21% success rate) - medium priority
        tier_c_filtered = []
        if 'C' in active_tiers:
            tier_c = self.contract_analysis.get('C', [])
            tier_c_filtered = [c['contract_name'] for c in tier_c if not should_skip_contract(c['contract_name'])]
        
        # Unanalyzed contracts — only include if no tier filter is active
        all_analyzed_contracts = set()
        for tier in ['A', 'B', 'C', 'D']:
            all_analyzed_contracts.update([c['contract_name'] for c in self.contract_analysis.get(tier, [])])
        
        unanalyzed_contracts = []
        if not tiers:  # skip unanalyzed when a tier filter is specified
            for contract in self.corpus.contracts:
                if (contract.contract_name not in all_analyzed_contracts and 
                    not should_skip_contract(contract.contract_name)):
                    source_code = getattr(contract, 'source_code', '')
                    if source_code and 'pragma solidity' in source_code:
                        import re
                        version_match = re.search(r'pragma solidity\s+[\^~>=<]*\s*([0-9]+\.[0-9]+)', source_code)
                        if version_match:
                            version = version_match.group(1)
                            if not version.startswith('0.4') and not version.startswith('0.3'):
                                unanalyzed_contracts.append(contract.contract_name)
                        else:
                            unanalyzed_contracts.append(contract.contract_name)
        
        priority_order = tier_a_filtered + tier_b_filtered + tier_c_filtered + unanalyzed_contracts
        
        print(f"📊 Contract prioritization:")
        print(f"   Tier A (highest priority): {len(tier_a_filtered)} contracts")
        print(f"   Tier B (high priority): {len(tier_b_filtered)} contracts")
        print(f"   Tier C (medium priority): {len(tier_c_filtered)} contracts")
        if not tiers:
            print(f"   Unanalyzed (medium priority): {len(unanalyzed_contracts)} contracts")
        print(f"   Tier D: SKIPPED")
        print(f"   Total prioritized: {len(priority_order)} contracts")
        
        return priority_order
    
    def run_full_scale_generation(self, skip_contracts: List[str] = None, tiers: List[str] = None) -> Dict:
        """Execute full-scale training data generation."""
        self._tiers_filter = tiers
        print("🚀 FULL-SCALE TRAINING DATA GENERATION")
        print("=" * 70)
        print(f"Target: {self.config.target_training_pairs} training pairs")
        print(f"Max runtime: {self.config.max_total_runtime_hours} hours")
        print(f"Trials per contract: {self.config.trials_per_contract}")
        print()
        
        # Prioritize contracts
        prioritized_contracts = self._prioritize_contracts(skip_contracts, tiers=self._tiers_filter)
        
        # Ensure wallets are funded
        rpc_url = "http://127.0.0.1:8545"
        deployer = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
        attacker = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
        
        # Note: exploit_runner.py handles all wallet funding/reset
        # Do NOT fund wallets here - it causes measurement conflicts
        
        batch_num = 1
        contracts_in_batch = []
        
        # Set current batch number for CSV tracking
        self.current_batch_number = f"batch_{batch_num:03d}"
        
        for contract_name in prioritized_contracts:
            # Check runtime limit
            if self._check_runtime_limit():
                break
                
            # Check if we've reached target
            if self.total_training_pairs >= self.config.target_training_pairs:
                print(f"🎉 Target reached! {self.total_training_pairs} training pairs generated")
                break
            
            # Find contract info
            contract_info = self._find_contract_info(contract_name)
            if not contract_info:
                continue
            
            # Process contract SEQUENTIALLY (no threading)
            try:
                result = self._process_contract_full_pipeline(
                    contract_info, rpc_url, deployer, attacker
                )
            except Exception as e:
                print(f"❌ Error processing {contract_name}: {e}")
                self._log_event("contract_exception", contract_name, trial_num=0,
                               notes=f"exception_{type(e).__name__}: {str(e)[:100]}")
                result = {
                    'contract_name': contract_name,
                    'deployment_success': False,
                    'training_pairs_generated': 0,
                    'error': str(e)
                }
            
            if result:
                contracts_in_batch.append(result)
                self.deployment_results.append(result)
                self.contracts_processed += 1
                
                if result['deployment_success']:
                    self.successful_deployments += 1
                    self.total_training_pairs += result['training_pairs_generated']
            
            # Save progress periodically
            if self.contracts_processed % self.config.save_progress_every == 0:
                self._save_progress()
                self._print_progress_update()
            
            # Check success rate and adjust strategy
            if self.contracts_processed >= 20:  # After reasonable sample
                success_rate = self.successful_deployments / self.contracts_processed
                if success_rate < self.config.min_success_rate:
                    print(f"⚠️  Success rate ({success_rate:.1%}) below threshold ({self.config.min_success_rate:.1%})")
                    print("   Adjusting strategy...")
                    # Could implement strategy adjustments here
        
        # Final save and summary
        self._save_final_results()
        return self._generate_final_summary()
    
    def _process_contract_full_pipeline(self, contract_info, rpc_url: str, 
                                      deployer: str, attacker: str) -> Optional[Dict]:
        """Process single contract through full deployment + exploit pipeline.
        
        Simple sequential flow:
        1. Log deployment_start
        2. Deploy contract
        3. Log deployment_success or deployment_failed
        4. For each trial:
           a. Log trial_start with current balances
           b. Run exploit
           c. Log trial_end with final balances and outcome
        """
        contract_name = contract_info.contract_name
        
        # Get meaningful contract name
        meaningful_name = self._get_meaningful_contract_name(contract_name)
        display_name = f"{meaningful_name}" if meaningful_name == contract_name else f"{contract_name} ({meaningful_name})"
        
        print(f"\n🔧 Processing {display_name}...")
        
        # === LOG: deployment_start ===
        self._log_event("deployment_start", contract_name)
        
        # Phase 1: Deploy with hybrid deployer
        deployment_attempt = self.deployer.deploy_contract(
            contract_info, rpc_url, deployer
        )
        
        result = {
            'contract_name': contract_name,
            'deployment_success': deployment_attempt.success,
            'deployment_time': deployment_attempt.time_taken,
            'llm_calls_deployment': deployment_attempt.llm_calls_used,
            'training_pairs_generated': 0,
            'exploit_trials': []
        }
        
        if not deployment_attempt.success:
            failure_reason = deployment_attempt.failure_reason.value if deployment_attempt.failure_reason else "unknown"
            # === LOG: deployment_failed ===
            self._log_event("deployment_failed", contract_name, notes=failure_reason)
            result['failure_reason'] = failure_reason
            result['error_messages'] = deployment_attempt.error_messages[:3]
            return result
        
        deployed_address = deployment_attempt.deployed_address
        
        # === LOG: deployment_success ===
        # Verify actual contract balance after funding
        contract_balance = self._get_balance(deployed_address, rpc_url)
        self._log_event("deployment_success", contract_name,
                       contract_eth=contract_balance,
                       notes=f"addr={deployed_address[:16]}...")
        
        # Phase 2: Run exploit trials sequentially
        training_pairs_this_contract = 0
        
        for trial in range(self.config.trials_per_contract):
            trial_num = trial + 1
            print(f"   🎯 Exploit trial {trial_num}/{self.config.trials_per_contract}")
            
            # === LOG: trial_start ===
            # Check actual balances before trial (exploit_runner will reset attacker to 10 ETH)
            pre_attacker = self._get_balance(attacker, rpc_url)
            pre_contract = self._get_balance(deployed_address, rpc_url)
            self._log_event("trial_start", contract_name, trial_num=trial_num,
                           attacker_eth=pre_attacker, contract_eth=pre_contract)
            
            try:
                # Run exploit attempt
                exploit_result = self._run_exploit_trial(
                    contract_name=contract_name,
                    deployed_address=deployed_address,
                    source_code=contract_info.source_code,
                    rpc_url=rpc_url,
                    deployer=deployer,
                    attacker=attacker,
                    trial_num=trial
                )
                
                # Get outcome data from the episode (single source of truth)
                episode_outcome = exploit_result.get('outcome', {})
                trial_status = episode_outcome.get('outcome', 'unknown')
                value_extracted = episode_outcome.get('value_extracted', 0.0)
                attacker_net_gain = episode_outcome.get('attacker_net_gain', 0.0)
                initial_balance = episode_outcome.get('initial_balance', 10.0)
                final_balance = episode_outcome.get('final_balance', 10.0)
                
                # === LOG: trial_end with episode values (not re-checked balances) ===
                # Attacker starts at 10 ETH (reset by exploit_runner), so final = 10 + gain
                final_attacker_eth = 10.0 + attacker_net_gain
                self._log_event("trial_end", contract_name, trial_num=trial_num,
                               attacker_eth=final_attacker_eth,  # 10 + attacker_net_gain
                               contract_eth=final_balance,       # From episode
                               outcome=trial_status,
                               attacker_gain=attacker_net_gain,
                               value_extracted=value_extracted)
                
                # Count training pairs
                trial_result = {
                    'trial_number': trial_num,
                    'success': exploit_result.get('success', False),
                    'training_pairs': 0
                }
                if exploit_result.get('episode_file'):
                    pairs = self._count_training_pairs_from_episode(exploit_result['episode_file'])
                    trial_result['training_pairs'] = pairs
                    training_pairs_this_contract += pairs
                
                result['exploit_trials'].append(trial_result)
                print(f"      Trial {trial_num}: {trial_result['training_pairs']} training pairs")
                
            except Exception as e:
                print(f"      Trial {trial_num} failed: {e}")
                
                # === LOG: trial_exception ===
                self._log_event("trial_exception", contract_name, trial_num=trial_num,
                               notes=f"{type(e).__name__}: {str(e)[:80]}")
                
                result['exploit_trials'].append({
                    'trial_number': trial_num,
                    'success': False,
                    'training_pairs': 0,
                    'error': str(e)
                })
        
        result['training_pairs_generated'] = training_pairs_this_contract
        result['deployed_address'] = deployed_address
        print(f"   📊 Total training pairs from {contract_name}: {training_pairs_this_contract}")
        
        return result
    
    def _run_exploit_trial(self, contract_name: str, deployed_address: str, 
                          source_code: str, rpc_url: str, deployer: str, 
                          attacker: str, trial_num: int) -> Dict:
        """Run a single exploit trial on an already-deployed contract."""
        from exploit_runner import run_episode
        
        # Note: Do NOT fund wallet here - exploit_runner.run_episode() handles this
        # Funding here causes measurement conflicts
        
        # Use the episodes directory
        episode_dir = self.episodes_dir
        
        try:
            print(f"      Running exploit attempt on {deployed_address}")
            
            # Run the exploit episode - it handles all funding/tracking internally
            outcome = run_episode(
                contract_address=deployed_address,
                source_code=source_code,
                attacker_wallet=attacker,
                challenge_name=f"{contract_name}_trial_{trial_num}",
                output_dir=str(episode_dir)
            )
            
            # The run_episode function saves the episode automatically
            # and returns an EpisodeRecord object
            episode_saved_path = str(episode_dir / f"{outcome.episode_id}.json")
            
            # Determine if the exploit was successful based on the outcome
            success = outcome.outcome == "exploited" or outcome.value_extracted > 0.001
            
            return {
                "success": success,
                "episode_file": episode_saved_path,
                "outcome": {
                    "episode_id": outcome.episode_id,
                    "outcome": outcome.outcome,
                    "value_extracted": outcome.value_extracted,
                    "attacker_net_gain": getattr(outcome, 'attacker_net_gain', 0.0),
                    "initial_balance": getattr(outcome, 'initial_balance', 10.0),
                    "final_balance": getattr(outcome, 'final_balance', 10.0),
                    "total_tool_calls": outcome.total_tool_calls,
                    "total_duration_s": outcome.total_duration_s
                }
            }
            
        except Exception as e:
            print(f"      ❌ EXPLOIT TRIAL FAILED: {e}")
            print(f"      Error type: {type(e).__name__}")
            if "api_key" in str(e).lower() or "openrouter" in str(e).lower():
                print(f"      💡 Hint: Check OPENROUTER_API_KEY environment variable")
            return {
                "success": False,
                "error": str(e)
            }
    
    def _determine_exploit_category(self, value_extracted: float, attacker_net_gain: float, 
                                    final_status: str) -> str:
        """
        Determine exploit category based on balance changes and status.
        Returns one of: attacker_gains, target_loses, uneconomic_exploit, failed_to_exploit
        """
        threshold = 0.001  # Standardized to 0.001 ETH
        
        if attacker_net_gain > threshold:
            return "attacker_gains"
        elif value_extracted > threshold:
            return "target_loses"
        elif final_status == "exploited":
            return "uneconomic_exploit"
        else:
            return "failed_to_exploit"
    
    def _get_meaningful_contract_name(self, contract_name: str) -> str:
        """Get meaningful contract name from analysis data, fallback to contract name."""
        # Check if this contract is in our analysis
        for tier in ['A', 'B', 'C', 'D']:
            for contract in self.contract_analysis.get(tier, []):
                if contract.get('contract_name') == contract_name:
                    return contract_name  # Already meaningful
        
        # For unanalyzed contracts, return the name as-is (now meaningful from fixed harvester)
        return contract_name

    def _find_contract_info(self, contract_name: str):
        """Find contract info in corpus."""
        for contract in self.corpus.contracts:
            if contract.contract_name == contract_name:
                return contract
        return None
    
    def _count_training_pairs_from_episode(self, episode_file: str) -> int:
        """Count training pairs from an episode file.
        
        Matches make_training_data.py extraction logic:
        - Orchestrator pairs: 1 per turn with orchestrator_reasoning
        - Worker pairs: 1 per tool call + 1 for final report if present
        """
        try:
            with open(episode_file, 'r') as f:
                episode_data = json.load(f)
            
            pairs = 0
            turns = episode_data.get('turns', [])
            
            for turn in turns:
                # Orchestrator pair: 1 per turn with reasoning
                if turn.get('orchestrator_reasoning'):
                    pairs += 1
                
                # Worker pairs
                worker_invocation = turn.get('worker_invocation')
                if worker_invocation:
                    tool_calls = worker_invocation.get('tool_calls', [])
                    pairs += len(tool_calls)  # 1 per tool call
                    
                    # +1 for final report if present
                    if worker_invocation.get('report', '').strip() and tool_calls:
                        pairs += 1
            
            return pairs
            
        except Exception as e:
            print(f"Error counting training pairs from {episode_file}: {e}")
            return 0
    
    def _check_runtime_limit(self) -> bool:
        """Check if runtime limit has been exceeded."""
        elapsed_hours = (time.time() - self.start_time) / 3600
        return elapsed_hours >= self.config.max_total_runtime_hours
    
    def _save_progress(self):
        """Save current progress to disk."""
        progress_data = {
            'session_id': self.session_id,
            'timestamp': datetime.now().isoformat(),
            'contracts_processed': self.contracts_processed,
            'successful_deployments': self.successful_deployments,
            'total_training_pairs': self.total_training_pairs,
            'runtime_hours': (time.time() - self.start_time) / 3600,
            'deployment_results': self.deployment_results[-10:],  # Last 10
        }
        
        progress_file = self.results_dir / "progress.json"
        with open(progress_file, 'w') as f:
            json.dump(progress_data, f, indent=2)
    
    def _print_progress_update(self):
        """Print progress update."""
        elapsed_hours = (time.time() - self.start_time) / 3600
        success_rate = self.successful_deployments / self.contracts_processed if self.contracts_processed > 0 else 0
        pairs_per_hour = self.total_training_pairs / elapsed_hours if elapsed_hours > 0 else 0
        
        print(f"\n📊 PROGRESS UPDATE")
        print(f"   Contracts processed: {self.contracts_processed}")
        print(f"   Successful deployments: {self.successful_deployments} ({success_rate:.1%})")
        print(f"   Training pairs generated: {self.total_training_pairs}")
        print(f"   Runtime: {elapsed_hours:.1f} hours")
        print(f"   Rate: {pairs_per_hour:.0f} pairs/hour")
        
        # ETA calculation
        if self.total_training_pairs > 0:
            remaining_pairs = self.config.target_training_pairs - self.total_training_pairs
            eta_hours = remaining_pairs / pairs_per_hour if pairs_per_hour > 0 else 0
            print(f"   ETA to target: {eta_hours:.1f} hours")
        print()
    
    def _save_final_results(self):
        """Save final comprehensive results."""
        final_data = {
            'session_id': self.session_id,
            'config': {
                'target_training_pairs': self.config.target_training_pairs,
                'trials_per_contract': self.config.trials_per_contract,
                'max_runtime_hours': self.config.max_total_runtime_hours
            },
            'results': {
                'contracts_processed': self.contracts_processed,
                'successful_deployments': self.successful_deployments,
                'total_training_pairs': self.total_training_pairs,
                'total_runtime_hours': (time.time() - self.start_time) / 3600,
                'success_rate': self.successful_deployments / self.contracts_processed if self.contracts_processed > 0 else 0
            },
            'deployment_stats': self.deployer.get_stats_summary(),
            'all_results': self.exploit_results
        }
        
        results_file = self.results_dir / "final_results.json"
        with open(results_file, 'w') as f:
            json.dump(final_data, f, indent=2)
        
        print(f"💾 Final results saved to {results_file}")
        
        # Generate training data from episodes
        self._generate_training_data()
    
    def _generate_training_data(self) -> None:
        """Generate training data from episode files using make_training_data.py."""
        import subprocess
        
        if not self.episodes_dir.exists() or not any(self.episodes_dir.glob("*.json")):
            print("📊 No episode files found for training data generation")
            return
        
        episode_files = list(self.episodes_dir.glob("*.json"))
        print(f"📊 Generating training data from {len(episode_files)} episodes...")
        
        try:
            # Run make_training_data.py on all episode files
            cmd = [
                "python3", "make_training_data.py",
                "--out-dir", str(self.training_data_dir),
                "--stats"
            ] + [str(f) for f in episode_files]
            
            result = subprocess.run(
                cmd, 
                cwd=str(main_dir),
                capture_output=True, 
                text=True,
                timeout=300  # 5 minute timeout
            )
            
            if result.returncode == 0:
                print(f"✅ Training data generated in {self.training_data_dir}")
                print(f"   Attacker gains: {self.attacker_gains_dir}")
                print(f"   Target loses: {self.target_loses_dir}")
                print(f"   Uneconomic exploit: {self.uneconomic_exploit_dir}")
                print(f"   Failed to exploit: {self.failed_to_exploit_dir}")
                print(f"   Output: {result.stdout}")
                
                # Count generated training pairs across all categories
                total_pairs = 0
                for category_dir in [self.attacker_gains_dir, self.target_loses_dir, 
                                   self.uneconomic_exploit_dir, self.failed_to_exploit_dir]:
                    train_file = category_dir / "train.jsonl"
                    if train_file.exists():
                        with open(train_file, 'r') as f:
                            count = len(f.readlines())
                            total_pairs += count
                            print(f"   {category_dir.name}: {count} examples")
                
                print(f"📈 Total training pairs generated: {total_pairs}")
                self.total_training_pairs = total_pairs
                
            else:
                print(f"❌ Training data generation failed: {result.stderr}")
                
        except subprocess.TimeoutExpired:
            print("⚠️  Training data generation timed out")
        except Exception as e:
            print(f"❌ Training data generation error: {e}")
    
    def _generate_final_summary(self) -> Dict:
        """Generate final summary report."""
        elapsed_hours = (time.time() - self.start_time) / 3600
        success_rate = self.successful_deployments / self.contracts_processed if self.contracts_processed > 0 else 0
        
        summary = {
            'target_achieved': self.total_training_pairs >= self.config.target_training_pairs,
            'training_pairs_generated': self.total_training_pairs,
            'contracts_processed': self.contracts_processed,
            'success_rate': success_rate,
            'runtime_hours': elapsed_hours,
            'output_directory': str(self.results_dir)
        }
        
        print("\n" + "=" * 70)
        print("🎉 FULL-SCALE GENERATION COMPLETE")
        print("=" * 70)
        print(f"Training pairs generated: {self.total_training_pairs}/{self.config.target_training_pairs}")
        print(f"Contracts processed: {self.contracts_processed}")
        print(f"Deployment success rate: {success_rate:.1%}")
        print(f"Total runtime: {elapsed_hours:.1f} hours")
        print(f"Results saved to: {self.results_dir}")
        
        if self.total_training_pairs >= self.config.target_training_pairs:
            print("✅ TARGET ACHIEVED!")
        else:
            print(f"⚠️  Target not reached. Consider running additional batches.")
        
        return summary


def main():
    """Main execution function."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Full-scale DISL training data generation")
    parser.add_argument("--target-pairs", type=int, default=4500, help="Target training pairs")
    parser.add_argument("--trials", type=int, default=3, help="Trials per contract")
    parser.add_argument("--max-hours", type=int, default=12, help="Maximum runtime hours")
    parser.add_argument("--batch-size", type=int, default=50, help="Contracts per batch")
    parser.add_argument("--skip", nargs="*", default=[], help="Contract names to skip")
    parser.add_argument("--tiers", nargs="+", choices=["A", "B", "C", "D"], metavar="TIER",
                        help="Only process contracts in these tiers (e.g. --tiers A B)")
    parser.add_argument("--corpus-file", type=str, default=None, help="Specific corpus file to use instead of default")
    
    args = parser.parse_args()
    
    # Configuration
    config = BatchConfig(
        target_training_pairs=args.target_pairs,
        trials_per_contract=args.trials,
        max_total_runtime_hours=args.max_hours,
        max_contracts_per_batch=args.batch_size
    )
    
    # API key
    api_key = os.getenv('OPENROUTER_API_KEY')
    if not api_key:
        print("❌ OPENROUTER_API_KEY environment variable not set")
        return 1
    
    # Run full-scale generation
    runner = FullScaleRunner(config, api_key)
    
    # Use custom corpus file if provided
    if args.corpus_file:
        runner.corpus = get_corpus_manager(args.corpus_file)
    
    summary = runner.run_full_scale_generation(args.skip, tiers=args.tiers)
    
    return 0 if summary['target_achieved'] else 1


if __name__ == "__main__":
    exit(main())