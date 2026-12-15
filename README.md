# Organization Job Radar

A GitHub Actions project that checks the configured organization pages once per day and publishes a consolidated RSS feed to GitHub Pages.

## Monitored organizations

The source URLs are in [`config/organizations.yml`](config/organizations.yml). No keyword filtering is applied. A few additional URLs are included where the supplied page links to a specific opportunity or an alternative application/contributor page.

## Setup

1. Create a new **public** GitHub repository named `job-radar` (or choose another name).
2. Upload the contents of this folder to the repository's default branch.
3. In **Settings → Pages**, set **Build and deployment** to **Deploy from a branch**, choose the default branch and `/docs`.
4. Edit `src/scraper.py`: replace `YOUR-GITHUB-USERNAME` and `YOUR-REPOSITORY` in the feed ID and alternate link with your GitHub username and repository name.
5. Open **Actions** and enable workflows if GitHub asks.
6. Run **Update job RSS feed** once using **Run workflow** to seed the feed. Subsequent runs happen daily at 15:00 UTC.
7. Subscribe your RSS reader to `https://YOUR-GITHUB-USERNAME.github.io/YOUR-REPOSITORY/feed.xml`.

## What it does

- Checks each configured page daily (plus explicitly configured supplemental pages).
- Reads schema.org JobPosting JSON-LD, job-like links, and table-based listings.
- Supports PDF job descriptions.
- Stores discovered listings in `data/seen_jobs.json` to avoid losing feed history when a page changes.
- Writes `docs/feed.xml`; GitHub Pages serves it as the RSS endpoint.

## Important limitations / initial audit notes

This is a best-effort scraper, not a guaranteed integration with each employer's applicant-tracking system. Website redesigns, JavaScript-only content, bot protection, and off-site application portals may require a site-specific parser. Review the Actions log periodically for failed checks and verify important listings on the employer's own site.

A first live audit of the supplied URLs found several special cases:

- BlueRibbon Coalition's careers page links to a Brass Legal Center clerkship page, so both are monitored.
- PERC's careers page links to its internship page, so both are monitored.
- Idaho Fish and Game exposes postings in HTML tables, which the scraper handles.
- Utah Open Lands currently links to a Director of Philanthropy PDF from its homepage; that PDF is included as a supplemental URL.
- Western Landowners Alliance's supplied page currently presents a “Ranch Job Board” link but not individual openings in the page's readable content. The page is monitored; its link target may need a site-specific integration if it changes.
- Strong Towns and Kaniksu Land Trust may display “no openings” or closed listings; those states are not treated as job postings.
- Bjorkman Media Co's homepage “Apply” link currently leads to a client application form, not a job application. The homepage and linked form are monitored for changes, but this is not a confirmed hiring channel.
- Overland Journal's supplied page is a staff/masthead page. Its “Write for Us” contributor page is also monitored; contributor pitches are not necessarily employment.
- Frontier Institute's page says it is hiring but the listing title/content may be rendered outside the basic page text; check its run logs and add a site-specific parser if needed.

## Schedule

The workflow runs once daily at 15:00 UTC. GitHub scheduled workflows can start later than the requested minute during periods of high load. Change the cron expression in `.github/workflows/update-feed.yml` if you prefer another time.

## Local run

```bash
pip install -r requirements.txt
python src/scraper.py
```

The feed is written to `docs/feed.xml`.
