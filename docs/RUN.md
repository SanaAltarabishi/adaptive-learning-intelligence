# Setup and run (Windows PowerShell)

## 0. Prerequisites
Python 3.11, Git, Node.js (npx supabase), Ollama, Flutter SDK, a free Supabase project.

## 1. Backend environment
```powershell
cd backend
python -m venv ..\venv
..\venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest
```

## 2. Database (from the project root)
The ordered migrations are already in `supabase/migrations`. Push them with the direct
connection string (the CLI login-role path can fail with HTTP 451 in some regions):
```powershell
$pw = "YOUR_DB_PASSWORD"
$DB = "postgresql://postgres.PROJECT_REF:$pw@aws-1-eu-west-1.pooler.supabase.com:5432/postgres"
npx supabase db push --dry-run --remote="$DB"
npx supabase db push --remote="$DB"
```
Alternative: run the SQL files in Dashboard > SQL Editor in timestamp order. Do not assign
legacy courses with a null `owner_id` to an arbitrary account.

## 3. Configuration
`Copy-Item .env.example .env`, then fill DATABASE_URL and SUPABASE_URL.
config.py reads `.env` from the project root regardless of the working directory.

## 4. Models
```powershell
ollama pull qwen2.5:7b
```
Optional: set GENERATION_OLLAMA_MODEL to a stronger model used only by the worker.

## 5. Run (two terminals, both inside backend/ with the venv active)
```powershell
uvicorn app.main:app --reload
python -m app.worker
```
The worker runs the automatic content jobs. Without it, uploaded courses stay in "processing".

## 6. Usage flow
1. Sign in with any user and get a token; there are no admin/student roles.
2. Create a course with POST /api/v1/admin/courses. Its owner is set from the token.
3. POST /api/v1/admin/documents (course_id + file). Only that course's owner can upload
   or inspect its files and processing status.
4. GET /api/v1/admin/courses/{id}/status until status is "ready"
   (shows concept count, active and rejected questions, and the job state).
5. The same user calls GET /api/v1/courses, then GET /api/v1/courses/{id}/stages.
6. Stage: POST /stages/{concept_id}/chat, then POST /stages/{concept_id}/quiz/start,
   GET /quiz/{session}/next, POST /quiz/{session}/answer.
7. Report a bad question: POST /questions/{id}/report. At the configured number of distinct
   reporters the question is quarantined automatically.

Apply the ownership migration before using the app. Existing courses whose `owner_id` is null
are intentionally hidden until their correct owner is assigned; do not bulk-assign them to an
arbitrary account.

## 7. Flutter
```powershell
cd mobile
flutter create . --platforms=android,ios,web
flutter pub get
flutter run --dart-define=SUPABASE_URL=https://PROJECT_REF.supabase.co `
  --dart-define=SUPABASE_ANON_KEY=ANON_OR_PUBLISHABLE_KEY `
  --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
```
