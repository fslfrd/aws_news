import requests
import feedparser
import json
import os
import smtplib
import datetime
import time
import re
import yaml
import logging
import argparse
import sys
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import parsedate_to_datetime
from dotenv import load_dotenv
from pathlib import Path
from bs4 import BeautifulSoup

# Load environment variables
BASE_DIR = Path(__file__).parent.parent.absolute()
load_dotenv(BASE_DIR / ".env")

# Global Config Placeholder
CONFIG = {}

def load_config(provider_name):
    global CONFIG
    config_path = BASE_DIR / "config.yaml"
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found at {config_path}")
    
    with open(config_path, "r") as f:
        full_config = yaml.safe_load(f)
        
    # Validate provider
    if provider_name not in full_config.get("providers", {}):
        raise ValueError(f"Provider '{provider_name}' not found in config.yaml")
        
    # Merge global settings with provider settings
    # Provider settings take precedence
    global_settings = full_config.get("settings", {})
    provider_config = full_config["providers"][provider_name]
    
    # Create a flat config structure for easier access
    CONFIG = {
        "settings": {**global_settings, **provider_config}, # Merge settings (e.g. user_agent)
        "paths": full_config.get("paths", {}),
        "feeds": provider_config.get("feeds", []),
        "domain_scoring": provider_config.get("domain_scoring", {}),
        "provider_name": provider_name
    }
    
    # Setup Logging
    logs_dir = BASE_DIR / CONFIG["paths"].get("logs_dir", "logs")
    logs_dir.mkdir(exist_ok=True)
    log_file = logs_dir / "aws_monitor.log"
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - [%(name)s] %(message)s',
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler()
        ]
    )
    logging.getLogger().name = provider_name.upper()
    logging.info(f"Configuration loaded for provider: {provider_name}")

def load_state():
    # Use provider-specific state file
    data_dir = BASE_DIR / CONFIG["paths"].get("data_dir", "data")
    data_dir.mkdir(exist_ok=True)
    
    state_filename = CONFIG["settings"].get("state_file", f"state_{CONFIG['provider_name']}.json")
    state_file = data_dir / state_filename
    
    if state_file.exists():
        try:
            with open(state_file, "r") as f:
                return set(json.load(f))
        except json.JSONDecodeError:
            return set()
    return set()

def save_state(seen_ids):
    data_dir = BASE_DIR / CONFIG["paths"].get("data_dir", "data")
    data_dir.mkdir(exist_ok=True)
    
    state_filename = CONFIG["settings"].get("state_file", f"state_{CONFIG['provider_name']}.json")
    state_file = data_dir / state_filename
    with open(state_file, "w") as f:
        json.dump(list(seen_ids), f)

def get_plain_text(html_content):
    if not html_content:
        return ""
    soup = BeautifulSoup(html_content, "html.parser")
    return soup.get_text(separator=" ").strip()

def get_domains(entry):
    domain_scoring = CONFIG.get("domain_scoring", {})
    scores = {domain: 0 for domain in domain_scoring}
    
    # Combine title and plain text summary for search
    summary_text = get_plain_text(entry.get("summary", ""))
    text_to_search = (entry.title + " " + summary_text)
    
    # Check tags if available
    tags = [t.term.lower() for t in entry.get("tags", [])]
    
    # Calculate scores
    for domain, keywords in domain_scoring.items():
        for keyword, weight in keywords.items():
            # Use regex with word boundaries for exact word matching
            pattern = rf"\b{re.escape(keyword)}\b"
            matches = len(re.findall(pattern, text_to_search, re.IGNORECASE))
            if matches > 0:
                scores[domain] += weight * matches
            
            # Check tags (simple substring check)
            for tag in tags:
                if keyword.lower() == tag or keyword.lower() in tag.split():
                    scores[domain] += weight
    
    # Find max score
    max_score = max(scores.values()) if scores else 0
    
    # If no significant match, return Other
    if max_score == 0:
        return ["Other"]
    
    # Return all domains that have at least 50% of the max score (to allow for legitimate overlaps)
    threshold = max(2, max_score * 0.5) 
    
    final_domains = [d for d, s in scores.items() if s >= threshold]
    
    # Fallback if everything was filtered out
    if not final_domains:
        final_domains = [d for d, s in scores.items() if s == max_score]
        
    return sorted(final_domains)

def clean_summary(html_summary):
    text = get_plain_text(html_summary)
    if not text:
        return "No summary available."
    
    # Truncate if too long
    if len(text) > 300:
        return text[:297] + "..."
    return text

def parse_date(date_struct):
    if not date_struct:
        return datetime.datetime.now()
    return datetime.datetime.fromtimestamp(time.mktime(date_struct))

def get_entry_published(entry):
    """Return the most accurate datetime available for a feed entry."""
    struct_time_fields = ["published_parsed", "updated_parsed"]
    for field in struct_time_fields:
        parsed = entry.get(field)
        if parsed:
            return parse_date(parsed)

    text_fields = ["published", "updated"]
    for field in text_fields:
        raw_value = entry.get(field)
        if raw_value:
            try:
                dt = parsedate_to_datetime(raw_value)
                if dt.tzinfo:
                    return dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
                return dt
            except (ValueError, TypeError):
                continue

    return datetime.datetime.now()

def fetch_news(seen_ids):
    new_items = []
    current_seen = seen_ids.copy()
    first_run = len(seen_ids) == 0
    
    cutoff_days = CONFIG.get("settings", {}).get("cutoff_days", 7)
    cutoff_date = datetime.datetime.now() - datetime.timedelta(days=cutoff_days)
    
    headers = {
        "User-Agent": CONFIG.get("settings", {}).get("user_agent", "Cloud News Monitor Agent")
    }
    
    rss_feeds = CONFIG.get("feeds", [])
    
    for feed_url in rss_feeds:
        logging.info(f"Fetching {feed_url}...")
        try:
            response = requests.get(feed_url, headers=headers, timeout=10)
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            logging.info(f"Feed status: {feed.get('status')}, Entries: {len(feed.entries)}")
            
            for entry in feed.entries:
                entry_id = entry.get("id", entry.link)
                published_date = get_entry_published(entry)

                if first_run and published_date < cutoff_date:
                    continue

                if entry_id in current_seen:
                    continue

                domains = get_domains(entry)
                clean_sum = clean_summary(entry.get("summary", ""))

                new_items.append({
                    "title": entry.title,
                    "summary": clean_sum,
                    "link": entry.link,
                    "published": published_date,
                    "published_str": published_date.strftime("%Y-%m-%d"),
                    "domains": domains,
                    "id": entry_id
                })
                current_seen.add(entry_id)
        except Exception as e:
            logging.error(f"Error fetching {feed_url}: {e}")
    
    return new_items, current_seen

def generate_markdown(items):
    if not items:
        return None
        
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    title = CONFIG.get("settings", {}).get("name", "Cloud News Report") # 'name' from provider config
    md = f"# {title} - {now}\n\n"
    
    # Group by domain
    domain_groups = {}
    for item in items:
        for domain in item["domains"]:
            if domain not in domain_groups:
                domain_groups[domain] = []
            domain_groups[domain].append(item)
            
    # Sort domains alphabetically
    sorted_domains = sorted(domain_groups.keys())
    
    for domain in sorted_domains:
        md += f"## {domain}\n"
        
        # Sort items by date (newest first)
        sorted_items = sorted(domain_groups[domain], key=lambda x: x['published'], reverse=True)
        
        for item in sorted_items:
            md += f"### [{item['published_str']}] [{item['title']}]({item['link']})\n"
            md += f"{item['summary']}\n\n"
            
    return md

def send_email(subject, body):
    email_user = os.getenv("EMAIL_USER")
    email_password = os.getenv("EMAIL_PASSWORD")
    email_to = os.getenv("EMAIL_TO")

    if not email_user or not email_password or not email_to:
        logging.warning("Email credentials or recipient not set. Skipping email.")
        return

    msg = MIMEMultipart()
    msg['From'] = email_user
    msg['To'] = email_to
    msg['Subject'] = subject

    msg.attach(MIMEText(body, 'markdown'))

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(email_user, email_password)
        text = msg.as_string()
        server.sendmail(email_user, email_to, text)
        server.quit()
        logging.info("Email sent successfully.")
    except Exception as e:
        logging.error(f"Failed to send email: {e}")

def main():
    parser = argparse.ArgumentParser(description="Cloud News Monitor")
    parser.add_argument("--provider", type=str, default="aws", help="Provider to run (e.g. aws, azure)")
    args = parser.parse_args()

    try:
        load_config(args.provider)
    except Exception as e:
        print(f"Failed to load config: {e}")
        sys.exit(1)

    logging.info(f"Starting News Monitor for {args.provider}...")
    seen_ids = load_state()
    new_items, updated_seen = fetch_news(seen_ids)
    
    reports_dir = BASE_DIR / CONFIG["paths"].get("reports_dir", "reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    if new_items:
        logging.info(f"Found {len(new_items)} new items.")
        report = generate_markdown(new_items)
        
        # Save to file
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        provider_prefix = args.provider.upper()
        filename = reports_dir / f"{provider_prefix}_News_{timestamp}.md"
        
        with open(filename, "w") as f:
            f.write(report)
        logging.info(f"Report saved to {filename}")
        
        # Send email
        subject_prefix = CONFIG.get("settings", {}).get("email_subject", f"{provider_prefix} News Update")
        send_email(f"{subject_prefix} - {timestamp}", report)
        
        # Update state
        save_state(updated_seen)
    else:
        logging.info("No new items found.")
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        
        title = CONFIG.get("settings", {}).get("name", "Cloud News Report")
        no_news_msg = f"# {title} - {timestamp}\n\nNo new news or blog posts found since the last run."
        
        # Save to file
        provider_prefix = args.provider.upper()
        filename = reports_dir / f"{provider_prefix}_News_{timestamp}_NoUpdates.md"
        with open(filename, "w") as f:
            f.write(no_news_msg)
        logging.info(f"No-news report saved to {filename}")
        
        # Send email
        subject_prefix = CONFIG.get("settings", {}).get("email_subject", f"{provider_prefix} News Update")
        send_email(f"{subject_prefix} - {timestamp} - No New Items", no_news_msg)

if __name__ == "__main__":
    main()
