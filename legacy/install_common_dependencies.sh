#!/bin/bash
# Comprehensive dependency installer for common DeFi/Solidity libraries

echo "🔧 Installing common Solidity dependencies..."

# Core OpenZeppelin (already installed, but ensure latest)
echo "📦 Installing OpenZeppelin contracts..."
forge install openzeppelin/openzeppelin-contracts --no-commit

# Uniswap dependencies
echo "📦 Installing Uniswap V2/V3..."
forge install uniswap/v2-core --no-commit
forge install uniswap/v2-periphery --no-commit
forge install uniswap/v3-core --no-commit
forge install uniswap/v3-periphery --no-commit

# Aave dependencies (for IAToken interfaces)
echo "📦 Installing Aave protocol..."
forge install aave/aave-v3-core --no-commit

# Chainlink (for price feeds)
echo "📦 Installing Chainlink..."
forge install smartcontractkit/chainlink-brownie-contracts --no-commit

# Compound protocol
echo "📦 Installing Compound..."
forge install compound-finance/compound-protocol --no-commit

# Solmate (gas-optimized contracts)
echo "📦 Installing Solmate..."
forge install transmissions11/solmate --no-commit

# Forge Standard Library
echo "📦 Installing Forge Std..."
forge install foundry-rs/forge-std --no-commit

# ERC4626 (vault standard)
echo "📦 Installing ERC4626..."
forge install solmate/src/mixins/ERC4626 --no-commit

echo "✅ All dependencies installed!"
echo "🔄 Updating remappings..."

# Update foundry.toml with comprehensive remappings
cat > foundry.toml << 'EOF'
[profile.default]
src = "src"
out = "out"
libs = ["lib"]
remappings = [
    # OpenZeppelin
    "@openzeppelin/=lib/openzeppelin-contracts/",
    "oz/=lib/openzeppelin-contracts/contracts/",
    "openzeppelin-contracts/=lib/openzeppelin-contracts/",
    "@oz/=lib/openzeppelin-contracts/contracts/",
    
    # Uniswap
    "@uniswap/v2-core/=lib/v2-core/",
    "@uniswap/v2-periphery/=lib/v2-periphery/",
    "@uniswap/v3-core/=lib/v3-core/",
    "@uniswap/v3-periphery/=lib/v3-periphery/",
    "uniswap/=lib/v2-core/contracts/",
    
    # Aave
    "@aave/=lib/aave-v3-core/",
    "aave/=lib/aave-v3-core/contracts/",
    
    # Chainlink
    "@chainlink/=lib/chainlink-brownie-contracts/",
    "chainlink/=lib/chainlink-brownie-contracts/contracts/",
    
    # Compound
    "@compound/=lib/compound-protocol/",
    "compound/=lib/compound-protocol/contracts/",
    
    # Solmate
    "solmate/=lib/solmate/src/",
    "@solmate/=lib/solmate/src/",
    
    # Forge Std
    "forge-std/=lib/forge-std/src/",
    "@forge-std/=lib/forge-std/src/",
    
    # Common patterns
    "src/=src/",
    "./=src/"
]

# See more config options https://github.com/foundry-rs/foundry/blob/master/crates/config/README.md#all-options
EOF

echo "✅ Updated foundry.toml with comprehensive remappings"
echo "🎯 Ready for improved deployment success rates!"
