# Lab 04: Network Automation

A Python tool that compares the live network to a written design every minute and reports what's different.

← [homelab](../README.md) · Previous: [Lab 03](../lab-03-bgp/README.md)

> **Build complete.** It caught a silent failover by itself, then an unplanned one where both tunnels kept dropping.

---

## What this lab is

In Lab 03, the backup tunnel took over in about a second and nothing told me it had happened. The app kept working, so the network looked healthy while it was one failure away from an outage. This lab makes the network report that itself.

```
 intended.yaml                      server
 what the network should be         FRR (BGP, BFD) · WireGuard
        │                                  │
        └────────►  drift.py  ◄────────────┘
                       │        every minute, from a systemd timer
                       ▼
          journal: OK, or a list of what's different
```

`lab.py` runs on my laptop and starts or stops the whole lab. It only says the lab is up once `drift.py` agrees.

---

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

---

## Contents

| Part | What happens | Key lesson |
|---|---|---|
| [**The build**](build.md) | Write the design in YAML, compare it to live state, run it on a timer, break the primary tunnel, then find out why the backup dropped too | **A check only sees the moment it runs.** It said `OK` while both tunnels were flapping |

---

## Design decisions

| Decision | Why |
|---|---|
| **Three exit codes:** match, drift, could not check | A broken check never looks like a healthy network. |
| **Report unexpected items too** | An extra BGP neighbor or unknown prefix matters as much as a missing one. |
| **Sessions under 75 s old count as drift** | Catches a drop and reconnect between two checks. |
| **A root-owned copy runs on the timer** | Root shouldn't run a script my normal user can edit. |
| **`lab.py` refuses any stack update beyond the security group** | One replaced both instances in Lab 03. |

---

## Running it

Check a saved capture, with no lab needed (requires PyYAML):

```bash
python3 drift.py --from captures/failover
```

Install it on `server`:

```bash
sudo install -d /usr/local/lib/drift
sudo install -m 644 drift.py intended.yaml /usr/local/lib/drift/
sudo install -m 644 drift.service drift.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now drift.timer
sudo journalctl -t drift -f
```

Start or stop the lab from the laptop, after `aws login` and with the `server` VM on:

```bash
python lab.py status
python lab.py up
python lab.py down
```

Run the tests:

```bash
python3 -m unittest discover tests -v
```

---

## Skills practiced

- **Automation:** Python, YAML, desired state vs. live state, systemd services and timers, unit tests, GitHub Actions
- **Networking:** BGP and BFD state, tuning failure detection for a real link, telling a bad link from a bad host
- **AWS:** CloudFormation change sets, AWS CLI
- **Troubleshooting:** matching ping gaps to routing logs, finding a monitoring blind spot

---

## Best cracks

The full list is in [the build](build.md#where-it-cracked). These taught the most:

- **The backup failed too.** Both tunnels share one internet connection, and BFD's 300 ms limit was shorter than its pauses.
- **The tool said `OK` during an outage.** It checked two seconds after both sessions had reconnected.
- **FRR wasn't logging anything.** It had never been told to, which closed an open finding from Lab 03.

---

## Status

- [x] Design in YAML, live state compared every minute
- [x] Failover caught without help, **1.06 s** outage
- [x] Unplanned flapping traced and BFD retuned to 300 ms × 3
- [x] FRR's BGP and BFD events in the journal
- [x] Tests for `drift.py` and `lab.py`, run by GitHub Actions
- [ ] First run of `lab.py up` against the real lab
- [ ] Run the checker on the hub too

---

## Files

```
lab-04-automation/
├── README.md         ← you are here
├── build.md          the build
├── intended.yaml     the design
├── drift.py          compares live state to the design
├── drift.service     runs the check once
├── drift.timer       runs it every minute
├── lab.py            starts, stops, and inspects the lab
├── tests/            unit tests, also run by GitHub Actions
├── captures/         saved states: baseline, failover, all-down
└── screenshots/
```
