# Forensic

## Files and images

```bash
file x ; exiftool x ; binwalk x ; binwalk -e x      # embedded archives/images
foremost -i x -o out/                               # carve by magic bytes
pngcheck -v x.png                                    # broken chunks, wrong CRC, extra data after IEND
zsteg x.png ; zsteg -a x.png                         # LSB stego in PNG/BMP
steghide extract -sf x.jpg -p ''                     # JPEG/WAV stego, empty password first
stegseek x.jpg rockyou.txt                           # when steghide needs a password
```

- Wrong magic bytes or a cropped image: fix the header in HxD / `xxd`; for PNG height edits, recompute the IHDR CRC.
- Audio: spectrogram in Audacity / Sonic Visualiser; `sox x.wav -n spectrogram`.
- QR / barcodes: `zbarimg x.png`.

## Documents

```bash
olevba x.docm            # Office macros
pdfid x.pdf ; qpdf --qdf x.pdf out.pdf ; pdftotext x.pdf -   # PDF objects and text
unzip -l x.docx           # docx/xlsx/apk/jar are zip files
```

## Network captures

```bash
tshark -r x.pcap -qz io,phs                     # protocol hierarchy
tshark -r x.pcap -qz conv,tcp                   # conversations
tshark -r x.pcap -Y http.request -T fields -e http.host -e http.request.uri
tshark -r x.pcap --export-objects http,out/     # also smb, imf, tftp
```

Wireshark: Follow TCP/HTTP stream, Statistics > Conversations, File > Export Objects. TLS keys given? Preferences > TLS > (Pre)-Master-Secret log. USB HID captures: decode keyboard usage IDs from `usb.capdata`.

## Memory images (Volatility 3)

```bash
vol -f mem.raw windows.info
vol -f mem.raw windows.pslist ; vol -f mem.raw windows.pstree ; vol -f mem.raw windows.cmdline ; vol -f mem.raw windows.netscan
vol -f mem.raw windows.filescan | grep -i flag ; vol -f mem.raw windows.dumpfiles --virtaddr <addr>
vol -f mem.raw windows.hashdump ; vol -f mem.raw windows.consoles   # (Linux images: linux.bash, linux.pslist)
```

## Disk images and logs

- `mmls disk.img` then `fls -r -o <offset> disk.img` / `icat` (Sleuth Kit); or mount read-only.
- E01 / AD1 / ESE databases / auditd: the kit's DFIR parsers in `rangekit/dfir/` (see its README).
- Windows event logs: `rangekit/vm/collect/evtx_export.ps1` runs EvtxECmd, Hayabusa and Chainsaw on the host VM.
- Deleted or overwritten data: `strings`, `photorec`, and git objects (`git fsck --lost-found`).

### Event logs and timelines in Kali (tested 2026-11 on a real EVTX; names change between versions)

Skills and older notes use names that no longer exist. Check `--help` if one fails.

- **hayabusa v4**: run it from its own folder so it finds `rules/`. The timeline command is
  `hayabusa dfir-timeline -d <dir> -o out.csv -w -q -C` (older notes say `csv-timeline`). No output file means no
  rule matched, not a failure; confirm with `hayabusa eid-metrics -d <dir>`. Also `logon-summary`, `search`, `extract-base64`.
- **chainsaw**: `chainsaw search <keyword> <dir>`; `chainsaw hunt <dir> -s <sigma-rules> --mapping <mapping.yml>`.
- **plaso** (apt): the commands are `plaso-log2timeline`, `plaso-psort`, `plaso-pinfo`, `plaso-psteal`, not `log2timeline.py` and friends.
- **python-evtx** must be a context manager: `with Evtx.Evtx.Evtx(path) as f: f.records()`.
- **regripper**: the command is `regripper` (`/usr/bin/regripper`), not `rip.pl`.
- **Eric Zimmerman tools** (MFTECmd, PECmd, RECmd, EvtxECmd...) are Windows .NET programs and are not in Kali. Use the kit's
  `rangekit/dfir` parsers, plaso, regripper or volatility3 instead, or run the Windows tool on the host.
