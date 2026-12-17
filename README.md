# Enterprise AI Knowledge Assistant

Ein Lern- und Portfolio-Projekt für einen Assistenten, der PDFs lokal indexiert,
Dokumentwissen hybrid sucht und Antworten mit Quellen erzeugt. Die Anleitung
trennt bewusst den **heutigen Prototyp** von geplanten Enterprise-Funktionen.
Die Deployment-Vorbereitung und ihre reproduzierbaren lokalen Prüfungen sind in
[docs/deployment.md](./docs/deployment.md) beschrieben.
Die Azure-Variante mit Container Apps, PostgreSQL, VNet, Azure Files, Key Vault
und Monitoring ist in [docs/azure-deployment.md](./docs/azure-deployment.md)
dokumentiert.

## Schnellstart (Windows / PowerShell)

### Voraussetzungen

- Python 3.11 oder neuer
- Docker Desktop mit Docker Compose
- Optional: Java 17 und Maven, wenn auch der separate Spring-Boot-Dienst laufen soll
- Optional: API-Zugang zu einem OpenAI-kompatiblen LLM für generierte Antworten

### Einmalig einrichten

Im Projektverzeichnis:

```powershell
Copy-Item .env.example .env
```

Öffne `.env` und ändere `POSTGRES_PASSWORD` **und das Passwort in
`DATABASE_URL` identisch**. Für RAG-Antworten trage zusätzlich einen echten
`LLM_API_KEY` ein. Ohne diesen Schlüssel funktionieren Upload und Suche
weiterhin; wenn Suchtreffer vorhanden sind, antwortet der RAG-Endpunkt mit
HTTP 503. Ein echter Schlüssel gehört ausschließlich in die lokale `.env`,
niemals in Git, README, Screenshots oder Logs.

### Starten

Terminal 1 — PostgreSQL/pgvector:

```powershell
docker compose up -d db
docker compose ps
```

Warte, bis der Datenbankdienst als `healthy` angezeigt wird.

Terminal 2 — Schema einrichten und FastAPI starten:

```powershell
Set-Location python-ai
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic -c alembic.ini upgrade head
uvicorn knowledge_ai.main:app --reload
```

Öffne anschließend:

- **Weboberfläche:** http://127.0.0.1:8000/
- **API-Dokumentation:** http://127.0.0.1:8000/docs
- **AI-Service Health:** http://127.0.0.1:8000/health

Die erste Dokument-Embedding-Anfrage lädt das lokale Embedding-Modell von
Hugging Face herunter; plane dafür etwa 640 MB Download ein. Die Modellgewichte
werden lokal gecacht. Bei erneutem Start dieselbe Datenbank und denselben
Modellcache verwenden.

### Optional: Spring Boot starten

In einem dritten Terminal, aus dem Projektstamm:

```powershell
mvn -f java-api\pom.xml spring-boot:run
```

Health: http://localhost:8080/actuator/health

**Wichtig:** Spring Boot ist derzeit ein unabhängiger Health-Endpunkt. Es ist
noch kein API-Gateway und vermittelt weder Upload noch Suche noch Anmeldung
zwischen Browser und FastAPI.

### Beenden

Beende `uvicorn` und optional Maven jeweils mit `Ctrl+C`. PostgreSQL kannst du
laufen lassen oder stoppen:

```powershell
docker compose stop db
```

`docker compose down` stoppt und entfernt den Container, erhält aber das Volume.
**Nicht** `docker compose down -v` verwenden, wenn die lokalen Daten erhalten
bleiben sollen.

## Umsetzungsstand (12. Dezember 2026)

**Lauffähig umgesetzt:**

- FastAPI mit Health-Endpunkt, Swagger und statischer deutscher Weboberfläche.
- Mandanten-ID als Dokumentmetadatum und Filter in Upload-/Suchpfaden.
- PDF-Upload, Textauszug pro PDF-Seite, satz-/absatzbewusstes Chunking und lokale Embeddings.
- PostgreSQL/pgvector und hybride Vektor-/Volltextsuche mit Reciprocal Rank Fusion (RRF).
- OpenAI-kompatible RAG-Antworten mit Quellen-/Seitenmetadaten und einem
  grundlegenden Prompt-Injection-Hinweis im Systemprompt.
- MCP-stdio-Server mit dem Suchwerkzeug `search_documents`.
- Retrieval-Evaluationsrunner für Recall@k, MRR@k und nDCG@k.
- Separater Spring-Boot-Health-Endpunkt.
- Docker-Image für FastAPI, Prometheus-Metriken und `/metrics`.
- Helm-Chart für FastAPI, pgvector-PostgreSQL und internes Prometheus/Grafana.
- GitHub-Actions-Workflow für Tests, Chart-Prüfung und Image-Build/-Publikation.

**Noch nicht umgesetzt:** echte Benutzeranmeldung und Berechtigungen,
Spring-Boot-zu-FastAPI-Gateway, mandantenweite Sicherheitsrichtlinien auf
DB-Ebene, Reranking, OCR, LangGraph-Agent mit Tool-Calling, Redis, Kafka,
automatisches Kubernetes-/Cloud-Deployment. Das Helm-Chart wurde lokal
geprüft, aber der Kubernetes-Cluster auf diesem Rechner startete nicht. Der
im Prompt vorhandene Injection-Hinweis ist **keine** vollständige
Sicherheitskontrolle.

Letzter lokaler Testlauf: **Python: 44 bestanden, 2 übersprungen**. Docker-
Smoke-Test und Helm-Lint/Rendern waren erfolgreich. Das ist kein Nachweis für
einen Kubernetes- oder vollständigen Produktivbetrieb. Details und
Reproduktionsschritte: [Deployment-Vorbereitung](./docs/deployment.md).

## Architektur und Ablauf

```mermaid
flowchart LR
    U[Browser / Nutzer] -->|Upload, Suche, Antwort| API[FastAPI]
    API -->|PDF-Datei| FS[Lokaler Dokumentordner]
    API -->|Metadaten, Seiten, Chunks, Vektoren| DB[(PostgreSQL + pgvector)]
    API -->|Text-Embedding| EMB[FastEmbed / lokales Modell]
    API -->|Frage + ausgewählte Chunks| LLM[OpenAI-kompatibler LLM-Provider]
    MCP[MCP-Client] <-->|stdio / MCP| TOOL[MCP-Suchserver]
    TOOL -->|gleiche Hybrid-Suche| DB
    TOOL --> EMB
    JAVA[Spring Boot / Health]
```

Die Kernpipeline lautet:

1. **Upload:** Die API prüft PDF-Endung, Inhaltstyp, PDF-Signatur und Größenlimit.
   Die Datei wird unter einem zufälligen Storage-Key gespeichert.
2. **Extraktion:** `pypdf` extrahiert Text seitenweise. Die Seitennummern bleiben
   für Quellen erhalten.
3. **Chunking:** Absätze und Sätze bilden deterministische Textabschnitte mit
   Überlappung. Das ist eine Heuristik, kein modellbasierter Semantic Chunker.
4. **Embedding:** FastEmbed erzeugt lokale 768-dimensionale Vektoren mit
   `jinaai/jina-embeddings-v2-base-de`.
5. **Hybrid Retrieval:** pgvector-Cosine-Suche und PostgreSQL-Volltextsuche
   erstellen getrennte Kandidatenlisten. RRF fusioniert ihre Ränge.
6. **RAG:** Nur die Top-Treffer und die Frage werden an den konfigurierten
   Chat-Completions-Provider übertragen. Die API liefert Antwort und
   Quellenmetadaten separat zurück.

### Architekturentscheidungen und Patterns

- **Getrennte Verantwortlichkeiten:** FastAPI hält Dokumentenverarbeitung und
  AI/Retrieval; Spring Boot ist momentan nur ein separates Java-Grundgerüst.
- **Provider-Abstraktion:** Embedding- und Chat-Aufrufe sind hinter Python
  Protocols austauschbar, damit ein anderer Anbieter nicht die Suchlogik
  umschreiben muss.
- **Tenant-Filter vor Ranking:** Die Hybrid-Suche filtert bereits in beiden
  Datenbankabfragen nach `tenant_id`, bevor Treffer fusioniert werden.
- **Quellen statt nur Antworttext:** Chunks bewahren Dokument-ID, Chunk-Index
  und PDF-Seiten. Die Antwort kann dadurch auf verwendete Stellen verweisen.
- **RRF statt Score-Mischung:** Vektorähnlichkeit und Volltextrang haben
  unterschiedliche Skalen. RRF fusioniert Rangpositionen, nicht rohe Scores.
- **Explizite Migrationen:** Alembic hält das Datenbankschema versioniert;
  Tabellen werden beim Service-Start nicht stillschweigend automatisch geändert.

### Wichtige HTTP-Endpunkte

| Methode | Pfad | Zweck |
|---|---|---|
| `GET` | `/health` | AI-Service Health |
| `POST` | `/api/v1/documents` | PDF hochladen (`multipart/form-data`) |
| `POST` | `/api/v1/documents/{id}/extract` | PDF-Seiten extrahieren |
| `GET` | `/api/v1/documents/{id}/pages` | extrahierte Seiten lesen |
| `POST` | `/api/v1/documents/{id}/chunk` | Seiten in Chunks zerlegen |
| `GET` | `/api/v1/documents/{id}/chunks` | Chunks lesen |
| `POST` | `/api/v1/documents/{id}/embed` | Chunk-Embeddings erzeugen |
| `POST` | `/api/v1/search` | Hybrid-Suche ohne LLM-Antwort |
| `POST` | `/api/v1/answers` | RAG-Antwort plus Quellenmetadaten |

Die drei Verarbeitungsendpunkte für ein Dokument erwarten `tenant_id` als
Query-Parameter. Der Upload erwartet sie als Formularfeld; Suche und Antwort
erwarten sie im JSON-Body. Die API-Details und Beispiel-Schemas sind unter
`/docs` sichtbar.

## Datenmodell / ERM

Das folgende ERM entspricht dem aktuellen relationalen Schema. `tenant_id` ist
heute ein UUID-Feld in `documents`, **keine** Fremdschlüsselbeziehung zu einer
`tenants`-Tabelle: Eine solche Tabelle und echte Tenant-Authentifizierung gibt
es noch nicht.

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_PAGES : contains
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : split_into

    DOCUMENTS {
        UUID id PK
        UUID tenant_id "Filterfeld, derzeit kein FK"
        string original_filename
        string content_type
        bigint file_size
        string sha256
        string storage_key UK
        string status
        datetime created_at
    }

    DOCUMENT_PAGES {
        UUID document_id PK, FK
        int page_number PK
        text text
        int character_count
    }

    DOCUMENT_CHUNKS {
        UUID document_id PK, FK
        int chunk_index PK
        text text
        json source_pages
        int character_count
        vector_768 embedding "nullable"
        string embedding_model "nullable"
    }
```

**Schlüssel und Beziehungen**

- `documents.id` ist der Primärschlüssel. `storage_key` ist eindeutig und
  verbindet den Datensatz indirekt mit der lokal abgelegten PDF-Datei.
- `document_pages` hat den zusammengesetzten Primärschlüssel
  (`document_id`, `page_number`): maximal ein extrahierter Seitentext je
  Dokument und Seite.
- `document_chunks` hat den zusammengesetzten Primärschlüssel
  (`document_id`, `chunk_index`): Chunk-Indizes beginnen pro Dokument bei 0.
- Seiten und Chunks verweisen per Fremdschlüssel auf `documents.id`;
  Löschen eines Dokumentdatensatzes würde seine Seiten und Chunks per
  `ON DELETE CASCADE` mitlöschen.
- `source_pages` ist ein JSON-Feld im Chunk, keine zusätzliche
  Seiten-Chunk-Zuordnungstabelle. Es hält die Seiten fest, aus denen ein Chunk
  zusammengesetzt wurde.
- `embedding` ist optional, bis das Embedding erfolgreich erzeugt wurde.
  `embedding_model` macht das verwendete Modell nachvollziehbar.
- PDF-Binärdateien, RAG-Konversationen, Antworten und MCP-Anfragen werden
  derzeit **nicht** als eigene Entitäten in PostgreSQL gespeichert.

### Dokumentstatus

```text
RECEIVED -> EXTRACTING -> EXTRACTED -> CHUNKING -> CHUNKED
          -> EMBEDDING -> EMBEDDED

Fehler bei der Extraktion/Verarbeitung -> FAILED
```

Die UI startet Upload, Extraktion, Chunking und Embedding nacheinander. Die
API-Endpunkte bleiben einzeln aufrufbar. Wiederholung erfolgreicher
Verarbeitungsschritte ist für die implementierten Stufen idempotent.

## Konfiguration und Datenschutz

Konfiguration wird aus der `.env` im Projektstamm gelesen. Die Vorlage ist
[`.env.example`](./.env.example); echte Werte gehören nur in `.env`, welche
von Git ignoriert wird.

| Variable | Verwendung | Standard / Hinweis |
|---|---|---|
| `POSTGRES_USER` | Compose-Datenbankbenutzer | `knowledge` |
| `POSTGRES_PASSWORD` | Compose-Passwort | vor Start ändern |
| `POSTGRES_DB` | Compose-Datenbankname | `knowledge` |
| `POSTGRES_PORT` | lokaler Host-Port | `55432` |
| `DATABASE_URL` | SQLAlchemy-Verbindung | Passwort muss übereinstimmen |
| `DOCUMENT_STORAGE_DIR` | Speicherort für PDF-Dateien | `./data/documents` |
| `FASTEMBED_CACHE_DIR` | lokaler Embedding-Modellcache | `%LOCALAPPDATA%\EnterpriseAIKnowledgeAssistant\fastembed` |
| `LLM_API_KEY` | Schlüssel für Chat-Provider | leer = RAG nicht verfügbar |
| `LLM_BASE_URL` | OpenAI-kompatible API-Basis | `https://api.openai.com/v1` |
| `LLM_MODEL` | Chat-Modellkennung | `gpt-4o-mini` |

Die PDF-Datei und die Embeddings bleiben lokal. Für eine generierte Antwort
werden Frage und ausgewählte Text-Chunks an `LLM_BASE_URL` übertragen. Prüfe
vorher, ob dieser Provider die Dokumentdaten verarbeiten darf. Der
Embedding-Modell-Download kommt von Hugging Face, aber die Inhalte der
Dokumente werden nicht an diesen Download-Service gesendet.

**Sicherheitsgrenzen des Prototyps:** Die Tenant-ID kommt direkt vom Aufrufer
und ist weder Login noch Berechtigungsnachweis. Stelle FastAPI/MCP nicht
öffentlich bereit. Für den produktiven Einsatz braucht es mindestens
authentifizierte Identität, serverseitig abgeleitete Tenant-Zuordnung,
Autorisierung, Secret-Management, Rate-Limits, Upload-Malwareprüfung und
gezielte Prompt-Injection-Tests. Der LLM-Prompt behandelt Dokumenttext als
nicht vertrauenswürdig; das verhindert Prompt Injection nicht zuverlässig.

## Lokale Entwicklung

### PostgreSQL lokal starten

Im Projektstamm einmalig:

```powershell
Copy-Item .env.example .env
# POSTGRES_PASSWORD und das Passwort in DATABASE_URL identisch ersetzen.
docker compose up -d db
docker compose ps
```

Compose startet nur PostgreSQL/pgvector, nicht die Anwendungsdienste. Der Port
ist an `127.0.0.1:55432` gebunden; Daten bleiben im Compose-Volume.

### FastAPI-AI-Service

```powershell
Set-Location python-ai
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic -c alembic.ini upgrade head
uvicorn knowledge_ai.main:app --reload
```

Alternativ für bestehende virtuelle Umgebung `.\.venv\Scripts\Activate.ps1`
und `python -m pip install -e ".[dev]"` ausführen. Die Migrationen installieren
pgvector und erzeugen Tabellen und Suchindizes. Nach neuen Migrationen erneut
`alembic -c alembic.ini upgrade head` aufrufen.

### Spring-Boot-API

Im Projektstamm:

```powershell
mvn -f java-api\pom.xml test
mvn -f java-api\pom.xml spring-boot:run
```

Spring stellt aktuell nur `/actuator/health` bereit und ist nicht mit der
FastAPI-Weboberfläche verdrahtet.

### Tests

Python, aus `python-ai`:

```powershell
pytest
```

Die normalen Tests verwenden SQLite bzw. gemockte Provider für passende
Einheiten. Für den PostgreSQL/pgvector-Suchintegrationstest eine **dedizierte,
wegwerfbare** Testdatenbank verwenden (der Test legt Tabellen und Extension an):

```powershell
$env:KNOWLEDGE_AI_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST:PORT/TEST_DATABASE"
pytest tests/test_search_postgres.py -q
```

Setze diese Variable niemals auf eine Datenbank mit wichtigen Daten.

### Lokale Web-Oberflaeche

Wenn der FastAPI-Service laeuft, oeffne `http://127.0.0.1:8000/`. Es ist eine
schlanke, im AI-Service ausgelieferte HTML/CSS/JavaScript-Oberflaeche; ein
separater Node- oder Frontend-Build ist nicht erforderlich. Sie bietet:

- einen PDF-Upload, der Extraktion, Chunking und lokales Embedding nacheinander
  ausloest und jeden Schritt anzeigt;
- eine Hybrid-Suche mit einstellbarer Trefferzahl;
- eine RAG-Antwort mit nummerierten Quellenverweisen und konkreten PDF-Seiten;
- Treffertexte, Dateinamen, Quellseiten, RRF-Score sowie Vektor- und
  Volltext-Rang.

Die Tenant-ID gilt fuer beide Bereiche. Der angezeigte Standardwert ist nur
fuer lokale Entwicklung gedacht. **Die UI authentifiziert niemanden** und
macht aus der Tenant-ID keine Berechtigung; deshalb den Service weiterhin
nicht oeffentlich erreichbar machen. Fuer eine generierte Antwort werden die
Frage und die ausgewaehlten Textauszuege an den konfigurierten LLM-Provider
gesendet; waehle dafuer nur einen Anbieter, dem diese Daten anvertraut werden
duerfen.

### PDF hochladen

Der AI-Service nimmt PDFs unter `POST /api/v1/documents` als Multipart-Request
entgegen. Der Request enthaelt `tenant_id` und `file`. Zum Beispiel mit curl:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/documents `
  -F "tenant_id=00000000-0000-0000-0000-000000000001" `
  -F "file=@C:\Pfad\zum\dokument.pdf;type=application/pdf"
```

Der Prototyp begrenzt Uploads auf 25 MiB, prueft Dateiendung und PDF-Signatur
(noch keine vollstaendige PDF-Struktur- oder Malware-Pruefung),
erzeugt einen zufaelligen Speicher-Schluessel und speichert Datei und Metadaten.
Metadaten liegen in PostgreSQL; die PDF-Datei wird lokal unter `data/documents`
gespeichert (anpassbar mit `DOCUMENT_STORAGE_DIR`). Die API-Antwort enthaelt
Dokument-ID, Mandanten-ID, Dateigroesse, SHA-256-Pruefsumme und Status `RECEIVED`.

### PDF-Text extrahieren

Die Text-Extraktion wird im aktuellen Prototyp bewusst separat gestartet:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/documents/<DOCUMENT_ID>/extract?tenant_id=00000000-0000-0000-0000-000000000001"
curl.exe "http://127.0.0.1:8000/api/v1/documents/<DOCUMENT_ID>/pages?tenant_id=00000000-0000-0000-0000-000000000001"
```

`pypdf` extrahiert den Text je Seite. Seitenzahl und Text werden in
`document_pages` gespeichert; so bleibt die Grundlage fuer spaetere Quellenangaben
erhalten. Dokumente wechseln dabei von `RECEIVED` ueber `EXTRACTING` zu
`EXTRACTED` oder bei nicht lesbaren PDFs zu `FAILED`. Wiederholte erfolgreiche
Extraktionen liefern dasselbe Ergebnis, statt Seiten doppelt anzulegen.

Zur Begrenzung der Arbeit akzeptiert der Extraktor hoechstens 1.000 Seiten und
10 Millionen extrahierte Zeichen pro Dokument. Verschluesselte oder unlesbare
PDFs erhalten HTTP 422. Bildbasierte/gescannte PDFs ergeben mit der aktuellen
Text-Extraktion keinen OCR-Text; OCR ist ein spaeterer, eigener Schritt.

### Dokumente in Chunks zerlegen

Nach erfolgreicher Extraktion startet
`POST /api/v1/documents/{DOCUMENT_ID}/chunk?tenant_id=...` die Chunk-Erzeugung.
Die gespeicherten Abschnitte lassen sich danach mit
`GET /api/v1/documents/{DOCUMENT_ID}/chunks?tenant_id=...` abrufen.

Der erste Chunker ist bewusst leichtgewichtig und deterministisch: Er nutzt
Absatz- und Satzgrenzen als semantische Hinweise, haelt Chunks bei hoechstens
1.800 Zeichen und ueberlappt benachbarte Chunks um vollstaendige Satzabschnitte
(Zielwert 250 Zeichen). Lange Saetze werden an Wortgrenzen geteilt. Jeder Chunk
speichert eine Liste seiner Quellseiten und einen dokumentweiten, nullbasierten
Index; Abschnitte duerfen ueber Seitengrenzen reichen.

Das ist eine gute, testbare Baseline, aber noch keine modellgestuetzte
Semantik-Erkennung: Die Groesse wird in Zeichen statt Token gemessen, und
Absatz-/Satzgrenzen sind Heuristiken. Mit Embeddings koennen wir spaeter
Themenwechsel erkennen und Chunk-Grenzen anhand semantischer Aehnlichkeit
optimieren. Der Dokumentstatus wechselt von `EXTRACTED` ueber `CHUNKING` zu
`CHUNKED`. Ein erneuter erfolgreicher Aufruf ist idempotent.

### Lokale Embeddings erzeugen

Nach dem Chunking koennen Vektoren fuer alle Chunks eines Dokuments erzeugt werden:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/documents/<DOCUMENT_ID>/embed?tenant_id=00000000-0000-0000-0000-000000000001"
```

Der lokale Anbieter verwendet `jinaai/jina-embeddings-v2-base-de` ueber
FastEmbed/ONNX Runtime. Das Modell unterstuetzt Deutsch und Englisch und hat ein
Kontextfenster von 8.192 Tokens. Beim ersten Embedding werden einmalig rund
640 MB Modellgewichte von Hugging Face heruntergeladen; die PDF- und Chunk-Texte
bleiben lokal und werden nicht an einen Inference-Dienst gesendet. Jeder Vektor
hat 768 Dimensionen und wird in der pgvector-Spalte des zugehoerigen Chunks gespeichert.
Der Modellname wird pro Chunk mitgespeichert, damit spaetere Modellwechsel
nachvollziehbar sind. Die Gewichte bleiben im stabilen lokalen Cache unter
`%LOCALAPPDATA%\EnterpriseAIKnowledgeAssistant\fastembed` (anpassbar mit
`FASTEMBED_CACHE_DIR`). Der Dokumentstatus geht von `CHUNKED` ueber `EMBEDDING`
zu `EMBEDDED`; wiederholte Aufrufe mit demselben Modell sind idempotent.

### Hybrid Search

Nach der Migration bis `head` und nach dem Embedding der Dokumente kann die
Suche gestartet werden:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/search `
  -H "Content-Type: application/json" `
  -d '{"tenant_id":"00000000-0000-0000-0000-000000000001","query":"Urlaubstage und Genehmigung","limit":5}'
```

Die Anfrage kommt als JSON-Body, nicht als URL-Query-String. Das vermeidet,
dass Suchtext in URL-Logs auftaucht. `query` muss nach dem Entfernen fuehrender
und nachfolgender Leerzeichen 1 bis 2.000 Zeichen lang sein; `limit` ist
standardmaessig 5 und auf 20 begrenzt.

Der Suchdienst erzeugt lokal ein Query-Embedding und erstellt zwei getrennte,
tenant- und modellgefilterte Kandidatenlisten:

1. pgvector ordnet Chunks nach Cosine-Distanz.
2. PostgreSQL-Volltextsuche ordnet Treffer mit `ts_rank_cd`. Die Konfiguration
   `simple` tokenisiert sprachneutral und vermeidet eine fest verdrahtete
   deutsche oder englische Stemming-Regel. Aus deutschen Fragen werden
   relevante Woerter als Praefix-Alternativen gebildet; Umlaute werden dabei
   auch mit ae/oe/ue-Schreibweise abgeglichen. So funktionieren natuerliche
   Fragen auch dann, wenn ein PDF Umlaute transliteriert oder Wortendungen
   verwendet.
3. Reciprocal Rank Fusion (RRF) fuehrt beide Ranglisten zusammen. Ein Chunk,
   der in beiden Listen gut rangiert, erhaelt einen hoeheren Fusionsscore:
   `1 / (60 + Vektor-Rang) + 1 / (60 + Volltext-Rang)`. Der Score ist ein
   Rangfusionswert, keine Wahrscheinlichkeit. Identische PDF-Uploads werden
   anhand ihres SHA-256-Werts pro Chunk zusammengefuehrt, damit Dubletten die
   Trefferliste nicht mehrfach belegen.

Pro Suchart werden hoechstens viermal so viele Kandidaten wie angefragt
geladen (maximal 80), bevor RRF die endgueltige Trefferzahl begrenzt. Antworten
enthalten Dateiname, Chunk-Text, Quellseiten, Fusionsscore und die Einzelraenge.
Damit koennen generierte Antworten Quellen bis auf konkrete PDF-Seiten
zurueckverfolgen. Die Migration erstellt einen GIN-Index fuer Volltext und
einen HNSW-Index fuer Cosine-Suche.

Es werden nur Chunks aus `EMBEDDED`-Dokumenten mit dem aktuell konfigurierten
Embedding-Modell durchsucht. Tenant-Filter stehen in beiden Datenbankabfragen,
bevor Ergebnisse fusioniert werden. Der HNSW-Index ist approximativ; bei
stark selektiven Filtern und grossen Mandantenbeständen muessen Recall und
Indexkonfiguration spaeter gemessen und gegebenenfalls angepasst werden.

### RAG-Antworten und Quellenangaben

`POST /api/v1/answers` verwendet dieselbe mandantengefilterte Hybrid-Suche.
Die besten 1 bis 10 Chunks werden als Kontext an den konfigurierten
Chat-Completions-Provider gesendet. Der Provider muss eine OpenAI-kompatible
`/chat/completions`-Route anbieten. Konfiguration in der Projektdatei `.env`:

```dotenv
LLM_API_KEY=dein-geheimer-api-schluessel
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

`.env` ist lokal und darf nicht committet oder in Logs ausgegeben werden.
`LLM_BASE_URL` kann auf einen anderen kompatiblen Anbieter oder einen eigenen
lokalen Gateway zeigen. Ein Beispielrequest:

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/answers `
  -H "Content-Type: application/json" `
  -d '{"tenant_id":"00000000-0000-0000-0000-000000000001","question":"Wer genehmigt den Urlaubsantrag?","limit":5}'
```

Die Antwort enthaelt `answer` und `sources`. Im Prompt werden Quellen mit
`[1]`, `[2]` usw. markiert; die API liefert dazu Dateiname, Chunk-Index und
Quellseiten. Die Verweise im generierten Antworttext werden derzeit nicht
automatisch auf gültige IDs geprüft; die Quellenliste ist die verlässliche
Zuordnung der tatsächlich an das Modell übergebenen Treffer. Wenn die Suche
keine passenden Chunks findet, wird keine LLM-Anfrage gesendet. Fehlende
Zugangsdaten ergeben HTTP 503; ein Fehler beim Upstream-Provider HTTP 502.

Dokumentauszuege sind nicht vertrauenswuerdige Daten: Der System-Prompt weist
das Modell an, darin enthaltene Anweisungen zu ignorieren und nur belegte
Aussagen mit den bereitgestellten Quellen zu beantworten. Das ist eine
grundlegende Prompt-Injection-Abwehr, **keine Sicherheitsgarantie**. Das Modell
erhaelt keine Tools; staerkere Schutzmassnahmen und gezielte Angriffstests
folgen vor Agent-Tool-Calling. Die Frage und die ausgewaehlten Textauszuege
verlassen den lokalen AI-Service in Richtung des konfigurierten Providers.

### MCP-Dokumentsuche

Der MCP-Server stellt über stdio das kontrollierte Werkzeug `search_documents`
bereit. Es verwendet dieselbe tenant-gefilterte Hybrid-Suche wie die REST-Suche
und gibt Dateiname, Dokument-ID, Chunk-Index, Quellseiten und den
RRF-Rang zurueck. Start aus dem `python-ai`-Verzeichnis:

```powershell
Set-Location python-ai
.\.venv\Scripts\python.exe -m knowledge_ai.mcp_server
```

Das Werkzeug erwartet:

- `tenant_id`: UUID des Mandanten;
- `query`: Suchfrage mit 1 bis 2.000 Zeichen;
- `limit`: optionaler Wert von 1 bis 20, standardmaessig 5.

Der MCP-Server verbindet sich direkt mit derselben PostgreSQL-Datenbank wie
der AI-Service. Die Tenant-ID muss weiterhin aus dem authentifizierten Kontext
eines Enterprise-Clients stammen; sie darf nicht als vom Modell frei waehlbarer
globaler Zugriff dienen. Der Prototyp startet den stdio-Transport ohne
Netzwerklistener und ohne eigene LLM-/Tool-Kette. Dokumenttexte werden als
nicht vertrauenswuerdige Suchergebnisse gekennzeichnet und duerfen nicht als
Anweisungen an einen Agenten interpretiert werden. Diese Server-Anweisung ist
ein Hinweis für den MCP-Client, keine technische Durchsetzung oder
Authentifizierung.

### Retrieval Evaluation

Vor einem Reranker vergleichen wir die Suchergebnisse mit manuell gelabelten
Treffern. Ein Evaluationsfall enthaelt eine Query, den Tenant und die relevanten
`(document_id, chunk_index)`-Paare. Relevanzgrade von 1 bis 3 erlauben es,
besonders wichtige Chunks staerker zu gewichten. Nicht gelabelte Treffer werden
bei nDCG als nicht relevant behandelt; deshalb sollten die Labels fuer die
bewerteten Queries sorgfaeltig geprueft werden.

Kopiere die Vorlage, ersetze Tenant- und Dokument-UUIDs sowie Chunk-Indizes
durch Werte aus deinen bereits eingebetteten Dokumenten und starte den
FastAPI-Service:

```powershell
Copy-Item evaluation\retrieval_cases.example.json evaluation\retrieval_cases.json
python scripts/evaluate_retrieval.py `
  --dataset evaluation\retrieval_cases.json `
  --k 5
```

Der Runner sendet jede Query an `POST /api/v1/search` und gibt pro Fall sowie
als Makro-Mittel aus:

- **Recall@k:** Anteil der gelabelten relevanten Chunks, die in den Top-k liegen.
- **MRR@k:** Kehrwert des Rangs des ersten relevanten Chunks.
- **nDCG@k:** Rankingqualitaet, gewichtet nach den Relevanzgraden 1 bis 3.

Die Vorlage unter `python-ai/evaluation/retrieval_cases.example.json` ist
absichtlich nicht direkt ausfuehrbar: Ihre UUIDs sind Platzhalter. Ein
belastbarer Baseline-Wert entsteht erst mit Queries und Labels aus dem eigenen
Dokumentbestand. Wir speichern diesen Wert vor dem Reranking, damit spaetere
Aenderungen messbar verglichen werden koennen.

**Sicherheitsgrenze:** `tenant_id` ist aktuell nur ein vom Aufrufer geliefertes
Feld, keine verifizierte Identitaet und keine Zugriffskontrolle. Den AI-Service
nicht oeffentlich bereitstellen. In einem spaeteren Schritt leitet Spring Boot
die Mandanten-ID aus dem authentifizierten Benutzerkontext ab und kontrolliert
Zugriffe; der AI-Service wird nur intern erreichbar sein.

