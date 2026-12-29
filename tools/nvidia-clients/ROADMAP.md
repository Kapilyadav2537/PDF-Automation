# Roadmap


1. Rotate any active embedded key. Move both clients to environment-only configuration and verify missing credentials fail before a request. Scan staged files and logs for secrets.
2. Consolidate request handling with timeouts, bounded retries and guaranteed spinner cleanup. Mock success, invalid JSON, 401, 429 and timeout responses.
3. Require predictable exit codes and redacted errors in all fixtures. Document a minimal invocation with placeholder credentials and keep paid calls opt-in.
