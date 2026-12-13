# Adaptive Learning Flutter client

## Configuration

Pass the Supabase project URL and its public anon/publishable key at runtime. Never
include a Supabase service-role key or database credential in the app.

```powershell
flutter run `
  --dart-define=SUPABASE_URL=https://PROJECT_REF.supabase.co `
  --dart-define=SUPABASE_ANON_KEY=PUBLIC_KEY `
  --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
```

`API_BASE_URL` defaults to the Android emulator address above. For a physical device,
use the development machine's LAN address; for Windows or Chrome, use
`http://localhost:8000/api/v1`.

The backend validates the Supabase access token and reads the trusted role from
`app_metadata.role`. The client loads the current `id` and `role` from
`GET /api/v1/auth/me` for role-aware navigation. Flutter route checks are only a UX
guard; protected admin operations remain enforced by FastAPI.

## Structure

- `core/`: app configuration, dependency providers, HTTP error handling, routing, and theme.
- `features/auth/`: Supabase auth repository, centralized session/user-role state, and sign-in UI.
- `features/learning/`: API repository, learning models, course map, chat, quiz, and reports.
- `features/admin/`: course management and supported-source uploads (using `file_picker`).

## Validation

```powershell
flutter pub get
dart format lib test
flutter analyze
flutter test
```
