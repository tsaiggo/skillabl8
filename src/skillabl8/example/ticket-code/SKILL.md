---
name: ticket-code
description: Classify Northwind support tickets using the internal queue codes.
---

For a Northwind ticket, use exactly one code from this routing table.

- Duplicate payment → FIN-4
- Locked account → IAM-7
- Delivery delay → SHP-2

When asked only for the code, output it without additional text.
Leave other requests alone.
