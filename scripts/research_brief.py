#!/usr/bin/env python3
"""Build a reproducible, topic-bound research brief for Short scripts.

Sources are discovery material, not automatic proof. The output deliberately
requires a human to verify every publishable factual claim against the linked
primary source before publication.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import urllib.parse
from pathlib import Path

import requests

TIMEOUT = 25
HEADERS = {"User-Agent": "AIShortResearchBot/1.0 (GitHub Actions research brief)"}


def clean(value: str, limit: int = 900) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:limit]


def get_json(url: str, params: dict | None = None) -> dict:
    response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def wikipedia_sources(topic: str) -> list[dict]:
    data = get_json("https://en.wikipedia.org/w/api.php", {
        "action": "query", "list": "search", "srsearch": topic,
        "srlimit": 4, "format": "json",
    })
    found = []
    for item in data.get("query", {}).get("search", []):
        title = item.get("title", "")
        page = get_json("https://en.wikipedia.org/w/api.php", {
            "action": "query", "prop": "extracts|info", "exintro": 1,
            "explaintext": 1, "inprop": "url", "titles": title, "format": "json",
        })
        for entry in page.get("query", {}).get("pages", {}).values():
            extract = clean(entry.get("extract", ""))
            if len(extract) >= 100:
                found.append({
                    "discovery_provider": "Wikipedia",
                    "publisher": "Wikipedia",
                    "title": entry.get("title", title),
                    "url": entry.get("fullurl") or "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                    "source_type": "tertiary_discovery",
                    "excerpt": extract,
                    "verification_rule": "Use only to orient research; verify claims against cited primary sources.",
                })
    return found


def crossref_sources(topic: str) -> list[dict]:
    data = get_json("https://api.crossref.org/works", {
        "query.bibliographic": topic, "rows": 5,
        "select": "DOI,title,author,published,container-title,URL,type,abstract",
    })
    found = []
    for item in data.get("message", {}).get("items", []):
        title = clean((item.get("title") or [""])[0], 240)
        doi = item.get("DOI")
        abstract = clean(re.sub(r"<[^>]+>", " ", item.get("abstract", "")), 1100)
        if not title or not doi:
            continue
        date_parts = item.get("published", {}).get("date-parts", [[]])[0]
        year = date_parts[0] if date_parts else None
        authors = []
        for author in item.get("author", [])[:3]:
            name = " ".join(x for x in (author.get("given"), author.get("family")) if x)
            if name:
                authors.append(name)
        found.append({
            "discovery_provider": "Crossref",
            "publisher": clean((item.get("container-title") or ["Crossref record"])[0], 180),
            "title": title, "url": item.get("URL") or f"https://doi.org/{doi}",
            "doi": doi, "year": year, "authors": authors,
            "source_type": "scholarly_metadata",
            "excerpt": abstract or "Abstract not supplied by Crossref; inspect the linked paper.",
            "verification_rule": "Check the full paper, methods, sample and publication status before using a finding.",
        })
    return found


def arxiv_sources(topic: str) -> list[dict]:
    query = urllib.parse.urlencode({
        "search_query": "all:" + topic, "start": 0, "max_results": 4,
        "sortBy": "relevance", "sortOrder": "descending",
    })
    url = "https://export.arxiv.org/api/query?" + query
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    import xml.etree.ElementTree as ET
    root = ET.fromstring(response.text)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    found = []
    for entry in root.findall("a:entry", ns):
        title = clean(entry.findtext("a:title", default="", namespaces=ns), 240)
        abstract = clean(entry.findtext("a:summary", default="", namespaces=ns), 1100)
        link = next((x.attrib.get("href") for x in entry.findall("a:link", ns)
                     if x.attrib.get("rel") == "alternate"), "")
        if title and link:
            found.append({
                "discovery_provider": "arXiv", "publisher": "arXiv", "title": title, "url": link,
                "published": entry.findtext("a:published", default="", namespaces=ns)[:10],
                "source_type": "preprint",
                "excerpt": abstract,
                "verification_rule": "Preprint, not necessarily peer reviewed; verify version and subsequent publication.",
            })
    return found




def official_agent_sources(topic: str) -> list[dict]:
    """Curated first-party documentation for practical agent business use cases.

    These sources establish capabilities and implementation constraints, not income
    guarantees, market-size claims, or predictions about 2027.
    """
    terms = topic.casefold()
    if not any(token in terms for token in ("agent", "automation", "earn", "business", "income")):
        return []
    return [
        {
            "discovery_provider": "OpenAI official documentation",
            "publisher": "OpenAI",
            "title": "A Practical Guide to Building AI Agents",
            "url": "https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/",
            "source_type": "primary_product_documentation",
            "excerpt": "Explains agents as systems that manage multi-step workflow execution, use data and action tools, follow instructions and guardrails, and can hand control to a person when needed. Includes examples such as customer-service resolution and report generation.",
            "topic_relevance": "Supports concrete service examples and the distinction between a chatbot, fixed automation, and an agent.",
            "verification_rule": "Verify the relevant section in the current first-party guide; do not infer commercial earnings or customer outcomes from capability descriptions.",
        },
        {
            "discovery_provider": "OpenAI official documentation",
            "publisher": "OpenAI Developers",
            "title": "Agents SDK",
            "url": "https://developers.openai.com/api/docs/guides/agents/sdk",
            "source_type": "primary_product_documentation",
            "excerpt": "Documents agents that plan and complete tasks using tools, work with other agents, and maintain context across steps; covers orchestration, guardrails, human review, state, and observability.",
            "topic_relevance": "Supports the build-and-maintain work involved in delivering agent solutions to clients.",
            "verification_rule": "Verify current SDK features and pricing separately; this documentation does not prove a business model is profitable.",
        },
        {
            "discovery_provider": "n8n official documentation",
            "publisher": "n8n",
            "title": "Build and manage AI agents",
            "url": "https://docs.n8n.io/advanced-ai/intro-tutorial/",
            "source_type": "primary_product_documentation",
            "excerpt": "Describes agents using connected tools and workflows to retrieve information, take actions, and coordinate tasks; implementation uses models, instructions, tools, and human oversight.",
            "topic_relevance": "Supports practical low-code delivery examples such as connecting business systems and automating handoffs.",
            "verification_rule": "Verify the current documentation path and feature availability; do not present vendor examples as independent evidence of earnings.",
        },
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--topic", required=True)
    parser.add_argument("--output", default="output/research_brief.json")
    args = parser.parse_args()
    topic = clean(args.topic, 400)
    if len(topic) < 4:
        raise SystemExit("Topic is too short for meaningful research.")

    sources: list[dict] = []
    errors = []
    for name, fn in (("Official agent documentation", official_agent_sources), ("Wikipedia", wikipedia_sources), ("Crossref", crossref_sources), ("arXiv", arxiv_sources)):
        try:
            sources.extend(fn(topic))
        except Exception as exc:
            errors.append({"provider": name, "error": clean(str(exc), 300)})
            print(f"WARN: {name} discovery failed: {exc}", file=sys.stderr)

    # Deduplicate URLs and retain the strongest records first.
    seen = set()
    unique = []
    priority = {"primary_product_documentation": 0, "scholarly_metadata": 1, "preprint": 2, "tertiary_discovery": 3}
    for source in sorted(sources, key=lambda x: priority.get(x["source_type"], 9)):
        url = source.get("url")
        if url and url not in seen:
            seen.add(url)
            unique.append(source)

    if not unique:
        raise SystemExit("Research gate failed: no usable source records were retrieved. Do not generate an unresearched script.")

    captured = dt.datetime.now(dt.timezone.utc).isoformat()
    brief = {
        "schema_version": 1,
        "topic": topic,
        "captured_at_utc": captured,
        "status": "RESEARCH_DISCOVERY_COMPLETE_HUMAN_FACT_CHECK_REQUIRED",
        "source_count": len(unique),
        "sources": unique[:10],
        "research_policy": {"preferred_source_types": ["primary_product_documentation", "official_api_documentation"], "tertiary_sources_are_discovery_only": True, "commercial_claims_require_independent_evidence": True, "no_income_guarantees_or_2027_predictions": True},
        "provider_errors": errors,
        "claim_policy": {
            "allow_precise_statistics": False,
            "allow_unverified_dates_or_predictions": False,
            "require_source_per_material_claim": True,
            "human_fact_check_required": True,
            "instruction": "Discovery records are not proof. Verify each narration claim against the linked source's full text, preferably the primary source. Remove unsupported claims.",
        },
        "human_review_checklist": [
            "For every factual narration sentence, record the exact supporting source URL and page/section.",
            "Prefer primary documentation, original datasets, standards or the original research paper over summaries.",
            "Check publication date, version, methods, sample size and conflicts of interest.",
            "Distinguish measured results from projections, opinions, marketing claims and preprints.",
            "Reject unsupported statistics, causal claims, predictions and claims that exceed the source.",
            "Confirm that the final narration still matches the verified claim ledger.",
        ],
    }
    encoded = json.dumps(brief, ensure_ascii=False, indent=2)
    brief["content_sha256"] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": brief["status"], "topic": topic,
        "source_count": brief["source_count"],
        "source_types": sorted({s["source_type"] for s in unique}),
        "provider_errors": errors, "output": str(path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
