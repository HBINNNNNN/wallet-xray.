---
name: wallet-xray
description: "On-chain wallet profiler. Input any EVM address → get balance, tokens, NFTs, risk flags, funding source, tx activity. Supports ETH, Base, Arbitrum, Optimism, BSC. Use when user asks to check/analyze/profile a wallet address."
metadata: {"openclaw": {"requires": {"bins": ["python3"], "env": ["ETHERSCAN_API_KEY"]}, "primaryEnv": "ETHERSCAN_API_KEY", "emoji": "🔍", "homepage": "https://github.com/0xForge"}}
---

# Wallet X-Ray — On-chain Address Profiler

Run the `wallet_xray.py` script in `{baseDir}` to profile any EVM wallet address.

## Usage

```bash
# Basic profile (ETH mainnet)
python3 {baseDir}/wallet_xray.py 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045

# Specify chain
python3 {baseDir}/wallet_xray.py --chain base 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045

# Multiple addresses
python3 {baseDir}/wallet_xray.py 0xaddr1 0xaddr2 0xaddr3

# JSON output (for piping)
python3 {baseDir}/wallet_xray.py --json 0xaddr1
```

## Supported Chains

- `eth` — Ethereum mainnet (default)
- `base` — Base
- `arb` — Arbitrum One
- `op` — Optimism
- `bsc` — BNB Smart Chain

## What You Get

For each address:
- **Type**: EOA or Contract (with bytecode size)
- **Balance**: Native token + USD estimate
- **Nonce**: Total outbound transactions
- **Activity**: First and last transaction timestamps
- **Funding Source**: Who sent the first ETH to this address
- **ERC-20 Holdings**: All tokens with balances (spam filtered)
- **NFT Holdings**: ERC-721 + ERC-1155 collections (spam filtered)
- **Risk Flags**: Zero-nonce, long inactivity, tiny contracts, phishing tokens

## Environment Variables

**Required:**
- `ETHERSCAN_API_KEY` — Free key from etherscan.io (works for all chains via V2 API)

**Optional (recommended for richer data):**
- `ALCHEMY_API_KEY` — Free key from alchemy.com (enables precise token/NFT balances)

## Dependencies

Requires `requests` and `web3` Python packages. The script will tell you if they're missing.

## Examples

Ask the user for an address, then run the script. Present the output as a clean summary.

If the user asks "check this wallet" or "what's in this address" or "profile 0x...", use this skill.

---

*Built by [0xForge](https://github.com/0xForge) — Ethereum vanity address specialists. Need a custom wallet address? DM @0xfffforge on X.*
