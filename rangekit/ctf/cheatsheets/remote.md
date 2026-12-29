# Unstable remote

Use this when a remote hangs, times out or drops, and before you change a script that works locally.
Check in this order; each step is cheap and rules out one cause.

1. **One device per VPN profile.** If the event gives one profile per person, close it on every other PC, phone and VM.
   Two devices on one WireGuard profile take the session from each other: small replies still pass, longer ones stall.
2. **Find where packets get lost.** Ping the home router and the challenge host at the same time, in two terminals:

   ```powershell
   ping -n 50 <home router>
   ping -n 50 <challenge host>
   ```

   | Router | Challenge host | Look at |
   |---|---|---|
   | 0% | 0% | your script, or a slow checker on the server |
   | 0% | loss | VPN or the path behind it: step 1 again, then ask the organisers |
   | loss | loss | your own Wi-Fi or line |
   | 0% | 100% | ping may be blocked: compare with a TCP connection instead |

   Ping only the host the challenge gave you, and do not send faster than the default.
3. **WSL cannot reach the VPN, Windows can?** Relay through Windows. It takes one connection and logs every chunk:

   ```powershell
   powershell -ExecutionPolicy Bypass -File rangekit\ctf\helpers\tcp_relay.ps1 -UpHost <host> -UpPort <port>
   ```

   Then connect from WSL to the address it prints.
4. **Read the log before blaming a side.** The last line that is not `EOF` shows who spoke last.
   `UP` last: the server did not answer, or your bytes never arrived. `DOWN` last: your script is waiting or computing.
   `ConnectionReset` or `TimedOut` names the side that broke.
5. **Large sends hang but small ones pass?** Try `-Chunk 400`. Change one thing per attempt: chunking and closing the
   second VPN device in the same run leaves you not knowing which one helped.

## Limited attempts

- Replay the whole conversation against a local fake server first, with the real timeouts and a slow, chunked sender.
- Save every challenge instance and your answer. A failed attempt then gives you a new test case.
- Check the answer locally against all given data before sending it, and stop instead of sending one that fails.
- Write down the result and the remaining attempts after each connection.
