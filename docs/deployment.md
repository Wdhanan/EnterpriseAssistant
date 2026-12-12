# Deployment-Vorbereitung

## Status und Grenzen

**Stand: 12. Dezember 2026.** Die Anwendung ist lokal lauffaehig; Docker,
Monitoring, Helm, ein GitHub-Actions-Workflow und ein Terraform-Modul fuer
eine private OCI-A1-Demo sind vorbereitet. Es wurde weder ein Cloud-Konto
verwendet noch Infrastruktur erstellt, ein Image in eine Registry
veroeffentlicht oder etwas live deployt. Terraform plant eine einzelne
ARM-VM mit K3s; die App-, Datenbank- und Monitoring-Services bleiben intern.

Der Kubernetes-Laufzeittest ist auf diesem Rechner blockiert: Docker Desktop
meldet cgroup v1; `kind` konnte den Kubelet nicht starten. Ein anschliessender
`k3d`-Start lief in ein Timeout, bevor K3s seine DNS-Konfiguration bereitstellte.
Der temporaere Cluster wurde entfernt. Es gibt deshalb keinen bestaetigten
Kubernetes-API-, Pod-, Datenbank- oder Monitoring-Laufzeittest. Helm-Lint und
das Rendern der Kubernetes-Manifeste waren dagegen erfolgreich.

Das Projekt wird im bestaetigten Repository `Wdhanan/EnterpriseAssistant`
bearbeitet. Der Git-Remote des Projekt-Clones zeigt auf dieses Repository;
der uebergeordnete Git-Root `C:\Users\Lenovo` mit `Wdhanan/Book-shop` wird
nicht verwendet.

## Was die Dateien tun

| Bereich | Zweck |
| --- | --- |
| `python-ai/Dockerfile` | Baut das FastAPI-Image. Der Prozess laeuft als nicht privilegierter Benutzer `10001`; das Root-Dateisystem ist im Helm-Deployment schreibgeschuetzt. |
| `python-ai/.dockerignore` | Haelt lokale Umgebungen, Daten und `.env` aus dem Docker-Build-Kontext heraus. |
| `.github/workflows/ci-cd.yml` | Fuehrt Tests, Helm-Lint, Manifest-Rendern, Terraform-Validierung und Image-Build aus. Auf `main` wird das Image zu GHCR publiziert. Das ist CI plus Image-Auslieferung, noch kein automatisches Kubernetes-Deployment. |
| `helm/knowledge-ai/` | Helm-Chart fuer FastAPI, PostgreSQL mit pgvector, persistenten Dokument-/Modellcache sowie internes Prometheus und Grafana. |
| `terraform/oci/` | Erstellt optional ein OCI-Netzwerk und eine einzelne Always-Free-orientierte ARM-VM mit K3s. Nur SSH aus einer angegebenen Client-CIDR ist eingehend erlaubt. |
| `/health` und `/metrics` | Health-Pruefung und Prometheus-Format fuer HTTP-Anfragen, Statuscodes und Anfragedauer. `/metrics` zaehlt seinen eigenen Abruf nicht. |

Der Helm-Service ist `ClusterIP`; es gibt absichtlich keinen Ingress. App,
Prometheus und Grafana sind damit nicht direkt aus dem Internet erreichbar.
Prometheus speichert Metriken im Beispiel sieben Tage; die Monitoring-Daten
selbst sind fluechtig. Die API-Metriken enthalten keine Dokumenttexte oder
Fragen.

## CI/CD-Ablauf

1. Bei Pull Requests und Pushes auf Branches werden Python-Tests ausgefuehrt.
2. Helm prueft das Chart und rendert die Kubernetes-Manifeste.
3. Terraform wird formatiert, initialisiert und ohne Cloud-Zugangsdaten
   validiert. Es wird kein `plan` oder `apply` ausgefuehrt.
4. Das Container-Image wird als CI-Pruefung gebaut.
5. Bei einem Push auf `main` baut GitHub Actions ein Image fuer `amd64` und
   `arm64` und publiziert es nach GHCR. Tags sind Commit-SHA und `latest`.
6. Ein Cluster-Deployment wird **nicht** automatisch ausgefuehrt. Das
   verhindert, dass ein ungepruefter Workflow unerwartet Infrastruktur oder
   Kosten ausloest.

Der Workflow muss im Root des Repositories liegen. GHCR-Paket- und
Repository-Sichtbarkeit sowie ein spaeterer Image-Pull-Secret muessen zum
gewollten privaten Zugriff passen. Zugangstokens gehoeren nicht in YAML oder
Helm-Values.

## Lokale Pruefungen wiederholen

Im Projektverzeichnis:

```powershell
python -m pytest -q .\python-ai\tests
helm lint .\helm\knowledge-ai
helm template assistant .\helm\knowledge-ai --namespace knowledge-ai
helm template assistant .\helm\knowledge-ai --namespace knowledge-ai --set persistence.enabled=false
docker build -t knowledge-ai:local .\python-ai
terraform -chdir=.\terraform\oci fmt -check -recursive
terraform -chdir=.\terraform\oci init -backend=false
terraform -chdir=.\terraform\oci validate
```

Der letzte Helm-Befehl rendert die fluechtige Testvariante. `persistence.enabled=false`
ist nur fuer einen wegwerfbaren lokalen Test gedacht: Dokumente, Embedding-Cache
und Datenbankdaten gehen beim Entfernen der Pods verloren.

Ein einfacher Image-Smoke-Test (in einem Terminal starten, im zweiten pruefen):

```powershell
docker run --rm --name knowledge-ai-smoke -p 127.0.0.1:8001:8000 knowledge-ai:local
```

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
Invoke-WebRequest http://127.0.0.1:8001/metrics
```

Der Container verwendet ohne weitere Umgebungsvariablen den lokalen
SQLite-Standardwert der Anwendung. Dieser Smoke-Test prueft nur, ob Image,
HTTP-Server, Health und Metrik-Endpunkt starten; er beweist weder pgvector,
Dokumentenindexierung noch LLM-Zugriff. Beenden mit `Ctrl+C`.

## Kubernetes-Test auf einem kompatiblen Rechner

Der folgende Ablauf ist ein Rezept fuer einen Rechner, auf dem Docker und ein
lokaler Kubernetes-Cluster funktionieren. Er wurde auf diesem Rechner **nicht**
bis zu laufenden Pods validiert. Vor jeder Kubernetes-Aktion den Kontext
explizit angeben und pruefen; der zuvor vorhandene kubeconfig-Kontext zeigte auf
ein nicht erreichbares EKS und wurde nicht fuer Deployments verwendet.

Beispiel mit k3d:

```powershell
k3d cluster create eai-local --servers 1 --agents 0
kubectl config current-context
kubectl --context k3d-eai-local get nodes
```

Nur fortfahren, wenn der angezeigte Kontext wirklich `k3d-eai-local` ist und der
Node `Ready` meldet. Das Helm-Chart benoetigt vor der Installation ein Secret.
`<...>` sind Platzhalter; echte Werte nicht in Dateien im Repository schreiben.
`DATABASE_URL` muss dasselbe Datenbankpasswort wie `POSTGRES_PASSWORD` enthalten:

```powershell
kubectl --context k3d-eai-local create namespace knowledge-ai
kubectl --context k3d-eai-local -n knowledge-ai create secret generic knowledge-ai-secrets `
  --from-literal=POSTGRES_PASSWORD='<DB_PASSWORT>' `
  --from-literal=DATABASE_URL='postgresql+psycopg://knowledge:<DB_PASSWORT>@assistant-knowledge-ai-postgresql:5432/knowledge' `
  --from-literal=GRAFANA_ADMIN_PASSWORD='<GRAFANA_PASSWORT>' `
  --from-literal=LLM_API_KEY='<OPENROUTER_API_KEY>'
```

Fuer einen nur temporaeren Test ohne PVCs:

```powershell
k3d image import knowledge-ai:local --cluster eai-local
helm upgrade --install assistant .\helm\knowledge-ai `
  --kube-context k3d-eai-local `
  --namespace knowledge-ai `
  --set image.repository=knowledge-ai `
  --set image.tag=local `
  --set persistence.enabled=false
kubectl --context k3d-eai-local -n knowledge-ai get pods
kubectl --context k3d-eai-local -n knowledge-ai rollout status deployment/assistant-knowledge-ai
```

Bei einem lokalen Cluster muss das Image in dessen Container-Runtime importiert
oder aus einer erreichbaren Registry gezogen werden. Ob `k3d image import`
erforderlich ist, haengt vom gewaehlten Cluster ab; der Beispielbefehl oben
importiert es fuer k3d vor dem Helm-Install. Bei `ErrImagePull` muss zuerst
geprueft werden, ob das Image im Cluster verfuegbar ist.

Sobald die Pods laufen, koennen App und Dashboards nur lokal weitergeleitet
werden:

```powershell
kubectl --context k3d-eai-local -n knowledge-ai port-forward service/assistant-knowledge-ai 8000:8000
```

In einem zweiten Terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-WebRequest http://127.0.0.1:8000/metrics
```

Grafana und Prometheus lassen sich analog mit Port-Forward auf die Services
`assistant-knowledge-ai-grafana` (lokal `3000:3000`) und
`assistant-knowledge-ai-prometheus` (lokal `9090:9090`) erreichen. In Grafana
mit Benutzer `admin` und dem Secret-Wert fuer `GRAFANA_ADMIN_PASSWORD`
anmelden. Die bereitgestellten Panels zeigen Anfragen pro Sekunde,
95. Perzentil der HTTP-Latenz und Serverfehler. In Prometheus kann `up` sowie
`knowledge_ai_http_requests_total` abgefragt werden.

```powershell
kubectl --context k3d-eai-local -n knowledge-ai port-forward service/assistant-knowledge-ai-grafana 3000:3000
kubectl --context k3d-eai-local -n knowledge-ai port-forward service/assistant-knowledge-ai-prometheus 9090:9090
```

Den Test-Release und anschliessend den Cluster entfernen:

```powershell
helm uninstall assistant --kube-context k3d-eai-local --namespace knowledge-ai
k3d cluster delete eai-local
```

Bei aktivierter Persistenz bleiben PVCs nach `helm uninstall` normalerweise
erhalten. Vor dem Entfernen produktiver Daten Volumes und Aufbewahrung
ausdruecklich pruefen.

## Sicherheit und Produktionsluecken

- Die Anwendung hat noch keine Benutzeranmeldung oder echte Autorisierung.
  `tenant_id` ist keine verifizierte Identitaet. Deshalb nur synthetische
  Dokumente verwenden und keine oeffentliche Upload-Route bereitstellen.
- Kein Ingress, TLS, Rate-Limit, Backup, Alarmierung oder automatischer
  Kubernetes-Rollback ist in dieser lokalen Vorbereitung eingerichtet.
- OpenRouter-Schluessel ausschliesslich als lokales Secret bzw. spaeter als
  geschuetztes GitHub-/Kubernetes-Secret verwalten. Der zuvor im Chat geteilte
  Schluessel sollte vor einer spaeteren Nutzung rotiert werden.
- Der Cluster ist als einzelner Knoten fuer eine private Demo vorgesehen, nicht
  hochverfuegbar. Storage- und Datenbank-Backups sind noch nicht konfiguriert.
- Es wurde noch kein Terraform-Modul ausgewaehlt oder angewendet. Die konkrete
  Cloud muss vorab bestaetigt und ihre aktuellen Gratis-Kontingente, Limits,
  Region-Verfuegbarkeit und moeglichen Zusatzkosten geprueft werden. Ein
  "Always Free"-Kontingent ist keine Garantie fuer jederzeit verfuegbare
  Kapazitaet oder automatisch kostenfreie Fehlkonfigurationen.

## Nachweise aus dem bisherigen lokalen Lauf

- Python-Tests: 44 bestanden, 2 uebersprungen.
- Docker-Image gebaut; Container-Smoke-Test fuer `/health` und `/metrics`
  erfolgreich.
- Helm-Lint sowie Manifest-Rendern mit und ohne persistente Volumes
  erfolgreich.
- Der lokale ARM64-Cross-Build unter QEMU wurde wegen sehr langsamer
  Paketinstallation abgebrochen; das ARM64-Image ist noch nicht lokal bestaetigt.
- Lokaler Kubernetes-Cluster: nicht erfolgreich gestartet, daher keine
  Kubernetes-Laufzeit- oder End-to-End-Abnahme.
- Terraform ist neu vorbereitet; Plan und Apply wurden nicht ausgefuehrt.
- Kein Cloud-Apply und keine Veroeffentlichung eines Images.

## Optionale OCI-VM fuer eine private Demo

Diese Konfiguration ist ein reproduzierbarer Startpunkt, keine Garantie fuer
0 EUR und keine Produktionsfreigabe. OCI Always Free benoetigt ein verifiziertes
Konto; A1-Kapazitaet ist regional nicht garantiert. Netzwerkverkehr, andere
Cloud-Ressourcen, Ueberschreitungen des kostenlosen Kontingents oder
Fehlkonfigurationen koennen Kosten verursachen. Vor einem Apply immer den
Terraform-Plan und die OCI-Kostenanzeige pruefen. Fuer die laufende Anwendung
ist zudem ein externer LLM-Anbieter wie OpenRouter separat zu betrachten.

Das Modul richtet ein VCN, ein oeffentliches Subnetz mit eng eingeschraenkter
SSH-Regel und eine `VM.Standard.A1.Flex`-Instanz mit 2 OCPUs, 12 GB RAM und
50-GB-Boot-Volume ein. Cloud-init installiert K3s mit Secret-Verschluesselung
im Kubernetes-Datenspeicher. Es werden keine Regeln fuer App, PostgreSQL,
Prometheus, Grafana oder Kubernetes-API aus dem Internet geoeffnet. Es wird
kein NAT-Gateway und kein Load Balancer erstellt.

1. Vor dem Start ein OCI-Konto, eine Region mit verfuegbarer A1-Kapazitaet,
   ein OCI-Compartment, eine gueltige ARM-Ubuntu-Image-OCID, Availability
   Domain, SSH-Schluesselpaar und die feste oeffentliche IPv4-Adresse des
   eigenen Rechners benoetigen. Keine privaten Schluessel ins Repository legen.
2. Terraform muss lokal im OCI-CLI-Profil authentifizieren koennen. Die
   Provider-Konfiguration nutzt das uebliche OCI-Konfigurationsprofil; OCI-
   Zugangsdaten werden nicht in Terraform-Variablen oder GitHub Actions
   gespeichert.
3. Im Verzeichnis `terraform/oci` die Beispielvariablen kopieren und die
   Platzhalter mit den Werten aus der eigenen OCI-Konsole ersetzen:

   ```powershell
   Copy-Item .\terraform.tfvars.example .\terraform.tfvars
   ```

4. Initialisieren, formatieren und nur einen Plan erzeugen:

   ```powershell
   terraform init
   terraform fmt -check -recursive
   terraform validate
   terraform plan -out=tfplan
   ```

   Den Plan pruefen, bevor jemand `terraform apply tfplan` ausfuehrt. `apply`
   wurde hier nicht ausgefuehrt und darf erst nach eigener Kostenpruefung und
   ausdruecklicher Freigabe erfolgen. Lokale State- und Plan-Dateien sind
   absichtlich in `.gitignore`.
5. Nach einer spaeteren, freigegebenen Bereitstellung pruefen, dass `terraform
   output` nur die eigene SSH-Adresse ausgibt. Mit `ssh` auf die VM gehen und
   warten, bis der K3s-Service aktiv ist. Das K3s-API bleibt von aussen
   gesperrt; Kubernetes-Zugriff erfolgt ausschliesslich ueber SSH-Tunnel.
6. Fuer die App muessen ein Image nach GHCR publiziert und die Helm-Secrets
   (Datenbankpasswort, Grafana-Passwort, optional ein rotierter LLM-Key)
   ausserhalb des Repositories angelegt werden. Mit `kubectl` ueber den
   SSH-Tunnel und Helm kann das Chart danach auf der VM installiert werden.
   Die existierenden Services bleiben `ClusterIP`; ohne Authentifizierung
   darf die App nicht oeffentlich gemacht werden.

Die hier vorbereitete GitHub-Aktion publiziert nur nach einem Push auf `main`.
Ein Branch-Push validiert Tests, Helm und Terraform, publiziert aber kein Image
und erstellt keine Cloud-Ressourcen. Fuer spaetere Wiederholbarkeit Image-Tags
per Commit-SHA statt `latest` verwenden.
