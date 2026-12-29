#!/usr/bin/env python3
"""Start, stop, or inspect the AWS side of the homelab.

  python lab.py status    show both instances and whether AWS allows my current IP
  python lab.py up        start everything and finish only when drift.py says OK
  python lab.py down      stop both instances

Runs on the laptop. Needs the AWS CLI (signed in with `aws login`) and the
`server` VM running. Safe to run `up` twice: it only changes what is wrong.
"""
import argparse
import base64
import ipaddress
import json
import subprocess
import sys
import time

REGION = "us-east-1"
STACK = "frr-lab"
SSH = ["ssh", "-p", "2222", "sakthi@127.0.0.1"]
INSTANCES = {"Hub", "App"}                 # logical IDs in frr-lab.yaml
ONLY_ALLOWED_CHANGE = "HubSecurityGroup"

# Runs on `server`. HUB_IP is replaced with an address checked by ipaddress.
CONNECT_SCRIPT = r"""
HUB=HUB_IP
CONFS='/etc/wireguard/wg0.conf /etc/wireguard/wg1.conf'
current=$(sudo grep -hE "^Endpoint *= *$HUB:" $CONFS | wc -l)
if [ "$current" -eq 2 ]; then
  echo 'Tunnels already point at the hub.'
else
  echo "Pointing both tunnels at $HUB."
  sudo sed -i -E "s/^(Endpoint *= *).*:/\1$HUB:/" $CONFS || exit 1
  sudo systemctl restart wg-quick@wg0 wg-quick@wg1 || exit 1
fi
echo 'Waiting for the network to match the design (usually 1 to 3 minutes)...'
for attempt in $(seq 30); do
  if result=$(sudo python3 /usr/local/lib/drift/drift.py 2>&1); then
    echo "$result"
    exit 0
  fi
  sleep 10
done
echo "$result"
exit 1
"""


class LabError(Exception):
    """A problem to show as one clear message instead of a traceback."""


# ---------- Helpers ----------

def aws(*args):
    """Run one AWS CLI command and return its JSON output."""
    command = ["aws", *args, "--region", REGION, "--output", "json", "--no-cli-pager"]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError:
        raise LabError("The AWS CLI isn't installed. Run: winget install Amazon.AWSCLI")
    if result.returncode != 0:
        raise LabError(f"AWS said: {result.stderr.strip()}\n"
                       "If this is about credentials, run: aws login")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def get_instances():
    """Return {"Hub": {...}, "App": {...}} for the stack's instances."""
    reply = aws("ec2", "describe-instances", "--filters",
                f"Name=tag:aws:cloudformation:stack-name,Values={STACK}",
                "Name=instance-state-name,Values=pending,running,stopping,stopped")
    found = {}
    for reservation in reply["Reservations"]:
        for instance in reservation["Instances"]:
            tags = {tag["Key"]: tag["Value"] for tag in instance["Tags"]}
            found[tags["aws:cloudformation:logical-id"]] = instance
    if set(found) != INSTANCES:
        raise LabError(f"Expected {sorted(INSTANCES)} in stack {STACK}, found {sorted(found)}")
    return found


def get_parameters():
    stack = aws("cloudformation", "describe-stacks", "--stack-name", STACK)["Stacks"][0]
    return {p["ParameterKey"]: p["ParameterValue"] for p in stack["Parameters"]}


def get_my_ip():
    """Ask `server` for its public IP. This also proves the VM is reachable."""
    result = subprocess.run([*SSH, "curl -4 -s -m 10 https://checkip.amazonaws.com"],
                            stdout=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise LabError("Couldn't get the public IP through server. "
                       "Is the VM on, and does it have internet?")
    return str(ipaddress.IPv4Address(result.stdout.strip()))


# ---------- The change set ----------

def find_unsafe_changes(changes):
    """List every change that isn't an in-place edit of the hub's security group."""
    unsafe = []
    for change in changes:
        resource = change["ResourceChange"]
        safe = (resource["LogicalResourceId"] == ONLY_ALLOWED_CHANGE
                and resource["Action"] == "Modify"
                and resource.get("Replacement") == "False")
        if not safe:
            unsafe.append(f"{resource['Action']} {resource['LogicalResourceId']} "
                          f"(replacement: {resource.get('Replacement', 'n/a')})")
    return unsafe


def allow_my_ip(my_ip, instances):
    """Update MyIpCidr, but refuse if that would touch anything else."""
    parameters = get_parameters()
    cidr = f"{my_ip}/32"
    if parameters["MyIpCidr"] == cidr:
        print("AWS already allows this IP.")
        return

    # An unpinned AMI lets CloudFormation replace the instance with a newer image.
    for name, key in (("Hub", "HubAmiId"), ("App", "AppAmiId")):
        if parameters.get(key) != instances[name]["ImageId"]:
            raise LabError(f"{key} in the stack doesn't match the running instance "
                           f"({instances[name]['ImageId']}). Fix that by hand first.")

    print("The IP changed. Previewing the stack update...")
    settings = [f"ParameterKey={key},ParameterValue={cidr}" if key == "MyIpCidr"
                else f"ParameterKey={key},UsePreviousValue=true" for key in parameters]
    change_set = aws("cloudformation", "create-change-set", "--stack-name", STACK,
                     "--change-set-name", f"lab-up-{int(time.time())}",
                     "--use-previous-template", "--capabilities", "CAPABILITY_IAM",
                     "--parameters", *settings)["Id"]

    preview = wait_for_change_set(change_set)
    unsafe = find_unsafe_changes(preview.get("Changes", []))
    if preview["Status"] != "CREATE_COMPLETE" or unsafe or not preview.get("Changes"):
        aws("cloudformation", "delete-change-set", "--change-set-name", change_set)
        reason = "\n  ".join(unsafe) or preview.get("StatusReason", preview["Status"])
        raise LabError(f"Refused the stack update. Nothing was changed.\n  {reason}")

    print("Only the security group changes. Applying it...")
    aws("cloudformation", "execute-change-set", "--change-set-name", change_set)
    aws("cloudformation", "wait", "stack-update-complete", "--stack-name", STACK)


def wait_for_change_set(change_set):
    for _ in range(60):
        preview = aws("cloudformation", "describe-change-set", "--change-set-name", change_set)
        if preview["Status"] in ("CREATE_COMPLETE", "FAILED"):
            return preview
        time.sleep(3)
    raise LabError("The change set took too long. Nothing was changed.")


# ---------- Commands ----------

def status():
    for name, instance in sorted(get_instances().items()):
        print(f"{name:4} {instance['State']['Name']:8} "
              f"private {instance['PrivateIpAddress']:12} "
              f"public {instance.get('PublicIpAddress', '-')}")
    my_ip = get_my_ip()
    allowed = get_parameters()["MyIpCidr"] == f"{my_ip}/32"
    print(f"My IP {my_ip} is {'allowed' if allowed else 'NOT allowed'} by AWS")


def up():
    my_ip = get_my_ip()              # first, so nothing starts if the VM is off
    instances = get_instances()
    ids = [instance["InstanceId"] for instance in instances.values()]
    if any(instance["State"]["Name"] == "stopping" for instance in instances.values()):
        print("Still stopping from last time. Waiting...")
        aws("ec2", "wait", "instance-stopped", "--instance-ids", *ids)

    print("Starting both instances...")
    aws("ec2", "start-instances", "--instance-ids", *ids)
    aws("ec2", "wait", "instance-running", "--instance-ids", *ids)

    try:
        instances = get_instances()
        allow_my_ip(my_ip, instances)
        connect(instances["Hub"]["PublicIpAddress"])
    except LabError as error:
        raise LabError(f"{error}\nThe instances are still running. "
                       "To stop them: python lab.py down")
    print("The lab is up.")


def connect(hub_ip):
    """Point server's tunnels at the hub, then wait for drift.py to say OK."""
    script = CONNECT_SCRIPT.replace("HUB_IP", str(ipaddress.IPv4Address(hub_ip)))
    # base64 avoids quoting problems between Windows, ssh and bash.
    encoded = base64.b64encode(script.encode()).decode()
    remote = f"echo {encoded} | base64 -d > ~/.lab-up.sh && bash ~/.lab-up.sh"
    # -t gives sudo a terminal, so it can ask for the password.
    if subprocess.run([SSH[0], "-t", *SSH[1:], remote]).returncode != 0:
        raise LabError("The network doesn't match the design. See the output above.")


def down():
    ids = [instance["InstanceId"] for instance in get_instances().values()]
    aws("ec2", "stop-instances", "--instance-ids", *ids)
    print("Stopping both instances. Now power off the VMs.")


def main():
    parser = argparse.ArgumentParser(description="Start, stop, or inspect the lab.")
    parser.add_argument("command", choices=["status", "up", "down"])
    command = parser.parse_args().command
    try:
        {"status": status, "up": up, "down": down}[command]()
    except (LabError, ipaddress.AddressValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted. Check with: python lab.py status", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
