# Connecting each customer's Gmail (sender account)

**Google Cloud (one-time):**
1. Create a project → *APIs & Services* → enable the **Gmail API**.
2. *OAuth consent screen* → External, publishing status **Testing** → add both sender Gmail accounts as **test users**.
3. *Credentials* → *Create OAuth client ID* → **Web application** → authorised redirect URI:
   `http://localhost:8000/v1/email-connections/gmail/callback` → put the client ID/secret in `.env`.

**Per customer:**
```bash
curl -s -X POST localhost:8000/v1/email-connections/gmail/start -H "X-API-Key: $KEY_A"
# open "authorization_url" in a browser, sign in as the sender Gmail for Customer A, approve
curl -s localhost:8000/v1/email-connections -H "X-API-Key: $KEY_A"     # → sender.a@example.com, active
```
Repeat for Customer B with B's key and B's Gmail account. One Gmail account can be connected to only one customer;
connecting it to a second customer is refused (Google grants are per account and client, so sharing one would let
a disconnect on one customer break the other).

**Scopes:** `openid email gmail.send`. The API can only send mail, never read it.

**Google testing-mode limits:**
- Only listed test users can connect.
- Users see an "unverified app" screen; choose *Advanced → continue*.
- Refresh tokens expire after **7 days**. An expired token shows up as delivery `failed / EMAIL_AUTH_FAILED` and the
  connection is marked `needs_reauth`; reconnect to fix it.

**Limitations encountered while testing:**
- On the consent screen, **"Send email on your behalf" is unticked by default**. Without it Google grants no
  `gmail.send` scope, and the connection is refused with a message asking you to tick it and connect again.
- Sign-in links expire after 10 minutes and work only once; request a new one with `/gmail/start`.
- Google grants access per Google account and OAuth client. When one Gmail account was connected to two customers,
  disconnecting it from one also cut off the other, so one Gmail account can now belong to only one customer.
