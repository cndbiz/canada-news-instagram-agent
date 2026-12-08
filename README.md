# Daily Canadian news Instagram agent for @canadianbusiness

Every day this agent collects Canadian news (with the Bank of Canada, Statistics Canada, business wires and politics feeds first in line), writes original captions with Claude, designs everything in the brand template, and publishes this plan (Toronto time):

| Time | Format | What |
|---|---|---|
| 7:00 AM | Story (4-5 frames) | Morning Brief: top 3 stories + what's coming today |
| 7:30 AM | Single post | Lead story of the morning |
| 10:00 AM | Carousel | Canadian brand spotlight (cover, 3 story slides, "who should we feature next?") |
| 12:30 PM | Reel (9 s animated) | Business / economy story |
| 5:00 PM | Carousel | Famous Canadian spotlight |
| 7:30 PM | Reel | Evening news story |
| 9:00 PM | Story | Today in Canada recap |
| Fridays 11:30 AM | Carousel | Week in Canada for professionals and entrepreneurs |
| Any time | Single post + Story | **Breaking**: rate decisions, major data, big business news (max 2/day) |

Notes:
- Interest rate decisions, CPI / jobs / GDP data, TSX moves and major Canadian company news are always prioritised.
- Politics is written strictly neutral, and every post credits its source.
- Spotlights rotate through `spotlights.yaml` (about 70 brands and people, alternating). Facts come from Wikipedia. There are no photos or logos of the subjects.
- Reels are silent by default. Add a royalty-free track as `reels.audio` in `config.yaml` if you have one.
- Stories via the API are images only: no polls, links or music stickers.
- While `approval.required: true`, each morning's drafts arrive as a GitHub issue "Drafts for YYYY-MM-DD". Comment `approve all`, `approve 1 3` or `skip 2`.

It all runs on GitHub Actions (free tier is plenty). Nothing needs to stay on.

## One-time setup

### 1. Repository
Push this folder to a **public** GitHub repo. Instagram downloads each image from a public URL, and the agent serves images straight from the repo. No secrets live in the code.

### 2. Secrets (repo Settings, then Secrets and variables, then Actions)
| Secret | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com, API keys |
| `IG_ACCESS_TOKEN` | Meta app, see step 3 |
| `IG_USER_ID` | optional; the agent looks it up |
| `PEXELS_API_KEY` | optional, free at pexels.com/api |

### 3. Instagram access token
1. The Instagram account must be a **Business** or **Creator** professional account.
2. At developers.facebook.com create an app (type: Business), add the **Instagram** product and choose **API setup with Instagram login**.
3. Under "Generate access tokens", add the @canadianbusiness account and generate a token. It needs `instagram_business_basic` and `instagram_business_content_publish`.
4. Save it as `IG_ACCESS_TOKEN`. It lasts 60 days, and the agent refreshes it every Monday.
5. Run the workflow manually with command `whoami` to confirm it sees the right account.

## Everyday use
- **Approve:** comment on the day's issue. Posts go out at the next post hour (or within the hour if that time has passed).
- **Go fully automatic:** set `approval.required: false` in `config.yaml`.
- **Change the plan:** edit `schedule.slots` in `config.yaml` (time, kind and format of each post).
- **Brand:** colours and tone are in `config.yaml`. Put a logo PNG in `assets/` and set `brand.logo`.
- **Run now:** Actions, then Instagram agent, then Run workflow (`draft` or `publish`).

## Content rules built in
- Summaries are written in original words and quote at most 5 words.
- Each post credits the source on the image and in the caption.
- Photos are free-licence Pexels images with photographer credit, or none.

## Files
- `agent/collect.py`: RSS collection and de-duplication
- `agent/write.py`: story selection and captions (Claude, structured output)
- `agent/spotlight.py`: brand and famous Canadian rotation
- `agent/render.py`: image templates (news, spotlight, carousel slides, Stories)
- `agent/reel.py`: animated Reels (Pillow frames + ffmpeg)
- `agent/publish.py`: Instagram API (create container, wait, publish)
- `agent/main.py`: hourly `tick`, approvals and commands
- `queue/`, `media/`, `state/`: daily drafts, images and used stories (committed by the workflow)
