# Cloud News Monitor

A customizable, automated agent that monitors RSS feeds (AWS, Azure, GCP, etc.), categorizes news by topic using weighted keywords, and delivers daily reports via Email and Markdown files.

## Features
*   **Multi-Provider Support**: Monitor AWS, Azure, GCP, or any other provider independently.
*   **Smart Categorization**: Groups news into topics (Compute, AI/ML, Security, etc.) based on configurable keywords and weights.
*   **Deduplication**: Tracks seen items to ensure you never get duplicate alerts.
*   **"No News" Notifications**: Lets you know if nothing happened, so you're not left wondering if the script ran.
*   **External Configuration**: All feeds, domains, and settings are managed in `config.yaml`.

## Installation

1.  **Clone the repository**:
    ```bash
    git clone <repo-url>
    cd aws_news_monitor
    ```

2.  **Create a Virtual Environment**:
    ```bash
    python3 -m venv venv
    source venv/bin/activate
    ```

3.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    ```

4.  **Configure Credentials**:
    Create a `.env` file in the project root with your email details (required for email reports):
    ```ini
    EMAIL_USER=your-email@gmail.com
    EMAIL_PASSWORD=your-app-password
    EMAIL_TO=recipient@example.com
    ```
    *Note: For Gmail, use an [App Password](https://support.google.com/accounts/answer/185833).*

## Configuration (`config.yaml`)

The `config.yaml` file controls everything. You can define multiple providers, each with their own feeds and scoring logic.

### Global Settings
```yaml
settings:
  cutoff_days: 7  # How far back to look on the first run
  user_agent: "Mozilla/5.0..."
```

### Structure
```yaml
providers:
  aws:
    name: "AWS News Report"
    feeds:
      - https://aws.amazon.com/about-aws/whats-new/recent/feed/
    domain_scoring:
      Compute:
        EC2: 10
        Lambda: 10
  
  azure:
    name: "Azure Updates"
    feeds:
      - https://azurecomcdn.azureedge.net/en-us/updates/feed/
    domain_scoring:
      Compute:
        "Virtual Machines": 10
```

To add a new provider, simply add a new section under `providers` with its unique name (e.g., `gcp`).

## Usage

### Manual Execution
Run the script using the Python executable in your virtual environment.

**Run AWS Monitor (Default):**
```bash
./venv/bin/python src/aws_monitor.py
# OR
./venv/bin/python src/aws_monitor.py --provider aws
```

**Run Azure Monitor:**
```bash
./venv/bin/python src/aws_monitor.py --provider azure
```

### Scheduled Execution (macOS launchd)
To run automatically (e.g., daily), use `launchd`.

1.  **Copy the Example Plist**:
    ```bash
    cp deploy/com.example.awsnewsmonitor.plist ~/Library/LaunchAgents/com.faisalfareed.awsnewsmonitor.plist
    ```
2.  **Edit the Plist**: Open the file and update the paths to match your project location.
2.  To schedule different providers, create separate plist files (e.g., one for AWS, one for Azure) passing the `--provider` argument in the `ProgramArguments` section.

## Project Structure
*   `src/`: Source code (`aws_monitor.py`).
*   `config.yaml`: Configuration file.
*   `logs/`: Log files (`aws_monitor.log`).
*   `data/`: State files (`state_*.json`).
*   `deploy/`: Launchd plist files.
*   `reports/`: Generated markdown reports.

## Output
*   **Reports**: Saved in `reports/`.
*   **Email**: Sent to the address defined in `.env`.
*   **Logs**: Execution details are written to `logs/aws_monitor.log`.
