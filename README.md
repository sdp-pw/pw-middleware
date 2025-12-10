# Project Work: Middleware Asincrono Sicuro (IoT/Industrial)

**Autore:** Salvatore De Paolis (Matricola: 0312401986)

## Descrizione del Progetto
Questo repository contiene il codice sorgente relativo al Project Work intitolato *"Un middleware orientato allo scambio di messaggi asincroni a supporto della sicurezza nel settore secondario"*.

Il progetto implementa un prototipo di middleware sicuro per la raccolta e l'elaborazione di dati provenienti da dispositivi IoT industriali (IIoT), garantendo:
*   **Sicurezza**: Autenticazione (JWT), integrità (HMAC) e crittografia (TLS).
*   **Asincronicità**: Disaccoppiamento tra produttori (sensori) e consumatori tramite code AMQP (RabbitMQ).
*   **Resilienza**: Gestione dei fallimenti con retry e Dead Letter Queues (DLQ).
*   **Osservabilità**: Monitoraggio metriche con Prometheus e visualizzazione con Grafana.

## Architettura del PoC (Proof of Concept)
L'architettura è composta dai seguenti microservizi containerizzati (gestiti via Podman Quadlets):

1.  **Gateway (FastAPI)**: Punto di ingresso sicuro che riceve dati via HTTP, valida JWT/HMAC e pubblica su code.
2.  **Message Broker (RabbitMQ)**: Gestisce lo smistamento asincrono dei messaggi (Topic Exchange).
3.  **Consumers**:
    *   `quality-svc`: Gestisce eventi critici di controllo qualità.
    *   `alerts-svc`: Analizza flussi di telemetria per rilevare anomalie.
4.  **Identity Provider (Keycloak)**: Gestisce l'autenticazione centralizzata (OIDC/OAuth2).
5.  **Database (PostgreSQL)**: Persistenza dati audit e business.
6.  **Monitoring**: Stack Prometheus + Grafana.

## Funzionalità Chiave
*   **Ingestione Sicura**: API REST protette da mTLS e JWT.
*   **Simulazione Flotta**: Generazione dinamica di container sensori (`sensors-config.yaml`) basata sul paradigma *Configuration-as-Code*.
*   **Infrastructure-as-Code**: Gestione dichiarativa dell'infrastruttura tramite Podman Quadlets e Systemd.

## Guida Rapida (Quick Start)

### Prerequisiti
*   Linux (ambiente raccomandato: Debian)
*   Podman & Podman Plugins (systemd generation)
*   Make
*   Python 3.12

### Comandi Principali (Makefile)

Per avviare l'intero ambiente da zero:

1.  **Pulizia Ambiente** (Opzionale):
    ```bash
    make clean-all
    ```
2.  **Setup Certificati**: Genera la CA e i certificati per mTLS.
    ```bash
    cd config/certs && ./generate.sh
    ```
3.  **Build**: Compila le immagini dei servizi e dei sensori.
    ```bash
    make build              # Build servizi infrastrutturali
    make build-sensors      # Build immagine sensori
    ```
4.  **Avvio Infrastruttura**:
    ```bash
    make up
    ```
    *Attendere che i servizi siano healthy (potrebbe richiedere qualche minuto per Keycloak, in caso di non ritorno al prompt premiere Ctrl+c).*
5.  **Avvio Sensori Simulati**:
    ```bash
    make start-sensors
    ```

### Per accedere alla dashboard di Grafana: http://localhost:3000/

---
*Progetto realizzato per il corso di Laurea Unipegaso - Anno Accademico 2024/2025.*
