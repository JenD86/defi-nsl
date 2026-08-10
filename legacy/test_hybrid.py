#!/usr/bin/env python3
"""
Test script for the Hybrid Deployer

Tests the 3-phase deployment approach on a sample of Tier D contracts
to measure improvement over the current deployment success rate.

Run from main harness directory with:
cd /home/jen/Desktop/simple_harness
source venv/bin/activate
python disl/deployment/test_hybrid.py
"""

import os
import sys
import json
from pathlib import Path

# Add the main harness directory to Python path
main_dir = Path(__file__).parent.parent.parent
sys.path.insert(0, str(main_dir))

# Ensure we can find the main modules
if not (main_dir / "disl_integration.py").exists():
    print("❌ Cannot find main harness modules. Expected structure:")
    print("   /home/jen/Desktop/simple_harness/disl_integration.py")
    print("   /home/jen/Desktop/simple_harness/disl/deployment/test_hybrid.py")
    sys.exit(1)

from disl_integration import get_corpus_manager
from disl.deployment.hybrid_deployer import HybridDeployer


def test_hybrid_vs_current():
    """Compare hybrid deployer against current deployment methods."""
    
    print("🧪 HYBRID DEPLOYER TEST")
    print("=" * 60)
    
    # Setup
    api_key = os.getenv('OPENROUTER_API_KEY')
    hybrid_deployer = HybridDeployer(api_key)
    
    # Load contract analysis data
    analysis_file = Path(__file__).parent.parent.parent / "contract_analysis.json"
    if not analysis_file.exists():
        print("❌ Contract analysis file not found. Run contract analyzer first.")
        return
    
    with open(analysis_file, 'r') as f:
        analysis_data = json.load(f)
    
    # Get corpus manager
    corpus_manager = get_corpus_manager()
    
    # Test configuration
    rpc_url = "http://127.0.0.1:8545"
    deployer_addr = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
    
    # Test 10 contracts from each tier for comprehensive analysis
    all_results = {}
    all_contracts_tested = []
    
    for tier in ['A', 'B', 'C', 'D']:
        tier_contracts = analysis_data.get(tier, [])[:10]  # First 10 from each tier
        
        if not tier_contracts:
            print(f"⚠️  No contracts found in Tier {tier}")
            continue
            
        print(f"📋 Testing Tier {tier}: {len(tier_contracts)} contracts")
        tier_description = {
            'A': "Trivial deployment (should work easily)",
            'B': "Simple deployment (medium success rate)", 
            'C': "Complex deployment (low success rate)",
            'D': "Currently skipped (very low success rate)"
        }
        print(f"   {tier_description[tier]}")
        print()
        
        tier_results = []
        
        for i, contract_data in enumerate(tier_contracts, 1):
            contract_name = contract_data['contract_name']
            version = contract_data.get('solidity_version', 'unknown')
            issues = contract_data.get('issues', [])
            
            print(f"🔧 Tier {tier} [{i}/{len(tier_contracts)}] Testing {contract_name} (v{version})")
            print(f"   Issues: {', '.join(issues[:3]) if issues else 'None'}")
            
            # Find contract info in corpus
            contract_info = None
            for contract in corpus_manager.contracts:
                if contract.contract_name == contract_name:
                    contract_info = contract
                    break
            
            if not contract_info:
                print(f"   ❌ Contract not found in corpus")
                continue
            
            # Deploy with hybrid approach
            attempt = hybrid_deployer.deploy_contract(contract_info, rpc_url, deployer_addr)
            tier_results.append(attempt)
            all_contracts_tested.append(attempt)
            
            if attempt.success:
                print(f"   ✅ SUCCESS! Deployed to {attempt.deployed_address}")
                print(f"      Phase reached: {attempt.phase_reached}")
                print(f"      LLM calls: {attempt.llm_calls_used}")
                print(f"      Time: {attempt.time_taken:.2f}s")
                print(f"      Fixes: {', '.join(attempt.fixes_attempted) if attempt.fixes_attempted else 'None'}")
            else:
                print(f"   ❌ FAILED at phase {attempt.phase_reached}")
                print(f"      Reason: {attempt.failure_reason}")
                print(f"      LLM calls: {attempt.llm_calls_used}")
                print(f"      Time: {attempt.time_taken:.2f}s")
                if attempt.error_messages:
                    print(f"      Last error: {attempt.error_messages[-1][:100]}...")
            
            print()
        
        # Store tier results
        all_results[tier] = tier_results
        
        # Tier summary
        tier_successful = [r for r in tier_results if r.success]
        tier_success_rate = len(tier_successful) / len(tier_results) * 100 if tier_results else 0
        print(f"📊 Tier {tier} Summary: {len(tier_successful)}/{len(tier_results)} successful ({tier_success_rate:.1f}%)")
        print("=" * 60)
        print()
    
    # Generate comprehensive summary report
    print("=" * 60)
    print("📊 COMPREHENSIVE HYBRID DEPLOYER RESULTS")
    print("=" * 60)
    
    successful = [r for r in all_contracts_tested if r.success]
    total_tested = len(all_contracts_tested)
    
    if total_tested > 0:
        success_rate = len(successful) / total_tested * 100
        print(f"Success Rate: {len(successful)}/{total_tested} ({success_rate:.1f}%)")
        print()
        
        # Tier-by-tier breakdown
        print("📊 TIER-BY-TIER BREAKDOWN:")
        for tier in ['A', 'B', 'C', 'D']:
            if tier in all_results:
                tier_results = all_results[tier]
                tier_successful = [r for r in tier_results if r.success]
                tier_rate = len(tier_successful) / len(tier_results) * 100 if tier_results else 0
                print(f"   Tier {tier}: {len(tier_successful)}/{len(tier_results)} ({tier_rate:.1f}%)")
        
        print()
        print("📈 IMPROVEMENT ANALYSIS:")
        print(f"   Current deployable: 9/136 contracts (6.6%)")
        print(f"   Hybrid deployer: {len(successful)}/{total_tested} tested ({success_rate:.1f}%)")
        
        if len(successful) > 0:
            # Count conversions by tier
            tier_conversions = {}
            for result in successful:
                # Find which tier this contract came from
                for tier, tier_results in all_results.items():
                    if result in tier_results:
                        tier_conversions[tier] = tier_conversions.get(tier, 0) + 1
                        break
            
            conversion_text = []
            for tier, count in tier_conversions.items():
                conversion_text.append(f"{count} Tier {tier}")
            
            print(f"   🎯 Successfully deployed: {', '.join(conversion_text)}")
            print()
            print("✅ SUCCESSFUL DEPLOYMENTS:")
            for result in successful:
                # Find tier
                result_tier = "?"
                for tier, tier_results in all_results.items():
                    if result in tier_results:
                        result_tier = tier
                        break
                print(f"   • {result.contract_name} (Tier {result_tier})")
                print(f"     - Phase {result.phase_reached}, {result.llm_calls_used} LLM calls")
                print(f"     - Fixes: {', '.join(result.fixes_attempted) if result.fixes_attempted else 'None'}")
        
        # Efficiency stats
        print(f"\n⚡ EFFICIENCY:")
        print(hybrid_deployer.get_stats_summary())
        
        # Failure analysis
        failed = [r for r in all_contracts_tested if not r.success]
        if failed:
            print(f"\n❌ FAILURE ANALYSIS:")
            failure_reasons = {}
            for result in failed:
                reason = result.failure_reason
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
            
            for reason, count in failure_reasons.items():
                print(f"   {reason}: {count} contracts")
    
    else:
        print("No contracts tested.")
    
    print("\n" + "=" * 60)
    
    # Recommendations
    if len(successful) > 0:
        print("🚀 RECOMMENDATIONS:")
        print("   1. Hybrid deployer shows promise for Tier D contracts")
        print("   2. Consider running on larger sample to validate")
        print("   3. Integrate with overnight execution pipeline")
        print("   4. Focus on simple 0.4.x contracts for best ROI")
    else:
        print("🔍 NEXT STEPS:")
        print("   1. Analyze failure patterns and improve LLM prompts")
        print("   2. Add more deterministic fixes for common issues")
        print("   3. Test with different contract samples")


if __name__ == "__main__":
    test_hybrid_vs_current()