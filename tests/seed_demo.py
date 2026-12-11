#!/usr/bin/env python3
"""Send fake usage for 4 demo people to a server, to try the dashboard.
Usage: python3 tests/seed_demo.py http://127.0.0.1:8787 TEAM_KEY
"""
import json, random, sys, urllib.request
from datetime import datetime, timedelta, timezone

url, key = sys.argv[1].rstrip("/"), sys.argv[2]
random.seed(7)
people = {"Aarav": 1.6, "Diya": 0.9, "Kabir": 0.5, "Meera": 0.25}
# Aarav, Diya and Kabir share one Claude login; Meera has her own.
accounts = {"Aarav": "shared-team@example.com", "Diya": "shared-team@example.com",
            "Kabir": "shared-team@example.com", "Meera": "meera@example.com"}
models = ["claude-opus-5-5"] * 6 + ["claude-sonnet-5-5"] * 3 + ["claude-haiku-5-5"]
projects = ["web-app", "api", "mobile", "docs", "infra"]
now = datetime.now(timezone.utc)
for person, scale in people.items():
    events = []
    for d in range(45):
        if random.random() < 0.25:
            continue
        for s in range(random.randint(1, 3)):
            sid = "demo-%s-%d-%d" % (person, d, s)
            proj = random.choice(projects)
            for r in range(int(random.randint(10, 60) * scale)):
                ts = now - timedelta(days=d, minutes=random.randint(0, 600))
                events.append({
                    "id": "demo2_%s_%d_%d_%d" % (person, d, s, r), "session_id": sid,
                    "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "model": random.choice(models),
                    "input_tokens": random.randint(1, 50), "output_tokens": random.randint(200, 3000),
                    "cache_read_tokens": random.randint(20000, 180000),
                    "cache_write_1h_tokens": random.randint(0, 8000), "project": proj})
    for i in range(0, len(events), 1000):
        req = urllib.request.Request(url + "/api/ingest", method="POST",
            data=json.dumps({"user": person, "account": accounts[person], "device": person.lower() + "-laptop",
                             "events": events[i:i + 1000]}).encode(),
            headers={"Content-Type": "application/json", "X-Team-Key": key})
        print(person, urllib.request.urlopen(req).read().decode())
