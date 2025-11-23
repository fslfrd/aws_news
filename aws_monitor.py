import requests
import feedparser
import json
import os
import smtplib
import datetime
import time
import re
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import parsedate_to_datetime
from dotenv import load_dotenv
from pathlib import Path
from bs4 import BeautifulSoup

# Load environment variables
BASE_DIR = Path(__file__).parent.absolute()
load_dotenv(BASE_DIR / ".env")

# Configuration
RSS_FEEDS = [
    "https://aws.amazon.com/about-aws/whats-new/recent/feed/",
    "https://aws.amazon.com/blogs/aws/feed/"
]
STATE_FILE = BASE_DIR / "state.json"
REPORTS_DIR = BASE_DIR / "reports"
EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
EMAIL_TO = os.getenv("EMAIL_TO")

# Date cutoff applicable only on the first run (when no state exists)
CUTOFF_DATE = datetime.datetime.now() - datetime.timedelta(days=10)

# Domain Keywords/Tags Mapping
# ... (Keep existing DOMAIN_MAP) ...
# Domain Keywords/Tags Mapping with Weights
# Weight 10: Specific Service Names (Strongest indicator)
# Weight 5: Specific Features/Concepts
# Weight 1: Generic Terms (Weak indicator)
# Domain Keywords/Tags Mapping with Weights
# Weight 20: Very Specific/Priority Matches (e.g. "SageMaker Unified Studio" > "SageMaker")
# Weight 10: Specific Service Names (Strongest indicator)
# Weight 5: Specific Features/Concepts
# Weight 1: Generic Terms (Weak indicator)
DOMAIN_SCORING = {
    "AI/ML": {
        "Bedrock": 10, "AgentCore": 10, "LLM": 10, "Model providers": 10, "RAG": 10, "Knowledgebase": 10, "SageMaker": 10, "Evaluations": 10,
        "AI": 1, "Machine Learning": 5, "Generative AI": 5, "Q": 10, "Rekognition": 10, "Polly": 10, "Transcribe": 10, "Translate": 10, "Comprehend": 10, "Textract": 10, "Kendra": 10
    },
    "Data & Analytics": {
        "SageMaker Unified Studio": 20, "Jupyter": 10, "Athena": 10, "Iceberg": 10, "EMR": 10, "Spark": 10, "OpenSearch": 10, "Glue": 10, "MSK": 10, "MWAA": 10,
        "Analytics": 1, "Data": 1, "Kinesis": 10, "QuickSight": 10, "DataZone": 10, "Clean Rooms": 10, "Kafka": 5
    },
    "Compute": {
        "EC2": 10, "Lambda": 10, "EKS": 10, "Fargate": 10, "ECS": 10, "AZ": 10, "Local Zones": 10, "Outposts": 10,
        "Compute": 1, "Serverless": 2, "Container": 2, "Instance": 1, "App Runner": 10, "Batch": 10, "Elastic Beanstalk": 10, "Lightsail": 10
    },
    "Network": {
        "CloudFront": 10, "Route 53": 10, "ALB": 10, "NLB": 10, "IPv4": 10, "IPv6": 10, "VPC": 10, "NFW": 10, "Network Firewall": 10,
        "Network": 1, "Traffic": 1, "DNS": 2, "Direct Connect": 10, "Global Accelerator": 10, "PrivateLink": 10, "Cloud WAN": 10, "VPN": 5, "ELB": 10, "Load Balancer": 5
    },
    "Storage": {
        "S3": 10, "EBS": 10, "EFS": 10, "FSx": 10,
        "Storage": 1, "Volume": 1, "Snapshot": 1, "Glacier": 10, "Backup": 10, "Storage Gateway": 10
    },
    "Databases": {
        "Aurora": 10, "PostgreSQL": 5, "MySQL": 5, "DSQL": 10, "ODB@AWS": 10, "Oracle Database@AWS": 10, "RDS": 10, "Global Database": 10, "DMS": 10, "SAP": 10, "SQL Server": 10,
        "Database": 1, "DynamoDB": 10, "ElastiCache": 10, "Neptune": 10, "Redshift": 10, "Timestream": 10, "Keyspaces": 10, "MemoryDB": 10, "DocumentDB": 10, "NoSQL": 1
    },
    "Security": {
        "IAM": 10, "SCP": 10, "SAML": 10, "OAUTH": 10, "Security Lake": 10, "Config": 10, "Audit": 5, "STS": 10, "Attribute Based Access": 10, "ABAC": 10, "KMS": 10, "CMK": 10,
        "Security": 1, "Compliance": 1, "Encryption": 2, "GuardDuty": 10, "WAF": 10, "Shield": 10, "Inspector": 10, "Macie": 10, "Secrets Manager": 10, "Cognito": 10, "Certificate Manager": 10, "Security Hub": 10, "Firewall": 5, "Identity": 2
    },
    "Observability": {
        "CloudWatch": 10, "CloudTrail": 10, "Grafana": 10, "Prometheus": 10, "Database Insights": 10, "X-Ray": 10, "Container Insights": 10,
        "Observability": 5, "Monitoring": 1
    },
    "IaC": {
        "CloudFormation": 10, "CDK": 10, "Terraform": 10, "SDK": 10,
        "Infrastructure as Code": 5
    },
    "IOT": {
        "IOT": 10, "IOT Core": 10
    },
    "Management": {
        "Management Console": 10, "Regions": 10, "Control Tower": 10,
        "Management": 1, "Systems Manager": 10, "Control Tower": 10, "Organizations": 10, "License Manager": 10, "Health": 5
    },
    "DevTools": {
        "Q Developer": 10, "Kiro": 10, "CodeBuild": 10, "CodePipeline": 10, "CodeDeploy": 10, "CodeCommit": 10, "CodeCatalyst": 10, "Device Farm": 10,
        "DevOps": 1, "CLI": 2, "IDE": 2
    },
    "FSI": {
        "Financial Services": 10, "Payments": 10, "Nasdaq": 10, "JPMC": 10, "Goldman Sachs": 10, "Itau": 10, "BBVA": 10, "Capital Markets": 10,
    }
}

def load_state():
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r") as f:
                return set(json.load(f))
        except json.JSONDecodeError:
            return set()
    return set()

def save_state(seen_ids):
    with open(STATE_FILE, "w") as f:
        json.dump(list(seen_ids), f)

def get_plain_text(html_content):
    if not html_content:
        return ""
    soup = BeautifulSoup(html_content, "html.parser")
    return soup.get_text(separator=" ").strip()

def get_domains(entry):
    scores = {domain: 0 for domain in DOMAIN_SCORING}
    
    # Combine title and plain text summary for search
    summary_text = get_plain_text(entry.get("summary", ""))
    text_to_search = (entry.title + " " + summary_text)
    
    # Check tags if available
    tags = [t.term.lower() for t in entry.get("tags", [])]
    
    # Calculate scores
    for domain, keywords in DOMAIN_SCORING.items():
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
    # But filter out very low scores (e.g. just 1 point) if there is a high score
    threshold = max(2, max_score * 0.5) 
    
    final_domains = [d for d, s in scores.items() if s >= threshold]
    
    # Fallback if everything was filtered out (unlikely if max_score > 0)
    if not final_domains:
        final_domains = [d for d, s in scores.items() if s == max_score]
        
    return sorted(final_domains)

def clean_summary(html_summary):
    text = get_plain_text(html_summary)
    if not text:
        return "No summary available."
    
    # Truncate if too long (e.g., 300 chars)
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
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36"
    }
    
    for feed_url in RSS_FEEDS:
        print(f"Fetching {feed_url}...")
        try:
            response = requests.get(feed_url, headers=headers, timeout=10)
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            print(f"Feed status: {feed.get('status')}, Entries: {len(feed.entries)}")
            
            for entry in feed.entries:
                entry_id = entry.get("id", entry.link)
                published_date = get_entry_published(entry)

                if first_run and published_date < CUTOFF_DATE:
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
            print(f"Error fetching {feed_url}: {e}")
    
    return new_items, current_seen

def generate_markdown(items):
    if not items:
        return None
        
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    md = f"# AWS News Report - {now}\n\n"
    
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
    if not EMAIL_USER or not EMAIL_PASSWORD or not EMAIL_TO:
        print("Email credentials or recipient not set. Skipping email.")
        return

    msg = MIMEMultipart()
    msg['From'] = EMAIL_USER
    msg['To'] = EMAIL_TO
    msg['Subject'] = subject

    msg.attach(MIMEText(body, 'markdown')) # Sending as plain text/markdown

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(EMAIL_USER, EMAIL_PASSWORD)
        text = msg.as_string()
        server.sendmail(EMAIL_USER, EMAIL_TO, text)
        server.quit()
        print("Email sent successfully.")
    except Exception as e:
        print(f"Failed to send email: {e}")

def main():
    print("Starting AWS News Monitor...")
    seen_ids = load_state()
    new_items, updated_seen = fetch_news(seen_ids)
    
    if new_items:
        print(f"Found {len(new_items)} new items.")
        report = generate_markdown(new_items)
        
        # Save to file
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        filename = REPORTS_DIR / f"AWS_News_{timestamp}.md"
        REPORTS_DIR.mkdir(exist_ok=True)
        with open(filename, "w") as f:
            f.write(report)
        print(f"Report saved to {filename}")
        
        # Send email
        send_email(f"AWS News Update - {timestamp}", report)
        
        # Update state
        save_state(updated_seen)
    else:
        print("No new items found.")
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        
        # Optional: Save a "no news" report if desired, or just log it. 
        # User asked for: "email and report will mention no news or blogs found"
        
        no_news_msg = f"# AWS News Report - {timestamp}\n\nNo new news or blog posts found since the last run."
        
        # Save to file
        filename = REPORTS_DIR / f"AWS_News_{timestamp}_NoUpdates.md"
        REPORTS_DIR.mkdir(exist_ok=True)
        with open(filename, "w") as f:
            f.write(no_news_msg)
        print(f"No-news report saved to {filename}")
        
        # Send email
        send_email(f"AWS News Update - {timestamp} - No New Items", no_news_msg)

if __name__ == "__main__":
    main()
