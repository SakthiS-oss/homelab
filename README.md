# homelab

A home lab for learning network engineering, automation, and security by building real networks, breaking them on purpose, measuring what happens, and writing it up, mistakes included.

> Every lab follows the same pattern: **build it, break it, prove what happened** with packet captures and real numbers, then record where it cracked.

**Labs:**
- [Lab 01: A Small Network](lab-01-mini-network/README.md): two RHEL VMs, one routing for the other, broken on purpose four ways, including an MTU black hole caused by post-quantum TLS handshakes
- [Lab 02: Site-to-Site VPN to AWS](lab-02-aws-vpn/README.md): a WireGuard tunnel from the lab into a private AWS subnet, deployed with CloudFormation *(challenges next)*
- [Lab 03: BGP over WireGuard](lab-03-bgp/README.md): eBGP over two tunnels with FRRouting, then a silent failure that cost **158 s** of traffic with default BGP and **≈ 1 s** with BFD
- [Lab 04: Network Automation](lab-04-automation/README.md): a Python tool that checks the live network against a YAML design every minute. It caught a silent failover, then an unplanned one where **both tunnels kept dropping**

**Up next:** observability and SLOs with Prometheus and Grafana, then a detection lab.

**Every lab folder is laid out the same way:**

| | |
|---|---|
| `README.md` | what it is, results, design decisions, and status |
| `build.md` | how it was built, step by step, and where it cracked |
| `challenge-N-topic.md` | breaking it on purpose and proving what happened |
| `captures/` · `screenshots/` | the evidence |

---

## Current topology

Two RHEL 10.2 VMs on VirtualBox, plus a small AWS VPC. `server` is the whole network for `client`: its router, firewall, DHCP server, DNS server, time source, and log collector. Two WireGuard tunnels connect `server` to a hub instance in AWS, with no NAT in between. Routes across them are learned over eBGP, wg0 is preferred by policy, and BFD moves traffic to wg1 within about a second if wg0 dies. Every minute, `server` compares its live BGP, BFD, and WireGuard state to the intended design and logs any drift. The AWS side is created from CloudFormation, stopped between sessions, and deleted when a lab is done.

```
          AWS us-east-1 · VPC 10.1.0.0/16 (CloudFormation stack: frr-lab)
 ┌──────────────────────────────────────────────────────┐
 │ public subnet 10.1.0.0/24                            │
 │  hub   Ubuntu 24.04 · t4g.micro     wg0 10.99.0.1    │
 │        FRR · AS 65002               wg1 10.99.0.5    │
 │        • UDP 51820/51821 open to my IP only          │
 │        • managed with SSM, no SSH port open          │
 │        • source/dest check off: routes for the VPC   │
 │                                                      │
 │ private subnet 10.1.1.0/24   (no internet route)     │
 │  app   Amazon Linux 2023 · t4g.micro                 │
 │        • test web server on :8080                    │
 │        • route 10.0.0.0/24 → hub                     │
 └───────────────────┬──────────────────────────────────┘
                     │  WireGuard: wg0 10.99.0.0/30 (primary)
                     │             wg1 10.99.0.4/30 (backup)
                     │  eBGP + BFD over both · server starts them
                  Internet
                     │
          VirtualBox NAT (10.0.2.2)
                     │
 ┌───────────────────┴──────────────────────────────────┐
 │ server                              RHEL 10.2        │
 │                                                      │
 │  enp0s3  10.0.2.15    zone: external  ← NAT (masquerade)
 │  enp0s8  10.0.0.1/24  zone: internal                 │
 │  wg0     10.99.0.2    → hub, primary                 │
 │  wg1     10.99.0.6    → hub, backup                  │
 │  • FRRouting  eBGP AS 65001 + BFD                    │
 │  • drift.py    live state vs. design, every minute   │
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
| `server` | VirtualBox | Router, NAT, firewall, DHCP, DNS, NTP, log collector, VPN endpoint, BGP speaker (AS 65001), drift checker | `enp0s3` NAT uplink · `enp0s8` 10.0.0.1/24 · `wg0` 10.99.0.2 · `wg1` 10.99.0.6 | `ssh server` (port 2222, key auth) |
| `client` | VirtualBox | Lab workstation, test traffic source | `enp0s3` 10.0.0.139 (DHCP reservation) | `ssh client` (`ProxyJump server`) |
| `hub` | AWS, public subnet | VPN endpoint, router into the VPC, BGP speaker (AS 65002) | private IP in 10.1.0.0/24 + public IP · `wg0` 10.99.0.1 · `wg1` 10.99.0.5 | SSM Session Manager (no SSH) |
| `app` | AWS, private subnet | Test target in the cloud | private IP in 10.1.1.0/24 only | `ssh -J server ec2-user@<app IP>`, through the tunnel |

**Stack:** RHEL 10.2 · VirtualBox · NetworkManager · firewalld / nftables · dnsmasq · chrony · rsyslog · systemd · **Routing:** FRRouting (BGP, BFD) · WireGuard · **Automation:** Python · YAML · systemd timers · **Analysis:** tcpdump · Wireshark · **AWS:** CloudFormation · VPC · EC2 (Graviton) · IAM · SSM

---

## The plan

Three tracks, worked in parallel. Each new build becomes a lab; tests and experiments on an existing build become parts of that lab.

### Networking
Build real networks and understand every packet that crosses them.

- [x] Two-host routed network with DHCP, DNS, and NAT → [Lab 01](lab-01-mini-network/README.md)
- [x] Break-and-fix: forwarding, NAT, packet loss, MTU → [Lab 01](lab-01-mini-network/README.md)
- [x] Site-to-site WireGuard VPN into AWS, defined in CloudFormation → [Lab 02](lab-02-aws-vpn/README.md)
- [x] eBGP over two tunnels, primary/backup by policy → [Lab 03](lab-03-bgp/README.md)
- [x] Failover measured: hold timers vs BFD, 158 s → ≈ 1 s → [Lab 03](lab-03-bgp/challenge-1-failover.md)
- [ ] OSPF over the same tunnels, compared with BGP
- [ ] VPN challenges: overlapping address ranges, NAT traversal, AWS's source/destination check, MTU inside a tunnel → [Lab 02](lab-02-aws-vpn/README.md)
- [ ] A leaf-spine data-center fabric in containerlab, BGP everywhere
- [ ] Real layer 2 on hardware: VLANs, trunks, and spanning tree on a managed switch

### Automation
Stop checking the network by hand.

- [x] **Network state checker in Python:** pull live state from `server` (FRR JSON, WireGuard), compare it against the intended design in YAML, and flag drift. Rerun the failover test and catch it automatically → [Lab 04](lab-04-automation/README.md)
- [x] Start and stop the lab with one command, tests in GitHub Actions → [Lab 04](lab-04-automation/README.md)
- [ ] Run the checker against the AWS hub too, not just `server`
- [ ] **Observability and SLOs:** Prometheus, Grafana, and Alertmanager across the lab, an SLO for reaching the app, alerts on tunnel, BGP, and BFD health, and a postmortem of a real failure
- [ ] Rewrite the collector in C, for speed and practice

### Security
Attack what's been built, detect it, and clean it up. Only my own machines and my own AWS account.

- [ ] **Detection lab:** Suricata on `server` (all traffic already passes through it), alerts into the central log, attacks from `client`, and a detection for each attack
- [ ] **Cloud attack and detect:** leaked credentials, an over-permissive IAM role, SSRF against the instance metadata service; find each one in CloudTrail
- [ ] **BGP security:** a deliberate route hijack between the lab and AWS, stopped with prefix filtering and session authentication
- [ ] **Respond:** find how an attacker got in, remove them, close the hole (EICAR and Atomic Red Team as safe stand-ins)
- [x] Get FRR's BGP and BFD events into the journal on `server` → [Lab 04](lab-04-automation/README.md)
- [ ] Close the open finding: FRR running outside SELinux confinement

---

## Where it's headed

```
                         Internet
                            │
                ┌───────────┴───────────┐
                │        server         │══ WireGuard × 2 ══► AWS VPC
                │ router · NAT · fw     │   eBGP + BFD        ├─ hub (public subnet)
                │ DHCP · DNS · NTP      │                     └─ app (private subnet)
                │ IDS · log collector   │
                └───┬──────────────┬────┘
                    │              │
              labnet 10.0.0.0/24   │   routing lab (containerlab + FRR)
                    │              │      spine1 ── spine2
              ┌─────┴─────┐        │        │  ╲  ╱  │
              │           │        │        │   ╳    │      BGP everywhere
           client       Kali       │      leaf1   leaf2
           (RHEL)    (attacker)              │       │
                                           hosts   hosts

      monitoring: Prometheus + Grafana scraping every box
      automation: Python checks for "is the network what I designed?" (running)
      detection:  Suricata alerts + logs from every machine in one place
```

Hardware comes later: the plan is to move from VirtualBox on a laptop to a small always-on mini PC running Proxmox, plus a managed switch for real VLANs.
