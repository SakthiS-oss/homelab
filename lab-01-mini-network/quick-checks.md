# Lab 01: Quick checks and fixes

> Eleven small loose ends from Lab 01. Most took a few minutes. One turned up a clock that was five days behind.

← [Lab 01](README.md) · Previous: [Challenge 4](challenge-4-mtu.md)

---

| # | Item | Result |
|---|---|---|
| 1 | 1500-byte ping from `server` | ✅ the limit is VirtualBox NAT's, not the lab's |
| 2 | Regenerate `client`'s SSH host keys | ✅ |
| 3 | Regenerate `client`'s MAC | ✅ `08:00:27:22:09:49` |
| 4 | DHCP reservation for `client` | ✅ 10.0.0.139 on the first boot |
| — | **`server`'s clock was 5 days behind** | ✅ found by accident, fixed |
| 5 | dnsmasq's upstream DNS | ✅ was using UMD's DNS too; now only 1.1.1.1 |
| 6 | `rp_filter` | ✅ explained, but **2 drops I can't account for** |
| 7 | Offloading | ✅ GRO caused Challenge 4's oversized packets |
| 8 | Clamped SYN on `enp0s3` | ✅ `mss 1160` going out |
| 9 | chrony: `server` as the lab's time source | ✅ |
| 10 | rsyslog: `client` logs to `server` | ✅ |
| 11 | SSH keys from Windows | ✅ `ssh server`, `ssh client` |

---

## 1. Where the 1500-byte limit lives

In Challenge 4, after cleanup, a 1500-byte DF ping from `client` to 1.1.1.1 got `Destination Host Unreachable` from **10.0.2.2**, while Windows pinged fine at 1500. Same test from `server`, with no forwarding involved:

![server 1500 ping](screenshots/80-qc-server-1500-ping.png)

| Ping to 1.1.1.1 (DF set) | From `server` |
|---|---|
| 1500 bytes | ❌ `From 10.0.2.2 ... Destination Host Unreachable` |
| 1428 bytes | ✅ 1408 bytes back, TTL 49 |

Same result as `client`, so it's VirtualBox NAT's ping relay, not anything in the lab. The replies come back with **TTL 49, the same as Windows**, which fits VirtualBox relaying pings through the host. `client` saw 48 because `server` adds one routing hop.

## 2. `client`'s own SSH identity

The clone had copied `server`'s SSH host keys (Challenge 1, "The clone shared server's SSH identity").

```bash
sudo rm /etc/ssh/ssh_host_*
sudo ssh-keygen -A          # generating new host keys: RSA ECDSA ED25519
sudo systemctl restart sshd
```

Then `ssh-keygen -R 10.0.0.139` on Windows and reconnect:

![ssh host keys](screenshots/32-ssh-host-keys.png)

```
ED25519 key fingerprint is SHA256:+TiNVKRrDS9bHOuH1f9zUHta+JDYaZEMNGzpncsvLsk.
This key is not known by any other names.
```

Before, that line said the key was also known as `[127.0.0.1]:2222` (`server`). Now the two machines can be told apart.

The login banner also said `https://client.lab.internal:9090/`, so `client`'s name was already resolving inside the lab. dnsmasq registers the hostname a client sends in its DHCP request. The reservation in step 4 was about keeping the **address** stable.

## 3. `client`'s own MAC

`client` had the same MAC as `server`'s `enp0s3` (`08:00:27:c7:d2:b0`). Harmless on separate networks, but it's another copied identity, and the DHCP reservation should be keyed to something unique. With `client` powered off:

```powershell
VBoxManage modifyvm "RHEL 1" --macaddress1 auto
VBoxManage showvminfo "RHEL 1" --machinereadable | Select-String "macaddress1"
# macaddress1="080027220949"
```

![new mac](screenshots/81-qc-new-mac.png)

That's the fifth piece of copied identity fixed: machine ID, registration, SSH host keys, and now the MAC.

## 4. A fixed address for `client`

dnsmasq won't hand out an address that's still leased to a different MAC, so the old lease had to go first:

```bash
echo 'dhcp-host=08:00:27:22:09:49,client,10.0.0.139' | sudo tee -a /etc/dnsmasq.d/lab.conf
sudo dnsmasq --test                        # syntax check OK
sudo systemctl stop dnsmasq
sudo sed -i '/08:00:27:c7:d2:b0/d' /var/lib/dnsmasq/dnsmasq.leases
sudo systemctl start dnsmasq
```

Then I booted `client`:

![dhcp reservation](screenshots/82-qc-dhcp-reservation.png)

```
DHCPDISCOVER(enp0s8) 10.0.0.139 08:00:27:22:09:49
DHCPOFFER(enp0s8)    10.0.0.139 08:00:27:22:09:49
DHCPREQUEST(enp0s8)  10.0.0.139 08:00:27:22:09:49
DHCPACK(enp0s8)      10.0.0.139 08:00:27:22:09:49 client
```

The new MAC got the reserved address on its very first boot, and `dig +short client.lab.internal @10.0.0.1` returned `10.0.0.139`.

## Where it cracked: the clock was 5 days behind

The DHCP log above is stamped **`Nov 09 13:32`**. It was November 14.

![clock](screenshots/83-qc-clock-5-days-behind.png)

```
System clock synchronized: no
               RTC time: Mon 2026-11-09 18:33:40
System time     : 448030.500000000 seconds slow of NTP time
```

448,030 seconds is 5 days, 4 hours, 27 minutes. chrony **knew** the right time (`Ref time (UTC) : Sat Nov 14 23:00:24 2026`) and still wasn't fixing it:

- **RHEL's chrony only jumps the clock during its first 3 updates after starting** (`makestep 1.0 3`). After that it slews, speeding the clock up slightly until it catches up. That's safer on production machines, because a sudden jump can confuse running programs.
- **Slewing 5 days would take roughly two months** at chrony's default maximum rate.
- **Even the VM's hardware clock (RTC) said November 9.**

**Fix:** `sudo chronyc makestep` → `200 OK`, `Sat Nov 14 06:01:08 PM EST 2026`.

**Cause (likely):** `server` had been resumed from a saved state, not booted. A resumed VM picks up its clock where it paused. The evidence: `client` had just been **fully powered off** for the MAC change, booted fresh, and its clock was correct (`System clock synchronized: yes`). Same lab, same afternoon, and the only difference was how each VM was started. Not proven, but it fits.

**Knock-on effects I saw:**
- The DHCP lease from step 4 was stamped with the wrong clock, so it looked expired right after the fix. Harmless, since the reservation hands back the same address on renewal.
- SSH's "Last login" on `server` still said `Mon Nov 9` later in the day, because the logins were recorded while the clock was wrong.

**Lesson:** a wrong clock hides well. Nothing broke; it only showed up because a log timestamp looked off. Logs, TLS certificates, and anything that compares times across machines quietly depend on it. Step 9 makes sure it can't drift this far again.

## 5. dnsmasq was asking UMD too

In Challenges 1 and 4, `server` sent `udp port ... unreachable` back to **both** 1.1.1.1 and 128.8.76.2, but `lab.conf` only lists `server=1.1.1.1`. The DHCP log from step 4 showed why:

```
reading /etc/resolv.conf
using nameserver 1.1.1.1#53
using nameserver 128.8.74.2#53
using nameserver 128.8.76.2#53
using nameserver fd17:625c:f037:2::3#53
```

Without `no-resolv`, dnsmasq **also** uses every server in `/etc/resolv.conf`, which `server` gets from VirtualBox NAT, which gets it from whatever network my laptop is on: two UMD servers on campus, and an IPv6 address in VirtualBox NAT's range. So the lab's DNS behavior depended on where I was sitting.

```bash
echo 'no-resolv' | sudo tee -a /etc/dnsmasq.d/lab.conf
sudo dnsmasq --test
sudo systemctl restart dnsmasq
```

![no-resolv](screenshots/84-qc-dnsmasq-no-resolv.png)

```
Nov 14 18:02:25 server dnsmasq[3236]: using nameserver 1.1.1.1#53
```

Only 1.1.1.1 now. From `client`, `example.com` still resolves (two Cloudflare addresses) and `server.lab.internal` still returns `10.0.0.1`.

That explains Challenge 1's "stray line": dnsmasq sent each query to several upstreams, kept the first answer, and closed the port, so the late replies got `port unreachable`.

`hostname -f` now also says just `server` instead of `server.umd.edu`. I can't credit `no-resolv` for that, though. dnsmasq answers `client`'s lookups, not `server`'s own. **Cause unclear; no longer reproduces.**

## 6. `rp_filter`, and where "strict" comes from

`rp_filter` is reverse path filtering: drop a packet if the reply to its source wouldn't leave through the interface it arrived on. It's an anti-spoofing check.

| Value | Meaning |
|---|---|
| 0 | off |
| 1 | strict: the route back must use the **same** interface |
| 2 | loose: the source just has to be reachable through **some** interface |

The kernel uses the **higher** of `all` and the interface's own value.

![rp_filter values](screenshots/85-qc-rp-filter-values.png)

| Setting | Value |
|---|---|
| `all` | 0 |
| `default` | 1 |
| `enp0s3` | 1 |
| `enp0s8` | 1 |

So both interfaces are effectively strict, but not because of `all`. Reloading sysctl showed the values being set **twice**, first to 2 and then to 1:

![rp_filter files](screenshots/86-qc-rp-filter-files.png)

```
/usr/lib/sysctl.d/50-default.conf:25:  net.ipv4.conf.default.rp_filter = 2
/usr/lib/sysctl.d/50-default.conf:26:  net.ipv4.conf.*.rp_filter = 2
/usr/lib/sysctl.d/50-default.conf:27:  -net.ipv4.conf.all.rp_filter
/usr/lib/sysctl.d/50-redhat.conf:5:    net.ipv4.conf.default.rp_filter = 1
/usr/lib/sysctl.d/50-redhat.conf:6:    net.ipv4.conf.*.rp_filter = 1
/usr/lib/sysctl.d/50-redhat.conf:7:    -net.ipv4.conf.all.rp_filter
```

- **systemd's file sets loose (2); Red Hat's overrides it with strict (1).** Files are applied in name order, and `50-redhat` sorts after `50-default`.
- **The `-net.ipv4.conf.all.rp_filter` lines are exclusions:** "don't let the `*` wildcard touch `all`." That's why `all` stays 0.
- **Why leave `all` at 0?** Because the kernel takes the higher value. If `all` were 1, no single interface could ever be relaxed to loose or off. Leaving it at 0 keeps each interface adjustable on its own.

It never caused trouble here because every route is symmetric: `client`'s traffic arrives on `enp0s8`, and the route back to 10.0.0.0/24 leaves on `enp0s8`. It would matter with multiple uplinks, policy routing, or possibly the WireGuard tunnel in Lab 02.

### Two drops I can't explain

```
TcpExtIPReversePathFilter    2
```

I expected 0. These drops aren't logged by default, so I turned on `log_martians`:

```bash
sudo sysctl -w net.ipv4.conf.all.log_martians=1
```

After the rest of the quick checks, still `2` and no `martian` lines in the kernel log. So both drops happened **before** logging was on: sometime between boot and step 6. Possible causes are traffic during boot before routes existed, or something around the clock jump. Neither is verified. (`log_martians` is temporary and resets on reboot.)

### Two smaller mistakes
- My first grep, `nstat -az | grep -i rpfilter`, matched `TcpExtArpFilter`, which belongs to a different setting (`arp_filter`). The real counter's name doesn't contain "rpfilter" at all.
- `sysctl --system 2>&1 | grep` printed every `Applying` line first and every value after, so I couldn't tell which file set what. The two kinds of lines go to different output streams (stderr and stdout), and in a pipe they're buffered separately. Grepping the files directly worked.

## 7. Where Challenge 4's giant packets came from

Challenge 4 captured TCP packets of 1608 and 7340 bytes on a 1500-byte network, all on `server`'s `enp0s8`, coming from `client`.

![offload settings](screenshots/87-qc-offload-settings.png)

| Feature | `client` enp0s3 | `server` enp0s8 |
|---|---|---|
| TSO / GSO (merge on **send**) | on | on |
| GRO (merge on **receive**) | not checked | **on** |
| LRO | not checked | off [fixed] |

Two possible explanations: `server`'s GRO merged normal packets after they arrived, or VirtualBox passed `client`'s large TSO chunks through unsplit. To tell them apart, I turned GRO off on `server`, uploaded 1 MB from `client`, captured anything over 1600 bytes, then repeated with GRO back on:

![gro test](screenshots/88-qc-gro-test.png)

| GRO on `server` | Upload | Packets > 1600 bytes captured |
|---|---|---|
| off | 1 MB in 0.35 s | **none** |
| on (control) | 1 MB in 0.36 s | right away: 1568, 2920, 4380, 5840, 7300 |

**GRO caused it.** `client` sent normal 1500-byte packets, and `server`'s kernel merged them before tcpdump saw them. **tcpdump on a receiving interface shows packets after GRO, not as they were on the wire.**

The control run mattered. An empty capture alone could have meant a bad filter (that's what happened with the first capture in Challenge 2).

The merged sizes are multiples of **1460**, not the 1448 I predicted. 1448 would apply with TCP timestamps, which use 12 bytes of every segment, but VirtualBox NAT's SYN-ACK offers no timestamps (seen in Challenge 4), so each segment carries the full 1460. The 1568 one is the TLS ClientHello again.

## 8. The clamp works in both directions

Challenge 4 only captured `enp0s8`. This time I added just the clamp (no route MTU change, no black hole) and captured `enp0s3`:

![clamp on enp0s3](screenshots/89-qc-clamp-enp0s3.png)

```
10.0.2.15.50306 > 104.20.23.154.https: Flags [S],  ... options [mss 1160, ...]
104.20.23.154.https > 10.0.2.15.50306: Flags [S.], ... options [mss 1460]
```

| Interface | SYN | SYN-ACK |
|---|---|---|
| `enp0s8` (Challenge 4) | `mss 1460` (before the hook) | `mss 1160` (after) |
| `enp0s3` (now) | **`mss 1160`** (after) | `mss 1460` (before) |

The outgoing SYN shows both rewrites at once: the source is `10.0.2.15` (NAT) and the MSS is 1160 (the clamp). **Where you capture decides which version of the packet you see.** Table deleted afterward; only `table inet firewalld` left.

## 9. `server` keeps the lab's time

```bash
# server
sudo sed -i 's/^makestep .*/makestep 1.0 -1/' /etc/chrony.conf
echo 'allow 10.0.0.0/24' | sudo tee -a /etc/chrony.conf
sudo systemctl restart chronyd
sudo firewall-cmd --permanent --zone=internal --add-service=ntp
sudo firewall-cmd --reload

# client
sudo sed -i 's/^\(pool .*\)/# \1/' /etc/chrony.conf
sudo sed -i 's/^makestep .*/makestep 1.0 -1/' /etc/chrony.conf
echo 'server 10.0.0.1 iburst' | sudo tee -a /etc/chrony.conf
sudo systemctl restart chronyd
```

![chrony](screenshots/90-qc-chrony.png)

| | Result |
|---|---|
| `server` | synced to a pool server, stratum 5, **45 µs** off true time |
| `client` | `^* _gateway`, stratum 6, offset −216 µs, reach `17` |
| `chronyc clients` on `server` | `10.0.0.139`: 4 NTP requests, 0 drops |

- `^*` means `server` is `client`'s selected time source.
- `_gateway` is just 10.0.0.1's display name. systemd gives the current default gateway the hostname `_gateway`.
- Reach `17` is octal for `1111`: the last 4 polls all answered, matching the 4 requests on `server`'s side.
- `Reference ID : 00000000 ()` right after the restart was normal; chrony hadn't heard back from the pool yet.

**`makestep 1.0 -1`** lets chrony jump the clock whenever it's more than a second off, not just at startup. It's the right tradeoff for VMs that get saved and resumed. On a production server, RHEL's default is safer. This also ends `client`'s NTP retries to the internet that showed up in Challenge 1.

## 10. One place for both machines' logs

```bash
# server: listen on TCP 514
module(load="imtcp")
input(type="imtcp" port="514")        # /etc/rsyslog.d/10-remote-in.conf
sudo firewall-cmd --permanent --zone=internal --add-port=514/tcp

# client: forward everything, queued so logs survive server being down
*.* action(type="omfwd" target="10.0.0.1" port="514" protocol="tcp"
           queue.type="LinkedList" queue.filename="fwdq" queue.saveOnShutdown="on"
           action.resumeRetryCount="-1")   # /etc/rsyslog.d/90-forward.conf
```

![rsyslog](screenshots/91-qc-rsyslog.png)

```
Nov 14 18:09:54 client sakthi[2471]: hello from client
```

A `logger` message on `client` showed up in `server`'s `/var/log/messages` within a second, tagged with `client`'s hostname. The timestamps line up because of step 9.

Two caveats:
- **rsyslog listens on every interface** (`0.0.0.0:514` and `[::]:514`). The only thing keeping it off the internet side is that port 514 is open in the **internal** zone only. Binding it to `10.0.0.1` (`address="10.0.0.1"`) would add a second layer.
- **Plain TCP: no encryption and no authentication.** Anything on the lab network could send fake log lines. Fine for a lab; real deployments use TLS. That comes back in the detection lab.

## 11. No more passwords

```powershell
ssh-keygen -t ed25519
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh -p 2222 sakthi@127.0.0.1 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh -J sakthi@127.0.0.1:2222 sakthi@10.0.0.139 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

Plus `~/.ssh/config` on Windows:

```
Host server
    HostName 127.0.0.1
    Port 2222
    User sakthi

Host client
    HostName 10.0.0.139
    User sakthi
    ProxyJump server
```

![ssh keys](screenshots/92-qc-ssh-keys.png)

`ssh server` and `ssh client` both connect with no VM password; `client` goes through `server` automatically. Windows has no `ssh-copy-id`, so the key gets piped over by hand.

`server`'s banner also showed `Last failed login: Sat Nov 14 18:01:52 EST 2026 from 10.0.2.2 on ssh:notty`. `ssh:notty` is a session without a terminal, which is what the jump hop of `ssh -J` opens, so it was probably me mistyping a password while jumping to `client`. 10.0.2.2 is VirtualBox NAT, meaning my own laptop.

---

## Takeaways

- **Five pieces of identity came along with the clone:** machine ID, registration, SSH host keys, MAC, and (indirectly) DNS behavior from the host. Cloning a VM is fast; making it a separate machine takes a checklist.
- **A config file can be overridden by one you never opened.** dnsmasq read `/etc/resolv.conf`; `rp_filter` came from two files fighting in `/usr/lib/sysctl.d/`.
- **Saved VMs keep their old clock**, and chrony won't jump it by default.
- **A capture shows packets where you take it, not as they were on the wire.** GRO merges them on receive; NAT and the clamp rewrite them in between.
- **Control runs matter.** The GRO conclusion only counts because the same test with GRO on caught packets right away.

## Still unfinished

- [ ] Find the 2 `rp_filter` drops (`log_martians` is on until the next reboot)
- [ ] Bind rsyslog to `10.0.0.1` only
- [ ] Turn off SSH password logins now that keys work (`PasswordAuthentication no` in `/etc/ssh/sshd_config.d/`), with a console open while testing
- [ ] Shut the VMs down instead of saving their state, or keep `makestep 1.0 -1`
