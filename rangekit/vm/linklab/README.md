# rangekit.vm.linklab

Open a suspicious link in a VM that has no internet of its own. The guest can reach one thing: a proxy on the host that connects only to the host names you listed and logs every connection.

**Limits:** https tunnels are not opened, so a program in the guest could ask a shared server for a site you did not list, and `proxy.log` shows connections only (requests are in the HAR). The isolation check samples a few addresses and ports.

**Status:** run on 2027-01-02 on a VMware Workstation host with a Windows 11 guest, with the dry run only (no real link):

- `allow_proxy` on the host-only adapter: a listed host forwarded, others refused with `DENY`.
- `lock_host.ps1`: rules added and removed. Older block rules for the same adapter stayed active, so what these rules block on their own is not proven.
- `verify_isolation.ps1`: every line PASS, including the one-adapter check. No FAIL path was provoked, and the second LAN device did not answer ping from the host either.
- `open_link.ps1 -Id dry`, `open_mail --id dry`, `console` (`shot`, and typing every key it knows).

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

## Or drive it from the host

`open_mail` runs `open_link.ps1` through VMware Tools, takes two screenshots and copies the HTTP log and HAR files back, so nothing has to be typed in the guest. Copy `open_link.ps1` and `links.txt` to `C:\linklab` first.

```powershell
python -m rangekit.vm.linklab.open_mail --vmx <file.vmx> --id 03 --proxy-host <host-only IP> --out <evidence folder> --proxy-log <proxy.log> --creds-file <file outside the repository>
python -m rangekit.vm.linklab.console --vmx <file.vmx> type "text"   # keystrokes; shot <out.png> for a screenshot
```

- `vmrun` takes the guest password on its command line, where other programs on the host can see it: use a throw-away lab password only.
- `open_mail` first ends every `firefox.exe` in the guest, so run one at a time per VM.
- If the start fails or times out, `open_mail` ends the guest processes of that run. If it cannot, it says so: check the VM before going on.
- Its proxy listing hides Mozilla and Microsoft background hosts (`--hide ""` shows all); `proxy.log` itself stays complete.
- `console` needs a US keyboard layout in the guest. It types into whatever window has the focus: take a `shot` before and after.

## Rules while a page is open

- Type nothing (not even fake data), do not sign in or pay, do not allow notifications, do not install anything, do not run what a page tells you to paste, and do not open a downloaded file.
- A file arrived: disconnect the network adapter, record its hash and `Zone.Identifier`, and leave the sample in the VM.
- Any FAIL, an unexpected process or a Defender alert on the host: power the VM off.
- Do not submit links or files to public scanners unless the rules of the engagement allow it: public results tell the sender and everyone else.

## Afterwards

Take out hashes, logs and screenshots, then revert to the snapshot. HAR files can hold your public IP and the recipient ids, so keep them private.

A guest that never goes online keeps old antivirus signatures: do not treat a silent Defender as proof that a file is safe.
