# Changelog

Alle noemenswaardige wijzigingen staan hier. Formaat: [Keep a Changelog](https://keepachangelog.com/nl/1.1.0/).

## [Unreleased]

### Opgelost
- Vaste lasten: huur/hypotheek verschijnt ook als de boeking twee maanden oud of vooruit gedateerd is, of als de categorie niet onder ‘Vaste lasten’ hangt.
- Hoeken van knoppen, velden, kaarten en filters zijn iets minder rond.
- Popups konden niet worden gesloten/geannuleerd en het thema-menu deed niets: inline `onclick`-handlers werden door de CSP geblokkeerd. Vervangen door `data-`attributen met gedelegeerde handlers; een test bewaakt dat er geen inline handlers meer zijn.
- Oneindige recursie in SQLAlchemy (`relationships.py … entity`) bij het opstarten onder gunicorn: mappers worden vooraf geconfigureerd en de scheduler start pas ná de fork (`gunicorn.conf.py`).

### Toegevoegd
- Investeren: DEGIRO-portefeuille importeren uit CSV, met verdeling, posities en waardeverloop per import.
- Pagina **Investeren** (beheerder): live, alleen-lezen Bitvavo-saldo met koersen, staking en verdelingsgrafiek. Optioneel via `BITVAVO_API_KEY` / `BITVAVO_API_SECRET`.
- Vaste lasten: taartgrafiek per maand met maandkeuze (terug in de tijd).

### Opgelost
- Huur/hypotheek en andere vaste lasten die zonder vaste-lastregel zijn geboekt, tellen nu mee in ‘Alle vaste lasten per maand’ en de kerncijfers.

### Toegevoegd
- Overboekingen: het vinkje heet nu ‘Periodiek overboeken’ (bijv. sparen) en terugkerende overboekingen staan in het rapport Terugkerende uitgaven.
- Rapport **Terugkerende uitgaven**: alle actieve terugkerende uitgaven, verwachte kosten per maand voor de komende 12 maanden (grafiek), overzicht per frequentie en de als terugkerend gemarkeerde uitgaven met herzieningsstatus. Export naar CSV/Excel/PDF.
- Rapport **Vaste lasten**: kerncijfers en vier grafieken (maandbalken inkomsten/vaste lasten/overige uitgaven, afgelopen maand per vaste last vs de maand ervoor, alle vaste lasten per maand, verdeling per categorie).

### Opgelost
- Horizontale staafgrafieken (o.a. Toplijsten) hadden verwisselde assen.

### Toegevoegd
- Elke nieuwe tag krijgt automatisch een eigen kleur (palet van 14); bestaande grijze tags worden via een databasemigratie (alleen gegevens) gekleurd. De kalender gebruikt de kleur van de eerste tag, met een kleurenlegenda.
- **Kalender** met herhalende, overige en verwachte kosten gemarkeerd.
- **Historie** met alle uitgaven per maand. Op mobiel staan Rekeningen en Spaardoelen onder Opties.
- Vinkje *Periodiek bijschrijven* bij een nieuwe transactie (bijv. salaris): maakt automatisch een vaste last aan die elke week/maand/kwartaal/jaar wordt bijgeschreven.
- Vijf thema's: Wit, Donker, Oceaan, Warm en Middernacht (plus Systeem), te kiezen in de header en onder Profiel.
- Vinkje *Terugkerende uitgave* met herziening na 6 of 12 maanden, overzicht *Te herzien* en acties (herzien / stop).
- Automatische back-up standaard maandelijks met 360 dagen bewaartermijn (instelbaar); poort 8708; nieuw logo.

## [1.0.0] — 2026-11-09

Eerste release.

### Toegevoegd
- Huishouden met twee leden, eigen/gezamenlijke rekeningen en privé-rekeningen met centrale toegangscontrole.
- Transacties (snel invoeren, inline bewerken, bulkacties, undo, audit-log), rekeningen (saldo controleren), categorieën en tags.
- Budgetten met overrides en rollover, vaste lasten (APScheduler met bestandslock) en spaardoelen.
- Rapportages als startscherm: 11 rapporten met financiële maanden, vergelijking, persoonsfilter en export naar CSV, XLSX en PDF.
- Back-up/restore via de SQLite online backup API, automatische back-ups met retentie, volledige export en CSV-import (ING, Rabobank, ABN AMRO).
- Inloggen met Argon2, rate limit, CSRF en optionele TOTP-2FA; instellingen en huishoudbeheer.
- Docker-image met PUID/PGID-entrypoint, Unraid-template, Docker Compose, CI en release-workflow naar GHCR.
- PWA, licht/donker thema, mobiele bottom-navigatie, `flask seed-demo`.
