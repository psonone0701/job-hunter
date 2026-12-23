# Job hunter: a skill for Claude

Finds live jobs that match your resume, scores them, tailors your resume, and fills in applications. It asks for your yes before submitting, unless you turn on auto-submit.

Claude does the searching, tailoring and form filling. You handle sign-ins, CAPTCHAs, emailed codes and the final yes.

## Install (Claude Code)
```
git clone https://github.com/psonone0701/job-hunter ~/.claude/skills/job-hunter
```
Then start a new Claude Code session. To update, run `git pull` in that folder.

You also need Chrome or Edge, and [uv](https://docs.astral.sh/uv/), which runs the Python scripts. Claude can install uv for you.

## Use
1. Type `/job-hunter set up my profile` and give it your resume.
2. Type `/job-hunter find me jobs`, or paste a job link.

`examples/` has a made-up resume that shows the format and the finished PDF.

## Your profile database
Tell Claude about your jobs and projects once, in as much detail as you like. For each job posting it searches that information by meaning, using a small model on your own computer, and builds a resume from what really matches. Try "interview me about my projects" or "which of my projects involve streaming?"

## Where jobs come from
- `scripts/fetch_boards.py` reads company job boards on Greenhouse, Lever and Ashby.
- `scripts/fetch_repos.py` reads GitHub projects that maintain job data, listed in `references/sources.json`:
  - [ats-scrapers by Stapply](https://github.com/kalil0321/ats-scrapers): millions of jobs worldwide (CC0)
  - [SimplifyJobs](https://github.com/SimplifyJobs/New-Grad-Positions) and [vanshb03](https://github.com/vanshb03/New-Grad-2027): entry-level roles and internships
  - [career-ops](https://github.com/career-ops-hq/career-ops): directory of company job boards (CC BY 4.0, Santiago Fernández de Valderrama)
- Claude also searches the web and other job sites.

To add a repo that uses one of these formats, add an entry to `references/sources.json`.

## Privacy
Your profile, the jobs found and your applications are saved in one SQLite file, `.job-hunter/jobs.db` in your home folder, not here. It is not encrypted. Never commit that folder, a real resume or a real application.

## Contributing
Work on a branch and open a pull request. Run the tests first; they use a fake form and send nothing:
```
uv run --no-project --with playwright tests/test_fill_form.py
uv run --no-project tests/test_tracker.py
uv run --no-project --with fastembed tests/test_search.py
```
Forms have been tried on Windows with Greenhouse. Ashby and Lever filling, Mac and Linux still need testing.

## License
MIT
