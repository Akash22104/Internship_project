# Internal API Documentation — Auth Service

## Base URL
`https://api.internal.company.com/auth/v1`

## POST /login
Authenticates a user and returns a JWT access token + refresh token.

Request body:
```json
{ "email": "string", "password": "string" }
```

Response:
```json
{ "access_token": "string", "refresh_token": "string", "expires_in": 3600 }
```

## POST /refresh
Exchanges a valid refresh token for a new access token.

Request body: `{ "refresh_token": "string" }`

## GET /me
Returns the profile of the currently authenticated user. Requires `Authorization: Bearer <token>` header.

## Rate Limits
100 requests/minute per API key for `/login`, 1000 requests/minute for `/me` and `/refresh`.
Exceeding limits returns HTTP 429 with a `Retry-After` header.

## Error Codes
- `401 invalid_credentials` — wrong email/password.
- `403 account_locked` — too many failed attempts.
- `422 validation_error` — malformed request body.
