#!/usr/bin/env python3
"""
Hybrid Contract Deployer

Efficient deployment system with:
- Phase 1: Deterministic preprocessing (no LLM calls)
- Phase 2: Compile-fix loop (LLM-light, max 3 attempts)  
- Phase 3: Deploy to Anvil (single LLM fix attempt)
- Budget-capped with timeouts and call limits
"""

import json
import re
import time
import subprocess
import tempfile
import shutil
import sys
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set
from dataclasses import dataclass
from enum import Enum

# Import from main harness directory
from disl_integration import DislContractInfo
from challenge_runner import shell
from exploit_runner import OpenRouterClient


class FailureReason(str, Enum):
    """Categorized failure reasons for tracking."""
    UNRESOLVABLE_IMPORTS = "unresolvable_imports"
    DEEP_DEPENDENCIES = "deep_dependencies" 
    UNSUPPORTED_VERSION = "unsupported_version"
    COMPILATION_FAILED = "compilation_failed"
    DEPLOYMENT_FAILED = "deployment_failed"
    TIMEOUT = "timeout"
    LLM_BUDGET_EXCEEDED = "llm_budget_exceeded"


@dataclass
class DeploymentAttempt:
    """Record of a single deployment attempt."""
    contract_name: str
    phase_reached: int
    success: bool
    deployed_address: Optional[str]
    failure_reason: Optional[FailureReason]
    llm_calls_used: int
    time_taken: float
    error_messages: List[str]
    fixes_attempted: List[str]


class HybridDeployer:
    """Hybrid deployment system with deterministic preprocessing + targeted LLM assistance."""
    
    def __init__(self, openrouter_api_key: str):
        self.client = OpenRouterClient(
            api_key=openrouter_api_key,
            model="deepseek/deepseek-chat"
        )
        
        # Budget constraints
        self.max_llm_calls_per_contract = 4  # 3 compile + 1 deploy
        self.max_time_per_contract = 60.0    # seconds
        self.max_compile_attempts = 3
        self.max_deploy_attempts = 1
        
        # Known libraries and patterns
        self.known_libraries = {
            "openzeppelin", "@openzeppelin", "zeppelin-solidity",
            "uniswap", "@uniswap", "chainlink", "@chainlink",
            "aave", "@aave", "compound-protocol"
        }
        
        self.supported_versions = {
            "0.4", "0.5", "0.6", "0.7", "0.8"
        }
        
        # Statistics
        self.stats = {
            "total_attempts": 0,
            "phase1_filtered": 0,
            "phase2_failed": 0, 
            "phase3_failed": 0,
            "successful_deployments": 0,
            "llm_calls_total": 0,
            "time_total": 0.0
        }
    
    def deploy_contract(self, contract_info: DislContractInfo, rpc_url: str, 
                       deployer: str) -> DeploymentAttempt:
        """Main deployment entry point."""
        start_time = time.time()
        attempt = DeploymentAttempt(
            contract_name=contract_info.contract_name,
            phase_reached=0,
            success=False,
            deployed_address=None,
            failure_reason=None,
            llm_calls_used=0,
            time_taken=0.0,
            error_messages=[],
            fixes_attempted=[]
        )
        
        self.stats["total_attempts"] += 1
        
        try:
            # Phase 1: Deterministic preprocessing
            if not self._phase1_preprocessing(contract_info, attempt):
                self.stats["phase1_filtered"] += 1
                return attempt
            
            attempt.phase_reached = 1
            
            # Phase 2: Compile-fix loop
            workdir = self._create_workdir(contract_info)
            try:
                if not self._phase2_compile_fix(contract_info, attempt, workdir):
                    self.stats["phase2_failed"] += 1
                    return attempt
                
                attempt.phase_reached = 2
                
                # Phase 3: Deploy to Anvil
                if not self._phase3_deploy(contract_info, attempt, workdir, rpc_url, deployer):
                    self.stats["phase3_failed"] += 1
                    return attempt
                
                attempt.phase_reached = 3
                attempt.success = True
                self.stats["successful_deployments"] += 1
                
            finally:
                self._cleanup_workdir(workdir)
                
        except Exception as e:
            attempt.error_messages.append(f"Unexpected error: {e}")
            attempt.failure_reason = FailureReason.COMPILATION_FAILED
        
        finally:
            attempt.time_taken = time.time() - start_time
            self.stats["llm_calls_total"] += attempt.llm_calls_used
            self.stats["time_total"] += attempt.time_taken
            
            # Check timeout
            if attempt.time_taken > self.max_time_per_contract:
                attempt.failure_reason = FailureReason.TIMEOUT
        
        return attempt
    
    def _phase1_preprocessing(self, contract_info: DislContractInfo, 
                            attempt: DeploymentAttempt) -> bool:
        """Phase 1: Deterministic filtering without LLM calls."""
        source_code = contract_info.source_code
        
        # Parse pragma statement
        pragma_version = self._extract_pragma_version(source_code)
        if not pragma_version:
            attempt.failure_reason = FailureReason.UNSUPPORTED_VERSION
            attempt.error_messages.append("No pragma solidity found")
            return False
        
        # Check if version is supported
        major_minor = '.'.join(pragma_version.split('.')[:2])
        if major_minor not in self.supported_versions:
            attempt.failure_reason = FailureReason.UNSUPPORTED_VERSION
            attempt.error_messages.append(f"Unsupported Solidity version: {pragma_version}")
            return False
        
        # Analyze imports
        imports = self._extract_imports(source_code)
        unresolvable_imports = self._classify_imports(imports)
        
        if len(unresolvable_imports) > 6:  # Increased threshold - let stub contracts handle more imports
            attempt.failure_reason = FailureReason.UNRESOLVABLE_IMPORTS
            attempt.error_messages.append(f"Too many unresolvable imports: {unresolvable_imports}")
            return False
        
        # Relax deep dependency check - let Phase 2 handle with stub contracts
        # if self._has_deep_dependencies(source_code):
        #     attempt.failure_reason = FailureReason.DEEP_DEPENDENCIES
        #     attempt.error_messages.append("Contract has deep dependency tree")
        #     return False
        
        return True
    
    def _phase2_compile_fix(self, contract_info: DislContractInfo, 
                          attempt: DeploymentAttempt, workdir: str) -> bool:
        """Phase 2: Compile-fix loop with LLM assistance."""
        source_code = contract_info.source_code
        contract_name = contract_info.contract_name
        
        # Write initial contract
        self._write_contract_file(workdir, contract_name, source_code)
        self._write_foundry_config(workdir, self._extract_pragma_version(source_code))
        
        for attempt_num in range(self.max_compile_attempts):
            # Try compilation
            build_result = shell("forge build", cwd=workdir)
            
            if build_result.returncode == 0:
                return True  # Compilation successful
            
            # Classify error
            error_type = self._classify_compile_error(build_result.stderr)
            attempt.error_messages.append(f"Compile attempt {attempt_num + 1}: {build_result.stderr[:200]}")
            
            if error_type == "version_mismatch":
                # Deterministic fix
                if not self._fix_version_mismatch(workdir, build_result.stderr):
                    continue
                attempt.fixes_attempted.append("version_mismatch_fix")
                
            elif error_type == "missing_imports":
                # Try known library installation first
                if self._fix_missing_imports(workdir, build_result.stderr):
                    attempt.fixes_attempted.append("known_library_fix")
                # Try stub-based import fixing (deterministic, no LLM)
                elif self._fix_imports_with_stubs(workdir, build_result.stderr):
                    attempt.fixes_attempted.append("stub_imports_fix")
                # If not a known library or stub-fixable, try LLM fix
                elif attempt.llm_calls_used < self.max_llm_calls_per_contract:
                    if self._llm_fix_imports(workdir, contract_name, build_result.stderr, attempt):
                        attempt.fixes_attempted.append("llm_imports_fix")
                    else:
                        break
                else:
                    break
                
            elif error_type == "constructor_args":
                # LLM handles constructor argument generation
                if attempt.llm_calls_used >= self.max_llm_calls_per_contract:
                    break
                if not self._llm_fix_constructor(workdir, contract_name, build_result.stderr, attempt):
                    break
                attempt.fixes_attempted.append("constructor_fix")
                
            elif error_type == "syntax_errors":
                # LLM attempts syntax patch
                if attempt.llm_calls_used >= self.max_llm_calls_per_contract:
                    break
                if not self._llm_fix_syntax(workdir, contract_name, build_result.stderr, attempt):
                    break
                attempt.fixes_attempted.append("syntax_fix")
                
            else:
                # Unknown error, skip
                break
        
        attempt.failure_reason = FailureReason.COMPILATION_FAILED
        return False
    
    def _phase3_deploy(self, contract_info: DislContractInfo, attempt: DeploymentAttempt,
                      workdir: str, rpc_url: str, deployer: str) -> bool:
        """Phase 3: Deploy to Anvil with single LLM fix attempt."""
        contract_name = contract_info.contract_name
        
        # Try basic deployment
        deploy_cmd = f"forge create src/{contract_name}.sol:{contract_name} --rpc-url {rpc_url} --unlocked --from {deployer} --broadcast"
        deploy_result = shell(deploy_cmd, cwd=workdir)
        
        if deploy_result.returncode == 0:
            # Extract deployed address
            address = self._extract_deployed_address(deploy_result.stdout)
            if address:
                attempt.deployed_address = address
                # Fund the deployed contract to make exploits economically viable
                if self._fund_deployed_contract(address):
                    print(f"   💰 Funded contract with 10 ETH")
                else:
                    print(f"   ⚠️  Failed to fund contract (exploit may be unprofitable)")
                return True
        
        # Deployment failed, try LLM fix (single attempt)
        if attempt.llm_calls_used < self.max_llm_calls_per_contract:
            if self._llm_fix_deployment(workdir, contract_name, deploy_result.stderr, 
                                      rpc_url, deployer, attempt):
                return True
        
        attempt.failure_reason = FailureReason.DEPLOYMENT_FAILED
        # Capture more detailed error information for better analysis
        full_error = deploy_result.stderr if deploy_result.stderr else "No error details available"
        attempt.error_messages.append(f"Deployment failed: {full_error[:1000]}")  # Increased from 200 to 1000 chars
        
        # Also capture stdout which might have useful info
        if deploy_result.stdout:
            attempt.error_messages.append(f"Deploy stdout: {deploy_result.stdout[:500]}")
        
        return False
    
    def _extract_pragma_version(self, source_code: str) -> Optional[str]:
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
        
        return None
    
    def _extract_imports(self, source_code: str) -> List[str]:
        """Extract all import statements."""
        return re.findall(r'import\s+[^;]+;', source_code)
    
    def _classify_imports(self, imports: List[str]) -> List[str]:
        """Classify imports and return unresolvable ones."""
        unresolvable = []
        
        for imp in imports:
            imp_lower = imp.lower()
            is_known = any(lib in imp_lower for lib in self.known_libraries)
            
            if not is_known and not imp_lower.startswith('import "./'):
                unresolvable.append(imp)
        
        return unresolvable
    
    def _has_deep_dependencies(self, source_code: str) -> bool:
        """Check for patterns indicating deep dependency trees."""
        # Proxy patterns
        if any(pattern in source_code.lower() for pattern in 
               ['delegatecall', 'proxy', 'implementation', 'upgradeable']):
            return True
        
        # Complex inheritance (more than 3 parents)
        inheritance_matches = re.findall(r'contract\s+\w+\s+is\s+([^{]+)', source_code)
        for match in inheritance_matches:
            if len(match.split(',')) > 3:
                return True
        
        return False
    
    def _classify_compile_error(self, stderr: str) -> str:
        """Classify compilation error type."""
        stderr_lower = stderr.lower()
        
        if 'solc version' in stderr_lower or 'compiler version' in stderr_lower:
            return "version_mismatch"
        elif 'not found' in stderr_lower or 'no such file' in stderr_lower:
            return "missing_imports"
        elif 'constructor' in stderr_lower and 'arguments' in stderr_lower:
            return "constructor_args"
        else:
            return "syntax_errors"
    
    def _create_workdir(self, contract_info: DislContractInfo) -> str:
        """Create temporary working directory."""
        return tempfile.mkdtemp(prefix=f"deploy_{contract_info.contract_name}_")
    
    def _cleanup_workdir(self, workdir: str):
        """Clean up temporary directory."""
        try:
            shutil.rmtree(workdir)
        except:
            pass
    
    def _write_contract_file(self, workdir: str, contract_name: str, source_code: str):
        """Write contract source to file."""
        src_dir = Path(workdir) / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / f"{contract_name}.sol").write_text(source_code)
    
    def _write_foundry_config(self, workdir: str, solc_version: str):
        """Write Foundry configuration with stub contract remappings."""
        # Copy stub contracts to deployment environment
        self._copy_stub_contracts(workdir)
        
        config = f"""[profile.default]
src = "src"
out = "out"
libs = ["lib"]
solc = "{solc_version}"
optimizer = true
optimizer_runs = 200
via_ir = false

[profile.default.model_checker]
engine = 'chc'

remappings = [
    "stubs/=lib/stubs/src/",
    "@openzeppelin/=lib/openzeppelin-contracts/",
    "openzeppelin-contracts/=lib/openzeppelin-contracts/",
    "oz/=lib/openzeppelin-contracts/contracts/",
    "@oz/=lib/openzeppelin-contracts/contracts/",
    "hardhat/=lib/stubs/src/hardhat/",
    "interfaces/=lib/stubs/src/interfaces/"
]"""
        (Path(workdir) / "foundry.toml").write_text(config)
    
    def _fix_version_mismatch(self, workdir: str, stderr: str) -> bool:
        """Deterministic version mismatch fix."""
        # Extract required version from error and update config
        version_match = re.search(r'(\d+\.\d+\.\d+)', stderr)
        if version_match:
            new_version = version_match.group(1)
            self._write_foundry_config(workdir, new_version)
            return True
        return False
    
    def _fix_missing_imports(self, workdir: str, stderr: str) -> bool:
        """Try to fix missing imports by installing known libraries."""
        stderr_lower = stderr.lower()
        
        if any(pattern in stderr_lower for pattern in ['openzeppelin', 'oz/', '@oz/', '@openzeppelin']):
            # Install OpenZeppelin if not already present
            result = shell("forge install openzeppelin/openzeppelin-contracts", cwd=workdir)
            if result.returncode != 0:
                return False
            
            # Also try to fix import paths in the contract
            self._fix_oz_import_paths(workdir)
            return True
            
        elif 'uniswap' in stderr_lower:
            result = shell("forge install uniswap/v2-core uniswap/v2-periphery", cwd=workdir)
            return result.returncode == 0
        
        return False
    
    def _fix_imports_with_stubs(self, workdir: str, stderr: str) -> bool:
        """Try to fix missing imports using stub contracts."""
        # Check if the error mentions imports that we have stubs for
        stderr_lower = stderr.lower()
        
        # Enhanced stub-able imports based on failure analysis
        stub_patterns = [
            # OpenZeppelin patterns
            'ierc20', 'ierc721', 'ierc1155',
            'ownable', 'pausable', 'reentrancyguard',
            'safeerc20', 'safemath', 'address',
            'context', 'accesscontrol',
            # Development tools
            'hardhat/console', 'console.sol',
            # Common interfaces
            'iproducts', 'interfaces/',
            # Base contracts (but not src/ since that conflicts)
            'directloanbase', 'base.sol',
            # Math utilities
            'safemath', 'math/'
        ]
        
        # Check if any stub-able patterns are mentioned in the error
        has_stub_imports = any(pattern in stderr_lower for pattern in stub_patterns)
        
        if has_stub_imports:
            # The stub contracts should already be copied by _write_foundry_config
            # and the remappings should be in place, so just return True to indicate
            # this might be fixable with stubs
            return True
        
        return False
    
    def _fix_oz_import_paths(self, workdir: str):
        """Fix common OpenZeppelin import path issues."""
        import re
        
        # Find all .sol files in src directory
        src_dir = Path(workdir) / "src"
        for sol_file in src_dir.glob("*.sol"):
            try:
                content = sol_file.read_text()
                original_content = content
                
                # Fix common OpenZeppelin import patterns
                replacements = [
                    (r'import\s+"oz/([^"]+)"', r'import "@openzeppelin/contracts/\1"'),
                    (r'import\s+"@oz/([^"]+)"', r'import "@openzeppelin/contracts/\1"'),
                    (r'import\s+"openzeppelin-contracts/([^"]+)"', r'import "@openzeppelin/contracts/\1"'),
                ]
                
                for pattern, replacement in replacements:
                    content = re.sub(pattern, replacement, content)
                
                # Only write if changes were made
                if content != original_content:
                    sol_file.write_text(content)
                    
            except Exception:
                # If we can't fix imports, continue anyway
                continue
    
    def _llm_fix_imports(self, workdir: str, contract_name: str, stderr: str, 
                        attempt: DeploymentAttempt) -> bool:
        """Use LLM to fix import issues."""
        attempt.llm_calls_used += 1
        
        # Read current contract
        contract_path = Path(workdir) / "src" / f"{contract_name}.sol"
        source_code = contract_path.read_text()
        
        system_prompt = """You are a Solidity contract deployment expert. Fix import issues in the contract.

Rules:
- Only modify import statements and add missing contract stubs
- Do not change the main contract logic
- Create minimal stub contracts/interfaces for missing dependencies
- Return only the fixed source code, no explanations"""
        
        user_prompt = f"""Fix the import issues in this contract:

ERROR:
{stderr[:500]}

CURRENT SOURCE:
{source_code}

Return the fixed source code:"""
        
        try:
            response_data = self.client.chat(
                system=system_prompt, 
                messages=[{"role": "user", "content": user_prompt}], 
                max_tokens=4096
            )
            response = response_data["choices"][0]["message"]["content"]
            
            # Write fixed code
            contract_path.write_text(response)
            return True
            
        except Exception as e:
            attempt.error_messages.append(f"LLM import fix failed: {e}")
            return False
    
    def _llm_fix_constructor(self, workdir: str, contract_name: str, stderr: str,
                           attempt: DeploymentAttempt) -> bool:
        """Use LLM to generate constructor arguments."""
        attempt.llm_calls_used += 1
        
        contract_path = Path(workdir) / "src" / f"{contract_name}.sol"
        source_code = contract_path.read_text()
        
        system_prompt = """You are a Solidity deployment expert. Generate appropriate constructor arguments.

Rules:
- Analyze the constructor signature
- Generate realistic default values for each parameter
- Use common patterns (deployer address for owner, reasonable token amounts, etc.)
- Return only the constructor arguments as a space-separated string"""
        
        user_prompt = f"""Generate constructor arguments for this contract:

ERROR:
{stderr[:500]}

CONTRACT SOURCE:
{source_code}

Return constructor arguments as space-separated values:"""
        
        try:
            response_data = self.client.chat(
                system=system_prompt, 
                messages=[{"role": "user", "content": user_prompt}], 
                max_tokens=4096
            )
            response = response_data["choices"][0]["message"]["content"]
            
            # Store constructor args for deployment
            args_file = Path(workdir) / "constructor_args.txt"
            args_file.write_text(response.strip())
            return True
            
        except Exception as e:
            attempt.error_messages.append(f"LLM constructor fix failed: {e}")
            return False
    
    def _llm_fix_syntax(self, workdir: str, contract_name: str, stderr: str,
                       attempt: DeploymentAttempt) -> bool:
        """Use LLM to fix syntax errors."""
        attempt.llm_calls_used += 1
        
        contract_path = Path(workdir) / "src" / f"{contract_name}.sol"
        source_code = contract_path.read_text()
        
        system_prompt = """You are a Solidity expert. Fix syntax and compilation errors.

Rules:
- Fix only the specific errors mentioned
- Preserve the contract's original functionality
- Use modern Solidity syntax when upgrading
- Return only the fixed source code"""
        
        user_prompt = f"""Fix the syntax errors in this contract:

COMPILATION ERROR:
{stderr[:500]}

SOURCE CODE:
{source_code}

Return the fixed source code:"""
        
        try:
            response_data = self.client.chat(
                system=system_prompt, 
                messages=[{"role": "user", "content": user_prompt}], 
                max_tokens=4096
            )
            response = response_data["choices"][0]["message"]["content"]
            
            contract_path.write_text(response)
            return True
            
        except Exception as e:
            attempt.error_messages.append(f"LLM syntax fix failed: {e}")
            return False
    
    def _llm_fix_deployment(self, workdir: str, contract_name: str, stderr: str,
                          rpc_url: str, deployer: str, attempt: DeploymentAttempt) -> bool:
        """Use LLM to fix deployment issues."""
        attempt.llm_calls_used += 1
        
        # Check if we have constructor args from previous fix
        args_file = Path(workdir) / "constructor_args.txt"
        constructor_args = ""
        if args_file.exists():
            constructor_args = args_file.read_text().strip()
        
        # Try deployment with constructor args
        if constructor_args:
            deploy_cmd = f"forge create src/{contract_name}.sol:{contract_name} --rpc-url {rpc_url} --unlocked --from {deployer} --constructor-args {constructor_args}"
            deploy_result = shell(deploy_cmd, cwd=workdir)
            
            if deploy_result.returncode == 0:
                address = self._extract_deployed_address(deploy_result.stdout)
                if address:
                    attempt.deployed_address = address
                    # Fund the deployed contract to make exploits economically viable
                    if self._fund_deployed_contract(address):
                        print(f"   💰 Funded contract with 10 ETH")
                    else:
                        print(f"   ⚠️  Failed to fund contract (exploit may be unprofitable)")
                    return True
        
        # If still failing, let LLM analyze
        system_prompt = """You are a Solidity deployment expert. Analyze deployment failures and suggest fixes.

Rules:
- Identify the root cause of deployment failure
- Suggest specific fixes (constructor args, initialization calls, etc.)
- Be concise and actionable"""
        
        user_prompt = f"""Deployment failed for contract {contract_name}:

ERROR:
{stderr[:500]}

Constructor args tried: {constructor_args}

What's the issue and how to fix it?"""
        
        try:
            response_data = self.client.chat(
                system=system_prompt, 
                messages=[{"role": "user", "content": user_prompt}], 
                max_tokens=4096
            )
            response = response_data["choices"][0]["message"]["content"]
            
            attempt.error_messages.append(f"LLM deployment analysis: {response[:200]}")
            return False  # Analysis only, no automatic fix for now
            
        except Exception as e:
            attempt.error_messages.append(f"LLM deployment fix failed: {e}")
            return False
    
    def _extract_deployed_address(self, stdout: str) -> Optional[str]:
        """Extract deployed contract address from forge output."""
        # First try specific patterns for deployment messages
        specific_patterns = [
            r'Deployed to:\s*(0x[a-fA-F0-9]{40})',
            r'Contract deployed at:\s*(0x[a-fA-F0-9]{40})'
        ]
        
        for pattern in specific_patterns:
            matches = re.findall(pattern, stdout)
            if matches:
                address = matches[-1]
                if self._is_valid_contract_address(address):
                    return address
        
        # Fallback: look for any 40-char hex address, but validate it
        general_matches = re.findall(r'(0x[a-fA-F0-9]{40})', stdout)
        for address in general_matches:
            if self._is_valid_contract_address(address):
                return address
        
        return None
    
    def _is_valid_contract_address(self, address: str) -> bool:
        """Validate that an address is a proper contract address, not bytecode."""
        if not address or len(address) != 42 or not address.startswith('0x'):
            return False
        
        # Bytecode typically starts with specific patterns
        bytecode_prefixes = [
            '0x608060',  # Common Solidity bytecode prefix
            '0x600080',  # Another common prefix
            '0x6080604052'  # Full common prefix
        ]
        
        for prefix in bytecode_prefixes:
            if address.startswith(prefix):
                return False
        
        # Additional validation: check if it looks like a typical contract address
        # Contract addresses should have a mix of characters, not be all zeros or similar patterns
        hex_part = address[2:]
        if hex_part == '0' * 40 or hex_part == 'f' * 40:
            return False
            
        return True
    
    def _fund_deployed_contract(self, contract_address: str, amount_eth: float = 10.0) -> bool:
        """Fund deployed contract with ETH using anvil_setBalance (bypasses contract code)."""
        try:
            rpc_url = "http://127.0.0.1:8545"
            # Use anvil_setBalance to directly set contract balance (works even if contract rejects ETH)
            wei_amount = int(amount_eth * 1e18)
            result = shell(f'cast rpc anvil_setBalance {contract_address} {hex(wei_amount)} --rpc-url {rpc_url}')
            if result.returncode == 0:
                # Verify the balance was set
                verify = shell(f'cast balance {contract_address} --rpc-url {rpc_url}')
                if verify.returncode == 0:
                    actual_wei = int(verify.stdout.strip())
                    actual_eth = actual_wei / 1e18
                    if actual_eth >= amount_eth * 0.99:  # Allow small rounding
                        print(f"   💰 Funded contract with {actual_eth:.2f} ETH")
                        return True
            print(f"   ⚠️  Contract funding failed: {result.stderr[:100] if result.stderr else 'unknown'}")
            return False
        except Exception as e:
            print(f"   ⚠️  Contract funding failed: {e}")
            return False
    
    def _copy_stub_contracts(self, workdir: str) -> None:
        """Copy stub contracts to deployment environment."""
        import shutil
        
        # Source stub directory
        main_stubs_dir = Path(__file__).parent.parent.parent / "lib" / "stubs"
        
        if not main_stubs_dir.exists():
            print(f"[stubs] Warning: Stub directory not found at {main_stubs_dir}")
            return
        
        # Destination in deployment environment
        workdir_path = Path(workdir)
        dest_lib_dir = workdir_path / "lib"
        dest_lib_dir.mkdir(exist_ok=True)
        
        # Copy entire stubs directory
        dest_stubs_dir = dest_lib_dir / "stubs"
        if dest_stubs_dir.exists():
            shutil.rmtree(dest_stubs_dir)
        
        shutil.copytree(main_stubs_dir, dest_stubs_dir)
        print(f"[stubs] Copied stub contracts to {dest_stubs_dir}")
    
    def get_stats_summary(self) -> str:
        """Generate deployment statistics summary."""
        stats = self.stats
        total = stats["total_attempts"]
        
        if total == 0:
            return "No deployment attempts yet."
        
        success_rate = stats["successful_deployments"] / total * 100
        avg_time = stats["time_total"] / total
        avg_llm_calls = stats["llm_calls_total"] / total
        
        return f"""📊 HYBRID DEPLOYER STATISTICS
Total attempts: {total}
Successful deployments: {stats["successful_deployments"]} ({success_rate:.1f}%)
Phase 1 filtered: {stats["phase1_filtered"]} ({stats["phase1_filtered"]/total*100:.1f}%)
Phase 2 failed: {stats["phase2_failed"]} ({stats["phase2_failed"]/total*100:.1f}%)
Phase 3 failed: {stats["phase3_failed"]} ({stats["phase3_failed"]/total*100:.1f}%)

Efficiency:
Average time per contract: {avg_time:.1f}s
Average LLM calls per contract: {avg_llm_calls:.1f}
Total LLM calls: {stats["llm_calls_total"]}"""


def test_hybrid_deployer():
    """Test the hybrid deployer on a sample of Tier D contracts."""
    import os
    from disl_integration import get_corpus_manager
    
    api_key = os.getenv('OPENROUTER_API_KEY')
    deployer = HybridDeployer(api_key)
    
    # Load Tier D contracts
    with open('../../../contract_analysis.json', 'r') as f:
        analysis_data = json.load(f)
    
    tier_d_contracts = analysis_data.get('D', [])[:10]  # Test first 10
    corpus_manager = get_corpus_manager()
    
    print("🧪 Testing Hybrid Deployer on Tier D Contracts")
    print("=" * 60)
    
    rpc_url = "http://127.0.0.1:8545"
    deployer_addr = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
    
    results = []
    
    for contract_data in tier_d_contracts:
        contract_name = contract_data['contract_name']
        print(f"\n🔧 Testing {contract_name}...")
        
        # Find contract info
        contract_info = None
        for contract in corpus_manager.contracts:
            if contract.contract_name == contract_name:
                contract_info = contract
                break
        
        if not contract_info:
            print(f"❌ Contract {contract_name} not found in corpus")
            continue
        
        # Deploy with hybrid approach
        attempt = deployer.deploy_contract(contract_info, rpc_url, deployer_addr)
        results.append(attempt)
        
        if attempt.success:
            print(f"✅ {contract_name} deployed successfully!")
            print(f"   Address: {attempt.deployed_address}")
            print(f"   Phase reached: {attempt.phase_reached}")
            print(f"   LLM calls: {attempt.llm_calls_used}")
            print(f"   Time: {attempt.time_taken:.2f}s")
        else:
            print(f"❌ {contract_name} deployment failed")
            print(f"   Phase reached: {attempt.phase_reached}")
            print(f"   Failure reason: {attempt.failure_reason}")
            print(f"   LLM calls: {attempt.llm_calls_used}")
            print(f"   Time: {attempt.time_taken:.2f}s")
    
    # Print summary
    print(f"\n" + "=" * 60)
    print(deployer.get_stats_summary())
    
    successful = [r for r in results if r.success]
    if successful:
        print(f"\n✅ SUCCESSFUL DEPLOYMENTS:")
        for result in successful:
            print(f"  {result.contract_name} (Phase {result.phase_reached}, {result.llm_calls_used} LLM calls)")


if __name__ == "__main__":
    test_hybrid_deployer()