import requests
import urllib3
urllib3.disable_warnings()

yp_url = "https://www.yellowpages.co.th/en/heading/ผู้รับเหมาก่อสร้าง"
egp_url = "https://process3.gprocurement.go.th/EPROCRsService01/announcementRS.xml"

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

print("Testing e-GP...")
try:
    r = requests.get(egp_url, headers=headers, verify=False, timeout=15)
    print("e-GP Status:", r.status_code)
    print("e-GP content preview:", r.text[:200])
except Exception as e:
    print("e-GP error:", e)

print("\nTesting YP...")
try:
    r = requests.get(yp_url, headers=headers, timeout=15)
    print("YP Status:", r.status_code)
    with open("yp_dump.html", "w", encoding="utf-8") as f:
        f.write(r.text)
    print("YP HTML written to yp_dump.html")
except Exception as e:
    print("YP error:", e)
