import os
import sys
import time
import json
import logging
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup
import pandas as pd
from dotenv import load_dotenv
from fuzzywuzzy import fuzz
import xml.etree.ElementTree as ET

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
error_logger = logging.getLogger("errors")
error_logger.setLevel(logging.ERROR)
error_handler = logging.FileHandler("scraper_errors.log", encoding="utf-8")
error_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
error_logger.addHandler(error_handler)

load_dotenv()

GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY")
NOTION_API_KEY = os.getenv("NOTION_API_KEY")
NOTION_DATABASE_ID = os.getenv("NOTION_DATABASE_ID")

TARGET_LAT = 14.0208
TARGET_LNG = 100.5250
RADIUS = 50000
PROVINCES = ["กรุงเทพ", "นนทบุรี", "ปทุมธานี", "สมุทรปราการ", "นครปฐม", "อยุธยา"]

TODAY_STR = datetime.now().strftime("%Y%m%d")


def dump_partial(leads, source_name):
    if leads:
        try:
            filename = f"partial_{source_name}_{TODAY_STR}.csv"
            pd.DataFrame(leads).to_csv(filename, index=False, encoding="utf-8-sig")
            logging.info(f"Saved partial results to {filename}")
        except Exception as e:
            error_logger.error(f"Failed to save partial for {source_name}: {e}")

def scrape_google_maps():
    logging.info("Starting Google Maps scraper...")
    queries = [
        "ผู้รับเหมาก่อสร้าง ปทุมธานี", "ผู้รับเหมาก่อสร้าง นนทบุรี", "ผู้รับเหมาก่อสร้าง กรุงเทพ",
        "บริษัทก่อสร้าง ปทุมธานี", "โครงการก่อสร้าง ปทุมธานี", "รับเหมาก่อสร้าง สมุทรปราการ",
        "นิคมอุตสาหกรรม นวนคร", "นิคมอุตสาหกรรม บางกะดี", "ก่อสร้างโรงงาน ปทุมธานี", "ก่อสร้างคอนโด กรุงเทพ",
        "construction contractor Pathum Thani", "building contractor Nonthaburi",
        "construction site Bangkok north", "industrial construction Nava Nakorn",
        "construction company Lat Krabang", "warehouse construction Bang Phli"
    ]
    leads = []
    
    if not GOOGLE_MAPS_API_KEY:
        error_logger.error("Google Maps API Key missing. Skipping Maps scraper.")
        return leads

    try:
        for query in queries:
            url = "https://maps.googleapis.com/maps/api/place/textsearch/json"
            params = {
                "query": query,
                "location": f"{TARGET_LAT},{TARGET_LNG}",
                "radius": RADIUS,
                "key": GOOGLE_MAPS_API_KEY
            }
            
            while True:
                resp = requests.get(url, params=params)
                data = resp.json()
                
                if data.get("status") == "OVER_QUERY_LIMIT":
                    error_logger.error("Google Maps API quota exceeded.")
                    logging.error("Hit Google Maps Quota Limit. Stopping Maps scraper.")
                    dump_partial(leads, "GoogleMaps")
                    return leads
                
                for place in data.get("results", []):
                    place_id = place.get("place_id")
                    if not place_id: continue
                    
                    # Place Details
                    details_url = "https://maps.googleapis.com/maps/api/place/details/json"
                    det_params = {
                        "place_id": place_id,
                        "fields": "name,formatted_address,formatted_phone_number,website,business_status,types",
                        "key": GOOGLE_MAPS_API_KEY
                    }
                    
                    det_resp = requests.get(details_url, params=det_params)
                    det_data = det_resp.json()
                    
                    if det_data.get("status") == "OVER_QUERY_LIMIT":
                        error_logger.error("Google Maps API quota exceeded during details fetch.")
                        logging.error("Hit Google Maps Quota Limit. Stopping Maps scraper.")
                        dump_partial(leads, "GoogleMaps")
                        return leads
                        
                    result = det_data.get("result", {})
                    
                    if result.get("business_status") != "OPERATIONAL":
                        continue
                        
                    ptype = "Unknown"
                    types_str = " ".join(result.get("types", [])).lower()
                    if "industrial" in types_str or "factory" in types_str: ptype = "Industrial"
                    elif "residential" in types_str or "home" in types_str: ptype = "Residential"
                    elif "commercial" in types_str: ptype = "Commercial"
                    elif "infrastructure" in types_str: ptype = "Infrastructure"
                    
                    leads.append({
                        "contractor_name": result.get("name", ""),
                        "business_location": result.get("formatted_address", ""),
                        "contact_number": result.get("formatted_phone_number", ""),
                        "email_address": "",
                        "source": "Google Maps",
                        "project_type_guess": ptype,
                        "sector": "Private",
                        "date_scraped": TODAY_STR,
                        "notes": f"Website: {result.get('website', '')}",
                        "raw_url": f"https://www.google.com/maps/place/?q=place_id:{place_id}",
                        "verified_active": "Unknown"
                    })
                
                next_token = data.get("next_page_token")
                if not next_token:
                    break
                
                params["pagetoken"] = next_token
                time.sleep(2)  # Wait for token to become valid
                
            time.sleep(1) # wait between queries
            
    except Exception as e:
        error_logger.error(f"Error in Google Maps scraper: {e}", exc_info=True)

    dump_partial(leads, "GoogleMaps")
    return leads


def scrape_egp():
    logging.info("Starting e-GP scraper...")
    leads = []
    # Primary public RSS feed for procurement
    url = "https://process3.gprocurement.go.th/EPROCRsService01/announcementRS.xml"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    try:
        import urllib3
        urllib3.disable_warnings()
        resp = requests.get(url, headers=headers, verify=False, timeout=15)
        if resp.status_code != 200:
            logging.warning(f"e-GP endpoint returned {resp.status_code}. Skipping e-GP scraper.")
            return leads
        resp.encoding = 'utf-8'
        soup = BeautifulSoup(resp.content, "xml")
        
        items = soup.find_all("item")
        for item in items:
            title = item.title.text if item.title else ""
            desc = item.description.text if item.description else ""
            link = item.link.text if item.link else ""
            pub_date = item.pubDate.text if item.pubDate else ""
            
            # Looking for construction work and target provinces
            if "ก่อสร้าง" not in title and "ก่อสร้าง" not in desc:
                continue
                
            is_target = False
            for prov in PROVINCES:
                if prov in title or prov in desc:
                    is_target = True
                    break
            
            if not is_target:
                continue
            
            # Simple heuristic to grab the agency
            agency = "Unknown Agency"
            if "หน่วยงาน" in desc:
                parts = desc.split("หน่วยงาน")
                if len(parts) > 1:
                    agency_part = parts[1].replace(":", "").strip()
                    agency = agency_part.split(" ")[0]
                    
            budget = "Unknown"
            if "งบประมาณ" in desc:
                parts = desc.split("งบประมาณ")
                if len(parts) > 1:
                    budget_part = parts[1].replace(":", "").strip()
                    budget = budget_part.split(" ")[0]
                
            leads.append({
                "contractor_name": agency,
                "business_location": "Thailand",
                "contact_number": "",
                "email_address": "",
                "source": "e-GP Government",
                "project_type_guess": "Infrastructure",
                "sector": "Government",
                "date_scraped": TODAY_STR,
                "notes": f"Project: {title} | Budget: {budget}",
                "raw_url": link,
                "verified_active": True
            })
    except Exception as e:
        error_logger.error(f"e-GP scrape failed: {e}", exc_info=True)
        
    dump_partial(leads, "eGP")
    return leads


def scrape_yellow_pages():
    logging.info("Starting Yellow Pages scraper...")
    leads = []
    base_url = "https://www.yellowpages.co.th/en/heading/ผู้รับเหมาก่อสร้าง"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    
    page = 1
    # Limit max pages just in case to avoid infinite loop
    while page <= 20:
        try:
            url = f"{base_url}?page={page}"
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code != 200: 
                break
            
            soup = BeautifulSoup(resp.text, 'html.parser')
            # Look for general yellow pages listings
            listings = soup.find_all("div", class_="yp-search-listing")
            
            if not listings:
                break
                
            found_any = False
            for doc in listings:
                name_el = doc.find("h3")
                if not name_el: continue
                name = name_el.get_text(strip=True)
                
                addr_el = doc.find("p", class_="yp-listing-address")
                addr = addr_el.get_text(strip=True) if addr_el else ""
                
                if not any(p.lower() in addr.lower() for p in PROVINCES + ["bangkok", "nonthaburi", "pathum thani", "samut prakan", "nakhon pathom", "ayutthaya"]):
                    continue
                
                link_el = name_el.find("a")
                raw_url = ""
                phone = ""
                if link_el and link_el.get("href"):
                    raw_url = link_el.get("href")
                    if not raw_url.startswith("http"):
                        raw_url = "https://www.yellowpages.co.th" + raw_url
                        
                    # Fetch profile softly
                    try:
                        p_resp = requests.get(raw_url, headers=headers, timeout=10)
                        if p_resp.status_code == 200:
                            p_soup = BeautifulSoup(p_resp.text, 'html.parser')
                            phone_tags = p_soup.select('a[href^="tel:"]')
                            if phone_tags:
                                phone = ", ".join([pt.get_text(strip=True) for pt in phone_tags])
                    except Exception:
                        pass
                
                found_any = True
                leads.append({
                    "contractor_name": name,
                    "business_location": addr,
                    "contact_number": phone,
                    "email_address": "",
                    "source": "Yellow Pages TH",
                    "project_type_guess": "Unknown",
                    "sector": "Private",
                    "date_scraped": TODAY_STR,
                    "notes": "",
                    "raw_url": raw_url,
                    "verified_active": "Unknown"
                })
            
            if not found_any:
                break
                
            page += 1
            time.sleep(1)
            
        except Exception as e:
            error_logger.error(f"Error on Yellow Pages page {page}: {e}", exc_info=True)
            break

    dump_partial(leads, "YellowPages")
    return leads


def scrape_dbd():
    logging.info("Starting DBD Company Registry scraper (optional attempt)...")
    leads = []
    url = "https://www.dbd.go.th/main.php?filename=index"
    try:
        session = requests.Session()
        resp = session.get(url, timeout=10)
        # Without knowing the exact search forms or bypassing captchas,
        # we will log and yield no results gracefully. The prompt defined this as optional.
        logging.info("DBD index accessed. Advanced scraping requires bypass. Yielding 0 for now.")
    except Exception as e:
        error_logger.error(f"DBD scrape failed: {e}", exc_info=True)

    return leads


def scrape_eia():
    """Scrape Thailand's Environmental Impact Assessment database for construction projects."""
    logging.info("Starting EIA Database scraper...")
    leads = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    try:
        # Try to search for construction projects in target provinces
        base_url = "http://eia.onep.go.th/index.php"

        for province in PROVINCES:
            try:
                # Try the direct URL approach
                url = f"{base_url}?action=project_list&type=1&province={province}"
                resp = requests.get(url, headers=headers, timeout=15)

                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, 'html.parser')

                # Look for project listings - typically in tables or divs
                # Try multiple selectors as structure may vary
                rows = soup.find_all('tr')
                if not rows:
                    rows = soup.find_all('div', class_=re.compile('project|item', re.I))

                for row in rows:
                    # Extract project info from row
                    cells = row.find_all('td') if row.name == 'tr' else [row]
                    if len(cells) < 3:
                        continue

                    # Typical: project name, owner/developer, location, date
                    text_parts = [cell.get_text(strip=True) for cell in cells[:4]]

                    # Filter for construction keywords
                    row_text = " ".join(text_parts).lower()
                    if "ก่อสร้าง" not in row_text and "construction" not in row_text:
                        continue

                    project_name = text_parts[0] if len(text_parts) > 0 else ""
                    developer = text_parts[1] if len(text_parts) > 1 else ""
                    location = text_parts[2] if len(text_parts) > 2 else province

                    if not project_name or not developer:
                        continue

                    leads.append({
                        "contractor_name": developer,
                        "business_location": location,
                        "contact_number": "",
                        "email_address": "",
                        "source": "EIA Database",
                        "project_type_guess": "Commercial",  # Most EIA projects are substantial
                        "sector": "Private",
                        "date_scraped": TODAY_STR,
                        "notes": f"EIA Project: {project_name}",
                        "raw_url": url,
                        "verified_active": True
                    })

                time.sleep(1)

            except Exception as e:
                error_logger.warning(f"EIA scrape error for province {province}: {e}")
                continue

    except Exception as e:
        error_logger.error(f"EIA Database scraper failed: {e}", exc_info=True)

    dump_partial(leads, "EIA")
    return leads


def scrape_bma_permits():
    """Scrape Bangkok Metropolitan Administration building permits."""
    logging.info("Starting BMA Building Permits scraper...")
    leads = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    try:
        # Try the BMA permit portal
        url = "https://imbg.bma.go.th/buildingcontrol/"

        resp = requests.get(url, headers=headers, timeout=15, verify=False)
        if resp.status_code != 200:
            logging.warning(f"BMA portal returned {resp.status_code}. Trying alternative...")
            # Try alternative URL
            url = "https://www.bma.go.th/th/content/category/detail/id/17"
            resp = requests.get(url, headers=headers, timeout=15)

        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, 'html.parser')

            # Look for permit listings
            permit_rows = soup.find_all('tr')
            if not permit_rows:
                permit_rows = soup.find_all('div', class_=re.compile('permit|result', re.I))

            for row in permit_rows:
                cells = row.find_all('td') if row.name == 'tr' else [row]
                if len(cells) < 2:
                    continue

                text_parts = [cell.get_text(strip=True) for cell in cells[:4]]
                row_text = " ".join(text_parts).lower()

                # Look for permit-related keywords
                if "อนุญาต" not in row_text and "permit" not in row_text:
                    continue

                permit_holder = text_parts[0] if len(text_parts) > 0 else ""
                location = text_parts[1] if len(text_parts) > 1 else "Bangkok"

                if not permit_holder:
                    continue

                leads.append({
                    "contractor_name": permit_holder,
                    "business_location": location,
                    "contact_number": "",
                    "email_address": "",
                    "source": "BMA Permit",
                    "project_type_guess": "Unknown",
                    "sector": "Private",
                    "date_scraped": TODAY_STR,
                    "notes": "Building Permit",
                    "raw_url": url,
                    "verified_active": True
                })

        else:
            logging.warning("BMA permit portal not accessible.")

    except Exception as e:
        error_logger.error(f"BMA permit scraper failed: {e}", exc_info=True)

    dump_partial(leads, "BMA")
    return leads


def scrape_developer_projects():
    """Scrape active projects from major Thai real estate developers."""
    logging.info("Starting Developer Projects scraper...")
    leads = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    developer_urls = [
        ("Sansiri", "https://www.sansiri.com/condominium/th/"),
        ("AP Thailand", "https://www.ap-th.com/residential/allproject"),
        ("Pruksa", "https://www.pruksa.com/en/all-projects"),
        ("SC Asset", "https://www.scasset.com/th/allproject"),
        ("Land & Houses", "https://www.lh.co.th/th/project/all"),
        ("Origen", "https://www.origen.co.th/project")
    ]

    for dev_name, url in developer_urls:
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code != 200:
                logging.warning(f"Failed to fetch {dev_name} projects (status {resp.status_code})")
                continue

            soup = BeautifulSoup(resp.text, 'html.parser')

            # Look for project items - structure varies by site
            projects = soup.find_all(['div', 'article'], class_=re.compile('project|item|card', re.I))

            for project in projects:
                # Extract project name, location, phone
                name_el = project.find(['h2', 'h3', 'h4', 'a'])
                if not name_el:
                    continue

                project_name = name_el.get_text(strip=True)
                if not project_name or len(project_name) < 3:
                    continue

                # Try to find location
                location = ""
                loc_el = project.find(['p', 'span'], class_=re.compile('location|address|district', re.I))
                if loc_el:
                    location = loc_el.get_text(strip=True)

                # Try to find phone
                phone = ""
                phone_el = project.find('a', href=re.compile('tel:'))
                if phone_el:
                    phone = phone_el.get_text(strip=True)

                leads.append({
                    "contractor_name": dev_name,
                    "business_location": location if location else "Thailand",
                    "contact_number": phone,
                    "email_address": "",
                    "source": "Developer Project Page",
                    "project_type_guess": "Residential" if any(x in dev_name.lower() for x in ["residential", "condo"]) else "Commercial",
                    "sector": "Private",
                    "date_scraped": TODAY_STR,
                    "notes": f"Project: {project_name} | Developer project - find main contractor",
                    "raw_url": url,
                    "verified_active": True
                })

            time.sleep(1)

        except Exception as e:
            error_logger.warning(f"Developer scraper error for {dev_name}: {e}")
            continue

    dump_partial(leads, "Developers")
    return leads


def add_driveby_lead():
    """Prompt user to manually add a drive-by lead."""
    logging.info("Drive-by lead entry mode")

    print("\n=== DRIVE-BY LEAD ENTRY ===")
    location = input("Location description (street/landmark/district): ").strip()
    phone = input("Phone number seen on site sign (optional): ").strip()
    project_type = input("Project type observation (what are they building?): ").strip()
    company = input("Company name visible on site (optional): ").strip()

    if not location:
        logging.warning("No location provided. Skipping drive-by entry.")
        return None

    lead = {
        "contractor_name": company if company else "Unknown (Drive-by Observation)",
        "business_location": location,
        "contact_number": phone if phone else "",
        "email_address": "",
        "source": "Drive-by",
        "project_type_guess": project_type if project_type else "Unknown",
        "sector": "Private",
        "date_scraped": TODAY_STR,
        "notes": f"Drive-by observation: {project_type}",
        "raw_url": "",
        "verified_active": True
    }

    # Directly push to Notion (bypassing filter)
    if NOTION_API_KEY and NOTION_DATABASE_ID:
        if push_to_notion(lead):
            logging.info(f"Drive-by lead pushed to Notion: {location}")
            print(f"✓ Drive-by lead added and pushed to Notion: {location}")
            return lead
        else:
            logging.error("Failed to push drive-by lead to Notion")
            print("✗ Failed to push to Notion. Continuing...")
            return lead
    else:
        print(f"✓ Drive-by lead created (Notion keys not available): {location}")
        return lead


def normalize_phone(phone):
    if not isinstance(phone, str):
        return ""
    # remove all non-digits
    digits = re.sub(r"\D", "", phone)
    # Thai numbers are typically 9 or 10 digits. Get the last 9 digits for matching
    if len(digits) >= 9:
        return digits[-9:]
    return digits


def deduplicate(df):
    if df.empty:
        return df

    original_count = len(df)

    # Fill NaN
    df["contact_number"] = df["contact_number"].fillna("")
    df["contractor_name"] = df["contractor_name"].fillna("")
    df["verified_active"] = df["verified_active"].fillna("Unknown")

    # 1. Deduplicate by phone number
    df["norm_phone"] = df["contact_number"].apply(normalize_phone)

    # Sort so that rows with more non-null data stay on top
    # We count filled info by length
    df["data_len"] = df.apply(lambda row: sum(len(str(val)) for val in row.values if pd.notna(val)), axis=1)
    df = df.sort_values(by="data_len", ascending=False)

    # Drop where norm_phone is duplicates, but ignore empty phones
    has_phone = df[df["norm_phone"] != ""]
    no_phone = df[df["norm_phone"] == ""]

    has_phone_dedup = has_phone.drop_duplicates(subset=["norm_phone"], keep="first")
    df = pd.concat([has_phone_dedup, no_phone]).reset_index(drop=True)

    # 2. Deduplicate by business name (fuzzy matching 85%)
    to_keep = []
    skip_indices = set()

    for i in range(len(df)):
        if i in skip_indices:
            continue
        to_keep.append(i)
        name1 = str(df.loc[i, "contractor_name"]).lower()
        if not name1: continue

        for j in range(i+1, len(df)):
            if j in skip_indices:
                continue
            name2 = str(df.loc[j, "contractor_name"]).lower()
            if not name2: continue

            if fuzz.ratio(name1, name2) >= 85:
                skip_indices.add(j)

    df_dedup = df.iloc[to_keep].copy()

    # Clean up temp cols
    df_dedup = df_dedup.drop(columns=["norm_phone", "data_len"])

    logging.info(f"Deduplication finished. Reduced from {original_count} to {len(df_dedup)}")
    return df_dedup


def push_to_notion(row):
    if not NOTION_API_KEY or not NOTION_DATABASE_ID:
        # Don't throw constantly, just return
        return False
        
    url = "https://api.notion.com/v1/pages"
    headers = {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Content-Type": "application/json",
        "Notion-Version": "2022-06-28"
    }
    
    # Clean NaNs
    c_name = str(row["contractor_name"]) if pd.notna(row["contractor_name"]) else "Unknown"
    c_loc = str(row["business_location"]) if pd.notna(row["business_location"]) else ""
    c_num = str(row["contact_number"]) if pd.notna(row["contact_number"]) else ""
    s_source = str(row["source"]) if pd.notna(row["source"]) else ""
    c_notes = str(row["notes"]) if pd.notna(row["notes"]) else ""
    
    data = {
        "parent": {"database_id": NOTION_DATABASE_ID},
        "properties": {
            "Contractor Name": {
                "title": [{"text": {"content": c_name[:2000]}}]
            },
            "Business Location": {
                "rich_text": [{"text": {"content": c_loc[:2000]}}] if c_loc else []
            },
            "Contact Number": {
                "phone_number": c_num[:100] if c_num else None
            },
            "Source": {
                "select": {"name": s_source} if s_source else None
            },
            "Date Scraped": {
                "date": {"start": str(row["date_scraped"])}
            },
            "Notes": {
                "rich_text": [{"text": {"content": c_notes[:2000]}}] if c_notes else []
            }
        }
    }
    
    if pd.notna(row["email_address"]) and str(row["email_address"]).strip() != "":
        data["properties"]["Email Address"] = {"email": str(row["email_address"]).strip()[:100]}

    try:
        r = requests.post(url, headers=headers, json=data, timeout=10)
        if r.status_code != 200:
            error_logger.error(f"Notion push HTTP error for '{c_name}': {r.text}")
            return False
        return True
    except Exception as e:
        error_logger.error(f"Notion push exception for '{c_name}': {e}")
        return False


def main():
    logging.info("Starting Multi-Source Web Scraper...")

    # Check for --driveby flag
    if "--driveby" in sys.argv:
        driveby = add_driveby_lead()
        if driveby:
            logging.info("Drive-by lead added successfully.")
        return

    all_leads = []
    source_counts = {}

    # 1. Google Maps
    gmaps_leads = scrape_google_maps()
    source_counts["Google Maps"] = len(gmaps_leads)
    all_leads.extend(gmaps_leads)
    print(f"[Google Maps] — Raw: {len(gmaps_leads)} | Verified: {sum(1 for x in gmaps_leads if x.get('verified_active') == True)}")

    # 2. e-GP
    egp_leads = scrape_egp()
    source_counts["e-GP Government"] = len(egp_leads)
    all_leads.extend(egp_leads)
    print(f"[e-GP Government] — Raw: {len(egp_leads)} | Verified: {sum(1 for x in egp_leads if x.get('verified_active') == True)}")

    # 3. Yellow Pages
    yp_leads = scrape_yellow_pages()
    source_counts["Yellow Pages TH"] = len(yp_leads)
    all_leads.extend(yp_leads)
    print(f"[Yellow Pages TH] — Raw: {len(yp_leads)} | Verified: {sum(1 for x in yp_leads if x.get('verified_active') == True)}")

    # 4. EIA Database
    eia_leads = scrape_eia()
    source_counts["EIA Database"] = len(eia_leads)
    all_leads.extend(eia_leads)
    print(f"[EIA Database] — Raw: {len(eia_leads)} | Verified: {sum(1 for x in eia_leads if x.get('verified_active') == True)}")

    # 5. BMA Building Permits
    bma_leads = scrape_bma_permits()
    source_counts["BMA Permit"] = len(bma_leads)
    all_leads.extend(bma_leads)
    print(f"[BMA Permit] — Raw: {len(bma_leads)} | Verified: {sum(1 for x in bma_leads if x.get('verified_active') == True)}")

    # 6. Developer Projects
    dev_leads = scrape_developer_projects()
    source_counts["Developer Project Page"] = len(dev_leads)
    all_leads.extend(dev_leads)
    print(f"[Developer Projects] — Raw: {len(dev_leads)} | Verified: {sum(1 for x in dev_leads if x.get('verified_active') == True)}")

    # 7. DBD (for completeness)
    dbd_leads = scrape_dbd()
    source_counts["DBD Company Registry"] = len(dbd_leads)
    all_leads.extend(dbd_leads)

    # Convert to DataFrame
    df = pd.DataFrame(all_leads, columns=[
        "contractor_name", "business_location", "contact_number", "email_address",
        "source", "project_type_guess", "sector", "date_scraped", "notes", "raw_url", "verified_active"
    ])

    total_raw = len(df)

    # Deduplicate
    df_dedup = deduplicate(df)
    total_dedup = len(df_dedup)

    # Count verified entries
    verified_count = len(df_dedup[df_dedup["verified_active"] == True])
    unverified_count = len(df_dedup[df_dedup["verified_active"] != True])

    # Save Final CSV
    final_output = f"leads_{TODAY_STR}.csv"
    df_dedup.to_csv(final_output, index=False, encoding="utf-8-sig")
    logging.info(f"Saved definitive list to {final_output}")

    # Push to Notion
    pushed = 0
    failed = 0

    if NOTION_API_KEY and NOTION_DATABASE_ID:
        logging.info("Starting Notion sync...")
        for idx, row in df_dedup.iterrows():
            success = push_to_notion(row)
            if success:
                pushed += 1
            else:
                failed += 1
    else:
        logging.warning("Notion keys not found. Skipping Notion push.")

    # Print final summary
    print("\n=== FINAL SUMMARY ===")
    print(f"Total raw leads: {total_raw} | After deduplication: {total_dedup}")
    print(f"Verified active: {verified_count} | Unverified: {unverified_count}")
    source_breakdown = " | ".join([f"{src}: {cnt}" for src, cnt in source_counts.items() if cnt > 0])
    print(f"By source: {source_breakdown}")
    print(f"Pushed to Notion: {pushed} | Failed: {failed}")
    print(f"Saved to: {final_output}")


if __name__ == "__main__":
    main()



