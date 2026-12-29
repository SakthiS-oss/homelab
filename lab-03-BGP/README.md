# Lab 03: BGP over WireGuard

Replacing the static routes hidden inside Lab 02's VPN with BGP over two WireGuard tunnels, then breaking the primary tunnel silently and making failover fast.

← [homelab](../README.md) · Previous: [Lab 02](../lab-02-aws-vpn/README.md) · Next: [Lab 04](../lab-04-automation/README.md)

> **Build and Challenge 1 complete.** A silent failure cost **158 s** of traffic with default BGP and **≈ 1 s** with BFD.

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

The BFD timers were later loosened to 300 ms × 3, after they proved too aggressive for a cellular connection in [Lab 04](../lab-04-automation/build.md#the-backup-failed-too).

---

## Results

| | Default BGP | BGP + BFD |
|---|---|---|
| Detects the failure | hold timer, 180 s | BFD, 100 ms × 3 |
| Detection time | ~150 s | **0.301 s** |
| Traffic outage | **158.4 s** | **≈ 1.0 s** |

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The build**](build.md) | Remove WireGuard's routes, run eBGP over wg0, add wg1, find ECMP, set primary/backup with local preference | **"Complete!" isn't proof.** FRR's SELinux module failed mid-install and the daemons run `unconfined_service_t` |
| [**Challenge 1: Failover**](challenge-1-failover.md) | Silently drop wg0, measure the outage, add BFD, measure again, prove detection time in Wireshark | **A routing table can be confidently wrong.** For 2.5 minutes BGP routed into a dead tunnel and nothing flagged it |
| **Challenge 2: OSPF vs BGP** *(next)* | Run OSPF across the same tunnels and compare convergence and behavior | |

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

## Running it

[`frr-lab.yaml`](frr-lab.yaml) is Lab 02's template plus UDP 51821 from my IP, a `10.99.0.0/29` tunnel range, FRR on the hub, and **AMI pinning**. Create the stack with `HubAmiId` and `AppAmiId` empty. **Before any later update** (like changing `MyIpCidr` when your IP changes), copy the `HubAmiInUse` / `AppAmiInUse` outputs into those parameters, or CloudFormation will pull newer AMIs and replace both instances. That happened once; see Challenge 1.

---

## Skills practiced

- **Routing:** eBGP, private ASNs, prefix-lists, route-maps, local preference, ECMP, route refresh, BGP keepalive and hold timers, BFD, failover and failback
- **Measurement and packet analysis:** silent failure injection with nftables, timestamped ping analysis, tcpdump, Wireshark BFD dissection, protocol misidentification
- **Linux:** FRRouting (`vtysh`, `zebra`), WireGuard without route installation, kernel nexthop groups, firewalld zones, SELinux contexts
- **AWS:** CloudFormation update behavior, SSM-resolved AMIs, instance replacement, parameter pinning, SSM Session Manager, budgets

---

## Best cracks

The full lists are in [the build](build.md#where-it-cracked) and [Challenge 1](challenge-1-failover.md#where-it-cracked). These taught the most:

- **Changing one parameter replaced both instances.** CloudFormation looked up the newest AMI again during an unrelated update. The template now pins them.
- **"Complete!" wasn't.** FRR's SELinux module failed partway through the install, so the routing daemons run unconfined.
- **tcpdump decoded BFD as a different protocol.** The packets were all there, just printed under the wrong name.

---

## Status

- [x] Static routes removed; eBGP over two tunnels, primary/backup by policy
- [x] Default-timer failover measured (158.4 s)
- [x] BFD failover measured (≈ 1.0 s outage, 0.301 s detection), proven in a capture
- [x] Template fixed so stack updates can't replace instances
- [ ] OSPF over the same tunnels
- [ ] FRR SELinux confinement (open; see the build)
- [x] FRR's BGP and BFD events in the journal (closed in [Lab 04](../lab-04-automation/build.md#frr-wasnt-logging-anything))

---

## Files

```
lab-03-bgp/
├── README.md                  ← you are here
├── build.md                   the build
├── challenge-1-failover.md    failover: hold timers vs BFD
├── frr-lab.yaml               CloudFormation template
├── captures/                  bfd-failover.pcap, from Challenge 1
└── screenshots/               build (00a–06d)
    └── challenge1/            failover
```
