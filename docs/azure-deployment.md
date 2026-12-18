# Azure Deployment

## Zielarchitektur

Diese Vorbereitung deployed die Anwendung auf **Azure Container Apps**.

- Azure Container Apps führt das FastAPI-Container-Image aus.
- Azure Database for PostgreSQL Flexible Server 16 speichert Dokumentmetadaten,
  Text-Chunks und 768-dimensionale pgvector-Embeddings.
- Azure Files speichert hochgeladene PDFs und den lokalen FastEmbed-Modellcache.
- Azure Key Vault speichert Kopien der Datenbank-, LLM- und Demo-Passwörter.
- Azure Virtual Network trennt die Container-App von der öffentlichen Datenbank:
  PostgreSQL ist nur privat über den privaten DNS-Namen erreichbar.
- Log Analytics sammelt Container-App-Protokolle und Azure Monitor zeigt
  Plattformmetriken.
- Der FastAPI-Container führt beim Start Alembic-Migrationen aus und wartet auf
  PostgreSQL. Erst danach startet Uvicorn.
- HTTP-Basic-Authentifizierung schützt die Anwendung, solange beide Umgebungs-
  Variablen `APP_AUTH_USERNAME` und `APP_AUTH_PASSWORD` gesetzt sind.
  `/health` bleibt für Azure-Probes erreichbar.

Das Modul liegt in `terraform/azure/`. Es ist für eine öffentliche Demo-URL
ausgelegt, kann aber über `allowed_public_cidrs` auf feste IP-/CIDR-Bereiche
eingeschränkt werden.

## Was noch nicht in Azure läuft

Vor dem ersten Terraform-Apply existiert nichts in Azure. Die Dateien sind nur
Infrastrukturdefinitionen. Sie werden erst nach deiner Azure-Anmeldung und
einer sichtbaren Kostenerfassung angewendet.

Azure CLI wurde auf diesem Rechner installiert. Prüfe:

```powershell
az version
```

## Voraussetzungen

Du brauchst:

- ein Azure-Abonnement und genügend Rollenrechte zur Erstellung von
  Resource Groups, Container Apps, PostgreSQL, Netzwerken, Storage und
  Key Vault;
- einen GitHub-Account mit Schreibzugriff auf `Wdhanan/EnterpriseAssistant`;
- einen neuen OpenRouter- oder OpenAI-kompatiblen API-Key;
- Docker Desktop für lokale Image-Prüfungen;
- Terraform;
- einen GitHub PAT mit `read:packages`, wenn das GHCR-Paket privat bleiben soll;
- einen Demo-Benutzernamen und ein langes Demo-Passwort.

Der bisherige OpenRouter-Key darf nicht wieder verwendet werden. Erst nach
Konto-/Key-Rotation als Secret oder Terraform-Variable übergeben.

## 1. Azure anmelden

Melde dich in einem neuen Terminal an:

```powershell
az login --use-device-code
az account show
```

Wähle das gewünschte Abonnement aus:

```powershell
az account set --subscription "<SUBSCRIPTION_ID>"
az account show --query "{subscription:id,name:name,tenant:tenantId}"
```

Die Subscription-ID wird später in `terraform.tfvars` eingetragen.

## 2. Azure-Ressourcenanbieter registrieren

Die üblichen Anbieter für dieses Modul registrieren:

```powershell
@(
  "Microsoft.App",
  "Microsoft.DBforPostgreSQL",
  "Microsoft.Storage",
  "Microsoft.Network",
  "Microsoft.KeyVault",
  "Microsoft.OperationalInsights",
  "Microsoft.Insights"
) | ForEach-Object {
  az provider register --namespace $_ --wait
}
```

Die Registrierung kann einige Minuten dauern. Mit
`az provider show --namespace Microsoft.App --query registrationState`
kann der Status geprüft werden.

## 3. Remote-Terraform-State vorbereiten

Der Terraform-State enthält Datenbank-, LLM- und Login-Geheimnisse. Er darf
deshalb nicht in Git committet werden. Erstelle zunächst eine Storage Account
für den State in Azure:

```powershell
$stateRg = "rg-enterprise-assistant-tfstate"
$stateLocation = "westeurope"
$stateAccount = "ea<deinname><zufallswert>" # 3-24 Zeichen, nur lowercase + digits

az group create --name $stateRg --location $stateLocation

az storage account create `
  --name $stateAccount `
  --resource-group $stateRg `
  --location $stateLocation `
  --sku Standard_LRS `
  --kind StorageV2 `
  --https-only true `
  --allow-blob-public-access false

az storage container create `
  --name tfstate `
  --account-name $stateAccount `
  --auth-mode login
```

Der Storage-Account-Name muss global eindeutig sein. Das Container kann nur
über Azure RBAC oder Kontozugang erreicht werden. Für die Terraform-Anmeldung
ist mindestens die Rolle `Storage Blob Data Contributor` auf Storage Account
oder Resource Group erforderlich.

Kopiere die Backend-Vorlage:

```powershell
$repo = "C:\Users\Lenovo\Desktop\EnterpriseAIAssistant\EnterpriseAssistant"
$tf = Join-Path $repo "terraform\azure"
Set-Location $tf
Copy-Item .\backend.hcl.example .\backend.hcl
notepad .\backend.hcl
```

Setze in `backend.hcl` den erstellten Storage-Account-Namen. Initialisiere
Terraform mit Azure-AD-Authentifizierung:

```powershell
terraform init -reconfigure -backend-config="backend.hcl"
```

`backend.hcl` ist durch `.gitignore` ausgeschlossen.

## 4. Container-Image veröffentlichen

Öffne einen Pull Request für den Azure-Branch und merge ihn erst nach einer
grünen GitHub-Action nach `main`.

Der bestehende Workflow baut auf `main` ein Multi-Arch-Image und veröffentlicht
es nach:

```text
ghcr.io/wdhanan/enterpriseassistant
```

Bei einem privaten GHCR-Paket braucht Container Apps einen klassischen GitHub
Personal Access Token mit mindestens `read:packages`. Nach dem ersten Merge
notiere den Workflow-Commit-SHA und verwende für Azure den Tag
`sha-<voller-commit-sha>`.

Der Public Image-Pfad wäre einfacher, reduziert aber die Sicherheitskontrolle
für den Image-Pull. Die Anwendung bleibt unabhängig davon durch HTTP-Basic-
Authentifizierung geschützt.

## 5. Lokale Terraform-Datei erstellen

Kopiere die Vorlage:

```powershell
Copy-Item .\terraform.tfvars.example .\terraform.tfvars
notepad .\terraform.tfvars
```

Trage folgende Werte ein:

- `subscription_id`: die Azure-Subscription-ID.
- `location`: Azure-Region, z. B. `North Europe`.
- `resource_group_name`: gewünschte Resource Group.
- `project_name`: 3-18 Kleinbuchstaben/Ziffern, eindeutig genug für Azure-
  Ressourcen.
- Für die vorbereitete Demo ist `enterpriseai` der kleinste passende
  Projektnamen-Default.
- `container_image`: exakt dein SHA-getaggtes GHCR-Image.
- `ghcr_username`: GitHub-Benutzername bei privatem Paket.
- `ghcr_password`: `read:packages`-PAT bei privatem Paket.
- `llm_api_key`: neuer OpenRouter/OpenAI-kompatibler API-Key.
- `llm_base_url`: Standard ist `https://openrouter.ai/api/v1`.
- `llm_model`: Standard ist `openai/gpt-4o-mini`.
- `app_auth_username`: Demo-Benutzername.
- `app_auth_password`: mindestens 32 zufällige Zeichen.
- `allowed_public_cidrs`: zum Beispiel `["203.0.113.10/32"]`; leere Liste
  erlaubt öffentlichen Zugriff.

Beispiel für ein sicheres Passwort:

```powershell
-join ((1..48) | ForEach-Object {
  ([char[]]"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")[Get-Random -Max 65]
})
```

Speichere Nutzername und Passwort zusätzlich in einem lokalen Passwortmanager.
Die Datei `terraform.tfvars` ist durch `.gitignore` ausgeschlossen.

## 6. Formatierung, Initialisierung und Plan prüfen

```powershell
terraform fmt -check -recursive
terraform init -reconfigure -backend-config="backend.hcl"
terraform validate
terraform plan -out=tfplan
```

Der Plan enthält:

- Resource Group und Virtual Network;
- private PostgreSQL-Flexserver-Subnet;
- Azure PostgreSQL Flexible Server mit 32 GB Speicher;
- PostgreSQL-Datenbank und pgvector-Erweiterungs-Allowlist;
- Azure Container Apps Environment und zwei Azure-Files-Shares;
- Azure Key Vault und Geheimnisse;
- Log Analytics Workspace;
- öffentliche oder CIDR-beschränkte HTTPS-Ingress;
- Container-App mit 1-2 Replikas.

Prüfe den Plan insbesondere auf:

- Region und Subscription;
- PostgreSQL-SKU `B_Standard_B1ms`;
- privaten Datenbankzugriff;
- Speichergröße;
- Container-Image-Tag;
- keine unbeabsichtigten Löschungen;
- keine unerwarteten Ressourcen außerhalb des geplanten Moduls.

Der Plan zeigt keine laufenden Azure-Kosten. Prüfe deshalb zusätzlich Azure
Cost Management und den Azure-Preisrechner für PostgreSQL, Container Apps,
Azure Files, Key Vault und Log Analytics.

## 7. Erste Bereitstellung ausführen

Erstelle zuerst einen Azure-Budget mit Warnung, bevor du Ressourcen anlegst:

```powershell
$subscription = az account show --query id -o tsv
Write-Host "Budget/Create-Azure-Budget über Portal oder Azure CLI für $subscription"
```

Anschließend erst auf ausdrückliche Freigabe anwenden:

```powershell
terraform apply tfplan
```

Terraform kann mehrere Minuten benötigen. Die Container-App wartet nach dem
Deployment auf PostgreSQL, aktiviert mit Alembic die `vector`-Erweiterung und
führt die Migrationen aus.

Nach dem Apply:

```powershell
terraform output
terraform output -raw application_url
terraform output -raw postgres_fqdn
terraform output -raw key_vault_name
```

Die PostgreSQL-FQDN ist privat und nur über das Container-App-VNet sichtbar.

## 8. Anwendung prüfen

Öffne die HTTPS-URL aus `application_url`. Der Browser sollte HTTP-Basic-
Authentifizierung anzeigen. Nach erfolgreicher Anmeldung erscheint die
FastAPI-Oberfläche.

Health:

```powershell
$url = terraform output -raw application_url
Invoke-RestMethod "$url/health"
```

Metriken sind HTTP-Basic-geschützt:

```powershell
$auth = [Convert]::ToBase64String(
  [Text.Encoding]::ASCII.GetBytes("demo:<DEIN-PASSWORT>")
)
Invoke-RestMethod "$url/metrics" -Headers @{Authorization="Basic $auth"}
```

Prüfe in Azure Portal:

- Container Apps -> Revisionen -> Status `Running`;
- Container-App -> Log stream auf Startup-, Migration- und Uvicorn-Logs;
- Log Analytics Workspace -> Container App Console Logs;
- PostgreSQL -> Konfiguration -> `azure.extensions` enthält `VECTOR`;
- Key Vault -> Geheimnisse existieren.

## 9. Indexierungs- und LLM-Funktionstest

Verwende ein synthetisches PDF.

1. Seite in der Weboberfläche öffnen.
2. Tenant-ID im Formular verwenden.
3. PDF hochladen.
4. Die Extraktion starten.
5. Chunking starten.
6. Embeddings generieren.
7. Eine Frage stellen, deren Antwort exakt im PDF steht.
8. Prüfen, ob die Antwort Quellen-Seiten nennt.
9. Prüfen, ob die Antwort nicht nur ein RAG-Treffer, sondern eine tatsächliche
   LLM-Antwort ist.

Die Embedding-Werte werden in PostgreSQL gespeichert. Der Download des
FastEmbed-Modells erfolgt beim ersten Embedding-Aufruf und wird auf Azure Files
im Modellcache persistent abgelegt.

Bei `LLM_API_KEY` leer, Timeout oder Fehlermeldung prüfen:

- Secret-Wert in Terraform;
- Container-App-Revisionsumgebung;
- OpenRouter-Guthaben/Rate Limit;
- Container-App-Logstream.

## 10. Monitoring und Alerting

Azure Monitor zeigt Container-App-CPU, Speicher und HTTP-Latenz. Prometheus-
Metriken der Anwendung liegen zusätzlich unter `/metrics`.

Für ein kleines Setup mindestens Warnungen auf:

- 5xx-Fehler;
- hohe Container-App-Neustarts;
- CPU über 80 Prozent;
- PostgreSQL-Speicher unter 20 Prozent frei;
- PostgreSQL-Verbindungen;
- Application-Healthfehler.

Eine konkrete Alert-Empfehlung ist eine Log-Query oder Azure-Monitor-Metrik-
Alert auf Neustarts und HTTP-Fehler. Die Logs werden 30 Tage aufbewahrt.

## 11. Deployment über CI/CD

Der vorhandene GitHub-Workflow prüft:

- Python-Tests;
- Docker-Build;
- OCI- und Azure-Terraform-Formatierung und -Validierung;
- Helm-Chart.

Auf `main` veröffentlicht er das Image nach GHCR. Terraform erstellt die Azure-
Infrastruktur weiterhin nicht automatisch. Für einen sicheren automatisierten
Azure-Deploy kann danach eine GitHub-OIDC-Federation eingerichtet werden:

1. Microsoft Entra App Registration oder Managed Identity erstellen.
2. GitHub OpenID Connect-Federation mit Repository und optional Environment
   `azure-production` einrichten.
3. GitHub-Secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` und
   `AZURE_SUBSCRIPTION_ID` setzen.
4. In Terraform `terraform init -backend-config=...` mit Azure-Backend nutzen.
5. Nur nach Environment-Freigabe `terraform apply` ausführen.

Keine Azure-Client-Secrets in GitHub speichern. Verwende OIDC statt langfristiger
Credentials.

## 12. Sicherheit und Produktionsgrenzen

- Das Modul verwendet private PostgreSQL-Anbindung und HTTPS-Extern-Ingress.
- PostgreSQL hat keine öffentliche Netzwerkadresse.
- Das anfängliche HTTP-Basic-Login ist kein Ersatz für Microsoft-Entra-,
  OAuth- oder Benutzerrollen-Funktionen.
- Tenant-IDs sind im aktuellen Programm nicht als verifizierte Benutzer-
  Berechtigungen implementiert.
- Azure Key Vault speichert die Werte, der Container-App-Secret-Block benötigt
  sie weiterhin direkt für Environment-Variablen.
- Für echte Unternehmensdaten sind separate Entra-App/Role-Authentifizierung,
  Datenverschlüsselung außerhalb der Standardwerte, Backups, Netzwerk-Policies,
  Diagnoseschutz und Audit erforderlich.
- Das Modul verwendet Container-Scale-to-0 nicht absichtlich: `min_replicas=1`
  hält die Demo schnell verfügbar.
- `latest_revision_fqdn` ändert sich bei Revisionen nicht; ein eigener Domain-
  Name und Zertifikat können später ergänzt werden.

## 13. Abbau

Vor dem Abbau Export/Backup von PostgreSQL und Azure-Files-Daten prüfen.

```powershell
Set-Location $tf
terraform plan -destroy -out=destroy-plan
terraform apply destroy-plan
```

Die VM/Terraform-State-Storage wird nicht durch dieses Modul gelöscht.
Resource Group `rg-enterprise-assistant-tfstate` bleibt absichtlich bestehen,
solange der Remote-State gebraucht wird.
