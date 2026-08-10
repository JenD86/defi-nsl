#!/bin/bash
# Additional DeFi/Smart Contract Dependencies for Maximum Coverage

echo "🚀 Installing additional libraries for comprehensive DeFi coverage..."

# Curve Finance (major DeFi protocol)
echo "📦 Installing Curve Finance..."
forge install curvefi/curve-contract

# Balancer (AMM protocol)
echo "📦 Installing Balancer..."
forge install balancer-labs/balancer-v2-monorepo

# Yearn Finance (yield farming)
echo "📦 Installing Yearn..."
forge install yearn/yearn-vaults

# MakerDAO (DAI stablecoin system)
echo "📦 Installing MakerDAO..."
forge install makerdao/dss

# SushiSwap (fork of Uniswap)
echo "📦 Installing SushiSwap..."
forge install sushiswap/sushiswap

# 1inch (DEX aggregator)
echo "📦 Installing 1inch..."
forge install 1inch/1inch-contracts

# Gnosis Safe (multisig wallet)
echo "📦 Installing Gnosis Safe..."
forge install safe-global/safe-contracts

# Lido (liquid staking)
echo "📦 Installing Lido..."
forge install lidofinance/lido-dao

# Frax Finance (fractional algorithmic stablecoin)
echo "📦 Installing Frax..."
forge install FraxFinance/frax-solidity

# Synthetix (synthetic assets)
echo "📦 Installing Synthetix..."
forge install Synthetixio/synthetix

# Convex Finance (Curve yield farming)
echo "📦 Installing Convex..."
forge install convex-eth/platform

# Olympus DAO (reserve currency)
echo "📦 Installing Olympus DAO..."
forge install OlympusDAO/olympus-contracts

# Ribbon Finance (options protocol)
echo "📦 Installing Ribbon..."
forge install ribbon-finance/ribbon-v2

# Rari Capital (yield aggregator)
echo "📦 Installing Rari..."
forge install Rari-Capital/rari-capital-contracts

# Alchemix (self-repaying loans)
echo "📦 Installing Alchemix..."
forge install alchemix-finance/alchemix-protocol

echo "✅ Additional DeFi libraries installed!"
echo "🔄 Updating foundry.toml with new remappings..."

# Backup current foundry.toml
cp foundry.toml foundry.toml.backup

# Update foundry.toml with comprehensive remappings
cat > foundry.toml << 'EOF'
[profile.default]
src = "src"
out = "out"
libs = ["lib"]
remappings = [
    # Stub contracts
    "stubs/=lib/stubs/src/",
    
    # tBTC Protocol
    "tbtc/=lib/stubs/src/tbtc/",
    "../interfaces/=lib/stubs/src/tbtc/interfaces/",
    "../system/=lib/stubs/src/tbtc/system/",
    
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
    
    # Curve Finance
    "curve/=lib/curve-contract/contracts/",
    "@curve/=lib/curve-contract/contracts/",
    
    # Balancer
    "balancer/=lib/balancer-v2-monorepo/pkg/",
    "@balancer-labs/=lib/balancer-v2-monorepo/pkg/",
    
    # Yearn
    "yearn/=lib/yearn-vaults/contracts/",
    "@yearn/=lib/yearn-vaults/contracts/",
    
    # MakerDAO
    "dss/=lib/dss/src/",
    "@makerdao/=lib/dss/src/",
    "maker/=lib/dss/src/",
    
    # SushiSwap
    "sushi/=lib/sushiswap/contracts/",
    "@sushiswap/=lib/sushiswap/contracts/",
    
    # 1inch
    "1inch/=lib/1inch-contracts/contracts/",
    "@1inch/=lib/1inch-contracts/contracts/",
    
    # Gnosis Safe
    "gnosis/=lib/safe-contracts/contracts/",
    "@gnosis.pm/=lib/safe-contracts/contracts/",
    "@safe-global/=lib/safe-contracts/contracts/",
    
    # Lido
    "lido/=lib/lido-dao/contracts/",
    "@lido/=lib/lido-dao/contracts/",
    
    # Frax
    "frax/=lib/frax-solidity/src/",
    "@frax/=lib/frax-solidity/src/",
    
    # Synthetix
    "synthetix/=lib/synthetix/contracts/",
    "@synthetix/=lib/synthetix/contracts/",
    
    # Convex
    "convex/=lib/platform/contracts/",
    "@convex/=lib/platform/contracts/",
    
    # Olympus DAO
    "olympus/=lib/olympus-contracts/contracts/",
    "@olympus/=lib/olympus-contracts/contracts/",
    
    # Ribbon
    "ribbon/=lib/ribbon-v2/contracts/",
    "@ribbon/=lib/ribbon-v2/contracts/",
    
    # Rari
    "rari/=lib/rari-capital-contracts/contracts/",
    "@rari/=lib/rari-capital-contracts/contracts/",
    
    # Alchemix
    "alchemix/=lib/alchemix-protocol/contracts/",
    "@alchemix/=lib/alchemix-protocol/contracts/",
    
    # Common patterns
    "src/=src/",
    "./=src/",
    "@/=src/"
]

# See more config options https://github.com/foundry-rs/foundry/blob/master/crates/config/README.md#all-options
EOF

echo "✅ Updated foundry.toml with comprehensive DeFi remappings"
echo "🎯 Ready for maximum DeFi deployment coverage!"
