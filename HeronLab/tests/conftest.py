"""Shared pytest setup: allow the placeholder hostnames used by in-process test clients."""
import os

os.environ.setdefault("HERON_ALLOWED_HOSTS", "testserver,test,heron.local")
