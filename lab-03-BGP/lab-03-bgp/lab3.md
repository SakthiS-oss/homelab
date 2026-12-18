# Lab 03: BGP over WireGuard
> The tunnel from Lab 02 no longer has a single static route in it. Every route between the lab and AWS is now learned over BGP, across two tunnels, with one chosen as primary by policy.

**Goal:** take the Lab 02 VPN, remove every route WireGuard was adding on its own, and make FRRouting's BGP carry them instead. Then add a second tunnel so there's a backup path to fail over to (that's [Challenge 1](challenge1.md)).

```
 laptop (VirtualBox)                                    AWS us-east-1 · VPC 10.1.0.0/16
 ┌───────────────────────────┐                         ┌──────────────────────────────────┐
 │ client 10.0.0.139         │                         │ public subnet 10.1.0.0/24        │
 │   │ labnet 10.0.0.0/24    │                         │   hub 10.1.0.79 (Ubuntu, FRR 8.4)│
 │ server 10.0.0.1           │                         │   AS 65002                       │
 │   AS 65001 (FRR 10.6)     │                         │                                  │
 │   wg0 10.99.0.2 ══════════╪══ UDP 51820 (primary) ══╪═► wg0 10.99.0.1                  │
 │   wg1 10.99.0.6 ══════════╪══ UDP 51821 (backup) ═══╪═► wg1 10.99.0.5                  │
 │                           │                         │       │ static 10.1.0.0/16 → .1  │
 └───────────────────────────┘                         │ private subnet 10.1.1.0/24       │
                                                       │   app 10.1.1.162                 │
                                                       └──────────────────────────────────┘
        server advertises 10.0.0.0/24  ───► eBGP ◄───  hub advertises 10.1.0.0/16
```

| Range | Where |
|---|---|
| `10.0.0.0/24` | the lab, advertised by `server` (AS 65001) |
| `10.1.0.0/16` | the VPC, advertised by `hub` (AS 65002) |
| `10.99.0.0/30` | wg0: `.1` hub, `.2` server |
| `10.99.0.4/30` | wg1: `.5` hub, `.6` server |

---

## Step 0: The stack

[`frr-lab.yaml`](frr-lab.yaml) is Lab 02's template with three changes: a second inbound rule for **UDP 51821** (still only from my IP), the tunnel range widened to **`10.99.0.0/29`** so it covers both tunnels, and **`frr`** added to the hub's package install. ([Challenge 1](challenge1.md) later added AMI pinning, after a stack update replaced both instances.)

![parameters](screenshots/00a-stack-parameters.png)
![outputs](screenshots/00b-stack-outputs.png)

Before deploying, I found the Lab 02 stack had been **left running for six days**, and the account's six-month free plan had ended in the meantime. I deleted the old stack, upgraded to the paid plan, and confirmed the **$5 budget alert** was still in place. See "Where it cracked."

## Step 1: Take the routes away

In Lab 02, `wg-quick` installed a kernel route for every range in `AllowedIPs`. That's static routing hidden inside a VPN config. Lab 03 starts by turning it off:

```ini
[Interface]
Address = 10.99.0.2/30
Table = off                  # wg-quick installs no routes
...
[Peer]
AllowedIPs = 0.0.0.0/0       # accept anything routed into this tunnel
```

`Table = off` makes `AllowedIPs` purely a filter: WireGuard will carry whatever is routed into the interface, but decides nothing about routing. That job now belongs to BGP. `0.0.0.0/0` is safe here because each interface has exactly one peer.

The hub is a new instance, so it got a new key pair (reached over SSM Session Manager, as in Lab 02: no SSH port open):

![ssm](screenshots/01b-ssm-connect-options.png)
![hub keys](screenshots/01c-hub-keys-wg0.png)

**The "before" picture:** the tunnel is up, but nothing knows how to use it.

![handshake](screenshots/01a-wg0-handshake.png)
![no route](screenshots/01d-server-no-route.png)
![curl times out](screenshots/01e-client-curl-timeout.png)

| Check | Result |
|---|---|
| `wg show wg0` | handshake, traffic both ways |
| `ping 10.99.0.1` | replies (the tunnel's own /30 is directly connected) |
| `ip route \| grep 10.1.` | **nothing** |
| `curl` from `client` to `app` | **timeout** |

## Step 2: FRRouting on both ends

FRR runs one daemon per job. I enabled `bgpd` (BGP) and `bfdd` (BFD, for Challenge 1) alongside `zebra`, the daemon that installs learned routes into the Linux kernel.

| | `server` | `hub` |
|---|---|---|
| OS | RHEL 10.2 | Ubuntu 24.04 |
| FRR | **10.6.1** (AppStream) | **8.4.4** |
| Profile | `traditional` (keepalive 60 s, hold 180 s) | `traditional` |

Two major versions apart, which doesn't matter: BGP is the interoperable part.

On `server`, the tunnel's firewalld zone got BGP (TCP 179) and BFD (UDP 3784/4784):

![firewalld](screenshots/02b-firewalld-vpn-zone.png)
![server frr](screenshots/02c-server-frr-running.png)
![hub frr](screenshots/02d-hub-frr-daemons.png)

The install also failed quietly. See "Where it cracked": FRR runs, but **without SELinux confinement**.

## Step 3: eBGP over wg0

Each side gets a private AS number and advertises only its own network:

```
! server                                   ! hub
ip prefix-list LAB-OUT permit 10.0.0.0/24  ip route 10.1.0.0/16 10.1.0.1
ip prefix-list AWS-IN  permit 10.1.0.0/16  ip prefix-list AWS-OUT permit 10.1.0.0/16
                                           ip prefix-list LAB-IN  permit 10.0.0.0/24
route-map TO-AWS   permit 10               route-map TO-LAB   permit 10
 match ip address prefix-list LAB-OUT       match ip address prefix-list AWS-OUT
route-map FROM-AWS permit 10               route-map FROM-LAB permit 10
 match ip address prefix-list AWS-IN        match ip address prefix-list LAB-IN

router bgp 65001                           router bgp 65002
 neighbor 10.99.0.1 remote-as 65002         neighbor 10.99.0.2 remote-as 65001
 address-family ipv4 unicast                address-family ipv4 unicast
  network 10.0.0.0/24                        network 10.1.0.0/16
  neighbor 10.99.0.1 route-map FROM-AWS in   neighbor 10.99.0.2 route-map FROM-LAB in
  neighbor 10.99.0.1 route-map TO-AWS out    neighbor 10.99.0.2 route-map TO-LAB out
```

| Decision | Why |
|---|---|
| **Route-maps on every session, both directions** | FRR refuses to send or accept eBGP routes without a policy (RFC 8212). The prefix-lists also mean a mistake on one side can't leak anything else, like a default route, into the other. |
| **Static `10.1.0.0/16 → 10.1.0.1` on the hub** | BGP only advertises a `network` that already exists in the routing table. The hub only has a /24 itself; the VPC router (`.1`) reaches the rest. The static route states that fact so BGP can advertise it. |
| **eBGP, not iBGP** | Two administrative domains (my lab, my VPC), like a customer peering with a provider. |

![server config](screenshots/03a-server-bgp-config.png)
![hub config](screenshots/03b-hub-bgp-config.png)
![hub summary](screenshots/03c-hub-bgp-summary.png)
![server summary](screenshots/03d-server-bgp-summary.png)

Both sides: session up, **1 prefix received, 1 sent**.

## Step 4: BGP is doing the routing

![server route](screenshots/04a-server-bgp-route.png)
![hub route](screenshots/04b-hub-bgp-route.png)
![client](screenshots/04c-client-curl-tracepath.png)

| Where | Route | Meaning |
|---|---|---|
| `server` | `B>* 10.1.0.0/16 [20/0] via 10.99.0.1, wg0` · `proto bgp` | learned from the hub, installed in the kernel |
| `hub` | `B>* 10.0.0.0/24 [20/0] via 10.99.0.2, wg0` · `proto bgp` | the return path, also learned |
| `client` | `curl` → `hello from app in the AWS private subnet` | works again |
| `client` | `tracepath`: `10.0.0.1` → `10.99.0.1` → `10.1.1.162`, **pmtu 1420** | three hops; the tunnel sets the path MTU |

Same tunnel and same WireGuard config as Step 1. The only difference is that routes now come from a routing protocol. `[20/0]` is eBGP's administrative distance (20) and metric (0). The distance matters when OSPF comes in later (110).

## Step 5: A second path, and a surprise: ECMP

wg1 is a second tunnel on UDP 51821, reusing both key pairs (each WireGuard interface is independent), with a second BGP session over it:

![server wg1](screenshots/05c-server-wg1-config.png)
![hub wg1](screenshots/05d-hub-wg1-config.png)
![hub two tunnels](screenshots/05a-hub-two-tunnels.png)
![server two tunnels](screenshots/05b-server-two-tunnels-ecmp.png)

The hub sees `server` arriving from **two different source ports** on the same public address, one per tunnel. That's the campus NAT giving each UDP flow its own mapping.

I expected BGP to pick one path. It installed **both**:

![server ecmp](screenshots/05e-server-ecmp-nexthops.png)
![hub ecmp](screenshots/05f-hub-ecmp-nexthops.png)

```
10.1.0.0/16 nhid 26 proto bgp metric 20
        nexthop via 10.99.0.1 dev wg0 weight 1
        nexthop via 10.99.0.5 dev wg1 weight 1
```

Both paths are `multipath`. The paths tie on every attribute (same AS path, same origin, same neighbor AS), so FRR load-shares across them (**ECMP**), hashing each flow onto one tunnel. One path is still marked `best (Older Path)`, but that only decides what's advertised onward. Both are used for forwarding.

ECMP is useful in production, but it would make failover testing messy: break one tunnel and only the flows that hashed onto it fail.

## Step 6: Primary and backup, by policy

**Local preference** is the first thing BGP compares when choosing a path, and higher wins (default 100). Each side lowers it to **50** for routes learned over wg1:

```
route-map FROM-AWS-BACKUP permit 10        ! server, applied inbound on 10.99.0.5
 match ip address prefix-list AWS-IN
 set local-preference 50
```

The hub has the mirror image (`FROM-LAB-BACKUP` on `10.99.0.6`). Both sides need it: local preference only controls a router's *own outbound* choice, so setting it on one side alone would send traffic out wg0 and bring it back over wg1. That asymmetry is exactly what Lab 01's `rp_filter` drops.

Applied with `clear bgp <neighbor> soft in`, which asks the neighbor to resend its routes without resetting the session. Caught mid-refresh, the old copy shows as **`(stale)`**:

![stale](screenshots/06b-server-stale-during-refresh.png)

A few seconds later:

![hub localpref](screenshots/06a-hub-localpref.png)
![server localpref](screenshots/06c-server-localpref.png)

| | wg0 path | wg1 path | Kernel |
|---|---|---|---|
| `server` → `10.1.0.0/16` | `best (Local Pref)` | `localpref 50` | `via 10.99.0.1 dev wg0` only |
| `hub` → `10.0.0.0/24` | `best (Local Pref)` | `localpref 50` | `via 10.99.0.2 dev wg0` only |

The best-path reason changed from **"Older Path"** (a tiebreaker) to **"Local Pref"** (a decision). And from the hub's side, its own network is `Local`, sourced from the static route and advertised to both tunnels:

![hub local](screenshots/06d-hub-local-network.png)

---

## Where it cracked

### 1. FRR's SELinux policy failed to install, and nothing said so loudly

On RHEL 10, `dnf install frr` ended with **"Complete!"**, but in the middle of it:

```
Running scriptlet: frr-selinux-10.6.1-4.el10_3.noarch
Failed to resolve typeattributeset statement at /var/lib/selinux/targeted/tmp/modules/200/frr/cil:75
semodule:  Failed!
```

![selinux](screenshots/02a-frr-selinux-module-failed.png)

FRR started and worked, so I checked instead of assuming:

| Check | Result |
|---|---|
| `getenforce` | `Enforcing` |
| `semodule -l \| grep frr` | **nothing**: the module never loaded |
| AVC denials for FRR | none |
| `ps -eZ \| grep -E 'zebra\|bgpd'` | **`unconfined_service_t`** |

![unconfined](screenshots/02e-frr-unconfined.png)

**Explanation:** without its policy module, SELinux has no rules written for FRR, so systemd starts it in the catch-all `unconfined_service_t` domain. There are no denials because **nothing is being restricted.** The routing daemons, which run as root, talk to the kernel's routing table and accept TCP connections from the tunnel, are running outside SELinux entirely.

**What I didn't do:** disable SELinux, or assume "it works" meant "it's fine."

**Status: open.** The policy package is broken for this RHEL 10 build. The fix is an updated `frr-selinux`, or a local policy module built from the denials once FRR is confined. Until then, the firewalld zone is what limits who can reach FRR.

**Lesson:** a package manager saying "Complete!" doesn't mean every step succeeded. Read scriptlet output, and check the security context a service actually runs in, not just whether it runs.

### 2. A stack left running for six days

The Lab 02 stack was supposed to be deleted after every session. It was still `CREATE_COMPLETE` from **Dec 3**, six days later. During that time the account's six-month free plan ended, which closes the account until it's upgraded.

**Fix:** deleted the old stack, upgraded to the paid plan (pay-as-you-go: billed automatically for whatever runs), and confirmed the $5 budget alert still exists. For multi-session labs, stopping the instances keeps the hub's config for a few cents a day in disk.

**Lesson:** "delete it after every session" is a habit, not a control. The budget alert is the control, and on the free plan there was no bill to trigger it. On the paid plan there is.

### 3. The client froze right after its clock was corrected (unconfirmed)

Both VMs had been restored from saved state again and were days behind. `server` resynced fine (`systemctl restart chronyd`, since `makestep` alone stepped to a stale reference). On `client`, the SSH session froze right after restarting `chronyd`, which stepped the clock about six days forward. From `server`, ARP for `10.0.0.139` showed **`FAILED`**, and the VM's own console didn't take keyboard input. A VirtualBox reset brought it back.

**Status: one occurrence, cause not confirmed.** The timing points at the large clock step, but once is a coincidence. If it happens the same way again, it becomes a finding.

**Lesson (confirmed, again):** power VMs off, don't save their state. A restored VM brings back the clock it was saved with.

---

## Results

| | Lab 02 | Lab 03 |
|---|---|---|
| Who installs routes | `wg-quick`, from `AllowedIPs` | **BGP**, via FRR's `zebra` |
| Paths to AWS | 1 | **2** (wg0 primary, wg1 backup) |
| Path choice | none | **local preference**, set inbound on both sides |
| What each side may send | anything in `AllowedIPs` | **one prefix**, enforced by prefix-lists |
| Default behavior with 2 equal paths | n/a | **ECMP**, load-shared per flow |

**Next:** [Challenge 1: Failover](challenge1.md) breaks wg0 without telling anyone (drop its UDP silently, the way a real path dies) and measures failover: 158 s with the default hold timer, about 1 s with BFD.

---

## Skills practiced

- **Routing:** eBGP, private ASNs, prefix-lists, route-maps, local preference, ECMP, best-path selection, route refresh, `network` import check
- **Linux:** FRRouting (`vtysh`, `zebra`), WireGuard `Table = off`, kernel nexthop groups, firewalld zones, SELinux contexts
- **AWS:** CloudFormation updates, SSM Session Manager, free vs paid account plans, budgets
