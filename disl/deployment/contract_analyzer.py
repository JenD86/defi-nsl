#!/usr/bin/env python3
"""
Contract Analyzer for DISL Deployment Classification

Analyzes DISL contracts and classifies them into deployment difficulty tiers:
- Tier A: Modern Solidity (0.8.x), no imports, simple constructors - HIGH SUCCESS
- Tier B: Modern Solidity with fixable issues - MEDIUM SUCCESS  
- Tier C: Older Solidity that can be upgraded - LOW SUCCESS
- Tier D: Complex/unfixable contracts - SKIP
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set
from dataclasses import dataclass
from enum import Enum
import argparse

import sys
import os
# Add the root directory to Python path
root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from disl_integration import DislContractInfo, get_corpus_manager


class DeploymentTier(str, Enum):
    """Deployment difficulty tiers."""
    TIER_A = "A"  # High success probability
    TIER_B = "B"  # Medium success probability  
    TIER_C = "C"  # Low success probability
    TIER_D = "D"  # Skip - too complex/broken


@dataclass
class ContractAnalysis:
    """Analysis results for a single contract."""
    contract_info: DislContractInfo
    tier: DeploymentTier
    solidity_version: str
    issues: List[str]
    fixable_issues: List[str]
    complexity_score: int
    has_imports: bool
    import_count: int
    constructor_complexity: str
    estimated_success_rate: float
    deployment_strategy: str


class ContractAnalyzer:
    """Analyzes contracts for deployment feasibility."""
    
    def __init__(self):
        self.analysis_cache = {}
        self.known_good_patterns = set()
        self.known_bad_patterns = set()
    
    def analyze_contract(self, contract_info: DislContractInfo) -> ContractAnalysis:
        """Perform comprehensive analysis of a single contract."""
        source_code = contract_info.source_code
        
        # Extract basic info
        solidity_version = self._extract_solidity_version(source_code)
        issues = self._detect_issues(source_code)
        fixable_issues = self._detect_fixable_issues(source_code)
        complexity_score = self._calculate_complexity_score(source_code)
        has_imports, import_count = self._analyze_imports(source_code)
        constructor_complexity = self._analyze_constructor(source_code)
        
        # Determine tier based on analysis
        tier = self._determine_tier(
            solidity_version, issues, fixable_issues, complexity_score,
            has_imports, constructor_complexity, contract_info
        )
        
        # Estimate success rate and deployment strategy
        success_rate = self._estimate_success_rate(tier, issues, fixable_issues)
        strategy = self._recommend_deployment_strategy(tier, issues, constructor_complexity)
        
        return ContractAnalysis(
            contract_info=contract_info,
            tier=tier,
            solidity_version=solidity_version,
            issues=issues,
            fixable_issues=fixable_issues,
            complexity_score=complexity_score,
            has_imports=has_imports,
            import_count=import_count,
            constructor_complexity=constructor_complexity,
            estimated_success_rate=success_rate,
            deployment_strategy=strategy
        )
    
    def _extract_solidity_version(self, source_code: str) -> str:
        """Extract Solidity version from pragma statement."""
        patterns = [
            r'pragma\s+solidity\s*\^\s*(\d+\.\d+\.\d+)',
            r'pragma\s+solidity\s*>=?\s*(\d+\.\d+\.\d+)',
            r'pragma\s+solidity\s*(\d+\.\d+\.\d+)',
            r'pragma\s+solidity\s*\^\s*(\d+\.\d+)',
            r'pragma\s+solidity\s*(\d+\.\d+)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, source_code, re.IGNORECASE)
            if match:
                version = match.group(1)
                # Normalize partial versions
                if version.count('.') == 1:
                    if version.startswith('0.8'):
                        return '0.8.19'
                    elif version.startswith('0.7'):
                        return '0.7.6'
                    elif version.startswith('0.6'):
                        return '0.6.12'
                    elif version.startswith('0.5'):
                        return '0.5.17'
                    elif version.startswith('0.4'):
                        return '0.4.26'
                return version
        
        return "unknown"
    
    def _detect_issues(self, source_code: str) -> List[str]:
        """Detect compilation and deployment issues."""
        issues = []
        
        # Solidity syntax issues
        if re.search(r'\bpublic\s+external\b|\bexternal\s+public\b', source_code):
            issues.append("duplicate_visibility_modifiers")
        
        if re.search(r'SPDX-License-Identifier.*SPDX-License-Identifier', source_code, re.DOTALL):
            issues.append("multiple_spdx_licenses")
        
        if re.search(r'\bthrow\s*;', source_code):
            issues.append("deprecated_throw_statement")
        
        # Import issues
        imports = re.findall(r'import\s+[^;]+;', source_code)
        if imports:
            for imp in imports:
                if not any(known in imp.lower() for known in ['openzeppelin', '@openzeppelin']):
                    issues.append("unknown_import_dependency")
        
        # Constructor issues
        if re.search(r'function\s+\w+\s*\([^)]*\)\s*public\s*{', source_code):
            # Old-style constructor
            issues.append("old_style_constructor")
        
        # Assembly usage
        if 'assembly' in source_code:
            issues.append("inline_assembly")
        
        # Complex inheritance
        inheritance_matches = re.findall(r'contract\s+\w+\s+is\s+([^{]+)', source_code)
        for match in inheritance_matches:
            if len(match.split(',')) > 3:
                issues.append("complex_inheritance")
        
        # Proxy patterns
        if any(pattern in source_code.lower() for pattern in ['delegatecall', 'proxy', 'implementation']):
            issues.append("proxy_pattern")
        
        return issues
    
    def _detect_fixable_issues(self, source_code: str) -> List[str]:
        """Detect issues that can be automatically fixed."""
        fixable = []
        
        if re.search(r'\bpublic\s+external\b|\bexternal\s+public\b', source_code):
            fixable.append("fix_duplicate_visibility")
        
        if re.search(r'SPDX-License-Identifier.*SPDX-License-Identifier', source_code, re.DOTALL):
            fixable.append("fix_multiple_spdx")
        
        if re.search(r'\bthrow\s*;', source_code):
            fixable.append("fix_throw_to_revert")
        
        # Check if constructor can be modernized
        contract_name_match = re.search(r'contract\s+(\w+)', source_code)
        if contract_name_match:
            contract_name = contract_name_match.group(1)
            if re.search(f'function\\s+{contract_name}\\s*\\(', source_code):
                fixable.append("modernize_constructor")
        
        return fixable
    
    def _calculate_complexity_score(self, source_code: str) -> int:
        """Calculate complexity score (0-100)."""
        score = 0
        
        # Lines of code
        lines = [l for l in source_code.split('\n') if l.strip() and not l.strip().startswith('//')]
        score += min(len(lines) // 10, 30)  # Max 30 points for LOC
        
        # Function count
        functions = len(re.findall(r'\bfunction\s+\w+', source_code))
        score += min(functions, 20)  # Max 20 points for functions
        
        # External calls
        external_calls = len(re.findall(r'\.(call|delegatecall|staticcall|send|transfer)\s*[\({]', source_code))
        score += min(external_calls * 5, 15)  # Max 15 points for external calls
        
        # Modifiers
        modifiers = len(re.findall(r'\bmodifier\s+\w+', source_code))
        score += min(modifiers * 2, 10)  # Max 10 points for modifiers
        
        # Events
        events = len(re.findall(r'\bevent\s+\w+', source_code))
        score += min(events, 10)  # Max 10 points for events
        
        # Assembly
        if 'assembly' in source_code:
            score += 15
        
        return min(score, 100)
    
    def _analyze_imports(self, source_code: str) -> Tuple[bool, int]:
        """Analyze import statements."""
        imports = re.findall(r'import\s+[^;]+;', source_code)
        return len(imports) > 0, len(imports)
    
    def _analyze_constructor(self, source_code: str) -> str:
        """Analyze constructor complexity."""
        # Look for constructor
        constructor_patterns = [
            r'constructor\s*\(([^)]*)\)',
            r'function\s+\w+\s*\(([^)]*)\)\s*public\s*{',  # Old style
        ]
        
        for pattern in constructor_patterns:
            match = re.search(pattern, source_code)
            if match:
                params = match.group(1).strip()
                if not params:
                    return "no_args"
                
                param_count = len([p for p in params.split(',') if p.strip()])
                if param_count == 1:
                    if 'address' in params:
                        return "single_address"
                    else:
                        return "single_simple"
                elif param_count <= 3:
                    return "multiple_simple"
                else:
                    return "complex"
        
        return "no_constructor"
    
    def _determine_tier(self, solidity_version: str, issues: List[str], fixable_issues: List[str],
                       complexity_score: int, has_imports: bool, constructor_complexity: str,
                       contract_info: DislContractInfo) -> DeploymentTier:
        """Determine deployment tier based on analysis."""
        
        # Tier A: Best candidates
        if (solidity_version.startswith('0.8') and 
            not has_imports and 
            constructor_complexity in ['no_constructor', 'no_args', 'single_address'] and
            complexity_score < 50 and
            not any(issue in issues for issue in ['proxy_pattern', 'inline_assembly', 'complex_inheritance'])):
            return DeploymentTier.TIER_A
        
        # Tier B: Good candidates with fixable issues
        if (solidity_version.startswith('0.8') and
            len(issues) <= 3 and
            len(fixable_issues) >= len(issues) - 1 and  # Most issues are fixable
            constructor_complexity in ['no_constructor', 'no_args', 'single_address', 'single_simple'] and
            complexity_score < 70):
            return DeploymentTier.TIER_B
        
        # Tier C: Might work with significant fixes
        if (solidity_version.startswith(('0.7', '0.8')) and
            complexity_score < 80 and
            constructor_complexity != 'complex' and
            'proxy_pattern' not in issues):
            return DeploymentTier.TIER_C
        
        # Tier D: Skip for now
        return DeploymentTier.TIER_D
    
    def _estimate_success_rate(self, tier: DeploymentTier, issues: List[str], 
                              fixable_issues: List[str]) -> float:
        """Estimate deployment success rate."""
        base_rates = {
            DeploymentTier.TIER_A: 0.90,
            DeploymentTier.TIER_B: 0.70,
            DeploymentTier.TIER_C: 0.40,
            DeploymentTier.TIER_D: 0.10,
        }
        
        base_rate = base_rates[tier]
        
        # Adjust for fixable vs unfixable issues
        unfixable_issues = len(issues) - len(fixable_issues)
        penalty = unfixable_issues * 0.15
        
        return max(0.05, base_rate - penalty)
    
    def _recommend_deployment_strategy(self, tier: DeploymentTier, issues: List[str],
                                     constructor_complexity: str) -> str:
        """Recommend deployment strategy."""
        if tier == DeploymentTier.TIER_A:
            return "direct_deployment"
        elif tier == DeploymentTier.TIER_B:
            return "fix_then_deploy"
        elif tier == DeploymentTier.TIER_C:
            return "aggressive_fixes"
        else:
            return "skip"
    
    def analyze_corpus(self, corpus_manager) -> Dict[DeploymentTier, List[ContractAnalysis]]:
        """Analyze entire DISL corpus and categorize by tier."""
        print("🔍 Analyzing DISL corpus for deployment feasibility...")
        
        all_contracts = corpus_manager.contracts
        results = {tier: [] for tier in DeploymentTier}
        
        for i, contract in enumerate(all_contracts, 1):
            if i % 20 == 0:
                print(f"   Analyzed {i}/{len(all_contracts)} contracts...")
            
            try:
                analysis = self.analyze_contract(contract)
                results[analysis.tier].append(analysis)
            except Exception as e:
                print(f"   ⚠️  Error analyzing {contract.contract_name}: {e}")
                # Create minimal analysis for failed contracts
                analysis = ContractAnalysis(
                    contract_info=contract,
                    tier=DeploymentTier.TIER_D,
                    solidity_version="unknown",
                    issues=["analysis_failed"],
                    fixable_issues=[],
                    complexity_score=100,
                    has_imports=True,
                    import_count=0,
                    constructor_complexity="unknown",
                    estimated_success_rate=0.0,
                    deployment_strategy="skip"
                )
                results[DeploymentTier.TIER_D].append(analysis)
        
        return results
    
    def generate_report(self, analysis_results: Dict[DeploymentTier, List[ContractAnalysis]]) -> str:
        """Generate a comprehensive analysis report."""
        report = []
        report.append("=" * 80)
        report.append("DISL CONTRACT DEPLOYMENT ANALYSIS REPORT")
        report.append("=" * 80)
        
        total_contracts = sum(len(contracts) for contracts in analysis_results.values())
        
        # Summary by tier
        report.append(f"\n📊 SUMMARY ({total_contracts} total contracts)")
        report.append("-" * 50)
        
        for tier in DeploymentTier:
            contracts = analysis_results[tier]
            count = len(contracts)
            percentage = (count / total_contracts * 100) if total_contracts > 0 else 0
            avg_success = sum(c.estimated_success_rate for c in contracts) / count if count > 0 else 0
            
            tier_desc = {
                DeploymentTier.TIER_A: "🟢 TIER A - High Success (Modern, Simple)",
                DeploymentTier.TIER_B: "🟡 TIER B - Medium Success (Fixable Issues)", 
                DeploymentTier.TIER_C: "🟠 TIER C - Low Success (Complex Fixes)",
                DeploymentTier.TIER_D: "🔴 TIER D - Skip (Too Complex/Broken)"
            }
            
            report.append(f"{tier_desc[tier]}")
            report.append(f"  Count: {count:3d} ({percentage:5.1f}%)")
            report.append(f"  Avg Success Rate: {avg_success:5.1%}")
            report.append("")
        
        # Detailed breakdown for deployable tiers
        for tier in [DeploymentTier.TIER_A, DeploymentTier.TIER_B]:
            contracts = analysis_results[tier]
            if not contracts:
                continue
                
            report.append(f"\n🔍 {tier.value} TIER DETAILS ({len(contracts)} contracts)")
            report.append("-" * 50)
            
            # Group by contract type
            by_type = {}
            for analysis in contracts:
                ctype = analysis.contract_info.contract_type
                if ctype not in by_type:
                    by_type[ctype] = []
                by_type[ctype].append(analysis)
            
            for ctype, type_contracts in sorted(by_type.items()):
                avg_success = sum(c.estimated_success_rate for c in type_contracts) / len(type_contracts)
                report.append(f"  {ctype:15s}: {len(type_contracts):2d} contracts (avg {avg_success:.1%} success)")
            
            report.append("")
            
            # Top candidates
            sorted_contracts = sorted(contracts, key=lambda x: x.estimated_success_rate, reverse=True)
            report.append(f"  Top 5 candidates:")
            for i, analysis in enumerate(sorted_contracts[:5], 1):
                contract = analysis.contract_info
                report.append(f"    {i}. {contract.contract_name:20s} ({contract.contract_type:12s}) "
                            f"- {analysis.estimated_success_rate:.1%} success, v{analysis.solidity_version}")
            report.append("")
        
        # Recommendations
        report.append("\n💡 DEPLOYMENT RECOMMENDATIONS")
        report.append("-" * 50)
        
        tier_a_count = len(analysis_results[DeploymentTier.TIER_A])
        tier_b_count = len(analysis_results[DeploymentTier.TIER_B])
        
        if tier_a_count > 0:
            report.append(f"1. START with {tier_a_count} Tier A contracts (high success rate)")
            report.append("   - These should deploy with minimal issues")
            report.append("   - Use for initial pipeline validation")
        
        if tier_b_count > 0:
            report.append(f"2. EXPAND to {tier_b_count} Tier B contracts after Tier A success")
            report.append("   - These need syntax fixes but should work")
            report.append("   - Good for building confidence in the system")
        
        tier_c_count = len(analysis_results[DeploymentTier.TIER_C])
        if tier_c_count > 0:
            report.append(f"3. CONSIDER {tier_c_count} Tier C contracts for advanced testing")
            report.append("   - These require significant fixes")
            report.append("   - Lower success rate but more diverse contracts")
        
        estimated_deployable = tier_a_count + int(tier_b_count * 0.7) + int(tier_c_count * 0.4)
        report.append(f"\n🎯 ESTIMATED SUCCESSFUL DEPLOYMENTS: {estimated_deployable}")
        report.append(f"   Conservative: {tier_a_count + int(tier_b_count * 0.5)}")
        report.append(f"   Optimistic: {tier_a_count + int(tier_b_count * 0.8) + int(tier_c_count * 0.6)}")
        
        return "\n".join(report)
    
    def save_analysis(self, analysis_results: Dict[DeploymentTier, List[ContractAnalysis]], 
                     output_file: str = "contract_analysis.json"):
        """Save analysis results to JSON file."""
        # Convert to serializable format
        serializable_results = {}
        
        for tier, contracts in analysis_results.items():
            serializable_results[tier.value] = []
            for analysis in contracts:
                contract_data = {
                    "contract_name": analysis.contract_info.contract_name,
                    "contract_type": analysis.contract_info.contract_type,
                    "tier": analysis.tier.value,
                    "solidity_version": analysis.solidity_version,
                    "issues": analysis.issues,
                    "fixable_issues": analysis.fixable_issues,
                    "complexity_score": analysis.complexity_score,
                    "has_imports": analysis.has_imports,
                    "import_count": analysis.import_count,
                    "constructor_complexity": analysis.constructor_complexity,
                    "estimated_success_rate": analysis.estimated_success_rate,
                    "deployment_strategy": analysis.deployment_strategy,
                    "original_address": analysis.contract_info.contract_address,
                    "deployability": analysis.contract_info.deployability,
                    "loc": analysis.contract_info.loc
                }
                serializable_results[tier.value].append(contract_data)
        
        with open(output_file, 'w') as f:
            json.dump(serializable_results, f, indent=2)
        
        print(f"💾 Analysis saved to {output_file}")


def main():
    """Run contract analysis on DISL corpus."""
    parser = argparse.ArgumentParser(description="Analyze DISL contracts for deployment feasibility")
    parser.add_argument("--corpus-file", type=str, help="Path to specific corpus file to analyze")
    args = parser.parse_args()
    
    print("🚀 Starting DISL Contract Analysis...")
    
    # Load corpus
    if args.corpus_file:
        print(f"Loading DISL corpus from {args.corpus_file}...")
        corpus_manager = get_corpus_manager(args.corpus_file)
    else:
        print("Loading DISL corpus from disl/disl_corpus/corpus.jsonl...")
        corpus_manager = get_corpus_manager()
    
    analyzer = ContractAnalyzer()
    
    # Analyze all contracts
    analysis_results = analyzer.analyze_corpus(corpus_manager)
    
    # Generate and display report
    report = analyzer.generate_report(analysis_results)
    print(report)
    
    # Save results
    analyzer.save_analysis(analysis_results)
    
    # Save tier A contracts for immediate use
    tier_a_contracts = analysis_results[DeploymentTier.TIER_A]
    if tier_a_contracts:
        tier_a_names = [c.contract_info.contract_name for c in tier_a_contracts]
        with open("tier_a_contracts.json", "w") as f:
            json.dump(tier_a_names, f, indent=2)
        print(f"💎 Saved {len(tier_a_names)} Tier A contract names to tier_a_contracts.json")


if __name__ == "__main__":
    main()
