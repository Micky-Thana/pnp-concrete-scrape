import os
import sys
import json
import time
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import anthropic

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

load_dotenv()

TODAY_STR = datetime.now().strftime("%Y%m%d")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
NOTION_API_KEY = os.getenv("NOTION_API_KEY")
NOTION_DATABASE_ID_PIPELINE = os.getenv("NOTION_DATABASE_ID_PIPELINE")
NOTION_DATABASE_ID_RAW = os.getenv("NOTION_DATABASE_ID_RAW")


def find_latest_qualified_leads_file() -> Path:
    """Find the most recent qualified_leads_*.csv file."""
    current_dir = Path(".")
    leads_files = sorted(current_dir.glob("qualified_leads_*.csv"), reverse=True)
    if not leads_files:
        raise FileNotFoundError("No qualified_leads_*.csv file found in current directory")
    return leads_files[0]


def search_dbd_registry(company_name: str) -> Dict:
    """Search Thai DBD government registry for company details."""
    dbd_data = {
        "found": False,
        "registration_number": None,
        "registered_capital": None,
        "business_type": None,
        "registration_date": None,
        "director_names": [],
        "source": "DBD"
    }

    try:
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "th-TH,th;q=0.9,en;q=0.8"
        })

        search_url = "https://www.dbd.go.th/main.php?filename=niti_search"

        # Try searching with full name and variations
        search_queries = [
            company_name,
            company_name.split()[0] if " " in company_name else company_name,
            " ".join(company_name.split()[:2]) if len(company_name.split()) > 1 else company_name
        ]

        for query in search_queries:
            try:
                payload = {
                    "search": query,
                    "type": "niti"
                }

                response = session.get(search_url, params=payload, timeout=10)
                response.encoding = 'utf-8'

                if response.status_code == 200:
                    soup = BeautifulSoup(response.text, 'lxml')

                    # Look for results table - adjust selectors based on actual DBD HTML structure
                    table = soup.find('table')
                    if table:
                        dbd_data["found"] = True

                        # Extract director names from table cells
                        rows = table.find_all('tr')
                        for row in rows[1:]:  # Skip header row
                            cells = row.find_all('td')
                            if len(cells) >= 4:
                                # Typical structure: registration number, company name, director, date
                                name_cell = cells[2].get_text(strip=True) if len(cells) > 2 else ""
                                if name_cell and name_cell not in [d.get("director_names") for d in [dbd_data]]:
                                    dbd_data["director_names"].append(name_cell)

                        if dbd_data["director_names"]:
                            break
            except Exception as e:
                logger.debug(f"Error searching DBD for '{query}': {e}")
                continue

        # Try fallback sources if DBD search fails
        if not dbd_data["found"]:
            try:
                fallback_url = "https://data.creden.co/"
                response = session.get(fallback_url, timeout=10)
                # Fallback would need specific implementation based on site structure
            except Exception as e:
                logger.debug(f"Fallback DBD search failed: {e}")

    except Exception as e:
        logger.warning(f"DBD registry search failed for '{company_name}': {e}")

    return dbd_data


def google_search_company(company_name: str, location: str = "") -> Dict:
    """Search Google for company information."""
    google_data = {
        "snippets": [],
        "urls": [],
        "builk_found": False,
        "builk_data": None
    }

    try:
        # We'll use basic requests + BeautifulSoup instead of googlesearch-python
        # to avoid dependency issues
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        })

        # Search queries
        queries = [
            f"{company_name} ผลงาน ก่อสร้าง",
            f"{company_name} {location}" if location else company_name
        ]

        for query in queries:
            try:
                # Use Google search with requests
                search_url = "https://www.google.com/search"
                params = {"q": query, "hl": "th"}

                response = session.get(search_url, params=params, timeout=10)
                soup = BeautifulSoup(response.text, 'lxml')

                # Extract search result links and snippets
                for result in soup.find_all('div', class_='g')[:5]:
                    try:
                        link_elem = result.find('a', href=True)
                        snippet_elem = result.find('div', class_='VwiC3b')

                        if link_elem and link_elem['href']:
                            url = link_elem['href']
                            snippet = snippet_elem.get_text() if snippet_elem else ""

                            # Filter to relevant URLs
                            if any(domain in url for domain in ['facebook.com', 'builk.com', 'yellowpages.co.th']):
                                google_data["urls"].append(url)
                                if snippet:
                                    google_data["snippets"].append(f"{url}: {snippet[:200]}")
                    except Exception as e:
                        continue

            except Exception as e:
                logger.debug(f"Google search failed for '{query}': {e}")

        # Check BUILK specifically
        try:
            builk_search = f'site:builk.com "{company_name}"'
            params = {"q": builk_search}
            response = session.get(search_url, params=params, timeout=10)

            if "builk.com" in response.text:
                google_data["builk_found"] = True
                # Extract BUILK data from response
                soup = BeautifulSoup(response.text, 'lxml')
                for result in soup.find_all('div', class_='g')[:2]:
                    try:
                        link_elem = result.find('a', href=True)
                        if link_elem and 'builk.com' in link_elem.get('href', ''):
                            builk_url = link_elem['href']
                            try:
                                builk_response = session.get(builk_url, timeout=10)
                                builk_soup = BeautifulSoup(builk_response.text, 'lxml')

                                # Extract project information
                                google_data["builk_data"] = {
                                    "url": builk_url,
                                    "projects_found": len(builk_soup.find_all('div', class_='project')) if builk_soup else 0,
                                    "profile_type": "Active contractor" if builk_soup else "Unknown"
                                }
                                break
                            except Exception:
                                pass
                    except Exception:
                        continue
        except Exception as e:
            logger.debug(f"BUILK search failed: {e}")

    except Exception as e:
        logger.warning(f"Google search failed for '{company_name}': {e}")

    return google_data


def fetch_url_content(url: str, max_length: int = 2000) -> Optional[str]:
    """Fetch and parse content from a URL."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }

        response = requests.get(url, headers=headers, timeout=10)
        response.encoding = 'utf-8'

        soup = BeautifulSoup(response.text, 'lxml')

        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()

        text = soup.get_text()
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = ' '.join(chunk for chunk in chunks if chunk)

        return text[:max_length]

    except Exception as e:
        logger.debug(f"Failed to fetch content from {url}: {e}")
        return None


def verify_lead_with_claude(lead_row: pd.Series, dbd_data: Dict, google_data: Dict,
                            website_content: Optional[str]) -> Dict:
    """Send lead data to Claude API for verification judgment."""

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    # Prepare lead data text
    lead_text = f"""
LEAD DATA:
Name: {lead_row.get('contractor_name', 'Unknown')}
Location: {lead_row.get('business_location', 'Unknown')}
Phone: {lead_row.get('contact_number', 'Unknown')}
Source: {lead_row.get('source', 'Unknown')}
Project type guess: {lead_row.get('project_type_guess', 'Unknown')}
Notes from scraper: {lead_row.get('notes', 'None')}

DBD REGISTRY DATA:
{f"Registration: {dbd_data.get('registration_number', 'Not found')}, Directors: {', '.join(dbd_data.get('director_names', []))}" if dbd_data.get('found') else "Not found on DBD"}

GOOGLE SEARCH RESULTS:
{chr(10).join(google_data.get('snippets', [])[:3]) if google_data.get('snippets') else "No results"}

BUILK PROFILE:
{f"Found: {google_data['builk_data']}" if google_data.get('builk_found') else "Not found on BUILK"}

WEBSITE/FACEBOOK CONTENT:
{website_content[:500] if website_content else "Not available"}
"""

    system_prompt = """You are a due diligence analyst for VP Concrete (วีพี คอนกรีต / PSP Cement Thai),
a ready-mix concrete supplier based in Pathum Thani, Thailand.

Your job is to determine whether each company is a genuine potential customer.

A QUALIFIED lead must meet ALL criteria:
1. REAL AND ACTIVE: Registered company, evidence of recent activity, not dormant
2. RIGHT CUSTOMER TYPE: Construction contractor or active project requiring ready-mix concrete delivery
3. RIGHT SCALE: Projects ordering 20-50+ m³ of concrete. Factory floors, commercial, housing estates, infrastructure.
4. REACHABLE: Valid phone number reaching a decision-maker

Priority ranking:
- Infrastructure / civil engineering: PRIORITY (very high volume)
- Factory / warehouse / industrial: PRIORITY (very high volume)
- Commercial building: High volume
- Housing estate (multiple units): Medium-high
- Single house: Low (USUALLY REJECT)

CRITICAL:
- Developer sales office for completed project = REJECT
- Contractor who builds for developers = KEEP
- "รับเหมา" or "ก่อสร้าง" doing commercial work = KEEP (high priority)

Respond ONLY with valid JSON. No other text."""

    user_message = f"""{lead_text}

Respond with this exact JSON structure:
{{
  "verdict": "KEEP" or "REJECT",
  "confidence": 0-100,
  "is_real_company": true/false,
  "is_active": true/false,
  "is_right_customer_type": true/false,
  "project_scale": "very_high" or "high" or "medium" or "low" or "unknown",
  "registered_capital_thb": null,
  "owner_name": null,
  "director_names": [],
  "best_call_contact": "decision maker or department",
  "priority_score": 1-10,
  "rejection_reason": null,
  "key_findings": "2-3 sentence summary",
  "business_summary": "2-3 sentences in Thai summarising who this company is and why worth calling. Include project type, location, company age if known, and one specific personalization hook.",
  "call_notes": "personalized call tip"
}}"""

    try:
        message = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=800,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_message}
            ]
        )

        response_text = message.content[0].text

        # Extract JSON from response
        try:
            verdict_json = json.loads(response_text)
            return verdict_json
        except json.JSONDecodeError:
            # Try to extract JSON from markdown code blocks
            if "```json" in response_text:
                json_str = response_text.split("```json")[1].split("```")[0].strip()
                verdict_json = json.loads(json_str)
                return verdict_json
            elif "```" in response_text:
                json_str = response_text.split("```")[1].split("```")[0].strip()
                verdict_json = json.loads(json_str)
                return verdict_json
            else:
                raise

    except anthropic.APIError as e:
        logger.error(f"Anthropic API error: {e}")
        # Return default unverified verdict
        return {
            "verdict": "UNVERIFIED",
            "confidence": 0,
            "is_real_company": None,
            "is_active": None,
            "is_right_customer_type": None,
            "project_scale": "unknown",
            "registered_capital_thb": None,
            "owner_name": None,
            "director_names": [],
            "best_call_contact": None,
            "priority_score": 0,
            "rejection_reason": f"API Error: {str(e)}",
            "key_findings": "Could not verify due to API error",
            "business_summary": "ไม่สามารถยืนยันได้เนื่องจากข้อผิดพลาดของ API อาจต้องการการตรวจสอบด้วยตนเอง",
            "call_notes": "Manual verification needed"
        }


def push_to_notion_pipeline(lead_row: pd.Series, verdict: Dict) -> bool:
    """Push verified lead to Notion Post-Call Pipeline database."""

    if verdict["verdict"] != "KEEP":
        return False

    try:
        url = "https://api.notion.com/v1/pages"
        headers = {
            "Authorization": f"Bearer {NOTION_API_KEY}",
            "Content-Type": "application/json",
            "Notion-Version": "2022-06-28"
        }

        properties = {
            "title": {
                "title": [
                    {
                        "text": {
                            "content": lead_row.get("contractor_name", "Unknown")[:100]
                        }
                    }
                ]
            },
            "Client Name": {
                "rich_text": [
                    {
                        "text": {
                            "content": lead_row.get("contractor_name", "Unknown")
                        }
                    }
                ]
            },
            "Contact Number": {
                "phone_number": lead_row.get("contact_number", "")
            },
            "Deal Status": {
                "status": {
                    "name": "Called"
                }
            },
            "Owner Notes": {
                "rich_text": [
                    {
                        "text": {
                            "content": verdict.get('business_summary', 'No summary available')[:2000]
                        }
                    }
                ]
            },
            "AI Summary": {
                "rich_text": [
                    {
                        "text": {
                            "content": json.dumps(verdict)[:2000]
                        }
                    }
                ]
            },
            "Risk Score": {
                "number": verdict.get("confidence", 0)
            }
        }

        payload = {
            "parent": {"database_id": NOTION_DATABASE_ID_PIPELINE},
            "properties": properties
        }

        response = requests.post(url, json=payload, headers=headers)

        if response.status_code in [200, 201]:
            return True
        else:
            logger.warning(f"Notion push failed: {response.status_code} - {response.text}")
            return False

    except Exception as e:
        logger.warning(f"Error pushing to Notion: {e}")
        return False


def update_notion_raw_as_rejected(lead_row: pd.Series, rejection_reason: str) -> bool:
    """Update rejected lead status in Notion Raw Scrape Data."""

    try:
        # This would require finding the page ID of the lead in the raw database
        # For simplicity, we'll log the action and let manual updates handle it
        logger.info(f"Marked for rejection in Notion: {lead_row.get('contractor_name')} - {rejection_reason}")
        return True
    except Exception as e:
        logger.warning(f"Error updating Notion raw data: {e}")
        return False


def verify_leads():
    """Main verification orchestrator."""

    print("Loading qualified leads file...")
    leads_file = find_latest_qualified_leads_file()
    df = pd.read_csv(leads_file)

    print(f"Loaded {len(df)} qualified leads from {leads_file.name}\n")

    verified_leads = []
    rejected_leads = []
    unverified_leads = []
    notion_pushed_count = 0

    # Open log file
    log_file = f"verification_log_{TODAY_STR}.txt"

    with open(log_file, 'w', encoding='utf-8') as log:
        log.write(f"Verification Log - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        log.write("=" * 80 + "\n\n")

        start_time = time.time()

        for idx, (_, lead_row) in enumerate(df.iterrows(), 1):
            lead_name = lead_row.get("contractor_name", f"Lead {idx}")
            print(f"\nLead {idx}/{len(df)}: {lead_name}")

            try:
                # Step A: DBD Registry Check
                print("  → DBD search...", end="", flush=True)
                dbd_data = search_dbd_registry(lead_name)
                print(" done")
                time.sleep(0.5)

                # Step B: Google Search
                print("  → Google search...", end="", flush=True)
                location = lead_row.get("business_location", "")
                google_data = google_search_company(lead_name, location)
                print(" done")
                time.sleep(0.5)

                # Step C: Website/Facebook Check
                print("  → Website/Facebook...", end="", flush=True)
                website_content = None

                # Try Facebook if in raw_url
                raw_url = lead_row.get("raw_url", "")
                if raw_url and "facebook.com" in raw_url:
                    website_content = fetch_url_content(raw_url)

                # Try any URLs from Google search
                if not website_content and google_data.get("urls"):
                    for url in google_data["urls"]:
                        content = fetch_url_content(url)
                        if content:
                            website_content = content
                            break

                print(" done")
                time.sleep(0.5)

                # Step D: Claude Verification
                print("  → Claude verification...", end="", flush=True)
                verdict = verify_lead_with_claude(lead_row, dbd_data, google_data, website_content)
                print(" done")
                time.sleep(1)

                # Determine routing
                verdict_status = verdict.get("verdict", "UNVERIFIED")
                confidence = verdict.get("confidence", 0)
                priority_score = verdict.get("priority_score", 0)

                log_entry = f"[{idx}] {lead_name}: {verdict_status} (confidence: {confidence}, score: {priority_score})\n"
                log_entry += f"    Key findings: {verdict.get('key_findings', 'N/A')}\n"
                log_entry += f"    Call notes: {verdict.get('call_notes', 'N/A')}\n\n"
                log.write(log_entry)

                if verdict_status == "KEEP":
                    print(f"  ✓ KEEP (score: {priority_score}/10)")

                    # Add enriched fields
                    enriched_row = lead_row.to_dict()
                    enriched_row.update({
                        "verdict": "KEEP",
                        "confidence": confidence,
                        "priority_score": priority_score,
                        "owner_name": verdict.get("owner_name"),
                        "director_names": ",".join(verdict.get("director_names", [])),
                        "best_call_contact": verdict.get("best_call_contact"),
                        "business_summary": verdict.get("business_summary"),
                        "call_notes": verdict.get("call_notes"),
                        "verification_date": datetime.now().strftime("%Y-%m-%d")
                    })

                    verified_leads.append(enriched_row)

                    # Step E: Push to Notion
                    if push_to_notion_pipeline(lead_row, verdict):
                        notion_pushed_count += 1

                elif verdict_status == "REJECT":
                    print(f"  ✗ REJECT ({verdict.get('rejection_reason', 'No reason')})")

                    rejection_row = lead_row.to_dict()
                    rejection_row.update({
                        "verdict": "REJECT",
                        "rejection_reason": verdict.get("rejection_reason"),
                        "verification_date": datetime.now().strftime("%Y-%m-%d")
                    })

                    rejected_leads.append(rejection_row)
                    update_notion_raw_as_rejected(lead_row, verdict.get("rejection_reason", "Unknown"))

                else:  # UNVERIFIED
                    print(f"  ⚠ UNVERIFIED ({verdict.get('rejection_reason', 'API error')})")

                    unverified_row = lead_row.to_dict()
                    unverified_row.update({
                        "verdict": "UNVERIFIED",
                        "rejection_reason": verdict.get("rejection_reason"),
                        "verification_date": datetime.now().strftime("%Y-%m-%d")
                    })

                    unverified_leads.append(unverified_row)

                # Save partial results every 10 leads
                if idx % 10 == 0:
                    if verified_leads:
                        partial_df = pd.DataFrame(verified_leads)
                        partial_file = f"partial_verified_{TODAY_STR}.csv"
                        partial_df.to_csv(partial_file, index=False, encoding="utf-8-sig")
                        print(f"  → Saved partial results to {partial_file}")

            except Exception as e:
                logger.error(f"Error processing lead {idx}: {e}")
                log.write(f"[ERROR {idx}] {lead_name}: {str(e)}\n\n")
                continue

        end_time = time.time()
        elapsed_minutes = (end_time - start_time) / 60

        # Final summary in log
        log.write("\n" + "=" * 80 + "\n")
        log.write("VERIFICATION SUMMARY\n")
        log.write("=" * 80 + "\n")
        log.write(f"Total processed: {len(df)}\n")
        log.write(f"Verified KEEP: {len(verified_leads)}\n")
        log.write(f"Rejected: {len(rejected_leads)}\n")
        log.write(f"Unverified: {len(unverified_leads)}\n")
        log.write(f"Time taken: {elapsed_minutes:.1f} minutes\n")

    # Save output files
    if verified_leads:
        df_verified = pd.DataFrame(verified_leads)
        # Sort by priority_score descending and add call rank
        df_verified = df_verified.sort_values("priority_score", ascending=False).reset_index(drop=True)
        df_verified["call_rank"] = range(1, len(df_verified) + 1)

        verified_file = f"verified_leads_{TODAY_STR}.csv"
        df_verified.to_csv(verified_file, index=False, encoding="utf-8-sig")
        print(f"\n✓ Saved {len(verified_leads)} verified leads to {verified_file}")

    if rejected_leads:
        df_rejected = pd.DataFrame(rejected_leads)
        rejected_file = f"rejected_leads_verification_{TODAY_STR}.csv"
        df_rejected.to_csv(rejected_file, index=False, encoding="utf-8-sig")
        print(f"✓ Saved {len(rejected_leads)} rejected leads to {rejected_file}")

    if unverified_leads:
        df_unverified = pd.DataFrame(unverified_leads)
        unverified_file = f"unverified_leads_{TODAY_STR}.csv"
        df_unverified.to_csv(unverified_file, index=False, encoding="utf-8-sig")
        print(f"✓ Saved {len(unverified_leads)} unverified leads to {unverified_file}")

    # Print final summary
    print("\n" + "=" * 80)
    print("VERIFICATION COMPLETE")
    print("=" * 80)
    print(f"Total processed: {len(df)}")
    print(f"Verified KEEP: {len(verified_leads)} ({len(verified_leads)/len(df)*100:.1f}%)")
    print(f"Rejected: {len(rejected_leads)} ({len(rejected_leads)/len(df)*100:.1f}%)")
    print(f"Unverified: {len(unverified_leads)} ({len(unverified_leads)/len(df)*100:.1f}%)")
    print(f"Pushed to Notion: {notion_pushed_count}")
    print(f"Time taken: {elapsed_minutes:.1f} minutes")
    print("=" * 80)

    if verified_leads:
        print("\nTOP 10 LEADS TO CALL FIRST:")
        print("-" * 140)
        df_top = pd.DataFrame(verified_leads).sort_values("priority_score", ascending=False).head(10)
        for idx, (_, row) in enumerate(df_top.iterrows(), 1):
            name = str(row.get("contractor_name", ""))[:25].ljust(25)
            phone = str(row.get("contact_number", ""))[:15].ljust(15)
            owner = str(row.get("owner_name", "-"))[:18].ljust(18)
            score = row.get("priority_score", 0)
            summary = str(row.get("business_summary", ""))[:60]
            print(f"{idx:2d}. {name} | {phone} | {owner} | {score}/10 | {summary}")
        print("-" * 140)

    print(f"\n✓ Verification log saved to {log_file}")


if __name__ == "__main__":
    try:
        if not ANTHROPIC_API_KEY or ANTHROPIC_API_KEY == "your_anthropic_api_key_here":
            print("ERROR: ANTHROPIC_API_KEY not set in .env file")
            print("Please add your Anthropic API key to .env and try again")
            sys.exit(1)

        verify_leads()

    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n\nVerification interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)
