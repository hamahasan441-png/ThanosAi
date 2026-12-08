# Memory security

- Queries filter on `owner_id`. Another owner does not see the rows. This is not authentication.
- A project search does not return another project's rows. User rows are included only when `include_user` is true.
- Text that matches a secret pattern is rejected and not stored.
- `sensitive=true` is rejected. There is no authorization mechanism that could accept it.
- Retrieved text is wrapped as untrusted and is not copied into the system prompt.
- Import cannot set `validated`.
- External content cannot change tool permissions or the live-trading lock.
- Audit rows store the action and id, not a copy of a rejected secret.

Known gap: any caller who can reach the API can pass any `owner_id`.
