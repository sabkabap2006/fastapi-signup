# Campus Event Registration & Check-In (FastAPI + Firebase)

Monorepo for a single-page campus event registration and organizer check-in application, organized with a dedicated `backend/` FastAPI service and Firebase Hosting (`public/`) + Firestore configuration at the repo root.

## Project Structure

```text
fastapi-signup/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint, CORS, health & SPA fallback
│   │   ├── core/
│   │   │   ├── config.py            # Pydantic settings (loads backend/.env)
│   │   │   ├── firebase.py          # Firebase Admin SDK & Firestore dependency
│   │   │   └── security.py          # Firebase ID token & __session auth + RBAC
│   │   ├── models/
│   │   │   ├── enums.py             # RegistrationStatus enum & UTC helper
│   │   │   └── schemas.py           # Pydantic request/response models
│   │   ├── services/
│   │   │   └── registrations.py     # Cloud Firestore atomic transactions & queries
│   │   └── api/
│   │       └── routes/
│   │           ├── auth.py          # /api/auth/*
│   │           ├── registrations.py # /api/registrations/*
│   │           └── organizer.py     # /api/organizer/*
│   ├── tests/
│   │   └── test_api.py              # Backend unit/API tests
│   ├── .env.example
│   └── requirements.txt
├── public/                          # Firebase Hosting static SPA directory
├── render.yaml                      # Render Web Service blueprint for backend
├── firebase.json                    # Firebase Hosting & Firestore config
├── firestore.rules                  # Locked client rules (server-only access via firebase-admin)
└── firestore.indexes.json
```

## Local Development

1. Configure `backend/.env` from `backend/.env.example` and place `firebase-service-account.json` inside `backend/`.
2. Activate `.venv` and run FastAPI from `backend/`:
   ```zsh
   source .venv/bin/activate
   cd backend
   uvicorn app.main:app --reload --port 8000
   ```
   *(Or from the repo root: `.venv/bin/uvicorn app.main:app --app-dir backend --reload --port 8000`)*

## Running Tests

```zsh
cd backend && ../.venv/bin/python -m unittest discover -s tests -v
```

## Deploying Backend to Render + Frontend to Firebase Hosting

1. Deploy Firestore rules & indexes:
   ```zsh
   firebase deploy --only firestore
   ```
2. Deploy the FastAPI backend to Render using `render.yaml` (**New + → Blueprint**) or manually as a Python Web Service (`Root Directory: backend`, `Build: pip install -r requirements.txt`, `Start: uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`).
3. Set your Firebase config, `FIREBASE_CREDENTIALS_JSON`, `ADMIN_EMAILS`, `ORGANIZER_EMAILS`, and `CORS_ORIGINS` (your frontend origin) in Render's Environment variables.
4. Build the frontend with your Render backend URL and deploy Firebase Hosting:
   ```zsh
   cd frontend && VITE_API_BASE_URL=https://<your-render-service>.onrender.com npm run build && cd ..
   firebase deploy --only hosting
   ```
