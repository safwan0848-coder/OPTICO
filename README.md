# OPTICO — Milestone 1

Milestone 1 delivers branch setup, JWT login, and branch-wise stock visibility.

- Backend: Django REST Framework, JWT (`djangorestframework-simplejwt`), PostgreSQL by default, SQLite override for local verification.
- Frontend: React + Vite, React Router, Axios.
- Requirements reference: `docs/MVP-v4.md` (text extracted from `doc/Optical_Shop_MVP_Requirements_Multi_Branch_v4.pdf`).

## Scope

Implemented:

- Branch records with stable codes (`A`, `B`) and staff assignments.
- Email/password JWT login, token refresh, and current-user endpoint.
- Shared product catalog and per-branch stock rows.
- Stock API scoped to the authenticated user's assigned branch; staff branch overrides return `403`, and direct detail requests for another branch return `404`.
- Super Admin can view all branches and optionally filter by branch or request the combined view.
- Login and stock pages in the React app.
- Idempotent synthetic seed command for demo data.

Not implemented (later milestones): billing, payments, transfers, consultations, prescriptions, fulfillment, exports, and dashboards.

## Install

```powershell
cd C:\Users\LENOVO\OneDrive\Desktop\projects\OPTICO
python -m pip install -r requirements.txt
cd frontend
npm install
cd ..
```

## Run locally (SQLite verification mode)

The local PostgreSQL instance requires credentials that were not provided, so local verification uses the explicit SQLite override.

```powershell
$env:DB_ENGINE = 'sqlite'
python backend\manage.py migrate
python backend\manage.py seed_milestone1
python backend\manage.py runserver 127.0.0.1:8000
```

In a second terminal:

```powershell
cd C:\Users\LENOVO\OneDrive\Desktop\projects\OPTICO\frontend
npm run dev
```

Open <http://localhost:5173>.

## Run with PostgreSQL

Copy `.env.example` to `.env` and set:

```dotenv
DB_ENGINE=postgres
DB_NAME=optico
DB_USER=optico
DB_PASSWORD=<your-password>
DB_HOST=127.0.0.1
DB_PORT=5432
```

Create the role/database once (requires PostgreSQL admin credentials):

```powershell
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' -h 127.0.0.1 -U postgres -c "CREATE USER optico WITH PASSWORD '<your-password>';"
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' -h 127.0.0.1 -U postgres -c "CREATE DATABASE optico OWNER optico;"
```

Then, without `DB_ENGINE=sqlite` set in the shell:

```powershell
python backend\manage.py migrate
python backend\manage.py seed_milestone1
python backend\manage.py runserver 127.0.0.1:8000
```

## Demo accounts

| Account | Email | Password | Stock visibility |
| --- | --- | --- | --- |
| Branch A staff | `staff.a@optico.local` | `StaffA@12345` | Branch A only — `OPT-SAMPLE-001`, 5 units |
| Branch B staff | `staff.b@optico.local` | `StaffB@12345` | Branch B only — `OPT-SAMPLE-001`, 3 units |
| Super Admin | `admin@optico.local` | `Admin@12345` | Both branches, plus branch filter |

The seed command sets these demo passwords on every run, so do not point it at a real database.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/login/` | Email/password login; returns `access`, `refresh`, and user context |
| `POST` | `/api/auth/refresh/` | Refresh an access token |
| `GET` | `/api/auth/me/` | Current user and branch |
| `GET` | `/api/branches/` | Branches allowed for the current user |
| `GET` | `/api/stock/` | Stock for the user's branch; Super Admin may use `?branch=A`, `?branch=B`, or `?branch=all` |
| `GET` | `/api/stock/<id>/` | Stock detail, branch-checked |

## Tests

```powershell
$env:DB_ENGINE = 'sqlite'
python backend\manage.py test core -v 2
cd frontend
npm run build
npm audit --omit=dev
```
