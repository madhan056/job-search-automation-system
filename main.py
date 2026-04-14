import os
import json
import time
import logging
import requests
from typing import List, Dict
from serpapi import GoogleSearch
from dotenv import load_dotenv

load_dotenv()

# ==========================================
# CONFIGURATION & SETUP
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

SERPAPI_KEY = os.getenv("SERPAPI_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Validate required keys (NO GEMINI)
if not all([SERPAPI_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID]):
    logging.error("Missing required environment variables.")
    exit(1)

# ==========================================
# CONSTANTS
# ==========================================
LOCATION = "Chennai, Tamil Nadu, India"

SEARCH_QUERIES = [
    "Python Backend Developer OR Flask Developer OR Backend Engineer Python Chennai",
    "Software Developer Python OR Python API Developer OR REST API Developer Chennai",
    "Python DevOps OR Full Stack Developer Python OR Python Engineer Chennai"
]

# ==========================================
# FETCH JOBS
# ==========================================

def extract_apply_link(job: Dict) -> str:
    # Priority 1: Apply options (best source)
    apply_options = job.get("apply_options", [])
    if apply_options:
        return apply_options[0].get("link", "")

    # Priority 2: Related links
    related_links = job.get("related_links", [])
    if related_links:
        return related_links[0].get("link", "")

    return ""


def fetch_jobs_from_serpapi() -> List[Dict]:
    all_jobs = []
    seen_jobs = set()

    for query in SEARCH_QUERIES:
        logging.info(f"Searching: {query}")

        params = {
            "engine": "google_jobs",
            "q": query,
            "location": LOCATION,
            "hl": "en",
            "gl": "in",
            "qdr": "d",
            "api_key": SERPAPI_KEY
        }

        try:
            search = GoogleSearch(params)
            results = search.get_dict()
            jobs = results.get("jobs_results", [])

            for job in jobs:
                title = job.get("title", "").strip()
                company = job.get("company_name", "").strip()

                posted = job.get("detected_extensions", {}).get("posted_at", "").lower()
                if not posted:
                    continue
                if not any(x in posted for x in ["hour", "hours", "day", "days", "today"]):
                    continue
                if not title or not company:
                    continue

                job_key = (title.lower(), company.lower())

                if job_key in seen_jobs:
                    continue

                seen_jobs.add(job_key)

                link = extract_apply_link(job)
                if not link:
                    link = "https://www.google.com/search?q=" + title.replace(" ", "+")

                all_jobs.append({
                    "id": job.get("job_id") or f"{title}_{company}",
                    "title": title,
                    "company": company,
                    "location": job.get("location", ""),
                    "description": job.get("description", "")[:1000],
                    "via": job.get("via", "Unknown"),
                    "link": link
                })

        except Exception as e:
            logging.error(f"SerpApi error: {e}")

    logging.info(f"Total unique jobs fetched: {len(all_jobs)}")
    return all_jobs

# ==========================================
# RULE-BASED SCORING (NO GEMINI)
# ==========================================
def score_jobs(jobs: List[Dict]) -> List[Dict]:
    scored_jobs = []

    for job in jobs:
        score = 0
        text = (job["title"] + " " + job["description"]).lower()

        # STRICT LOCATION FILTER
        if "chennai" not in job["location"].lower():
            continue

        # REMOVE REMOTE JOBS
        if "remote" in text:
            continue

        # SKILL MATCHING
        if "python" in text:
            score += 3
        if "flask" in text or "backend" in text:
            score += 2
        if "api" in text or "rest" in text:
            score += 2
        if "postgresql" in text or "mysql" in text:
            score += 1
        if "docker" in text or "devops" in text:
            score += 2

        # STRICT EXPERIENCE FILTER
        experience_block_keywords = [
                "3 year", "4 year", "5 year", "6 year", "7 year",
                "2+ year", "3+ year", "4+ year",
                "mid-level", "senior", "lead", "manager"
            ]

        if any(keyword in text for keyword in experience_block_keywords):
            continue  # ❌ Skip job completely

        # BOOST correct experience jobs
        if "0-2" in text or "0 to 2" in text or "fresher" in text or "junior" in text:
            score += 2

        score = min(score, 10)

        job["score"] = score
        job["job_type"] = "Onsite/Hybrid"
        job["reason"] = "Matched Python/Backend/DevOps skills"

        scored_jobs.append(job)

    logging.info(f"Jobs after scoring: {len(scored_jobs)}")
    return scored_jobs

# ==========================================
# TELEGRAM SENDER
# ==========================================
def send_telegram_messages(jobs: List[Dict]):
    if not jobs:
        msg = "<b>🤖 Job Update</b>\n\nNo new jobs found today."
        _send(msg)
        return

    # FILTER SCORE >= 6
    jobs = [j for j in jobs if j["score"] >= 6]

    if not jobs:
        msg = "<b>🤖 Job Update</b>\n\nNo highly relevant jobs today."
        _send(msg)
        return

    # SORT BY SCORE
    jobs.sort(key=lambda x: x["score"], reverse=True)

    header = f"<b>🚀 {len(jobs)} Jobs Found</b>\n\n"
    messages = []
    current_msg = header

    for job in jobs:
        chunk = (
            f"<b>Job Title:</b> {job['title']}\n"
            f"<b>Company:</b> {job['company']}\n"
            f"<b>Location:</b> {job['location']}\n"
            f"<b>Type:</b> {job['job_type']}\n"
            f"<b>Source:</b> {job['via']}\n"
            f"<b>Score:</b> {job['score']}/10\n"
            f"<b>Apply:</b> <a href='{job['link']}'>Link</a>\n"
            "───────────────\n"
        )

        if len(current_msg) + len(chunk) > 4000:
            messages.append(current_msg)
            current_msg = chunk
        else:
            current_msg += chunk

    messages.append(current_msg)

    for msg in messages:
        _send(msg)
        time.sleep(1)

# ==========================================
# TELEGRAM API CALL
# ==========================================
def _send(text: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    try:
        response = requests.post(url, json=payload, timeout=10)

        if not response.ok:
            logging.error(f"Telegram error: {response.text}")

    except Exception as e:
        logging.error(f"Telegram request failed: {e}")

# ==========================================
# MAIN
# ==========================================
def main():
    logging.info("🚀 Job Automation Started")

    jobs = fetch_jobs_from_serpapi()
    scored = score_jobs(jobs)
    send_telegram_messages(scored)

    logging.info("✅ Automation Completed")

if __name__ == "__main__":
    main()