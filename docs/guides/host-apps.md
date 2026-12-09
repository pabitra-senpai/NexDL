# Host apps (Flutter / Kotlin / REST)

NexDL ships a stdlib-only JSON HTTP bridge so an app never needs to embed
Python. Start it once and talk to it over localhost:

```bash
nexdl --serve --host 127.0.0.1 --port 8765
# optional: --token my-secret  (clients send Authorization: Bearer my-secret)
```

Or from Python:

```python
from nexdl import BridgeServer

server = BridgeServer(host="127.0.0.1", port=8765, token="my-secret").start()
print(server.port)   # useful with port=0
server.stop()
```

## Endpoints

| Endpoint | Method | Body / query | Response |
|---|---|---|---|
| `/health` | GET | — | `{"ok": true, "version": "..."}` |
| `/version` | GET | — | `{"version": "..."}` |
| `/extract` | POST | `{"url": "...", "opts": {...}}` | `MediaInfo.to_dict()` |
| `/search` | POST | `{"url": "ytsearch:...", "opts": {...}}` | `SearchInfo.to_dict()` |
| `/download` | POST | `{"url": "...", "format": "best", "output": "...", "opts": {}, "download_opts": {}}` | `{"job_id": "..."}` (202) |
| `/status?id=<id>` | GET | — | Job state + progress + path |
| `/jobs` | GET | — | `{"jobs": [...]}` |
| `/cancel` | POST | `{"job_id": "..."}` | `{"ok": true}` |

`GET /status/<id>` also works. CORS is enabled for all endpoints.
`OPTIONS` preflight returns 204.

## Flutter example

```dart
import 'dart:convert';
import 'package:http/http.dart' as http;

Future<Map<String, dynamic>> extract(String url) async {
  final res = await http.post(
    Uri.parse('http://127.0.0.1:8765/extract'),
    headers: {'Content-Type': 'application/json'},
    body: jsonEncode({'url': url}),
  );
  return jsonDecode(res.body) as Map<String, dynamic>;
}

Future<String> startDownload(String url) async {
  final res = await http.post(
    Uri.parse('http://127.0.0.1:8765/download'),
    headers: {'Content-Type': 'application/json'},
    body: jsonEncode({'url': url, 'format': 'best[height<=720]'}),
  );
  return jsonDecode(res.body)['job_id'] as String;
}
```

Poll `/status?id=<job_id>` from a timer to drive a progress bar; POST `/cancel`
when the user stops the download.

## Kotlin example

```kotlin
val client = OkHttpClient()
val body = """{"url":"https://example.com/post"}"""
    .toRequestBody("application/json".toMediaType())
val request = Request.Builder()
    .url("http://127.0.0.1:8765/extract")
    .post(body)
    .build()
val info = client.newCall(request).execute().use { it.body!!.string() }
```

## Cookie-aware requests

Pass `cookies_from_browser` in `opts` to use the device's browser session:

```json
{"url": "https://instagram.com/reel/...",
 "opts": {"cookies_from_browser": "firefox", "browser_profile": "default"}}
```

## Security notes

- The bridge binds to `127.0.0.1` by default — do not expose it to the public
  internet without authentication.
- Set `--token` and send `Authorization: Bearer <token>` on every request.
- Use `opts.allowed_hosts` to restrict which hosts a caller may reach.
