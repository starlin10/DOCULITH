# Security policy

## Reporting a vulnerability

Please do not publish credentials, private documents, or exploitable details in a public issue. If GitHub private vulnerability reporting is enabled for this repository, use its Security Advisories page. Otherwise, contact the repository owner privately before sharing details. Include the affected route or component, impact, and a minimal reproduction that contains no real user data.

## Supported version

Security fixes are prepared for the current default branch. This project is a portfolio application and does not currently promise a response-time SLA or security support for deployed copies.

## Deployment boundary

The repository's production configuration is a starting point for deployment review. It does not include a malware scanner, OCR, account recovery, an operational backup/restore service, or a completed penetration test. Do not upload sensitive or regulated documents to an unreviewed deployment. Keep Gemini credentials and signing secrets in a backend-only secret store, use HTTPS, and review the production checklist in [README.md](README.md).
