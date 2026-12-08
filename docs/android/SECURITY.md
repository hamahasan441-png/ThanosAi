# Android security (Phase 02)

- No provider keys in the APK.
- Debug manifest still allows cleartext only for local development.
- Live trading remains a backend configuration lock. The app has no order function.
- Pending screens do not log secrets.
- Keystore and session storage are not implemented because there is no auth token yet.
