import asyncio
import json

import pytest

from app.llm.base import LLMProvider
from app.services.extraction import extract_notices
from app.services.fetcher import FetchedContent, hash_text
from app.services.regions import find_regions, region_from_url, resolve_region


def fr(text, railway=True):
    return find_regions(text, railway=railway)


def test_zones_are_not_confused_with_their_substrings():
    assert fr("Recruitment in South Central Railway") == ["South Central Railway (SCR)"]
    assert fr("South Eastern Railway Kolkata") == ["South Eastern Railway (SER)"]
    assert fr("South Western Railway and North Western Railway") == [
        "South Western Railway (SWR)", "North Western Railway (NWR)"]
    assert fr("South East Central Railway") == ["South East Central Railway (SECR)"]
    assert fr("Western Railway") == ["Western Railway (WR)"]
    assert fr("Northern Railway") == ["Northern Railway (NR)"]


def test_new_and_special_zones():
    assert fr("South Coast Railway, Visakhapatnam") == ["South Coast Railway (SCoR)"]
    assert fr("Metro Railway, Kolkata apprentices") == ["Metro Railway Kolkata"]
    assert fr("North East Frontier Railway") == ["Northeast Frontier Railway (NFR)"]
    assert fr("East Coast Railway (ECoR)") == ["East Coast Railway (ECoR)"]


def test_abbreviations_need_railway_context():
    assert fr("Vacancies in SCR and SWR", railway=True) == ["South Central Railway (SCR)", "South Western Railway (SWR)"]
    assert fr("Office in NCR region", railway=False) == []
    assert fr("NCR", railway=True) == ["North Central Railway (NCR)"]


def test_rrb_boards():
    assert fr("RRB Secunderabad") == ["RRB Secunderabad"]
    assert fr("Railway Recruitment Board, Mumbai") == ["RRB Mumbai"]
    assert fr("RRB Allahabad") == ["RRB Prayagraj"]
    assert fr("RRB Bangalore CEN") == ["RRB Bengaluru"]
    assert fr("RRB Chandigarh") == ["RRB Chandigarh"]          # not also the UT


def test_states_and_aliases():
    assert fr("Uttar Pradesh Police Constable", False) == ["Uttar Pradesh"]
    assert fr("Orissa High Court", False) == ["Odisha"]
    assert fr("Jammu & Kashmir Bank", False) == ["Jammu and Kashmir"]
    assert fr("Tamilnadu Public Service Commission", False) == ["Tamil Nadu"]
    assert fr("Delhi Police", False) == ["Delhi"]


def test_false_positives_are_avoided():
    assert fr("Punjab National Bank Clerk", False) == []
    assert fr("Bank of Maharashtra officers", False) == []
    assert fr("Assam Rifles Technical", False) == []
    assert fr("Office at Dholpur House, New Delhi", False) == []
    assert fr("Goal oriented candidates", False) == []


def test_host_hints():
    assert region_from_url("https://scr.indianrailways.gov.in/x") == "South Central Railway (SCR)"
    assert region_from_url("https://www.nr.indianrailways.gov.in/") == "Northern Railway (NR)"
    assert region_from_url("https://rrbsecunderabad.gov.in/") == "RRB Secunderabad"
    assert region_from_url("https://rrbald.gov.in/") == "RRB Prayagraj"
    assert region_from_url("https://uppsc.up.nic.in/") == "Uttar Pradesh"
    assert region_from_url("https://keralapsc.gov.in/") == "Kerala"
    assert region_from_url("https://www.rrbapply.gov.in/") is None
    assert region_from_url("https://ssc.gov.in/") is None


def test_resolution_order():
    # own text beats the domain
    assert resolve_region(None, "Railway Recruitment Cell", "Clerk", "RRC South Western Railway",
                          urls=("https://scr.indianrailways.gov.in/",)) == "South Western Railway (SWR)"
    # an unrecognised place the LLM read from the page is kept
    assert resolve_region("Lucknow", "Some Dept", "Clerk", None) == "Lucknow"
    # domain
    assert resolve_region(None, "Dept", "Clerk", None, urls=("https://uppsc.up.nic.in/",)) == "Uttar Pradesh"
    # page names exactly one region
    assert resolve_region(None, "Dept", "Clerk", None, page_regions=["Kerala"]) == "Kerala"
    assert resolve_region(None, "Dept", "Clerk", None, page_regions=["Kerala", "Goa"]) is None
    # a nationwide recruiter is All India even if the page happens to mention one region
    assert resolve_region(None, "Staff Selection Commission", "CGL", None, page_regions=["Delhi"]) == "All India"
    # nationwide recruiter / explicit wording
    assert resolve_region(None, "Railway Recruitment Board", "Station Master", None,
                          urls=("https://www.rrbapply.gov.in/",)) == "All India"
    assert resolve_region(None, "Dept", "Clerk", "Posts across all India") == "All India"
    # nothing to go on: stays empty rather than guessed
    assert resolve_region(None, "Dept of Something", "Clerk", None) is None


def test_too_many_regions_is_treated_as_a_list_not_a_location():
    text = "RRB Ahmedabad RRB Ajmer RRB Bhopal RRB Chennai RRB Mumbai"
    assert resolve_region(None, "Railway Recruitment Board", "NTPC", text) == "All India"


# ---- end to end through extraction (mocked LLM)

class FakeLLM(LLMProvider):
    name = "fake"

    def __init__(self, notices):
        self.notices = notices

    async def complete_json(self, system, user):
        return json.dumps({"notices": self.notices})


def content(url, text, title="Notices"):
    return FetchedContent(url, url, "html", text, [], hash_text(text), "httpx", title)


def test_extraction_fills_region_from_text_and_falls_back():
    text = ("CEN 01/26 Recruitment of Clerk in South Western Railway 01.11.2026. "
            "CEN 02/26 Recruitment for Station Master 02.11.2026. " + "filler " * 80)
    llm = FakeLLM([
        {"organization": "Railway Recruitment Cell", "designation": "Clerk", "region": None,
         "raw_excerpt": "Recruitment of Clerk in South Western Railway"},
        {"organization": "Railway Recruitment Board", "designation": "Station Master", "region": None,
         "raw_excerpt": "Recruitment for Station Master"},
        {"organization": "Some Department", "designation": "Peon", "region": None, "raw_excerpt": None},
    ])
    out = asyncio.run(extract_notices(llm, content("https://www.rrbapply.gov.in/", text)))
    assert [n.region for n in out.notices] == ["South Western Railway (SWR)", "All India", None]


def test_page_wide_region_is_used_only_when_no_notice_has_its_own():
    text = "Kerala Public Notices. " + "filler " * 80
    bare = [{"organization": "Dept A", "designation": "Clerk"}, {"organization": "Dept B", "designation": "Peon"}]
    out = asyncio.run(extract_notices(FakeLLM(bare), content("https://x.example.in/jobs", text)))
    assert [n.region for n in out.notices] == ["Kerala", "Kerala"]

    # one notice names its own region -> the page-wide fallback is switched off for the others
    text2 = "Kerala Public Notices. Clerk posts in Goa. " + "filler " * 80
    mixed = [{"organization": "Dept A", "designation": "Clerk", "raw_excerpt": "Clerk posts in Goa"},
             {"organization": "Dept B", "designation": "Peon"}]
    out = asyncio.run(extract_notices(FakeLLM(mixed), content("https://x.example.in/jobs", text2)))
    assert [n.region for n in out.notices] == ["Goa", None]
