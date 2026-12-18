# Lab 03: BGP over WireGuard

Replacing the static routes hidden inside Lab 02's VPN with BGP over two WireGuard tunnels, then breaking the primary tunnel silently and making failover fast.

← [homelab](../) · [Lab 02](../lab-02-aws-vpn/)

> **The build**: every route between the lab and AWS learned over eBGP, wg0 primary and wg1 backup by policy. **Challenge 1** broke it: a silent failure cost **158 s** of traffic with default BGP and **≈ 1 s** with BFD (**0.301 s** detection, measured in a packet capture).

---

## What this lab is

```
 server  AS 65001                                    hub  AS 65002
 FRR 10.6 · RHEL 10                                  FRR 8.4 · Ubuntu 24.04
 advertises 10.0.0.0/24                              advertises 10.1.0.0/16
   wg0 10.99.0.2 ══════ UDP 51820 · primary ═══════► wg0 10.99.0.1
   wg1 10.99.0.6 ══════ UDP 51821 · backup ════════► wg1 10.99.0.5
                 localpref 50 on wg1 (both sides) · BFD 100 ms × 3 on both
```

| Range | Purpose |
|---|---|
| `10.0.0.0/24` | the lab, advertised by `server` |
| `10.1.0.0/16` | the VPC, advertised by `hub` |
| `10.99.0.0/30` | wg0 (`.1` hub, `.2` server) |
| `10.99.0.4/30` | wg1 (`.5` hub, `.6` server) |

---

## Contents

| | What happens | Key lesson |
|---|---|---|
| [**The build**](lab3.md) | Remove WireGuard's routes, run eBGP over wg0, add wg1, find ECMP, set primary/backup with local preference | **"Complete!" isn't proof.** FRR's SELinux module failed mid-install and the daemons run `unconfined_service_t` |
| [**Challenge 1: Failover**](challenge1.md) | Silently drop wg0, measure the outage, add BFD, measure again, prove detection time in Wireshark | **A routing table can be confidently wrong.** For 2.5 minutes BGP routed into a dead tunnel and nothing flagged it |
| **Challenge 2: OSPF vs BGP** *(next)* | Run OSPF across the same tunnels and compare convergence and behavior | |

| | Default BGP | BGP + BFD |
|---|---|---|
| Detects the failure | hold timer, 180 s | BFD, 100 ms × 3 |
| Detection time | ~150 s | **0.301 s** |
| Traffic outage | **158.4 s** | **≈ 1.0 s** |

---

## Design decisions

| Decision | Why |
|---|---|
| **`Table = off` on every tunnel** | `wg-quick` installs no routes, so anything that works is working because of BGP. |
| **eBGP with private ASNs, route-maps on every session** | Two administrative domains; FRR requires policy for eBGP (RFC 8212), and each side may send exactly one prefix. |
| **Local preference 50 on wg1, on both sides** | Turns default ECMP into primary/backup, symmetric in both directions. |
| **Fail the path with nftables, not `ip link down`** | Real failures are silent. A downed interface is noticed instantly and would hide the problem. |
| **Measure from the client, prove with a capture** | The outage users see includes both ends converging. The capture shows exactly when BFD fired. |

---

## Deploying

[`frr-lab.yaml`](frr-lab.yaml) is Lab 02's template plus UDP 51821 from my IP, a `10.99.0.0/29` tunnel range, FRR on the hub, and **AMI pinning**. Create the stack with `HubAmiId` and `AppAmiId` empty. **Before any later update** (like changing `MyIpCidr` when your IP changes), copy the `HubAmiInUse` / `AppAmiInUse` outputs into those parameters, or CloudFormation will pull newer AMIs and replace both instances. That happened once; see Challenge 1.

---

## Skills practiced

- **Routing:** eBGP, prefix-lists, route-maps, local preference, ECMP, route refresh, BGP timers, BFD
- **Measurement and packet analysis:** silent failure injection, timestamped ping analysis, tcpdump, Wireshark BFD dissection
- **Linux:** FRRouting, WireGuard without route installation, kernel nexthop groups, firewalld, SELinux contexts
- **AWS:** CloudFormation update behavior and instance replacement, SSM Session Manager, budgets

---

## Status

- [x] Static routes removed; eBGP over two tunnels, primary/backup by policy
- [x] Default-timer failover measured (158.4 s)
- [x] BFD failover measured (≈ 1.0 s outage, 0.301 s detection), proven in a capture
- [x] Template fixed so stack updates can't replace instances
- [ ] OSPF over the same tunnels
- [ ] FRR SELinux confinement (open; see the build)
- [ ] FRR's BGP/BFD events in the central log (open; see Challenge 1)

---

## Files

```
lab-03-bgp/
├── README.md       ← you are here
├── lab3.md         the build
├── challenge1.md   failover: hold timers vs BFD
├── frr-lab.yaml    CloudFormation template
└── screenshots/    build (00a–06d)
    └── challenge1/ failover
```
