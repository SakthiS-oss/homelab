# Lab 03, Challenge 1: Failover, hold timers vs BFD

> Break the primary tunnel the way real paths die: silently. With default BGP, traffic disappeared into a dead tunnel for **158 seconds** while BGP reported everything was fine. With BFD, the failure was detected in **0.301 seconds** and traffic was back in about one.

← [Lab 03](README.md) · Previous: [Build](build.md)

---

**Goal:** measure how long the network from the [build](build.md) takes to move traffic from wg0 (primary) to wg1 (backup) when wg0 fails, then make that fast.

```
 client ──► server ══ wg0 (primary) ══╳══► hub ──► app 10.1.1.24
                   ╚═ wg1 (backup) ═══════►
            AS 65001                       AS 65002
```

## Results

| | Default BGP | BGP + BFD |
|---|---|---|
| What noticed the failure | BGP hold timer (180 s) | BFD, 100 ms × 3 |
| Failure detected after | ~150 s | **0.301 s** (from the packet capture) |
| Traffic outage, measured by ping | **158.4 s** | **≈ 1.0 s** |
| Why BGP reset the session | `Hold Timer Expired` | `BFD down initiated` |
| Backup session (wg1) | unaffected | unaffected |

---

## How the failure is created

Taking wg0 down with `ip link set wg0 down` would be cheating: the kernel notices immediately, deletes the connected route, and FRR reacts at once. Real path failures (a cut fiber, a dead upstream, a blackholing middlebox) are silent. The interface stays up and packets just stop arriving.

So the failure is a pair of nftables rules on `server` that drop wg0's encrypted UDP in both directions, leaving wg1 (UDP 51821) alone:

```bash
sudo nft add table inet failtest
sudo nft add chain inet failtest out '{ type filter hook output priority 0; }'
sudo nft add chain inet failtest in  '{ type filter hook input priority 0; }'
sudo nft add rule inet failtest out udp dport 51820 drop
sudo nft add rule inet failtest in  udp sport 51820 drop
```

Removing the table (`sudo nft delete table inet failtest`) heals the path.

The outage is measured from `client` with a timestamped ping every 0.5 s (`ping -D -O -i 0.5`, where `-O` prints a line for every missed reply). An `awk` one-liner takes the gap between the last reply before the break and the first reply after it:

```bash
awk '/bytes from/{gsub(/[\[\]]/,"",$1); t=$1; if(gap){printf "outage: %.1f s\n", t-last; gap=0} last=t} /no answer/{gap=1}' ~/ping-default.txt
```

---

## Test 1: default timers

FRR's `traditional` profile (the build) sends a BGP keepalive every **60 s** and declares a neighbor dead after **180 s** of silence.

Baseline, then the break at **01:04:29**:

![curl](screenshots/challenge1/01b-curl-app.png)
![baseline](screenshots/challenge1/01c-ping-baseline.png)
![break](screenshots/challenge1/01d-break-applied.png)

### The black hole

Every ping is lost:

![no answer](screenshots/challenge1/01e-blackhole-no-answer.png)

But BGP still routes into wg0, because as far as BGP knows, nothing has happened yet:

![still wg0](screenshots/challenge1/01f-blackhole-route-still-wg0.png)
![still wg0 at 2.5 min](screenshots/challenge1/01g-still-wg0-2min.png)

This is the core problem. For two and a half minutes the routing table was confidently wrong, and nothing on the server flagged it.

### Failover

![wg1](screenshots/challenge1/01h-failover-to-wg1.png)
![hold timer expired](screenshots/challenge1/01i-hold-timer-expired.png)
![158 s](screenshots/challenge1/01j-outage-158s.png)

| Event | Time |
|---|---|
| wg0 broken | 01:04:29 |
| server's hold timer expires → `Notification sent (Hold Timer Expired)` | ≈ 01:07:00 |
| traffic flows again over wg1 | 158.4 s after the last good reply |

Why ~150 s and not exactly 180: the hold timer counts from the **last keepalive received**, and keepalives arrive every 60 s, so the timer runs out 120–180 s after the break depending on where in the keepalive cycle it happened. The ping outage runs a little longer than the server's detection because **both ends run their own hold timer**. Traffic only works once the hub has also moved its return path to wg1.

### A one-minute outage is invisible

An earlier, accidental run broke wg0 for about a minute before I removed the rules. Afterward the session showed `00:03:32` up — it **never dropped**:

![survived](screenshots/challenge1/01a-session-survives-1min-outage.png)

Any failure shorter than the hold timer is never seen by BGP at all. Traffic is simply black-holed for its whole duration.

---

## Test 2: BFD

BFD (Bidirectional Forwarding Detection) is a separate, tiny hello protocol whose only job is to answer "is the path to my neighbor working?" BGP registers with it and tears the session down the moment BFD says no.

**server** (FRR 10.6):
```
bfd
 profile fast
  transmit-interval 100
  receive-interval 100
  detect-multiplier 3
!
router bgp 65001
 neighbor 10.99.0.1 bfd profile fast
 neighbor 10.99.0.5 bfd profile fast
```

**hub** (FRR 8.4): the same profile, applied to `neighbor 10.99.0.2` and `neighbor 10.99.0.6`.

100 ms × 3 means: if three consecutive packets (300 ms) go missing, the path is down. BFD runs on UDP 3784, which the `vpn` firewalld zone already allowed in the build.

![config](screenshots/challenge1/02a-server-bfd-config.png)
![peers up](screenshots/challenge1/02b-bfd-peers-up.png)
![pre-test](screenshots/challenge1/02c-pre-test-on-wg0.png)

Same break, at **01:14:40**:

![break](screenshots/challenge1/02d-break-applied.png)
![1 s](screenshots/challenge1/02e-outage-1s.png)
![bfd down](screenshots/challenge1/02g-bfd-down-initiated.png)

| | |
|---|---|
| BFD peer `10.99.0.1` | `down` |
| BFD peer `10.99.0.5` (wg1) | still `up` |
| `Last reset` | **`BFD down initiated`** |
| route | `via 10.99.0.5 dev wg1` |
| ping outage | **≈ 1.0 s** |

The ping fires every 0.5 s, so "1.0 s" means about two lost replies: the true outage is somewhere between 0.5 and 1.0 s.

---

## The capture: 0.301 s

`tcpdump -i any -w bfd-failover.pcap 'udp port 3784 or tcp port 179'` ran on `server` during Test 2 (3,746 packets, saved as [`captures/bfd-failover.pcap`](captures/bfd-failover.pcap)):

![capture](screenshots/challenge1/02f-capture.png)

Healthy: BFD control packets in both directions about every 100 ms, `State: Up`:

![healthy](screenshots/challenge1/03b-wireshark-healthy.png)

The moment of detection. Filter `bfd.diag != 0 && ip.src == 10.99.0.2`:

![down](screenshots/challenge1/03c-wireshark-detection-expired.png)

The hub's last packet that made it through. Filter `bfd && ip.src == 10.99.0.1 && frame.time_relative < 66.778160`:

![last hub](screenshots/challenge1/03d-wireshark-last-hub-packets.png)
![last hub packet](screenshots/challenge1/03e-last-hub-packet.png)

| Packet | Time (s) | What |
|---|---|---|
| 3022 | 66.476815 | last BFD packet from the hub over wg0 |
| 3032 | 66.778160 | server: `Diag: Control Detection Time Expired, State: Down` |
| | **0.301** | detection time, exactly 3 × 100 ms |

The remaining ~0.7 s of the outage is BGP withdrawing the route, `zebra` installing the wg1 path on both ends, and the ping's 0.5 s resolution.

One more detail visible in the capture: after declaring the session down, the server keeps sending `State: Down` packets, but **about once a second** instead of every 100 ms. BFD deliberately slows down while a session is down, so a dead path isn't hammered with hellos.

### Restored

![server](screenshots/challenge1/04a-restored-server.png)
![hub](screenshots/challenge1/04b-restored-hub.png)

Removing the nftables table brings wg0's BFD and BGP sessions back, and the route returns to wg0 because of the local-preference policy from the build. The wg1 session stayed up for **23 minutes** through both tests without a single reset.

### The tradeoff

100 ms × 3 is aggressive for a tunnel over the public internet. Any 300 ms burst of loss or jitter would now tear down BGP and reroute traffic: a false positive that causes the outage it's meant to prevent, and on a flaky link, a session that flaps. Over WAN links, intervals of 300 ms or more are common, often with dampening. Inside a data center, 50 ms is normal. The right number depends on how bad the path's worst normal moment is.

**Update:** this happened in [Lab 04](../lab-04-automation/build.md#the-backup-failed-too). On a cellular connection both tunnels flapped, and the timers went to 300 ms × 3.

---

## Where it cracked

### Changing one parameter replaced both instances

Resuming the lab meant updating one stack parameter, `MyIpCidr`, because my campus IP had changed. Afterward, the tunnel wouldn't come up. The investigation went outside in:

| Check | Result | Meaning |
|---|---|---|
| `show bgp summary` | both neighbors `Connect`, 0 messages | nothing reaching the hub |
| `wg show` | endpoint still the old hub IP, **0 B received** | expected after a restart; fixed |
| `wg show` again | right endpoint, still 0 B received | not the endpoint |
| `curl checkip.amazonaws.com` | matches `MyIpCidr` | not the security group |
| `tcpdump` **on the hub** | handshake packets arriving, **no replies** | the hub receives but doesn't answer |
| EC2 console | **new instance ID, new private IP** | it's not the same hub |

![connect](screenshots/challenge1/00a-bgp-stuck-connect.png)
![old endpoint](screenshots/challenge1/00b-old-endpoint-nothing-received.png)
![new endpoint](screenshots/challenge1/00c-new-endpoint-still-no-handshake.png)
![hub tcpdump](screenshots/challenge1/00d-hub-tcpdump-packets-arrive.png)
![new instance](screenshots/challenge1/00e-hub-is-a-new-instance.png)

**Cause:** the template takes AMIs from SSM public parameters (`.../ubuntu/server/24.04/stable/current/...`, `ami-amazon-linux-latest/...`). CloudFormation **re-resolves those on every stack update**, not just at creation. Canonical and Amazon had published newer images since the stack was created, so the `ImageId` changed, and a changed `ImageId` means replacement. Both instances were rebuilt from scratch: no WireGuard keys, no tunnels, no FRR config, and a new private IP for the app (`10.1.1.162` → `10.1.1.24`).

**Fix:** rebuilt the hub (new key pair, both tunnels, full FRR config in one paste), then updated the hub's public key on the server:

![recovered](screenshots/challenge1/00f-recovered.png)

**Prevention:** [`frr-lab.yaml`](frr-lab.yaml) now has `HubAmiId` and `AppAmiId` parameters and outputs the AMIs in use (`HubAmiInUse`, `AppAmiInUse`). Leave them empty to create the stack, and fill them in before any update so `ImageId` can't change underneath.

**Lesson:** in infrastructure as code, "update one parameter" can mean "replace the server." Always check what an update will replace before applying it. CloudFormation's change sets show exactly this. And the packet capture on the far end is what turned "the tunnel's broken" into "the tunnel endpoint is a different machine."

### tcpdump decoded BFD as a different protocol

Reading the capture back with `tcpdump -v` couldn't find any `State: Down` packets:

![misdecode](screenshots/challenge1/03a-tcpdump-misdecodes-bfd.png)

The hub sends BFD from source port **49152**, which tcpdump also associates with Broadcom's `BCM-LI-SHIM` protocol, and that decoder claimed the packets before the BFD decoder saw them. The data was all there; tcpdump just printed it as the wrong protocol. Wireshark dissects UDP 3784 as BFD and showed every state change correctly.

**Lesson:** when a decoder shows nothing, check whether it's decoding the right protocol before concluding the packets aren't there.

### FRR on RHEL logged nothing about any of this

`journalctl -u frr` showed daemon startup lines but not a single BGP or BFD event, even though sessions went down and came back twice. Wherever this build sends those messages, it isn't the journal, and so it isn't the rsyslog collector from Lab 01 either. Everything in this lab comes from `show` commands and the packet capture instead. **Open:** find where FRR is writing (or set `log syslog informational` in `frr.conf`) so the next failure leaves a record in the central log.

**Update:** closed in [Lab 04](../lab-04-automation/build.md#frr-wasnt-logging-anything). FRR's config had no logging lines at all; adding them put every BGP and BFD event in the journal.

---

## Still unfinished

- [x] ~~Find out why FRR logs no BGP or BFD events~~ ([Lab 04](../lab-04-automation/build.md#frr-wasnt-logging-anything))
- [ ] Challenge 2: run OSPF over the same tunnels and compare it with BGP
