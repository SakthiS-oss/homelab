# homelab

A home lab for learning Linux, networking, cloud, and security by building things, breaking them on purpose, and writing up what happened, including the mistakes.

> Nothing here is finished. Each lab records what worked, what didn't, and what I learned from the gap.

**Labs:**
- [Lab 01: A Small Network](lab-01-mini-network/): two RHEL VMs, one routing for the other, broken on purpose four ways
- [Lab 02: Site-to-Site VPN to AWS](lab-02-aws-vpn/): a WireGuard tunnel from the lab into a private AWS subnet *(built; challenges next)*

---

## Current topology

Two RHEL 10.2 VMs on VirtualBox, plus a small AWS VPC joined to the lab by a WireGuard tunnel. `server` is the whole network for `client`: its router, firewall, DHCP server, DNS server, time source, and log collector. A WireGuard tunnel from `server` to a hub instance in AWS routes the lab and the cloud to each other, with no NAT in between ([Lab 02](lab-02-aws-vpn/)). The AWS side is created for each session and deleted after.

```
          AWS us-east-1 · VPC 10.1.0.0/16 (CloudFormation stack: vpn-lab)
 ┌──────────────────────────────────────────────────────┐
 │ public subnet 10.1.0.0/24                            │
 │  hub   Ubuntu 24.04 · t4g.micro     wg0 10.99.0.1    │
 │        • UDP 51820 open to my IP only                │
 │        • managed with SSM, no SSH port open          │
 │        • source/dest check off: routes for the VPC   │
 │                                                      │
 │ private subnet 10.1.1.0/24   (no internet route)     │
 │  app   Amazon Linux 2023 · t4g.micro                 │
 │        • test web server on :8080                    │
 │        • route 10.0.0.0/24 → hub                     │
 └───────────────────┬──────────────────────────────────┘
                     │  WireGuard tunnel 10.99.0.0/30
                     │  (server starts it, keepalive 25 s)
                  Internet
                     │
          VirtualBox NAT (10.0.2.2)
                     │
 ┌───────────────────┴──────────────────────────────────┐
 │ server                              RHEL 10.2        │
 │                                                      │
 │  enp0s3  10.0.2.15    zone: external  ← NAT (masquerade)
 │  enp0s8  10.0.0.1/24  zone: internal                 │
 │  wg0     10.99.0.2    → hub, mtu 1420                │
 │                                                      │
 │  • firewalld   zones + int2ext forwarding policy     │
 │  • dnsmasq     DHCP 10.0.0.100–.200, DNS for         │
 │                lab.internal, upstream 1.1.1.1        │
 │  • chrony      time source for the lab               │
 │  • rsyslog     collects client's logs (TCP 514)      │
 │  • sshd        reached from Windows via port 2222    │
 └───────────────────┬──────────────────────────────────┘
                     │  labnet (internal network, 10.0.0.0/24)
 ┌───────────────────┴──────────────────────────────────┐
 │ client                              RHEL 10.2        │
 │                                                      │
 │  enp0s3  10.0.0.139 (reserved)  default via 10.0.0.1 │
 │  • chrony      syncs from server                     │
 │  • rsyslog     forwards logs to server               │
 │  • sshd        reached via `ssh -J` through server   │
 └──────────────────────────────────────────────────────┘
```

| Host | Where | Role | Interfaces | Access |
|---|---|---|---|---|
| `server` | VirtualBox | Router, NAT, firewall, DHCP, DNS, NTP, log collector, VPN endpoint | `enp0s3` NAT uplink · `enp0s8` 10.0.0.1/24 · `wg0` 10.99.0.2 | `ssh server` (port 2222, key auth) |
| `client` | VirtualBox | Lab workstation | `enp0s3` 10.0.0.139 (DHCP reservation) | `ssh client` (`ProxyJump server`) |
| `hub` | AWS, public subnet | VPN endpoint, router into the VPC | private IP in 10.1.0.0/24 + public IP · `wg0` 10.99.0.1 | SSM Session Manager (no SSH) |
| `app` | AWS, private subnet | Test target in the cloud | private IP in 10.1.1.0/24 only | `ssh -J server ec2-user@<app IP>`, through the tunnel |

**Stack:** RHEL 10.2 · VirtualBox · NetworkManager (`nmcli`) · firewalld / nftables · dnsmasq · chrony · rsyslog · tcpdump · systemd · **AWS:** CloudFormation · VPC · EC2 (Graviton) · IAM · SSM · WireGuard

---

## The plan

### Phase 1: Linux and networking
Build a real network, and understand every packet that crosses it.

- [x] Two-host routed network with DHCP, DNS, and NAT
- [x] Break-and-fix: forwarding, NAT
- [x] Break-and-fix: packet loss, MTU
- [ ] **Dynamic routing with FRRouting:** static routes → OSPF → BGP → a small leaf-spine data-center fabric
- [ ] **Python automation** that pulls state from every device and checks it against the intended design

### Phase 2: Cloud *(now)*
Extend the lab into AWS, so home and cloud act like one network. → [Lab 02](lab-02-aws-vpn/)

- [x] VPC, subnets, routes, and instances defined in one CloudFormation template
- [x] **WireGuard tunnel** from `server` to a small hub instance in an AWS VPC
- [x] Routing across the tunnel in both directions: lab ↔ private cloud subnet
- [ ] Problems to work through on purpose: overlapping address ranges, NAT traversal, AWS's source/destination check, and MTU inside a tunnel

### Phase 3: Security
Attack everything built in Phases 1 and 2, detect it, and clean it up.

- [ ] **Attack:** a Kali VM scanning and exploiting intentionally vulnerable targets on the lab network
- [ ] **Detect:** an IDS (Suricata or Zeek) on `server`, since all traffic already passes through it, plus a SIEM collecting logs from every machine
- [ ] **Respond:** find how the attacker got in, remove them, and close the hole. Practice with safe stand-ins first (EICAR, Atomic Red Team)

---

## Where it's headed

A rough sketch of the lab once all three phases are in place:

```
                         Internet
                            │
                ┌───────────┴───────────┐
                │        server         │──── WireGuard ────► AWS VPC
                │ router · NAT · fw     │                    ├─ hub (public subnet)
                │ DHCP · DNS · NTP      │                    └─ app server (private)
                │ IDS · log collector   │
                └───┬──────────────┬────┘
                    │              │
              labnet 10.0.0.0/24   │   routing lab (containerlab + FRR)
                    │              │      spine1 ── spine2
         ┌──────────┼─────────┐    │        │  ╲  ╱  │
         │          │         │    │        │   ╳    │      BGP everywhere
      client     UNO Q      Kali   │      leaf1   leaf2
      (RHEL)   (Debian +  (attacker)          │       │
               STM32)                       hosts   hosts

      monitoring: Prometheus + Grafana scraping every box
      automation: Python checks for "is the network what I designed?"
```

Hardware comes later: the plan is to move from VirtualBox on a laptop to a small always-on mini PC running Proxmox, plus a managed switch for real VLANs.
