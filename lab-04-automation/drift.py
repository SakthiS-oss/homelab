#!/usr/bin/env python3
"""Compare live FRR and WireGuard state to an intended design and report drift.

  sudo python3 drift.py                       check the live network
  python3 drift.py --from captures/baseline   check a saved capture

Exit codes: 0 = matches the design, 1 = drift, 2 = could not check.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import yaml

# Saved file name -> command that produces the same data live.
SOURCES = {
    "bgp-summary.json": ["vtysh", "-c", "show bgp summary json"],
    "bgp-routes.json": ["vtysh", "-c", "show ip bgp json"],
    "bfd-peers.json": ["vtysh", "-c", "show bfd peers json"],
    "wg-handshakes.txt": ["wg", "show", "all", "latest-handshakes"],
    "wg-allowed-ips.txt": ["wg", "show", "all", "allowed-ips"],
}


# ---------- Collect ----------

def collect(folder=None):
    """Return {file name: parsed data}, from a saved folder or the live system."""
    state = {}
    for name, command in SOURCES.items():
        if folder:
            text = (Path(folder) / name).read_text()
        else:
            text = subprocess.run(command, capture_output=True, text=True,
                                  check=True, timeout=10).stdout
        if name.endswith(".json"):
            state[name] = json.loads(text)
        else:
            state[name] = [line.split() for line in text.splitlines() if line.strip()]
    return state


# ---------- Compare: each check returns a list of drift messages ----------

def compare(label, want, got):
    return [] if want == got else [f"{label}: expected {want}, got {got}"]


def check_wireguard(design, state, now=None):
    drift = []
    handshakes = {(row[0], row[1]): int(row[2]) for row in state["wg-handshakes.txt"]}
    allowed = {(row[0], row[1]): row[2:] for row in state["wg-allowed-ips.txt"]}
    expected = {(name, t["peer_key"]) for name, t in design["tunnels"].items()}

    for name, tunnel in design["tunnels"].items():
        peer = (name, tunnel["peer_key"])
        if peer not in handshakes:
            drift.append(f"WireGuard {name}: expected peer is missing")
            continue
        last = handshakes[peer]
        if last == 0:
            drift.append(f"WireGuard {name}: no handshake since the tunnel came up")
        elif now is not None and now - last > design["max_handshake_age"]:
            drift.append(f"WireGuard {name}: last handshake was {int(now - last)}s ago")
        drift += compare(f"WireGuard {name} allowed IPs",
                         sorted(tunnel["allowed_ips"]), sorted(allowed.get(peer, [])))
    for name, key in sorted(set(handshakes) - expected):
        drift.append(f"WireGuard {name}: unexpected peer {key}")
    return drift


def check_bgp(design, state, now=None):
    summary = state["bgp-summary.json"].get("ipv4Unicast", {})
    live = summary.get("peers", {})
    drift = compare("BGP local AS", design["local_as"], summary.get("as"))
    for ip, want in design["neighbors"].items():
        got = live.get(ip)
        if got is None:
            drift.append(f"BGP {ip}: neighbor is missing")
            continue
        drift += compare(f"BGP {ip} remote AS", want["remote_as"], got.get("remoteAs"))
        # Use "state". "peerState" says OK even when the session is down.
        if got.get("state") != "Established":
            drift.append(f"BGP {ip}: expected Established, got {got.get('state')}")
        else:
            drift += compare(f"BGP {ip} prefixes received",
                             want["prefixes_received"], got.get("pfxRcd"))
            # Catch a session that dropped and came back between two checks.
            uptime = got.get("peerUptimeMsec", 0) // 1000
            if now is not None and uptime < design["min_session_uptime"]:
                drift.append(f"BGP {ip}: session restarted {uptime}s ago")
    for ip in sorted(set(live) - set(design["neighbors"])):
        drift.append(f"BGP {ip}: unexpected neighbor")
    return drift


def check_bfd(neighbors, state):
    drift = []
    live = {peer["peer"]: peer for peer in state["bfd-peers.json"]}
    for ip, neighbor in neighbors.items():
        got = live.get(ip)
        if got is None:
            drift.append(f"BFD {ip}: session is missing")
            continue
        drift += compare(f"BFD {ip} status", "up", got.get("status"))
        if got.get("status") != "up":
            continue  # FRR leaves out details such as the interface while down
        for field, want in neighbor["bfd"].items():
            drift += compare(f"BFD {ip} {field}", want, got.get(field))
    return drift


def check_routes(routes, state):
    drift = []
    table = state["bgp-routes.json"]
    live = table.get("routes", {})
    for prefix, want in routes.items():
        if prefix not in live:
            drift.append(f"Route {prefix}: missing")
            continue
        paths, best = {}, None
        for path in live[prefix]:
            hop = path["nexthops"][0]["ip"]
            # FRR leaves locPrf out when a path uses the default.
            paths[hop] = path.get("locPrf", table["defaultLocPrf"])
            if path.get("bestpath"):
                best = hop
        drift += compare(f"Route {prefix} best path", want["best"], best)
        for hop, pref in want["paths"].items():
            if hop not in paths:
                drift.append(f"Route {prefix}: path via {hop} is missing")
            else:
                drift += compare(f"Route {prefix} local preference via {hop}",
                                 pref, paths[hop])
        for hop in sorted(set(paths) - set(want["paths"])):
            drift.append(f"Route {prefix}: unexpected path via {hop}")
    for prefix in sorted(set(live) - set(routes)):
        drift.append(f"Route {prefix}: unexpected prefix")
    return drift


# ---------- Report ----------

def main():
    parser = argparse.ArgumentParser(description="Check the network against its design.")
    parser.add_argument("--design", default=Path(__file__).with_name("intended.yaml"))
    parser.add_argument("--from", dest="folder", help="read a saved capture instead")
    args = parser.parse_args()

    try:
        design = yaml.safe_load(Path(args.design).read_text())
        state = collect(args.folder)
        # A saved capture is always old, so handshake age only makes sense live.
        now = None if args.folder else time.time()
        drift = (check_wireguard(design["wireguard"], state, now)
                 + check_bgp(design, state, now)
                 + check_bfd(design["neighbors"], state)
                 + check_routes(design["routes"], state))
    except subprocess.CalledProcessError as error:
        print(f"COULD NOT CHECK: {' '.join(error.cmd)}: {error.stderr.strip()}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"COULD NOT CHECK: {type(error).__name__}: {error}", file=sys.stderr)
        return 2

    if not drift:
        print("OK: the network matches the design")
        return 0
    print(f"DRIFT: {len(drift)} difference(s)")
    for message in drift:
        print(f"  - {message}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
