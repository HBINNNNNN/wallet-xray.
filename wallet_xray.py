#!/usr/bin/env python3
"""
wallet_xray.py — On-chain wallet profiler for OpenClaw
Supports: ETH / Base / ARB / OP / BSC
Requires: ETHERSCAN_API_KEY env var (free key works)
Optional: ALCHEMY_API_KEY for richer token/NFT data

Free: single address, ETH only, top 5 tokens, no NFTs
Pro:  multi-chain, batch, full tokens, NFTs, JSON export, risk flags
      Activate: send 20 USDT/USDC on any EVM chain to payment address

Usage:
  python wallet_xray.py 0xAddress
  python wallet_xray.py --chain base 0xAddress          [PRO]
  python wallet_xray.py --json 0xAddr1 0xAddr2          [PRO]
  python wallet_xray.py --activate 0xYourWalletAddress
"""

import os, sys, json, time, argparse, hashlib
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: missing 'requests'. Run: pip install requests")
    sys.exit(1)

try:
    from web3 import Web3
    from web3.middleware import ExtraDataToPOAMiddleware
except ImportError:
    print("ERROR: missing 'web3'. Run: pip install web3")
    sys.exit(1)

# ── ENV ──────────────────────────────────────────
def load_env():
    for p in [Path(__file__).parent / ".env", Path.home() / ".env"]:
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

load_env()

# Support both ETHERSCAN_API_KEY and ETHERSCAN_KEY_1 naming
ETHERSCAN_KEY = os.environ.get("ETHERSCAN_API_KEY", "") or os.environ.get("ETHERSCAN_KEY_1", "")
ALCHEMY_KEY = os.environ.get("ALCHEMY_API_KEY", "")

if not ETHERSCAN_KEY:
    print("ERROR: ETHERSCAN_API_KEY not set. Get a free key at https://etherscan.io/apis")
    sys.exit(1)

# ── CHAIN CONFIG ─────────────────────────────────
V2 = "https://api.etherscan.io/v2/api"
CHAINS = {
    "eth":  {"name": "Ethereum",  "alchemy": "eth-mainnet",  "scan": "https://api.etherscan.io/api",  "chain_id": 1,     "v2": False, "native": "ETH"},
    "base": {"name": "Base",      "alchemy": "base-mainnet", "scan": V2, "chain_id": 8453,  "v2": True,  "native": "ETH"},
    "arb":  {"name": "Arbitrum",  "alchemy": "arb-mainnet",  "scan": V2, "chain_id": 42161, "v2": True,  "native": "ETH"},
    "op":   {"name": "Optimism",  "alchemy": "opt-mainnet",  "scan": V2, "chain_id": 10,    "v2": True,  "native": "ETH"},
    "bsc":  {"name": "BSC",       "alchemy": None,           "scan": V2, "chain_id": 56,    "v2": True,  "native": "BNB", "rpc": "https://bsc-dataseed.binance.org"},
}

def setup_chain(chain):
    cfg = CHAINS[chain]
    if cfg.get("alchemy") and ALCHEMY_KEY:
        rpc = f"https://{cfg['alchemy']}.g.alchemy.com/v2/{ALCHEMY_KEY}"
    elif cfg.get("rpc"):
        rpc = cfg["rpc"]
    else:
        rpc = "https://ethereum-rpc.publicnode.com"
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
    try:
        w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    except Exception:
        pass
    return w3, cfg

# ── ETHERSCAN ────────────────────────────────────
_last_call = [0.0]

def escan(cfg, params, retries=3):
    params["apikey"] = ETHERSCAN_KEY
    if cfg["v2"]:
        params["chainid"] = cfg["chain_id"]
    for attempt in range(retries):
        elapsed = time.time() - _last_call[0]
        if elapsed < 0.22:
            time.sleep(0.22 - elapsed)
        _last_call[0] = time.time()
        try:
            r = requests.get(cfg["scan"], params=params, timeout=30)
            data = r.json()
            if data.get("status") == "1" or data.get("result") is not None:
                return data
            if "rate limit" in str(data.get("result", "")).lower() and attempt < retries - 1:
                time.sleep(1)
                continue
            return data
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(1)
            else:
                return {"status": "0", "result": str(e)}
    return {"status": "0", "result": "max retries"}

def get_txs(cfg, addr, action="txlist", sort="asc", limit=20):
    return escan(cfg, {
        "module": "account", "action": action,
        "address": addr, "startblock": 0, "endblock": 99999999,
        "sort": sort, "page": 1, "offset": min(limit, 10000)
    }).get("result", [])

def get_token_balance(cfg, addr, contract):
    r = escan(cfg, {"module": "account", "action": "tokenbalance", "address": addr, "contractaddress": contract, "tag": "latest"})
    return int(r.get("result", "0") or "0")

# ── ALCHEMY ──────────────────────────────────────
def alchemy_url(cfg):
    if not ALCHEMY_KEY or not cfg.get("alchemy"):
        return None
    return f"https://{cfg['alchemy']}.g.alchemy.com/v2/{ALCHEMY_KEY}"

def alchemy_rpc(cfg, method, params):
    url = alchemy_url(cfg)
    if not url:
        return None
    try:
        r = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=30)
        return r.json().get("result")
    except Exception:
        return None

def alchemy_tokens(cfg, addr):
    result = alchemy_rpc(cfg, "alchemy_getTokenBalances", [addr, "erc20"])
    if not result or "tokenBalances" not in result:
        return []
    out = []
    for tb in result["tokenBalances"]:
        raw = tb.get("tokenBalance", "0x0")
        if raw in ("0x0", "0x") or int(raw, 16) == 0:
            continue
        out.append({"contract": tb["contractAddress"], "raw": int(raw, 16)})
    return out

def alchemy_token_meta(cfg, contract):
    r = alchemy_rpc(cfg, "alchemy_getTokenMetadata", [contract])
    if not r:
        return {"symbol": "?", "decimals": 18, "name": "?"}
    return {"symbol": r.get("symbol") or "?", "decimals": r.get("decimals") or 18, "name": r.get("name") or "?"}

def alchemy_nfts(cfg, addr):
    url = alchemy_url(cfg)
    if not url:
        return []
    all_nfts = []
    page_key = None
    for _ in range(5):
        params = {"owner": addr, "withMetadata": "true", "pageSize": "100"}
        if page_key:
            params["pageKey"] = page_key
        try:
            r = requests.get(f"{url}/getNFTsForOwner", params=params, timeout=30)
            data = r.json()
            nfts = data.get("ownedNfts", [])
            all_nfts.extend(nfts)
            page_key = data.get("pageKey")
            if not page_key:
                break
        except Exception:
            break
    return all_nfts

# ── ETH PRICE ────────────────────────────────────
_price_cache = {"p": 0, "t": 0}

def eth_price():
    if time.time() - _price_cache["t"] < 300:
        return _price_cache["p"]
    try:
        r = requests.get("https://api.etherscan.io/api",
                         params={"module": "stats", "action": "ethprice", "apikey": ETHERSCAN_KEY}, timeout=10)
        p = float(r.json()["result"]["ethusd"])
        _price_cache["p"] = p
        _price_cache["t"] = time.time()
        return p
    except Exception:
        return 2500.0

# ── UTILS ────────────────────────────────────────
def short(addr):
    return f"{addr[:6]}...{addr[-4:]}" if addr else "null"

def wei_eth(w):
    try:
        return int(w) / 1e18
    except Exception:
        return 0.0

def ts_str(ts):
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(ts)

def ts_ago(ts):
    try:
        dt = datetime.now(tz=timezone.utc) - datetime.fromtimestamp(int(ts), tz=timezone.utc)
        if dt.days > 365:
            return f"{dt.days // 365}y {(dt.days % 365) // 30}m ago"
        if dt.days > 30:
            return f"{dt.days // 30}m {dt.days % 30}d ago"
        if dt.days > 0:
            return f"{dt.days}d ago"
        if dt.seconds > 3600:
            return f"{dt.seconds // 3600}h ago"
        return f"{dt.seconds // 60}min ago"
    except Exception:
        return "?"

SPAM_WORDS = {"phish", "fake", "airdrop", "visit", "claim", "http", ".com", ".io", ".xyz", "reward", "voucher"}

def is_spam_token(sym, name):
    sl = sym.lower()
    nl = name.lower()
    return any(w in sl or w in nl for w in SPAM_WORDS)

# ── PRO LICENSE ──────────────────────────────────
SELLER_WALLET = "0xaa3bF13aFa6F8C9B2b3dF0C72C4123364C3b4f83"   # 收款地址 (Base)
PRO_PRICE = 20     # 20 USDT/USDC
PRO_FILE = Path.home() / ".wallet_xray_pro"

# USDT/USDC contract addresses per chain
STABLECOINS = {
    1:     [  # ETH
        "0xdAC17F958D2ee523a2206206994597C13D831ec7",  # USDT
        "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",  # USDC
    ],
    8453:  [  # Base
        "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",  # USDC (native)
        "0xfde4C96c8593536E31F229EA8f37b2ADa2699bb2",  # USDT
    ],
    42161: [  # Arbitrum
        "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",  # USDT
        "0xaf88d065e77c8cC2239327C5EDb3A432268e5831",  # USDC (native)
    ],
    10:    [  # Optimism
        "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",  # USDT
        "0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85",  # USDC (native)
    ],
    56:    [  # BSC
        "0x55d398326f99059fF775485246999027B3197955",  # USDT (BSC-USD)
        "0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d",  # USDC
    ],
}

def is_pro():
    """Check if Pro license is valid."""
    if not PRO_FILE.exists():
        return False
    try:
        data = json.loads(PRO_FILE.read_text(encoding="utf-8"))
        return data.get("active") is True and data.get("wallet", "").startswith("0x")
    except Exception:
        return False

def _verify_payment(user_addr):
    """Scan all supported chains for USDT/USDC payment from user to seller."""
    user_lower = user_addr.lower()
    seller_lower = SELLER_WALLET.lower()

    for chain_key, cfg in CHAINS.items():
        chain_id = cfg["chain_id"]
        stables = STABLECOINS.get(chain_id, [])
        if not stables:
            continue
        # Query tokentx on this chain
        tok_txs = get_txs(cfg, SELLER_WALLET, action="tokentx", sort="desc", limit=500)
        if not isinstance(tok_txs, list):
            continue
        for tx in tok_txs:
            if tx.get("from", "").lower() != user_lower:
                continue
            if tx.get("to", "").lower() != seller_lower:
                continue
            contract = tx.get("contractAddress", "").lower()
            if contract not in [s.lower() for s in stables]:
                continue
            decimals = int(tx.get("tokenDecimal", "6") or "6")
            value = int(tx.get("value", "0")) / (10 ** decimals)
            if value >= PRO_PRICE:
                return {
                    "chain": cfg["name"],
                    "tx_hash": tx.get("hash", ""),
                    "amount": value,
                    "token": tx.get("tokenSymbol", "?"),
                    "timestamp": ts_str(tx.get("timeStamp", "")),
                }
    return None

def activate_pro(user_addr):
    """Verify payment and write license file."""
    user_addr = Web3.to_checksum_address(user_addr)
    print(f"\n  Verifying payment from {short(user_addr)} to {short(SELLER_WALLET)}...")
    print(f"  Scanning {len(CHAINS)} chains for {PRO_PRICE}+ USDT/USDC transfer...")
    print()

    found = _verify_payment(user_addr)
    if not found:
        print(f"  PAYMENT NOT FOUND.")
        print(f"  To activate Pro, send {PRO_PRICE} USDT or USDC to:")
        print(f"    {SELLER_WALLET}")
        print(f"  On any supported chain: ETH / Base / ARB / OP / BSC")
        print(f"  Then re-run: python wallet_xray.py --activate {user_addr}")
        return False

    # Write license
    license_data = {
        "active": True,
        "wallet": user_addr,
        "payment_chain": found["chain"],
        "payment_tx": found["tx_hash"],
        "payment_amount": found["amount"],
        "payment_token": found["token"],
        "activated_at": datetime.now(tz=timezone.utc).isoformat(),
        "sig": hashlib.sha256(f"{user_addr}:{found['tx_hash']}:0xForge".encode()).hexdigest()[:16],
    }
    PRO_FILE.write_text(json.dumps(license_data, indent=2), encoding="utf-8")

    print(f"  PRO ACTIVATED!")
    print(f"  Payment: {found['amount']} {found['token']} on {found['chain']}")
    print(f"  TX: {found['tx_hash']}")
    print(f"  License saved to: {PRO_FILE}")
    print(f"\n  You now have access to all chains, batch mode, full tokens, NFTs, and JSON export.")
    return True

def pro_gate(feature_name):
    """Print upgrade message for gated features."""
    print(f"\n  [{feature_name}] requires Pro license.")
    print(f"  Send {PRO_PRICE} USDT/USDC to {SELLER_WALLET} on any EVM chain,")
    print(f"  then run: python wallet_xray.py --activate 0xYourWallet")
    print()

# ── PROFILE ──────────────────────────────────────
def profile(addr, chain, as_json=False, pro=False):
    w3, cfg = setup_chain(chain)
    addr = Web3.to_checksum_address(addr)
    native = cfg["native"]
    chain_name = cfg["name"]

    # basics
    balance = w3.eth.get_balance(addr) / 1e18
    nonce = w3.eth.get_transaction_count(addr)
    code = w3.eth.get_code(addr)
    is_ctr = len(code) > 0
    price = eth_price()

    # tx timestamps
    first_txs = get_txs(cfg, addr, sort="asc", limit=1)
    last_txs = get_txs(cfg, addr, sort="desc", limit=1)
    first_ts = first_txs[0].get("timeStamp", "") if isinstance(first_txs, list) and first_txs else ""
    last_ts = last_txs[0].get("timeStamp", "") if isinstance(last_txs, list) and last_txs else ""

    # funding source
    funded_by = None
    funded_val = 0
    normal_in = get_txs(cfg, addr, sort="asc", limit=20)
    if isinstance(normal_in, list):
        for tx in normal_in:
            if tx.get("to", "").lower() == addr.lower() and int(tx.get("value", "0")) > 0:
                funded_by = tx["from"]
                funded_val = wei_eth(tx["value"])
                break
    if not funded_by:
        internals = get_txs(cfg, addr, action="txlistinternal", sort="asc", limit=10)
        if isinstance(internals, list):
            for tx in internals:
                if tx.get("to", "").lower() == addr.lower() and int(tx.get("value", "0")) > 0:
                    funded_by = tx["from"]
                    funded_val = wei_eth(tx["value"])
                    break

    # ERC-20 tokens
    tokens = []
    spam_count = 0
    if ALCHEMY_KEY and cfg.get("alchemy"):
        raw_bals = alchemy_tokens(cfg, addr)
        for tb in raw_bals:
            meta = alchemy_token_meta(cfg, tb["contract"])
            if is_spam_token(meta["symbol"], meta["name"]):
                spam_count += 1
                continue
            human = tb["raw"] / (10 ** meta["decimals"])
            if human < 0.0001:
                continue
            tokens.append({"symbol": meta["symbol"], "name": meta["name"], "balance": human, "contract": tb["contract"]})
    else:
        # fallback: etherscan tokentx
        tok_txs = get_txs(cfg, addr, action="tokentx", sort="desc", limit=500)
        seen = {}
        if isinstance(tok_txs, list):
            for tx in tok_txs:
                ca = tx.get("contractAddress", "").lower()
                if ca and ca not in seen:
                    seen[ca] = {"symbol": tx.get("tokenSymbol", "?"), "decimals": int(tx.get("tokenDecimal", "18") or "18"), "name": tx.get("tokenName", "")}
        for ca, info in seen.items():
            if is_spam_token(info["symbol"], info["name"]):
                spam_count += 1
                continue
            raw = get_token_balance(cfg, addr, ca)
            if raw > 0:
                human = raw / (10 ** info["decimals"])
                if human >= 0.0001:
                    tokens.append({"symbol": info["symbol"], "name": info["name"], "balance": human, "contract": ca})

    tokens.sort(key=lambda x: x["balance"], reverse=True)

    # Free tier: cap at 5 tokens
    token_cap = None
    if not pro and len(tokens) > 5:
        token_cap = len(tokens)
        tokens = tokens[:5]

    # NFTs (Pro only)
    nft_count = 0
    nft_collections = []
    if pro and ALCHEMY_KEY and cfg.get("alchemy"):
        nfts = alchemy_nfts(cfg, addr)
        coll_map = {}
        for nft in nfts:
            if nft.get("spamInfo", {}).get("isSpam"):
                continue
            cm = nft.get("contract", {})
            ca = cm.get("address", "").lower()
            cname = cm.get("name") or nft.get("title") or "?"
            coll_map.setdefault(ca, {"name": cname, "count": 0})
            qty = int(nft.get("balance", "1") or "1")
            coll_map[ca]["count"] += qty
            nft_count += qty
        nft_collections = sorted(coll_map.values(), key=lambda x: x["count"], reverse=True)

    # risk flags
    flags = []
    if not is_ctr and nonce == 0:
        flags.append("ZERO_NONCE: never sent a transaction")
    if last_ts:
        days = (datetime.now(tz=timezone.utc) - datetime.fromtimestamp(int(last_ts), tz=timezone.utc)).days
        if days > 180:
            flags.append(f"INACTIVE: {days} days since last tx")
    if is_ctr and len(code) < 200:
        flags.append(f"TINY_CONTRACT: {len(code)} bytes (possible proxy)")
    if spam_count > 0:
        flags.append(f"SPAM_TOKENS: received {spam_count} phishing/spam tokens")

    result = {
        "chain": chain_name,
        "address": addr,
        "type": "Contract" if is_ctr else "EOA",
        "code_size": len(code) if is_ctr else 0,
        "balance": round(balance, 6),
        "balance_usd": round(balance * price, 2),
        "native": native,
        "nonce": nonce,
        "first_active": ts_str(first_ts) if first_ts else None,
        "last_active": ts_str(last_ts) if last_ts else None,
        "last_active_ago": ts_ago(last_ts) if last_ts else None,
        "funded_by": funded_by,
        "funded_amount": round(funded_val, 6) if funded_by else None,
        "erc20_tokens": len(tokens),
        "top_tokens": [{"symbol": t["symbol"], "balance": round(t["balance"], 4)} for t in tokens[:10]],
        "nft_count": nft_count,
        "nft_collections": [{"name": c["name"], "count": c["count"]} for c in nft_collections[:10]],
        "risk_flags": flags if flags else ["NONE"],
        "data_source": "Alchemy+Etherscan" if ALCHEMY_KEY and cfg.get("alchemy") else "Etherscan",
    }

    if as_json:
        return result

    # pretty print
    print(f"\n{'=' * 60}")
    print(f"  WALLET X-RAY — {chain_name}")
    print(f"{'=' * 60}")
    print(f"  Address : {addr}")
    print(f"  Type    : {'Contract (' + str(len(code)) + ' bytes)' if is_ctr else 'EOA'}")
    print(f"  Balance : {balance:.6f} {native} (${balance * price:,.2f})")
    print(f"  Nonce   : {nonce}")
    if first_ts:
        print(f"  First TX: {ts_str(first_ts)} ({ts_ago(first_ts)})")
    if last_ts:
        print(f"  Last TX : {ts_str(last_ts)} ({ts_ago(last_ts)})")
    if funded_by:
        print(f"  Funded  : {short(funded_by)} sent {funded_val:.4f} {native}")

    if tokens:
        print(f"\n  --- ERC-20 Tokens ({len(tokens)}{' of ' + str(token_cap) if token_cap else ''} total) ---")
        for t in tokens[:15]:
            bal = f"{t['balance']:,.4f}" if t['balance'] < 1e6 else f"{t['balance']:,.0f}"
            print(f"    {t['symbol']:>12} : {bal:>20}  {t['name'][:30]}")
        if token_cap:
            print(f"    ... {token_cap - 5} more tokens hidden (Pro unlocks all)")

    if nft_collections:
        print(f"\n  --- NFTs ({nft_count} total) ---")
        for c in nft_collections[:10]:
            print(f"    {c['name'][:30]:>30} : {c['count']}x")
    elif not pro:
        print(f"\n  --- NFTs (Pro only) ---")

    print(f"\n  --- Risk Flags ---")
    for f in flags if flags else ["NONE — no obvious red flags"]:
        marker = "!!" if f != "NONE" and "NONE" not in f else "OK"
        print(f"    [{marker}] {f}")

    print(f"\n  Data: {result['data_source']}")
    if not pro:
        print(f"  FREE tier — Upgrade for multi-chain, batch, NFTs, full tokens, JSON")
        print(f"  Send {PRO_PRICE} USDT/USDC to {short(SELLER_WALLET)} → --activate")
    print(f"{'=' * 60}")
    print(f"  wallet-xray by 0xForge | @0xfffforge")
    print()

    return result


# ── MAIN ─────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Wallet X-Ray — On-chain address profiler")
    parser.add_argument("addresses", nargs="*", help="One or more EVM addresses to profile")
    parser.add_argument("--chain", default="eth", choices=list(CHAINS.keys()), help="Target chain (default: eth)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--activate", metavar="WALLET", help="Activate Pro with your wallet address")
    parser.add_argument("--status", action="store_true", help="Show license status")
    args = parser.parse_args()

    # --status: show license info
    if args.status:
        if is_pro():
            data = json.loads(PRO_FILE.read_text(encoding="utf-8"))
            print(f"\n  PRO LICENSE ACTIVE")
            print(f"  Wallet  : {data.get('wallet')}")
            print(f"  Payment : {data.get('payment_amount')} {data.get('payment_token')} on {data.get('payment_chain')}")
            print(f"  TX      : {data.get('payment_tx')}")
            print(f"  Since   : {data.get('activated_at')}")
        else:
            print(f"\n  FREE tier. Send {PRO_PRICE} USDT/USDC to {SELLER_WALLET} to upgrade.")
        return

    # --activate: verify payment and activate
    if args.activate:
        addr = args.activate
        if not addr.startswith("0x") or len(addr) != 42:
            print(f"ERROR: invalid wallet address: {addr}")
            sys.exit(1)
        activate_pro(addr)
        return

    # Need addresses for profiling
    if not args.addresses:
        parser.print_help()
        sys.exit(1)

    pro = is_pro()

    # Free tier restrictions
    if not pro:
        if args.chain != "eth":
            pro_gate("Multi-chain")
            sys.exit(0)
        if len(args.addresses) > 1:
            pro_gate("Batch mode")
            sys.exit(0)
        if args.json:
            pro_gate("JSON export")
            sys.exit(0)

    # Validate addresses
    for addr in args.addresses:
        if not addr.startswith("0x") or len(addr) != 42:
            print(f"ERROR: invalid address format: {addr}")
            sys.exit(1)

    results = []
    for addr in args.addresses:
        try:
            r = profile(addr, args.chain, as_json=args.json, pro=pro)
            results.append(r)
        except Exception as e:
            err = {"address": addr, "error": str(e)}
            if args.json:
                results.append(err)
            else:
                print(f"\nERROR profiling {addr}: {e}")

    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
