# Workbuddy integration contract

## Status and scope

The login, project library, and mobile editor in the Web UI are frontend prototypes. Sample records and edit operations exist only in the current page; they are not authenticated, uploaded, saved, or exported. This repository does not connect to a real WeChat/QQ identity provider or a production storage service.

The existing local upload → recognition → clip → preview/download flow remains separate and must keep working. Integrate the SaaS surfaces through a versioned API without changing that flow or implying that its local files are cloud assets.

## Identity and sessions

Provide a server-owned provider list and authorization-code flow:

- `GET /api/v1/auth/providers` — return configured provider IDs, display names, and whether authorization is enabled. Do not report a provider as available until its credentials, callback URL, and server-side exchange are configured.
- `POST /api/v1/auth/{provider}/authorize` — create a short-lived, single-use state/PKCE transaction and return the provider authorization URL. Allow only `wechat` and `qq` when enabled.
- `GET /api/v1/auth/{provider}/callback` — validate state, exchange the code server-side, establish a first-party session, and redirect to the application. Never place provider secrets or long-lived access tokens in browser code.
- `GET /api/v1/me` — return the authenticated user profile and session expiry; return `401` when not signed in.
- `POST /api/v1/auth/logout` — revoke the session and clear its secure cookie.

Use secure, HttpOnly, SameSite cookies (or an explicitly documented equivalent), CSRF protection for state-changing requests, short-lived OAuth state, and account-scoped authorization on every resource. The frontend must show “not connected” when a provider is not configured and must not infer authentication from local UI state.

## Projects and media

- `GET /api/v1/projects?cursor=...` — paginated projects belonging to the current user.
- `POST /api/v1/projects` — create a project; return its server ID and timestamps.
- `GET /api/v1/projects/{project_id}` — project metadata and associated media IDs.
- `PATCH /api/v1/projects/{project_id}` — update project metadata with version/ETag conflict detection.
- `DELETE /api/v1/projects/{project_id}` — delete the project and schedule associated media cleanup according to the agreed retention policy.
- `POST /api/v1/projects/{project_id}/uploads` — initialize a media upload; return an upload ID, size limits, expiry, and upload instructions.
- `PUT /api/v1/uploads/{upload_id}/parts/{part_number}` and `POST /api/v1/uploads/{upload_id}/complete` — resumable upload and server-side integrity verification. A small-file multipart equivalent is acceptable only if it reports real byte progress and has an idempotency key.
- `GET /api/v1/projects/{project_id}/media?cursor=...` — list owned media and safe playback/download URLs.
- `DELETE /api/v1/media/{media_id}` — request deletion of an owned media object.

Each media response should include `id`, `project_id`, `filename`, `size_bytes`, `content_type`, `duration_ms` when probed, `status`, `created_at`, `expires_at`, and integrity metadata. Enforce file type/size limits by inspecting content server-side; never trust a filename or browser MIME type.

The product prototype communicates a 30-day media-retention policy. The backend must enforce an explicit `expires_at` for uploaded source media, warn before expiry, and perform observable deletion/cleanup; do not claim retention is active until this is implemented and operationally verified. Clarify separately whether saved edit metadata and exported renders expire on the same schedule.

## Edit project and timeline

Persist the editor state independently from the existing local `Job` object:

- `GET /api/v1/projects/{project_id}/edit` — load the latest versioned edit document.
- `PUT /api/v1/projects/{project_id}/edit` — save the full edit document with `If-Match`/ETag or an integer revision; return the accepted revision and updated timestamp.
- `POST /api/v1/projects/{project_id}/exports` — validate the saved edit revision and enqueue a render; return `202` with an export ID only after the job is accepted.
- `GET /api/v1/exports/{export_id}` — report real render state (`queued`, `running`, `failed`, `done`), progress, error, and output media ID/expiry only on success.

Suggested edit document shape:

```json
{
  "schema_version": 1,
  "revision": 4,
  "source_media_ids": ["media-id"],
  "clips": [
    {
      "id": "clip-id",
      "source_media_id": "media-id",
      "in_ms": 1200,
      "out_ms": 6200,
      "speed": 1.0,
      "filter": "original",
      "transition_in": "none"
    }
  ]
}
```

Keep all times in integer milliseconds. Validate that clip boundaries fall within source duration, `out_ms > in_ms`, speed/filter/transition are allow-listed, referenced media belongs to the project and user, and the total render duration is within policy. Sorting is the order of the `clips` array. The first prototype's split operation creates two adjacent ranges over the same source; it does not invent a new media asset. Return validation errors with a stable machine-readable `code`, field path, and human-readable detail.

Saving and exporting are separate: only a successful edit `PUT` may be shown as saved, and only a completed export with a valid output media ID may be shown as exported. `202` means queued, not complete. Retryable mutations must accept an idempotency key.

## Frontend integration sequence

1. Replace demo provider availability with `GET /auth/providers`; display OAuth choices as disabled/unavailable until configured.
2. Load `/me`; on `401`, keep the explicit signed-out view. Never render example records as the current user's data.
3. Replace sample projects/videos with paginated API responses and show their actual `expires_at`; keep an explicit empty/loading/error state.
4. Bind the editor to a server edit-document revision. Keep edits marked unsaved until the versioned `PUT` succeeds; handle conflicts instead of silently overwriting.
5. Submit export against the saved revision, poll the real export status with bounded retries, and expose a download only after `done`.
6. Preserve the existing local auto-clip workflow until a separately scoped migration is approved.

## Acceptance and operational checks

- Unauthenticated requests cannot read or mutate another user's projects, media, edit documents, or exports.
- OAuth callback state is single-use, expires, and is verified server-side; test invalid, replayed, expired, and provider-error callbacks.
- Upload progress reflects actual transferred bytes; retries do not create duplicate media or exports.
- Retention expiry, deletion, and orphan cleanup are tested and auditable.
- A saved edit round-trips with exact clip order, time boundaries, speed, filter, and transition values.
- A failed export never returns a success-shaped response or a playable-output URL.
- Local-development and demo modes continue to label sample data and unconnected actions honestly.
