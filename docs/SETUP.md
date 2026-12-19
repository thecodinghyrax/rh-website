# One-time setup: Discord login, admins, uploads and the Discord invite

## 1. Create the Discord application (5 minutes)

The site uses "Log in with Discord" only to learn who you are. It asks for the
`identify` scope (username and ID): no servers, no messages, no bot.

1. Go to <https://discord.com/developers/applications> and click **New Application**.
   Name it something like "Renewed Hope Website".
2. Open **OAuth2** in the left menu.
3. Copy the **Client ID**. Click **Reset Secret** and copy the **Client Secret**.
4. Under **Redirects**, add every address the site runs at:
   - `http://127.0.0.1:5000/admin/login/discord/callback` (your computer)
   - `https://PREVIEW-USER.pythonanywhere.com/admin/login/discord/callback` (preview account, when it exists)
   - `https://www.renewedhope.us/admin/login/discord/callback` (the live site)
5. Save, and put the two values in `.env`:

   ```
   DISCORD_CLIENT_ID=...
   DISCORD_CLIENT_SECRET=...
   ```

Locally, open the site at `http://127.0.0.1:5000` (not `localhost`) so the
address matches the redirect above.

## 2. Add the first admin

Find your Discord user ID: in Discord, **Settings → Advanced → Developer Mode**
on, then right-click your name → **Copy User ID**.

```bash
flask admin add YOUR_DISCORD_ID Drew --owner
```

After that, owners add other admins from **Admin → Admins**. The easy way to get
someone's ID: have them click "Log in with Discord". The "not an admin" page
shows their ID so they can send it to you.

**Locked out, or Discord login broken?** On the server:

```bash
flask admin login-link Drew
```

prints a link that logs you in once, within 10 minutes. Set `SITE_URL` in `.env`
so the link points at the right address.

## 3. Let the browser upload MP3s to Azure

Recordings go straight from your browser to Azure Storage; the site only signs
a short-lived URL that can create one new file (it can't overwrite or delete
anything).

1. In `.env`, set the same connection string the nightly backup script uses:

   ```
   AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=renewedhope;AccountKey=...;EndpointSuffix=core.windows.net
   AZURE_AUDIO_CONTAINER=devotionals
   ```

2. Browsers block uploads to another site unless it allows them (CORS). In the
   Azure portal, open the **renewedhope** storage account → **Settings →
   Resource sharing (CORS)** → **Blob service** tab, and add one rule:

   | Setting | Value |
   |---|---|
   | Allowed origins | `https://www.renewedhope.us,http://127.0.0.1:5000` (add the preview URL later) |
   | Allowed methods | `PUT`, `OPTIONS` |
   | Allowed headers | `content-type,x-ms-blob-type,x-ms-blob-content-type,x-ms-version,x-ms-client-request-id` |
   | Exposed headers | `x-ms-request-id` |
   | Max age | `3600` |

   Click **Save**. This rule only allows those sites to send uploads, and only
   with a signed URL from the site.

Without step 3 the form still works: paste the recording's link instead of
uploading.

## 4. Pictures (gallery)

Gallery pictures go in a second container, `images`, in the same storage
account. The site creates it on the first upload with public read access for
pictures only (people can view a picture by its link, but can't list the
container). Nothing to do unless your storage account blocks public access: if
an upload fails with a public-access error, open the storage account →
**Settings → Configuration**, set **Allow Blob anonymous access** to
*Enabled*, and save.

Uploads go through the site (not straight from the browser), so no CORS rule
is needed for pictures. Without an Azure connection string (e.g. locally),
pictures are saved in `instance/uploads/` instead.

## 5. Discord invite link

Both invite links on the old site have expired. In Discord:

1. Go to a **public** channel newcomers should land in (e.g. welcome or
   general). An invite opens the channel it was made from, and a private
   channel is a confusing first stop.
2. Right-click that channel → **Invite People** (or click the person-plus icon
   beside its name). The window should say "Recipients will land in #that-channel".
3. Click the small blue **Edit invite link** at the bottom, set **Expire after**
   to *Never* and **Max number of uses** to *No limit*, click **Generate a New
   Link**, and copy it. Paste it
in **Admin → Settings → Discord invite link**. Every "Join our Discord" button
uses it; they stay hidden until it is set.
