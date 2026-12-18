# Environments and a stable API address

## Principle
The app never hard-codes where the backend lives. Each environment has its own JSON file
(`fronted/config/dev.json`, `prod.json`, git-ignored; `*.example.json` are committed) passed
with `--dart-define-from-file`. These values are compile-time: **stop and re-run the app after
changing them** (hot reload / hot restart do not re-read them).

## Development (phone on USB)
1. `cp config/dev.example.json config/dev.json` and fill in the Supabase values
   (`API_BASE_URL` stays `http://127.0.0.1:8000/api/v1`).
2. Start the API on the PC: `uvicorn app.main:app --reload` (and `python -m app.worker`).
3. `.\scripts\run_dev.ps1` - runs `adb reverse tcp:8000 tcp:8000` and then the app.
   Re-run it whenever the cable is re-plugged.
4. `android/app/src/debug/AndroidManifest.xml` allows plain http in DEBUG builds only.
Emulator instead of a phone: use `http://10.0.2.2:8000/api/v1`.

## A stable URL that works from any phone and network (staging / demo / production)
The API needs a fixed HTTPS address. Because the backend depends on Ollama, the simplest
permanent setup is: run API + worker + Ollama on one always-on machine and publish only the
API through a **named Cloudflare Tunnel** (free; needs a domain managed in Cloudflare).

    cloudflared tunnel login
    cloudflared tunnel create adaptive-api
    cloudflared tunnel route dns adaptive-api api.your-domain.com

`~/.cloudflared/config.yml` (Windows: `C:\Users\<you>\.cloudflared\config.yml`):

    tunnel: adaptive-api
    credentials-file: <path printed by "tunnel create">.json
    ingress:
      - hostname: api.your-domain.com
        service: http://localhost:8000
      - service: http_status:404

Run it as a service so it survives reboots: `cloudflared service install`.

Run the backend for real (no `--reload`), the worker as a second always-on process
(NSSM on Windows, systemd on Linux):

    uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers
    python -m app.worker

Check from ANY network: `https://api.your-domain.com/api/v1/health` -> `{"status":"ok"}`.
Then `config/prod.json` -> `"API_BASE_URL": "https://api.your-domain.com/api/v1"` and build:

    flutter build apk --release --dart-define-from-file=config/prod.json

Notes
- Cloudflare "quick tunnels" (no domain) give a random URL that changes on every start: fine
  for a quick test, not a permanent address.
- Hosting the API on a VPS instead (Docker) works the same way from the app's side; the
  catch is Ollama - a 7B model needs a GPU or a lot of RAM and is slow on a small CPU server.
- `CORS_ORIGINS` only matters for the Flutter web build.
