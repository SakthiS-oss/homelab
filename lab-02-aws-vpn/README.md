# Lab 02: Site-to-Site VPN to AWS

Extending the Lab 01 network into a private AWS subnet over WireGuard, so a VM on my laptop and an instance in the cloud can reach each other by private address, with no NAT in between.

← [homelab](../README.md) · Previous: [Lab 01](../lab-01-mini-network/README.md) · Next: [Lab 03](../lab-03-bgp/README.md)

> **Build complete, challenges not started.** `client` reaches `app` by private address, and `app` sees `client`'s real IP.

---

## What this lab is

```
 My laptop (VirtualBox)                            AWS VPC 10.1.0.0/16
 ┌──────────────────────────┐                     ┌────────────────────────────────┐
 │ client 10.0.0.139        │                     │ public subnet 10.1.0.0/24      │
 │   │ labnet 10.0.0.0/24   │                     │   hub (t4g.micro, Ubuntu)      │
 │ server 10.0.0.1          │                     │   wg0 10.99.0.1                │
 │   wg0 10.99.0.2 ═════════╪══ WireGuard (UDP) ══╪═► public IP, UDP 51820 only    │
 │   (starts the tunnel,    │  through VirtualBox │   source/dest check off        │
 │    keepalive 25 s)       │  NAT + home NAT     │       │                        │
 └──────────────────────────┘                     │ private subnet 10.1.1.0/24     │
                                                  │   app (t4g.micro, no public IP,│
                                                  │        no internet route)      │
                                                  │   10.0.0.0/24 → hub            │
                                                  └────────────────────────────────┘
```

**Goal:** `client` reaches `app` at its private address, and `app` reaches `client` back. Routing works in both directions; nothing is translated.

| Range | Where | Purpose |
|---|---|---|
| `10.0.0.0/24` | Lab (`labnet`) | `server` and `client`, from Lab 01 |
| `10.1.0.0/16` | AWS VPC | `10.1.0.0/24` public (hub), `10.1.1.0/24` private (app) |
| `10.99.0.0/30` | WireGuard | `.1` hub, `.2` server |

---

## Results

| Check | Result |
|---|---|
| `client` → `app` | reachable by private address, through the tunnel |
| What `app` sees | `client`'s real address, `10.0.0.139`: no NAT in between |
| What the internet sees | only UDP between two endpoints |
| Ports open to the internet | one: UDP 51820, from my IP only |

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The build**](build.md) | Deploy the stack, configure WireGuard on both ends, route the lab ↔ VPC both ways, give the tunnel its own firewalld zone | **A VPN is routing plus a firewall zone.** `app` logged `client`'s real address; outside the tunnel, the internet saw only UDP between two endpoints |
| **Challenge 1:** Source/dest check ⏳ | Turn the check back on for `hub` | ⏳ |
| **Challenge 2:** Missing return route ⏳ | Remove the VPC route back to `10.0.0.0/24` | ⏳ |
| **Challenge 3:** No keepalive ⏳ | Remove `PersistentKeepalive` and measure how long the NATs keep the tunnel alive | ⏳ |
| **Challenge 4:** MTU inside a tunnel ⏳ | Full-size packets through WireGuard's 1420-byte interface (Lab 01's Challenge 4, but real) | ⏳ |
| **Challenge 5:** Overlapping ranges ⏳ | Build the VPC as `10.0.0.0/16`, the same range as the lab | ⏳ |
| **Challenge 6:** Allowlisting by IP ⏳ | Lock WireGuard to my home IP, then move networks | ⏳ |

---

## Design decisions

| Decision | Why |
|---|---|
| **`server` starts the tunnel**, with `PersistentKeepalive` | `server` sits behind two NATs (VirtualBox and my home router), so AWS can't reach it first. Keepalives hold the NAT mappings open. |
| **No NAT gateway** | It bills hourly just for existing. `app` doesn't need the internet; I reach it through the tunnel. |
| **No SSH open to the internet** | `hub` is managed with SSM Session Manager. `app` is reached over SSH *through the tunnel*. The only inbound rule from the internet is UDP 51820 from my own IP. |
| **`app` has no internet route at all** | The only way in or out of the private subnet is the hub. That makes every packet's path easy to reason about. |
| **IMDSv2 required** on both instances | Blocks the classic SSRF path to instance credentials (the same attack NukeSandbox defends against). |
| **Ubuntu on `hub`** | WireGuard is one `apt install`. Amazon Linux has historically needed it built by hand. |
| **Keys and `wg0.conf` written by hand** | The template installs WireGuard but doesn't configure it. Writing the config is the part worth learning. |
| **Everything in one CloudFormation stack** | Create it for a session, delete it after. Nothing gets left running by accident. |

---

## Running it

The whole environment is [`vpn-lab.yaml`](vpn-lab.yaml): VPC, two subnets, an internet gateway, route tables, security groups, an SSM role, and both instances (18 resources).

| Parameter | Value |
|---|---|
| `MyIpCidr` | My current public IP as a `/32`. The only address allowed to reach WireGuard. |
| `AppSshPublicKey` | My SSH public key, installed on `app` |
| `VpcCidr` | `10.1.0.0/16` (change only for the overlap challenge) |
| `HubSourceDestCheck` | `false` (set `true` only for the source/dest check challenge) |
| `InstanceType` | `t4g.micro` (must be Free Tier eligible on a free-plan account) |

CloudFormation → **Create stack** → upload `vpn-lab.yaml` → acknowledge IAM resources → **Submit**. When finished: **Delete** the stack.

Outputs: `HubPublicIp` (the WireGuard endpoint), `AppPrivateIp` (the test target, with a small web server on port 8080), and an `aws ssm start-session` command for the hub.

### Cost guardrails

- Two `t4g.micro` instances plus one public IPv4 address: a few cents per hour while the stack exists. (`t4g.nano` is cheaper, but this account's free plan doesn't allow it; see the build.)
- **The stack is deleted after every session.** That removes every billable resource.
- A **$5 monthly AWS Budget** with an email alert, created by hand outside the stack, so deleting the stack doesn't delete the alarm.

---

## Skills practiced

- **AWS:** VPC design, subnets and route tables, internet gateways, security groups, EC2, IAM roles, SSM Session Manager, IMDSv2, CloudFormation, AWS Budgets
- **Networking:** WireGuard, site-to-site routing, NAT traversal, MTU and MSS inside tunnels, address planning
- **Security:** minimal exposure (one UDP port, from one IP), no internet-facing SSH, least-privilege instance roles

---

## Best cracks

The full list is in [the build](build.md#where-it-cracked). These taught the most:

- **The clock was 18 days behind, and it broke TLS.** A VM resumed from a saved state rejected Red Hat's certificate status as expired. Now the VMs get shut down, not saved.
- **`t4g.nano` isn't allowed on a free-plan account.** The stack rolled back with several failures, and only one was real. The rest were side effects.

---

## Status

- [x] Template written: VPC, subnets, routing, security groups, SSM role, both instances
- [x] $5 budget alert in place
- [x] Stack deployed, both instances passing status checks
- [x] SSM session to `hub`, no SSH port open
- [x] WireGuard up between `server` and `hub`
- [x] `client` ↔ `app` working, with no NAT in between
- [ ] Challenges 1–6

---

## Files

```
lab-02-aws-vpn/
├── README.md       ← you are here
├── build.md        the build
├── vpn-lab.yaml    CloudFormation template for the whole AWS side
└── screenshots/    00–20
```
