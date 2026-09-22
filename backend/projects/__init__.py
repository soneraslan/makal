# Not: `project_store` singleton'ı burada re-export EDİLMEZ; aksi halde
# `backend.projects.project_store` alt modülü gölgelenir (monkeypatch/import hataları).
from .project_store import ProjectStore, slugify

