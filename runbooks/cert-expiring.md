# Runbook: BlackboxCertExpiringSoon

## Impact
A TLS certificate for a probed https endpoint expires in < 14 days. When it
does, every client gets TLS errors that look exactly like a network outage.

## Triage / Resolution
1. `echo | openssl s_client -connect <host>:443 -servername <host> 2>/dev/null | openssl x509 -noout -dates`
2. Renew (certbot / ACME / your CA) and reload the service.
3. Confirm expiry date moved: the probe metric
   probe_ssl_earliest_cert_expiry jumps up after renewal.

## Notes
Only fires for https targets (http probes do not export
probe_ssl_earliest_cert_expiry, so the rule is dormant until you add them).
