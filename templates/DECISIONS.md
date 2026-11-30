# Decisions: {project}

Append-only. An entry is never edited after the session that wrote it; a later decision
supersedes it by id. Add entries with `mandatum decision "<title>"` so two sessions never
take the same id.
