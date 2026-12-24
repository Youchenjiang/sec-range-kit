# Web: login, identity and races

For challenges with single sign-on (OIDC, Keycloak), roles, a wallet or a shop. General web work: `web.md`.

## 1. Name the backend before you attack the session

| Sign | Framework | Session cookie |
|---|---|---|
| 405 or 404 body is `{"detail":"Method Not Allowed"}` / `{"detail":"Not Found"}` | FastAPI / Starlette | itsdangerous, Starlette key derivation |
| HTML error page `<!doctype html>...<title>405 Method Not Allowed` | Flask / Werkzeug | itsdangerous, Flask key derivation |

```bash
curl -si -X DELETE http://t/api/known-route        # shows the error format and the Allow header
python3 -I rangekit/ctf/helpers/session_key.py '<cookie>' --word <name from the challenge> -w rockyou.txt
```

The two cookies look alike, and `flask-unsign` cannot crack a Starlette one. Forge with the key you found:

```python
import base64, itsdangerous, json                  # Starlette; for Flask use flask-unsign --sign
print(itsdangerous.TimestampSigner(KEY).sign(base64.b64encode(json.dumps(DATA).encode())).decode())
```

A single-page app often answers every unknown GET with its HTML (status 200) and every unknown POST with 405.
Then the status code proves nothing: compare the content type, a real API route answers JSON.

## 2. What does the app use to recognise a user?

- [ ] Log in with your own account and read what the app returns about you (`login`, `sub`, role flags).
- [ ] Which claim is that: `preferred_username`, `email`, the part before `@`, `name`, `sub`? Register accounts that
      differ in **one** field at a time. A display name equal to the username hides which one is used.
- [ ] A role may be set only when the app **first** creates the row. Changing an old account does not test that;
      a new account does.
- [ ] Two identities in one request (Bearer token plus cookie): which wins on reads, and which on writes?
- [ ] Is a guest merged into the member at login? Compare balance and id before and after.
- [ ] Extra JSON fields (`role`, `is_staff`, `balance`) at guest creation, sign-up and purchase.

## 3. Keycloak

`R` is `https://<host>/realms/<realm>`.

| Look at | Tells you |
|---|---|
| `R/.well-known/openid-configuration` | grants, scopes, registration endpoint |
| login page | self-registration, "forgot password", social login, username-first form |
| `R/account/`, the `environment` JSON in the page source | which features are on: organizations, linked accounts, username edit |
| your own token claims (jwt.io offline or `cut -d. -f2`) | roles, groups, custom attributes |
| `/admin/`, `/realms/master` | exposed admin console |
| port 9000 (`/health`, `/metrics`) | management interface, normally not public |

- A CVE needs its feature switched on. Check the feature first; do not build an exploit for one that is off.
- Resetting or overwriting a shared account's password locks out every other team. Ask the organisers before you try.
- Behind Cloudflare, look for the origin host: certificate transparency, passive DNS (VirusTotal *Relations*), and
  any address in headers, error pages or JavaScript. Confirm that it is in scope before you connect.

**Script a login that lives in your browser** (your own account, no password in the script): the script opens the
app's login URL and keeps the cookies; the browser, already signed in at the provider, opens the same authorize URL
with `&response_mode=form_post`; copy `code` and `state` from that form; the script calls the app's callback with
them. Use the code at once, it expires in about a minute. This also gives one member two sessions.

## 4. Race conditions: reconcile every round

Look for spend, claim, transfer and redeem. Use a **fresh account** per round, 2 or 3 parallel requests, and few
rounds. Try the pairs separately: same token, two sessions of one member, two ports or hosts, two different actions.

```python
import threading

def fire(calls):                                   # calls: list of functions that each send one request
    results, gate = [None] * len(calls), threading.Barrier(len(calls))
    def run(i):
        gate.wait()
        try: results[i] = calls[i]()
        except Exception as exc: results[i] = {"error": repr(exc)}
    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for t in threads: t.start()
    for t in threads: t.join()
    return results

# ok = accepted requests; read the final balance with a separate request afterwards
# expected = start - cost * len(ok) + sum(payouts of ok)      a race exists only if final != expected
```

"Three spends succeeded with a balance of one" is not proof: a win in between may have paid for them. A timeout is
not a refusal either, so read the balance before you count that round.

## 5. Keep the record honest

- "Ruled out" needs the test, and why that test would have shown the answer. A Flask-format run says nothing about a
  Starlette cookie.
- Read each organiser notice word by word when it appears, and list what it implies. A notice about scope or about a
  role usually points at the intended path.
- Stuck on a host name or an account for 15 minutes: ask your teammates first. One of them may have it already.
