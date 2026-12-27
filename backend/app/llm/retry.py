"""Bounded SDK retry configuration shared by all Gemini calls."""
TRANSIENT_HTTP = (500, 502, 503, 504)


def gemini_http_options():
    from google.genai import types
    return types.HttpOptions(
        timeout=60000,
        retry_options=types.HttpRetryOptions(
            attempts=2,  # original request + at most one retry
            initial_delay=2.0,
            max_delay=5.0,
            http_status_codes=list(TRANSIENT_HTTP),
        ),
    )
