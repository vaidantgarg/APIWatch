# TLS certificate monitoring

Upgrade the database with `python -m alembic upgrade head`, then restart the API and worker. Create an HTTPS monitor for an approved URL and open its detail page after a check to see the last verified expiry and observation time. HTTP monitors have no certificate section.

APIWatch reads the leaf certificate served over the monitor's existing verified connection after the response headers arrive. It uses the same public-address checks, approved URL, and hostname verification as the HTTP check. A timeout before response headers can prevent an expiry observation. The dashboard reports the certificate seen by this worker, which can differ across load balancer nodes.

The worker queues in-app and email warnings at 30, 7, and 1 day before expiry. A first observation already inside several thresholds queues only the most urgent warning. The expiry timestamp and hostname identify a certificate warning for a monitor. Repeated observations keep one alert per threshold. When the worker observes a different expiry, it closes the previous warning. Paused and archived monitors stop collecting certificate data.

An upcoming expiry leaves the HTTP check result unchanged. An expired certificate in the trust chain or another certificate verification failure appears in check history and counts as an availability failure under the existing downtime rules. The monitor retains the last verified expiry for reference.

Follow `read_response` in `backend/targets.py` to see how HTTPX exposes the verified connection. `backend/certificates.py` applies thresholds while the worker holds the monitor row lock. It reuses the existing incident notification queue and retry behavior. The account owner can review these warnings under **Incidents** and **Notifications**. Email delivery uses the existing SMTP configuration.
