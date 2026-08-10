#!/usr/bin/env python3
"""
Stub Contract Generator

Creates minimal stub contracts for common missing dependencies to resolve
import failures during deployment.
"""

import os
from pathlib import Path

def create_stub_contracts():
    """Create common stub contracts that are frequently missing."""
    
    stubs = {
        # Pilgrim Core interface
        "IPilgrimCore.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

interface IPilgrimCore {
    function deposit(uint256 amount) external;
    function withdraw(uint256 amount) external;
    function balanceOf(address user) external view returns (uint256);
    function totalSupply() external view returns (uint256);
}
''',
        
        # Aave Token V1 interface
        "IATokenV1.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

interface IATokenV1 {
    function balanceOf(address user) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
    function allowance(address owner, address spender) external view returns (uint256);
    function burn(address user, uint256 amount) external;
    function mint(address user, uint256 amount) external;
    function redeem(uint256 amount) external;
    function principalBalanceOf(address user) external view returns (uint256);
}
''',

        # Common ERC20 interface
        "IERC20.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

interface IERC20 {
    function totalSupply() external view returns (uint256);
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function allowance(address owner, address spender) external view returns (uint256);
    function approve(address spender, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
}
''',

        # Ownable contract
        "Ownable.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

abstract contract Ownable {
    address private _owner;
    
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    
    constructor() {
        _transferOwnership(msg.sender);
    }
    
    modifier onlyOwner() {
        require(owner() == msg.sender, "Ownable: caller is not the owner");
        _;
    }
    
    function owner() public view virtual returns (address) {
        return _owner;
    }
    
    function renounceOwnership() public virtual onlyOwner {
        _transferOwnership(address(0));
    }
    
    function transferOwnership(address newOwner) public virtual onlyOwner {
        require(newOwner != address(0), "Ownable: new owner is the zero address");
        _transferOwnership(newOwner);
    }
    
    function _transferOwnership(address newOwner) internal virtual {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }
}
''',

        # SafeMath library (for older contracts)
        "SafeMath.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

library SafeMath {
    function add(uint256 a, uint256 b) internal pure returns (uint256) {
        return a + b;
    }
    
    function sub(uint256 a, uint256 b) internal pure returns (uint256) {
        return a - b;
    }
    
    function mul(uint256 a, uint256 b) internal pure returns (uint256) {
        return a * b;
    }
    
    function div(uint256 a, uint256 b) internal pure returns (uint256) {
        return a / b;
    }
    
    function mod(uint256 a, uint256 b) internal pure returns (uint256) {
        return a % b;
    }
}
''',

        # Context contract
        "Context.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

abstract contract Context {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
    
    function _msgData() internal view virtual returns (bytes calldata) {
        return msg.data;
    }
}
''',

        # ReentrancyGuard
        "ReentrancyGuard.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

abstract contract ReentrancyGuard {
    uint256 private constant _NOT_ENTERED = 1;
    uint256 private constant _ENTERED = 2;
    
    uint256 private _status;
    
    constructor() {
        _status = _NOT_ENTERED;
    }
    
    modifier nonReentrant() {
        require(_status != _ENTERED, "ReentrancyGuard: reentrant call");
        _status = _ENTERED;
        _;
        _status = _NOT_ENTERED;
    }
}
''',

        # Address library
        "Address.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

library Address {
    function isContract(address account) internal view returns (bool) {
        return account.code.length > 0;
    }
    
    function sendValue(address payable recipient, uint256 amount) internal {
        require(address(this).balance >= amount, "Address: insufficient balance");
        (bool success, ) = recipient.call{value: amount}("");
        require(success, "Address: unable to send value, recipient may have reverted");
    }
}
''',

        # Pausable contract
        "Pausable.sol": '''
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

import "./Context.sol";

abstract contract Pausable is Context {
    event Paused(address account);
    event Unpaused(address account);
    
    bool private _paused;
    
    constructor() {
        _paused = false;
    }
    
    modifier whenNotPaused() {
        require(!paused(), "Pausable: paused");
        _;
    }
    
    modifier whenPaused() {
        require(paused(), "Pausable: not paused");
        _;
    }
    
    function paused() public view virtual returns (bool) {
        return _paused;
    }
    
    function _pause() internal virtual whenNotPaused {
        _paused = true;
        emit Paused(_msgSender());
    }
    
    function _unpause() internal virtual whenPaused {
        _paused = false;
        emit Unpaused(_msgSender());
    }
}
'''
    }
    
    # Create stubs directory
    stubs_dir = Path("lib/stubs/src")
    stubs_dir.mkdir(parents=True, exist_ok=True)
    
    print("🔧 Creating stub contracts...")
    
    for filename, content in stubs.items():
        stub_path = stubs_dir / filename
        stub_path.write_text(content)
        print(f"   ✅ Created {filename}")
    
    print(f"📁 Created {len(stubs)} stub contracts in {stubs_dir}")
    
    # Update foundry.toml to include stubs
    foundry_config = Path("foundry.toml")
    if foundry_config.exists():
        config_content = foundry_config.read_text()
        
        # Add stubs remapping if not already present
        if "stubs/" not in config_content:
            # Insert stubs remapping
            if 'remappings = [' in config_content:
                config_content = config_content.replace(
                    'remappings = [',
                    'remappings = [\n    # Stub contracts\n    "stubs/=lib/stubs/src/",\n    '
                )
                foundry_config.write_text(config_content)
                print("   ✅ Added stubs remapping to foundry.toml")
    
    return len(stubs)

if __name__ == "__main__":
    count = create_stub_contracts()
    print(f"\n🎯 Created {count} stub contracts to resolve common import failures!")
