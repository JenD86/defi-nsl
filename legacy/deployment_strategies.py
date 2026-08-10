#!/usr/bin/env python3
"""
Deployment Strategies for DISL Contracts

Multiple deployment approaches with fallback modes for maximum success rate.
"""

import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass

from disl_integration import DislContractInfo, create_disl_challenge, get_corpus_manager
from solidity_env_manager import SolidityEnvManager
from challenge_runner import shell, get_balance
from contract_analyzer import ContractAnalysis, DeploymentTier


@dataclass
class DeploymentResult:
    """Result of a deployment attempt."""
    contract_name: str
    success: bool
    deployed_address: Optional[str]
    strategy_used: str
    error_message: Optional[str]
    deployment_time: float
    gas_used: Optional[int]


class DeploymentStrategies:
    """Multiple deployment strategies with intelligent fallbacks."""
    
    def __init__(self):
        self.env_manager = SolidityEnvManager()
        self.deployment_stats = {
            "total_attempts": 0,
            "successful_deployments": 0,
            "strategy_success_rates": {}
        }
    
    def deploy_contract_with_fallbacks(self, contract_info: DislContractInfo, 
                                     rpc: str, deployer: str, player: str) -> DeploymentResult:
        """Deploy a contract using multiple strategies with fallbacks."""
        start_time = time.time()
        
        strategies = [
            ("direct_deployment", self._direct_deployment),
            ("enhanced_fixes", self._enhanced_fixes_deployment),
            ("simplified_contract", self._simplified_deployment),
            ("stub_dependencies", self._stub_dependencies_deployment)
        ]
        
        last_error = None
        
        for strategy_name, strategy_func in strategies:
            print(f"[deploy] Trying {strategy_name} for {contract_info.contract_name}...")
            
            try:
                result = strategy_func(contract_info, rpc, deployer, player)
                if result.success:
                    result.deployment_time = time.time() - start_time
                    result.strategy_used = strategy_name
                    self._update_stats(strategy_name, True)
                    return result
                else:
                    last_error = result.error_message
                    
            except Exception as e:
                last_error = str(e)
                print(f"[deploy] {strategy_name} failed: {e}")
            
            self._update_stats(strategy_name, False)
        
        # All strategies failed
        return DeploymentResult(
            contract_name=contract_info.contract_name,
            success=False,
            deployed_address=None,
            strategy_used="all_failed",
            error_message=f"All strategies failed. Last error: {last_error}",
            deployment_time=time.time() - start_time,
            gas_used=None
        )
    
    def _direct_deployment(self, contract_info: DislContractInfo, 
                          rpc: str, deployer: str, player: str) -> DeploymentResult:
        """Direct deployment with minimal modifications."""
        try:
            # Use existing DISL challenge deployment
            challenge = create_disl_challenge(contract_info.contract_name, get_corpus_manager())
            if not challenge:
                return DeploymentResult(
                    contract_name=contract_info.contract_name,
                    success=False,
                    deployed_address=None,
                    strategy_used="direct_deployment",
                    error_message="Failed to create challenge",
                    deployment_time=0,
                    gas_used=None
                )
            
            workdir = f"/tmp/deploy_{contract_info.contract_name}_{int(time.time())}"
            setup = challenge.setup(rpc, deployer, player, workdir)
            
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=True,
                deployed_address=setup.target_address,
                strategy_used="direct_deployment",
                error_message=None,
                deployment_time=0,
                gas_used=None
            )
            
        except Exception as e:
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="direct_deployment",
                error_message=str(e),
                deployment_time=0,
                gas_used=None
            )
    
    def _enhanced_fixes_deployment(self, contract_info: DislContractInfo,
                                 rpc: str, deployer: str, player: str) -> DeploymentResult:
        """Deployment with enhanced syntax fixes."""
        try:
            # Create clean environment with enhanced fixes
            clean_workdir, solc_version = self.env_manager.create_clean_environment(
                contract_info.contract_name, contract_info.source_code
            )
            
            # Build
            build_result = shell("forge build", cwd=clean_workdir)
            if build_result.returncode != 0:
                self.env_manager.cleanup_environment(clean_workdir)
                return DeploymentResult(
                    contract_name=contract_info.contract_name,
                    success=False,
                    deployed_address=None,
                    strategy_used="enhanced_fixes",
                    error_message=f"Build failed: {build_result.stderr[:200]}",
                    deployment_time=0,
                    gas_used=None
                )
            
            # Deploy with multiple constructor strategies
            deploy_commands = [
                f"forge create src/{contract_info.contract_name}.sol:{contract_info.contract_name} --rpc-url {rpc} --unlocked --from {deployer}",
                f"forge create src/{contract_info.contract_name}.sol:{contract_info.contract_name} --rpc-url {rpc} --unlocked --from {deployer} --constructor-args {deployer}",
                f"forge create src/{contract_info.contract_name}.sol:{contract_info.contract_name} --rpc-url {rpc} --unlocked --from {deployer} --constructor-args 1000000000000000000000000",
            ]
            
            for cmd in deploy_commands:
                deploy_result = shell(cmd, cwd=clean_workdir)
                if deploy_result.returncode == 0:
                    # Extract address
                    addr = self._extract_deployed_address(deploy_result.stdout)
                    if addr:
                        # Fund contract
                        self._fund_contract(addr, rpc, deployer)
                        return DeploymentResult(
                            contract_name=contract_info.contract_name,
                            success=True,
                            deployed_address=addr,
                            strategy_used="enhanced_fixes",
                            error_message=None,
                            deployment_time=0,
                            gas_used=None
                        )
            
            self.env_manager.cleanup_environment(clean_workdir)
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="enhanced_fixes",
                error_message="All deploy commands failed",
                deployment_time=0,
                gas_used=None
            )
            
        except Exception as e:
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="enhanced_fixes",
                error_message=str(e),
                deployment_time=0,
                gas_used=None
            )
    
    def _simplified_deployment(self, contract_info: DislContractInfo,
                             rpc: str, deployer: str, player: str) -> DeploymentResult:
        """Deploy a simplified version of the contract."""
        try:
            # Create a simplified version by removing complex features
            simplified_source = self._simplify_contract(contract_info.source_code)
            
            # Create environment with simplified source
            clean_workdir, solc_version = self.env_manager.create_clean_environment(
                contract_info.contract_name, simplified_source
            )
            
            # Try to build and deploy
            build_result = shell("forge build", cwd=clean_workdir)
            if build_result.returncode != 0:
                self.env_manager.cleanup_environment(clean_workdir)
                return DeploymentResult(
                    contract_name=contract_info.contract_name,
                    success=False,
                    deployed_address=None,
                    strategy_used="simplified_contract",
                    error_message=f"Simplified build failed: {build_result.stderr[:200]}",
                    deployment_time=0,
                    gas_used=None
                )
            
            # Deploy
            deploy_cmd = f"forge create src/{contract_info.contract_name}.sol:{contract_info.contract_name} --rpc-url {rpc} --unlocked --from {deployer}"
            deploy_result = shell(deploy_cmd, cwd=clean_workdir)
            
            if deploy_result.returncode == 0:
                addr = self._extract_deployed_address(deploy_result.stdout)
                if addr:
                    self._fund_contract(addr, rpc, deployer)
                    return DeploymentResult(
                        contract_name=contract_info.contract_name,
                        success=True,
                        deployed_address=addr,
                        strategy_used="simplified_contract",
                        error_message=None,
                        deployment_time=0,
                        gas_used=None
                    )
            
            self.env_manager.cleanup_environment(clean_workdir)
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="simplified_contract",
                error_message=f"Simplified deploy failed: {deploy_result.stderr[:200]}",
                deployment_time=0,
                gas_used=None
            )
            
        except Exception as e:
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="simplified_contract",
                error_message=str(e),
                deployment_time=0,
                gas_used=None
            )
    
    def _stub_dependencies_deployment(self, contract_info: DislContractInfo,
                                    rpc: str, deployer: str, player: str) -> DeploymentResult:
        """Deploy with comprehensive stub dependencies."""
        try:
            # Create source with comprehensive stubs
            source_with_stubs = self._create_comprehensive_stubs(contract_info.source_code)
            
            clean_workdir, solc_version = self.env_manager.create_clean_environment(
                contract_info.contract_name, source_with_stubs
            )
            
            # Build and deploy
            build_result = shell("forge build", cwd=clean_workdir)
            if build_result.returncode == 0:
                deploy_cmd = f"forge create src/{contract_info.contract_name}.sol:{contract_info.contract_name} --rpc-url {rpc} --unlocked --from {deployer}"
                deploy_result = shell(deploy_cmd, cwd=clean_workdir)
                
                if deploy_result.returncode == 0:
                    addr = self._extract_deployed_address(deploy_result.stdout)
                    if addr:
                        self._fund_contract(addr, rpc, deployer)
                        return DeploymentResult(
                            contract_name=contract_info.contract_name,
                            success=True,
                            deployed_address=addr,
                            strategy_used="stub_dependencies",
                            error_message=None,
                            deployment_time=0,
                            gas_used=None
                        )
            
            self.env_manager.cleanup_environment(clean_workdir)
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="stub_dependencies",
                error_message="Stub deployment failed",
                deployment_time=0,
                gas_used=None
            )
            
        except Exception as e:
            return DeploymentResult(
                contract_name=contract_info.contract_name,
                success=False,
                deployed_address=None,
                strategy_used="stub_dependencies",
                error_message=str(e),
                deployment_time=0,
                gas_used=None
            )
    
    def _simplify_contract(self, source_code: str) -> str:
        """Create a simplified version of the contract."""
        lines = source_code.split('\n')
        simplified_lines = []
        
        skip_block = False
        brace_count = 0
        
        for line in lines:
            stripped = line.strip()
            
            # Skip complex features
            if any(keyword in stripped.lower() for keyword in ['assembly', 'delegatecall', 'selfdestruct']):
                skip_block = True
                brace_count = 0
            
            if skip_block:
                brace_count += line.count('{') - line.count('}')
                if brace_count <= 0:
                    skip_block = False
                continue
            
            # Simplify modifiers
            if stripped.startswith('modifier ') and '{' in line:
                simplified_lines.append(line.replace('{', '{ _; }'))
                continue
            
            simplified_lines.append(line)
        
        return '\n'.join(simplified_lines)
    
    def _create_comprehensive_stubs(self, source_code: str) -> str:
        """Create comprehensive stubs for all dependencies."""
        # Common OpenZeppelin and other stubs
        common_stubs = """
// Comprehensive stubs for common dependencies
interface IERC20 {
    function totalSupply() external view returns (uint256);
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function allowance(address owner, address spender) external view returns (uint256);
    function approve(address spender, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

contract ERC20 {
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    uint256 public totalSupply;
    string public name;
    string public symbol;
    uint8 public decimals;
    
    constructor(string memory _name, string memory _symbol) {
        name = _name;
        symbol = _symbol;
        decimals = 18;
    }
    
    function transfer(address to, uint256 amount) public returns (bool) {
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }
    
    function approve(address spender, uint256 amount) public returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }
}

contract Ownable {
    address public owner;
    constructor() { owner = msg.sender; }
    modifier onlyOwner() { require(msg.sender == owner); _; }
}

contract ReentrancyGuard {
    bool private locked;
    modifier nonReentrant() { require(!locked); locked = true; _; locked = false; }
}

interface IUniswapV2Router {
    function swapExactTokensForETH(uint amountIn, uint amountOutMin, address[] calldata path, address to, uint deadline) external;
}

"""
        
        return common_stubs + source_code
    
    def _extract_deployed_address(self, stdout: str) -> Optional[str]:
        """Extract deployed contract address from forge output."""
        import re
        
        # Look for various patterns
        patterns = [
            r'Deployed to:\s*(0x[a-fA-F0-9]{40})',
            r'Contract deployed at:\s*(0x[a-fA-F0-9]{40})',
            r'(0x[a-fA-F0-9]{40})'
        ]
        
        for pattern in patterns:
            matches = re.findall(pattern, stdout)
            if matches:
                return matches[-1]  # Take the last match
        
        return None
    
    def _fund_contract(self, address: str, rpc: str, deployer: str) -> bool:
        """Fund the deployed contract with ETH using anvil_setBalance (bypasses contract code)."""
        try:
            wei_amount = int(10 * 1e18)
            result = shell(f'cast rpc anvil_setBalance {address} {hex(wei_amount)} --rpc-url {rpc}')
            if result.returncode == 0:
                print(f"[deploy] Contract {address} funded with 10 ETH")
                return True
            else:
                print(f"[deploy] Contract funding failed: {result.stderr[:100] if result.stderr else 'unknown'}")
                return False
        except Exception as e:
            print(f"[deploy] Contract funding failed: {e}")
            return False
    
    def _update_stats(self, strategy: str, success: bool):
        """Update deployment statistics."""
        self.deployment_stats["total_attempts"] += 1
        if success:
            self.deployment_stats["successful_deployments"] += 1
        
        if strategy not in self.deployment_stats["strategy_success_rates"]:
            self.deployment_stats["strategy_success_rates"][strategy] = {"attempts": 0, "successes": 0}
        
        self.deployment_stats["strategy_success_rates"][strategy]["attempts"] += 1
        if success:
            self.deployment_stats["strategy_success_rates"][strategy]["successes"] += 1
    
    def get_stats_report(self) -> str:
        """Generate deployment statistics report."""
        stats = self.deployment_stats
        total = stats["total_attempts"]
        successes = stats["successful_deployments"]
        
        if total == 0:
            return "No deployment attempts yet."
        
        report = [
            f"📊 DEPLOYMENT STATISTICS",
            f"Total attempts: {total}",
            f"Successful deployments: {successes}",
            f"Overall success rate: {successes/total:.1%}",
            f"",
            f"Strategy Success Rates:"
        ]
        
        for strategy, data in stats["strategy_success_rates"].items():
            attempts = data["attempts"]
            strategy_successes = data["successes"]
            rate = strategy_successes / attempts if attempts > 0 else 0
            report.append(f"  {strategy:20s}: {strategy_successes:2d}/{attempts:2d} ({rate:.1%})")
        
        return "\n".join(report)


def test_deployment_strategies():
    """Test deployment strategies on Tier B contracts."""
    print("🧪 Testing Deployment Strategies on Tier B Contracts")
    print("=" * 60)
    
    # Load analysis results
    with open('contract_analysis.json', 'r') as f:
        analysis_data = json.load(f)
    
    tier_b_contracts = analysis_data.get('B', [])
    if not tier_b_contracts:
        print("No Tier B contracts found!")
        return
    
    # Load corpus
    corpus_manager = get_corpus_manager()
    deployment_strategies = DeploymentStrategies()
    
    # Test on first few contracts
    test_contracts = tier_b_contracts[:3]  # Test first 3
    
    rpc = "http://127.0.0.1:8545"
    deployer = "0x8626f6940E2eb28930eFb4CeF49B2d1F2C9C1199"  # Anvil account #8
    player = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
    
    results = []
    
    for contract_data in test_contracts:
        contract_name = contract_data['contract_name']
        print(f"\n🔧 Testing deployment of {contract_name}...")
        
        # Find contract info
        contract_info = None
        for contract in corpus_manager.contracts:
            if contract.contract_name == contract_name:
                contract_info = contract
                break
        
        if not contract_info:
            print(f"❌ Contract {contract_name} not found in corpus")
            continue
        
        # Deploy with fallbacks
        result = deployment_strategies.deploy_contract_with_fallbacks(
            contract_info, rpc, deployer, player
        )
        
        results.append(result)
        
        if result.success:
            print(f"✅ {contract_name} deployed successfully!")
            print(f"   Address: {result.deployed_address}")
            print(f"   Strategy: {result.strategy_used}")
            print(f"   Time: {result.deployment_time:.2f}s")
        else:
            print(f"❌ {contract_name} deployment failed")
            print(f"   Error: {result.error_message}")
    
    # Print summary
    print(f"\n" + "=" * 60)
    print(f"TEST SUMMARY")
    print(f"=" * 60)
    
    successful = [r for r in results if r.success]
    print(f"Successful deployments: {len(successful)}/{len(results)}")
    
    if successful:
        print(f"\nSuccessful contracts:")
        for result in successful:
            print(f"  ✅ {result.contract_name} ({result.strategy_used})")
    
    failed = [r for r in results if not r.success]
    if failed:
        print(f"\nFailed contracts:")
        for result in failed:
            print(f"  ❌ {result.contract_name}: {result.error_message[:100]}...")
    
    print(f"\n{deployment_strategies.get_stats_report()}")


if __name__ == "__main__":
    test_deployment_strategies()
