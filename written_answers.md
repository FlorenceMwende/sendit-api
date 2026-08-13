# Lab 9 – Notes / Answers

## Why validate file type and size?
It prevents unsupported content, reduces storage abuse and lowers the risk of accepting malicious or accidentally huge uploads.

## Why use an external weather service?
It enriches each document with useful pickup/delivery context without maintaining a weather database ourselves.

## Why track document status?
It makes processing observable: uploaded → processing → enriched, or uploaded/failed when enrichment is unavailable.

## Security
Uploads require authentication; staff can access their own documents while managers/admins can access broader records.
