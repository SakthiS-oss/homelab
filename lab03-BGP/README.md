# Lab 03: BGP over WireGuard

Replacing the static routes hidden inside Lab 02's VPN config with BGP: two tunnels between the lab and AWS, every route learned from a routing protocol, and one path chosen as primary by policy.

← [Network Labs](../) · [Lab 02](../lab-02-aws-vpn/) · [Lab 04](../lab-04-failover/) →

> Built. `client` reaches `app` over routes learned by BGP, with wg0 as primary and wg1 as backup. Breaking it is [Lab 04](../lab-04-failover/).

---

## What this lab is

```
 server  AS 65001                                    hub  AS 65002
 FRR 10.6 · RHEL 10                                  FRR 8.4 · Ubuntu 24.04
 advertises 10.0.0.0/24                              advertises 10.1.0.0/16
   wg0 10.99.0.2 ══════ UDP 51820 · primary ═══════► wg0 10.99.0.1
   wg1 10.99.0.6 ══════ UDP 51821 · backup ════════► wg1 10.99.0.5
                        (localpref 50 on both sides)
```

| Range | Purpose |
|---|---|
| `10.0.0.0/24` | the lab, advertised by `server` |
| `10.1.0.0/16` | the VPC, advertised by `hub` |
| `10.99.0.0/30` | wg0 (`.1` hub, `.2` server) |
| `10.99.0.4/30` | wg1 (`.5` hub, `.6` server) |

---

## Design decisions

| Decision | Why |
|---|---|
| **`Table = off` on every tunnel** | `wg-quick` installs no routes, so anything that works is working because of BGP. |
| **eBGP with private ASNs** | Two administrative domains, like a customer and a provider. |
| **Prefix-lists + route-maps on every session, both ways** | FRR requires a policy for eBGP (RFC 8212). Each side may send exactly one prefix. |
| **Static `10.1.0.0/16 → 10.1.0.1` on the hub** | BGP only advertises networks already in the routing table. |
| **Local preference 50 on wg1, on both sides** | Turns default ECMP into primary/backup, symmetric in both directions, so failover is testable. |
| **Two tunnels over the same internet path** | A lab stand-in for two circuits. What's being tested is the routing, not the underlay. |

### Cost guardrails
Same as Lab 02: two `t4g.micro` instances, a $5 budget alert outside the stack. Between sessions of a multi-part lab, the instances are **stopped** (keeps the hub's config for a few cents a day); the stack is deleted when the lab is done.

---

## Deploying

[`frr-lab.yaml`](frr-lab.yaml) is Lab 02's template plus UDP 51821 from my IP, a `10.99.0.0/29` tunnel range, and FRR installed on the hub. Same parameters as [Lab 02](../lab-02-aws-vpn/#deploying).

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The build**](lab3.md) | Remove WireGuard's routes, run eBGP over wg0, add wg1, find ECMP, set primary/backup with local preference | **"Complete!" isn't proof.** FRR's SELinux module failed mid-install and the daemons run `unconfined_service_t` |

---

## Skills practiced

- **Routing:** eBGP, prefix-lists, route-maps, local preference, ECMP, best-path selection, route refresh
- **Linux:** FRRouting, WireGuard without route installation, kernel nexthop groups, firewalld, SELinux contexts
- **AWS:** CloudFormation, SSM Session Manager, account plans and budgets

---

## Status

- [x] Static routes removed (`Table = off`); "before" state captured
- [x] FRR on both ends, eBGP up over wg0, routes installed by BGP
- [x] Second tunnel and BGP session; ECMP observed
- [x] Primary/backup with local preference, both directions
- [ ] FRR SELinux confinement (open; see the build)

---

## Files

```
lab-03-bgp/
├── README.md      ← you are here
├── lab3.md        the build
├── frr-lab.yaml   CloudFormation template
└── screenshots/   00a–06d
```
