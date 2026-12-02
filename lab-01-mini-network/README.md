# Lab 01: Small Network

Two RHEL 10.2 VMs, where one is the other's entire network. Built by hand, then broken on purpose one piece at a time.

← [homelab](../)

---

## What this lab is

`client` boots with no network configuration and gets everything from `server`:

- an IP address over **DHCP** (dnsmasq)
- name lookups through **DNS** (dnsmasq, `lab.internal`)
- internet access through **routing and NAT** (firewalld zones + a forwarding policy)

It's a small version of what a home router does.

```
     Internet
        │
 VirtualBox NAT
        │
   ┌────┴─────┐  enp0s3 10.0.2.15   (external zone, masquerade)
   │  server  │
   └────┬─────┘  enp0s8 10.0.0.1    (internal zone, dnsmasq)
        │   labnet 10.0.0.0/24
   ┌────┴─────┐
   │  client  │  enp0s3 10.0.0.139  (DHCP reservation, default via 10.0.0.1)
   └──────────┘
```

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The build**](lab1.md) | VMs, cloning, `nmcli`, firewalld zones and policy, dnsmasq, verification with `dig`, `curl`, `tracepath` | A clone carries hidden identity: hostname, machine ID, registration, MAC, SSH host keys |
| [**Challenge 1:** Remove forwarding](challenge1.md) | Disable the `int2ext` policy and trace where packets stop | **Reject vs. drop:** rejected traffic fails instantly (40 ms); the firewall log shows exactly why |
| [**Challenge 2:** Turn off NAT](challenge2.md) | Disable masquerade and watch the source address on both sides of `server` | **Routing gets packets out; NAT gets replies back.** Silent failures time out (10 s) |
| [**Challenge 3:** Packet loss](challenge3.md) | Add loss with `netem` and watch TCP struggle | **Loss hurts far more than its percentage:** 10% loss made a 2 MB download ~230× slower, and 91% of one transfer was spent stalled on retransmission timeouts |
| [**Challenge 4:** MTU mismatch](challenge4.md) | Shrink the path MTU, then drop the ICMP that reports it | **Blocking ICMP turns an error into a hang.** A post-quantum TLS ClientHello fell into the black hole; MSS clamping fixed it (15 s timeout → 0.19 s) |
| [**Quick checks**](quick-checks.md) | Eleven loose ends: host keys, MAC, DHCP reservation, chrony, rsyslog, SSH keys, `rp_filter`, offloading | **Hidden state:** a clone's copied identities, a clock 5 days behind, and GRO explaining "impossible" packet sizes |

---

## Skills practiced

- **Linux:** `nmcli`, `firewall-cmd`, `sysctl`, `systemctl`, systemd drop-ins, `journalctl`, `vi` and `nano`, SSH jump hosts
- **Networking:** DHCP (full exchange vs. lease renewal, reservations), DNS forwarding, routing, NAT and connection tracking, ICMP error types, MTU and fragmentation, path MTU discovery, MSS clamping, TCP retransmission behavior
- **Troubleshooting:** packet captures on both sides of a router, decoding kernel firewall logs, kernel counters (`nstat`), reading curl error codes, testing reboots, control runs to confirm a cause
- **Services:** nftables, `netem`, chrony (lab time source), rsyslog (central logging), SSH keys and jump hosts

---

## The best cracks

The full list is in each writeup. These taught the most:

- **It worked until I rebooted.** dnsmasq started before `enp0s8` existed. Fixed with `bind-dynamic` and a systemd ordering override. The packaged unit file had a comment suggesting the same fix.
- **`1.1.1.1` became `1.1.1.0`.** A stray keypress in vi. DNS kept working through backup resolvers, so the only clue was a line in the logs.
- **The wildcard that wouldn't expand.** `sudo rm internal-*.lease` failed because *my* shell expands `*` before `sudo` runs, and my user can't read the directory.
- **Empty captures.** I pinged before the captures were running. Now I start captures first, and confirm they work with a ping to `server` before trusting an empty result.
- **Changing an MTU froze the network card.** Setting `enp0s3` to 1200 hung VirtualBox's emulated e1000 (`Detected Tx Unit Hang`) and took every SSH session with it. Now I change the route's MTU instead of the card's.
- **The handshake fell into the black hole first.** OpenSSL 3.5's post-quantum key share makes the TLS ClientHello bigger than one small packet, so the very first data packet was the one that disappeared.
- **The clock was 5 days behind.** A VM resumed from a saved state kept its old time, and chrony won't jump the clock by default after startup. Found only because a log timestamp looked wrong.

---

## Status

- [x] Build: DHCP, DNS, routing, NAT
- [x] Full DHCP exchange captured
- [x] Challenge 1: forwarding
- [x] Challenge 2: NAT
- [x] Challenge 3: packet loss
- [x] Challenge 4: MTU mismatch
- [x] Quick checks: identity cleanup, DHCP reservation, NTP, central logging, SSH keys

---

## Files

```
lab-01-mini-network/
├── README.md        ← you are here
├── lab1.md          the build
├── challenge1.md    remove forwarding (+ the boot-time race)
├── challenge2.md    turn off NAT
├── challenge3.md    packet loss with netem
├── challenge4.md    MTU mismatch, PMTUD and black holes
├── quick-checks.md  eleven loose ends (+ the 5-day clock)
└── screenshots/     00–92
```
