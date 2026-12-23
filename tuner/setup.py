"""First run: find the TV, ask it for permission, save its address. No questions, so a script can run it."""
import asyncio
import ipaddress
import re
import socket
import ssl
import subprocess
import time
from pathlib import Path

from . import config
from .tv import TV, TV_PORT, NotPaired, Offline, closed_by_tv, connect_new, port_open, real_client

SEARCH = "\r\n".join(["M-SEARCH * HTTP/1.1", "HOST: 239.255.255.250:1900", 'MAN: "ssdp:discover"', "MX: 2",
                      "ST: urn:lge-com:service:webos-second-screen:1", "", ""]).encode()
PAIR_SECONDS = 90
BUSY_RETRIES, BUSY_PAUSE = 4, 15  # the pause is long on purpose: asking often makes a busy TV refuse for longer


def discover(seconds=4):
    """Addresses of LG TVs that answer a search on the home network. They must be turned on."""
    found = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.5)
        end = time.monotonic() + seconds
        try:
            for _ in range(2):
                s.sendto(SEARCH, ("239.255.255.250", 1900))
        except OSError:
            return []
        while time.monotonic() < end:
            try:
                data, (ip, _) = s.recvfrom(4096)
            except socket.timeout:
                continue
            if b"webos-second-screen" in data:
                found.add(ip)
    return sorted(found)


def own_address():
    """This computer's address in the home network. Nothing is sent: connecting a UDP socket only picks a route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


async def is_lg(ip, port=TV_PORT):
    """Whether an LG TV answers there: its certificate names LG Electronics. Other programs use this port too."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # the TV signs its own; it is only read here
    for _ in range(2):  # a TV sometimes leaves the first connection without an answer
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port, ssl=context), 4)
        except asyncio.TimeoutError:
            continue
        except OSError:
            return False
        certificate = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        writer.close()
        return b"LG Electronics" in (certificate or b"")
    return False


async def scan(address, answers=port_open, lg=is_lg):
    """LG TVs among the 254 addresses that share the first three numbers with this computer's."""
    network = ipaddress.ip_network(f"{address}/24", strict=False)
    ips = [str(ip) for ip in network.hosts() if str(ip) != address]
    there = await asyncio.gather(*(answers(ip) for ip in ips))
    ips = [ip for ip, yes in zip(ips, there) if yes]
    return [ip for ip, yes in zip(ips, await asyncio.gather(*map(lg, ips))) if yes]


def find():
    """The quick search first. On many Wi-Fi networks it never reaches the TV, so then every address is tried."""
    found = discover()
    if found:
        return found
    address = own_address()
    return asyncio.run(scan(address)) if address else []


def mac_from_table(text, ip):
    """The MAC next to an address in /proc/net/arp or `arp -n`; macOS drops leading zeros ("aa:bb:cc:1:2:3")."""
    for line in text.splitlines():
        if re.search(rf"(?<![\d.]){re.escape(ip)}(?![\d.])", line):
            m = re.search(r"\b[0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5}\b", line, re.I)
            if m:
                mac = ":".join(part.zfill(2) for part in m.group().lower().split(":"))
                return None if mac == "00:00:00:00:00:00" else mac
    return None


def find_mac(ip):
    """The MAC of the network port the TV uses right now: Wi-Fi and cable have different ones."""
    table = Path("/proc/net/arp")
    if table.exists():
        return mac_from_table(table.read_text(), ip)
    try:
        return mac_from_table(subprocess.run(["arp", "-n", ip], capture_output=True, text=True, timeout=5).stdout, ip)
    except (OSError, subprocess.SubprocessError):
        return None


async def pair(ip, key_file, make_client=real_client):
    """Connects, and waits for the person to press Accept on the TV if it has not been asked before."""
    client = await make_client(ip, key_file)
    if not client.is_registered():
        print(f"\n>>> Look at the TV and press ACCEPT with the remote. Waiting {PAIR_SECONDS} seconds.\n", flush=True)
    for attempt in range(BUSY_RETRIES + 1):
        try:
            await asyncio.wait_for(connect_new(client, ip), PAIR_SECONDS)
            break
        except Exception as e:
            if not closed_by_tv(e):
                raise
            if attempt == BUSY_RETRIES:
                raise RuntimeError("it is in standby or busy. Turn it on, wait two minutes") from None
            print(f"The TV is in standby or busy. Trying again in {BUSY_PAUSE} seconds…", flush=True)
            await asyncio.sleep(BUSY_PAUSE)
    try:
        if not client.is_registered():
            raise RuntimeError("no key received")
        return await TV._about(client)
    finally:
        await client.disconnect()


def setup(ip=None, mac=None, name=None, every=False, search=find, mac_of=find_mac, make_client=real_client,
          answers=port_open):
    """Returns the exit code: 0 done, 2 when the person has to do something and run it again."""
    if ip:
        return add(ip, mac, name, mac_of, make_client, answers)
    print("Looking for LG TVs on the network…", flush=True)
    found = search()
    if not found:
        print("No TV found. Turn it on, connect it to the same network and try again, or give its address:\n"
              f"  {config.COMMAND} setup --ip 192.168.1.50\n"
              "The address is on the TV under Settings > Network.")
        return 2
    if len(found) > 1 and not every:
        print("Several TVs found: " + ", ".join(found) + f"\nOne of them:  {config.COMMAND} setup --ip {found[0]}\n"
              f"All of them:  {config.COMMAND} setup --all")
        return 2
    if len(found) > 1:
        mac = name = None  # those belong to one TV
    return max(add(address, mac, name, mac_of, make_client, answers) for address in found)


def add(ip, mac, name, mac_of, make_client, answers):
    """Pairs with one TV and saves it, next to those that are there already."""
    ip, mac = config.clean_ip(ip), config.clean_mac(mac) if mac else None
    print(f"TV: {ip}", flush=True)
    if not asyncio.run(answers(ip)):
        print(f"{ip} does not answer. The TV must be on. Is this its address?")
        return 2
    config.data_dir().mkdir(parents=True, exist_ok=True)
    key_file = config.data_dir() / "keys.sqlite"
    try:
        info = asyncio.run(pair(ip, key_file, make_client))
    except asyncio.TimeoutError:
        print("Nobody accepted the request on the TV in time. Run the same command again.")
        return 2
    except Exception as e:
        print(f"The TV did not allow the connection: {e or type(e).__name__}\nRun the same command again and accept.")
        return 2
    if key_file.exists():
        key_file.chmod(0o600)  # whoever has this file can control the TV
    mac = mac or mac_of(ip)
    path, new = config.save_tv(ip, mac, name)
    print(f"Paired with {info['model']}. Saved to {path}.")
    if not mac:
        print("Its MAC address was not found, so the page cannot turn the TV on. To add it:\n"
              f"  {config.COMMAND} setup --ip {ip} --mac AA:BB:CC:DD:EE:FF")
    tvs = config.load()["tvs"]
    if new and len(tvs) > 1:
        print(f"The page now has {len(tvs)} TVs: " + ", ".join(tv["name"] or tv["ip"] for tv in tvs)
              + f".\nIf one of them is an old address of the same TV: {config.COMMAND} remove ADDRESS")
    return 0


def remove(ip):
    ip = config.clean_ip(ip)
    if not config.remove_tv(ip):
        print(f"There is no TV with the address {ip} in the list.")
        return 2
    print(f"Removed {ip}. Restart the page to see it.")
    return 0


def check(tvs=None):
    """Prints what works. Exit code 0 when the settings of every TV were read, 1 when one is off or refuses."""
    if tvs is None:
        tvs = []
        for one in config.load()["tvs"]:
            tvs.append((one, TV(one["ip"], one["mac"], config.data_dir() / "keys.sqlite")))
    return max(check_one(one, tv) for one, tv in tvs)


def check_one(one, tv):
    if one.get("name"):
        print(f"name:     {one['name']}")
    print(f"address:  {one['ip']}\nturn on:  {'yes, by ' + one['mac'] if one['mac'] else 'no MAC'}")
    try:
        started = time.monotonic()
        state = tv.state()
        if not state["online"]:
            print("TV:       off or not answering")
            return 1
        took = time.monotonic() - started
        info = tv.about()
        picture = state.get("picture") or {}
        print(f"TV:       {info['model']}, firmware {info['firmware'] or 'unknown'}\n"
              f"picture:  {len(picture)} settings read in {took:.1f} s, mode {picture.get('pictureMode')}")
        if state.get("error"):
            print("problem:  " + state["error"])
        return 0 if picture else 1
    except NotPaired as e:
        print(f"TV:       {e}")
        return 1
    except Offline as e:
        print(f"TV:       {e}")
        return 1
    finally:
        tv.close()
