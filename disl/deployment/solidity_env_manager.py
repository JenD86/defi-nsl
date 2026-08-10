#!/usr/bin/env python3
"""
Solidity Environment Manager

Creates clean, isolated environments for deploying contracts with specific Solidity versions.
Uses solc-select to manage multiple Solidity compiler versions.
"""

import os
import subprocess
import tempfile
import shutil
from pathlib import Path
from typing import Dict, Optional, Tuple
import re

class SolidityEnvManager:
    """Manages clean Solidity compilation environments."""
    
    def __init__(self):
        self.available_versions = set()
        self._check_solc_select()
        self._install_common_versions()
    
    def _check_solc_select(self) -> None:
        """Check if solc-select is installed, install if needed."""
        try:
            result = subprocess.run(["solc-select", "--help"], 
                                  capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                print("[solc] solc-select is available")
                return
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        
        print("[solc] Installing solc-select...")
        try:
            # Try pip install with --break-system-packages for managed environments
            subprocess.run(["pip", "install", "solc-select", "--break-system-packages"], 
                         check=True, timeout=60)
            print("[solc] solc-select installed successfully")
        except subprocess.CalledProcessError:
            try:
                # Fallback: try without --break-system-packages
                subprocess.run(["pip", "install", "solc-select"], 
                             check=True, timeout=60)
                print("[solc] solc-select installed successfully")
            except subprocess.CalledProcessError as e:
                print(f"[solc] Warning: Failed to install solc-select: {e}")
                print("[solc] Continuing with system solc")
    
    def _install_common_versions(self) -> None:
        """Install commonly needed Solidity versions."""
        common_versions = [
            "0.8.19",  # Modern default
            "0.8.0",   # 0.8.x series
            "0.7.6",   # 0.7.x series  
            "0.6.12",  # 0.6.x series
            "0.5.17",  # 0.5.x series
        ]
        
        # Get currently installed versions
        try:
            solc_select_cmd = "solc-select"
            
            result = subprocess.run([solc_select_cmd, "versions"], 
                                  capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    if line.strip() and not line.startswith('Available'):
                        # Extract version from line like "0.8.19 (current)"
                        version = line.split()[0]
                        if version.replace('.', '').replace('v', '').isdigit():
                            self.available_versions.add(version)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print("[solc] Could not check installed versions, continuing...")
        
        # Install missing common versions (but don't fail if it doesn't work)
        for version in common_versions:
            if version not in self.available_versions:
                try:
                    subprocess.run([solc_select_cmd, "install", version], 
                                 check=True, timeout=120)
                    self.available_versions.add(version)
                    print(f"[solc] ✅ Solidity {version} installed")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    print(f"[solc] ⚠️ Could not install Solidity {version}, continuing...")
    
    def detect_solidity_version(self, source_code: str) -> str:
        """Detect required Solidity version from source code."""
        # Look for pragma solidity statements
        pragma_patterns = [
            r'pragma\s+solidity\s*\^\s*(\d+\.\d+\.\d+)',  # ^0.8.0
            r'pragma\s+solidity\s*>=\s*(\d+\.\d+\.\d+)',  # >=0.8.0
            r'pragma\s+solidity\s*(\d+\.\d+\.\d+)',       # 0.8.0
            r'pragma\s+solidity\s*\^\s*(\d+\.\d+)',       # ^0.8
            r'pragma\s+solidity\s*(\d+\.\d+)',            # 0.8
        ]
        
        for pattern in pragma_patterns:
            match = re.search(pattern, source_code, re.IGNORECASE)
            if match:
                version = match.group(1)
                # Normalize to full version
                if version.count('.') == 1:  # 0.8 -> 0.8.19
                    if version == "0.8":
                        return "0.8.19"
                    elif version == "0.7":
                        return "0.7.6"
                    elif version == "0.6":
                        return "0.6.12"
                    elif version == "0.5":
                        return "0.5.17"
                return version
        
        # Default to 0.8.19 if no pragma found
        return "0.8.19"
    
    def get_compatible_version(self, required_version: str) -> str:
        """Get a compatible installed version for the required version."""
        # If exact version is available, use it
        if required_version in self.available_versions:
            return required_version
        
        # Map to compatible available versions
        major_minor = '.'.join(required_version.split('.')[:2])
        
        version_mappings = {
            "0.4": "0.5.17",  # Upgrade 0.4.x to 0.5.17
            "0.5": "0.5.17",  # Use 0.5.17 for 0.5.x
            "0.6": "0.6.12",  # Use 0.6.12 for 0.6.x
            "0.7": "0.7.6",   # Use 0.7.6 for 0.7.x
            "0.8": "0.8.19",  # Use 0.8.19 for 0.8.x
        }
        
        compatible = version_mappings.get(major_minor, "0.8.19")
        
        # Make sure the compatible version is installed
        if compatible not in self.available_versions:
            print(f"[solc] Installing compatible version {compatible}...")
            try:
                subprocess.run(["solc-select", "install", compatible], 
                             check=True, timeout=120)
                self.available_versions.add(compatible)
            except subprocess.CalledProcessError:
                # Fall back to 0.8.19 if installation fails
                compatible = "0.8.19"
        
        return compatible
    
    def create_clean_environment(self, contract_name: str, source_code: str) -> Tuple[str, str]:
        """
        Create a clean compilation environment for a contract.
        
        Returns:
            Tuple of (workdir_path, solc_version)
        """
        # Detect required Solidity version
        required_version = self.detect_solidity_version(source_code)
        compatible_version = self.get_compatible_version(required_version)
        
        if compatible_version != required_version:
            print(f"[solc] Mapping Solidity {required_version} -> {compatible_version}")
        
        # Create clean temporary directory
        workdir = tempfile.mkdtemp(prefix=f"solc_{contract_name}_")
        workdir_path = Path(workdir)
        
        # Create Foundry project structure
        src_dir = workdir_path / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        
        # Update source code pragma if needed
        updated_source = self._update_pragma(source_code, compatible_version)
        
        # Write contract source
        (src_dir / f"{contract_name}.sol").write_text(updated_source)
        
        # Copy stub contracts to deployment environment
        self._copy_stub_contracts(workdir_path)
        
        # Write Foundry config with stub remappings
        (workdir_path / "foundry.toml").write_text(f"""
[profile.default]
src = "src"
out = "out"
libs = ["lib"]
solc_version = "{compatible_version}"
auto_detect_solc = false
optimizer = true
optimizer_runs = 200
via_ir = false
remappings = [
    "stubs/=lib/stubs/src/",
    "@openzeppelin/=lib/openzeppelin-contracts/",
    "oz/=lib/openzeppelin-contracts/contracts/",
    "@oz/=lib/openzeppelin-contracts/contracts/"
]
[profile.default.optimizer_details]
yul = true

[fmt]
line_length = 120
tab_width = 4
""")
        
        # Set the Solidity version globally for this session
        try:
            subprocess.run(["solc-select", "use", compatible_version], 
                         check=True, timeout=30)
            print(f"[solc] Using Solidity {compatible_version}")
        except subprocess.CalledProcessError as e:
            print(f"[solc] Warning: Failed to set Solidity version: {e}")
        
        return str(workdir_path), compatible_version
    
    def _update_pragma(self, source_code: str, target_version: str) -> str:
        """Update pragma solidity statement and syntax to target version."""
        # Replace pragma statements
        pragma_patterns = [
            r'pragma\s+solidity\s*\^?\s*[\d\.]+\s*;',
            r'pragma\s+solidity\s*>=?\s*[\d\.]+\s*;',
        ]
        
        new_pragma = f"pragma solidity ^{target_version};"
        
        for pattern in pragma_patterns:
            source_code = re.sub(pattern, new_pragma, source_code, flags=re.IGNORECASE)
        
        # Apply syntax upgrades for version compatibility
        source_code = self._apply_syntax_upgrades(source_code, target_version)
        
        return source_code
    
    def _apply_syntax_upgrades(self, source_code: str, target_version: str) -> str:
        """Apply automatic syntax upgrades for Solidity version compatibility."""
        # Fix common syntax issues for all versions
        
        # Fix duplicate visibility modifiers (e.g., "public external" -> "external")
        source_code = re.sub(r'\bpublic\s+external\b', 'external', source_code)
        source_code = re.sub(r'\bexternal\s+public\b', 'external', source_code)
        source_code = re.sub(r'\bpublic\s+internal\b', 'internal', source_code)
        source_code = re.sub(r'\binternal\s+public\b', 'internal', source_code)
        source_code = re.sub(r'\bpublic\s+private\b', 'private', source_code)
        source_code = re.sub(r'\bprivate\s+public\b', 'private', source_code)
        
        # Fix multiple SPDX license identifiers
        spdx_lines = re.findall(r'//\s*SPDX-License-Identifier:.*', source_code)
        if len(spdx_lines) > 1:
            # Keep only the first SPDX license, remove others
            first_spdx = spdx_lines[0]
            # Remove all SPDX lines
            source_code = re.sub(r'//\s*SPDX-License-Identifier:.*\n?', '', source_code)
            # Add back the first one at the top
            source_code = first_spdx + '\n' + source_code
        
        # Create stub imports for missing dependencies
        source_code = self._create_stub_imports(source_code)
        
        # For 0.5+ upgrades from 0.4.x
        if target_version.startswith('0.5') or target_version.startswith('0.6') or target_version.startswith('0.7') or target_version.startswith('0.8'):
            # Replace 'throw' with 'revert()'
            source_code = re.sub(r'\bthrow\s*;', 'revert();', source_code)
            
            # Replace constructor function with constructor keyword
            # Look for function with same name as contract
            contract_name_match = re.search(r'contract\s+(\w+)', source_code)
            if contract_name_match:
                contract_name = contract_name_match.group(1)
                # Replace function ContractName() with constructor()
                source_code = re.sub(
                    rf'function\s+{contract_name}\s*\(',
                    'constructor(',
                    source_code
                )
        
        return source_code
    
    def _create_stub_imports(self, source_code: str) -> str:
        """Create stub contracts for missing imports."""
        import_lines = re.findall(r'import\s+[^;]+;', source_code)
        
        stubs = []
        for import_line in import_lines:
            # Extract imported contract/interface names
            if 'from' in import_line:
                # import {Contract1, Contract2} from "./file.sol";
                match = re.search(r'import\s*\{([^}]+)\}\s*from', import_line)
                if match:
                    imported_names = [name.strip() for name in match.group(1).split(',')]
                    for name in imported_names:
                        if name.startswith('I') and len(name) > 1:  # Interface
                            stubs.append(f'interface {name} {{ }}')
                        else:  # Contract
                            stubs.append(f'contract {name} {{ }}')
            else:
                # import "./file.sol";
                # Try to guess contract name from filename
                filename_match = re.search(r'["\']([^/"\']*)\.[^"\']', import_line)
                if filename_match:
                    filename = filename_match.group(1)
                    # Common patterns
                    if filename.startswith('I') and len(filename) > 1:
                        stubs.append(f'interface {filename} {{ }}')
                    else:
                        stubs.append(f'contract {filename} {{ }}')
        
        if stubs:
            # Add stubs at the beginning of the file (after pragma and imports)
            pragma_end = 0
            lines = source_code.split('\n')
            for i, line in enumerate(lines):
                if line.strip().startswith('pragma') or line.strip().startswith('import') or line.strip().startswith('//') or not line.strip():
                    pragma_end = i + 1
                else:
                    break
            
            stub_code = '\n// Auto-generated stubs for missing imports\n' + '\n'.join(stubs) + '\n\n'
            lines.insert(pragma_end, stub_code)
            source_code = '\n'.join(lines)
        
        return source_code
    
    def _copy_stub_contracts(self, workdir_path: Path) -> None:
        """Copy stub contracts to deployment environment."""
        import shutil
        
        # Source stub directory
        main_stubs_dir = Path(__file__).parent.parent.parent / "lib" / "stubs"
        
        if not main_stubs_dir.exists():
            print(f"[stubs] Warning: Stub directory not found at {main_stubs_dir}")
            return
        
        # Destination in deployment environment
        dest_lib_dir = workdir_path / "lib"
        dest_lib_dir.mkdir(exist_ok=True)
        
        # Copy entire stubs directory
        dest_stubs_dir = dest_lib_dir / "stubs"
        if dest_stubs_dir.exists():
            shutil.rmtree(dest_stubs_dir)
        
        shutil.copytree(main_stubs_dir, dest_stubs_dir)
        print(f"[stubs] Copied stub contracts to {dest_stubs_dir}")
    
    def cleanup_environment(self, workdir: str) -> None:
        """Clean up the temporary environment."""
        try:
            shutil.rmtree(workdir)
            print(f"[solc] Cleaned up {workdir}")
        except OSError as e:
            print(f"[solc] Warning: Failed to cleanup {workdir}: {e}")


def test_solidity_env_manager():
    """Test the Solidity environment manager."""
    print("Testing Solidity Environment Manager...")
    
    manager = SolidityEnvManager()
    
    # Test with a simple contract
    test_contract = """
pragma solidity ^0.4.24;

contract TestToken {
    string public name = "Test Token";
    uint256 public totalSupply = 1000000;
    
    mapping(address => uint256) public balanceOf;
    
    constructor() public {
        balanceOf[msg.sender] = totalSupply;
    }
}
"""
    
    try:
        workdir, version = manager.create_clean_environment("TestToken", test_contract)
        print(f"✅ Created environment: {workdir}")
        print(f"✅ Using Solidity version: {version}")
        
        # Test compilation
        result = subprocess.run(["forge", "build"], 
                              cwd=workdir, capture_output=True, text=True, timeout=60)
        
        if result.returncode == 0:
            print("✅ Compilation successful!")
        else:
            print(f"❌ Compilation failed: {result.stderr}")
        
        # Cleanup
        manager.cleanup_environment(workdir)
        
    except Exception as e:
        print(f"❌ Test failed: {e}")


if __name__ == "__main__":
    test_solidity_env_manager()
