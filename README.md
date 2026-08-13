# Nieuwsfeed — Stichting Weerbare Democratie

## Structuur
- `themes.yaml` — thema's, beschrijvingen, clustering-instructie en selectie-instellingen. Hier pas je categorieën/keywords aan.
- `sources.yaml` — RSS-bronnenlijst. Hier voeg je bronnen toe of verwijder je ze.
- `pipeline.py` — haalt artikelen op en stuurt ze in één Claude-call die zowel classificeert als clustert, schrijft `docs/data.json`.
- `docs/index.html` — de website die `data.json` toont (dit is de GitHub Pages-map).
- `.github/workflows/update-feed.yml` — draait de pipeline automatisch, 2x per dag.

## Clustering
Artikelen die over dezelfde gebeurtenis gaan worden niet met een aparte tekstgelijkenis-berekening
(TF-IDF/embeddings) gegroepeerd, maar krijgen een `story_id` toegewezen door het model zelf, in
dezelfde call als de classificatie. Dat is semantisch sterker (het model herkent herformuleringen
en andere invalshoeken beter dan woordoverlap) en kost geen extra API-calls. De instructie hiervoor
staat in `themes.yaml` onder `clustering.instruction` en is net zo aanpasbaar als de thema's.

## Eenmalige opzet

1. **Repo aanmaken op GitHub** en deze bestanden pushen.

2. **API-key toevoegen**
   In de repo: Settings → Secrets and variables → Actions → New repository secret
   Naam: `ANTHROPIC_API_KEY`, waarde: je Claude API-key.

3. **GitHub Pages aanzetten**
   Settings → Pages → Source: "Deploy from a branch" → branch `main`, map `/docs`.

4. **Eerste run**
   Actions-tab → "Update nieuwsfeed" → "Run workflow" (handmatig triggeren, zonder te wachten op de cron).

5. **URL bookmarken**
   Na de eerste succesvolle run is de site bereikbaar op:
   `https://<jouw-gebruikersnaam>.github.io/<repo-naam>/`

## Aanpassen
- Thema's/keywords wijzigen → alleen `themes.yaml` bewerken, geen codewijziging nodig.
- Bronnen toevoegen/verwijderen → alleen `sources.yaml` bewerken.
- Frequentie wijzigen → cron-regel in `update-feed.yml` aanpassen.

## Lokaal testen
```bash
pip install feedparser pyyaml anthropic
export ANTHROPIC_API_KEY=sk-...
python pipeline.py
# open docs/index.html in de browser (of: python -m http.server --directory docs)
```
