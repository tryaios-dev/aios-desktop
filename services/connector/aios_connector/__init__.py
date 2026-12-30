"""The Desktop Connector (process-ipc v2, device API v1, ADR 0023).

It handles pairing, device keys, sessions and the link, and passes each call to the backend's
device API. It knows no project, conversation or text, and stores nothing but its own key.
"""
