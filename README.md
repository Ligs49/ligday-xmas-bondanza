# Ligday Xmas Bondanza — 2026

Christmas edition of the final Thanksgiving Streamlit app. $25 per participant, winner take all.

## First: safeguard Thanksgiving chat history

Before changing or redeploying anything, open the existing **Ligday Turkey Bonanza** live app, enter your admin password, and go to **Admin**. Download all four independent chat exports:

- Export comments backup → `turkey_comments.json`
- Export replies backup → `turkey_replies.json`
- Export polls and votes backup → `turkey_polls.json`
- Export photo reactions backup → `turkey_reactions.json`

Also save the separate full competition backup for your Thanksgiving archive if it is available (not for import into the Christmas pool). Keep these files private, not in GitHub. If the Thanksgiving app's local SQLite data has already disappeared, the history must be recovered from previously saved backups; the Python source alone does not contain live posts.

## 1. Create a NEW GitHub repo
1. Extract this ZIP.
2. At https://github.com/new, create a **private** repository named `ligday-xmas-bondanza`.
3. From the repo, use Add file → Upload files. Upload the extracted files directly to the root: `app.py`, `requirements.txt`, `README.md`, `photo1.jpeg`, `photo2.jpeg`, `photo3.jpeg` and `.gitignore`.
4. Commit changes to the `main` branch. Do not change the Thanksgiving repository.

## 2. Create a NEW Streamlit app
1. Go to https://share.streamlit.io and sign in with your GitHub account.
2. Choose Create app → Yup, I have an app / Deploy a public app from GitHub. Select the new repository, `main` branch, and main file path `app.py`.
3. Optional app URL: `ligday-xmas-bondanza-2026` (if available).
4. Under Advanced settings, choose Python 3.12 if available and paste in Secrets:

```toml
ADMIN_PASSWORD = "YOUR_PRIVATE_PASSWORD"
```

Replace the placeholder with your actual password. Do not commit secrets into GitHub. If you use PostgreSQL, supply a **new, dedicated** database as `XMAS_DATABASE_URL` (not your Thanksgiving database). Otherwise the new app uses `xmas_bondanza.sqlite3`. Local SQLite on Community Cloud is not durable across every reboot/redeployment; use a dedicated persistent database for reliable data retention, or keep frequent backups.

5. Deploy and wait for the app to start. If your family should not need to sign in, in App settings → Sharing choose This app is public and searchable. This exposes the chat/photos to anyone who accesses the app; for family-only access use specific invited viewers instead. Streamlit permits one private deployed app at a time; don't delete the Turkey app before exporting the history.

## 3. Restore the old conversation
1. In the **Xmas** app enter the admin password in the sidebar.
2. Open Admin and scroll to **Chat History — Keep the Thanksgiving conversation**.
3. Select Thanksgiving — four separate backups. Upload the four matching files into their labeled fields, confirm the visibility statement, and click Import chat history.
4. Verify counts and open Comments. Original post dates, names, pictures, videos, replies, polls, votes, and reactions should be there.
5. Use Export complete chat history to save all chat tables in one JSON file. Importing the same backups again is safe: existing IDs are kept; no duplicate posts or votes are created. Reactions to missing or replaced photos are skipped. Old Thanksgiving picks and settings are never imported by this tool.

The two apps are independent; this is a one-time historical copy, not a live synchronization. New Christmas posts appear only in the Christmas app.

## 4. Set the lines and begin the pool
The app automatically queries ESPN for the four scheduled games. If necessary, Admin → Refresh ESPN schedule and scores.

| Date | Matchup | Pacific kickoff |
| --- | --- | --- |
| Thu Dec 24 | Houston Texans @ Philadelphia Eagles | 5:15 PM |
| Fri Dec 25 | Green Bay Packers @ Chicago Bears | 10:00 AM |
| Fri Dec 25 | Buffalo Bills @ Denver Broncos | 1:30 PM |
| Fri Dec 25 | Los Angeles Rams @ Seattle Seahawks | 5:15 PM |

Enter the **home team** spread (negative for a favorite, positive for an underdog) and over/under for each game, then Save betting lines for each. Verify all eight markets. Check Publish & lock betting lines permanently, and click Save pool settings. From then on ESPN refresh changes scores and game status only, not betting lines. There is no odds API.

Share the new link. The names of submitted participants appear in the Leaderboard without revealing their private selections.

## 5. Contest operation
- 5 different markets: Lock (3), Parlay 1–3 (1 each), Other (1).
- All three correct parlay legs: +5 bonus, for 8 parlay points and 12 maximum overall.
- Push earns 0 (X). No repeated markets, including opposite sides of the same market.
- Tie: closest to combined FINAL points in Rams @ Seahawks.
- Any Christmas Eve pick requires the entire submission before 5:15 PM Pacific on Dec 24. At kickoff, ONLY selections for that game are shown; the rest and the tiebreaker remain private. Those entrants cannot change any picks after that cutoff.
- Without a Christmas Eve selection, submissions are accepted through the posted cutoff, by default 9:00 AM Pacific on Dec 25. Christmas Eve markets are removed from the form after kickoff.
- Before the applicable cutoff, only the admin can delete a prior submission so the participant can resubmit. Players cannot edit submitted picks themselves.
- **Do not choose Publish all participant picks on Christmas Eve**. The Eve-only picks reveal automatically. Once everyone has entered or the Christmas Day deadline has passed, confirm and click Publish all participant picks permanently in Admin. This closes all submissions.
- After kickoff or a completed game, Admin → Refresh ESPN schedule and scores. Scoring updates on refresh; live overs earn points when the total exceeds the line, and completed markets are disabled in What-If. The standings sort highest points first. The PDF tab is enabled after publication.
- Back up complete chat history regularly. After all entries are published, export the Christmas competition backup as well. The new competition restore accepts only Christmas backups.

## Local run (optional)
Create a Python 3.12 environment, install requirements, set ADMIN_PASSWORD as an environment variable, then:

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Verification
The source was adapted from the final saved Thanksgiving version and checked with Python compilation, a mocked ESPN four-game schedule plus extra-game filtering, cutoff/eligibility tests, locked-line refresh, live totals, score/tiebreak logic, PDF generation, and SQLite chat import/reimport/rollback tests. The production Streamlit deployment and live ESPN requests still need to be verified from your deployed app.
