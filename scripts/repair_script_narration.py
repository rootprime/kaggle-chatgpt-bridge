#!/usr/bin/env python3
"""One bounded LLM repair for repetitive narration before the production quality gate.

This changes narration only. Storyboard, research records, topic binding, and all
other plan fields remain untouched. A failed repair stops before visual inference.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import requests


def repeated_pairs(narration: str) -> list[dict]:
    sentences = [
        " ".join(re.findall(r"[a-z0-9]+", part.casefold()))
        for part in re.split(r"(?<=[.!?])\s+", narration)
    ]
    sentences = [s for s in sentences if len(s.split()) >= 5]
    findings = []
    for i, left in enumerate(sentences):
        for j, right in enumerate(sentences[i + 1:], i + 1):
            matcher = SequenceMatcher(a=left.split(), b=right.split(), autojunk=False)
            ratio = matcher.ratio()
            longest = max((block.size for block in matcher.get_matching_blocks()), default=0)
            if ratio >= 0.68 or longest >= 7:
                findings.append({"sentences": [i + 1, j + 1],
                                 "similarity": round(ratio, 3),
                                 "longest_shared_word_run": longest})
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    path = Path(args.plan)
    plan = json.loads(path.read_text(encoding="utf-8"))
    original = str(plan.get("narration", "")).strip()
    before = repeated_pairs(original)
    report = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "NOT_NEEDED" if not before else "REPAIR_REQUIRED",
        "original_narration_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "repeated_sentence_pairs_before": before,
        "repeated_sentence_pairs_after": [],
        "changed": False,
        "attempts": 0,
    }
    if before:
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
        if not account or not token:
            raise RuntimeError("Narration repair required, but Cloudflare credentials are unavailable.")
        endpoint = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"
        repaired = ""
        after = []
        words = 0
        last_status = "REPAIR_REJECTED_NO_CHANGE"
        for attempt in range(1, 3):
            if attempt == 1:
                prompt = (
                    "Rewrite this narration for a 24-second educational Short. Return ONLY a JSON object "
                    'with one key: "narration". Write 45-52 words (target 48), not fewer. '
                    "Count the words before responding. Use 3-4 concise sentences. Be conversational, "
                    "accurate, and directly about the exact topic. Preserve defensible meaning. "
                    "Every sentence must add a distinct piece of information; do not repeat or paraphrase "
                    "another sentence. Explain a practical AI-agent service model: choose one costly "
                    "repetitive workflow, build and integrate a narrowly scoped agent, charge for setup "
                    "and ongoing maintenance, and measure a pilot. Do not promise income or invent numbers. "
                    "Do not add generic filler about context, risk, or oversight.\\n"
                    f"Exact topic: {args.topic}\\nOriginal narration: {original}"
                )
            else:
                prompt = (
                    "Your previous answer failed validation because it contained "
                    f"{words} words. Rewrite it now as 45-52 words (target 48), "
                    "3-4 concise sentences. Count words and ensure the result is at least 45 words. "
                    "Return ONLY JSON with the key narration. Every sentence must add new information; "
                    "no repeated ideas. Include a specific workflow, agent integration, setup plus "
                    "maintenance service, and a measured pilot. No income promises or invented numbers.\\n"
                    f"Exact topic: {args.topic}\\nOriginal narration: {original}\\n"
                    f"Rejected draft: {repaired}"
                )
            response = requests.post(
                endpoint,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                      "messages": [
                          {"role": "system", "content": "You are a precise factual script editor. Output valid JSON only and obey the exact word-count range."},
                          {"role": "user", "content": prompt}],
                      "temperature": 0.1, "max_tokens": 450},
                timeout=120,
            )
            response.raise_for_status()
            raw = response.json()["choices"][0]["message"]["content"].strip()
            if raw.startswith("```"):
                raw = raw.split("\\n", 1)[1].rsplit("```", 1)[0].strip()
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                left, right = raw.find("{"), raw.rfind("}")
                if left < 0 or right <= left:
                    raise RuntimeError("Narration repair model returned invalid JSON.")
                payload = json.loads(raw[left:right + 1])
            repaired = str(payload.get("narration", "")).strip()
            after = repeated_pairs(repaired)
            words = len(repaired.split())
            last_status = (
                "REPAIR_REJECTED_WORD_COUNT" if not 40 <= words <= 58 else
                "REPAIR_REJECTED_STILL_REPETITIVE" if after else
                "REPAIR_REJECTED_NO_CHANGE" if not repaired or repaired.casefold() == original.casefold() else
                "REPAIRED"
            )
            if last_status == "REPAIRED":
                break
        report.update({
            "attempts": attempt,
            "repaired_narration_sha256": hashlib.sha256(repaired.encode()).hexdigest(),
            "word_count_after": words,
            "repeated_sentence_pairs_after": after,
            "changed": repaired != original,
        })
        if last_status != "REPAIRED":
            report["status"] = last_status
        else:
            plan["narration"] = repaired
            path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            report["status"] = "REPAIRED"
            print(f"Repaired repetitive narration ({words} words; attempt {attempt}); storyboard and research unchanged.")
    else:
        report["word_count_after"] = len(original.split())
        print("Narration redundancy check passed; no repair request needed.")
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if report["status"] in ("REPAIR_REJECTED_WORD_COUNT", "REPAIR_REJECTED_STILL_REPETITIVE", "REPAIR_REJECTED_NO_CHANGE"):
        raise RuntimeError(f"Narration repair did not pass: {report['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
