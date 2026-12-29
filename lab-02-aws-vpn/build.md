# Lab 02: Build

> The lab VM and a cloud instance with no public IP now route to each other by private address, through two NATs and an encrypted tunnel. Getting there took one failed stack and a clock that was 18 days behind.

← [Lab 02](README.md)

---

**Goal:** `client` (10.0.0.139, on my laptop) reaches `app` (in a private AWS subnet), and `app` sees `client`'s real address. No NAT between them, one inbound port open in AWS, no SSH exposed to the internet.

```
 laptop (VirtualBox)                                AWS us-east-1 · VPC 10.1.0.0/16
 ┌──────────────────────────┐                      ┌─────────────────────────────────┐
 │ client 10.0.0.139        │                      │ public subnet 10.1.0.0/24       │
 │   │ labnet 10.0.0.0/24   │                      │   hub 10.1.0.28 (Ubuntu)        │
 │ server 10.0.0.1          │                      │   wg0 10.99.0.1, UDP 51820      │
 │   wg0 10.99.0.2 ═════════╪═══ WireGuard (UDP) ══╪═► public IP                     │
 │                          │  VirtualBox NAT      │       │                         │
 └──────────────────────────┘  + campus NAT        │ private subnet 10.1.1.0/24      │
                                                   │   app 10.1.1.219 (Amazon Linux) │
                                                   │   10.0.0.0/24 → hub             │
                                                   └─────────────────────────────────┘
```

| Range | Where |
|---|---|
| `10.0.0.0/24` | the lab, from Lab 01 |
| `10.1.0.0/24` | AWS public subnet (`hub`) |
| `10.1.1.0/24` | AWS private subnet (`app`), no internet route at all |
| `10.99.0.0/30` | the tunnel: `.1` hub, `.2` server |

---

## Step 1: Guardrails first

Before anything could cost money, a **$5 monthly cost budget** with email alerts. I created it by hand, outside the stack, so deleting the stack never deletes the alarm.

![budget](screenshots/00-budget.png)

The account had no IAM access keys from earlier labs to clean up. Everything runs in **us-east-1**.

## Step 2: One template for the whole AWS side

[`vpn-lab.yaml`](vpn-lab.yaml) creates 18 resources: the VPC, two subnets, an internet gateway, two route tables, two security groups, an IAM role for SSM, and two instances.

| Decision | Why |
|---|---|
| `server` starts the tunnel, with `PersistentKeepalive = 25` | It's behind two NATs, so AWS can't reach it first. Keepalives hold the NAT mappings open. |
| No NAT gateway | It bills hourly just for existing. `app` doesn't need the internet. |
| `hub` managed with **SSM**, no SSH port | The only inbound rule from the internet is **UDP 51820 from my IP**. |
| `app` has **no internet route** | The only way in or out of the private subnet is through `hub`. |
| `HubSourceDestCheck = false` | EC2 drops traffic that isn't addressed to the instance itself unless this is off. A router has to forward other people's packets. |
| IMDSv2 required | Blocks the classic SSRF path to instance credentials. |
| Private keys and `wg0.conf` written by hand | The template installs WireGuard; configuring it is the part worth learning. |

Parameters at deploy time:

![stack parameters](screenshots/01-stack-parameters.png)

`AppSshPublicKey` is my laptop's **public** SSH key (safe to share), which user data writes onto `app`. `MyIpCidr` is my public IP as a `/32`. I was on campus Wi-Fi, so many people may share that address through the university's NAT. That's acceptable, since WireGuard still requires my private key.

## Step 3: Deploying (the first attempt failed)

The first stack rolled back. Everything else had been created; `App` failed and CloudFormation cancelled the rest:

![rollback](screenshots/02-rollback-free-tier.png)

```
App   CREATE_FAILED   ... with the filter 'free-tier-eligible=true'.
      (Service: Ec2, Status Code: 400 ... HandlerErrorCode: InvalidRequest)
```

The account is on AWS's free plan, which only allows Free Tier instance types, and **`t4g.nano` isn't one**. CloudShell listed the allowed ones:

![free tier types](screenshots/03-free-tier-types.png)

I made the instance type a template parameter, defaulting to `t4g.micro`, deleted the rolled-back stack, and created it again:

![create complete](screenshots/04-create-complete.png)
![outputs](screenshots/05-stack-outputs.png)
![instances](screenshots/06-instances-running.png)

| Output | Value |
|---|---|
| `AppPrivateIp` | `10.1.1.219` |
| `HubPublicIp` | the WireGuard endpoint (an AWS address, released when the stack is deleted) |
| Instances | both `t4g.micro`, Running, **3/3 checks passed** |

## Step 4: A shell on the hub, with no SSH

The hub appeared in **Session Manager** without port 22 ever being open. The IAM role in the template is what lets it register.

![ssm](screenshots/07-ssm-session.png)

![hub checks](screenshots/08-hub-checks.png)

| Check | Result | Meaning |
|---|---|---|
| `wg --version` | `wireguard-tools v1.0.20210914` | user data installed it |
| `ip_forward` | `1` | the hub will route |
| `ip -br addr` | `ens5 10.1.0.28/24` | **the public IP isn't on the instance at all** |
| `ip route` | default via `10.1.0.1` | `.1` is the VPC router, `.2` the VPC's DNS server |
| `curl checkip.amazonaws.com` | the public IP | the internet gateway maps public ↔ `10.1.0.28`, a 1:1 NAT invisible from inside |

That last row parallels Lab 01: the hub is also behind NAT. AWS's is one-to-one, so inbound connections can reach it; `server`'s isn't.

## Step 5: Keys

Each side gets a private key that never leaves the machine and a public key handed to the other side. On the hub:

```bash
umask 077
wg genkey | tee /etc/wireguard/hub.key | wg pubkey > /etc/wireguard/hub.pub
```

![hub keys](screenshots/09-hub-keys.png)

Both files `-rw-------`, 45 bytes (a 44-character key plus a newline).

On `server`, installing WireGuard failed first. See "Where it cracked": the clock was 18 days behind. After fixing it:

![dnf works](screenshots/11-clock-fixed-dnf-works.png)

`wireguard-tools 1.0.20250521` came from RHEL 10's AppStream and pulled in `systemd-resolved` as a dependency. `server` is the lab's DNS server, so I checked that it hadn't taken over. It hadn't: it's disabled and inactive, and `/etc/resolv.conf` is still a plain file.

![server ready](screenshots/12-server-wireguard-ready.png)

The `wireguard` module is built into the RHEL 10 kernel. Loading it also loaded `udp_tunnel` (WireGuard rides on UDP) and `curve25519` (the key exchange).

## Step 6: Configuring both ends

Public keys were loaded with `read -r VAR` and pasted, instead of edited into commands. One wrong character in a key and the tunnel silently never comes up.

**Hub:**

```ini
[Interface]
Address    = 10.99.0.1/30
ListenPort = 51820
PostUp     = wg set %i private-key /etc/wireguard/hub.key

[Peer]
# server, in the homelab
PublicKey  = <server's public key>
AllowedIPs = 10.99.0.2/32, 10.0.0.0/24
```

![hub wg0](screenshots/13-hub-wg0-up.png)

- **The private key never appears in the config.** `PostUp` loads it from its file. `wg show` reporting the same public key as `hub.pub` proves the right key was loaded.
- **`AllowedIPs` does two jobs:** it's the list of source addresses accepted from this peer, *and* the routing table for traffic sent to it. `wg-quick` turned it into routes for `10.0.0.0/24` and `10.99.0.0/30`.
- No endpoint and no handshake yet. The hub can only wait for `server`.

**`server`:**

```ini
[Interface]
Address    = 10.99.0.2/30
PostUp     = wg set %i private-key /etc/wireguard/server.key

[Peer]
# hub, in AWS
PublicKey           = <hub's public key>
Endpoint            = <hub public IP>:51820
AllowedIPs          = 10.99.0.0/30, 10.1.0.0/16
PersistentKeepalive = 25
```

Plus a separate firewalld zone for the tunnel, with explicit policies in both directions, built the same way as Lab 01's `int2ext`:

```bash
firewall-cmd --permanent --new-zone=vpn
firewall-cmd --permanent --zone=vpn --add-interface=wg0
firewall-cmd --permanent --new-policy=int2vpn      # internal → vpn, ACCEPT
firewall-cmd --permanent --new-policy=vpn2int      # vpn → internal, ACCEPT
# (+ ingress/egress zone and target, one option per command)
```

![server config](screenshots/14-server-config-firewall.png)

**No masquerade on `vpn`.** Traffic between the lab and the VPC is routed as-is.

## Step 7: The tunnel comes up

```bash
systemctl enable --now wg-quick@wg0
```

![handshake](screenshots/15-tunnel-handshake.png)

| Check | Result |
|---|---|
| Active zones | `external` → enp0s3 · `internal` → enp0s8 · **`vpn` → wg0** |
| `wg0` | **`mtu 1420`**: WireGuard reserves 80 bytes of every 1500 |
| Routes | `10.1.0.0/16 dev wg0`, added from `AllowedIPs` |
| `wg show` | **`latest handshake: 6 seconds ago`**, 92 B received, 180 B sent |
| `ping 10.99.0.1` | 3/3 |

I expected campus Wi-Fi might block outbound UDP on an unusual port. It didn't.

From the hub's side, `server` shows up at a different address and port than the ones it sends from:

![hub sees nat](screenshots/16-hub-sees-nat.png)

| | Address:port |
|---|---|
| `server` sends from | `10.0.2.15:57230` |
| The hub sees | **the campus public IP:64949** |

Two NATs (VirtualBox's, then the university's) rewrote both the address and the port. The hub only knows where to reply because `server` spoke first, and keepalives keep those mappings from expiring.

## Step 8: `client` ↔ `app`, end to end

From `client`, with captures running on both sides of `server`:

![client to app](screenshots/17-client-to-app.png)

| Test | Result |
|---|---|
| `ip route get 10.1.1.219` | via `10.0.0.1`, same as any off-lab traffic |
| `ping` | 3/3, 29–61 ms |
| `curl http://10.1.1.219:8080` | **`hello from app in the AWS private subnet`** |
| `tracepath` | `10.0.0.1` → `10.99.0.1` → `10.1.1.219` **reached** |

**The same traffic, inside and outside the tunnel:**

![inside](screenshots/18-capture-inside-wg0.png)
![outside](screenshots/19-capture-outside-enp0s3.png)

| Inside (`wg0`) | Outside (`enp0s3`), same moment |
|---|---|
| `10.0.0.139 > 10.1.1.219: ICMP echo request, length 64` | `10.0.2.15.57230 > <hub public IP>.51820: UDP, length 128` |
| `HTTP: GET / HTTP/1.1` | `UDP, length 176` |
| `HTTP: HTTP/1.0 200 OK` | `UDP, length 272` |

- **Inside: real addresses, no NAT.** In Lab 01, this traffic left `enp0s3` as `10.0.2.15`.
- **Outside: only UDP between `server` and the hub.** Addresses, ICMP, and HTTP are all encrypted.
- **The sizes follow one rule:** pad the inner packet to a multiple of 16, then add 32 bytes of WireGuard header and authentication tag.

| Inner packet | Padded | + 32 | Seen outside |
|---|---|---|---|
| ping, 84 bytes | 96 | 128 | ✅ 128 |
| SYN, 60 bytes | 64 | 96 | ✅ 96 |
| ICMP error, 576 bytes | 576 | 608 | ✅ 608 |
| tracepath probe, 1420 bytes | 1420 | 1452 | ✅ 1452 |

- `length 32` packets with no inner traffic behind them are keepalives.

## Step 9: Inside `app`

`app` has no public IP, so the only way in is through the tunnel, using `server` as a jump host:

```powershell
ssh -J server ec2-user@10.1.1.219
```

![inside app](screenshots/20-inside-app.png)

| Check | Result | Meaning |
|---|---|---|
| Login | no password | the key from `AppSshPublicKey`, installed by user data |
| `ip_default_ttl` | **127** | explains the odd TTL (below) |
| `ens5` | `10.1.1.219/24`, **mtu 9001** | jumbo frames inside the VPC |
| Web server log | `10.0.0.139 - - [03/Dec/2026 20:04:23] "GET / HTTP/1.1" 200` | **the app logged `client`'s real lab address** |
| `curl checkip` | `no internet (expected)` | the private subnet has no way out |

The log line (20:04:23 UTC) and the tcpdump line (15:04:23 EST) are the same request seen from both ends, matching to the second, because both machines keep accurate time.

---

## Investigation

**1. Why TTL 125?** Replies from `app` reached `client` with TTL **125**. Linux usually starts at 64, which after two routers would be 62. On `app`, `net.ipv4.ip_default_ttl = 127`: Amazon Linux 2023 starts at 127, and the hub and `server` each subtract one. It also skews tracepath's "back 4" estimate, which guesses return hops from common starting TTLs.

**2. Path MTU discovery works across the tunnel.** tracepath started at `pmtu 1500` and learned **`pmtu 1420`** at hop 2. `server` couldn't fit the probe into `wg0`, so it sent `client` "fragmentation needed," the same mechanism as Lab 01's Challenge 4, now happening on its own.

**3. A mismatch waiting to matter.** In the HTTP handshake, `client` advertised `mss 1460` and `app` advertised **`mss 8961`** (its 9001 MTU minus 40). Both are bigger than the tunnel holds. A small request is fine; a large transfer depends entirely on "fragmentation needed" reaching the sender. That's the next challenge.

---

## Where it cracked

### `t4g.nano` isn't allowed on a free-plan account
**Symptom:** the stack rolled back; `App` failed with a 400 mentioning `free-tier-eligible=true`, and every other failure just said "Resource creation cancelled."
**Cause:** the account's free plan only launches Free Tier instance types. `t4g.nano` is cheaper than `t4g.micro` but isn't on the list.
**Fix:** `aws ec2 describe-instance-types --filters Name=free-tier-eligible,Values=true` in CloudShell; made `InstanceType` a parameter defaulting to `t4g.micro`; deleted the rolled-back stack (a `ROLLBACK_COMPLETE` stack can't be reused) and created it again.
**Lesson:** in a rollback, find the one resource that actually failed; the rest are side effects. And the account's plan is part of the environment, just like the region.

### The clock was 18 days behind, and this time it broke TLS
**Symptom:** `dnf install wireguard-tools` failed:
![clock](screenshots/10-clock-breaks-dnf.png)
```
The system clock is skewed. There is a time difference of 1628562.0 seconds
Curl error (91): SSL server certificate status verification FAILED ... [OCSP response has expired]
```
**Cause:** 1,628,562 seconds is 18.8 days. The SSH banner showed the last login as **Nov 14**: `server` had been resumed from a saved state again, with its clock still on that date. The certificate status (OCSP) response from Red Hat's CDN is only valid for a window around "now," and `server`'s "now" was weeks off, so TLS rejected it.
**Why chrony didn't fix it:** the quick checks set `makestep 1.0 -1`, which lets chrony jump the clock, but only after a fresh measurement. After a resume, its next poll can be minutes away.
**Fix:** `chronyc burst 4/4` (four measurements right away), then `chronyc makestep` → `200 OK`, correct date, and `dnf` worked immediately.
**Lesson:** this is the second time saving VM state cost me. The quick checks predicted that a wrong clock would break TLS; this time it did. Now the VMs get shut down, not saved.

---

## Takeaways

- **A VPN is just routing plus a firewall zone.** The tunnel itself was two short config files; the work was routes on both ends, `AllowedIPs`, AWS's route table and source/dest check, and a firewalld zone for `wg0`.
- **The side behind NAT has to speak first,** and keep speaking (`PersistentKeepalive`) so the NATs remember it.
- **Encryption hides everything but the endpoints.** Outside the tunnel, the internet sees only UDP between two addresses and packet sizes, and even those sizes are predictable.
- **Least exposure is achievable:** one UDP port, from one IP, no SSH, no public IP on the app, and the app has no internet route at all.
- **Infrastructure as code makes teardown routine:** the whole AWS side is one stack to create and one click to delete.

---

## Teardown

```bash
# server: stop keepalives to a hub that's about to disappear (stays enabled for next time)
sudo systemctl stop wg-quick@wg0
```
Then CloudFormation → `vpn-lab` → **Delete**. Next session, the hub comes back with a **new public IP and new keys**, so `server`'s `wg0.conf` needs both updated.

---

## Still unfinished

- [ ] Challenge 1: source/dest check back on
- [ ] Challenge 2: remove the VPC route back to the lab
- [ ] Challenge 3: no keepalive, and measure how long the NATs remember
- [ ] Challenge 4: a large download from `app` (MSS 8961 vs. a 1420-byte tunnel)
- [ ] Challenge 5: overlapping address ranges
- [ ] Challenge 6: allowlisting by IP, then changing networks
- [ ] Make `server`'s tunnel config easy to update when the hub's IP and key change
