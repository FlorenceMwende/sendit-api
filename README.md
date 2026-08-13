# Lab 9 – SendIt

Document-management API with authenticated uploads, file validation, status tracking and Open-Meteo weather enrichment.

## Note on database

Developed and tested using SQLite (default `DATABASE_URL=sqlite:///./sendit.db` in `.env`), since Docker was not available locally. The code is written against SQLModel and is otherwise unchanged — swapping `DATABASE_URL` to a PostgreSQL connection string (and running `docker compose up -d`) would work identically.

## Run

```powershell
uv sync
uv run uvicorn main:app --reload
```

Open http://127.0.0.1:8000/docs.

Register a user via `POST /register` with role `staff`, `manager`, or `admin`, then `POST /login` to get a token and use "Authorize" in Swagger.

Allowed uploads: PDF, JPG/JPEG, PNG and DOCX. Maximum size: 5 MB.

## Main features

- JWT authentication and password hashing
- RBAC: staff, manager, admin
- File upload validation (type and size)
- Document status tracking: uploaded → processing → enriched (or failed)
- Weather enrichment via Open-Meteo API on upload
- Manual re-enrichment endpoint (`POST /documents/{id}/enrich`) for failed enrichments
- Dedicated weather lookup endpoint (`GET /documents/{id}/weather`)
- Rate limiting on registration, login, upload, and listing endpoints
- Staff can access only their own documents; managers/admins see all

## Screenshots

![Swagger endpoints](screenshots/endpoints.png)

![Successful upload with weather enrichment](screenshots/upload-success.png)

![Enrich endpoint blocked for staff role](screenshots/enrich-forbidden.png)