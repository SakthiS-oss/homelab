# Challenge 1: Failover — hold timers vs BFD

Breaking the primary tunnel from Lab 03 silently, the way real paths fail, and measuring how long traffic is lost: 158 seconds with default BGP, about one second with BFD.

← [Network Labs](../) · [Lab 03](../lab-03-bgp/)

> Done. Failure detection cut from ~150 s (BGP hold timer) to **0.301 s** (BFD, measured in a packet capture). Traffic outage cut from **158.4 s** to **≈ 1.0 s**.

---

## What this lab is

Lab 03 left two WireGuard tunnels between `server` (AS 65001) and the AWS `hub` (AS 65002), with eBGP over both and wg0 preferred by local preference. This lab breaks wg0 by silently dropping its UDP with nftables, while a timestamped ping from `client` to `app` measures the outage.

| | Default BGP | BGP + BFD |
|---|---|---|
| Detects the failure | hold timer, 180 s | BFD, 100 ms × 3 |
| Detection time | ~150 s | **0.301 s** |
| Traffic outage | **158.4 s** | **≈ 1.0 s** |
| Session reset reason | `Hold Timer Expired` | `BFD down initiated` |

---

## Design decisions

| Decision | Why |
|---|---|
| **Fail the path with nftables, not `ip link down`** | A downed interface is noticed instantly by the kernel. Real failures are silent: the interface stays up and packets vanish. |
| **Measure from the client, not the routers** | What matters is how long users lose traffic, which includes both ends converging, not only when one router notices. |
| **Prove detection time with a capture** | `show` output says *that* BFD fired. The capture says *when*, to the microsecond. |
| **BFD at 100 ms × 3** | Shows the mechanism clearly. Too aggressive for a real internet tunnel, where it risks false positives; see the tradeoff in the write-up. |

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The tests**](lab4.md) | Default-timer failover, BFD failover, Wireshark analysis of the BFD capture | **A routing table can be confidently wrong.** For 2.5 minutes BGP routed into a dead tunnel and nothing flagged it. |

Also in the write-up: why updating one CloudFormation parameter **replaced both instances**, and why tcpdump printed BFD as a Broadcom protocol.

---

## Deploying

[`frr-lab.yaml`](frr-lab.yaml) is Lab 03's template plus **AMI pinning**: `HubAmiId` and `AppAmiId` parameters, and `HubAmiInUse` / `AppAmiInUse` outputs. Create the stack with them empty. **Before any later update** (like changing `MyIpCidr` when your IP changes), copy the two outputs into the parameters so the instances aren't replaced.

Switching an existing Lab 03 stack to this template: take the current AMI IDs from EC2 → each instance → Details → **AMI ID**, and pass them as `HubAmiId` / `AppAmiId` in the same update.

---

## Skills practiced

- **Routing:** BGP timers, BFD, failure detection vs convergence
- **Measurement and packet analysis:** silent failure injection, timestamped ping analysis, Wireshark BFD dissection
- **Infrastructure as code:** CloudFormation update behavior and instance replacement

---

## Status

- [x] Default-timer failover measured (158.4 s)
- [x] BFD failover measured (≈ 1.0 s outage, 0.301 s detection)
- [x] Detection time proven with a packet capture
- [x] Template fixed so stack updates can't replace instances
- [ ] Get FRR's BGP/BFD events into the central log (open)

---

## Files

```
lab-04-failover/
├── README.md      ← you are here
├── lab4.md        the tests
├── frr-lab.yaml   CloudFormation template (Lab 03 + AMI pinning)
└── screenshots/   00a–04b
```
