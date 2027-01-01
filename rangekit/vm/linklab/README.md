# rangekit.vm.linklab

Open a suspicious link in a VM that has no internet of its own. The guest can reach one thing: a proxy on the host that connects only to the host names you listed and logs every connection.\n\n**Limits:** https tunnels are not opened, so a program in the guest could ask a shared server for a site you did not list, and `proxy.log` shows connections only (requests are in the HAR). The isolation check samples a few addresses and ports.

**Status:** the proxy is tested on loopback only and the scripts are tested without a VM. `lock_host.ps1` and `verify_isolation.ps1` were generalised from a working VMware lab and have not been re-run on one since.

## Before you start

- Check that you are **allowed** to visit the links (organizer, client or employer).
- Links often carry a recipient id: opening one tells the sender that this address clicked.
- The proxy connects from the host, so the site sees the host's public IP. Use a network you are willing to show, and turn off VPNs that reach machines you care about.

## Build the VM (once, by hand)

1. Install Windows and Firefox in VMware with a **host-only** network (VMnet1). Bring installers in on a CD image; the VM never needs internet.
2. Do not give the computer the same name as the account: Windows then resolves the name to the computer and admin rights fail.
3. Turn off shared folders, clipboard and drag and drop. Remove USB and sound.
4. Copy `verify_isolation.ps1` and `open_link.ps1` into the guest, then take a snapshot.

## On the host

```powershell
# elevated: only the proxy port is reachable from the VM (-Remove undoes it)
.\lock_host.ps1 -HostAddress <host-only IP>
# leave this running; copy allowed.example.txt outside the repository first
python -m rangekit.vm.linklab.allow_proxy --listen <host-only IP> --allowed <allowed.txt> --log <proxy.log>
# one defanged link per mail
python -m rangekit.dfir.eml links <mail folder> --out <links.txt> --match <regex>
```

## In the VM

```powershell
# every line must say PASS, after every boot
.\verify_isolation.ps1 -ProxyHost <host-only IP> -Allowed <a harmless listed host> -Lan "<gateway>,<another device>"
# "dry" is a dry run that the proxy refuses; then one link at a time
.\open_link.ps1 -Id 03 -Links C:\linklab\links.txt -ProxyHost <host-only IP>
```

For each stop, note the time and the final URL and take a screenshot. When a redirect stops, look for `DENY` in `proxy.log`; add a host only if you may visit it, then restart the proxy.

## Rules while a page is open

- Type nothing (not even fake data), do not sign in or pay, do not allow notifications, do not install anything, do not run what a page tells you to paste, and do not open a downloaded file.
- A file arrived: disconnect the network adapter, record its hash and `Zone.Identifier`, and leave the sample in the VM.
- Any FAIL, an unexpected process or a Defender alert on the host: power the VM off.
- Do not submit links or files to public scanners unless the rules of the engagement allow it: public results tell the sender and everyone else.

## Afterwards

Take out hashes, logs and screenshots, then revert to the snapshot. HAR files can hold your public IP and the recipient ids, so keep them private.

A guest that never goes online keeps old antivirus signatures: do not treat a silent Defender as proof that a file is safe.
