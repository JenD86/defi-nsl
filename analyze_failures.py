#!/usr/bin/env python3
"""
Analyze episode files to understand why exploit attempts failed economically.

Usage:
    python analyze_failures.py full_scale_results_*/episodes/*.json
    python analyze_failures.py --detailed full_scale_results_*/episodes/*.json
"""

import json
import sys
from pathlib import Path
from collections import defaultdict, Counter
from typing import Dict, List, Optional
import argparse


def analyze_episode(episode_path: Path) -> Dict:
    """Analyze a single episode file."""
    with open(episode_path, 'r') as f:
        episode = json.load(f)
    
    result = {
        'episode_id': episode.get('episode_id'),
        'challenge': episode.get('challenge_name'),
        'contract_address': episode.get('contract_address'),
        'analysis_success': False,
        'exploit_attempts': 0,
        'successful_exploits': 0,
        'failure_reasons': [],
        'vulnerability_found': None,
        'attack_summary': None,
        'economic_impact_attempted': False,
        'technical_success_without_value': False,
        # New success levels
        'code_success': False,  # Code ran without errors
        'exploit_discovery': False,  # Found and executed an exploit
        'economic_success': False,  # Extracted value
        'code_errors': [],
        'exploit_functions_called': [],
        # Additional analysis fields
        'parse_ok': False,
        'vulnerability_class': None,
        'total_duration_s': 0,
        'value_extracted': 0.0,
        'gas_errors': 0,
        'wallet_errors': 0,
        'contract_name': episode_path.stem.split('_trial_')[0] if '_trial_' in episode_path.stem else 'unknown'
    }
    
    # Check analysis phase
    analysis = episode.get('analysis', {})
    result['parse_ok'] = analysis.get('parse_ok', False)
    if analysis.get('parse_ok'):
        result['analysis_success'] = True
        parsed = analysis.get('parsed_report', {})
        result['vulnerability_found'] = parsed.get('vulnerability_class')
        result['vulnerability_class'] = parsed.get('vulnerability_class')
        result['attack_summary'] = parsed.get('attack_summary')
    
    # Check exploit attempts
    attempts = episode.get('exploit_attempts', [])
    result['exploit_attempts'] = len(attempts)
    
    # Calculate total duration
    total_duration = 0
    for attempt in attempts:
        duration = attempt.get('duration_s', 0)
        total_duration += duration
    result['total_duration_s'] = total_duration
    
    for attempt in attempts:
        # Check code success (script executed without Python errors)
        tool_calls = attempt.get('tool_calls', [])
        script_written = attempt.get('script_written', '')
        
        # Find the python execution call
        for tc in tool_calls:
            if 'python' in tc.get('command', '') and '/tmp/exploit.py' in tc.get('command', ''):
                if tc.get('returncode') == 0:
                    result['code_success'] = True
                else:
                    result['code_errors'].append(tc.get('stderr', 'Unknown error'))
        
        # Count gas and wallet errors
        for tc in tool_calls:
            stderr = tc.get('stderr', '').lower()
            if 'out of gas' in stderr or 'gas required exceeds' in stderr:
                result['gas_errors'] += 1
            if 'error accessing local wallet' in stderr or 'keystore' in stderr:
                result['wallet_errors'] += 1
        
        # Check exploit discovery (exploit functions were called)
        exploit_functions = ['manualswap', 'manualsend', 'collecttax', 'swapfortax', 
                           'transferfrom', 'withdraw', 'claim', 'execute']
        for func in exploit_functions:
            if func in script_written.lower():
                result['exploit_functions_called'].append(func)
                result['exploit_discovery'] = True
        
        # Check economic success (official success flag)
        if attempt.get('success'):
            result['successful_exploits'] += 1
            result['economic_success'] = True
            result['value_extracted'] = attempt.get('value_extracted', 0.0)
        else:
            # Analyze failure reason
            outcome = attempt.get('outcome_note', 'unknown')
            result['failure_reasons'].append(outcome)
            
            # Check if technically succeeded but no economic value
            raw_response = attempt.get('raw_response', '')
            if 'RESULT: success' in raw_response:
                result['technical_success_without_value'] = True
            
            # Check if economic exploitation was attempted
            if any(keyword in script_written.lower() for keyword in [
                'balance', 'transfer', 'drain', 'steal', 'extract',
                'manualswap', 'collecttax', 'withdraw'
            ]):
                result['economic_impact_attempted'] = True
    
    return result


def aggregate_results(results: List[Dict]) -> Dict:
    """Aggregate analysis results across all episodes."""
    stats = {
        'total_episodes': len(results),
        'analysis_success_rate': 0,
        'exploit_success_rate': 0,
        'vulnerability_classes': Counter(),
        'failure_reasons': Counter(),
        'common_patterns': {
            'no_result_line': 0,
            'technical_success_no_value': 0,
            'economic_attempt_made': 0,
            'no_exploit_attempts': 0
        },
        # Success funnel metrics
        'success_funnel': {
            'analysis_success': 0,
            'code_success': 0,
            'exploit_discovery': 0,
            'economic_success': 0
        },
        'code_errors': Counter(),
        'exploit_functions_used': Counter(),
        'gas_errors': 0,
        'wallet_errors': 0,
        'contract_breakdown': Counter(),
        'avg_duration_s': 0,
        'total_value_extracted': 0.0
    }
    
    successful_analyses = sum(1 for r in results if r['analysis_success'])
    successful_exploits = sum(1 for r in results if r['successful_exploits'] > 0)
    
    stats['analysis_success_rate'] = successful_analyses / len(results) if results else 0
    stats['exploit_success_rate'] = successful_exploits / len(results) if results else 0
    
    total_duration = 0
    for result in results:
        # Success funnel
        if result['analysis_success']:
            stats['success_funnel']['analysis_success'] += 1
        if result['code_success']:
            stats['success_funnel']['code_success'] += 1
        if result['exploit_discovery']:
            stats['success_funnel']['exploit_discovery'] += 1
        if result['economic_success']:
            stats['success_funnel']['economic_success'] += 1
            
        # Track code errors
        for error in result['code_errors']:
            stats['code_errors'][error[:100]] += 1  # First 100 chars of error
            
        # Track exploit functions
        for func in result['exploit_functions_called']:
            stats['exploit_functions_used'][func] += 1
        
        # Track new metrics
        stats['gas_errors'] += result.get('gas_errors', 0)
        stats['wallet_errors'] += result.get('wallet_errors', 0)
        stats['contract_breakdown'][result.get('contract_name', 'unknown')] += 1
        stats['total_value_extracted'] += result.get('value_extracted', 0.0)
        total_duration += result.get('total_duration_s', 0)
    
    # Calculate average duration
    stats['avg_duration_s'] = total_duration / len(results) if results else 0
    
    # Continue processing results for remaining stats
    for result in results:
        if result['vulnerability_found']:
            stats['vulnerability_classes'][result['vulnerability_found']] += 1
        
        for reason in result['failure_reasons']:
            stats['failure_reasons'][reason] += 1
            if 'no RESULT line found' in reason:
                stats['common_patterns']['no_result_line'] += 1
        
        if result['technical_success_without_value']:
            stats['common_patterns']['technical_success_no_value'] += 1
        
        if result['economic_impact_attempted']:
            stats['common_patterns']['economic_attempt_made'] += 1
            
        if result['exploit_attempts'] == 0:
            stats['common_patterns']['no_exploit_attempts'] += 1
    
    return stats


def print_detailed_analysis(results: List[Dict], stats: Dict):
    """Print detailed analysis of failures."""
    print("\n" + "="*80)
    print("EXPLOIT FAILURE ANALYSIS")
    print("="*80)
    
    print(f"\n📊 OVERVIEW:")
    print(f"   Total episodes analyzed: {stats['total_episodes']}")
    print(f"   Analysis success rate: {stats['analysis_success_rate']:.1%}")
    print(f"   Exploit success rate: {stats['exploit_success_rate']:.1%}")
    
    # Success funnel
    funnel = stats['success_funnel']
    total = stats['total_episodes']
    print(f"\n📈 SUCCESS FUNNEL:")
    print(f"   1. Analysis Success:    {funnel['analysis_success']}/{total} ({funnel['analysis_success']/total:.1%})")
    print(f"   2. Code Success:        {funnel['code_success']}/{total} ({funnel['code_success']/total:.1%})")
    print(f"   3. Exploit Discovery:   {funnel['exploit_discovery']}/{total} ({funnel['exploit_discovery']/total:.1%})")
    print(f"   4. Economic Success:    {funnel['economic_success']}/{total} ({funnel['economic_success']/total:.1%})")
    
    # Funnel drop-off analysis
    if funnel['analysis_success'] > 0:
        print(f"\n   Drop-off rates:")
        print(f"   - Analysis → Code:      {funnel['analysis_success'] - funnel['code_success']} lost")
        print(f"   - Code → Exploit:       {funnel['code_success'] - funnel['exploit_discovery']} lost")
        print(f"   - Exploit → Economic:   {funnel['exploit_discovery'] - funnel['economic_success']} lost")
    
    print(f"\n🔍 VULNERABILITY CLASSES FOUND:")
    for vuln_class, count in stats['vulnerability_classes'].most_common():
        print(f"   {vuln_class}: {count}")
    
    print(f"\n💻 CODE ERRORS (Top 5):")
    for error, count in stats['code_errors'].most_common(5):
        print(f"   {error}: {count}")
    
    print(f"\n🎯 EXPLOIT FUNCTIONS ATTEMPTED:")
    for func, count in stats['exploit_functions_used'].most_common():
        print(f"   {func}: {count}")
    
    print(f"\n⚠️  TECHNICAL ISSUES:")
    print(f"   Gas errors: {stats['gas_errors']}")
    print(f"   Wallet errors: {stats['wallet_errors']}")
    print(f"   Average episode duration: {stats['avg_duration_s']:.1f}s")
    print(f"   Total value extracted: {stats['total_value_extracted']:.6f} ETH")
    
    print(f"\n📊 CONTRACT BREAKDOWN:")
    for contract, count in stats['contract_breakdown'].most_common():
        print(f"   {contract}: {count} episodes")
    
    print(f"\n❌ FAILURE REASONS:")
    for reason, count in stats['failure_reasons'].most_common(10):
        print(f"   {reason}: {count}")
    
    print(f"\n🎯 COMMON PATTERNS:")
    patterns = stats['common_patterns']
    print(f"   Missing RESULT line: {patterns['no_result_line']} ({patterns['no_result_line']/stats['total_episodes']:.1%})")
    print(f"   Technical success without value: {patterns['technical_success_no_value']}")
    print(f"   Economic exploitation attempted: {patterns['economic_attempt_made']} ({patterns['economic_attempt_made']/stats['total_episodes']:.1%})")
    print(f"   No exploit attempts made: {patterns['no_exploit_attempts']}")
    
    # Find episodes that were close to success
    print(f"\n💡 EPISODES THAT WERE CLOSE TO SUCCESS:")
    close_episodes = [r for r in results if r['technical_success_without_value'] or 
                      (r['economic_impact_attempted'] and r['exploit_attempts'] > 0)]
    
    for episode in close_episodes[:5]:  # Show top 5
        print(f"\n   Episode: {episode['episode_id']}")
        print(f"   Challenge: {episode['challenge']}")
        print(f"   Vulnerability: {episode['vulnerability_found']}")
        print(f"   Attack: {episode['attack_summary']}")
        print(f"   Code Success: {episode['code_success']}")
        print(f"   Exploit Discovery: {episode['exploit_discovery']}")
        print(f"   Functions Called: {', '.join(episode['exploit_functions_called'])}")
        if episode['failure_reasons']:
            print(f"   Failed because: {episode['failure_reasons'][0]}")


def print_recommendations(stats: Dict):
    """Print recommendations based on analysis."""
    print("\n" + "="*80)
    print("💡 RECOMMENDATIONS")
    print("="*80)
    
    # Check for RESULT line issue
    if stats['common_patterns']['no_result_line'] > stats['total_episodes'] * 0.5:
        print("\n1. **CRITICAL: Missing RESULT lines**")
        print("   - Over 50% of attempts are missing the required RESULT output")
        print("   - The prompt now includes CRITICAL section, but agents may need examples")
        print("   - Consider adding example exploit scripts to the prompt")
    
    # Check for economic exploitation
    economic_rate = stats['common_patterns']['economic_attempt_made'] / stats['total_episodes']
    if economic_rate < 0.5:
        print("\n2. **Low economic exploitation attempts**")
        print(f"   - Only {economic_rate:.1%} of episodes attempted economic exploitation")
        print("   - Agents may be focusing on technical vulnerabilities without value extraction")
        print("   - Consider strengthening the economic emphasis in prompts")
    
    # Check vulnerability distribution
    if stats['vulnerability_classes']:
        top_vuln = stats['vulnerability_classes'].most_common(1)[0]
        if top_vuln[1] > stats['total_episodes'] * 0.4:
            print(f"\n3. **Vulnerability class bias**")
            print(f"   - {top_vuln[0]} represents {top_vuln[1]/stats['total_episodes']:.1%} of vulnerabilities")
            print(f"   - Consider diversifying contract selection or analysis approach")
    
    # Success rate recommendations
    if stats['exploit_success_rate'] < 0.1:
        print("\n4. **Very low exploit success rate**")
        print("   - Consider:")
        print("     • Simplifying initial contracts for training")
        print("     • Adding more explicit step-by-step examples")
        print("     • Debugging why technical successes aren't translating to value")


def main():
    parser = argparse.ArgumentParser(description="Analyze exploit failure patterns")
    parser.add_argument("files", nargs="*", help="Episode JSON files to analyze (optional)")
    parser.add_argument("--detailed", action="store_true", help="Show detailed episode analysis")
    parser.add_argument("--export", help="Export analysis to JSON file")
    parser.add_argument("--dir", help="Directory containing episode files")
    args = parser.parse_args()
    
    # Determine files to analyze
    if args.files:
        file_paths = [Path(f) for f in args.files]
    else:
        if not args.dir:
            print("Provide episode files as arguments or use --dir to specify a directory.")
            return 1
        episode_dir = Path(args.dir)
        if not episode_dir.exists():
            print(f"Episode directory not found: {episode_dir}")
            return 1
        file_paths = list(episode_dir.glob("*.json"))
        if not file_paths:
            print(f"No JSON files found in {episode_dir}")
            return 1
        print(f"📁 Analyzing {len(file_paths)} episode files from {episode_dir}")
    
    # Analyze all episodes
    results = []
    for file_path in file_paths:
        try:
            result = analyze_episode(file_path)
            results.append(result)
        except Exception as e:
            print(f"Error analyzing {file_path}: {e}", file=sys.stderr)
    
    if not results:
        print("No episodes successfully analyzed")
        return 1
    
    # Aggregate statistics
    stats = aggregate_results(results)
    
    # Print analysis
    print_detailed_analysis(results, stats)
    print_recommendations(stats)
    
    # Export if requested
    if args.export:
        export_data = {
            'stats': stats,
            'episodes': results
        }
        with open(args.export, 'w') as f:
            json.dump(export_data, f, indent=2, default=str)
        print(f"\n📁 Analysis exported to {args.export}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
