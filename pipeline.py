"""
Nieuwsfeed-pipeline — Stichting Weerbare Democratie

Haalt artikelen op uit sources.yaml en stuurt ze in EEN Claude-call die zowel
classificeert (relevant/thema/score) als clustert (story_id voor artikelen die
over dezelfde gebeurtenis gaan). Geen aparte TF-IDF/embedding-stap meer nodig:
het model doet de semantische matching zelf, in dezelfde call.

Vereiste env var: ANTHROPIC_API_KEY
Vereiste packages: feedparser, pyyaml, anthropic
"""

import os
import json
import yaml
import feedparser
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from anthropic import Anthropic

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_config():
    with open(os.path.join(BASE_DIR, "themes.yaml"), encoding="utf-8") as f:
        themes = yaml.safe_load(f)
    with open(os.path.join(BASE_DIR, "sources.yaml"), encoding="utf-8") as f:
        sources = yaml.safe_load(f)
    return themes, sources["sources"]


def fetch_articles(sources, window_days):
    """Haalt recente items op uit alle RSS-feeds."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
    articles = []
    for source in sources:
        parsed = feedparser.parse(source["rss"])
        for entry in parsed.entries:
            published = entry.get("published_parsed") or entry.get("updated_parsed")
            if published:
                pub_dt = datetime(*published[:6], tzinfo=timezone.utc)
            else:
                pub_dt = datetime.now(timezone.utc)
            if pub_dt < cutoff:
                continue
            articles.append({
                "source": source["name"],
                "title": entry.get("title", "").strip(),
                "summary": entry.get("summary", "")[:500],
                "url": entry.get("link", ""),
                "published": pub_dt.isoformat(),
            })
    return articles


def build_system_prompt(themes_config):
    """Bouwt de classificatie- + clusteringprompt dynamisch uit themes.yaml
    — geen hardcoded thema's of clusterlogica in code."""
    lines = ["Beoordeel elk artikel op relevantie voor de volgende thema's:\n"]
    for name, cfg in themes_config["categories"].items():
        lines.append(f"- {name}: {cfg['description'].strip()}")

    exclude = themes_config.get("exclude", [])
    if exclude:
        lines.append(f"\nSluit expliciet uit: {', '.join(exclude)}.")

    clustering = themes_config.get("clustering", {})
    if clustering.get("instruction"):
        lines.append("\n" + clustering["instruction"].strip())

    lines.append(
        "\nJe krijgt een genummerde lijst artikelen. Antwoord ALLEEN met een "
        "JSON-array, één object per artikel, in dezelfde volgorde:\n"
        '[{"index": 0, "relevant": true, "theme": "rechtsstaat", "score": 8, '
        '"story_id": "kabinet_raad_van_state", "reason": "korte reden in 1 zin"}, ...]\n'
        "Geen uitleg erbuiten, geen markdown-fences."
    )
    return "\n".join(lines)


def classify_and_cluster(client, articles, themes_config):
    """Eén call: classificeert relevantie/thema/score EN wijst story_id's toe
    voor clustering — geen aparte rekenstap na afloop."""
    if not articles:
        return []

    model = themes_config["settings"].get("llm_model", "claude-haiku-4-5-20251001")
    threshold = themes_config["settings"]["relevance_threshold"]
    system_prompt = build_system_prompt(themes_config)

    listing = "\n".join(
        f"{i}. [{a['source']}] {a['title']} — {a['summary']}"
        for i, a in enumerate(articles)
    )

    response = client.messages.create(
        model=model,
        max_tokens=4000,
        system=system_prompt,
        messages=[{"role": "user", "content": listing}],
    )
    raw = response.content[0].text.strip()
    raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"Kon classificatie/clustering-respons niet parsen: {e}")
        return []

    results = []
    for p in parsed:
        idx = p.get("index")
        if idx is None or idx >= len(articles):
            continue
        if not p.get("relevant") or p.get("score", 0) < threshold:
            continue
        art = dict(articles[idx])
        art.update({
            "theme": p.get("theme"),
            "score": p.get("score"),
            "story_id": p.get("story_id") or f"__solo_{idx}",
            "reason": p.get("reason"),
        })
        results.append(art)

    return results


def group_into_stories(classified_articles, themes_config):
    """Groepeert op story_id (toegekend door het model) tot verhaal-clusters.
    Geen tekstgelijkenis-berekening meer nodig — dat gebeurde al in de LLM-call."""
    if not classified_articles:
        return []

    groups = defaultdict(list)
    for art in classified_articles:
        groups[art["story_id"]].append(art)

    impact_labels = themes_config["settings"]["impact_labels"]

    def impact_for(n_sources):
        if n_sources >= impact_labels["hoog"]:
            return "hoog"
        if n_sources >= impact_labels["midden"]:
            return "midden"
        return "laag"

    theme_weights = {name: cfg["weight"] for name, cfg in themes_config["categories"].items()}

    stories = []
    for story_id, members in groups.items():
        members.sort(key=lambda a: a["score"], reverse=True)
        sources = sorted(set(m["source"] for m in members))
        lead = members[0]
        stories.append({
            "title": lead["title"],
            "summary": lead["reason"] or lead["summary"][:180],
            "theme": lead["theme"],
            "score": max(m["score"] for m in members),
            "impact": impact_for(len(sources)),
            "sources": sources,
            "articles": [
                {"source": m["source"], "title": m["title"], "url": m["url"]}
                for m in members
            ],
            "updated": max(m["published"] for m in members),
        })

    stories.sort(
        key=lambda s: s["score"] * theme_weights.get(s["theme"], 1.0),
        reverse=True,
    )
    return stories


def main():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY ontbreekt als environment variable.")

    themes_config, sources = load_config()
    client = Anthropic(api_key=api_key)

    print("Artikelen ophalen...")
    articles = fetch_articles(sources, window_days=themes_config["settings"]["window_days"])
    print(f"{len(articles)} artikelen opgehaald.")

    print("Classificeren en clusteren (in één call)...")
    classified = classify_and_cluster(client, articles, themes_config)
    print(f"{len(classified)} artikelen relevant bevonden.")

    stories = group_into_stories(classified, themes_config)
    print(f"{len(stories)} verhalen na groeperen op story_id.")

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stories": stories,
    }

    output_path = os.path.join(BASE_DIR, "docs", "data.json")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Weggeschreven naar {output_path}")


if __name__ == "__main__":
    main()
