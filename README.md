# Social Autoposter

Write your posts in one file, and GitHub Actions publishes them on schedule to
your **Facebook Page and Instagram**. X, Bluesky, Threads and LinkedIn are
supported too if you ever want them. You don't need a server or a scheduling
subscription, just a GitHub repository.

```yaml
# content/posts.yml
posts:
  - id: december-sale
    at: "2026-12-05 09:00"
    text: |
      Our December sale starts today: 20% off everything until Sunday! 🎁
      Link in bio. #sale #shopsmall
    image: media/sale.jpg
```

## How it works

- The **Autopost** workflow runs every hour. Each run publishes any post whose
  time has passed and that hasn't gone out yet.
- Every successful post is written to `content/posted.json` and committed back
  to the repo. That log is how each post goes to each platform **exactly once**.
- If one platform fails (for example, an expired token), the others still go
  out. The failed platform is retried the next hour, and GitHub notifies you
  that the run failed (by email, with default settings).
- The **Check posts** workflow runs whenever you change the queue. It catches
  mistakes before they matter: text too long for X, a missing image, a typo
  in a field name.

## Setup

1. **Create a GitHub repository and add these files.**
   *Public or private?* Secrets stay hidden either way, but in a public repo
   anyone can read your upcoming posts. Instagram downloads each image from a
   public link. In a public repo that just works. In a private repo you need to
   host the images somewhere public (see [Images](#images)).
2. **Edit `config.yml`.** Set your `timezone`. Posts already go to
   `facebook` and `instagram` by default.
3. **Add your credentials** as repository secrets: *Settings → Secrets and
   variables → Actions → New repository secret*. For Facebook and Instagram
   that's four secrets. Getting them is described in
   [Facebook and Instagram setup](#facebook-and-instagram-setup).
4. **Test them.** Go to *Actions → Autopost → Run workflow*, choose `check`
   and run it. Facebook and Instagram should both show `OK` and the
   account they will post as. Nothing gets posted.
5. **Add posts** to `content/posts.yml`. Delete the two examples, or remove
   their `draft: true` lines and change their times. You can edit the file
   right on github.com. Run the workflow with `dry-run` any time to see what
   would go out next.

From then on the hourly schedule does the rest.

## Writing posts

| Field | | |
|---|---|---|
| `id` | required | Unique name. Never reuse one: the id is how reposts are prevented. |
| `at` | required | `"YYYY-MM-DD HH:MM"` in the timezone from `config.yml`. You can also write an explicit offset such as `"2026-12-05T09:00+01:00"`. |
| `text` | | The post. Use `\|` for multiple lines. |
| `image` | | A file inside `content/`, e.g. `media/sale.jpg` |
| `image_url` | | Use an image that's already online instead |
| `video` | | A vertical MP4 inside `content/`, posted as a Reel on Facebook and Instagram |
| `thumb_ms` | | Which moment of the video (in milliseconds) Instagram uses as the cover |
| `alt` | | Image description for screen readers |
| `platforms` | | Overrides `default_platforms` for this post, e.g. `[x, linkedin]` |
| `overrides` | | Per-platform changes: `text`, `image`, `image_url`, `alt`, or `skip: true` |
| `draft` | | `true` = never post. Problems in drafts are only warnings. |

Different text per platform:

```yaml
  - id: hiring
    at: "2026-12-08 10:00"
    text: We're hiring a designer! https://example.com/jobs #hiring
    overrides:
      linkedin:
        text: |
          We're hiring a product designer to join our team of 12.
          Remote-friendly, full-time. Details and how to apply: https://example.com/jobs
      instagram:
        skip: true
```

**Re-posting:** give the post a new `id`. Deleting its entry from
`content/posted.json` also works.

## Images

Put images in `content/media/` and refer to them as `media/name.jpg`.

Instagram and Threads don't accept uploads. They download the image from a URL:

- **Public repo:** automatic. The image is served from `raw.githubusercontent.com`.
- **Private repo:** upload your `content/` folder somewhere public (S3, Cloudflare
  R2, your website) and set `media_base_url` in `config.yml`. You can also give
  each post an `image_url`.

| | Characters | Image formats | Max image size |
|---|---|---|---|
| X | 280 (links count as 23) | jpg, png, gif, webp | 5 MB |
| Bluesky | 300 | jpg, png, webp | 1 MB |
| Facebook Page | 63,206 | jpg, png, gif | 4 MB |
| Instagram | 2,200 (max 30 hashtags) | **jpg only, image required, shape 4:5 to 1.91:1** | 8 MB |
| Threads | 500 | jpg, png | 8 MB |
| LinkedIn | 3,000 | jpg, png, gif | 8 MB |

**Instagram tips:** export images as **JPG** (Canva and phone screenshots are
often PNG). Use a square (1080×1080) or 4:5 portrait (1080×1350) shape:
phone-shaped 9:16 photos are rejected by the API, and the "Check posts"
workflow will flag them. Instagram posts are single photos for now. Carousels,
Reels and Stories aren't supported yet.

## Facebook and Instagram setup

**What you need first**

- A **Facebook Page**. Meta's API can't post to personal Facebook profiles,
  only to Pages. Creating a Page is free.
- An **Instagram professional account** (Business or Creator). Switching is
  free, in the Instagram app under *Settings → Account type and tools*. The
  account must be **connected to your Facebook Page** (from the Page's
  settings, or in Meta Business Suite).

Both use the same Meta app and the same token, so you only do this once. No
App Review is needed to post to your own Page and Instagram account.

### Facebook Page

1. Create an app at [developers.facebook.com](https://developers.facebook.com/apps) (type: Business).
2. In the [Graph API Explorer](https://developers.facebook.com/tools/explorer/),
   select your app and generate a user token with `pages_manage_posts`,
   `pages_read_engagement` and `pages_show_list`, plus `instagram_basic` and
   `instagram_content_publish` for Instagram.
3. Make the token long-lived: paste it into the
   [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/)
   and click *Extend Access Token*.
4. Back in the Explorer, using the long-lived token, request `me/accounts`.
   Copy your Page's `id` and `access_token`. A Page token obtained this way
   does not expire.

| Secret | Value |
|---|---|
| `FACEBOOK_PAGE_ID` | the Page `id` |
| `FACEBOOK_PAGE_TOKEN` | the Page `access_token` |

### Instagram

1. Do the Facebook steps above, including the two Instagram permissions.
2. In the Explorer, request `<page-id>?fields=instagram_business_account`. The `id` it returns is your Instagram user id.

| Secret | Value |
|---|---|
| `INSTAGRAM_USER_ID` | the `instagram_business_account` id |
| `INSTAGRAM_TOKEN` | the Page access token from the Facebook steps |

## Other platforms (optional)

### Bluesky: easiest, free

1. In Bluesky: *Settings → Privacy and security → App passwords → Add App Password*.

| Secret | Value |
|---|---|
| `BLUESKY_HANDLE` | e.g. `yourname.bsky.social` |
| `BLUESKY_APP_PASSWORD` | the app password (not your login password) |

### X

1. Sign up at [developer.x.com](https://developer.x.com) and create an app.
   X charges for most API use, and its plans change often, so check the current pricing there.
2. In the app's *User authentication settings*, set permissions to **Read and write**.
3. Under *Keys and tokens*, copy the API key and secret. Then generate an
   access token and secret. Do this **after** step 2, because tokens made
   earlier stay read-only.

| Secret | Value |
|---|---|
| `X_API_KEY` / `X_API_SECRET` | API key and secret (also called the consumer key) |
| `X_ACCESS_TOKEN` / `X_ACCESS_TOKEN_SECRET` | access token and secret |

### Threads

1. Create a Meta app with the **Threads** use case. Grant it `threads_basic`
   and `threads_content_publish`, and add your Threads account as a tester.
   Accept the invite in Threads under *Settings → Account → Website permissions*.
2. Generate a token and exchange it for a long-lived one (valid 60 days).

| Secret | Value |
|---|---|
| `THREADS_TOKEN` | the long-lived token |
| `THREADS_USER_ID` | optional. `check` shows it. |

Before the 60 days are up, refresh the token and update the secret:
`https://graph.threads.net/refresh_access_token?grant_type=th_refresh_token&access_token=<token>`

### LinkedIn

1. Create an app at [linkedin.com/developers](https://www.linkedin.com/developers/apps).
   LinkedIn asks you to associate the app with a company page.
2. Under *Products*, add **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**.
3. Generate a token with the scopes `openid profile w_member_social` (in the
   developer portal's *OAuth token tools*). Tokens last 60 days.

| Secret | Value |
|---|---|
| `LINKEDIN_TOKEN` | the access token |
| `LINKEDIN_AUTHOR` | leave unset to post as yourself. For a company page: `urn:li:organization:<id>` (the number in the page's admin URL). This requires LinkedIn's Community Management API product, which LinkedIn reviews before granting. |

### Tokens that expire

| Platform | Lifetime | What to do |
|---|---|---|
| Bluesky, X | don't expire | |
| Facebook / Instagram | Page token from a long-lived user token: doesn't expire | Redo the steps if you change your password or remove the app |
| Threads | 60 days | Refresh it (link above) and update the secret |
| LinkedIn | 60 days | Generate a new one and update the secret |

When a token expires, the run fails and GitHub notifies you. Run `check` after
updating a secret.

## Good to know

- **Timing:** runs happen hourly at :17 UTC, and GitHub can start scheduled
  runs late when it's busy. A post goes out on the first run after its time.
  For tighter timing, change the `cron` line in
  `.github/workflows/autopost.yml`, e.g. `"*/15 * * * *"`. Each run uses
  about a minute of Actions time. Public repos have no limit; private repos
  have a monthly free allowance.
- **Late posts:** a post more than `max_late_hours` (default 24) overdue is
  skipped with a warning instead of going out late. This stops a backlog from
  flooding your accounts all at once.
- **Inactive repos:** GitHub pauses scheduled workflows in public repos after
  60 days with no repository activity. Each published post adds a commit, which
  counts as activity. If the workflow does get paused, re-enable it from the
  Actions tab.
- **Optional repository variables** (*Settings → Secrets and variables →
  Actions → Variables*):
  - `GRAPH_API_VERSION` (default `v26.0`)
  - `LINKEDIN_VERSION` (default `202608`). LinkedIn retires each version
    after about a year, so bump it if LinkedIn starts rejecting the version.
  - `BLUESKY_PDS`, if your account isn't on bsky.social

## Running it on your computer

```bash
pip install -r requirements.txt
python -m autopost validate     # check the queue and show the schedule
python -m autopost dry-run      # what would be posted right now
python -m autopost dry-run --now "2026-12-05 09:30"   # ...or at another time
python -m autopost check        # test credentials (export the secrets as env vars first)
python -m autopost post         # publish what's due
```

Tests: `pip install -r requirements-dev.txt && python -m pytest`
