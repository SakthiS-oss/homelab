# Lab 04: Network Automation

In Lab 03 I built two WireGuard tunnels to AWS with BGP choosing between them. When the primary failed, the backup took over in about a second, and nothing told me it had happened. The app kept working, so from the outside the network looked healthy while it was one failure away from an outage.

This lab fixes that. I wrote down what the network is supposed to look like in a YAML file, and a Python tool compares the live network to it every minute and reports any difference.

## Results

| Test | Result |
|---|---|
| Healthy network | `OK`, exit code 0 |
| Primary tunnel silently blocked | Traffic back on the backup after **1.06 s**; drift logged at the next check, 21 s after the block |
| Primary restored | Reported as recently restarted, then `OK` |
| Unplanned link trouble | Caught both tunnels flapping during a test, with the route to AWS missing |

This is what it logged by itself during the final failover:

```
14:42:00  OK: the network matches the design
14:43:01  DRIFT: 4 difference(s)
            - BGP 10.99.0.1: expected Established, got Connect
            - BFD 10.99.0.1 status: expected up, got down
            - Route 10.1.0.0/16 best path: expected 10.99.0.1, got 10.99.0.5
            - Route 10.1.0.0/16: path via 10.99.0.1 is missing
14:44:00  DRIFT: 3 difference(s)
14:45:00  DRIFT: 1 difference(s)
            - BGP 10.99.0.1: session restarted 48s ago
14:46:01  OK: the network matches the design
```

## How it works

`intended.yaml` is the design: the WireGuard peers, the BGP neighbors, the BFD timers, and for each route, which path should win and with what local preference.

```yaml
routes:
  10.1.0.0/16:                # the AWS VPC
    best: 10.99.0.1
    paths: {10.99.0.1: 100, 10.99.0.5: 50}
```

`drift.py` collects the live state from FRR (`show ... json`) and WireGuard (`wg show`), compares each part to the design, and prints the differences. It also reports things that exist but aren't in the design, such as an extra BGP neighbor or an unknown prefix.

The exit code is 0 for a match, 1 for drift, and 2 when the check itself couldn't run. Keeping 1 and 2 separate means a broken check never looks like a healthy network.

It can also read a saved capture with `--from`, so I can test changes to the tool without touching the network. The repo has three: `baseline`, `failover`, and `all-down`.

A systemd timer runs the tool every minute and sends the output to the journal. When there is drift, `drift.service` shows as failed, which gives Lab 05 something to alert on. The service runs as root, so it uses a root-owned copy in `/usr/local/lib/drift` instead of the one in my home folder, which my normal user can edit.

## Breaking it

I blocked the primary tunnel's UDP port with nftables. The interface stayed up and nothing returned an error, which is how real path failures often look.

```bash
sudo nft 'table inet lab04break {
  chain out { type filter hook output priority 0; udp dport 51820 drop; };
  chain in { type filter hook input priority 0; udp sport 51820 drop; }; }'
```

A ping from the lab to the app every 100 ms showed a single gap of 1,061 ms, and then the backup carried the traffic. The app was fine, and the tool reported four differences.

## Where it cracked

### The backup failed too

On one run the tool reported something I didn't expect. The backup's BGP session was up, but it had received no routes, and the route to AWS was missing.

![Drift with the AWS route missing](screenshots/route-missing.png)

The FRR logs showed that both tunnels had been dropping and reconnecting on their own, starting before I broke anything. In the worst minute, wg0 dropped 6 times and wg1 dropped 8. They usually dropped in the same second, which pointed to something they shared.

I pinged three targets every 100 ms to find out which part was pausing: the host PC, the internet, and the far end of the tunnel. At 14:18:25 the internet ping paused for 305 ms and both tunnels dropped a second later. The ping to the host PC never paused, which ruled out the VM. I was on a cellular connection, and BFD was set to give up after 300 ms.

I raised BFD from 100 ms × 3 to 300 ms × 3 on both sides. Over the next 12 minutes the link paused for more than 300 ms at least 34 times, and BFD dropped only 3 times. Two of those drops match a pause of 3.7 seconds, which is a real outage that BFD should react to. The third was wg0 alone during a rough patch, and I couldn't prove its cause.

I made this change design-first. I edited the YAML, watched the tool report that the network no longer matched, then changed the routers until it said `OK`.

There were two lessons. Fast failure detection only helps if the link is steadier than the timer. And my two tunnels protect against a tunnel failing, not against the internet connection failing, because they share it.

### The tool said OK while the network was flapping

At 14:11:00 the tool reported `OK`, two seconds after both sessions had reconnected. A check that runs once a minute only sees that moment. I added a rule that any BGP session younger than 75 seconds counts as drift, which is slightly longer than the timer interval, so a reconnect between two checks still shows up.

### FRR wasn't logging anything

In Lab 03 I noted that BGP and BFD events never reached the journal. The JSON output gave it away: `"log-session-changes": false`. FRR's config had no logging lines at all. Adding `log syslog informational`, `bgp log-neighbor-changes`, and `log-session-changes` fixed it, and those logs are how I found the flapping.

### Fields that mislead

Two details in FRR's JSON would have made the tool wrong:

- `peerState` says `OK` even when the BGP session is down. The field to check is `state`.
- `locPrf` is left out when a path uses the default. The primary path has no local preference in the output, so the tool has to fill in `defaultLocPrf`.

## Limits

The tool checks one side, from `server`. It checks the route BGP chose, not the kernel's routing table, and it doesn't test the app itself. Lab 05 adds that with real monitoring and alerts.

## Files

| File | What it is |
|---|---|
| `intended.yaml` | The design |
| `drift.py` | The checker |
| `drift.service`, `drift.timer` | Runs it every minute |
| `baseline/`, `failover/`, `all-down/` | Saved captures for testing |
